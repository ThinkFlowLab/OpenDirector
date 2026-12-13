import {memo,useEffect,useRef,useState} from 'react';
import type {AssistantRun,AssistantRunPresentation,AssistantModelStep,AssistantToolCall,AssistantRunEventsResponse,AssistantRunRecordsResponse,AssistantRunGetResponse,AssistantComposerParts,AssistantJobObservation,AssistantJobWait} from '@opendirector/contracts';
import {agentQuery} from '../client/agent';
import type {WorkspaceView} from '../client/workspace';
import {AgentResults} from './AgentResults';
import {WebSources} from './WebSources';
import {AgentTasks} from './AgentTasks';
import {ChatMarkdown} from './ChatMarkdown';
import {useNotifications} from '../notifications/Notifications';
const isActive=(r:AssistantRun)=>['queued','running','waiting_jobs','reconciling','stopping'].includes(r.status);
const names:Record<string,string>={motion_library_list:'查询动效库',motion_library_get:'读取库内动效',motion_library_add:'添加库内动效',motion_library_save:'保存到动效库',motion_library_delete:'删除我的动效',asset_import_url:'下载并导入素材',web_search:'搜索网页',web_read:'读取网页',project_overview:'读取工程概况',node_search:'查找节点',node_read:'读取节点',node_history:'读取内容版本',asset_search:'查找素材',asset_read:'读取素材',node_create:'创建节点',text_save:'保存正文',job_list:'查找任务',job_get:'读取任务',await_jobs:'等待任务',job_cancel:'取消任务',job_reconcile:'核对任务',job_resume:'恢复任务',generation_catalog:'查看生成能力',generation_get:'读取生成配置',generation_save:'保存生成配置',audio_voices:'查询音色',reference_add:'添加生成参考',reference_remove:'移除生成参考',creation_preflight:'检查生成条件',creation_submit:'提交生成任务',node_select_result:'采用内容版本',media_edit_context:'读取媒体编辑依据',media_edit:'本地编辑媒体',timeline_create:'创建时间线',timeline_get:'读取时间线',timeline_plan:'检查播放计划',timeline_edit:'编辑时间线',timeline_render:'导出成片',motion_get:'读取动效',motion_edit:'编辑动效',motion_plan:'检查动效输出',motion_render:'导出独立视频',motion_extract_frame:'动效取帧',history_status:'读取画布撤销状态',history_undo:'撤销画布操作',history_redo:'重做画布操作'};
const statuses:Record<string,string>={queued:'等待执行',running:'执行中',waiting_jobs:'等待任务',reconciling:'正在核对',stopping:'正在停止',interrupted:'运行已中断',succeeded:'已完成',stopped:'已停止',failed:'执行失败',needs_input:'需要调整输入'};
export function MessageParts({parts,text}:{parts?:AssistantComposerParts;text:string}){return <div className="chat-message-content">{parts?parts.map((p,i)=>p.type==='text'?p.text:<span key={i} className={`agent-message-token is-${p.type}`}>{p.label}</span>):text}</div>}
async function readRecords(projectId:string,runId:string,kind:AssistantRunRecordsResponse['kind'],signal:AbortSignal){
  const items:AssistantRunRecordsResponse['items']=[];let after=0;
  do{const page=await agentQuery<AssistantRunRecordsResponse>(projectId,'agent.run.records',{runId,kind,after,limit:100},'AssistantRunRecordsResponse',signal);
    if(page.runId!==runId||page.kind!==kind||page.nextCursor!==null&&page.nextCursor<=after)throw Error('运行记录范围或游标不一致。');
    items.push(...page.items);if(page.nextCursor===null)return items;after=page.nextCursor;
  }while(!signal.aborted);
  return items;
}
export const AgentRunView=memo(function AgentRunView({run,presentation,open,enabled,view,fullscreen,onUpdate,onControl,onLocate,onRestore,onTasks}:{run:AssistantRun;presentation?:AssistantRunPresentation;open:boolean;enabled:boolean;view:WorkspaceView;fullscreen:boolean;onUpdate:(r:AssistantRun)=>void;onControl:(r:AssistantRun,a:'stop'|'reconcile'|'resume')=>Promise<void>;onLocate:(id:string)=>Promise<boolean>;onRestore:(r:AssistantRun)=>void;onTasks?:()=>void}){
  const [steps,setSteps]=useState<AssistantModelStep[]>([]),[calls,setCalls]=useState<AssistantToolCall[]>([]),[partial,setPartial]=useState<Record<string,{text:string;reasoning:string}>>({}),[error,setError]=useState(''),[retry,setRetry]=useState(0),[working,setWorking]=useState(false),[visible,setVisible]=useState(false);
  const [observations,setObservations]=useState<AssistantJobObservation[]>([]),[waits,setWaits]=useState<AssistantJobWait[]>([]);
  const historical=useRef(!!run.finishedAt).current;
  const [detailsOpen,setDetailsOpen]=useState(false),[detailsLoaded,setDetailsLoaded]=useState(false),[detailsLoading,setDetailsLoading]=useState(false);
  const root=useRef<HTMLElement>(null),latest=useRef(run),previousStatus=useRef(run.status),notices=useNotifications();latest.current=run;
  useEffect(()=>{if(open&&previousStatus.current!==run.status&&['failed','needs_input'].includes(run.status))notices.notify({projectId:run.projectId,key:'agent-run-failure:'+run.runId,level:'error',message:run.summary||run.stopReason||'本次运行未完成。'});previousStatus.current=run.status},[run.status,run.summary,open,notices]);
  useEffect(()=>{if(!root.current)return;const io=new IntersectionObserver(e=>{if(e.some(v=>v.isIntersecting))setVisible(true)},{rootMargin:'100px'});io.observe(root.current);return()=>io.disconnect()},[]);
  useEffect(()=>{
    if(!open||!enabled||!visible&&!isActive(run))return;
    const abort=new AbortController();let timer:ReturnType<typeof setTimeout>|undefined,cursor=0;const parts:Record<string,{text:string;reasoning:string}>={};
    const request=<T,>(query:'agent.run.get'|'agent.run.events'|'agent.run.records',payload:object,def:string)=>agentQuery<T>(run.projectId,query,payload,def,abort.signal);
    const recordPages=(kind:AssistantRunRecordsResponse['kind'])=>readRecords(run.projectId,run.runId,kind,abort.signal);
    async function taskRecords(){const [oo,ww]=await Promise.all([recordPages('job_observation'),recordPages('job_wait')]);
      if(!abort.signal.aborted){setObservations(oo as AssistantJobObservation[]);setWaits(ww as AssistantJobWait[])}
    }
    async function records(){const [ss,cc]=await Promise.all([recordPages('model_step'),recordPages('tool_call'),taskRecords()]);
      if(!abort.signal.aborted){setSteps(ss as AssistantModelStep[]);setCalls(cc as AssistantToolCall[])}
    }
    async function poll(initial=false){
      if(abort.signal.aborted)return;
      if(document.hidden){timer=setTimeout(()=>void poll(initial),1000);return}
      try{
        const out=await request<AssistantRunEventsResponse>('agent.run.events',{runId:run.runId,after:cursor,limit:100},'AssistantRunEventsResponse');
        if(out.runId!==run.runId||out.after!==cursor||out.events.some((e,i)=>e.eventSequence!==cursor+i+1))throw Error('运行事件身份或顺序不一致。');
        let structural=initial,tasksChanged=false;
        for(const e of out.events){if(e.type==='model.partial'){const p=e.payload;const old=parts[p.stepId]??{text:'',reasoning:''};parts[p.stepId]={text:old.text+p.textDelta,reasoning:old.reasoning+p.reasoningDelta}}else if(e.type==='job.observation'||e.type==='job.waiting'||e.type==='job.wait_finished')tasksChanged=true;else structural=true}
        cursor=out.nextSequence;if(abort.signal.aborted)return;setPartial({...parts});setError('');
        if(structural)await records();else if(tasksChanged)await taskRecords();
        if(out.hasMore){timer=setTimeout(()=>void poll(false),0);return}
        const current=await request<AssistantRunGetResponse>('agent.run.get',{runId:run.runId},'AssistantRunGetResponse');
        if(current.run.runId!==run.runId)throw Error('运行身份不一致。');
        if(abort.signal.aborted)return;onUpdate(current.run);
        if(isActive(current.run))timer=setTimeout(()=>void poll(false),500);
      }catch(e){if(!abort.signal.aborted)setError((e instanceof Error?e.message:'读取运行失败')+'；仅重新读取，不会重新执行。')}
    }
    if(historical)void Promise.all([recordPages('tool_call'),taskRecords()]).then(([cc])=>{if(!abort.signal.aborted){setCalls(cc as AssistantToolCall[]);setError('')}}).catch(e=>{if(!abort.signal.aborted)setError((e instanceof Error?e.message:'读取运行失败')+'；仅重新读取，不会重新执行。')});
    else void poll(true);
    return()=>{abort.abort();if(timer)clearTimeout(timer)};
  },[run.runId,open,enabled,visible,retry,isActive(run)]);
  useEffect(()=>{
    if(!historical||!detailsOpen||detailsLoaded||!open||!enabled)return;
    const abort=new AbortController();setDetailsLoading(true);
    void readRecords(run.projectId,run.runId,'model_step',abort.signal).then(items=>{if(!abort.signal.aborted){setSteps(items as AssistantModelStep[]);setDetailsLoading(false);setDetailsLoaded(true);setError('')}})
      .catch(e=>{if(!abort.signal.aborted)setError(e instanceof Error?e.message:'读取执行过程失败。')}).finally(()=>{if(!abort.signal.aborted)setDetailsLoading(false)});
    return()=>abort.abort();
  },[historical,detailsOpen,detailsLoaded,open,enabled,run.runId,retry]);
  async function control(action:'stop'|'reconcile'|'resume'){setWorking(true);try{await onControl(run,action);setRetry(v=>v+1)}finally{setWorking(false)}}
  const finalResponse=[...steps].reverse().find(s=>s.purpose!=='context_summary'&&s.response?.providerFields?.finishReason==='stop')?.response;
  const finalText=historical?presentation?.text??run.summary:run.status==='succeeded'&&finalResponse?.text?finalResponse.text:run.summary;
  const stepContent=steps.filter(s=>s.purpose!=='context_summary').map(s=>{
    const p=partial[s.id],text=s.response?.text??(p&&p.text.length>s.partialText.length?p.text:s.partialText),reason=s.response?.reasoning??(p&&p.reasoning.length>s.partialReasoning.length?p.reasoning:s.partialReasoning);
    return <div key={s.id}>{reason&&<details className="chat-reasoning"><summary>思考</summary><div><ChatMarkdown text={reason}/></div></details>}{text&&!(run.finishedAt&&s.response?.providerFields?.finishReason==='stop')&&<ChatMarkdown text={text}/>}</div>;
  });
  const toolContent=calls.map(c=><div key={c.id} data-tool-status={c.status}><span>{names[c.intent.name]??c.intent.name}</span><small>{({pending:'待执行',dispatched:'执行中',succeeded:'已完成',failed:'失败',rejected:'未接受',not_executed:'未执行',unknown:'结果待核对'})[c.status]}</small>{!!c.result?.error&&<p>{String((c.result.error as {message?:string}).message??'操作失败')}</p>}</div>);
  return <section ref={root} className="agent-run" data-agent-run={run.runId} data-run-status={run.status}>
    <article className="chat-message chat-message--user"><div className="chat-message-label">你</div><MessageParts parts={run.input.parts} text={run.input.text}/></article>
    <article className="chat-message chat-message--assistant" aria-label="助手回复"><div className="chat-message-label">OpenDirector</div>
      {!historical&&stepContent}
      {!historical&&!!calls.length&&<details className="agent-process"><summary>执行过程 · {calls.length} 项</summary>{toolContent}</details>}
      {run.finishedAt&&<ChatMarkdown text={finalText}/>}
      {historical&&presentation?.hasDetails&&<details className="agent-process agent-history-process" onToggle={e=>setDetailsOpen(e.currentTarget.open)}><summary>思考与执行过程</summary>{detailsOpen&&<div className="agent-history-details">{detailsLoading&&<p role="status">正在读取执行过程…</p>}{stepContent}{toolContent}</div>}</details>}
      <WebSources calls={calls}/>
      <AgentTasks snapshot={view.snapshot} calls={calls} observations={observations} waits={waits} enabled={open&&enabled} onLocate={onLocate} onTasks={onTasks}/>
      <AgentResults calls={calls} view={view} fullscreen={fullscreen} enabled={open&&enabled} onLocate={onLocate}/>
      <div className="agent-run-status" role="status">{statuses[run.status]}{run.completion==='partial'?' · 部分完成':''}{run.stopReason&&run.status!=='succeeded'?` · ${run.stopReason}`:''}</div>
      {run.status==='interrupted'&&<div className="agent-controls"><button className="secondary-button" type="button" disabled={working} onClick={()=>void control('reconcile')}>核对结果</button>{!run.stopRequested&&<button className="secondary-button" type="button" disabled={working} onClick={()=>void control('resume')}>继续执行</button>}<button className="secondary-button" type="button" disabled={working} onClick={()=>void control('stop')}>停止此运行</button></div>}
      {run.finishedAt&&run.status!=='succeeded'&&<button type="button" className="secondary-button" onClick={()=>onRestore(run)}>恢复输入为草稿</button>}
      {error&&<p className="chat-error" role="alert">{error}<button type="button" onClick={()=>setRetry(v=>v+1)}>重新读取</button></p>}
    </article>
  </section>;
});
