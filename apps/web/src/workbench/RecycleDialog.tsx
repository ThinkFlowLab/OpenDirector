import {useEffect,useRef,useState} from 'react';
import type {RecycleList,RecycleEmptyRequest,RecycleEmptyBatch} from '@opendirector/contracts';
import {Dialog} from '../ui/Dialog';
import {readRecycle,type WorkspaceController,type WorkspaceView} from '../client/workspace';
import {startEmptyRecycle,getEmptyRecycle,retryEmptyRecycle} from '../client/recycle';
import {checked} from '../client/contracts';
import {SubmissionError} from '../client/local';
import {Icon} from '../ui/Icon';
import {useNotifications} from '../notifications/Notifications';
import {recycleCompletionTracker} from '../notifications/recycleNotifications';

export function RecycleDialog({view,controller,onClose}:{view:WorkspaceView;controller:WorkspaceController;onClose:()=>void}) {
  const notifications=useNotifications();
  const [list,setList]=useState<RecycleList|null>(null);
  const [error,setError]=useState('');
  const [sending,setSending]=useState(false);
  const [confirm,setConfirm]=useState<RecycleEmptyRequest|null>(null);
  const [pending,setPending]=useState<RecycleEmptyRequest|null>(null);
  const pendingRef=useRef<RecycleEmptyRequest|null>(null);
  const mounted=useRef(true),sequence=useRef(0),emptyButton=useRef<HTMLButtonElement>(null);
  const storageKey='opendirector:recycle-empty:'+view.workspace?.projectsRoot;
  const tracker=recycleCompletionTracker(view.workspace?.projectsRoot??'');
  const report=(reason:unknown)=>{
    const message=reason instanceof Error?reason.message:'回收区操作未完成，请核对后重试。';
    setError(message);notifications.notify({key:'recycle-operation',level:'error',message});
  };
  function retain(request:RecycleEmptyRequest|null){
    if(request)localStorage.setItem(storageKey,JSON.stringify(request));else localStorage.removeItem(storageKey);
    pendingRef.current=request;setPending(request);
  }
  async function refresh(){
    const version=++sequence.current;
    try{
      const value=await readRecycle();const original=pendingRef.current;
      if(original){
        let found=value.emptyBatches.find(b=>b.operationId===original.operationId);
        if(!found){try{found=await getEmptyRecycle(original.operationId)}catch(reason){if(!(reason instanceof SubmissionError)||reason.code!=='RECYCLE_BATCH_NOT_FOUND')throw reason}}
        if(found&&pendingRef.current?.operationId===original.operationId){
          retain(null);value.emptyBatches=[found,...value.emptyBatches.filter(b=>b.operationId!==found.operationId)];
        }
      }
      if(mounted.current&&version===sequence.current){tracker.observe(notifications,value.emptyBatches);setList(value);setError('')}
    }catch(reason){if(mounted.current&&version===sequence.current)report(reason)}
  }
  useEffect(()=>{
    mounted.current=true;
    try{const stored=localStorage.getItem(storageKey);if(stored){const request=checked<RecycleEmptyRequest>('RecycleEmptyRequest',JSON.parse(stored));pendingRef.current=request;setPending(request)}}catch(reason){report(reason)}
    void refresh();
    const timer=setInterval(()=>{void refresh()},1200);
    return ()=>{mounted.current=false;++sequence.current;clearInterval(timer)};
  },[storageKey]);
  const running=!!list?.emptyBatches.some(b=>b.status==='running');
  const busy=view.saving||sending;
  const blocked=busy||!!view.pending||!!pending||running||!!view.switching||!!view.layoutSaving||!!view.intentWorking;
  async function send(request:RecycleEmptyRequest){
    const replay=pendingRef.current?.operationId===request.operationId;
    setSending(true);setError('');
    try{
      retain(request);tracker.begin(request.operationId);setConfirm(null);
      const result=await startEmptyRecycle(request);
      tracker.observe(notifications,[result]);
      if(result.operationId===pendingRef.current?.operationId)retain(null);
      await refresh();
    }catch(reason){
      if(reason instanceof SubmissionError&&['PROJECT_BUSY','INVALID_ARGUMENT','HOST_STARTING','HOST_RECOVERING','HOST_STOPPING','UNAUTHORIZED'].includes(reason.code)){
        retain(null);if(!replay)tracker.forget(request.operationId);
      }
      report(reason);
    }finally{setSending(false);tracker.wake()}
  }
  async function retry(batch:RecycleEmptyBatch){
    setSending(true);
    tracker.begin(batch.operationId,batch.updatedAt);
    try{const result=await retryEmptyRecycle(batch.operationId);tracker.observe(notifications,[result]);await refresh()}
    catch(reason){if(reason instanceof SubmissionError)tracker.forget(batch.operationId);report(reason)}finally{setSending(false);tracker.wake()}
  }
  return <><Dialog title="回收区" onClose={onClose} busy={busy}>
    <div className="dialog-body"><p>恢复后可从画布菜单切换，当前画布保持不变。</p>
      <div className="recycle-list">{list?.items.map(entry=><div className="recycle-entry" key={entry.trashId}>
        <Icon name="project"/><div><strong>{entry.project.name}</strong><small>{new Date(entry.deletedAt).toLocaleString('zh-CN')}</small></div>
        <button type="button" className="secondary-button" aria-label={`恢复画布“${entry.project.name}”`} disabled={blocked}
          onClick={async()=>{if(await controller.restore(entry))await refresh();else {setError(controller.getState().error);if(controller.getState().pending)onClose()}}}>恢复</button>
      </div>)}</div>
      {list&&!list.items.length&&!running&&!list.issues.length&&!list.emptyBatches.some(b=>b.items.some(i=>i.status==='failed'))&&<p className="recycle-empty">回收区为空</p>}
      {list?.emptyBatches.filter(batch=>batch.status!=='completed').map(batch=>{
        const removed=batch.items.filter(i=>i.status==='deleted').length;
        const failed=batch.items.filter(i=>i.status==='failed');const skipped=batch.items.filter(i=>i.status==='skipped');
        const completed=batch.items.filter(i=>['deleted','failed','skipped'].includes(i.status)).length;
        return <div className="recycle-cleanup" key={batch.operationId}>
          <p role="status">{batch.status==='running'?`正在清理，已完成 ${completed}/${batch.items.length}`:
            `清理未全部完成：成功 ${removed}，失败 ${failed.length}，未处理 ${skipped.length}`}</p>
          {[...failed,...skipped].map(item=><p className="dialog-warning" key={item.trashId}>{item.name}：{item.error?.message}</p>)}
          {!!failed.length&&<button type="button" className="secondary-button" disabled={blocked} onClick={()=>{void retry(batch)}}>重试剩余清理</button>}
        </div>;
      })}
      {pending&&<div className="recycle-cleanup"><p className="dialog-warning">清理提交结果待核对，已保留本次确认的清单。</p>
        <button type="button" className="secondary-button" disabled={busy} onClick={()=>{void refresh()}}>核对原请求</button>
        <button type="button" className="secondary-button" disabled={busy} onClick={()=>{void send(pending)}}>重试原请求</button></div>}
      {list?.issues.map((issue,index)=><p className="dialog-warning" key={index}>{issue.message}</p>)}
      {error&&<p className="dialog-warning" role="alert">{error}</p>}
      {!list&&!error&&<p>正在读取…</p>}
      <p className="recycle-note">清空将永久删除工程及其素材，无法恢复，也无法撤销。</p>
    </div><div className="dialog-footer">
      <button ref={emptyButton} type="button" className="danger-button" disabled={blocked||!list?.items.length||!!error} onClick={()=>{
        if(list?.items.length)setConfirm(checked<RecycleEmptyRequest>('RecycleEmptyRequest',{contractVersion:1,operationId:crypto.randomUUID(),items:list.items.map(e=>({trashId:e.trashId,projectId:e.project.id,revision:e.project.revision}))}));
      }}>清空回收区</button>
      <button type="button" className="secondary-button" disabled={busy} onClick={()=>{void refresh()}}>刷新</button>
      <button type="button" className="primary-button" disabled={busy} onClick={onClose}>完成</button></div>
  </Dialog>
  {confirm&&<Dialog title="清空回收区" busy={busy} onClose={()=>{setConfirm(null);emptyButton.current?.focus()}}>
    <div className="dialog-body"><p>将永久删除回收区中的 {confirm.items.length} 个工程及其素材，无法恢复，也无法通过撤销找回。</p>
      {!!list?.issues.length&&<p className="dialog-warning">另有 {list.issues.length} 项异常，本次保留，请按回收区提示处理。</p>}</div>
    <div className="dialog-footer"><button type="button" className="secondary-button" disabled={busy} onClick={()=>{setConfirm(null);emptyButton.current?.focus()}}>取消</button>
      <button type="button" className="danger-button" disabled={busy} onClick={()=>{void send(confirm)}}>永久清空</button></div>
  </Dialog>}</>;
}
