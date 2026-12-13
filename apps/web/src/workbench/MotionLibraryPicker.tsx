import {useEffect,useImperativeHandle,useLayoutEffect,useMemo,useRef,useState,type Ref,type RefObject} from 'react';
import {createPortal} from 'react-dom';
import type {MotionLibraryItem,MotionLibraryListResponse} from '@opendirector/contracts';
import {listMotionLibrary,libraryMotionSource} from '../client/motionLibrary';
import {useMotionSourcePoster} from '../motion/useMotionPoster';
import {Icon} from '../ui/Icon';
import './generation.css';

export interface MotionLibraryPickerHandle {confirm:()=>void;navigate:(key:string)=>boolean}
function Poster({item}:{item:MotionLibraryItem}){
  const source=useMemo(()=>libraryMotionSource(item),[item.libraryId,item.version,item.fingerprint]);
  const {root,poster}=useMotionSourcePoster(source);
  return <div ref={root} className="generation-picker-thumb">{poster?<img src={poster.url} alt="" draggable={false}/>:<Icon name="motionLibrary"/>}</div>;
}
export function MotionLibraryPicker({anchor,search,onSelect,onClose,onLibrary,ref}:{anchor:RefObject<HTMLDivElement|null>;search:string;onSelect:(item:MotionLibraryItem)=>void;onClose:()=>void;onLibrary:()=>void;ref?:Ref<MotionLibraryPickerHandle>}){
  const root=useRef<HTMLElement>(null),list=useRef<HTMLDivElement>(null),[page,setPage]=useState<MotionLibraryListResponse|null>(null),[active,setActive]=useState(0),[error,setError]=useState(''),[refresh,setRefresh]=useState(0),[more,setMore]=useState(false);
  const [bounds,setBounds]=useState({left:20,top:80,width:420,height:340}),pendingMoves=useRef(0),generation=useRef(0);
  useLayoutEffect(()=>{const measure=()=>{const box=anchor.current?.getBoundingClientRect();if(!box)return;const width=Math.min(440,innerWidth-24),above=box.top-24,below=innerHeight-box.bottom-24,useAbove=above>=below;
    const height=Math.max(140,Math.min(380,useAbove?above:below));setBounds({left:Math.max(12,Math.min(box.left,innerWidth-width-12)),top:Math.max(12,Math.min(innerHeight-height-12,useAbove?box.top-height-10:box.bottom+10)),width,height})};
    measure();window.addEventListener('resize',measure);window.addEventListener('scroll',measure,true);return()=>{window.removeEventListener('resize',measure);window.removeEventListener('scroll',measure,true)};
  },[anchor]);
  useEffect(()=>{generation.current++;pendingMoves.current=0;setActive(0);setPage(null);setError('');setMore(false);const abort=new AbortController();
    const timer=setTimeout(()=>void listMotionLibrary({contractVersion:1,search,source:'all',after:null,limit:50},abort.signal).then(value=>{if(!abort.signal.aborted){setPage(value);setActive(value.items.length?((pendingMoves.current%value.items.length)+value.items.length)%value.items.length:0);pendingMoves.current=0}})
      .catch(e=>{if(!abort.signal.aborted)setError(e instanceof Error?e.message:'动效目录读取失败。')}),100);
    return()=>{clearTimeout(timer);abort.abort()};
  },[search,refresh]);
  useEffect(()=>{list.current?.querySelector('[aria-selected=true]')?.scrollIntoView({block:'nearest'})},[active,page?.items.length]);
  useEffect(()=>{const outside=(event:PointerEvent)=>{if(event.target instanceof Node&&!root.current?.contains(event.target)&&!anchor.current?.contains(event.target))onClose()};document.addEventListener('pointerdown',outside);return()=>document.removeEventListener('pointerdown',outside)},[onClose]);
  function confirm(){if(!error&&page?.items[active])onSelect(page.items[active])}
  function navigate(key:string){if(key!=='ArrowDown'&&key!=='ArrowUp')return false;const delta=key==='ArrowDown'?1:-1;
    if(!page)pendingMoves.current+=delta;else setActive(i=>page.items.length?(i+delta+page.items.length)%page.items.length:0);return true}
  useImperativeHandle(ref,()=>({confirm,navigate}));
  async function loadMore(){if(!page?.nextCursor||more)return;const token=generation.current;setMore(true);
    try{const next=await listMotionLibrary({contractVersion:1,search,source:'all',after:page.nextCursor,limit:50});if(token===generation.current)setPage(old=>old?{...next,items:[...old.items,...next.items]}:next)}
    catch(e){if(token===generation.current)setError(e instanceof Error?e.message:'目录读取失败。')}finally{if(token===generation.current)setMore(false)}}
  return createPortal(<section ref={root} className="generation-picker motion-library-picker" role="dialog" aria-label="选择动效库参考" style={bounds} tabIndex={-1}
    onKeyDown={e=>{if(e.nativeEvent.isComposing||e.nativeEvent.keyCode===229)return;if(e.key==='Escape'){e.preventDefault();e.stopPropagation();onClose()}else if(!e.altKey&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&navigate(e.key)){e.preventDefault();e.stopPropagation()}else if(e.key==='Enter'&&e.target===e.currentTarget){e.preventDefault();e.stopPropagation();confirm()}}}>
    <header><strong>选择动效库参考</strong><button type="button" aria-label="关闭动效选择" onClick={onClose}><Icon name="close"/></button></header>
    <div ref={list} className="generation-picker-list" role="listbox" aria-label="可用动效">{error?<p role="alert">{error}<button onClick={()=>setRefresh(n=>n+1)}>重新读取</button></p>:!page?<p>正在读取…</p>:!page.items.length?<p>没有符合条件的动效。</p>:page.items.map((item,i)=><button type="button" role="option" aria-selected={i===active} key={item.libraryId} onMouseMove={()=>setActive(i)} onPointerDown={e=>e.preventDefault()} onClick={()=>onSelect(item)}><Poster item={item}/><span><strong>{item.name}</strong></span></button>)}
      {page?.nextCursor&&<button disabled={more} onClick={()=>void loadMore()}>加载更多动效</button>}</div>
    <footer><button type="button" onClick={onLibrary}>打开动效库</button>↑↓ 选择 · Enter 确定 · Esc 关闭</footer>
  </section>,document.body);
}
