import {useCallback,useEffect,useState} from 'react';
import type {CanvasHistoryStatusResponse} from '@opendirector/contracts';
import type {WorkspaceController,WorkspaceView} from '../client/workspace';

export function useCanvasUndo(view:WorkspaceView,controller:WorkspaceController){
  const [value,setValue]=useState<{data:CanvasHistoryStatusResponse;head:number}|null>(null),[error,setError]=useState(''),[reload,setReload]=useState(0);
  const pid=view.snapshot?.project.id,revision=view.snapshot?.historyStates?.[0]?.revision??0;
  const refresh=useCallback(()=>setReload(n=>n+1),[]);
  useEffect(()=>{
    const abort=new AbortController();
    if(!pid||view.switching){setValue(null);setError('');return}
    if(view.saving)return;
    const timer=setTimeout(()=>{void controller.readHistoryStatus(abort.signal).then(h=>{if(!abort.signal.aborted){setValue({data:h,head:revision});setError('')}})
      .catch(e=>{if(!abort.signal.aborted)setError(e instanceof Error?e.message:'读取撤销状态失败。')})},60);
    return ()=>{clearTimeout(timer);abort.abort()};
  },[pid,revision,view.switching,view.saving,view.error,controller,reload]);
  useEffect(()=>{window.addEventListener('focus',refresh);return()=>window.removeEventListener('focus',refresh)},[refresh]);
  const current=value&&value.data.projectId===pid&&value.head===revision?value.data:null,local=controller.localHistory,editing=controller.editorHistory;
  const busy=!!view.historyWorking||view.switching||!pid;
  const undo={summary:editing?.summary??local.undo?.summary??current?.undo.summary??'',available:!busy&&(!!editing||!!local.undo||!error&&!!current?.undo.available),reason:busy?'处理中':error||current?.undo.reason||(!current?'正在读取下一步操作。':'当前没有可撤销的操作。')};
  const redo={summary:local.redo?local.redoSummary:current?.redo.summary??'',available:!busy&&!editing&&!view.layoutPending&&!view.intentPending&&(!!local.redo||!error&&!!current?.redo.available),reason:busy?'处理中':editing?'请先完成当前编辑。':error||current?.redo.reason||(!current?'正在读取下一步操作。':'当前没有可重做的操作。')};
  const change=async(key:'undo'|'redo')=>{
    // Pointer-up can publish a completed local gesture immediately before the
    // toolbar click. Read that live queue instead of a previous render's item.
    const live=controller.localHistory;
    try{await controller.changeHistory(key,key==='undo'?live.undo?.id??local.undo?.id??current?.undo.actionId:current?.redo.actionId)}finally{refresh()}
  };
  return {undo,redo,change};
}
