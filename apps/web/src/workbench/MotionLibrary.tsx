import {useEffect,useLayoutEffect,useMemo,useRef,useState} from 'react';
import type {MotionLibraryItem,MotionLibraryListResponse,MotionLibraryGetResponse,MotionLibraryDeleteRequest} from '@opendirector/contracts';
import {listMotionLibrary,getMotionLibrary,deleteMotionLibrary,libraryMotionSource} from '../client/motionLibrary';
import {SubmissionError} from '../client/local';
import {MotionSourcePreview} from '../motion/MotionPreview';
import {Dialog} from '../ui/Dialog';
import {Icon} from '../ui/Icon';
import {useNotifications} from '../notifications/Notifications';
import './library.css';
import './skills.css';
import './motion-library.css';

function LibraryPreview({item,detail=false}:{item:MotionLibraryItem;detail?:boolean}){
  const source=useMemo(()=>libraryMotionSource(item),[item.libraryId,item.version,item.fingerprint]);
  return <MotionSourcePreview key={source.key} source={source} id={`${detail?'detail':'card'}:${source.key}`}/>;
}
const errorMessage=(e:unknown)=>e instanceof Error?e.message:'动效库暂时不可用。';
function ratio(item:MotionLibraryItem){let a=item.width,b=item.height;while(b){const r=a%b;a=b;b=r}return `${item.width/a}:${item.height/a}`}
export function MotionLibrary({projectId,onClose,onAdd,onSelect,initialItem}:{projectId:string;onClose:()=>void;onAdd:(item:MotionLibraryItem)=>Promise<void>;onSelect?:(item:MotionLibraryItem)=>void;initialItem?:MotionLibraryItem}){
  const notices=useNotifications(),[source,setSource]=useState<'all'|'builtin'|'user'>('all'),[search,setSearch]=useState(''),[refresh,setRefresh]=useState(0);
  const [page,setPage]=useState<MotionLibraryListResponse|null>(null),[selection,setSelection]=useState<MotionLibraryItem|null>(initialItem??null);
  const [detail,setDetail]=useState<MotionLibraryGetResponse|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false),[more,setMore]=useState(false);
  const list=useRef<HTMLDivElement>(null),scroll=useRef(0),generation=useRef(0),lock=useRef(false),alive=useRef(true);
  const pendingKey='opendirector-motion-library-delete', [pending,setPending]=useState<MotionLibraryDeleteRequest|null>(()=>{
    try{return JSON.parse(sessionStorage.getItem(pendingKey)??'null')}catch{return null}});
  const [confirmation,setConfirmation]=useState<string|undefined>();const confirmationKey=useRef('motion-library-delete-confirm:'+crypto.randomUUID());
  useEffect(()=>{alive.current=true;return()=>{alive.current=false;notices.dismissKey(confirmationKey.current)}},[]);
  useEffect(()=>{const token=++generation.current,abort=new AbortController();setError('');setPage(null);
    const timer=setTimeout(()=>void listMotionLibrary({contractVersion:1,source,search,after:null,limit:40},abort.signal).then(value=>{
      if(!abort.signal.aborted&&generation.current===token)setPage(value)
    }).catch(e=>{if(!abort.signal.aborted)setError(errorMessage(e))}),100);
    return()=>{clearTimeout(timer);abort.abort()};
  },[source,search,refresh]);
  useEffect(()=>{setDetail(null);if(!selection)return;const abort=new AbortController();setError('');
    void getMotionLibrary({contractVersion:1,libraryId:selection.libraryId,version:selection.version},abort.signal).then(value=>{
      if(value.item.fingerprint!==selection.fingerprint)throw Error('动效库版本内容已变化，请返回刷新。');
      if(!abort.signal.aborted)setDetail(value)
    }).catch(e=>{if(!abort.signal.aborted)setError(errorMessage(e))});return()=>abort.abort();
  },[selection?.libraryId,selection?.version,refresh]);
  useLayoutEffect(()=>{if(!selection&&list.current)list.current.scrollTop=scroll.current},[selection,page]);
  function cancel(){setConfirmation(undefined);notices.dismissKey(confirmationKey.current)}
  function feedback(e:unknown){const text=errorMessage(e);setError(text);notices.notify({projectId,key:'motion-library-error',level:'error',message:text,anchorId:'motion-library'})}
  async function remove(request:MotionLibraryDeleteRequest){
    if(lock.current)return;lock.current=true;setBusy(true);cancel();
    try{sessionStorage.setItem(pendingKey,JSON.stringify(request));setPending(request);await deleteMotionLibrary(request);
      sessionStorage.removeItem(pendingKey);setPending(null);if(!alive.current)return;
      setSelection(null);setRefresh(n=>n+1);notices.notify({projectId,key:'motion-library-deleted',level:'success',message:'动效已从我的动效中删除。'});
    }catch(e){if(e instanceof SubmissionError){sessionStorage.removeItem(pendingKey);setPending(null)}feedback(e)}
    finally{lock.current=false;if(alive.current)setBusy(false)}
  }
  function confirmDelete(){if(!detail)return;const item=detail.item,id='motion-library-confirm-'+crypto.randomUUID();setConfirmation(id);
    notices.notify({projectId,key:confirmationKey.current,level:'warning',message:`删除「${item.name}」？已有工程节点和已接受任务仍保留，未提交引用须重新选择。`,confirmation:{id,title:'删除动效',onCancel:cancel},
      actions:[{label:'确认删除',run:()=>remove({contractVersion:1,operationId:crypto.randomUUID(),libraryId:item.libraryId,expectedVersion:item.version})},{label:'取消',run:cancel}]});
  }
  async function add(){if(!detail||lock.current)return;if(onSelect){onSelect(detail.item);return}lock.current=true;setBusy(true);setError('');
    try{await onAdd(detail.item)}catch(e){feedback(e)}finally{lock.current=false;if(alive.current)setBusy(false)}}
  async function loadMore(){if(!page?.nextCursor||more)return;const token=generation.current;setMore(true);
    try{const next=await listMotionLibrary({contractVersion:1,source,search,after:page.nextCursor,limit:40});if(token===generation.current)setPage(old=>old?{...next,items:[...old.items,...next.items]}:next)}
    catch(e){if(token===generation.current)feedback(e)}finally{if(alive.current&&token===generation.current)setMore(false)}}
  return <Dialog id="motion-library" title="动效库" className="material-library motion-library" onClose={onClose} busy={busy} ownedRegionId={confirmation} onEscape={confirmation?cancel:onClose}>
    {pending&&<p className="skill-pending" role="status">删除结果需核对。<button type="button" disabled={busy} onClick={()=>void remove(pending)}>核对原操作</button></p>}
    {selection?<><div className="skill-detail-heading"><button type="button" className="library-back" disabled={busy} onClick={()=>{cancel();setSelection(null);setError('')}}><Icon name="chevron"/>返回动效库</button><strong>{selection.name}</strong></div>
      {detail&&<div className="motion-library-metadata"><span>{detail.item.source==='builtin'?'内置动效':'我的动效'}</span><span>{ratio(detail.item)}</span><span>{detail.item.width} × {detail.item.height}</span><span>{Number((detail.item.duration/detail.item.ticksPerSecond).toFixed(3))} 秒</span>{detail.item.description&&<p>{detail.item.description}</p>}</div>}
      <div className="motion-library-detail-preview">{detail?<LibraryPreview item={detail.item} detail/>:!error&&<p role="status">正在读取动效…</p>}</div>
      {error&&<p className="library-error" role="alert">{error}<button onClick={()=>setRefresh(n=>n+1)}>重新读取</button></p>}
      <footer className="library-footer"><div className="library-actions">{detail?.item.source==='user'&&<button type="button" className="danger-button library-delete" disabled={busy||!!pending} onClick={confirmDelete}>删除</button>}
        <button type="button" className="secondary-button" disabled={!detail||busy||!!pending} onClick={()=>void add()}>{busy?'处理中…':onSelect?'用作参考':'添加'}</button></div></footer>
    </>:<><div className="library-navigation skill-navigation"><nav className="library-types" aria-label="动效来源">{([['all','全部'],['builtin','内置动效'],['user','我的动效']] as const).map(([key,label])=><button type="button" key={key} aria-pressed={source===key} onClick={()=>{scroll.current=0;setSource(key)}}>{label}</button>)}</nav>
      <label className="library-search"><Icon name="search"/><input aria-label="搜索动效名称和说明" value={search} maxLength={200} onChange={e=>{scroll.current=0;setSearch(e.target.value)}} placeholder="搜索"/></label>
      <button type="button" className="tool-button library-refresh" aria-label="刷新动效库" title="刷新动效库" onClick={()=>setRefresh(n=>n+1)}><Icon name="refresh"/></button></div>
      <div ref={list} className="library-content motion-library-list" role="list" onScroll={e=>{scroll.current=e.currentTarget.scrollTop}}>
        {error&&<p className="library-error" role="alert">{error}</p>}
        {!page?!error&&<p role="status">正在读取动效…</p>:page.total===0?<p className="skill-empty">{search?'没有符合条件的动效。':source==='user'?'暂无我的动效，可从画布动效节点保存到动效库。':'暂无动效。'}</p>:page.items.map(item=><div className="motion-library-card" role="listitem" key={`${item.libraryId}:${item.version}`}>
          <button type="button" className="motion-library-card-title" title={item.name} onClick={()=>setSelection(item)}>{item.name}</button>
          <div className="motion-library-card-preview" onClick={e=>{if(!(e.target as Element).closest('.node-playback,.motion-preview-error'))setSelection(item)}}><LibraryPreview item={item}/></div>
        </div>)}
        {page?.nextCursor&&<button type="button" className="secondary-button library-more" disabled={more} onClick={()=>void loadMore()}>加载更多动效</button>}
      </div></>}
  </Dialog>;
}
