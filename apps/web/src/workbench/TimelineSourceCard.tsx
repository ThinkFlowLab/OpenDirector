import {memo,useEffect,useRef,useState} from 'react';
import type {ProjectAsset} from '@opendirector/contracts';
import {PreviewMedia,formatMediaTime} from './PreviewMedia';
import {MediaThumbnail} from './MediaThumbnail';
import {AudioWaveform} from './AudioWaveform';
import {Icon} from '../ui/Icon';

/** Full media is mounted only while interacting; stills and waveforms load on demand. */
export const TimelineSourceCard=memo(function TimelineSourceCard({id,title,asset,count,deleted,blocked,onAdd}:{id:string;title:string;asset?:ProjectAsset;count:number;deleted:boolean;blocked:boolean;onAdd:()=>void}){
  const controlPointer=useRef(false),suppressClick=useRef(false),root=useRef<HTMLDivElement>(null),[near,setNear]=useState(false),[hover,setHover]=useState(false),[focus,setFocus]=useState(false),[dragging,setDragging]=useState(false);
  useEffect(()=>{const observer=new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting)){setNear(true);observer.disconnect()}},{rootMargin:'100px'});if(root.current)observer.observe(root.current);return()=>observer.disconnect()},[]);
  const playable=asset?.kind==='video'||asset?.kind==='audio'||asset?.kind==='motion',active=!!asset&&!deleted&&!dragging&&(hover||focus);
  const duration=asset&&'duration' in asset.metadata?asset.metadata.duration.ticks/asset.metadata.duration.ticksPerSecond:0;
  return <div ref={root} className="timeline-source-card" role="group" aria-label={title} data-source-id={id} data-asset-id={asset?.id}
    draggable={!!asset&&!deleted&&!blocked} onDragStart={e=>{if(controlPointer.current){e.preventDefault();return}suppressClick.current=true;setDragging(true);setHover(false);setFocus(false);e.dataTransfer.setData('application/opendirector-timeline-source',id);e.dataTransfer.effectAllowed='copy'}} onDragEnd={()=>setDragging(false)}
    onPointerEnter={()=>{setHover(true);setDragging(false)}} onPointerLeave={()=>setHover(false)} onFocusCapture={()=>setFocus(true)} onBlurCapture={e=>{if(!e.currentTarget.contains(e.relatedTarget))setFocus(false)}}
    onPointerDownCapture={e=>{if(e.button===0){suppressClick.current=false;controlPointer.current=!!(e.target as Element).closest('.node-playback')}}}
    onClickCapture={e=>{if((e.target as Element).closest('.node-playback')||e.detail>0&&controlPointer.current||e.button!==0||blocked||!asset||deleted)return;if(suppressClick.current&&e.detail>0){e.preventDefault();e.stopPropagation();return}suppressClick.current=false;onAdd()}}>

    <button className="timeline-source-select" aria-label={`添加${title}到时间线`} disabled={blocked||!asset||deleted}>
      {deleted?<span className="timeline-source-unavailable">素材已删除</span>:!asset?<span className="timeline-source-unavailable">内容尚未就绪</span>:
        ['image','video','motion'].includes(asset.kind)?<MediaThumbnail asset={asset}/>:asset.kind==='audio'?<AudioWaveform asset={asset} progress={0}/>:near?<PreviewMedia asset={asset} nodeId={asset.provenance.originNode.nodeId} id={`timeline-text:${id}:${asset.id}`} compact/>:<Icon name="text"/>}
    </button>
    {asset&&playable&&active&&<PreviewMedia key={asset.id} asset={asset} nodeId={asset.provenance.originNode.nodeId} id={`timeline-card:${id}:${asset.id}`} compact hoverActive={hover}/>}
    {!!count&&<span className="timeline-source-usage">已使用{count}次</span>}
    {!!duration&&!deleted&&!(playable&&active)&&<span className="timeline-source-duration">{formatMediaTime(duration)}</span>}
  </div>;
});
