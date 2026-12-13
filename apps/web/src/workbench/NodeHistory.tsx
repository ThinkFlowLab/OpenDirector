import {useEffect,useLayoutEffect,useRef,useState,type RefObject} from 'react';
import {createPortal} from 'react-dom';
import type {CoreNode,ProjectAsset,ProjectResultVersion} from '@opendirector/contracts';
import type {WorkspaceController,WorkspaceView} from '../client/workspace';
import {assetContentUrl,sessionFetch} from '../client/local';
import {Icon} from '../ui/Icon';
import {PreviewMedia} from './PreviewMedia';
import {version} from './nodeGeometry';
import {useNotifications} from '../notifications/Notifications';
import type {ContentCanvasView} from './useNodeContent';
import {downloadAsset} from '../client/assets';
import {historyPlacement,exportHistoryPlacement} from './historyGeometry';
import {useAssetDeleted} from './AssetAvailability';
import {ResultDetails} from './ResultDetails';
import type {Bounds,Point} from './viewport';

/** Frozen canvas-space anchor, independent of the current screen transform. */
export type HistoryPosition = (Bounds|Point)&{nodeId:string;resultVersionId?:string};
function HistoryEntry({result,asset,current,disabled,onAdopt,onDetails,downloads=false}:{result:ProjectResultVersion;asset:ProjectAsset;current:boolean;disabled:boolean;onAdopt:()=>void;onDetails:()=>void;downloads?:boolean}){
  const deleted=useAssetDeleted(asset),center=useNotifications();
  const [downloading,setDownloading]=useState(false);
  const root=useRef<HTMLDivElement>(null);const [visible,setVisible]=useState(false),[available,setAvailable]=useState<boolean|null>(null);
  const pointer=useRef<{x:number;y:number}|null>(null);
  useEffect(()=>{
    const observer=new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting)){setVisible(true);observer.disconnect()}});
    if(root.current)observer.observe(root.current);return ()=>observer.disconnect();
  },[]);
  useEffect(()=>{
    if(deleted){setAvailable(false);return}
    if(!visible)return;const abort=new AbortController();
    void sessionFetch(assetContentUrl(asset.projectId,asset.id),{method:'HEAD',signal:abort.signal})
      .then(response=>{if(!abort.signal.aborted)setAvailable(response.ok)}).catch(()=>{if(!abort.signal.aborted)setAvailable(false)});
    return ()=>abort.abort();
  },[visible,asset.id,deleted]);
  async function download(){
    if(downloading)return;setDownloading(true);
    try{await downloadAsset(asset.projectId,asset.id);center.notify({projectId:asset.projectId,key:'history-download:'+result.id,level:'success',message:`已发起版本 ${result.sequence} 下载。`})}
    catch(e){center.notify({projectId:asset.projectId,key:'history-download:'+result.id,level:'error',message:e instanceof Error?e.message:'下载未能发起，请重试。'})}
    finally{setDownloading(false)}
  }
  function adopt(){if(!deleted&&!current&&!disabled&&available)onAdopt()}
  return <div ref={root} className={`history-entry${current?' is-current':''}`} data-result-id={result.id}
    data-current={current} role="button" tabIndex={0} aria-label={`版本 ${result.sequence}${current?'，当前版本':''}`} aria-disabled={disabled||deleted||!available}
    onPointerDown={event=>{pointer.current={x:event.clientX,y:event.clientY}}}
    onClick={event=>{
      if(pointer.current&&Math.hypot(event.clientX-pointer.current.x,event.clientY-pointer.current.y)>5)return;
      if(event.target instanceof Element&&event.target.closest('button,input,audio,video'))return;
      const selection=window.getSelection();if(selection&&!selection.isCollapsed&&root.current?.contains(selection.anchorNode))return;
      adopt();
    }} onKeyDown={event=>{if(event.target===event.currentTarget&&['Enter',' '].includes(event.key)){event.preventDefault();adopt()}}}>
    <div className="history-thumbnail">{visible&&available?<PreviewMedia asset={asset} id={`history:${result.id}`} nodeId={result.nodeId} compact onFailure={failed=>{if(failed)setAvailable(false)}}/>:<Icon name={asset.kind}/>}</div>
    <div className="history-info"><strong>版本 {result.sequence}{current&&<span>当前</span>}</strong>
      <small>{new Date(result.createdAt).toLocaleString('zh-CN')}</small>
      <small>{{uploaded:'上传',manual:'手动编辑',generated:'生成',edited:'编辑',rendered:'渲染',referenced:'引用'}[result.kind]}</small>
      {(deleted||available===false)&&<small className="history-missing">{deleted?'素材已删除':'文件不可用'}</small>}
      <div className="history-entry-actions"><button type="button" className="history-detail-trigger" aria-disabled={false} aria-label={`查看版本 ${result.sequence} 详情`} onClick={onDetails}>详情</button>{downloads&&asset.kind!=='motion'&&<button type="button" className="history-download-trigger" aria-label={`下载版本 ${result.sequence}`} title={downloading?'正在准备下载':'下载此版本'} disabled={deleted||!available||downloading} onClick={()=>void download()}><Icon name="download"/></button>}</div>
    </div>
  </div>;
}

