import {useEffect,useMemo,useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import type {CanvasTimelinePlan,ProjectAsset} from '@opendirector/contracts';
import {sessionFetch,assetContentUrl} from '../../../../apps/web/src/client/local';
import {PreviewMedia,PlaybackContext,PreviewCoordinator} from './ObservedPlayers';
import {TimelinePlayer,type TimelinePlaybackEvidence,type TimelinePlayerHandle} from './ObservedPlayers';
import {NotificationProvider} from '../../../../apps/web/src/notifications/Notifications';
import {NotificationCenter} from '../../../../apps/web/src/notifications/store';
import {TICKS} from '../../../../apps/web/src/workbench/timelinePlayback';
import '../../../../apps/web/src/workbench/timeline.css';
import '../../../../apps/web/src/workbench/node-content.css';
import './style.css';
import {CodecChecks} from './CodecChecks';
import {MediaEditChecks} from './MediaEditChecks';
import {TimelineChecks} from './TimelineChecks';
import {PlaybackChecks} from './PlaybackChecks';
type Fixture={projectId:string;items:{name:string;kind:string;nodeId:string;assetId:string}[];status?:string};
type State={report:null|{requestId:string;status:string;passed:boolean;checks:unknown[]};fixture:Fixture|null};
const coordinator=new PreviewCoordinator(),center=new NotificationCenter();
async function api(path:string,value?:unknown){const r=await sessionFetch(path,value?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(value)}:{});const v=await r.json();if(!r.ok)throw Error(v.message??r.statusText);return v}
function App(){
 const [panel,setPanel]=useState<'playback'|'timeline'|'edits'|'foundation'|'codecs'>('playback');
 const [state,setState]=useState<State>({report:null,fixture:null}),[assets,setAssets]=useState<ProjectAsset[]>([]),[message,setMessage]=useState('正在读取检查状态'),[busy,setBusy]=useState(false),[mounted,setMounted]=useState(true),[selected,setSelected]=useState(''),[mode,setMode]=useState<'timeline'|'single'>('timeline');
 const [volumes,setVolumes]=useState([.6,.6]),[muted,setMuted]=useState([false,false]),[last,setLast]=useState<TimelinePlaybackEvidence|null>(null),[copied,setCopied]=useState('');
 const samples=useRef<unknown[]>([]),player=useRef<TimelinePlayerHandle|null>(null),[graphSeen,setGraphSeen]=useState<string[]>([]),[errors,setErrors]=useState<string[]>([]);
 function log(value:unknown){samples.current.push({at:Date.now(),value});if(samples.current.length>1200)samples.current.shift()}
 async function refresh(){const v:State=await api('/api/v1/validation/media-4a');setState(v);if(v.fixture&&v.fixture.status!=='preparing'){
  const snap=await api('/api/v1/query',{contractVersion:1,projectId:v.fixture.projectId,query:'project.snapshot',payload:{}});setAssets(snap.state.assets);
 }return v}
 useEffect(()=>{if(panel!=='foundation')return;void refresh().then(()=>setMessage('就绪；点击运行检查，或准备素材后播放')).catch(e=>setMessage(String(e)));const t=setInterval(()=>void refresh().catch(e=>setMessage(String(e))),2000);const unsub=center.subscribe(()=>{const items=center.getState();if(items.length){setMessage(items[items.length-1].message);log({notification:items[items.length-1].message})}});
 const visibility=()=>log({event:'visibility',hidden:document.hidden});document.addEventListener('visibilitychange',visibility);
 return()=>{clearInterval(t);unsub();document.removeEventListener('visibilitychange',visibility);coordinator.pauseAll()};},[panel]);
 async function action(fn:()=>Promise<unknown>){setBusy(true);try{await fn();await refresh();setMessage('操作已完成')}catch(e){setMessage(String(e));log({error:String(e)})}finally{setBusy(false)}}
 async function start(){let id=sessionStorage.getItem('media4a-request');if(!id){id=crypto.randomUUID();sessionStorage.setItem('media4a-request',id)}await api('/api/v1/validation/media-4a/start',{contractVersion:1,requestId:id});sessionStorage.removeItem('media4a-request')}
 const fixture=state.fixture,plan=useMemo<CanvasTimelinePlan|null>(()=>{if(!fixture||fixture.status==='preparing')return null;const item=(name:string)=>fixture.items.find(i=>i.name===name)!;if(fixture.items.length!==5)return null;
  const row=(name:string,start:number,end:number,sourceEnd:number)=>({clipId:item(name).nodeId,assetId:item(name).assetId,start:start*TICKS,end:end*TICKS,sourceIn:0,sourceOut:sourceEnd*TICKS,volume:volumes[name==='bgm.wav'?0:1],muted:muted[name==='bgm.wav'?0:1],available:true,native:false});
  return {version:'4A-controlled-fixture',ticksPerSecond:TICKS,output:{width:640,height:360,frameRate:{numerator:30,denominator:1},audioSampleRate:48000,backgroundColor:'#000000'},duration:12*TICKS,visualEnd:12*TICKS,
   visual:[{clipId:item('clip-a.mp4').nodeId,kind:'video',assetId:item('clip-a.mp4').assetId,start:0,end:4*TICKS,sourceIn:0,sourceOut:4*TICKS,available:true},{clipId:item('image.png').nodeId,kind:'image',assetId:item('image.png').assetId,start:4*TICKS,end:6*TICKS,available:true},{clipId:item('clip-b.mp4').nodeId,kind:'video',assetId:item('clip-b.mp4').assetId,start:6*TICKS,end:12*TICKS,sourceIn:0,sourceOut:6*TICKS,available:true}],
   audio:[row('bgm.wav',0,12,12),row('voice.wav',2,10,8)],subtitles:[],fingerprint:fixture.projectId,issues:[]};
 },[fixture?.projectId,volumes,muted]);
 function evidence(v:TimelinePlaybackEvidence){setLast(v);log(v);const keys=v.media.filter(m=>m.graphConnected).map(m=>m.key);setGraphSeen(old=>[...new Set([...old,...keys])]);const es=v.media.flatMap(m=>m.graphError?[m.graphError]:[]);if(es.length)setErrors(old=>[...new Set([...old,...es])])}
 const asset=assets.find(a=>a.id===selected)??assets.find(a=>a.kind==='video');
 async function copy(){const report={stage:'4A',scope:'browser-observation',observedAt:new Date().toISOString(),userAgent:navigator.userAgent,userAcceptancePending:true,backend:state,graphSeen,graphErrors:errors,samples:samples.current,liveModelRequests:0};const text=JSON.stringify(report,null,2);setCopied(text);try{await navigator.clipboard.writeText(text);setMessage('验收记录已复制')}catch{setMessage('请从下方文本框复制验收记录')}}
 return <main><header><h1>4A～4D · 媒体与播放交付验证</h1><a href="/project-check">返回项目检查</a></header>
 <nav aria-label="媒体检查分段"><button aria-pressed={panel==='playback'} onClick={()=>{coordinator.pauseAll();setPanel('playback')}}>4D 播放与交付</button><button aria-pressed={panel==='timeline'} onClick={()=>{coordinator.pauseAll();setPanel('timeline')}}>4C 时间线合成</button><button aria-pressed={panel==='edits'} onClick={()=>{coordinator.pauseAll();setPanel('edits')}}>4B 正式媒体编辑</button><button aria-pressed={panel==='codecs'} onClick={()=>{coordinator.pauseAll();setPanel('codecs')}}>已通过的编码器专项</button><button aria-pressed={panel==='foundation'} onClick={()=>{coordinator.pauseAll();setPanel('foundation')}}>已通过的 4A 播放</button></nav>
 {panel==='foundation'&&<><p>优先使用现有网页播放器；素材为程序生成的画面与两路提示音。实际听感与同步结果需要真机确认。</p>
 <nav><button disabled={busy||state.report?.status==='running'} onClick={()=>void action(start)}>运行工具检查</button><button disabled={state.report?.status!=='running'} onClick={()=>void action(()=>api('/api/v1/validation/media-4a/stop',{contractVersion:1,requestId:state.report!.requestId}))}>停止检查</button><button disabled={busy} onClick={()=>void action(()=>api('/api/v1/validation/media-4a/fixture',{contractVersion:1}))}>准备／读取受控素材</button><button onClick={()=>void copy()}>复制验收记录</button></nav>
 <p role="status">{message}</p><details><summary>工具检查：{state.report?.status??'未运行'} · {state.report?.passed?'自动检查通过':'尚未通过'}</summary><pre>{JSON.stringify(state.report,null,2)}</pre></details>
 {plan&&fixture&&<section><nav><button onClick={()=>{coordinator.pauseAll();setMode('single')}}>单素材预览</button><button onClick={()=>{coordinator.pauseAll();setMode('timeline')}}>多轨时间线</button><button onClick={()=>{player.current?.pause();coordinator.pauseAll();setMounted(!mounted);log({event:mounted?'unmount':'remount'})}}>{mounted?'关闭预览':'重新打开预览'}</button></nav>
 {mode==='single'&&<select value={asset?.id??''} onChange={e=>setSelected(e.target.value)}>{assets.filter(a=>a.kind!=='text').map(a=><option key={a.id} value={a.id}>{a.name}</option>)}</select>}
 <div className="player" data-testid="media-fixture-player">{mounted&&(mode==='timeline'?<TimelinePlayer ref={player} projectId={fixture.projectId} nodeId={fixture.items[0].nodeId} plan={plan} onDiagnostics={evidence} onTransport={(event,tick)=>log({event,tick})}/>:asset&&<div className="single"><PreviewMedia asset={asset} id={'4a:'+asset.id} nodeId={fixture.items.find(i=>i.assetId===asset.id)!.nodeId} onFailure={failed=>{if(failed)setMessage('单素材预览失败')}}/></div>)}</div>
 {mode==='timeline'&&<><nav>{[0,1].map(i=><label key={i}>{i===0?'BGM 提示音':'旁白占位提示音'}<input aria-label={i===0?'BGM 音量':'旁白音量'} type="range" min="0" max="1" step=".1" value={volumes[i]} onChange={e=>{const next=[...volumes];next[i]=Number(e.target.value);setVolumes(next);log({volume:next})}}/><input aria-label={i===0?'BGM 静音':'旁白静音'} type="checkbox" checked={muted[i]} onChange={e=>{const next=[...muted];next[i]=e.target.checked;setMuted(next);log({muted:next})}}/>静音</label>)}</nav>
 <p>已观察到音频图连接：{graphSeen.length}；建图错误：{errors.length}。连接成功不代表实际声音和同步已验收。</p><details><summary>当前时间与音频图状态</summary><pre>{JSON.stringify(last,null,2)}</pre></details></>}
 <p>时间线：视频 A 0–4 秒 → 图片 4–6 秒 → 视频 B 6–12 秒；低音提示 0–12 秒，高音提示 2–10 秒。请试听两路、分别调音量／静音，并检查暂停、定位、重播及关闭预览后声音停止。</p></section>}
 {copied&&<textarea aria-label="4A 验收记录" readOnly value={copied}/>}</>}
 {panel==='playback'&&<PlaybackChecks/>}{panel==='timeline'&&<TimelineChecks/>}{panel==='codecs'&&<CodecChecks/>}{panel==='edits'&&<MediaEditChecks/>}</main>
}
createRoot(document.getElementById('root')!).render(<NotificationProvider center={center}><PlaybackContext.Provider value={coordinator}><App/></PlaybackContext.Provider></NotificationProvider>);
