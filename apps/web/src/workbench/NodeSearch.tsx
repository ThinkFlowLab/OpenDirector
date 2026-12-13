import {useEffect,useLayoutEffect,useRef,useState,type RefObject} from 'react';
import {createPortal} from 'react-dom';
import type {CanvasSearchEntry,CanvasSearchResponse,ProjectAsset,RuntimeCapabilityCatalog} from '@opendirector/contracts';
import type {WorkspaceView} from '../client/workspace';
import {searchNodes} from '../client/search';
import {assetContentUrl,SubmissionError} from '../client/local';
import {inspectAssetFile} from '../client/assets';
import {Icon} from '../ui/Icon';
import {nodeIcons} from './nodePresentation';
import {PreviewMedia} from './PreviewMedia';
import {useAssetDeleted} from './AssetAvailability';
import {useNotifications} from '../notifications/Notifications';
import {searchPlacement,searchPreviewPlacement,SEARCH_BOTTOM_CLEARANCE} from './searchGeometry';
import './search.css';
import {MediaThumbnail} from './MediaThumbnail';
import {cachedQuery} from '../client/queryCache';
import {searchDependency} from '../client/readDependencies';

const duration=(asset:ProjectAsset|null)=>asset&&'duration' in asset.metadata?`${Math.floor(asset.metadata.duration.ticks/asset.metadata.duration.ticksPerSecond/60)}:${String(Math.floor(asset.metadata.duration.ticks/asset.metadata.duration.ticksPerSecond)%60).padStart(2,'0')}`:null;
const bounds=(r:DOMRect)=>({x:r.left,y:r.top,width:r.width,height:r.height});

function Thumbnail({entry,index}:{entry:CanvasSearchEntry;index:number}){
  const deleted=useAssetDeleted(entry.asset);
  const root=useRef<HTMLSpanElement>(null);const [visible,setVisible]=useState(false),[failed,setFailed]=useState(false);
  const asset=entry.asset;
  useEffect(()=>{
    const observer=new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting)){setVisible(true);observer.disconnect()}});
    if(root.current)observer.observe(root.current);return ()=>observer.disconnect();
  },[]);
  useEffect(()=>setFailed(false),[asset?.id]);
  return <span ref={root} className={`search-thumbnail${asset?' has-content':''}`}>
    {visible&&asset&&!deleted&&!failed&&['image','video','motion'].includes(asset.kind)?<MediaThumbnail asset={asset} onFailure={()=>setFailed(true)}/>:      <Icon name={nodeIcons[entry.node.kind]??'node'}/>}
    <small className="search-index" aria-hidden="true">{index+1}</small>
    {(asset?.kind==='video'||asset?.kind==='motion')&&<small className="search-duration">{duration(asset)}</small>}
  </span>;
}

function HoverPreview({entry,style,onEnter,onLeave}:{entry:CanvasSearchEntry;style:React.CSSProperties;onEnter:()=>void;onLeave:()=>void}){
  const deleted=useAssetDeleted(entry.asset);
  const asset=entry.asset!;const [state,setState]=useState('checking');
  useEffect(()=>{
    if(deleted){setState('deleted');return}
    const abort=new AbortController();setState('checking');
    void inspectAssetFile(asset.projectId,asset.id,abort.signal).then(value=>{if(!abort.signal.aborted)setState(value)})
      .catch(()=>{if(!abort.signal.aborted)setState('failed')});return ()=>abort.abort();
  },[asset.id,deleted]);
  return <div className="node-search-preview" role="region" aria-label={`${entry.node.title} · 当前内容预览`} style={style}
    onPointerEnter={onEnter} onPointerLeave={onLeave} onFocus={onEnter} onBlur={event=>{if(!event.currentTarget.contains(event.relatedTarget))onLeave()}}
    onKeyDown={event=>{if(event.key!=='Escape')event.stopPropagation()}}>
    {state==='available'?<PreviewMedia asset={asset} id={`search:${entry.node.id}:${asset.id}`} nodeId={entry.node.id} compact hoverActive/>:
      <span className="search-preview-status">{deleted||state==='deleted'?'素材已删除':state==='checking'?'正在读取…':state==='missing'?'文件已缺失，暂时无法预览':state==='corrupt'?'文件校验失败，暂时无法预览':'暂时无法预览'}</span>}
  </div>;
}

