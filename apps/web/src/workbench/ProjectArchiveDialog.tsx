import {useEffect,useRef,useState} from 'react';
import type {ProjectArchiveTask,ProjectArchivePreview} from '@opendirector/contracts';
import {Dialog} from '../ui/Dialog';
import {archiveBaseName,archiveFilename,archiveFilenameError,defaultArchiveBaseName} from './projectArchiveFilename';
import type {WorkspaceController,WorkspaceView} from '../client/workspace';
import {archiveTasks,archiveTask,startArchive,cancelArchive,acknowledgeArchive,downloadProjectArchive,uploadArchive,previewArchive,type ArchiveRequest} from '../client/projectArchives';
import {useNotifications} from '../notifications/Notifications';
import './ProjectArchiveDialog.css';

type Mode='export'|'import';
type Saved={kind:Mode;request:ArchiveRequest};
const active=(task:ProjectArchiveTask|null)=>!!task&&['queued','running'].includes(task.status);
const phases:Record<string,string>={queued:'等待归档资源',checking:'检查工程',packing:'打包素材',importing:'导入素材并验证',complete:'已完成',interrupted:'操作已中断',settling:'正在清理',failed:'操作失败',cancelled:'已取消'};
export function ProjectArchiveDialog({mode,onMode,view,controller}:{mode:Mode|null;onMode:(value:Mode|null)=>void;view:WorkspaceView;controller:WorkspaceController}){
  const notifications=useNotifications(),[include,setInclude]=useState(false),[preview,setPreview]=useState<ProjectArchivePreview|null>(null),[name,setName]=useState('');
  const [exportName,setExportName]=useState<string|null>(null);
  const exportBase=exportName??defaultArchiveBaseName(view.snapshot?.project.name??'项目');
  const filenameError=archiveFilenameError(exportBase);
  useEffect(()=>setExportName(null),[view.snapshot?.project.id]);
  const [saved,setSaved]=useState<Saved|null>(null),[task,setTask]=useState<ProjectArchiveTask|null>(null),[busy,setBusy]=useState(false),[uploading,setUploading]=useState(false),[error,setError]=useState('');
  const fileInput=useRef<HTMLInputElement>(null),uploadEpoch=useRef(0);
  const abort=useRef<AbortController|null>(null),taskRef=useRef(task),savedRef=useRef(saved);taskRef.current=task;savedRef.current=saved;
  const modeRef=useRef(mode),openRef=useRef(onMode);modeRef.current=mode;openRef.current=onMode;
  const automatic=useRef(new Set<string>()),completed=useRef(new Set<string>()),downloading=useRef(new Set<string>()),lastExport=useRef<ProjectArchiveTask|null>(null);
  const intentVersion=useRef(0),reported=useRef(new Set<string>());
  const storageKey='opendirector:project-archive:'+view.workspace?.projectsRoot;
  function remember(value:Saved|null){intentVersion.current++;setSaved(value);try{if(value)localStorage.setItem(storageKey,JSON.stringify(value));else localStorage.removeItem(storageKey)}catch{/* Server journal also retains accepted operations. */}}
  function accept(value:ProjectArchiveTask){setTask(value);setError('')}
  useEffect(()=>{
    if(!view.workspace?.projectsRoot)return;
    let live=true;const version=intentVersion.current;
    void (async()=>{
      let candidate:Saved|null=null;
      try{const raw=localStorage.getItem(storageKey);if(raw){const value=JSON.parse(raw);if(['export','import'].includes(value.kind)&&typeof value.request?.operationId==='string')candidate=value}}catch{/* Ignore damaged local hints. */}
      try{
        if(!candidate){const value=await archiveTasks();const row=value.items[0];if(row)candidate={kind:row.task.kind,request:row.request}}
        if(!candidate||!live||intentVersion.current!==version)return;
        const value=await archiveTask(candidate.request.operationId);if(!live||intentVersion.current!==version)return;
        remember(candidate);accept(value);
        if(value.kind==='export'&&value.status==='succeeded')return;
        notifications.notify({key:'archive-recovery',level:'info',message:'可查看上次的项目归档操作。',actions:[{label:'查看',run:()=>onMode(candidate!.kind)}]});
      }catch{/* Opening the menu allows an explicit original-request check. */if(live&&candidate&&intentVersion.current===version)remember(candidate)}
    })();
    return()=>{live=false};
  },[storageKey]);
  useEffect(()=>{
    if(!active(task)||!saved)return;
    let live=true,timer:ReturnType<typeof setTimeout>;
    const poll=async()=>{
      try{
        const next=await archiveTask(saved.request.operationId);if(!live)return;accept(next);
        if(!active(next)&&next.kind==='import')notifications.notify({key:'project-archive:'+next.operationId,level:next.status==='succeeded'?'success':next.status==='cancelled'?'info':'error',message:next.status==='succeeded'?'工程已导入为独立副本。':next.error||'归档操作已取消。',persistent:next.status==='succeeded',actions:[next.status==='succeeded'?{label:'打开项目',run:()=>openImportedProject(next)}:{label:'查看',run:()=>onMode(saved.kind)}]});
      }catch(reason){if(live){const message=reason instanceof Error?reason.message:'暂时无法核对操作。';setError(message);if(modeRef.current!==saved.kind)notifications.notify({key:'project-archive:'+saved.request.operationId,level:'error',persistent:true,message,actions:[{label:'查看进度',run:()=>openRef.current(saved.kind)}]})}}
      if(live&&active(taskRef.current))timer=setTimeout(poll,800);
    };
    timer=setTimeout(poll,400);return()=>{live=false;clearTimeout(timer)};
  },[task?.operationId,task?.status,saved?.request.operationId]);
  useEffect(()=>{
    if(!mode||saved?.kind!=='import'||!('uploadId' in saved.request)||preview)return;
    let live=true;const request=saved.request;
    void previewArchive(request.uploadId).then(value=>{if(live){setPreview(value);setName(request.name)}}).catch(()=>{});
    return()=>{live=false};
  },[mode,saved]);
  useEffect(()=>()=>{uploadEpoch.current++;abort.current?.abort()},[]);
  function acknowledgeLastExport(){
    const last=lastExport.current;if(!last)return;lastExport.current=null;
    void acknowledgeArchive(last.operationId).catch(()=>{/* Keep the original result discoverable. */});
  }
  async function saveExport(value:ProjectArchiveTask){
    if(downloading.current.has(value.operationId))return;
    downloading.current.add(value.operationId);
    const retry={label:'重新保存',run:()=>saveExport(value)},key='project-archive:'+value.operationId;
    notifications.notify({key,level:'info',persistent:true,message:'正在发起工程包下载…',actions:[]});
    try{
      await downloadProjectArchive(value.operationId);
      notifications.notify({key,level:'success',persistent:true,message:'已发起工程包下载，保存结果以浏览器或系统提示为准。',actions:[retry]});
    }catch(reason){notifications.notify({key,level:'error',persistent:true,message:reason instanceof Error?reason.message:'工程包下载未能发起，请重新保存。',actions:[retry,{label:'重新导出',run:()=>openRef.current('export')}]})}
    finally{downloading.current.delete(value.operationId)}
  }
  useEffect(()=>{
    if(task?.kind!=='export'||task.status!=='succeeded')return;
    const seen=completed.current.has(task.operationId);
    completed.current.add(task.operationId);lastExport.current=task;
    notifications.dismissKey('archive-recovery');
    if(modeRef.current==='export')openRef.current(null);
    // Keep the original request hint for recovery, while the next dialog starts
    // at configuration. Only submissions made in this page may auto-download.
    setSaved(null);setTask(null);setError('');setInclude(false);setExportName(null);
    if(seen)return;
    if(automatic.current.delete(task.operationId))void saveExport(task);
    else notifications.notify({key:'project-archive:'+task.operationId,level:'success',persistent:true,message:'工程包已准备完成，可重新保存。',actions:[{label:'重新保存',run:()=>saveExport(task)}]});
  },[task]);
  useEffect(()=>{
    if(task?.kind!=='export'||!['failed','cancelled'].includes(task.status))return;
    const key=task.operationId+':'+task.status+':'+task.errorCode;
    if(reported.current.has(key))return;reported.current.add(key);
    automatic.current.delete(task.operationId);
    notifications.notify({key:'project-archive:'+task.operationId,level:task.status==='cancelled'?'info':'error',persistent:task.status!=='cancelled',message:task.status==='cancelled'?'项目导出已取消。':task.error||'项目导出失败，请核对原操作。',actions:task.status==='cancelled'?[]:[{label:'查看详情',run:()=>openRef.current('export')}]});
  },[task]);
  function close(){
    if(mode==='import'){
      uploadEpoch.current++;abort.current?.abort();abort.current=null;
      if(fileInput.current)fileInput.current.value='';
      setPreview(null);setName('');setUploading(false);
      if(saved?.kind==='import'&&task?.status==='succeeded')fresh();
      else if(!saved){setBusy(false);setError('')}
    }
    if(saved?.kind==='export'&&(!task||active(task))){
      notifications.notify({key:'project-archive:'+saved.request.operationId,level:'info',persistent:true,message:task?'项目正在后台导出。':'导出请求正在后台核对。',actions:[{label:'查看进度',run:()=>openRef.current('export')}]});
    }
    onMode(null);
  }
  async function upload(file:File){
    if(active(task)||busy)return;
    const epoch=++uploadEpoch.current;
    acknowledgeLastExport();remember(null);setTask(null);setPreview(null);setName('');setError('');setUploading(true);setBusy(true);
    const controller=new AbortController();abort.current=controller;
    try{const value=await uploadArchive(file,crypto.randomUUID(),controller.signal);if(epoch===uploadEpoch.current&&!controller.signal.aborted){setPreview(value);setName(value.name)}}
    catch(reason){if(epoch===uploadEpoch.current&&!controller.signal.aborted)setError(reason instanceof Error?reason.message:'无法读取工程包。')}
    finally{if(epoch===uploadEpoch.current){abort.current=null;setUploading(false);setBusy(false)}}
  }
  async function submit(value:Saved){
    acknowledgeLastExport();if(value.kind==='export')automatic.current.add(value.request.operationId);
    remember(value);setBusy(true);setError('');
    try{accept(await startArchive(value.kind,value.request))}
    catch(reason){
      try{accept(await archiveTask(value.request.operationId))}
      catch{setError((reason instanceof Error?reason.message:'提交结果待核对。')+' 请核对原操作，避免重复导入。')}
    }finally{setBusy(false)}
  }
  async function check(){if(!saved)return;setBusy(true);try{accept(await archiveTask(saved.request.operationId))}catch(reason){setError(reason instanceof Error?reason.message:'尚未找到原操作。')}finally{setBusy(false)}}
  async function cancel(){if(uploading){abort.current?.abort();return}if(!saved)return;setBusy(true);try{accept(await cancelArchive(saved.request.operationId))}catch{setError('取消结果待核对，请检查原操作。')}finally{setBusy(false)}}
  async function openImportedProject(value:ProjectArchiveTask){
    if(value.kind!=='import'||value.status!=='succeeded'||!value.projectId)return;
    if(await controller.select(value.projectId)){
      notifications.dismissKey('project-archive:'+value.operationId);
      if(savedRef.current?.request.operationId===value.operationId){onMode(null);fresh()}
    }
  }
  function fresh(){
    const current=savedRef.current,latest=taskRef.current;
    if(current&&latest&&!active(latest))void acknowledgeArchive(current.request.operationId).catch(()=>{/* Server keeps unacknowledged results discoverable. */});
    remember(null);setTask(null);setError('');setPreview(null);setInclude(false);setExportName(null);
  }
  if(!mode)return null;
  const matching=saved?.kind===mode,showTask=matching?task:null,locked=busy||active(task);
  if(showTask?.kind==='export'&&showTask.status==='succeeded')return null;
  return <Dialog className="project-archive-dialog" title={mode==='export'?'导出项目':'导入项目'} onClose={close}>
    <div className="dialog-body project-archive-body">
      {saved&&!matching?<><p>另一个归档操作仍保留着结果。请先查看或结束该操作。</p><button className="secondary-button" onClick={()=>onMode(saved.kind)}>查看{saved.kind==='export'?'导出':'导入'}操作</button>{!active(task)&&<button className="secondary-button" onClick={fresh}>{mode==='export'?'重新配置导出':'开始新操作'}</button>}</>:<>
        {!saved&&mode==='export'&&<><p>导出“{view.snapshot?.project.name}”的画布、素材、动效工作稿、时间线和历史记录。</p><label className="archive-name">文件名<span className="archive-filename-control"><input aria-label="导出文件名" aria-invalid={!!filenameError} aria-describedby={filenameError?'archive-file-extension archive-file-error':'archive-file-extension'} value={exportBase} disabled={locked} onChange={event=>setExportName(event.target.value.replace(/(?:\.opendirector)+$/i,''))} onBlur={()=>setExportName(archiveBaseName(exportBase))}/><span id="archive-file-extension" className="archive-filename-suffix">.opendirector</span></span></label>{filenameError&&<p id="archive-file-error" role="alert" className="dialog-warning">{filenameError}</p>}<label className="archive-check"><input type="checkbox" checked={include} onChange={e=>setInclude(e.target.checked)} disabled={locked}/>包含 AI 助手对话记录（只读）</label><p className="archive-note">模型密钥、账户配置和未完成任务不会迁移。工程包保存后可在其他平台导入。</p></>}
        {!saved&&mode==='import'&&<><input ref={fileInput} type="file" hidden aria-label="项目文件" accept=".opendirector,.zip,application/zip" disabled={locked} onChange={e=>{const file=e.target.files?.[0];if(file)void upload(file);e.target.value=''}}/>{!preview&&!uploading&&<p>选择 OpenDirector 项目文件</p>}{uploading&&<p role="status">上传并校验工程包…</p>}</>}
        {preview&&mode==='import'&&<><label className="archive-name">新项目名称<input aria-label="新项目名称" value={name} disabled={!!saved||locked} maxLength={200} onChange={e=>setName(e.target.value)}/></label><p>{preview.nodeCount} 个节点 · {preview.assetCount} 项素材 · {(preview.totalBytes/1024**2).toFixed(1)} MiB</p><p>始终创建独立工程，不覆盖原项目。{preview.includesAssistant?'包含只读助手记录。':''}</p>{preview.warnings.map(w=><p className="dialog-warning" key={w}>{w}</p>)}</>}
        {showTask&&<div aria-live="polite"><p>{phases[showTask.phase]??'处理工程归档'} · {Math.round(showTask.progress*100)}%</p><progress max={1} value={showTask.progress}/>{showTask.error&&<p className="dialog-warning">{showTask.error}</p>}{showTask.kind==='export'&&showTask.errorCode==='PROJECT_ARCHIVE_INTERRUPTED'&&<p>继续时会复用已完成的工程包；若尚未完成，则重新检查并准备当前工程。</p>}</div>}
        {saved&&!showTask&&<p>原请求已保留，请先核对操作结果。</p>}
      </>}
      {error&&<p role="alert" className="dialog-warning">{error}</p>}
    </div>
    <div className="dialog-footer">
      {(uploading||active(showTask)||showTask?.errorCode==='PROJECT_ARCHIVE_INTERRUPTED')&&<button className="secondary-button" disabled={busy&&!uploading} onClick={()=>void cancel()}>{mode==='export'?'取消导出':'取消操作'}</button>}
      {matching&&saved&&(!showTask||error)&&<button className="secondary-button" disabled={busy} onClick={()=>void check()}>核对原操作</button>}
      {matching&&saved&&(!showTask||showTask.errorCode==='PROJECT_ARCHIVE_INTERRUPTED')&&<button className="primary-button" disabled={locked} onClick={()=>void submit(saved)}>继续原操作</button>}
      {matching&&showTask?.status==='succeeded'&&mode==='import'&&<button className="primary-button" onClick={()=>void openImportedProject(showTask)}>打开项目</button>}
      {matching&&showTask&&!active(showTask)&&showTask.errorCode!=='PROJECT_ARCHIVE_INTERRUPTED'&&!(mode==='import'&&showTask.status==='succeeded')&&<button className="secondary-button" onClick={fresh}>{mode==='export'?'重新配置导出':'开始新操作'}</button>}
      {!saved&&mode==='export'&&<button className="primary-button" disabled={locked||!view.snapshot||!!filenameError} onClick={()=>void controller.prepareViewChange().then(ok=>{if(ok&&view.snapshot)void submit({kind:'export',request:{contractVersion:1,projectId:view.snapshot.project.id,operationId:crypto.randomUUID(),includeAssistant:include,filename:archiveFilename(exportBase)}})})}>开始导出</button>}
      {!saved&&mode==='import'&&<button type="button" className="secondary-button" disabled={locked} onClick={()=>fileInput.current?.click()}>选择文件</button>}
      {!saved&&mode==='import'&&<button className="primary-button" disabled={locked||!preview||!name.trim()} onClick={()=>void controller.prepareViewChange().then(ok=>{if(ok&&preview)void submit({kind:'import',request:{contractVersion:1,operationId:crypto.randomUUID(),uploadId:preview.uploadId,name:name.trim()}})})}>导入为新项目</button>}
    </div>
  </Dialog>;
}
