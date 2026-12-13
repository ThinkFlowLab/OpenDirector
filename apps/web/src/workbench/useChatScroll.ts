import {useLayoutEffect,useRef,type RefObject} from 'react';

type Bookmark={element:HTMLElement;range:Range|null;offset:number};
function bookmark(body:HTMLElement):Bookmark|null{
  const box=body.getBoundingClientRect();
  const element=[...body.querySelectorAll<HTMLElement>('.chat-message-content,.chat-message-label,summary,.agent-run-status')].find(el=>{
    const r=el.getBoundingClientRect();return r.height>0&&r.bottom>box.top+4&&r.top<box.bottom;
  });
  if(!element)return null;
  const rect=element.getBoundingClientRect(),range=document.caretRangeFromPoint(Math.min(rect.right-2,rect.left+8),Math.max(box.top+6,rect.top+3));
  if(range&&element.contains(range.startContainer)&&range.getBoundingClientRect().height){range.collapse(true);return {element,range,offset:range.getBoundingClientRect().top-box.top}}
  return {element,range:null,offset:rect.top-box.top};
}

/** Native anchoring owns history updates. Only following and explicit layout/prepend changes write scrollTop. */
export function useChatScroll(body:RefObject<HTMLDivElement|null>,content:RefObject<HTMLDivElement|null>,sessionKey:string|undefined,headId:string|undefined,open:boolean,ready:boolean){
  const state=useRef({session:sessionKey,following:true,anchor:null as Bookmark|null,expected:null as number|null,
    width:0,contentWidth:0,height:0,view:0,prepend:false,intent:0,inputAt:0,dragging:false});
  const available=useRef(open&&ready);available.current=open&&ready;
  const bottom=()=>{const el=body.current;return !el||el.scrollHeight-el.clientHeight-el.scrollTop<30};
  const measure=()=>{const el=body.current,s=state.current;if(el){s.width=el.clientWidth;s.contentWidth=content.current?.clientWidth??0;s.height=el.scrollHeight;s.view=el.clientHeight}};
  const write=(value:number)=>{const el=body.current;if(!el)return;if(Math.abs(el.scrollTop-value)>.5){el.scrollTop=value;state.current.expected=el.scrollTop}measure()};
  const restore=()=>{
    const el=body.current,s=state.current,anchor=s.anchor;if(!el||!anchor?.element.isConnected)return;
    const rect=anchor.range?.startContainer.isConnected?anchor.range.getBoundingClientRect():anchor.element.getBoundingClientRect();
    if(rect.height)write(el.scrollTop+rect.top-el.getBoundingClientRect().top-anchor.offset);
  };
  useLayoutEffect(()=>{
    const s=state.current;
    if(s.session!==sessionKey){s.session=sessionKey;s.following=true;s.anchor=null;s.expected=null;s.prepend=false;s.intent=0}
    if(!open||!ready)return;
    if(s.prepend){s.prepend=false;if(!s.following)restore()}
    if(s.following&&body.current)write(body.current.scrollHeight-body.current.clientHeight);
  },[sessionKey,headId,open,ready]);
  useLayoutEffect(()=>{
    const el=body.current,inner=content.current;if(!open||!el||!inner)return;
    let frame=0,touchY=0;
    const s=state.current;
    const capture=()=>{if(!s.following)s.anchor=bookmark(el)};
    const queue=()=>{if(frame)return;frame=requestAnimationFrame(()=>{frame=0;if(!available.current)return;if(s.following)write(el.scrollHeight-el.clientHeight);else if(!s.anchor?.element.isConnected)capture()})};
    const intent=(direction:number)=>{s.intent=direction;s.inputAt=performance.now();if(direction<0)s.following=false};
    const scroll=()=>{
      if(s.expected!==null&&Math.abs(el.scrollTop-s.expected)<1){s.expected=null;measure();capture();return}
      s.expected=null;
      const layout=el.scrollHeight!==s.height||el.clientHeight!==s.view||el.clientWidth!==s.width||inner.clientWidth!==s.contentWidth;
      if(!layout&&!bottom())s.following=false;
      else if(bottom()&&(s.following||s.dragging||s.intent>0&&performance.now()-s.inputAt<1000))s.following=true;
      measure();capture();
    };
    const wheel=(e:WheelEvent)=>{if(e.deltaY)intent(Math.sign(e.deltaY))};
    const key=(e:KeyboardEvent)=>{
      if(e.target instanceof Element&&e.target.closest('input,textarea,[contenteditable="true"]'))return;
      if(e.target instanceof Element&&e.target.closest('summary')&&['Enter',' '].includes(e.key)){intent(-1);return}
      if(['ArrowUp','PageUp','Home'].includes(e.key)||e.key===' '&&e.shiftKey)intent(-1);
      else if(['ArrowDown','PageDown','End',' '].includes(e.key))intent(1);
    };
    const pointer=(e:PointerEvent)=>{if(e.target instanceof Element&&e.target.closest('summary')){intent(-1);return}if(e.target===el||e.clientX>=el.getBoundingClientRect().right-12){s.dragging=true;s.following=false}};
    const release=()=>{s.dragging=false};
    const touchStart=(e:TouchEvent)=>{touchY=e.touches[0]?.clientY??0};
    const touchMove=(e:TouchEvent)=>{const y=e.touches[0]?.clientY??touchY;intent(Math.sign(touchY-y));touchY=y};
    const resized=()=>{
      if(!available.current)return;
      if(!s.following&&(el.clientWidth!==s.width||inner.clientWidth!==s.contentWidth))restore();
      measure();queue();
    };
    el.addEventListener('scroll',scroll,{passive:true});el.addEventListener('wheel',wheel,{passive:true});el.addEventListener('keydown',key);
    el.addEventListener('pointerdown',pointer);window.addEventListener('pointerup',release);window.addEventListener('pointercancel',release);
    el.addEventListener('touchstart',touchStart,{passive:true});el.addEventListener('touchmove',touchMove,{passive:true});
    const mo=new MutationObserver(queue),ro=new ResizeObserver(resized);mo.observe(inner,{childList:true,subtree:true,characterData:true});ro.observe(el);ro.observe(inner);
    resized();
    return()=>{cancelAnimationFrame(frame);mo.disconnect();ro.disconnect();el.removeEventListener('scroll',scroll);el.removeEventListener('wheel',wheel);el.removeEventListener('keydown',key);el.removeEventListener('pointerdown',pointer);window.removeEventListener('pointerup',release);window.removeEventListener('pointercancel',release);el.removeEventListener('touchstart',touchStart);el.removeEventListener('touchmove',touchMove)};
  },[open,sessionKey]);
  return {beforePrepend:()=>{const s=state.current;s.following=false;s.anchor=body.current?bookmark(body.current):null;s.prepend=true}};
}
