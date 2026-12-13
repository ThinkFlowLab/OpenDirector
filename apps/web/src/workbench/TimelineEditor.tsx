import {useCallback,useEffect,useLayoutEffect,useMemo,useRef,useState,useSyncExternalStore,useImperativeHandle,type Ref,type PointerEvent} from 'react';
import type {CanvasTimelineGetResponse,CommandsTimelineOperation,ProjectAsset,CanvasTimelinePlan} from '@opendirector/contracts';
import type {WorkspaceController,WorkspaceView} from '../client/workspace';
import {assetThumbnailUrl} from '../client/local';
import {TimelinePlayer,type TimelinePlayerHandle} from './TimelinePlayer';
import {TimelinePosition} from './timelinePlayback';
import {timelineRows,timelineTracks,TICKS,FRAME,TRACK_CONTROLS_WIDTH,snapTick,canCut,projectOperation,audioTrackName,timelineWaveformRange,type TimelineRow} from './timelineEditorModel';
import {readTimeline} from '../client/timeline';
import {checked} from '../client/contracts';
import {NodeHistory} from './NodeHistory';
import {useTimelineExports} from './TimelineExportsProvider';
import {useTimelineFollow} from './useTimelineFollow';
import {useTimelineEditing} from './useTimelineEditing';
import {TimelineClipInspector,type TimelineInspectorHandle} from './TimelineClipInspector';
import {TimelineSourceCard} from './TimelineSourceCard';
import {AudioWaveform} from './AudioWaveform';
import {Icon} from '../ui/Icon';
import {ToolButton} from '../ui/ToolButton';
import {interactionTime,timelineMeasure,watchClosePaint} from './timelineInteraction';
import {useNotifications} from '../notifications/Notifications';
import {useTimelineTrackLayout} from './useTimelineTrackLayout';
import {TimelineMotionHandles} from './TimelineMotionHandles';
import './timeline.css';
const kinds=[['all','全部'],['image','图片'],['video','视频'],['audio','音频'],['text','文本'],['motion','动效']];
interface Drag {row:TimelineRow;side:'move'|'left'|'right';x:number;op:CommandsTimelineOperation|null;base:CanvasTimelineGetResponse;active:boolean;scrollLeft:number}
const title=(r:TimelineRow)=>('source' in r.clip?r.clip.source?.title:undefined)??r.kind;
export interface TimelineEditorHandle {prepareClose:()=>Promise<boolean>;prepareAssistant:()=>Promise<boolean>}
export function TimelineEditor({view,controller,nodeId,onClose,ref,preparingExit=false}:{view:WorkspaceView;controller:WorkspaceController;nodeId:string;onClose:()=>void;ref?:Ref<TimelineEditorHandle>;preparingExit?:boolean}){
  const projectId=view.snapshot!.project.id,state=view.snapshot!,center=useNotifications();
  const exportDownloads=useTimelineExports(projectId,nodeId);
  const editing=useTimelineEditing(view,controller,nodeId),{base,plan,error,count}=editing;
  const [tab,setTab]=useState('used'),[kind,setKind]=useState('all'),[selected,setSelected]=useState<string|null>(null),[panel,setPanel]=useState<'sources'|'detail'>('sources');
  const inspector=useRef<TimelineInspectorHandle>(null),sourceGrid=useRef<HTMLDivElement>(null),sourcePanel=useRef<HTMLElement>(null),panelPositions=useRef(new Map<string,number>()),sourcePositions=useRef(new Map<string,number>()),lastInspector=useRef<string|null>(null);
  const [position]=useState(()=>new TimelinePosition());
  const [zoom,setZoom]=useState(50),[snap,setSnap]=useState(true),[available,setAvailable]=useState(800),[gesture,setGesture]=useState<CommandsTimelineOperation|null>(null);
  const player=useRef<TimelinePlayerHandle>(null),scroll=useRef<HTMLDivElement>(null),drag=useRef<Drag|null>(null),subtitleFocus=useRef<string|null>(null),seeking=useRef(false);
  const dragScroll=useRef(0),dragPoint=useRef({x:0,y:0});
  const suppressClipClick=useRef(false);
  const gestureFrame=useRef(0),nextGesture=useRef<CommandsTimelineOperation|null>(null);
  const [closing,setClosing]=useState(false),[exporting,setExporting]=useState(false),[history,setHistory]=useState(false);
  const outputSubmitting=useRef(false);
  const editorRoot=useRef<HTMLElement>(null),historyButton=useRef<HTMLButtonElement>(null);
  useTimelineTrackLayout(scroll,selected,!!base);
  const closeTrace=useRef<{start:number;handled:number;pending:boolean}|null>(null);
  useEffect(()=>{editorRoot.current?.focus({preventScroll:true})},[]);
  useLayoutEffect(()=>()=>{if(closeTrace.current)timelineMeasure('close.unmount',closeTrace.current.start,{pending:closeTrace.current.pending})},[]);
  useEffect(()=>()=>{cancelAnimationFrame(gestureFrame.current);cancelAnimationFrame(dragScroll.current)},[]);
  function previewGesture(op:CommandsTimelineOperation|null){nextGesture.current=op;if(!gestureFrame.current)gestureFrame.current=requestAnimationFrame(()=>{gestureFrame.current=0;setGesture(nextGesture.current)})}
  function clearGesture(){cancelAnimationFrame(gestureFrame.current);gestureFrame.current=0;nextGesture.current=null;setGesture(null)}
  useEffect(()=>{if(!count&&selected===subtitleFocus.current){const el=window.document.querySelector<HTMLTextAreaElement>('.timeline-clip-inspector textarea:not(:disabled)');if(el){el.focus();subtitleFocus.current=null}}},[count,selected,panel,base?.document.revision]);
  const projected=useMemo(()=>editing.projected&&gesture?projectOperation(editing.projected.data,editing.projected.sub,gesture):editing.projected,[editing.projected,gesture]);
  const rows=useMemo(()=>projected?timelineRows(projected.data,projected.sub):[],[projected]),chosen=rows.find(r=>r.id===selected);
  const assets=useMemo(()=>new Map(state.assets.map(a=>[a.id,a])),[state.assets]),results=useMemo(()=>new Map(state.resultVersions.map(r=>[r.id,r])),[state.resultVersions]);
  const blocked=!!error||!!base?.node.locked;
  const rendering=state.jobs.some(j=>j.targetNodeId===nodeId&&j.kind==='timeline_render'&&!['succeeded','failed','cancelled'].includes(j.status));
  const outputBusy=exporting||exportDownloads.busy||rendering;
  const send=(op:CommandsTimelineOperation)=>!blocked&&editing.enqueue(op);
  const showingDetails=panel==='detail'&&!!chosen;
  function commitInspector(){return !inspector.current||inspector.current.commit()}
  useImperativeHandle(ref,()=>({prepareAssistant:async()=>{
    if(drag.current?.active||!commitInspector())return false;
    player.current?.pause();return await editing.flush();
  },prepareClose:async()=>{
    if(closeTrace.current||!commitInspector())return false;
    player.current?.pause();return await editing.flush();
  }}));
  function chooseClip(row:TimelineRow,locate=true){if(!commitInspector())return false;player.current?.pause();setSelected(row.id);setPanel('detail');if(locate)seek(row.start,false);return true}
  function returnToSources(){if(commitInspector())setPanel('sources')}
  useEffect(()=>{if(selected&&!chosen){setSelected(null);setPanel('sources')}},[selected,!!chosen]);
  useEffect(()=>{if(error&&lastInspector.current&&rows.some(r=>r.id===lastInspector.current)){setSelected(lastInspector.current);setPanel('detail')}else if(!count&&!error)lastInspector.current=null},[error,count]);
  useLayoutEffect(()=>{if(sourcePanel.current)sourcePanel.current.scrollTop=showingDetails?0:panelPositions.current.get(tab+':'+kind)??0;if(sourceGrid.current)sourceGrid.current.scrollTop=sourcePositions.current.get(tab+':'+kind)??0},[showingDetails,tab,kind]);

  function finishClose(){const trace=closeTrace.current,target=editorRoot.current;onClose();if(trace)requestAnimationFrame(()=>timelineMeasure('close.next-frame',trace.start,{pending:trace.pending,removed:!target?.isConnected}))}
  async function close(stamp?:number){
    if(closeTrace.current||!commitInspector())return;
    const trace={start:interactionTime(stamp),handled:performance.now(),pending:editing.hasPending()};closeTrace.current=trace;
    watchClosePaint(trace.start,trace.pending);
    timelineMeasure('close.input',trace.start);player.current?.pause();
    if(!trace.pending){timelineMeasure('close.save-wait',trace.handled,{pending:false});finishClose();return}
    setClosing(true);const saved=await editing.flush();timelineMeasure('close.save-wait',trace.handled,{pending:true,saved});
    if(saved){finishClose();return}
    closeTrace.current=null;setClosing(false);
    center.notify({key:'timeline-exit',level:'warning',message:'编辑尚未保存，重试成功后再退出。',confirmation:{id:'timeline-exit-confirm',title:'时间线尚未保存',onCancel:()=>center.dismissKey('timeline-exit')},actions:[{label:'取消退出',run:()=>center.dismissKey('timeline-exit')},{label:'重试',run:async()=>{if(await editing.retry()){center.dismissKey('timeline-exit');onClose()}}}]});
  }
  function hoverTiming(event:import('react').PointerEvent<HTMLElement>){
    const target=(event.target as Element).closest('.timeline-source-panel,.timeline-editor-preview,.timeline-track-panel,header');
    const area=target?.classList.contains('timeline-source-panel')?'sources':target?.classList.contains('timeline-editor-preview')?'preview':'tools';
    const start=interactionTime(event.timeStamp);timelineMeasure('pointer.'+area,start);
    requestAnimationFrame(()=>timelineMeasure('pointer-frame.'+area,start));
  }
  useLayoutEffect(()=>{if(!scroll.current)return;const observer=new ResizeObserver(()=>setAvailable(Math.max(100,scroll.current!.clientWidth-TRACK_CONTROLS_WIDTH)));observer.observe(scroll.current);return()=>observer.disconnect()},[!!base]);
  useEffect(()=>{const key=(e:KeyboardEvent)=>{
    if(e.isComposing||e.defaultPrevented||window.document.fullscreenElement)return;
    if(e.key==='Escape'){if(history||(e.target as Element)?.closest('.assistant-panel,.notification-stack'))return;e.preventDefault();e.stopPropagation();if(drag.current){drag.current=null;clearGesture()}else void close(e.timeStamp);return}
    if((e.target as Element)?.closest('input,textarea,[contenteditable=true],.assistant-panel'))return;
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'){e.preventDefault();if(!count&&editing.projected?.data[e.shiftKey?'redoStack':'undoStack']?.length)send({key:e.shiftKey?'redo':'undo'})}
    if(e.key==='Delete'&&chosen&&!count){e.preventDefault();send({key:'remove',clipId:chosen.id})}
  };window.document.addEventListener('keydown',key);return()=>window.document.removeEventListener('keydown',key)});
  const used=new Map<string,{asset:ProjectAsset;title:string;count:number}>();
  for(const r of rows){if(!('asset' in r.clip)||!r.clip.asset)continue;const asset=assets.get(r.clip.asset.assetId);if(!asset)continue;const old=used.get(asset.id);used.set(asset.id,{asset,title:title(r)==='color'?asset.name:title(r),count:(old?.count??0)+1})}
  const sources=tab==='used'?[...used.values()].map(v=>({...v,id:v.asset.id})):state.nodes.filter(n=>['image','video','audio','text','motion'].includes(n.kind)&&n.presentation.visible).map(n=>({id:n.id,asset:assets.get(results.get(n.currentResultVersionId??'')?.asset.assetId??''),title:n.title,count:used.get(results.get(n.currentResultVersionId??'')?.asset.assetId??'')?.count??0}));
  const visible=sources.filter(s=>kind==='all'||s.asset?.kind===kind),deleted=new Set(state.assetDeletions.map(d=>d.assetId));
  const chosenAsset=chosen&&'asset' in chosen.clip&&chosen.clip.asset?assets.get(chosen.clip.asset.assetId):undefined;
  const chosenTrack=chosen?.trackId===projected?.data.visualTrack.id?projected?.data.visualTrack:projected?.data.audioTracks.find(t=>t.id===chosen?.trackId);
  const hasVisualAudio=projected?.data.visualTrack.clips.some(c=>{const asset=c.kind==='video'?assets.get(c.asset.assetId):undefined;return asset?.kind==='video'&&asset.metadata.hasAudio&&!deleted.has(asset.id)})??false;
  const total=Math.max(0,...rows.map(r=>r.end),plan?.duration??0),width=Math.max(available,total/TICKS*zoom+16),ticksEvery=[1,2,5,10,15,30,60,120,300,600,1800,3600].find(t=>t*zoom>=80)??Math.ceil(80/zoom/3600)*3600;
  const fitZoom=Math.max(.0001,Math.min(180,(available-16)/(Math.max(total,FRAME)/TICKS))),minZoom=Math.min(8,fitZoom);
  const followTransport=useTimelineFollow(scroll,position,zoom,available,width,!!base,()=>seeking.current||!!drag.current);
  const seek=(tick:number,align=true)=>{const next=Math.min(plan?.duration??0,Math.max(0,align?Math.round(tick/FRAME)*FRAME:tick));position.set(next);player.current?.seek(next)};
  function trackSeek(e:PointerEvent<HTMLElement>,begin=false){
    const ruler=scroll.current?.querySelector<HTMLElement>('.timeline-time-ruler');if(!ruler)return;
    if(begin){e.preventDefault();e.stopPropagation();seeking.current=true;e.currentTarget.setPointerCapture(e.pointerId)}
    if(seeking.current)seek((e.clientX-ruler.getBoundingClientRect().left)/zoom*TICKS);
  }
  function endSeek(e:PointerEvent<HTMLElement>){seeking.current=false;if(e.currentTarget.hasPointerCapture(e.pointerId))e.currentTarget.releasePointerCapture(e.pointerId)}
  function changeZoom(next:number){setZoom(next)}
  const trackList=projected?timelineTracks(projected.data,projected.sub):[];
  function addSource(id:string,trackId?:string,start?:number,index?:number){
    if(blocked)return;const s=sources.find(s=>s.id===id);if(!s?.asset||deleted.has(s.asset.id))return;
    const targetKind=trackList.find(t=>t.id===trackId)?.kind;
    if(trackId&&((s.asset.kind==='audio'&&targetKind!=='audio')||(s.asset.kind==='text'&&targetKind!=='text')||(s.asset.kind==='motion'&&targetKind!=='motion')||(['image','video'].includes(s.asset.kind)&&targetKind!=='visual'))){center.notify({key:'timeline-drop',level:'warning',message:'该素材类型不能加入此轨道。'});return}
    const placement={...(s.asset.kind==='audio'&&trackId?{trackId}:{}),...(['audio','text','motion'].includes(s.asset.kind)&&start!==undefined?{start}:{}),...(['image','video'].includes(s.asset.kind)&&index!==undefined?{index}:{})};
    if(tab==='used')editing.enqueue({key:'add_asset',assetId:s.asset.id,...placement});
    else{const n=state.nodes.find(n=>n.id===id)!;editing.enqueue({key:'add',sourceNodeId:n.id,sourceResultVersionId:n.currentResultVersionId!,...placement},[n])}
  }
  function begin(e:PointerEvent<HTMLButtonElement>,row:TimelineRow){
    if(e.button!==0)return;e.preventDefault();e.stopPropagation();suppressClipClick.current=false;if(!chooseClip(row,false)||blocked||!base)return;
    const side=(e.target as HTMLElement).dataset.edge as 'left'|'right'|undefined;
    drag.current={row,side:side??'move',x:e.clientX,op:null,base,active:false,scrollLeft:scroll.current?.scrollLeft??0};dragPoint.current={x:e.clientX,y:e.clientY};e.currentTarget.setPointerCapture(e.pointerId);
    cancelAnimationFrame(dragScroll.current);dragScroll.current=requestAnimationFrame(autoScroll);
  }
  function autoScroll(){
    const d=drag.current,el=scroll.current;if(!d||!el)return;
    if(d.active){const box=el.getBoundingClientRect(),point=dragPoint.current;
      const speed=(value:number,low:number,high:number)=>value<low+28?-Math.min(14,(low+28-value)/2):value>high-28?Math.min(14,(value-high+28)/2):0;
      const x=el.scrollLeft,y=el.scrollTop;el.scrollLeft+=speed(point.x,box.left+TRACK_CONTROLS_WIDTH,box.right);el.scrollTop+=speed(point.y,box.top+26,box.bottom);
      if(x!==el.scrollLeft||y!==el.scrollTop)updateDrag(point.x,point.y);
    }
    dragScroll.current=requestAnimationFrame(autoScroll);
  }
  function move(e:PointerEvent<HTMLButtonElement>){dragPoint.current={x:e.clientX,y:e.clientY};updateDrag(e.clientX,e.clientY)}
  function updateDrag(clientX:number,clientY:number){
    const d=drag.current;if(!d)return;const pixels=clientX-d.x+(scroll.current?.scrollLeft??0)-d.scrollLeft,delta=pixels/zoom*TICKS;if(Math.abs(pixels)<3&&!d.active)return;d.active=true;
    const r=d.row,points=[0,position.getSnapshot(),...rows.filter(n=>n.id!==r.id).flatMap(n=>[n.start,n.end])],q=r.kind==='audio'?TICKS/48000:FRAME;
    let op:CommandsTimelineOperation|null=null;
    if(d.side==='move'){
      if(['image','video','color'].includes(r.kind)){
        const others=rows.filter(n=>n.trackId===r.trackId&&n.id!==r.id),target=r.start+delta+(r.end-r.start)/2;
        op={key:'reorder',clipId:r.id,index:others.filter(n=>(n.start+n.end)/2<target).length};
      }else{const target=window.document.elementFromPoint(clientX,clientY)?.closest<HTMLElement>('.timeline-edit-track'),trackId=r.kind==='audio'&&target?.classList.contains('is-audio')?target.dataset.trackId:r.trackId;
        op={key:'move',clipId:r.id,start:snapTick(r.start+delta,points,zoom,snap,q),...(r.kind==='audio'?{trackId}:{})};
        if(r.kind==='audio'&&trackId!==r.trackId)op.start=r.start;
      }
    }else{
      const boundary=snapTick((d.side==='left'?r.start:r.end)+delta,points,zoom,snap,q),span=r.end-r.start;
      if(r.kind==='text')op={key:'subtitle.time',clipId:r.id,start:d.side==='left'?Math.min(boundary,r.end-FRAME):r.start,end:d.side==='right'?Math.max(boundary,r.start+FRAME):r.end};
      else if(r.kind==='image')op={key:'duration',clipId:r.id,duration:Math.max(FRAME,Math.round((d.side==='left'?r.end-boundary:boundary-r.start)/FRAME)*FRAME)};
      else if('sourceIn' in r.clip){
        const asset=assets.get(r.clip.asset.assetId),duration=asset&&'duration' in asset.metadata?Math.floor(asset.metadata.duration.ticks*TICKS/asset.metadata.duration.ticksPerSecond):r.clip.sourceOut;
        const change=d.side==='left'?boundary-r.start:boundary-r.end;
        const sourceIn=d.side==='left'?Math.max(0,['audio','motion'].includes(r.kind)?r.clip.sourceIn-r.start:0,Math.min(r.clip.sourceOut-q,r.clip.sourceIn+change)):r.clip.sourceIn;
        const sourceOut=d.side==='right'?Math.min(duration,Math.max(sourceIn+q,r.clip.sourceOut+change)):r.clip.sourceOut;
        op={key:'trim',clipId:r.id,sourceIn,sourceOut,...(['audio','motion'].includes(r.kind)&&d.side==='left'?{start:r.start+sourceIn-r.clip.sourceIn}:{})};
      }
      void span;
    }
    d.op=op;previewGesture(op);
  }
  function finish(e:PointerEvent<HTMLButtonElement>,cancel=false){const d=drag.current;drag.current=null;if(d)suppressClipClick.current=d.active;cancelAnimationFrame(dragScroll.current);if(e.currentTarget.hasPointerCapture(e.pointerId))e.currentTarget.releasePointerCapture(e.pointerId);clearGesture();if(d?.active&&d.op&&!cancel){const same=d.op.key==='reorder'&&d.op.index===d.row.index;if(!same)editing.enqueue(d.op,[],count?undefined:d.base)}}
  function removeTrack(id:string){const track=projected?.data.audioTracks.find(t=>t.id===id);if(!track)return;const act=()=>send({key:'track.remove',trackId:id,confirmed:true});if(!track.clips.length){act();return}center.notify({key:'timeline-track-delete',level:'warning',message:`该音轨包含 ${track.clips.length} 个片段，是否删除？源素材保留。`,confirmation:{id:'timeline-track-delete',title:'删除音轨',onCancel:()=>center.dismissKey('timeline-track-delete')},actions:[{label:'取消',run:()=>center.dismissKey('timeline-track-delete')},{label:'删除',run:()=>{act();center.dismissKey('timeline-track-delete')}}]})}
  async function exportTimeline(delivery:'video_node'|'download'){
    if(outputSubmitting.current||outputBusy||blocked||!commitInspector())return;outputSubmitting.current=true;setExporting(true);
    let operationId:string|null=null;
    try{if(!await editing.flush())return;const b=await readTimeline(projectId,nodeId);
      const cmd=checked<import('@opendirector/contracts').CommandsTimelineRenderCommand>('CommandsTimelineRenderCommand',{contractVersion:1,projectId,operationId:crypto.randomUUID(),command:'timeline.render',expectedVersions:b.expectedVersions,payload:{nodeId,delivery}});
      operationId=cmd.operationId;if(delivery==='download')exportDownloads.exports.register(projectId,nodeId,operationId);
      const receipt=await controller.mutateCanvas(cmd);
      if(delivery==='download'){
        if(receipt)exportDownloads.exports.accept(operationId,receipt);
        else if(controller.getState().pending)exportDownloads.exports.uncertain(operationId);
        else exportDownloads.exports.reject(operationId,controller.getState().error||'下载任务未能提交。');
      }
      if(receipt?.outcome==='accepted')center.notify({key:'timeline-output:'+operationId,level:'success',message:delivery==='download'?'已提交 MP4 渲染，完成后发起文件下载。':'已提交视频导出，视频节点已创建，可在任务面板查看进度。'});
    }catch(e){if(delivery==='download'&&operationId)exportDownloads.exports.uncertain(operationId);center.notify({key:'timeline-export',level:'error',message:e instanceof Error?e.message:'输出未能提交。'})}finally{outputSubmitting.current=false;setExporting(false)}
  }
  const versions=state.resultVersions.filter(r=>r.nodeId===nodeId),currentResult=versions.find(r=>r.id===base?.node.currentResultVersionId),currentSnapshot=state.inputSnapshots.find(s=>s.id===currentResult?.inputSnapshotId);
  const rendered=currentSnapshot?.configuration.type==='timeline_render'?currentSnapshot.configuration:null;
  const outputStatus=!currentResult?'当前编排尚未导出':!!rendered&&rendered.document.revision===base?.document.revision&&rendered.subtitles[0]?.revision===base?.subtitle.revision?'成片与当前编排一致':'当前编排已修改，历史成片保留';
  const hasHistory=(which:'undoStack'|'redoStack')=>!!projected?.data[which]?.length;
  // During a drag, reuse source metadata while immediately projecting interval changes.
  const previewPlan=useMemo(()=>plan&&projected?projectPreview(plan,rows,projected.data):plan,[plan,rows,projected?.data]);
  return <section ref={editorRoot} role="dialog" aria-label="时间线编辑器" className="timeline-editor-shell" data-testid="timeline-editor" onPointerOverCapture={hoverTiming} tabIndex={-1} aria-busy={closing||preparingExit} inert={preparingExit}>
    <header><strong>{base?.node.title??'时间线'}</strong><div><small role="status">{error?'保存失败':count?'正在保存':'已保存'}</small>{!!versions.length&&<ToolButton buttonRef={historyButton} icon="history" label="导出历史" disabled={!!count} onClick={()=>{if(commitInspector()){player.current?.pause();setHistory(v=>!v)}}}/>}<ToolButton icon="video" label="导出视频" side="bottom" reason={outputBusy?'正在处理输出任务':'创建独立视频节点'} disabled={blocked||outputBusy||!plan?.duration} onClick={()=>void exportTimeline('video_node')}/><ToolButton icon="download" label="下载" side="bottom" reason={outputBusy?'正在处理输出任务':'下载 MP4，不增加工程素材'} disabled={blocked||outputBusy||!plan?.duration} onClick={()=>void exportTimeline('download')}/><ToolButton icon="close" label="关闭时间线编辑器" onClick={e=>void close(e.timeStamp)}/></div></header>
    {error&&<div className="timeline-save-error" role="alert">{error}<button onClick={()=>void editing.retry()}>重试保存</button><button onClick={()=>center.notify({key:'timeline-reload',message:'重新读取将放弃本机尚未保存的编辑，已保存内容保留。',confirmation:{id:'timeline-reload',title:'重新读取时间线',onCancel:()=>center.dismissKey('timeline-reload')},actions:[{label:'取消',run:()=>center.dismissKey('timeline-reload')},{label:'确认',run:()=>{editing.reload();center.dismissKey('timeline-reload')}}]})}>重新读取</button></div>}
    <div className="timeline-editor-top">
      <aside ref={sourcePanel} onScroll={e=>{if(!showingDetails&&e.target===e.currentTarget)panelPositions.current.set(tab+':'+kind,e.currentTarget.scrollTop)}} className={`timeline-source-panel${showingDetails?' is-details':''}`} aria-label="时间线素材">
        {showingDetails&&chosen?<><header className="timeline-detail-heading"><button className="timeline-detail-back" onPointerDown={e=>e.preventDefault()} onClick={returnToSources}><Icon name="chevronRight"/>返回素材区</button><strong>{title(chosen)}</strong></header>
          <TimelineClipInspector key={chosen.id} ref={inspector} row={chosen} asset={chosenAsset} unavailable={!!chosenAsset&&deleted.has(chosenAsset.id)} nodeId={nodeId} sourceVersion={'source' in chosen.clip?results.get(chosen.clip.source?.resultVersionId??'')?.sequence:undefined} trackVolume={chosenTrack?.volume} trackMuted={chosenTrack?.muted} blocked={blocked} send={op=>{const accepted=send(op);if(accepted)lastInspector.current=chosen.id;return accepted}} update={()=>{if('source' in chosen.clip&&chosen.clip.source){const sourceId=chosen.clip.source.nodeId;const n=state.nodes.find(n=>n.id===sourceId);if(n)editing.enqueue({key:'source.update',clipId:chosen.id},[n])}}}/></>:
          <><nav>{[['used','已添加'],['canvas','画布节点']].map(([id,label])=><button key={id} aria-pressed={tab===id} onClick={()=>setTab(id)}>{label}</button>)}</nav>
          <nav className="timeline-kind-tabs">{kinds.map(([id,label])=><button key={id} aria-pressed={kind===id} onClick={()=>setKind(id)}>{label}</button>)}</nav>
          <div ref={sourceGrid} className="timeline-source-grid" onScroll={e=>sourcePositions.current.set(tab+':'+kind,e.currentTarget.scrollTop)}>{visible.map(s=><TimelineSourceCard key={tab+':'+s.id} id={s.id} title={s.title} asset={s.asset} count={s.count} deleted={!!s.asset&&deleted.has(s.asset.id)} blocked={blocked} onAdd={()=>addSource(s.id)}/>)}{!visible.length&&<p>暂无此类型素材</p>}</div></>}
      </aside>
      <div className="timeline-editor-preview" aria-label="成片预览" data-output-status={outputStatus}>{previewPlan?<TimelinePlayer ref={player} projectId={projectId} nodeId={nodeId} plan={previewPlan} onPosition={position.set} onTransport={followTransport} screenOverlay={<TimelineMotionHandles row={chosen} asset={chosenAsset} output={previewPlan.output} position={position} blocked={blocked} pause={()=>player.current?.pause()} preview={previewGesture} commit={op=>send(op)}/>}/>:<p>{error||'正在读取时间线…'}</p>}</div>
    </div>
    <section className="timeline-track-panel" aria-label="时间线轨道编辑">
      <div className="timeline-edit-tools"><TimelineEditActions position={position} chosen={chosen} blocked={blocked||!!count} undo={!hasHistory('undoStack')} redo={!hasHistory('redoStack')} send={send}/>
        <div><ToolButton icon="magnet" label="自动吸附" reason={snap?'关闭自动吸附':'开启自动吸附'} active={snap} pressed={snap} side="top" onClick={()=>setSnap(v=>!v)}/><ToolButton icon="audioAdd" label="添加音轨" reason={projected&&projected.data.audioTracks.length>=(base?.capabilities.maxAudioTracks??3)?'最多支持3条音轨':undefined} disabled={blocked||!!count||!!projected&&projected.data.audioTracks.length>=(base?.capabilities.maxAudioTracks??3)} side="top" onClick={()=>send({key:'track.add'})}/><ToolButton icon="fit" label="适配全部" side="top" onClick={()=>changeZoom(fitZoom)}/><input className="timeline-white-range" aria-label="时间线视图缩放" type="range" min={minZoom} max={180} step="any" value={zoom} style={{'--range-progress':`${(zoom-minZoom)/(180-minZoom)*100}%`} as import('react').CSSProperties} onChange={e=>changeZoom(Number(e.target.value))}/></div></div>
      <div ref={scroll} className="timeline-track-scroll"><div className="timeline-track-content" style={{width:width+TRACK_CONTROLS_WIDTH}}>
        <div className="timeline-time-ruler" style={{width,marginLeft:TRACK_CONTROLS_WIDTH}} onPointerDown={e=>trackSeek(e,true)} onPointerMove={e=>trackSeek(e)} onPointerUp={endSeek} onPointerCancel={endSeek}>{Array.from({length:Math.max(1,Math.floor((width-48)/zoom/ticksEvery)+1)},(_,i)=><span key={i} style={{left:i*ticksEvery*zoom}}>{Math.floor(i*ticksEvery/60).toString().padStart(2,'0')}:{(i*ticksEvery%60).toString().padStart(2,'0')}</span>)}</div>
        {trackList.map(track=><div key={track.id} className={`timeline-edit-track is-${track.kind}`} data-track-id={track.id}><div className="timeline-track-name" aria-label={`${track.name}轨道控制`}>{track.kind==='visual'&&projected&&<TrackControls track={{...projected.data.visualTrack,name:'画面轨'}} blocked={blocked||!!count||!hasVisualAudio} send={send}/>}{track.kind==='audio'&&projected&&<TrackControls track={{...projected.data.audioTracks.find(t=>t.id===track.id)!,name:track.name}} blocked={blocked||!!count} send={send} remove={()=>removeTrack(track.id)} index={projected.data.audioTracks.findIndex(t=>t.id===track.id)} total={projected.data.audioTracks.length}/>}</div><div className="timeline-track-lane" style={{width}} onDragOver={e=>{if(e.dataTransfer.types.includes('application/opendirector-timeline-source'))e.preventDefault()}} onDrop={e=>{e.preventDefault();const start=snapTick((e.clientX-e.currentTarget.getBoundingClientRect().left)/zoom*TICKS,[0,position.getSnapshot(),...rows.flatMap(r=>[r.start,r.end])],zoom,snap);addSource(e.dataTransfer.getData('application/opendirector-timeline-source'),track.id,start,rows.filter(r=>r.trackId===track.id&&r.end<=start).length)}} onPointerDown={e=>{if(e.target===e.currentTarget){if(!commitInspector())return;setSelected(null);setPanel('sources');seek((e.clientX-e.currentTarget.getBoundingClientRect().left)/zoom*TICKS)}}}>
          {rows.filter(r=>r.trackId===track.id).map(r=>{const asset='asset' in r.clip&&r.clip.asset?assets.get(r.clip.asset.assetId):null;return <button key={r.id} data-clip-id={r.id} aria-label={`${title(r)} · 片段`} aria-pressed={selected===r.id} className="timeline-edit-clip" style={{left:r.start/TICKS*zoom,width:Math.max(2,(r.end-r.start)/TICKS*zoom),backgroundImage:asset&&['image','video'].includes(asset.kind)?`url(${assetThumbnailUrl(projectId,asset.id)})`:undefined}} onPointerDown={e=>begin(e,r)} onPointerMove={move} onPointerUp={e=>finish(e)} onPointerCancel={e=>finish(e,true)} onClick={e=>{e.stopPropagation();if(e.detail!==0&&suppressClipClick.current){suppressClipClick.current=false;return}chooseClip(r)}} onDoubleClick={()=>{if(r.kind==='text'&&chooseClip(r)){subtitleFocus.current=r.id;const el=window.document.querySelector<HTMLTextAreaElement>('.timeline-clip-inspector textarea:not(:disabled)');if(el){el.focus();subtitleFocus.current=null}}}}>
            <i data-edge="left" className="timeline-clip-edge is-left"/>{r.kind==='audio'&&asset&&<AudioWaveform asset={asset} progress={0} range={timelineWaveformRange(asset,r.clip.sourceIn,r.clip.sourceOut)}/>}<span>{'text' in r.clip?r.clip.text:title(r)}</span><small>{((r.end-r.start)/TICKS).toFixed(2)}s</small><i data-edge="right" className="timeline-clip-edge is-right"/>
          </button>})}
        </div></div>)}
        <TimelinePlayhead position={position} zoom={zoom} onPointerDown={e=>trackSeek(e,true)} onPointerMove={e=>trackSeek(e)} onPointerUp={endSeek} onPointerCancel={endSeek}/>
      </div></div>
    </section>
    {history&&<NodeHistory anchor={historyButton} downloads position={{nodeId,x:0,y:0}} canvas={{viewport:{x:0,y:0,zoom:1},element:editorRoot}} view={view} controller={controller} onClose={focus=>{setHistory(false);if(focus)historyButton.current?.focus({preventScroll:true})}}/>}
  </section>;
}
function TimelinePlayhead({position,zoom,...events}:{position:TimelinePosition;zoom:number}&Pick<import('react').HTMLAttributes<HTMLDivElement>,'onPointerDown'|'onPointerMove'|'onPointerUp'|'onPointerCancel'>){
  const tick=useSyncExternalStore(position.subscribe,position.getSnapshot);
  return <div className="timeline-playhead" aria-label="时间线播放头" style={{left:TRACK_CONTROLS_WIDTH+tick/TICKS*zoom}} {...events}><i/></div>;
}
function TimelineEditActions({position,chosen,blocked,undo,redo,send}:{position:TimelinePosition;chosen:TimelineRow|undefined;blocked:boolean;undo:boolean;redo:boolean;send:(op:CommandsTimelineOperation)=>void}){
  const cutSnapshot=useCallback(()=>Number(canCut(chosen,position.getSnapshot()))+2*Number(canCut(chosen,position.getSnapshot(),true)),[chosen,position]);
  const cut=useSyncExternalStore(position.subscribe,cutSnapshot);
  return <div>{([['undo','撤销',undo],['redo','重做',redo],['split','分割',!(cut&2)],['trim_left','向左裁剪',!(cut&1)],['trim_right','向右裁剪',!(cut&1)],['remove','删除',!chosen]] as const).map(([key,label,disabled])=><ToolButton key={key} label={label} side="top" icon={key==='split'?'scissors':key==='remove'?'trash':key==='trim_left'?'trimLeft':key==='trim_right'?'trimRight':key} disabled={blocked||disabled} onClick={()=>{if(key==='undo'||key==='redo')send({key});else if(chosen)send(key==='remove'?{key,clipId:chosen.id}:{key,clipId:chosen.id,position:position.getSnapshot()})}}/>)}</div>;
}
function TrackControls({track,blocked,send,remove,index=0,total=0}:{track:{id:string;name:string;volume?:number;muted?:boolean};blocked:boolean;send:(o:CommandsTimelineOperation)=>void;remove?:()=>void;index?:number;total?:number}){
  const [volume,setVolume]=useState(track.volume??1);const latestVolume=useRef(volume);useEffect(()=>{setVolume(track.volume??1);latestVolume.current=track.volume??1},[track.volume]);
  const committed=useRef(track.volume??1);useEffect(()=>{committed.current=track.volume??1},[track.volume]);
  const commit=()=>{if(latestVolume.current!==committed.current){committed.current=latestVolume.current;send({key:'volume',trackId:track.id,muted:track.muted??false,volume:latestVolume.current})}};
  return <div className="timeline-track-controls">

    <ToolButton icon={track.muted?'muted':'volume'} label={`${track.name}静音`} reason={track.muted?'取消静音':'静音'} active={track.muted} pressed={track.muted??false} side="top" disabled={blocked} onClick={()=>send({key:'volume',trackId:track.id,muted:!track.muted,volume})}/>
    <input className="timeline-white-range" aria-label={`${track.name}音量`} type="range" min={0} max={4} step={.05} value={volume} style={{'--range-progress':`${volume/4*100}%`} as import('react').CSSProperties} disabled={blocked} onChange={e=>{latestVolume.current=Number(e.target.value);setVolume(latestVolume.current)}} onPointerUp={commit} onKeyUp={commit} onBlur={commit}/>
    {remove&&<><ToolButton icon="arrowUp" label={`上移${track.name}`} side="top" disabled={blocked||index===0} onClick={()=>send({key:'track.reorder',trackId:track.id,index:index-1})}/><ToolButton icon="arrowDown" label={`下移${track.name}`} side="top" disabled={blocked||index===total-1} onClick={()=>send({key:'track.reorder',trackId:track.id,index:index+1})}/></>}
    {remove&&<ToolButton icon="trash" label={`删除${track.name}`} side="top" disabled={blocked} onClick={remove}/>}
  </div>;
}
function projectPreview(plan:CanvasTimelinePlan,rows:TimelineRow[],data:import('@opendirector/contracts').ProjectTimelineData):CanvasTimelinePlan{
  const byId=new Map(rows.map(r=>[r.id,r]));
  const visual=plan.visual.flatMap(v=>{const r=byId.get(v.clipId);return r?[{...v,start:r.start,end:r.end,...('sourceIn' in r.clip?{sourceIn:r.clip.sourceIn,sourceOut:r.clip.sourceOut}:{})}]:[]}).sort((a,b)=>a.start-b.start);
  const audio=plan.audio.flatMap(v=>{const r=byId.get(v.clipId);if(!r||!('volume' in r.clip))return [];const track=r.trackId===data.visualTrack.id?data.visualTrack:data.audioTracks.find(t=>t.id===r.trackId);return [{...v,start:r.start,end:r.end,sourceIn:r.clip.sourceIn,sourceOut:r.clip.sourceOut,volume:r.clip.volume*(track?.volume??1),muted:r.clip.muted||!!track?.muted}]});
  const motion=plan.motion.flatMap(v=>{const r=byId.get(v.clipId);return r&&'transform' in r.clip?[{...v,start:r.start,end:r.end,sourceIn:r.clip.sourceIn,sourceOut:r.clip.sourceOut,transform:r.clip.transform}]:[]});
  const subtitles=plan.subtitles.flatMap(v=>{const r=byId.get(v.clipId);return r?[{...v,start:r.start,end:r.end}]:[]});
  const duration=Math.ceil(Math.max(0,...rows.map(r=>r.end))/FRAME)*FRAME;
  return {...plan,visual,motion,audio,subtitles,duration,visualEnd:Math.max(0,...visual.map(v=>v.end))};
}
