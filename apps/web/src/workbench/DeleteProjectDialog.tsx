import {useEffect,useState} from 'react';
import type {CoreProject,RecycleDeleteCheck} from '@opendirector/contracts';
import {Dialog} from '../ui/Dialog';
import {checkProjectDelete,type WorkspaceController,type WorkspaceView} from '../client/workspace';
import {getOperation} from '../client/local';
import {useNotifications} from '../notifications/Notifications';

export function DeleteProjectDialog({project,view,controller,onClose}:{project:CoreProject;view:WorkspaceView;controller:WorkspaceController;onClose:()=>void}) {
  const notifications=useNotifications();
  const report=(message:string)=>{setError(message);notifications.notify({key:`project-delete:${project.id}`,level:'error',message})};
  const [check,setCheck]=useState<RecycleDeleteCheck|null>(null);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState('');
  async function refresh(){
    setLoading(true);
    try{setCheck(await checkProjectDelete(project.id));setError('')}
    catch(reason){report(reason instanceof Error?reason.message:'无法检查画布，请稍后重试。')}
    finally{setLoading(false)}
  }
  useEffect(()=>{void refresh()},[project.id]);
  async function reconcile(){
    if(!check)return;
    setLoading(true);
    try{
      for(const operationId of check.pendingOperationIds)await getOperation({contractVersion:1,projectId:project.id,query:'operation.get',payload:{operationId}});
      await refresh();
    }catch{report('暂时无法完成核对，请在发起操作的页面核对或重试。');setLoading(false)}
  }
  async function remove(){
    if(!check)return;
    const ok=await controller.trash(check.project);
    if(ok||controller.getState().pending)onClose();
    else setError(controller.getState().error||'删除未完成，请重新检查后重试。');
  }
  return <Dialog title="删除画布" onClose={onClose} busy={view.saving}>
    <div className="dialog-body"><p className="delete-project-name">“{check?.project.name??project.name}”</p>
      <p>画布将移入本地回收区，工程数据和素材会完整保留。你可以在设置的“回收区”中恢复。</p>
      {check?.reasons.map(reason=><p className="dialog-warning" key={reason.code}>{reason.message}</p>)}
      {!!check?.pendingOperationIds.length&&<button type="button" className="secondary-button" disabled={loading||view.saving} onClick={()=>{void reconcile()}}>核对操作</button>}
    </div>
    <div className="dialog-footer"><button type="button" className="secondary-button" disabled={view.saving} onClick={onClose}>取消</button>
      <button type="button" className="secondary-button delete-recheck-button" aria-busy={loading}
        disabled={loading||view.saving} onClick={()=>{void refresh()}}>{loading?'检查中…':'重新检查'}</button>
      <button type="button" className="danger-button" disabled={loading||view.saving||!!view.pending||!check?.allowed||!!error}
        onClick={()=>{void remove()}}>{view.saving?'正在移入…':'移入回收区'}</button></div>
  </Dialog>;
}
