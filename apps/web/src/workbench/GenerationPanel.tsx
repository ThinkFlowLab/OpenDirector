import {MotionPromptEditor} from './MotionPromptEditor';
import {useEffect,useImperativeHandle,useLayoutEffect,useRef,useState,type RefObject,type CSSProperties} from 'react';
import {createPortal} from 'react-dom';
import type {CanvasReferenceCandidatesResponse,ProjectAsset,ModelsVoicesResponse} from '@opendirector/contracts';
import type {WorkspaceView} from '../client/workspace';
import {modelAction} from '../client/models';
import {useNotifications} from '../notifications/Notifications';
import {audioSchemaKey,audioVoiceLabel} from './audioParameters';
import {readReferenceCandidates} from '../client/references';
import {assetThumbnailUrl} from '../client/local';
import {Icon} from '../ui/Icon';
import {nodeIcons,referenceNodeCategories} from './nodePresentation';
import {PreviewMedia} from './PreviewMedia';
import type {PromptReferenceDisplay} from './PromptEditor';
import {generationPlacement,referencePickerPlacement,promptMention,supportsGenerationConfig,type PromptReferenceInsertion} from './generationModel';
import {referenceMessages} from './referenceModel';
import {assetKey,useAssetDeleted,useDeletedAssets} from './AssetAvailability';
import type {GenerationPanelState} from './useGenerationPanel';
import type {ContentCanvasView} from './useNodeContent';
import type {Bounds} from './viewport';
import {ImageParameterGroup} from './ImageParameterGroup';
import {imageSchemaKey,imageModeLabel,imageRatioLabel,imageOptions} from './imageParameters';
import {videoSchemaKey,videoModeLabel,videoRatioLabel,videoDurations} from './videoParameters';
import {motionSchemaKey,motionDurations,motionStyleChoices} from './motionParameters';
import {MotionStyleTrigger,MotionStyleMenu} from './MotionStylePicker';
import './generation-sections.css';
import './generation.css';
import {cachedQuery} from '../client/queryCache';
import {referenceDependency} from '../client/readDependencies';
import {canvasOverlayClip,canvasPopoverShift} from './canvasOverlay';
import {useCanvasOverlayBounds} from './useCanvasOverlayBounds';

