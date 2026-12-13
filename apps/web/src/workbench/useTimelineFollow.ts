import {useCallback,useLayoutEffect,useRef,type RefObject} from 'react';
import {TimelinePosition,TICKS} from './timelinePlayback';
import {TRACK_CONTROLS_WIDTH} from './timelineEditorModel';
import {followScroll} from './timelineViewport';
export type TimelineTransportEvent='play'|'pause'|'seek';
export function useTimelineFollow(scroll:RefObject<HTMLDivElement|null>,position:TimelinePosition,zoom:number,available:number,width:number,ready:boolean,interacting:()=>boolean){
  const mode=useRef({playing:false,suspended:false}),expected=useRef(0),previousZoom=useRef(zoom);
  const latest=useRef({zoom,interacting});latest.current={zoom,interacting};
  const write=useCallback((left:number)=>{const el=scroll.current;if(!el)return;el.scrollLeft=Math.max(0,Math.min(el.scrollWidth-el.clientWidth,left));expected.current=el.scrollLeft},[scroll]);
  const reveal=useCallback((tick:number,paging:boolean)=>{const el=scroll.current;if(!el)return;
    const visible=el.clientWidth-TRACK_CONTROLS_WIDTH,max=Math.max(0,el.scrollWidth-el.clientWidth);
    const next=followScroll(tick/TICKS*latest.current.zoom,el.scrollLeft,visible,max,paging);
    if(Math.abs(next-el.scrollLeft)>.5)write(next);
  },[scroll,write]);
  const transport=useCallback((event:TimelineTransportEvent,tick:number)=>{
    if(event==='pause'){mode.current.playing=false;return}
    mode.current.suspended=false;if(event==='play')mode.current.playing=true;
    reveal(tick,event==='play'&&!latest.current.interacting());
  },[reveal]);
  useLayoutEffect(()=>{
    const el=scroll.current;if(!el||!ready)return;
    expected.current=el.scrollLeft;
    const suspend=()=>{if(mode.current.playing)mode.current.suspended=true};
    const wheel=(e:WheelEvent)=>{if(Math.abs(e.deltaX)>0||e.shiftKey)suspend()};
    const pointer=(e:PointerEvent)=>{if(e.target===el||e.pointerType==='touch')suspend()};
    const key=(e:KeyboardEvent)=>{if(e.target===el&&['ArrowLeft','ArrowRight','Home','End','PageUp','PageDown'].includes(e.key))suspend()};
    const changed=()=>{if(Math.abs(el.scrollLeft-expected.current)>1)suspend();expected.current=el.scrollLeft};
    el.addEventListener('wheel',wheel,{passive:true});el.addEventListener('pointerdown',pointer,true);el.addEventListener('keydown',key);el.addEventListener('scroll',changed,{passive:true});
    const unsubscribe=position.subscribe(()=>{if(mode.current.playing&&!mode.current.suspended&&!latest.current.interacting())reveal(position.getSnapshot(),true)});
    return()=>{unsubscribe();el.removeEventListener('wheel',wheel);el.removeEventListener('pointerdown',pointer,true);el.removeEventListener('keydown',key);el.removeEventListener('scroll',changed)};
  },[scroll,position,ready,reveal]);
  useLayoutEffect(()=>{
    const el=scroll.current;if(!el)return;
    const pixel=position.getSnapshot()/TICKS,oldPixel=pixel*previousZoom.current-el.scrollLeft;
    write(previousZoom.current===zoom?el.scrollLeft:pixel*zoom-oldPixel);previousZoom.current=zoom;
    if(mode.current.playing&&!mode.current.suspended&&!latest.current.interacting())reveal(position.getSnapshot(),false);
  },[zoom,available,width,ready,position,scroll,write,reveal]);
  return transport;
}
