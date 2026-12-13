import {createContext,useContext,useEffect,useRef,useState,type ReactNode,type RefObject} from 'react';
import type {CoreNode,SyncTextDraftV2,CanvasTextImportPreviewResponse,CanvasImportFilePreviewResponse} from '@opendirector/contracts';
import type {WorkspaceView,WorkspaceController} from '../client/workspace';
import {TextDraftStore} from '../client/drafts';
import {assetContentUrl,sessionFetch,uploadFile} from '../client/local';
import {canvasQuery} from '../client/canvas';
import {checked} from '../client/contracts';
import {useNotifications} from '../notifications/Notifications';
import {NodeHistory,type HistoryPosition} from './NodeHistory';
import {PlaybackContext} from './PreviewMedia';
import {canvasPoint,type Viewport} from './viewport';

export interface ContentCanvasView {viewport:Viewport;element:RefObject<HTMLElement|null>}

interface Editor extends SyncTextDraftV2 {revision:number;legacy:boolean;pendingImportToken?:string;allowDeletedBase?:boolean}
export interface ContentActions {
  enabled:boolean;editor:{id:string;content:ReactNode}|null;historyId:string|null;workingId:string|null;
  motion?:(id:string)=>void;edit:(id:string)=>void;upload:(id:string)=>void;history:(id:string)=>void;details:(id:string)=>void;
}
export const ContentContext=createContext<ContentActions>({enabled:false,editor:null,historyId:null,workingId:null,edit:()=>{},upload:()=>{},history:()=>{},details:()=>{}});

