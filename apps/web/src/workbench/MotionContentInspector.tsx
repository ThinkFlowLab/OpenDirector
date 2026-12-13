import {useEffect,useImperativeHandle,useRef,useState,type Ref} from 'react';
import type {MotionGetResponse} from '@opendirector/contracts';
import {contentDraft,contentFieldKey,contentOperation,type ContentItem,type ContentDraft} from './motionContentModel';
import type {MotionOperation} from './motionEditorModel';
import type {MotionInspectorHandle} from './MotionLayerInspector';

export function MotionContentInspector({base,layerId,disabled,send,ref}:{base:MotionGetResponse;layerId:string;disabled:boolean;send:(op:MotionOperation,captured?:MotionGetResponse)=>boolean;ref?:Ref<MotionInspectorHandle>}){
  const options=base.content?.items.filter(v=>v.layerId===layerId)??[];
  const [selected,setSelected]=useState(options[0]?.id??'');
  const captured=useRef<{base:MotionGetResponse;item:ContentItem|null}>({base,item:options[0]??null});
  const [draft,setDraft]=useState<ContentDraft>(()=>options[0]?contentDraft(options[0]):{}),[error,setError]=useState('');
  const latest=useRef(draft),accepted=useRef('');latest.current=draft;
  const previous=useRef({fingerprint:base.program?.sourceFingerprint,selected});
  function reset(id=selected){const item=options.find(v=>v.id===id)??options[0]??null;captured.current={base,item};const value=item?contentDraft(item):{};latest.current=value;setDraft(value);accepted.current='';setSelected(item?.id??'');setError('')}
  useEffect(()=>{
    if(previous.current.fingerprint===base.program?.sourceFingerprint&&previous.current.selected===selected)return;
    const before=captured.current.item?JSON.stringify(contentDraft(captured.current.item)):'{}',local=JSON.stringify(latest.current);
    if(local===before||local===accepted.current)reset(selected);
    else setError('内容已从其他入口更新，输入已保留，请核对；按 Esc 读取当前值。');
    previous.current={fingerprint:base.program?.sourceFingerprint,selected};
  },[base.program?.sourceFingerprint,selected]);
  function commit(){
    const original=captured.current,{item}=original;if(!item||!original.base.content||!original.base.program)return true;
    const key=JSON.stringify(latest.current);if(key===accepted.current)return true;
    try{
      const operation=contentOperation(original.base.content,item,latest.current,original.base.program.sourceFingerprint);
      if(!operation){setError('');return true}
      if(original.base.program.sourceFingerprint!==base.program?.sourceFingerprint)throw Error('内容已变化，输入已保留；请按 Esc 读取当前值后再修改。');
      if(!send(operation,original.base))throw Error('当前内容尚未保存，请先处理保存状态。');
      accepted.current=key;setError('');return true;
    }catch(e){setError(e instanceof Error?e.message:'内容修改无效。');return false}
  }
  useImperativeHandle(ref,()=>({commit}));
  const item=captured.current.item,stale=!!item&&!options.some(v=>v.id===item.id);
  function edit(key:string,value:string){const next={...latest.current,[key]:value};latest.current=next;setDraft(next);setError('')}
  return <div className="motion-content-inspector" aria-label="内容参数">
    <label className="motion-content-choice">编辑内容<select aria-label="编辑内容" value={selected} disabled={disabled||!options.length} onChange={e=>{if(commit())setSelected(e.target.value)}}>
      {stale&&<option value={item.id}>此前内容 · {item.label}</option>}{options.map(v=><option key={v.id} value={v.id}>{v.label}</option>)}
    </select></label>
    {item?<div className="motion-content-fields">{item.fields.map(field=>{
      const key=contentFieldKey(field),value=draft[key]??String(field.value),common={disabled,
        onFocus:()=>{if(JSON.stringify(latest.current)===JSON.stringify(contentDraft(item)))captured.current={base,item:options.find(v=>v.id===item.id)??item}},
        onBlur:()=>commit(),onKeyDown:(e:React.KeyboardEvent)=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();reset()}if(e.key==='Enter'&&(field.kind!=='text'||e.ctrlKey||e.metaKey)){e.preventDefault();e.stopPropagation();commit()}}};
      return <label key={key} className={`motion-content-field${field.kind==='text'?' is-wide':''}`}>{field.label}
        {field.kind==='choice'?<select aria-label={field.label} {...common} value={value} onChange={e=>edit(key,e.target.value)}>{field.options?.map(v=><option key={String(v.value)} value={String(v.value)}>{v.label}</option>)}</select>:
        field.kind==='boolean'?<input aria-label={field.label} {...common} type="checkbox" checked={value==='true'} onChange={e=>edit(key,String(e.target.checked))}/>:
        field.kind==='text'?<textarea aria-label={field.label} {...common} value={value} rows={2} maxLength={(field.maxLength??1024)*2} onChange={e=>edit(key,e.target.value)}/>:
        <input aria-label={field.label} {...common} value={value} type={field.kind==='number'?'number':'text'} step={field.step??'any'} min={field.minimum} max={field.maximum} spellCheck={false} onChange={e=>edit(key,e.target.value)}/>}
      </label>;
    })}</div>:<p>当前图层没有可编辑内容。</p>}
    {error&&<p role="alert" className="timeline-field-error">{error}</p>}
  </div>;
}
