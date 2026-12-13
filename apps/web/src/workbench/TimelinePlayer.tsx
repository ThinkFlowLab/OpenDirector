import {memo,useCallback,useContext,useEffect,useImperativeHandle,useMemo,useRef,useState,type Ref,type CSSProperties,type ReactNode} from 'react';
import type {CanvasTimelinePlan} from '@opendirector/contracts';
import {assetContentUrl} from '../client/local';
import {Icon} from '../ui/Icon';
import {PlaybackContext,formatMediaTime} from './PreviewMedia';
import {previewSession} from './previewSession';
import {TimelineClock,TimelineFrames,mediaTime,prepareMedia,playbackRateForDrift,TICKS} from './timelinePlayback';
import {useNotifications} from '../notifications/Notifications';
import {timelineMediaOrigin as origin,resetTimelineMediaOrigin} from './timelineMediaOrigin';
import {TimelinePlaybackIndex,PREVIEW_BUDGET} from './timelinePlaybackIndex';
import {timelineTransportIdentity,automateTimelineGain,AUDIO_JOIN} from './timelineAudioPlayback';
import {TimelineImageCache} from './timelineImageCache';
import type {TimelineTransportEvent} from './useTimelineFollow';
import {mediaProgress} from './timelineMediaStart';
import {TimelineMotionFrame,type MotionFrameEntry} from './TimelineMotionFrame';

