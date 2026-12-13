import {useEffect,useRef,useState} from 'react';
import type {CanvasGenerationGetResponse,CanvasGenerationCatalogResponse,CommandsCommand,CommandsReceipt,CorePromptPart,ProjectProjectState} from '@opendirector/contracts';
import {readGenerationConfiguration,readGenerationCatalog,generationSaveCommand} from '../client/generation';
import type {WorkspaceController,WorkspaceView} from '../client/workspace';
import {useNotifications} from '../notifications/Notifications';
import {useEditorRegistry} from './EditorHost';
import {watchModels} from '../client/models';
import {videoSchemaKey,normalizeVideoParameters} from './videoParameters';
import {referenceVersions} from './referenceModel';
import {prepareMotionGeneration} from '../client/motion';
import {GenerationDraftStore,newGenerationDraft,draftDirty,generationValues,rebaseGenerationValues,sameBaseline,receiptBridges,resultOnlyBaselineChange,
  normalizePrompt,promptLength,splicePrompt,retainPrompt,promptInsertion,applyPromptReference,supportsGenerationConfig,type PromptReferenceInsertion,type GenerationDraft} from './generationModel';

export function useGenerationPanel(view:WorkspaceView,controller:WorkspaceController,enabled:boolean){
  const editors=useEditorRegistry();
  const center=useNotifications(),projectId=view.snapshot?.project.id??'';
  const [nodeId,setNodeId]=useState<string|null>(null),[expanded,setExpanded]=useState(false),[revision,bump]=useState(0);
  const [loading,setLoading]=useState(false),[error,setError]=useState('');
  const [catalog,setCatalog]=useState<CanvasGenerationCatalogResponse|null>(null),[modelError,setModelError]=useState(''),[submitting,setSubmitting]=useState(false);
  const directory=useRef<CanvasGenerationCatalogResponse|null>(null);
  const sending=useRef(false);
  const [referencing,setReferencing]=useState(false),referenceTask=useRef<Promise<void>|null>(null);
  const active=useRef<string|null>(null),live=useRef(view);live.current=view;
  const alive=useRef(true),sessions=useRef(new Map<string,GenerationDraft>()),loads=useRef(new Map<string,Promise<GenerationDraft>>());
  const store=useRef<GenerationDraftStore|null>(null),opening=useRef(0);
  if(!store.current&&projectId)store.current=new GenerationDraftStore(view.workspace?.projectsRoot??'',projectId);
  const queue=useRef(Promise.resolve()),queued=useRef(0),saveTasks=useRef(new Map<string,Promise<void>>());
  const resolving=useRef<Promise<void>|null>(null);
  const normalizeOnSave=useRef(new Set<string>());
  const caretTimer=useRef<ReturnType<typeof setTimeout>|null>(null);
  const current=()=>controller.getState();
  function notify(message:string){center.notify({key:'generation-panel',projectId,level:'warning',message})}
  function changed(id:string){
    const draft=sessions.current.get(id);if(draft)try{store.current?.write(id,draft)}catch{notify('提示词草稿未能保存到本机，请复制内容或保持页面打开。')}
    const dirty=[...sessions.current].filter(([nid,d])=>current().snapshot?.nodes.some(n=>n.id===nid)&&draftDirty(d)).at(-1);
    controller.updateEditorAction('generation.save',dirty?'修改生成配置 · '+(current().snapshot?.nodes.find(n=>n.id===dirty[0])?.title??'节点'):null,projectId);
    if(alive.current)bump(n=>n+1);
  }
  function getLocal(id:string){
    let draft=sessions.current.get(id);
    if(!draft){draft=store.current?.read(id)??undefined;if(draft)sessions.current.set(id,draft)}
    return draft;
  }
  function clean(draft:GenerationDraft,configuration:CanvasGenerationGetResponse){
    const result=retainPrompt(draft.values.promptParts,new Set(configuration.references.map(r=>r.id)),draft.caret);
    draft.values.promptParts=result.promptParts;draft.caret=result.caret;
  }
  async function load(id:string){
    const existing=loads.current.get(id);if(existing)return existing;
    const task=(async()=>{
      const currentState=current().snapshot;
      const key=JSON.stringify([currentState?.nodes.find(n=>n.id===id)?.revision,currentState?.generationSpecs.find(s=>s.ownerNodeId===id)?.revision,
        currentState?.references.filter(r=>r.targetSpecId===currentState?.generationSpecs.find(s=>s.ownerNodeId===id)?.id)]);
      const base=await readGenerationConfiguration(projectId,id,undefined,key);
      if(!alive.current||current().snapshot?.project.id!==projectId)throw Error('画布已切换。');
      if((current().snapshot?.changeCursor??0)<base.changeCursor)await controller.sync.refresh(base.changeCursor);
      if(!alive.current||current().snapshot?.project.id!==projectId)throw Error('画布已切换。');
      let draft=getLocal(id);
      if(draft&&base.changeCursor<draft.base.changeCursor)return draft;
      if(!draft){draft=newGenerationDraft(base);sessions.current.set(id,draft)}
      else if(!draftDirty(draft)&&!draft.submitted&&draft.status!=='conflict'){draft.base=base;draft.values=generationValues(base);draft.status='saved'}
      else if(!sameBaseline(draft.base,base)&&!draft.submitted){
        if(!['conflict','unknown','saving'].includes(draft.status)&&resultOnlyBaselineChange(draft.base,base)){
          draft.base=base;draft.status=draftDirty(draft)?'dirty':'saved';
        }else {clean(draft,base);draft.status='conflict'}
      }
      changed(id);return draft;
    })().finally(()=>loads.current.delete(id));loads.current.set(id,task);return task;
  }
  function caret(id:string,start:number,end:number){
    const draft=sessions.current.get(id);if(!draft||draft.caret.start===start&&draft.caret.end===end)return;
    draft.caret={start,end};
    if(caretTimer.current)clearTimeout(caretTimer.current);
    caretTimer.current=setTimeout(()=>{try{store.current?.write(id,draft)}catch{/* Input changes report storage failures. */}},120);
  }
  function edit(id:string,parts:CorePromptPart[],selection?:{start:number;end:number}){
    const draft=sessions.current.get(id);if(!draft)return;
    draft.values.promptParts=normalizePrompt(parts);if(selection)draft.caret=selection;
    if(!['conflict','unknown','saving'].includes(draft.status))draft.status=draftDirty(draft)?'dirty':'saved';
    changed(id);
  }
  function selectModel(modelConfigId:string,directory=catalog,id=active.current){
    if(!id||!enabled||(current().saving||current().pending)&&!current().layoutSaving)return;
    if(current().snapshot?.nodes.find(n=>n.id===id)?.locked)return;
    const draft=sessions.current.get(id),item=directory?.items.find(m=>m.modelConfigId===modelConfigId);
    const kind=current().snapshot?.nodes.find(n=>n.id===id)?.kind;
    const capability=item?.capabilities.find(c=>c.kind===kind&&(c.execution.available||kind==='motion'));
    if(!draft||!item||!capability||['conflict','unknown','saving'].includes(draft.status))return;
    draft.values.modelBinding={modelConfigId:item.modelConfigId,modelId:item.modelId,capabilityKey:capability.key};
    const preserve=draft.values.parameterSchemaKey!==null&&draft.values.parameterSchemaKey===capability.parameterSchemaKey;
    draft.values.parameterSchemaKey=capability.parameterSchemaKey;if(!preserve)draft.values.parameters=structuredClone(capability.defaults);
    if(capability.parameterSchemaKey===videoSchemaKey)draft.values.parameters=normalizeVideoParameters(draft.values.parameters,capability.parameterSchema,capability.defaults);
    normalizeOnSave.current.add(id);
    draft.status=draftDirty(draft)?'dirty':'saved';changed(id);
  }
  function setParameters(patch:Record<string,string|number>){
    const id=active.current,draft=id?sessions.current.get(id):null;
    if(!id||!draft||!enabled||(current().saving||current().pending)&&!current().layoutSaving||current().snapshot?.nodes.find(n=>n.id===id)?.locked||
      ['conflict','unknown','saving'].includes(draft.status))return;
    const effective=effectiveValues(draft);
    draft.values={...effective,parameters:{...effective.parameters,...patch}};normalizeOnSave.current.add(id);draft.status=draftDirty(draft)?'dirty':'saved';changed(id);
  }
  function insert(id:string,referenceId:string,intent?:PromptReferenceInsertion){
    const draft=sessions.current.get(id);if(!draft)return;
    if(intent){const result=applyPromptReference(draft.values.promptParts,referenceId,intent);
      if(!result){notify('提示词插入位置已变化，原文字已保留，请重新选择引用位置。');return}
      edit(id,result.promptParts,result.caret);return;
    }
    const length=promptLength(draft.values.promptParts),start=Math.min(length,draft.caret.start),end=Math.min(length,draft.caret.end);
    edit(id,splicePrompt(draft.values.promptParts,start,end,[{type:'reference',referenceId}]),{start:start+1,end:start+1});
  }
  async function idle(){
    if(current().saving)await new Promise<void>(resolve=>{const off=controller.subscribe(()=>{if(!current().saving){off();resolve()}});
      if(!current().saving){off();resolve()}});
  }
  function snapshotMatches(draft:GenerationDraft,state:ProjectProjectState){
    const node=state.nodes.find(n=>n.id===draft.base.nodeId),spec=state.generationSpecs.find(s=>s.id===draft.base.spec?.id);
    const bound=node&&'generationSpecId' in node.binding?node.binding.generationSpecId:null;
    return node?.revision===draft.base.node.revision&&bound===(draft.base.spec?.id??null)&&
      (!draft.base.spec||spec?.revision===draft.base.spec.revision);
  }
  async function save(id:string):Promise<void>{
    const previous=saveTasks.current.get(id);if(previous)return previous;
    const task=(async()=>{
      await resolving.current;
      if(!await controller.flushLayout())return;
      await idle();await queue.current;
      await loads.current.get(id);
      const draft=sessions.current.get(id);if(!draft||!draftDirty(draft)&&!draft.submitted)return;
      const latest=current().snapshot?.nodes.find(node=>node.id===id);
      if(!draft.submitted&&latest&&latest.currentResultVersionId!==draft.base.node.currentResultVersionId)await load(id);
      if(draft.submitted){draft.status='unknown';changed(id);return}
      if(current().pending){draft.status='error';changed(id);return}
      if(draft.status==='conflict'||!current().snapshot||!snapshotMatches(draft,current().snapshot!)){
        draft.status='conflict';changed(id);notify('生成配置已变化，提示词草稿已保留，请更新编辑基线后再保存。');return;
      }
      if(current().switching||current().snapshot?.project.id!==projectId)return;
      const node=current().snapshot!.nodes.find(n=>n.id===id);
      if(node?.locked||!supportsGenerationConfig(node)){
        draft.status='error';changed(id);notify('节点当前不可修改，提示词草稿已保留。');return;
      }
      if(draft.values.parameterSchemaKey===videoSchemaKey&&normalizeOnSave.current.has(id)){
        draft.status='saving';changed(id);
        const value=await readGenerationCatalog(projectId,id,undefined,draft.values.parameters);
        const capability=value.items.find(item=>item.modelConfigId===draft.values.modelBinding?.modelConfigId)?.capabilities.find(c=>c.key===draft.values.modelBinding?.capabilityKey);
        if(capability){draft.values.parameters=normalizeVideoParameters(draft.values.parameters,capability.parameterSchema,capability.defaults);changed(id)}
      }
      normalizeOnSave.current.delete(id);
      const command=generationSaveCommand(draft.base,draft.values);
      draft.submitted=command;draft.status='saving';changed(id);
      const receipt=await controller.mutateCanvas(command);
      await queue.current;
      if(!receipt){
        if(current().pending?.operationId===command.operationId){draft.status='unknown';notify('生成配置结果待核对，草稿与原请求已保留。')}
        else {draft.submitted=null;draft.status=current().errorCode==='VERSION_CONFLICT'?'conflict':'error';
          notify('生成配置未保存，草稿已保留。')}
        changed(id);
      }
    })().catch(error=>{const draft=sessions.current.get(id);if(draft){draft.status=draft.submitted?'unknown':'error';changed(id)}
      notify(error instanceof Error?error.message:'提示词保存失败，草稿已保留。');
    }).finally(()=>saveTasks.current.delete(id));
    saveTasks.current.set(id,task);return task;
  }
  async function close(expected?:{nodeId:string;sessionId:number}){
    if(expected&&(active.current!==expected.nodeId||opening.current!==expected.sessionId))return;
    const id=active.current;active.current=null;opening.current++;
    if(alive.current){setNodeId(null);setExpanded(false)}
    if(id)await save(id);
  }
  async function open(id:string){
    const node=current().snapshot?.nodes.find(n=>n.id===id);
    if(!node||!editors.resolve(node,'generation.save')){await close();return}
    if(active.current===id)return;
    const old=active.current;active.current=id;const turn=++opening.current;
    setNodeId(id);setExpanded(false);setError('');setLoading(true);
    if(old)void save(old);
    try{await load(id)}catch(error){if(turn===opening.current&&alive.current)setError(error instanceof Error?error.message:'生成配置读取失败。')}
    finally{if(turn===opening.current&&alive.current)setLoading(false)}
  }
  async function accept(receipt:CommandsReceipt,command:CommandsCommand){
    if(command.projectId!==projectId)return;
    if(command.command==='canvas.layout'){
      // The public synchronized state contains every field changed by this command.
      // Bridge only the exact acknowledged revision; no generation query is needed.
      await controller.sync.refresh(receipt.changeCursor).catch(()=>{});
      const state=current().snapshot;
      if(state)for(const [id,draft] of sessions.current){
        const node=state.nodes.find(n=>n.id===id);
        if(!node||!receipt.changes.some(c=>c.objectType==='node'&&c.id===id))continue;
        const next:CanvasGenerationGetResponse={...draft.base,node,changeCursor:state.changeCursor,expectedVersions:draft.base.expectedVersions.map(v=>
          v.objectType==='node'&&v.id===id?{...v,revision:node.revision}:v) as CanvasGenerationGetResponse['expectedVersions']};
        if(receiptBridges(draft.base,next,command,receipt)){
          draft.base=next;draft.appliedOperations.push(receipt.operationId);changed(id);
        }
      }
      return;
    }
    const ids=new Set<string>();
    for(const [id,draft] of sessions.current)if(receipt.changes.some(c=>c.id===id||c.id===draft.base.spec?.id||draft.base.references.some(r=>r.id===c.id)))ids.add(id);
    if(command.command==='reference.add')ids.add(command.payload.targetNodeId);
    if(command.command==='node.create_connected'){
      const id=command.payload.direction==='upstream'?command.payload.anchorNodeId:receipt.location?.nodeId;if(id)ids.add(id);
    }
    if(command.command==='generation.save')ids.add(command.payload.nodeId);
    for(const id of ids){
      let draft=getLocal(id);
      if(draft?.appliedOperations.includes(receipt.operationId))continue;
      let next:CanvasGenerationGetResponse;
      try{next=await readGenerationConfiguration(projectId,id)}catch{
        if(draft){draft.status='conflict';changed(id)}continue;
      }
      if(!draft){draft=newGenerationDraft(next);sessions.current.set(id,draft)}
      else {
        if(command.command==='reference.remove')draft.caret=retainPrompt(draft.values.promptParts,new Set(next.references.map(r=>r.id)),draft.caret).caret;
        const ownSave=draft.submitted?.operationId===receipt.operationId;
        if(ownSave||!draftDirty(draft)&&!draft.submitted){
          draft.base=next;draft.values=generationValues(next);draft.submitted=null;draft.status='saved';
        }else if(receiptBridges(draft.base,next,command,receipt)&&!command.command.startsWith('history.')){
          draft.base=next;clean(draft,next);draft.status=draftDirty(draft)?'dirty':'saved';
        }else {clean(draft,next);draft.status='conflict'}
      }
      draft.appliedOperations.push(receipt.operationId);
      // Public reference commands already saved the exact prompt. Recovery is
      // state synchronization, never a second insertion or a new save.
      if((command.command==='reference.add'||command.command==='node.create_connected')&&command.payload.promptInsertion){
        const end=command.payload.promptInsertion.start+1;draft.caret={start:end,end};
      }else {const size=promptLength(draft.values.promptParts);draft.caret={start:Math.min(size,draft.caret.start),end:Math.min(size,draft.caret.end)}}
      changed(id);
    }
  }
  async function prepareConfiguration(keepOpen=false){
    await referenceTask.current;
    await queue.current;
    for(const [id,draft] of sessions.current){
      if(draftDirty(draft)||draft.submitted)await save(id);
    }
    if(!keepOpen&&!controller.preparingCanvasIntent)await close();
    return [...sessions.current.values()].filter(d=>current().snapshot?.nodes.some(n=>n.id===d.base.nodeId)).every(d=>!draftDirty(d)&&!d.submitted&&!['conflict','error'].includes(d.status));
  }
  function referenceInsertion(id:string){
    const draft=getLocal(id);if(!draft)return undefined;
    if(draftDirty(draft)||draft.submitted||draft.status==='conflict')throw Error('提示词草稿尚未保存，请处理后再连接。');
    const size=promptLength(draft.values.promptParts);
    return {start:Math.min(size,draft.caret.start),end:Math.min(size,draft.caret.end),expectedParts:structuredClone(draft.values.promptParts)};
  }
  async function prepareReference(command:CommandsCommand):Promise<CommandsCommand|null>{
    if(command.command!=='reference.add'&&command.command!=='reference.remove')return command;
    const state=current().snapshot;
    const id=command.command==='reference.add'?command.payload.targetNodeId:command.command==='reference.remove'?
      state?.generationSpecs.find(s=>s.id===state.references.find(r=>r.id===command.payload.referenceId)?.targetSpecId)?.ownerNodeId:null;
    const draft=id?getLocal(id):undefined;
    if(!id||!draft||!draftDirty(draft)&&!draft.submitted)return command;
    const old=draft.base.expectedVersions;
    // Bridge only this editor's exact saved baseline. A stale captured menu or
    // another client's revision must still fail the ordinary public CAS check.
    if(!old.every(v=>command.expectedVersions.some(e=>e.objectType===v.objectType&&e.id===v.id&&e.revision===v.revision)))return command;
    await save(id);await queue.current;
    if(draftDirty(draft)||draft.submitted||draft.status!=='saved')return null;
    return {...command,expectedVersions:[...command.expectedVersions.filter(v=>!old.some(o=>o.id===v.id&&o.objectType===v.objectType)),...draft.base.expectedVersions]};
  }
  const actions=useRef({close,accept,save,prepareConfiguration,referenceInsertion,prepareReference});actions.current={close,accept,save,prepareConfiguration,referenceInsertion,prepareReference};
  useEffect(()=>controller.setConfigurationGuard(()=>actions.current.prepareConfiguration()),[controller]);
  useEffect(()=>controller.setReferenceInsertion(id=>actions.current.referenceInsertion(id)),[controller]);
  useEffect(()=>controller.setReferencePreparation(command=>actions.current.prepareReference(command)),[controller]);
  const contextMode=nodeId?sessions.current.get(nodeId)?.values.parameters.mode:undefined;
  const contextSpec=view.snapshot?.nodes.find(n=>n.id===nodeId)?.binding;
  const contextSpecId=contextSpec&&'generationSpecId' in contextSpec?contextSpec.generationSpecId:null;
  const contextKinds=view.snapshot?.references.filter(r=>r.targetSpecId===contextSpecId).map(r=>r.id+':'+view.snapshot?.nodes.find(n=>n.id===r.sourceNodeId)?.kind).join(',')??'';
  useEffect(()=>{
    if(directory.current?.nodeId!==nodeId){directory.current=null;setCatalog(null)}setModelError('');
    if(!nodeId||!['text','image','video','audio','motion'].includes(view.snapshot?.nodes.find(n=>n.id===nodeId)?.kind??''))return;
    const abort=new AbortController();let turn=0;
    const refresh=async()=>{const request=++turn,requestedMode=sessions.current.get(nodeId)?.values.parameters.mode;
      try{const value=await readGenerationCatalog(projectId,nodeId,abort.signal,sessions.current.get(nodeId)?.values.parameters,contextKinds);if(abort.signal.aborted||request!==turn)return;
        if(value.kind==='video'&&(requestedMode??'reference')!==(sessions.current.get(nodeId)?.values.parameters.mode??'reference'))return;
        directory.current=value;setCatalog(value);setModelError('');
        const draft=sessions.current.get(nodeId);
        if(draft&&normalizeOnSave.current.has(nodeId)&&draft.values.parameterSchemaKey===videoSchemaKey&&!draft.submitted&&!['conflict','unknown','saving'].includes(draft.status)){
          const capability=value.items.find(item=>item.modelConfigId===draft.values.modelBinding?.modelConfigId)?.capabilities.find(c=>c.key===draft.values.modelBinding?.capabilityKey);
          if(capability){const normalized=normalizeVideoParameters(draft.values.parameters,capability.parameterSchema,capability.defaults);
            if(JSON.stringify(normalized)!==JSON.stringify(draft.values.parameters)){draft.values.parameters=normalized;draft.status=draftDirty(draft)?'dirty':'saved';changed(nodeId)}}
        }
      }catch(error){if(!abort.signal.aborted&&request===turn)setModelError(error instanceof Error?error.message:'模型目录读取失败。')}
    };
    void refresh();const unwatch=watchModels(()=>void refresh()),modelsChanged=()=>void refresh();
    window.addEventListener('opendirector-models',modelsChanged);
    return()=>{abort.abort();unwatch();window.removeEventListener('opendirector-models',modelsChanged)};
  },[nodeId,projectId,contextMode,contextKinds]);
  useEffect(()=>controller.subscribeReceipts((receipt,command)=>{
    queued.current++;
    queue.current=queue.current.then(()=>actions.current.accept(receipt,command)).catch(()=>notify('参考已保存，提示词草稿仍保留，请重新打开面板核对。'))
      .finally(()=>{queued.current--;if(alive.current)bump(n=>n+1)});
  }),[controller]);
  useEffect(()=>{
    if(!view.snapshot||view.saving||view.pending||queued.current)return;
    for(const [id,draft] of sessions.current){
      const node=view.snapshot.nodes.find(n=>n.id===id);
      if(!node||!node.presentation.visible){if(active.current===id){active.current=null;setNodeId(null)}continue}
      if(!supportsGenerationConfig(node)&&active.current===id){void close()}
      const refs=view.snapshot.references.filter(r=>r.targetSpecId===('generationSpecId' in node.binding?node.binding.generationSpecId:null));
      const referenceIds=new Set(refs.map(r=>r.id));
      const cleaned=retainPrompt(draft.values.promptParts,referenceIds,draft.caret);
      if(JSON.stringify(cleaned.promptParts)!==JSON.stringify(draft.values.promptParts)){draft.values.promptParts=cleaned.promptParts;draft.caret=cleaned.caret;changed(id)}
      if(draft.status==='conflict')continue;
      if(!snapshotMatches(draft,view.snapshot)){
        if(draftDirty(draft)||draft.submitted){
          if(!draft.submitted&&draft.status!=='unknown'&&node.currentResultVersionId!==draft.base.node.currentResultVersionId)
            void load(id).catch(()=>{});
          else if(draft.status!=='unknown'){draft.status='conflict';changed(id)}
        }else void load(id).catch(()=>{});
      }
    }
  },[view.snapshot,view.saving,view.pending,revision]);
  useEffect(()=>{alive.current=true;return ()=>{alive.current=false;controller.updateEditorAction('generation.save',null,projectId);opening.current++;if(caretTimer.current)clearTimeout(caretTimer.current);for(const [id,draft] of sessions.current)
    try{store.current?.write(id,draft)}catch{/* Never erase existing local input on teardown. */}}},[]);

  async function selectReference(sourceNodeId:string,requested?:PromptReferenceInsertion){
    if(!await controller.flushLayout())return;
    const id=active.current;if(!id||!enabled)return;
    const draft=sessions.current.get(id);if(!draft)return;
    const intent=requested??promptInsertion(draft.values.promptParts,draft.caret);
    await idle();await queue.current;const state=current().snapshot;if(!state||current().pending)return;
    const node=state.nodes.find(n=>n.id===id),specId=node&&'generationSpecId' in node.binding?node.binding.generationSpecId:null;
    if(!node||node.locked||!supportsGenerationConfig(node)||draft.submitted)return;
    if(!applyPromptReference(draft.values.promptParts,sourceNodeId,intent)){notify('提示词插入位置已变化，原文字已保留，请重新选择引用位置。');return}
    const existing=state.references.find(r=>r.targetSpecId===specId&&r.sourceNodeId===sourceNodeId&&r.role==='reference');
    if(existing){insert(id,existing.id,intent);return}
    await save(id);await queue.current;
    if(draftDirty(draft)||draft.submitted||draft.status!=='saved')return;
    // Save genuine earlier typing separately, then atomically add this reference
    // and replace the selected @/text using its exact saved UTF-16 baseline.
    if(!applyPromptReference(draft.values.promptParts,sourceNodeId,intent)){notify('提示词插入位置已变化，请重新选择参考。');return}
    const stateNow=current().snapshot;if(!stateNow)return;
    const receipt=await controller.mutateCanvas({contractVersion:1,projectId,operationId:crypto.randomUUID(),expectedVersions:referenceVersions(stateNow,id),
      command:'reference.add',payload:{sourceNodeId,targetNodeId:id,role:'reference',promptInsertion:{start:intent.start,end:intent.end,expectedParts:structuredClone(draft.values.promptParts)}}});
    await queue.current;
    if(receipt){draft.caret={start:intent.start+1,end:intent.start+1};changed(id)}
    else if(!current().pending&&current().errorCode==='VERSION_CONFLICT'){draft.status='conflict';changed(id)}
  }
  async function removeReference(referenceId:string){
    if(!await controller.flushLayout())return;
    const id=active.current;if(!id)return;
    await save(id);await queue.current;
    const draft=sessions.current.get(id),state=current().snapshot;
    if(!state||current().saving||current().pending||draft&&(draftDirty(draft)||draft.submitted||draft.status!=='saved'))return;
    const reference=state.references.find(r=>r.id===referenceId);if(!reference)return;
    await controller.mutateCanvas({contractVersion:1,projectId,operationId:crypto.randomUUID(),expectedVersions:referenceVersions(state,id,referenceId),command:'reference.remove',payload:{referenceId}});
    await queue.current;
  }
  function referenceAction(action:()=>Promise<void>){
    if(referenceTask.current)return referenceTask.current;
    setReferencing(true);
    const task=Promise.resolve().then(action).catch(error=>notify(error instanceof Error?error.message:'参考操作未完成，原内容已保留。'))
      .finally(()=>{referenceTask.current=null;if(alive.current)setReferencing(false)});
    referenceTask.current=task;return task;
  }

  async function resolve(useSaved=false){
    const id=active.current;if(!id||current().saving||current().pending)return;
    if(resolving.current)return resolving.current;
    setLoading(true);
    resolving.current=(async()=>{
      try{const base=await readGenerationConfiguration(projectId,id),draft=sessions.current.get(id);if(!draft||draft.submitted)return;
        const values=rebaseGenerationValues(draft,base,useSaved);
        draft.base=base;draft.values=values;draft.status=draftDirty(draft)?'dirty':'saved';changed(id);
      }catch(error){notify(error instanceof Error?error.message:'生成配置读取失败。')}
    })().finally(()=>{resolving.current=null;if(alive.current)setLoading(false)});
    return resolving.current;
  }
  async function recover(retry=false){
    const draft=nodeId?sessions.current.get(nodeId):null;if(!draft?.submitted)return;
    const found=await controller.recoverConfiguration(draft.submitted,retry);await queue.current;
    if(!found&&!current().pending){draft.submitted=null;draft.status='error';changed(draft.base.nodeId)}
  }
  async function generate(){
    if(!await controller.flushLayout())return;
    const id=active.current;if(!id||!enabled||sending.current||current().saving||current().pending)return;
    sending.current=true;setSubmitting(true);
    try{
      const draft=sessions.current.get(id);if(!draft)return;
      if(!draft.values.modelBinding&&catalog?.defaultModelConfigId)selectModel(catalog.defaultModelConfigId);
      await save(id);await queue.current;
      if(draftDirty(draft)||draft.submitted||draft.status!=='saved'){
        notify('请先完成生成配置保存或冲突核对，再生成。');return;
      }
      if(current().snapshot?.nodes.find(n=>n.id===id)?.kind==='motion'){
        if(!await prepareMotionGeneration(controller,projectId,id))return;
        await queue.current;await load(id);
      }
      if(current().pending||current().switching||current().snapshot?.project.id!==projectId)return;
      const base=await readGenerationConfiguration(projectId,id);
      if(!sameBaseline(draft.base,base)){notify('生成配置已变化，请重新打开面板核对后再生成。');return}
      if(!base.spec?.modelBinding){notify('请先选择可用的生成模型。');return}
      // creation.submit performs the shared server-side preflight before durable admission.
      const receipt=await controller.mutateCanvas({contractVersion:1,projectId,operationId:crypto.randomUUID(),
        command:'creation.submit',expectedVersions:base.expectedVersions,payload:{nodeId:id,specId:base.spec.id,source:'generation'}});
      await queue.current;
      if(receipt?.outcome==='accepted')center.notify({projectId,key:'generation:'+receipt.operationId,level:'success',message:'生成任务已提交，可在任务面板查看进度。'});
    }catch(error){notify(error instanceof Error?error.message:'生成提交失败，请检查后重试。')}
    finally{sending.current=false;if(alive.current)setSubmitting(false)}
  }
  function effectiveValues(draft:GenerationDraft){
    if(draft.values.modelBinding)return draft.values;
    const models=directory.current;if(models?.nodeId!==draft.base.nodeId)return draft.values;
    const item=models.items.find(m=>m.modelConfigId===models.defaultModelConfigId);
    const capability=item?.capabilities.find(c=>c.kind===draft.base.node.kind&&(c.execution.available||draft.base.node.kind==='motion'));
    if(!item||!capability)return draft.values;
    return {...draft.values,modelBinding:{modelConfigId:item.modelConfigId,modelId:item.modelId,capabilityKey:capability.key},
      parameterSchemaKey:capability.parameterSchemaKey,parameters:structuredClone(capability.defaults)};
  }
  const actual=nodeId?sessions.current.get(nodeId)??null:null;
  const displayed=actual?{...actual,values:effectiveValues(actual)}:null;
  return {nodeId,sessionId:opening.current,expanded,setExpanded,loading,error,draft:displayed,open,close,edit,caret,
    selectReference:(id:string,intent?:PromptReferenceInsertion)=>referenceAction(()=>selectReference(id,intent)),
    removeReference:(id:string)=>referenceAction(()=>removeReference(id)),referencing,resolve,recover,catalog,modelError,selectModel,setParameters,generate,submitting,prepare:()=>prepareConfiguration(true),save:()=>nodeId?save(nodeId):Promise.resolve()};
}
export type GenerationPanelState=ReturnType<typeof useGenerationPanel>;
