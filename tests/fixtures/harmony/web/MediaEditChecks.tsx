import {useEffect,useRef,useState} from 'react';
import type {ProjectAsset} from '@opendirector/contracts';
import {sessionFetch} from '../../../../apps/web/src/client/local';
import {PreviewMedia} from './ObservedPlayers';
type Item={key:string;name:string;role:string;kind:string;nodeId:string;assetId:string;resultVersionId:string};
type Check={name:string;status:string;detail:unknown;elapsedMs:number};
type State={report:null|{requestId:string;status:string;passed:boolean;checks:Check[];activity?:{check:string;phase:string};formalMediaEditJobs?:number;error?:string};fixture:null|{projectId:string;items:Item[];status:string};jobs:{job:{id:string;status:string;phase:string};adoptions:unknown[]}[]};
const route='/api/v1/validation/media-4b';
const titles:Record<string,string>={'bundle-integrity':'随包媒体完整性','preview-edit-filters':'预览与编辑滤镜','formal-source-imports':'正式素材准备','thumbnails-waveforms-real-frames':'缩略图、波形与实际帧','image-png':'PNG 旋转／翻转／裁剪','image-jpg':'JPEG 方向与裁剪','image-webp':'WebP 透明度与裁剪','trim-wav':'WAV 裁剪','trim-wav24':'24 位 WAV 精确裁剪','trim-wavfloat':'浮点 WAV 精确裁剪','trim-flac':'FLAC 裁剪','trim-mp3':'MP3 裁剪','trim-vorbis':'Vorbis 裁剪','trim-opus':'Opus 裁剪','trim-mp4':'有声 MP4 裁剪','trim-webm':'有声 WebM 裁剪','video-vfr':'变帧率与旋转方向','video-sar':'非方形像素显示比例','video-offset':'非零时钟与音画偏移','ordered-frame-batch':'按顺序批量取帧','no-change-and-rejections':'无变化与无效输入拒绝','queued':'排队取消','cancel_child':'运行取消与子进程回收','failed_encode':'处理失败保留原件','hold_result':'节点变化时保留成果','partial_output':'中断取帧与原任务恢复','formal-receipts-and-artifacts':'正式版本、成果与原回执'};
function itemName(item:Item){
 if(item.key.startsWith('fault-source-'))return `${titles[item.key.slice('fault-source-'.length)]??'受控检查'}原件 · ${item.name}`;
 if(item.role==='original')return `原件 · ${item.name}`;
 const key=item.key.split('/')[0];const title=key.startsWith('edit-')?titles['image-'+key.slice(5)]??titles['video-'+key.slice(5)]:key.startsWith('fault-')?titles[key.slice(6)]:key==='extract-frames'?'按顺序批量取帧':titles[key];
 return `结果 · ${title??item.name} · ${Number(item.key.split('/')[1]??0)+1}`;
}
const statuses:Record<string,string>={running:'进行中',finished:'检查完成',failed:'检查失败',interrupted:'中断待继续',stopped:'已停止',queued:'排队中',succeeded:'成功',cancelled:'已取消',passed:'通过'};
async function api(path:string,value?:unknown){const r=await sessionFetch(path,value?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(value)}:{});const data=await r.json();if(!r.ok)throw Error(data.message??r.statusText);return data}
export function MediaEditChecks(){
 const [state,setState]=useState<State>({report:null,fixture:null,jobs:[]}),[assets,setAssets]=useState<ProjectAsset[]>([]),[selected,setSelected]=useState(''),[mounted,setMounted]=useState(true),[message,setMessage]=useState('正在读取 4B 检查记录'),[busy,setBusy]=useState(false),[copied,setCopied]=useState(''),[positions,setPositions]=useState<number[]>([]),[frame,setFrame]=useState(0);
 const observations=useRef<unknown[]>([]),loaded=useRef(''),sequence=useRef(0);
 function log(value:unknown){observations.current.push({at:new Date().toISOString(),value});if(observations.current.length>500)observations.current.shift()}
 async function refresh(){const value:State=await api(route);setState(value);const stamp=JSON.stringify(value.fixture?.items??[]);
  if(value.fixture&&stamp!==loaded.current){const snap=await api('/api/v1/query',{contractVersion:1,projectId:value.fixture.projectId,query:'project.snapshot',payload:{}});setAssets(snap.state.assets);loaded.current=stamp}return value}
 useEffect(()=>{let active=true;void refresh().then(()=>{if(active)setMessage('点击运行检查，完成后对照原件与编辑结果')}).catch(e=>{if(active)setMessage(String(e))});const timer=setInterval(()=>void refresh().catch(e=>setMessage(String(e))),2000);return()=>{active=false;clearInterval(timer)}},[]);
 const item=state.fixture?.items.find(i=>i.key===selected)??state.fixture?.items[0],asset=assets.find(a=>a.id===item?.assetId),pid=state.fixture?.projectId;
 useEffect(()=>{const current=++sequence.current;setPositions([]);setFrame(0);if(asset?.kind!=='video'||!pid)return;
  void api(`/api/v1/projects/${pid}/assets/${asset.id}/video-frames`).then(v=>{if(current===sequence.current){setPositions(v.positions);log({event:'real-frame-timing',assetId:asset.id,frames:v.positions.length})}}).catch(e=>{if(current===sequence.current)setMessage(String(e))});return()=>{sequence.current++};},[pid,asset?.id]);
 async function action(mode:'start'|'stop'|'resume'){setBusy(true);try{
  let id=state.report?.requestId;
  if(mode==='start'){id=sessionStorage.getItem('media4b-edit-request')??crypto.randomUUID();sessionStorage.setItem('media4b-edit-request',id)}
  await api(route+'/'+mode,{contractVersion:1,requestId:id});if(mode==='start')sessionStorage.removeItem('media4b-edit-request');await refresh();
  setMessage(mode==='stop'?'已请求停止本轮检查及其未完成编辑任务，已有成果保留':mode==='resume'?'正在核对原结果并继续检查；已成功编辑不会重复处理':'检查已提交，受控异常只作用于本次验收项目');log({event:mode,requestId:id})
 }catch(e){setMessage(String(e))}finally{setBusy(false)}}
 function evidence(event:React.SyntheticEvent){const target=event.target;if(target instanceof HTMLMediaElement)log({event:event.type,assetId:asset?.id,time:target.currentTime,paused:target.paused,readyState:target.readyState,error:target.error?{code:target.error.code,message:target.error.message}:null});else if(target instanceof HTMLImageElement)log({event:event.type,assetId:asset?.id,width:target.naturalWidth,height:target.naturalHeight})}
 async function copy(){const latest=await refresh();const text=JSON.stringify({stage:'4B',scope:'browser-observation-formal-media-edits',observedAt:new Date().toISOString(),userAgent:navigator.userAgent,userAcceptancePending:true,backend:latest,observations:observations.current,liveModelRequests:0,formalRenderJobs:0},null,2);setCopied(text);try{await navigator.clipboard.writeText(text);setMessage('4B 验收记录已复制')}catch{setMessage('请复制下方记录')}}
 return <section aria-label="4B 正式媒体编辑"><h2>4B · 媒体读取与正式编辑</h2><p>检查预览、图片变换、音视频裁剪、批量取帧和任务恢复。原件、编辑结果、任务与版本均保留在独立验收项目中。</p>
 <nav><button disabled={busy||state.report?.status==='running'} onClick={()=>void action('start')}>运行 4B 检查</button><button disabled={busy||state.report?.status!=='running'} onClick={()=>void action('stop')}>停止 4B 检查</button>{(state.report?.status==='interrupted'||state.report?.status==='failed')&&<button disabled={busy} onClick={()=>void action('resume')}>{state.report?.status==='failed'?'复核并继续原 4B 检查':'继续原 4B 检查'}</button>}<button onClick={()=>void copy().catch(e=>setMessage(String(e)))}>复制 4B 记录</button></nav>
 <p role="status">{message}</p><p data-testid="edit-check-state">正式媒体编辑：{statuses[state.report?.status??'']??'未运行'} · {state.report?.passed?'自动检查通过':'待验收'}</p>
 {state.report?.status==='running'&&state.report.activity&&<p>当前：{titles[state.report.activity.check]??state.report.activity.check}</p>}
 {state.report?.error&&<p className="check-error">{state.report.error}</p>}
 {state.report&&<details><summary>检查结果：{state.report.checks.filter(c=>c.status==='passed').length} 项通过</summary><ul>{state.report.checks.map(c=><li key={c.name}>{titles[c.name]??c.name} · {statuses[c.status]??c.status} · {c.elapsedMs} ms{c.status!=='passed'&&<pre>{JSON.stringify(c.detail,null,2)}</pre>}</li>)}</ul></details>}
 {asset&&item&&pid&&<><nav><label>对照素材<select aria-label="4B 对照素材" value={item.key} onChange={e=>{setSelected(e.target.value);setMounted(true)}}>{state.fixture!.items.map(i=><option key={i.key} value={i.key}>{itemName(i)}</option>)}</select></label><button onClick={()=>setMounted(!mounted)}>{mounted?'关闭编辑预览':'重新打开编辑预览'}</button></nav>
 <div className="single codec-preview" data-testid="edit-preview" onPlayCapture={evidence} onPauseCapture={evidence} onSeekedCapture={evidence} onLoadedMetadataCapture={evidence} onEndedCapture={evidence} onErrorCapture={evidence} onLoadCapture={evidence}>{mounted&&<PreviewMedia key={item.key} asset={asset} nodeId={item.nodeId} id={'4b-edit:'+item.key} onFailure={failed=>{if(failed)setMessage('素材预览失败，请保留检查记录')}}/>}</div>
 {asset.kind!=='audio'&&<details><summary>正式素材缩略图</summary><img className="derived-image" alt="4B 素材缩略图" src={`/api/v1/projects/${pid}/assets/${asset.id}/thumbnail`} onLoad={evidence} onError={()=>{log({event:'thumbnail-error',assetId:asset.id});setMessage('缩略图读取失败')}}/></details>}
 {positions.length>0&&<div className="frame-preview"><p>实际帧预览 · 第 {frame+1} / {positions.length} 帧</p><nav><button disabled={frame===0} onClick={()=>setFrame(0)}>首帧</button><input aria-label="4B 实际帧" type="range" min="0" max={positions.length-1} value={frame} onChange={e=>setFrame(Number(e.target.value))}/><button disabled={frame===positions.length-1} onClick={()=>setFrame(positions.length-1)}>末帧</button></nav><img className="derived-image" alt="4B 实际帧预览" src={`/api/v1/projects/${pid}/assets/${asset.id}/frame?tick=${positions[frame]}`} onLoad={evidence} onError={()=>{log({event:'frame-error',assetId:asset.id});setMessage('实际帧预览失败')}}/></div>}
 <p>请对照图片方向、裁剪范围与透明度，试听音频和有声视频，检查暂停、定位、重播及关闭预览后停止。受控取消和失败任务属于预期检查，需以检查结论判断。</p></>}
 {state.jobs.length>0&&<details><summary>本轮正式媒体任务：{state.jobs.length} 项</summary><ul>{state.jobs.map(({job})=><li key={job.id}>{job.id.slice(0,8)} · {statuses[job.status]??job.status} · {job.phase}</li>)}</ul></details>}
 {copied&&<textarea aria-label="4B 正式编辑验收记录" readOnly value={copied}/>}</section>
}
