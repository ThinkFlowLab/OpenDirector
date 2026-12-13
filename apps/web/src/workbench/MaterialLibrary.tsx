import {useEffect,useRef,useState} from 'react';
import type {CoreProject,FilesAssetEntry,FilesAssetListResponse,FilesAssetSummaryResponse,ProjectAsset} from '@opendirector/contracts';
import type {WorkspaceView,WorkspaceController} from '../client/workspace';
import {readWorkspace} from '../client/workspace';
import {assetQuery,downloadAssets,inspectAssetFile} from '../client/assets';
import {SubmissionError} from '../client/local';
import {Dialog} from '../ui/Dialog';
import {Icon} from '../ui/Icon';
import {nodeIcons} from './nodePresentation';
import {PreviewMedia} from './PreviewMedia';
import {libraryRequest} from './libraryRequests';
import {useNotifications} from '../notifications/Notifications';
import './library.css';
import {MediaThumbnail} from './MediaThumbnail';
import {DeleteAssetsDialog} from './DeleteAssetsDialog';

const kinds={image:'图片',video:'视频',audio:'音频',text:'文本',motion:'动效'};
const message=(e:unknown)=>e instanceof Error?e.message:'素材暂时无法读取。';
type FileState='checking'|'available'|'missing'|'corrupt'|'failed'|'deleted';
function useVisible(){
  const ref=useRef<HTMLDivElement>(null),[visible,setVisible]=useState(false);
  useEffect(()=>{const observer=new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting)){setVisible(true);observer.disconnect()}});
    if(ref.current)observer.observe(ref.current);return ()=>observer.disconnect()},[]);
  return {ref,visible};
}
function Thumbnail({asset,onFailure}:{asset:ProjectAsset|null;onFailure?:()=>void}){
  const [failed,setFailed]=useState(false);useEffect(()=>setFailed(false),[asset?.id]);
  if(!asset||failed)return <Icon name={asset?nodeIcons[asset.kind]??'node':'group'}/>;
  return ['image','video','motion'].includes(asset.kind)?<MediaThumbnail asset={asset} onFailure={()=>{setFailed(true);onFailure?.()}}/>:<Icon name={nodeIcons[asset.kind]??'node'}/>;
}
function ProjectCard({project,targetId,refresh,cursor,onEnter}:{project:CoreProject;targetId:string;refresh:number;cursor:number;onEnter:()=>void}){
  const {ref,visible}=useVisible(),[summary,setSummary]=useState<FilesAssetSummaryResponse|null>(null),[error,setError]=useState('');
  const observation=project.id===targetId?cursor:0;
  useEffect(()=>{
    if(!visible)return;const abort=new AbortController();setError('');
    void libraryRequest(abort.signal,()=>assetQuery(project.id,'asset.summary',{},abort.signal))
      .then(value=>{if(!abort.signal.aborted)setSummary(value)}).catch(e=>{if(!abort.signal.aborted)setError(message(e))});
    return ()=>abort.abort();
  },[project.id,visible,refresh,observation]);
  return <div ref={ref} className="library-project" role="listitem" data-library-project={project.id}>
    <button type="button" aria-label={`浏览画布：${project.name}`} onClick={onEnter}>
      <div className="library-cover" key={refresh}>{visible&&<Thumbnail asset={summary?.cover?.asset??null}/>}</div>
      <strong title={project.name}>{project.name}</strong><small>{error?'暂时无法读取，点击重试':summary?`共 ${summary.total} 个素材`:'正在读取素材数量…'}{project.id===targetId?' · 当前画布':''}</small>
    </button>
  </div>;
}
function AssetCard({entry,selected,state,onToggle,onUnavailable}:{entry:FilesAssetEntry;selected:boolean;state:FileState|undefined;onToggle:()=>void;onUnavailable:()=>void}){
  const {ref,visible}=useVisible(),[hover,setHover]=useState(false),[focused,setFocused]=useState(false);
  useEffect(()=>{if(visible&&ref.current?.matches(':hover'))setHover(true)},[visible]);
  const asset=entry.asset,preview=visible&&(hover||focused)&&!['missing','corrupt','failed','deleted'].includes(state??'');
  const seconds='duration' in asset.metadata?asset.metadata.duration.ticks/asset.metadata.duration.ticksPerSecond:null;
  return <div ref={ref} role="listitem" data-asset-id={asset.id} className={`library-asset${selected?' is-selected':''}${preview?' is-previewing':''}`}
    onPointerEnter={()=>setHover(true)} onPointerMove={()=>{if(!hover)setHover(true)}} onPointerLeave={()=>setHover(false)} onFocus={()=>setFocused(true)} onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget))setFocused(false)}}
    onClick={event=>{const selection=window.getSelection();if(selection&&!selection.isCollapsed&&ref.current?.contains(selection.anchorNode))return;
      if(event.target instanceof Element&&event.target.closest('.node-playback'))return;onToggle()}}>
    <div className="library-thumbnail">
      {preview?<PreviewMedia asset={asset} id={`library:${asset.projectId}:${asset.id}`} nodeId={asset.provenance.originNode.nodeId} hoverActive={hover} onFailure={failed=>{if(failed)onUnavailable()}}/>:
        visible?<Thumbnail asset={asset} onFailure={onUnavailable}/>:null}
      {seconds!==null&&!preview&&<span className="library-duration">{Math.floor(seconds/60)}:{String(Math.floor(seconds%60)).padStart(2,'0')}</span>}
      {state&&['missing','corrupt','failed','deleted'].includes(state)&&<span className="library-missing">{state==='deleted'?'素材已删除':state==='missing'?'文件已缺失':state==='corrupt'?'校验失败':'暂不可用'}</span>}
    </div>
    <button type="button" className="library-selection" aria-label={`选择素材：${asset.name}`} aria-pressed={selected}>
      <span className="library-check" aria-hidden="true">{selected&&<Icon name="check"/>}</span><strong title={asset.name}>{asset.name}</strong>
    </button>
    <small className="library-origin" title={`${entry.origin.currentTitle??entry.origin.titleAtCreation} · ${asset.createdAt}`}>
      {entry.origin.currentTitle??entry.origin.titleAtCreation} · {new Date(asset.createdAt).toLocaleString()}
    </small>
  </div>;
}

