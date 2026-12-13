import type {JobsGetResponse,JobsListResponse,JobsListPayload,JobsObservation,JobsControlCommand,ProjectJob} from '@opendirector/contracts';
import {canvasQuery} from './canvas';
import {checked} from './contracts';

export function jobBucket(job:ProjectJob):'active'|'attention'|'finished'{
  const terminal=['succeeded','failed','cancelled'].includes(job.status);
  if(job.submission.state==='unknown'||job.submission.state==='submitting'&&job.status!=='running'||['requested','unknown'].includes(job.remoteCancellation)||
    job.status==='interrupted'||!terminal&&job.dispatch?.state==='held'||
    job.controlRequests?.some(c=>['pending','running'].includes(c.state)))return 'attention';
  return terminal?'finished':'active';
}
export function jobLabel(job:ProjectJob):string{
  if(job.status==='interrupted'&&job.checkpoint?.registrationError)return '保存失败';
  if(!['succeeded','failed','cancelled'].includes(job.status)&&job.cancelRequested)
    return ['unknown','requested'].includes(job.remoteCancellation)?'取消状态待核对':'取消处理中';
  if(job.status==='queued'&&job.dispatch?.state==='held')return job.dispatch.reason==='executor_unavailable'?'执行器不可用':'等待继续';
  if(job.status==='interrupted')return job.phase==='awaiting_registration'?'等待保存结果':job.phase==='awaiting_reconciliation'?'等待核对':job.checkpoint?.recovery?.mode==='download_outputs'?'下载待继续':'任务已中断';
  return {queued:'排队中',running:'进行中',succeeded:'已完成',failed:'失败',cancelled:'已取消',interrupted:'任务已中断'}[job.status];
}
export function jobAlert(job:ProjectJob):{level:'error'|'warning';message:string;persistent:boolean}|null{
  if(job.status==='interrupted'&&job.checkpoint?.registrationError)
    return {level:'error',message:job.checkpoint.registrationError.message,persistent:true};
  if(job.status==='failed'&&job.error)return {level:'error',message:job.error.message,persistent:Array.from(job.error.message).length>160||job.error.message.includes('\n')};
  if(job.status!=='interrupted')return null;
  const message=job.phase==='awaiting_registration'?'结果等待保存，请在任务面板查看状态；不会重新生成。':
    job.checkpoint?.recovery?.mode==='download_outputs'?'结果下载已暂停，可在任务面板继续下载；不会重新生成。':
    '任务已中断，原结果已保留，请在任务面板查看状态；不会自动重新提交。';
  return {level:'warning',message:(job.error?job.error.message+'\n':'')+message,persistent:!!job.error};
}
/** Shared display vocabulary for every task, including future audio adapters. Keep factual phase keys unchanged. */
const phases:Record<string,string>={processing:'正在处理',queued:'等待执行',starting:'正在准备输入',generating:'正在生成',uploading:'正在上传参考',submitting:'正在提交生成',remote_queued:'等待生成',remote_running:'正在生成',downloading:'正在下载结果',
  motion_requesting:'正在生成分镜',motion_parsing:'正在读取生成结果',motion_checking:'正在检查分镜',motion_probing:'正在试绘分镜',motion_repairing:'正在修复分镜',motion_reviewing:'正在检查画面效果',motion_publishing:'正在保存结果',motion_outputs_ready:'正在保存结果',
  outputs_ready:'正在保存结果',awaiting_registration:'正在保存结果',awaiting_reconciliation:'等待核对远端状态',
  outputs_registered:'结果已保留',completed:'已完成',failed:'失败',cancelled:'已取消'};
