import type {RuntimeCapabilityCatalog, RuntimeHealthResponse, CommandsCommand, CommandsReceipt,
  CommandsOperationQuery, CommandsOperationResponse, RuntimeErrorResponse, FilesUploadKind, FilesUploadReceipt,
  HostSessionResponse, HostStopResponse} from '@opendirector/contracts';
import {checked} from './contracts';
import {invalidateQueries} from './queryCache';
import {hasWorkbenchConnection,sessionExpired} from './harmonyConnection';

let session: Promise<HostSessionResponse> | null = null;
let sessionGeneration=0;
export function clearSession(): void {sessionGeneration++;session = null;invalidateQueries();}

export async function sessionState(signal?: AbortSignal): Promise<HostSessionResponse> {
  const generation=sessionGeneration;
  session ??= fetch('/api/v1/session', {signal, credentials: 'same-origin'})
    .then(async response => {
      if (!response.ok) {if(response.status===401&&(!hasWorkbenchConnection()||generation===sessionGeneration))sessionExpired();throw new Error('本机会话未连接，请通过工作台启动入口重新打开。');}
      return checked<HostSessionResponse>('HostSessionResponse', await response.json());
    }).catch(error => {if(!hasWorkbenchConnection()||generation===sessionGeneration)clearSession();throw error});
  return session;
}

export async function sessionFetch(path: string, options: RequestInit = {}): Promise<Response> {
  const generation=sessionGeneration;
  const access = await sessionState(options.signal ?? undefined);
  const headers = new Headers(options.headers);
  if (options.method && !['GET', 'HEAD'].includes(options.method)) headers.set('X-OpenDirector-CSRF', access.csrfToken);
  const response = await fetch(path, {...options, headers, credentials: 'same-origin'});
  if (response.status === 401 && (!hasWorkbenchConnection()||generation===sessionGeneration)) {clearSession();sessionExpired();}
  return response;
}

async function read<T>(path: string, definition: string, signal?: AbortSignal): Promise<T> {
  const options = {signal, headers: {Accept: 'application/json'}};
  const response = path === '/api/v1/health' ? await fetch(path, options) : await sessionFetch(path, options);
  if (!response.ok) throw new Error('无法连接本地工作台，请确认本机程序已启动。');
  return checked<T>(definition, await response.json());
}

export function readHealth(signal?: AbortSignal): Promise<RuntimeHealthResponse> {
  return read('/api/v1/health', 'RuntimeHealthResponse', signal);
}

export function readCapabilities(signal?: AbortSignal): Promise<RuntimeCapabilityCatalog> {
  return read('/api/v1/capabilities', 'RuntimeCapabilityCatalog', signal);
}

export class ReceiptUnknownError extends Error {
  readonly request: CommandsCommand;
  readonly recovery = 'query_operation';
  constructor(request: CommandsCommand) {
    super('提交结果尚未确认，请核对原操作。');
    this.name = 'ReceiptUnknownError';
    this.request = request;
  }
}

export class SubmissionError extends Error {
  readonly code: string;
  readonly path: string;
  constructor(error: RuntimeErrorResponse) {
    super(error.message);
    this.name = 'SubmissionError';
    this.code = error.code;
    this.path = error.path;
  }
}

async function acknowledgeOperation(projectId: string, operationId: string): Promise<void> {
  try {
    await sessionFetch('/api/v1/operations/acknowledge', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({contractVersion: 1, projectId, operationId})});
  } catch { /* A known receipt stays known; deletion will ask to reconcile an outstanding acknowledgement. */ }
}

export async function submitCommand(command: CommandsCommand, signal?: AbortSignal): Promise<CommandsReceipt> {
  command = structuredClone(command);
  checked<CommandsCommand>('CommandsCommand', command);
  await sessionState(signal);
  let response: Response;
  try {
    response = await sessionFetch('/api/v1/commands', {method: 'POST', signal,
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify(command)});
  } catch {
    throw new ReceiptUnknownError(command);
  }
  if (response.status >= 500) throw new ReceiptUnknownError(command);
  if (!response.ok) {
    let error: RuntimeErrorResponse;
    try {
      error = checked<RuntimeErrorResponse>('RuntimeErrorResponse', await response.json());
    } catch {
      throw new ReceiptUnknownError(command);
    }
    throw new SubmissionError(error);
  }
  try {
    const receipt = checked<CommandsReceipt>('CommandsReceipt', await response.json());
    if (receipt.operationId !== command.operationId || receipt.command !== command.command ||
      command.projectId !== null && receipt.projectId !== command.projectId) throw new Error('回执身份不匹配');
    await acknowledgeOperation(receipt.projectId, receipt.operationId);
    return receipt;
  } catch {
    throw new ReceiptUnknownError(command);
  }
}

export async function getOperation(query: CommandsOperationQuery, signal?: AbortSignal): Promise<CommandsOperationResponse> {
  checked<CommandsOperationQuery>('CommandsOperationQuery', query);
  const response = await sessionFetch('/api/v1/query', {method: 'POST', signal,
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify(query)});
  if (!response.ok) throw new Error('无法核对操作，请保留原操作标识。');
  const result = checked<CommandsOperationResponse>('CommandsOperationResponse', await response.json());
  if (result.operationId !== query.payload.operationId ||
    query.projectId !== null && result.projectId !== query.projectId ||
    result.receipt !== null && (result.receipt.operationId !== result.operationId || result.receipt.projectId !== result.projectId))
    throw new Error('操作查询身份不匹配');
  if (result.projectId !== null) await acknowledgeOperation(result.projectId, result.operationId);
  return result;
}

export async function uploadFile(projectId: string, kind: FilesUploadKind, content: Blob, signal?: AbortSignal): Promise<FilesUploadReceipt> {
  checked<string>('CoreId', projectId);
  checked<FilesUploadKind>('FilesUploadKind', kind);
  const response = await sessionFetch(`/api/v1/projects/${projectId}/uploads?kind=${kind}`, {method: 'POST', signal,
    headers: {'Content-Type': 'application/octet-stream'}, body: content});
  if (!response.ok) throw new Error('素材暂存失败，请检查文件内容和大小。');
  const upload = checked<FilesUploadReceipt>('FilesUploadReceipt', await response.json());
  if (upload.projectId !== projectId || upload.kind !== kind) throw new Error('素材暂存响应身份不匹配');
  return upload;
}

export function assetContentUrl(projectId: string, assetId: string): string {
  checked<string>('CoreId', projectId);
  checked<string>('CoreId', assetId);
  return `/api/v1/projects/${projectId}/assets/${assetId}/content`;
}
export function assetThumbnailUrl(projectId:string,assetId:string):string {
  return assetContentUrl(projectId,assetId).replace(/content$/,'thumbnail');
}

export async function stopHost(): Promise<HostStopResponse> {
  const response = await sessionFetch('/api/v1/host/stop', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({contractVersion: 1})});
  if (!response.ok) throw new Error('退出尚未确认，请检查工作台状态。');
  clearSession();
  return checked<HostStopResponse>('HostStopResponse', await response.json());
}
