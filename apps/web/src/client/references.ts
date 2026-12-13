import type {CanvasReferenceStatusResponse,CanvasReferenceCandidatesResponse} from '@opendirector/contracts';
import {canvasQuery} from './canvas';

export type ReferenceDirection='upstream'|'downstream';
export async function readReferenceStatus(projectId:string,targetNodeId:string,signal?:AbortSignal):Promise<CanvasReferenceStatusResponse>{
  const value=await canvasQuery<CanvasReferenceStatusResponse>(projectId,'reference.status',{targetNodeId},'CanvasReferenceStatusResponse',signal);
  if(value.targetNodeId!==targetNodeId||value.items.some(item=>item.targetNodeId!==targetNodeId||
    item.reference.projectId!==projectId||item.reference.targetSpecId!==value.specId))throw new Error('参考状态身份不匹配');
  return value;
}
export async function readReferenceCandidates(projectId:string,anchorNodeId:string,direction:ReferenceDirection,signal?:AbortSignal):Promise<CanvasReferenceCandidatesResponse>{
  const value=await canvasQuery<CanvasReferenceCandidatesResponse>(projectId,'reference.candidates',
    {anchorNodeId,direction},'CanvasReferenceCandidatesResponse',signal);
  if(value.anchorNodeId!==anchorNodeId||value.direction!==direction)throw new Error('参考候选身份不匹配');
  return value;
}
export interface ConnectedMenu {anchorNodeId:string;direction:ReferenceDirection}
