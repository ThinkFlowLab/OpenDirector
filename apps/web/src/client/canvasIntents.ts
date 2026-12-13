import type {CoreNode,CoreObjectVersion,CommandsCommand,CommandsReceipt,CommandsChangeSet,ProjectProjectState} from '@opendirector/contracts';
import {checked} from './contracts';
import {nextActionOrder} from './actionOrder';
import {rejectedTimelineAddition} from './timelineRejections';
import {referenceVersions} from '../workbench/referenceModel';

type NodeInput={kind:string;position:{x:number;y:number};size:{width:number;height:number};label:string;binding:unknown};
type Connection={anchorNodeId:string;direction:'upstream'|'downstream'};
type MoveStep={id:string;order:number;undoneAt?:number;before:{x:number;y:number};after:{x:number;y:number}};
type Intent={id:string;order:number;replaying?:boolean;node?:CoreNode;connection?:Connection;edge?:{source:string;target:string};bases:CoreObjectVersion[];
  status:'queued'|'sending'|'unknown'|'done'|'failed'|'cancelled';command?:CommandsCommand;cursor?:number;reason?:string;move?:{x:number;y:number};settledPosition?:{x:number;y:number};moves?:MoveStep[]};
type StorageLike=Pick<Storage,'getItem'|'setItem'|'removeItem'>;
type IntentErrorCode='CANVAS_INTENT_RECOVERY'|'CANVAS_INTENT_STORAGE_ERROR';
const active=(i:Intent)=>!['failed','cancelled'].includes(i.status);
const fields=(value:unknown,allowed:string[])=>{
  if(!value||typeof value!=='object'||Array.isArray(value)||Object.keys(value).some(key=>!allowed.includes(key)))throw Error();
};
const position=(value:{x:number;y:number})=>{fields(value,['x','y']);if(!Number.isFinite(value.x)||!Number.isFinite(value.y))throw Error()};