export function jobPhaseLabel(job:ProjectJob):string{
  if(['succeeded','failed','cancelled'].includes(job.status))return '';
  if(job.status==='interrupted'||job.cancelRequested||job.status==='queued'&&job.dispatch?.state==='held')return jobLabel(job);
  if(job.kind==='motion_render')return ({motion_preparing:'正在准备分镜',motion_drawing:'正在逐帧绘制与编码',motion_encoding:'正在完成编码',motion_validating:'正在校验输出',awaiting_registration:'正在交付输出'} as Record<string,string>)[job.phase]??phases[job.phase]??jobLabel(job);
  if(job.kind==='motion_inspect')return ({motion_inspecting:'正在检查动效画面',motion_inspection_ready:'正在保存检查证据'} as Record<string,string>)[job.phase]??phases[job.phase]??jobLabel(job);
  if(job.kind==='asset_import')return ({downloading:'正在下载素材',validating:'正在校验媒体',importing:'正在导入画布'} as Record<string,string>)[job.phase]??phases[job.phase]??jobLabel(job);
  return phases[job.phase]??jobLabel(job);
}
export function schedulingLabel(observation:JobsObservation):string{
  const reason=observation.scheduling?.waitReason;
  return reason?({resources:'等待执行资源',dependencies:'等待前置步骤',remote:'等待远端结果',worker:'等待执行名额',
    queued:'等待调度',executing:'',finished:'',needs_attention:''} as const)[reason]:'';
}
export const jobReasons:Record<string,string>={JOB_ARCHIVED:'归档历史仅供查阅，请重新发起新任务',JOB_FINISHED:'任务已结束',CANCELLATION_PENDING:'取消请求处理中',EXECUTOR_UNAVAILABLE:'原执行器不可用',
  JOB_REGISTRATION_IN_PROGRESS:'系统正在保存结果，无需手动操作',JOB_DOWNLOAD_BASIS_MISSING:'缺少已接收的结果下载依据',
  JOB_CANCEL_UNSUPPORTED:'原执行器不支持取消',JOB_RECONCILIATION_REQUIRED:'需要先核对原远端状态',JOB_CONTROL_PENDING:'控制请求处理中',
  JOB_RECONCILIATION_NOT_NEEDED:'当前无需核对远端状态',JOB_RECONCILIATION_UNSUPPORTED:'原执行器不支持核对',JOB_NOT_INTERRUPTED:'当前任务无需继续',
  JOB_RECOVERY_BASIS_MISSING:'缺少安全恢复依据',JOB_REMOTE_ID_MISSING:'缺少原远端任务身份',JOB_RECOVERY_UNSUPPORTED:'原执行器不支持该恢复方式',
  JOB_RESTART_UNSAFE:'已有执行事实，不可重新开始',TARGET_LOCKED:'目标已锁定',TARGET_DELETED:'目标已删除',TARGET_MISMATCH:'目标身份已变化',
  SELECTION_CHANGED:'用户已修改内容或切换版本',RUN_SUPERSEDED:'已有更新的运行',CONFIGURATION_CHANGED:'配置或参考已变化',INPUTS_CHANGED:'当前输入已变化',
  OTHER_CANDIDATE_SELECTED:'已选择其他候选',TASK_FAILED:'任务失败，结果保留',TASK_CANCELLED:'任务已取消，结果保留',TASK_INTERRUPTED:'任务状态尚未完整确认'};
