import type {WorkspaceView} from '../client/workspace';
import type {AssistantJobObservation,AssistantJobWait,AssistantToolCall} from '@opendirector/contracts';
import {collectTasks,adoptionText,cancellationText,withCurrentAdoption} from './agentTasks';
const statuses:Record<string,string>={queued:'等待执行',running:'执行中',interrupted:'需要处理',succeeded:'已完成',failed:'失败',cancelled:'已取消'};
export function AgentTasks({calls,observations,waits,enabled,onLocate,onTasks,snapshot}:{calls:AssistantToolCall[];observations:AssistantJobObservation[];waits:AssistantJobWait[];enabled:boolean;onLocate:(id:string)=>Promise<boolean>;onTasks?:()=>void;snapshot:WorkspaceView['snapshot']}){
  const selections=snapshot?new Set(snapshot.nodes.flatMap(n=>n.currentResultVersionId?[n.currentResultVersionId]:[])):null;
  const tasks=collectTasks(calls,observations,waits).map(v=>({...v,task:withCurrentAdoption(v.task,selections)}));if(!tasks.length)return null;
  return <section className="agent-tasks" aria-label="关联任务"><div className="agent-tasks-heading"><span>关联任务</span>{onTasks&&<button type="button" disabled={!enabled} onClick={onTasks}>查看任务面板</button>}</div>
    {tasks.map(({task,waiting})=><article key={task.jobId} data-agent-task={task.jobId}>
      <div><button type="button" disabled={!enabled||!task.targetExists} onClick={()=>{if(task.targetNodeId)void onLocate(task.targetNodeId)}} aria-label={`定位任务节点：${task.targetTitle}`}>{task.targetTitle}</button><span>{waiting?'正在等待 · ':''}{statuses[task.status]??task.status}{task.status==='running'&&task.progress!==null?` · ${Math.round(task.progress*100)}%`:''}</span></div>
      {!!task.outputCount&&<p>{adoptionText(task)}</p>}
      {task.cancelRequested&&<p>{cancellationText(task)}</p>}
      {task.controls.some(c=>['pending','running'].includes(c.state))&&<p>控制请求处理中</p>}
      {task.error&&<p>{task.error.message}</p>}
      {task.detailsTruncated&&<p>详情较多，可在任务面板查看完整结果。</p>}
    </article>)}
  </section>;
}
