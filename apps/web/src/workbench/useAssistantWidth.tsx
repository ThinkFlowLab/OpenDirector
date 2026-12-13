import {useEffect,useLayoutEffect,useMemo,useRef,useState,type RefObject} from 'react';
import {ASSISTANT_MIN_WIDTH as MIN_WIDTH,ASSISTANT_MAX_WIDTH as MAX_WIDTH,assistantWidthBounds,assistantResizeIntent} from './assistantLayout';

type Preference={key:string;width:number};
type Drag={pointerId:number;target:HTMLDivElement;x:number;width:number;key:string;moved:boolean;viewportWidth:number;viewportHeight:number;containerWidth:number};
function read(key:string):Preference{
  try{
    const value=JSON.parse(localStorage.getItem(key)??'null');
    if(value?.version===1&&Number.isFinite(value.width)&&value.width>=MIN_WIDTH&&value.width<=MAX_WIDTH)return {key,width:value.width};
  }catch{/* An unavailable view preference never blocks chat. */}
  return {key,width:MIN_WIDTH};
}

/** Browser/workspace preference, independent of project content and canvas zoom. */
export function useAssistantWidth(root:RefObject<HTMLDivElement|null>,scope:string|undefined,open:boolean,
  {fullscreen,disabled,onCollapse,onFullscreen}:{fullscreen:boolean;disabled:boolean;onCollapse:()=>void;onFullscreen:()=>void}){
  const key=scope?`opendirector:assistant-width:v1:${scope}`:'';
  const [stored,setStored]=useState(()=>read(key)),[preview,setPreview]=useState<number|null>(null);
  const preferred=useMemo(()=>stored.key===key?stored:read(key),[stored,key]);
  const [size,setSize]=useState({width:innerWidth,headingRight:0,toolsWidth:0,headingBottom:0,toolsBottom:0});
  const drag=useRef<Drag|null>(null),handle=useRef<HTMLDivElement>(null);
  const suppressClick=useRef(false);
  const {mobile,available,min,max}=assistantWidthBounds(size.width);
  const clamp=(width:number)=>Math.max(min,Math.min(max,width));
  const width=mobile?available:clamp(preview??preferred.width),resizable=!mobile&&max>min;
  const resizing=preview!==null;
  const stacked=open&&!fullscreen&&size.width>1200&&size.width-width-32-size.toolsWidth<size.headingRight+16;
  const fullTop=Math.max(mobile?112:64,Math.ceil(size.headingBottom+8),Math.ceil(size.toolsBottom+8));
  const intent=preview===null?null:assistantResizeIntent(preview,min,max);
  function persist(width:number){
    const next={key,width:Math.max(MIN_WIDTH,Math.round(clamp(width)))};setStored(next);
    try{if(key)localStorage.setItem(key,JSON.stringify({version:1,width:next.width}))}catch{/* Keep the width in memory. */}
  }
  function end(commit=false,clientX?:number){
    const current=drag.current;if(!current)return;
    drag.current=null;
    const sameGeometry=current.viewportWidth===innerWidth&&current.viewportHeight===innerHeight&&current.containerWidth===root.current?.clientWidth;
    const raw=current.width+current.x-(clientX??current.x);
    const commitWidth=commit&&sameGeometry&&current.key===key&&current.moved&&!disabled;
    setPreview(null);
    if(current.target.hasPointerCapture(current.pointerId))current.target.releasePointerCapture(current.pointerId);
    if(commitWidth){
      persist(raw);
      const mode=assistantResizeIntent(raw,min,max);
      if(mode==='collapse')onCollapse();else if(mode==='fullscreen')onFullscreen();
    }
  }
  const endRef=useRef(end);endRef.current=end;
  useLayoutEffect(()=>{
    const element=root.current;if(!element)return;
    const heading=element.querySelector<HTMLElement>('.workspace-heading'),tools=element.querySelector<HTMLElement>('.workspace-actions');
    let measuredWidth=0;
    const measure=()=>{
      const bounds=element.getBoundingClientRect();
      if(measuredWidth&&measuredWidth!==bounds.width)endRef.current();
      measuredWidth=bounds.width;
      const h=heading?.getBoundingClientRect(),t=tools?.getBoundingClientRect();
      const next={width:bounds.width,headingRight:(h?.right??bounds.left)-bounds.left,toolsWidth:t?.width??0,
        headingBottom:(h?.bottom??bounds.top)-bounds.top,toolsBottom:(t?.bottom??bounds.top)-bounds.top};
      setSize(old=>Object.keys(next).every(k=>old[k as keyof typeof next]===next[k as keyof typeof next])?old:next);
    };
    const observer=new ResizeObserver(measure);observer.observe(element);if(heading)observer.observe(heading);if(tools)observer.observe(tools);
    measure();return()=>observer.disconnect();
  },[root]);
  useLayoutEffect(()=>{endRef.current()},[open,key,fullscreen,disabled]);
  useEffect(()=>{
    const cancel=()=>endRef.current();
    const escape=(event:KeyboardEvent)=>{
      if(drag.current&&event.key==='Escape'&&!event.isComposing&&event.keyCode!==229){
        event.preventDefault();event.stopImmediatePropagation();cancel();
      }
    };
    const hidden=()=>{if(document.hidden)cancel()};
    // A canceled capture may finish over the canvas; consume that gesture's click before editor outside handlers.
    const nextPress=()=>{suppressClick.current=false};
    const click=(event:MouseEvent)=>{if(suppressClick.current&&event.detail>0){suppressClick.current=false;event.preventDefault();event.stopImmediatePropagation()}};
    window.addEventListener('blur',cancel);window.addEventListener('resize',cancel);window.addEventListener('keydown',escape,true);document.addEventListener('visibilitychange',hidden);
    window.addEventListener('pointerdown',nextPress,true);window.addEventListener('click',click,true);
    return()=>{
      // Drop capture without writing a partially completed gesture or updating unmounted state.
      const current=drag.current;drag.current=null;
      if(current?.target.hasPointerCapture(current.pointerId))current.target.releasePointerCapture(current.pointerId);
      window.removeEventListener('blur',cancel);window.removeEventListener('resize',cancel);window.removeEventListener('keydown',escape,true);document.removeEventListener('visibilitychange',hidden);
      window.removeEventListener('pointerdown',nextPress,true);window.removeEventListener('click',click,true);
    };
  },[]);
  function keyboardWidth(next:number){
    persist(next);
  }
  return {width,resizing,stacked,fullTop,resetMin:()=>persist(min),handle:open&&resizable&&!fullscreen&&!disabled?<div ref={handle} className="assistant-resize-handle" role="separator"
    aria-label="调整助手宽度" aria-orientation="vertical" aria-controls="chat-panel" aria-valuemin={Math.round(min)} aria-valuemax={Math.round(max)}
    aria-valuenow={Math.round(width)} aria-valuetext={`${Math.round(width)} 像素`} tabIndex={0} title="左右拖动调整宽度"
    onPointerDown={event=>{
      if(event.button!==0||!event.isPrimary||drag.current)return;
      event.preventDefault();event.stopPropagation();
      suppressClick.current=true;
      drag.current={pointerId:event.pointerId,target:event.currentTarget,x:event.clientX,width,key,moved:false,
        viewportWidth:innerWidth,viewportHeight:innerHeight,containerWidth:root.current?.clientWidth??size.width};
      event.currentTarget.setPointerCapture(event.pointerId);setPreview(width);
    }} onPointerMove={event=>{
      const current=drag.current;if(!current||current.pointerId!==event.pointerId)return;
      event.preventDefault();event.stopPropagation();
      if(Math.abs(event.clientX-current.x)>2)current.moved=true;
      setPreview(current.width+current.x-event.clientX);
    }} onPointerUp={event=>{
      if(drag.current?.pointerId!==event.pointerId)return;
      event.preventDefault();event.stopPropagation();end(true,event.clientX);
    }} onPointerCancel={()=>end()} onLostPointerCapture={()=>end()} onClick={event=>{event.preventDefault();event.stopPropagation()}}
    onKeyDown={event=>{
      if(event.nativeEvent.isComposing||event.keyCode===229)return;
      if(['ArrowLeft','ArrowRight','Home','End'].includes(event.key)){
        event.preventDefault();event.stopPropagation();
        if(!drag.current)keyboardWidth(event.key==='Home'?min:event.key==='End'?max:width+(event.key==='ArrowLeft'?20:-20));
      }
    }}>{intent&&<span className="assistant-resize-hint" role="status">{intent==='collapse'?'松手收起':'松手全屏'}</span>}</div>:null};
}
