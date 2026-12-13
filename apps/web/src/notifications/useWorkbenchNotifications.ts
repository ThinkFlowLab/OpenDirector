import {useEffect,useRef,useCallback} from 'react';
import type {WorkspaceView,WorkspaceController} from '../client/workspace';
import {useNotifications} from './Notifications';
import type {NotificationCenter} from './store';
import {updateJobNotifications} from './jobNotifications';
import {useRecycleNotifications} from './useRecycleNotifications';

export function showPendingOperation(center:NotificationCenter,view:WorkspaceView,controller:WorkspaceController){
  const pending=view.pending;if(!pending)return;
  center.notify({key:'pending-operation',level:'warning',persistent:true,
    message:(pending.command==='nodes.delete'?'删除结果待核对。':'操作结果待核对。')+
      (view.error&&view.errorCode!=='RECEIPT_UNKNOWN'?` ${view.error}`:''),
    actions:[{label:'核对结果',disabled:view.saving,run:()=>controller.reconcile()},
      {label:'按原请求重试',disabled:view.saving,run:()=>controller.reconcile(true)}]});
}

export function useWorkbenchNotifications({view,controller,error,onReconnect,stopping,stopped,nativeRecovery=false}:{view:WorkspaceView;controller:WorkspaceController;
  error:string;onReconnect:()=>void;stopping:boolean;stopped:boolean;nativeRecovery?:boolean}){
  const center=useNotifications();
  useRecycleNotifications(view.workspace?.projectsRoot,stopping||stopped);
  const uncertain=useRef<string|null>(null);
  const recoverySignature=useRef('');
  const reconnectRef=useRef(onReconnect);reconnectRef.current=onReconnect;
  const reconnect=useCallback(()=>reconnectRef.current(),[]);
  const projectId=view.snapshot?.project.id??null;
  const jobStates=useRef(new Map<string,string>());
  const jobProject=useRef<string|null>(null);
  useEffect(()=>{
    const initial=jobProject.current!==projectId;
    if(initial){jobStates.current.clear();jobProject.current=projectId}
    updateJobNotifications(center,view.snapshot?.jobs??[],jobStates.current,initial);
  },[center,view.snapshot]);
  // Receipt callbacks can arrive before React has committed a newly selected project.
  useEffect(()=>center.setProject(projectId),[center,projectId]);
  const showPending=()=>showPendingOperation(center,view,controller);
  useEffect(()=>{
    if(view.intentBlocked&&!view.pending)center.notify({key:'canvas-intent-recovery',projectId,
      message:view.intentReason||'有待保存的创建或连线，请核对后继续。',level:'warning',persistent:true,
      actions:[{label:'继续待保存操作',disabled:view.saving,run:()=>controller.continueCanvasIntents()},
        {label:'取消未发送操作',disabled:view.saving,run:()=>controller.discardCanvasIntents()}]});
    else center.dismissKey('canvas-intent-recovery');
  },[center,projectId,view.intentBlocked,view.intentReason,view.pending,view.saving,controller]);
  useEffect(()=>{
    if(view.errorCode==='LAYOUT_CONFLICT'&&!view.pending)center.notify({key:'layout-recovery',projectId,message:view.error,level:'warning',persistent:true,
      actions:[{label:'重新应用布局',run:()=>controller.retryLayout()},{label:'放弃未保存布局',run:()=>controller.discardLayout()}]});
    else center.dismissKey('layout-recovery');
  },[center,projectId,view.errorCode,view.error,view.pending,controller]);
  useEffect(()=>{
    if(!view.pending){uncertain.current=null;center.dismissKey('pending-operation');return}
    if(!view.saving||view.errorCode==='RECEIPT_UNKNOWN')uncertain.current=view.pending.operationId;
    if(uncertain.current===view.pending.operationId)showPending();
  },[center,view.pending?.operationId,view.error,view.errorCode,view.saving,controller]);
  useEffect(()=>{
    const recoveryError=!!view.error&&['SYNC_DISCONNECTED','UNAUTHORIZED','PENDING_STORAGE_ERROR'].includes(view.errorCode);
    const syncLost=!!view.snapshot&&view.syncStatus==='error'&&!view.switching;
    const recover=!view.pending&&(recoveryError||syncLost);
    if(recover){
      const message=recoveryError?view.error:'同步中断，请重新连接。',signature=`${message}:${stopping||stopped}`;
      if(recoverySignature.current===signature)return;
      recoverySignature.current=signature;
      center.notify({key:'workspace-recovery',message,level:'error',persistent:true,
        actions:[{label:nativeRecovery?'重新打开工作台':'重新连接',disabled:stopping||stopped,run:reconnect}]});
    }else{recoverySignature.current='';center.dismissKey('workspace-recovery')}
  },[center,projectId,view.error,view.errorCode,view.pending?.operationId,view.syncStatus,view.switching,stopping,stopped,reconnect,nativeRecovery]);
  useEffect(()=>{
    const recoveryError=['SYNC_DISCONNECTED','UNAUTHORIZED','PENDING_STORAGE_ERROR','LAYOUT_CONFLICT','CANVAS_INTENT_RECOVERY'].includes(view.errorCode);
    if(view.error&&!view.pending&&!recoveryError)center.notify({key:`workspace:${view.operationId??view.errorCode+view.error}`,
      projectId,message:view.error,level:'error'});
  },[center,projectId,view.error,view.errorCode,view.operationId,view.pending?.operationId]);
  useEffect(()=>{
    if(error)center.notify({key:'host-connection',message:error,level:'error',persistent:true,
      actions:[{label:nativeRecovery?'重新打开工作台':'重新连接',disabled:stopping||stopped,run:reconnect}]});
    else center.dismissKey('host-connection');
  },[center,error,stopping,stopped,reconnect,nativeRecovery]);
  useEffect(()=>{
    if(view.workspace?.legacyProjectsRoot)center.notify({key:'legacy-projects',message:`旧位置存在画布，请迁移后重新读取：${view.workspace.legacyProjectsRoot}`,level:'warning'});
    if(!view.snapshot&&view.workspace?.issues.length)center.notify({key:'project-read',message:'本地画布无法读取，原数据已保留。请在画布列表查看问题。',level:'error',
      actions:[{label:'重新读取',run:()=>controller.initialize()}]});
  },[center,view.workspace?.legacyProjectsRoot,!!view.workspace?.issues.length,!!view.snapshot,controller]);
  useEffect(()=>controller.subscribeReceipts((receipt,command)=>{
    if(command.command==='nodes.add_assets'&&receipt.outcome==='applied')center.notify({key:`operation:${receipt.operationId}`,projectId:receipt.projectId,
      level:'success',message:`已添加 ${receipt.location?.items?.length??0} 个节点。`});
    if(command.command==='nodes.import_files'&&receipt.outcome==='applied')center.notify({key:`operation:${receipt.operationId}`,projectId:receipt.projectId,
      level:'success',message:`已导入 ${receipt.location?.items?.length??0} 个素材并创建节点。`});
    if(command.command==='assets.delete'&&receipt.outcome==='applied')center.notify({key:`operation:${receipt.operationId}`,
      level:'success',message:`已删除 ${command.payload.assetIds.length} 个素材，节点与历史记录已保留。`});
    if(command.command==='nodes.delete'&&receipt.outcome==='applied')center.notify({key:`operation:${receipt.operationId}`,projectId:receipt.projectId,
      level:'success',message:`已删除 ${command.payload.nodeIds.length} 个节点，素材与历史已保留。`});
    const referenceMessage:Record<string,string>={'reference.add':'参考已添加。','reference.remove':'参考已移除。',
      'node.create_connected':'节点与参考已创建。'};
    if(receipt.outcome==='applied'&&receipt.changes.length&&referenceMessage[command.command])center.notify({key:`operation:${receipt.operationId}`,
      projectId:receipt.projectId,level:'success',message:referenceMessage[command.command]});
  }),[center,controller]);
  return {showPending};
}
