import {useEffect,useRef,useState} from 'react';
import type {ProjectAsset} from '@opendirector/contracts';
import {sessionFetch} from '../../../../apps/web/src/client/local';
import {PreviewMedia} from './ObservedPlayers';
type Item={name:string;nodeId:string;assetId:string|null;status:string};
type State={report:null|{requestId:string;status:string;passed:boolean;checks:unknown[];activity?:{check:string;phase:string;file?:string|null}};fixture:null|{projectId:string;items:Item[];status:string}};
async function api(path:string,value?:unknown){const r=await sessionFetch(path,value?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(value)}:{});const data=await r.json();if(!r.ok)throw Error(data.message??r.statusText);return data}
const route='/api/v1/validation/media-4b-codecs';
export function CodecChecks(){
 const [state,setState]=useState<State>({report:null,fixture:null}),[assets,setAssets]=useState<ProjectAsset[]>([]),[selected,setSelected]=useState(''),[message,setMessage]=useState('正在读取编码器检查记录'),[busy,setBusy]=useState(false),[copied,setCopied]=useState(''),[mounted,setMounted]=useState(true);
 const observations=useRef<unknown[]>([]);
 const loaded=useRef('');
 async function refresh(){const value:State=await api(route);setState(value);const stamp=JSON.stringify(value.fixture?.items??[]);
  if(value.fixture&&stamp!==loaded.current){const snap=await api('/api/v1/query',{contractVersion:1,projectId:value.fixture.projectId,query:'project.snapshot',payload:{}});setAssets(snap.state.assets);loaded.current=stamp}return value}
 useEffect(()=>{let active=true;void refresh().then(()=>{if(active)setMessage('先运行专项检查，再逐项播放原文件与编辑结果')}).catch(e=>{if(active)setMessage(String(e))});const timer=setInterval(()=>void refresh().catch(e=>setMessage(String(e))),2000);return()=>{active=false;clearInterval(timer)}},[]);
 async function action(stop=false){setBusy(true);try{
  if(stop)await api(route+'/stop',{contractVersion:1,requestId:state.report!.requestId});
  else {let id=sessionStorage.getItem('media4b-codecs-request');if(!id){id=crypto.randomUUID();sessionStorage.setItem('media4b-codecs-request',id)}await api(route+'/start',{contractVersion:1,requestId:id});sessionStorage.removeItem('media4b-codecs-request')}
  await refresh();setMessage(stop?'已请求停止；已导入素材保留':'检查已提交；每次主动运行会保留一个独立验证项目')
 }catch(e){setMessage(String(e))}finally{setBusy(false)}}
 function evidence(event:React.SyntheticEvent){const target=event.target;if(target instanceof HTMLMediaElement){observations.current.push({at:new Date().toISOString(),assetId:target.closest('[data-asset-id]')?.getAttribute('data-asset-id'),event:event.type,time:target.currentTime,duration:Number.isFinite(target.duration)?target.duration:null,paused:target.paused,readyState:target.readyState,error:target.error?{code:target.error.code,message:target.error.message}:null})}else if(target instanceof HTMLImageElement){observations.current.push({at:new Date().toISOString(),event:event.type,assetId:target.closest('[data-asset-id]')?.getAttribute('data-asset-id'),width:target.naturalWidth,height:target.naturalHeight})}if(observations.current.length>500)observations.current.shift()}
 const asset=assets.find(a=>a.id===selected)??assets[0];const item=state.fixture?.items.find(i=>i.assetId===asset?.id);
 async function copy(){const data=JSON.stringify({stage:'4B-codecs',scope:'browser-observation-not-full-4B',observedAt:new Date().toISOString(),userAgent:navigator.userAgent,userAcceptancePending:true,backend:state,observations:observations.current,liveModelRequests:0},null,2);setCopied(data);try{await navigator.clipboard.writeText(data);setMessage('编码器专项记录已复制')}catch{setMessage('请从下方文本框复制编码器专项记录')}}
 return <section aria-label="4B 编码器专项"><h2>4B · 编码器专项检查</h2><p>检查五类编码库、透明图片、音频定位、视频内嵌声音及 VP9 短样本性能。此项通过后再继续完整媒体编辑与 Job 验收。</p>
 <nav><button disabled={busy||state.report?.status==='running'} onClick={()=>void action()}>运行编码器专项</button><button disabled={busy||state.report?.status!=='running'} onClick={()=>void action(true)}>停止编码器专项</button><button onClick={()=>void copy()}>复制编码器记录</button></nav>
 <p role="status">{message}</p>{state.report?.status==='running'&&state.report.activity&&<p>当前步骤：{state.report.activity.check} · {state.report.activity.phase}{state.report.activity.file?' · '+state.report.activity.file:''}</p>}<details open={state.report?.status==='failed'}><summary>编码器专项：{state.report?.status??'未运行'} · {state.report?.passed?'自动检查通过':'尚未通过'}</summary><pre>{JSON.stringify(state.report,null,2)}</pre></details>
 {assets.length>0&&<><nav><label>专项素材<select aria-label="编码器专项素材" value={asset?.id??''} onChange={e=>{setSelected(e.target.value);setMounted(true)}}>{assets.map(a=><option key={a.id} value={a.id}>{a.name}</option>)}</select></label><button onClick={()=>setMounted(!mounted)}>{mounted?'关闭专项预览':'重新打开专项预览'}</button></nav>
 <div className="single codec-preview" data-testid="codec-preview" data-asset-id={asset?.id} onPlayCapture={evidence} onPauseCapture={evidence} onSeekedCapture={evidence} onLoadedMetadataCapture={evidence} onEndedCapture={evidence} onErrorCapture={evidence} onLoadCapture={evidence}>{mounted&&asset&&item&&<PreviewMedia key={asset.id} asset={asset} id={'4b-codecs:'+asset.id} nodeId={item.nodeId} onFailure={failed=>{if(failed)setMessage('专项素材预览失败；请复制记录，勿将后端编码通过视为播放通过')}}/>}</div>
 <p>请点击播放试听三类音频、原始及编辑后的 MP4／WebM，核对闪光与提示音、暂停／定位／重播；WebP 应保留透明区域。720p／1080p 只有一秒，用于初步性能观察。实际听感与设备可用性仍需确认。</p></>}
 {copied&&<textarea aria-label="4B 编码器验收记录" readOnly value={copied}/>}</section>
}
