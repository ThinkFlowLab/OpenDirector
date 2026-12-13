import {useContext,useEffect,useRef,useState,type CSSProperties} from 'react';
import type {ProjectAsset} from '@opendirector/contracts';
import {assetContentUrl,sessionFetch} from '../client/local';
import {Icon} from '../ui/Icon';
import {AudioWaveform} from './AudioWaveform';
import {useNotifications} from '../notifications/Notifications';
import {previewSession} from './previewSession';
import {useAssetDeleted} from './AssetAvailability';
import {MotionPreview} from '../motion/MotionPreview';

export {PlaybackContext,PreviewCoordinator} from './previewPlayback';
import {PlaybackContext} from './previewPlayback';
export const formatMediaTime=(value:number)=>Number.isFinite(value)?`${Math.floor(value/60)}:${String(Math.floor(value%60)).padStart(2,'0')}`:'0:00';

export type PreviewProps={asset:ProjectAsset;id:string;nodeId:string;onFailure?:(failed:boolean)=>void;onReady?:()=>void;compact?:boolean;hoverActive?:boolean;autoplayOnHover?:boolean};
export function PreviewMedia(props:PreviewProps){
  const deleted=useAssetDeleted(props.asset);
  useEffect(()=>{if(deleted)props.onReady?.()},[deleted,props.asset.id]);
  return deleted?<span className="preview-unavailable asset-deleted">素材已删除</span>:props.asset.kind==='motion'?<MotionPreview key={`${props.asset.projectId}:${props.asset.id}:${props.asset.fingerprint}`} {...props}/>:<AvailablePreviewMedia {...props}/>;
}
function AvailablePreviewMedia({asset,id,nodeId,onFailure,onReady,compact=false,hoverActive=false,autoplayOnHover=true}:PreviewProps){
  const coordinator=useContext(PlaybackContext),notifications=useNotifications();
  const soundKey=`${asset.projectId}:${nodeId}`,noticeKey=`autoplay:${soundKey}`;
  const initialSound=previewSession.sound(soundKey,asset.kind==='video');
  const root=useRef<HTMLDivElement>(null),media=useRef<HTMLMediaElement|null>(null);
  const manualPause=useRef(false),holding=useRef(false),hovering=useRef(false),attempt=useRef(0);
  const [hover,setHover]=useState(false),[focused,setFocused]=useState(false),[playing,setPlaying]=useState(false);
  const [position,setPosition]=useState(0),[duration,setDuration]=useState(0),[volume,setVolume]=useState(initialSound.volume),[muted,setMuted]=useState(initialSound.muted);
  const [text,setText]=useState<string|null>(null),[failed,setFailed]=useState(false);
  const src=assetContentUrl(asset.projectId,asset.id),playable=asset.kind==='video'||asset.kind==='audio';
  useEffect(()=>{
    setFailed(false);setText(null);onFailure?.(false);
    if(asset.kind!=='text')return;
    const abort=new AbortController();
    // Empty files have no satisfiable byte range. Still read them to verify
    // availability rather than trusting metadata or treating every 416 as empty.
    void sessionFetch(src,{signal:abort.signal,...(asset.metadata.sizeBytes>0?{headers:{Range:'bytes=0-65535'}}:{})}).then(async response=>{
      if(!response.ok)throw new Error('正文无法读取');
      const value=new TextDecoder().decode(await response.arrayBuffer(),{stream:response.status===206});
      if(!abort.signal.aborted){setText(value);onReady?.()}
    }).catch(()=>{if(!abort.signal.aborted){setFailed(true);onFailure?.(true)}});
    return ()=>abort.abort();
  },[asset.id]);
  useEffect(()=>{
    const element=media.current;if(!element||!root.current)return;
    if(!element.getAttribute('src'))element.setAttribute('src',src);
    applySound();
    const unregister=coordinator?.register(id,{media:element,root:root.current});
    return()=>{unregister?.();element.pause();element.removeAttribute('src');element.load()};
  },[id,asset.id,coordinator]);
  useEffect(()=>{
    if(!hoverActive)return;
    hovering.current=true;setHover(true);manualPause.current=false;
    if(!coordinator?.dragging){applySound();if(asset.kind==='video'&&autoplayOnHover)void play(true)}
    return ()=>{hovering.current=false;media.current?.pause()};
  },[hoverActive,asset.id]);
  useEffect(()=>{
    const finish=()=>{if(holding.current){holding.current=false;if(!root.current?.matches(':hover')&&!coordinator?.dragging)media.current?.pause()}};
    window.addEventListener('pointerup',finish);window.addEventListener('pointercancel',finish);
    return ()=>{window.removeEventListener('pointerup',finish);window.removeEventListener('pointercancel',finish)};
  },[coordinator]);
  function applySound(){
    const element=media.current;if(!element)return;
    const preferred=previewSession.sound(soundKey,asset.kind==='video');
    element.volume=preferred.volume;element.muted=preferred.muted;state();
  }
  function rememberSound(){
    const element=media.current;if(!element)return;
    previewSession.rememberSound(soundKey,{volume:element.volume,muted:element.muted});state();
  }
  async function play(auto=false){
    if(auto&&manualPause.current)return;
    const element=media.current;if(!element||coordinator&&!coordinator.activate(id))return;
    applySound();const currentAttempt=++attempt.current;
    try{
      await element.play();
      if(media.current!==element||attempt.current!==currentAttempt)return;
      if(!auto){previewSession.playedManually(soundKey);notifications.dismissKey(noticeKey)}
    }catch(error){
      if(media.current!==element||attempt.current!==currentAttempt)return;
      state();
      if(auto&&asset.kind==='video'&&!element.muted&&element.volume>0&&hovering.current&&!document.hidden&&(!coordinator||coordinator.isActive(id))&&
        error instanceof DOMException&&error.name==='NotAllowedError'&&previewSession.warnBlocked(soundKey)){
        notifications.notify({key:noticeKey,projectId:asset.projectId,level:'warning',durationMs:3000,
          message:'浏览器阻止了有声预览，请点击节点内的播放按钮继续。'});
      }
    }
  }
  function leave(){
    if(hoverActive)return;
    hovering.current=false;setHover(false);
    if(!holding.current&&!coordinator?.dragging)media.current?.pause();
  }
  function error(){setFailed(true);onFailure?.(true)}
  function state(){const el=media.current;if(el){setPosition(el.currentTime);setDuration(Number.isFinite(el.duration)?el.duration:0);setPlaying(!el.paused);setVolume(el.volume);setMuted(el.muted)}}
  function ended(){
    const el=media.current;
    if(asset.kind==='audio'&&el?.ended){el.pause();el.currentTime=0}
    state();
  }
  useEffect(()=>{
    if(!playing||asset.kind!=='audio')return;
    let frame=0;
    const tick=()=>{const element=media.current;if(element&&!element.paused&&!document.hidden){setPosition(element.currentTime);frame=requestAnimationFrame(tick)}};
    frame=requestAnimationFrame(tick);return ()=>cancelAnimationFrame(frame);
  },[playing,asset.id]);
  const events={onError:error,onPlay:state,onPause:state,onTimeUpdate:state,onLoadedMetadata:()=>{state();if(asset.kind==='audio')onReady?.()},onLoadedData:()=>{state();onReady?.()},onVolumeChange:state,onEnded:ended,onSeeking:state,onSeeked:state};
  return <div ref={root} className={`preview-media${compact?' is-compact':''}${hover||focused?' is-hovered':''}`} data-preview-id={id}
    onPointerEnter={()=>{hovering.current=true;setHover(true);manualPause.current=false;if(!coordinator?.dragging){applySound();if(asset.kind==='video'&&autoplayOnHover)void play(true)}}}
    onPointerLeave={leave} onClick={event=>{if(compact&&playable)event.stopPropagation()}} onFocus={()=>{setFocused(true);applySound()}} onBlur={event=>{
      if(!event.currentTarget.contains(event.relatedTarget)){setFocused(false);if(!hover&&!coordinator?.dragging)media.current?.pause()}
    }}>
    {failed?<span className="preview-unavailable">素材暂时无法预览</span>:asset.kind==='image'?
      <img className="node-media" src={src} alt="" draggable={false} onError={error} onLoad={()=>onReady?.()}/>:
      asset.kind==='text'?text===null?<Icon name="text"/>:text===''?<span className="preview-empty" aria-label="正文预览">空文本</span>:<pre className={`node-text ${compact?'nodrag nowheel':'node-text-preview'}`} aria-label="正文预览">{text}</pre>:
      asset.kind==='video'?<video ref={el=>{media.current=el}} className="node-media" src={src} muted={muted} playsInline preload="metadata" {...events}/>:
      <><AudioWaveform key={asset.id} asset={asset} progress={duration>0?position/duration:0}/><audio ref={el=>{media.current=el}} className="node-audio-source" src={src} preload="metadata" {...events}/></>}
    {playable&&!failed&&<div className="node-playback nodrag nopan nowheel" aria-label="播放控制"
      onPointerDown={event=>{holding.current=true;event.stopPropagation()}} onClick={event=>event.stopPropagation()}
      onDoubleClick={event=>event.stopPropagation()} onKeyDown={event=>event.stopPropagation()}>
      <div className="playback-progress"><input type="range" aria-label="播放进度" min={0} max={duration||1} step={.01} value={position}
        style={{'--range-progress':`${duration>0?Math.min(100,Math.max(0,position/duration*100)):0}%`} as CSSProperties}
        onChange={event=>{if(media.current){media.current.currentTime=Number(event.target.value);state()}}}/></div>
      <div className="playback-buttons"><button type="button" aria-label={playing?'暂停':'播放'} onClick={()=>{
        if(playing){manualPause.current=true;media.current?.pause()}else{manualPause.current=false;void play()}
      }}><Icon name={playing?'pause':'play'}/></button><span className="playback-time">{formatMediaTime(position)} / {formatMediaTime(duration)}</span>
        <button type="button" aria-label={muted?'取消静音':'静音'} onClick={()=>{if(media.current){media.current.muted=!media.current.muted;rememberSound()}}}><Icon name={muted?'muted':'volume'}/></button>
        <input type="range" aria-label="音量" min={0} max={1} step={.01} value={muted?0:volume}
          style={{'--range-progress':`${muted?0:volume*100}%`} as CSSProperties}
          onChange={event=>{if(media.current){media.current.volume=Number(event.target.value);media.current.muted=false;rememberSound()}}}/>
      </div>
    </div>}
  </div>;
}
