import {useCallback,useEffect,useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent} from 'react';
import {emptyCanvasSelection,type CanvasSelection} from './assistantSelection';
import type {CoreProject,FilesUploadReceipt,ProjectAsset,RuntimeCapabilityCatalog,MotionLibraryItem} from '@opendirector/contracts';
import logo from '../assets/brand/opendirector-logo.png';
import {Icon,type IconName} from '../ui/Icon';
import {nodeIcons,creationNodeTypes} from './nodePresentation';
import {ToolButton} from '../ui/ToolButton';
import {PanelNotice, WorkspacePanel} from './WorkspacePanel';
import {AssistantPanel,type SkillUseRequest} from './AssistantPanel';
import {SkillLibrary} from './SkillLibrary';
import {MotionLibrary} from './MotionLibrary';
import {MotionLibrarySave} from './MotionLibrarySave';
import {MotionLibraryContext} from './MotionLibraryContext';
import {ProjectArchiveDialog} from './ProjectArchiveDialog';
import {ProjectMenu} from './ProjectMenu';
import {ProjectStart} from './ProjectStart';
import {useProjectStart} from './useProjectStart';
import {useWorkbenchActivity} from './useWorkbenchActivity';
import {useProjectPanels, type RightPanel} from './useProjectPanels';
import {useAssistantWidth} from './useAssistantWidth';
import type {WorkspaceController, WorkspaceView} from '../client/workspace';
import {DeleteProjectDialog} from './DeleteProjectDialog';
import {RecycleDialog} from './RecycleDialog';
import {CanvasWorkspace,type CanvasHandle} from './CanvasWorkspace';
import {NotificationCenter} from '../notifications/store';
import {NotificationProvider,NotificationStack,useNotifications} from '../notifications/Notifications';
import {useWorkbenchNotifications} from '../notifications/useWorkbenchNotifications';
import {PlaybackContext,PreviewCoordinator} from './PreviewMedia';
import {MaterialLibrary} from './MaterialLibrary';
import {NodeSearch} from './NodeSearch';
import {ModelSettings} from './ModelSettings';
import {TimelineExportsProvider} from './TimelineExportsProvider';
import {MotionOutputsProvider} from './MotionOutputsProvider';
import {TimelineEditor,type TimelineEditorHandle} from './TimelineEditor';
import {MotionEditor} from './MotionEditor';
import {GenerationProvider} from './GenerationProvider';
import {TaskPanel} from './TaskPanel';
import {useCanvasUndo} from './useCanvasUndo';
import {DeletedAssetsContext} from './AssetAvailability';
import {fileImportAccept,validateImportFiles,uploadImportFile,discardImportUploads} from './fileImport';

type Menu = 'settings';
interface Props {
  nodeTypes: RuntimeCapabilityCatalog['nodeTypes'];
  status: string;
  tone: 'ready' | 'pending' | 'failed' | 'stopped';
  error: string;
  canExit: boolean;
  stopping: boolean;
  stopped: boolean;
  onReconnect: () => void;
  nativeRecovery?:boolean;
  onExit: () => void;
  workspace: WorkspaceView;
  workspaceController: WorkspaceController;
}

const panelTitles: Record<RightPanel, string> = {tasks: '任务', help: '帮助'};
const defaultTheme = {id: 'dark', label: '深色'};

