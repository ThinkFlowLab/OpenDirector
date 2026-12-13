import {useEffect,useRef,useState} from 'react';
import {assetContentUrl} from '../../../../apps/web/src/client/local';
type Format='mp4'|'webm';
type Mode='video'|'audio'|'parallel'|'reference';
function DiagnosticMedia({projectId,assetId,format,kind,reference=false,muted=false,onObserve}:{projectId:string;assetId:string;format:Format;kind:'video'|'audio';reference?:boolean;muted?:boolean;onObserve:(event:Record<string,unknown>)=>void}){
 const ref=useRef<HTMLMediaElement|null>(null),[id]=useState(()=>crypto.randomUUID());
 const src=(reference?'/api/v1/validation/media-4d/audio-reference/'+format:assetContentUrl(projectId,assetId))+'?playback='+id;
 const latest=useRef(onObserve);latest.current=onObserve;
 useEffect(()=>{const media=ref.current;if(!media)return;
  const observe=(event:Event)=>latest.current({event:'native-audio-diagnostic',mediaEvent:event.type,elementId:id,kind,format,reference,sourceUrl:src,time:media.currentTime,paused:media.paused,readyState:media.readyState,networkState:media.networkState,error:media.error?{code:media.error.code,message:media.error.message}:null});
  const events=['loadedmetadata','canplay','playing','waiting','seeked','ended','error'];for(const event of events)media.addEventListener(event,observe);
  const hidden=(event:Event)=>{if(event.type==='pagehide'||event.type==='visibilitychange'&&document.hidden||event.type==='opendirector-visibility'&&(event as CustomEvent).detail?.hidden)media.pause()};
  document.addEventListener('visibilitychange',hidden);window.addEventListener('opendirector-visibility',hidden);window.addEventListener('pagehide',hidden);
  return()=>{for(const event of events)media.removeEventListener(event,observe);media.pause();media.removeAttribute('src');media.load();document.removeEventListener('visibilitychange',hidden);window.removeEventListener('opendirector-visibility',hidden);window.removeEventListener('pagehide',hidden);latest.current({event:'native-audio-diagnostic-disposed',elementId:id,kind,format,reference,paused:media.paused,sourceRemoved:!media.getAttribute('src')})};
 },[id,src,kind,format,reference]);
 return kind==='video'?<video ref={el=>{ref.current=el}} controls playsInline preload="auto" muted={muted} src={src} data-element-id={id} style={{maxWidth:'100%',maxHeight:240}}/>:<audio ref={el=>{ref.current=el}} controls preload="auto" src={src} data-element-id={id}/>;
}
export function NativeAudioDiagnostics({projectId,mp4,webm,onObserve}:{projectId:string;mp4:string;webm:string;onObserve:(event:Record<string,unknown>)=>void}){
 const [format,setFormat]=useState<Format>('mp4'),[mode,setMode]=useState<Mode>('video');
 function change(nextFormat:Format,nextMode:Mode){setFormat(nextFormat);setMode(nextMode);onObserve({event:'native-audio-case',format:nextFormat,case:nextMode})}
 const assetId=format==='mp4'?mp4:webm;
 return <section aria-label="原声路径对照"><h3>原声路径对照</h3><p>正式预览已关闭。请逐项手动播放并试听，切换项目会释放上一组媒体；结果随 4D 摘要保存。纯音频参考保留同一来源的音频压缩包，未重新编码，不写入原项目。</p>
 <label>来源<select aria-label="原声对照来源" value={format} onChange={e=>change(e.target.value as Format,mode)}><option value="mp4">MP4／AAC</option><option value="webm">WebM／Opus</option></select></label>
 <label>路径<select aria-label="原声对照路径" value={mode} onChange={e=>change(format,e.target.value as Mode)}><option value="video">仅视频（含原声）</option><option value="audio">仅原声（视频容器）</option><option value="parallel">画面＋独立原声</option><option value="reference">仅纯音频参考</option></select></label>
 <div key={format+':'+mode}>
 {(mode==='video'||mode==='parallel')&&<DiagnosticMedia projectId={projectId} assetId={assetId} format={format} kind="video" muted={mode==='parallel'} onObserve={onObserve}/>}
 {(mode!=='video')&&<DiagnosticMedia projectId={projectId} assetId={assetId} format={format} kind="audio" reference={mode==='reference'} onObserve={onObserve}/>}
 </div><p>并行路径的画面默认静音，请分别启动两个控件，避免把两个来源的声音叠加。浏览器加载成功仍需实际试听确认。</p></section>;
}
