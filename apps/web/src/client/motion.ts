import type {MotionGetResponse,MotionAssetResponse,ProjectAsset,MotionEditCommand} from '@opendirector/contracts';
import {canvasQuery} from './canvas';
import {checked} from './contracts';
import type {WorkspaceController} from './workspace';

/** Flush active gestures/fields, then freeze a published authoring base for generation. */
export async function prepareMotionGeneration(controller:WorkspaceController,projectId:string,nodeId:string){
  if(!await controller.prepareEditor('motion.edit'))return false;
  const base=await readMotion(projectId,nodeId,{scope:'working',includeProgram:false,includeBundle:false});
  if(base.working?.conflict)throw Error('动效编辑依据已变化，请先核对工作草稿。');
  if(!base.working?.dirty)return true;
  const node=controller.getState().snapshot?.nodes.find(n=>n.id===nodeId);
  if(!node)return false;
  const receipt=await controller.mutateCanvas(motionEdit(base,{key:'publish'},node.selectionRevision));
  if(receipt?.outcome!=='applied')return false;
  await controller.sync.refresh(receipt.changeCursor);return true;
}

export async function readMotion(projectId:string,nodeId:string,options:{scope?:'formal'|'working';resultVersionId?:string;includeProgram?:boolean;includeBundle?:boolean;includeContent?:boolean}={},signal?:AbortSignal){
  const value=await canvasQuery<MotionGetResponse>(projectId,'motion.get',{nodeId,...options},'MotionGetResponse',signal);
  if(value.nodeId!==nodeId||value.projectId!==projectId||options.resultVersionId&&value.resultVersionId!==options.resultVersionId)
    throw new Error('动效分镜来源身份不匹配。');
  return value;
}

export function motionEdit(base:MotionGetResponse,operation:MotionEditCommand['payload']['operation'],selectionRevision:number):MotionEditCommand{
  return checked('MotionEditCommand',{contractVersion:1,projectId:base.projectId,operationId:crypto.randomUUID(),command:'motion.edit',
    expectedVersions:base.expectedVersions,payload:{nodeId:base.nodeId,baseResultVersionId:base.resultVersionId,
      baseSelectionRevision:selectionRevision,operation}});
}

/** Asset identity works for historical results and retained assets without an origin node. */
export async function readMotionAsset(asset:Pick<ProjectAsset,'projectId'|'id'|'kind'|'fingerprint'>,signal?:AbortSignal){
  const value=await canvasQuery<MotionAssetResponse>(asset.projectId,'motion.asset',{assetId:asset.id},'MotionAssetResponse',signal);
  if(asset.kind!=='motion'||value.projectId!==asset.projectId||value.assetId!==asset.id||value.fingerprint!==asset.fingerprint||
      value.program.sourceFingerprint!==asset.fingerprint)
    throw new Error('动效预览素材身份不匹配。');
  return value.program;
}

export async function motionPlan(projectId:string,nodeId:string,delivery:'image_node'|'video_node'|'download',options:{resultVersionId?:string;frame?:number;frames?:number[];width?:number;height?:number;background?:string}={},signal?:AbortSignal){
  return canvasQuery<import('@opendirector/contracts').MotionPlanResponse>(projectId,'motion.plan',{nodeId,delivery,includeProgram:false,includeBundle:false,...options},'MotionPlanResponse',signal);
}
