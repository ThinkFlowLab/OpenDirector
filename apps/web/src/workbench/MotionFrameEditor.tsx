import {useContext,useEffect,useRef,useState,type PointerEvent} from 'react';
import type {MotionCompiledProgram} from '@opendirector/contracts';
import {Dialog} from '../ui/Dialog';
import {Icon} from '../ui/Icon';
import {createMotionPainter} from '../motion/renderer';
import {loadMotionResources} from '../motion/resources';
import {MotionPreviewPlayback} from '../motion/previewPlayback';
import {PlaybackContext} from './previewPlayback';
import {FRAME,TICKS} from './motionEditorModel';
import {CAPTURE_FRAME_LIMIT} from './mediaEditGeometry';
import './media-editor.css';
import './motion-frame-editor.css';

const clock=(t:number)=>`${String(Math.floor(t/60)).padStart(2,'0')}:${(t%60).toFixed(2).padStart(5,'0')}`;
type Entry={id:string;frame:number;url:string};
export function MotionFrameEditor({projectId,nodeId,program,initialFrame,busy,error,onClose,onConfirm}:{projectId:string;nodeId:string;program:MotionCompiledProgram;initialFrame:number;busy:boolean;error:string;onClose:()=>void;onConfirm:(frames:number[])=>void}){
  const root=useRef<HTMLDivElement>(null),preview=useRef<HTMLDivElement>(null),canvas=useRef<HTMLCanvasElement>(null),bar=useRef<HTMLDivElement>(null);
  const painter=useRef<ReturnType<typeof createMotionPainter>|null>(null),position=useRef(initialFrame),raf=useRef(0),drag=useRef<number|null>(null);
  const coordinator=useContext(PlaybackContext),id='motion-capture:'+nodeId;
  const [frame,setFrame]=useState(initialFrame),[playing,setPlaying]=useState(false),[ready,setReady]=useState(false),[failure,setFailure]=useState('');
  const [thumbs,setThumbs]=useState<string[]>([]),[entries,setEntries]=useState<Entry[]>([]),[fit,setFit]=useState({width:640,height:360});
  const [media]=useState(()=>new MotionPreviewPlayback(()=>{cancelAnimationFrame(raf.current);setPlaying(false)}));
  const total=program.scene.duration/TICKS,last=program.scene.duration/FRAME-1;
  const scale=Math.min(1,1280/Math.max(program.scene.width,program.scene.height));
  const width=Math.max(1,Math.round(program.scene.width*scale)),height=Math.max(1,Math.round(program.scene.height*scale));
  function pause(){media.pause()}
  function draw(n:number){
    try{if(!painter.current)return false;painter.current.draw(n);position.current=n;media.seek(n/30);setFrame(n);return true}
    catch(e){pause();setReady(false);setFailure(e instanceof Error?e.message:'动效绘制失败。');return false}
  }
  function seek(n:number){if(busy||!ready)return;pause();draw(Math.max(0,Math.min(last,Math.round(n))))}
  useEffect(()=>{
    if(!root.current)return;const release=coordinator?.register(id,{root:root.current,media});coordinator?.activate(id);
    const hidden=()=>{if(document.hidden)media.pause()};document.addEventListener('visibilitychange',hidden);window.addEventListener('pagehide',pause);
    return()=>{document.removeEventListener('visibilitychange',hidden);window.removeEventListener('pagehide',pause);release?.();cancelAnimationFrame(raf.current)};
  },[id,coordinator,media]);
  useEffect(()=>{
    const abort=new AbortController();let resources:Awaited<ReturnType<typeof loadMotionResources>>|null=null,small:ReturnType<typeof createMotionPainter>|null=null;
    setReady(false);setFailure('');setThumbs([]);
    void loadMotionResources(projectId,program,abort.signal).then(async owned=>{
      if(abort.signal.aborted){owned.dispose();return}resources=owned;
      const spatial=program.calls.some(call=>call.op==='viewport');
      const preparePreview=()=>{painter.current=createMotionPainter(canvas.current!,program,owned.images);painter.current.draw(position.current);media.seek(position.current/30);setReady(true)};
      if(!spatial)preparePreview();
      const strip=document.createElement('canvas'),factor=Math.min(1,160/Math.max(program.scene.width,program.scene.height));
      strip.width=Math.max(1,Math.round(program.scene.width*factor));strip.height=Math.max(1,Math.round(program.scene.height*factor));
      small=createMotionPainter(strip,program,owned.images);const urls:string[]=[];
      for(let i=0;i<12;i++){
        if(abort.signal.aborted)return;small.draw(Math.round(i*last/11));urls.push(strip.toDataURL('image/png'));
        await new Promise(resolve=>setTimeout(resolve,0));
      }
      if(!abort.signal.aborted)setThumbs(urls);
      small.dispose();small=null;
      // One spatial lease owns one GL context at a time. The editor behind
      // this dialog may already hold the other lease.
      if(spatial&&!abort.signal.aborted)preparePreview();
    }).catch(e=>{if(!abort.signal.aborted){pause();setReady(false);setFailure(e instanceof Error?e.message:'动效资源无法读取。')}});
    return()=>{abort.abort();cancelAnimationFrame(raf.current);painter.current?.dispose();painter.current=null;small?.dispose();resources?.dispose()};
  },[projectId,program]);
  useEffect(()=>{
    if(!preview.current)return;const element=preview.current,ratio=program.scene.width/program.scene.height;
    const observer=new ResizeObserver(()=>{const w=element.clientWidth,h=element.clientHeight;setFit(w/h>ratio?{width:h*ratio,height:h}:{width:w,height:w/ratio})});
    observer.observe(element);return()=>observer.disconnect();
  },[program]);
  useEffect(()=>{if(busy)pause()},[busy]);
  useEffect(()=>{
    if(!playing||busy||!ready)return;const from=position.current,start=performance.now();
    // RAF's frame-start timestamp can precede the effect's performance.now().
    const tick=(now:number)=>{if(document.hidden){pause();return}const next=Math.max(0,Math.min(last,from+Math.floor(Math.max(0,now-start)*30/1000)));if(!draw(next))return;
      if(next>=last){pause();return}raf.current=requestAnimationFrame(tick)};
    raf.current=requestAnimationFrame(tick);return()=>cancelAnimationFrame(raf.current);
  },[playing,busy,ready]);
  function play(){
    if(busy||!ready)return;if(playing){pause();return}if(coordinator?.activate(id)===false)return;
    if(position.current>=last)draw(0);media.play();setPlaying(true);
  }
  function locate(e:PointerEvent){const box=bar.current!.getBoundingClientRect();seek(Math.floor(Math.max(0,Math.min(1,(e.clientX-box.left)/box.width))*(last+1)))}
  function capture(which:'first'|'last'|'current'){
    if(busy||!ready||entries.length>=CAPTURE_FRAME_LIMIT)return;
    pause();const n=which==='first'?0:which==='last'?last:position.current;
    try{
      if(!draw(n))return;const shot=document.createElement('canvas'),factor=Math.min(1,160/Math.max(width,height));
      shot.width=Math.max(1,Math.round(width*factor));shot.height=Math.max(1,Math.round(height*factor));shot.getContext('2d')!.drawImage(canvas.current!,0,0,shot.width,shot.height);
      setEntries(old=>[...old,{id:crypto.randomUUID(),frame:n,url:shot.toDataURL('image/png')}]);
    }catch(e){setFailure(e instanceof Error?e.message:'选取帧失败。')}
  }
  return <Dialog title="动效取帧" onClose={onClose} busy={busy} className="motion-frame-dialog"><div ref={root} className="time-media-editor motion-frame-editor">
    <div ref={preview} className="media-time-preview"><canvas ref={canvas} width={width} height={height} style={fit} aria-label="动效取帧预览" data-motion-frame={frame}/></div>
    <div className="media-edit-controls media-time-controls" role="group" aria-label="取帧控制">
      <div ref={bar} className="media-time-track" role="slider" aria-label="取帧时间轴" aria-valuemin={0} aria-valuemax={last} aria-valuenow={frame} aria-valuetext={clock(frame/30)} aria-disabled={busy||!ready} tabIndex={busy?-1:0}
        onPointerDown={e=>{if(e.button!==0||busy||!ready)return;e.preventDefault();e.currentTarget.setPointerCapture(e.pointerId);drag.current=e.pointerId;locate(e)}}
        onPointerMove={e=>{if(drag.current===e.pointerId)locate(e)}} onPointerUp={e=>{if(e.currentTarget.hasPointerCapture(e.pointerId))e.currentTarget.releasePointerCapture(e.pointerId);drag.current=null}} onPointerCancel={()=>{drag.current=null}}
        onKeyDown={e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();e.stopPropagation();seek(e.key==='Home'?0:e.key==='End'?last:position.current+(e.key==='ArrowLeft'?-1:1))}}}>
        <div className="media-time-filmstrip">{thumbs.map((url,i)=><img key={i} src={url} alt="" draggable={false}/>)}</div>
        <div className="media-time-playhead" style={{left:`${frame/(last+1)*100}%`}}/>
      </div>
      <div className="media-time-footer"><button aria-label={playing?'暂停编辑预览':'播放编辑预览'} disabled={busy||!ready} onClick={play}><Icon name={playing?'pause':'play'}/></button>
        <span className="media-time-clock" data-time={frame}>{clock(frame/30)} / {clock(total)}</span>
        <div className="media-frame-list" aria-label="待提取帧">{entries.map((entry,i)=><div key={entry.id} className="media-frame-entry" title={`${i+1} · ${clock(entry.frame/30)}`} data-frame={entry.frame}>
          <img src={entry.url} alt={`待提取帧 ${i+1}`}/><span>{i+1}</span><button disabled={busy} aria-label={`移除帧 ${i+1}`} onClick={()=>setEntries(old=>old.filter(e=>e.id!==entry.id))}>×</button>
        </div>)}</div>
        <div className="motion-frame-footer-actions"><div className="media-frame-actions">{(['first','last','current'] as const).map((which,i)=><button key={which} disabled={busy||!ready||entries.length>=CAPTURE_FRAME_LIMIT} onClick={()=>capture(which)}>{['首帧','尾帧','当前帧'][i]}</button>)}</div>
        <button className="media-edit-confirm" disabled={busy||!ready||!entries.length} onClick={()=>{pause();onConfirm(entries.map(entry=>entry.frame))}}>{busy?'处理中…':'确定'}</button></div>
      </div>
      {(error||failure||!ready)&&<p role={error||failure?'alert':'status'} className="media-edit-error">{error||failure||'正在准备动效预览…'}</p>}
    </div>
  </div></Dialog>;
}
