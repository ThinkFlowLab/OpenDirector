import {createContext,useContext,useEffect,useLayoutEffect,useRef,useState,type ReactNode} from 'react';
import {createPortal} from 'react-dom';
import type {CoreNode,ProjectTimelineData,ProjectSubtitleData,CanvasTimelinePlan,ProjectAsset,RuntimeTimelineNodeLayout} from '@opendirector/contracts';
import type {WorkspaceController,WorkspaceView} from '../client/workspace';
import {readTimeline,readTimelinePlan,timelineEdit,TIMELINE_TICKS as TICKS} from '../client/timeline';
import {cachedQuery} from '../client/queryCache';
import {inspectAssetFile} from '../client/assets';
import {assetThumbnailUrl} from '../client/local';
import {Icon} from '../ui/Icon';
import {nodeIcons} from './nodePresentation';
import {AudioWaveform} from './AudioWaveform';
import {MediaThumbnail} from './MediaThumbnail';
import {TimelinePlayer} from './TimelinePlayer';
import {PlaybackContext} from './PreviewMedia';
import {useNotifications} from '../notifications/Notifications';
import {ContentContext,type ContentCanvasView} from './useNodeContent';
import {timelinePreviewPlacement} from './timelineGeometry';
import {audioTrackName,timelineWaveformRange} from './timelineEditorModel';
import {referencePickerPlacement} from './generationModel';
import './timeline.css';

