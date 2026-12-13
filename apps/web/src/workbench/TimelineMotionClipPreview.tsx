import {useContext,useEffect,useRef,useState,type CSSProperties} from 'react';
import type {MotionCompiledProgram,ProjectAsset} from '@opendirector/contracts';
import {readMotionAsset} from '../client/motion';
import {MotionSurface} from '../motion/MotionSurface';
import {MotionPreviewPlayback} from '../motion/previewPlayback';
import {PlaybackContext} from './PreviewMedia';
import {Icon} from '../ui/Icon';
import {FRAME,TICKS} from './timelineEditorModel';
import {useNotifications} from '../notifications/Notifications';

/** A selected source interval with its own coordinator entry, never the main clock. */
export function TimelineMotionClipPreview({asset,nodeId,clipId,sourceIn,sourceOut}:{asset:ProjectAsset;nodeId:string;clipId:string;sourceIn:number;sourceOut:number}){
  const root=useRef<HTMLDivElement>(null),coordinator=useContext(PlaybackContext),notices=useNotifications();
  const [program,setProgram]=useState<MotionCompiledProgram|null>(null),[ready,setReady]=useState(false),[error,setError]=useState('');
  const [playing,setPlaying]=useState(false),[frame,setFrame]=useState(0),position=useRef(0),stop=useRef(()=>{});
  const [clock]=useState(()=>new MotionPreviewPlayback(()=>stop.current()));
  const count=(sourceOut-sourceIn)/FRAME,id=`timeline-motion-clip:${asset.projectId}:${nodeId}:${clipId}`;
  function pause(){clock.halt();setPlaying(false)}stop.current=pause;
  function seek(value:number){pause();position.current=Math.max(0,Math.min(count-1,value));setFrame(position.current);clock.seek(position.current/30)}
  useEffect(()=>{const abort=new AbortController();setReady(false);setProgram(null);setError('');seek(0);
    void readMotionAsset(asset,abort.signal).then(value=>{if(!abort.signal.aborted)setProgram(value)}).catch(e=>{if(!abort.signal.aborted)fail(e)});
    return()=>{abort.abort();clock.halt()};
  },[asset.id,asset.fingerprint,sourceIn,sourceOut]);
  useEffect(()=>root.current?coordinator?.register(id,{media:clock,root:root.current}):undefined,[id,coordinator]);
  useEffect(()=>{const hidden=()=>{if(document.hidden)clock.pause()};document.addEventListener('visibilitychange',hidden);return()=>document.removeEventListener('visibilitychange',hidden)},[clock]);
  useEffect(()=>{if(!playing)return;let animation=0;const start=performance.now(),from=position.current;
    const tick=(now:number)=>{const next=from+Math.floor(Math.max(0,now-start)*30/1000);if(next>=count){seek(count-1);return}position.current=next;clock.currentTime=next/30;setFrame(next);animation=requestAnimationFrame(tick)};
    animation=requestAnimationFrame(tick);return()=>cancelAnimationFrame(animation);
  },[playing,count,clock]);
  function fail(e:unknown){pause();setReady(false);const message=e instanceof Error?e.message:'动效片段无法预览。';setError(message);notices.notify({key:id,level:'error',message})}
  const time=(f:number)=>(f/30).toFixed(2),duration=(sourceOut-sourceIn)/TICKS;
  return <div ref={root} className="timeline-clip-preview" aria-label="片段预览" data-ready={ready} data-playing={playing}>
    <div className="timeline-clip-preview-picture is-motion">{program&&<MotionSurface projectId={asset.projectId} program={program} frame={sourceIn/FRAME+frame} maxDimension={640} onReady={()=>setReady(true)} onFailure={fail}/>} {error&&<span role="status">{error}</span>}</div>
    <div className="timeline-clip-preview-controls"><button aria-label={playing?'暂停片段':'播放片段'} disabled={!ready||!!error} onClick={()=>{if(playing)pause();else if(!coordinator||coordinator.activate(id)){if(position.current>=count-1)seek(0);clock.play();setPlaying(true)}}}><Icon name={playing?'pause':'play'}/></button>
      <span>{time(frame)} / {duration.toFixed(2)} 秒</span><input className="timeline-white-range" aria-label="片段播放进度" type="range" min={0} max={Math.max(0,count-1)} step={1} value={frame} disabled={!ready||!!error} style={{'--range-progress':`${frame/Math.max(1,count-1)*100}%`} as CSSProperties} onChange={e=>seek(Number(e.target.value))}/>
    </div>
  </div>;
}
