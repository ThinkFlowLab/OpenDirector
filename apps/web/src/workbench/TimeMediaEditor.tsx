import {useEffect,useRef,useState,type PointerEvent} from 'react';
import type {ProjectAsset,ProjectMediaEditOperation,FilesVideoFramesResponse} from '@opendirector/contracts';
import {assetContentUrl,sessionFetch} from '../client/local';
import {checked} from '../client/contracts';
import {Icon} from '../ui/Icon';
import {AudioWaveform} from './AudioWaveform';
import {clamp,CAPTURE_FRAME_LIMIT} from './mediaEditGeometry';
const TICKS=1000000;
const clock=(t:number)=>`${String(Math.floor(t/60)).padStart(2,'0')}:${(t%60).toFixed(2).padStart(5,'0')}`;
export function TimeMediaEditor({asset,busy,frames,submit}:{asset:ProjectAsset;busy:boolean;frames:boolean;submit:(op:ProjectMediaEditOperation)=>void}){
  const d='duration' in asset.metadata?asset.metadata.duration:{ticks:0,ticksPerSecond:1},total=Math.floor(d.ticks/d.ticksPerSecond*TICKS);
  const video=asset.kind==='video',player=useRef<HTMLMediaElement|null>(null),bar=useRef<HTMLDivElement>(null);
  const [sourceOffset,setSourceOffset]=useState(0);
  const [positions,setPositions]=useState<number[]>([]),[range,setRange]=useState({start:0,end:total}),[time,setTime]=useState(0),[playing,setPlaying]=useState(false),[ready,setReady]=useState(false);
  const [error,setError]=useState(''),[capturing,setCapturing]=useState(false),[entries,setEntries]=useState<Array<{id:string;tick:number;url:string}>>([]);
  const urls=useRef(new Set<string>()),abort=useRef(new AbortController()),drag=useRef<{pointer:number;x:number;part:string;start:number;end:number}|null>(null);
  const latest=useRef({range,frames});latest.current={range,frames};
  const path=`/api/v1/projects/${asset.projectId}/assets/${asset.id}`;
  const frameUrl=(tick:number)=>`${path}/frame?tick=${tick}`;
  useEffect(()=>{
    const a=new AbortController();abort.current=a;
    if(video)void sessionFetch(path+'/video-frames',{signal:a.signal}).then(async response=>{
      if(!response.ok)throw new Error('视频帧时间读取失败。');
      const value=checked<FilesVideoFramesResponse>('FilesVideoFramesResponse',await response.json());
      if(value.assetId!==asset.id||value.projectId!==asset.projectId||value.fingerprint!==asset.fingerprint||value.positions.some((v,i)=>i>0&&v<=value.positions[i-1]))throw new Error('帧时间与源视频不匹配。');
      if(!a.signal.aborted){setPositions(value.positions);setSourceOffset(value.sourceOffsetTicks);if(value.sourceOffsetTicks&&player.current)player.current.currentTime=value.sourceOffsetTicks/TICKS;}
    }).catch(error=>{if(!a.signal.aborted)setError(error instanceof Error?error.message:'视频无法读取。')});
    return ()=>{a.abort();player.current?.pause();for(const url of urls.current)URL.revokeObjectURL(url);urls.current.clear()};
  },[asset.id]);
  useEffect(()=>{
    if(!playing)return;let raf=0;
    function tick(){const el=player.current;if(!el)return;
      const value=Math.round(el.currentTime*TICKS)-sourceOffset,r=latest.current.range;
      if(!latest.current.frames&&value>=r.end){el.pause();el.currentTime=(r.end+sourceOffset)/TICKS;setTime(r.end)}else setTime(value);
      raf=requestAnimationFrame(tick);
    }raf=requestAnimationFrame(tick);return ()=>cancelAnimationFrame(raf);
  },[playing,sourceOffset]);
  function seek(tick:number){
    const el=player.current;if(!el)return;el.pause();setPlaying(false);setReady(false);setTime(tick);
    const target=clamp((tick+sourceOffset)/TICKS+(video?.000001:0),sourceOffset/TICKS,Math.max(sourceOffset/TICKS,(total+sourceOffset)/TICKS-.000001));
    if(Math.abs(el.currentTime-target)<.0000005&&el.readyState>=2){setReady(true);return}
    el.currentTime=target;
  }
  function actual(tick:number){
    if(!positions.length)return Math.round(tick);
    let left=0,right=positions.length;
    while(left<right){const middle=(left+right)>>>1;if(positions[middle]<=tick)left=middle+1;else right=middle}
    return positions[Math.max(0,left-1)];
  }
  function bound(tick:number,low:number,high:number){
    if(!video)return Math.round(clamp(tick,low,high));
    const choices=[...positions,total].filter(t=>t>=low&&t<=high);
    return choices.length?choices.reduce((best,t)=>Math.abs(t-tick)<Math.abs(best-tick)?t:best):clamp(Math.round(tick),low,high);
  }
  function start(event:PointerEvent,part:string){
    if(busy||!bar.current)return;event.preventDefault();event.stopPropagation();event.currentTarget.setPointerCapture(event.pointerId);
    player.current?.pause();drag.current={pointer:event.pointerId,x:event.clientX,part,...range};
    if(frames||part==='seek'){const box=bar.current.getBoundingClientRect();seek(actual(clamp((event.clientX-box.left)/box.width,0,1)*total))}
  }
  function move(event:PointerEvent){
    const g=drag.current;if(!g||g.pointer!==event.pointerId||!bar.current)return;
    const box=bar.current.getBoundingClientRect();if(frames||g.part==='seek'){seek(actual(clamp((event.clientX-box.left)/box.width,0,1)*total));return}
    const delta=(event.clientX-g.x)/box.width*total;let next={start:g.start,end:g.end};
    if(g.part==='start')next.start=bound(g.start+delta,0,g.end-TICKS);
    else if(g.part==='end')next.end=bound(g.end+delta,g.start+TICKS,total);
    else{const length=g.end-g.start;next.start=bound(g.start+delta,0,total-length);next.end=bound(next.start+length,next.start+TICKS,total)}
    setRange(next);seek(next.start);
  }
  async function play(){
    const el=player.current;if(!el||busy||!!error)return;
    if(!el.paused){el.pause();return}
    const lo=frames?0:range.start,hi=frames?total:range.end;
    if(el.currentTime*TICKS-sourceOffset<lo||el.currentTime*TICKS-sourceOffset>=hi-2000)el.currentTime=(lo+sourceOffset)/TICKS;
    el.muted=false;el.volume=1;
    try{await el.play()}catch{setError('浏览器未能播放该媒体，请退出后重试。')}
  }
  async function capture(which:'first'|'last'|'current'){
    if(!ready||capturing||entries.length>=CAPTURE_FRAME_LIMIT||busy||!positions.length)return;
    const tick=which==='first'?positions[0]:which==='last'?positions[positions.length-1]:actual(Math.round((player.current?.currentTime??(time+sourceOffset)/TICKS)*TICKS)-sourceOffset);
    seek(tick);setCapturing(true);setError('');
    try{
      const response=await sessionFetch(frameUrl(tick),{signal:abort.current.signal});if(!response.ok)throw new Error('当前帧预览读取失败，请重试。');
      const blob=await response.blob(),bitmap=await createImageBitmap(blob);bitmap.close();
      if(abort.current.signal.aborted)return;const url=URL.createObjectURL(blob);urls.current.add(url);
      setEntries(old=>[...old,{id:crypto.randomUUID(),tick,url}]);
    }catch(error){if(!abort.current.signal.aborted)setError(error instanceof Error?error.message:'取帧失败，请重试。')}
    finally{if(!abort.current.signal.aborted)setCapturing(false)}
  }
  const events={onLoadedData:()=>setReady(true),onSeeked:()=>{setReady(true);setTime(Math.round((player.current?.currentTime??sourceOffset/TICKS)*TICKS)-sourceOffset)},
    onPlay:()=>setPlaying(true),onPause:()=>setPlaying(false),onEnded:()=>setPlaying(false),onError:()=>setError('媒体无法解码，请退出后重试。'),
    onTimeUpdate:()=>{const el=player.current;if(!el)return;const tick=Math.round(el.currentTime*TICKS)-sourceOffset;if(!frames&&tick>=range.end){el.pause();setTime(range.end)}else setTime(tick)}};
  const thumbs=positions.length?Array.from({length:12},(_,i)=>positions[Math.round(i*(positions.length-1)/11)]):[];
  return <div className="time-media-editor">
    <div className={`media-time-preview ${video?'':'is-audio'}`}>
      {video?<video ref={el=>{player.current=el}} src={assetContentUrl(asset.projectId,asset.id)} playsInline preload="auto" {...events}/>:
        <><AudioWaveform asset={asset} progress={time/total}/><audio ref={el=>{player.current=el}} src={assetContentUrl(asset.projectId,asset.id)} preload="auto" {...events}/></>}
    </div>
    <div className="media-edit-controls media-time-controls" role="group" aria-label={frames?'取帧控制':'裁剪控制'}>
      <div ref={bar} className="media-time-track" aria-label={frames?'取帧时间轴':'裁剪时间轴'}
        onPointerDown={e=>start(e,'seek')} onPointerMove={move} onPointerUp={()=>{drag.current=null}} onPointerCancel={()=>{drag.current=null}}>
        {video?<div className="media-time-filmstrip">{thumbs.map((t,i)=><img key={i} src={frameUrl(t)} draggable={false} alt=""/>)}</div>:<AudioWaveform asset={asset} progress={time/total}/>}
        {!frames&&<><div className="media-time-shade shade-left" style={{width:`${range.start/total*100}%`}}/>
          <div className="media-time-shade shade-right" style={{width:`${(total-range.end)/total*100}%`}}/>
          <div className="media-time-selection" data-start={range.start} data-end={range.end} style={{left:`${range.start/total*100}%`,width:`${(range.end-range.start)/total*100}%`}}
            onPointerDown={e=>start(e,'move')}>
            <button className="media-time-handle start" aria-label="裁剪起点" disabled={busy} onPointerDown={e=>start(e,'start')}
              onKeyDown={e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();const next={...range,start:bound(range.start+(e.key==='ArrowLeft'?-100000:100000),0,range.end-TICKS)};setRange(next);seek(next.start)}}}/>
            <span className="media-selected-duration">{((range.end-range.start)/TICKS).toFixed(2)}s</span>
            <button className="media-time-handle end" aria-label="裁剪终点" disabled={busy} onPointerDown={e=>start(e,'end')}
              onKeyDown={e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();const next={...range,end:bound(range.end+(e.key==='ArrowLeft'?-100000:100000),range.start+TICKS,total)};setRange(next);seek(next.start)}}}/>
          </div></>}
        <div className="media-time-playhead" style={{left:`${clamp(time/total*100,0,100)}%`}}/>
      </div>
      <div className="media-time-footer"><button aria-label={playing?'暂停编辑预览':'播放编辑预览'} disabled={busy||!ready||video&&!positions.length} onClick={()=>void play()}><Icon name={playing?'pause':'play'}/></button>
        <span className="media-time-clock" data-time={time}>{clock(time/TICKS)} / {clock(total/TICKS)}</span>
        <div className="media-frame-list">{entries.map((e,i)=><div key={e.id} className="media-frame-entry" title={`${i+1} · ${clock(e.tick/TICKS)}`} data-tick={e.tick}>
          <img src={e.url} alt={`待提取帧 ${i+1}`}/><span>{i+1}</span><button disabled={busy} aria-label={`移除帧 ${i+1}`} onClick={()=>{URL.revokeObjectURL(e.url);urls.current.delete(e.url);setEntries(old=>old.filter(v=>v.id!==e.id))}}>×</button>
        </div>)}</div>
        {frames&&<div className="media-frame-actions">{(['first','last','current'] as const).map((which,i)=><button key={which}
          disabled={busy||!ready||capturing||entries.length>=CAPTURE_FRAME_LIMIT||!positions.length} onClick={()=>void capture(which)}>{['首帧','尾帧','当前帧'][i]}</button>)}</div>}
        <button className="media-edit-confirm" disabled={busy||capturing||!ready||video&&!positions.length||(!frames&&range.end-range.start<TICKS)||frames&&!entries.length}
          onClick={()=>submit(checked<ProjectMediaEditOperation>('ProjectMediaEditOperation',frames?{key:'video.extract_frames',positions:entries.map(e=>e.tick),ticksPerSecond:TICKS}:{key:'media.trim',sourceIn:range.start,sourceOut:range.end,ticksPerSecond:TICKS}))}>{busy?'处理中…':frames?'确定':'确认'}</button>
      </div>
      {error&&<p role="alert" className="media-edit-error">{error}</p>}
    </div>
  </div>;
}
