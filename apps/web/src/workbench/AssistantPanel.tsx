import {useEffect,useLayoutEffect,useMemo,useRef,useState,type ReactNode} from 'react';
import type {AssistantComposerPart,AssistantComposerDraft,SkillsGetResponse,SkillsMetadata} from '@opendirector/contracts';
import type {WorkspaceView} from '../client/workspace';
import type {CorePromptPart} from '@opendirector/contracts';
import logo from '../assets/brand/opendirector-logo.png';
import {Icon} from '../ui/Icon';
import {assetThumbnailUrl,sessionFetch} from '../client/local';
import {checked} from '../client/contracts';
import {useModels} from './useModels';
import {AssistantModelMenu} from './AssistantModelMenu';
import {useAgentThread} from './useAgentThread';
import {PromptEditor,type PromptEditorHandle,type PromptReferenceDisplay} from './PromptEditor';
import {promptInsertion,promptLength,type PromptReferenceInsertion} from './generationModel';
import {assistantMention,displayParts,fromDisplay,partKey,insertAssistantToken,mentionQuery,composerLength} from './assistantComposer';
import {AssistantPicker,type AssistantPickerHandle} from './AssistantPicker';
import {AgentRunView} from './AgentRunView';
import {useNotifications} from '../notifications/Notifications';
import './assistant.css';
import {referenceInputScope} from './assistantMedia';
import {useChatScroll} from './useChatScroll';
import {useAssistantSelection} from './useAssistantSelection';
import {emptyCanvasSelection,type CanvasSelection} from './assistantSelection';
import {MotionLibraryPicker} from './MotionLibraryPicker';
import {useMotionLibrary} from './MotionLibraryContext';
import {ArchivedConversations} from './ArchivedConversations';
import {getMotionLibrary} from '../client/motionLibrary';