interface Props {view:WorkspaceView;controller:WorkspaceController;onClose:()=>void;onLocate:(ids:string[])=>Promise<void>;onAdd:(assets:ProjectAsset[])=>Promise<void>}
export function MaterialLibrary({view,controller,onClose,onLocate,onAdd}:Props){
  const target=view.snapshot!.project;
  const notifications=useNotifications(),searchInput=useRef<HTMLInputElement>(null);
  const [source,setSource]=useState<CoreProject|null>(null),[projects,setProjects]=useState(view.workspace?.projects??[]);
  const [issues,setIssues]=useState<string[]>([]),[catalogError,setCatalogError]=useState('');
  const [search,setSearch]=useState(''),[kind,setKind]=useState(''),[refresh,setRefresh]=useState(0);
  const [data,setData]=useState<FilesAssetListResponse|null>(null),[loading,setLoading]=useState(false),[more,setMore]=useState(false),[error,setError]=useState('');
  const [selected,setSelected]=useState<Map<string,FilesAssetEntry>>(()=>new Map()),[files,setFiles]=useState<Record<string,FileState>>({});
  const [downloading,setDownloading]=useState(false),[adding,setAdding]=useState(false),submitting=useRef(false);
  const [deleteIds,setDeleteIds]=useState<string[]|null>(null);
  const generation=useRef(0),pagination=useRef<AbortController|null>(null),download=useRef<AbortController|null>(null),alive=useRef(true);
  const sourceId=source?.id,observation=sourceId===target.id?view.snapshot!.changeCursor:0;
  useEffect(()=>controller.subscribeReceipts((receipt,command)=>{
    if(command.command!=='assets.delete'||receipt.outcome!=='applied'||receipt.projectId!==sourceId)return;
    const removed=new Set(command.payload.assetIds);
    setSelected(old=>new Map([...old].filter(([id])=>!removed.has(id))));setDeleteIds(null);setFiles({});setRefresh(n=>n+1);
  }),[controller,sourceId]);
  useEffect(()=>{
    if(sourceId!==target.id)return;
    const removed=new Set(view.snapshot!.assetDeletions.map(record=>record.assetId));
    setSelected(old=>[...old.keys()].some(id=>removed.has(id))?new Map([...old].filter(([id])=>!removed.has(id))):old);
  },[sourceId,observation,target.id]);
  useEffect(()=>{searchInput.current?.focus({preventScroll:true})},[sourceId]);
  useEffect(()=>{alive.current=true;return ()=>{alive.current=false;pagination.current?.abort();download.current?.abort()}},[]);
  useEffect(()=>{
    const abort=new AbortController();setCatalogError('');
    void readWorkspace(abort.signal).then(value=>{if(!abort.signal.aborted){setProjects(value.projects);setIssues(value.issues.map(i=>`${i.directory}：${i.message}`))}})
      .catch(e=>{if(!abort.signal.aborted)setCatalogError(message(e))});return ()=>abort.abort();
  },[refresh]);
  useEffect(()=>{
    const abort=new AbortController(),current=++generation.current;pagination.current?.abort();setMore(false);setError('');setData(null);
    if(!sourceId){setLoading(false);return ()=>abort.abort()}
    setLoading(true);const timer=setTimeout(()=>{void assetQuery(sourceId,'asset.list',{search,kind:kind||null,limit:50},abort.signal)
      .then(value=>{if(!abort.signal.aborted&&current===generation.current)setData(value)})
      .catch(e=>{if(!abort.signal.aborted)setError(message(e))}).finally(()=>{if(!abort.signal.aborted)setLoading(false)})},100);
    return ()=>{clearTimeout(timer);abort.abort();pagination.current?.abort()};
  },[sourceId,search,kind,refresh,observation]);
  // Keep hidden selections across filtering. Revalidate their metadata and file state on refresh/sync.
  const selectionKey=[...selected.keys()].sort().join(':');
  useEffect(()=>{
    if(!sourceId||!selected.size)return;const abort=new AbortController();
    const ids=[...selected.keys()];setFiles(old=>({...old,...Object.fromEntries(ids.map(id=>[id,'checking']))}));
    for(const id of ids)void libraryRequest(abort.signal,async()=>{
      const value=await assetQuery(sourceId,'asset.get',{assetId:id},abort.signal);
      const state=await inspectAssetFile(sourceId,id,abort.signal);
      if(!abort.signal.aborted){setSelected(old=>old.has(id)?new Map(old).set(id,value.entry):old);setFiles(old=>({...old,[id]:state}))}
    }).catch(()=>{if(!abort.signal.aborted)setFiles(old=>({...old,[id]:'failed'}))});
    return ()=>abort.abort();
  },[sourceId,selectionKey,refresh,observation]);
  function enter(project:CoreProject|null){download.current?.abort();pagination.current?.abort();++generation.current;setDownloading(false);setData(null);setError('');setLoading(!!project);setSource(project);setSelected(new Map());setFiles({});setSearch('');setKind('')}
  function toggle(entry:FilesAssetEntry){
    if(downloading||submitting.current)return;
    if(!selected.has(entry.asset.id)&&selected.size>=200){notifications.notify({projectId:target.id,key:'library-selection-limit',level:'warning',message:'单次最多选择 200 个素材，请分批操作。'});return}
    setSelected(old=>{const next=new Map(old);if(next.has(entry.asset.id))next.delete(entry.asset.id);else next.set(entry.asset.id,entry);return next});
  }
  async function loadMore(){
    if(!sourceId||!data?.nextAfter||loading||more)return;const current=generation.current,abort=new AbortController();pagination.current=abort;setMore(true);
    try{const next=await assetQuery(sourceId,'asset.list',{search,kind:kind||null,limit:50,after:data.nextAfter,changeCursor:data.changeCursor},abort.signal);
      if(!abort.signal.aborted&&current===generation.current)setData(old=>old?{...next,items:[...old.items,...next.items]}:next);
    }catch(e){if(!abort.signal.aborted){if(e instanceof SubmissionError&&e.code==='SNAPSHOT_CHANGED')setRefresh(n=>n+1);else setError(message(e))}}
    finally{if(!abort.signal.aborted&&current===generation.current)setMore(false)}
  }
  async function save(){
    if(!sourceId||!selected.size||downloading||[...selected.values()].some(entry=>entry.asset.kind==='motion'))return;const abort=new AbortController();download.current=abort;setDownloading(true);setError('');
    try{await downloadAssets(sourceId,[...selected.keys()],abort.signal)}catch(e){if(!abort.signal.aborted&&alive.current){setError(message(e));notifications.notify({projectId:target.id,key:'library-download',level:'error',message:message(e)})}}
    finally{if(!abort.signal.aborted&&alive.current)setDownloading(false)}
  }
  async function add(){
    if(!sourceId||!selected.size||submitting.current||downloading||view.saving||view.pending||[...selected.values()].some(entry=>entry.asset.kind==='motion'))return;
    submitting.current=true;setAdding(true);setError('');
    try{await onAdd([...selected.values()].map(entry=>entry.asset))}
    catch(e){if(alive.current)setError(message(e))}
    finally{submitting.current=false;if(alive.current)setAdding(false)}
  }
  const only=selected.size===1?[...selected.values()][0]:null;
  const currentResults=new Map(view.snapshot!.resultVersions.map(result=>[result.id,result.asset.assetId]));
  const liveNodes=only&&sourceId===target.id?view.snapshot!.nodes.filter(node=>node.presentation.visible&&currentResults.get(node.currentResultVersionId??'')===only.asset.id):[];
  const canLocate=liveNodes.length>0&&!downloading&&!adding&&!view.saving&&!view.pending;
  const canDelete=!!sourceId&&selected.size>0&&!downloading&&!adding&&!view.saving&&!view.pending;
  const knownBad=[...selected.keys()].some(id=>files[id]&&['missing','corrupt','failed','deleted'].includes(files[id]));
  const checking=[...selected.keys()].some(id=>!files[id]||files[id]==='checking');
  const hasMotion=[...selected.values()].some(entry=>entry.asset.kind==='motion');
  const canAdd=!!sourceId&&selected.size>0&&!hasMotion&&!knownBad&&!checking&&!downloading&&!adding&&!view.saving&&!view.pending;
  return <Dialog title="素材库" id="material-library" className={`material-library${source?' material-library--assets':''}`} busy={adding} onClose={onClose} headingExtra={source?<nav className="library-breadcrumb" aria-label="画布位置">
      <button type="button" className="library-back" aria-label="返回画布列表" disabled={adding} onClick={()=>enter(null)}><Icon name="chevron"/>返回画布列表</button>
      <span className="library-breadcrumb-separator" aria-hidden="true">/</span><span className="library-source" title={source.name}>{source.name}</span>
    </nav>:<span className="library-tab">画布</span>}>
    <div className="library-navigation">
      {!source&&<div className="library-types"><span className="library-all">全部</span></div>}
      {source&&<div className="library-types" role="group" aria-label="素材类型"><button type="button" disabled={adding} aria-pressed={!kind} onClick={()=>setKind('')}>全部</button>{Object.entries(kinds).map(([k,label])=><button type="button" key={k} disabled={adding} aria-pressed={kind===k} onClick={()=>setKind(k)}>{label}</button>)}</div>}
      <label className="library-search"><Icon name="search"/><input ref={searchInput} disabled={adding} aria-label={source?'搜索素材':'搜索画布'} placeholder="搜索" value={search} maxLength={200} onChange={e=>setSearch(e.target.value)}/></label>
      <button type="button" className="tool-button library-refresh" aria-label="刷新素材" title="刷新素材" disabled={loading||downloading||adding} onClick={()=>{setFiles({});setRefresh(n=>n+1)}}><Icon name="refresh"/></button>
    </div>
    <div className="library-content" aria-busy={loading||more}>
      {(error||catalogError)&&<p className="library-error" role="alert">{error||catalogError}</p>}
      {!source&&issues.map((issue,i)=><p className="library-error" key={i}>{issue}</p>)}
      {source? <>
        {loading&&<p className="library-status" role="status">正在读取素材…</p>}
        {!loading&&!error&&data?.items.length===0&&<p className="library-status">{search||kind?'没有符合条件的素材。':'尚无正式素材，上传或保存正文后会显示在这里。'}</p>}
        <div className="library-grid library-assets" role="list" aria-label="素材列表">{data?.items.map(entry=><AssetCard key={`${source.id}:${entry.asset.id}:${refresh}`} entry={entry} selected={selected.has(entry.asset.id)} state={files[entry.asset.id]}
          onToggle={()=>toggle(entry)} onUnavailable={()=>setFiles(old=>old[entry.asset.id]&&['missing','corrupt','failed'].includes(old[entry.asset.id])?old:{...old,[entry.asset.id]:'failed'})}/>)}</div>
        {!!data?.nextAfter&&<button type="button" className="secondary-button library-more" disabled={more||loading} onClick={()=>void loadMore()}>{more?'正在读取…':'加载更多素材'}</button>}
      </>:<div className="library-grid library-projects" role="list" aria-label="画布列表">{projects.filter(p=>p.name.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase())).map(p=><ProjectCard key={p.id} project={p} targetId={target.id} refresh={refresh} cursor={view.snapshot!.changeCursor} onEnter={()=>enter(p)}/>)}</div>}
    </div>
    <div className="library-footer"><span aria-live="polite">已选择 {selected.size} 个素材</span>{selected.size>0&&<button type="button" className="library-clear" disabled={downloading||adding} onClick={()=>setSelected(new Map())}>清空选择</button>}
      <div className="library-actions"><button type="button" className="danger-button library-delete" disabled={!canDelete} onClick={()=>setDeleteIds([...selected.keys()])}>删除</button>
        <button type="button" className="secondary-button" disabled={!canLocate} title={canLocate?'定位当前使用节点':'仅当前画布单选素材且有可见节点当前使用时可定位'} onClick={()=>{if(liveNodes.length)void onLocate(liveNodes.map(node=>node.id))}}>定位</button>
        <button type="button" className="secondary-button" disabled={!selected.size||hasMotion||knownBad||checking||downloading||adding} title={hasMotion?'动效 MP4 下载尚未接入':knownBad?'所选文件暂不可用，请刷新素材':selected.size>1?'下载 ZIP 文件':'下载原始文件'} onClick={()=>void save()}>{downloading?'准备下载…':'下载'}</button>
        <button type="button" className="secondary-button" disabled={!canAdd} title={hasMotion?'可编辑动效素材的添加尚未接入':knownBad?'所选文件不可用，请刷新后重新选择':sourceId!==target.id?'复制所选素材到当前画布并创建新节点':'将所选素材添加为当前画布的新节点'} onClick={()=>void add()}>{adding?(sourceId!==target.id?'复制并添加中…':'添加中…'):'添加'}</button></div>
    </div>
    {deleteIds&&source&&<DeleteAssetsDialog source={source} assetIds={deleteIds} view={view} controller={controller} onClose={()=>setDeleteIds(null)} onApplied={()=>setDeleteIds(null)}/>}
  </Dialog>;
}
