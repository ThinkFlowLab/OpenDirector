import type {CanvasTimelineGetResponse,CanvasTimelinePlanResponse,CommandsTimelineEditCommand,CommandsTimelineOperation,CoreNode} from '@opendirector/contracts';
import {canvasQuery} from './canvas';
import {checked} from './contracts';
export const TIMELINE_TICKS=35280000;
export function readTimeline(projectId:string,nodeId:string,signal?:AbortSignal){
  return canvasQuery<CanvasTimelineGetResponse>(projectId,'timeline.get',{nodeId},'CanvasTimelineGetResponse',signal).then(value=>{
    if(value.node.id!==nodeId||value.document.ownerNodeId!==nodeId||value.subtitle.ownerNodeId!==nodeId||value.node.binding.role!=='editor'||value.node.binding.documentId!==value.document.id)throw new Error('时间线文档身份不匹配。');
    return value;
  });
}
export function readTimelinePlan(projectId:string,nodeId:string,signal?:AbortSignal){
  return canvasQuery<CanvasTimelinePlanResponse>(projectId,'timeline.plan',{nodeId},'CanvasTimelinePlanResponse',signal);
}
export function timelineEdit(base:CanvasTimelineGetResponse,operation:CommandsTimelineOperation,sources:CoreNode[]=[]):CommandsTimelineEditCommand{
  return checked('CommandsTimelineEditCommand',{contractVersion:1,operationId:crypto.randomUUID(),projectId:base.projectId,command:'timeline.edit',
    expectedVersions:[...base.expectedVersions,...sources.map(n=>({objectType:'node',id:n.id,revision:n.revision}))],payload:{nodeId:base.nodeId,operation}});
}
