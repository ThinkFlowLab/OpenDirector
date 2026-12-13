import {useEffect,useRef,useState,useMemo,useSyncExternalStore,useImperativeHandle,type Ref} from 'react';
import {createPortal} from 'react-dom';
import type {CoreNode,ProjectGroup,ProjectProjectState,ProjectAsset,CommandsAssetNodeInput,CommandsCommand,RuntimeCapabilityCatalog} from '@opendirector/contracts';
import type {WorkspaceView,WorkspaceController} from '../client/workspace';
import {CardContext,canvasNodeTypes,type CanvasView,type CardActions} from './NodeCards';
import {nodeIcons,creationNodeTypes} from './nodePresentation';
import {groupBounds,groupOrigin,worldPosition,groupMembers,movementRoots,version,groupAncestors,nodeBounds,NODE_TITLE_HEIGHT} from './nodeGeometry';
import {InlineTitleEditor} from './InlineTitleEditor';
import {ContentContext,useNodeContent} from './useNodeContent';
import {useSharedGeneration} from './GenerationProvider';
import {TimelineCanvasContext} from './TimelineNode';
import {GenerationPanel} from './GenerationPanel';
import {NodeToolbar} from './NodeToolbar';
import {MediaEditor,useMediaEditor,type MediaTool} from './MediaEditor';
import {assetNodeLayout,type LayoutAsset} from './assetNodeLayout';
import {generationActivities,sameActivity} from './generationActivity';
import {generationSizePreview} from './nodeSizing';
import {Icon} from '../ui/Icon';
import {ConnectedNodeMenu} from './ConnectedNodeMenu';
import {useCanvasMenuPlacement} from './useCanvasMenuPlacement';
import {useCanvasReferences,type ReferenceEdge} from './useCanvasReferences';
import {ReferenceConnectionLine,ReferenceMenuPreview,ReferenceVisualContext,referenceEdgeTypes} from './ReferenceEdges';
import {referenceBodyAt,connectedBounds,type ReferenceBounds} from './referenceGeometry';
import {referenceVersions,referenceMessages,connectionIssue} from './referenceModel';
import type {ConnectedMenu} from '../client/references';
import './nodes.css';
import './node-content.css';
import {Background,BackgroundVariant,ReactFlow,type ReactFlowInstance,applyNodeChanges,SelectionMode,ConnectionMode,
  type Connection,type OnConnectStart,type OnConnectEnd} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import {ToolButton} from '../ui/ToolButton';
import {readProjectView,writeProjectView} from '../client/view';
import {orderCanvasSelection,type CanvasSelection} from './assistantSelection';
import {INITIAL_VIEWPORT,MIN_ZOOM,MAX_ZOOM,loadViewport,saveViewport,viewportKey,zoomAt,fitBounds,
  type Viewport,type Bounds} from './viewport';


const ZOOMS=[10,25,50,75,100,125,150,200,300,400];
const editable=(target:EventTarget|null)=>target instanceof Element&&!!target.closest('input,textarea,select,button,a,[contenteditable="true"],[role="dialog"]');

/** This component is keyed by project. Late events and stored views cannot cross selections. */
export interface CanvasHandle {create:(kind:string)=>void;fit:()=>void;locate:(nodeId:string)=>Promise<boolean>;locateMany:(nodeIds:string[])=>Promise<boolean>;history:(nodeId:string)=>void;planAssets:(assets:LayoutAsset[])=>CommandsAssetNodeInput[]}
interface Props {root?:string;projectId?:string;enabled:boolean;suspended?:boolean;covered?:boolean;view:WorkspaceView;controller:WorkspaceController;
  nodeTypes:RuntimeCapabilityCatalog['nodeTypes'];ref?:Ref<CanvasHandle>;onOpenTimeline?:(id:string)=>void;onOpenMotion?:(id:string)=>void;onSelectionChange?:(selection:CanvasSelection)=>void}
