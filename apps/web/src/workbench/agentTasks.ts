import type {AssistantJobObservation,AssistantJobWait,AssistantToolCall,AssistantToolsJobView} from '@opendirector/contracts';
export function collectTasks(calls:AssistantToolCall[],observations:AssistantJobObservation[],waits:AssistantJobWait[]){
  const values=new Map<string,AssistantToolsJobView>();
  const add=(task:AssistantToolsJobView|undefined|null)=>{if(task&&typeof task.jobId==='string'&&(!values.has(task.jobId)||values.get(task.jobId)!.revision<=task.revision))values.set(task.jobId,task)};
  for(const c of calls){if(c.status!=='succeeded'||c.result?.status!=='succeeded'||!['job_list','job_get','await_jobs','job_cancel','job_reconcile','job_resume','creation_submit','media_edit','timeline_render','asset_import_url','motion_render','motion_extract_frame','motion_repair','motion_inspect'].includes(c.intent.name))continue;
    const data=c.result.data as {task?:AssistantToolsJobView|null;tasks?:AssistantToolsJobView[];items?:AssistantToolsJobView[];waitResult?:{tasks:AssistantToolsJobView[]}|null}|null;
    add(data?.task);for(const task of data?.waitResult?.tasks??data?.tasks??data?.items??[])add(task);
  }
  for(const observation of observations)add(observation.observation);
  const waiting=new Set(waits.filter(w=>w.state==='waiting').flatMap(w=>w.jobIds));
  return [...values.values()].map(task=>({task,waiting:waiting.has(task.jobId)}));
}
export function adoptionText(task:AssistantToolsJobView){
  if(!task.outputCount)return '';
  if(task.outputCount>1&&task.currentOutputAdoptedCount!==undefined)return `正式产物 ${task.outputCount} 项 · 当前采用 ${task.currentOutputAdoptedCount}/${task.outputCount} 项`;
  return `正式产物 ${task.outputCount} 项 · ${task.currentOutputAdopted?'当前已采用':'产物已保留，当前未采用'}`;
}
export function cancellationText(task:AssistantToolsJobView){
  if(task.kind==='asset_import')return task.status==='cancelled'?'素材下载任务已取消':'已请求取消素材下载任务';
  if(['timeline_render','motion_render'].includes(task.kind))return task.status==='cancelled'?'本地渲染任务已取消':'已请求取消本地渲染任务';
  if(task.kind==='media_edit')return task.status==='cancelled'?'本地编辑任务已取消':'已请求取消本地编辑任务';
  return task.remoteCancellation==='confirmed'?'远端取消已确认':task.remoteCancellation==='unsupported'?'远端取消不受支持':task.remoteCancellation==='unknown'?'远端取消结果待核对':'已请求取消，尚不代表远端停止';
}
/** Preserve immutable observations while displaying current canvas selection facts. */
export function withCurrentAdoption(task:AssistantToolsJobView,selections:ReadonlySet<string>|null){
  if(!selections||task.outputs.length!==task.outputCount)return task;
  const count=task.outputs.filter(o=>selections.has(o.resultVersionId)).length;
  return {...task,currentOutputAdopted:count>0,currentOutputAdoptedCount:count};
}
