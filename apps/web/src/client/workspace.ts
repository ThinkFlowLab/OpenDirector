import type {CommandsCommand, CommandsReceipt, CoreProject, HostWorkspaceInfo, HostWorkspaceEntered, RecycleList, RecycleDeleteCheck, RecycleEntry,
  ProjectProjectState, RuntimeErrorResponse} from '@opendirector/contracts';
import {checked} from './contracts';
import {getOperation, ReceiptUnknownError, sessionFetch, SubmissionError, submitCommand} from './local';
import {ProjectSyncClient, type SyncStatus} from './sync';
import {previewNodeDelete} from './canvas';
import {EditorLifecycle,type EditorGuard} from '../workbench/editorRegistry';
import {LayoutQueue} from './layoutQueue';
import {CanvasIntents} from './canvasIntents';
import {rejectedTimelineAddition} from './timelineRejections';
import {queryScope} from './queryCache';
import {canvasQuery} from './canvas';
import type {CanvasHistoryStatusResponse} from '@opendirector/contracts';

async function workspaceResponse<T>(response: Response, definition: string): Promise<T> {
  if (!response.ok) throw new SubmissionError(checked<RuntimeErrorResponse>('RuntimeErrorResponse', await response.json()));
  return checked<T>(definition, await response.json());
}
export async function readWorkspace(signal?: AbortSignal): Promise<HostWorkspaceInfo> {
  return workspaceResponse(await sessionFetch('/api/v1/workspace', {signal}), 'HostWorkspaceInfo');
}
export async function readRecycle(signal?: AbortSignal): Promise<RecycleList> {
  return workspaceResponse(await sessionFetch('/api/v1/projects/trash',{signal}),'RecycleList');
}
export async function checkProjectDelete(projectId:string,signal?:AbortSignal):Promise<RecycleDeleteCheck> {
  checked('CoreId',projectId);
  const value=await workspaceResponse<RecycleDeleteCheck>(await sessionFetch(`/api/v1/projects/${projectId}/delete-check`,{signal}),'RecycleDeleteCheck');
  if(value.projectId!==projectId || value.project.id!==projectId) throw new Error('删除检查的画布身份不匹配');
  return value;
}
export async function enterWorkspace(projectId: string | null, signal?: AbortSignal): Promise<HostWorkspaceEntered> {
  const input = {contractVersion: 1, projectId};
  checked('HostWorkspaceEnterInput', input);
  let value: HostWorkspaceEntered | null = null;
  for (let attempt = 0; ; attempt++) {
    try {
      value = await workspaceResponse<HostWorkspaceEntered>(await sessionFetch('/api/v1/workspace/enter', {
        method: 'POST', signal, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(input)}), 'HostWorkspaceEntered');
      break;
    } catch (error) {
      if (!(error instanceof SubmissionError) || !['HOST_RECOVERING', 'HOST_STARTING', 'PROJECT_BUSY'].includes(error.code) || attempt >= 4) throw error;
      await new Promise<void>((resolve, reject) => {
        const abort = () => {clearTimeout(timer); reject(new DOMException('Aborted', 'AbortError'))};
        const timer = setTimeout(() => {signal?.removeEventListener('abort', abort); resolve()}, Math.min(100 * 2 ** attempt, 800));
        signal?.addEventListener('abort', abort, {once: true});
        if (signal?.aborted) abort();
      });
    }
  }
  if (value.state && (value.workspace.projectId !== value.state.project.id || projectId !== null && value.state.project.id !== projectId))
    throw new Error('画布响应身份不匹配');
  return value;
}

/** A local entry choice changes device presentation only, never project content. */
export async function completeProjectStart(projectId:string):Promise<HostWorkspaceInfo>{
  checked('HostWorkspaceStartCompleteInput',{contractVersion:1,projectId});
  return workspaceResponse(await sessionFetch('/api/v1/workspace/start/complete',{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({contractVersion:1,projectId})
  }),'HostWorkspaceInfo');
}

export interface WorkspaceView {
  readonly workspace: HostWorkspaceInfo | null;
  readonly snapshot: ProjectProjectState | null;
  readonly historyWorking?:boolean;
  readonly editorHistoryRevision?:number;
  readonly switching: boolean;
  readonly saving: boolean;
  readonly syncStatus: SyncStatus;
  readonly error: string;
  readonly errorCode: string;
  readonly pending: CommandsCommand | null;
  readonly operationId: string | null;
  readonly layoutSaving?: boolean;
  readonly layoutRevision?: number;
  readonly layoutPending?:boolean;
  readonly intentRevision?:number;
  readonly intentPending?:boolean;
  readonly intentWorking?:boolean;
  readonly intentBlocked?:boolean;
  readonly intentReason?:string;
}
const messages: Record<string, string> = {
  PROJECT_NOT_FOUND: '画布已不存在，当前画布保持不变。', PROJECT_BUSY: '画布正在使用，请稍后重试。',
  VERSION_CONFLICT: '名称已被其他入口修改。你的输入已保留，请更新编辑基线后再保存。',
  INVALID_PROJECT_NAME: '画布名称不能为空。', UNAUTHORIZED: '本机会话已失效，请从启动入口重新打开工作台。',
  PROJECT_TRASHED:'画布已移入回收区。', PROJECT_TASKS_ACTIVE:'画布仍有运行中或需要核对的任务，请处理后再删除。',
  PROJECT_PURGED:'工程已永久删除。',PROJECT_PURGING:'工程正在永久清理，无法恢复或提交旧操作。',
  PROJECT_RECEIPT_PENDING:'存在尚未核对的操作，请先核对后再删除。', PROJECT_PUBLICATION_PENDING:'存在待登记素材，请先完成恢复。',
  TRASH_ENTRY_UNAVAILABLE:'回收记录已变化，请重新读取。', PROJECT_ALREADY_EXISTS:'原画布身份已存在，未覆盖任何文件。',
  NODE_LOCKED:'节点或关联节点已锁定，请先解锁。', IMPACT_CHANGED:'节点已变化，本次未删除，请重试。',
};
type RedoGuard={branch:number;redoAnchor:string|null;allowed:Array<{id:string;count:number}>;predecessors:string[]};

