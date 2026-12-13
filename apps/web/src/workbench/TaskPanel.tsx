import {useEffect,useRef,useState} from 'react';
import type {JobsGetResponse,JobsObservation,JobsPageCursor} from '@opendirector/contracts';
import type {WorkspaceController,WorkspaceView} from '../client/workspace';
import {getJob,listJobs,jobControl,jobLabel,jobPhaseLabel,jobReasons,schedulingLabel} from '../client/jobs';
import {useNotifications} from '../notifications/Notifications';
import {Icon} from '../ui/Icon';
import {ResultDetails} from './ResultDetails';
import {TaskList} from './TaskList';
import './tasks.css';
import {downloadRenderFile} from '../client/renderDownloads';
import {cachedQuery} from '../client/queryCache';

const filters=[['all','全部'],['active','进行中'],['attention','待处理'],['finished','已结束']] as const;
const kinds={asset_import:'网络导入',generation:'生成',media_edit:'媒体处理',timeline_render:'渲染导出',motion_render:'动效导出',motion_inspect:'动效检查',task_plan:'任务计划'};
const time=(value:string|null)=>value?new Date(value).toLocaleString('zh-CN'):'尚未开始';
function TaskPhase({job}:{job:JobsObservation['job']}){
  const phase=jobPhaseLabel(job);
  return phase&&phase!==jobLabel(job)?<p className="task-phase">{phase}</p>:null;
}
export function TaskPanel({view,controller,onLocate,onHistory,layoutKey}:{view:WorkspaceView;controller:WorkspaceController;
  onLocate:(id:string)=>Promise<boolean>;onHistory:(id:string)=>Promise<void>;layoutKey:string}){
  const pid=view.snapshot?.project.id??'',notify=useNotifications();
  const [filter,setFilter]=useState<(typeof filters)[number][0]>('all'),[items,setItems]=useState<JobsObservation[]>([]);
  const [selected,setSelected]=useState<string|null>(null),[detail,setDetail]=useState<JobsGetResponse|null>(null);
  const [result,setResult]=useState<string|null>(null),[cursor,setCursor]=useState<JobsPageCursor|null>(null);
  const [loading,setLoading]=useState(true),[more,setMore]=useState(false),[working,setWorking]=useState(false);
  const [error,setError]=useState(''),[reload,setReload]=useState(0);const generation=useRef(0);
  const visibleCount=useRef(50);
  const stateCursor=view.snapshot?.changeCursor??0;
  const signature=view.snapshot?.jobs.filter(j=>!selected||j.id===selected).map(j=>j.id+':'+j.revision).join(',')??'';
  const enabled=!!pid&&!view.switching,blocked=working||loading||view.saving||!!view.pending||!enabled||view.syncStatus!=='connected';
  useEffect(()=>{visibleCount.current=50;setItems([]);setCursor(null)},[filter]);
  useEffect(()=>{
    const abort=new AbortController(),token=++generation.current;setError('');setLoading(true);setCursor(null);setMore(false);
    if(!enabled){setLoading(false);setDetail(null);return ()=>abort.abort()}
    const count=visibleCount.current,key=`jobs:${pid}:${selected??filter}:${signature}:${reload}:${selected?'detail':count}`;
    const request=selected?cachedQuery(key,()=>getJob(pid,selected),abort.signal).then(value=>{if(!abort.signal.aborted)setDetail(value)}):
      cachedQuery(key,async()=>{
        const options=filter==='all'?{}:{bucket:filter};
        const first=await listJobs(pid,{...options,limit:Math.min(100,count)});
        let next=first.nextCursor;const rows=[...first.items];
        while(next&&rows.length<count){
          const page=await listJobs(pid,{...options,limit:Math.min(100,count-rows.length),after:next});
          if(page.changeCursor!==first.changeCursor)throw Error('任务列表更新中，请稍后重新读取。');
          rows.push(...page.items);next=page.nextCursor;
        }
        return {...first,items:rows,nextCursor:next};
      },abort.signal).then(value=>{if(!abort.signal.aborted){setItems(value.items);setCursor(value.nextCursor)}});
    void request.catch(error=>{if(!abort.signal.aborted)setError(error instanceof Error?error.message:'任务读取失败。')})
      .finally(()=>{if(!abort.signal.aborted&&token===generation.current)setLoading(false)});
    return ()=>abort.abort();
  },[pid,enabled,filter,selected,signature,view.syncStatus,reload]);
  async function loadMore(){
    if(!cursor||more)return;const token=generation.current;setMore(true);
    try{const value=await listJobs(pid,{...(filter==='all'?{}:{bucket:filter}),after:cursor});
      if(token===generation.current){setItems(old=>{const rows=[...old,...value.items.filter(i=>!old.some(o=>o.job.id===i.job.id))];visibleCount.current=rows.length;return rows});setCursor(value.nextCursor)}}
    catch(error){if(token===generation.current)setError(error instanceof Error?error.message:'任务读取失败。')}
    finally{if(token===generation.current)setMore(false)}
  }
  async function control(action:'cancel'|'reconcile'|'resume'){
    if(!detail||blocked)return;setWorking(true);const operation=jobControl(detail.task,action);
    try{
      const receipt=await controller.mutateCanvas(operation);
      if(receipt&&receipt.outcome!=='rejected')notify.notify({projectId:pid,key:'operation:'+receipt.operationId,level:'success',
        message:{cancel:'取消请求已登记，结果以任务状态为准。',reconcile:'核对请求已登记。',resume:'继续请求已登记。'}[action]});
    }finally{setWorking(false);setReload(n=>n+1)}
  }
  const job=detail?.task.job,node=view.snapshot?.nodes.find(n=>n.id===job?.outputNodeId)??view.snapshot?.nodes.find(n=>n.id===(job?.targetNodeId??view.snapshot?.resultVersions.find(v=>v.id===job?.outputs[0]?.resultVersionId)?.nodeId));
  const title=(item:JobsObservation)=>view.snapshot?.nodes.find(n=>n.id===item.job.targetNodeId)?.title??
    view.snapshot?.inputSnapshots.find(s=>s.id===item.job.inputSnapshotId)?.targetNode.title??(item.job.kind==='asset_import'?item.job.networkImport?.title??'网络素材导入':item.job.kind==='task_plan'?item.job.plan?.title??'任务计划':'来源节点已删除');
  const resultNode=view.snapshot?.nodes.find(n=>n.id===(view.snapshot?.resultVersions.find(v=>v.id===result)?.nodeId??job?.targetNodeId));
  if(result&&job&&resultNode)return <div className="task-results"><button type="button" className="task-back" onClick={()=>setResult(null)}>‹ 返回任务详情</button>
    <ResultDetails key={result} projectId={pid} nodeId={resultNode.id} resultId={result} cursor={stateCursor} onBack={()=>setResult(null)}/>
    {resultNode&&<button type="button" className="task-action" disabled={blocked||!resultNode.presentation.visible} onClick={()=>void onHistory(resultNode.id)}>在节点历史中选择版本</button>}
  </div>;
  return <div className="task-panel" data-testid="task-panel" aria-busy={loading}>
    <div className="task-toolbar">{selected?<button type="button" className="task-back" onClick={()=>{setSelected(null);setDetail(null)}}>‹ 返回任务列表</button>:
      <div className="task-filters" aria-label="任务筛选">{filters.map(([key,label])=><button type="button" key={key} aria-pressed={key===filter} onClick={()=>setFilter(key)}>{label}</button>)}</div>}
      <button type="button" className="task-refresh" aria-label="刷新任务" onClick={()=>setReload(n=>n+1)}><Icon name="refresh"/></button></div>
    {error&&<div role="alert" className="task-error">{error}<button type="button" onClick={()=>setReload(n=>n+1)}>重新读取</button></div>}
    {loading&&!detail&&(!!selected||!items.length)?<p className="task-empty" role="status">正在读取任务…</p>:selected&&detail&&job?<>
      <div className="task-detail-title"><h3>{title(detail.task)}</h3><span className={'task-status task-status--'+job.status}>{jobLabel(job)}</span></div>
      <TaskPhase job={job}/>
      {job.checkpoint?.motionGeneration&&detail.inputSnapshot?.configuration.type==='generation'&&detail.inputSnapshot.configuration.motionGeneration&&(()=>{
        const state=job.checkpoint.motionGeneration,limits=detail.inputSnapshot.configuration.motionGeneration.limits;
        const repairs=state.rounds.filter((row,i)=>(row.purpose??(i?'repair':'generate'))==='repair').length;
        const refinements=state.rounds.filter(row=>row.purpose==='refine').length;
        return <section className="task-section"><h4>动效生成进度</h4>
          <small>模型请求 {state.rounds.length} / {limits.maxRequests} · 技术修复 {repairs} / {limits.maxRepairs}{repairs>(limits.baseRepairs??2)?'（按进展追加）':''} · 视觉打磨 {refinements} / {limits.maxVisualRefinements??0}</small>
          <small>已记录执行用时 {(state.elapsedMilliseconds/1000).toFixed(1)} 秒；等待期间以实际阶段为准。</small>
          {state.rounds.map(row=><p key={row.requestId} className="task-input">第 {row.round+1} 次 · {row.purpose==='refine'?'视觉打磨':row.purpose==='repair'?'技术修复':'首次生成'}{row.elapsedMilliseconds===undefined?'':` · ${(row.elapsedMilliseconds/1000).toFixed(1)} 秒`}{row.usage.inputTokens===null?'':` · 输入 ${row.usage.inputTokens} token`}{row.usage.outputTokens===null?'':` · 输出 ${row.usage.outputTokens} token`}{row.usage.reasoningTokens===undefined?'':`（含上游报告推理 ${row.usage.reasoningTokens}）`}</p>)}
        </section>;
      })()}
      <div className="task-controls">{(['cancel','reconcile','resume'] as const).map(action=>{
        const availability=detail.task.actions[action];return <button type="button" className="task-action" key={action}
          disabled={blocked||!availability.available} title={availability.reason?(jobReasons[availability.reason]??'当前不可用'):undefined}
          onClick={()=>void control(action)}>{{cancel:'取消',reconcile:'核对状态',resume:'继续'}[action]}</button>})}</div>
      <p className="task-tip">{job.archiveOrigin?'此任务来自导入工程，仅保留历史记录，不会恢复执行。':<>{detail.task.holdsResources?'任务仍占用相关素材。':'任务已结束。'}关闭面板不会取消任务。</>}</p>
      {schedulingLabel(detail.task)&&<p className="task-phase">{schedulingLabel(detail.task)}</p>}
      {job.error&&<div className="task-error" role="status">{job.error.message}<small>{job.error.code}</small></div>}
      {job.checkpoint?.registrationError&&<div className="task-error" role="status">{job.checkpoint.registrationError.message}<small>{job.checkpoint.registrationError.code}</small></div>}
      {job.controlRequests?.at(-1)?.error&&<div className="task-error" role="status">{job.controlRequests.at(-1)!.error!.message}</div>}
      <dl className="task-facts"><div><dt>任务类型</dt><dd>{kinds[job.kind]}</dd></div><div><dt>接受时间</dt><dd>{time(job.acceptedAt)}</dd></div>
        <div><dt>开始时间</dt><dd>{time(job.startedAt)}</dd></div>{job.finishedAt&&<div><dt>结束时间</dt><dd>{time(job.finishedAt)}</dd></div>}
        <div><dt>恢复次数</dt><dd>{Math.max(0,(job.checkpoint?.attempt??1)-1)}</dd></div></dl>
      {detail.task.scheduling&&<dl className="task-facts"><div><dt>队列等待</dt><dd>{(detail.task.scheduling.queueWaitMilliseconds/1000).toFixed(2)} 秒</dd></div>
        <div><dt>资源等待</dt><dd>{(detail.task.scheduling.resourceWaitMilliseconds/1000).toFixed(2)} 秒</dd></div></dl>}
      {job.kind==='task_plan'&&<section className="task-section"><h4>计划步骤</h4>{job.plan?.steps.map(step=>{
        const fact=job.checkpoint?.taskPlan?.steps.find(s=>s.stepId===step.id);
        const labels={pending:'等待前置条件',submitted:'任务已提交',completed:'已完成',failed:'失败',blocked:'前置步骤失败',attention:'需要核对'};
        return <p key={step.id}>{step.id} · {labels[fact?.status??'pending']}{fact?.error&&<small>{fact.error.message}</small>}
          {fact?.jobIds.map(id=><button key={id} type="button" className="task-action" onClick={()=>setSelected(id)}>查看任务</button>)}</p>;
      })}</section>}
      {job.kind!=='task_plan'&&<button type="button" className="task-action" disabled={blocked||!node?.presentation.visible} title={!node?'节点已删除':!node.presentation.visible?'节点当前不可见':undefined}
        onClick={()=>{if(node)void onLocate(node.id)}}>定位节点</button>}
      {job.kind==='asset_import'&&job.networkImport&&<section className="task-section"><h4>下载来源</h4><p style={{overflowWrap:'anywhere'}}>{job.networkImport.url}</p><small>下载并校验成功后创建素材节点</small></section>}
      {detail.inputSnapshot&&<section className="task-section"><h4>执行依据</h4>{detail.inputSnapshot.configuration.type==='generation'?<>
        <p>{detail.inputSnapshot.configuration.model.modelId}</p><pre>{detail.inputSnapshot.configuration.spec.promptParts.map(p=>p.type==='text'?p.text:
          `【${detail.inputSnapshot?.resolvedInputs.find(i=>p.type==='motion_library'?'library' in i.sourceTrace&&i.sourceTrace.library.libraryId===p.libraryId&&i.sourceTrace.library.version===p.version:i.referenceId===p.referenceId)?.sourceTrace.title??'参考'}】`).join('')||'无提示词'}</pre>
      </>:<p>已保存执行文档</p>}
        <small>{detail.inputSnapshot.resolvedInputs.length} 个固定参考</small>
        {detail.inputSnapshot.resolvedInputs.map((input,i)=><p key={i} className="task-input">{input.sourceTrace.title} · {input.asset.kind}</p>)}</section>}
      {job.delivery?.target==='download'&&<section className="task-section"><h4>临时 MP4 下载</h4><p>{job.archiveOrigin?'历史临时文件不随工程迁移，需要时请重新导出。':job.delivery.file?'渲染完成；临时文件不计入工程素材。':'尚无可下载文件。'}</p>
        {job.delivery.file&&<><small>有效期至 {time(job.delivery.file.expiresAt)}</small><button type="button" className="task-action" disabled={working||Date.parse(job.delivery.file.expiresAt)<=Date.now()} onClick={()=>{setWorking(true);void downloadRenderFile(pid,job.id).then(()=>notify.notify({projectId:pid,key:'motion-download:'+job.id,message:'已发起文件下载，保存结果以系统提示为准。',level:'success'})).catch(e=>notify.notify({projectId:pid,key:'motion-download:'+job.id,message:e instanceof Error?e.message:'下载失败。',level:'error'})).finally(()=>setWorking(false))}}>下载 MP4</button></>}
      </section>}
      {job.kind!=='task_plan'&&<section className="task-section"><h4>输出与采用 · {job.outputs.length}</h4>{job.outputs.length===0?<p>尚无正式输出</p>:job.outputs.map(output=>{
        const adoption=detail.adoptions.find(a=>a.resultVersionId===output.resultVersionId),asset=view.snapshot?.assets.find(a=>a.id===output.asset.assetId);
        const deleted=view.snapshot?.assetDeletions.some(d=>d.assetId===output.asset.assetId);
        return <div className="task-output" key={output.outputIndex}><strong>{asset?.name??`候选 ${output.outputIndex+1}`}</strong>
          <span>{deleted?'素材已删除':adoption?.outcome==='adopted'?'已自动采用':'已保留为候选'}</span>
          {adoption?.reasons.length?<small>{adoption.reasons.map(r=>jobReasons[r]??r).join('；')}</small>:null}
          <button type="button" className="task-action" onClick={()=>setResult(output.resultVersionId)}>查看结果</button></div>})}
        {job.checkpoint?.outputChecks?.filter(c=>c.status==='failed').map(c=><p className="task-error" key={c.outputIndex}>候选 {c.outputIndex+1}：{c.error?.message??'验证失败'}</p>)}</section>}
      <details className="task-technical"><summary>任务标识</summary><code>{job.id}</code><small>版本 {job.revision}</small></details>
    </>:!selected&&<>{!items.length&&!loading?<div className="task-empty"><Icon name="tasks"/><h3>{filter==='all'?'当前画布暂无任务':'暂无此类任务'}</h3><p>生成或后台处理任务会显示在这里。</p></div>:
      <TaskList items={items} view={view} title={title} layoutKey={layoutKey} onSelect={id=>{setDetail(null);setSelected(id)}}/>}
      {cursor&&<button type="button" className="task-action task-more" disabled={more} onClick={()=>void loadMore()}>{more?'正在读取…':'加载更多'}</button>}</>}
  </div>;
}
