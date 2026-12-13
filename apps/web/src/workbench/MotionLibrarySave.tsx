import {useEffect,useRef,useState} from 'react';
import type {MotionLibraryItem,MotionLibrarySaveRequest} from '@opendirector/contracts';
import type {WorkspaceController,WorkspaceView} from '../client/workspace';
import {prepareMotionGeneration,readMotion} from '../client/motion';
import {previewMotionLibrarySave,saveMotionLibrary} from '../client/motionLibrary';
import {SubmissionError} from '../client/local';
import {Dialog} from '../ui/Dialog';
import {useNotifications} from '../notifications/Notifications';
import './motion-library.css';

export function MotionLibrarySave({nodeId,view,controller,prepare,onClose,onSaved}:{nodeId:string;view:WorkspaceView;controller:WorkspaceController;prepare?:()=>Promise<boolean>;onClose:()=>void;onSaved:(item:MotionLibraryItem)=>void}){
  const pid=view.snapshot!.project.id,key=`opendirector-motion-library-save:${pid}:${nodeId}`,notices=useNotifications();
  const [pending,setPending]=useState<MotionLibrarySaveRequest|null>(()=>{try{return JSON.parse(sessionStorage.getItem(key)??'null')}catch{return null}});
  const [name,setName]=useState(pending?.name??view.snapshot!.nodes.find(n=>n.id===nodeId)?.title??'我的动效'),[description,setDescription]=useState(pending?.description??'');
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[confirmation,setConfirmation]=useState<string|undefined>();
  const lock=useRef(false),alive=useRef(true),noticeKey=useRef('motion-library-save-confirm:'+crypto.randomUUID());
  useEffect(()=>{alive.current=true;return()=>{alive.current=false;notices.dismissKey(noticeKey.current)}},[]);
  function cancel(){setConfirmation(undefined);notices.dismissKey(noticeKey.current)}
  async function commit(target:MotionLibraryItem|null,original?:MotionLibrarySaveRequest){
    if(lock.current)return;lock.current=true;setBusy(true);setError('');cancel();
    try{
      let request=original;
      if(!request){
        if(prepare&&!await prepare())throw Error('编辑尚未保存，请先处理当前草稿。');
        if(!await prepareMotionGeneration(controller,pid,nodeId))throw Error('无法固定当前分镜，请先处理保存提示。');
        const base=await readMotion(pid,nodeId,{includeBundle:false}),node=controller.getState().snapshot?.nodes.find(n=>n.id===nodeId);
        if(!base.resultVersionId||!node||node.currentResultVersionId!==base.resultVersionId)throw Error('没有可保存的当前分镜，请重新读取。');
        request={contractVersion:1,operationId:crypto.randomUUID(),projectId:pid,nodeId,resultVersionId:base.resultVersionId,selectionRevision:node.selectionRevision,
          name:name.trim(),description,libraryId:target?.libraryId??null,expectedVersion:target?.version??null};
      }
      sessionStorage.setItem(key,JSON.stringify(request));setPending(request);
      const result=await saveMotionLibrary(request);sessionStorage.removeItem(key);setPending(null);
      if(alive.current){onSaved(result.item)}
    }catch(e){
      if(e instanceof SubmissionError){sessionStorage.removeItem(key);setPending(null)}
      const message=e instanceof Error?e.message:'保存动效失败。';if(alive.current)setError(message);
      notices.notify({projectId:pid,key:'motion-library-save-error',level:'error',message,anchorId:'motion-library-save'});
    }finally{lock.current=false;if(alive.current)setBusy(false)}
  }
  async function inspect(){
    if(pending){await commit(null,pending);return}if(lock.current)return;lock.current=true;setBusy(true);setError('');
    let match:MotionLibraryItem|null=null,ready=false;
    try{match=(await previewMotionLibrarySave(name.trim())).match;if(match?.source==='builtin')throw Error('该名称属于内置动效，请使用其他名称。');ready=true}
    catch(e){setError(e instanceof Error?e.message:'无法核对保存名称。')}
    finally{lock.current=false;if(alive.current)setBusy(false)}
    if(!ready||!alive.current)return;
    if(!match){await commit(null);return}
    const target=match,id='motion-save-confirm-'+crypto.randomUUID();setConfirmation(id);
    notices.notify({projectId:pid,key:noticeKey.current,level:'warning',message:`已存在「${match.name}」，是否更新该用户动效？已有工程节点保持原内容。`,confirmation:{id,title:'更新同名动效',onCancel:cancel},actions:[{label:'确认更新',run:()=>commit(target)},{label:'取消',run:cancel}]});
  }
  return <Dialog id="motion-library-save" title="保存到动效库" className="motion-library-save" onClose={onClose} busy={busy} ownedRegionId={confirmation} onEscape={confirmation?cancel:onClose}>
    <form onSubmit={e=>{e.preventDefault();void inspect()}}>
      <label>名称<input value={name} maxLength={120} required disabled={busy||!!pending||!!confirmation} onChange={e=>setName(e.target.value)}/></label>
      <label>说明（可选）<textarea value={description} maxLength={1024} disabled={busy||!!pending||!!confirmation} onChange={e=>setDescription(e.target.value)}/></label>
      {pending&&<p role="status">保存结果需核对，将使用原请求继续处理。</p>}{error&&<p className="library-error" role="alert">{error}</p>}
      <footer><button type="button" className="secondary-button" disabled={busy} onClick={onClose}>取消</button><button type="submit" className="primary-button" disabled={busy||!!confirmation||!name.trim()}>{busy?'正在保存…':pending?'核对原操作':'保存'}</button></footer>
    </form>
  </Dialog>;
}