export function assertObservation(projectId:string,value:JobsObservation,jobId?:string){
  if(value.job.projectId!==projectId||jobId&&value.job.id!==jobId)throw new Error('任务响应身份不匹配');
  return value;
}
export async function listJobs(projectId:string,payload:JobsListPayload={},signal?:AbortSignal){
  const value=await canvasQuery<JobsListResponse>(projectId,'job.list',payload,'JobsListResponse',signal);
  const ids=new Set<string>();
  for(const item of value.items){assertObservation(projectId,item);if(ids.has(item.job.id))throw new Error('任务列表身份重复');ids.add(item.job.id);
    if(payload.targetNodeId&&item.job.targetNodeId!==payload.targetNodeId)throw new Error('任务目标身份不匹配')}
  return value;
}
async function derivedOutputNode(jobId:string,name:string){
  const uuid=Uint8Array.from(jobId.replaceAll('-','').match(/../g)!,s=>parseInt(s,16));
  const encoded=new TextEncoder().encode(name),bytes=new Uint8Array(uuid.length+encoded.length);bytes.set(uuid);bytes.set(encoded,uuid.length);
  const hash=new Uint8Array(await crypto.subtle.digest('SHA-1',bytes)).slice(0,16);hash[6]=(hash[6]&15)|80;hash[8]=(hash[8]&63)|128;
  const hex=Array.from(hash,v=>v.toString(16).padStart(2,'0')).join('');return `${hex.slice(0,8)}-${hex.slice(8,12)}-${hex.slice(12,16)}-${hex.slice(16,20)}-${hex.slice(20)}`;
}
export async function getJob(projectId:string,jobId:string,signal?:AbortSignal){
  const value=await canvasQuery<JobsGetResponse>(projectId,'job.get',{jobId},'JobsGetResponse',signal);
  const job=assertObservation(projectId,value.task,jobId).job,snapshot=value.inputSnapshot;
  if(job.kind==='task_plan'){
    if(snapshot!==null||job.targetNodeId!==null||job.outputs.length||value.adoptions.length||!job.plan)throw new Error('任务计划身份不匹配');
    return value;
  }
  if(job.kind==='asset_import'){
    if(snapshot!==null||job.targetNodeId!==null||value.adoptions.some(a=>a.projectId!==projectId||a.jobId!==jobId||!job.outputs.some(o=>o.resultVersionId===a.resultVersionId)))throw new Error('网络导入任务依据身份不匹配');
    return value;
  }
  if(!snapshot)throw new Error('任务缺少固定输入');
  if(snapshot.id!==job.inputSnapshotId||snapshot.projectId!==projectId||snapshot.operationId!==job.operationId||snapshot.jobKind!==job.kind||snapshot.configuration.type!==job.kind||
    snapshot.targetNode.nodeId!==job.targetNodeId||value.adoptions.some(a=>a.projectId!==projectId||a.jobId!==jobId||a.nodeId!==job.targetNodeId&&snapshot.configuration.type!=='motion_render'&&!(snapshot.configuration.type==='media_edit'&&'operation' in snapshot.configuration&&snapshot.configuration.operation.key==='video.extract_frames')||!job.outputs.some(o=>o.resultVersionId===a.resultVersionId)))
    throw new Error('任务执行依据身份不匹配');
  if(snapshot.configuration.type==='media_edit'&&'operation' in snapshot.configuration&&snapshot.configuration.operation.key==='video.extract_frames'){
    for(const adoption of value.adoptions){const output=job.outputs.find(o=>o.resultVersionId===adoption.resultVersionId)!;
      if(adoption.nodeId!==await derivedOutputNode(job.id,'frame-node/'+output.outputIndex))throw new Error('派生图片身份不匹配');}
  }
  if(snapshot.configuration.type==='timeline_render'&&job.outputNodeId&&(snapshot.configuration.delivery!=='video_node'||job.outputNodeId!==await derivedOutputNode(job.id,'timeline-video-node/0')))throw new Error('时间线输出节点身份不匹配');
  if(snapshot.configuration.type==='motion_render'){
    const delivery=snapshot.configuration.output?.delivery??'video_node';
    if(job.outputNodeId&&(delivery!=='video_node'||job.outputNodeId!==await derivedOutputNode(job.id,'motion-video-node/0')))throw new Error('动效输出节点身份不匹配');
    for(const adoption of value.adoptions){const output=job.outputs.find(o=>o.resultVersionId===adoption.resultVersionId)!;
      if(delivery==='download'||delivery==='video_node'&&output.outputIndex!==0||adoption.nodeId!==await derivedOutputNode(job.id,(delivery==='image_node'?'motion-image-node/':'motion-video-node/')+output.outputIndex))throw new Error('动效产物身份不匹配');}
  }
  return value;
}
export function jobControl(observation:JobsObservation,action:'cancel'|'reconcile'|'resume',operationId=crypto.randomUUID()):JobsControlCommand{
  checked('JobsObservation',observation);
  return checked('JobsControlCommand',{contractVersion:1,projectId:observation.job.projectId,operationId,command:'job.'+action,
    expectedVersions:[{objectType:'job',id:observation.job.id,revision:observation.job.revision}],payload:{jobId:observation.job.id}});
}
