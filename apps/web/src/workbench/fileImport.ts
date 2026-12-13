import schema from '@opendirector/contracts/schema';
import type {FilesFileImportPolicy,FilesUploadReceipt,RuntimeErrorResponse} from '@opendirector/contracts';
import {checked} from '../client/contracts';
import {sessionFetch,SubmissionError} from '../client/local';

export const fileImportPolicy=checked<FilesFileImportPolicy>('FilesFileImportPolicy',schema.$defs.FilesFileImportPolicy.const);
export const fileImportAccept=Object.values(fileImportPolicy.extensions).flat().map(ext=>'.'+ext).join(',');

export function validateImportFiles(files:Pick<File,'name'|'size'>[]):string[]{
  if(!files.length)return ['请选择需要导入的文件。'];
  if(files.length>fileImportPolicy.maxFiles)return ['每批最多导入 200 个文件。'];
  const extensions=new Set<string>(Object.values(fileImportPolicy.extensions).flat()),errors:string[]=[];
  for(const file of files){
    const ext=file.name.includes('.')?file.name.slice(file.name.lastIndexOf('.')+1).toLowerCase():'';
    if(!extensions.has(ext))errors.push(`${file.name}：不支持该格式`);
    else if(file.size>fileImportPolicy.maxFileBytes)errors.push(`${file.name}：超过单文件 2 GiB 限制`);
  }
  if(files.reduce((sum,file)=>sum+file.size,0)>fileImportPolicy.maxBatchBytes)errors.push('文件总大小超过 8 GiB，请分批导入');
  return errors;
}

export async function uploadImportFile(projectId:string,file:File,signal?:AbortSignal):Promise<FilesUploadReceipt>{
  const query=new URLSearchParams({kind:'auto',name:file.name});
  const response=await sessionFetch(`/api/v1/projects/${projectId}/uploads?${query}`,{method:'POST',signal,
    headers:{'Content-Type':'application/octet-stream'},body:file});
  if(!response.ok)throw new SubmissionError(checked<RuntimeErrorResponse>('RuntimeErrorResponse',await response.json()));
  const upload=checked<FilesUploadReceipt>('FilesUploadReceipt',await response.json());
  if(upload.projectId!==projectId)throw new Error('上传凭证不属于当前工程。');
  return upload;
}

export async function discardImportUploads(projectId:string,tokens:string[]){
  // The host rejects deletion of tokens claimed by pending publications.
  // Each deletion takes the same project publication lock, so serialize them.
  for(const token of tokens){
    try{await sessionFetch(`/api/v1/projects/${projectId}/uploads/${token}`,{method:'DELETE'})}catch{/* Unclaimed staging is safe to retain if the host is unavailable. */}
  }
}