export const TimelineCanvasContext=createContext<{view:WorkspaceView;controller:WorkspaceController;enabled:boolean;overlaysVisible:boolean;canvas:ContentCanvasView;previewId:string|null;select:(id:string|null)=>void;dismissPreview:()=>void;focus:()=>void;open:(id:string)=>void}|null>(null);
const categories=[['all','全部'],['image','图片'],['video','视频'],['audio','音频'],['text','文本'],['motion','动效']];
export function timelineDocuments(state:WorkspaceView['snapshot']|undefined,node:CoreNode){
  const document=state?.editorDocuments.find(d=>node.binding.role==='editor'&&d.id===node.binding.documentId&&d.kind==='timeline');
  const data=document?.data as ProjectTimelineData|undefined;
  const subtitle=state?.editorDocuments.find(d=>d.kind==='subtitle'&&data?.subtitleDocumentIds.includes(d.id));
  return {document,data,subtitle,sub:subtitle?.data as ProjectSubtitleData|undefined};
}
export function TimelinePicker({view,anchor,scale=1,onSelect,onClose,busy=false}:{view:WorkspaceView;anchor:DOMRect;scale?:number;onSelect:(id:string)=>void;onClose:()=>void;busy?:boolean}){
  const root=useRef<HTMLElement>(null),list=useRef<HTMLDivElement>(null),[kind,setKind]=useState('all'),[active,setActive]=useState(0),[fileStatus,setFileStatus]=useState<Record<string,string>>({});
  const state=view.snapshot!,results=new Map(state.resultVersions.map(r=>[r.id,r])),assets=new Map(state.assets.map(a=>[a.id,a]));
  const deleted=new Set(state.assetDeletions.map(a=>a.assetId));
  const rows=state.nodes.filter(n=>['image','video','audio','text','motion'].includes(n.kind)&&n.presentation.visible&&(kind==='all'||n.kind===kind)).map(node=>{
    const asset=assets.get(results.get(node.currentResultVersionId??'')?.asset.assetId??'');
    return {node,asset,ready:!!asset&&!deleted.has(asset.id)&&fileStatus[asset.id]==='available',reason:asset?deleted.has(asset.id)?'素材已删除':fileStatus[asset.id]==='available'?'':fileStatus[asset.id]?'素材暂不可用':'正在检查…':'内容尚未就绪'};
  });
  const allowed=rows.flatMap((row,i)=>row.ready?[i]:[]);
  const selectedIndex=allowed.includes(active)?active:allowed[0]??-1;
  useEffect(()=>{root.current?.focus();const outside=(e:PointerEvent)=>{if(!root.current?.contains(e.target as Node))onClose()};
    document.addEventListener('pointerdown',outside);return()=>document.removeEventListener('pointerdown',outside);
  },[]);
  useEffect(()=>{const abort=new AbortController(),pending=rows.flatMap(row=>row.asset&&!deleted.has(row.asset.id)?[row.asset]:[]);let index=0;
    async function work(){while(index<pending.length&&!abort.signal.aborted){const asset=pending[index++];try{
      const status=await cachedQuery(`timeline-source:${asset.projectId}:${asset.id}:${asset.fingerprint}`,()=>inspectAssetFile(asset.projectId,asset.id),abort.signal,3000);
      if(!abort.signal.aborted)setFileStatus(old=>({...old,[asset.id]:status}));
    }catch{if(!abort.signal.aborted)setFileStatus(old=>({...old,[asset.id]:'unavailable'}))}}}
    void Promise.all([work(),work()]);return()=>abort.abort();
  },[kind,state.changeCursor]);
  useEffect(()=>setActive(previous=>allowed.includes(previous)?previous:allowed[0]??-1),[kind,allowed.join(',')]);
  useEffect(()=>{list.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({block:'nearest'})},[active]);
  const canvas=document.querySelector<HTMLElement>('.canvas-surface')?.getBoundingClientRect();
  const assistant=document.querySelector<HTMLElement>('.assistant-panel.is-open')?.getBoundingClientRect();
  const bounds={x:canvas?.left??0,y:canvas?.top??0,width:Math.min(canvas?.right??innerWidth,assistant?.left??innerWidth)-(canvas?.left??0),height:canvas?.height??innerHeight};
  const p=referencePickerPlacement({x:anchor.left,y:anchor.top,width:anchor.width,height:anchor.height},bounds,scale);
  return createPortal(<section ref={root} role="dialog" aria-label="选择时间线素材" className="generation-picker timeline-picker" tabIndex={-1}
    style={{left:p.left,top:p.top,width:p.width,height:p.height,transform:`scale(${p.scale})`}} onPointerDown={e=>e.stopPropagation()} onDoubleClick={e=>e.stopPropagation()} onWheel={e=>e.stopPropagation()}
    onKeyDown={e=>{if(e.nativeEvent.isComposing)return;e.stopPropagation();
      if(e.key==='Escape'){e.preventDefault();onClose()}
      if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();const i=categories.findIndex(c=>c[0]===kind);setKind(categories[(i+(e.key==='ArrowRight'?1:-1)+categories.length)%categories.length][0]);root.current?.focus()}
      if(['ArrowUp','ArrowDown'].includes(e.key)){e.preventDefault();const i=allowed.indexOf(selectedIndex);setActive(allowed[(i+(e.key==='ArrowDown'?1:-1)+allowed.length)%allowed.length]??-1);root.current?.focus()}
      if(e.key==='Enter'&&e.target===e.currentTarget){e.preventDefault();if(rows[selectedIndex]?.ready&&!busy)onSelect(rows[selectedIndex].node.id)}
    }}>
    <header><strong>引用画布节点</strong><button aria-label="关闭时间线素材选择" onClick={onClose}><Icon name="close"/></button></header>
    <nav aria-label="时间线素材类型">{categories.map(([id,label])=><button key={id} aria-pressed={id===kind} onClick={()=>setKind(id)}>{label}</button>)}</nav>
    <div ref={list} className="generation-picker-list" role="listbox" aria-label="时间线来源节点">{rows.length?rows.map(({node,asset,ready,reason},i)=><button key={node.id} role="option" aria-selected={i===selectedIndex} disabled={!ready||busy}
      onMouseEnter={()=>{if(ready)setActive(i)}} onClick={()=>onSelect(node.id)}>
      <span className="generation-picker-thumb">{asset&&(asset.kind==='image'||asset.kind==='video'||asset.kind==='motion')?<MediaThumbnail asset={asset}/>:<Icon name={nodeIcons[node.kind]??'node'}/>}</span>
      <span><strong>{node.title}</strong><small>{reason||categories.find(c=>c[0]===node.kind)?.[1]}</small></span>
    </button>):<p>暂无此类型节点</p>}</div><footer>↑↓ 选择 · ←→ 分类 · Enter 添加</footer>
  </section>,document.body);
}
export function TimelineNode({node,layout,historyAction}:{node:CoreNode;layout?:RuntimeTimelineNodeLayout;historyAction?:ReactNode}){
  const context=useContext(TimelineCanvasContext),content=useContext(ContentContext),playback=useContext(PlaybackContext),center=useNotifications();
  const root=useRef<HTMLDivElement>(null),button=useRef<HTMLButtonElement>(null);
  const [picker,setPicker]=useState<DOMRect|null>(null),[busy,setBusy]=useState(false),[plan,setPlan]=useState<CanvasTimelinePlan|null>(null),[error,setError]=useState('');
  const canvasActive=useRef(false),pickerRequest=useRef(0);canvasActive.current=!!context?.enabled&&!!context?.overlaysVisible;
  useEffect(()=>{if(!context?.overlaysVisible){pickerRequest.current++;setPicker(null)}},[context?.overlaysVisible]);
  const [placement,setPlacement]=useState<ReturnType<typeof timelinePreviewPlacement>|null>(null);
  const state=context?.view.snapshot,{data,sub,document:doc,subtitle}=timelineDocuments(state,node);
  const active=!!context?.enabled&&context.overlaysVisible&&context.previewId===node.id&&!content.historyId&&!picker;
  useEffect(()=>{const open=(e:Event)=>{if(canvasActive.current&&(e as CustomEvent<string>).detail===node.id&&button.current){context?.dismissPreview();context?.select(node.id);setPicker(button.current.getBoundingClientRect())}};
    window.addEventListener('opendirector-timeline-picker',open);return()=>window.removeEventListener('opendirector-timeline-picker',open);
  },[node.id,context?.enabled]);
  useEffect(()=>{if(content.historyId)context?.dismissPreview()},[content.historyId]);
  useEffect(()=>{if(!active||picker||!doc||!subtitle)return;const abort=new AbortController();setError('');setPlan(null);
    const key=`timeline-plan:${node.projectId}:${node.id}:${doc.revision}:${subtitle.revision}:${state?.assetDeletions.length}`;
    void cachedQuery(key,()=>readTimelinePlan(node.projectId,node.id),abort.signal).then(v=>{if(!abort.signal.aborted)setPlan(v.plan)}).catch(e=>{if(!abort.signal.aborted)setError(String(e.message??e))});
    return()=>abort.abort();
  },[active,picker,doc?.revision,subtitle?.revision,state?.assetDeletions.length]);
  const ratio=data?data.output.width/data.output.height:16/9;
  const viewport=context?.canvas.viewport;
  useLayoutEffect(()=>{
    if(!active||picker||!context)return;
    let frame=0,until=0;
    function measure(){
      const box=root.current?.closest('.creation-card')?.getBoundingClientRect(),area=context!.canvas.element.current?.getBoundingClientRect();if(!box||!area)return;
      const assistant=document.querySelector<HTMLElement>('.assistant-panel.is-open')?.getBoundingClientRect();
      const left=area.left+16,right=Math.min(area.right-16,(assistant?.left??area.right)-16),top=area.top+16,bottom=area.bottom-16;
      const next=timelinePreviewPlacement({x:box.left,y:box.top,width:box.width,height:box.height},{x:left,y:top,width:Math.max(1,right-left),height:Math.max(1,bottom-top)},context!.canvas.viewport.zoom,ratio);
      setPlacement(old=>old&&Object.keys(next).every(key=>old[key as keyof typeof next]===next[key as keyof typeof next])?old:next);
      if(performance.now()<until)frame=requestAnimationFrame(measure);
    }
    const update=()=>{cancelAnimationFrame(frame);until=performance.now()+300;measure()};
    const resize=new ResizeObserver(update);if(root.current)resize.observe(root.current);if(context.canvas.element.current)resize.observe(context.canvas.element.current);
    const assistant=document.querySelector('.assistant-panel');if(assistant)resize.observe(assistant);
    const changes=new MutationObserver(update),host=root.current?.closest('.workbench');
    if(host)changes.observe(host,{attributes:true,attributeFilter:['class','style']});
    if(assistant)changes.observe(assistant,{attributes:true,attributeFilter:['class','style']});
    window.addEventListener('resize',update);update();
    return()=>{cancelAnimationFrame(frame);resize.disconnect();changes.disconnect();window.removeEventListener('resize',update)};
  },[active,picker,context?.canvas.element,viewport?.x,viewport?.y,viewport?.zoom,node.presentation.height,ratio]);
  if(!context||!data||!sub)return <span>时间线正在读取…</span>;
  const assets=new Map(state!.assets.map(a=>[a.id,a]));
  let visualEnd=0;
  const visual=data.visualTrack.clips.map(c=>{const start=visualEnd;visualEnd+=c.kind==='video'?Math.ceil((c.sourceOut-c.sourceIn)/(TICKS/30))*(TICKS/30):c.durationFrames*(TICKS/30);return {clip:c,start,end:visualEnd}});
  const total=Math.max(visualEnd,...data.motionTrack.clips.map(c=>c.start+c.sourceOut-c.sourceIn),...data.audioTracks.flatMap(t=>t.clips.map(c=>c.start+c.sourceOut-c.sourceIn)),...sub.cues.map(c=>c.end),0);
  const timelineWidth=Math.max(total,3*TICKS),percent=(t:number)=>`${t/timelineWidth*100}%`;
  async function add(id:string){
    const request=pickerRequest.current;
    if(busy||!context||!canvasActive.current||!await context.controller.prepareContent()||!canvasActive.current||request!==pickerRequest.current)return;setBusy(true);context.dismissPreview();
    try{const base=await readTimeline(node.projectId,node.id),source=context.controller.getState().snapshot?.nodes.find(n=>n.id===id);if(!source)return;
      if(!canvasActive.current||request!==pickerRequest.current)return;
      const receipt=await context.controller.mutateCanvas(timelineEdit(base,{key:'add',sourceNodeId:id,sourceResultVersionId:source.currentResultVersionId!},[source]));
      if(receipt?.outcome==='applied')setPicker(null);
    }catch(e){center.notify({key:'timeline-add',level:'error',message:e instanceof Error?e.message:'添加失败。'})}finally{setBusy(false)}
  }
  const scale=viewport?.zoom??1;
  const overviewStyle=layout?{'--tl-padding':`${layout.padding}px`,'--tl-ruler-height':`${layout.rulerHeight}px`,'--tl-ruler-gap':`${layout.rulerGap}px`,'--tl-row-gap':`${layout.rowGap}px`,'--tl-visual-height':`${layout.visualHeight}px`,'--tl-audio-height':`${layout.audioHeight}px`,'--tl-subtitle-height':`${layout.subtitleHeight}px`,'--tl-minimum-rows-height':`${layout.minimumRowsHeight}px`,'--tl-toolbar-height':`${layout.toolbarHeight}px`,'--tl-toolbar-gap':`${layout.toolbarGap}px`,'--tl-action-gap':`${layout.actionGap}px`} as React.CSSProperties:undefined;
  return <div ref={root} className="timeline-node-overview" style={overviewStyle} data-testid="timeline-overview">
    <div className="timeline-overview-actions nodrag nopan nowheel" onPointerDownCapture={()=>{context.dismissPreview();context.select(node.id)}} onPointerDown={e=>e.stopPropagation()} onClick={e=>e.stopPropagation()} onDoubleClick={e=>e.stopPropagation()} onKeyDown={e=>e.stopPropagation()}>
      <button ref={button} className="timeline-add" aria-label="添加时间线节点" title="添加节点内容到时间线" disabled={!context.enabled||node.locked||busy}
        onClick={e=>{playback?.pauseAll();setPicker(e.currentTarget.getBoundingClientRect())}}><Icon name="plus"/><span>添加节点内容到时间线</span></button>
      {historyAction}
      <button className="timeline-edit" aria-label="进入时间线编辑器" title="进入编辑界面" disabled={!context.enabled} onClick={()=>context.open(node.id)}><Icon name="expand"/></button>
    </div>
    <div className="timeline-overview-ruler">{[0,.25,.5,.75,1].map(n=><span key={n}>{(timelineWidth/TICKS*n).toFixed(1)}s</span>)}</div>
    <div className="timeline-overview-rows">
      {!!visual.length&&<div className="timeline-overview-row is-visual" aria-label="主画面轨">{visual.map(({clip,start,end})=><div key={clip.id} style={{left:percent(start),width:percent(end-start),backgroundImage:'asset' in clip?`url(${assetThumbnailUrl(node.projectId,clip.asset.assetId)})`:undefined}} title={clip.kind==='color'?'纯色':clip.source?.title??clip.kind}/>) }
</div>}
      {!!data.motionTrack.clips.length&&<div className="timeline-overview-row is-motion" aria-label="动效轨">{data.motionTrack.clips.map(clip=><div key={clip.id} style={{left:percent(clip.start),width:percent(clip.sourceOut-clip.sourceIn)}} title={clip.source?.title??'动效'}><span>{clip.source?.title??'动效'}</span></div>)}</div>}
      {data.audioTracks.map((track,index)=><div key={track.id} className="timeline-overview-row is-audio" aria-label={audioTrackName(index)}>{track.clips.map(clip=>{const asset=assets.get(clip.asset.assetId);return <div key={clip.id} style={{left:percent(clip.start),width:percent(clip.sourceOut-clip.sourceIn)}} title={clip.source?.title??audioTrackName(index)}>{asset&&<AudioWaveform asset={asset} progress={0} range={timelineWaveformRange(asset,clip.sourceIn,clip.sourceOut)}/>}</div>})}</div>)}
      {!!sub.cues.length&&<div className="timeline-overview-row is-subtitle" aria-label="字幕轨">{sub.cues.map((cue,i)=><div key={cue.id} style={{left:percent(cue.start),width:percent(cue.end-cue.start)}} title={cue.text}><span>字幕{i+1}</span></div>)}</div>}
      {!visual.length&&!data.motionTrack.clips.length&&!data.audioTracks.length&&!sub.cues.length&&<p>暂无片段</p>}
    </div>
    {active&&placement&&createPortal(<div className="timeline-hover-preview" role="region" aria-label={`${node.title} · 时间线预览`} data-canvas-zoom={placement.scale} style={{left:placement.left,top:placement.top,width:placement.width,height:placement.height,transform:`scale(${placement.scale})`}} onPointerDown={e=>e.stopPropagation()} onKeyDownCapture={e=>{
      if(e.key==='Escape'){e.preventDefault();e.stopPropagation();context.dismissPreview();context.select(null)}
      else if(['Delete','Backspace'].includes(e.key)&&(e.target as Element).closest('button,input,textarea,select'))e.stopPropagation();
    }}>
      {error?<p>{error}</p>:plan?<TimelinePlayer key={node.id} projectId={node.projectId} nodeId={node.id} plan={plan} autoPlay overlay/>:<p>正在读取预览…</p>}
    </div>,document.body)}
    {context.overlaysVisible&&picker&&<TimelinePicker view={context.view} anchor={picker} scale={scale} busy={busy} onClose={()=>{setPicker(null);requestAnimationFrame(()=>{if(canvasActive.current&&document.activeElement===document.body)context.focus()})}} onSelect={id=>void add(id)}/>}
  </div>;
}
