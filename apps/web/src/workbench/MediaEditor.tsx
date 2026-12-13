import {useEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import type {CanvasMediaEditContextResponse,ProjectMediaEditOperation,CommandsMediaEditCommand} from '@opendirector/contracts';
import type {WorkspaceController,WorkspaceView} from '../client/workspace';
import {readMediaEdit,mediaEditCommand} from '../client/mediaEdit';
import {useNotifications} from '../notifications/Notifications';
import {ImageMediaEditor} from './ImageMediaEditor';
import {TimeMediaEditor} from './TimeMediaEditor';
import {useEditorRegistry} from './EditorHost';
import type {ContentCanvasView} from './useNodeContent';
import {useCanvasOverlayBounds} from './useCanvasOverlayBounds';
import {canvasOverlayClip} from './canvasOverlay';
import {worldPosition} from './nodeGeometry';
import './media-editor.css';
export type MediaTool='imageTransform'|'trim'|'extractFrame';
export function useMediaEditor(view:WorkspaceView,controller:WorkspaceController,beforeOpen:()=>Promise<void>,afterFinish?:(nodeId:string)=>void){
  const lifecycle=useRef({beforeOpen,afterFinish});lifecycle.current={beforeOpen,afterFinish};
  const registry=useEditorRegistry();
  const center=useNotifications(),[context,setContext]=useState<CanvasMediaEditContextResponse|null>(null),[tool,setTool]=useState<MediaTool>('imageTransform');
  const [busy,setBusy]=useState(false),[jobId,setJobId]=useState<string|null>(null),[loading,setLoading]=useState(false);
  const current=useRef(context);current.current=context;
  const abort=useRef<AbortController|null>(null),generation=useRef(0),mounted=useRef(true),command=useRef<CommandsMediaEditCommand|null>(null);
  const close=()=>{generation.current++;abort.current?.abort();setContext(null);setLoading(false);setBusy(false);setJobId(null);command.current=null};
  const closeRef=useRef(close);closeRef.current=close;
  useEffect(()=>{mounted.current=true;return ()=>{mounted.current=false;abort.current?.abort()}},[]);
  useEffect(()=>controller.subscribeReceipts((receipt)=>{
    if(!current.current||receipt.operationId!==command.current?.operationId)return;
    if(receipt.outcome==='accepted'){command.current=null;setJobId(receipt.jobIds[0])}
    else if(receipt.outcome==='applied'){const id=current.current.nodeId;closeRef.current();lifecycle.current.afterFinish?.(id)}
    else{command.current=null;setBusy(false)}
  }),[controller]);
  useEffect(()=>controller.setEditorGuard('media.edit',async()=>{closeRef.current();return true}),[controller]);
  useEffect(()=>{
    if(!context&&!loading)return;
    const outside=(event:PointerEvent)=>{if(!(event.target as Element)?.closest?.('[data-media-editor]'))closeRef.current()};
    const escape=(event:KeyboardEvent)=>{if(event.key==='Escape'){event.preventDefault();event.stopImmediatePropagation();closeRef.current()}};
    document.addEventListener('pointerdown',outside,true);document.addEventListener('keydown',escape,true);
    return ()=>{document.removeEventListener('pointerdown',outside,true);document.removeEventListener('keydown',escape,true)};
  },[context,loading]);
  useEffect(()=>{
    if(!context)return;
    const node=view.snapshot?.nodes.find(n=>n.id===context.nodeId);
    if(!node||view.snapshot?.assetDeletions.some(d=>d.assetId===context.asset?.id))closeRef.current();
  },[view.snapshot,context]);
  useEffect(()=>{
    if(!context||!jobId)return;
    const job=view.snapshot?.jobs.find(j=>j.id===jobId);if(!job)return;
    if(job.status==='succeeded'){const id=context.nodeId;closeRef.current();lifecycle.current.afterFinish?.(id);center.notify({key:'media-edit:'+job.id,projectId:job.projectId,level:'success',message:view.snapshot?.adoptionRecords.some(a=>a.jobId===job.id&&a.outcome==='retained')?'编辑结果已保留在历史中，当前版本未切换。':'编辑结果已保存。'})}
    else if(['failed','cancelled','interrupted'].includes(job.status)){
      setBusy(false);setJobId(null);
      const latestNode=view.snapshot?.nodes.find(n=>n.id===context.nodeId);
      if(latestNode&&latestNode.currentResultVersionId===context.sourceResultVersionId&&latestNode.selectionRevision===context.selectionRevision){
        setContext({...context,node:latestNode,expectedVersions:[{objectType:'node',id:latestNode.id,revision:latestNode.revision}]});
      }
      // Interrupted work can only continue through task controls, never a second acceptance.
      if(job.status==='interrupted')command.current=null;
      center.notify({key:'media-edit:'+job.id,projectId:job.projectId,level:job.status==='failed'?'error':'warning',
        message:job.error?.message??(job.status==='interrupted'?'编辑任务已中断，请在任务面板继续。':'编辑任务已取消。')});
      if(job.status==='interrupted')closeRef.current();
    }
  },[view.snapshot,context,jobId]);
  async function open(nodeId:string,which:MediaTool):Promise<CanvasMediaEditContextResponse|null>{
    if(loading||busy)return null;
    close();const token=++generation.current;setLoading(true);
    try{
      await lifecycle.current.beforeOpen();if(!await controller.prepareContent(['media.edit'])||!mounted.current||generation.current!==token)return null;
      const state=controller.getState();if(state.pending||state.saving||!state.snapshot)return null;
      const a=new AbortController();abort.current=a;const base=await readMediaEdit(state.snapshot.project.id,nodeId,a.signal);
      if(a.signal.aborted||generation.current!==token)return null;
      const key=which==='imageTransform'?'image.transform':which==='extractFrame'?'video.extract_frames':'media.trim';
      if(!registry.resolve(base.node,'media.edit'))throw new Error('该编辑工具尚未接入。');
      if(!base.operations.some(o=>o.key===key&&o.available))throw new Error('当前内容不可编辑，可能已锁定、失效或时长不足 1 秒。');
      setTool(which);setContext(base);return base;
    }catch(error){if(mounted.current&&generation.current===token)center.notify({key:'media-open',level:'error',message:error instanceof Error?error.message:'读取编辑来源失败。'})}
    finally{if(mounted.current&&generation.current===token)setLoading(false)}
    return null;
  }
  async function submit(operation:ProjectMediaEditOperation){
    const base=current.current;if(!base||busy)return;setBusy(true);
    // One envelope while delivery is unknown. Workspace recovery owns reconciliation.
    const envelope=command.current??mediaEditCommand(base,operation);command.current=envelope;
    const receipt=await controller.mutateCanvas(envelope);
    if(!mounted.current||current.current!==base)return;
    if(receipt?.outcome==='accepted'){command.current=null;setJobId(receipt.jobIds[0])}
    else if(receipt?.outcome==='applied')closeRef.current();
    else if(!controller.getState().pending){command.current=null;setBusy(false)}
  }
  return {context,tool,busy,loading,open,close,submit};
}
export type MediaEditorState=ReturnType<typeof useMediaEditor>;
export function MediaEditor({state,view,canvas}:{state:MediaEditorState;view:WorkspaceView;canvas:ContentCanvasView}){
  const bounds=useCanvasOverlayBounds(canvas.element),base=state.context!,node=view.snapshot?.nodes.find(n=>n.id===base.nodeId);
  if(!node||!base.asset||!view.snapshot)return null;
  const origin=worldPosition(node,view.snapshot.groups),scale=canvas.viewport.zoom;
  const width=900,height=650,left=bounds.surface.x+canvas.viewport.x+(origin.x+node.presentation.width/2)*scale-width*scale/2;
  const top=bounds.surface.y+canvas.viewport.y+(origin.y+node.presentation.height/2)*scale-height*scale/2;
  return createPortal(<div data-media-editor={node.id} className="media-editor nodrag nopan nowheel" role="dialog" aria-label={node.kind==='image'?'裁剪旋转翻转':state.tool==='extractFrame'?'视频取帧':node.kind==='video'?'视频裁剪':'音频裁剪'}
    style={{left,top,width,height,transform:`scale(${scale})`,clipPath:canvasOverlayClip({left,top,width,height,scale},bounds.visible)}}
    onPointerDown={event=>event.stopPropagation()} onClick={event=>event.stopPropagation()} onWheel={event=>event.stopPropagation()}>
    <style>{`[data-node-id="${node.id}"] .node-card-body{visibility:hidden!important}`}</style>
    {node.kind==='image'?<ImageMediaEditor asset={base.asset} busy={state.busy} submit={op=>void state.submit(op)}/>:<TimeMediaEditor asset={base.asset} busy={state.busy} frames={state.tool==='extractFrame'} submit={op=>void state.submit(op)}/>} 
  </div>,document.body);
}
