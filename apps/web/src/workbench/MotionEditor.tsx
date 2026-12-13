import {useMotionLibrary} from './MotionLibraryContext';
import {useContext,useEffect,useImperativeHandle,useLayoutEffect,useMemo,useRef,useState,type CSSProperties,type PointerEvent,type Ref} from 'react';
import type {MotionCompiledProgram,MotionGetResponse} from '@opendirector/contracts';
import type {WorkspaceController,WorkspaceView} from '../client/workspace';
import {MotionSurface} from '../motion/MotionSurface';
import {MotionPreviewPlayback} from '../motion/previewPlayback';
import {transformPoint} from '../motion/renderer';
import {PlaybackContext} from './previewPlayback';
import {useSharedGeneration} from './GenerationProvider';
import {MotionGenerationPanel} from './MotionGenerationPanel';
import {MotionLayerInspector,type MotionInspectorHandle} from './MotionLayerInspector';
import {NodeHistory} from './NodeHistory';
import {useMotionEditing} from './useMotionEditing';
import {evaluateFrame,hitLayer,layerCorners,motionRows,motionLayerStartFrame,projectMotion,timeOperation,translatePose,validateMotionOperation,FRAME,TICKS,type MotionOperation} from './motionEditorModel';
import {snapTick,TRACK_CONTROLS_WIDTH} from './timelineEditorModel';
import type {TimelineEditorHandle} from './TimelineEditor';
import {useNotifications} from '../notifications/Notifications';
import {ToolButton} from '../ui/ToolButton';
import {Icon} from '../ui/Icon';
import './timeline.css';
import './motion-editor.css';
import {useMotionOutputs,useMotionOutputTools} from './MotionOutputsProvider';

