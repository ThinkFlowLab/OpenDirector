import {downloadRenderFile} from '../client/renderDownloads';
import {createContext,useContext,useEffect,useMemo,useRef,useState,type ReactNode} from 'react';
import type {MotionGetResponse,MotionToolAvailability,CommandsCommand} from '@opendirector/contracts';
import type {WorkspaceController} from '../client/workspace';
import {readMotion,motionPlan,motionEdit} from '../client/motion';
import {getJob} from '../client/jobs';
import {getOperation} from '../client/local';
import {checked} from '../client/contracts';
import {TimelineExports} from '../client/timelineExports';
import {useNotifications} from '../notifications/Notifications';
import {FRAME} from './motionEditorModel';
import {MotionFrameEditor} from './MotionFrameEditor';
type Delivery='image_node'|'video_node'|'download';
type Selection={base:MotionGetResponse;delivery:Delivery;frame:number};
const Context=createContext<{open:(nodeId:string,delivery:Delivery,frame?:number)=>Promise<void>}|null>(null);
export function useMotionOutputs(){const context=useContext(Context);if(!context)throw Error('缺少动效输出服务');return context}
export function useMotionOutputTools(projectId:string,nodeId:string,resultVersionId:string|null){
  const [tools,setTools]=useState<MotionToolAvailability[]>([]);
  useEffect(()=>{setTools([]);if(!resultVersionId)return;const abort=new AbortController();let timer:ReturnType<typeof setTimeout>|undefined;
    async function load(){try{const value=await motionPlan(projectId,nodeId,'image_node',{frame:0,resultVersionId:resultVersionId!},abort.signal);if(!abort.signal.aborted)setTools(value.tools??[])}catch{/* Admission rechecks availability and supplies the precise failure. */}
      if(!abort.signal.aborted)timer=setTimeout(()=>void load(),5000)}
    void load();return()=>{abort.abort();clearTimeout(timer)};
  },[projectId,nodeId,resultVersionId]);return tools;
}
export function MotionOutputsProvider({controller,projectsRoot,children}:{controller:WorkspaceController;projectsRoot:string;children:ReactNode}){
  const center=useNotifications(),[selection,setSelection]=useState<Selection|null>(null),opening=useRef(false);
  const generation=useRef(0);
  const exports=useMemo(()=>new TimelineExports({kind:'motion_render',key:'opendirector:motion-downloads:'+projectsRoot,storage:sessionStorage,
    operation:async(projectId,operationId)=>(await getOperation({contractVersion:1,projectId,query:'operation.get',payload:{operationId}})).receipt,
    job:async(projectId,jobId)=>(await getJob(projectId,jobId)).task.job,
    output:job=>{if(job.delivery?.target!=='download'||!job.delivery.file||job.outputs.length)throw Error('尚无可下载的临时 MP4。');return job.id},
    download:downloadRenderFile,notify:center.notify}),[projectsRoot,center]);
  useEffect(()=>{exports.start();const off=controller.subscribeReceipts((receipt,command)=>{if(command.command==='motion.render'&&command.payload.delivery==='download')exports.accept(command.operationId,receipt)});
    return()=>{off();exports.stop();generation.current++}},[exports,controller]);
  const close=()=>{generation.current++;setSelection(null);opening.current=false};
  useEffect(()=>controller.subscribe(()=>{if(selection&&controller.getState().snapshot?.project.id!==selection.base.projectId)close()}),[controller,selection]);
  async function open(nodeId:string,delivery:Delivery,frame=0){
    if(opening.current||selection)return;const pid=controller.getState().snapshot?.project.id;if(!pid)return;
    const token=++generation.current;opening.current=true;
    try{if(!await controller.prepareContent())throw Error('请先完成当前编辑的保存或核对。');
      const base=await readMotion(pid,nodeId,{scope:'working',includeProgram:true,includeBundle:false});
      if(token!==generation.current||controller.getState().snapshot?.project.id!==pid)return;
      if(!base.program||base.diagnostic)throw Error(base.diagnostic?.message??'没有可输出的动效分镜。');
      if(delivery==='image_node')setSelection({base,delivery,frame:Math.max(0,Math.min(base.program.scene.duration/FRAME-1,Math.round(frame)))});
      else await submit(base,delivery);
    }catch(e){center.notify({key:'motion-output-open',level:'error',message:e instanceof Error?e.message:'读取动效失败。'})}
    finally{if(token===generation.current)opening.current=false}
  }
  async function submit(base:MotionGetResponse,delivery:Delivery,frames?:number[]){
    let operationId:string|null=null;
    try{
      if(!await controller.prepareContent())throw Error('请先完成当前编辑的保存或核对。');
      const state=controller.getState();if(state.snapshot?.project.id!==base.projectId||state.pending||state.saving)throw Error('工程或操作状态已变化，请重新打开。');
      let fresh=await readMotion(base.projectId,base.nodeId,{scope:'working',includeBundle:false});
      if(fresh.resultVersionId!==base.resultVersionId||fresh.working?.revision!==base.working?.revision)throw Error('分镜已变化，请重新执行输出操作。');
      if(fresh.working?.dirty){const node=controller.getState().snapshot?.nodes.find(n=>n.id===base.nodeId);if(!node)throw Error('来源节点不存在。');
        const receipt=await controller.mutateCanvas(motionEdit(fresh,{key:'publish'},node.selectionRevision));if(receipt?.outcome!=='applied')throw Error('尚未发布工作改动，请核对原操作。');
        fresh=await readMotion(base.projectId,base.nodeId,{includeBundle:false});}
      if(!fresh.resultVersionId)throw Error('没有正式分镜版本。');
      const options={resultVersionId:fresh.resultVersionId,...(delivery==='image_node'?{frames:frames!}:{background:'#000000'})};
      const plan=await motionPlan(base.projectId,base.nodeId,delivery,options);if(!plan.canRender)throw Error(plan.reason==='MOTION_RENDERER_UNAVAILABLE'?'当前宿主取帧或编码执行器不可用。':`当前输出不可执行：${plan.reason}`);
      if(controller.getState().snapshot?.project.id!==base.projectId)throw Error('工程已变化，请重新执行输出操作。');
      operationId=crypto.randomUUID();
      const command=checked<CommandsCommand>(delivery==='image_node'?'MotionExtractFrameCommand':'MotionRenderCommand',{
        contractVersion:1,projectId:base.projectId,operationId,expectedVersions:plan.expectedVersions,
        command:delivery==='image_node'?'motion.extract_frame':'motion.render',payload:{nodeId:base.nodeId,...options,...(delivery==='image_node'?{}:{delivery})}});
      if(delivery==='download')exports.register(base.projectId,base.nodeId,operationId);
      const receipt=await controller.mutateCanvas(command);
      if(delivery==='download'){if(receipt)exports.accept(operationId,receipt);else if(controller.getState().pending)exports.uncertain(operationId);else exports.reject(operationId,'本次未提交下载任务。')}
      if(receipt?.outcome==='accepted'){center.notify({projectId:base.projectId,key:'motion-output:'+operationId,message:delivery==='download'?'已提交 MP4 渲染，完成后发起文件下载。':'已提交动效输出，可在任务面板查看进度。',level:'success'});close()}
      else if(controller.getState().pending){close()}
      else throw Error(receipt?.error?.message??controller.getState().error??'本次输出未被接受。');
    }catch(e){if(delivery==='download'&&operationId)exports.uncertain(operationId);throw e}
  }
  return <Context.Provider value={{open}}>{children}{selection&&<MotionCaptureDialog key={selection.base.nodeId} selection={selection} onClose={close} onSubmit={frames=>submit(selection.base,'image_node',frames)}/>}</Context.Provider>;
}
function MotionCaptureDialog({selection,onClose,onSubmit}:{selection:Selection;onClose:()=>void;onSubmit:(frames:number[])=>Promise<void>}){
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),locked=useRef(false),{base,frame}=selection;
  async function confirm(frames:number[]){
    if(locked.current)return;locked.current=true;setBusy(true);setError('');
    try{await onSubmit(frames)}catch(e){setError(e instanceof Error?e.message:'动效取帧失败。')}
    finally{locked.current=false;setBusy(false)}
  }
  return <MotionFrameEditor projectId={base.projectId} nodeId={base.nodeId} program={base.program!} initialFrame={frame} busy={busy} error={error} onClose={onClose} onConfirm={frames=>void confirm(frames)}/>;
}
