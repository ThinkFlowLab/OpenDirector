import {useContext,useEffect,useRef,useState,type CSSProperties} from 'react';
import type {ProjectAsset} from '@opendirector/contracts';
import {assetContentUrl} from '../client/local';
import {Icon} from '../ui/Icon';
import {PlaybackContext} from './PreviewMedia';
import {AudioWaveform} from './AudioWaveform';
import {previewSession} from './previewSession';
import {timelineMediaOrigin} from './timelineMediaOrigin';
import {TICKS} from './timelineEditorModel';
import {useNotifications} from '../notifications/Notifications';
import {TimelineMotionClipPreview} from './TimelineMotionClipPreview';

const rangeStyle=(fraction:number)=>({'--range-progress':`${fraction*100}%`} as CSSProperties);
function clipTime(seconds:number){const value=Math.max(0,Math.floor(seconds*100));return `${Math.floor(value/6000)}:${String(Math.floor(value/100)%60).padStart(2,'0')}.${String(value%100).padStart(2,'0')}`}
export function TimelineClipPreview({asset,unavailable,nodeId,clipId,sourceIn=0,sourceOut=0,volume=1,muted=false}:{asset?:ProjectAsset;unavailable:boolean;nodeId:string;clipId:string;sourceIn?:number;sourceOut?:number;volume?:number;muted?:boolean}){
  const [failed,setFailed]=useState(false);
  if(unavailable)return <div className="timeline-clip-preview-unavailable">素材已删除</div>;
  if(!asset)return <div className="timeline-clip-preview-unavailable">内容尚未就绪</div>;
  if(asset.kind==='motion')return <TimelineMotionClipPreview key={`${asset.id}:${sourceIn}:${sourceOut}`} asset={asset} nodeId={nodeId} clipId={clipId} sourceIn={sourceIn} sourceOut={sourceOut}/>;
  if(asset.kind==='image')return <div className="timeline-clip-preview" aria-label="片段预览">{failed?<span>图片无法读取</span>:<img src={assetContentUrl(asset.projectId,asset.id)} alt="片段图片预览" draggable={false} onError={()=>setFailed(true)}/>}</div>;
  if(asset.kind!=='audio'&&asset.kind!=='video')return null;
  return <ClipMedia key={`${asset.id}:${sourceIn}:${sourceOut}`} asset={asset} nodeId={nodeId} clipId={clipId} sourceIn={sourceIn/TICKS} sourceOut={sourceOut/TICKS} volume={volume} muted={muted}/>;
}

