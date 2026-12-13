import type {CanvasSearchResponse,RuntimeErrorResponse} from '@opendirector/contracts';
import {checked} from './contracts';
import {sessionFetch,SubmissionError} from './local';

export async function searchNodes(projectId:string,payload:object={},signal?:AbortSignal):Promise<CanvasSearchResponse>{
  const input=checked('CanvasQuery',{contractVersion:1,projectId,query:'node.search',payload});
  const response=await sessionFetch('/api/v1/query',{method:'POST',signal,headers:{'Content-Type':'application/json'},body:JSON.stringify(input)});
  if(!response.ok)throw new SubmissionError(checked<RuntimeErrorResponse>('RuntimeErrorResponse',await response.json()));
  const value=checked<CanvasSearchResponse>('CanvasSearchResponse',await response.json());
  if(value.projectId!==projectId||value.items.some(({node,asset})=>node.projectId!==projectId||asset&&asset.projectId!==projectId))
    throw new Error('节点搜索工程身份不匹配');
  return value;
}
