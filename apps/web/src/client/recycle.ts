import type {RecycleEmptyRequest,RecycleEmptyBatch,RuntimeErrorResponse} from '@opendirector/contracts';
import {checked} from './contracts';
import {sessionFetch,SubmissionError} from './local';

async function response(response:Response,operationId:string):Promise<RecycleEmptyBatch>{
  if(!response.ok)throw new SubmissionError(checked<RuntimeErrorResponse>('RuntimeErrorResponse',await response.json()));
  const value=checked<RecycleEmptyBatch>('RecycleEmptyBatch',await response.json());
  if(value.operationId!==operationId)throw Error('清理结果的请求身份不匹配，请核对原请求。');
  return value;
}
export async function startEmptyRecycle(request:RecycleEmptyRequest):Promise<RecycleEmptyBatch>{
  checked('RecycleEmptyRequest',request);
  return response(await sessionFetch('/api/v1/projects/trash/empty',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(request)}),request.operationId);
}
export async function getEmptyRecycle(operationId:string):Promise<RecycleEmptyBatch>{
  checked('CoreId',operationId);
  return response(await sessionFetch(`/api/v1/projects/trash/empty/${operationId}`),operationId);
}
export async function retryEmptyRecycle(operationId:string):Promise<RecycleEmptyBatch>{
  const request=checked('RecycleEmptyRetryRequest',{contractVersion:1,operationId});
  return response(await sessionFetch(`/api/v1/projects/trash/empty/${operationId}/retry`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(request)}),operationId);
}