/** A single selected source interval; paused previews use events, never a polling loop. */
function ClipMedia({asset,nodeId,clipId,sourceIn,sourceOut,volume,muted}:{asset:ProjectAsset;nodeId:string;clipId:string;sourceIn:number;sourceOut:number;volume:number;muted:boolean}){
  const root=useRef<HTMLDivElement>(null),media=useRef<HTMLMediaElement|null>(null),coordinator=useContext(PlaybackContext),notifications=useNotifications();
  const soundKey=`${asset.projectId}:${nodeId}:clip-monitor`,id=`timeline-clip:${asset.projectId}:${nodeId}:${clipId}`;
  const [sound,setSound]=useState(()=>previewSession.sound(soundKey,false)),[ready,setReady]=useState(false),[playing,setPlaying]=useState(false),[position,setPosition]=useState(0),[failure,setFailure]=useState('');
  const [adjustingSound,setAdjustingSound]=useState(false);
  const offset=useRef<number|null>(asset.kind==='audio'?0:null),intent=useRef(false),attempt=useRef(0),frame=useRef(0),at=useRef(0),initialized=useRef(false),alive=useRef(true);
  const graph=useRef<{context:AudioContext;source:MediaElementAudioSourceNode;gain:GainNode}|null>(null);
  const latest=useRef({volume,muted,sound});latest.current={volume,muted,sound};
  const duration=Math.max(0,sourceOut-sourceIn),hasAudio=asset.kind==='audio'||asset.kind==='video'&&asset.metadata.hasAudio;
  const pauseAction=useRef(()=>{});
  const bridge=useRef(new class extends EventTarget {get paused(){return !intent.current}get currentTime(){return at.current}pause(){pauseAction.current()}}());
  function publish(value:number){at.current=Math.max(0,Math.min(duration,value));setPosition(at.current)}
  function pause(){intent.current=false;attempt.current++;cancelAnimationFrame(frame.current);frame.current=0;media.current?.pause();setPlaying(false);bridge.current.dispatchEvent(new Event('pause'))}
  pauseAction.current=pause;
  function applySound(){const el=media.current;if(!el)return;const value=latest.current;
    const silent=value.muted||value.sound.muted||!hasAudio,gain=value.volume*value.sound.volume;
    el.muted=silent;el.volume=graph.current?1:Math.min(1,gain);
    if(graph.current)graph.current.gain.gain.value=silent?0:gain;
  }
  useEffect(applySound,[volume,muted,sound]);
  useEffect(()=>{if(root.current)return coordinator?.register(id,{media:bridge.current,root:root.current})},[coordinator,id]);
  useEffect(()=>{
    const el=media.current;if(!el)return;alive.current=true;initialized.current=false;
    if(!el.getAttribute('src'))el.src=assetContentUrl(asset.projectId,asset.id);
    function fail(message:string){if(!alive.current)return;pause();setReady(false);setFailure(message);notifications.notify({key:id,level:'error',message:`片段预览失败：${message}`})}
    function prepare(){
      if(!el||offset.current===null||!el.readyState)return;
      if(!initialized.current){initialized.current=true;el.currentTime=sourceIn+offset.current;publish(0)}
      setReady(el.readyState>=2&&!el.seeking);
    }
    function sync(){
      if(!el||offset.current===null)return;
      const value=el.currentTime-offset.current-sourceIn;
      if(value>=duration-.008||el.ended){
        // Only completed audio playback rewinds; paused seeks retain their position.
        const rewind=asset.kind==='audio'&&(el.ended||intent.current&&!el.seeking);
        pause();
        if(rewind){el.currentTime=sourceIn+offset.current;publish(0)}else publish(duration);
        return;
      }
      publish(value);
    }
    function tick(){frame.current=0;sync();if(intent.current)frame.current=requestAnimationFrame(tick)}
    function onPlay(){
      if(!intent.current){el?.pause();return}setPlaying(true);bridge.current.dispatchEvent(new Event('play'));
      if(!frame.current)frame.current=requestAnimationFrame(tick);
    }
    function onPause(){if(!alive.current)return;intent.current=false;attempt.current++;cancelAnimationFrame(frame.current);frame.current=0;setPlaying(false);bridge.current.dispatchEvent(new Event('pause'))}
    const error=()=>fail(el.error?.message||'素材无法解码，请检查素材文件。');
    const seeked=()=>{prepare();sync();bridge.current.dispatchEvent(new Event('seeked'))};
    const events:{[key:string]:()=>void}={loadedmetadata:prepare,loadeddata:prepare,canplay:prepare,seeked,timeupdate:sync,ended:sync,play:onPlay,pause:onPause,error};
    for(const [name,fn] of Object.entries(events))el.addEventListener(name,fn);
    applySound();prepare();
    if(asset.kind==='video')void timelineMediaOrigin(asset.projectId,asset.id).then(value=>{if(alive.current){offset.current=value;prepare()}}).catch(e=>fail(e instanceof Error?e.message:'视频时钟读取失败。'));
    const timer=setTimeout(()=>{if(alive.current&&(!initialized.current||el.readyState<2))fail('素材加载超时，请重试。')},30000);
    return()=>{alive.current=false;intent.current=false;attempt.current++;cancelAnimationFrame(frame.current);clearTimeout(timer);for(const [name,fn] of Object.entries(events))el.removeEventListener(name,fn);el.pause();el.removeAttribute('src');el.load();graph.current?.source.disconnect();graph.current?.gain.disconnect();void graph.current?.context.close();graph.current=null};
  },[asset.id,sourceIn,sourceOut]);
  async function toggle(){
    const el=media.current;if(!el||!ready)return;
    if(intent.current){pause();return}
    if(coordinator&&!coordinator.activate(id))return;
    const current=++attempt.current;intent.current=true;
    try{
      if(hasAudio&&!graph.current){const context=new AudioContext(),source=context.createMediaElementSource(el),gain=context.createGain();source.connect(gain);gain.connect(context.destination);graph.current={context,source,gain}}
      if(graph.current)await graph.current.context.resume();
      if(!alive.current||attempt.current!==current)return;
      applySound();if(at.current>=duration){el.currentTime=sourceIn+(offset.current??0);publish(0)}
      await el.play();if(!alive.current||attempt.current!==current)el.pause();
    }catch(e){if(alive.current&&attempt.current===current){pause();notifications.notify({key:id,level:'error',message:`片段预览失败：${e instanceof Error?e.message:'无法播放素材。'}`})}}
  }
  function seek(value:number){const el=media.current;if(!el||offset.current===null)return;pause();publish(value);el.currentTime=sourceIn+offset.current+Math.min(value,Math.max(0,duration-.001))}
  function monitor(next:typeof sound){setSound(next);previewSession.rememberSound(soundKey,next)}
  const metadataDuration='duration' in asset.metadata?asset.metadata.duration.ticks/asset.metadata.duration.ticksPerSecond:duration;
  return <div ref={root} className="timeline-clip-preview" aria-label="片段预览" data-ready={ready} data-playing={playing} data-gain={volume} data-muted={muted}>
    <div className={`timeline-clip-preview-picture is-${asset.kind}`}>
      {asset.kind==='video'?<video ref={el=>{media.current=el}} src={assetContentUrl(asset.projectId,asset.id)} preload="auto" playsInline/>:<><audio ref={el=>{media.current=el}} src={assetContentUrl(asset.projectId,asset.id)} preload="auto"/><AudioWaveform asset={asset} progress={duration?position/duration:0} range={{start:sourceIn/metadataDuration,end:sourceOut/metadataDuration}}/></>}
      {failure&&<span className="timeline-clip-preview-unavailable">{failure}</span>}
    </div>
    <div className="timeline-clip-preview-controls">
      <button type="button" aria-label={playing?'暂停片段':'播放片段'} disabled={!ready||!!failure} onClick={()=>void toggle()}><Icon name={playing?'pause':'play'}/></button>
      <span>{clipTime(position)} / {clipTime(duration)}</span>
      <input className="timeline-white-range" aria-label="片段播放进度" type="range" min={0} max={duration} step="any" value={position} disabled={!ready||!!failure} style={rangeStyle(duration?position/duration:0)} onChange={e=>seek(Number(e.target.value))}/>
      {hasAudio&&<div className="timeline-clip-sound" data-adjusting={adjustingSound}>
        <button type="button" aria-label={sound.muted?'取消片段试听静音':'片段试听静音'} aria-pressed={sound.muted} onClick={()=>monitor({...sound,muted:!sound.muted})}><Icon name={sound.muted?'muted':'volume'}/></button>
        <div className="timeline-clip-monitor">
          <input className="timeline-white-range" aria-label="片段试听音量" aria-orientation="vertical" type="range" min={0} max={1} step={.01} value={sound.muted?0:sound.volume} style={rangeStyle(sound.muted?0:sound.volume)}
            onPointerDown={e=>{e.currentTarget.setPointerCapture(e.pointerId);setAdjustingSound(true)}} onPointerUp={()=>setAdjustingSound(false)} onPointerCancel={()=>setAdjustingSound(false)} onLostPointerCapture={()=>setAdjustingSound(false)}
            onChange={e=>monitor({volume:Number(e.target.value),muted:false})}/>
        </div>
      </div>}
    </div>
  </div>;
}