function menuNavigation(event: KeyboardEvent<HTMLElement>) {
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
  event.preventDefault();
  const items = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not(:disabled)')];
  if (!items.length) return;
  const current = items.indexOf(document.activeElement as HTMLButtonElement);
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 :
    (current + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
  items[next].focus();
}

export function Workbench(props:Props){
  const [center]=useState(()=>new NotificationCenter());
  const [archiveMode,setArchiveMode]=useState<'export'|'import'|null>(null);
  return <NotificationProvider center={center}><GenerationProvider key={`${props.workspace.workspace?.projectsRoot??''}:${props.workspace.snapshot?.project.id??''}`} view={props.workspace} controller={props.workspaceController} enabled={!!props.workspace.snapshot&&!props.workspace.switching&&!props.stopping&&!props.stopped}><WorkbenchContent {...props} onArchive={setArchiveMode}/></GenerationProvider><ProjectArchiveDialog mode={archiveMode} onMode={setArchiveMode} view={props.workspace} controller={props.workspaceController}/></NotificationProvider>;
}
function WorkbenchContent({nodeTypes, status, tone, error, canExit, stopping, stopped, onReconnect, onExit, workspace, workspaceController,nativeRecovery=false,onArchive}: Props & {onArchive:(mode:'export'|'import')=>void}) {
  const [playback]=useState(()=>new PreviewCoordinator());
  useWorkbenchActivity(workspace,playback,stopping||stopped);
  useEffect(()=>{
    const hidden=()=>{if(document.hidden)playback.pauseAll()},leaving=()=>playback.pauseAll();
    document.addEventListener('visibilitychange',hidden);window.addEventListener('pagehide',leaving);
    return()=>{document.removeEventListener('visibilitychange',hidden);window.removeEventListener('pagehide',leaving);playback.pauseAll()};
  },[playback]);
  const deletedAssets=useMemo(()=>new Set((workspace.snapshot?.assetDeletions??[]).map(record=>record.projectId+':'+record.assetId)),[workspace.snapshot]);
  const notifications=useNotifications();
  const {showPending}=useWorkbenchNotifications({view:workspace,controller:workspaceController,error,onReconnect,stopping,stopped,nativeRecovery});
  const [menu, setMenu] = useState<Menu | null>(null);
  const [searchOpen,setSearchOpen]=useState(false);
  const searchButton=useRef<HTMLButtonElement>(null);
  const canvas=useRef<CanvasHandle>(null);
  const [deleteTarget,setDeleteTarget]=useState<CoreProject|null>(null);
  const [recycleOpen,setRecycleOpen]=useState(false);
  const [modelsOpen,setModelsOpen]=useState(false);
  const [timelineId,setTimelineId]=useState<string|null>(null);
  useEffect(()=>setTimelineId(null),[workspace.snapshot?.project.id]);
  useEffect(()=>{const open=()=>setModelsOpen(true);window.addEventListener('opendirector-open-models',open);
    return()=>window.removeEventListener('opendirector-open-models',open)},[]);
  const projectStart=useProjectStart(workspace.workspace?.projectsRoot,workspace.snapshot?.project.id,workspaceController,workspace.workspace?.pendingStartProjectIds);
  const choosing=projectStart.pending;
  const startSettingsButton=useRef<HTMLButtonElement>(null);
  const {rightPanel,setRightPanel,assistantOpen:storedAssistantOpen,setAssistantOpen} = useProjectPanels(workspace.workspace?.projectsRoot, workspace.snapshot?.project.id);
  const assistantOpen=storedAssistantOpen&&!choosing;
  const root=useRef<HTMLDivElement>(null);
  const modeScope=`${workspace.workspace?.projectsRoot??''}:${workspace.snapshot?.project.id??''}`;
  const [canvasSelection,setCanvasSelection]=useState<CanvasSelection>(emptyCanvasSelection);
  const publishCanvasSelection=useCallback((value:CanvasSelection)=>setCanvasSelection(value),[]);
  useLayoutEffect(()=>setCanvasSelection({scope:modeScope,revision:0,ids:[]}),[modeScope]);
  const [fullScope,setFullScope]=useState<string|null>(null),[expanding,setExpanding]=useState(false);
  const fullscreen=assistantOpen&&fullScope===modeScope;
  const modeRequest=useRef(0),modeIdentity=useRef(modeScope),openRef=useRef(assistantOpen),timeline=useRef<TimelineEditorHandle>(null);
  modeIdentity.current=modeScope;openRef.current=assistantOpen;
  const assistant=useAssistantWidth(root,workspace.workspace?.projectsRoot,assistantOpen,
    {fullscreen,disabled:expanding||workspace.switching||stopping||stopped,onCollapse:closeAssistant,onFullscreen:()=>void expandAssistant()});
  const layoutKey=`${rightPanel}:${assistantOpen}:${assistant.width}:${assistant.stacked}:${fullscreen}`;
  const activePanel=useRef<'chat'|RightPanel>('chat');
  const [assetsOpen,setAssetsOpen]=useState(false);
  const [skillsOpen,setSkillsOpen]=useState(false),[skillUse,setSkillUse]=useState<SkillUseRequest|null>(null);
  const [motionLibrary,setMotionLibrary]=useState<{select?:((item:MotionLibraryItem)=>void);item?:MotionLibraryItem}|null>(null);
  const [motionSave,setMotionSave]=useState<{nodeId:string;prepare?:()=>Promise<boolean>}|null>(null);
  const motionLibraryOpen=!!motionLibrary||!!motionSave;
  const motionLibraryButton=useRef<HTMLButtonElement>(null),fullMotionLibraryButton=useRef<HTMLButtonElement>(null),motionLibraryFocus=useRef<HTMLElement|null>(null);
  useEffect(()=>{setMotionLibrary(null);setMotionSave(null)},[modeScope]);
  function openMotionLibrary(select?:((item:MotionLibraryItem)=>void),item?:MotionLibraryItem){
    motionLibraryFocus.current=document.activeElement as HTMLElement|null;playback.pauseAll();setAssetsOpen(false);setSkillsOpen(false);setSearchOpen(false);setMotionSave(null);setMotionLibrary({select,item});
  }
  function closeMotionLibrary(){setMotionLibrary(null);setMotionSave(null);requestAnimationFrame(()=>{const target=motionLibraryFocus.current;
    if(target?.isConnected)target.focus({preventScroll:true});else(fullscreen?fullMotionLibraryButton:motionLibraryButton).current?.focus({preventScroll:true})})}
  function saveMotionToLibrary(nodeId:string,prepare?:()=>Promise<boolean>){motionLibraryFocus.current=document.activeElement as HTMLElement|null;playback.pauseAll();setAssetsOpen(false);setSkillsOpen(false);setMotionLibrary(null);setMotionSave({nodeId,prepare})}
  async function addMotionFromLibrary(item:MotionLibraryItem){
    const pid=workspaceController.getState().snapshot?.project.id;if(!pid)return;
    const receipt=await workspaceController.mutateCanvas({contractVersion:1,projectId:pid,operationId:crypto.randomUUID(),command:'motion.library_add',expectedVersions:[],payload:{libraryId:item.libraryId,version:item.version,position:null}});
    if(!receipt||receipt.outcome!=='applied'){const state=workspaceController.getState();throw Error(state.pending?'添加结果待核对，请使用顶部消息核对原操作。':state.error||'动效尚未添加。')}
    const id=receipt.location?.nodeId;notifications.notify({projectId:pid,key:'motion-library-added',level:'success',message:'已添加到画布',actions:id?[{label:'查看节点',run:async()=>{closeMotionLibrary();await locateLibraryNode([id])}}]:[]});
  }
  const skillsButton=useRef<HTMLButtonElement>(null),fullSkillsButton=useRef<HTMLButtonElement>(null),skillSequence=useRef(0);
  useEffect(()=>{setSkillsOpen(false);setSkillUse(null)},[workspace.workspace?.projectsRoot,workspace.snapshot?.project.id]);
  const importInput=useRef<HTMLInputElement>(null),importing=useRef(false),importAbort=useRef<AbortController|null>(null);
  const [importProgress,setImportProgress]=useState<{done:number;total:number}|null>(null);
  useEffect(()=>()=>importAbort.current?.abort(),[]);
  const settingsButton = useRef<HTMLButtonElement>(null);
  const assetsButton = useRef<HTMLButtonElement>(null);
  const fullAssetsButton = useRef<HTMLButtonElement>(null);
  const history=useCanvasUndo(workspace,workspaceController);
  const tasksButton = useRef<HTMLButtonElement>(null);
  const chatButton = useRef<HTMLButtonElement>(null);
  const popover = useRef<HTMLDivElement>(null);
  const panelButtons = {tasks: tasksButton, help: settingsButton};

  function cancelExpansion(){modeRequest.current++;setExpanding(false)}
  function chooseStart(mode:'canvas'|'chat'){
    if(workspace.switching||workspace.saving||stopping||stopped)return;
    cancelExpansion();playback.pauseAll();setMenu(null);setRightPanel(null);setTimelineId(null);
    setAssistantOpen(mode==='chat');setFullScope(mode==='chat'?modeScope:null);projectStart.complete();
    if(mode==='canvas')requestAnimationFrame(()=>document.querySelector<HTMLElement>('.canvas-surface')?.focus({preventScroll:true}));
  }
  async function waitAssistantLayout(){
    await new Promise<void>(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve())));
    await Promise.all(root.current?.querySelector('.assistant-panel')?.getAnimations().map(a=>a.finished.catch(()=>{}))??[]);
  }
  async function restoreAssistant(fit=true){
    cancelExpansion();const token=modeRequest.current,identity=modeScope;
    assistant.resetMin();setFullScope(null);await waitAssistantLayout();
    const valid=token===modeRequest.current&&modeIdentity.current===identity&&!workspaceController.getState().switching;
    if(valid&&fit)canvas.current?.fit();return valid;
  }
  function closeAssistant() {
    if(fullscreen){void restoreAssistant();return}
    cancelExpansion();setFullScope(null);
    setAssistantOpen(false);
    requestAnimationFrame(()=>chatButton.current?.focus({preventScroll:true}));
  }
  useEffect(()=>{cancelExpansion();setFullScope(null)},[modeScope]);
  useEffect(()=>{if(!assistantOpen||stopping||stopped){cancelExpansion();setFullScope(null)}},[assistantOpen,stopping,stopped]);
  useEffect(()=>()=>{modeRequest.current++},[]);
  useEffect(()=>{
    if(!expanding)return;
    const cancel=(event:globalThis.KeyboardEvent)=>{if(event.key==='Escape'&&!event.isComposing){event.preventDefault();event.stopImmediatePropagation();cancelExpansion()}};
    window.addEventListener('keydown',cancel,true);return()=>window.removeEventListener('keydown',cancel,true);
  },[expanding]);
  async function expandAssistant(){
    if(!assistantOpen||fullscreen||expanding||workspace.switching||stopping||stopped)return;
    const token=++modeRequest.current,identity=modeScope,pid=workspace.snapshot?.project.id;
    const valid=()=>token===modeRequest.current&&modeIdentity.current===identity&&openRef.current&&!workspaceController.getState().switching;
    setExpanding(true);
    try{
      const saved=timelineId?await timeline.current?.prepareClose():await workspaceController.prepareViewChange();
      if(!valid())return;
      if(!saved){notifications.notify({projectId:pid,key:'assistant-fullscreen-save',level:'warning',message:'编辑尚未保存，请处理保存或核对提示后再展开 AI 助手。'});return}
      notifications.dismissKey('assistant-fullscreen-save');
      playback.pauseAll();setTimelineId(null);setMenu(null);setFullScope(identity);
    }catch(error){if(valid())notifications.notify({projectId:pid,key:'assistant-fullscreen-save',level:'error',message:error instanceof Error?error.message:'暂时无法展开 AI 助手。'})}
    finally{if(token===modeRequest.current)setExpanding(false)}
  }
  async function revealCanvas(){return fullscreen?await restoreAssistant(false):!workspaceController.getState().switching}
  async function locateCanvasNode(id:string){return await revealCanvas()&&await(canvas.current?.locate(id)??Promise.resolve(false))}
  async function openTimeline(id:string){if(await revealCanvas()){playback.pauseAll();setTimelineId(id)}}
  function activatePanel(target:EventTarget|null) {
    if(!(target instanceof Element))return;
    if(target.closest('#chat-panel'))activePanel.current='chat';
    else if(target.closest('#tasks-panel'))activePanel.current='tasks';
    else if(target.closest('#help-panel'))activePanel.current='help';
  }

  function closeRightPanel() {
    if (!rightPanel) return;
    const target = panelButtons[rightPanel];
    setRightPanel(null);
    requestAnimationFrame(() => target.current?.focus({preventScroll: true}));
  }

  useEffect(()=>{
    if(rightPanel!=='tasks')return;
    const outside=(event:PointerEvent)=>{
      if(event.button!==0)return;
      const target=event.target;
      if(!(target instanceof Element)||target.closest('#tasks-panel,.task-preview,.notification-stack')||panelButtons[rightPanel]?.current?.contains(target))return;
      // Notifications reflow when this panel closes; keep their pointer target stable through click.
      // Preserve the outside target's click and focus; the task trigger handles its own toggle.
      setRightPanel(current=>current===rightPanel?null:current);
    };
    document.addEventListener('pointerdown',outside,true);
    return ()=>document.removeEventListener('pointerdown',outside,true);
  },[rightPanel,workspace.workspace?.projectsRoot,workspace.snapshot?.project.id]);

  useEffect(()=>{
    const undo=(event:globalThis.KeyboardEvent)=>{
      if(event.defaultPrevented||event.isComposing||!((event.ctrlKey||event.metaKey)&&!event.altKey)||!['z','y'].includes(event.key.toLowerCase()))return;
      if(choosing||timelineId||fullscreen||modelsOpen||assetsOpen||skillsOpen||motionLibraryOpen||recycleOpen||deleteTarget||document.querySelector('[data-media-editor]')||!workspace.snapshot||stopped||stopping)return;
      const target=event.target;
      if(target instanceof Element&&target.closest('input,textarea,[contenteditable="true"],.assistant-panel,[role="dialog"]'))return;
      event.preventDefault();const redo=event.key.toLowerCase()==='y'||event.shiftKey;
      if(redo?history.redo.available:history.undo.available)void history.change(redo?'redo':'undo');
    };
    document.addEventListener('keydown',undo);return()=>document.removeEventListener('keydown',undo);
  },[history,workspace.snapshot?.project.id,choosing,timelineId,fullscreen,modelsOpen,assetsOpen,skillsOpen,motionLibraryOpen,recycleOpen,deleteTarget,stopped,stopping]);

  useEffect(()=>setAssetsOpen(false),[workspace.workspace?.projectsRoot,workspace.snapshot?.project.id,workspace.switching,deleteTarget,recycleOpen]);
  useEffect(() => {
    if (!menu) return;
    const target = popover.current;
    (target?.querySelector<HTMLButtonElement>('[role="menuitem"]:not(:disabled)') ?? target)?.focus();
    const outside = (event: PointerEvent) => {
      if (!(event.target instanceof Element) || !event.target.closest(`[data-menu-scope="${menu}"]`)) setMenu(null);
    };
    document.addEventListener('pointerdown', outside);
    return () => document.removeEventListener('pointerdown', outside);
  }, [menu]);
  useEffect(() => {
    const escape = (event: globalThis.KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing) return;
      if(expanding){event.preventDefault();cancelExpansion();return}
      if(deleteTarget||recycleOpen||searchOpen||assetsOpen||skillsOpen||motionLibraryOpen||modelsOpen||timelineId)return;
      if (menu) {
        setMenu(null);
        settingsButton.current?.focus();
      } else if (assistantOpen && (!rightPanel || activePanel.current==='chat')) {
        closeAssistant();
      } else if (rightPanel) {
        closeRightPanel();
      }
    };
    document.addEventListener('keydown', escape);
    return () => document.removeEventListener('keydown', escape);
  }, [menu, rightPanel, assistantOpen,fullscreen,expanding,assetsOpen,skillsOpen,motionLibraryOpen,deleteTarget,recycleOpen,searchOpen,modelsOpen,timelineId]);
  useEffect(()=>setSearchOpen(false),[workspace.workspace?.projectsRoot,workspace.snapshot?.project.id,workspace.switching,stopped,stopping,deleteTarget,recycleOpen]);
  useEffect(() => {if (stopped || stopping) {setMenu(null); setRightPanel(null); setAssistantOpen(false); setAssetsOpen(false);setSkillsOpen(false);setMotionLibrary(null);setMotionSave(null);setModelsOpen(false);}}, [stopped, stopping]);

  function toggleRight(panel: RightPanel) {
    activePanel.current=panel;
    setMenu(null); setRightPanel(current => current === panel ? null : panel);
  }
  async function toggleAssets() {
    if(!workspace.pending&&!await workspaceController.prepareContent())return;
    setMenu(null);setSearchOpen(false);setSkillsOpen(false);setMotionLibrary(null);setMotionSave(null);playback.pauseAll();setAssetsOpen(current=>!current);
  }
  async function locateLibraryNode(ids:string[]){
    if(!await workspaceController.prepareContent())return;
    if(!await revealCanvas())return;
    const pid=workspace.snapshot?.project.id;setAssetsOpen(false);
    requestAnimationFrame(()=>{void canvas.current?.locateMany(ids).then(ok=>{
      if(!ok)notifications.notify({projectId:pid,key:'library-locate',level:'warning',message:'节点当前无法定位，请检查同步或编辑状态。'});
    })});
  }
  async function addLibraryAssets(assets:ProjectAsset[]){
    const state=workspaceController.getState(),pid=state.snapshot?.project.id;
    const sourceProjectId=assets[0]?.projectId;
    if(!pid||!sourceProjectId||assets.some(asset=>asset.projectId!==sourceProjectId))throw new Error('一次只能添加同一来源画布的素材。');
    const items=canvas.current?.planAssets(assets);
    if(!items?.length)throw new Error('画布尚未就绪，请稍后重试。');
    const receipt=await workspaceController.mutateCanvas({contractVersion:1,projectId:pid,operationId:crypto.randomUUID(),
      expectedVersions:[],command:'nodes.add_assets',payload:{...(sourceProjectId!==pid?{sourceProjectId}:{}),items:[items[0],...items.slice(1)]}});
    if(!receipt){const current=workspaceController.getState();throw new Error(current.pending?
      '添加结果待核对，请通过画布顶部提示核对或按原请求重试，不要重复添加。':current.error||'素材未添加，请检查后重试。')}
  }
  async function importSelected(files:File[]){
    if(!files.length||importing.current)return;
    const errors=validateImportFiles(files),pid=workspaceController.getState().snapshot?.project.id;
    if(errors.length){notifications.notify({projectId:pid,key:'file-import-validation',level:'error',message:errors.slice(0,5).join('；')+'。本批次未导入。'});return}
    importing.current=true;const abort=new AbortController();importAbort.current=abort;
    const staged:{file:File;upload:FilesUploadReceipt}[]=[];
    let targetId:string|undefined,committed=false;
    try{
      const receipt=await workspaceController.importFiles(async projectId=>{
        targetId=projectId;setMenu(null);setAssetsOpen(false);setSearchOpen(false);playback.pauseAll();
        const failures:string[]=[];
        for(const [index,file] of files.entries()){
          setImportProgress({done:index,total:files.length});
          try{staged.push({file,upload:await uploadImportFile(projectId,file,abort.signal)})}
          catch(error){if(abort.signal.aborted)throw error;failures.push(`${file.name}：${error instanceof Error?error.message:'文件核验失败'}`)}
        }
        setImportProgress({done:files.length,total:files.length});
        if(failures.length)throw new Error(failures.slice(0,5).join('；')+'。本批次未导入。');
        const layout=canvas.current?.planAssets(staged.map(({upload})=>({id:upload.importToken,kind:upload.kind,fingerprint:upload.fingerprint,metadata:upload.metadata})));
        if(!layout?.length)throw new Error('画布尚未就绪，请稍后重试。');
        const items=staged.map(({file,upload},i)=>({importToken:upload.importToken,name:file.name,position:layout[i].position}));
        return {contractVersion:1,projectId,operationId:crypto.randomUUID(),command:'nodes.import_files',expectedVersions:[],payload:{items:[items[0],...items.slice(1)]}};
      });
      if(!receipt){const state=workspaceController.getState();
        if(state.pending||state.error)return; // The shared workspace notifier owns command failures and uncertain delivery.
        throw new Error('未导入素材，请检查同步或编辑状态后重试。')}
      committed=receipt.outcome==='applied';
    }catch(error){
      if(!abort.signal.aborted)notifications.notify({projectId:targetId??pid,key:'file-import-error',level:'error',message:error instanceof Error?error.message:'素材导入失败。'});
    }finally{
      if(targetId&&!committed&&!workspaceController.getState().pending)await discardImportUploads(targetId,staged.map(item=>item.upload.importToken));
      importing.current=false;importAbort.current=null;if(!abort.signal.aborted)setImportProgress(null);
    }
  }
  useEffect(()=>workspaceController.subscribeReceipts((receipt,command)=>{
    if(command.command==='nodes.add_assets'&&receipt.outcome==='applied'&&receipt.projectId===workspaceController.getState().snapshot?.project.id)
      setAssetsOpen(false);
  }),[workspaceController]);
  const menuItem = (icon: IconName, label: string, reason = '工程管理暂未开放。', testId?: string) =>
    <button type="button" role="menuitem" className="menu-item" disabled title={reason} data-testid={testId}>
      <Icon name={icon}/><span>{label}</span><span className="menu-unavailable">暂未开放</span>
    </button>;
  const projectStatus = stopped || stopping ? '' : importProgress ? `正在导入 ${importProgress.done}/${importProgress.total}` : workspace.historyWorking ? '处理中' : workspace.saving ? '正在保存' : workspace.pending ? '结果待核对' : workspace.intentPending ? '节点与连线待保存' : workspace.layoutPending ? '布局未保存' : workspace.switching ? '正在切换' :
    workspace.errorCode === 'VERSION_CONFLICT' ? '版本存在冲突' : workspace.syncStatus === 'connected' ? '已同步' :
    workspace.snapshot ? '正在同步' : '';

  return <MotionLibraryContext.Provider value={{open:openMotionLibrary,save:saveMotionToLibrary,projectId:workspace.snapshot?.project.id}}><TimelineExportsProvider projectsRoot={workspace.workspace?.projectsRoot??''} controller={workspaceController}><PlaybackContext.Provider value={playback}><MotionOutputsProvider projectsRoot={workspace.workspace?.projectsRoot??''} controller={workspaceController}><DeletedAssetsContext.Provider value={deletedAssets}><div ref={root}
    onPointerDownCapture={event=>activatePanel(event.target)} onFocusCapture={event=>activatePanel(event.target)}
    onDragOverCapture={choosing?event=>event.preventDefault():undefined} onDropCapture={choosing?event=>{event.preventDefault();event.stopPropagation()}:undefined}
    className={`workbench${choosing?' workbench--project-start':''}${timelineId?' workbench--timeline-editing':''}${assistantOpen ? ' workbench--assistant-open' : ''}${fullscreen?' workbench--assistant-fullscreen':''}${assistant.resizing?' workbench--resizing-assistant':''}${assistant.stacked?' workbench--assistant-stacked':''}`}
    style={{'--assistant-width':`${assistant.width}px`,'--assistant-full-top':`${assistant.fullTop}px`} as CSSProperties} data-testid="workbench" data-theme={defaultTheme.id}>
    <CanvasWorkspace key={`${workspace.workspace?.projectsRoot??''}:${workspace.snapshot?.project.id??''}`}
      ref={canvas} onSelectionChange={publishCanvasSelection} onOpenTimeline={id=>void openTimeline(id)} onOpenMotion={id=>void openTimeline(id)} view={workspace} controller={workspaceController} nodeTypes={nodeTypes}
      root={workspace.workspace?.projectsRoot} projectId={workspace.snapshot?.project.id}
      suspended={choosing||!!timelineId||fullscreen} covered={fullscreen}
      enabled={!!workspace.snapshot&&!choosing&&!workspace.switching&&!stopping&&!stopped&&!deleteTarget&&!recycleOpen&&!assetsOpen&&!skillsOpen&&!motionLibraryOpen&&!timelineId&&!fullscreen}/>
    {choosing&&<ProjectStart disabled={workspace.switching||workspace.saving||stopping||stopped} onChoose={chooseStart} settingsButton={startSettingsButton} onSettings={()=>setModelsOpen(true)}/>}

    <header className="workspace-heading" aria-label="工程与连接状态">
      <span className="brand-mark" title="OpenDirector 本地创作工作台"><img src={logo} alt="OpenDirector" draggable={false}/></span>
      <ProjectMenu view={workspace} controller={workspaceController} disabled={tone !== 'ready' || stopping || stopped} onDelete={setDeleteTarget} onArchive={onArchive}/>
      <div className={`connection connection--${tone}`} role="status" title={status}>
        <i/><span className="connection-text">{status}</span>
      </div>
      {projectStatus && (workspace.pending?<button type="button" className="project-sync-status is-pending pending-status-button" aria-label="查看待核对操作" onClick={showPending}>{projectStatus}</button>:
        <span className="project-sync-status" aria-live="polite">{projectStatus}</span>)}
    </header>

    <nav className="workspace-actions" aria-label="工程工具">
      {fullscreen&&<ToolButton buttonRef={fullAssetsButton} icon="folder" label="素材库" active={assetsOpen} expanded={assetsOpen} controls="material-library"
        disabled={!workspace.snapshot||workspace.switching||workspace.saving||stopping||stopped||!!deleteTarget||recycleOpen} onClick={()=>void toggleAssets()}/>}
      {fullscreen&&<ToolButton buttonRef={fullSkillsButton} icon="book" label="技能库" active={skillsOpen} expanded={skillsOpen} controls="skill-library"
        disabled={!workspace.snapshot||workspace.switching||stopping||stopped} onClick={()=>{playback.pauseAll();setAssetsOpen(false);setMotionLibrary(null);setMotionSave(null);setSkillsOpen(true)}}/>}
      {fullscreen&&<ToolButton buttonRef={fullMotionLibraryButton} icon="motionLibrary" label="动效库" active={!!motionLibrary} expanded={!!motionLibrary} controls="motion-library" disabled={!workspace.snapshot||workspace.switching||stopping||stopped} onClick={()=>openMotionLibrary()}/>}
      <div className="action-group"><ToolButton buttonRef={searchButton} icon="search" label="搜索" active={searchOpen} expanded={searchOpen}
        controls="node-search-panel" disabled={!workspace.snapshot||workspace.switching||stopped||stopping||!!deleteTarget||recycleOpen}
        onClick={()=>{setMenu(null);setSearchOpen(current=>!current)}}/></div>
      <span className="toolbar-divider"/>
      <div className="action-group">
        <ToolButton icon="undo" label="撤销" disabled={choosing||!history.undo.available||!!timelineId||stopping||stopped} reason={history.undo.available?`撤销：${history.undo.summary}`:history.undo.reason} onClick={()=>void history.change('undo')}/>
        <ToolButton icon="redo" label="重做" disabled={choosing||!history.redo.available||!!timelineId||stopping||stopped} reason={history.redo.available?`重做：${history.redo.summary}`:history.redo.reason} onClick={()=>void history.change('redo')}/>
      </div>
      <span className="toolbar-divider"/>
      <ToolButton buttonRef={tasksButton} icon="tasks" label="任务" active={rightPanel === 'tasks'} expanded={rightPanel === 'tasks'} controls="tasks-panel" onClick={() => toggleRight('tasks')}/>
      <div className="settings-control" data-menu-scope="settings">
        <button ref={settingsButton} type="button" className={`tool-button${menu === 'settings' ? ' is-active' : ''}`}
          aria-label="设置" title="设置" aria-haspopup="menu" aria-expanded={menu === 'settings'} aria-controls="settings-menu"
          onClick={() => setMenu(current => current === 'settings' ? null : 'settings')}><Icon name="settings"/></button>
        {menu === 'settings' && <div ref={popover} id="settings-menu" className="menu-popover menu-popover--end" role="menu" aria-label="工作台设置" tabIndex={-1} onKeyDown={menuNavigation}>
          <div className="menu-caption">工作台</div>
          {!nativeRecovery&&<button type="button" className="menu-item" role="menuitem" disabled={stopping || stopped}
            onClick={() => {setMenu(null); onReconnect()}}><Icon name="reconnect"/><span>重新连接</span></button>}
          <button type="button" className="menu-item" role="menuitem" disabled={stopping||stopped} onClick={()=>{setMenu(null);setModelsOpen(true)}}><Icon name="settings"/><span>模型设置</span></button>
          <div className="menu-detail"><Icon name="globe"/><span>语言</span><span>简体中文</span></div>
          <div className="menu-detail"><Icon name="moon"/><span>主题</span><span>{defaultTheme.label}</span></div>
          <button type="button" className="menu-item" role="menuitem" onClick={() => toggleRight('help')}><Icon name="help"/><span>帮助</span></button>
          <button type="button" className="menu-item" role="menuitem" onClick={()=>{setMenu(null);setRecycleOpen(true)}}><Icon name="trash"/><span>回收区</span></button>
          <div className="menu-divider"/>
          <button type="button" className="menu-item menu-item--exit" role="menuitem" disabled={!canExit||workspace.saving}
            onClick={async() => {if(await workspaceController.prepareContent()){setMenu(null); onExit()}}}><Icon name="exit"/><span>退出工作台</span></button>
        </div>}
      </div>
    </nav>

    <nav className="creation-rail floating-surface" aria-label="创作工具" inert={choosing}>
      <div className="creation-tools">{creationNodeTypes(nodeTypes).map(({definition}) => <ToolButton key={definition.kind}
        icon={nodeIcons[definition.kind] ?? 'node'} label={definition.displayName} kind={definition.kind}
        side="right" disabled={!workspace.snapshot||workspace.switching||(workspace.saving||!!workspace.pending)&&!workspace.intentWorking&&!workspace.layoutSaving||stopping||stopped||!!deleteTarget||recycleOpen}
        onClick={()=>canvas.current?.create(definition.kind)}/>)}</div>
      <ToolButton icon="upload" label="导入素材" side="right" disabled={!workspace.snapshot||workspace.switching||workspace.saving||!!workspace.pending||stopping||stopped||!!deleteTarget||recycleOpen||importing.current}
        onClick={()=>{if(importInput.current){importInput.current.value='';importInput.current.click()}}}/>
      <span className="rail-divider"/>
      <ToolButton buttonRef={assetsButton} icon="folder" label="素材库" side="right" active={assetsOpen} expanded={assetsOpen} controls="material-library"
        disabled={!workspace.snapshot||workspace.switching||workspace.saving||stopping||stopped||!!deleteTarget||recycleOpen} onClick={()=>void toggleAssets()}/>
      <ToolButton buttonRef={skillsButton} icon="book" label="技能库" side="right" active={skillsOpen} expanded={skillsOpen} controls="skill-library"
        disabled={!workspace.snapshot||workspace.switching||stopping||stopped} onClick={()=>{playback.pauseAll();setAssetsOpen(false);setMotionLibrary(null);setMotionSave(null);setSkillsOpen(true)}}/>
      <ToolButton buttonRef={motionLibraryButton} icon="motionLibrary" label="动效库" side="right" active={!!motionLibrary} expanded={!!motionLibrary} controls="motion-library" disabled={!workspace.snapshot||workspace.switching||stopping||stopped} onClick={()=>openMotionLibrary()}/>
      <input ref={importInput} type="file" multiple hidden accept={fileImportAccept} aria-label="批量导入素材" onChange={event=>{const files=Array.from(event.target.files??[]);event.target.value='';void importSelected(files)}}/>
    </nav>

    {timelineId?<>{!assistantOpen&&<div className="timeline-chat-entry"><ToolButton buttonRef={chatButton} icon="lightbulb" label="AI 助手" side="top" expanded={assistantOpen} controls="chat-panel" onClick={()=>{setMenu(null);activePanel.current='chat';setAssistantOpen(current=>!current)}}/></div>}</>:<>
    <button ref={chatButton} type="button" className="chat-trigger"
      aria-label="与 AI 对话" aria-expanded={assistantOpen} aria-controls="chat-panel" onClick={() => {setMenu(null);activePanel.current='chat';setAssistantOpen(current=>!current)}}>
      <Icon name="lightbulb"/><span className="chat-label">与 AI 对话</span>
    </button>
    </>}

    {motionLibrary&&workspace.snapshot&&<MotionLibrary key={`motion-library:${modeScope}`} projectId={workspace.snapshot.project.id} initialItem={motionLibrary.item} onClose={closeMotionLibrary} onAdd={addMotionFromLibrary} onSelect={motionLibrary.select?item=>{const select=motionLibrary.select;closeMotionLibrary();select?.(item)}:undefined}/>}
    {motionSave&&workspace.snapshot&&<MotionLibrarySave key={`motion-library-save:${motionSave.nodeId}`} nodeId={motionSave.nodeId} view={workspace} controller={workspaceController} prepare={motionSave.prepare} onClose={closeMotionLibrary} onSaved={item=>{closeMotionLibrary();notifications.notify({projectId:workspace.snapshot!.project.id,key:'motion-library-saved',level:'success',message:'已保存到我的动效',actions:[{label:'查看',run:()=>openMotionLibrary(undefined,item)}]})}}/>}
    {assetsOpen&&workspace.snapshot&&<MaterialLibrary key={`${workspace.workspace?.projectsRoot}:${workspace.snapshot.project.id}`} view={workspace} controller={workspaceController}
      onClose={()=>{setAssetsOpen(false);requestAnimationFrame(()=>(fullscreen?fullAssetsButton:assetsButton).current?.focus({preventScroll:true}))}} onLocate={locateLibraryNode} onAdd={addLibraryAssets}/>}
    {skillsOpen&&workspace.snapshot&&<SkillLibrary key={modeScope} projectId={workspace.snapshot.project.id}
      onClose={()=>{setSkillsOpen(false);requestAnimationFrame(()=>(fullscreen?fullSkillsButton:skillsButton).current?.focus({preventScroll:true}))}}
      onUse={skill=>{setSkillUse({sequence:++skillSequence.current,skill});setSkillsOpen(false);setAssistantOpen(true);activePanel.current='chat'}}/>}
    <AssistantPanel key={`chat:${workspace.workspace?.projectsRoot}:${workspace.snapshot?.project.id}`} open={assistantOpen} onClose={closeAssistant}
      fullscreen={fullscreen} expanding={expanding} onExpand={()=>void expandAssistant()} canvasSelection={canvasSelection}
      resizeHandle={assistant.handle}
      onBeforeSubmit={async()=>!timelineId||!!await timeline.current?.prepareAssistant()}
      view={workspace} onLocate={locateCanvasNode} skillUse={skillUse} onSkills={()=>setSkillsOpen(true)} onTasks={()=>toggleRight('tasks')}
      projectId={workspace.snapshot?.project.id??''} scope={workspace.workspace?.projectsRoot??''} enabled={!stopping&&!stopped&&!workspace.switching&&!!workspace.snapshot} onSettings={()=>setModelsOpen(true)}/>
    {timelineId&&workspace.snapshot&&(workspace.snapshot.nodes.find(n=>n.id===timelineId)?.kind==='motion'?<MotionEditor ref={timeline} preparingExit={expanding} key={timelineId} view={workspace} controller={workspaceController} nodeId={timelineId} onClose={()=>setTimelineId(null)}/>:<TimelineEditor ref={timeline} preparingExit={expanding} key={timelineId} view={workspace} controller={workspaceController} nodeId={timelineId} onClose={()=>setTimelineId(null)}/>)}
    {modelsOpen&&<ModelSettings onClose={()=>{setModelsOpen(false);requestAnimationFrame(()=>(choosing?startSettingsButton:settingsButton).current?.focus())}}/>}
    {rightPanel && <WorkspacePanel key={rightPanel} id={`${rightPanel}-panel`} title={panelTitles[rightPanel]} side="right"
      onClose={closeRightPanel}>
      {rightPanel === 'tasks' && <TaskPanel key={`${workspace.workspace?.projectsRoot}:${workspace.snapshot?.project.id}`} view={workspace} controller={workspaceController} layoutKey={layoutKey}
        onLocate={locateCanvasNode} onHistory={async id=>{
          if(await locateCanvasNode(id))canvas.current?.history(id);
        }}/>}
      {rightPanel === 'help' && <div className="help-content"><div className="help-brand"><img src={logo} alt=""/><strong>OpenDirector</strong></div>
        <p>本地单用户创作工作台</p><p>关闭浏览器页面后，工作台仍会在本机运行。需要结束运行时，请在设置中选择“退出工作台”。</p>
        <p>使用左侧工具、双击画布或右键添加四类基础节点。拖框或按住 Shift 多选；双击标题重命名；选中后可调整大小、分组、锁定和删除。</p>
        <p>锁定只限制内容修改和删除，仍可移动与调整布局。正文编辑、素材导入、参考连线和 AI 助手将逐步开放。</p></div>}
    </WorkspacePanel>}

    {searchOpen&&workspace.snapshot&&<NodeSearch key={`${workspace.workspace?.projectsRoot}:${workspace.snapshot.project.id}`}
      view={workspace} nodeTypes={nodeTypes} button={searchButton} layoutKey={`${assetsOpen}:${skillsOpen}:${motionLibraryOpen}:${layoutKey}`}
      onClose={focus=>{setSearchOpen(false);if(focus)requestAnimationFrame(()=>searchButton.current?.focus({preventScroll:true}))}}
      onLocate={locateCanvasNode}/>}
    <NotificationStack layoutKey={`${assetsOpen}:${skillsOpen}:${motionLibraryOpen}:${layoutKey}`}/>
    {deleteTarget&&<DeleteProjectDialog project={deleteTarget} view={workspace} controller={workspaceController}
      onClose={()=>{setDeleteTarget(null);requestAnimationFrame(()=>document.querySelector<HTMLButtonElement>('.project-arrow')?.focus())}}/>}
    {recycleOpen&&<RecycleDialog view={workspace} controller={workspaceController}
      onClose={()=>{setRecycleOpen(false);requestAnimationFrame(()=>settingsButton.current?.focus())}}/>}
  </div></DeletedAssetsContext.Provider></MotionOutputsProvider></PlaybackContext.Provider></TimelineExportsProvider></MotionLibraryContext.Provider>;
}
