import {useEffect,useRef,useState} from 'react';
import type {MotionGetResponse,MotionEditCommand,CommandsReceipt} from '@opendirector/contracts';
import type {WorkspaceController,WorkspaceView} from '../client/workspace';
import {motionEdit,readMotion} from '../client/motion';
import {submitCommand,getOperation} from '../client/local';
import {checked} from '../client/contracts';
import {useNotifications} from '../notifications/Notifications';
import {projectMotion,projectProgram,type MotionOperation} from './motionEditorModel';

export function useMotionEditing(view:WorkspaceView,controller:WorkspaceController,nodeId:string){
  const pid=view.snapshot!.project.id,center=useNotifications();
  const key=`opendirector:motion-pending:${pid}:${nodeId}`;
  const [base,setBase]=useState<MotionGetResponse|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false),[pending,setPending]=useState(false),[conflict,setConflict]=useState(false);
  const current=useRef(base),command=useRef<MotionEditCommand|null>(null),retained=useRef<MotionEditCommand|null>(null),rejected=useRef(false),running=useRef<Promise<boolean>|null>(null),alive=useRef(true),initialized=useRef(false);
  const doc=view.snapshot!.editorDocuments.find(d=>d.ownerNodeId===nodeId&&d.kind==='motion'),node=view.snapshot!.nodes.find(n=>n.id===nodeId);
  function accept(value:MotionGetResponse){current.current=value;if(alive.current)setBase(value)}
  async function load(){const value=await readMotion(pid,nodeId,{scope:'working',includeProgram:true,includeContent:true});accept(value);return value}
  function retain(value:MotionEditCommand|null){command.current=value;setPending(!!value||!!retained.current);if(value)localStorage.setItem(key,JSON.stringify(value));else localStorage.removeItem(key)}
  function fail(message:string){if(alive.current)setError(message);center.notify({projectId:pid,key:'motion-save',level:'error',persistent:true,message:message+' 调整和原操作已保留。'})}
  useEffect(()=>{alive.current=true;return()=>{alive.current=false}},[]);
  useEffect(()=>{let valid=true;
    if(!initialized.current){initialized.current=true;try{const saved=localStorage.getItem(key+':retained');if(saved){const value=checked<MotionEditCommand>('MotionEditCommand',JSON.parse(saved));if(value.projectId!==pid||value.payload.nodeId!==nodeId)throw Error('保留调整身份不匹配');retained.current=value;setPending(true);setConflict(true);setError('仍有保留的调整，请核对原操作后恢复。')}const raw=localStorage.getItem(key);if(raw){const value=checked<MotionEditCommand>('MotionEditCommand',JSON.parse(raw));if(value.projectId!==pid||value.payload.nodeId!==nodeId)throw Error('动效待核对操作身份不匹配');command.current=value;setPending(true);setError('有上次未核对的编辑操作，请核对原操作或按原请求重试。')}}catch(e){fail(e instanceof Error?e.message:'原操作读取失败。')}}
    if(running.current)return;
    void readMotion(pid,nodeId,{scope:'working',includeProgram:true,includeContent:true}).then(value=>{if(valid&&!running.current)accept(value)}).catch(e=>{if(valid)fail(e.message)});
    return()=>{valid=false};
  },[pid,nodeId,doc?.revision,node?.revision,view.snapshot!.assetDeletions.length]);
  async function finish(receipt:CommandsReceipt){
    if(receipt.outcome!=='applied'){
      rejected.current=true;setConflict(['VERSION_CONFLICT','NODE_LOCKED'].includes(receipt.error?.code??''));
      throw Error(receipt.error?.message??'动效编辑未完成。');
    }
    if(command.current?.payload.operation.key!=='rebase'){retained.current=null;localStorage.removeItem(key+':retained')}
    retain(null);rejected.current=false;
    await controller.sync.refresh(receipt.changeCursor);
    await load();if(alive.current){setError(retained.current?'编辑依据已更新，仍有保留的调整，请继续恢复。':'');setConflict(!!retained.current)}center.dismissKey('motion-save');return true;
  }
  async function execute(value:MotionEditCommand){
    if(running.current)return false;
    const task=(async()=>{setBusy(true);try{retain(value);return await finish(await submitCommand(value))}catch(e){fail(e instanceof Error?e.message:'动效保存失败。');return false}finally{if(alive.current)setBusy(false)}})();
    running.current=task;try{return await task}finally{running.current=null}
  }
  function send(operation:MotionOperation,captured?:MotionGetResponse){
    const value=current.current,n=controller.getState().snapshot?.nodes.find(n=>n.id===nodeId);
    if(!value||!n||n.locked||command.current||retained.current||running.current||value.working?.conflict||value.diagnostic)return false;
    const request=motionEdit(captured??value,operation,captured?.working?.baseSelectionRevision??n.selectionRevision);
    // Only completed edits are projected; the request keeps its original CAS and operation identity.
    if(value.bundle&&value.program&&['transform','move','trim'].includes(operation.key))accept({...value,bundle:projectMotion(value.bundle,operation),program:projectProgram(value.program,operation)});
    void execute(request);return true;
  }
  async function flush(){if(running.current&&!await running.current)return false;return !command.current&&!retained.current&&!error}
  async function publish(){
    if(!await flush())return false;
    const value=await load();if(value.working?.conflict){fail('正式分镜已变化，请先处理工作草稿的编辑依据。');return false}
    if(!value.working?.dirty)return true;
    const n=controller.getState().snapshot?.nodes.find(n=>n.id===nodeId);if(!n)return false;
    return await execute(motionEdit(value,{key:'publish'},n.selectionRevision));
  }
  async function recover(retry=false){
    if(running.current)return false;
    const held=command.current;if(!held){try{await load();setError('');return true}catch(e){fail(String(e));return false}}
    if(retry){if(rejected.current)return false;return await execute(held)}
    try{
      const value=await getOperation({contractVersion:1,projectId:pid,query:'operation.get',payload:{operationId:held.operationId}});
      if(value.receipt)return await finish(value.receipt);
      fail('原操作尚无回执，可以按原请求重试。');return false;
    }catch(e){fail(e instanceof Error?e.message:'核对失败。');return false}
  }
  async function resolve(discard=false){
    if(running.current)return false;
    if(command.current&&!rejected.current){fail('请先核对原操作，不能跳过未知结果。');return false}
    const held=retained.current??command.current;
    if(held&&!discard){retained.current=held;localStorage.setItem(key+':retained',JSON.stringify(held));setPending(true)}
    try{
      const fresh=await load(),n=controller.getState().snapshot?.nodes.find(n=>n.id===nodeId);if(!n)return false;
      if(!await execute(motionEdit(fresh,{key:discard?'discard':'rebase'},n.selectionRevision)))return false;
      if(held&&!discard){
        const value=current.current!,latest=controller.getState().snapshot!.nodes.find(n=>n.id===nodeId)!;
        return await execute(motionEdit(value,held.payload.operation,latest.selectionRevision));
      }
      return true;
    }catch(e){fail(e instanceof Error?e.message:'更新依据失败。');return false}
  }
  // Normal project/host departure publishes work; hard exit recovers the durable document and original pending request.
  useEffect(()=>{const before=(e:BeforeUnloadEvent)=>{if(command.current||retained.current||running.current||current.current?.working?.dirty){e.preventDefault();e.returnValue=''}};window.addEventListener('beforeunload',before);return()=>window.removeEventListener('beforeunload',before)},[]);
  return {base,error,busy,pending,conflict:conflict||!!base?.working?.conflict,send,flush,publish,recover,resolve};
}
