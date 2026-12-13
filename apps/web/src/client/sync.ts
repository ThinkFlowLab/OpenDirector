import type {ProjectProjectState, SyncChangeBatch,CommandsChangeSet} from '@opendirector/contracts';
import {checked} from './contracts';
import {readProject,readProjectDelta, watchProject} from './project';
import {SubmissionError} from './local';

export type SyncStatus = 'stopped' | 'loading' | 'connecting' | 'connected' | 'reconnecting' | 'resyncing' | 'error';
export interface SyncState {
  readonly projectId: string | null;
  readonly status: SyncStatus;
  readonly snapshot: ProjectProjectState | null;
  readonly error: string | null;
}
export interface ProjectTransport {
  snapshot(projectId: string, signal: AbortSignal): Promise<ProjectProjectState>;
  watch(projectId: string, after: number, signal: AbortSignal): AsyncIterable<SyncChangeBatch>;
  delta?(projectId:string,previous:ProjectProjectState,signal:AbortSignal):Promise<ProjectProjectState|null>;
}

function freeze<T>(value: T): T {
  if (value && typeof value === 'object'&&!Object.isFrozen(value)) {
    Object.freeze(value);
    for (const item of Object.values(value)) freeze(item);
  }
  return value;
}

function pause(delay: number, signal: AbortSignal): Promise<void> {
  return new Promise(resolve => {
    const finish = () => {clearTimeout(timer); signal.removeEventListener('abort', finish); resolve()};
    const timer = setTimeout(finish, delay);
    signal.addEventListener('abort', finish, {once: true});
    if (signal.aborted) finish();
  });
}

/** Shared read model for future React panels. No business writes or draft mutation. */
export class ProjectSyncClient {
  private value: SyncState = Object.freeze({projectId: null, status: 'stopped', snapshot: null, error: null});
  private listeners = new Set<() => void>();
  private changeListeners=new Set<(change:CommandsChangeSet)=>void>();
  subscribeChanges(listener:(change:CommandsChangeSet)=>void){this.changeListeners.add(listener);return ()=>{this.changeListeners.delete(listener)}}
  private controller: AbortController | null = null;
  private generation = 0;
  private task: Promise<void> = Promise.resolve();
  private loading:{generation:number;promise:Promise<void>}|null=null;
  constructor(private transport: ProjectTransport = {snapshot: readProject,delta:readProjectDelta, watch: watchProject}, private retryDelay = 500) {}

