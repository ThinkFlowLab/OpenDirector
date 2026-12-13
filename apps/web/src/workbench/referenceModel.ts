import type {CoreNode,CoreReference,CoreObjectVersion,ProjectProjectState,RuntimeNodeTypeDefinition,CanvasReferenceStatusEntry} from '@opendirector/contracts';
import {timelineRelations,timelineVersions} from './timelineModel';
import type {ReferenceDirection} from '../client/references';

export const referenceMessages:Record<string,string>={
  TIMELINE_DUPLICATE:'已关联，可通过 + 重复添加。',NOT_FOUND:'节点或参考已不存在。',NODE_LOCKED:'目标节点已锁定，请先解锁。',CREATION_MODE_CONFLICT:'素材节点不能接收生成参考。',
  REFERENCE_TYPE_NOT_ALLOWED:'该节点类型尚未接入生成参考。',REFERENCE_DUPLICATE:'该参考已存在。',
  SAME_PORT:'请连接节点的右侧输出端和左侧输入端。',INPUT_MATCHED:'已使用当前参考',INPUT_CHANGED:'参考已变化',
  INPUT_NOT_READY:'参考内容尚未就绪',REFERENCE_UNAVAILABLE:'参考文件不可用',REFERENCE_ASSET_DELETED:'参考素材已删除',NOT_USED:'参考待使用',
  NO_GENERATION_EVIDENCE:'当前内容未使用生成参考',GENERATION_EVIDENCE_UNAVAILABLE:'无法核对历史输入',
};

/** Input handles and preliminary validation share the backend's binding policy. */
export function hasReferenceInput(node:CoreNode):boolean{
  return node.kind==='timeline'||node.kind==='motion'||['text','empty','generation'].includes(node.binding.role);
}
/** Preliminary feedback uses the server's derived participation projection. */
export function connectionIssue(state:ProjectProjectState,profiles:Map<string,RuntimeNodeTypeDefinition>,sourceId:string,targetId:string):string|null{
  const source=state.nodes.find(n=>n.id===sourceId),target=state.nodes.find(n=>n.id===targetId);
  if(!source||!target)return 'NOT_FOUND';
  if(target.locked)return 'NODE_LOCKED';
  if(target.kind==='timeline'){
    if(source.kind==='timeline'||!profiles.get(target.kind)?.inputKinds?.includes(source.kind))return 'REFERENCE_TYPE_NOT_ALLOWED';
    if(!source.currentResultVersionId)return 'INPUT_NOT_READY';
    if(timelineRelations(state).some(r=>r.source===sourceId&&r.target===targetId))return 'TIMELINE_DUPLICATE';
    return null;
  }
  if(source.kind==='timeline')return 'REFERENCE_TYPE_NOT_ALLOWED';
  if(!hasReferenceInput(target))return 'CREATION_MODE_CONFLICT';
  if(!profiles.get(source.kind)?.referenceTargets?.includes(target.kind))return 'REFERENCE_TYPE_NOT_ALLOWED';
  const specId='generationSpecId' in target.binding?target.binding.generationSpecId:null;
  if(state.references.some(r=>r.targetSpecId===specId&&r.sourceNodeId===sourceId&&r.role==='reference'))return 'REFERENCE_DUPLICATE';
  return null;
}
export function referenceVersions(state:ProjectProjectState,targetId:string,referenceId?:string):CoreObjectVersion[]{
  const target=state.nodes.find(n=>n.id===targetId);if(!target)throw new Error(referenceMessages.NOT_FOUND);
  if(target.kind==='timeline')return timelineVersions(state,targetId);
  const values:CoreObjectVersion[]=[{objectType:'node',id:target.id,revision:target.revision}];
  const specId='generationSpecId' in target.binding?target.binding.generationSpecId:null;
  if(specId){const spec=state.generationSpecs.find(s=>s.id===specId);if(!spec)throw new Error(referenceMessages.NOT_FOUND);
    values.push({objectType:'generation_spec',id:spec.id,revision:spec.revision})}
  if(referenceId){const ref=state.references.find(r=>r.id===referenceId&&r.targetSpecId===specId);if(!ref)throw new Error(referenceMessages.NOT_FOUND);
    values.push({objectType:'reference',id:ref.id,revision:ref.revision})}
  return values;
}
/** Layout/name changes may reuse evidence; changed content/references must never reuse a solid line. */
export function referenceKey(state:ProjectProjectState,reference:CoreReference):string{
  const targetId=state.generationSpecs.find(s=>s.id===reference.targetSpecId)?.ownerNodeId;
  return JSON.stringify([reference, state.nodes.find(n=>n.id===reference.sourceNodeId)?.currentResultVersionId,
    state.nodes.find(n=>n.id===targetId)?.currentResultVersionId]);
}
export function statusLabel(status?:CanvasReferenceStatusEntry):string{
  return status?referenceMessages[status.reason]??'参考状态未知':'正在核对参考状态';
}
export function connectedPosition(point:{x:number;y:number},size:{width:number;height:number},direction:ReferenceDirection,gap:number){
  return {x:direction==='downstream'?point.x+gap:point.x-size.width-gap,y:point.y-size.height/2};
}
/** Port-click creation finds space without moving existing cards or hiding their ports. Explicit drops keep their chosen position. */
export function availableConnectedPosition(position:{x:number;y:number},size:{width:number;height:number},occupied:{x:number;y:number;width:number;height:number}[]){
  const result={...position};
  for(let attempt=0;attempt<=occupied.length;attempt++){
    const overlaps=occupied.filter(box=>result.x<box.x+box.width+48&&result.x+size.width>box.x-48&&
      result.y<box.y+box.height+64&&result.y+size.height>box.y-64);
    if(!overlaps.length)break;
    result.y=Math.max(...overlaps.map(box=>box.y+box.height+64));
  }
  return result;
}
