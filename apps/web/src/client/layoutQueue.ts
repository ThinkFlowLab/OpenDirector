import type {CommandsCommand,CommandsReceipt,CoreNode,ProjectGroup,ProjectProjectState} from '@opendirector/contracts';
import {checked} from './contracts';
import {nextActionOrder} from './actionOrder';

type Gesture=NonNullable<Extract<CommandsCommand,{command:'canvas.layout'}>['payload']['gestures']>[number]&{order:number;undoneAt?:number};
type Command=Extract<CommandsCommand,{command:'canvas.layout'}>;
type Intent=({kind:'node';base:CoreNode;value:Command['payload']['nodes'][number]}|
  {kind:'group';base:ProjectGroup;value:Command['payload']['groups'][number];members:string})&{parents:ProjectGroup[]};
const equal=(a:unknown,b:unknown)=>JSON.stringify(a)===JSON.stringify(b);
function parents(state:ProjectProjectState,id:string|null):ProjectGroup[]{
  const found:ProjectGroup[]=[];
  while(id){const group=state.groups.find(g=>g.id===id);if(!group||found.some(g=>g.id===id))throw Error('分组层级已变化。');found.push(group);id=group.parentGroupId}
  return found;
}
const membership=(state:ProjectProjectState,id:string)=>JSON.stringify([
  state.groups.filter(g=>parents(state,g.parentGroupId).some(p=>p.id===id)).map(g=>[g.id,g.parentGroupId]).sort(),
  state.nodes.filter(n=>parents(state,n.presentation.groupId).some(p=>p.id===id)).map(n=>[n.id,n.presentation.groupId,n.locked]).sort()]);

