import type {SkillsAction,SkillsActionResponse,SkillsGetRequest,SkillsGetResponse,SkillsListRequest,SkillsListResponse,SkillsImportPreviewRequest,SkillsImportPreviewResponse,RuntimeErrorResponse} from '@opendirector/contracts';
import {sessionFetch,SubmissionError} from './local';
import {checked} from './contracts';
async function post<T>(path:string,request:unknown,requestDef:string,responseDef:string,signal?:AbortSignal):Promise<T>{
  checked(requestDef,request);
  const response=await sessionFetch('/api/v1/skills/'+path,{method:'POST',signal,headers:{'Content-Type':'application/json'},body:JSON.stringify(request)});
  const value=await response.json();
  if(!response.ok)throw new SubmissionError(checked<RuntimeErrorResponse>('RuntimeErrorResponse',value));
  return checked<T>(responseDef,value);
}
export const listSkills=(request:SkillsListRequest,signal?:AbortSignal)=>post<SkillsListResponse>('list',request,'SkillsListRequest','SkillsListResponse',signal);
export async function getSkill(request:SkillsGetRequest,signal?:AbortSignal){
  const value=await post<SkillsGetResponse>('get',request,'SkillsGetRequest','SkillsGetResponse',signal);
  if(value.skill.skillId!==request.skillId||request.version!==null&&value.skill.version!==request.version)throw Error('技能响应身份或版本不一致。');return value;
}
export async function previewSkill(request:SkillsImportPreviewRequest,signal?:AbortSignal){
  const value=await post<SkillsImportPreviewResponse>('preview',request,'SkillsImportPreviewRequest','SkillsImportPreviewResponse',signal);
  if((value.target?.skillId??null)!==request.targetSkillId)throw Error('技能预检目标不一致。');return value;
}
export async function actSkill(request:SkillsAction){
  const value=await post<SkillsActionResponse>('action',request,'SkillsAction','SkillsActionResponse');
  if(value.operationId!==request.operationId||value.action!==request.action||value.skill.source!=='user'||request.action!=='copy'&&request.skillId!==null&&value.skill.skillId!==request.skillId)throw Error('技能操作回执身份不一致，请核对原操作。');return value;
}
export async function downloadSkill(request:SkillsGetRequest){
  const value=await getSkill(request);
  const link=document.createElement('a');
  link.href=`/api/v1/skills/${value.skill.skillId}/versions/${value.skill.version}/download`;link.download='';
  document.body.append(link);link.click();link.remove();
}
export async function skillFile(file:File){
  if(file.size>2*1024*1024)throw Error('技能文件超过 2 MiB。');
  const raw=new Uint8Array(await file.arrayBuffer());let binary='';for(let i=0;i<raw.length;i+=8192)binary+=String.fromCharCode(...raw.subarray(i,i+8192));
  return {filename:file.name,contentBase64:btoa(binary)};
}
