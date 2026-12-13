import {useEffect,useLayoutEffect,useRef,useState} from 'react';
import type {SkillsAction,SkillsMetadata,SkillsListResponse,SkillsGetResponse,SkillsImportPreviewResponse} from '@opendirector/contracts';
import {listSkills,getSkill,previewSkill,actSkill,downloadSkill,skillFile} from '../client/skills';
import {SubmissionError} from '../client/local';
import {checked} from '../client/contracts';
import {Dialog} from '../ui/Dialog';
import {Icon} from '../ui/Icon';
import {useNotifications} from '../notifications/Notifications';
import {SkillMarkdown} from './SkillMarkdown';
import {skillFileTree,type SkillFileNode} from './skillFiles';
import './library.css';
import './skills.css';
const pendingKey='opendirector:skills:pending';
const message=(e:unknown)=>e instanceof Error?e.message:'技能请求暂未完成。';
type Upload={filename:string;contentBase64:string};
type Review={file:Upload;preview:SkillsImportPreviewResponse;adding:boolean};
export function SkillLibrary({projectId,onClose,onUse}:{projectId:string;onClose:()=>void;onUse:(skill:SkillsMetadata)=>void}){
  const notices=useNotifications(),[source,setSource]=useState<'all'|'builtin'|'user'>('all'),[search,setSearch]=useState(''),[refresh,setRefresh]=useState(0);
  const [page,setPage]=useState<SkillsListResponse|null>(null),[detail,setDetail]=useState<SkillsGetResponse|null>(null),[detailId,setDetailId]=useState<string|null>(null),[resource,setResource]=useState('SKILL.md');
  const [busy,setBusy]=useState(false),[more,setMore]=useState(false),[reading,setReading]=useState(false),[error,setError]=useState(''),[review,setReview]=useState<Review|null>(null),[confirmationId,setConfirmationId]=useState<string|undefined>();
  const [pending,setPending]=useState<SkillsAction|null>(()=>{try{const v=JSON.parse(sessionStorage.getItem(pendingKey)??'null');return v?checked<SkillsAction>('SkillsAction',v):null}catch{return null}});
  const upload=useRef<HTMLInputElement>(null),uploadTarget=useRef<string|null>(null),list=useRef<HTMLDivElement>(null),fileContent=useRef<HTMLElement>(null),listScroll=useRef(0),alive=useRef(true),generation=useRef(0),locked=useRef(false),notificationKey=useRef('skill-confirm:'+crypto.randomUUID());
  useEffect(()=>{alive.current=true;return()=>{alive.current=false;generation.current++;notices.dismissKey(notificationKey.current)}},[notices]);
  useEffect(()=>{const abort=new AbortController(),token=++generation.current;setPage(null);setError('');setMore(false);const timer=setTimeout(()=>void listSkills({contractVersion:1,source,search,after:null,limit:40},abort.signal).then(v=>{if(token===generation.current&&!abort.signal.aborted)setPage(v)}).catch(e=>{if(!abort.signal.aborted)setError(message(e))}),100);return()=>{clearTimeout(timer);abort.abort()}},[source,search,refresh]);
  useEffect(()=>{if(!detailId){setDetail(null);return}const abort=new AbortController();setReading(true);setDetail(null);setError('');void getSkill({contractVersion:1,skillId:detailId,version:null},abort.signal).then(v=>{if(!abort.signal.aborted)setDetail(v)}).catch(e=>{if(!abort.signal.aborted)setError(message(e))}).finally(()=>{if(!abort.signal.aborted)setReading(false)});return()=>abort.abort()},[detailId,refresh]);
  useEffect(()=>setResource('SKILL.md'),[detailId]);
  useEffect(()=>{if(detail&&resource!=='SKILL.md'&&!detail.document.resources.some(r=>r.path===resource))setResource('SKILL.md')},[detail,resource]);
  useLayoutEffect(()=>{fileContent.current?.scrollTo(0,0)},[resource,detail?.skill.skillId,detail?.skill.version]);
  useLayoutEffect(()=>{if(!detailId&&list.current)list.current.scrollTop=listScroll.current},[detailId,page]);
  function feedback(e:unknown){notices.notify({projectId,key:'skill-error',level:'error',message:message(e),anchorId:'skill-library',singleLine:true})}
  function savePending(value:SkillsAction|null){setPending(value);try{if(value)sessionStorage.setItem(pendingKey,JSON.stringify(value));else sessionStorage.removeItem(pendingKey)}catch{throw Error('无法保存技能操作身份，请保留当前文件并检查浏览器存储。')}}
  function cancel(){notices.dismissKey(notificationKey.current);setConfirmationId(undefined);setReview(null)}
  function ask(title:string,text:string,actions:{label:string;run:()=>void|Promise<unknown>}[]){const id='skill-confirm-'+crypto.randomUUID();setConfirmationId(id);notices.notify({projectId,key:notificationKey.current,level:'warning',message:text,confirmation:{id,title,onCancel:cancel},actions:[...actions,{label:'取消',run:cancel}]})}
  async function commit(request:SkillsAction){
    if(locked.current)return;locked.current=true;setBusy(true);cancel();setError('');
    try{savePending(request);const response=await actSkill(request);savePending(null);if(!alive.current)return;
      setRefresh(n=>n+1);if(request.action==='delete'){setDetailId(null);setDetail(null)}else setDetailId(response.skill.skillId);
      notices.notify({projectId,key:'skill-saved',level:'success',message:request.action==='delete'?'技能已删除。':`已保存技能「${response.skill.name}」。`});
    }catch(e){if(e instanceof SubmissionError){savePending(null);feedback(e)}else{feedback(Error('技能操作结果尚未确认，请核对原操作。'+message(e)))}}
    finally{locked.current=false;if(alive.current)setBusy(false)}
  }
  function importRequest(value:Review,target:SkillsMetadata|null):SkillsAction{return {contractVersion:1,action:'import',operationId:crypto.randomUUID(),skillId:target?.skillId??null,expectedVersion:target?.version??null,...value.file}}
  function resolveReview(value:Review){
    setReview(value);const p=value.preview;
    if(p.match?.source==='builtin'){setReview(null);feedback(Error(`「${p.name}」与内置技能重名，不能上传。`));return}
    if(p.target&&!p.targetMatchesName&&!value.adding){ask('添加新技能',`上传名称「${p.name}」与当前技能「${p.target.name}」不同，是否作为新技能添加？原技能保持不变。`,[{label:'作为新技能添加',run:()=>resolveReview({...value,adding:true})}]);return}
    if(p.match){ask('更新同名技能',`已存在「${p.match.name}」，是否更新该用户技能？`,[{label:'确认更新',run:()=>commit(importRequest(value,p.match))}]);return}
    cancel();void commit(importRequest(value,null));
  }
  async function inspect(file:File){
    if(locked.current||pending)return;locked.current=true;setBusy(true);setError('');let prepared:Review|null=null;
    try{const value=await skillFile(file),preview=await previewSkill({contractVersion:1,...value,targetSkillId:uploadTarget.current});prepared={file:value,preview,adding:false}}
    catch(e){feedback(e)}finally{locked.current=false;if(alive.current)setBusy(false)}
    if(prepared&&alive.current)resolveReview(prepared);
  }
  function chooseFile(target:string|null){uploadTarget.current=target;if(upload.current){upload.current.value='';upload.current.click()}}
  async function loadMore(){if(!page?.nextCursor||more)return;const token=generation.current;setMore(true);try{const next=await listSkills({contractVersion:1,source,search,after:page.nextCursor,limit:40});if(alive.current&&token===generation.current)setPage(old=>old?{...next,items:[...old.items,...next.items]}:next)}catch(e){if(token===generation.current)feedback(e)}finally{if(alive.current&&token===generation.current)setMore(false)}}
  function deleteSkill(){if(!detail)return;const s=detail.skill;ask('删除技能',`删除「${s.name}」？已接受运行的固定依据仍保留，未发送草稿须重新选择。`,[{label:'确认删除',run:()=>commit({contractVersion:1,action:'delete',operationId:crypto.randomUUID(),skillId:s.skillId,expectedVersion:s.version})}])}
  function resourceLink(path:string){const base=resource.split('/').slice(0,-1),target=path.split('#')[0];if(!target)return;for(const part of target.split('/')){if(part==='..')base.pop();else if(part!=='.'&&part)base.push(part)}const next=base.join('/');if(next==='SKILL.md'||detail?.document.resources.some(r=>r.path===next))setResource(next);else feedback(Error('该技能资源不存在。'))}
  const selectedResource=detail?.document.resources.find(r=>r.path===resource);
  const selectedPath=resource==='SKILL.md'||selectedResource?resource:'SKILL.md';
  const text=detail?(selectedPath==='SKILL.md'?detail.document.instructions:selectedResource!.content):'';
  return <Dialog id="skill-library" title="技能库" className="material-library skill-library" onClose={onClose} busy={busy} onEscape={confirmationId?cancel:onClose} ownedRegionId={confirmationId}>
    <input ref={upload} type="file" hidden aria-label="上传技能文件" onChange={e=>{const file=e.target.files?.[0];e.target.value='';if(file)void inspect(file)}}/>
    {pending&&<div className="skill-pending" role="status">技能操作结果需核对。<button type="button" disabled={busy} onClick={()=>void commit(pending)}>核对原操作</button></div>}
    {detailId?<><div className="skill-detail-heading"><button type="button" className="library-back" disabled={busy} onClick={()=>{cancel();setDetailId(null);setError('')}}><Icon name="chevron"/>返回技能库</button><strong>{detail?.skill.name??'正在读取…'}</strong></div>
      <div className="skill-detail" aria-label="技能只读详情">
        {reading?<p role="status">正在读取技能…</p>:detail&&<>
          <nav className="skill-file-navigation" aria-label="技能文件"><SkillFileTree nodes={skillFileTree(detail.document.resources.map(r=>r.path))} selected={selectedPath} onSelect={setResource}/></nav>
          <section ref={fileContent} className="skill-file-content" aria-label="选中文件内容" tabIndex={0}>
            {selectedPath.toLowerCase().endsWith('.md')?<SkillMarkdown text={text} metadata={selectedPath==='SKILL.md'?detail.document:undefined} onResource={resourceLink}/>:<pre className="skill-plain-resource">{text}</pre>}
          </section>
        </>}{error&&<p role="alert" className="library-error">{error}</p>}
      </div>
      <footer className="library-footer skill-footer">
        {detail?.skill.source==='user'&&<div className="library-actions skill-footer-management">
          <button type="button" className="secondary-button" disabled={busy||!!pending} onClick={()=>chooseFile(detail.skill.skillId)}>更新上传</button>
          <button type="button" className="danger-button library-delete" disabled={busy||!!pending} onClick={deleteSkill}>删除技能</button>
        </div>}
        <div className="library-actions">
          <button type="button" className="secondary-button" disabled={!detail||busy} onClick={()=>{if(detail)void downloadSkill({contractVersion:1,skillId:detail.skill.skillId,version:detail.skill.version}).catch(feedback)}}><Icon name="download"/>下载</button>
          <button type="button" className="secondary-button" disabled={!detail||busy} onClick={()=>{if(detail)onUse(detail.skill)}}><Icon name="sparkles"/>用于对话</button>
        </div>
      </footer></>:<><div className="library-navigation skill-navigation"><nav className="library-types" aria-label="技能来源">{([['all','全部'],['builtin','内置技能'],['user','我的技能']] as const).map(([id,label])=><button type="button" key={id} aria-pressed={source===id} onClick={()=>{listScroll.current=0;setSource(id)}}>{label}</button>)}</nav>
        <label className="library-search"><Icon name="search"/><input disabled={busy} aria-label="搜索技能名称和描述" value={search} maxLength={200} onChange={e=>{listScroll.current=0;setSearch(e.target.value)}} placeholder="搜索"/></label>
        <button type="button" className="tool-button library-refresh" aria-label="刷新技能库" title="刷新技能库" disabled={busy} onClick={()=>setRefresh(n=>n+1)}><Icon name="refresh"/></button>
        <button type="button" className="tool-button library-refresh" aria-label="上传技能" title="上传技能" disabled={busy||!!pending} onClick={()=>chooseFile(null)}><Icon name="upload"/></button></div>
        <div ref={list} className={`library-content skill-list${page?.total===0?' is-empty':''}`} onScroll={e=>{listScroll.current=e.currentTarget.scrollTop}}>
          {error&&<p role="alert" className="library-error">{error}</p>}{!page?error?null:<p role="status">正在读取技能…</p>:page.total===0?<p className="skill-empty">暂无技能，可上传符合格式的技能文本或 ZIP 包。</p>:page.items.map(s=><button type="button" key={s.skillId} className="skill-card" onClick={()=>{listScroll.current=list.current?.scrollTop??0;setDetailId(s.skillId)}}><span><Icon name="sparkles"/><strong title={s.name}>{s.name}</strong></span><p>{s.description}</p><small>{s.source==='builtin'?'内置技能':'我的技能'} · v{s.version}</small></button>)}
          {page?.nextCursor&&<button type="button" className="secondary-button" disabled={more} onClick={()=>void loadMore()}>加载更多技能</button>}
        </div></>}
  </Dialog>;
}

function SkillFileTree({nodes,selected,onSelect}:{nodes:SkillFileNode[];selected:string;onSelect:(path:string)=>void}){
  return <ul>{nodes.map(node=><li key={`${node.kind}:${node.path}`}>{node.kind==='directory'?<>
    <span className="skill-directory" title={node.path}><Icon name="folder"/><span>{node.name}</span></span>
    <SkillFileTree nodes={node.children} selected={selected} onSelect={onSelect}/>
  </>:<button type="button" aria-label={node.path} title={node.path} aria-pressed={selected===node.path} onClick={()=>onSelect(node.path)}><Icon name="text"/><span>{node.name}</span></button>}</li>)}</ul>;
}