/** Durable local intentions. Temporary records are a view only, never a ProjectState write. */
export class CanvasIntents {
  private items:Intent[]=[];
  private redoItems:Array<{order:number;items:Intent[];move?:{owner:string;step:MoveStep}}>=[];
  private holdCount=0;
  private holdWaiters:Array<()=>void>=[];
  private aliases=new Map<string,string>();
  private revisions=new Map<string,Map<number,number>>();
  private origins=new Map<string,number>();
  private running:Promise<boolean>|null=null;
  private detached=false;
  private invalid=false;
  private gestures=0;
  private issue='';
  paused=false;
  constructor(readonly key:string,private read:()=>ProjectProjectState|null,
    private send:(c:CommandsCommand)=>Promise<CommandsReceipt|null>,private changed:()=>void,
    private uncertain:()=>boolean,private error:(text:string,code?:IntentErrorCode)=>void,private storage:StorageLike=localStorage,private prepare:()=>Promise<boolean>=async()=>true,private layout:(state:ProjectProjectState,id:string,p:{x:number;y:number},steps?:MoveStep[])=>void=()=>{},private decorate:(command:CommandsCommand)=>CommandsCommand=c=>c){
    try{
      const raw=storage.getItem(key);if(!raw)return;
      const value=JSON.parse(raw);
      fields(value,['version','items','aliases','origins','revisions','reason','redoItems']);
      if(value.version!==2||!Array.isArray(value.redoItems)||!Array.isArray(value.items)||!Array.isArray(value.aliases)||!Array.isArray(value.origins)||!Array.isArray(value.revisions)||
        value.reason!==undefined&&typeof value.reason!=='string')throw Error();
      const validateMove=(step:MoveStep)=>{
        fields(step,['id','order','before','after','undoneAt']);checked('CoreId',step.id);
        if(!Number.isSafeInteger(step.order)||step.undoneAt!==undefined&&!Number.isSafeInteger(step.undoneAt))throw Error();
        position(step.before);position(step.after);
      };
      for(const r of value.redoItems){fields(r,['order','items','move']);
        if(r.move){fields(r.move,['owner','step']);checked('CoreId',r.move.owner);validateMove(r.move.step)}
      }
      for(const i of [...value.items,...value.redoItems.flatMap((r:{order:number;items:Intent[]})=>{if(!Number.isSafeInteger(r.order)||!Array.isArray(r.items))throw Error();return r.items})]){
        fields(i,['id','order','node','connection','edge','bases','status','command','cursor','reason','move','settledPosition','moves','replaying']);
        checked('CoreId',i.id);if(!Number.isSafeInteger(i.order))throw Error();
        if(!['queued','sending','unknown','done','failed','cancelled'].includes(i.status)||!Array.isArray(i.bases)||
          (!i.node&&!i.edge)||i.node&&i.edge)throw Error();
        for(const v of i.bases)checked('CoreObjectVersion',v);
        if(i.node){
          // Timeline placeholders intentionally have no formal document binding yet.
          checked('CoreNode',{...i.node,revision:1,...(i.node.kind==='timeline'?{binding:{role:'editor',documentId:i.node.id}}:{})});
          checked('CoreId',i.node.id);if(i.node.id!==i.id||i.node.projectId!==this.read()?.project.id)throw Error();
          if(!['text','image','video','audio','timeline'].includes(i.node.kind))throw Error();
          for(const field of ['x','y','width','height'])if(!Number.isFinite(i.node.presentation[field]))throw Error();
          if(i.node.presentation.width<=0||i.node.presentation.height<=0)throw Error();
        }
        if(i.edge){fields(i.edge,['source','target']);checked('CoreId',i.edge.source);checked('CoreId',i.edge.target)}
        if(i.connection){fields(i.connection,['anchorNodeId','direction']);checked('CoreId',i.connection.anchorNodeId);if(!i.node||!['upstream','downstream'].includes(i.connection.direction))throw Error()}
        if(i.command){checked('CommandsCommand',i.command);if(i.command.operationId!==i.id||i.command.projectId!==this.read()?.project.id||
          !['node.create','node.create_connected','reference.add','timeline.edit'].includes(i.command.command))throw Error()}
        if(['sending','unknown'].includes(i.status)&&!i.command)throw Error();
        if(i.replaying!==undefined&&typeof i.replaying!=='boolean')throw Error();
        if(i.moves){if(!Array.isArray(i.moves))throw Error();for(const step of i.moves)validateMove(step)}
        if(i.move)position(i.move);
        if(i.settledPosition)position(i.settledPosition);
        if(i.reason!==undefined&&typeof i.reason!=='string')throw Error();
        if(i.cursor!==undefined&&(!Number.isSafeInteger(i.cursor)||i.cursor<0))throw Error();
      }
      for(const [a,b] of value.aliases){checked('CoreId',a);checked('CoreId',b)}
      const checkRevision=(key:unknown,revision:unknown)=>{
        if(typeof key!=='string'||key.split(':').length!==2)throw Error();
        const [objectType,id]=key.split(':');checked('CoreObjectVersion',{objectType,id,revision});
      };
      for(const [key,revision] of value.origins)checkRevision(key,revision);
      for(const [key,entries] of value.revisions){
        if(!Array.isArray(entries))throw Error();
        for(const [from,to] of entries){checkRevision(key,from);checkRevision(key,to)}
      }
      // Install only after the entire record has passed validation. No format migration.
      this.redoItems=value.redoItems;
      this.items=value.items.map((i:Intent)=>i.status==='sending'?{...i,status:'unknown'}:i);
      this.aliases=new Map(value.aliases);
      this.origins=new Map(value.origins);
      this.revisions=new Map(value.revisions.map(([k,v]:[string,[number,number][]])=>[k,new Map(v)]));
      this.paused=this.pending;
      this.issue=this.paused?(value.reason||this.items.find(i=>i.reason)?.reason||'存在未完成的创建或连线，请核对后继续或取消尚未发送的操作。'):'';
    }catch{this.invalid=true;this.pause('本机创建与连线恢复记录无法读取，原记录已保留；可取消未发送操作。')}
  }
  isRedoCommand(id:string){return this.items.some(i=>i.id===id&&i.replaying)}
  intentSummary(i:Intent){const id=i.edge?.target??i.id,label=this.read()?.nodes.find(n=>n.id===this.resolve(id))?.title??i.node?.title;
    return (i.node?i.connection?'关联创建节点':'创建节点':'添加参考')+(label?' · '+label:'');}
  get latestAction(){return this.items.filter(active).flatMap(i=>[...(i.status!=='done'?[{id:i.id,order:i.order,summary:this.intentSummary(i),queued:i.status==='queued'&&!i.command}]:[]),...(i.moves??[]).map(m=>({id:m.id,order:m.order,summary:'移动节点 · '+(this.read()?.nodes.find(n=>n.id===this.resolve(i.id))?.title??i.node?.title??''),queued:true}))]).sort((a,b)=>a.order-b.order).at(-1)??null}
  get redoSummary(){const r=this.localRedo;return r?.move?'移动节点':r?.items[0]?this.intentSummary(r.items[0]):'未提交的操作'}
  get localRedo(){return this.redoItems.at(-1)}
  get pendingActionIds(){return this.items.filter(active).flatMap(i=>[...(i.status!=='done'?[i.id]:[]),...(i.moves??[]).map(m=>m.id)])}
  hold(){this.holdCount++;return ()=>{this.holdCount--;if(!this.holdCount)this.holdWaiters.splice(0).forEach(w=>w())}}
  private waitHold(){return this.holdCount?new Promise<void>(resolve=>this.holdWaiters.push(resolve)):Promise.resolve()}
  get pending(){return this.invalid||this.items.some(i=>active(i)&&(i.status!=='done'||!this.materialized(i,this.read())||!!i.move))}
  get working(){return !!this.running}
  get command(){return this.items.find(i=>['sending','unknown'].includes(i.status))?.command??null}
  get reason(){return this.issue}
  owns(operationId:string){return this.items.some(i=>i.id===operationId)}
  resolve(id:string){return this.aliases.get(id)??id}
  detach(){this.detached=true;this.paused=true}
  /** Keep creation identities and revision evidence until a live gesture/menu has handed off its intent. */
  retainGesture(){
    this.gestures++;let released=false;
    return ()=>{if(released)return;released=true;this.gestures--;this.compact();this.publish()};
  }
  private pause(message:string,intent?:Intent){
    if(this.detached)return;
    this.paused=true;this.issue=message;if(intent)intent.reason=message;this.error(message);this.publish();
  }
  private materialized(i:Intent,s:ProjectProjectState|null){return i.cursor!==undefined&&!!s&&s.changeCursor>=i.cursor}
  private publish(){
    // A replacement owner may already have reconciled and removed this record.
    if(this.detached)return;
    if(!this.invalid)try{
      if(this.pending||this.redoItems.length||this.items.some(i=>i.status==='failed'))this.storage.setItem(this.key,JSON.stringify({version:2,items:this.items,redoItems:this.redoItems,
        aliases:[...this.aliases],origins:[...this.origins],revisions:[...this.revisions].map(([k,v])=>[k,[...v]]),reason:this.issue}));
      else this.storage.removeItem(this.key);
    }catch{this.error('待保存操作无法写入本机恢复记录，请保持页面打开。','CANVAS_INTENT_STORAGE_ERROR')}
    this.changed();
  }
  private capture(state:ProjectProjectState,id:string){
    const real=this.resolve(id);
    // A placeholder has no formal version. Its creation receipt supplies the first baseline.
    return state.nodes.some(n=>n.id===real&&n.revision>0)?referenceVersions(state,real):[];
  }
  private capturedId(state:ProjectProjectState,id:string){
    const real=this.resolve(id),node=state.nodes.find(n=>n.id===id||n.id===real);
    if(node?.revision===0)return this.items.find(i=>i.node&&this.resolve(i.id)===real)?.id??id;
    return node?.revision?node.id:id;
  }
  create(input:NodeInput,state:ProjectProjectState,connection?:Connection){
    if(this.invalid||this.detached)return null;
    const id=crypto.randomUUID(),now=new Date().toISOString();
    const node={id,projectId:state.project.id,schemaVersion:input.kind==='timeline'?1:2,revision:0,createdAt:now,updatedAt:now,
      kind:input.kind,title:input.label,presentation:{...input.position,...input.size,initialSize:input.size,zIndex:0,groupId:null,visible:true},
      locked:false,binding:input.binding,currentResultVersionId:null,selectionRevision:0,runEpoch:0} as CoreNode;
    const anchorId=connection&&this.capturedId(state,connection.anchorNodeId);
    const anchor=connection&&state.nodes.find(n=>n.id===anchorId&&n.revision>0);
    const bases=connection?.direction==='upstream'?this.capture(state,anchorId!):input.kind==='timeline'&&anchor?
      [{objectType:'node' as const,id:anchor.id,revision:anchor.revision}]:[];
    // Type annotations do not remove runtime gesture fields. Copy the business fields explicitly.
    const link=connection?{anchorNodeId:anchorId!,direction:connection.direction}:undefined;
    this.redoItems=[];this.items.push({id,order:nextActionOrder(),node,connection:link,bases,status:'queued'});this.publish();void this.flush();return id;
  }
  connect(source:string,target:string,state:ProjectProjectState){
    if(this.invalid||this.detached)return;
    source=this.capturedId(state,source);target=this.capturedId(state,target);
    const same=(a:string,b:string)=>this.resolve(a)===this.resolve(b);
    if(this.items.some(i=>active(i)&&!this.materialized(i,state)&&((i.edge&&same(i.edge.source,source)&&same(i.edge.target,target))||
      (i.node&&i.connection&&same(i.connection.direction==='downstream'?i.connection.anchorNodeId:i.id,source)&&same(i.connection.direction==='downstream'?i.id:i.connection.anchorNodeId,target)))))return;
    const targetNode=state.nodes.find(n=>n.id===this.resolve(target)),sourceNode=state.nodes.find(n=>n.id===this.resolve(source));
    const bases=this.capture(state,target);
    if(targetNode?.kind==='timeline'&&sourceNode)bases.push({objectType:'node',id:sourceNode.id,revision:sourceNode.revision});
    this.redoItems=[];this.items.push({id:crypto.randomUUID(),order:nextActionOrder(),edge:{source,target},bases,status:'queued'});this.publish();void this.flush();
  }
  private baseline(id:string){
    const real=this.resolve(id),state=this.read();if(!state?.nodes.some(n=>n.id===real))throw Error('前置节点尚未确认或已经删除。');
    const owner=this.items.find(i=>i.node&&this.resolve(i.id)===real);
    if(id!==real&&!owner)throw Error('前置手势已结束，请重新连接。');
    if(owner&&owner.status!=='done')throw Error('前置创建结果尚未核对。');
    const values=referenceVersions(state,real);
    // New objects may only use their own acknowledged revision chain, never a foreign refresh.
    if(owner&&id!==real)for(const value of values){
      const known=this.revisions.get(value.objectType+':'+value.id);
      let revision=this.origins.get(value.objectType+':'+value.id);const seen=new Set<number>();
      while(revision!==undefined&&known?.has(revision)&&known.get(revision)!==revision&&!seen.has(revision)){
        seen.add(revision);revision=known.get(revision)!;
      }
      if(revision!==value.revision)throw Error('新节点已被其他入口修改，请核对后重新连接。');
    }
    return values;
  }
  private build(i:Intent):CommandsCommand{
    const state=this.read();if(!state)throw Error('画布已切换。');
    let expected=structuredClone(i.bases);
    if(i.connection){
      this.baseline(i.connection.anchorNodeId);
      if(!expected.length&&i.connection.direction==='upstream')expected=this.baseline(i.connection.anchorNodeId);
      if(!expected.length&&i.node?.kind==='timeline')expected=this.baseline(i.connection.anchorNodeId).filter(v=>v.objectType==='node');
    }
    if(i.edge){
      this.baseline(i.edge.source);const target=this.baseline(i.edge.target);
      if(!expected.length)expected=target;
      const source=state.nodes.find(n=>n.id===this.resolve(i.edge!.source))!;
      if(state.nodes.find(n=>n.id===this.resolve(i.edge!.target))?.kind==='timeline'&&!expected.some(v=>v.id===source.id))
        expected.push({objectType:'node',id:source.id,revision:source.revision});
    }
    // A preceding local reference may have created the target spec after this intent was captured.
    const targetId=i.edge?this.resolve(i.edge.target):i.connection?.direction==='upstream'?this.resolve(i.connection.anchorNodeId):null;
    if(targetId)for(const value of referenceVersions(state,targetId))if(!expected.some(v=>v.id===value.id)&&
      [...(this.revisions.get(value.objectType+':'+value.id)?.values()??[])].includes(value.revision))expected.push(value);
    expected=expected.map(v=>{const result={...v},chain=this.revisions.get(v.objectType+':'+v.id),seen=new Set<number>();
      while(chain?.has(result.revision)&&chain.get(result.revision)!==result.revision&&!seen.has(result.revision)){
        seen.add(result.revision);result.revision=chain.get(result.revision)!;
      }return result});
    const common={contractVersion:1 as const,projectId:state.project.id,operationId:i.id,expectedVersions:expected};
    if(i.node){const payload={kind:i.node.kind,position:{x:i.node.presentation.x,y:i.node.presentation.y}};
      return i.connection?{...common,command:'node.create_connected',payload:{...payload,direction:i.connection.direction,anchorNodeId:this.resolve(i.connection.anchorNodeId)}}:
        {...common,command:'node.create',payload};
    }
    const source=this.resolve(i.edge!.source),target=this.resolve(i.edge!.target),node=state.nodes.find(n=>n.id===source)!;
    if(state.nodes.find(n=>n.id===target)?.kind==='timeline')return {...common,command:'timeline.edit',payload:{nodeId:target,
      operation:{key:'add',sourceNodeId:source,sourceResultVersionId:node.currentResultVersionId!}}};
    return {...common,command:'reference.add',payload:{sourceNodeId:source,targetNodeId:target,role:'reference'}};
  }
  /** A committed event may beat HTTP. Use its operation identity for display deduplication only. */
  observe(batch:CommandsChangeSet){
    if(this.detached)return;
    const i=this.items.find(i=>i.id===batch.operationId&&i.command?.projectId===batch.projectId);if(!i||!active(i))return;
    i.cursor=batch.cursor;
    const created=batch.changes.find(c=>c.objectType==='node'&&c.action==='created');
    if(i.node&&created)this.aliases.set(i.id,created.id);
    this.publish();
  }
  acknowledge(receipt:CommandsReceipt,command:CommandsCommand){
    if(this.detached)return;
    const i=this.items.find(i=>i.id===receipt.operationId);
    if(command.projectId!==this.read()?.project.id)return;
    if(receipt.outcome==='rejected'){
      if(i&&rejectedTimelineAddition(command,receipt)){this.cancelTree(i);return}
      if(i){i.status='failed';this.pause(receipt.error?.message??'操作被拒绝。',i)}
      return;
    }
    if(i?.status==='done')return;
    if(i){i.status='done';i.cursor=receipt.changeCursor;delete i.reason;
      if(i.node&&receipt.location?.nodeId)this.aliases.set(i.id,receipt.location.nodeId)}
    for(const change of receipt.changes){
      if(change.revision===null)continue;
      const key=change.objectType+':'+change.id,map=this.revisions.get(key)??new Map<number,number>();
      const base=command.expectedVersions.find(v=>v.id===change.id&&v.objectType===change.objectType);
      if(base)map.set(base.revision,change.revision);
      if(receipt.changes.some(c=>c.id===change.id&&c.objectType===change.objectType&&c.action==='created')){
        const last=receipt.changes.filter(c=>c.id===change.id&&c.objectType===change.objectType).at(-1)!;
        this.origins.set(key,last.revision!);map.set(change.revision,change.revision);
      }
      this.revisions.set(key,map);
    }
    if(command.command==='canvas.layout')for(const value of command.payload.nodes){
      const owner=this.items.find(item=>item.node&&this.resolve(item.id)===value.nodeId);
      if(owner){owner.settledPosition={x:value.x,y:value.y};
        const acknowledged=new Set(command.payload.gestures?.map(g=>g.id)??[]);
        if(owner.moves?.some(m=>acknowledged.has(m.id))){
          owner.moves=owner.moves.filter(m=>!acknowledged.has(m.id));
          if(owner.moves.length)owner.move={...owner.moves.at(-1)!.after};else {delete owner.move;delete owner.moves}
        }
      }
    }
    this.publish();
  }
  project(state:ProjectProjectState):ProjectProjectState{
    const extra=this.items.filter(i=>i.node&&active(i)&&!this.materialized(i,state)).map(i=>({...i.node!,id:this.resolve(i.id)}));
    const moves=new Map(this.items.filter(i=>i.move).map(i=>[this.resolve(i.id),i.move!]));
    return {...state,nodes:[...state.nodes,...extra.filter(n=>!state.nodes.some(v=>v.id===n.id))].map(n=>moves.has(n.id)?
      {...n,presentation:{...n.presentation,...moves.get(n.id)}}:n)};
  }
  temporary(id:string){return this.items.find(i=>i.node&&active(i)&&this.resolve(i.id)===id&&!this.materialized(i,this.read()))}
  status(id:string){const i=this.temporary(id);return i?(i.status==='unknown'?'结果待核对':i.status==='done'?'已保存，等待同步':i.status==='sending'?'正在创建':i.connection?'等待前置创建':'待创建'):undefined}
  edges(state:ProjectProjectState){const nodes=new Set(this.project(state).nodes.map(n=>n.id));return this.items.filter(i=>active(i)&&!this.materialized(i,state)).flatMap(i=>{
    const edge=i.edge??(i.connection?{source:i.connection.direction==='downstream'?i.connection.anchorNodeId:i.id,
      target:i.connection.direction==='downstream'?i.id:i.connection.anchorNodeId}:null);
    if(!edge)return [];
    const source=this.resolve(edge.source),target=this.resolve(edge.target);
    return nodes.has(source)&&nodes.has(target)?[{id:i.id,source,target}]:[];
  })}
  move(id:string,position:{x:number;y:number},origin?:{x:number;y:number}){
    const i=this.items.find(i=>i.node&&active(i)&&this.resolve(i.id)===id);if(!i)return false;
    // A prior move may already belong to LayoutQueue while its receipt is still pending.
    const before=i.move??origin??i.settledPosition??{x:i.node!.presentation.x,y:i.node!.presentation.y};
    if(before.x===position.x&&before.y===position.y)return true;
    (i.moves??=[]).push({id:crypto.randomUUID(),order:nextActionOrder(),before:{...before},after:{...position}});
    i.move={...position};this.redoItems=[];
    this.publish();void this.flush();return true;
  }
  private transferMove(i:Intent){
    const state=this.read();if(!i.move||!state||!this.materialized(i,state))return;
    const node=state.nodes.find(n=>n.id===this.resolve(i.id));
    // Only acknowledged local layouts advance this position; foreign writes never do.
    const initial=i.settledPosition??(i.command&&'position' in i.command.payload?i.command.payload.position:null);
    this.baseline(i.id);
    if(!node||!initial||node.presentation.groupId!==null||node.presentation.x!==initial.x||node.presentation.y!==initial.y){
      this.pause('新节点的位置已被其他入口修改，拖动意图已保留，未覆盖外部位置。',i);return;
    }
    this.layout(state,this.resolve(i.id),i.move,i.moves);delete i.move;delete i.moves;this.publish();
  }
  cancel(id:string){
    const item=this.items.find(i=>i.id===id||i.node&&this.resolve(i.id)===id);if(!item||item.status!=='queued')return false;
    this.cancelTree(item);return true;
  }
  private cancelTree(item:Intent){
    const cancelled=new Set([item.id]);item.status='cancelled';
    for(const i of this.items)if(i.status==='queued'&&(i.connection&&cancelled.has(i.connection.anchorNodeId)||i.edge&&(cancelled.has(i.edge.source)||cancelled.has(i.edge.target)))){
      i.status='cancelled';cancelled.add(i.id);
    }
    for(const i of this.items)if(cancelled.has(i.id)){delete i.move;delete i.moves}
    if(!this.pending){this.paused=false;this.issue=''}
    this.publish();
  }
  cancelAction(id:string){
    const owner=this.items.find(i=>i.moves?.some(m=>m.id===id));
    if(owner){const index=owner.moves!.findIndex(m=>m.id===id);const [step]=owner.moves!.splice(index,1);step.undoneAt=nextActionOrder();
      for(let n=index;n<owner.moves!.length;n++)owner.moves![n].before={...(owner.moves![n-1]?.after??{x:owner.node!.presentation.x,y:owner.node!.presentation.y})};
      owner.move=owner.moves!.at(-1)?.after;this.redoItems.push({order:nextActionOrder(),items:[],move:{owner:owner.id,step}});this.publish();return true;}
    const before=structuredClone(this.items);if(!this.cancel(id))return false;
    const ids=new Set(this.items.filter(i=>i.status==='cancelled'&&before.some(v=>v.id===i.id&&v.status==='queued')).map(i=>i.id));
    this.redoItems.push({order:nextActionOrder(),items:before.filter(i=>ids.has(i.id))});this.publish();return true;
  }
  redoLocal(){
    const value=this.redoItems.pop();if(!value)return false;
    if(value.move){const owner=this.items.find(i=>i.id===value.move!.owner);if(!owner)return false;
      (owner.moves??=[]).push(value.move.step);owner.move={...value.move.step.after};this.publish();void this.flush();return true;}
    const ids=new Set(value.items.map(i=>i.id));this.items=this.items.filter(i=>!ids.has(i.id));
    this.items.push(...value.items.map(i=>({...i,status:'queued' as const,replaying:true})));this.items.sort((a,b)=>a.order-b.order);
    this.paused=false;this.issue='';this.publish();void this.flush();return true;
  }
  clearRedo(){if(this.redoItems.length){this.redoItems=[];this.publish()}}
  flush():Promise<boolean>{
    if(this.running)return this.running;
    if(!this.pending)return Promise.resolve(true);
    if(this.paused||this.detached)return Promise.resolve(!this.pending);
    this.running=Promise.resolve().then(()=>this.drain()).finally(()=>{this.running=null;this.compact();this.publish()});this.changed();return this.running;
  }
  private compact(){
    if(this.gestures)return;
    if(this.redoItems.some(r=>r.move))return;
    if(this.items.every(i=>i.status==='cancelled'||i.status==='done'&&this.materialized(i,this.read())&&!i.move)){
      this.items=[];this.revisions.clear();this.origins.clear();
      // Recent aliases also preserve late selection identity; they cannot supply a new business baseline.
      if(this.aliases.size>2048)this.aliases=new Map([...this.aliases].slice(-2048));
    }
  }
  private async drain(){
    // A late drag can add a move to an earlier, completed item while another request is awaiting HTTP.
    do{
      for(const i of this.items){
        if(this.detached||this.paused)return false;
        if(i.status!=='queued')continue;
        try{
          await this.waitHold();if(this.detached)return false;
          if(i.status!=='queued')continue;
          const prepared=await this.prepare();
          if(this.detached)return false;
          if(!prepared){this.pause('编辑内容尚未保存，待创建与连接意图已保留。',i);return false}
          await this.waitHold();if(this.detached)return false;
          if(i.status!=='queued')continue;
          const candidate=this.decorate(this.build(i));let command:CommandsCommand;
          try{command=checked<CommandsCommand>('CommandsCommand',candidate)}catch{throw Error('创建或连线请求格式无效，操作尚未发送。')}
          i.command=command;i.status='sending';delete i.reason;this.publish();
          const receipt=await this.send(command);
          if(this.detached)return false;
          if(receipt)this.acknowledge(receipt,command);
          else if(!['done','failed','cancelled'].includes(i.status)){
            i.status=this.uncertain()?'unknown':'failed';this.pause('操作尚未完成，请核对原请求或重新创建。',i);
          }
          if(i.status==='failed'||i.status==='unknown')this.paused=true;
          this.publish();
          if(this.paused)return false;
          if((i.status as Intent['status'])==='done')this.transferMove(i);
          if(this.paused)return false;
          if((i.status as Intent['status'])==='done'&&!this.materialized(i,this.read())){this.pause('操作已保存，等待同步后再继续后续连接。',i);return false}
        }catch(error){
          if(this.detached)return false;
          // Build failures have not been sent and can be explicitly retried after inspecting the canvas.
          if((i.status as Intent['status'])!=='done')i.status=i.command?'failed':'queued';i.reason=error instanceof Error?error.message:'创建或连线失败。';
          this.pause(i.reason,i);return false;
        }
      }
      const prepared=await this.prepare();if(this.detached)return false;
      if(!prepared){this.pause('编辑内容尚未保存，待创建与连接意图已保留。');return false}
      for(const i of this.items)if(i.status==='done'&&i.move){
        if(!this.materialized(i,this.read())){this.pause('操作已保存，等待同步后再继续后续连接。',i);return false}
        try{this.transferMove(i)}catch(error){this.pause(error instanceof Error?error.message:'拖动位置未保存。',i)}
        if(this.paused)return false;
      }
    }while(this.items.some(i=>i.status==='queued'||i.status==='done'&&i.move));
    // A restored committed item may still be waiting for its corresponding snapshot.
    if(this.pending){this.pause('操作已保存，等待同步后再继续后续连接。');return false}
    this.publish();return !this.pending;
  }
  resume(){if(this.invalid||this.command||this.detached)return Promise.resolve(false);this.paused=false;this.issue='';this.publish();return this.flush()}
  discard(){if(this.command||this.running)return false;this.invalid=false;
    for(const i of this.items){if(i.status==='queued'||i.status==='failed')i.status='cancelled';delete i.move;delete i.moves}
    this.paused=false;this.issue='';this.compact();this.publish();return true}
}
