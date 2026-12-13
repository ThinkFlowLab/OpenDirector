import type {CanvasDeletePreviewResponse, RuntimeErrorResponse} from '@opendirector/contracts';
import {checked} from './contracts';
import {sessionFetch,SubmissionError} from './local';

export async function canvasQuery<T>(projectId:string,query:string,payload:object,definition:string,signal?:AbortSignal):Promise<T>{
  const input={contractVersion:1,projectId,query,payload};checked('CanvasQuery',input);
  const response=await sessionFetch('/api/v1/query',{method:'POST',signal,headers:{'Content-Type':'application/json'},body:JSON.stringify(input)});
  if(!response.ok)throw new SubmissionError(checked<RuntimeErrorResponse>('RuntimeErrorResponse',await response.json()));
  const value=checked<T>(definition,await response.json());
  if((value as {projectId:string}).projectId!==projectId)throw new Error('查询工程身份不匹配');
  if('nodeId' in payload&&(value as {nodeId?:string}).nodeId!==payload.nodeId)throw new Error('查询节点身份不匹配');
  if(query==='node.editor_context'){
    const context=value as {node:{id:string;projectId:string}};
    if(context.node.id!==(value as {nodeId:string}).nodeId||context.node.projectId!==projectId)throw new Error('编辑上下文身份不匹配');
  }
  if(query==='document.get'&&'documentId' in payload){
    const context=value as {documentId:string;document:{id:string;kind:string;projectId:string;ownerNodeId:string;revision:number};context:{documentId:string;kind:string;revision:number}};
    if(context.documentId!==payload.documentId||context.document.id!==payload.documentId||context.context.documentId!==payload.documentId||context.document.projectId!==projectId||context.document.ownerNodeId!==(value as {nodeId:string}).nodeId||context.document.revision!==context.context.revision||context.document.kind!==context.context.kind||'revision' in payload&&context.document.revision!==payload.revision)throw new Error('编辑文档身份或版本不匹配');
  }
  if(query==='node.result_detail'&&'resultVersionId' in payload){
    const detail=value as {result:{id:string;nodeId:string;asset:{assetId:string}};asset:{id:string;projectId:string}};
    if(detail.result.id!==payload.resultVersionId||detail.result.nodeId!==(value as {nodeId:string}).nodeId||detail.asset.id!==detail.result.asset.assetId||detail.asset.projectId!==projectId)throw new Error('查询历史版本身份不匹配');
  }
  if(query==='node.import_file_preview'&&'importToken' in payload&&
    (value as {upload:{importToken:string}}).upload.importToken!==payload.importToken)throw new Error('查询上传身份不匹配');
  return value;
}

export async function previewNodeDelete(projectId:string,nodeIds:string[],signal?:AbortSignal):Promise<CanvasDeletePreviewResponse> {
  const query={contractVersion:1,projectId,query:'nodes.delete_preview',payload:{nodeIds}};
  checked('CanvasQuery',query);
  const response=await sessionFetch('/api/v1/query',{method:'POST',signal,headers:{'Content-Type':'application/json'},body:JSON.stringify(query)});
  if(!response.ok)throw new SubmissionError(checked<RuntimeErrorResponse>('RuntimeErrorResponse',await response.json()));
  const value=checked<CanvasDeletePreviewResponse>('CanvasDeletePreviewResponse',await response.json());
  if(value.projectId!==projectId||JSON.stringify([...nodeIds].sort())!==JSON.stringify(value.impact.nodeIds))throw new Error('删除预览的节点身份不匹配');
  return value;
}