export function useNodeContent(view:WorkspaceView,controller:WorkspaceController,enabled:boolean,canvas:ContentCanvasView,beforeEdit?:()=>Promise<void>,overlaysVisible=true){
  const center=useNotifications(),projectId=view.snapshot?.project.id??'';
  const sharedPlayback=useContext(PlaybackContext);if(!sharedPlayback)throw new Error('缺少播放协调组件');
  const playback=sharedPlayback;
  const live=useRef(view);live.current=view;
  const canvasRef=useRef(canvas);canvasRef.current=canvas;
  const beforeEditRef=useRef(beforeEdit);beforeEditRef.current=beforeEdit;
  const alive=useRef(true),editorRef=useRef<Editor|null>(null),input=useRef<HTMLTextAreaElement>(null),file=useRef<HTMLInputElement>(null);
  const abort=useRef(new AbortController()),uploadTarget=useRef<CoreNode|null>(null);
  const editBaseline=useRef<{nodeId:string;text:string;format:string}|null>(null);
  const [editor,setEditorState]=useState<Editor|null>(null),[loading,setLoading]=useState(false),[working,setWorking]=useState<string|null>(null);
  const [history,setHistory]=useState<HistoryPosition|null>(null),[savingText,setSavingText]=useState(false);
  const historyRequest=useRef(0),overlaysVisibleRef=useRef(overlaysVisible);overlaysVisibleRef.current=overlaysVisible;
  useEffect(()=>{if(!overlaysVisible){historyRequest.current++;setHistory(null)}},[overlaysVisible]);
  const saving=useRef<Promise<boolean>|null>(null),lastReceipt=useRef<string|null>(null),restoreOperation=useRef<string|null>(null);
  const store=useRef<TextDraftStore|null>(null);
  if(!store.current&&projectId){
    let clientId:string;
    try{clientId=localStorage.getItem('opendirector:content-client')??crypto.randomUUID();checked('CoreId',clientId);localStorage.setItem('opendirector:content-client',clientId)}
    catch{clientId=crypto.randomUUID()}
    store.current=new TextDraftStore(projectId,clientId);
  }
  function notice(message:string,level:'error'|'warning'|'success'='error',key='node-content'){center.notify({key,projectId,message,level})}
  function setEditor(value:Editor|null){editorRef.current=value;setEditorState(value);
    const baseline=editBaseline.current,dirty=value&&(!baseline||baseline.nodeId!==value.nodeId||baseline.text!==value.text||baseline.format!==value.format||value.importSource||value.pendingImportToken);
    controller.updateEditorAction('node.save_text',dirty?'修改正文 · '+(currentNode(value!.nodeId)?.title??'文本节点'):null,projectId);
  }
  function persist(value:Editor){
    const {revision:_revision,legacy:_legacy,pendingImportToken:_pending,allowDeletedBase:_deleted,...draft}=value;
    try{store.current?.saveContent(draft)}catch{notice('草稿未能保存到本机，请复制正文或正式保存。')}
  }
  function clearEditor(){
    const current=editorRef.current;if(current)try{store.current?.remove(current.nodeId)}catch{notice('正文已保存，本机草稿尚未清理。','warning')}
    center.dismissKey('text-import-recovery');setEditor(null);
  }
  function deletedResult(id:string|null){
    const aid=live.current.snapshot?.resultVersions.find(r=>r.id===id)?.asset.assetId;
    return !!aid&&!!live.current.snapshot?.assetDeletions.some(record=>record.assetId===aid);
  }
  function currentNode(id:string){return controller.getState().snapshot?.nodes.find(n=>n.id===id)}
  function changed(value:Editor){const node=currentNode(value.nodeId);return !node||value.legacy||node.revision!==value.revision||
    node.currentResultVersionId!==value.baseResultVersionId||node.selectionRevision!==value.baseSelectionRevision}
  async function save():Promise<boolean>{
    if(saving.current)return saving.current;
    const value=editorRef.current;if(!value)return !loading;
    if(loading||live.current.pending||live.current.saving||!enabled)return false;
    if(changed(value)){notice('正文或节点已变化，草稿已保留，请明确更新编辑基线。','warning');return false}
    const node=currentNode(value.nodeId)!;
    if(node.locked){notice('节点内容已锁定，草稿已保留。');return false}
    if(deletedResult(value.baseResultVersionId)&&!value.allowDeletedBase){notice('原素材已删除，草稿已保留。请明确保存为新版本。','warning');return false}
    setSavingText(true);
    saving.current=(async()=>{
      const receipt=await controller.mutateCanvas({contractVersion:1,projectId,operationId:crypto.randomUUID(),command:'node.save_text',
        expectedVersions:[{objectType:'node',id:value.nodeId,revision:value.revision}],payload:{nodeId:value.nodeId,text:value.text,
          format:value.format,baseResultVersionId:value.baseResultVersionId,baseSelectionRevision:value.baseSelectionRevision,
          importToken:value.importSource?.importToken??value.pendingImportToken??null}});
      if(!alive.current)return false;
      if(receipt){clearEditor();notice(receipt.changes.length?'正文已保存。':'正文没有变化。','success',`operation:${receipt.operationId}`);return true}
      if(controller.getState().errorCode==='IMPORT_SOURCE_UNAVAILABLE'&&!controller.getState().pending&&
        (value.importSource||value.pendingImportToken))offerImportRecovery(value);
      return false;
    })().finally(()=>{saving.current=null;if(alive.current)setSavingText(false)});
    return saving.current;
  }
  function offerImportRecovery(value:Editor){
    const token=value.importSource?.importToken??value.pendingImportToken;
    const current=()=>{
      const editor=editorRef.current,state=controller.getState();
      return alive.current&&editor?.nodeId===value.nodeId&&(editor.importSource?.importToken??editor.pendingImportToken)===token&&
        !state.saving&&!state.pending?editor:null;
    };
    center.notify({key:'text-import-recovery',projectId,level:'warning',persistent:true,
      message:'原导入暂存文件已不可用，正文已保留。可重新导入，或将当前正文另存为手动编辑。',
      actions:[{label:'重新导入',run:()=>{
        const editor=current(),node=editor&&currentNode(editor.nodeId);if(node&&!node.locked&&enabled)chooseUpload(node);
      }},{label:'按当前正文另存',run:()=>{
        const editor=current();if(!editor)return;
        const next={...editor,importSource:null,pendingImportToken:undefined};setEditor(next);persist(next);
        center.dismissKey('text-import-recovery');controller.clearError();void saveRef.current();
      }}]});
  }
  const saveRef=useRef(save);saveRef.current=save;
  useEffect(()=>controller.setContentGuard(()=>saveRef.current()),[controller]);
  useEffect(()=>{
    alive.current=true;
    abort.current=new AbortController();
    const outside=(event:MouseEvent)=>{
      if(!editorRef.current||event.button!==0)return;
      // Attachment links are activated by the download client, not an intent to leave editing.
      if((event.target as Element)?.closest?.('.node-text-editor,.node-toolbar,a[download],.node-history-trigger,.notification-actions,.assistant-resize-handle'))return;
      const value=editorRef.current;
      // Let the original click open its menu or operate its player. Mutating actions await the same guard.
      setTimeout(()=>{if(alive.current&&editorRef.current===value)void saveRef.current()},0);
    };
    const move=(event:PointerEvent)=>playback.moved(event.clientX,event.clientY);
    const hidden=()=>{if(document.hidden)playback.pauseAll()};
    document.addEventListener('click',outside,true);window.addEventListener('pointermove',move,true);document.addEventListener('visibilitychange',hidden);
    return ()=>{alive.current=false;controller.updateEditorAction('node.save_text',null,projectId);abort.current.abort();playback.pauseAll();document.removeEventListener('click',outside,true);
      window.removeEventListener('pointermove',move,true);document.removeEventListener('visibilitychange',hidden)};
  },[]);
  async function beginEdit(id:string){
    if(!enabled||loading||live.current.saving||live.current.pending||!await save())return;
    await beforeEditRef.current?.();
    const node=currentNode(id);if(!node||node.kind!=='text'||node.locked)return;
    setHistory(null);playback.pauseAll();setLoading(true);
    try{
      const draft=store.current?.read(id);
      let text='',format:'plain'|'markdown'='plain';
      if(!draft&&node.currentResultVersionId){
        const result=live.current.snapshot!.resultVersions.find(r=>r.id===node.currentResultVersionId)!;
        const asset=live.current.snapshot!.assets.find(a=>a.id===result.asset.assetId)!;
        if(asset.kind!=='text')throw new Error('正式正文类型不匹配');
        format=asset.metadata.format;
        if(!deletedResult(node.currentResultVersionId)){
          if(asset.metadata.sizeBytes>1024*1024)throw new Error('当前正文编辑上限为 1 MiB，正式内容保持不变。');
          const response=await sessionFetch(assetContentUrl(projectId,asset.id),{signal:abort.current.signal});
          if(!response.ok)throw new Error('正式正文无法读取，未使用截断预览代替正文。');
          text=await response.text();
        }
      }
      if(!alive.current)return;
      const detailed=draft&&'baseSelectionRevision' in draft?draft:null;
      const value:Editor={projectId,clientId:store.current!.clientId,nodeId:id,text:draft?.text??text,format:detailed?.format??format,
        baseResultVersionId:draft?draft.baseResultVersionId:node.currentResultVersionId,
        baseSelectionRevision:detailed?.baseSelectionRevision??node.selectionRevision,importSource:detailed?.importSource??null,
        revision:node.revision,legacy:!!draft&&!detailed,updatedAt:new Date().toISOString()};
      editBaseline.current=draft?null:{nodeId:id,text,format};setEditor(value);if(!value.legacy)persist(value);
    }catch(error){if(alive.current)notice(error instanceof Error?error.message:'正文读取失败。')}
    finally{if(alive.current)setLoading(false)}
  }
  useEffect(()=>{if(editor)input.current?.focus({preventScroll:true})},[editor?.nodeId]);
  useEffect(()=>controller.subscribeReceipts((receipt,command)=>{
    if(command.command==='node.save_text'&&editorRef.current?.nodeId===command.payload.nodeId&&editorRef.current.text===command.payload.text)
      lastReceipt.current=receipt.operationId;
  }),[controller]);
  useEffect(()=>{
    const pending=view.pending;
    if(pending?.command==='node.save_text'){
      restoreOperation.current=pending.operationId;
      if(!editorRef.current){const p=pending.payload,node=currentNode(p.nodeId);let source:SyncTextDraftV2['importSource']=null;
        try{const stored=store.current?.read(p.nodeId);if(stored&&'importSource' in stored&&stored.importSource?.importToken===p.importToken)source=stored.importSource}catch{/* The original request still contains the complete submitted text. */}
        if(node)setEditor({projectId,clientId:store.current!.clientId,
        nodeId:node.id,text:p.text,format:p.format,baseResultVersionId:p.baseResultVersionId,baseSelectionRevision:p.baseSelectionRevision,
        importSource:source,...(p.importToken?{pendingImportToken:p.importToken}:{}),
        revision:pending.expectedVersions.find(v=>v.objectType==='node'&&v.id===node.id)!.revision,legacy:false,updatedAt:new Date().toISOString()})}
    }
    if(!pending&&!view.saving&&restoreOperation.current&&lastReceipt.current===restoreOperation.current){restoreOperation.current=null;clearEditor()}
  },[view.pending?.operationId,view.saving]);
  useEffect(()=>{
    const value=editorRef.current;if(value&&view.snapshot&&!currentNode(value.nodeId)){
      setEditor(null);center.notify({key:'missing-text-draft',projectId,level:'warning',persistent:true,message:'节点已删除，正文草稿已保留。',
        actions:[{label:'复制草稿',run:async()=>{try{await navigator.clipboard.writeText(value.text)}catch{notice('复制失败，草稿仍保留在本机。')}}}]});
    }
  },[view.snapshot]);
  async function openHistory(id:string,details=false){
    const request=++historyRequest.current;
    if(!overlaysVisibleRef.current||!await save())return;
    await beforeEditRef.current?.();
    if(!alive.current||!overlaysVisibleRef.current||request!==historyRequest.current)return;
    const current=canvasRef.current,box=current.element.current?.getBoundingClientRect();if(!box)return;
    const body=document.querySelector(`[data-node-id="${id}"] .node-card-body`)?.getBoundingClientRect();if(!body)return;
    const point=canvasPoint({x:body.left-box.left,y:body.top-box.top},current.viewport);
    const resultVersionId=details?currentNode(id)?.currentResultVersionId??undefined:undefined;
    if(details&&!resultVersionId)return;
    playback.pauseAll();setHistory(old=>!details&&old?.nodeId===id?null:{nodeId:id,...point,
      width:body.width/current.viewport.zoom,height:body.height/current.viewport.zoom,resultVersionId});
  }
  async function requestUpload(id:string){
    if(working||!enabled||!await save())return;
    await beforeEditRef.current?.();
    const node=currentNode(id);if(!node||node.locked)return;
    chooseUpload(node);
  }
  function chooseUpload(node:CoreNode){
    uploadTarget.current=node;
    if(file.current){file.current.accept={text:'.txt,.md',image:'image/png,image/jpeg,image/webp',video:'video/mp4,video/webm',audio:'audio/wav,audio/mpeg,audio/ogg,audio/flac'}[node.kind as 'text'];file.current.value='';file.current.click()}
  }
  async function importFile(selected:File){
    const node=uploadTarget.current;if(!node||!alive.current)return;
    setWorking(node.id);
    try{
      const upload=await uploadFile(projectId,node.kind as 'text'|'image'|'video'|'audio',selected,abort.current.signal);
      if(!alive.current)return;
      if(currentNode(node.id)?.revision!==node.revision)throw new Error('节点已变化，文件已暂存，请重新检查后上传。');
      if(node.kind==='text'){
        const preview=await canvasQuery<CanvasTextImportPreviewResponse>(projectId,'text.import_preview',
          {nodeId:node.id,importToken:upload.importToken,fileName:selected.name},'CanvasTextImportPreviewResponse',abort.current.signal);
        if(preview.fileFingerprint!==upload.fingerprint)throw new Error('正文导入预览与上传文件不匹配。');
        const value:Editor={projectId,clientId:store.current!.clientId,nodeId:node.id,text:preview.text,format:preview.format,
          baseResultVersionId:node.currentResultVersionId,baseSelectionRevision:node.selectionRevision,revision:node.revision,legacy:false,
          importSource:{importToken:upload.importToken,fileName:preview.fileName,fileFingerprint:preview.fileFingerprint,decodedTextFingerprint:preview.decodedTextFingerprint},updatedAt:new Date().toISOString()};
        const apply=()=>{if(alive.current){setEditor(value);persist(value);setHistory(null);center.dismissKey('replace-text-draft');center.dismissKey('text-import-recovery')}};
        const draft=store.current?.read(node.id);
        if(draft&&(draft.text!==value.text||('format' in draft?draft.format:'plain')!==value.format))center.notify({key:'replace-text-draft',projectId,level:'warning',persistent:true,message:'已有正文草稿，是否替换为导入内容？',
          actions:[{label:'取消',run:()=>center.dismissKey('replace-text-draft')},{label:'确认',run:apply}]});else apply();
      }else{
        const preview=await canvasQuery<CanvasImportFilePreviewResponse>(projectId,'node.import_file_preview',
          {nodeId:node.id,importToken:upload.importToken,name:selected.name},'CanvasImportFilePreviewResponse',abort.current.signal);
        let submitted=false;
        const submit=async()=>{
          if(!alive.current||submitted)return;submitted=true;center.dismissKey('confirm-node-upload');
          const receipt=await controller.mutateCanvas({contractVersion:1,projectId,operationId:crypto.randomUUID(),command:'node.import_file',
            expectedVersions:preview.expectedVersions,payload:{nodeId:node.id,importToken:upload.importToken,name:selected.name,
              incomingPolicy:preview.incomingReferenceIds.length?'remove_confirmed':'reject',impactFingerprint:preview.impactFingerprint}});
          if(receipt&&alive.current)notice('素材已保存。','success',`operation:${receipt.operationId}`);
        };
        if(preview.incomingReferenceIds.length)center.notify({key:'confirm-node-upload',projectId,level:'warning',persistent:true,
          message:`上传将移除 ${preview.incomingReferenceIds.length} 条入边，保留出边和提示词。`,actions:[{label:'取消',run:()=>center.dismissKey('confirm-node-upload')},
            {label:'确认',run:submit}]});else await submit();
      }
    }catch(error){if(alive.current)notice(error instanceof Error?error.message:'文件导入失败，原内容已保留。')}
    finally{if(alive.current)setWorking(null)}
  }
  // Our successful write can update the snapshot before save() resumes and closes the editor.
  // Reconciled requests also stay in this phase until the recovery effect clears their editor.
  const settling=savingText||!!(restoreOperation.current&&lastReceipt.current===restoreOperation.current);
  const saveBusy=settling||view.saving||!!view.pending;
  const node=editor?currentNode(editor.nodeId):null,conflict=!!editor&&!saveBusy&&changed(editor),deletedBase=editor?deletedResult(editor.baseResultVersionId):false;
  const editorContent=editor?<div className="node-text-editor nodrag nopan nowheel" onPointerDown={event=>event.stopPropagation()}
    onDoubleClick={event=>event.stopPropagation()} onKeyDown={event=>{
      event.stopPropagation();if(event.nativeEvent.isComposing||event.keyCode===229)return;
      if(event.key==='Escape'){event.preventDefault();void save().then(saved=>{
        if(saved&&alive.current&&!editorRef.current&&document.activeElement===document.body)canvasRef.current.element.current?.focus({preventScroll:true});
      })}
      if(event.key==='Enter'&&(event.ctrlKey||event.metaKey)){event.preventDefault();void save()}
    }}>
    <textarea ref={input} aria-label="正文编辑" value={editor.text} readOnly={saveBusy||!!node?.locked}
      onChange={event=>{const value={...editor,text:event.target.value,updatedAt:new Date().toISOString()};setEditor(value);persist(value)}}/>
    <div className="text-editor-status">{settling||view.saving?'正在保存':view.pending?'结果待核对':node?.locked?'内容已锁定':deletedBase?'原素材已删除，草稿已保留':conflict?'内容已变化，草稿已保留':'草稿 · 点击外部或按 Esc 保存'}
      {deletedBase&&!editor.allowDeletedBase&&<button type="button" disabled={saveBusy||!!node?.locked} onClick={()=>{
        setEditor({...editor,allowDeletedBase:true});void saveRef.current();
      }}>保存为新版本</button>}
      {conflict&&<button type="button" disabled={saveBusy||!node} onClick={()=>{
        if(node){const value={...editor,revision:node.revision,baseResultVersionId:node.currentResultVersionId,baseSelectionRevision:node.selectionRevision,legacy:false};setEditor(value);persist(value);controller.clearError();input.current?.focus()}
      }}>以当前版本继续编辑</button>}
    </div>
  </div>:null;
  return {editing:!!editor||loading,working:!!working,playback,
    actions:{enabled:enabled&&!view.saving&&!view.pending&&!working,editor:editor?{id:editor.nodeId,content:editorContent}:null,
      historyId:history?.nodeId??null,workingId:working,edit:(id:string)=>{void beginEdit(id)},upload:(id:string)=>{void requestUpload(id)},
      history:(id:string)=>{void openHistory(id)},details:(id:string)=>{void openHistory(id,true)}} satisfies ContentActions,
    overlays:<><input ref={file} type="file" hidden data-testid="node-file-input" onChange={event=>{const selected=event.target.files?.[0];if(selected)void importFile(selected)}}/>
      {history&&<NodeHistory key={history.nodeId+':'+(history.resultVersionId??'list')} position={history} canvas={canvas} view={view} controller={controller} onClose={focus=>{
        const id=history.nodeId;setHistory(null);playback.pauseAll();if(focus)requestAnimationFrame(()=>{
          if(!overlaysVisibleRef.current)return;
          const target=document.querySelector<HTMLButtonElement>(`[data-node-id="${id}"] .node-history-trigger`);
          (target??canvasRef.current.element.current)?.focus({preventScroll:true});
        });
      }}/>}</>};
}