const kinds=referenceNodeCategories.filter(([kind])=>kind!=='timeline');
function assetFor(view:WorkspaceView,id:string):ProjectAsset|undefined{
  const node=view.snapshot?.nodes.find(n=>n.id===id),result=view.snapshot?.resultVersions.find(r=>r.id===node?.currentResultVersionId);
  return view.snapshot?.assets.find(a=>a.id===result?.asset.assetId);
}
function Thumbnail({asset,kind}:{asset?:ProjectAsset;kind:string}){
  const deleted=useAssetDeleted(asset);
  return asset?.kind==='image'&&!deleted?<img src={assetThumbnailUrl(asset.projectId,asset.id)} alt="" draggable={false}/>:<Icon name={nodeIcons[kind]??'node'}/>;
}
type ReferencePickerHandle={confirm:()=>void;navigate:(key:string)=>boolean};
function ReferencePicker({view,targetId,disabled,onSelect,onClose,pickerRef,handleRef,placement,autoFocus,onInputFocus}:{view:WorkspaceView;targetId:string;disabled:boolean;onSelect:(id:string)=>void;onClose:()=>void;autoFocus:boolean;onInputFocus:()=>void;
  pickerRef:RefObject<HTMLElement|null>;handleRef:RefObject<ReferencePickerHandle|null>;placement:ReturnType<typeof referencePickerPlacement>}){
  const [kind,setKind]=useState('all'),[active,setActive]=useState(0);
  const deletedAssets=useDeletedAssets();
  const [value,setValue]=useState<CanvasReferenceCandidatesResponse|null>(null),[error,setError]=useState('');
  const list=useRef<HTMLDivElement>(null),pendingNavigation=useRef<{category:number;move:number}|null>(null);
  const dependency=referenceDependency(view.snapshot!,targetId);
  useEffect(()=>{if(autoFocus)pickerRef.current?.focus({preventScroll:true})},[autoFocus]);
  useEffect(()=>{const abort=new AbortController();setError('');setValue(null);
    void cachedQuery(`reference-candidates:${view.snapshot!.project.id}:${targetId}:${dependency}`,
      ()=>readReferenceCandidates(view.snapshot!.project.id,targetId,'upstream'),abort.signal).then(next=>{
      if(!abort.signal.aborted)setValue(next);
    }).catch(error=>{if(!abort.signal.aborted)setError(error instanceof Error?error.message:'参考候选读取失败。')});return ()=>abort.abort();
  },[dependency,targetId]);
  const target=view.snapshot?.nodes.find(n=>n.id===targetId),specId=target&&'generationSpecId' in target.binding?target.binding.generationSpecId:null;
  const availableKinds=kinds.filter(([id])=>id==='all'||value?.typeCandidates.some(type=>type.kind===id&&type.allowed));
  const allCandidates=(value?.nodeCandidates??[]).flatMap(candidate=>{
    const node=view.snapshot?.nodes.find(n=>n.id===candidate.nodeId&&n.presentation.visible);
    const reference=view.snapshot?.references.find(r=>r.targetSpecId===specId&&r.sourceNodeId===candidate.nodeId&&r.role==='reference');
    if(!node||!candidate.allowed&&candidate.reason!=='REFERENCE_DUPLICATE')return [];
    const asset=assetFor(view,node.id),deleted=!!asset&&deletedAssets.has(assetKey(asset));
    return [{node,reference,ready:candidate.hasCurrentResult,deleted}];
  });
  const candidates=allCandidates.filter(row=>kind==='all'||row.node.kind===kind);
  useLayoutEffect(()=>{
    if(!value)return;
    const pending=pendingNavigation.current;pendingNavigation.current=null;
    if(pending){
      const index=Math.max(0,availableKinds.findIndex(([id])=>id===kind)),length=availableKinds.length;
      const next=availableKinds[((index+pending.category)%length+length)%length][0];
      const count=allCandidates.filter(row=>next==='all'||row.node.kind===next).length;
      setKind(next);setActive(count?((pending.move%count)+count)%count:0);
    }else if(!availableKinds.some(([id])=>id===kind)){setKind('all');setActive(0)}
  },[value,kind]);
  useEffect(()=>setActive(index=>Math.min(index,Math.max(0,candidates.length-1))),[candidates.length]);
  useEffect(()=>{list.current?.querySelector<HTMLElement>('[aria-selected="true"]')?.scrollIntoView({block:'nearest'})},[active,kind,candidates.length]);
  function confirm(){if(!disabled&&!error&&value&&candidates[active])onSelect(candidates[active].node.id)}
  function navigate(key:string){
    if(['ArrowDown','ArrowUp','ArrowLeft','ArrowRight'].includes(key)&&!value){
      const pending=pendingNavigation.current??{category:0,move:0};
      if(key==='ArrowLeft'||key==='ArrowRight'){pending.category+=key==='ArrowRight'?1:-1;pending.move=0}
      else pending.move+=key==='ArrowDown'?1:-1;
      pendingNavigation.current=pending;return true;
    }
    if(key==='ArrowDown'||key==='ArrowUp'){setActive(index=>candidates.length?(index+(key==='ArrowDown'?1:-1)+candidates.length)%candidates.length:0);return true}
    if(key==='ArrowLeft'||key==='ArrowRight'){const index=Math.max(0,availableKinds.findIndex(([id])=>id===kind));setKind(availableKinds[(index+(key==='ArrowRight'?1:-1)+availableKinds.length)%availableKinds.length][0]);setActive(0);return true}
    return false;
  }
  useImperativeHandle(handleRef,()=>({confirm,navigate}));
  return <section ref={pickerRef} className="generation-picker" role="dialog" aria-label="选择生成参考" tabIndex={-1}
    data-canvas-zoom={placement.scale} data-placement={placement.side}
    style={{left:placement.left,top:placement.top,width:placement.width,height:placement.height,transform:`scale(${placement.scale})`} as CSSProperties}
    onWheel={event=>event.stopPropagation()} onPointerDown={event=>event.stopPropagation()} onDoubleClick={event=>event.stopPropagation()}
    onKeyDown={event=>{
    if(event.nativeEvent.isComposing||event.nativeEvent.keyCode===229)return;
    if(event.key==='Escape'){event.preventDefault();event.stopPropagation();onClose()}
    if(!event.altKey&&!event.ctrlKey&&!event.metaKey&&!event.shiftKey&&navigate(event.key)){event.preventDefault();event.stopPropagation();event.currentTarget.focus({preventScroll:true})}
    if(event.key==='Enter'&&event.target===event.currentTarget){event.preventDefault();event.stopPropagation();confirm()}
  }}>
    <header><strong>引用画布节点</strong><button type="button" aria-label="关闭参考选择" onClick={onClose}><Icon name="close"/></button></header>
    <nav aria-label="参考类型">{kinds.map(([id,label])=>{
      const allowed=availableKinds.some(([kind])=>kind===id),reason=value?.typeCandidates.find(type=>type.kind===id)?.reason;
      const title=allowed?undefined:!value?(error?'参考类型读取失败':'正在读取可用参考类型…'):
        reason==='REFERENCE_TYPE_NOT_ALLOWED'?'该节点类型尚未接入生成参考':
        referenceMessages[reason??'']??'该参考类型暂不可用';
      return <button type="button" key={id} aria-pressed={kind===id} disabled={!allowed} title={title} onClick={()=>{setKind(id);setActive(0);if(autoFocus)pickerRef.current?.focus({preventScroll:true});else onInputFocus()}}>{label}</button>;
    })}</nav>
    <div ref={list} className="generation-picker-list" role="listbox" aria-label="可用参考节点">{error?<p role="status">{error}</p>:!value?<p>正在读取…</p>:!candidates.length?<p>{kind==='all'?'暂无可用参考节点':'暂无此类型节点'}</p>:candidates.map(({node,reference,ready,deleted},index)=><button type="button" role="option" key={node.id}
      aria-selected={index===active} disabled={disabled} onMouseMove={()=>setActive(index)} onClick={()=>onSelect(node.id)}>
      <span className="generation-picker-thumb"><Thumbnail kind={node.kind} asset={assetFor(view,node.id)}/></span>
      <span><strong>{node.title}{node.id===targetId?'（自身）':''}</strong><small>{deleted?'素材已删除':!ready?'内容尚未就绪':kinds.find(([id])=>id===node.kind)?.[1]}{reference?' · 已添加，可再次引用':''}</small></span>
    </button>)}</div>
    <footer>↑↓ 选择 · ←→ 分类 · Enter 引用</footer>
  </section>;
}