/** One client selection. Changing it never closes project resources or cancels background jobs. */
export class WorkspaceController {
  private value: WorkspaceView = {workspace: null, snapshot: null, switching: false, saving: false,
    syncStatus: 'stopped', error: '', errorCode: '', pending: null, operationId:null};
  private listeners = new Set<() => void>();
  private receiptListeners=new Set<(receipt:CommandsReceipt,command:CommandsCommand)=>void>();
  private selection: AbortController | null = null;
  private generation = 0;
  private pendingKey = '';
  private disconnected = true;
  private editorLifecycle=new EditorLifecycle();
  private layouts:LayoutQueue|null=null;
  intents:CanvasIntents|null=null;
  private preparingIntent=false;
  get preparingCanvasIntent(){return this.preparingIntent}
  private historyHolding=false;
  private intentActionOrder=0;
  private historyWaiters:Array<()=>void>=[];
  private historyEpoch=0;
  private editorActions=new Map<string,{summary:string;order:number}>();
  get editorHistory(){return [...this.editorActions.values()].sort((a,b)=>a.order-b.order).at(-1)??null}
  updateEditorAction(key:string,summary:string|null,projectId:string){
    if(this.value.snapshot?.project.id!==projectId||this.editorActions.get(key)?.summary===summary||!summary&&!this.editorActions.has(key))return;
    if(summary)this.editorActions.set(key,{summary,order:Date.now()});else this.editorActions.delete(key);
    this.publish({editorHistoryRevision:(this.value.editorHistoryRevision??0)+1});
  }
  private referenceInsertion:((id:string)=>import('@opendirector/contracts').CommandsPromptInsertion|undefined)|null=null;
  private referencePreparation:((command:CommandsCommand)=>Promise<CommandsCommand|null>)|null=null;
  setReferencePreparation(prepare:(command:CommandsCommand)=>Promise<CommandsCommand|null>){
    this.referencePreparation=prepare;return()=>{if(this.referencePreparation===prepare)this.referencePreparation=null};
  }
  setReferenceInsertion(provider:(id:string)=>import('@opendirector/contracts').CommandsPromptInsertion|undefined){
    this.referenceInsertion=provider;return()=>{if(this.referenceInsertion===provider)this.referenceInsertion=null};
  }
  private decorateReference(command:CommandsCommand):CommandsCommand{
    const id=command.command==='reference.add'?command.payload.targetNodeId:command.command==='node.create_connected'&&command.payload.direction==='upstream'?command.payload.anchorNodeId:null;
    if(!id||!this.referenceInsertion)return command;
    const insertion=this.referenceInsertion(id);
    return insertion?{...command,payload:{...command.payload,promptInsertion:insertion}} as CommandsCommand:command;
  }
  private layoutBridges=new Map<string,Map<number,number>>();
  async flushLayout(){return await this.layouts?.flush()??true}
  layoutState(state:ProjectProjectState){return this.layouts?.project(state)??state}
  enqueueLayout(state:ProjectProjectState,payload:Extract<CommandsCommand,{command:'canvas.layout'}>['payload']){
    if(state.project.id===this.value.snapshot?.project.id){this.intents?.clearRedo();this.layouts?.enqueue(state,payload);}
  }
  private get redoGuardKey(){return this.value.workspace&&this.value.snapshot?`opendirector:local-redo:${this.value.workspace.projectsRoot}:${this.value.snapshot.project.id}`:''}
  private rawLocalRedo(){
    const l=this.layouts?.localRedo,i=this.intents?.localRedo;
    return l||i?(l?.undoneAt??0)>(i?.order??0)?{kind:'layout' as const,stamp:l!.undoneAt!}:{kind:'intent' as const,stamp:i!.order}:null;
  }
  private readRedoGuards():Record<string,RedoGuard>{
    const raw=localStorage.getItem(this.redoGuardKey);if(!raw)return {};
    const value=JSON.parse(raw);
    if(!value||typeof value!=='object'||Array.isArray(value))throw Error();
    for(const g of Object.values(value) as RedoGuard[]){
      if(!Number.isSafeInteger(g.branch)||!Array.isArray(g.allowed)||!Array.isArray(g.predecessors)||g.redoAnchor!==null&&typeof g.redoAnchor!=='string')throw Error();
      for(const id of g.predecessors)checked('CoreId',id);
      for(const a of g.allowed){checked('CoreId',a.id);if(!Number.isSafeInteger(a.count)||a.count<1)throw Error()}
    }
    return value;
  }
  private saveRedoGuard(){
    const local=this.rawLocalRedo();if(!local||!this.redoGuardKey||!this.value.snapshot)return;
    const commands=[this.layouts?.command,this.intents?.command].filter((c):c is CommandsCommand=>!!c);
    const allowed=commands.map(c=>({id:c.operationId,count:c.command==='canvas.layout'?(c.payload.gestures?.length??1):1}));
    const inFlight=new Set(commands.flatMap(c=>c.command==='canvas.layout'?c.payload.gestures?.map(g=>g.id)??[]:[c.operationId]));
    const predecessors=[...(this.layouts?.pendingActionIds??[]),...(this.intents?.pendingActionIds??[])].filter(id=>!inFlight.has(id));
    try{const guards=this.readRedoGuards(),h=this.value.snapshot.historyStates[0];
      guards[String(local.stamp)]={branch:h?.branchRevision??0,redoAnchor:h?.redoIds.at(-1)??null,allowed,predecessors};
      const retained=Object.fromEntries(Object.entries(guards).sort((a,b)=>Number(a[0])-Number(b[0])).slice(-100));
      localStorage.setItem(this.redoGuardKey,JSON.stringify(retained));
    }catch{this.publish({error:'重做依据无法保存到本机，请保持页面打开。',errorCode:'HISTORY_STORAGE_ERROR'})}
  }
  private allowLocalRedoRequest(command:CommandsCommand){
    if(!this.redoGuardKey||!this.rawLocalRedo())return;
    const replay=this.layouts?.isRedoCommand(command.operationId)||this.intents?.isRedoCommand(command.operationId);
    const actions=command.command==='canvas.layout'?command.payload.gestures?.map(g=>g.id)??[]:[command.operationId];
    try{const guards=this.readRedoGuards(),count=command.command==='canvas.layout'?(command.payload.gestures?.length??1):1;
      let changed=false;
      for(const g of Object.values(guards))if((replay||actions.length>0&&actions.every(id=>g.predecessors.includes(id)))&&!g.allowed.some(a=>a.id===command.operationId)){
        g.allowed.push({id:command.operationId,count});g.predecessors=g.predecessors.filter(id=>!actions.includes(id));changed=true;
      }
      if(changed)localStorage.setItem(this.redoGuardKey,JSON.stringify(guards));
    }catch{this.publish({error:'本机重做依据无法核对，原记录已保留。',errorCode:'HISTORY_STORAGE_ERROR'})}
  }
  private validateLocalRedo(state:ProjectProjectState){
    const local=this.rawLocalRedo();if(!local)return true;
    try{
      const guards=this.readRedoGuards(),guard=guards[String(local.stamp)],h=state.historyStates[0];if(!guard)throw Error();
      if((h?.branchRevision??0)===guard.branch)return true;
      const valid=(g:typeof guard)=>{
        if((h?.branchRevision??0)===g.branch)return true;
        const own=g.allowed.find(a=>a.id===h?.lastActionOperationId);
        if(own&&h!.branchRevision-g.branch===own.count){g.branch=h!.branchRevision;g.allowed=g.allowed.filter(a=>a.id!==own.id);return true}
        return false;
      };
      if(valid(guard)){
        for(const [stamp,g] of Object.entries(guards))if(stamp!==String(local.stamp))valid(g);
        localStorage.setItem(this.redoGuardKey,JSON.stringify(guards));return true;
      }
      this.layouts?.clearRedo();this.intents?.clearRedo();localStorage.removeItem(this.redoGuardKey);return false;
    }catch{this.publish({error:'本机重做依据无法核对，未覆盖恢复记录。',errorCode:'HISTORY_STORAGE_ERROR'});return false}
  }
  get localHistory(){
    const entries=[this.layouts?.latestAction,this.intents?.latestAction].filter((v):v is NonNullable<typeof v>=>!!v).sort((a,b)=>a.order-b.order);
    const local=this.rawLocalRedo();let redo=local?.kind??null;
    if(local){try{const guard=this.readRedoGuards()[String(local.stamp)],top=this.value.snapshot?.historyStates[0]?.redoIds.at(-1)??null;
      if(!guard||top&&top!==guard.redoAnchor)redo=null;
    }catch{redo=null}}
    return {undo:entries.at(-1)??null,redo,redoSummary:redo==='layout'&&this.layouts?.localRedo?this.layouts.gestureSummary(this.layouts.localRedo):this.intents?.redoSummary??'未提交的操作'};
  }
  readHistoryStatus(signal?:AbortSignal){
    const pid=this.value.snapshot?.project.id;if(!pid)return Promise.reject(Error('当前没有画布。'));
    return canvasQuery<CanvasHistoryStatusResponse>(pid,'history.status',{},'CanvasHistoryStatusResponse',signal);
  }
  private waitHistory(){return this.historyHolding?new Promise<void>(resolve=>this.historyWaiters.push(resolve)):Promise.resolve()}
  private intentHistoryChanged(){
    const latest=this.intents?.latestAction;
    if(latest&&latest.order>this.intentActionOrder){this.intentActionOrder=latest.order;this.layouts?.clearRedo()}
    this.publish({intentRevision:(this.value.intentRevision??0)+1,intentPending:this.intents?.pending??false,
      intentWorking:this.intents?.working??false,intentBlocked:this.intents?.paused??false,intentReason:this.intents?.reason??''});
  }
  async changeHistory(direction:'undo'|'redo',expectedActionId?:string|null){
    if(this.value.historyWorking||this.value.switching||this.disconnected)return false;
    const generation=this.generation,pid=this.value.snapshot?.project.id;if(!pid)return false;
    const epoch=++this.historyEpoch,editing=this.editorHistory;
    if(direction==='redo'&&editing)return false;
    this.publish({historyWorking:true,error:'',errorCode:''});let releaseLayout:(()=>void)|undefined,releaseIntents:(()=>void)|undefined;
    try{
      if(!await this.prepareConfiguration()||!await this.prepareContent(['canvas.layout','canvas.intents']))return false;
      if(generation!==this.generation||this.disconnected)return false;
      this.historyHolding=true;releaseLayout=this.layouts?.hold();releaseIntents=this.intents?.hold();
      const target=this.localHistory.undo;
      if(direction==='undo'&&!editing&&target&&expectedActionId!==undefined&&target.id!==expectedActionId){
        this.publish({error:'下一步操作已变化，本次未执行，请核对按钮提示后重试。',errorCode:'HISTORY_CHANGED'});return false;
      }
      if(direction==='undo'&&target?.queued){
        const canceled=this.layouts?.cancelAction(target.id)||this.intents?.cancelAction(target.id);
        if(canceled){this.saveRedoGuard();return true;}
      }
      if(direction==='redo'&&this.localHistory.redo){
        if(this.layouts?.pending||this.intents?.pending)return false;
        await this.sync.refresh();
        if(!this.value.snapshot||!this.validateLocalRedo(this.value.snapshot)||!this.localHistory.redo)return false;
        return this.localHistory.redo==='layout'?!!this.layouts?.redoLocal():!!this.intents?.redoLocal();
      }
      // Already built/sent requests keep their identity and may finish; newer
      // intentions are held without disabling normal canvas gestures.
      await Promise.resolve();await Promise.resolve();
      if(this.value.saving)await new Promise<void>(resolve=>{const off=this.subscribe(()=>{if(!this.value.saving||this.disconnected||generation!==this.generation){off();resolve()}})});
      if(this.value.pending&&!await this.reconcile())return false;
      if(this.layouts?.command||this.intents?.command){
        await new Promise<void>(resolve=>{const off=this.subscribe(()=>{if(!this.value.saving&&(!this.layouts?.command&&!this.intents?.command||!!this.value.pending)||generation!==this.generation||this.disconnected){off();resolve()}})});
        if(this.value.pending&&!await this.reconcile())return false;
      }
      if(generation!==this.generation||this.disconnected)return false;
      const h=await this.readHistoryStatus();const control=h[direction];
      if(!editing&&expectedActionId!==undefined&&control.actionId!==expectedActionId){this.publish({error:'下一步操作已变化，本次未执行，请核对按钮提示后重试。',errorCode:'HISTORY_CHANGED'});return false}
      if(direction==='undo'&&target&&control.actionId!==target.id){this.publish({error:'操作顺序已变化，本次未撤销，请核对按钮提示后重试。',errorCode:'HISTORY_CHANGED'});return false}
      if(!control.actionId||!control.available){if(control.reason)this.publish({error:control.reason,errorCode:'HISTORY_BARRIER'});return false}
      const before=this.value.snapshot!;const ids=new Set(control.nodeIds);
      const expectedVersions:CommandsCommand['expectedVersions']=[...before.nodes.filter(n=>ids.has(n.id)).map(n=>({objectType:'node' as const,id:n.id,revision:n.revision})),
        ...before.generationSpecs.filter(g=>ids.has(g.ownerNodeId)).map(g=>({objectType:'generation_spec' as const,id:g.id,revision:g.revision}))];
      const command:CommandsCommand={contractVersion:1,projectId:pid,operationId:crypto.randomUUID(),command:direction==='undo'?'history.undo':'history.redo',expectedVersions,
        payload:{historyRevision:h.revision,actionId:control.actionId}};
      this.publish({saving:true});
      try{
        const receipt=await this.perform(command);
        if(receipt&&this.value.snapshot&&generation===this.generation)this.layouts?.rebaseHistory(before,this.value.snapshot);
        return !!receipt;
      }finally{if(generation===this.generation)this.publish({saving:false})}
    }catch(error){if(generation===this.generation)this.fail(error);return false}
    finally{
      releaseLayout?.();releaseIntents?.();
      if(epoch===this.historyEpoch){this.historyHolding=false;this.historyWaiters.splice(0).forEach(resolve=>resolve());if(generation===this.generation)this.publish({historyWorking:false});}
    }
  }
  async retryLayout(){this.clearError();return this.layouts?.retry()}
  discardLayout(){this.layouts?.discard();this.clearError()}
  setEditorGuard(operationKey:string,guard:EditorGuard){return this.editorLifecycle.register(operationKey,guard)}
  async prepareEditor(operationKey:string){return this.editorLifecycle.prepare({only:[operationKey]})}
  setContentGuard(guard:()=>Promise<boolean>){return this.setEditorGuard('node.save_text',guard)}
  setConfigurationGuard(guard:()=>Promise<boolean|void>){return this.setEditorGuard('generation.save',guard)}
  private async prepareConfiguration(){return this.editorLifecycle.prepare({only:['generation.save']})}
  async prepareViewChange(){return await this.prepareConfiguration()&&await this.prepareContent()}
  async prepareContent(except:string[]=[]):Promise<boolean>{return this.editorLifecycle.prepare({except:['generation.save',...except]})}
  private catalogTimer: ReturnType<typeof setTimeout> | null = null;
  readonly sync = new ProjectSyncClient();
  constructor() {
    this.sync.subscribeChanges(change=>this.intents?.observe(change));
    this.editorLifecycle.register('canvas.intents',async()=>await this.intents?.flush()??true);
    this.editorLifecycle.register('canvas.layout',async()=>await this.layouts?.flush()??true);
    this.sync.subscribe(() => {
      const state = this.sync.getState();
      if (state.projectId !== this.value.snapshot?.project.id) return;
      if(state.snapshot)this.validateLocalRedo(state.snapshot);
      this.publish({syncStatus: state.status, ...(state.snapshot ? {snapshot: state.snapshot} : {})});
      if (state.error && !this.value.error) this.publish({error: state.error, errorCode: 'SYNC_DISCONNECTED'});
      if(state.status==='error'&&!this.value.saving&&!this.value.pending) void this.refreshList(true);
      if (state.status === 'connected' && this.value.errorCode === 'SYNC_DISCONNECTED') this.clearError();
    });
  }
  getState = (): WorkspaceView => this.value;
  subscribe = (listener: () => void): (() => void) => {this.listeners.add(listener); return () => {this.listeners.delete(listener)}};
  subscribeReceipts=(listener:(receipt:CommandsReceipt,command:CommandsCommand)=>void)=>{
    this.receiptListeners.add(listener);return ()=>{this.receiptListeners.delete(listener)};
  };
  private publish(patch: Partial<WorkspaceView>): void {
    this.value = Object.freeze({...this.value, ...patch});
    for (const listener of this.listeners) listener();
  }
  clearError = (): void => this.publish({error: '', errorCode: ''});
  private fail(error: unknown): void {
    const code = error instanceof SubmissionError ? error.code : '';
    this.publish({error: messages[code] ?? (error instanceof Error ? error.message : '画布操作失败，请重试。'), errorCode: code});
  }
  async disconnect(): Promise<void> {
    if(this.catalogTimer)clearTimeout(this.catalogTimer);
    this.catalogTimer=null;
    this.disconnected = true;
    this.layouts?.detach();
    this.intents?.detach();
    ++this.generation; this.selection?.abort(); this.selection = null;
    this.publish({switching: false}); await this.sync.stop();
  }
  async initialize(): Promise<void> {
    this.disconnected=false;
    await this.activate(this.value.snapshot?.project.id??null);
    this.scheduleCatalog();
  }
  private scheduleCatalog():void {
    if(this.catalogTimer)clearTimeout(this.catalogTimer);
    if(this.disconnected)return;
    this.catalogTimer=setTimeout(async()=>{if(typeof document==='undefined'||!document.hidden)await this.refreshList(true);this.scheduleCatalog()},15000);
  }
  async select(projectId: string): Promise<boolean> {
    await this.prepareConfiguration();
    if(!await this.prepareContent())return false;
    if (this.value.switching || this.value.saving || this.value.pending) return false;
    return this.activate(projectId);
  }
  private async activate(projectId: string | null): Promise<boolean> {
    this.layouts?.detach();
    const previousIntents=this.intents;
    const generation = ++this.generation;
    this.selection?.abort();
    const controller = this.selection = new AbortController();
    ++this.historyEpoch;this.historyHolding=false;this.historyWaiters.splice(0).forEach(resolve=>resolve());
    this.editorActions.clear();
    this.publish({historyWorking:false,switching: true, error: '', errorCode: '', operationId:null});
    try {
      const result = await enterWorkspace(projectId, controller.signal);
      if (controller.signal.aborted || generation !== this.generation) return false;
      previousIntents?.detach();this.intents=null;
      this.publish({intentPending:false,intentWorking:false,intentBlocked:false,intentReason:''});
      this.publish({workspace: result.workspace, snapshot: result.state, syncStatus: 'connecting',saving:false,layoutSaving:false});
      queryScope(result.workspace.projectsRoot);
      this.layouts=null;this.publish({layoutPending:false});
      this.layoutBridges.clear();
      if(result.state&&typeof localStorage!=='undefined'){
        const pid=result.state.project.id;
        this.layouts=new LayoutQueue(`opendirector:layout:v1:${result.workspace.projectsRoot}:${pid}`,()=>this.value.snapshot,
          command=>this.sendLayout(command),()=>this.publish({layoutRevision:(this.value.layoutRevision??0)+1,layoutPending:this.layouts?.pending??false}),
          ()=>!!this.value.pending,message=>this.publish({error:message,errorCode:'LAYOUT_CONFLICT'}),localStorage,
          ()=>this.prepareContent(['canvas.layout','canvas.intents']));
        this.publish({layoutPending:this.layouts.pending});
        if(this.layouts.blocked&&this.value.errorCode!=='LAYOUT_CONFLICT')this.publish({error:'存在未完成布局，请核对或重新应用。',errorCode:'LAYOUT_CONFLICT'});
        this.intents=new CanvasIntents(`opendirector:canvas-intents:v1:${result.workspace.projectsRoot}:${pid}`,()=>this.value.snapshot,
          command=>this.mutateCanvas(command,true),()=>this.intentHistoryChanged(),
          ()=>!!this.value.pending&&this.value.pending.operationId===this.intents?.command?.operationId,(message,errorCode='CANVAS_INTENT_RECOVERY')=>this.publish({error:message,errorCode}),localStorage,()=>this.prepareIntent(),(state,nodeId,position,steps)=>{
            if(steps?.length){for(const step of steps){const before={...state,nodes:state.nodes.map(n=>n.id===nodeId?{...n,presentation:{...n.presentation,...step.before}}:n)};
              this.layouts?.enqueue(before,{nodes:[{nodeId,...step.after}],groups:[]},{id:step.id,order:step.order,undoneAt:step.undoneAt,nodes:[{nodeId,before:step.before,after:step.after}],groups:[]});}}
            else this.enqueueLayout(state,{nodes:[{nodeId,...position}],groups:[]});},command=>this.decorateReference(command));
        this.publish({intentPending:this.intents.pending,intentBlocked:this.intents.paused,intentWorking:false,intentReason:this.intents.reason});
        if(this.intents.paused)this.publish({error:this.intents.reason,errorCode:'CANVAS_INTENT_RECOVERY'});
      }
      this.pendingKey = 'opendirector:pending-project:v1:' + result.workspace.projectsRoot;
      if (!this.value.pending) {
        try {
          const raw = sessionStorage.getItem(this.pendingKey);
          if (raw) {
          const pending = checked<CommandsCommand>('CommandsCommand', JSON.parse(raw));
          this.publish({pending, error: '上次操作的结果尚未确认，请先核对原操作。', errorCode: 'RECEIPT_UNKNOWN'});
          }
        } catch {this.publish({error: '无法读取待核对操作记录，原记录已保留。', errorCode: 'PENDING_STORAGE_ERROR'})}
      }
      if(!this.value.pending&&this.layouts?.command){
        this.remember(this.layouts.command);this.publish({error:'上次布局提交结果待核对。',errorCode:'RECEIPT_UNKNOWN'});
      }
      if(!this.value.pending&&this.intents?.command){this.remember(this.intents.command);this.publish({error:'上次创建或连线结果待核对。',errorCode:'RECEIPT_UNKNOWN'})}
      if (result.state) this.sync.start(result.state.project.id,result.state);
      else {await this.sync.stop(); this.publish({syncStatus: 'error'})}
      return true;
    } catch (error) {
      if (!controller.signal.aborted && generation === this.generation) this.fail(error);
      return false;
    } finally {
      if (generation === this.generation) this.publish({switching: false});
    }
  }
  async refreshList(silent=false): Promise<void> {
    const generation=this.generation;
    try {
      const info=await readWorkspace();
      if(this.disconnected||generation!==this.generation)return;
      this.publish({workspace:info});
      if(this.value.snapshot&&!info.projects.some(p=>p.id===this.value.snapshot!.project.id)&&
        !this.value.saving&&!this.value.pending&&!this.value.switching) await this.activate(null);
    } catch (error) {if(!silent)this.fail(error)}
  }
  private remember(command: CommandsCommand | null): void {
    this.publish({pending: command});
    if (!this.pendingKey) return;
    try {
      if (command) sessionStorage.setItem(this.pendingKey, JSON.stringify(command));
      else sessionStorage.removeItem(this.pendingKey);
    } catch { /* The in-memory original request remains available for reconciliation. */ }
  }
  private async finish(command: CommandsCommand, receipt: CommandsReceipt): Promise<boolean> {
    this.remember(null);
    this.intents?.acknowledge(receipt,command);
    if (receipt.outcome === 'rejected') {
      const code = receipt.error?.code ?? 'REJECTED';
      const message=command.command==='assets.delete'&&code==='IMPACT_CHANGED'?'素材使用关系或占用已变化，请重新检查删除影响。':command.command==='nodes.delete'&&['VERSION_CONFLICT','NOT_FOUND','IMPACT_CHANGED'].includes(code)
        ?'节点已变化，本次未删除，请重试。':code==='VERSION_CONFLICT'&&command.command!=='project.rename'
        ?'画布内容已变化，请重新读取后再操作。':messages[code] ?? receipt.error?.message ?? '操作被拒绝。';
      this.publish({error:message,errorCode:this.intents?.owns(command.operationId)&&!rejectedTimelineAddition(command,receipt)?'CANVAS_INTENT_RECOVERY':code});
      if (code === 'VERSION_CONFLICT') await this.sync.refresh().catch(() => {});
      return false;
    }
    for(const listener of this.receiptListeners){
      try{listener(receipt,command)}catch{ /* Presentation failures cannot change a known receipt. */ }
    }
    if(command.command==='canvas.layout'||command.command.startsWith('history.'))for(const change of receipt.changes){
      const old=command.expectedVersions.find(v=>v.id===change.id&&v.objectType===change.objectType);
      if(old&&change.revision!==null){
        const key=change.objectType+':'+change.id,versions=this.layoutBridges.get(key)??new Map<number,number>();
        versions.set(old.revision,change.revision);if(versions.size>100)versions.delete(versions.keys().next().value!);
        this.layoutBridges.set(key,versions);
      }
    }
    if (this.disconnected) return true;
    if (command.command === 'project.create') {
      const selected = await this.activate(receipt.projectId);
      if (!selected) this.publish({error: '画布已创建，暂时无法切换，请从列表重试。', errorCode: 'SELECT_FAILED'});
    } else if(command.command==='project.trash') {
      if(this.value.snapshot?.project.id===command.projectId)await this.activate(null);
    } else if(command.command==='project.restore') {
      if(!this.value.snapshot)await this.activate(null);
    } else {
      await this.sync.refresh(receipt.changeCursor).catch(() => this.publish({error: '操作已保存，暂未同步，请重新连接。', errorCode: 'SYNC_DISCONNECTED'}));
    }
    if(command.command.startsWith('project.'))await this.refreshList();
    return true;
  }
  private async execute(command: CommandsCommand): Promise<boolean> {
    return (await this.perform(command)) !== null;
  }
  private async perform(command: CommandsCommand): Promise<CommandsReceipt|null> {
    const generation=this.generation;
    command=structuredClone(command);
    this.allowLocalRedoRequest(command);
    this.publish({operationId:command.operationId});
    this.remember(command);
    try {
      const receipt=await submitCommand(command);
      if(this.disconnected||generation!==this.generation)return null;
      return await this.finish(command,receipt)?receipt:null;
    }
    catch (error) {
      if(this.disconnected||generation!==this.generation)return null;
      if (error instanceof ReceiptUnknownError) {
        this.remember(error.request);
        this.publish({error: '操作结果尚未确认，请核对原操作；重试将沿用原请求。', errorCode: 'RECEIPT_UNKNOWN'});
      } else {this.remember(null);
        if(this.intents?.owns(command.operationId))this.publish({error:error instanceof Error?error.message:'创建或连线失败。',errorCode:'CANVAS_INTENT_RECOVERY'});
        else this.fail(error)}
      return null;
    }
  }
  /** Canvas, CLI and Agent submit the same public command contract. Never rebase a gesture silently. */
  async mutateCanvas(command:CommandsCommand,intent=false):Promise<CommandsReceipt|null> {
    const generation=this.generation;
    if(!intent)await this.waitHistory();
    if(!intent&&this.referencePreparation&&['reference.add','reference.remove'].includes(command.command)){
      const prepared=await this.referencePreparation(command);if(!prepared)return null;command=prepared;
    }
    // The generation sender saves and verifies its editor before constructing
    // creation.submit. Closing it here would hide both successful and rejected sends.
    if(!intent&&!command.command.startsWith('job.')&&!['creation.submit','generation.save','node.save_text','canvas.layout','node.create_connected','reference.add','reference.remove'].includes(command.command))
      await this.prepareConfiguration();
    if(!intent&&!command.command.startsWith('job.')&&!['node.save_text','generation.save'].includes(command.command)&&
      !await this.prepareContent([command.command,...(['reference.add','reference.remove'].includes(command.command)?['motion.edit']:[]),...(intent||this.preparingIntent?['canvas.intents']:[])]))return null;
    if(generation!==this.generation||this.disconnected||this.value.switching||this.value.saving||this.value.pending||
      command.projectId!==this.value.snapshot?.project.id)return null;
    // Only acknowledged local presentation writes bridge a captured business command.
    // Foreign/content writes break this chain and retain the original CAS check.
    command=structuredClone(command);
    for(const version of command.expectedVersions){
      const versions=this.layoutBridges.get(version.objectType+':'+version.id),seen=new Set<number>();
      while(versions?.has(version.revision)&&!seen.has(version.revision)){
        seen.add(version.revision);version.revision=versions.get(version.revision)!;
      }
    }
    this.publish({saving:true,error:'',errorCode:''});
    try{return await this.perform(command)}finally{if(generation===this.generation)this.publish({saving:false})}
  }
  private async prepareIntent(){
    const generation=this.generation;
    if(this.value.saving)await new Promise<void>(resolve=>{const off=this.subscribe(()=>{if(!this.value.saving||this.disconnected||generation!==this.generation){off();resolve()}})});
    if(this.disconnected||generation!==this.generation||this.value.switching||this.value.pending)return false;
    this.preparingIntent=true;
    try{if(!await this.prepareConfiguration())return false;const ok=await this.prepareContent(['canvas.intents']);return ok&&!this.value.pending&&!this.value.saving&&generation===this.generation}
    finally{this.preparingIntent=false}
  }
  async continueCanvasIntents(){
    this.clearError();const ok=await this.intents?.resume();
    if(!ok&&this.intents?.paused)this.publish({error:this.intents.reason,errorCode:'CANVAS_INTENT_RECOVERY'});
    return ok;
  }
  discardCanvasIntents(){if(this.intents?.discard())this.clearError()}
  async deleteAssets(command:Extract<CommandsCommand,{command:'assets.delete'}>):Promise<CommandsReceipt|null>{
    await this.prepareConfiguration();
    if(!await this.prepareContent())return null;
    if(this.disconnected||this.value.switching||this.value.saving||this.value.pending)return null;
    checked('CommandsAssetsDeleteCommand',command);
    this.publish({saving:true,error:'',errorCode:''});
    try{return await this.perform(command)}finally{this.publish({saving:false})}
  }
  private async sendLayout(command:Extract<CommandsCommand,{command:'canvas.layout'}>){
    const generation=this.generation;
    if(this.value.saving)await new Promise<void>(resolve=>{const off=this.subscribe(()=>{if(!this.value.saving){off();resolve()}})});
    if(generation!==this.generation||this.disconnected||this.value.switching||this.value.pending||command.projectId!==this.value.snapshot?.project.id)return null;
    this.publish({saving:true,layoutSaving:true,error:'',errorCode:''});
    try{return await this.perform(command)}finally{if(generation===this.generation)this.publish({saving:false,layoutSaving:false})}
  }
  /** Reserve the workspace through staging and the one durable batch submission. */
  async importFiles(prepare:(projectId:string)=>Promise<CommandsCommand>):Promise<CommandsReceipt|null>{
    await this.prepareConfiguration();
    if(!await this.prepareContent())return null;
    const projectId=this.value.snapshot?.project.id;
    if(!projectId||this.disconnected||this.value.switching||this.value.saving||this.value.pending)return null;
    this.publish({saving:true,error:'',errorCode:''});
    try{
      const command=await prepare(projectId);
      if(command.command!=='nodes.import_files'||command.projectId!==projectId)throw new Error('导入请求工程不匹配。');
      return await this.perform(command);
    }finally{this.publish({saving:false})}
  }
  /** Keep selection and other writes blocked for both the read-only preflight and the deletion. */
  async deleteNodes(nodeIds:string[]):Promise<CommandsReceipt|null> {
    await this.prepareConfiguration();
    if(!await this.prepareContent())return null;
    const projectId=this.value.snapshot?.project.id;
    if(!projectId||!nodeIds.length||this.disconnected||this.value.switching||this.value.saving||this.value.pending)return null;
    const generation=this.generation;
    const operationId=crypto.randomUUID();
    this.publish({saving:true,error:'',errorCode:'',operationId});
    try{
      const {impact}=await previewNodeDelete(projectId,[...new Set(nodeIds)]);
      if(this.disconnected||generation!==this.generation||this.value.snapshot?.project.id!==projectId)return null;
      if(!impact.canDelete){this.publish({error:messages.NODE_LOCKED,errorCode:'NODE_LOCKED'});return null}
      return await this.perform({contractVersion:1,projectId,operationId,command:'nodes.delete',
        expectedVersions:impact.expectedVersions,payload:{nodeIds:impact.nodeIds as [string,...string[]],impactFingerprint:impact.impactFingerprint}});
    }catch(error){
      if(this.disconnected||generation!==this.generation)return null;
      if(error instanceof SubmissionError&&error.code==='NOT_FOUND')this.publish({error:'节点已变化，本次未删除，请重试。',errorCode:'NOT_FOUND'});
      else this.fail(error);
      return null;
    }finally{this.publish({saving:false})}
  }
  async create(): Promise<boolean> {
    await this.prepareConfiguration();
    if(!await this.prepareContent())return false;
    if (this.value.switching || this.value.saving || this.value.pending) return false;
    this.publish({saving: true, error: '', errorCode: ''});
    try {
      const info = await readWorkspace();
      const names = new Set(info.projects.map(project => project.name));
      let name = '未命名画布';
      for (let suffix = 2; names.has(name); suffix++) name = `未命名画布 (${suffix})`;
      return await this.execute({contractVersion: 1, projectId: null, operationId: crypto.randomUUID(),
        command: 'project.create', expectedVersions: [], payload: {name}});
    } catch (error) {this.fail(error); return false}
    finally {this.publish({saving: false})}
  }
  async rename(name: string, baseline: CoreProject): Promise<boolean> {
    await this.prepareConfiguration();
    if(!await this.prepareContent())return false;
    if (this.value.switching || this.value.saving || this.value.pending) return false;
    if (!name.trim()) {this.publish({error: messages.INVALID_PROJECT_NAME, errorCode: 'INVALID_PROJECT_NAME'}); return false}
    if (name === baseline.name) return true;
    this.publish({saving: true, error: '', errorCode: ''});
    try {
      return await this.execute({contractVersion: 1, projectId: baseline.id, operationId: crypto.randomUUID(),
        command: 'project.rename', expectedVersions: [{objectType: 'project', id: baseline.id, revision: baseline.revision}], payload: {name}});
    } finally {this.publish({saving: false})}
  }
  async trash(project:CoreProject):Promise<boolean> {
    return this.lifecycleCommand({contractVersion:1,projectId:project.id,operationId:crypto.randomUUID(),command:'project.trash',
      expectedVersions:[{objectType:'project',id:project.id,revision:project.revision}],payload:{}});
  }
  async restore(entry:RecycleEntry):Promise<boolean> {
    return this.lifecycleCommand({contractVersion:1,projectId:entry.project.id,operationId:crypto.randomUUID(),command:'project.restore',
      expectedVersions:[{objectType:'project',id:entry.project.id,revision:entry.project.revision}],payload:{trashId:entry.trashId}});
  }
  private async lifecycleCommand(command:CommandsCommand):Promise<boolean> {
    await this.prepareConfiguration();
    if(!await this.prepareContent())return false;
    if(this.value.saving||this.value.switching||this.value.pending)return false;
    this.publish({saving:true,error:'',errorCode:''});
    try{return await this.execute(command)}finally{this.publish({saving:false})}
  }
  async reconcile(retry = false): Promise<boolean> {
    const original = this.value.pending;
    if (!original || this.value.saving) return false;
    this.publish({saving: true, error: '', errorCode: ''});
    try {
      if (retry) {
        const receipt=await submitCommand(original);
        const known=await this.finish(original,receipt);
        if(original.command==='canvas.layout')this.layouts?.recovered(receipt);
        return known;
      }
      const result = await getOperation({contractVersion: 1, projectId: original.projectId,
        query: 'operation.get', payload: {operationId: original.operationId}});
      if (result.receipt) {
        const known=await this.finish(original,result.receipt);
        if(original.command==='canvas.layout')this.layouts?.recovered(result.receipt);
        return known;
      }
      this.publish({error: '暂未找到原回执，可以继续核对或按原请求重试。', errorCode: 'RECEIPT_NOT_FOUND'});
      return false;
    } catch (error) {this.fail(error); return false}
    finally {this.publish({saving: false})}
  }
  /** Restore a device-local original request after a reload, preserving its operation identity. */
  async recoverConfiguration(command:Extract<CommandsCommand,{command:'generation.save'}>,retry=false):Promise<boolean>{
    checked('CommandsGenerationSaveCommand',command);
    if(this.value.saving||command.projectId!==this.value.snapshot?.project.id||
      this.value.pending&&this.value.pending.operationId!==command.operationId)return false;
    if(!this.value.pending)this.remember(structuredClone(command));
    return this.reconcile(retry);
  }
}