export function NodeHistory({position,canvas,view,controller,onClose,anchor,downloads=false}:{position:HistoryPosition;canvas:ContentCanvasView;view:WorkspaceView;controller:WorkspaceController;onClose:(focus?:boolean)=>void;anchor?:RefObject<HTMLElement|null>;downloads?:boolean}){
  const root=useRef<HTMLDivElement>(null),center=useNotifications(),pending=useRef(false);
  const baseline=useRef<CoreNode|null>(null),alive=useRef(true);
  const node=view.snapshot?.nodes.find(n=>n.id===position.nodeId);
  if(!baseline.current&&node)baseline.current=node;
  const [confirmed,setConfirmed]=useState(node?.currentResultVersionId??null);
  const ownOperation=useRef<string|null>(null);
  const applied=useRef<{revision:number;resultId:string}|null>(null);
  const [stale,setStale]=useState(false),[size,setSize]=useState({width:innerWidth,height:innerHeight});
  const [height,setHeight]=useState(470);
  const [detail,setDetail]=useState<string|null>(position.resultVersionId??null);
  const results=view.snapshot?.resultVersions.filter(r=>r.nodeId===position.nodeId).sort((a,b)=>b.sequence-a.sequence)??[];
  const busy=view.saving||!!view.pending;
  useEffect(()=>{
    alive.current=true;root.current?.focus({preventScroll:true});
    const outside=(event:PointerEvent)=>{
      const target=event.target as Element;
      if(target?.closest?.('.node-history-trigger,.viewport-controls')||anchor?.current?.contains(target))return;
      if(target?.closest?.('.canvas-surface')&&(event.button===1||(event.button===0&&target.closest('.canvas-surface[data-panning="true"]'))))return;
      if(!root.current?.contains(event.target as globalThis.Node))onClose(false);
    };
    const key=(event:KeyboardEvent)=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();onClose(true)}};
    const resize=()=>setSize({width:innerWidth,height:innerHeight});
    document.addEventListener('pointerdown',outside);document.addEventListener('keydown',key,true);window.addEventListener('resize',resize);
    return ()=>{alive.current=false;document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',key,true);window.removeEventListener('resize',resize)};
  },[]);
  useLayoutEffect(()=>{
    const element=root.current;if(!element)return;
    const measure=()=>setHeight(element.offsetHeight);
    measure();const observer=new ResizeObserver(measure);observer.observe(element);
    const container=canvas.element.current;
    const canvasObserver=new ResizeObserver(()=>setSize({width:innerWidth,height:innerHeight}));
    if(container)canvasObserver.observe(container);
    return ()=>{observer.disconnect();canvasObserver.disconnect()};
  },[canvas.element]);
  useEffect(()=>{
    if(!node){onClose(false);return}
    if(!busy&&applied.current){
      const expected=applied.current;applied.current=null;pending.current=false;
      if(node.revision===expected.revision&&node.currentResultVersionId===expected.resultId){baseline.current=node;setStale(false)}
      else setStale(true);
      return;
    }
    if(node.revision!==baseline.current?.revision&&!pending.current&&!busy){setStale(true);setConfirmed(node.currentResultVersionId)}
  },[node?.revision,busy]);
  async function adopt(result:ProjectResultVersion){
    if(!node||busy||stale||pending.current||node.locked||result.id===node.currentResultVersionId)return;
    pending.current=true;ownOperation.current=crypto.randomUUID();
    try{
      const receipt=await controller.mutateCanvas({contractVersion:1,projectId:node.projectId,operationId:ownOperation.current,
        command:'node.select_result',expectedVersions:[version(baseline.current!)],payload:{nodeId:node.id,resultVersionId:result.id}});
      if(!alive.current)return;
      if(receipt){const latest=controller.getState().snapshot?.nodes.find(n=>n.id===node.id);
        const revision=receipt.changes.find(c=>c.objectType==='node'&&c.id===node.id)?.revision;
        if(latest?.revision===revision&&latest?.currentResultVersionId===result.id)baseline.current=latest;else setStale(true);
        setConfirmed(result.id);
        center.notify({key:`operation:${receipt.operationId}`,projectId:node.projectId,level:'success',message:`已采用版本 ${result.sequence}。`});
      }else if(!controller.getState().pending)setStale(true);
    }finally{pending.current=false}
  }
  // Receipts or synchronized facts drive the marker; writes still need a known baseline.
  useEffect(()=>controller.subscribeReceipts((receipt,command)=>{
    if(command.command==='node.select_result'&&command.payload.nodeId===position.nodeId&&receipt.operationId===ownOperation.current&&alive.current){
      const revision=receipt.changes.find(c=>c.objectType==='node'&&c.id===position.nodeId)?.revision;
      if(revision){applied.current={revision,resultId:command.payload.resultVersionId};setConfirmed(command.payload.resultVersionId)}
    }
  }),[controller,position.nodeId]);
  const box=canvas.element.current?.getBoundingClientRect();
  const anchorBox=anchor?.current?.getBoundingClientRect();
  const placement=anchorBox&&box?exportHistoryPlacement({x:anchorBox.left,y:anchorBox.top,width:anchorBox.width,height:anchorBox.height},{x:box.left,y:box.top,width:box.width,height:box.height},size,height):historyPlacement(position,canvas.viewport,box?{x:box.left,y:box.top,width:box.width,height:box.height}:{x:0,y:0,...size},size,height);
  return createPortal(<div ref={root} className="node-history nodrag nopan nowheel" role="dialog" aria-label="节点历史版本" tabIndex={-1}
    data-canvas-zoom={placement.scale} style={{left:placement.left,top:placement.top,width:placement.width,maxHeight:placement.maxHeight,
      transform:`scale(${placement.scale})`}} onWheel={event=>event.stopPropagation()} onKeyDown={event=>event.stopPropagation()}>
    <header><div><strong>{node?.title} · {downloads?'导出历史':'历史版本'}</strong><small>共 {results.length} 个版本</small></div>
      <button type="button" aria-label="关闭历史版本" onClick={()=>onClose(true)}><Icon name="close"/></button></header>
    {stale&&<div className="history-status">节点已变化，请重新读取。<button type="button" disabled={busy} onClick={async()=>{
      await controller.sync.refresh();baseline.current=controller.getState().snapshot?.nodes.find(n=>n.id===position.nodeId)??null;
      setConfirmed(baseline.current?.currentResultVersionId??null);setStale(false);
    }}>重新读取</button></div>}
    {detail?<ResultDetails key={detail} projectId={node?.projectId??view.snapshot!.project.id} nodeId={position.nodeId} resultId={detail} cursor={view.snapshot!.changeCursor} onBack={()=>setDetail(null)}/>:<div className="history-list" aria-busy={busy}>{results.map(result=>{
      const asset=view.snapshot?.assets.find(a=>a.id===result.asset.assetId);
      return asset?<HistoryEntry key={result.id} result={result} asset={asset} current={result.id===confirmed}
        disabled={busy||stale||!!node?.locked} downloads={downloads} onAdopt={()=>void adopt(result)} onDetails={()=>setDetail(result.id)}/>:null;
    })}</div>}
    <footer>{detail?'详情仅供查看，采用历史版本请返回列表。':node?.locked?'节点已锁定，可预览，不能切换。':busy?'正在保存或核对结果…':'点击版本信息切换，悬停预览。'}</footer>
  </div>,document.body);
}