export function GenerationPanel({state,view,canvas,nodeBounds,enabled,referenceStates}:{state:GenerationPanelState;view:WorkspaceView;canvas:ContentCanvasView;nodeBounds:Bounds;enabled:boolean;
  referenceStates:Map<string,{state:string;label:string}>}){
  const deletedAssets=useDeletedAssets();
  const root=useRef<HTMLDivElement>(null),editor=useRef<HTMLDivElement>(null);
  const picker=useRef<HTMLElement>(null);
  const pickerHandle=useRef<ReferencePickerHandle|null>(null);
  const hoverTimer=useRef<ReturnType<typeof setTimeout>|null>(null);
  const press=useRef<{x:number;y:number;port:boolean}|null>(null);
  const [popover,setPopover]=useState<'references'|'model'|'mode'|'parameters'|'voice'|'style'|null>(null),[hovered,setHovered]=useState<string|null>(null);
  const [referenceFocus,setReferenceFocus]=useState<{nodeId:string;sessionId:number}|null>(null);
  const [pickerMode,setPickerMode]=useState<'button'|'mention'>('button');
  const trigger=useRef<PromptReferenceInsertion|null>(null),dismissed=useRef<string|null>(null);
  const canvasGeometry=useCanvasOverlayBounds(canvas.element);
  const id=state.nodeId!,draft=state.draft,node=view.snapshot?.nodes.find(n=>n.id===id);
  const latest=useRef({state,popover,closePopover});latest.current={state,popover,closePopover};
  const busy=view.saving&&!view.layoutSaving||!!view.pending&&!view.layoutSaving||state.loading||state.submitting||state.referencing;
  const readonly=!enabled||!!node?.locked||!supportsGenerationConfig(node);
  const frozen=readonly||busy||draft?.status==='unknown'||draft?.status==='saving';
  const textNode=node?.kind==='text',audioNode=node?.kind==='audio',motionNode=node?.kind==='motion',generatingNode=textNode||node?.kind==='image'||node?.kind==='video'||audioNode||motionNode;
  const selectedModel=state.catalog?.items.find(m=>m.modelConfigId===(draft?.values.modelBinding?.modelConfigId??state.catalog?.defaultModelConfigId));
  const selectedCapability=selectedModel?.capabilities.find(c=>c.key===(draft?.values.modelBinding?.capabilityKey??selectedModel.capabilities[0]?.key));
  const notifications=useNotifications();
  const [voiceCatalog,setVoiceCatalog]=useState<ModelsVoicesResponse|null>(null),[voiceError,setVoiceError]=useState(''),[voiceRefresh,setVoiceRefresh]=useState(0);
  useEffect(()=>{
    setVoiceCatalog(null);setVoiceError('');
    if(!audioNode||!selectedModel||!selectedCapability)return;
    const abort=new AbortController(),modelId=selectedModel.modelConfigId,modelRevision=selectedModel.modelRevision;
    void modelAction({contractVersion:1,action:'voices',id:modelId},abort.signal).then(value=>{
      if(abort.signal.aborted)return;
      if(value.action!=='voices'||value.modelRevision!==modelRevision)throw Error('音频模型配置已变化，请重新获取音色。');
      setVoiceCatalog(value);
    }).catch(error=>{
      if(abort.signal.aborted)return;
      const message=error instanceof Error?error.message:'系统音色获取失败。';setVoiceError(message);
      notifications.notify({key:'audio-voices',projectId:view.snapshot!.project.id,level:'error',message});
    });return ()=>abort.abort();
  },[audioNode,selectedModel?.modelConfigId,selectedModel?.modelRevision,selectedCapability?.key,voiceRefresh]);
  const voiceAvailable=!audioNode||!!voiceCatalog?.voices.some(row=>row.id===draft?.values.parameters.voice_id);
  const canGenerate=voiceAvailable&&generatingNode&&!frozen&&!!draft&&!['conflict','error'].includes(draft.status)&&!!selectedCapability?.execution.available;
  const specId=node&&'generationSpecId' in node.binding?node.binding.generationSpecId:null;
  const references=(view.snapshot?.references.filter(r=>r.targetSpecId===specId)??[]).sort((a,b)=>a.order-b.order||a.id.localeCompare(b.id));
  const frameReferences=node?.kind==='video'&&draft?.values.parameters.mode==='frames'?references.filter(r=>view.snapshot?.nodes.find(n=>n.id===r.sourceNodeId)?.kind==='image').slice(0,2):[];
  const displays=new Map<string,PromptReferenceDisplay>(references.map(reference=>{
    const source=view.snapshot?.nodes.find(n=>n.id===reference.sourceNodeId),asset=assetFor(view,reference.sourceNodeId);
    const deleted=!!asset&&deletedAssets.has(assetKey(asset));
    return [reference.id,{name:source?.title??'已删除节点',kind:source?.kind??'node',deleted,imageUrl:asset?.kind==='image'&&!deleted?assetThumbnailUrl(asset.projectId,asset.id):undefined}];
  }));
  function closePopover(focus=true){
    const current=draft?promptMention(draft.values.promptParts,draft.caret):null;
    dismissed.current=current||trigger.current?JSON.stringify(current??trigger.current):null;
    trigger.current=null;setPopover(null);
    if(focus)requestAnimationFrame(()=>popover==='style'?root.current?.querySelector<HTMLButtonElement>('.generation-visual-style')?.focus({preventScroll:true}):editor.current?.focus({preventScroll:true}));
  }
  function openButtonPicker(){
    if(popover==='references'&&pickerMode==='button'){closePopover();return}
    closePopover(false);setPickerMode('button');setPopover('references');
  }
  function mention(value:PromptReferenceInsertion|null,fromInput:boolean){
    if(frozen||popover!==null&&popover!=='references'||popover==='references'&&pickerMode==='button')return;
    if(!value){dismissed.current=null;trigger.current=null;if(popover==='references')setPopover(null);return}
    if(fromInput)dismissed.current=null;
    const key=JSON.stringify(value);if(key===dismissed.current)return;
    if(key===JSON.stringify(trigger.current)&&popover==='references')return;
    trigger.current=value;setPickerMode('mention');setPopover('references');
  }
  function select(source:string,fromPicker=false){
    if(fromPicker&&pickerMode==='mention'&&!trigger.current){closePopover();return}
    const intent=fromPicker&&pickerMode==='mention'?trigger.current??undefined:undefined;
    const focus={nodeId:id,sessionId:state.sessionId};
    closePopover(false);
    void state.selectReference(source,intent).then(()=>setReferenceFocus(focus));
  }
  useLayoutEffect(()=>{
    if(!referenceFocus||frozen)return;
    if(referenceFocus.nodeId===id&&referenceFocus.sessionId===state.sessionId)editor.current?.focus({preventScroll:true});
    setReferenceFocus(null);
  },[referenceFocus,frozen,id,state.sessionId]);
  useEffect(()=>{setPopover(null);setHovered(null)},[id]);
  useEffect(()=>()=>{if(hoverTimer.current)clearTimeout(hoverTimer.current)},[]);
  function enterReference(referenceId:string){if(hoverTimer.current)clearTimeout(hoverTimer.current);setHovered(referenceId)}
  function leaveReference(){hoverTimer.current=setTimeout(()=>setHovered(null),150)}
  useEffect(()=>{
    const sessionId=state.sessionId;
    let closeTimer:ReturnType<typeof setTimeout>|null=null;
    const down=(event:PointerEvent)=>{if(event.button===0)press.current={x:event.clientX,y:event.clientY,
      port:event.target instanceof Element&&!!event.target.closest('.node-port')}};
    const outside=(event:MouseEvent)=>{
      if(event.button!==0||!(event.target instanceof Element))return;
      if(press.current&&(press.current.port||Math.hypot(event.clientX-press.current.x,event.clientY-press.current.y)>5))return;
      const target=event.target;
      // The download client clicks a temporary attachment link; that is not an outside user action.
      if(root.current?.contains(target)||picker.current?.contains(target)||target.closest('.node-toolbar,a[download],.node-port,.viewport-controls,.notification-actions,.assistant-resize-handle,.motion-library-picker,.motion-library,.motion-library-save'))return;
      if(target.closest(`[data-node-id="${id}"]`)&&!target.closest('.node-history-trigger'))return;
      const surface=target.closest('.canvas-surface');if(surface?.getAttribute('data-panning')==='true')return;
      if(closeTimer!==null)clearTimeout(closeTimer);
      closeTimer=setTimeout(()=>{closeTimer=null;void latest.current.state.close({nodeId:id,sessionId})},0);
    };
    const key=(event:KeyboardEvent)=>{
      if(event.key!=='Escape'||event.isComposing||event.keyCode===229)return;
      const target=event.target as Element|null;
      // Existing canvas menus own Escape before the panel, which remains open beneath them.
      if(document.querySelector('.canvas-context-menu,.motion-library-picker')||target?.closest('.node-history,.material-library,.node-search,.assistant-resize-handle'))return;
      event.preventDefault();event.stopImmediatePropagation();
      if(latest.current.popover)latest.current.closePopover();
      else if(latest.current.state.expanded)latest.current.state.setExpanded(false);
      else void latest.current.state.close();
    };
    document.addEventListener('pointerdown',down,true);document.addEventListener('click',outside,true);document.addEventListener('keydown',key,true);
    return ()=>{if(closeTimer!==null)clearTimeout(closeTimer);
      document.removeEventListener('pointerdown',down,true);document.removeEventListener('click',outside,true);document.removeEventListener('keydown',key,true)};
  },[id,state.sessionId]);
  const canvasBounds=canvasGeometry.visible;
  const placement=generationPlacement(nodeBounds,canvas.viewport,canvasGeometry.surface,state.expanded,canvasBounds);
  const videoParameters=popover==='parameters'&&node?.kind==='video';
  useLayoutEffect(()=>{
    const popup=root.current?.querySelector<HTMLElement>('.generation-model-popover,.generation-reference-preview');if(!popup)return;
    const adjust=()=>{
      popup.style.translate='none';
      popup.style.maxHeight=`${Math.max(1,(canvasBounds.height-32)/placement.scale)}px`;
      popup.style.maxWidth=`${Math.max(1,(canvasBounds.width-32)/placement.scale)}px`;
      const box=popup.getBoundingClientRect();
      const shift=canvasPopoverShift({x:box.left,y:box.top,width:box.width,height:box.height},canvasBounds);
      popup.style.translate=`${shift.x/placement.scale}px ${shift.y/placement.scale}px`;
    };
    adjust();const observer=new ResizeObserver(adjust);observer.observe(popup);return ()=>observer.disconnect();
  },[popover,hovered,placement.left,placement.top,placement.width,placement.height,placement.scale,
    canvasBounds.x,canvasBounds.y,canvasBounds.width,canvasBounds.height,selectedCapability]);
  const pickerPlacement=referencePickerPlacement({x:placement.left,y:placement.top,width:placement.width*placement.scale,height:placement.height*placement.scale},canvasBounds,placement.scale);
  const hoveredReference=references.find(r=>r.id===hovered),hoveredAsset=hoveredReference?assetFor(view,hoveredReference.sourceNodeId):undefined;
  const status=readonly?node?.locked?'节点已锁定':'当前节点不可修改':busy?'正在保存或核对…':draft?{
    saved:'已保存',dirty:popover?'未保存 · Esc 关闭当前弹层':state.expanded?'未保存 · 点击外部保存，Esc 缩回':'未保存 · 点击外部或按 Esc 保存',saving:'正在保存',conflict:'配置已变化 · 草稿已保留',error:'保存失败 · 草稿已保留',unknown:'结果待核对 · 草稿已保留'}[draft.status]:'';
  return createPortal(<><div ref={root} className={`generation-panel${state.expanded?' is-expanded':''}${videoParameters?' has-video-parameters':''}`} role="dialog" aria-label="节点生成配置"
    data-generation-node={id} data-canvas-zoom={placement.scale} data-status={draft?.status??'loading'} aria-busy={state.loading}
    style={{left:placement.left,top:placement.top,width:placement.width,height:placement.height,transform:`scale(${placement.scale})`,
      clipPath:canvasOverlayClip(placement,canvasBounds),overflow:popover&&popover!=='references'||hoveredAsset&&popover===null?'visible':undefined}}
    onWheel={event=>event.stopPropagation()} onPointerDown={event=>event.stopPropagation()} onDoubleClick={event=>event.stopPropagation()}>
    <header className="generation-panel-top"><div className="generation-references" aria-label="已添加参考">{references.map(reference=>{
      const source=view.snapshot?.nodes.find(n=>n.id===reference.sourceNodeId),asset=assetFor(view,reference.sourceNodeId);
      const referenceState=referenceStates.get(reference.id);
      return <div key={reference.id} className="generation-reference" data-reference={reference.id} data-reference-state={referenceState?.state??'unknown'}
        onMouseEnter={()=>enterReference(reference.id)} onMouseLeave={leaveReference}>
        <button type="button" className="generation-reference-thumb" aria-label={`引用 ${source?.title??'节点'}`} title={referenceState?.label??`${source?.title??'节点'} · ${asset?'跟随当前版本':'内容尚未就绪'}`}
          disabled={frozen} onClick={()=>select(reference.sourceNodeId)}><Thumbnail asset={asset} kind={source?.kind??'node'}/></button>
        {frameReferences.some(r=>r.id===reference.id)&&<span className="generation-reference-role">{frameReferences[0].id===reference.id?'首':'尾'}</span>}
        <span className="generation-reference-state" aria-label={referenceState?.label??'正在核对参考状态'}/>
        <button type="button" className="generation-reference-remove" aria-label={`移除参考 ${source?.title??'节点'}`} disabled={frozen} onClick={()=>void state.removeReference(reference.id)}><Icon name="close"/></button>
      </div>;
    })}<button type="button" className="generation-reference-add" aria-label="添加生成参考" disabled={frozen} onClick={openButtonPicker}><Icon name="plus"/></button></div>
      <div className="generation-panel-controls"><button type="button" aria-label={state.expanded?'缩回生成面板':'放大生成面板'} onClick={()=>state.setExpanded(!state.expanded)}><Icon name={state.expanded?'collapse':'fit'}/></button></div></header>
    <div className="generation-editor-area">{state.error?<p role="status">{state.error}</p>:!draft?<p>正在读取生成配置…</p>:<MotionPromptEditor libraryEnabled={motionNode} nodeId={id} key={id} editorRef={editor} parts={draft.values.promptParts} caret={draft.caret} references={displays} readOnly={frozen} placeholder={audioNode?'输入待朗读正文，输入 @ 添加参考':undefined}
      onChange={(parts,caret)=>state.edit(id,parts,caret)} onCaret={caret=>state.caret(id,caret.start,caret.end)} onMention={mention}
      onConfirmPicker={()=>{if(popover!=='references')return false;pickerHandle.current?.confirm();return true}}
      onNavigatePicker={key=>popover==='references'&&!frozen?(pickerHandle.current?.navigate(key)??false):false}/>}</div>
    <footer className="generation-bottom generation-section-footer">
      <div className="generation-options"><button type="button" aria-label={generatingNode?'生成模型':'生成模型与参数'} className="generation-model" onClick={()=>{if(popover==='model')closePopover();else{closePopover(false);setPopover('model')}}}>
      {draft?.values.modelBinding?.modelId??selectedModel?.modelId??'暂无可用模型'}<Icon name="chevron"/></button>{!generatingNode&&<span className="generation-parameters">{draft?.values.modelBinding?'已保存参数 · 当前模型不可用':'参数待模型接入'}</span>}
        {motionNode&&<button type="button" className="generation-parameter-summary" aria-label="动效参数" aria-expanded={popover==='parameters'} disabled={frozen||!selectedCapability}
          onClick={()=>{const shown=popover==='parameters';closePopover(false);if(!shown)setPopover('parameters')}}>
          {String(draft?.values.parameters.ratio??selectedCapability?.defaults.ratio??'16:9')} · {String(draft?.values.parameters.resolution??selectedCapability?.defaults.resolution??'720p')} · {String(draft?.values.parameters.duration??selectedCapability?.defaults.duration??8)} 秒<Icon name="chevron"/></button>}
        {motionNode&&<MotionStyleTrigger choices={motionStyleChoices(selectedCapability)} value={draft?.values.parameters.visualStyle??selectedCapability?.defaults.visualStyle}
          disabled={frozen||draft?.status==='conflict'} open={popover==='style'} onToggle={()=>{const shown=popover==='style';closePopover(false);if(!shown)setPopover('style')}}/>}
        {node?.kind==='image'&&draft?.values.parameterSchemaKey===imageSchemaKey&&<>
          <button type="button" aria-label="生成方式" aria-expanded={popover==='mode'} disabled={frozen||!selectedCapability}
            onClick={()=>{const shown=popover==='mode';closePopover(false);if(!shown)setPopover('mode')}}>{imageModeLabel(draft.values.parameters.mode)}<Icon name="chevron"/></button>
          <button type="button" className="generation-parameter-summary" aria-label="图片参数" aria-expanded={popover==='parameters'} disabled={frozen||!selectedCapability}
            onClick={()=>{const shown=popover==='parameters';closePopover(false);if(!shown)setPopover('parameters')}}>{imageRatioLabel(draft.values.parameters.aspect_ratio)} · {String(draft.values.parameters.area)}<Icon name="chevron"/></button>
        </>}
        {node?.kind==='video'&&draft?.values.parameterSchemaKey===videoSchemaKey&&<>
          <button type="button" aria-label="生成方式" aria-expanded={popover==='mode'} disabled={frozen||!selectedCapability}
            onClick={()=>{const shown=popover==='mode';closePopover(false);if(!shown)setPopover('mode')}}>{videoModeLabel(draft.values.parameters.mode)}<Icon name="chevron"/></button>
          <button type="button" aria-label="视频参数" aria-expanded={popover==='parameters'} disabled={frozen||!selectedCapability}
            onClick={()=>{const shown=popover==='parameters';closePopover(false);if(!shown)setPopover('parameters')}}>{videoRatioLabel(draft.values.parameters.ratio)} · {String(draft.values.parameters.resolution)} · {String(draft.values.parameters.duration)}s<Icon name="chevron"/></button>
        </>}
        {audioNode&&draft?.values.parameterSchemaKey===audioSchemaKey&&<button type="button" aria-label="音色" aria-expanded={popover==='voice'} disabled={frozen||!selectedCapability}
          onClick={()=>{const shown=popover==='voice';closePopover(false);if(!shown){setVoiceRefresh(n=>n+1);setPopover('voice')}}}>{audioVoiceLabel(draft.values.parameters.voice_id)}<Icon name="chevron"/></button>}
        <div className="generation-submit-controls">
          <div className="generation-save-status" role="status"><span>{status}</span>
            {draft?.status==='conflict'&&<><button type="button" disabled={busy} onClick={()=>void state.resolve()}>保留草稿并更新基线</button><button type="button" disabled={busy} onClick={()=>void state.resolve(true)}>使用已保存配置</button></>}
            {draft?.status==='error'&&<button type="button" disabled={busy||readonly} onClick={()=>void state.save()}>重试保存</button>}
            {draft?.status==='unknown'&&<><button type="button" disabled={view.saving||state.loading} onClick={()=>void state.recover()}>核对原操作</button><button type="button" disabled={view.saving||state.loading} onClick={()=>void state.recover(true)}>按原请求重试</button></>}
          </div>
          <button type="button" className="generation-send" aria-label="生成" disabled={!canGenerate} title={state.submitting?'正在提交生成':motionNode&&!selectedCapability?.execution.available?(selectedCapability?.execution.reason==='MOTION_RENDERER_UNAVAILABLE'?'动效供帧宿主尚未就绪，配置可以保存':'请检查模型连接，配置可以保存'):audioNode&&!voiceAvailable?voiceError?'请重新获取官方音色':!voiceCatalog?'正在获取官方音色':'当前音色不可用，请重新选择':canGenerate?textNode?'生成文本':node?.kind==='video'?'生成视频':audioNode?'生成音频':motionNode?'生成动效':'生成图片':generatingNode?'请选择可用模型并完成配置核对':'生成执行尚未接通'} onClick={()=>void state.generate()}><Icon name="arrowUp"/></button>
        </div>
      </div>
    </footer>
    {popover==='model'&&<section className={`generation-model-popover${generatingNode?' generation-model-popover--text':''}`} aria-label="生成模型选择"><header><strong>{generatingNode?'选择模型':'模型与参数'}</strong><button type="button" aria-label="关闭模型菜单" onClick={()=>closePopover()}><Icon name="close"/></button></header>
      {generatingNode?<div className="generation-model-list" role="menu" onKeyDown={event=>{
        if(!['ArrowDown','ArrowUp','Home','End'].includes(event.key))return;event.preventDefault();
        const items=[...event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="menuitemradio"]:not(:disabled)')];if(!items.length)return;
        const at=items.indexOf(document.activeElement as HTMLButtonElement),next=event.key==='Home'?0:event.key==='End'?items.length-1:(at+(event.key==='ArrowDown'?1:-1)+items.length)%items.length;items[next].focus();
      }}>{state.modelError?<p role="status">{state.modelError}</p>:!state.catalog?<p>正在读取模型…</p>:!state.catalog.items.length?<p>尚未配置模型，请在模型设置中添加服务。</p>:state.catalog.items.map(item=>{
        const usable=item.capabilities.some(c=>c.execution.available||motionNode&&c.kind==='motion');
        return <button type="button" role="menuitemradio" key={item.modelConfigId} aria-checked={selectedModel?.modelConfigId===item.modelConfigId}
          disabled={frozen||!usable} title={!item.hasKey?'请先配置 API Key':!usable?'该模型尚无可用生成能力':undefined}
          onClick={()=>{state.selectModel(item.modelConfigId);closePopover()}}><span>{item.modelId}<small>{item.providerId}{item.modelConfigId===state.catalog?.defaultModelConfigId?' · 默认':''}</small></span>{selectedModel?.modelConfigId===item.modelConfigId&&<Icon name="check"/>}</button>;
      })}<button type="button" role="menuitem" className="generation-model-settings" onClick={()=>{closePopover(false);window.dispatchEvent(new Event('opendirector-open-models'))}}><Icon name="settings"/>模型设置</button>
      {draft?.values.modelBinding&&!selectedCapability&&<><p>已保存模型当前不可用，配置原样保留。</p><pre>{JSON.stringify({model:draft.values.modelBinding,schema:draft.values.parameterSchemaKey,parameters:draft.values.parameters},null,2)}</pre></>}</div>:<><p>当前尚无可用模型目录，生成执行尚未接通。</p>{draft?.values.modelBinding&&<><p>已保存配置将原样保留，编辑提示词不会清空模型参数。</p><pre>{JSON.stringify({model:draft.values.modelBinding,schema:draft.values.parameterSchemaKey,parameters:draft.values.parameters},null,2)}</pre></>}</>}</section>}
    {popover==='voice'&&audioNode&&<section className="generation-model-popover generation-model-popover--text generation-mode-popover" aria-label="音色选择" role="menu" onKeyDown={event=>{
      if(!['ArrowDown','ArrowUp','Home','End'].includes(event.key))return;event.preventDefault();
      const items=[...event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="menuitemradio"]:not(:disabled)')];if(!items.length)return;
      const at=items.indexOf(document.activeElement as HTMLButtonElement),next=event.key==='Home'?0:event.key==='End'?items.length-1:(at+(event.key==='ArrowDown'?1:-1)+items.length)%items.length;items[next].focus();
    }}>
      {voiceError?<><p role="status">{voiceError}</p><button type="button" disabled={frozen} onClick={()=>setVoiceRefresh(n=>n+1)}>重新获取音色</button></>:!voiceCatalog?<p>正在获取官方音色…</p>:!voiceCatalog.voices.length?<p>当前服务未返回首期开放的系统音色。</p>:voiceCatalog.voices.map(voice=><button type="button" key={voice.id} role="menuitemradio" aria-checked={draft?.values.parameters.voice_id===voice.id} disabled={frozen}
        onClick={()=>{state.setParameters({voice_id:voice.id});closePopover()}}>{voice.name}{draft?.values.parameters.voice_id===voice.id&&<Icon name="check"/>}</button>)}
    </section>}
    {popover==='mode'&&selectedCapability&&<section className="generation-model-popover generation-mode-popover" aria-label="选择生成方式">
      {imageOptions(selectedCapability.parameterSchema,'mode').map(mode=><button key={mode} type="button" aria-pressed={draft?.values.parameters.mode===mode} disabled={frozen}
        onClick={()=>{state.setParameters({mode});closePopover()}}>{node?.kind==='video'?videoModeLabel(mode):imageModeLabel(mode)}{draft?.values.parameters.mode===mode&&<Icon name="check"/>}</button>)}
    </section>}
    {popover==='style'&&motionNode&&<MotionStyleMenu choices={motionStyleChoices(selectedCapability)} value={draft?.values.parameters.visualStyle??selectedCapability?.defaults.visualStyle}
      disabled={frozen||draft?.status==='conflict'} onSelect={visualStyle=>{state.setParameters({visualStyle});closePopover()}} onClose={()=>closePopover()}/>}
    {popover==='parameters'&&motionNode&&selectedCapability&&selectedCapability.parameterSchemaKey===motionSchemaKey&&<section className="generation-model-popover generation-image-popover generation-video-popover" aria-label="动效参数选择">
      <ImageParameterGroup label="画面比例" ratios options={imageOptions(selectedCapability.parameterSchema,'ratio')}
        value={draft?.values.parameters.ratio??selectedCapability.defaults.ratio} disabled={frozen} onChange={ratio=>state.setParameters({ratio})}/>
      <ImageParameterGroup label="分辨率" options={imageOptions(selectedCapability.parameterSchema,'resolution')}
        value={draft?.values.parameters.resolution??selectedCapability.defaults.resolution} disabled={frozen} onChange={resolution=>state.setParameters({resolution})}/>
      <ImageParameterGroup label="时长（秒）" options={motionDurations(selectedCapability)}
        value={String(draft?.values.parameters.duration??selectedCapability.defaults.duration)} disabled={frozen}
        onChange={duration=>state.setParameters({duration:Number(duration)})}/>
    </section>}
    {popover==='parameters'&&selectedCapability&&node?.kind==='image'&&<section className="generation-model-popover generation-image-popover" aria-label="图片参数选择">
      <ImageParameterGroup label="画面比例" ratios options={imageOptions(selectedCapability.parameterSchema,'aspect_ratio')} value={draft?.values.parameters.aspect_ratio} disabled={frozen} onChange={aspect_ratio=>state.setParameters({aspect_ratio})}/>
      <ImageParameterGroup label="分辨率" options={imageOptions(selectedCapability.parameterSchema,'area')} value={draft?.values.parameters.area} disabled={frozen} onChange={area=>state.setParameters({area})}/>
    </section>}
    {videoParameters&&selectedCapability&&<section className="generation-model-popover generation-image-popover generation-video-popover" aria-label="视频参数选择">
      <ImageParameterGroup label="画面比例" ratios options={imageOptions(selectedCapability.parameterSchema,'ratio')} value={draft?.values.parameters.ratio} disabled={frozen||imageOptions(selectedCapability.parameterSchema,'ratio').length===1} onChange={ratio=>state.setParameters({ratio})}/>
      <ImageParameterGroup label="分辨率" options={imageOptions(selectedCapability.parameterSchema,'resolution')} value={draft?.values.parameters.resolution} disabled={frozen} onChange={resolution=>state.setParameters({resolution})}/>
      <ImageParameterGroup label="时长（秒）" options={videoDurations(selectedCapability.parameterSchema)} value={String(draft?.values.parameters.duration)} disabled={frozen} onChange={duration=>state.setParameters({duration:Number(duration)})}/>
    </section>}
    {hoveredAsset&&popover===null&&<div className="generation-reference-preview" aria-label="参考当前内容预览" onMouseEnter={()=>{if(hovered)enterReference(hovered)}} onMouseLeave={leaveReference}>
      <PreviewMedia key={hoveredAsset.id} asset={hoveredAsset} id={`generation:${id}:${hoveredAsset.id}`} nodeId={hoveredReference!.sourceNodeId} compact/>
    </div>}
  </div>{popover==='references'&&<ReferencePicker view={view} targetId={id} disabled={frozen} pickerRef={picker} handleRef={pickerHandle} placement={pickerPlacement} autoFocus={pickerMode==='button'} onInputFocus={()=>editor.current?.focus({preventScroll:true})}
    onClose={()=>closePopover()} onSelect={source=>select(source,true)}/>}</>,document.body);
}