type Gesture={base:MotionGetResponse;capture:HTMLElement;kind:'canvas'|'track';mode:'move'|'scale'|'rotate'|'left'|'right';pointer:number;x:number;y:number;frame:number;program:MotionCompiledProgram;id:string;operation:MotionOperation|null;scaleX:number;scaleY:number;centre:readonly[number,number];parentIn?:number;zoom:number};
export function MotionEditor({view,controller,nodeId,onClose,ref,preparingExit=false}:{view:WorkspaceView;controller:WorkspaceController;nodeId:string;onClose:()=>void;ref?:Ref<TimelineEditorHandle>;preparingExit?:boolean}){
  const editing=useMotionEditing(view,controller,nodeId),generation=useSharedGeneration(),center=useNotifications();
  const outputs=useMotionOutputs(),outputTools=useMotionOutputTools(view.snapshot!.project.id,nodeId,view.snapshot!.nodes.find(n=>n.id===nodeId)?.currentResultVersionId??null);
  const root=useRef<HTMLElement>(null),screen=useRef<HTMLDivElement>(null),stage=useRef<HTMLDivElement>(null),scroll=useRef<HTMLDivElement>(null),inspector=useRef<MotionInspectorHandle>(null),historyButton=useRef<HTMLButtonElement>(null);
  const coordinator=useContext(PlaybackContext),[selected,setSelected]=useState<string|null>(null),[details,setDetails]=useState(false),[collapsed,setCollapsed]=useState<Set<string>>(()=>new Set());
  const [focused,setFocused]=useState<string|null>(null);
  const [frame,setFrame]=useState(0),position=useRef(0),[playing,setPlaying]=useState(false),[ready,setReady]=useState(false),[drawError,setDrawError]=useState(''),[retry,setRetry]=useState(0);
  const [zoom,setZoom]=useState(70),[snap,setSnap]=useState(true),[available,setAvailable]=useState(600),[fit,setFit]=useState({width:640,height:360}),[history,setHistory]=useState(false),[closing,setClosing]=useState(false);
  const seeking=useRef<number|null>(null);
  const [operation,setOperation]=useState<MotionOperation|null>(null),gesture=useRef<Gesture|null>(null),latestOperation=useRef<MotionOperation|null>(null),gestureFrame=useRef(0);
  const pauseRef=useRef(()=>{}),[clock]=useState(()=>new MotionPreviewPlayback(()=>pauseRef.current()));
  pauseRef.current=()=>{clock.halt();setPlaying(false)};
  const node=view.snapshot!.nodes.find(n=>n.id===nodeId),base=editing.base,bundle=base?.bundle;
  // A gesture owns one frozen baseline. Both the canvas and track rows read its projection.
  const previewBase=gesture.current?.base??base;
  const previewBundle=useMemo(()=>previewBase?.bundle&&operation?projectMotion(previewBase.bundle,operation):previewBase?.bundle,[previewBase?.bundle,operation]);
  const program=useMemo(()=>previewBase?.program&&previewBundle?{...previewBase.program,scene:previewBundle.scene}:previewBase?.program,[previewBase?.program,previewBundle]);
  const rows=useMemo(()=>previewBundle?motionRows(previewBundle,collapsed):[],[previewBundle,collapsed]);
  const chosen=bundle?.scene.layers.find(l=>l.id===selected),last=program?program.scene.duration/FRAME-1:0;
  const previewFocus=details&&!playing?focused:null;
  const library=useMotionLibrary();
  const blocked=!!node?.locked||editing.busy||editing.pending||editing.conflict||!!editing.error||!!base?.diagnostic;
  const evaluated=useMemo(()=>program?evaluateFrame(program,Math.min(frame,last)):[],[program,frame,last]);
  const selectedFrame=evaluated.find(l=>l.layer.id===selected&&l.active),corners=selectedFrame?layerCorners(selectedFrame.matrix,selectedFrame.layer):[];
  const versions=view.snapshot!.resultVersions.filter(r=>r.nodeId===nodeId);
  useEffect(()=>{root.current?.focus({preventScroll:true});void generation.open(nodeId);return()=>{cancelAnimationFrame(gestureFrame.current);clock.halt()}},[nodeId]);
  useEffect(()=>{if(generation.nodeId!==nodeId&&!closing)void generation.open(nodeId)},[generation.nodeId,nodeId,closing]);
  useEffect(()=>{if(selected&&!chosen){setSelected(null);setDetails(false);setFocused(null)}},[selected,!!chosen]);
  useEffect(()=>{setSelected(null);setDetails(false);setFocused(null);clock.pause()},[base?.working?.baseResultVersionId]);
  useEffect(()=>{if(base?.working?.conflict||base?.diagnostic)clock.pause()},[base?.working?.conflict,base?.diagnostic]);
  useEffect(()=>{if(!root.current)return;return coordinator?.register('motion-editor:'+nodeId,{root:root.current,media:clock})},[nodeId,coordinator,clock]);
  useEffect(()=>{const stop=()=>{clock.pause();clearGesture();seeking.current=null};const hidden=()=>{if(document.hidden)stop()};window.addEventListener('pagehide',stop);document.addEventListener('visibilitychange',hidden);return()=>{window.removeEventListener('pagehide',stop);document.removeEventListener('visibilitychange',hidden)}},[clock]);
  useEffect(()=>{position.current=Math.min(position.current,last);setFrame(position.current)},[last]);
  const resourceIdentity=JSON.stringify([program?.resources,retry]);
  useEffect(()=>{setReady(false);setDrawError('')},[resourceIdentity]);
  useEffect(()=>{if(!playing||!program)return;const from=position.current,start=performance.now();let token=0;
    const tick=(now:number)=>{if(document.hidden){clock.pause();return}const next=from+Math.floor(Math.max(0,now-start)*30/1000);if(next>last){clock.ended();position.current=0;setFrame(0);setPlaying(false);return}position.current=next;clock.currentTime=next/30;setFrame(next);token=requestAnimationFrame(tick)};
    token=requestAnimationFrame(tick);return()=>cancelAnimationFrame(token);
  },[playing,program,last]);
  useLayoutEffect(()=>{if(!screen.current||!scroll.current)return;const observer=new ResizeObserver(()=>{
    const box=screen.current!,w=Math.max(1,box.clientWidth),h=Math.max(1,box.clientHeight),ratio=(program?.scene.width??16)/(program?.scene.height??9);
    setFit(w/h>ratio?{width:h*ratio,height:h}:{width:w,height:w/ratio});setAvailable(Math.max(160,scroll.current!.clientWidth-TRACK_CONTROLS_WIDTH));
  });observer.observe(screen.current);observer.observe(scroll.current);return()=>observer.disconnect()},[program?.scene.width,program?.scene.height]);
  function pause(){clock.pause()}
  function seek(value:number){pause();const next=Math.max(0,Math.min(last,Math.round(value)));position.current=next;setFrame(next);clock.seek(next/30)}
  function trackSeek(e:PointerEvent,start=false){
    if(start){if(e.button!==0||!commit())return;e.preventDefault();e.stopPropagation();pause();seeking.current=e.pointerId;e.currentTarget.setPointerCapture(e.pointerId)}
    if(seeking.current!==e.pointerId)return;
    const content=root.current?.querySelector('.motion-track-content')?.getBoundingClientRect();
    if(content)seek((e.clientX-content.left-TRACK_CONTROLS_WIDTH)/zoom*30);
  }
  function endSeek(e:PointerEvent){if(seeking.current===e.pointerId)seeking.current=null}
  function play(){if(!program||!ready||drawError||base?.diagnostic)return;if(playing){pause();return}if(coordinator?.activate('motion-editor:'+nodeId)===false)return;setFocused(null);clock.play();setPlaying(true)}
  function commit(){return !inspector.current||inspector.current.commit()}
  function choose(id:string|null){
    if(gesture.current||seeking.current!==null||!commit())return false;
    pause();setSelected(id);setDetails(!!id);setFocused(id);
    if(id&&bundle){const start=motionLayerStartFrame(bundle,id);if(start!==null)seek(start);else center.notify({key:'motion-layer-interval',level:'warning',message:'该图层不在所属编组的有效时间区间内。'})}
    return true;
  }
  function send(op:MotionOperation,captured=base){if(blocked||!bundle)return false;try{validateMotionOperation(captured?.bundle??bundle,op);pause();return editing.send(op,captured??undefined)}catch(e){center.notify({key:'motion-edit',level:'error',message:e instanceof Error?e.message:'编辑无效'});return false}}
  async function prepare(){if(gesture.current||seeking.current!==null||!commit())return false;pause();if(!await generation.prepare())return false;return await editing.publish()}
  const prepareRef=useRef(prepare);prepareRef.current=prepare;
  useImperativeHandle(ref,()=>({prepareClose:()=>prepareRef.current(),prepareAssistant:()=>prepareRef.current()}));
  useEffect(()=>controller.setEditorGuard('motion.edit',()=>prepareRef.current()),[controller]);
  async function close(){if(closing)return;setClosing(true);try{if(await prepare())onClose();else center.notify({key:'motion-exit',level:'warning',message:'编辑尚未保存为正式版本，请处理保存或核对提示后再退出。'})}catch(e){center.notify({key:'motion-exit',level:'error',message:e instanceof Error?e.message:'暂时无法保存编辑。'})}finally{setClosing(false)}}
  function clearGesture(){const g=gesture.current;cancelAnimationFrame(gestureFrame.current);gestureFrame.current=0;latestOperation.current=null;gesture.current=null;setOperation(null);if(g?.capture.hasPointerCapture(g.pointer))g.capture.releasePointerCapture(g.pointer)}
  function preview(op:MotionOperation|null){latestOperation.current=op;if(!gestureFrame.current)gestureFrame.current=requestAnimationFrame(()=>{gestureFrame.current=0;setOperation(latestOperation.current)})}
  function beginCanvas(e:PointerEvent<HTMLDivElement>){
    if(!program||!ready||e.button!==0||!commit())return;pause();
    const box=e.currentTarget.getBoundingClientRect(),x=(e.clientX-box.left)/box.width*program.scene.width,y=(e.clientY-box.top)/box.height*program.scene.height;
    const mode=(e.target as Element).closest('[data-transform]')?.getAttribute('data-transform') as 'scale'|'rotate'|null;
    const outline=(e.target as Element).closest('[data-selected-layer]')?.getAttribute('data-selected-layer');
    const id=mode?selected:outline??hitLayer(program,frame,x,y,previewFocus);if(!id){choose(null);return}setSelected(id);setDetails(true);setFocused(id);
    if(blocked)return;e.preventDefault();e.stopPropagation();e.currentTarget.setPointerCapture(e.pointerId);
    const item=evaluated.find(l=>l.layer.id===id)!;
    gesture.current={base:base!,capture:e.currentTarget,kind:'canvas',mode:mode??'move',id,pointer:e.pointerId,x:e.clientX,y:e.clientY,frame,program,operation:null,scaleX:program.scene.width/box.width,scaleY:program.scene.height/box.height,centre:transformPoint(item.matrix,item.layer.width/2,item.layer.height/2),zoom};
  }
  function beginTrack(e:PointerEvent<HTMLButtonElement>,id:string){
    if(e.button!==0||!commit()||!bundle||!base?.program)return;if(blocked){choose(id);return}pause();setSelected(id);setDetails(true);setFocused(id);
    const capture=e.currentTarget.closest<HTMLElement>('.motion-track-content');if(!capture)return;
    e.preventDefault();e.stopPropagation();capture.setPointerCapture(e.pointerId);
    const mode=(e.target as HTMLElement).dataset.edge==='left'?'left':(e.target as HTMLElement).dataset.edge==='right'?'right':'move';
    gesture.current={base:base!,capture,kind:'track',mode,id,pointer:e.pointerId,x:e.clientX,y:e.clientY,frame,program:base.program,operation:null,scaleX:1,scaleY:1,centre:[0,0],zoom};
  }
  function move(e:PointerEvent){
    const g=gesture.current;if(!g||g.pointer!==e.pointerId||!g.base.bundle)return;
    const original=g.base.bundle;
    const dx=e.clientX-g.x,dy=e.clientY-g.y;if(!g.operation&&Math.hypot(dx,dy)<3)return;
    let op:MotionOperation;
    if(g.kind==='track'){
      let delta=Math.round(dx/g.zoom*TICKS/FRAME)*FRAME;
      const row=motionRows(original).find(r=>r.layer.id===g.id)!;
      if(snap){const origin=g.mode==='right'?row.end:row.start,target=origin+delta;
        delta=snapTick(target,[0,position.current*FRAME,...motionRows(original).filter(r=>r.layer.id!==g.id).flatMap(r=>[r.start,r.end])],g.zoom,true)-origin;}
      op=timeOperation(original,g.id,g.mode as 'move'|'left'|'right',delta);
    }else if(g.mode==='move')op={key:'transform',layerId:g.id,pose:translatePose(g.program,g.frame,g.id,dx*g.scaleX,dy*g.scaleY)};
    else{
      const items=evaluateFrame(g.program,g.frame),item=items.find(i=>i.layer.id===g.id)!,parent=items.find(i=>i.layer.id===item.layer.parentId);
      const box=stage.current!.getBoundingClientRect(),a=[(g.x-box.left)*g.scaleX-g.centre[0],(g.y-box.top)*g.scaleY-g.centre[1]],b=[a[0]+dx*g.scaleX,a[1]+dy*g.scaleY];
      const pose={...item.layer.pose};
      if(g.mode==='rotate')pose.rotation+=Math.atan2(a[0]*b[1]-a[1]*b[0],a[0]*b[0]+a[1]*b[1])*180/Math.PI;
      else{const next=Math.max(.01,Math.min(100,pose.scale*Math.hypot(...b)/Math.max(.01,Math.hypot(...a)))),worldScale=Math.hypot(item.matrix[0],item.matrix[1]),parentScale=parent?Math.hypot(parent.matrix[0],parent.matrix[1]):1,animationZoom=worldScale/parentScale/pose.scale;
        pose.x+=item.layer.width*(pose.scale-next)*animationZoom/2;pose.y+=item.layer.height*(pose.scale-next)*animationZoom/2;pose.scale=next;}
      op={key:'transform',layerId:g.id,pose};
    }
    try{validateMotionOperation(original,op);g.operation=op;preview(op)}catch{/* Keep the last valid gesture projection. */}
  }
  function finish(e:PointerEvent,cancel=false){const g=gesture.current;if(!g||g.pointer!==e.pointerId)return;const op=g.operation;clearGesture();if(!cancel&&op)send(op,g.base);else if(!cancel&&g.kind==='track')choose(g.id)}
  useEffect(()=>{const key=(e:KeyboardEvent)=>{
    if(e.defaultPrevented||e.isComposing||document.fullscreenElement||(e.target as Element)?.closest('.assistant-panel,.notification-stack,.workspace-dialog'))return;
    if((e.target as Element)?.closest('input,textarea,select,[contenteditable=true]'))return;
    if(e.key==='Delete'||e.key==='Backspace'){e.preventDefault();e.stopPropagation();return}
    if(e.key==='Escape'){if(history)return;e.preventDefault();e.stopPropagation();if(gesture.current)clearGesture();else void close();return}
    if(e.code==='Space'){e.preventDefault();play()}
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'){e.preventDefault();if(commit()&&!blocked){const which=e.shiftKey?'redo':'undo';if(base?.working?.[which==='undo'?'undoCount':'redoCount'])send({key:which})}}
  };document.addEventListener('keydown',key);return()=>document.removeEventListener('keydown',key)});
  const duration=(bundle?.scene.duration??8*TICKS)/TICKS,width=Math.max(available,duration*zoom+48),ticksEvery=zoom<40?2:1;
  const controlsDisabled=!program||!ready||!!drawError||!!base?.diagnostic;
  function retrySurface(){setDrawError('');setReady(false);setRetry(n=>n+1);void editing.recover()}
  return <section ref={root} className="timeline-editor-shell motion-editor-shell" role="dialog" aria-label="动效编辑器" data-testid="motion-editor" tabIndex={-1} aria-busy={closing||preparingExit} inert={preparingExit}
    onKeyDownCapture={e=>{if(e.key==='Escape'&&!e.nativeEvent.isComposing&&gesture.current){e.preventDefault();e.stopPropagation();clearGesture()}}}>
    <header><strong>{node?.title??'动效'}</strong><div><small role="status">{editing.pending?'操作待核对':editing.busy?'正在保存':editing.error?'保存失败':!base?'正在读取':base.working?.dirty?'工作草稿已保存':!base.resultVersionId?'尚无分镜':'正式版本已保存'}</small>
      {versions.length>1&&<ToolButton buttonRef={historyButton} icon="history" label="动效历史" disabled={editing.busy||editing.pending} onClick={()=>void prepare().then(ok=>{if(ok)setHistory(v=>!v)})}/>}
      <ToolButton icon="frame" label="取帧" disabled={blocked||!outputTools.find(t=>t.key==='extractFrame')?.available} reason="取出指定帧并创建独立图片节点" onClick={()=>void outputs.open(nodeId,'image_node',frame)}/><ToolButton icon="video" label="导出视频" disabled={blocked||!outputTools.find(t=>t.key==='exportVideo')?.available} reason="创建独立视频节点" onClick={()=>void outputs.open(nodeId,'video_node')}/>
      {/* Keep blur from starting a save and disabling this action before its click. The dialog flushes the field before capture. */}
      <span onPointerDown={event=>{if(event.button===0)event.preventDefault()}}><ToolButton icon="motionLibrary" label="保存到动效库" disabled={blocked||!bundle} onClick={()=>library?.save(nodeId,prepare)}/></span><ToolButton icon="download" label="下载" disabled={blocked||!outputTools.find(t=>t.key==='download')?.available} reason="下载 MP4，不增加工程素材" onClick={()=>void outputs.open(nodeId,'download')}/>
      <ToolButton icon="close" label="关闭动效编辑器" disabled={closing} onClick={()=>void close()}/></div></header>
    {(editing.error||editing.conflict)&&<div className="timeline-save-error" role="alert">{editing.error||'正式分镜已变化，工作草稿已保留，请更新编辑依据。'}<button disabled={editing.busy} onClick={()=>void editing.recover()}>核对原操作</button><button disabled={editing.busy||editing.conflict} onClick={()=>void editing.recover(true)}>按原请求重试</button>
      {editing.conflict&&<><button onClick={()=>void editing.resolve()}>保留调整并更新基线</button><button onClick={()=>center.notify({key:'motion-discard',message:'将放弃当前工作草稿及尚未提交的调整，正式历史保留。',confirmation:{id:'motion-discard',title:'使用正式版本',onCancel:()=>center.dismissKey('motion-discard')},actions:[{label:'取消',run:()=>center.dismissKey('motion-discard')},{label:'确认放弃',run:()=>{void editing.resolve(true);center.dismissKey('motion-discard')}}]})}>使用正式版本</button></>}
    </div>}
    <div className="timeline-editor-top"><aside className="timeline-source-panel motion-config-panel" aria-label="动效生成与图层详情">
      {details&&chosen&&bundle?<><header className="timeline-detail-heading"><button className="timeline-detail-back" onPointerDown={e=>e.preventDefault()} onClick={()=>{if(commit()){setDetails(false);setFocused(null)}}}><Icon name="chevronRight"/>返回生成面板</button><strong>{chosen.label}</strong></header>
        <MotionLayerInspector key={chosen.id} ref={inspector} base={base!} bundle={bundle} layerId={chosen.id} disabled={blocked} send={send}/></>:<MotionGenerationPanel view={view} nodeId={nodeId} disabled={!!node?.locked||preparingExit}/>}
    </aside><div className="timeline-editor-preview motion-editor-preview" aria-label="动效预览"><div ref={screen} className="motion-editor-viewport">
      {program&&!drawError?<div ref={stage} className="motion-editor-stage" style={{width:fit.width,height:fit.height}} onPointerDown={beginCanvas} onPointerMove={move} onPointerUp={e=>finish(e)} onPointerCancel={e=>finish(e,true)}>
        <MotionSurface key={retry} projectId={view.snapshot!.project.id} program={program} frame={Math.min(frame,last)} focusLayerId={previewFocus} maxDimension={1920} onReady={()=>setReady(true)} onFailure={e=>{pause();setDrawError(e instanceof Error?e.message:'动效绘制失败。')}}/>
        <svg className="motion-selection-overlay" viewBox={`0 0 ${program.scene.width} ${program.scene.height}`} aria-label="图层选择与变换">
          {corners.length===4&&<g><polygon data-selected-layer={previewFocus===selected?selected:undefined} points={corners.map(p=>p.join(',')).join(' ')} fill="transparent" vectorEffect="non-scaling-stroke"/>
            {!blocked&&<>{corners.map(([x,y],i)=><circle key={i} data-transform="scale" aria-label="等比缩放图层" cx={x} cy={y} r={6*program.scene.width/fit.width}/>)}
              <circle data-transform="rotate" aria-label="旋转图层" cx={(corners[0][0]+corners[1][0])/2} cy={(corners[0][1]+corners[1][1])/2-25*program.scene.height/fit.height} r={6*program.scene.width/fit.width}/></>}
          </g>}
        </svg>
      </div>:<div className="motion-editor-empty" role="status">{drawError||base?.diagnostic?.message||(!base?'正在读取动效…':'尚无正式分镜，可在左侧配置生成。')}{(drawError||base?.diagnostic)&&<button onClick={retrySurface}>重试预览</button>}</div>}
      </div><div className="timeline-player-controls motion-player-controls"><ToolButton icon={playing?'pause':'play'} label={playing?'暂停动效':'播放动效'} disabled={controlsDisabled} onClick={play}/><ToolButton icon="chevronRight" label="上一帧" disabled={controlsDisabled||frame<=0} onClick={()=>seek(frame-1)}/>
        <span className="motion-player-time"><span className="timeline-current-time">{(frame/30).toFixed(2)}</span><span className="timeline-total-time"> / {duration.toFixed(2)} 秒</span></span><ToolButton icon="chevronRight" label="下一帧" disabled={controlsDisabled||frame>=last} onClick={()=>seek(frame+1)}/><input className="timeline-white-range" aria-label="动效播放进度" type="range" min={0} max={Math.max(0,last)} step={1} value={frame} style={{'--range-progress':`${last>0?frame/last*100:0}%`} as CSSProperties} disabled={controlsDisabled} onChange={e=>seek(Number(e.target.value))}/></div>
    </div></div>
    <section className="timeline-track-panel motion-track-panel" aria-label="动效图层轨道"><div className="timeline-edit-tools"><div><ToolButton icon="undo" label="撤销动效编辑" disabled={blocked||!base?.working?.undoCount} onClick={()=>{if(commit())send({key:'undo'})}}/><ToolButton icon="redo" label="重做动效编辑" disabled={blocked||!base?.working?.redoCount} onClick={()=>{if(commit())send({key:'redo'})}}/></div>
      <div><ToolButton icon="magnet" label="自动吸附" reason={snap?'关闭自动吸附':'开启自动吸附'} active={snap} pressed={snap} side="top" onClick={()=>setSnap(v=>!v)}/><ToolButton icon="fit" label="适配全部" side="top" onClick={()=>setZoom(Math.max(10,Math.min(180,(available-48)/duration)))}/><input className="timeline-white-range" aria-label="动效时间轴缩放" type="range" min={10} max={180} value={zoom} style={{'--range-progress':`${(zoom-10)/170*100}%`} as CSSProperties} onChange={e=>setZoom(Number(e.target.value))}/></div></div>
      <div ref={scroll} className="timeline-track-scroll"><div className="motion-track-content" style={{width:width+TRACK_CONTROLS_WIDTH}}
        onPointerMove={move} onPointerUp={e=>finish(e)} onPointerCancel={e=>finish(e,true)} onLostPointerCapture={e=>{if(gesture.current?.kind==='track'&&gesture.current.pointer===e.pointerId)clearGesture()}}>
        <div className="motion-track-header"><span className="motion-track-heading" aria-hidden="true"/><div className="timeline-time-ruler motion-track-ruler" style={{width}} onPointerDown={e=>trackSeek(e,true)} onPointerMove={e=>trackSeek(e)} onPointerUp={endSeek} onPointerCancel={endSeek}>{Array.from({length:Math.floor(width/zoom/ticksEvery)+1},(_,i)=><span key={i} style={{left:i*ticksEvery*zoom}}>{String(Math.floor(i*ticksEvery/60)).padStart(2,'0')}:{String(i*ticksEvery%60).padStart(2,'0')}</span>)}<i className="motion-ruler-playhead" aria-hidden="true" style={{left:frame/30*zoom-4}}/></div></div>
        {rows.map(row=><div key={row.layer.id} className={`motion-track-row${selected===row.layer.id?' is-selected':''}`} data-layer-id={row.layer.id}><div className="motion-track-label" onClick={e=>{if(!(e.target as Element).closest('button'))choose(row.layer.id)}}>
          <span className="motion-track-toggle-slot" style={{marginLeft:row.depth*14}}>{row.group&&<button className="motion-track-toggle" aria-expanded={!collapsed.has(row.layer.id)} aria-label={`${collapsed.has(row.layer.id)?'展开':'收起'}编组 ${row.layer.label}`} onClick={()=>setCollapsed(s=>{const next=new Set(s);if(next.has(row.layer.id))next.delete(row.layer.id);else next.add(row.layer.id);return next})}><Icon name="chevronRight"/></button>}</span>
          <button className="motion-track-select" title={row.layer.label} aria-label={`选择图层 ${row.layer.label}`} aria-pressed={selected===row.layer.id} onPointerDown={e=>e.preventDefault()} onKeyDown={e=>{if(e.code==='Space')e.stopPropagation()}} onClick={()=>choose(row.layer.id)}><Icon name={row.group?'group':'motion'}/><span className="motion-track-name">{row.layer.label}</span></button></div>
          <div className="motion-track-lane" style={{width}} onPointerDown={e=>{if(e.target===e.currentTarget&&choose(null))seek((e.clientX-e.currentTarget.getBoundingClientRect().left)/zoom*30)}}>
            {row.end>row.start&&<button className="motion-layer-clip" title={`${row.layer.label}\n${(row.start/TICKS).toFixed(2)}–${(row.end/TICKS).toFixed(2)} 秒`} aria-label={`${row.layer.label} · 图层时间条`} aria-pressed={selected===row.layer.id} style={{left:row.start/TICKS*zoom,width:Math.max(2,(row.end-row.start)/TICKS*zoom)}}
              onPointerDown={e=>beginTrack(e,row.layer.id)} onKeyDown={e=>{if(e.code==='Space')e.stopPropagation()}} onClick={e=>{if(e.detail===0)choose(row.layer.id)}}>
              <i data-edge="left" className="timeline-clip-edge is-left"/><span>{row.layer.label}</span><small>{((row.layer.sourceOut-row.layer.sourceIn)/TICKS).toFixed(2)}s</small><i data-edge="right" className="timeline-clip-edge is-right"/></button>}
          </div></div>)}
        {!rows.length&&<p className="motion-empty-tracks">暂无图层</p>}<div className="motion-track-playhead" style={{left:TRACK_CONTROLS_WIDTH+frame/30*zoom}} role="slider" aria-label="动效播放头" aria-valuemin={0} aria-valuemax={last} aria-valuenow={frame} tabIndex={0} onPointerDown={e=>trackSeek(e,true)} onPointerMove={e=>trackSeek(e)} onPointerUp={endSeek} onPointerCancel={endSeek} onKeyDown={e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();e.stopPropagation();if(commit())seek(e.key==='Home'?0:e.key==='End'?last:frame+(e.key==='ArrowLeft'?-1:1))}}}/>
      </div></div>
    </section>
    {history&&<NodeHistory anchor={historyButton} downloads position={{nodeId,x:0,y:0}} canvas={{viewport:{x:0,y:0,zoom:1},element:root}} view={view} controller={controller} onClose={focus=>{setHistory(false);if(focus)historyButton.current?.focus()}}/>}
  </section>;
}
