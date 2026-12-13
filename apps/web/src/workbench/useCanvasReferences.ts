import {useEffect,useRef,useState,useMemo} from 'react';
import {type Connection,type Edge,type EdgeChange} from '@xyflow/react';
import type {CoreReference,ProjectProjectState,CanvasReferenceStatusEntry,RuntimeNodeTypeDefinition} from '@opendirector/contracts';
import {timelineRelations,timelineVersions} from './timelineModel';
import {readReferenceStatus} from '../client/references';
import type {WorkspaceView,WorkspaceController} from '../client/workspace';
import {useNotifications} from '../notifications/Notifications';
import {connectionIssue,referenceKey,referenceMessages,referenceVersions,statusLabel} from './referenceModel';
import {referenceDependency,referenceStatusDependency} from '../client/readDependencies';
import {cachedQuery} from '../client/queryCache';

export interface ReferenceEdgeData extends Record<string,unknown>{state:CanvasReferenceStatusEntry['state'];label:string;bidirectional:boolean;emphasized?:boolean}
export type ReferenceEdge=Edge<ReferenceEdgeData,'reference'>;
interface CachedStatus {key:string;entry?:CanvasReferenceStatusEntry;failed?:boolean}

export function useCanvasReferences(view:WorkspaceView,controller:WorkspaceController,enabled:boolean,profiles:Map<string,RuntimeNodeTypeDefinition>){
  const center=useNotifications(),[cache,setCache]=useState<Map<string,CachedStatus>>(new Map()),[selected,setSelected]=useState<string|null>(null);
  const [tick,setTick]=useState(0),live=useRef(view);live.current=view;
  const projectId=view.snapshot?.project.id;
  const state=view.snapshot;
  const dependency=state?referenceDependency(state):'';
  useEffect(()=>{
    const refresh=()=>{if(!document.hidden)setTick(t=>t+1)};
    const timer=setInterval(refresh,30000);window.addEventListener('focus',refresh);document.addEventListener('visibilitychange',refresh);
    return ()=>{clearInterval(timer);window.removeEventListener('focus',refresh);document.removeEventListener('visibilitychange',refresh)};
  },[]);
  useEffect(()=>{
    if(!enabled||!state)return;
    const abort=new AbortController();
    const targets=[...new Set(state.references.map(r=>state.generationSpecs.find(s=>s.id===r.targetSpecId)?.ownerNodeId).filter((id):id is string=>!!id))];
    if(!targets.length){setCache(new Map());return}
    const ids=new Set(state.references.map(r=>r.id));
    setCache(previous=>[...previous.keys()].some(id=>!ids.has(id))?new Map([...previous].filter(([id])=>ids.has(id))):previous);
    let index=0;
    async function worker(){
      while(index<targets.length&&!abort.signal.aborted){
        const id=targets[index++];
        try{
          const key=referenceStatusDependency(state!,id);
          const value=await cachedQuery(`reference-status:${projectId}:${id}:${key}`,()=>readReferenceStatus(state!.project.id,id),abort.signal);
          if(abort.signal.aborted||!live.current.snapshot||referenceStatusDependency(live.current.snapshot,id)!==key)return;
          setCache(previous=>{const next=new Map(previous);for(const entry of value.items){
            const reference=state!.references.find(r=>r.id===entry.reference.id);
            if(reference)next.set(reference.id,{key:referenceKey(state!,reference),entry});
          }return next});
        }catch{
          if(!abort.signal.aborted)setCache(previous=>{const next=new Map(previous);
            for(const reference of state!.references)if(state!.generationSpecs.find(s=>s.id===reference.targetSpecId)?.ownerNodeId===id)
              next.set(reference.id,{key:referenceKey(state!,reference),failed:true});
            return next;
          });
        }
      }
    }
    void Promise.all(Array.from({length:Math.min(4,targets.length)},worker));
    return ()=>abort.abort();
  },[enabled,dependency,projectId,tick]);
  useEffect(()=>{
    if(!selected||!state)return;
    const reference=state.references.find(r=>r.id===selected),targetId=state.generationSpecs.find(s=>s.id===reference?.targetSpecId)?.ownerNodeId;
    if(timelineRelations(state).some(r=>r.id===selected))return;
    if(!reference||!state.nodes.find(n=>n.id===reference.sourceNodeId)?.presentation.visible||
      !state.nodes.find(n=>n.id===targetId)?.presentation.visible)setSelected(null);
  },[state,selected]);
  const edges=useMemo<ReferenceEdge[]>(()=>{
    if(!state)return [];
    const nodes=new Map(state.nodes.map(n=>[n.id,n])),owners=new Map(state.generationSpecs.map(s=>[s.id,s.ownerNodeId]));
    const pairs=new Set(state.references.map(r=>r.sourceNodeId+':'+owners.get(r.targetSpecId)));
    const generationEdges=state.references.flatMap(reference=>{
      const source=nodes.get(reference.sourceNodeId),target=nodes.get(owners.get(reference.targetSpecId)??'');
      if(!source?.presentation.visible||!target?.presentation.visible)return [];
      const cached=cache.get(reference.id),status=cached?.key===referenceKey(state,reference)?cached.entry:undefined;
      const derived=status?.state??'unknown';
      return [{id:reference.id,source:source.id,target:target.id,sourceHandle:'out',targetHandle:'in',type:'reference' as const,
        selected:selected===reference.id,selectable:true,reconnectable:false,
        data:{state:derived,label:`${source.title} → ${target.title} · ${
          cached?.key===referenceKey(state,reference)&&cached.failed?'参考状态暂不可用':statusLabel(status)}`,
          bidirectional:source.id!==target.id&&pairs.has(target.id+':'+source.id)},
        style:{stroke:'var(--reference-line-color)',strokeWidth:2,strokeDasharray:derived==='matched'?undefined:'6 5'}}];
    });
    const deleted=new Set(state.assetDeletions.map(a=>a.assetId));
    const timelineEdges:ReferenceEdge[]=timelineRelations(state).flatMap(edge=>{
      const source=nodes.get(edge.source),target=nodes.get(edge.target);if(!source?.presentation.visible||!target?.presentation.visible)return [];
      const unavailable=edge.assetIds.some(id=>deleted.has(id));
      return [{id:edge.id,source:edge.source,target:edge.target,sourceHandle:'out',targetHandle:'in',type:'reference' as const,selected:selected===edge.id,selectable:true,reconnectable:false,
        data:{state:unavailable?'unavailable' as const:'matched' as const,label:`${source.title} → ${target.title} · ${edge.clipIds.length} 个片段`,bidirectional:false},
        style:{stroke:'var(--reference-line-color)',strokeWidth:2,strokeDasharray:unavailable?'6 5':undefined}}];
    });
    return [...generationEdges,...timelineEdges];
  },[state,cache,selected]);

  function notify(message:string){center.notify({key:'reference-interaction',projectId,message,level:'warning'})}
  function issue(connection:Connection,baseline=live.current.snapshot){
    if(connection.sourceHandle!=='out'||connection.targetHandle!=='in')return 'SAME_PORT';
    return baseline?connectionIssue(baseline,profiles,connection.source,connection.target):'NOT_FOUND';
  }
  async function connect(connection:Connection,baseline:ProjectProjectState){
    const reason=issue(connection,baseline);if(reason){notify(referenceMessages[reason]??reason);return}
    if(!enabled)return;
    if(baseline.nodes.find(n=>n.id===connection.target)?.kind==='timeline'){
      const source=baseline.nodes.find(n=>n.id===connection.source)!;
      await controller.mutateCanvas({contractVersion:1,projectId:baseline.project.id,operationId:crypto.randomUUID(),command:'timeline.edit',
        expectedVersions:[...timelineVersions(baseline,connection.target),{objectType:'node',id:source.id,revision:source.revision}],
        payload:{nodeId:connection.target,operation:{key:'add',sourceNodeId:source.id,sourceResultVersionId:source.currentResultVersionId!}}});setSelected(null);return;
    }
    const receipt=await controller.mutateCanvas({contractVersion:1,projectId:baseline.project.id,operationId:crypto.randomUUID(),
      command:'reference.add',expectedVersions:referenceVersions(baseline,connection.target),payload:{sourceNodeId:connection.source,
        targetNodeId:connection.target,role:'reference'}});
    if(receipt)setSelected(null);
  }
  async function remove(referenceId:string,baseline?:ProjectProjectState){
    const current=controller.getState();if(!enabled||current.saving||current.pending||!current.snapshot)return;
    const snapshot=baseline??current.snapshot;if(current.snapshot.project.id!==snapshot.project.id)return;
    const timeline=timelineRelations(snapshot).find(r=>r.id===referenceId);
    if(timeline){
      const execute=()=>controller.mutateCanvas({contractVersion:1,projectId:snapshot.project.id,operationId:crypto.randomUUID(),command:'timeline.edit',expectedVersions:timelineVersions(snapshot,timeline.target),
        payload:{nodeId:timeline.target,operation:{key:'source.remove',sourceNodeId:timeline.source,confirmedCount:timeline.clipIds.length}}});
      if(timeline.clipIds.length>1){let notice:number|null=null;const close=()=>{if(notice!==null)center.dismiss(notice)};
        notice=center.notify({key:'timeline-remove-source',message:`移除该来源的 ${timeline.clipIds.length} 个片段？素材文件与来源节点保留。`,persistent:true,
          confirmation:{id:'timeline-source',title:'移除时间线来源',onCancel:close},actions:[{label:'取消',run:close},{label:'确认',run:async()=>{await execute();close()}}]});
      }else await execute();return;
    }
    const reference=snapshot.references.find(r=>r.id===referenceId),targetId=snapshot.generationSpecs.find(s=>s.id===reference?.targetSpecId)?.ownerNodeId;
    if(!reference||!targetId){notify(referenceMessages.NOT_FOUND);return}
    const common={contractVersion:1 as const,projectId:snapshot.project.id,operationId:crypto.randomUUID(),
      expectedVersions:referenceVersions(snapshot,targetId,reference.id)};
    await controller.mutateCanvas({...common,command:'reference.remove',payload:{referenceId}});
  }
  function selectChanges(changes:EdgeChange<ReferenceEdge>[]){
    for(const change of changes)if(change.type==='select')setSelected(previous=>change.selected?change.id:previous===change.id?null:previous);
  }
  function targetLocked(reference:CoreReference){
    const targetId=state?.generationSpecs.find(s=>s.id===reference.targetSpecId)?.ownerNodeId;
    return state?.nodes.find(n=>n.id===targetId)?.locked??true;
  }
  return {edges,selected:edges.some(edge=>edge.id===selected)?selected:null,select:setSelected,onEdgesChange:selectChanges,issue,connect,remove,notify,targetLocked};
}