interface Props {view:WorkspaceView;nodeTypes:RuntimeCapabilityCatalog['nodeTypes'];button:RefObject<HTMLButtonElement|null>;
  onClose:(focus?:boolean)=>void;onLocate:(id:string)=>Promise<boolean>;layoutKey:string}
export function NodeSearch({view,nodeTypes,button,onClose,onLocate,layoutKey}:Props){
  const projectId=view.snapshot!.project.id,cursor=view.snapshot!.changeCursor;
  const dependency=searchDependency(view.snapshot!);
  const root=useRef<HTMLDivElement>(null),input=useRef<HTMLInputElement>(null);
  const notifications=useNotifications();
  const [search,setSearch]=useState(''),[kind,setKind]=useState(''),[data,setData]=useState<CanvasSearchResponse|null>(null);
  const [loading,setLoading]=useState(true),[error,setError]=useState(''),[more,setMore]=useState(false),[refresh,setRefresh]=useState(0);
  const [active,setActive]=useState<string|null>(null),[hovered,setHovered]=useState<string|null>(null);
  const [placement,setPlacement]=useState(()=>searchPlacement({x:innerWidth-22,y:22,width:0,height:36},{width:innerWidth,height:innerHeight}));
  const [screen,setScreen]=useState({width:innerWidth,height:innerHeight});
  const [rowBox,setRowBox]=useState({x:0,y:0,width:0,height:0});
  const closeTimer=useRef<ReturnType<typeof setTimeout>|null>(null),openTimer=useRef<ReturnType<typeof setTimeout>|null>(null);
  const pagination=useRef<AbortController|null>(null),identity=useRef(0),alive=useRef(true),locating=useRef(false);
  const displayedQuery=useRef('');
  const pointer=useRef<{x:number;y:number}|null>(null);
  function keep(){if(closeTimer.current)clearTimeout(closeTimer.current)}
  function leave(){if(openTimer.current)clearTimeout(openTimer.current);keep();closeTimer.current=setTimeout(()=>setHovered(null),260)}
  function clearPreview(){keep();if(openTimer.current)clearTimeout(openTimer.current);setHovered(null)}
  function hover(entry:CanvasSearchEntry,element:HTMLElement,immediate=false){
    keep();if(openTimer.current)clearTimeout(openTimer.current);setActive(entry.node.id);setRowBox(bounds(element.getBoundingClientRect()));
    if(hovered!==entry.node.id)setHovered(null);
    if(entry.asset)openTimer.current=setTimeout(()=>setHovered(entry.node.id),immediate?0:130);
  }
  useEffect(()=>{
    alive.current=true;input.current?.focus();
    const outside=(event:PointerEvent)=>{const target=event.target as Element;
      if(!root.current?.contains(target)&&!target.closest?.('.node-search-preview')&&!button.current?.contains(target))onClose(false)};
    const escape=(event:globalThis.KeyboardEvent)=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();onClose(true)}};
    const moved=(event:PointerEvent)=>{pointer.current={x:event.clientX,y:event.clientY}};
    document.addEventListener('pointerdown',outside);document.addEventListener('keydown',escape,true);document.addEventListener('pointermove',moved);
    return ()=>{alive.current=false;document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',escape,true);document.removeEventListener('pointermove',moved);keep();if(openTimer.current)clearTimeout(openTimer.current);pagination.current?.abort()};
  },[]);
  useLayoutEffect(()=>{
    const anchor=button.current?.closest('.workspace-actions')??button.current;if(!anchor)return;
    let frame=0;
    const measure=()=>{
      const size={width:innerWidth,height:innerHeight},next=searchPlacement(bounds(anchor.getBoundingClientRect()),size);
      setScreen(old=>old.width===size.width&&old.height===size.height?old:size);
      setPlacement(old=>old.left===next.left&&old.top===next.top&&old.width===next.width&&old.maxHeight===next.maxHeight?old:next);
    };
    measure();const observer=new ResizeObserver(measure);observer.observe(anchor);
    window.addEventListener('resize',measure);
    // Toolbar moves with the assistant animation; measure during that short transition.
    const until=performance.now()+500;const tick=()=>{measure();if(performance.now()<until)frame=requestAnimationFrame(tick)};frame=requestAnimationFrame(tick);
    return ()=>{observer.disconnect();window.removeEventListener('resize',measure);cancelAnimationFrame(frame)};
  },[layoutKey]);
  useEffect(()=>{
    const query=JSON.stringify([projectId,search,kind]);
    if(displayedQuery.current!==query){setData(null);displayedQuery.current=query}
    const abort=new AbortController(),current=++identity.current;pagination.current?.abort();setMore(false);setLoading(true);setError('');clearPreview();
    // Same-query refresh retains its rows and scroll position.
    setActive(null);
    const timer=setTimeout(()=>{void cachedQuery(`search:${projectId}:${dependency}:${search}:${kind}:${refresh}`,
      ()=>searchNodes(projectId,{search,kind:kind||null,limit:50}),abort.signal).then(value=>{
      if(!abort.signal.aborted&&current===identity.current)setData(value);
    }).catch(error=>{if(!abort.signal.aborted)setError(error instanceof Error?error.message:'搜索暂时不可用。')})
      .finally(()=>{if(!abort.signal.aborted)setLoading(false)})},search?120:0);
    return ()=>{clearTimeout(timer);abort.abort();pagination.current?.abort()};
  },[projectId,dependency,search,kind,refresh]);
  useLayoutEffect(()=>{
    const point=pointer.current;if(!data||!point)return;
    const element=document.elementFromPoint(point.x,point.y)?.closest<HTMLElement>('[data-search-node]');
    const entry=data.items.find(x=>x.node.id===element?.dataset.searchNode);
    if(entry&&element&&root.current?.contains(element))hover(entry,element,true);
  },[data]);
  async function loadMore(){
    if(!data?.nextAfter||loading||more)return;
    const current=identity.current,abort=new AbortController();pagination.current=abort;setMore(true);setError('');
    try{const next=await searchNodes(projectId,{search,kind:kind||null,limit:50,after:data.nextAfter,changeCursor:data.changeCursor},abort.signal);
      if(!abort.signal.aborted&&current===identity.current)setData(old=>old?{...next,items:[...old.items,...next.items]}:next);
    }catch(error){if(!abort.signal.aborted){if(error instanceof SubmissionError&&error.code==='SNAPSHOT_CHANGED')setRefresh(n=>n+1);else setError(error instanceof Error?error.message:'搜索暂时不可用。')}}
    finally{if(!abort.signal.aborted&&current===identity.current)setMore(false)}
  }
  async function locate(id:string){
    if(locating.current)return;locating.current=true;clearPreview();
    try{
      if(!await onLocate(id)&&alive.current)notifications.notify({projectId,key:'search-locate',level:'warning',message:'节点暂时无法定位，请检查当前编辑或同步状态。'});
      // Canvas location schedules focus for the next frame; restore search after it.
      requestAnimationFrame(()=>{if(alive.current)input.current?.focus({preventScroll:true})});
    }
    finally{locating.current=false}
  }
  function navigate(event:React.KeyboardEvent){
    if(event.target instanceof Element&&event.target.closest('.search-types,.search-more,.search-retry'))return;
    const items=data?.items??[];if(!items.length)return;
    if(event.key==='ArrowDown'||event.key==='ArrowUp'){
      event.preventDefault();event.stopPropagation();
      const current=items.findIndex(x=>x.node.id===active),index=current<0?(event.key==='ArrowDown'?0:items.length-1):(current+(event.key==='ArrowDown'?1:-1)+items.length)%items.length;
      const entry=items[index],element=root.current?.querySelector<HTMLElement>(`[data-search-node="${entry.node.id}"]`);
      if(element){element.scrollIntoView({block:'nearest'});hover(entry,element,true)}
    }else if(event.key==='Enter'&&active){event.preventDefault();event.stopPropagation();void locate(active)}
  }
  const entry=data?.items.find(x=>x.node.id===hovered),asset=entry?.asset;
  const ratio=asset&&['image','video','motion'].includes(asset.kind)&&'width' in asset.metadata&&'height' in asset.metadata?asset.metadata.width/asset.metadata.height:1;
  const preview=searchPreviewPlacement({x:placement.left,y:placement.top,width:placement.width,height:placement.maxHeight},rowBox,ratio,
    {...screen,height:Math.max(1,screen.height-SEARCH_BOTTOM_CLEARANCE+12)});
  const labels=new Map(nodeTypes.map(({definition})=>[definition.kind,definition.displayName]));
  const order=['image','video','audio','text'];
  const kinds=[...new Set([...nodeTypes.filter(t=>t.availability.available||!!data?.counts[t.definition.kind]).map(t=>t.definition.kind),...Object.keys(data?.counts??{})])]
    .sort((a,b)=>(order.includes(a)?order.indexOf(a):order.length)-(order.includes(b)?order.indexOf(b):order.length));
  const total=Object.values(data?.counts??{}).reduce((a,b)=>a+b,0);
  return createPortal(<>
    <div ref={root} id="node-search-panel" className="node-search" role="dialog" aria-label="搜索节点" style={placement} onKeyDown={navigate}>
      <label className="node-search-input"><Icon name="search"/><input ref={input} aria-label="搜索节点" placeholder="搜索节点…" maxLength={200} value={search}
        onChange={event=>setSearch(event.target.value)} aria-controls="node-search-results" aria-activedescendant={active?`search-node-${active}`:undefined}/></label>
      <div className="search-types" role="group" aria-label="节点类型">
        <button type="button" aria-pressed={!kind} className={!kind?'is-current':''} onClick={()=>setKind('')}>全部 <span>{total}</span></button>
        {kinds.map(value=><button type="button" key={value} aria-pressed={kind===value} className={kind===value?'is-current':''} onClick={()=>setKind(value)}>{labels.get(value)??value} <span>{data?.counts[value]??0}</span></button>)}
      </div>
      <div id="node-search-results" className="search-results" role="list" aria-label="节点搜索结果" aria-busy={loading||more} onScroll={clearPreview}>
        {loading&&<p className="search-status" role="status">正在搜索…</p>}
        {error&&<p className="search-status">{error} <button type="button" className="search-retry" onClick={()=>setRefresh(n=>n+1)}>重试</button></p>}
        {!loading&&!error&&data?.items.length===0&&<p className="search-status">{search||kind?'没有匹配的节点。':'画布上还没有节点。'}</p>}
        {data?.items.map((entry,index)=><div role="listitem" id={`search-node-${entry.node.id}`} key={entry.node.id} data-search-node={entry.node.id} data-current-result={entry.node.currentResultVersionId??''}
          className={`search-row${active===entry.node.id?' is-active':''}`} onPointerEnter={event=>hover(entry,event.currentTarget)} onPointerLeave={leave}>
          <button type="button" className="search-result" aria-label={`定位节点：${entry.node.title}`} onClick={()=>void locate(entry.node.id)}
            onFocus={event=>hover(entry,event.currentTarget.parentElement!,true)} onBlur={event=>{if(!event.currentTarget.parentElement?.contains(event.relatedTarget))leave()}}>
            <Thumbnail entry={entry} index={index}/><span className="search-result-info"><strong>{entry.node.title}</strong><small>{labels.get(entry.node.kind)??entry.node.kind}{entry.asset?'':' · 暂无内容'}</small></span>
            <span className="search-locate" aria-hidden="true"><Icon name="locate"/></span>
          </button>
        </div>)}
        {!!data?.nextAfter&&<button type="button" className="search-more" disabled={loading||more} onClick={()=>void loadMore()}>{more?'正在读取…':'加载更多'}</button>}
      </div>
    </div>
    {entry&&asset&&<HoverPreview key={`${entry.node.id}:${asset.id}`} entry={entry} style={preview} onEnter={keep} onLeave={leave}/>}
  </>,document.body);
}
