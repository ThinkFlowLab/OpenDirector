import type {ProjectProjectState, SyncDeltaResponse, SyncSnapshotQuery, SyncSnapshotResponse, SyncChangesQuery,
  SyncChangeBatch, RuntimeErrorResponse} from '@opendirector/contracts';
import {checked} from './contracts';
import {sessionFetch, SubmissionError} from './local';
import {readSse} from './sse';

async function responseError(response: Response): Promise<never> {
  const error = checked<RuntimeErrorResponse>('RuntimeErrorResponse', await response.json());
  throw new SubmissionError(error);
}

export function validateBatch(value: unknown, projectId: string, after: number): SyncChangeBatch {
  const batch = checked<SyncChangeBatch>('SyncChangeBatch', value);
  if (batch.projectId !== projectId || batch.after !== after || batch.floorCursor > batch.headCursor ||
      batch.cursor > batch.headCursor) throw new Error('变化通知身份或游标不匹配');
  if (batch.status === 'ok') {
    if (after < batch.floorCursor || after > batch.headCursor || batch.cursor !== after + batch.changes.length ||
        batch.changes.some((change, index) => change.projectId !== projectId || change.cursor !== after + index + 1) ||
        !batch.changes.length && batch.headCursor !== after) throw new Error('变化通知不连续，请重新读取工程。');
  } else if (batch.cursor !== batch.headCursor) throw new Error('重同步游标不匹配');
  return batch;
}

export async function readProject(projectId: string, signal?: AbortSignal): Promise<ProjectProjectState> {
  const query: SyncSnapshotQuery = {contractVersion: 1, projectId, query: 'project.snapshot', payload: {}};
  checked('SyncSnapshotQuery', query);
  const response = await sessionFetch('/api/v1/query', {method: 'POST', signal,
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify(query)});
  if (!response.ok) await responseError(response);
  const result = checked<SyncSnapshotResponse>('SyncSnapshotResponse', await response.json());
  if (result.projectId !== projectId || result.state.project.id !== projectId) throw new Error('工程快照身份不匹配');
  return result.state;
}

export async function readProjectDelta(projectId:string,previous:ProjectProjectState,signal:AbortSignal):Promise<ProjectProjectState|null>{
  const query=checked('SyncDeltaQuery',{contractVersion:1,projectId,query:'project.delta',payload:{after:previous.changeCursor}});
  const response=await sessionFetch('/api/v1/query',{method:'POST',signal,headers:{'Content-Type':'application/json'},body:JSON.stringify(query)});
  if(!response.ok)await responseError(response);
  const value=checked<SyncDeltaResponse>('SyncDeltaResponse',await response.json());
  if(value.projectId!==projectId||value.after!==previous.changeCursor)throw Error('增量工程身份或游标不匹配');
  if(value.status!=='ok'||!value.patch)return null;
  if(value.patch.project.id!==projectId||value.cursor!==value.patch.changeCursor||value.cursor<previous.changeCursor)throw Error('增量工程版本不匹配');
  const next:Record<string,unknown>={...previous,...value.patch};
  for(const [name,rows] of Object.entries(previous))if(Array.isArray(rows)){
    const updates=(value.patch as unknown as Record<string,unknown>)[name];
    if(!Array.isArray(updates))return null;
    if(new Set(updates.map(row=>row.id)).size!==updates.length||updates.some(row=>row.projectId!==projectId))throw Error('增量记录身份不匹配');
    const removed=new Set(value.removed.filter(r=>r.collection===name).map(r=>r.id));
    const indexed=new Map(updates.map(row=>[row.id,row]));
    if(updates.some(row=>removed.has(row.id)))throw Error('增量记录同时更新和删除');
    next[name]=[...rows.filter(row=>!removed.has(row.id)).map(row=>{const update=indexed.get(row.id);indexed.delete(row.id);return update??row}),...indexed.values()].sort((a,b)=>a.id.localeCompare(b.id));
  }
  if(value.removed.some(r=>!Array.isArray((previous as unknown as Record<string,unknown>)[r.collection])))throw Error('未知增量集合');
  return checked<ProjectProjectState>('ProjectProjectState',next);
}

export async function readChanges(projectId: string, after: number, limit = 128, signal?: AbortSignal): Promise<SyncChangeBatch> {
  const query: SyncChangesQuery = {contractVersion: 1, projectId, query: 'project.changes', payload: {after, limit}};
  checked('SyncChangesQuery', query);
  const response = await sessionFetch('/api/v1/query', {method: 'POST', signal,
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify(query)});
  if (!response.ok) await responseError(response);
  return validateBatch(await response.json(), projectId, after);
}

export async function* watchProject(projectId: string, after: number, signal?: AbortSignal): AsyncGenerator<SyncChangeBatch> {
  checked('SyncChangesQuery', {contractVersion: 1, projectId, query: 'project.changes', payload: {after, limit: 128}});
  const connection = new AbortController();
  const disconnect = () => connection.abort();
  let timer: ReturnType<typeof setTimeout>;
  const activity = () => {clearTimeout(timer); timer = setTimeout(disconnect, 20000)};
  signal?.addEventListener('abort', disconnect, {once: true});
  if (signal?.aborted) disconnect();
  // System connectivity is advisory: the local host can remain reachable while
  // the browser reports offline. Use actual fetch failures and SSE activity.
  activity();
  try {
    const response = await sessionFetch(`/api/v1/projects/${projectId}/changes?after=${after}`, {signal: connection.signal,
      headers: {Accept: 'text/event-stream'}});
    if (!response.ok) await responseError(response);
    if (!response.headers.get('content-type')?.startsWith('text/event-stream') || !response.body)
      throw new Error('本机变化通道格式不符合约定');
    for await (const message of readSse(response.body, activity)) {
      if (!['changes', 'resync_required'].includes(message.event)) throw new Error('未知变化通知');
      const value = checked<SyncChangeBatch>('SyncChangeBatch', JSON.parse(message.data));
      const batch = validateBatch(value, projectId, value.after);
      if (message.event !== (batch.status === 'ok' ? 'changes' : 'resync_required') ||
          message.id !== null && message.id !== String(batch.cursor)) throw new Error('变化事件与游标不匹配');
      if (batch.status === 'ok' && batch.cursor <= after && batch.after < after) continue;
      if (batch.after !== after) throw new Error('变化通知游标不连续');
      yield batch;
      if (batch.status === 'resync_required') return;
      after = batch.cursor;
    }
  } finally {
    clearTimeout(timer!);
    signal?.removeEventListener('abort', disconnect);
    disconnect();
  }
}
