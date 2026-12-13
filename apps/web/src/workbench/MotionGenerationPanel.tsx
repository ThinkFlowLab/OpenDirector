import {MotionPromptEditor} from './MotionPromptEditor';
import {useEffect,useRef,useState} from 'react';
import type {CanvasReferenceCandidatesResponse} from '@opendirector/contracts';
import type {WorkspaceView} from '../client/workspace';
import {readReferenceCandidates} from '../client/references';
import {useSharedGeneration} from './GenerationProvider';
import type {PromptReferenceDisplay} from './PromptEditor';
import {referenceNodeCategories,nodeIcons} from './nodePresentation';
import type {PromptReferenceInsertion} from './generationModel';
import {motionDurations,motionStyleChoices} from './motionParameters';
import {MotionStyleTrigger,MotionStyleMenu} from './MotionStylePicker';
import {ImageParameterGroup} from './ImageParameterGroup';
import {imageOptions} from './imageParameters';
import {Icon} from '../ui/Icon';
import './generation.css';
import './generation-sections.css';

/** Same draft, model catalog, references and submit mechanism as the canvas panel. */
export function MotionGenerationPanel({view,nodeId,disabled}:{view:WorkspaceView;nodeId:string;disabled:boolean}){
  const state=useSharedGeneration(),draft=state.draft,editor=useRef<HTMLDivElement>(null),root=useRef<HTMLDivElement>(null);
  const [picker,setPicker]=useState(false),[popover,setPopover]=useState<'model'|'parameters'|'style'|null>(null),[kind,setKind]=useState('all'),[active,setActive]=useState(0);
  const footer=useRef<HTMLElement>(null);
  const [candidates,setCandidates]=useState<CanvasReferenceCandidatesResponse|null>(null),[pickerError,setPickerError]=useState('');
  const insertion=useRef<PromptReferenceInsertion|null>(null);
  const spec=view.snapshot!.generationSpecs.find(s=>s.ownerNodeId===nodeId);
  const references=view.snapshot!.references.filter(r=>r.targetSpecId===spec?.id);
  const frozen=disabled||state.loading||state.submitting||state.referencing||view.saving||!!view.pending||!!draft&&['conflict','unknown','saving'].includes(draft.status);
  const displays=new Map<string,PromptReferenceDisplay>(references.map(r=>{const source=view.snapshot!.nodes.find(n=>n.id===r.sourceNodeId);return [r.id,{name:source?.title??'节点',kind:source?.kind??'node'}]}));
  const model=state.catalog?.items.find(m=>m.modelConfigId===(draft?.values.modelBinding?.modelConfigId??state.catalog?.defaultModelConfigId));
  const capability=model?.capabilities.find(c=>c.key===(draft?.values.modelBinding?.capabilityKey??model.capabilities[0]?.key));
  const choices=view.snapshot!.nodes.filter(n=>(kind==='all'||n.kind===kind)&&candidates?.nodeCandidates.some(c=>c.nodeId===n.id&&c.allowed));
  const status=draft?{saved:'已保存',dirty:'未保存',saving:'正在保存',conflict:'配置冲突',unknown:'待核对',error:'保存失败'}[draft.status]:'';
  const recovery=draft&&['conflict','unknown','error'].includes(draft.status);
  const busy=state.loading||state.submitting||state.referencing||view.saving||!!view.pending;
  function closePopover(){const trigger=root.current?.querySelector<HTMLButtonElement>('button[aria-expanded=true]');setPopover(null);setPicker(false);trigger?.focus({preventScroll:true})}
  function togglePopover(next:'model'|'parameters'|'style'){setPicker(false);setPopover(shown=>shown===next?null:next)}
  useEffect(()=>{const element=footer.current,panel=root.current;if(!element||!panel)return;
    const update=()=>panel.style.setProperty('--motion-footer-height',`${Math.ceil(element.getBoundingClientRect().height)}px`);
    update();const observer=new ResizeObserver(update);observer.observe(element);return()=>observer.disconnect();
  },[]);
  useEffect(()=>{if(!popover&&!picker)return;
    const outside=(event:globalThis.PointerEvent)=>{
      const panel=root.current,target=event.target as Element;
      if(panel?.querySelector('.generation-model-popover,.motion-reference-picker')?.contains(target)||panel?.contains(target)&&target.closest('button[aria-expanded=true]'))return;
      setPopover(null);setPicker(false);
    };
    document.addEventListener('pointerdown',outside);return()=>document.removeEventListener('pointerdown',outside);
  },[popover,picker]);
  useEffect(()=>{if(!picker)return;const abort=new AbortController();setPickerError('');setCandidates(null);
    void readReferenceCandidates(view.snapshot!.project.id,nodeId,'upstream',abort.signal).then(v=>{if(!abort.signal.aborted)setCandidates(v)}).catch(e=>{if(!abort.signal.aborted)setPickerError(e.message)});
    return()=>abort.abort();
  },[picker,nodeId,view.snapshot!.references.length]);
  useEffect(()=>setActive(0),[kind,choices.length]);
  function choose(id:string){if(frozen)return;void state.selectReference(id,insertion.current??undefined);insertion.current=null;setPicker(false);editor.current?.focus()}
  function confirm(){if(!picker)return false;if(choices[active])choose(choices[active].id);return true}
  return <div ref={root} className="motion-generation-panel" aria-label="动效生成配置" data-status={draft?.status??'loading'}
    onKeyDownCapture={event=>{if(event.key==='Escape'&&(popover||picker)){event.preventDefault();event.stopPropagation();closePopover()}}}
    onKeyDown={event=>{if(event.code==='Space'&&(event.target as Element).closest('button'))event.stopPropagation()}}>
    <div className="motion-generation-references">{references.map(r=><span key={r.id}><Icon name={nodeIcons[displays.get(r.id)?.kind??'node']??'node'}/>{displays.get(r.id)?.name}<button aria-label={`移除参考 ${displays.get(r.id)?.name}`} disabled={frozen} onClick={()=>void state.removeReference(r.id)}><Icon name="close"/></button></span>)}<button className="generation-reference-add" aria-label="添加生成参考" aria-expanded={picker} disabled={frozen} onClick={()=>{insertion.current=null;setPopover(null);setPicker(v=>!v)}}><Icon name="plus"/></button></div>
    <div className="generation-editor-area">{state.error?<p role="alert">{state.error}</p>:draft?<MotionPromptEditor libraryEnabled nodeId={nodeId} label="动效生成提示词" parts={draft.values.promptParts} caret={draft.caret} references={displays} readOnly={frozen} editorRef={editor}
      onChange={(parts,caret)=>state.edit(nodeId,parts,caret)} onCaret={caret=>state.caret(nodeId,caret.start,caret.end)}
      onMention={(mention,fromInput)=>{insertion.current=mention;if(fromInput){setPicker(!!mention);if(mention)setPopover(null)}}} onConfirmPicker={confirm}
      onNavigatePicker={key=>{if(!picker||!['ArrowDown','ArrowUp'].includes(key))return false;setActive(i=>(i+(key==='ArrowDown'?1:-1)+Math.max(1,choices.length))%Math.max(1,choices.length));return true}}/>:<p>正在读取生成配置…</p>}</div>
    {picker&&<section className="motion-reference-picker" aria-label="选择生成参考"><header><strong>引用画布节点</strong><button aria-label="关闭参考选择" onClick={()=>setPicker(false)}><Icon name="close"/></button></header><nav>{referenceNodeCategories.filter(([id])=>id!=='timeline').map(([id,label])=><button key={id} aria-pressed={id===kind} onClick={()=>setKind(id)}>{label}</button>)}</nav>
      {pickerError?<p role="alert">{pickerError}</p>:!candidates?<p>正在读取参考…</p>:choices.map((n,i)=><button key={n.id} className={active===i?'is-active':''} disabled={frozen} onMouseEnter={()=>setActive(i)} onPointerDown={e=>e.preventDefault()} onClick={()=>choose(n.id)}><Icon name={nodeIcons[n.kind]??'node'}/>{n.title}</button>)}
    </section>}
    {recovery&&<section className="motion-generation-recovery" aria-label="生成配置恢复"><p role="alert">{draft.status==='conflict'?'生成配置已变化，草稿已保留':draft.status==='unknown'?'生成配置结果待核对，草稿已保留':'生成配置保存失败，草稿已保留'}</p>
      {draft.status==='error'&&<button disabled={busy||disabled} onClick={()=>void state.save()}>重试保存配置</button>}
      {draft.status==='conflict'&&<><button disabled={busy} onClick={()=>void state.resolve()}>保留配置草稿并更新基线</button><button disabled={busy} onClick={()=>void state.resolve(true)}>使用已保存配置</button></>}
      {draft.status==='unknown'&&<><button disabled={view.saving||state.loading} onClick={()=>void state.recover()}>核对原配置操作</button><button disabled={view.saving||state.loading} onClick={()=>void state.recover(true)}>按原配置请求重试</button></>}
    </section>}
    <footer ref={footer} className="generation-section-footer motion-generation-footer">
      <div className="motion-generation-options"><div className="motion-generation-main-options">
      <button className="generation-model" aria-label="动效生成模型" aria-haspopup="menu" aria-expanded={popover==='model'} title={draft?.values.modelBinding?.modelId??model?.modelId??'选择生成模型'} onClick={()=>togglePopover('model')}><span>{draft?.values.modelBinding?.modelId??model?.modelId??'暂无可用模型'}</span><Icon name="chevron"/></button>
      <button className="generation-parameter-summary" aria-label="动效参数" aria-expanded={popover==='parameters'} disabled={frozen||!capability} onClick={()=>togglePopover('parameters')}>{String(draft?.values.parameters.ratio??capability?.defaults.ratio??'16:9')} · {String(draft?.values.parameters.resolution??capability?.defaults.resolution??'720p')} · {String(draft?.values.parameters.duration??capability?.defaults.duration??8)} 秒<Icon name="chevron"/></button>
      </div><MotionStyleTrigger choices={motionStyleChoices(capability)} value={draft?.values.parameters.visualStyle??capability?.defaults.visualStyle}
        disabled={frozen} open={popover==='style'} onToggle={()=>togglePopover('style')}/></div>
      <small className="generation-save-status" role="status" aria-label="生成配置保存状态" title={`生成配置${status}`}>{status}</small>
      <button className="generation-send" aria-label="生成动效" disabled={frozen||!capability?.execution.available} title={!capability?.execution.available?(capability?.execution.reason==='MOTION_RENDERER_UNAVAILABLE'?'动效供帧宿主尚未就绪，配置可以保存':'请检查模型连接，配置可以保存'):undefined} onClick={()=>void state.generate()}><Icon name="arrowUp"/></button>
    </footer>
    {popover==='style'&&<MotionStyleMenu choices={motionStyleChoices(capability)} value={draft?.values.parameters.visualStyle??capability?.defaults.visualStyle}
      disabled={frozen} onSelect={visualStyle=>{state.setParameters({visualStyle});closePopover()}} onClose={closePopover}/>}
    {popover==='model'&&<section className="generation-model-popover" aria-label="生成模型选择"><header><strong>选择模型</strong><button aria-label="关闭模型菜单" onClick={closePopover}><Icon name="close"/></button></header>
      <div className="generation-model-list" role="menu" onKeyDown={event=>{
        if(!['ArrowDown','ArrowUp','Home','End'].includes(event.key))return;event.preventDefault();
        const items=[...event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="menuitemradio"]:not(:disabled)')];if(!items.length)return;
        const at=items.indexOf(document.activeElement as HTMLButtonElement),next=event.key==='Home'?0:event.key==='End'?items.length-1:(at+(event.key==='ArrowDown'?1:-1)+items.length)%items.length;items[next].focus();
      }}>{state.modelError?<p role="status">{state.modelError}</p>:!state.catalog?<p>正在读取模型…</p>:!state.catalog.items.length?<p>尚未配置模型，请在模型设置中添加服务。</p>:state.catalog.items.map(item=><button role="menuitemradio" key={item.modelConfigId} aria-checked={model?.modelConfigId===item.modelConfigId} disabled={frozen||!item.capabilities.some(c=>c.kind==='motion')}
          onClick={()=>{state.selectModel(item.modelConfigId);closePopover()}}><span>{item.modelId}<small>{item.providerId}{item.modelConfigId===state.catalog?.defaultModelConfigId?' · 默认':''}</small></span>{model?.modelConfigId===item.modelConfigId&&<Icon name="check"/>}</button>)}
        <button role="menuitem" className="generation-model-settings" onClick={()=>{setPopover(null);window.dispatchEvent(new Event('opendirector-open-models'))}}><Icon name="settings"/>模型设置</button>
      </div>
    </section>}
    {popover==='parameters'&&capability&&<section className="generation-model-popover generation-image-popover motion-generation-parameters" aria-label="动效参数选择">
      <ImageParameterGroup label="画面比例" ratios options={imageOptions(capability.parameterSchema,'ratio')} value={draft?.values.parameters.ratio??capability.defaults.ratio} disabled={frozen} onChange={ratio=>state.setParameters({ratio})}/>
      <ImageParameterGroup label="分辨率" options={imageOptions(capability.parameterSchema,'resolution')} value={draft?.values.parameters.resolution??capability.defaults.resolution} disabled={frozen} onChange={resolution=>state.setParameters({resolution})}/>
      <ImageParameterGroup label="时长（秒）" options={motionDurations(capability)} value={String(draft?.values.parameters.duration??capability.defaults.duration)} disabled={frozen} onChange={duration=>state.setParameters({duration:Number(duration)})}/>
    </section>}
  </div>;
}