type Token=Exclude<AssistantComposerPart,{type:'text'}>;
export interface SkillUseRequest {sequence:number;skill:SkillsMetadata}
export function AssistantPanel({open,onClose,projectId,scope,enabled,onSettings,resizeHandle,fullscreen,expanding,onExpand,view,onLocate,skillUse,onSkills,onTasks,onBeforeSubmit,canvasSelection=emptyCanvasSelection}:{open:boolean;onClose:()=>void;projectId:string;scope:string;enabled:boolean;onSettings:()=>void;resizeHandle:ReactNode;fullscreen:boolean;expanding:boolean;onExpand:()=>void;view:WorkspaceView;onLocate:(id:string)=>Promise<boolean>;skillUse?:SkillUseRequest|null;onSkills:()=>void;onTasks?:()=>void;onBeforeSubmit?:()=>Promise<boolean>;canvasSelection?:CanvasSelection}){
  const {catalog,error:catalogError}=useModels(enabled&&open),thread=useAgentThread(projectId,scope,open,enabled),notices=useNotifications();
  const [history,setHistory]=useState(false),[caret,setCaret]=useState({start:0,end:0}),[trigger,setTrigger]=useState<PromptReferenceInsertion|null>(null),[versionChoice,setVersionChoice]=useState<{old:Token;latest:SkillsGetResponse}|null>(null);
  const body=useRef<HTMLDivElement>(null),editor=useRef<HTMLDivElement>(null),editorHandle=useRef<PromptEditorHandle|null>(null),picker=useRef<AssistantPickerHandle|null>(null),composer=useRef<HTMLDivElement>(null),closeButton=useRef<HTMLButtonElement>(null),dismissed=useRef<string|null>(null),registry=useRef(new Map<string,Token>()),usedSelection=useRef<number|null>(null),sending=useRef(false);
  const conversation=useRef<HTMLDivElement>(null);
  const library=useMotionLibrary();
  const scroll=useChatScroll(body,conversation,thread.session?.sessionId,thread.runs[0]?.runId,open,!thread.loading);
  const latestDraft=useRef(thread.draft);latestDraft.current=thread.draft;
  const reportedError=useRef('');
  useEffect(()=>{if(open&&thread.error&&reportedError.current!==thread.error){reportedError.current=thread.error;notices.notify({projectId,key:'agent-input-error',level:'error',message:thread.error})}if(!thread.error)reportedError.current=''},[open,thread.error,projectId,notices]);
  const parts=useMemo(()=>displayParts(thread.draft.parts),[thread.draft.parts]);
  const nodeIndex=useMemo(()=>new Map(view.snapshot?.nodes.map(n=>[n.id,n])),[view.snapshot?.nodes]);
  const resultIndex=useMemo(()=>new Map(view.snapshot?.resultVersions.map(r=>[r.id,r])),[view.snapshot?.resultVersions]);
  const assetIndex=useMemo(()=>new Map(view.snapshot?.assets.map(a=>[a.id,a])),[view.snapshot?.assets]);
  const selection=useAssistantSelection(canvasSelection,`${scope}:${projectId}`,thread.session?.sessionId??null,thread.loading,thread.draft.parts,caret,nodeIndex);
  for(const p of thread.draft.parts)if(p.type!=='text')registry.current.set(partKey(p),p);
  const models=catalog?.models.filter(m=>m.kind==='text')??[],selected=thread.draft.modelId??catalog?.defaultModelIds.text??null,model=models.find(m=>m.id===selected);
  const availability=selected&&catalog&&!model?'模型配置已失效，请重新选择':model&&!model.hasKey?'该模型尚未配置密钥，请在模型设置中补充':catalog&&!models.length?'请先配置对话模型':'';
  const active=thread.runs.find(r=>['queued','running','waiting_jobs','reconciling','stopping'].includes(r.status)),unsettled=thread.runs.find(r=>r.status==='interrupted');
  const stopPending=!!active&&(active.stopRequested||thread.stoppingRunIds.has(active.runId));
  const sendingHere=thread.submitting&&thread.submittingSessionId===thread.session?.sessionId;
  const pendingHere=!!thread.pending&&thread.pending.input.sessionId===thread.session?.sessionId;
  const submissionMessage=!thread.loading&&(sendingHere||pendingHere)&&!thread.runs.some(r=>r.requestId===thread.pending?.input.requestId);
  function referenceDisplay(p:Token):PromptReferenceDisplay{
    const node=p.type==='reference'?nodeIndex.get(p.nodeId):null,result=node?.currentResultVersionId?resultIndex.get(node.currentResultVersionId):null,asset=result&&assetIndex.get(result.asset.assetId);
    return {name:p.type==='reference'?node?.title??p.label:p.label,kind:p.type==='skill'?'sparkles':p.type==='motion_library'?'motionLibrary':p.kind,deleted:p.type==='reference'&&!node,imageUrl:asset?.kind==='image'?assetThumbnailUrl(asset.projectId,asset.id):undefined};
  }
  const displays=useMemo(()=>new Map([...registry.current].map(([key,p])=>[key,referenceDisplay(p)])),[thread.draft.parts,nodeIndex,resultIndex,assetIndex]);
  const previewItems=useMemo(()=>selection.tokens.map(p=>({...referenceDisplay(p),referenceId:partKey(p)})),[selection.tokens,nodeIndex,resultIndex,assetIndex]);
  useEffect(()=>{if(open)closeButton.current?.focus({preventScroll:true})},[open]);
  useEffect(()=>{setCaret({start:composerLength(thread.draft.parts),end:composerLength(thread.draft.parts)});setTrigger(null);dismissed.current=null;setVersionChoice(null)},[thread.session?.sessionId]);
  useEffect(()=>{if(!open)setTrigger(null)},[open]);
  function closePicker(){dismissed.current=trigger?JSON.stringify(trigger):null;setTrigger(null);requestAnimationFrame(()=>editor.current?.focus({preventScroll:true}))}
  function mention(value:PromptReferenceInsertion|null,fromInput:boolean){if(!value){dismissed.current=null;setTrigger(null);return}if(fromInput)dismissed.current=null;if(JSON.stringify(value)!==dismissed.current)setTrigger(value)}
  function change(next:CorePromptPart[],at:{start:number;end:number}){setCaret(at);setVersionChoice(null);thread.edit({...thread.draft,parts:fromDisplay(next,registry.current)})}
  function confirmSelection(){
    if(!open||!enabled||thread.loading||!thread.session)return false;
    const next=selection.take();if(!next)return false;
    for(const token of next.tokens)registry.current.set(partKey(token),token);
    dismissed.current=null;setTrigger(null);setVersionChoice(null);
    editorHandle.current?.apply(displayParts(next.parts),next.caret);return true;
  }
  function choose(token:Token,intent=trigger){
    if(!intent)return;
    const out=insertAssistantToken(latestDraft.current.parts,token,intent);if(!out){closePicker();return}
    registry.current.set(partKey(token),token);dismissed.current=null;setTrigger(null);setVersionChoice(null);
    editorHandle.current?.apply(displayParts(out.parts),out.caret);requestAnimationFrame(()=>editor.current?.focus({preventScroll:true}));
  }
  useEffect(()=>{
    if(!skillUse||!thread.session||thread.loading||usedSelection.current===skillUse.sequence)return;
    usedSelection.current=skillUse.sequence;const token:Token={type:'skill',skillId:skillUse.skill.skillId,version:skillUse.skill.version,label:skillUse.skill.name};
    choose(token,promptInsertion(displayParts(thread.draft.parts),caret));
  },[skillUse?.sequence,thread.session?.sessionId,thread.loading]);
  function fail(message:string){thread.setError(message);notices.notify({projectId,key:'agent-input-error',level:'error',message})}
  async function send(keepVersion=false){
    if(selection.tokens.length){fail('请先点击输入框确认所选节点参考。');return}
    if(sending.current||thread.submitting||thread.loading||!enabled||!model?.hasKey||thread.pending||!thread.engineReady||thread.engineChecking)return;
    if(thread.projectActive){fail('当前工程已有运行，请先查看或停止原运行。');return}
    if(unsettled){fail('会话有中断运行，请先核对、恢复或停止。');return}
    const snapshot=JSON.stringify(thread.draft);sending.current=true;
    try{
      if(onBeforeSubmit&&!await onBeforeSubmit())throw Error('时间线仍有尚未结算的编辑，请先处理保存或核对提示；草稿已保留。');
      if(JSON.stringify(latestDraft.current)!==snapshot)return;
      for(const p of thread.draft.parts){if(p.type==='reference'){
        const node=view.snapshot?.nodes.find(n=>n.id===p.nodeId);if(!node)throw Error(`参考「${p.label}」已失效，请调整参考内容。`);
        const r=view.snapshot?.resultVersions.find(r=>r.id===node.currentResultVersionId);if(r&&view.snapshot?.assetDeletions.some(d=>d.assetId===r.asset.assetId))throw Error(`参考「${p.label}」的素材已删除，请调整参考内容。`);
      }else if(p.type==='motion_library'){
        await getMotionLibrary({contractVersion:1,libraryId:p.libraryId,version:p.version,projectId:library?.projectId});
      }else if(p.type==='skill'){
        const input={contractVersion:1,skillId:p.skillId,version:null},response=await sessionFetch('/api/v1/skills/get',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(input)});
        if(!response.ok){const e=await response.json();throw Error(e.message??'所选技能已失效，请重新选择。')}
        const value=checked<SkillsGetResponse>('SkillsGetResponse',await response.json());if(value.skill.skillId!==p.skillId)throw Error('技能身份不一致。');
        if(JSON.stringify(latestDraft.current)!==snapshot)return;
        if(value.skill.version!==p.version&&!keepVersion){setVersionChoice({old:p,latest:value});return}
      }}
      if(JSON.stringify(latestDraft.current)!==snapshot)return;setVersionChoice(null);await thread.submit(selected);
    }catch(e){fail(e instanceof Error?e.message:'输入检查失败，草稿保留。')}finally{sending.current=false}
  }
  const query=trigger?mentionQuery(parts,trigger):null;
  const media=thread.draft.parts.filter(p=>p.type==='reference'&&p.kind!=='text');
  const mediaInputs=model?.capabilities.mediaInputs;
  const mediaScope=[...new Set(media.map(p=>{if(p.type!=='reference')return '';const n=nodeIndex.get(p.nodeId),r=n?.currentResultVersionId?resultIndex.get(n.currentResultVersionId):null,asset=r&&assetIndex.get(r.asset.assetId);return referenceInputScope(p.kind,!!asset,mediaInputs)}))].join('');
  return <aside id="chat-panel" className={`assistant-panel${open?' is-open':''}`} data-display-mode={fullscreen?'fullscreen':open?'sidebar':'collapsed'} aria-label="AI 助手" aria-hidden={!open} inert={!open} onKeyDown={e=>{if(e.key==='Escape'&&history){e.preventDefault();e.stopPropagation();setHistory(false)}}}>
    {resizeHandle}
    <header className="assistant-header"><h2>{thread.runs.length?'对话':'新会话'}</h2><div className="assistant-header-actions">
      <button type="button" className="assistant-new" disabled={thread.loading||thread.submitting||!enabled} aria-label="新建会话" onClick={()=>{setHistory(false);void thread.fresh()}}><Icon name="plus"/><span>新建</span></button>
      <button type="button" className="tool-button" disabled={!enabled||thread.loading} aria-label="会话历史" aria-expanded={history} onClick={()=>{setHistory(v=>!v);void thread.listMore().catch(e=>thread.setError(e instanceof Error?e.message:'会话列表读取失败。'))}}><Icon name="history"/></button>
      {!fullscreen&&<button type="button" className="tool-button" aria-label="全屏展示 AI 助手" disabled={expanding||!enabled} onClick={onExpand}><Icon name="expand"/></button>}
      <button ref={closeButton} type="button" className="tool-button" aria-label={fullscreen?'恢复最小宽度':'关闭AI 助手'} onClick={onClose}><Icon name="collapse"/></button>
    </div>
    {history&&<div className="assistant-sessions" role="dialog" aria-label="会话历史"><button type="button" className="tool-button" aria-label="关闭会话历史" onClick={()=>setHistory(false)}><Icon name="close"/></button><ArchivedConversations projectId={projectId}/>{thread.sessions.map(s=><button type="button" key={s.sessionId} data-agent-session={s.sessionId} aria-current={s.sessionId===thread.session?.sessionId} onClick={()=>{setHistory(false);void thread.load(s.sessionId)}}><span>{s.title}</span><small>{new Date(s.updatedAt).toLocaleString()}</small></button>)}{thread.nextSessions!==null&&<button type="button" onClick={()=>void thread.listMore(thread.nextSessions!).catch(e=>thread.setError(e instanceof Error?e.message:'会话列表读取失败。'))}>加载更多会话</button>}</div>}
    </header>
    <div ref={body} className="assistant-body"><div ref={conversation} className="assistant-conversation">
      {thread.nextRuns!==null&&<button type="button" className="secondary-button" disabled={thread.loadingEarlier} onClick={()=>{scroll.beforePrepend();void thread.moreRuns()}}>加载较早对话</button>}
      {!thread.runs.length&&!thread.loading&&!submissionMessage&&<div className="assistant-welcome"><div className="assistant-avatar"><img src={logo} alt="" draggable={false}/></div><h3>从一个想法开始</h3><p>和 OpenDirector 一起构思你的下一部作品。<br/>输入 @ 添加画布参考，$ 使用技能，# 参考动效库。</p></div>}
      {thread.runs.map(run=><AgentRunView key={run.runId} run={run} presentation={thread.presentations[run.runId]} open={open} enabled={enabled} view={view} fullscreen={fullscreen} onUpdate={thread.updateRun} onControl={thread.control} onLocate={onLocate} onTasks={onTasks} onRestore={r=>{if(thread.draft.parts.length){fail('当前草稿已有内容，请先保存或清空后再恢复原输入。');return}thread.edit({...thread.draft,parts:r.input.parts??[{type:'text',text:r.input.text},...r.input.references.map(ref=>{const n=view.snapshot?.nodes.find(n=>n.id===ref.nodeId);return {type:'reference' as const,nodeId:ref.nodeId,label:n?.title??'已删除节点',kind:(n?.kind??'text') as 'text'}})]});requestAnimationFrame(()=>editor.current?.focus())}}/>)}
      {submissionMessage&&<article className="chat-message chat-message--user" data-agent-submission-state={sendingHere?'sending':'unknown'}><div className="chat-message-label">你</div><div className="chat-message-content" role="status" aria-live="polite">{sendingHere?'正在发送…':'发送结果待确认'}</div></article>}
      {thread.loading&&<p role="status">正在读取会话…</p>}
      {thread.projectActive&&thread.projectActive.sessionId!==thread.session?.sessionId&&<p className="agent-external-running">当前工程的另一会话正在执行。<button type="button" onClick={()=>void thread.load(thread.projectActive!.sessionId)}>查看运行</button></p>}
    </div></div>
    <div className="assistant-composer-area">
      {thread.engineError&&<div className="agent-controls" role="status"><span>{thread.engineError}</span><button type="button" disabled={!enabled||thread.engineChecking} onClick={()=>void thread.checkEngine()}>重新检查助手</button></div>}
      {(thread.error||thread.draftError||catalogError)&&<p className="chat-error" role="alert">{thread.error||thread.draftError||catalogError}</p>}
      {thread.conflict&&<div className="agent-controls"><button type="button" onClick={()=>thread.resolveConflict(false)}>保留本页草稿并更新基线</button><button type="button" onClick={()=>thread.resolveConflict(true)}>使用已保存草稿</button></div>}
      {thread.pending&&!thread.submitting&&<div className="agent-controls"><span>原提交结果需核对，草稿保留。</span><button type="button" onClick={()=>void thread.submit(thread.pending!.modelId,thread.pending!)}>核对原提交</button></div>}
      {versionChoice&&<div className="agent-controls"><span>技能已更新，当前选择 v{versionChoice.old.type==='skill'?versionChoice.old.version:''}。</span><button type="button" onClick={()=>void send(true)}>使用已选版本发送</button><button type="button" onClick={()=>{const s=versionChoice.latest.skill,p=thread.draft.parts.map(p=>p.type==='skill'?{...p,version:s.version,label:s.name}:p);thread.edit({...thread.draft,parts:p});setVersionChoice(null)}}>切换最新版本</button></div>}
      <div ref={composer} className="assistant-composer">
        <PromptEditor key={thread.session?.sessionId??'loading'} parts={parts} caret={caret} references={displays} readOnly={!enabled||thread.loading||!thread.session} label="创作想法" placeholder="输入想法，与 AI 讨论创作方向；@ 添加参考，$ 使用技能，# 参考动效库"
          preview={open&&previewItems.length?{at:selection.at,items:previewItems,onConfirm:confirmSelection}:undefined}
          editorRef={editor} editRef={editorHandle} preserveTokenHistory mentionResolver={assistantMention} onChange={change} onCaret={setCaret} onMention={mention}
          onConfirmPicker={()=>{if(!trigger)return false;picker.current?.confirm();return true}}
          onNavigatePicker={key=>trigger?(picker.current?.navigate(key)??false):false}
          onEditorKeyDown={e=>{if(trigger&&e.key==='Escape'){e.preventDefault();e.stopPropagation();closePicker();return true}if(e.key==='Enter'){e.preventDefault();e.stopPropagation();if(trigger){picker.current?.confirm();return true}if(!e.shiftKey){void send();return true}}return false}}/>
        {media.length>0&&<small className="agent-input-scope">{mediaScope}</small>}
        <div className="assistant-composer-toolbar">
          <button type="button" className="assistant-icon-button" aria-label="上传文件" disabled title="本地附件暂未开放"><Icon name="plus"/></button>
          <AssistantModelMenu catalog={catalog} selected={selected} loading={!catalog&&!catalogError} disabled={!enabled||thread.loading||thread.submitting} visible={open} onChange={id=>{thread.edit({...thread.draft,modelId:id});thread.setError('')}} onSettings={onSettings}/>
          {active?<button type="button" className="assistant-send" aria-label={stopPending?'正在停止':'停止执行'} title={stopPending?'正在停止':'停止执行'} aria-busy={stopPending} disabled={stopPending||!enabled||thread.loading} onClick={()=>void thread.control(active,'stop')}><span className="chat-stop"/></button>:<button type="button" className="assistant-send" aria-label="发送消息" disabled={!model?.hasKey||(!parts.length&&!previewItems.length)||thread.loading||thread.submitting||!!thread.pending||!!thread.projectActive||!enabled||!thread.session||!thread.engineReady||thread.engineChecking} onClick={()=>void send()}><Icon name="arrowUp"/></button>}
        </div>
      </div>{availability&&<p className="assistant-availability">{availability}</p>}
    </div>
    {open&&trigger&&query&&(query.symbol==='#'?<MotionLibraryPicker ref={picker} anchor={composer} search={query.search} onSelect={item=>choose({type:'motion_library',libraryId:item.libraryId,version:item.version,label:item.name})} onClose={closePicker}
      onLibrary={()=>{const intent=trigger;dismissed.current=JSON.stringify(intent);setTrigger(null);library?.open(item=>choose({type:'motion_library',libraryId:item.libraryId,version:item.version,label:item.name},intent))}}/>:
      <AssistantPicker ref={picker} symbol={query.symbol} search={query.search} mediaInputs={mediaInputs} view={view} anchor={composer} onSelect={choose} onClose={closePicker} onInputFocus={()=>editor.current?.focus({preventScroll:true})} onSkills={()=>{closePicker();onSkills()}}/>)}
  </aside>;
}
