import type {CanvasDocumentGetResponse,CanvasEditorContextResponse,CoreObjectVersion} from '@opendirector/contracts';
import {canvasQuery} from './canvas';

export const readEditorContext=(projectId:string,nodeId:string,signal?:AbortSignal)=>
  canvasQuery<CanvasEditorContextResponse>(projectId,'node.editor_context',{nodeId},'CanvasEditorContextResponse',signal);
export const readEditorDocument=(projectId:string,nodeId:string,documentId:string,revision?:number,signal?:AbortSignal)=>
  canvasQuery<CanvasDocumentGetResponse>(projectId,'document.get',{nodeId,documentId,...(revision===undefined?{}:{revision})},'CanvasDocumentGetResponse',signal);

export function editorVersions(value:CanvasDocumentGetResponse):CoreObjectVersion[]{
  return [{objectType:'node',id:value.nodeId,revision:value.nodeRevision},
    {objectType:'editor_document',id:value.documentId,revision:value.document.revision}];
}

/** A future domain adapter can load here and keep its own draft and save command. */
export class EditorDocumentSession {
  private request:AbortController|null=null;
  private generation=0;
  private value:CanvasDocumentGetResponse|null=null;
  get baseline(){return this.value?structuredClone(this.value):null}
  async load(projectId:string,nodeId:string,documentId:string,revision?:number){
    this.request?.abort();const request=this.request=new AbortController(),generation=++this.generation;
    const next=await readEditorDocument(projectId,nodeId,documentId,revision,request.signal);
    if(request.signal.aborted||generation!==this.generation)throw new DOMException('编辑读取已取消','AbortError');
    this.value=next;return structuredClone(next);
  }
  matches(next:CanvasDocumentGetResponse):boolean {
    const base=this.value;
    return !!base&&base.projectId===next.projectId&&base.nodeId===next.nodeId&&base.nodeRevision===next.nodeRevision&&
      base.documentId===next.documentId&&base.document.revision===next.document.revision;
  }
  close(){this.request?.abort();this.request=null;++this.generation;this.value=null}
}
