import {useEffect,useImperativeHandle,useRef,useState,type Ref} from 'react';
import type {MotionBundle,MotionGetResponse} from '@opendirector/contracts';
import {MotionContentInspector} from './MotionContentInspector';
import {FRAME,TICKS,validateMotionOperation,type MotionOperation} from './motionEditorModel';
export interface MotionInspectorHandle{commit:()=>boolean}
function values(layer:MotionBundle['scene']['layers'][number]){return {x:String(layer.pose.x),y:String(layer.pose.y),scale:String(layer.pose.scale*100),rotation:String(layer.pose.rotation),start:String(layer.start/TICKS),sourceIn:String(layer.sourceIn/TICKS),sourceOut:String(layer.sourceOut/TICKS)}}
export function MotionLayerInspector({base,bundle,layerId,disabled,send,ref}:{base:MotionGetResponse;bundle:MotionBundle;layerId:string;disabled:boolean;send:(op:MotionOperation,captured?:MotionGetResponse)=>boolean;ref?:Ref<MotionInspectorHandle>}){
  const [mode,setMode]=useState<'transform'|'content'>('transform'),child=useRef<MotionInspectorHandle|null>(null);
  const hasContent=base.content?.items.some(v=>v.layerId===layerId);
  useImperativeHandle(ref,()=>({commit:()=>child.current?.commit()??true}));
  return <>{(hasContent||mode==='content')&&<nav className="motion-inspector-tabs" role="tablist" aria-label="图层编辑方式">{[['transform','位置与时间'],['content','内容']] .map(([key,label])=><button key={key} type="button" role="tab" aria-selected={mode===key} disabled={disabled} onPointerDown={e=>e.preventDefault()} onClick={()=>{if(child.current?.commit()!==false)setMode(key as typeof mode)}}>{label}</button>)}</nav>}
    {mode==='content'?<MotionContentInspector ref={child} base={base} layerId={layerId} disabled={disabled} send={send}/>:<MotionPositionInspector ref={child} bundle={bundle} layerId={layerId} disabled={disabled} send={op=>send(op,base)}/>}
  </>;
}
function MotionPositionInspector({bundle,layerId,disabled,send,ref}:{bundle:MotionBundle;layerId:string;disabled:boolean;send:(op:MotionOperation)=>boolean;ref?:Ref<MotionInspectorHandle>}){
  const layer=bundle.scene.layers.find(l=>l.id===layerId)!,baseline=values(layer);
  const [draft,setDraft]=useState(baseline),[error,setError]=useState('');
  const latest=useRef(draft);latest.current=draft;
  const captured=useRef({bundle,layer,send});
  const previous=useRef(JSON.stringify(baseline)),accepted=useRef(''),input=useRef<HTMLInputElement|null>(null);
  const changed=JSON.stringify(baseline);
  useEffect(()=>{if(changed!==previous.current){const local=JSON.stringify(latest.current);if(local===previous.current||local===accepted.current){latest.current=baseline;setDraft(baseline);accepted.current='';captured.current={bundle,layer,send};setError('')}else setError('图层已从其他入口更新，当前输入已保留，请核对后重试或按 Esc 使用新值。');previous.current=changed}},[changed]);
  function commit(){
    const {bundle:original,layer:originalLayer,send:submit}=captured.current;
    const value=latest.current,key=JSON.stringify(value);if(key===changed||key===accepted.current)return true;
    try{
      const n=Object.fromEntries(Object.entries(value).map(([k,v])=>{if(!v.trim()||!Number.isFinite(Number(v)))throw Error('请输入有效数值。');return [k,Number(v)]})) as Record<keyof typeof value,number>;
      const pose={x:n.x,y:n.y,scale:n.scale/100,rotation:n.rotation};
      const transform=Object.entries(pose).some(([key,value])=>value!==originalLayer.pose[key as keyof typeof pose]);
      const time=['start','sourceIn','sourceOut'].some(k=>value[k as keyof typeof value]!==baseline[k as keyof typeof value]);
      if(transform&&time)throw Error('请先确认变换字段，再修改时间区间。');
      const operation:MotionOperation=transform?{key:'transform',layerId,pose}:{key:'trim',layerId,
        start:Math.round(n.start*TICKS/FRAME)*FRAME,sourceIn:Math.round(n.sourceIn*TICKS/FRAME)*FRAME,sourceOut:Math.round(n.sourceOut*TICKS/FRAME)*FRAME};
      validateMotionOperation(original,operation);
      if(!submit(operation))throw Error('当前修改尚未保存，请先处理保存状态。');
      accepted.current=key;setError('');return true;
    }catch(e){setError(e instanceof Error?e.message:'输入无效。');input.current?.focus({preventScroll:true});return false}
  }
  useImperativeHandle(ref,()=>({commit}));
  const fields=[['x','X（像素）'],['y','Y（像素）'],['scale','等比缩放（%）'],['rotation','旋转（度）'],['sourceIn','源入点（秒）'],['sourceOut','源出点（秒）'],['start','出现时间（秒）']] as const;
  const information=[['名称',layer.label],['所属编组',bundle.scene.layers.find(l=>l.id===layer.parentId)?.label??'分镜'],['ID',layer.id],['类型',bundle.scene.layers.some(l=>l.parentId===layer.id)?'编组':'图层']];
  return <div className="timeline-clip-inspector motion-layer-inspector" aria-label="图层属性"><dl>{information.map(([label,value])=><div key={label}><dt>{label}</dt><dd title={value}>{value}</dd></div>)}</dl>
    {fields.map(([key,label])=><label key={key} className={`motion-inspector-field${key==='start'?' is-wide':''}`}>{label}<input aria-label={label} type="number" step={key==='scale'?1:key==='rotation'?1:'any'} value={draft[key]} disabled={disabled}
      onFocus={e=>{input.current=e.currentTarget;if(JSON.stringify(latest.current)===changed)captured.current={bundle,layer,send}}} onChange={e=>{const next={...latest.current,[key]:e.target.value};latest.current=next;setDraft(next);setError('')}}
      onBlur={()=>commit()} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();e.stopPropagation();commit()}if(e.key==='Escape'){e.preventDefault();e.stopPropagation();latest.current=baseline;setDraft(baseline);accepted.current='';setError('');e.currentTarget.blur()}}}/></label>)}
    <output aria-label="有效时长">有效时长：{((layer.sourceOut-layer.sourceIn)/TICKS).toFixed(3)} 秒</output>{error&&<p role="alert" className="timeline-field-error">{error}</p>}
  </div>;
}
