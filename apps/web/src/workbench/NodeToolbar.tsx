import {useLayoutEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import type {CoreNode,ProjectAsset} from '@opendirector/contracts';
import {useMotionOutputs,useMotionOutputTools} from './MotionOutputsProvider';
import {downloadAsset} from '../client/assets';
import {useNotifications} from '../notifications/Notifications';
import {Icon,type IconName} from '../ui/Icon';
import {useAssetDeleted} from './AssetAvailability';
import type {ContentActions,ContentCanvasView} from './useNodeContent';
import type {Bounds} from './viewport';
import {nodeToolbarTools,nodeToolbarPlacement,type NodeFileAction} from './nodeToolbarModel';
import {canvasOverlayClip} from './canvasOverlay';
import {useCanvasOverlayBounds} from './useCanvasOverlayBounds';
import './node-toolbar.css';
import {useMotionLibrary} from './MotionLibraryContext';
import type {MediaTool} from './MediaEditor';

const fileLabels:Record<NodeFileAction,string>={upload:'上传',replace:'替换',import:'导入',download:'下载'};
const fileNames:Record<NodeFileAction,string>={upload:'上传素材',replace:'替换素材',import:'导入文本',download:'下载当前版本'};
const editTools:Record<string,{label:string;icon:IconName}>={imageTransform:{label:'裁剪旋转翻转',icon:'crop'},
  trim:{label:'裁剪',icon:'scissors'},extractFrame:{label:'取帧',icon:'frame'},exportVideo:{label:'导出视频',icon:'video'}};

export function NodeToolbar({node,asset,bounds,canvas,content,enabled,onEdit}:{node:CoreNode;asset:ProjectAsset|null;bounds:Bounds;
  canvas:ContentCanvasView;content:ContentActions;enabled:boolean;onEdit:(tool:MediaTool)=>void}){
  const center=useNotifications(),deleted=useAssetDeleted(asset),inner=useRef<HTMLDivElement>(null);
  const [width,setWidth]=useState(340),canvasBounds=useCanvasOverlayBounds(canvas.element);
  const [downloading,setDownloading]=useState(false),request=useRef<AbortController|null>(null);
  const library=useMotionLibrary();
  const motion=node.kind==='motion',outputs=useMotionOutputs();
  const motionTools=useMotionOutputTools(node.projectId,node.id,motion?node.currentResultVersionId:null);
  const motionAvailable=(key:string)=>motionTools.find(tool=>tool.key===key)?.available===true;
  const motionReason=(key:string)=>!asset?'请先生成或保存有效分镜。':deleted?'素材已删除，无法使用。':motionAvailable(key)?undefined:'当前宿主的动效输出能力不可用。';
  const {editing,files}=nodeToolbarTools(node);
  useLayoutEffect(()=>{
    const controller=new AbortController();request.current=controller;
    setDownloading(false);return ()=>controller.abort();
  },[node.projectId,node.id,asset?.id]);
  useLayoutEffect(()=>{
    const content=inner.current;if(!content)return;
    const measure=()=>setWidth(content.offsetWidth+2);
    measure();const observer=new ResizeObserver(measure);observer.observe(content);return ()=>observer.disconnect();
  },[canvas.element,node.kind,node.binding.role,!!node.currentResultVersionId]);
  async function download(){
    if(motion||!asset||deleted||downloading||!enabled)return;
    const controller=request.current!;setDownloading(true);
    try{await downloadAsset(asset.projectId,asset.id,controller.signal)}
    catch(error){if(!controller.signal.aborted)center.notify({key:'node-download:'+node.id,projectId:node.projectId,level:'error',
      message:error instanceof Error?error.message:'下载失败，请重试。'})}
    finally{if(!controller.signal.aborted)setDownloading(false)}
  }
  if(!files.length&&!editing.length)return null;
  const placement=nodeToolbarPlacement(bounds,canvas.viewport,canvasBounds.surface,width);
  return createPortal(<div className="node-toolbar nodrag nopan nowheel" role="toolbar" aria-label="节点工具栏"
    data-toolbar-node={node.id} data-canvas-zoom={placement.scale}
    style={{left:placement.left,top:placement.top,width:placement.width,height:placement.height,
      clipPath:canvasOverlayClip(placement,canvasBounds.visible),transform:`scale(${placement.scale})`}}
    onPointerDown={event=>event.stopPropagation()} onClick={event=>event.stopPropagation()}
    onDoubleClick={event=>event.stopPropagation()} onWheel={event=>event.stopPropagation()}>
    <div ref={inner} className="node-toolbar-content">
      {editing.length>0&&<><div className="node-toolbar-editing">{editing.map(key=>{
        const tool=editTools[key];return <span key={key} title={motion?motionReason(key):undefined}><button type="button" disabled={motion&&!motionAvailable(key)||!enabled||node.locked||!asset||deleted||key==='trim'&&!!asset&&'duration' in asset.metadata&&asset.metadata.duration.ticks/asset.metadata.duration.ticksPerSecond<1} aria-label={motion&&key==='exportVideo'?'导出为视频节点':tool.label} onClick={()=>{if(motion)void outputs.open(node.id,key==='extractFrame'?'image_node':'video_node');else if(key!=='exportVideo')onEdit(key)}}>
          <Icon name={tool.icon}/>{tool.label}</button></span>;
      })}</div><span className="node-toolbar-divider" role="separator" aria-orientation="vertical"/></>}
      {motion&&<button type="button" aria-label="保存到动效库" disabled={!enabled||!asset||deleted} onClick={()=>library?.save(node.id)}><Icon name="motionLibrary"/>保存到动效库</button>}
      <div className="node-toolbar-files">{files.map(action=>{
        const isDownload=action==='download',label=isDownload&&downloading?'下载中…':!isDownload&&content.workingId===node.id?'上传中…':fileLabels[action];
        return <button type="button" key={action} aria-label={motion?'下载 MP4':fileNames[action]} className={isDownload?'node-toolbar-download':'node-toolbar-upload'}
          disabled={motion&&!motionAvailable('download')|| (isDownload?!enabled||!asset||deleted||downloading:!enabled||!content.enabled||node.locked)}
          title={motion?motionReason('download'):isDownload&&deleted?'素材已删除，无法下载。':undefined}
          onClick={()=>{if(motion)void outputs.open(node.id,'download');else if(isDownload)void download();else content.upload(node.id)}}>
          <Icon name={isDownload?'download':'upload'}/>{label}</button>;
      })}</div>
    </div>
  </div>,document.body);
}
