import type {ProjectArchiveExportRequest,ProjectArchiveImportRequest,ProjectArchiveTask,ProjectArchiveTaskList,ProjectArchivePreview,ProjectArchiveTranscript,RuntimeErrorResponse} from '@opendirector/contracts';
import {checked} from './contracts';
import {sessionFetch,SubmissionError} from './local';

export type ArchiveRequest=ProjectArchiveExportRequest|ProjectArchiveImportRequest;
async function read<T>(path:string,definition:string,options:RequestInit={}):Promise<T>{
  const response=await sessionFetch('/api/v1/project-archives/'+path,options);
  const value=await response.json();
  if(!response.ok)throw new SubmissionError(checked<RuntimeErrorResponse>('RuntimeErrorResponse',value));
  return checked<T>(definition,value);
}
export const archiveTasks=()=>read<ProjectArchiveTaskList>('tasks','ProjectArchiveTaskList');
export const archiveTask=async(id:string)=>{
  const task=await read<ProjectArchiveTask>('tasks/'+id,'ProjectArchiveTask');
  if(task.operationId!==id)throw Error('归档操作回执身份不一致，请核对原操作。');return task;
};
export const archiveTranscript=(id:string)=>read<ProjectArchiveTranscript>('projects/'+id+'/transcript','ProjectArchiveTranscript');
export const startArchive=(kind:'export'|'import',request:ArchiveRequest)=>{
  checked(kind==='export'?'ProjectArchiveExportRequest':'ProjectArchiveImportRequest',request);
  return read<ProjectArchiveTask>(kind,'ProjectArchiveTask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(request)}).then(task=>{if(task.operationId!==request.operationId||task.kind!==kind)throw Error('归档操作回执身份不一致，请核对原操作。');return task});
};
export const acknowledgeArchive=(id:string)=>read<ProjectArchiveTask>('acknowledge','ProjectArchiveTask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({contractVersion:1,operationId:id})});
export const cancelArchive=(id:string)=>read<ProjectArchiveTask>('cancel','ProjectArchiveTask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({contractVersion:1,operationId:id})});
export const uploadArchive=(file:File,id:string,signal:AbortSignal)=>{
  if(file.size>8*1024**3)throw Error('工程包超过 8 GiB。');
  return read<ProjectArchivePreview>('uploads/'+id,'ProjectArchivePreview',{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file,signal}).then(value=>{if(value.uploadId!==id)throw Error('上传回执身份不一致，请重新选择文件。');return value});
};
export const previewArchive=(id:string)=>read<ProjectArchivePreview>('uploads/'+id,'ProjectArchivePreview');

/** Issue the existing authenticated download without buffering the archive. */
export async function downloadProjectArchive(operationId:string){
  const task=await archiveTask(operationId);
  if(task.kind!=='export'||task.status!=='succeeded'||!task.filename)throw Error('工程包尚未准备完成，请核对原导出。');
  const url='/api/v1/project-archives/tasks/'+operationId+'/download';
  const response=await sessionFetch(url,{method:'HEAD'});
  if(!response.ok)throw Error('工程包暂不可用或已过期，请重新保存或重新导出。');
  const link=document.createElement('a');link.href=url;link.download=task.filename;
  document.body.append(link);link.click();link.remove();
}
