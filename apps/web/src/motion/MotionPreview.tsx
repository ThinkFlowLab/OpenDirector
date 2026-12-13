import {useContext,useEffect,useMemo,useRef,useState,type CSSProperties} from 'react';
import type {MotionCompiledProgram} from '@opendirector/contracts';
import type {PreviewProps} from '../workbench/PreviewMedia';
import {PlaybackContext} from '../workbench/previewPlayback';
import {Icon} from '../ui/Icon';
import {useDeletedAssets} from '../workbench/AssetAvailability';
import {projectMotionSource,type MotionPreviewSource} from './previewSource';
import {MotionSurface} from './MotionSurface';
import {useMotionSourcePoster} from './useMotionPoster';
import {MotionPreviewPlayback} from './previewPlayback';
import './preview.css';

const time=(seconds:number)=>`${Math.floor(seconds/60)}:${String(Math.floor(seconds%60)).padStart(2,'0')}`;
export function MotionPreview({asset,...options}:PreviewProps){
  const deleted=useDeletedAssets(),source=useMemo(()=>projectMotionSource(asset),[asset.projectId,asset.id,asset.fingerprint]);
  const dependencies=[...deleted].filter(key=>key.startsWith(asset.projectId+':')).sort().join(',');
  return <MotionSourcePreview key={source.key} source={source} dependencies={dependencies} {...options}/>;
}
export function MotionSourcePreview({source,dependencies='',id,onFailure,onReady,compact=false,hoverActive=false,autoplayOnHover=true}:{source:MotionPreviewSource;dependencies?:string}&Omit<PreviewProps,'asset'|'nodeId'>){
  const coordinator=useContext(PlaybackContext),latest=useRef({onFailure});latest.current={onFailure};
  const {root,poster,error:posterError,visible,retry:retryPoster}=useMotionSourcePoster(source,dependencies,onReady,onFailure);
  const [hover,setHover]=useState(false),[focused,setFocused]=useState(false),[playing,setPlaying]=useState(false);
  const [frame,setFrame]=useState(0),[execution,setExecution]=useState<{program:MotionCompiledProgram;token:number}|null>(null);
  const [ready,setReady]=useState(false),[loading,setLoading]=useState(false),[error,setError]=useState('');
  const alive=useRef(true),stop=useRef(()=>{}),attempt=useRef(0),request=useRef<AbortController|null>(null);
  const manualPause=useRef(false),holding=useRef(false),position=useRef(0),wantPlay=useRef(false);
  const [clock]=useState(()=>new MotionPreviewPlayback(()=>stop.current()));
  const program=execution?.program??poster?.program;
  const fps=program?program.scene.frameRate.numerator/program.scene.frameRate.denominator:30;
  const duration=program?program.scene.duration/program.scene.ticksPerSecond:0,last=Math.max(0,Math.round(duration*fps)-1);
  stop.current=()=>{
    manualPause.current=manualPause.current||wantPlay.current||!!execution||playing||loading;
    ++attempt.current;request.current?.abort();request.current=null;wantPlay.current=false;
    clock.halt();clock.seek(0);position.current=0;
    if(alive.current){setPlaying(false);setFrame(0);setReady(false);setLoading(false);setExecution(null)}
  };
  useEffect(()=>{
    alive.current=true;const unregister=root.current?coordinator?.register(id,{media:clock,root:root.current}):undefined;
    const hidden=()=>clock.pause();window.addEventListener('pagehide',hidden);
    return()=>{alive.current=false;request.current?.abort();++attempt.current;unregister?.();clock.halt();window.removeEventListener('pagehide',hidden)};
  },[id,source.key,coordinator]);
  useEffect(()=>{if(!visible)clock.pause()},[visible]);
  useEffect(()=>{if(!poster)clock.pause()},[poster]);
  useEffect(()=>{if(hoverActive)return()=>clock.pause()},[hoverActive]);
  function fail(value:unknown){
    clock.pause();if(!alive.current)return;
    setError(value instanceof Error?value.message:'动效暂时无法预览。');latest.current.onFailure?.(true);
  }
  async function play(){
    if(!poster||!visible||coordinator&&!coordinator.activate(id))return;
    manualPause.current=false;setError('');wantPlay.current=true;
    if(execution&&ready){clock.play();setPlaying(true);return}
    const token=++attempt.current;request.current?.abort();const abort=new AbortController();request.current=abort;setLoading(true);
    try{
      // Revalidate the actual immutable asset and its dependencies on every activation.
      const program=await source.readProgram(abort.signal);
      if(!alive.current||abort.signal.aborted||attempt.current!==token)return;
      position.current=0;setFrame(0);clock.seek(0);setReady(false);setExecution({program,token});
    }catch(error){if(!abort.signal.aborted&&attempt.current===token)fail(error)}
  }
  useEffect(()=>{
    if((hover||hoverActive)&&poster&&visible&&autoplayOnHover&&!manualPause.current&&!coordinator?.dragging)void play();
  },[hover,hoverActive,poster,visible,autoplayOnHover]);
  useEffect(()=>{
    if(!playing||!execution)return;
    const start=performance.now(),from=position.current;let animation=0;
    const tick=(now:number)=>{
      if(document.hidden){clock.pause();return}
      // A callback's frame-start timestamp can precede this effect's performance.now().
      const next=from+Math.floor(Math.max(0,now-start)*fps/1000);
      if(next>last){clock.ended();stop.current();return}
      if(next!==position.current){position.current=next;clock.currentTime=next/fps;setFrame(next)}
      animation=requestAnimationFrame(tick);
    };
    animation=requestAnimationFrame(tick);return()=>cancelAnimationFrame(animation);
  },[playing,execution,fps,last]);
  useEffect(()=>{
    const release=()=>{if(holding.current){holding.current=false;if(!root.current?.matches(':hover')&&!hoverActive&&!coordinator?.dragging)clock.pause()}};
    window.addEventListener('pointerup',release);window.addEventListener('pointercancel',release);
    return()=>{window.removeEventListener('pointerup',release);window.removeEventListener('pointercancel',release)};
  },[hoverActive,coordinator]);
  const problem=posterError||error;
  return <div ref={root} className={`preview-media motion-preview${compact?' is-compact':''}${hover||hoverActive||focused?' is-hovered':''}`}
    data-preview-id={id} data-motion-asset={source.identity} data-motion-state={problem?'failed':loading?'loading':playing?'playing':execution?'paused':'poster'}
    data-motion-cover-frame={poster?.frame} onPointerEnter={()=>{manualPause.current=false;setHover(true)}}
    onPointerLeave={()=>{setHover(false);if(!hoverActive&&!holding.current&&!coordinator?.dragging)clock.pause()}}
    onFocus={()=>setFocused(true)} onBlur={event=>{if(!event.currentTarget.contains(event.relatedTarget)){setFocused(false);if(!hover&&!hoverActive)clock.pause()}}}
    onClick={event=>{if(compact)event.stopPropagation()}}>
    {problem?<div className="motion-preview-error" role="status"><span>{problem}</span><button type="button" onClick={event=>{
      event.stopPropagation();setError('');manualPause.current=false;retryPoster();
    }}>重试预览</button></div>:<>
      {poster?<img className="node-media" src={poster.url} alt="" draggable={false}/>:<span className="preview-unavailable">{visible?'正在准备动效预览…':'动效'}</span>}
      {execution&&<div className="motion-picture" style={{opacity:ready?1:0}}><MotionSurface key={execution.token} projectId={source.projectId} source={source}
        program={execution.program} frame={frame} maxDimension={960} onFailure={fail} onReady={()=>{
          if(attempt.current!==execution.token||!alive.current)return;
          setReady(true);setLoading(false);if(wantPlay.current){clock.play();setPlaying(true)}
        }}/></div>}
      {poster&&<div className="node-playback nodrag nopan nowheel" aria-label="播放控制" onPointerDown={event=>{holding.current=true;event.stopPropagation()}}
        onClick={event=>event.stopPropagation()} onDoubleClick={event=>event.stopPropagation()} onKeyDown={event=>event.stopPropagation()}>
        <div className="playback-progress"><input type="range" aria-label="播放进度" min={0} max={last} step={1} value={frame}
          disabled={!execution||!ready} aria-valuetext={`${time(frame/fps)} / ${time(duration)}`}
          style={{'--range-progress':`${last?frame/last*100:0}%`} as CSSProperties} onChange={event=>{
            const next=Number(event.target.value);wantPlay.current=false;clock.halt();setPlaying(false);manualPause.current=true;position.current=next;clock.seek(next/fps);setFrame(next);
          }}/></div>
        <div className="playback-buttons"><button type="button" aria-label={playing?'暂停':'播放'} disabled={loading} onClick={()=>{
          if(playing){manualPause.current=true;wantPlay.current=false;clock.halt();setPlaying(false)}else void play();
        }}><Icon name={playing?'pause':'play'}/></button><span className="playback-time">{time(frame/fps)} / {time(duration)}</span></div>
      </div>}
    </>}
  </div>;
}
