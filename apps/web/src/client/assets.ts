import type {FilesAssetListResponse,FilesAssetGetResponse,FilesAssetUsagesResponse,FilesAssetSummaryResponse,FilesArchivePrepared,FilesAssetDeletePreviewResponse,FilesRecoveryReport,RuntimeErrorResponse} from '@opendirector/contracts';
import {checked} from './contracts';
import {assetContentUrl,sessionFetch,SubmissionError} from './local';

const definitions={'asset.list':'FilesAssetListResponse','asset.get':'FilesAssetGetResponse','asset.usages':'FilesAssetUsagesResponse','asset.summary':'FilesAssetSummaryResponse','assets.delete_preview':'FilesAssetDeletePreviewResponse'} as const;
type Responses={'asset.list':FilesAssetListResponse;'asset.get':FilesAssetGetResponse;'asset.usages':FilesAssetUsagesResponse;'asset.summary':FilesAssetSummaryResponse;'assets.delete_preview':FilesAssetDeletePreviewResponse};
export async function assetQuery<K extends keyof Responses>(projectId:string,query:K,payload:object={},signal?:AbortSignal):Promise<Responses[K]>{
  const input=checked('CanvasQuery',{contractVersion:1,projectId,query,payload});
  const response=await sessionFetch('/api/v1/query',{method:'POST',signal,headers:{'Content-Type':'application/json'},body:JSON.stringify(input)});
  if(!response.ok)throw new SubmissionError(checked<RuntimeErrorResponse>('RuntimeErrorResponse',await response.json()));
  const value=checked<Responses[K]>(definitions[query],await response.json());
  if(value.projectId!==projectId)throw new Error('素材查询工程身份不匹配');
  if(query==='assets.delete_preview'){
    const ids=(payload as {assetIds?:string[]}).assetIds,impact=(value as FilesAssetDeletePreviewResponse).impact;
    if(!ids||JSON.stringify(ids)!==JSON.stringify(impact.assetIds)||impact.items.some((item,i)=>item.asset.projectId!==projectId||item.asset.id!==ids[i]))throw new Error('素材删除预检身份不匹配');
  }
  if('assetId' in payload&&(!('assetId' in value)||value.assetId!==payload.assetId))throw new Error('素材查询身份不匹配');
  const entries='entry' in value?[value.entry]:'cover' in value&&value.cover?[value.cover]:query==='asset.list'?(value as FilesAssetListResponse).items:[];
  if(entries.some(entry=>entry.asset.projectId!==projectId))throw new Error('素材不属于当前工程');
  if('entry' in value&&'assetId' in payload&&value.entry.asset.id!==payload.assetId)throw new Error('素材详情身份不匹配');
  return value;
}

export async function inspectAssetFile(projectId:string,assetId:string,signal?:AbortSignal){
  const response=await sessionFetch(assetContentUrl(projectId,assetId),{method:'HEAD',signal});
  if(response.ok)return 'available' as const;
  if(response.status===410)return 'deleted' as const;
  if(response.status===404)return 'missing' as const;
  if(response.status===409)return 'corrupt' as const;
  throw new Error('文件暂时无法核验，请刷新后重试。');
}

export async function downloadAsset(projectId:string,assetId:string,signal?:AbortSignal){
  const state=await inspectAssetFile(projectId,assetId,signal);
  if(state!=='available')throw new Error(state==='deleted'?'素材已删除，无法下载。':state==='missing'?'原始文件已缺失，无法下载。':'原始文件校验失败，无法下载。');
  // Let the browser stream the attachment; do not buffer a potentially large video in JS memory.
  if(signal?.aborted)return;
  startDownload(assetContentUrl(projectId,assetId)+'?download=true');
}

function startDownload(url:string){
  const link=document.createElement('a');link.href=url;link.download='';
  document.body.append(link);link.click();link.remove();
}

export async function prepareAssetArchive(projectId:string,assetIds:string[],signal?:AbortSignal):Promise<FilesArchivePrepared>{
  checked('CoreId',projectId);
  const input=checked('FilesArchivePrepareInput',{contractVersion:1,assetIds});
  const response=await sessionFetch(`/api/v1/projects/${projectId}/assets/archive`,{method:'POST',signal,headers:{'Content-Type':'application/json'},body:JSON.stringify(input)});
  if(!response.ok)throw new SubmissionError(checked<RuntimeErrorResponse>('RuntimeErrorResponse',await response.json()));
  const value=checked<FilesArchivePrepared>('FilesArchivePrepared',await response.json());
  if(value.projectId!==projectId||value.assetIds.length!==assetIds.length||value.assetIds.some((id,i)=>id!==assetIds[i]))throw new Error('打包素材身份不匹配');
  return value;
}
export async function downloadAssets(projectId:string,assetIds:string[],signal?:AbortSignal){
  if(assetIds.length===1)return downloadAsset(projectId,assetIds[0],signal);
  const value=await prepareAssetArchive(projectId,assetIds,signal);
  if(!signal?.aborted)startDownload(`/api/v1/projects/${projectId}/assets/archive/${value.downloadToken}`);
}

export async function recoverAssetFiles(projectId:string):Promise<FilesRecoveryReport>{
  const response=await sessionFetch(`/api/v1/projects/${projectId}/assets/recovery`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({contractVersion:1,resume:false})});
  if(!response.ok)throw new SubmissionError(checked<RuntimeErrorResponse>('RuntimeErrorResponse',await response.json()));
  const value=checked<FilesRecoveryReport>('FilesRecoveryReport',await response.json());
  if(value.projectId!==projectId)throw new Error('文件恢复工程不匹配。');
  return value;
}