  getState = (): SyncState => this.value;
  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => {this.listeners.delete(listener)};
  };

  private publish(patch: Partial<SyncState>): void {
    this.value = Object.freeze({...this.value, ...patch});
    for (const listener of this.listeners) listener();
  }

  start(projectId: string,initial?:ProjectProjectState): void {
    checked('CoreId', projectId);
    this.controller?.abort();
    const generation = ++this.generation;
    const controller = this.controller = new AbortController();
    if(initial){checked('ProjectProjectState',initial);if(initial.project.id!==projectId)throw Error('初始工程身份不匹配')}
    this.publish({projectId, status: 'loading', snapshot: initial?freeze(structuredClone(initial)):null, error: null});
    this.task = this.run(projectId, generation, controller.signal,!!initial);
  }

  async stop(): Promise<void> {
    ++this.generation;
    this.controller?.abort();
    this.controller = null;
    this.publish({status: 'stopped'});
    await this.task;
  }

  async refresh(minimum?:number): Promise<void> {
    const {projectId} = this.value, controller = this.controller, generation = this.generation;
    if (!projectId || !controller) return;
    if(minimum!==undefined&&(this.value.snapshot?.changeCursor??-1)>=minimum)return;
    await this.load(projectId, generation, controller.signal,minimum??0);
  }

  private async load(projectId: string, generation: number, signal: AbortSignal, minimum = 0, reset = false): Promise<void> {
    if(this.loading?.generation===generation){
      await this.loading.promise;
      if(signal.aborted||generation!==this.generation||!reset&&(this.value.snapshot?.changeCursor??-1)>=minimum)return;
    }
    const promise=this.install(projectId,generation,signal,minimum,reset);
    this.loading={generation,promise};
    try{await promise}finally{if(this.loading?.promise===promise)this.loading=null}
  }
  private async install(projectId:string,generation:number,signal:AbortSignal,minimum:number,reset:boolean){
    const previous=this.value.snapshot;
    const delta=!reset&&previous&&this.transport.delta?await this.transport.delta(projectId,previous,signal):null;
    const state=delta??await this.transport.snapshot(projectId,signal);
    if (signal.aborted || generation !== this.generation) return;
    checked('ProjectProjectState', state);
    if (state.project.id !== projectId || state.changeCursor < minimum) throw new Error('工程快照身份或游标不匹配');
    if (!reset && state.changeCursor < (this.value.snapshot?.changeCursor ?? 0)) return;
    if(!reset&&this.value.snapshot&&state.changeCursor===this.value.snapshot.changeCursor)return;
    const next=structuredClone(state) as unknown as Record<string,unknown>,old=this.value.snapshot as unknown as Record<string,unknown>|null;
    if(old)for(const [name,rows] of Object.entries(next))if(Array.isArray(rows)&&Array.isArray(old[name])){
      const before=old[name] as {id:string;revision?:number}[],indexed=new Map(before.map(row=>[row.id,row]));
      const shared=rows.map(row=>{const prior=indexed.get(row.id);return prior&&JSON.stringify(prior)===JSON.stringify(row)?prior:row});
      next[name]=shared.length===before.length&&shared.every((row,i)=>row===before[i])?before:shared;
    }
    this.publish({snapshot: freeze(next as unknown as ProjectProjectState), error: null});
  }

  private async run(projectId: string, generation: number, signal: AbortSignal,initial=false): Promise<void> {
    let reload = !initial, failures = 0;
    while (!signal.aborted && generation === this.generation) {
      try {
        if (reload) await this.load(projectId, generation, signal, 0, true);
        if (signal.aborted || generation !== this.generation) return;
        reload = false;
        this.publish({status: 'connecting'});
        for await (const batch of this.transport.watch(projectId, this.value.snapshot!.changeCursor, signal)) {
          if (signal.aborted || generation !== this.generation) return;
          if (batch.projectId !== projectId) throw new Error('变化通知工程不匹配');
          for(const change of batch.changes)for(const listener of this.changeListeners)listener(change);
          if (batch.status === 'resync_required' || batch.after > this.value.snapshot!.changeCursor) {
            reload = true;
            this.publish({status: 'resyncing'});
            break;
          }
          if (batch.cursor > this.value.snapshot!.changeCursor) await this.load(projectId, generation, signal, batch.cursor);
          if (signal.aborted || generation !== this.generation) return;
          failures = 0;
          this.publish({status: 'connected', error: null});
        }
        if (signal.aborted || generation !== this.generation) return;
        if (reload) continue;
        throw new Error('变化连接已断开，正在重新连接。');
      } catch (error) {
        if (signal.aborted || generation !== this.generation) return;
        const terminal = error instanceof SubmissionError && ['UNAUTHORIZED', 'PROJECT_NOT_FOUND', 'PROJECT_TRASHED','PROJECT_PURGING','PROJECT_PURGED',
          'UNSUPPORTED_VERSION', 'UNSUPPORTED_STORAGE_VERSION', 'UNSUPPORTED_COLLECTION_VERSION'].includes(error.code);
        this.publish({status: terminal ? 'error' : 'reconnecting', error: error instanceof Error ? error.message : String(error)});
        if (terminal) return;
        // Retry the last successfully read cursor. No command is re-submitted here.
        await pause(Math.min(this.retryDelay * 2 ** Math.min(failures++, 4), 5000), signal);
        reload ||= this.value.snapshot === null;
      }
    }
  }
}
