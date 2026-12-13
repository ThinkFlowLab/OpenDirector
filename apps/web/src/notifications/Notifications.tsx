import {createContext,useContext,useEffect,useLayoutEffect,useRef,useState,useSyncExternalStore,type ReactNode} from 'react';
import {createPortal} from 'react-dom';
import {Icon} from '../ui/Icon';
import {NotificationCenter,type NotificationItem} from './store';
import './notifications.css';

const Context=createContext<NotificationCenter|null>(null);
export function NotificationProvider({center,children}:{center:NotificationCenter;children:ReactNode}){
  return <Context.Provider value={center}>{children}</Context.Provider>;
}
export function useNotifications(){const center=useContext(Context);if(!center)throw new Error('缺少提示组件');return center}
function Notification({item,center,hidden}:{item:NotificationItem;center:NotificationCenter;hidden:boolean}){
  const root=useRef<HTMLDivElement>(null);
  const [hovered,setHovered]=useState(false),[focused,setFocused]=useState(false);
  const remaining=useRef(item.duration);
  useLayoutEffect(()=>{
    if(!item.confirmation||item.phase!=='visible')return;
    const button=root.current?.querySelector<HTMLButtonElement>('.notification-actions button:not(:disabled)');
    button?.focus({preventScroll:true});
    const stack=root.current?.closest<HTMLElement>('.notification-stack');
    if(button&&stack){
      const box=button.getBoundingClientRect(),area=stack.getBoundingClientRect();
      if(box.top<area.top)stack.scrollTop+=box.top-area.top;
      else if(box.bottom>area.bottom)stack.scrollTop+=box.bottom-area.bottom;
    }
  },[item.id,item.phase,item.confirmation?.id]);
  useEffect(()=>{remaining.current=item.duration},[item.timerVersion]);
  useEffect(()=>{
    if(hidden||hovered||focused||item.persistent||item.phase!=='visible')return;
    const started=performance.now(),timer=setTimeout(()=>center.dismiss(item.id),remaining.current);
    return ()=>{clearTimeout(timer);remaining.current=Math.max(0,remaining.current-(performance.now()-started))};
  },[hidden,hovered,focused,item.id,item.timerVersion,item.persistent,item.phase,center]);
  useEffect(()=>{
    if(item.phase!=='exiting')return;
    const timer=setTimeout(()=>center.remove(item.id),260);return ()=>clearTimeout(timer);
  },[item.id,item.phase,center]);
  return <div className={`notification-slot${item.confirmation?' has-confirmation':''}${item.singleLine?' is-single-line':''}${item.phase==='exiting'?' is-exiting':''}`} data-notification-id={item.id}>
    <div className="notification-clip"><div ref={root} id={item.phase==='visible'?item.confirmation?.id:undefined}
      role={item.confirmation&&item.phase==='visible'?'alertdialog':undefined} aria-label={item.confirmation?.title}
      aria-describedby={item.confirmation?`notification-heading-${item.id} notification-message-${item.id}`:undefined}
      className={`canvas-notification notification--${item.level}${item.confirmation?' is-confirmation':''}`} data-persistent={item.persistent}
      onMouseEnter={()=>setHovered(true)} onMouseLeave={()=>setHovered(false)} onFocus={()=>setFocused(true)}
      onBlur={event=>{if(!event.currentTarget.contains(event.relatedTarget))setFocused(false)}}>
      <span className="notification-mark"><Icon name={item.level==='success'?'check':item.level==='error'?'close':item.level==='warning'?'help':'node'}/></span>
      {item.confirmation&&<strong id={`notification-heading-${item.id}`} className="notification-heading">{item.confirmation.heading??item.confirmation.title}</strong>}
      <span id={`notification-message-${item.id}`} className="notification-message" role={item.level==='error'||item.level==='warning'?'alert':'status'} aria-atomic="true" tabIndex={item.singleLine?0:undefined}>{item.message}</span>
      {!!item.actions?.length&&<div className="notification-actions">{item.actions.map(action=><button type="button" key={action.label}
        disabled={action.disabled} onClick={()=>void action.run()}>{action.label}</button>)}</div>}
      <button type="button" className="notification-close" aria-label="关闭提示" disabled={item.confirmation?.busy}
        onClick={()=>item.confirmation?item.confirmation.onCancel():center.dismiss(item.id)}><Icon name="close"/></button>
    </div></div>
  </div>;
}
export function NotificationStack({layoutKey}:{layoutKey:string}){
  const center=useNotifications(),items=useSyncExternalStore(center.subscribe,center.getState);
  const anchor=useRef<HTMLSpanElement>(null);
  const anchorId=items.find(item=>item.phase==='visible'&&item.anchorId)?.anchorId;
  const [hidden,setHidden]=useState(()=>document.hidden);
  const [region,setRegion]=useState({left:88,right:22,top:84,maxHeight:Math.max(0,innerHeight-150)});
  useEffect(()=>{const update=()=>setHidden(document.hidden);document.addEventListener('visibilitychange',update);return ()=>document.removeEventListener('visibilitychange',update)},[]);
  useLayoutEffect(()=>{
    const host=anchor.current?.closest<HTMLElement>('.workbench');if(!host)return;
    let frame=0,until=0;
    const measure=()=>{
      const box=host.getBoundingClientRect();let left=88,right=22;
      for(const panel of host.querySelectorAll<HTMLElement>('.workspace-panel,.assistant-panel')){
        if(panel.inert||panel.getAttribute('aria-hidden')==='true'||getComputedStyle(panel).visibility==='hidden')continue;
        const rect=panel.getBoundingClientRect();
        if(rect.left>=box.right||rect.right<=box.left)continue;
        if(panel.classList.contains('workspace-panel--left'))left=Math.max(left,rect.right-box.left+12);
        else right=Math.max(right,box.right-rect.left+12);
      }
      if(box.width-left-right<240){left=16;right=16}
      const top=box.top+(box.width<=640?120:84),maxHeight=Math.max(0,box.bottom-top-16);
      left+=box.left;right+=document.documentElement.clientWidth-box.right;
      const surface=anchorId?document.getElementById(anchorId):null;
      if(surface){const rect=surface.getBoundingClientRect();left=Math.max(16,rect.left+16);right=Math.max(16,document.documentElement.clientWidth-rect.right+16)}
      setRegion(old=>old.left===left&&old.right===right&&old.top===top&&old.maxHeight===maxHeight?old:{left,right,top,maxHeight});
      if(performance.now()<until)frame=requestAnimationFrame(measure);
    };
    const update=()=>{cancelAnimationFrame(frame);until=performance.now()+300;measure()};
    const observer=new ResizeObserver(update);observer.observe(host);const surface=anchorId?document.getElementById(anchorId):null;if(surface)observer.observe(surface);window.addEventListener('resize',update);update();
    return ()=>{cancelAnimationFrame(frame);observer.disconnect();window.removeEventListener('resize',update)};
  },[layoutKey,anchorId]);
  return <><span ref={anchor} hidden/>{createPortal(<div className="notification-stack" aria-label="画布提示" style={region}>
    {items.filter(i=>i.phase!=='queued').sort((a,b)=>Number(!!b.confirmation)-Number(!!a.confirmation)||a.id-b.id)
      .map(item=><Notification key={item.id} item={item} center={center} hidden={hidden}/>)}
  </div>,document.body)}</>;
}
