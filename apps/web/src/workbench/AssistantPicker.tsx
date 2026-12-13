import {forwardRef,useEffect,useImperativeHandle,useLayoutEffect,useRef,useState,type RefObject} from 'react';
import {createPortal} from 'react-dom';
import type {AssistantComposerPart,SkillsListResponse} from '@opendirector/contracts';
import type {WorkspaceView} from '../client/workspace';
import {sessionFetch,assetThumbnailUrl} from '../client/local';
import {checked} from '../client/contracts';
import {Icon} from '../ui/Icon';
import {nodeIcons,referenceNodeCategories} from './nodePresentation';
import './generation.css';
import {referenceReadNote,type MediaInputs} from './assistantMedia';
import {nodeReference} from './assistantSelection';
export interface AssistantPickerHandle {confirm:()=>void;navigate:(key:string)=>boolean}
export const AssistantPicker=forwardRef<AssistantPickerHandle,{symbol:string;search:string;mediaInputs:MediaInputs|undefined;view:WorkspaceView;anchor:RefObject<HTMLElement|null>;onSelect:(p:Exclude<AssistantComposerPart,{type:'text'}>)=>void;onClose:()=>void;onSkills:()=>void;onInputFocus:()=>void}>(function AssistantPicker({symbol,search,mediaInputs,view,anchor,onSelect,onClose,onSkills,onInputFocus},ref){
  const [kind,setKind]=useState('all'),[active,setActive]=useState(0),[skills,setSkills]=useState<SkillsListResponse|null>(null),[error,setError]=useState(''),[more,setMore]=useState(false),[refresh,setRefresh]=useState(0),[bounds,setBounds]=useState({left:20,top:80,width:420,height:360});
  const pendingMoves=useRef(0);
  const generation=useRef(0),list=useRef<HTMLDivElement>(null),root=useRef<HTMLElement>(null),pid=view.snapshot?.project.id;
  const kinds=referenceNodeCategories;
  useLayoutEffect(()=>{const measure=()=>{const b=anchor.current?.getBoundingClientRect();if(!b)return;const height=Math.min(380,Math.max(140,b.top-24)),width=Math.min(460,innerWidth-24);setBounds({left:Math.max(12,Math.min(b.left,innerWidth-width-12)),top:Math.max(12,b.top-height-10),width,height})};measure();window.addEventListener('resize',measure);return()=>window.removeEventListener('resize',measure)},[anchor]);
  async function read(after:SkillsListResponse['nextCursor'],signal?:AbortSignal){
    const response=await sessionFetch('/api/v1/skills/list',{method:'POST',signal,headers:{'Content-Type':'application/json'},body:JSON.stringify({contractVersion:1,search,source:'all',after,limit:50})});
    if(!response.ok)throw Error('技能目录暂时无法读取，请重试。');return checked<SkillsListResponse>('SkillsListResponse',await response.json());
  }
  useEffect(()=>{generation.current++;pendingMoves.current=0;setMore(false);setActive(0);setSkills(null);setError('');if(symbol!=='$')return;const abort=new AbortController();const timer=setTimeout(()=>void read(null,abort.signal).then(v=>{if(!abort.signal.aborted){setSkills(v);setActive(v.items.length?((pendingMoves.current%v.items.length)+v.items.length)%v.items.length:0);pendingMoves.current=0}}).catch(e=>{if(!abort.signal.aborted)setError(e.message)}),100);return()=>{clearTimeout(timer);abort.abort()}},[symbol,search,pid,refresh]);
  const nodes=(view.snapshot?.nodes??[]).filter(n=>n.presentation.visible&&(kind==='all'||n.kind===kind)&&n.title.toLocaleLowerCase().includes(search.toLocaleLowerCase()));
  const options:Exclude<AssistantComposerPart,{type:'text'}>[]=symbol==='@'?nodes.flatMap(n=>{const token=nodeReference(n);return token?[token]:[]}):(skills?.items??[]).map(s=>({type:'skill',skillId:s.skillId,version:s.version,label:s.name}));
  useEffect(()=>setActive(0),[kind,search]);
  useEffect(()=>setActive(v=>Math.min(v,Math.max(0,options.length-1))),[options.length]);
  useEffect(()=>{list.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({block:'nearest'})},[active,kind,search,options.length]);
  function confirm(){if(!error&&options[active])onSelect(options[active])}
  function move(delta:number){if(symbol==='$'&&!skills){pendingMoves.current+=delta;return}setActive(i=>options.length?(i+delta+options.length)%options.length:0)}
  function navigate(key:string){
    if(key==='ArrowDown'||key==='ArrowUp'){move(key==='ArrowDown'?1:-1);return true}
    if(symbol==='@'&&(key==='ArrowLeft'||key==='ArrowRight')){setKind(kinds[(kinds.findIndex(k=>k[0]===kind)+(key==='ArrowRight'?1:-1)+kinds.length)%kinds.length][0]);return true}
    return false;
  }
  useImperativeHandle(ref,()=>({confirm,navigate}));
  useEffect(()=>{const outside=(e:PointerEvent)=>{if(e.target instanceof Node&&!root.current?.contains(e.target)&&!anchor.current?.contains(e.target))onClose()};document.addEventListener('pointerdown',outside);return()=>document.removeEventListener('pointerdown',outside)},[onClose]);
  async function loadMore(){if(more||!skills?.nextCursor)return;const token=generation.current;setMore(true);try{const value=await read(skills.nextCursor);if(token===generation.current)setSkills(old=>old?{...value,items:[...old.items,...value.items]}:value)}catch(e){if(token===generation.current)setError(e instanceof Error?e.message:'目录读取失败')}finally{if(token===generation.current)setMore(false)}}
  useEffect(()=>()=>{generation.current++},[]);
  return createPortal(<section ref={root} className="generation-picker assistant-input-picker" role="dialog" aria-label={symbol==='@'?'引用画布节点':'选择技能'} style={bounds} tabIndex={-1}
    onKeyDown={e=>{if(e.nativeEvent.isComposing||e.nativeEvent.keyCode===229)return;if(e.key==='Escape'){e.preventDefault();e.stopPropagation();onClose()}if(!e.altKey&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&navigate(e.key)){e.preventDefault();e.stopPropagation();root.current?.focus({preventScroll:true})}if(e.key==='Enter'&&e.target===e.currentTarget){e.preventDefault();e.stopPropagation();confirm()}}}>
    <header><strong>{symbol==='@'?'引用画布节点':'选择技能'}</strong><button type="button" aria-label="关闭选择" onClick={onClose}><Icon name="close"/></button></header>
    {symbol==='@'&&<nav aria-label="参考类型">{kinds.map(([id,label])=><button key={id} type="button" aria-pressed={kind===id} onClick={()=>{setKind(id);onInputFocus()}}>{label}</button>)}</nav>}
    <div ref={list} className="generation-picker-list" role="listbox" aria-label={symbol==='@'?'可用参考节点':'可用技能'}>
      {error?<p role="alert">{error}<button type="button" onClick={()=>setRefresh(n=>n+1)}>重新读取</button></p>:symbol==='$'&&!skills?<p>正在读取…</p>:!options.length?<p>{symbol==='@'?'暂无符合条件的节点':'暂无符合条件的技能，请先到技能库上传'}</p>:options.map((p,i)=>{
        const node=p.type==='reference'?view.snapshot?.nodes.find(n=>n.id===p.nodeId):null,result=node&&view.snapshot?.resultVersions.find(r=>r.id===node.currentResultVersionId),asset=result&&view.snapshot?.assets.find(a=>a.id===result.asset.assetId),meta=p.type==='skill'?skills?.items.find(s=>s.skillId===p.skillId):null;
        return <button key={p.type==='reference'?p.nodeId:p.type==='skill'?p.skillId:p.libraryId} type="button" role="option" aria-selected={active===i} onMouseMove={()=>setActive(i)} onClick={()=>onSelect(p)}>
          <span className="generation-picker-thumb">{asset?.kind==='image'?<img src={assetThumbnailUrl(asset.projectId,asset.id)} alt=""/>:<Icon name={p.type==='reference'?nodeIcons[p.kind]??'node':'sparkles'}/>}</span><span><strong>{p.label}</strong><small>{p.type==='reference'?referenceReadNote(p.kind,!!asset,mediaInputs):meta?.description??''}</small></span>
        </button>;
      })}
      {symbol==='$'&&skills?.nextCursor&&<button type="button" disabled={more} onClick={()=>void loadMore()}>加载更多技能</button>}
    </div><footer>{symbol==='$'&&<button type="button" onClick={onSkills}>打开技能库</button>}↑↓ 选择 · {symbol==='@'?'←→ 分类 · ':''}Enter 确定 · Esc 关闭</footer>
  </section>,document.body);
});
