import {useEffect,useMemo,useRef,useState} from 'react';
import type {CanvasTimelineGetResponse,CanvasTimelinePlan,CommandsTimelineOperation,CommandsTimelineEditCommand,CoreNode,ProjectTimelineData,ProjectSubtitleData} from '@opendirector/contracts';
import type {WorkspaceController,WorkspaceView} from '../client/workspace';
import {readTimeline,readTimelinePlan,timelineEdit} from '../client/timeline';
import {submitCommand} from '../client/local';
import {rejectedTimelineAddition} from '../client/timelineRejections';
import {useNotifications} from '../notifications/Notifications';
import {projectOperation} from './timelineEditorModel';
interface Intent {op:CommandsTimelineOperation;sources:CoreNode[];command?:CommandsTimelineEditCommand}
export function useTimelineEditing(view:WorkspaceView,controller:WorkspaceController,nodeId:string){
  const pid=view.snapshot!.project.id,center=useNotifications();
  const [base,setBase]=useState<CanvasTimelineGetResponse|null>(null),[plan,setPlan]=useState<CanvasTimelinePlan|null>(null),[error,setError]=useState(''),[count,setCount]=useState(0);
  const current=useRef(base),queue=useRef<Intent[]>([]),running=useRef<Promise<boolean>|null>(null),failed=useRef(false),conflict=useRef(false),alive=useRef(true);
  const doc=view.snapshot!.editorDocuments.find(d=>d.ownerNodeId===nodeId&&d.kind==='timeline'),sub=view.snapshot!.editorDocuments.find(d=>d.ownerNodeId===nodeId&&d.kind==='subtitle');
  useEffect(()=>{alive.current=true;return()=>{alive.current=false}},[]);
  function accept(b:CanvasTimelineGetResponse,p:CanvasTimelinePlan){current.current=b;if(alive.current){setBase(b);setPlan(p)}}
  useEffect(()=>{if(queue.current.length||running.current)return;const a=new AbortController();
    void Promise.all([readTimeline(pid,nodeId,a.signal),readTimelinePlan(pid,nodeId,a.signal)]).then(([b,p])=>{if(!a.signal.aborted&&!queue.current.length){accept(b,p.plan);setError('')}}).catch(e=>{if(!a.signal.aborted)setError(e.message)});return()=>a.abort();
  },[pid,nodeId,doc?.revision,sub?.revision,view.snapshot!.nodes.find(n=>n.id===nodeId)?.revision,view.snapshot!.assetDeletions.length]);
  async function process(){
    if(running.current)return running.current;
    const work=(async()=>{failed.current=false;setError('');
      try{while(queue.current.length){const item=queue.current[0],before=current.current!;
        item.command??=timelineEdit(before,item.op,item.sources);
        const receipt=await submitCommand(item.command);
        if(rejectedTimelineAddition(item.command,receipt)){
          queue.current.shift();setCount(queue.current.length);
          center.notify({key:'timeline-add:'+item.command.operationId,level:'warning',message:receipt.error?.message??'该素材不能添加到时间线。'});
          continue;
        }
        if(receipt.outcome!=='applied'){if(receipt.error?.code==='VERSION_CONFLICT')conflict.current=true;throw new Error(receipt.error?.message??'时间线保存未完成。')}
        const [b,p]=await Promise.all([readTimeline(pid,nodeId),readTimelinePlan(pid,nodeId)]);
        queue.current.shift();setCount(queue.current.length);
        // Bridge only our acknowledged revisions. Foreign changes never rebase queued edits.
        const owned=before.expectedVersions.filter(v=>v.objectType==='editor_document');
        const changed=owned.some(v=>b.expectedVersions.find(n=>n.id===v.id)?.revision!==(receipt.changes.find(c=>c.id===v.id)?.revision??v.revision));
        if(changed&&queue.current.length){conflict.current=true;accept(b,p.plan);throw new Error('时间线已被其他入口修改。后续编辑保留在本机，请重新核对后处理。')}
        accept(b,p.plan);
      }center.dismissKey('timeline-save');return true;
      }catch(e){failed.current=true;const message=e instanceof Error?e.message:'时间线保存失败。';if(alive.current)setError(message);center.notify({key:'timeline-save',level:'error',persistent:true,message:message+' 编辑内容已保留。'});return false}
    })();running.current=work;
    try{return await work}finally{running.current=null}
  }
  function enqueue(op:CommandsTimelineOperation,sources:CoreNode[]=[],baseline?:CanvasTimelineGetResponse){if(!current.current||failed.current)return false;queue.current.push({op,sources,command:baseline&&!queue.current.length?timelineEdit(baseline,op,sources):undefined});setCount(queue.current.length);void process();return true}
  async function flush(){if(running.current)return await running.current;return !queue.current.length}
  useEffect(()=>controller.setEditorGuard('timeline.edit',flush),[controller]);
  useEffect(()=>{const leave=(e:BeforeUnloadEvent)=>{if(queue.current.length){e.preventDefault();e.returnValue=''}};window.addEventListener('beforeunload',leave);return()=>window.removeEventListener('beforeunload',leave)},[]);
  async function retry(){if(conflict.current)return false;return await process()}
  function reload(){queue.current=[];failed.current=false;conflict.current=false;setCount(0);setError('');center.dismissKey('timeline-save');void Promise.all([readTimeline(pid,nodeId),readTimelinePlan(pid,nodeId)]).then(([b,p])=>accept(b,p.plan)).catch(e=>setError(e.message))}
  const projected=useMemo(()=>{
    let value=base?{data:base.document.data as ProjectTimelineData,sub:base.subtitle.data as ProjectSubtitleData}:null;
    if(value)for(const item of queue.current)value=projectOperation(value.data,value.sub,item.op);
    return value;
  },[base,count]);
  return {base,plan,error,count,enqueue,flush,retry,reload,projected,hasPending:()=>queue.current.length>0};
}
