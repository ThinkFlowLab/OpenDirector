import type {MotionLibraryListRequest,MotionLibraryListResponse,MotionLibraryGetRequest,MotionLibraryGetResponse,MotionLibrarySaveRequest,MotionLibraryDeleteRequest,MotionLibraryActionResponse,MotionLibraryItem,RuntimeErrorResponse} from '@opendirector/contracts';
import {sessionFetch,SubmissionError} from './local';
import {checked} from './contracts';
import type {MotionPreviewSource} from '../motion/previewSource';

async function post<T>(path:string,request:unknown,input:string,output:string,signal?:AbortSignal):Promise<T>{
  checked(input,request);
  const response=await sessionFetch('/api/v1/motion-library/'+path,{method:'POST',signal,headers:{'Content-Type':'application/json'},body:JSON.stringify(request)});
  if(response.status>=500&&(path==='save'||path==='delete'))throw Error('动效库操作结果待核对，请保留并核对原请求。');
  const value=await response.json();
  if(!response.ok)throw new SubmissionError(checked<RuntimeErrorResponse>('RuntimeErrorResponse',value));
  return checked<T>(output,value);
}
export const listMotionLibrary=(value:MotionLibraryListRequest,signal?:AbortSignal)=>post<MotionLibraryListResponse>('list',value,'MotionLibraryListRequest','MotionLibraryListResponse',signal);
export async function getMotionLibrary(value:MotionLibraryGetRequest,signal?:AbortSignal){
  const result=await post<MotionLibraryGetResponse>('get',value,'MotionLibraryGetRequest','MotionLibraryGetResponse',signal);
  if(result.item.libraryId!==value.libraryId||value.version!==null&&result.item.version!==value.version||result.program.sourceFingerprint!==result.item.bundleFingerprint)throw Error('动效库响应身份或版本不一致。');
  return result;
}
async function action(path:'save'|'delete',value:MotionLibrarySaveRequest|MotionLibraryDeleteRequest){
  const result=await post<MotionLibraryActionResponse>(path,value,path==='save'?'MotionLibrarySaveRequest':'MotionLibraryDeleteRequest','MotionLibraryActionResponse');
  const version=path==='delete'?value.expectedVersion:value.libraryId===null?1:(value.expectedVersion??0)+1;
  if(result.operationId!==value.operationId||result.action!==path||result.item.source!=='user'||value.libraryId!==null&&result.item.libraryId!==value.libraryId||result.item.version!==version)throw Error('动效库操作回执身份不一致，请核对原操作。');
  return result;
}
export const saveMotionLibrary=(value:MotionLibrarySaveRequest)=>action('save',value);
export const deleteMotionLibrary=(value:MotionLibraryDeleteRequest)=>action('delete',value);
export function libraryMotionSource(item:MotionLibraryItem):MotionPreviewSource{
  return {key:`library:${item.libraryId}:${item.version}:${item.fingerprint}`,identity:item.libraryId,
    readProgram:async signal=>{
      const value=await getMotionLibrary({contractVersion:1,libraryId:item.libraryId,version:item.version},signal);
      if(value.item.fingerprint!==item.fingerprint)throw Error('动效库内容依据不一致。');
      return value.program;
    },
    readResource:(ref,signal)=>sessionFetch(`/api/v1/motion-library/${item.libraryId}/versions/${item.version}/resources/${ref.assetId}`,{signal})};
}
export const previewMotionLibrarySave=(name:string)=>post<import('@opendirector/contracts').MotionLibrarySavePreviewResponse>('preview',{contractVersion:1,name},'MotionLibrarySavePreviewRequest','MotionLibrarySavePreviewResponse');
