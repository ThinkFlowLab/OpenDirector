import {useEffect,useLayoutEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import type {JobsObservation,ProjectAsset} from '@opendirector/contracts';
import type {WorkspaceView} from '../client/workspace';
import {jobLabel,jobPhaseLabel,schedulingLabel} from '../client/jobs';
import {inspectAssetFile} from '../client/assets';
import {assetContentUrl,sessionFetch} from '../client/local';
import {Icon} from '../ui/Icon';
import {nodeIcons} from './nodePresentation';
import {useAssetDeleted} from './AssetAvailability';
import {AudioWaveform} from './AudioWaveform';
import {MediaThumbnail} from './MediaThumbnail';
import {PreviewMedia} from './PreviewMedia';
import {searchPreviewPlacement} from './searchGeometry';

const kinds={asset_import:'网络导入',generation:'生成',media_edit:'媒体处理',timeline_render:'渲染导出',motion_render:'动效导出',motion_inspect:'动效检查',task_plan:'任务计划'};
const time=(value:string)=>new Date(value).toLocaleString('zh-CN');

/** Thumbnails never use the target node's current result or start playback. */
function TaskThumbnail({asset,kind,deleted}:{asset:ProjectAsset|null;kind:string;deleted:boolean}){
  const root=useRef<HTMLSpanElement>(null),[visible,setVisible]=useState(false),[failed,setFailed]=useState(false);
  const [text,setText]=useState<string|null>(null);
  useEffect(()=>{
    const observer=new IntersectionObserver(entries=>{
      if(entries.some(entry=>entry.isIntersecting)){setVisible(true);observer.disconnect()}
    });
    if(root.current)observer.observe(root.current);return ()=>observer.disconnect();
  },[]);
  useEffect(()=>{
    setFailed(false);setText(null);
    if(!visible||!asset||deleted||asset.kind!=='text')return;
    const abort=new AbortController();
    void sessionFetch(assetContentUrl(asset.projectId,asset.id),{signal:abort.signal,
      ...(asset.metadata.sizeBytes>0?{headers:{Range:'bytes=0-2047'}}:{})}).then(async response=>{
      if(!response.ok)throw new Error('正文无法读取');
      const value=new TextDecoder().decode(await response.arrayBuffer(),{stream:response.status===206});
      if(!abort.signal.aborted)setText(value.slice(0,500));
    }).catch(()=>{if(!abort.signal.aborted)setFailed(true)});
    return ()=>abort.abort();
  },[visible,asset?.id,deleted]);
  const src=asset?assetContentUrl(asset.projectId,asset.id):'';
  return <span ref={root} className="task-thumbnail" aria-hidden="true">
    {deleted?<span className="task-thumbnail-notice">素材已删除</span>:
      failed?<Icon name={nodeIcons[kind]??'node'}/>:
      visible&&asset&&['image','video'].includes(asset.kind)?<MediaThumbnail asset={asset} onFailure={()=>setFailed(true)}/>:      visible&&asset?.kind==='audio'?<AudioWaveform asset={asset} progress={0}/>:
      visible&&text!==null?<span className="task-thumbnail-text">{text||'空文本'}</span>:<Icon name={nodeIcons[kind]??'node'}/>}
  </span>;
}

function TaskPreview({asset,nodeId,onEnter,onLeave}:{asset:ProjectAsset;nodeId:string;
  onEnter:()=>void;onLeave:()=>void}){
  const deleted=useAssetDeleted(asset),[state,setState]=useState('checking');
  useEffect(()=>{
    const abort=new AbortController();setState('checking');
    if(!deleted)void inspectAssetFile(asset.projectId,asset.id,abort.signal)
      .then(value=>{if(!abort.signal.aborted)setState(value)})
      .catch(()=>{if(!abort.signal.aborted)setState('failed')});
    return ()=>abort.abort();
  },[asset.id,deleted]);
  return <div className="task-preview-content" onPointerEnter={onEnter} onPointerLeave={onLeave}
    onFocus={onEnter} onBlur={event=>{if(!event.currentTarget.contains(event.relatedTarget))onLeave()}}>
    {deleted||state==='deleted'?<span className="task-preview-status">素材已删除</span>:
      state==='available'?<PreviewMedia asset={asset} id={`task:${nodeId}:${asset.id}`} nodeId={nodeId} compact hoverActive/>:
      <span className="task-preview-status">{state==='checking'?'正在读取…':state==='missing'?'文件已缺失，暂时无法预览':state==='corrupt'?'文件校验失败，暂时无法预览':'暂时无法预览'}</span>}
  </div>;
}

export function TaskList({items,view,title,onSelect,layoutKey}:{items:JobsObservation[];view:WorkspaceView;
  title:(item:JobsObservation)=>string;onSelect:(id:string)=>void;layoutKey:string}){
  const root=useRef<HTMLDivElement>(null),[preview,setPreview]=useState<string|null>(null);
  const [placement,setPlacement]=useState<ReturnType<typeof searchPreviewPlacement>|null>(null);
  const openTimer=useRef<ReturnType<typeof setTimeout>|null>(null),closeTimer=useRef<ReturnType<typeof setTimeout>|null>(null);
  const triggers=useRef(new Map<string,HTMLButtonElement>());
  const restoringFocus=useRef(false);
  const state=view.snapshot;
  const rows=items.map(item=>{
    const output=item.job.outputs.reduce<(typeof item.job.outputs)[number]|null>((first,next)=>
      !first||next.outputIndex<first.outputIndex?next:first,null);
    const asset=state?.assets.find(asset=>asset.id===output?.asset.assetId)??null;
    const deleted=!!output&&!!state?.assetDeletions.some(deletion=>deletion.assetId===output.asset.assetId);
    const kind=asset?.kind??state?.inputSnapshots.find(input=>input.id===item.job.inputSnapshotId)?.targetNode.kind??
      state?.nodes.find(node=>node.id===item.job.targetNodeId)?.kind??'node';
    return {item,asset,deleted,kind};
  });
  const current=rows.find(row=>row.item.job.id===preview),asset=current?.asset;
  function keep(){if(closeTimer.current)clearTimeout(closeTimer.current)}
  function clear(){
    keep();if(openTimer.current)clearTimeout(openTimer.current);setPreview(null);
  }
  function leave(){
    if(openTimer.current)clearTimeout(openTimer.current);keep();closeTimer.current=setTimeout(()=>setPreview(null),260);
  }
  function hover(id:string,immediate=false){
    keep();if(openTimer.current)clearTimeout(openTimer.current);
    if(preview!==id)setPreview(null);
    openTimer.current=setTimeout(()=>setPreview(id),immediate?0:130);
  }
  useEffect(()=>()=>{
    if(openTimer.current)clearTimeout(openTimer.current);if(closeTimer.current)clearTimeout(closeTimer.current);
  },[]);
  useLayoutEffect(()=>{
    const trigger=preview?triggers.current.get(preview):null,panel=root.current?.closest('#tasks-panel');
    if(!trigger||!panel||!asset){setPlacement(null);return}
    const measure=()=>{
      const row=trigger.getBoundingClientRect(),box=panel.getBoundingClientRect();
      const metadata=asset.metadata,ratio='width' in metadata&&'height' in metadata?metadata.width/metadata.height:1;
      const next=searchPreviewPlacement({x:box.x,y:box.y,width:box.width,height:box.height},
        {x:row.x,y:row.y,width:row.width,height:row.height},ratio,{width:innerWidth,height:innerHeight});
      setPlacement(old=>old&&old.left===next.left&&old.top===next.top&&old.width===next.width&&old.height===next.height?old:next);
    };
    measure();const observer=new ResizeObserver(measure);observer.observe(panel);
    // Panel movement includes the assistant's animated resize/open transition.
    let frame=0;const until=performance.now()+500;
    const tick=()=>{measure();if(performance.now()<until)frame=requestAnimationFrame(tick)};frame=requestAnimationFrame(tick);
    const scroll=(event:Event)=>{if(!(event.target instanceof Element)||!event.target.closest('.task-preview'))clear()};
    window.addEventListener('resize',measure);window.addEventListener('scroll',scroll,true);
    return ()=>{observer.disconnect();cancelAnimationFrame(frame);window.removeEventListener('resize',measure);window.removeEventListener('scroll',scroll,true)};
  },[preview,asset,layoutKey]);
  useEffect(()=>{
    if(!preview)return;
    // Hovering a preview need not move keyboard focus out of the panel heading.
    const escapePreview=(event:KeyboardEvent)=>{
      if(event.key!=='Escape'||event.isComposing||event.defaultPrevented)return;
      event.preventDefault();event.stopPropagation();clear();restoringFocus.current=true;
      triggers.current.get(preview)?.focus({preventScroll:true});restoringFocus.current=false;
    };
    document.addEventListener('keydown',escapePreview,true);
    return ()=>document.removeEventListener('keydown',escapePreview,true);
  },[preview]);
  return <div ref={root} className="task-list">
    {rows.map(({item,asset,deleted,kind})=>{
      const name=title(item),phase=schedulingLabel(item)||jobPhaseLabel(item.job),label=jobLabel(item.job);
      const error=item.job.checkpoint?.registrationError?.message??item.job.error?.message;
      return <div key={item.job.id} className="task-row" data-job-id={item.job.id}>
        <button type="button" className="task-thumbnail-button" ref={element=>{
          if(element)triggers.current.set(item.job.id,element);else triggers.current.delete(item.job.id);
        }} aria-label={`${name} · ${deleted?'素材已删除':asset?'预览任务结果':'尚无正式输出'}`} aria-disabled={!asset||deleted}
          onPointerEnter={()=>{if(asset&&!deleted)hover(item.job.id)}} onPointerLeave={leave}
          onFocus={()=>{if(asset&&!deleted&&!restoringFocus.current)hover(item.job.id,true)}}
          onBlur={event=>{if(!(event.relatedTarget instanceof Element)||!event.relatedTarget.closest('.task-preview'))leave()}}
          onClick={()=>{if(asset&&!deleted)hover(item.job.id,true)}}>
          <TaskThumbnail key={asset?.id??kind} asset={asset} kind={kind} deleted={deleted}/>
          {item.job.outputs.length>1&&<span className="task-output-count">{item.job.outputs.length}</span>}
        </button>
        <button type="button" className="task-row-info" aria-label={`查看任务详情：${name}`} onClick={()=>{clear();onSelect(item.job.id)}}>
          <span className="task-row-heading"><strong>{name}</strong><span className={'task-status task-status--'+item.job.status}>{label}</span></span>
          <small>{kinds[item.job.kind]} · {time(item.job.acceptedAt)}</small>
          {phase&&phase!==label&&<span className="task-phase">{phase}</span>}
          {error&&<span className="task-row-error" title={error}>{error}</span>}
        </button>
      </div>;
    })}
    {current&&asset&&placement&&createPortal(<div className="task-preview" role="region" aria-label={`${title(current.item)} · 任务结果预览`}
      style={placement}>
      <TaskPreview key={asset.id} asset={asset} nodeId={asset.provenance.originNode.nodeId} onEnter={keep} onLeave={leave}/>
    </div>,document.body)}
  </div>;
}
