import type {CanvasMediaEditContextResponse,ProjectMediaEditOperation,CommandsMediaEditCommand} from '@opendirector/contracts';
import {canvasQuery} from './canvas';
import {checked} from './contracts';
export async function readMediaEdit(projectId:string,nodeId:string,signal?:AbortSignal){
  const value=await canvasQuery<CanvasMediaEditContextResponse>(projectId,'media.edit_context',{nodeId},'CanvasMediaEditContextResponse',signal);
  if(value.projectId!==projectId||value.nodeId!==nodeId||value.node.id!==nodeId||value.asset&&value.asset.projectId!==projectId||
    value.sourceResultVersionId!==value.node.currentResultVersionId||value.selectionRevision!==value.node.selectionRevision)
    throw new Error('编辑来源身份不匹配。');
  return value;
}
export function mediaEditCommand(context:CanvasMediaEditContextResponse,operation:ProjectMediaEditOperation):CommandsMediaEditCommand{
  if(!context.sourceResultVersionId)throw new Error('当前没有可编辑内容。');
  return checked('CommandsMediaEditCommand',{contractVersion:1,projectId:context.projectId,operationId:crypto.randomUUID(),command:'media.edit',
    expectedVersions:context.expectedVersions,payload:{nodeId:context.nodeId,sourceResultVersionId:context.sourceResultVersionId,
      selectionRevision:context.selectionRevision,operation}});
}