interface Gesture {state:ProjectProjectState;positions:Map<string,{x:number;y:number}>;ids:string[];release?:()=>void}
interface CanvasMenu {x:number;y:number;position:{x:number;y:number};target?:string;referenceId?:string;connection?:ConnectedMenu;fromPort?:boolean;previewKind?:string;baseline:ProjectProjectState;release?:()=>void}
interface ConnectionGesture extends ConnectedMenu {state:ProjectProjectState;departed:boolean;release?:()=>void}
export function CanvasWorkspace({root,projectId,enabled,suspended=false,covered=false,view,controller,nodeTypes,ref,onOpenTimeline,onOpenMotion,onSelectionChange}:Props) {
  const key=root&&projectId?viewportKey(root,projectId):'';
  const [initial]=useState(()=>loadViewport(key));
  const [viewport,setViewport]=useState(initial.viewport);
  const latest=useRef(viewport);
  const surface=useRef<HTMLElement>(null);
  const flow=useRef<ReactFlowInstance<CanvasView,ReferenceEdge>|null>(null);
  const alive=useRef(false);
  const [ready,setReady]=useState(false);
  const [tool,setTool]=useState<'select'|'pan'>('select');
  const [space,setSpace]=useState(false);
  const pan=tool==='pan'||space;
  const dirty=useRef(false);
  const sent=useRef('');
  const writes=useRef(Promise.resolve()),viewWrite=useRef<Viewport|null>(null),viewTimer=useRef<ReturnType<typeof setTimeout>|null>(null);
  const hydrated=useRef(false);
  // Body portals are outside the canvas DOM, so surface visibility/inert cannot suspend them.
  const overlaysVisible=!suspended&&!covered;
  const overlaysVisibleRef=useRef(overlaysVisible);overlaysVisibleRef.current=overlaysVisible;
  const usable=enabled&&overlaysVisible&&ready&&!!projectId;
  const [nodes,setNodes]=useState<CanvasView[]>([]);
  const [timelinePreviewId,setTimelinePreviewId]=useState<string|null>(null);
  const timelineRequest=useRef(0);
  const addedSelection=useRef<{ids:string[];cursor:number}|null>(null),[additionRevision,refreshAddition]=useState(0);
  const gesture=useRef<Gesture|null>(null);
  const authoritative=useRef(view.snapshot);authoritative.current=view.snapshot;
  const [menu,setMenu]=useState<CanvasMenu|null>(null);
  const connectionGesture=useRef<ConnectionGesture|null>(null),connectionEnded=useRef(-Infinity);
  const [connecting,setConnecting]=useState<ConnectedMenu|null>(null);
  const [dropTarget,setDropTarget]=useState<{id:string;valid:boolean}|null>(null);
  const [hoveredNode,setHoveredNode]=useState<string|null>(null);
  const [motionPaused,setMotionPaused]=useState(()=>document.hidden);
  const menuRef=useRef<HTMLDivElement>(null);
  const menuPlacement=useCanvasMenuPlacement(menu,viewport,surface,menuRef);
  const [renameTarget,setRenameTarget]=useState<CoreNode|ProjectGroup|null>(null);
  const generation=useSharedGeneration();
  const content=useNodeContent(view,controller,enabled,{viewport,element:surface},()=>generation.close(),overlaysVisible);
  const mediaEdit=useMediaEditor(view,controller,()=>generation.close(),id=>{void generation.open(id)});
  const retainMedia=useSyncExternalStore(content.playback.subscribe,content.playback.getRetained);
  useEffect(()=>{if(suspended&&surface.current)return content.playback.suspend(surface.current)},[suspended,content.playback]);
  const blocked=(view.saving&&!view.layoutSaving&&!view.historyWorking)||!!view.pending&&!view.layoutSaving||!!renameTarget||content.editing||content.working||!!mediaEdit.context||mediaEdit.loading;
  const mutable=usable&&!blocked&&!view.intentPending&&!view.intentWorking;
  const expressive=usable&&!renameTarget&&!content.editing&&!content.working&&!mediaEdit.context&&!mediaEdit.loading&&
    ((!view.saving&&!view.pending)||!!view.intentWorking||!!view.layoutSaving||!!view.historyWorking);
  const intents=controller.intents;
  const resolve=(id:string)=>intents?.resolve(id)??id;
  const capturedId=(state:ProjectProjectState,id:string)=>state.nodes.some(n=>n.id===resolve(id))?resolve(id):id;
  const canvasState=(state:ProjectProjectState)=>intents?.project(controller.layoutState(state))??controller.layoutState(state);
  const [pendingEdge,setPendingEdge]=useState<string|null>(null);
  const available=creationNodeTypes(nodeTypes);
  const profiles=useMemo(()=>new Map(nodeTypes.map(n=>[n.definition.kind,n.definition])),[nodeTypes]);
  const activityIndex=useMemo(()=>view.snapshot?generationActivities(view.snapshot):null,[view.snapshot?.jobs,view.snapshot?.nodes]);
  const blankSize=generationSizePreview(view.snapshot,generation.draft,generation.catalog,
    profiles.get(generation.draft?.base.node.kind??'')?.sizing?.displayScale??.4);
  const blankSizeKey=blankSize?`${blankSize.id}:${blankSize.width}:${blankSize.height}`:'';
  const labels=useMemo(()=>new Map(nodeTypes.map(n=>[n.definition.kind,n.definition.displayName])),[nodeTypes]);
  const references=useCanvasReferences(view,controller,enabled,profiles);
  const contentRef=useRef(content.actions);contentRef.current=content.actions;
  const contentActions=useMemo(()=>({...content.actions,
    edit:(id:string)=>contentRef.current.edit(id),upload:(id:string)=>contentRef.current.upload(id),
    history:(id:string)=>contentRef.current.history(id),details:(id:string)=>contentRef.current.details(id),motion:(id:string)=>void openMotion(id)}),
    [content.actions.enabled,content.actions.editor?.content,content.actions.historyId,content.actions.workingId,usable,onOpenMotion]);
  const selected=nodes.filter(n=>n.selected);
  const selectedNodes=selected.filter(n=>n.type==='creation');
  const selectedGroups=selected.filter(n=>n.type==='canvasGroup');
  const publishedSelection=useRef({ids:[] as string[],revision:0});
  const savedIds=useMemo(()=>new Set(view.snapshot?.nodes.map(n=>n.id)),[view.snapshot?.nodes]);
  const selectedReferenceIds=selectedNodes.map(n=>resolve(n.id)).filter(id=>savedIds.has(id));
  const referenceSelectionKey=JSON.stringify(selectedReferenceIds);
  useEffect(()=>{
    const previous=publishedSelection.current,ids=orderCanvasSelection(previous.ids,selectedReferenceIds);
    if(ids===previous.ids)return;
    publishedSelection.current={ids,revision:previous.revision+1};
    onSelectionChange?.({scope:`${root??''}:${projectId??''}`,ids,revision:previous.revision+1});
  },[referenceSelectionKey,onSelectionChange,root,projectId]);
  useEffect(()=>{
    if(!usable||selected.length!==1||selected[0].id!==timelinePreviewId)setTimelinePreviewId(null);
  },[usable,selected.map(n=>n.id).join(':'),timelinePreviewId]);
  useEffect(()=>{if(!connecting&&!connectionGesture.current&&generation.nodeId&&(selected.length>1||selectedGroups.length))void generation.close()},
    [selected.map(n=>n.id).join(':')]);
  function plannedBounds(origin:CanvasMenu,kind?:string):ReferenceBounds|null{
    if(!origin.connection)return null;
    const state=canvasState(view.snapshot??origin.baseline),anchor=state.nodes.find(n=>n.id===resolve(origin.connection!.anchorNodeId));
    if(!anchor)return null;
    const bounds={...worldPosition(anchor,state.groups),width:anchor.presentation.width,height:anchor.presentation.height};
    return connectedBounds(bounds,origin.position,kind?profiles.get(kind)?.sizing?.initialSize:undefined,origin.connection.direction,origin.fromPort,
      state.nodes.filter(n=>n.presentation.visible).map(n=>({...worldPosition(n,state.groups),width:n.presentation.width,height:n.presentation.height})));
  }
  const planned=menu?.connection?plannedBounds(menu,menu.previewKind):null;
  const preview=menu?.connection&&planned?{connection:{...menu.connection,anchorNodeId:resolve(menu.connection.anchorNodeId)},bounds:planned}:null;
  const selectedKey=selectedNodes.map(n=>n.id).join(':');
  const selectedIds=useMemo(()=>new Set(selectedNodes.map(n=>n.id)),[selectedKey]);
  const activeHover=nodes.some(n=>n.id===hoveredNode)?hoveredNode:null;
  const displayEdges=useMemo(()=>[...references.edges,...(view.snapshot?intents?.edges(view.snapshot)??[]:[]).filter(e=>!references.edges.some(real=>real.source===e.source&&real.target===e.target)).map(e=>({...e,type:'reference' as const,sourceHandle:'out',targetHandle:'in',selected:pendingEdge===e.id,data:{state:'unknown' as const,label:'连线待保存',bidirectional:false},style:{stroke:'var(--reference-line-color)',strokeWidth:2,strokeDasharray:'6 5'}}))].map(edge=>({...edge,source:nodes.find(n=>resolve(n.id)===edge.source)?.id??edge.source,target:nodes.find(n=>resolve(n.id)===edge.target)?.id??edge.target,selectable:expressive&&!pan,data:{...edge.data!,
    emphasized:!connecting&&!preview&&(activeHover?
      edge.source===activeHover||edge.target===activeHover:selectedIds.has(edge.source)||selectedIds.has(edge.target))}})),
      [references.edges,expressive,pan,!!connecting,!!preview,activeHover,selectedIds,view.intentRevision,view.snapshot,pendingEdge,nodes.map(n=>n.id).join(':')]);
  // Bounds are authoritative pixels. Replacing a snapshot must not clear measurements:
  // unchanged DOM sizes may not trigger ResizeObserver again before the next gesture.
  function project(state:ProjectProjectState,previous:CanvasView[]):CanvasView[]{
    state=canvasState(state);
    if(blankSize)state={...state,nodes:state.nodes.map(n=>n.id===blankSize.id&&!n.currentResultVersionId?
      {...n,presentation:{...n.presentation,width:blankSize.width,height:blankSize.height}}:n)};
    const chosen=new Set(previous.filter(n=>n.selected).map(n=>resolve(n.id)));
    const old=new Map(previous.map(n=>[n.id,n])),results=new Map(state.resultVersions.map(r=>[r.id,r]));
    const assets=new Map(state.assets.map(a=>[a.id,a])),counts=new Map<string,number>();
    for(const result of state.resultVersions)counts.set(result.nodeId,(counts.get(result.nodeId)??0)+1);
    return [...state.groups.map(g=>{const {x,y,width,height}=groupBounds(state,g.id);return {id:g.id,type:'canvasGroup' as const,
      data:old.get(g.id)?.data.record===g?old.get(g.id)!.data as {record:ProjectGroup}:{record:g},position:{x,y},style:{width,height},width,height,measured:{width,height},selected:chosen.has(g.id),zIndex:-10-groupAncestors(state.groups,g.id).length,
      dragHandle:'.group-heading'};}),
      ...state.nodes.filter(n=>n.presentation.visible).map(n=>{
        const {x,y,width,height}=nodeBounds(n,state.groups);
        const result=results.get(n.currentResultVersionId??'');
        const asset=result?assets.get(result.asset.assetId)??null:null;
        const prior=old.get(n.id),versionCount=counts.get(n.id)??0,pending=intents?.status(n.id),activity=activityIndex?.activity.get(n.id),
          generatedResult=n.currentResultVersionId&&activityIndex?.generatedResults.has(n.currentResultVersionId)?n.currentResultVersionId:undefined;
        const data=prior?.type==='creation'&&prior.data.record===n&&prior.data.asset===asset&&prior.data.versionCount===versionCount&&prior.data.pending===pending&&sameActivity(prior.data.activity,activity)&&prior.data.generatedResult===generatedResult?prior.data:
          {record:n,label:labels.get(n.kind)??n.kind,asset,versionCount,sizing:profiles.get(n.kind)?.sizing,referenceTargets:profiles.get(n.kind)?.referenceTargets,pending,activity,generatedResult,generatedSequence:generatedResult?result?.sequence:undefined};
        return {id:n.id,type:'creation' as const,data,
          position:{x,y},width,height,measured:{width,height},style:{width,height},selected:chosen.has(n.id),zIndex:n.presentation.zIndex};
      })];
  }
  useEffect(()=>{if(view.snapshot&&!gesture.current&&!connectionGesture.current)setNodes(previous=>project(view.snapshot!,previous))},[view.snapshot,view.saving,view.layoutRevision,view.intentRevision,blankSizeKey,connecting]);
  useEffect(()=>controller.subscribeReceipts((receipt,command)=>{
    if(['nodes.add_assets','nodes.import_files'].includes(command.command)&&receipt.outcome==='applied'&&receipt.projectId===projectId){
      addedSelection.current={ids:receipt.location?.items?.map(item=>item.nodeId)??[],cursor:receipt.changeCursor};refreshAddition(n=>n+1);
    }
  }),[controller,projectId]);
  useEffect(()=>{
    const addition=addedSelection.current,state=view.snapshot;
    if(!addition||!usable||!state||state.changeCursor<addition.cursor)return;
    const chosen=new Set(addition.ids),projected=project(state,[]),targets=projected.filter(n=>chosen.has(n.id));
    addedSelection.current=null;if(!targets.length)return;
    setNodes(projected.map(n=>({...n,selected:chosen.has(n.id)})));
    const left=Math.min(...targets.map(n=>n.position.x)),top=Math.min(...targets.map(n=>n.position.y));
    const right=Math.max(...targets.map(n=>n.position.x+n.width!)),bottom=Math.max(...targets.map(n=>n.position.y+n.height!));
    const area=region(),v=latest.current;
    if(left*v.zoom+v.x<area.x||top*v.zoom+v.y<area.y||right*v.zoom+v.x>area.x+area.width||bottom*v.zoom+v.y>area.y+area.height)
      apply(fitBounds({x:left,y:top,width:right-left,height:bottom-top},area));
    focusCanvas();
  },[view.snapshot,usable,additionRevision]);
  useEffect(()=>{
    if(renameTarget&&view.snapshot&&!view.snapshot.nodes.some(n=>n.id===renameTarget.id&&n.presentation.visible)&&
      !view.snapshot.groups.some(g=>g.id===renameTarget.id))setRenameTarget(null);
  },[view.snapshot,renameTarget]);
  function restore(){const active=gesture.current;gesture.current=null;if(active)content.playback.end();active?.release?.();if(authoritative.current)setNodes(previous=>project(authoritative.current!,previous))}
  async function mutate(command:CommandsCommand){const receipt=await controller.mutateCanvas(command);return alive.current?receipt:null}
  function common(expectedVersions:CommandsCommand['expectedVersions']=[]){return {contractVersion:1 as const,projectId:projectId!,operationId:crypto.randomUUID(),expectedVersions}}
  function focusCanvas(){requestAnimationFrame(()=>{if(overlaysVisibleRef.current)surface.current?.focus({preventScroll:true})})}
  function dismissTimelinePreview(){timelineRequest.current++;setTimelinePreviewId(null)}
  function selectTimeline(id:string|null){
    references.select(null);setNodes(previous=>previous.map(n=>({...n,selected:n.id===id})));
    if(id===null)focusCanvas();
  }
  async function previewTimeline(id:string){
    const request=++timelineRequest.current;
    selectTimeline(id);await generation.close();
    const selected=flow.current?.getNodes().filter(n=>n.selected)??[];
    if(alive.current&&request===timelineRequest.current&&selected.length===1&&selected[0].id===id){setTimelinePreviewId(id);focusCanvas()}
  }
  async function openTimeline(id:string){
    dismissTimelinePreview();const request=timelineRequest.current;
    if(!usable||content.editing||mediaEdit.context||mediaEdit.loading)return;
    await generation.close();
    const node=controller.getState().snapshot?.nodes.find(n=>n.id===id&&n.kind==='timeline'&&n.presentation.visible);
    if(!alive.current||!overlaysVisibleRef.current||request!==timelineRequest.current||!node)return;
    selectTimeline(id);onOpenTimeline?.(id);
  }
  async function openMotion(id:string){
    if(!usable||content.editing||mediaEdit.context||mediaEdit.loading)return;
    await generation.close();
    if(!await controller.prepareViewChange())return;
    const node=controller.getState().snapshot?.nodes.find(n=>n.id===id&&n.kind==='motion'&&n.presentation.visible);
    if(!alive.current||!overlaysVisibleRef.current||!node)return;
    content.playback.pauseAll();onOpenMotion?.(id);
  }
  function create(kind:string,position?:{x:number;y:number}){
    if(!expressive||!intents||!flow.current||!available.some(n=>n.definition.kind===kind)||!view.snapshot)return;
    const r=region(),box=surface.current!.getBoundingClientRect();
    const point=position??flow.current.screenToFlowPosition({x:box.left+r.x+r.width/2,y:box.top+r.y+r.height/2});
    const profile=profiles.get(kind)!;
    const visibleCount=canvasState(view.snapshot).nodes.filter(n=>n.presentation.visible).length;
    const size=profile.sizing?.initialSize??{width:300,height:300};
    const room=Math.max(0,Math.min(192,(r.width/latest.current.zoom-size.width)/2,(r.height/latest.current.zoom-size.height-NODE_TITLE_HEIGHT)/2));
    const offset=position?0:Math.min(visibleCount*24,room);
    setMenu(null);
    const id=intents.create({kind:profile.kind,position:{x:point.x-size.width/2+offset,y:point.y-size.height/2+offset},size,
      label:profile.displayName,binding:profile.initialBinding??{role:'empty',generationSpecId:null}},view.snapshot);
    if(id){references.select(null);setNodes(previous=>project(view.snapshot!,previous).map(n=>({...n,selected:n.id===id})));focusCanvas()}
  }
  function createConnected(kind:string){
    const origin=menu;if(!origin?.connection||!expressive||!intents||!view.snapshot)return;
    const bounds=plannedBounds(origin,kind),profile=profiles.get(kind);if(!bounds||!profile)return;
    const id=intents.create({kind:profile.kind,position:{x:bounds.x,y:bounds.y},size:{width:bounds.width,height:bounds.height},
      label:profile.displayName,binding:profile.initialBinding??{role:'empty',generationSpecId:null}},origin.baseline,origin.connection);
    setMenu(null);
    if(id){references.select(null);setNodes(previous=>project(view.snapshot!,previous).map(n=>({...n,selected:n.id===id})));focusCanvas()}
  }
  function connect(connection:Connection,baseline:ProjectProjectState){
    if(connection.sourceHandle!=='out'||connection.targetHandle!=='in'){references.notify(referenceMessages.SAME_PORT);return}
    const source=resolve(connection.source),target=resolve(connection.target),state=canvasState(controller.getState().snapshot??baseline);
    const issue=connectionIssue(state,profiles,source,target);
    if(issue){references.notify(referenceMessages[issue]??issue);return}
    intents?.connect(connection.source,connection.target,baseline);references.select(null);
  }
  function connectedMenu(connection:ConnectedMenu,point:{x:number;y:number},baseline:ProjectProjectState,fromPort=false,release=intents?.retainGesture()){
    if(!flow.current||!alive.current){release?.();return}
    setMenu({x:point.x,y:point.y,
      position:flow.current.screenToFlowPosition(point),connection:{anchorNodeId:connection.anchorNodeId,direction:connection.direction},baseline,fromPort,release});
  }
  async function openPortMenu(id:string,side:'in'|'out',point:{x:number;y:number}){
    dismissTimelinePreview();
    if(performance.now()-connectionEnded.current<180)return;
    const current=controller.getState();
    if(!expressive||pan||!current.snapshot||current.snapshot.project.id!==projectId)return;
    if(current.snapshot.nodes.find(n=>n.id===resolve(id))?.kind==='timeline'&&side==='in'){window.dispatchEvent(new CustomEvent('opendirector-timeline-picker',{detail:id}));return}
    connectedMenu({anchorNodeId:id,direction:side==='in'?'upstream':'downstream'},point,canvasState(current.snapshot),true);
  }
  const startConnection:OnConnectStart=(_event,params)=>{
    if(!expressive||pan||!params.nodeId||!view.snapshot)return;
    dismissTimelinePreview();
    const connection={anchorNodeId:params.nodeId,direction:params.handleType==='target'?'upstream' as const:'downstream' as const};
    const release=intents?.retainGesture();connectionGesture.current?.release?.();
    connectionGesture.current={...connection,state:canvasState(view.snapshot),departed:false,release};setConnecting(connection);setDropTarget(null);setMenu(null);references.select(null);content.playback.begin();
  };
  const endConnection:OnConnectEnd=(event,state)=>{
    const active=connectionGesture.current;connectionGesture.current=null;setConnecting(null);setDropTarget(null);content.playback.end();
    if(!active)return;
    let handedOff=false;
    try{
      connectionEnded.current=performance.now();
      if(state.isValid)return;
      const pointer='changedTouches' in event?event.changedTouches[0]:event;if(!pointer)return;
      const body=referenceBodyAt({x:pointer.clientX,y:pointer.clientY});
      if(body){
        if(body===active.anchorNodeId&&!active.departed)return;
        const source=active.direction==='upstream'?body:active.anchorNodeId,target=active.direction==='upstream'?active.anchorNodeId:body;
        const reason=connectionIssue(active.state,profiles,capturedId(active.state,source),capturedId(active.state,target));
        if(reason){references.notify(referenceMessages[reason]??reason);return}
        connect({source,target,sourceHandle:'out',targetHandle:'in'},active.state);return;
      }
      const element=document.elementFromPoint(pointer.clientX,pointer.clientY);
      const handle=element?.closest<HTMLElement>('.node-port');
      if(handle||state.toHandle){
        const id=state.toHandle?.nodeId??handle?.dataset.nodeid,side=state.toHandle?.id??handle?.dataset.handleid;
        const fromInput=active.direction==='upstream';
        const reason=side===(fromInput?'in':'out')?'SAME_PORT':id?connectionIssue(active.state,profiles,capturedId(active.state,fromInput?id:active.anchorNodeId),capturedId(active.state,fromInput?active.anchorNodeId:id)):'NOT_FOUND';
        references.notify(referenceMessages[reason??'SAME_PORT']);return;
      }
      if(element?.closest('.react-flow__node'))return;
      if(!element?.classList.contains('react-flow__pane'))return;
      const point={x:pointer.clientX,y:pointer.clientY};
      handedOff=true;
      requestAnimationFrame(()=>connectedMenu(active,point,active.state,false,active.release));
    }finally{if(!handedOff)active.release?.()}
  };
  useEffect(()=>{
    if(!connecting)return;
    const move=(event:MouseEvent)=>{
      const active=connectionGesture.current;if(!active)return;
      const box=document.querySelector<HTMLElement>(`[data-node-id="${active.anchorNodeId}"] .node-card-body`)?.getBoundingClientRect();
      if(box&&(event.clientX<box.left-24||event.clientX>box.right+24||event.clientY<box.top-24||event.clientY>box.bottom+24))active.departed=true;
      const id=referenceBodyAt({x:event.clientX,y:event.clientY});
      const reason=id?connectionIssue(canvasState(controller.getState().snapshot??active.state),profiles,
        active.direction==='upstream'?resolve(id):resolve(active.anchorNodeId),active.direction==='upstream'?resolve(active.anchorNodeId):resolve(id)):null;
      const value=id?{id,valid:!reason&&(id!==active.anchorNodeId||active.departed)}:null;
      setDropTarget(old=>old?.id===value?.id&&old?.valid===value?.valid?old:value);
    };
    const cancel=()=>{connectionGesture.current?.release?.();connectionGesture.current=null;connectionEnded.current=performance.now();setConnecting(null);setDropTarget(null);content.playback.end();document.dispatchEvent(new MouseEvent('mouseup',{bubbles:true}))};
    const escape=(event:KeyboardEvent)=>{if(event.key==='Escape'){event.preventDefault();cancel()}};
    const hidden=()=>{if(document.hidden)cancel()};
    document.addEventListener('mousemove',move);window.addEventListener('keydown',escape);window.addEventListener('blur',cancel);document.addEventListener('visibilitychange',hidden);
    return ()=>{document.removeEventListener('mousemove',move);window.removeEventListener('keydown',escape);window.removeEventListener('blur',cancel);document.removeEventListener('visibilitychange',hidden)};
  },[connecting]);
  useEffect(()=>{const update=()=>setMotionPaused(document.hidden);document.addEventListener('visibilitychange',update);return ()=>document.removeEventListener('visibilitychange',update)},[]);
  async function locate(nodeId:string){
    dismissTimelinePreview();
    if(!await controller.prepareContent()||!alive.current||!usable)return false;
    const current=controller.getState();if(current.snapshot?.project.id!==projectId||current.saving||current.pending)return false;
    const node=current.snapshot.nodes.find(n=>n.id===nodeId);if(!node?.presentation.visible)return false;
    const projected=project(current.snapshot,nodes),target=projected.find(n=>n.id===nodeId);if(!target)return false;
    setNodes(projected.map(n=>({...n,selected:n.id===nodeId})));
    apply(fitBounds({x:target.position.x,y:target.position.y,width:target.width!,height:target.height!},region()));
    focusCanvas();return true;
  }
  async function locateMany(nodeIds:string[]){
    dismissTimelinePreview();
    if(!await controller.prepareContent()||!alive.current||!usable)return false;
    const current=controller.getState();if(current.snapshot?.project.id!==projectId||current.saving||current.pending)return false;
    const chosen=new Set(nodeIds),projected=project(current.snapshot,nodes),targets=projected.filter(n=>chosen.has(n.id)&&n.type==='creation');
    if(!targets.length)return false;
    setNodes(projected.map(n=>({...n,selected:chosen.has(n.id)})));
    const left=Math.min(...targets.map(n=>n.position.x)),top=Math.min(...targets.map(n=>n.position.y));
    const right=Math.max(...targets.map(n=>n.position.x+n.width!)),bottom=Math.max(...targets.map(n=>n.position.y+n.height!));
    const area=region(),v=latest.current;
    if(left*v.zoom+v.x<area.x+24||top*v.zoom+v.y<area.y+24||right*v.zoom+v.x>area.x+area.width-24||bottom*v.zoom+v.y>area.y+area.height-24)
      apply(fitBounds({x:left,y:top,width:right-left,height:bottom-top},area));
    focusCanvas();return true;
  }
  useImperativeHandle(ref,()=>({create:kind=>{void create(kind)},fit,locate,locateMany,
    history:id=>content.actions.history(id),
    planAssets:assets=>{
      if(!ready||!surface.current)return [];
      const state=controller.getState().snapshot;
      return assetNodeLayout(assets,new Map(nodeTypes.map(n=>[n.definition.kind,{...(n.definition.sizing?.initialSize??{width:300,height:300}),scale:n.definition.sizing?.displayScale}])),latest.current,region(),state?.nodes.filter(n=>n.presentation.visible).map(n=>nodeBounds(n,state.groups))??[]);
    }}));
  function begin(ids?:string[]){
    if(!expressive||!authoritative.current)return;
    content.playback.begin();
    const release=intents?.retainGesture();gesture.current?.release?.();
    const state=canvasState(authoritative.current);
    gesture.current={state,positions:new Map(project(authoritative.current,[]).map(n=>[n.id,{...n.position}])),ids:(ids??selected.map(n=>n.id)).map(id=>capturedId(state,id)),release};
  }
  function drag(active:CanvasView){
    const g=gesture.current;if(!g)return;
    const old=g.positions.get(active.id)??g.positions.get(resolve(active.id));if(!old)return;
    const dx=active.position.x-old.x,dy=active.position.y-old.y;
    if(dx||dy)dismissTimelinePreview();
    const roots=movementRoots(g.state,g.ids),followers=new Set<string>();
    for(const group of roots.groups){
      groupMembers(g.state,group.id).forEach(n=>followers.add(n.id));
      g.state.groups.filter(child=>groupAncestors(g.state.groups,child.parentGroupId).includes(group.id)).forEach(child=>followers.add(child.id));
    }
    setNodes(previous=>previous.map(n=>followers.has(n.id)?{...n,position:{x:g.positions.get(n.id)!.x+dx,y:g.positions.get(n.id)!.y+dy}}:n));
  }
  async function endDrag(active:CanvasView){
    const g=gesture.current,old=g&&(g.positions.get(active.id)??g.positions.get(resolve(active.id)));if(!g||!old){restore();return}
    const dx=active.position.x-old.x,dy=active.position.y-old.y;
    if(!dx&&!dy){restore();return}
    const roots=movementRoots(g.state,g.ids);
    const pendingMove=(n:CoreNode)=>n.revision===0||!!intents?.temporary(resolve(n.id));
    const remaining=roots.nodes.filter(n=>!pendingMove(n));
    for(const n of roots.nodes)if(pendingMove(n))intents?.move(resolve(n.id),{x:n.presentation.x+dx,y:n.presentation.y+dy},{x:n.presentation.x,y:n.presentation.y});
    try{controller.enqueueLayout(g.state,{
      nodes:remaining.map(n=>({nodeId:n.id,x:n.presentation.x+dx,y:n.presentation.y+dy})),
      groups:roots.groups.map(n=>({groupId:n.id,x:n.position.x+dx,y:n.position.y+dy}))})}finally{if(alive.current)restore()}
  }
  async function resize(id:string,box:{x:number;y:number;width:number;height:number}){
    const g=gesture.current,node=g?.state.nodes.find(n=>n.id===id);if(!g||!node){restore();return}
    const origin=groupOrigin(g.state.groups,node.presentation.groupId);
    try{controller.enqueueLayout(g.state,{nodes:[{nodeId:id,x:box.x-origin.x,y:box.y+NODE_TITLE_HEIGHT-origin.y,width:box.width,height:box.height-NODE_TITLE_HEIGHT}],groups:[]})}
    finally{if(alive.current)restore()}
  }
  async function groupSelection(){
    if(!mutable||selectedNodes.length<2||!view.snapshot)return;
    const records=selectedNodes.map(n=>n.data.record),points=records.map(n=>worldPosition(n,view.snapshot!.groups));
    const receipt=await mutate({...common(records.map(n=>version(n))),command:'group.create',payload:{title:'分组',parentGroupId:null,
      position:{x:Math.min(...points.map(p=>p.x))-24,y:Math.min(...points.map(p=>p.y))-56-NODE_TITLE_HEIGHT},nodeIds:records.map(n=>n.id)}});
    const id=receipt?.changes.find(c=>c.objectType==='group'&&c.action==='created')?.id;
    if(id)setNodes(previous=>project(controller.getState().snapshot!,previous).map(n=>({...n,selected:n.id===id})));
    focusCanvas();setMenu(null);
  }
  async function ungroup(){
    if(!mutable||selectedGroups.length!==1||!view.snapshot)return;
    const id=selectedGroups[0].id,state=view.snapshot,group=state.groups.find(g=>g.id===id)!;
    const versions=[version(group,'group'),...state.nodes.filter(n=>n.presentation.groupId===id).map(n=>version(n)),
      ...state.groups.filter(g=>g.parentGroupId===id).map(g=>version(g,'group'))];
    await mutate({...common(versions),command:'group.delete',payload:{groupId:id}});setMenu(null);focusCanvas();
  }
  async function lock(){
    if(!mutable||selectedNodes.length!==1)return;
    await generation.close();
    const node=controller.getState().snapshot?.nodes.find(n=>n.id===selectedNodes[0].id);if(!node)return;
    await mutate({...common([version(node)]),command:'node.set_lock',payload:{nodeId:node.id,locked:!node.locked}});setMenu(null);focusCanvas();
  }
  async function remove(){
    if(!mutable||!selectedNodes.length)return;
    dismissTimelinePreview();
    const ids=selectedNodes.map(n=>n.id);setMenu(null);
    await controller.deleteNodes(ids);if(alive.current)focusCanvas();
  }
  function rename(id:string){
    if(!mutable)return;
    dismissTimelinePreview();
    void generation.close().then(()=>{if(!alive.current)return;
      const state=controller.getState().snapshot,record=state?.nodes.find(n=>n.id===id)??state?.groups.find(g=>g.id===id);
      if(record){setRenameTarget(record);setMenu(null)}
    });
  }
  function openMenu(event:{clientX:number;clientY:number;preventDefault:()=>void},target?:string){
    event.preventDefault();if(!expressive||target&&!mutable||!flow.current)return;
    dismissTimelinePreview();
    references.select(null);
    const selection=window.getSelection();
    if(selection?.anchorNode&&(surface.current?.contains(selection.anchorNode)||menuRef.current?.contains(selection.anchorNode)))selection.removeAllRanges();
    if(target)setNodes(previous=>previous.map(n=>({...n,selected:n.id===target||(previous.find(n=>n.id===target)?.selected?!!n.selected:false)})));
    setMenu({x:event.clientX,y:event.clientY,
      position:flow.current.screenToFlowPosition({x:event.clientX,y:event.clientY}),target,baseline:view.snapshot!});
  }
  useEffect(()=>{
    if(!menu||!overlaysVisible)return;
    // Pointer opening must not leave the first action looking selected. Arrow keys enter the item list.
    menuRef.current?.focus({preventScroll:true});
    const close=(event:PointerEvent)=>{if(!menuRef.current?.contains(event.target as globalThis.Node))setMenu(null)};
    const cancel=()=>setMenu(null),hidden=()=>{if(document.hidden)cancel()};
    window.addEventListener('pointerdown',close);window.addEventListener('blur',cancel);document.addEventListener('visibilitychange',hidden);
    return ()=>{window.removeEventListener('pointerdown',close);window.removeEventListener('blur',cancel);document.removeEventListener('visibilitychange',hidden)};
  // Updating the preview kind must not steal keyboard focus back from a menu item.
  },[menu?.x,menu?.y,menu?.target,menu?.referenceId,menu?.connection,menu?.baseline,overlaysVisible]);
  useEffect(()=>()=>menu?.release?.(),[menu?.release]);
  useEffect(()=>{if(!enabled||!overlaysVisible){setMenu(null);restore()}},[enabled,overlaysVisible]);

  function flushView(){
    if(viewTimer.current)clearTimeout(viewTimer.current);
    viewTimer.current=null;
    if(!viewWrite.current)return;
    writes.current=writes.current.then(async()=>{
      while(viewWrite.current){const next=viewWrite.current;viewWrite.current=null;await writeProjectView(projectId!,next)}
    }).catch(()=>{sent.current=''});
  }
  function persist(){
    if(!dirty.current||!projectId)return;
    const value={...latest.current};
    if(initial.writable)saveViewport(key,value);
    const fingerprint=JSON.stringify(value);
    if(sent.current===fingerprint)return;
    sent.current=fingerprint;
    viewWrite.current=value;
    if(viewTimer.current)clearTimeout(viewTimer.current);
    viewTimer.current=setTimeout(flushView,150);
  }
  function moved(value:Viewport){
    if(!alive.current)return;
    latest.current={...value};setViewport(value);
  }
  useEffect(()=>{
    alive.current=true;
    const reset=()=>{setSpace(false);if(gesture.current)restore();
      if(connectionGesture.current){connectionGesture.current.release?.();connectionGesture.current=null;setConnecting(null);setDropTarget(null);content.playback.end()}};
    const release=(event:KeyboardEvent)=>{if(event.code==='Space')reset()};
    const leaving=()=>{persist();flushView()};
    const hidden=()=>{if(document.visibilityState==='hidden'){reset();leaving()}};
    window.addEventListener('keyup',release);window.addEventListener('blur',reset);
    window.addEventListener('pagehide',leaving);document.addEventListener('visibilitychange',hidden);
    return ()=>{
      alive.current=false;leaving();
      gesture.current?.release?.();gesture.current=null;
      connectionGesture.current?.release?.();connectionGesture.current=null;
      window.removeEventListener('keyup',release);window.removeEventListener('blur',reset);
      window.removeEventListener('pagehide',leaving);document.removeEventListener('visibilitychange',hidden);
    };
  },[]);
  useEffect(()=>{if(!enabled)setSpace(false)},[enabled]);
  useEffect(()=>{
    if(!ready||!projectId||initial.found||hydrated.current)return;
    hydrated.current=true;
    void readProjectView(projectId).then(value=>{
      if(!alive.current||dirty.current||!value.viewport)return;
      moved(value.viewport);
      if(initial.writable)saveViewport(key,value.viewport);
      void flow.current?.setViewport(value.viewport,{duration:0});
    }).catch(()=>{});
  },[ready,projectId]);

  function region():Bounds {
    const box=surface.current!.getBoundingClientRect();
    let left=88,right=box.width-22;
    for(const panel of document.querySelectorAll<HTMLElement>('.workspace-panel,.assistant-panel,.node-search')){
      if(panel.inert||panel.getAttribute('aria-hidden')==='true'||getComputedStyle(panel).visibility==='hidden')continue;
      const rect=panel.getBoundingClientRect();
      if(rect.right<=box.left||rect.left>=box.right)continue;
      if(panel.classList.contains('workspace-panel--left'))left=Math.max(left,rect.right-box.left+12);
      else right=Math.min(right,rect.left-box.left-12);
    }
    return {x:left,y:84,width:Math.max(1,right-left),height:Math.max(1,box.height-168)};
  }
  function apply(value:Viewport){
    if(!usable||!flow.current)return;
    dirty.current=true;
    moved(value);persist();void flow.current.setViewport(value,{duration:0});
  }
  async function openMedia(id:string,tool:MediaTool){
    const base=await mediaEdit.open(id,tool);if(!base||!view.snapshot)return;
    content.playback.pauseAll();
    const origin=worldPosition(base.node,view.snapshot.groups),p=base.node.presentation;
    apply(fitBounds({x:origin.x+p.width/2-450,y:origin.y+p.height/2-325,width:900,height:650},region(),20));
  }
  function zoom(zoom:number){
    if(!usable)return;
    const r=region();apply(zoomAt(latest.current,zoom,{x:r.x+r.width/2,y:r.y+r.height/2}));
  }
  function fit(){
    if(!usable||!flow.current)return;
    const nodes=flow.current.getNodes().filter(node=>!node.hidden);
    apply(nodes.length?fitBounds(flow.current.getNodesBounds(nodes),region()):{...INITIAL_VIEWPORT});
  }
  const currentActions:CardActions={enabled:mutable,single:selected.length===1,rename,
        ports:{enabled:expressive&&!pan,target:dropTarget,open:openPortMenu,candidate:(id,side)=>{
          if(!connecting||!view.snapshot)return null;
          if(side!==(connecting.direction==='upstream'?'out':'in'))return false;
          return connectionIssue(canvasState(view.snapshot),profiles,connecting.direction==='upstream'?resolve(id):resolve(connecting.anchorNodeId),
            connecting.direction==='upstream'?resolve(connecting.anchorNodeId):resolve(id))===null;
        }},
        editing:renameTarget?{id:renameTarget.id,editor:<InlineTitleEditor key={renameTarget.id} record={renameTarget} view={view} controller={controller}
          onClose={focus=>{if(alive.current){setRenameTarget(null);if(focus)focusCanvas()}}}/>} :null,
        resizeStart:()=>begin(),resizeEnd:(id,box)=>{void resize(id,box)}};
  const actionRef=useRef(currentActions);actionRef.current=currentActions;
  const cardActions=useMemo<CardActions>(()=>({...currentActions,
    rename:id=>actionRef.current.rename(id),resizeStart:()=>actionRef.current.resizeStart(),
    resizeEnd:(id,box)=>actionRef.current.resizeEnd(id,box),ports:{...currentActions.ports!,
      open:(...args)=>actionRef.current.ports?.open(...args),candidate:(...args)=>actionRef.current.ports?.candidate(...args)??null}}),
    [mutable,expressive,view.intentRevision,pan,selected.length===1,dropTarget,renameTarget,renameTarget?view:null,connecting,connecting?view.snapshot:null]);
  const visualContext=useMemo(()=>({targetId:dropTarget?.id??null,valid:dropTarget?.valid??false}),[dropTarget]);
  return <TimelineCanvasContext.Provider value={{view,controller,enabled:usable,overlaysVisible,canvas:{viewport,element:surface},previewId:timelinePreviewId,select:selectTimeline,dismissPreview:dismissTimelinePreview,focus:focusCanvas,open:id=>void openTimeline(id)}}><ContentContext.Provider value={contentActions}>
    <main ref={surface} className="canvas-surface" aria-label="创作画布" data-testid="workspace-canvas" tabIndex={0}
      inert={suspended} aria-hidden={suspended||undefined} data-suspended={suspended}
      data-change-cursor={view.snapshot?.changeCursor}
      data-tool={tool} data-panning={pan} data-viewport-x={viewport.x} data-viewport-y={viewport.y} data-viewport-zoom={viewport.zoom}
      data-connecting={!!connecting} data-motion-paused={motionPaused||!enabled||suspended||!!mediaEdit.context}
      onPointerDownCapture={event=>{if(!editable(event.target))surface.current?.focus({preventScroll:true})}}
      onKeyDown={event=>{
        if(event.key==='Escape'&&!editable(event.target)){dismissTimelinePreview();setMenu(null);references.select(null);if(gesture.current)restore();setNodes(previous=>previous.map(n=>({...n,selected:false})));return}
        if(usable&&!connecting&&!editable(event.target)&&['Delete','Backspace'].includes(event.key)){
          if(pendingEdge){event.preventDefault();if(!intents?.cancel(pendingEdge))references.notify('该连线已经提交，请先核对结果。');setPendingEdge(null);return}
          if(selectedNodes.some(n=>n.data.pending)){event.preventDefault();for(const n of selectedNodes)if(n.data.pending&&!intents?.cancel(n.id))references.notify('该节点已经提交，请先核对结果。');return}
          if(!mutable)return;event.preventDefault();if(selectedNodes.length)remove();else if(selectedGroups.length===1)void ungroup();else if(references.selected)void references.remove(references.selected);return}
        if(mutable&&!editable(event.target)&&event.key==='F2'&&selected.length===1){event.preventDefault();rename(selected[0].id);return}
        if(usable&&event.code==='Space'&&!editable(event.target)&&!event.ctrlKey&&!event.metaKey&&!event.altKey){
          event.preventDefault();setSpace(true);
        }
      }} onBlur={event=>{if(!event.currentTarget.contains(event.relatedTarget))setSpace(false)}}
      onMouseLeave={()=>setHoveredNode(null)} onAuxClick={event=>{if(event.button===1)event.preventDefault()}}>
      <CardContext.Provider value={cardActions}>
      <ReferenceVisualContext.Provider value={visualContext}>
      <ReactFlow<CanvasView,ReferenceEdge> nodes={nodes} nodeTypes={canvasNodeTypes} edges={displayEdges} edgeTypes={referenceEdgeTypes} defaultViewport={initial.viewport}
        onlyRenderVisibleElements={!content.editing&&!renameTarget&&!retainMedia}
        connectionMode={ConnectionMode.Strict} connectOnClick={false} connectionDragThreshold={6} connectionRadius={24}
        connectionLineComponent={ReferenceConnectionLine} onConnectStart={startConnection} onConnectEnd={endConnection}
        isValidConnection={connection=>connection.sourceHandle==='out'&&connection.targetHandle==='in'&&!!view.snapshot&&connectionIssue(canvasState(view.snapshot),profiles,resolve(connection.source),resolve(connection.target))===null}
        onConnect={connection=>{const active=connectionGesture.current;if(active)connect(connection,active.state)}}
        onEdgesChange={references.onEdgesChange} edgesReconnectable={false} elevateEdgesOnSelect={false}
        onEdgeClick={expressive&&!pan?(_event,edge)=>{const pending=intents?.edges(view.snapshot!).some(e=>e.id===edge.id);setPendingEdge(pending?edge.id:null);references.select(pending?null:edge.id);setNodes(previous=>previous.map(n=>({...n,selected:false})));setMenu(null);focusCanvas()}:undefined}
        onNodeClick={(event,node)=>{references.select(null);setPendingEdge(null);
          if(performance.now()-connectionEnded.current<180)return;
          if(event.shiftKey||event.ctrlKey||event.metaKey){dismissTimelinePreview();void generation.close();return}
          if(node.type!=='creation'||node.data.pending||view.intentPending||view.intentWorking||pan||content.editing||mediaEdit.context||
            event.target instanceof Element&&event.target.closest('button,input,textarea,.node-port,.inline-title-editor'))return;
          if(node.data.record.kind==='timeline'){void previewTimeline(node.id);return}
          dismissTimelinePreview();
          void generation.open(node.id);
        }}
        onNodeMouseEnter={(_event,node)=>{if(node.type==='creation')setHoveredNode(node.id)}}
        onNodeMouseLeave={(_event,node)=>setHoveredNode(old=>old===node.id?null:old)}
        onEdgeContextMenu={(event,edge)=>{event.preventDefault();if(!mutable)return;references.select(edge.id);setNodes(previous=>previous.map(n=>({...n,selected:false})));
          setMenu({x:event.clientX,y:event.clientY,
            position:{x:0,y:0},referenceId:edge.id,baseline:view.snapshot!})}}
        minZoom={Math.min(MIN_ZOOM,viewport.zoom)} maxZoom={MAX_ZOOM} colorMode="dark" proOptions={{hideAttribution:true}}
        panOnDrag={usable?(pan?[0,1]:[1]):false} panActivationKeyCode={null} zoomActivationKeyCode={null}
        zoomOnScroll={usable} zoomOnPinch={usable} zoomOnDoubleClick={false} panOnScroll={false}
        selectionOnDrag={expressive&&!pan} selectionMode={SelectionMode.Partial} selectionKeyCode={null} multiSelectionKeyCode={['Shift','Control','Meta']} deleteKeyCode={null}
        nodeDragThreshold={0} nodesDraggable={expressive&&!pan&&!connecting} nodesConnectable={expressive&&!pan} elementsSelectable={expressive&&!pan}
        onNodesChange={changes=>setNodes(previous=>applyNodeChanges(changes,previous))}
        onNodeDragStart={(_event,node,dragged)=>begin([...new Set([node.id,...dragged.map(n=>n.id)])])}
        onNodeDrag={(_event,node)=>drag(node)} onNodeDragStop={(_event,node)=>{void endDrag(node)}}
        onSelectionDragStart={(_event,dragged)=>begin(dragged.map(n=>n.id))}
        onSelectionDrag={(_event,dragged)=>{if(dragged[0])drag(dragged[0])}}
        onSelectionDragStop={(_event,dragged)=>{if(dragged[0])void endDrag(dragged[0])}}
        onPaneContextMenu={event=>openMenu(event)} onDoubleClick={event=>{
          if(event.target instanceof Element&&event.target.matches('.react-flow__pane'))openMenu(event);
        }}
        onNodeContextMenu={(event,node)=>openMenu(event,node.id)}
        onSelectionContextMenu={(event,selection)=>{if(selection[0])openMenu(event,selection[0].id)}}
        onPaneClick={()=>{dismissTimelinePreview();setMenu(null);references.select(null);setPendingEdge(null)}} disableKeyboardA11y
        onInit={instance=>{flow.current=instance;setReady(true)}}
        onMove={(event,value)=>{if(event)dirty.current=true;moved(value)}} onMoveEnd={(_event,value)=>{moved(value);if(alive.current)persist()}}>
        <Background variant={BackgroundVariant.Dots} gap={22} size={.85} color="#ffffff72" bgColor="#0c0d0f"/>
        {preview&&<ReferenceMenuPreview preview={preview}/>}
      </ReactFlow>
      </ReferenceVisualContext.Provider>
      </CardContext.Provider>
    </main>
    {overlaysVisible&&content.overlays}
    {overlaysVisible&&!mediaEdit.context&&!mediaEdit.loading&&selected.length===1&&selectedNodes[0]&&!selectedNodes[0].data.pending&&selectedNodes[0].data.record.kind!=='timeline'&&!references.selected&&(()=>{
      const selected=selectedNodes[0];
      return <NodeToolbar key={`toolbar:${selected.id}`} node={selected.data.record} asset={selected.data.asset}
        bounds={{...selected.position,width:selected.width??300,height:selected.height??332}}
        canvas={{viewport,element:surface}} content={contentActions} enabled={usable&&!view.intentPending&&!view.intentWorking} onEdit={(which)=>void openMedia(selected.id,which)}/>;
    })()}
    {overlaysVisible&&mediaEdit.context&&<MediaEditor state={mediaEdit} view={view} canvas={{viewport,element:surface}}/>}
    {overlaysVisible&&generation.nodeId&&!mediaEdit.context&&(()=>{const node=nodes.find(n=>n.id===generation.nodeId&&n.type==='creation');return node?
      <GenerationPanel key={`generation:${generation.nodeId}`} state={generation} view={view} canvas={{viewport,element:surface}}
        nodeBounds={{...node.position,width:node.width??300,height:node.height??332}} enabled={enabled}
        referenceStates={new Map(references.edges.map(edge=>[edge.id,{state:edge.data!.state,label:edge.data!.label}]))}/>:null})()}
    {overlaysVisible&&menu&&createPortal(<div ref={menuRef} className="canvas-context-menu" role="menu" tabIndex={-1} aria-label={menu.referenceId?'参考操作菜单':menu.connection?(menu.connection.direction==='upstream'?'添加上游节点':'添加下游节点'):menu.target?'节点操作菜单':'添加节点'}
      data-canvas-zoom={menuPlacement.scale}
      style={{left:menuPlacement.left,top:menuPlacement.top,width:menuPlacement.width,maxHeight:menuPlacement.maxHeight,transform:`scale(${menuPlacement.scale})`}} onKeyDown={event=>{
        event.stopPropagation();if(event.key==='Escape'){event.preventDefault();setMenu(null);focusCanvas()}
        if(['ArrowDown','ArrowUp','Home','End'].includes(event.key)){
          event.preventDefault();const buttons=[...event.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')];
          const i=buttons.indexOf(document.activeElement as HTMLButtonElement),next=event.key==='Home'?0:event.key==='End'?buttons.length-1:
            i===-1?(event.key==='ArrowDown'?0:buttons.length-1):(i+(event.key==='ArrowDown'?1:-1)+buttons.length)%buttons.length;buttons[next]?.focus();
        }
      }}>
      {menu.referenceId?(()=>{const reference=menu.baseline.references.find(r=>r.id===menu.referenceId);
        const timelineEdge=references.edges.find(e=>e.id===menu.referenceId&&e.id.startsWith('timeline:'));
        const disabled=!mutable||(!reference&&!timelineEdge)||!!reference&&references.targetLocked(reference)||!!timelineEdge&&!!menu.baseline.nodes.find(n=>n.id===timelineEdge.target)?.locked;
        return <button role="menuitem" disabled={disabled} onClick={()=>{void references.remove(menu.referenceId!,menu.baseline);setMenu(null);focusCanvas()}}>移除参考</button>;
      })():menu.connection?<ConnectedNodeMenu key={`${menu.connection.anchorNodeId}:${menu.connection.direction}`} projectId={projectId!} connection={{...menu.connection,anchorNodeId:resolve(menu.connection.anchorNodeId)}}
        cursor={menu.baseline.changeCursor} nodeTypes={available} localState={canvasState(view.snapshot??menu.baseline)} disabled={!expressive} onPreview={kind=>setMenu(old=>old?.connection&&old.previewKind!==kind?{...old,previewKind:kind}:old)}
        onCreate={kind=>{void createConnected(kind)}}/>:
      menu.target?<><button role="menuitem" disabled={!usable||!selected.length} onClick={()=>{
        if(flow.current&&selected.length)apply(fitBounds(flow.current.getNodesBounds(selected),region()));setMenu(null);focusCanvas();
      }}>定位选中节点</button><button role="menuitem" disabled={selected.length!==1} onClick={()=>rename(menu.target!)}>重命名</button>
        {selectedNodes.length>0&&<><button role="menuitem" disabled={selectedNodes.length!==1} onClick={()=>void lock()}>{selectedNodes[0].data.record.locked?'解锁内容':'锁定内容'}</button>
          <button role="menuitem" disabled={selectedNodes.length!==1||!!selectedGroups.length||!selectedNodes[0].data.record.currentResultVersionId} onClick={()=>{const target=selectedNodes[0];if(target){content.actions.details(target.id);setMenu(null)}}}>查看版本详情</button>
          <button role="menuitem" disabled={selectedNodes.length<2||!!selectedGroups.length} onClick={()=>void groupSelection()}>将选中节点分组</button>
          <button role="menuitem" disabled={selectedNodes.some(n=>n.data.record.locked)} onClick={remove}>删除选中节点</button></>}
        {selectedGroups.length>0&&<button role="menuitem" disabled={selectedGroups.length!==1} onClick={()=>void ungroup()}>解散分组</button>}</>:
        <><div className="menu-caption">添加节点</div>{available.map(({definition})=><button role="menuitem" key={definition.kind} onClick={()=>void create(definition.kind,menu.position)}><Icon name={nodeIcons[definition.kind]??'node'}/>{definition.displayName}</button>)}</>}
    </div>,document.body)}
    <nav className="viewport-controls floating-surface" aria-label="画布视图">
      <div className="action-group">
        <ToolButton icon="pointer" label="选择工具" active={tool==='select'} disabled={!usable} side="top" onClick={()=>setTool('select')}/>
        <ToolButton icon="hand" label="平移工具" active={tool==='pan'} disabled={!usable} side="top" onClick={()=>setTool('pan')}/>
      </div><span className="toolbar-divider"/>
      <div className="action-group zoom-controls">
        <ToolButton icon="minus" label="缩小" disabled={!usable||viewport.zoom<=MIN_ZOOM} side="top" onClick={()=>zoom(latest.current.zoom/1.2)}/>
        <label className="zoom-value"><span className="visually-hidden">当前缩放比例</span><select aria-label="当前缩放比例"
          disabled={!usable} value={String(Math.round(viewport.zoom*10000)/100)} onChange={event=>zoom(Number(event.target.value)/100)}>
          {!ZOOMS.includes(Math.round(viewport.zoom*10000)/100)&&<option value={String(Math.round(viewport.zoom*10000)/100)}>{Math.round(viewport.zoom*100)}%</option>}
          {ZOOMS.map(percent=><option key={percent} value={percent}>{percent}%</option>)}
        </select></label>
        <ToolButton icon="plus" label="放大" disabled={!usable||viewport.zoom>=MAX_ZOOM} side="top" onClick={()=>zoom(latest.current.zoom*1.2)}/>
        <ToolButton icon="fit" label="适应视图" disabled={!usable} side="top" onClick={fit}/>
      </div>
    </nav>
  </ContentContext.Provider></TimelineCanvasContext.Provider>;
}