export interface TimelinePlayerHandle {seek:(tick:number)=>void;pause:()=>void;toggle:()=>void;current:()=>number}
type Visual=CanvasTimelinePlan['visual'][number];
interface ImageEntry {element:HTMLImageElement;decoded:boolean;error?:string}
interface Entry {element:HTMLMediaElement;assetId:string;identity:string;native:boolean;stage:string;failedDuring?:string;clockHttpStatus?:number;offset:number;originReady:boolean;error?:string;gain?:GainNode;source?:MediaElementAudioSourceNode;starting?:Promise<void>;warming?:Promise<void>;warmed?:boolean;started:boolean;attempt:number;video:boolean;disposed?:boolean;progress?:ReturnType<typeof mediaProgress>;target?:number;graphError?:string;gainTarget?:number;joinSince?:number;joinSeeks?:number;lastJoinSeek?:number;joinSeekAt?:number;joinSeekTarget?:number;joinSeekCost?:number;reportedAudioError?:boolean}
/** Contiguous cuts share a stream; discontinuous cuts get a separate bounded preparation slot. */
const PreparedMedia=memo(function PreparedMedia({pid,assetId,identity,kind,native,visible=false,register,wake}:{pid:string;assetId:string;identity:string;kind:'video'|'audio';native:boolean;visible?:boolean;register:(key:string,entry:Entry|null)=>void;wake:()=>void}){
  const ref=useRef<HTMLMediaElement|null>(null);
  const [elementId]=useState(()=>crypto.randomUUID());
  const src=assetContentUrl(pid,assetId)+'?playback='+elementId;
  useEffect(()=>{const el=ref.current;if(!el)return;let active=true;
    if(!el.getAttribute('src'))el.src=src;
    const entry:Entry={element:el,assetId,identity,native,stage:native?'source-clock':'media-load',offset:0,originReady:!native,started:false,attempt:0,video:kind==='video'};register(identity,entry);
    if(native)void origin(pid,assetId).then(offset=>{if(active){entry.offset=offset;entry.originReady=true;entry.clockHttpStatus=200;if(!entry.error)entry.stage='media-load';wake()}}).catch(e=>{if(active){entry.error=String(e.message??e);entry.clockHttpStatus=e.httpStatus;entry.failedDuring='source-clock';entry.stage='source-clock-error';wake()}});
    const error=()=>{entry.failedDuring=entry.stage;entry.error=el.error?.message||'素材无法解码，请检查素材文件。';entry.stage='media-load-error';wake()};
    el.addEventListener('error',error);
    const events=['loadedmetadata','loadeddata','canplay','seeked','waiting','playing','timeupdate','ended'];for(const event of events)el.addEventListener(event,wake);
    if(el.error)error();
    return()=>{active=false;entry.disposed=true;entry.attempt++;entry.progress?.cancel();el.pause();el.removeAttribute('src');el.load();entry.source?.disconnect();entry.gain?.disconnect();el.removeEventListener('error',error);for(const event of events)el.removeEventListener(event,wake);register(identity,null)};
  },[pid,assetId,identity,native,register,wake]);
  return kind==='video'?<video ref={el=>{ref.current=el}} data-asset-id={assetId} data-media-key={identity} data-element-id={elementId} src={src} muted playsInline preload="auto" style={{visibility:visible?'visible':'hidden'}}/>:
    <audio ref={el=>{ref.current=el}} data-asset-id={assetId} data-media-key={identity} data-element-id={elementId} src={src} preload="auto"/>;
});
const PreparedImage=memo(function PreparedImage({pid,assetId,visible,register,wake}:{pid:string;assetId:string;visible:boolean;register:(id:string,image:ImageEntry|null)=>void;wake:()=>void}){
  const ref=useRef<HTMLImageElement>(null);
  useEffect(()=>{const element=ref.current;if(!element)return;let active=true;
    const entry:ImageEntry={element,decoded:false};register(assetId,entry);
    void element.decode().then(()=>{if(active){entry.decoded=true;wake()}}).catch(()=>{if(active){entry.error='图片无法读取，请检查素材文件。';wake()}});
    return()=>{active=false;register(assetId,null)};
  },[pid,assetId,register,wake]);
  return <img ref={ref} data-asset-id={assetId} src={assetContentUrl(pid,assetId)} alt="时间线画面" aria-hidden={!visible} draggable={false} decoding="async" style={{visibility:visible?'visible':'hidden'}}/>;
});
export function TimelinePlayer({projectId,nodeId,plan,autoPlay=false,overlay=false,onPosition,onTransport,screenOverlay,ref}:{projectId:string;nodeId:string;plan:CanvasTimelinePlan;autoPlay?:boolean;overlay?:boolean;onPosition?:(tick:number)=>void;onTransport?:(event:TimelineTransportEvent,tick:number)=>void;screenOverlay?:ReactNode;ref?:Ref<TimelinePlayerHandle>}){
  const index=useMemo(()=>new TimelinePlaybackIndex(plan),[plan]);
  const transportKey=useMemo(()=>projectId+':'+nodeId+':'+timelineTransportIdentity(plan),[projectId,nodeId,plan]);
  const decodeCache=useRef<TimelineImageCache|null>(null);
  const transportAttempt=useRef(0);
  const step=useRef<(now:number)=>void>(()=>{});
  const frames=useMemo(()=>new TimelineFrames(now=>step.current(now)),[]);
  const wake=frames.wake;
  const root=useRef<HTMLDivElement>(null),coordinator=useContext(PlaybackContext),center=useNotifications();
  const key=`${projectId}:${nodeId}`,preferred=previewSession.sound(key,true);
  const [sound,setSound]=useState(preferred),[playing,setPlaying]=useState(false),[time,setTime]=useState(0),[buffering,setBuffering]=useState(false),[showLoading,setShowLoading]=useState(false);
  const [picture,setPicture]=useState<Visual|null>(null),pictureRef=useRef<Visual|null>(null);
  const [seekDisplay,setSeekDisplay]=useState<number|null>(null);
  const [failure,setFailure]=useState<string|null>(null),[reloadVersion,setReloadVersion]=useState(0);
  const [audioReload,setAudioReload]=useState<Record<string,number>>({}),[audioNotices,setAudioNotices]=useState<Record<string,{state:'preparing'|'failed';message:string}>>({});
  const audioNoticeRef=useRef<Record<string,{state:'preparing'|'failed';message:string}>>({}),strictAudioBarrier=useRef(true);
  const resumeAfterReload=useRef(false);
  const clock=useRef(new TimelineClock(plan.duration)),media=useRef(new Map<string,Entry>()),context=useRef<AudioContext|null>(null);
  const intent=useRef(false),position=useRef(0),pendingSeek=useRef<number|null>(null),exact=useRef(false),images=useRef(new Map<string,ImageEntry>()),waitingSince=useRef<number|null>(null),failed=useRef(false);
  const loadingTimer=useRef<ReturnType<typeof setTimeout>|null>(null),waitTimer=useRef<ReturnType<typeof setTimeout>|null>(null);
  const allowWarm=useRef(true),waitKind=useRef<'loading'|'starting'|null>(null);
  const latest=useRef({plan,index,sound,onPosition,onTransport,center});latest.current={plan,index,sound,onPosition,onTransport,center};
  const actions=useRef({pause:()=>{},toggle:()=>{}});
  const bridge=useRef(new class extends EventTarget {get paused(){return !intent.current}get currentTime(){return position.current/TICKS}pause(){actions.current.pause()}}());
  const id=`timeline:${projectId}:${nodeId}`;
  const register=useCallback((key:string,entry:Entry|null)=>{if(entry)media.current.set(key,entry);else media.current.delete(key);wake()},[wake]);
  const registerImage=useCallback((id:string,entry:ImageEntry|null)=>{if(entry)images.current.set(id,entry);else images.current.delete(id);wake()},[wake]);
  const motions=useRef(new Map<string,MotionFrameEntry>());
  const registerMotion=useCallback((id:string,entry:MotionFrameEntry|null)=>{if(entry)motions.current.set(id,entry);else motions.current.delete(id);wake()},[wake]);
  function hideMotions(){for(const entry of motions.current.values())entry.hide()}
  function drawMotion(tick:number){
    const state=latest.current,row=state.index.at(tick).motion;
    for(const [id,entry] of motions.current)if(id!==row?.assetId)entry.hide();
    if(!row)return true;
    const entry=motions.current.get(row.assetId);
    if(entry?.error){hideMotions();fail(entry.error);return false}
    if(!entry?.ready)return false;
    try{entry.show(row,tick,state.plan.output);return true}catch(error){hideMotions();fail(error instanceof Error?error.message:'动效帧无法绘制。');return false}
  }
  function clearWaiting(){waitingSince.current=null;waitKind.current=null;if(loadingTimer.current!==null)clearTimeout(loadingTimer.current);if(waitTimer.current!==null)clearTimeout(waitTimer.current);loadingTimer.current=waitTimer.current=null;setBuffering(false);setShowLoading(false)}
  function wait(kind:'loading'|'starting'){
    setBuffering(true);
    if(waitingSince.current===null||waitKind.current!==kind){
      if(loadingTimer.current!==null)clearTimeout(loadingTimer.current);setShowLoading(false);waitingSince.current=performance.now();waitKind.current=kind;
      loadingTimer.current=setTimeout(()=>{if(waitingSince.current!==null)setShowLoading(true)},kind==='loading'?180:800);
    }
    if(intent.current&&waitTimer.current===null)waitTimer.current=setTimeout(()=>{if(intent.current&&waitingSince.current!==null)fail('素材加载超时，请重试。')},30000);
  }
  function present(visual:Visual|null){const previous=pictureRef.current;
    if(previous?.clipId!==visual?.clipId||previous?.kind!==visual?.kind||previous?.assetId!==visual?.assetId||previous?.color!==visual?.color){pictureRef.current=visual;setPicture(visual)}
  }
  function stopMedia(entry:Entry){setOutput(entry,0,true);entry.progress?.cancel();if(!entry.element.paused||entry.starting){entry.attempt++;entry.element.pause()}entry.started=false;if(!entry.error&&!entry.warming)entry.stage='paused';entry.element.playbackRate=1}
  function hold(){clock.current.pause();for(const e of media.current.values())if(!e.warming)stopMedia(e)}
  function warm(entry:Entry,target:number){
    if(!allowWarm.current||entry.warmed||entry.warming||!entry.originReady||entry.error||!prepareMedia(entry.element,target,.015))return;
    const attempt=++entry.attempt;entry.stage='warmup';setOutput(entry,0,true);entry.element.muted=true;
    entry.warming=entry.element.play().then(async()=>{
      if(entry.attempt!==attempt){if(entry.disposed||!intent.current)entry.element.pause();return}
      if(entry.video){entry.progress=mediaProgress(entry.element,target);await entry.progress.promise}
      if(entry.attempt===attempt){entry.element.pause();entry.warmed=true;entry.stage='prepared';entry.element.currentTime=target}
    }).catch(()=>{if(entry.attempt===attempt)entry.warmed=true}).finally(()=>{entry.warming=undefined;wake()});
  }
  function publish(tick:number){position.current=tick;setTime(tick);latest.current.onPosition?.(tick)}
  function flushSeek(){if(pendingSeek.current===null)return;hold();clock.current.seek(pendingSeek.current);pendingSeek.current=null;setSeekDisplay(null);exact.current=true;publish(clock.current.current())}
  function pause(){for(const e of media.current.values()){e.joinSince=undefined;e.joinSeeks=0;e.joinSeekAt=undefined;e.joinSeekTarget=undefined;e.joinSeekCost=undefined}for(const [key,n] of Object.entries(audioNoticeRef.current))if(n.state==='preparing')audioNotice(key);latest.current.onTransport?.('pause',position.current);transportAttempt.current++;intent.current=false;allowWarm.current=false;hold();for(const e of media.current.values())if(e.warming){e.attempt++;e.progress?.cancel();e.element.pause()}flushSeek();publish(clock.current.current());drawMotion(clock.current.current());setPlaying(false);clearWaiting();bridge.current.dispatchEvent(new Event('pause'))}
  function finishPlayback(){
    hideMotions();
    const state=latest.current,last=state.index.at(Math.max(0,state.plan.duration-1)).visual;
    if(last?.kind==='video'&&last.sourceOut!==undefined){const run=state.index.videoFor(last),entry=run?media.current.get(run.key):undefined;
      if(entry&&entry.element.currentTime>=last.sourceOut/TICKS+entry.offset){entry.element.pause();entry.element.currentTime=Math.max(last.sourceIn??0,last.sourceOut-TICKS/30)/TICKS+entry.offset}
    }
    clock.current.seek(state.plan.duration);pause();
  }
  function fail(message:string,entry?:Entry){if(failed.current)return;failed.current=true;pause();setFailure(message);latest.current.center.notify({key:`timeline-playback:${key}`,level:'error',message:`时间线预览失败：${message}`})}
  function retry(){
    pause();
    for(const entry of media.current.values())if(entry.native)resetTimelineMediaOrigin(projectId,entry.assetId);
    failed.current=false;setFailure(null);exact.current=true;resumeAfterReload.current=true;
    latest.current.center.dismissKey(`timeline-playback:${key}`);
    if(context.current&&context.current.state!=='closed')void context.current.resume().catch(()=>{});
    setReloadVersion(v=>v+1);
  }
  async function toggle(){
    if(intent.current){pause();return}
    if(failed.current){retry();return}
    if(!latest.current.plan.duration||coordinator&&!coordinator.activate(id))return;
    const attempt=++transportAttempt.current;failed.current=false;strictAudioBarrier.current=true;
    allowWarm.current=true;
    flushSeek();
    if(!latest.current.sound.muted){context.current??=new AudioContext();try{await context.current.resume()}catch{}}
    if(attempt!==transportAttempt.current)return;
    if(position.current>=latest.current.plan.duration){clock.current.seek(0);publish(0);exact.current=true}
    intent.current=true;latest.current.onTransport?.('play',position.current);setPlaying(true);bridge.current.dispatchEvent(new Event('play'));wake();
  }
  actions.current={pause,toggle:()=>void toggle()};
  function seek(tick:number){
    strictAudioBarrier.current=true;allowWarm.current=true;clock.current.pause();pendingSeek.current=Math.max(0,Math.min(latest.current.plan.duration,tick));
    latest.current.onTransport?.('seek',pendingSeek.current);
    // Controlled inputs must acknowledge intent immediately, even while decoding is coalesced.
    setSeekDisplay(pendingSeek.current);clearWaiting();latest.current.onPosition?.(pendingSeek.current);wake();
  }
  function start(entry:Entry,isolatedAudio=false){
    if(entry.element.ended)return true;
    if(entry.started&&!entry.element.paused)return entry.element.readyState>=3;
    if(!entry.starting){entry.stage='starting';const attempt=++entry.attempt,initial=entry.element.currentTime;
      entry.starting=entry.element.play().then(async()=>{
        if(entry.attempt!==attempt){if(entry.disposed||!intent.current)entry.element.pause();return}
        if(entry.video||isolatedAudio){entry.progress=mediaProgress(entry.element,initial);if(!await entry.progress.promise)return}
        if(entry.attempt===attempt){entry.started=true;entry.stage='playing'}
      }).catch(e=>{if(entry.attempt===attempt&&intent.current&&e.name!=='AbortError'){entry.error=String(e.message??e);entry.failedDuring='starting';entry.stage='play-error';if(isolatedAudio)audioFail(entry,entry.error);else fail(entry.error,entry)}}).finally(()=>{entry.starting=undefined;wake()});
    }
    return entry.started&&!entry.element.paused&&entry.element.readyState>=3;
  }
  function audioNotice(key:string,state?:'preparing'|'failed',message=''){
    const old=audioNoticeRef.current[key];if(old?.state===state&&old?.message===message||!old&&!state)return;
    const next={...audioNoticeRef.current};if(state)next[key]={state,message};else delete next[key];audioNoticeRef.current=next;setAudioNotices(next);
  }
  function setOutput(entry:Entry,target:number,immediate=false){
    if(entry.gain&&context.current){entry.element.muted=false;entry.element.volume=1;entry.gainTarget=automateTimelineGain(entry.gain.gain,context.current.currentTime,target,entry.gainTarget,immediate)}
    else{entry.element.volume=Math.min(1,target);entry.element.muted=target===0}
  }
  function audioFail(entry:Entry,message:string){
    if(entry.video){entry.graphError=message;entry.element.muted=true;if(entry.gain)setOutput(entry,0,true)}
    else{entry.error=message;stopMedia(entry)}
    if(!entry.reportedAudioError){entry.reportedAudioError=true;}
    audioNotice(entry.identity,'failed',message);
  }
  function retryAudio(key:string){
    const entry=media.current.get(key);if(!entry)return;
    if(entry.video){audioNotice(key);entry.graphError=undefined;entry.reportedAudioError=false;if(context.current)void context.current.resume().catch(()=>{});wake();return}
    stopMedia(entry);
    if(entry.native)resetTimelineMediaOrigin(projectId,entry.assetId);
    audioNotice(key);
    if(context.current&&context.current.state!=='closed')void context.current.resume().catch(()=>{});
    setAudioReload(old=>({...old,[key]:(old[key]??0)+1}));
  }
  /** Start muted before calibrating against a moving clock; never interrupt a pending start. */
  function prepareJoiningAudio(entry:Entry,row:{sourceIn:number;sourceOut:number;start:number},tick:number){
    const now=performance.now();entry.joinSince??=now;entry.target=mediaTime(row,tick,entry.offset);
    if(now-entry.joinSince>AUDIO_JOIN.timeoutMs){audioFail(entry,'声音准备超时，请重新准备此音轨。');return false}
    if(now-entry.joinSince>180)audioNotice(entry.identity,'preparing','正在准备声音，画面继续播放。');
    if(!entry.originReady||entry.warming||entry.element.readyState<1||entry.element.seeking||entry.starting)return false;
    if(entry.started&&entry.element.readyState<3)return false;
    if(entry.joinSeekAt!==undefined&&entry.joinSeekTarget!==undefined){
      const elapsed=(now-entry.joinSeekAt)/1000,advanced=entry.element.currentTime-entry.joinSeekTarget;
      // Measure time lost to seeking, rather than treating the whole async wait as lost playback.
      entry.joinSeekCost=Math.max(0,Math.min(elapsed,elapsed-advanced));entry.joinSeekAt=undefined;entry.joinSeekTarget=undefined;
    }
    if(!entry.started||entry.element.paused){setOutput(entry,0,true);start(entry,true);return false}
    const delta=entry.target-entry.element.currentTime,rate=playbackRateForDrift(delta);
    if(rate===null){
      if(now-(entry.lastJoinSeek??-Infinity)<AUDIO_JOIN.seekIntervalMs)return false;
      if((entry.joinSeeks??0)>=AUDIO_JOIN.maxSeeks){audioFail(entry,'声音未能与当前画面对齐，请重新准备此音轨。');return false}
      setOutput(entry,0,true);entry.element.playbackRate=1;
      const end=row.sourceOut/TICKS+entry.offset-.001;
      let destination=Math.max(0,Math.min(end,entry.target+(entry.joinSeekCost??0)));
      if(Math.abs(destination-entry.element.currentTime)<=.015)destination=entry.target;
      entry.joinSeeks=(entry.joinSeeks??0)+1;entry.lastJoinSeek=now;entry.joinSeekAt=now;entry.joinSeekTarget=destination;entry.stage='joining-seek';
      // Keep the silent stream running across calibration, including slow seek completion.
      prepareMedia(entry.element,destination,.015);return false;
    }
    entry.element.playbackRate=rate;entry.stage='playing';entry.joinSince=undefined;entry.joinSeeks=0;entry.lastJoinSeek=undefined;entry.joinSeekCost=undefined;audioNotice(entry.identity);
    return true;
  }
  function synchronize(tick:number){
    const state=latest.current,at=state.index.at(tick),active=new Map<Entry,{sourceIn:number;start:number}>(),required=new Set<Entry>(),sounds=new Map<Entry,number>();let ready=true;
    const soundReady=(enabled:boolean)=>{for(const [entry,gain] of sounds)setOutput(entry,enabled?gain:0,!enabled)};
    const positioning=(entry:Entry,row:{sourceIn:number;start:number})=>{
      const target=mediaTime(row,tick,entry.offset);entry.target=target;
      // During coordinated startup, already-running participants must not be sought back to the frozen clock.
      if(intent.current&&!clock.current.playing&&(entry.starting||entry.started&&!entry.element.paused))return !entry.element.seeking&&entry.element.readyState>=2;
      if(intent.current&&clock.current.playing&&entry.started&&!entry.element.seeking&&entry.element.readyState>=2){
        const rate=playbackRateForDrift(target-entry.element.currentTime);if(rate!==null){entry.element.playbackRate=rate;return true}
      }
      entry.element.playbackRate=1;
      return prepareMedia(entry.element,target,exact.current ? .015 : .07);
    };
    for(const [id,e] of media.current)if((!e.video||state.index.hasNativeAudio(id))&&context.current&&!e.reportedAudioError&&(!e.gain||e.graphError))try{
      e.source??=context.current.createMediaElementSource(e.element);
      if(!e.gain){e.gain=context.current.createGain();e.gain.gain.value=0;e.gainTarget=0}
      e.source.disconnect();e.gain.disconnect();e.source.connect(e.gain);e.gain.connect(context.current.destination);e.graphError=undefined;
    }catch(error){e.graphError=String(error);audioFail(e,e.graphError)}
    if(at.visual?.kind==='image'&&at.visual.assetId){const entry=images.current.get(at.visual.assetId);if(entry?.error){fail(entry.error);return {ready:false,kind:'loading' as const}}ready=!!entry?.decoded}
    let video:Entry|undefined;
    if(at.visual?.kind==='video'){
      const run=state.index.videoFor(at.visual);video=run?media.current.get(run.key):undefined;
      if(!video)ready=false;
      else{required.add(video);active.set(video,{sourceIn:at.visual.sourceIn??0,start:at.visual.start});if(video.error){fail(video.error,video);return {ready:false,kind:'loading' as const}}
        ready=!video.warming&&video.originReady&&positioning(video,{sourceIn:at.visual.sourceIn??0,start:at.visual.start});
        if(ready&&!intent.current)warm(video,video.target!);
      }
    }
    const scheduled=state.index.scheduledAudio(tick);
    if(new Set(scheduled.map(row=>state.index.audioKey(row))).size>PREVIEW_BUDGET.audioSlots){fail(`同时播放的音轨超过预览上限（${PREVIEW_BUDGET.audioSlots} 条），请减少重叠音轨。`);return {ready:false,kind:'loading' as const}}
    for(const row of scheduled){
      const key=state.index.audioMediaKey(row),audible=!state.sound.muted&&state.sound.volume>0&&!row.muted&&row.volume>0,e=media.current.get(key),blocking=strictAudioBarrier.current&&audible&&!e?.reportedAudioError;
      if(row.native){
        // The picture and its native sound share one decoder, one seek and one media clock.
        if(e){if(e.graphError){setOutput(e,0,true);if(audible)audioFail(e,e.graphError)}else sounds.set(e,audible?row.volume*state.sound.volume:0)}
        continue;
      }
      if(!e){if(blocking)ready=false;continue}active.set(e,row);
      if(e.error||e.graphError){if(blocking){fail(e.error??e.graphError!,e);return {ready:false,kind:'loading' as const}}if(audible)audioFail(e,e.error??e.graphError!);else setOutput(e,0,true);continue}
      if(!intent.current){setOutput(e,0,true);if(e.originReady&&!e.warming)warm(e,mediaTime(row,tick,e.offset));continue}
      if(blocking){
        required.add(e);
        if(e.warming||!e.originReady||!positioning(e,row)){ready=false;setOutput(e,0,true);continue}
        sounds.set(e,row.volume*state.sound.volume);
      }else if(clock.current.playing){
        const joined=prepareJoiningAudio(e,row,tick);setOutput(e,joined&&audible?row.volume*state.sound.volume:0,!joined);
      }else setOutput(e,0,true);
    }
    for(const e of media.current.values())if(!active.has(e)&&!e.warming)stopMedia(e);
    const prepared=windowRef.current;
    for(const run of prepared.videos){const entry=media.current.get(run.key);if(entry&&!active.has(entry)&&entry.originReady&&!entry.error)warm(entry,run.sourceIn/TICKS+entry.offset)}
    for(const row of prepared.audio.filter(row=>!row.native)){const entry=media.current.get(state.index.audioMediaKey(row));if(entry&&!active.has(entry)&&entry.originReady&&!entry.error)warm(entry,row.sourceIn/TICKS+entry.offset)}
    if(at.motion){const entry=motions.current.get(at.motion.assetId);if(entry?.error){fail(entry.error);return {ready:false,kind:'loading' as const}}if(!entry?.ready)ready=false}
    if(!ready){soundReady(false);hold();return {ready:false,kind:'loading' as const}}
    present(at.visual);exact.current=false;
    if(intent.current){
      let started=true;for(const entry of required)if(!start(entry))started=false;
      if(!started){soundReady(false);return {ready:false,kind:'starting' as const}}
      if(!clock.current.playing&&required.size){
        const leader=video??required.values().next().value!,row=active.get(leader)!;
        const actual=row.start+(leader.element.currentTime-leader.offset-row.sourceIn)*TICKS;
        const anchor=Math.min(state.plan.duration,state.index.boundary(tick,Math.max(tick,actual)));
        if(anchor>=state.plan.duration){
          soundReady(false);return {ready:true,anchor};
        }
        for(const entry of sounds.keys())if(!prepareMedia(entry.element,mediaTime(active.get(entry)!,anchor,entry.offset),.07)){soundReady(false);hold();return {ready:false,kind:'starting' as const,anchor}}
        soundReady(true);return {ready:true,anchor};
      }
    }
    soundReady(true);return {ready:true};
  }
  useImperativeHandle(ref,()=>({seek,pause,toggle:()=>void toggle(),current:()=>pendingSeek.current??position.current}));
  useEffect(()=>{clock.current.duration=plan.duration},[plan.duration]);
  useEffect(()=>{pause();audioNoticeRef.current={};setAudioNotices({});seek(Math.min(position.current,plan.duration))},[transportKey]);
  useEffect(()=>{if(!root.current)return;return coordinator?.register(id,{media:bridge.current,root:root.current})},[coordinator,id]);
  useEffect(()=>{if(autoPlay&&!coordinator?.dragging)void toggle();return()=>pause()},[autoPlay,transportKey]);
  useEffect(()=>{if(resumeAfterReload.current){resumeAfterReload.current=false;void toggle()}},[reloadVersion]);
  useEffect(()=>()=>{
    intent.current=false;hold();frames.stop();
    if(loadingTimer.current!==null)clearTimeout(loadingTimer.current);if(waitTimer.current!==null)clearTimeout(waitTimer.current);
    const entries=[...media.current.values()],ctx=context.current;
    for(const entry of entries){try{entry.source?.disconnect();entry.gain?.disconnect();entry.element.pause();entry.element.removeAttribute('src');entry.element.load()}catch{}}
    if(ctx&&ctx.state!=='closed')void ctx.close().catch(()=>{});
  },[]);
  // Media events wake paused work; only active playback requests another frame.
  const lastFrame=useRef(0);
  step.current=(now:number)=>{
    if(failed.current)return;
    if(intent.current&&now-lastFrame.current<30){wake();return}lastFrame.current=now;
    flushSeek();
    const p=latest.current.plan,proposed=clock.current.current();
    let candidate=intent.current?latest.current.index.boundary(position.current,proposed):position.current;
    if(candidate>=p.duration){hideMotions();if(intent.current)finishPlayback();return}
    const result=synchronize(candidate);if(failed.current)return;
    if(!result.ready){candidate=result.anchor??candidate;clock.current.pause();clock.current.seek(candidate);wait(result.kind??'loading')}
    else{clearWaiting();if(result.anchor!==undefined){candidate=result.anchor;clock.current.seek(candidate)}if(candidate>=p.duration){finishPlayback();return}if(intent.current&&!clock.current.playing){clock.current.play();strictAudioBarrier.current=false}}
    if(result.ready&&!drawMotion(candidate))return;
    if(candidate!==position.current)publish(candidate);
    if(intent.current&&result.ready)wake();
  };
  useEffect(()=>{frames.start();return()=>frames.stop()},[frames]);
  useEffect(()=>wake(),[plan,sound,wake]);
  function changeSound(next:typeof sound){allowWarm.current=true;setSound(next);previewSession.rememberSound(key,next);if(!next.muted){context.current??=new AudioContext();void context.current.resume()}wake()}
  const at=index.at(time),visual=picture;
  const displayTime=seekDisplay??time;
  const audioSignature=index.scheduledAudio(time).map(a=>a.clipId).join(':');
  const prepared=useMemo(()=>index.window(time,picture),[index,Math.floor(time/TICKS),at.visual?.clipId,at.motion?.clipId,audioSignature,picture?.clipId]);
  const windowRef=useRef(prepared);windowRef.current=prepared;
  useEffect(()=>{const cache=new TimelineImageCache(id=>assetContentUrl(projectId,id));decodeCache.current=cache;return()=>{cache.dispose();decodeCache.current=null}},[projectId]);
  useEffect(()=>decodeCache.current?.setWindow(prepared.images,prepared.pictures),[prepared]);
  const videos=prepared.videos,pictures=prepared.pictures;
  const clockText=(tick:number)=>`${String(Math.floor(tick/TICKS/60)).padStart(2,'0')}:${(tick/TICKS%60).toFixed(2).padStart(5,'0')}`;
  return <div ref={root} className={`timeline-player${overlay?' timeline-player--overlay':''}`} data-testid="timeline-player" data-buffering={buffering} onDoubleClick={e=>e.stopPropagation()}>
    <style>{`@font-face{font-family:OpenDirectorTimeline;src:url('/api/v1/timeline/font?fingerprint=${encodeURIComponent(plan.subtitles[0]?.fontFingerprint??'')}')}`}</style>
    <div className="timeline-screen" style={{aspectRatio:`${plan.output.width}/${plan.output.height}`,backgroundColor:visual?.kind==='color'?visual.color:undefined}}>
      {pictures.map(assetId=><PreparedImage key={assetId+':'+reloadVersion} pid={projectId} assetId={assetId} visible={visual?.kind==='image'&&visual.assetId===assetId} register={registerImage} wake={wake}/>)}
      {videos.map(run=><PreparedMedia key={run.key+':'+reloadVersion} pid={projectId} assetId={run.assetId} identity={run.key} kind="video" native visible={visual?.kind==='video'&&index.videoFor(visual)?.key===run.key} register={register} wake={wake}/>)}
      {prepared.motions.map(row=><TimelineMotionFrame key={row.assetId+':'+reloadVersion} projectId={projectId} row={row} register={registerMotion} wake={wake}/>)}
      {at.subtitles.map(cue=><div key={cue.clipId} className="timeline-caption" style={{fontSize:`${cue.fontSize/plan.output.width*100}cqw`,bottom:`${cue.margin/plan.output.height*100}%`,WebkitTextStroke:`${cue.outline/plan.output.width*100}cqw black`}}>{cue.text}</div>)}
      {showLoading&&<div className="timeline-buffering" role="status">正在加载预览…</div>}
      {screenOverlay}
    </div>
    {prepared.audio.filter(row=>!row.native).map(row=><PreparedMedia key={index.audioKey(row)+':'+reloadVersion+':'+(audioReload[index.audioKey(row)]??0)} pid={projectId} assetId={row.assetId} identity={index.audioKey(row)} kind="audio" native={row.native} register={register} wake={wake}/>)}
    {Object.entries(audioNotices).map(([key,notice])=><div key={key} className={notice.state==='failed'?'timeline-audio-error':'timeline-audio-preparing'} role="note" aria-live="polite"><p>{notice.state==='failed'?'音轨播放失败：':''}{notice.message}</p>{notice.state==='failed'&&<button disabled={!media.current.has(key)} title={media.current.has(key)?undefined:'对应片段已离开当前播放范围，可定位后重试。'} onClick={()=>retryAudio(key)}>重新准备此音轨</button>}</div>)}
    {failure&&<div className="timeline-playback-error" role="alert"><p>预览已停止：{failure}</p><button onClick={retry}>重新加载并继续播放</button><p>已保留当前位置，重新加载后继续。持续失败时请保留错误记录。</p></div>}
    {overlay?<div className="node-playback nodrag nopan nowheel" aria-label="时间线播放控制"
      onPointerDown={e=>e.stopPropagation()} onClick={e=>e.stopPropagation()} onKeyDown={e=>e.stopPropagation()}>
      <div className="playback-progress"><input type="range" aria-label="时间线播放进度" min={0} max={plan.duration||1} step={TICKS/30} value={Math.min(displayTime,plan.duration)}
        style={{'--range-progress':`${plan.duration?displayTime/plan.duration*100:0}%`} as CSSProperties} onChange={e=>seek(Number(e.target.value))}/></div>
      <div className="playback-buttons">
        <button aria-label={playing?'暂停时间线':'播放时间线'} disabled={!plan.duration} onClick={()=>void toggle()}><Icon name={playing?'pause':'play'}/></button>
        <span className="playback-time">{formatMediaTime(displayTime/TICKS)} / {formatMediaTime(plan.duration/TICKS)}</span>
        <button aria-label={sound.muted?'取消时间线静音':'时间线静音'} onClick={()=>changeSound({...sound,muted:!sound.muted})}><Icon name={sound.muted?'muted':'volume'}/></button>
        <input type="range" aria-label="时间线监听音量" min={0} max={1} step={.01} value={sound.muted?0:sound.volume}
          style={{'--range-progress':`${sound.muted?0:sound.volume*100}%`} as CSSProperties} onChange={e=>changeSound({muted:false,volume:Number(e.target.value)})}/>
      </div>
    </div>:<div className="timeline-player-controls">
      <button aria-label={playing?'暂停时间线':'播放时间线'} disabled={!plan.duration} onClick={()=>void toggle()}><Icon name={playing?'pause':'play'}/></button>
      <span><span className="timeline-current-time">{clockText(displayTime)}</span><span className="timeline-total-time"> / {clockText(plan.duration)}</span></span>
      <input className="timeline-white-range" type="range" aria-label="时间线播放进度" min={0} max={plan.duration||1} step={TICKS/30} value={Math.min(displayTime,plan.duration)} style={{'--range-progress':`${plan.duration?displayTime/plan.duration*100:0}%`} as CSSProperties} onChange={e=>seek(Number(e.target.value))}/>
      <button aria-label={sound.muted?'取消时间线静音':'时间线静音'} onClick={()=>changeSound({...sound,muted:!sound.muted})}><Icon name={sound.muted?'muted':'volume'}/></button>
      <input className="timeline-monitor-volume timeline-white-range" type="range" aria-label="时间线监听音量" min={0} max={1} step={.01} value={sound.muted?0:sound.volume} style={{'--range-progress':`${sound.muted?0:sound.volume*100}%`} as CSSProperties} onChange={e=>changeSound({muted:false,volume:Number(e.target.value)})}/>
    </div>}
    {!!plan.issues.length&&<p className="timeline-issues" role="status">{plan.issues[0].message}</p>}
  </div>;
}
