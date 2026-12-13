import {useEffect,useRef,useState} from 'react';
import type {CoreNode,ProjectGroup} from '@opendirector/contracts';
import type {WorkspaceController,WorkspaceView} from '../client/workspace';
import {useNotifications} from '../notifications/Notifications';
import {Icon} from '../ui/Icon';
import {version} from './nodeGeometry';

/** The draft keeps its original revision until the user explicitly accepts a newer baseline. */
export function InlineTitleEditor({record,view,controller,onClose}:{record:CoreNode|ProjectGroup;view:WorkspaceView;
  controller:WorkspaceController;onClose:(focusCanvas?:boolean)=>void}){
  const group=!('kind' in record),center=useNotifications();
  const [title,setTitle]=useState(record.title),[baseline,setBaseline]=useState(record);
  const input=useRef<HTMLInputElement>(null),mounted=useRef(false),finished=useRef(false),committing=useRef(false);
  const operation=useRef<string|null>(null);
  const focusAfterSave=useRef(false);
  const latest=group?view.snapshot?.groups.find(g=>g.id===record.id):view.snapshot?.nodes.find(n=>n.id===record.id);
  const changed=!!latest&&latest.revision!==baseline.revision,busy=view.saving||!!view.pending;
  const noticeKey=`rename:${record.id}`;
  useEffect(()=>{
    if(!group)controller.updateEditorAction('node.rename',title!==baseline.title?'重命名节点 · '+baseline.title:null,record.projectId);
  },[title,baseline.title,group,controller,record.projectId]);
  useEffect(()=>()=>controller.updateEditorAction('node.rename',null,record.projectId),[controller,record.projectId]);
  function close(focus=false){if(mounted.current&&!finished.current){finished.current=true;onClose(focus)}}
  function focus(){requestAnimationFrame(()=>{if(mounted.current)input.current?.focus({preventScroll:true})})}
  useEffect(()=>{
    mounted.current=true;input.current?.focus({preventScroll:true});input.current?.select();
    return ()=>{mounted.current=false;center.dismissKey(noticeKey)};
  },[]);
  useEffect(()=>{
    if(!latest){close();return}
    if(operation.current&&!busy&&latest.title===title){close(focusAfterSave.current);return}
    if(changed&&!busy&&!committing.current)center.notify({key:noticeKey,projectId:record.projectId,level:'warning',
      message:'名称已被其他入口修改，输入已保留。请更新编辑基线后保存。'});
  },[latest?.revision,latest?.title,busy]);
  async function save(focusAfter=false){
    if(finished.current||committing.current||busy||!latest)return;
    if(changed){focus();return}
    if(!title.trim()){
      center.notify({key:noticeKey,projectId:record.projectId,level:'warning',message:'名称不能为空。'});focus();return;
    }
    if(title===baseline.title){close(focusAfter);return}
    committing.current=true;focusAfterSave.current=focusAfter;operation.current=crypto.randomUUID();
    const common={contractVersion:1 as const,projectId:record.projectId,operationId:operation.current,
      expectedVersions:[version(baseline,group?'group':'node')]};
    try{
      const receipt=await controller.mutateCanvas(group?{...common,command:'group.rename',payload:{groupId:record.id,title}}:
        {...common,command:'node.rename',payload:{nodeId:record.id,title}});
      if(receipt)close(focusAfter);else if(!controller.getState().pending)focus();
    }finally{committing.current=false}
  }
  return <div className="inline-title-editor nodrag nopan nowheel" onPointerDown={event=>event.stopPropagation()}
    onDoubleClick={event=>event.stopPropagation()} onContextMenu={event=>event.stopPropagation()}
    onBlur={event=>{if(!event.currentTarget.contains(event.relatedTarget))void save()}}
    onKeyDown={event=>{
      event.stopPropagation();
      if(event.nativeEvent.isComposing||event.keyCode===229)return;
      if(event.key==='Enter'&&event.target===input.current){event.preventDefault();void save(true)}
      if(event.key==='Escape'){event.preventDefault();void save(true)}
    }}>
    <input ref={input} className="inline-title-input" aria-label={group?'分组名称':'节点名称'} value={title} maxLength={500}
      readOnly={busy} aria-busy={busy} aria-invalid={changed||!title.trim()}
      style={{width:`${Math.max(2,Array.from(title).reduce((n,c)=>n+(/[^\x00-\xff]/.test(c)?2:1),0)+1)}ch`}}
      onChange={event=>setTitle(event.target.value)}/>
    {changed&&<button type="button" className="inline-title-rebase" aria-label="以最新状态继续编辑" title="以最新状态继续编辑"
      disabled={busy} onMouseDown={event=>event.preventDefault()} onClick={()=>{
        if(latest){setBaseline(latest);controller.clearError();center.dismissKey(noticeKey);focus()}
      }}><Icon name="refresh"/></button>}
  </div>;
}