/** Only unstarted layout intents coalesce. Sent commands retain their identity. */
export class LayoutQueue {
  private queued:Intent[]=[];
  private queuedGestures:Gesture[]=[];
  private flightGestures:Gesture[]=[];
  private redoGestures:Gesture[]=[];
  private holdCount=0;
  private holdWaiters:Array<()=>void>=[];
  private flight:Intent[]=[];
  private running:Promise<boolean>|null=null;
  private paused=false;
  private detached=false;
  private invalid=false;
  command:Command|null=null;
  constructor(readonly key:string,private read:()=>ProjectProjectState|null,
    private send:(command:Command)=>Promise<CommandsReceipt|null>,private changed:()=>void,
    private uncertain:()=>boolean,private error:(message:string)=>void,
    private storage:Pick<Storage,'getItem'|'setItem'|'removeItem'>=localStorage,
    private prepare:()=>Promise<boolean>=async()=>true){
    try{
      const raw=this.storage.getItem(key);if(!raw)return;
      const value=JSON.parse(raw);
      if(value.version!==2||!Array.isArray(value.queued)||!Array.isArray(value.flight)||!Array.isArray(value.queuedGestures)||!Array.isArray(value.flightGestures)||!Array.isArray(value.redoGestures))throw Error();
      for(const g of [...value.queuedGestures,...value.flightGestures,...value.redoGestures]){checked('CommandsHistoryGesture',(({order,undoneAt,...rest})=>rest)(g));if(!Number.isSafeInteger(g.order)||g.undoneAt!==undefined&&!Number.isSafeInteger(g.undoneAt))throw Error()}
      const ids=[...value.queuedGestures,...value.flightGestures,...value.redoGestures].map((g:Gesture)=>g.id);
      if(new Set(ids).size!==ids.length)throw Error();
      this.queuedGestures=value.queuedGestures;this.flightGestures=value.flightGestures;this.redoGestures=value.redoGestures;
      for(const intent of [...value.queued,...value.flight]){
        if(!['node','group'].includes(intent.kind))throw Error();
        if(intent.kind==='group'&&typeof intent.members!=='string')throw Error();
        if(!Array.isArray(intent.parents))throw Error();
        for(const parent of intent.parents)checked('ProjectGroup',parent);
        checked(intent.kind==='node'?'CoreNode':'ProjectGroup',intent.base);
        checked('CommandsCanvasLayoutCommand',{contractVersion:1,projectId:intent.base.projectId,operationId:crypto.randomUUID(),command:'canvas.layout',
          expectedVersions:[{objectType:intent.kind,id:intent.base.id,revision:intent.base.revision}],
          payload:{nodes:intent.kind==='node'?[intent.value]:[],groups:intent.kind==='group'?[intent.value]:[]}});
        if(intent.base.id!==(intent.value.nodeId??intent.value.groupId)||intent.base.projectId!==this.read()?.project.id)throw Error();
      }
      if(value.command)checked('CommandsCanvasLayoutCommand',value.command);
      if(value.command&&value.command.projectId!==this.read()?.project.id)throw Error();
      if(value.command){
        if(!value.flight.length||!equal(value.command.payload.nodes,value.flight.filter((i:Intent)=>i.kind==='node').map((i:Intent)=>i.value))||
          !equal(value.command.payload.groups,value.flight.filter((i:Intent)=>i.kind==='group').map((i:Intent)=>i.value)))throw Error();
        if(!equal(value.command.payload.gestures,value.flightGestures.map(({order,undoneAt,...g}:Gesture)=>g)))throw Error();
      }else if(value.flight.length||value.flightGestures.length)throw Error();
      this.queued=value.queued;this.flight=value.flight;this.command=value.command;this.paused=this.pending;
    }catch{this.invalid=true;this.paused=true;this.error('本机布局恢复记录无法读取，原记录已保留，请先检查或明确放弃该记录。')}
  }
  isRedoCommand(id:string){return this.command?.operationId===id&&this.flightGestures.length>0&&this.flightGestures.every(g=>g.undoneAt!==undefined)}
  get localRedo(){return this.redoGestures.at(-1)}
  get pendingActionIds(){return [...this.flightGestures,...this.queuedGestures].map(g=>g.id)}
  gestureSummary(g:Gesture){
    const state=this.read(),ids=g.nodes.map(n=>n.nodeId),labels=ids.map(id=>state?.nodes.find(n=>n.id===id)?.title).filter(Boolean);
    const counts=[ids.length?`${ids.length} 个节点`:'',g.groups.length?`${g.groups.length} 个分组`:''].filter(Boolean);
    const name=ids.length===1&&!g.groups.length?labels[0]:!ids.length&&g.groups.length===1?state?.groups.find(v=>v.id===g.groups[0].groupId)?.title:null;
    return '调整布局'+(name?' · '+name:counts.length?' · '+counts.join('、'):'');
  }
  get latestAction(){const g=[...this.flightGestures,...this.queuedGestures].sort((a,b)=>a.order-b.order).at(-1);return g?{id:g.id,order:g.order,summary:this.gestureSummary(g),queued:this.queuedGestures.some(v=>v.id===g.id)}:null}
  hold(){this.holdCount++;return ()=>{this.holdCount--;if(!this.holdCount)this.holdWaiters.splice(0).forEach(w=>w())}}
  private waitHold(){return this.holdCount?new Promise<void>(resolve=>this.holdWaiters.push(resolve)):Promise.resolve()}
  get pending(){return this.invalid||!!(this.queued.length||this.flight.length)}
  get blocked(){return this.paused}
  detach(){this.detached=true;this.paused=true}
  private publish(){
    if(this.invalid){this.changed();return}
    try{
      if(this.pending||this.redoGestures.length)this.storage.setItem(this.key,JSON.stringify({version:2,queued:this.queued,flight:this.flight,command:this.command,queuedGestures:this.queuedGestures,flightGestures:this.flightGestures,redoGestures:this.redoGestures}));
      else this.storage.removeItem(this.key);
    }catch{this.error('未保存布局暂时无法写入本机恢复记录，请保持页面打开。')}
    this.changed();
  }
  private retainFlight(){
    const merged=new Map<string,Intent>();
    for(const intent of [...this.flight,...this.queued]){
      const key=intent.kind+intent.base.id,old=merged.get(key);
      merged.set(key,old?{...intent,base:old.base,parents:old.parents,...(old.kind==='group'?{members:old.members}:{})} as Intent:intent);
    }
    this.queued=[...merged.values()];this.flight=[];this.queuedGestures=[...this.flightGestures,...this.queuedGestures];this.flightGestures=[];
  }
  enqueue(state:ProjectProjectState,payload:Command['payload'],provided?:Gesture){
    if(this.detached)return;
    if(this.invalid){this.error('恢复记录无法读取，未覆盖原记录。请先检查或明确放弃该记录。');return}
    const incoming:Intent[]=[...payload.nodes.map(value=>{const base=state.nodes.find(n=>n.id===value.nodeId)!;
      return {kind:'node' as const,value,base,parents:parents(state,base?.presentation.groupId??null)}}),
      ...payload.groups.map(value=>{const base=state.groups.find(g=>g.id===value.groupId)!;
        return {kind:'group' as const,value,base,parents:parents(state,base?.parentGroupId??null),members:membership(state,value.groupId)}})];
    if(incoming.some(i=>!i.base))throw Error('布局对象已不存在。');
    if(!incoming.length)return;
    const gesture:Gesture=provided??{id:crypto.randomUUID(),order:nextActionOrder(),
      nodes:payload.nodes.map(value=>{const base=state.nodes.find(n=>n.id===value.nodeId)!;const {nodeId,...after}=value;
        return {nodeId,before:Object.fromEntries(Object.keys(after).map(k=>[k,base.presentation[k as keyof typeof base.presentation]])) as {x:number;y:number},after}}),
      groups:payload.groups.map(value=>{const base=state.groups.find(g=>g.id===value.groupId)!;return {groupId:value.groupId,before:{...base.position},after:{x:value.x,y:value.y}}})};
    if(this.queuedGestures.some(g=>g.id===gesture.id)||this.flightGestures.some(g=>g.id===gesture.id))return;
    this.queuedGestures.push(structuredClone(gesture));this.redoGestures=[];
    for(const intent of incoming){
      const index=this.queued.findIndex(i=>i.kind===intent.kind&&i.base.id===intent.base.id);
      if(index>=0){const old=this.queued[index];this.queued[index]={...intent,base:old.base,parents:old.parents,...(old.kind==='group'?{members:old.members}:{})} as Intent}
      else this.queued.push(structuredClone(intent));
    }
    this.publish();void this.flush();
  }
  project(state:ProjectProjectState):ProjectProjectState{
    if(!this.pending)return state;
    const nodes=new Map<string,Command['payload']['nodes'][number]>(),groups=new Map<string,Command['payload']['groups'][number]>();
    for(const intent of [...this.flight,...this.queued]){
      if(intent.kind==='node')nodes.set(intent.base.id,intent.value);else groups.set(intent.base.id,intent.value);
    }
    return {...state,nodes:state.nodes.map(n=>{const p=nodes.get(n.id);if(!p)return n;
      const {nodeId:_,...box}=p;return {...n,presentation:{...n.presentation,...box}}}),
      groups:state.groups.map(g=>{const p=groups.get(g.id);return p?{...g,position:{x:p.x,y:p.y}}:g})};
  }
  private build():Command{
    const state=this.read();if(!state)throw Error('画布已切换，布局尚未提交。');
    const expectedVersions:Command['expectedVersions']=[];
    const groupContexts:NonNullable<Command['payload']['groupContexts']>=[];
    for(const intent of this.queued){
      const current=intent.kind==='node'?state.nodes.find(n=>n.id===intent.base.id):state.groups.find(g=>g.id===intent.base.id);
      if(!current||current.projectId!==intent.base.projectId)throw Error('布局对象已删除或画布已变化。');
      const currentParents=parents(state,intent.kind==='node'?(current as CoreNode).presentation.groupId:(current as ProjectGroup).parentGroupId);
      if(!equal(currentParents.map(g=>[g.id,g.parentGroupId,g.position]),intent.parents.map(g=>[g.id,g.parentGroupId,g.position])))
        throw Error('父级分组位置或层级已变化，未覆盖该变化。');
      for(const parent of currentParents)expectedVersions.push({objectType:'group',id:parent.id,revision:parent.revision});
      if(intent.kind==='node'){
        const node=current as CoreNode,base=intent.base;
        if(node.kind!==base.kind||node.locked!==base.locked||!equal(node.presentation,base.presentation))
          throw Error('节点的位置、尺寸、分组或锁定状态已被其他操作修改，未覆盖该变化。');
      }else{
        const group=current as ProjectGroup;
        if(group.parentGroupId!==intent.base.parentGroupId||!equal(group.position,intent.base.position)||membership(state,group.id)!==intent.members)
          throw Error('分组布局已变化，未覆盖该变化。');
        for(const member of [group,...state.groups.filter(g=>parents(state,g.parentGroupId).some(p=>p.id===group.id))]){
          groupContexts.push({groupId:member.id,nodeIds:state.nodes.filter(n=>n.presentation.groupId===member.id).map(n=>n.id),
            childGroupIds:state.groups.filter(g=>g.parentGroupId===member.id).map(g=>g.id)});
          expectedVersions.push({objectType:'group',id:member.id,revision:member.revision});
          for(const node of state.nodes.filter(n=>n.presentation.groupId===member.id))expectedVersions.push({objectType:'node',id:node.id,revision:node.revision});
        }
      }
      expectedVersions.push({objectType:intent.kind,id:current.id,revision:current.revision});
    }
    return checked<Command>('CommandsCanvasLayoutCommand',{contractVersion:1,projectId:state.project.id,operationId:crypto.randomUUID(),command:'canvas.layout',
      expectedVersions:[...new Map(expectedVersions.map(v=>[v.objectType+v.id,v])).values()],
      payload:{nodes:this.queued.filter(i=>i.kind==='node').map(i=>i.value),groups:this.queued.filter(i=>i.kind==='group').map(i=>i.value),
        ...(groupContexts.length?{groupContexts:[...new Map(groupContexts.map(g=>[g.groupId,g])).values()]}:{}),
        gestures:this.queuedGestures.map(({order,undoneAt,...g})=>g)}});
  }
  flush():Promise<boolean>{
    if(this.running)return this.running;
    if(this.paused)return Promise.resolve(!this.pending);
    this.running=Promise.resolve().then(()=>this.drain()).finally(()=>{this.running=null});return this.running;
  }
  private async drain(){
    while(this.queued.length&&!this.paused){
      try{
        await this.waitHold();if(this.detached)return false;
        if(!this.queued.length)break;
        if(!await this.prepare()){this.paused=true;this.error('编辑内容尚未保存，布局意图已保留，请先完成编辑保存。');this.publish();return false}
        await this.waitHold();if(this.detached)return false;
        if(!this.queued.length)break;
        const remaining=this.queuedGestures.slice(100),bases=this.queued;
        if(remaining.length){this.queuedGestures=this.queuedGestures.slice(0,100);this.rebuildQueued(bases)}
        this.command=this.build();this.flight=this.queued;this.queued=[];this.flightGestures=this.queuedGestures;this.queuedGestures=remaining;
        if(remaining.length)this.rebuildQueued(bases);this.publish();
        const receipt=await this.send(this.command);
        if(this.detached)return false; // The new owner reconciles the persisted original request.
        if(!receipt){
          this.paused=true;
          if(!this.uncertain()){this.retainFlight();this.command=null;
            this.error('布局未保存，最新位置已保留。请重新应用或放弃未保存布局。')}
          this.publish();return false;
        }
        this.flight=[];this.flightGestures=[];this.command=null;this.publish();
      }catch(error){this.paused=true;this.error(error instanceof Error?error.message:'布局保存失败。');this.publish();return false}
    }
    return !this.pending;
  }
  recovered(receipt:CommandsReceipt){
    if(!this.command||receipt.operationId!==this.command.operationId)return;
    if(receipt.outcome==='rejected')this.retainFlight();
    this.flight=[];this.flightGestures=[];this.command=null;this.paused=receipt.outcome==='rejected';this.publish();
    if(this.paused)this.error('布局请求被拒绝，未保存意图已保留，请核对后重新应用。');
    else if(this.queued.length)void this.flush();
  }
  retry(){
    if(this.uncertain())return Promise.resolve(false);
    if(this.invalid){this.error('恢复记录无法读取，原记录保持未改；可检查后选择放弃未保存布局。');return Promise.resolve(false)}
    const state=this.read();if(!state)return Promise.resolve(false);
    // Explicit retry is a user decision to apply retained positions against current facts.
    for(const intent of this.queued){
      const base=intent.kind==='node'?state.nodes.find(n=>n.id===intent.base.id):state.groups.find(g=>g.id===intent.base.id);
      if(!base){this.error('布局对象已删除，未提交旧位置；可选择放弃未保存布局。');this.publish();return Promise.resolve(false)}
      intent.base=structuredClone(base) as never;
      intent.parents=parents(state,intent.kind==='node'?(base as CoreNode).presentation.groupId:(base as ProjectGroup).parentGroupId);
      if(intent.kind==='group')intent.members=membership(state,base.id);
    }
    this.paused=false;return this.flush();
  }
  private rebuildQueued(bases:Intent[]=this.queued){
    const state=this.read();if(!state)return;
    const nodes=new Map(state.nodes.map(n=>[n.id,structuredClone(n)])),groups=new Map(state.groups.map(g=>[g.id,structuredClone(g)]));
    for(const i of bases){if(i.kind==='node')nodes.set(i.base.id,structuredClone(i.base));else groups.set(i.base.id,structuredClone(i.base))}
    for(const i of this.flight){if(i.kind==='node'){const {nodeId,...box}=i.value;Object.assign(nodes.get(i.base.id)!.presentation,box);}else Object.assign(groups.get(i.base.id)!.position,{x:i.value.x,y:i.value.y})}
    const projected={...state,nodes:[...nodes.values()],groups:[...groups.values()]};
    this.queued=[];
    for(const g of this.queuedGestures){
      for(const item of g.nodes){const n=nodes.get(item.nodeId);if(!n){this.paused=true;this.error('布局对象已删除，后续手势已保留。');continue}
        item.before=Object.fromEntries(Object.keys(item.after).map(k=>[k,n.presentation[k as keyof typeof n.presentation]])) as {x:number;y:number};
        let intent=this.queued.find(i=>i.kind==='node'&&i.base.id===n.id);
        if(!intent){const base=structuredClone(n);intent={kind:'node',base,value:{nodeId:n.id,...item.after},parents:parents(projected,n.presentation.groupId)};this.queued.push(intent)}
        else if(intent.kind==='node')intent.value={...intent.value,...item.after};
        Object.assign(n.presentation,item.after);
      }
      for(const item of g.groups){const group=groups.get(item.groupId);if(!group){this.paused=true;this.error('分组已删除，后续手势已保留。');continue}
        item.before={...group.position};let intent=this.queued.find(i=>i.kind==='group'&&i.base.id===group.id);
        if(!intent){intent={kind:'group',base:structuredClone(group),value:{groupId:group.id,...item.after},parents:parents(projected,group.parentGroupId),members:membership(projected,group.id)};this.queued.push(intent)}
        else if(intent.kind==='group')intent.value={groupId:group.id,...item.after};
        Object.assign(group.position,item.after);
      }
    }
  }
  cancelAction(id:string){
    const index=this.queuedGestures.findIndex(g=>g.id===id);if(index<0)return false;
    const [g]=this.queuedGestures.splice(index,1);g.undoneAt=nextActionOrder();this.redoGestures.push(g);this.rebuildQueued();this.publish();return true;
  }
  redoLocal(){
    const g=this.redoGestures.pop(),state=this.read();if(!g||!state)return false;
    const redo=[...this.redoGestures];this.queuedGestures.push(g);this.rebuildQueued();this.redoGestures=redo;this.publish();void this.flush();return true;
  }
  clearRedo(){if(this.redoGestures.length){this.redoGestures=[];this.publish()}}
  rebaseHistory(before:ProjectProjectState,after:ProjectProjectState){
    const bases=this.queued.map(i=>{
      const old=i.kind==='node'?before.nodes.find(n=>n.id===i.base.id):before.groups.find(g=>g.id===i.base.id);
      const next=i.kind==='node'?after.nodes.find(n=>n.id===i.base.id):after.groups.find(g=>g.id===i.base.id);
      if(!old||!next)return i;
      const equalBase=i.kind==='node'?equal((old as CoreNode).presentation,i.base.presentation):equal((old as ProjectGroup).position,i.base.position);
      return equalBase?{...i,base:structuredClone(next)} as Intent:i;
    });
    this.rebuildQueued(bases);this.publish();
  }
  discard(){if(this.uncertain())return;this.invalid=false;this.queued=[];this.flight=[];this.flightGestures=[];this.command=null;this.paused=false;this.publish()}
}
