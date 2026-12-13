import {useEffect,useImperativeHandle,useLayoutEffect,useRef,useState,type Ref} from 'react';
import type {CommandsTimelineOperation,ProjectAsset} from '@opendirector/contracts';
import {FRAME,TICKS,type TimelineRow} from './timelineEditorModel';
import {TimelineClipPreview} from './TimelineClipPreview';
import {Icon} from '../ui/Icon';

export interface TimelineInspectorHandle {commit:()=>boolean}
type Submit=(op:CommandsTimelineOperation)=>boolean;
type FieldCommit=()=>boolean;

/** Drafts survive acknowledged revisions; switching panes must validate before unmounting. */
function Field({label,caption,value,disabled,multiline=false,min,step=.1,className,operation,send,fields}:{label:string;caption?:string;value:string;disabled:boolean;multiline?:boolean;min?:number;step?:number;className?:string;operation:(value:string)=>CommandsTimelineOperation;send:Submit;fields:Map<string,FieldCommit>}){
  const [draft,setDraft]=useState(value),[error,setError]=useState('');
  const skipBlur=useRef(false),previous=useRef(value),submitted=useRef<string|null>(null),input=useRef<HTMLInputElement|HTMLTextAreaElement|null>(null);
  useEffect(()=>{const old=previous.current,saved=submitted.current;previous.current=value;submitted.current=null;
    setDraft(current=>current===old||current===saved?value:current);
  },[value]);
  function commit(){
    if(draft===value||draft===submitted.current)return true;
    try{const op=operation(draft);if(!send(op))throw new Error('当前编辑暂时无法保存，请先处理保存状态。');submitted.current=draft;setError('');return true}
    catch(e){setError(e instanceof Error?e.message:'输入内容无效。');input.current?.focus({preventScroll:true});return false}
  }
  useLayoutEffect(()=>{fields.set(label,commit);return()=>{fields.delete(label)}});
  const props={ref:(el:HTMLInputElement|HTMLTextAreaElement|null)=>{input.current=el},'aria-label':label,'aria-invalid':!!error,value:draft,disabled,
    onChange:(e:import('react').ChangeEvent<HTMLInputElement|HTMLTextAreaElement>)=>{setDraft(e.target.value);setError('')},onBlur:()=>{if(skipBlur.current){skipBlur.current=false;return}commit()},
    onKeyDown:(e:import('react').KeyboardEvent)=>{if(e.key==='Escape'&&multiline){e.stopPropagation();skipBlur.current=true;setDraft(value);submitted.current=null;setError('');input.current?.blur()}}};
  return <label className={className}>{caption??label}{multiline?<textarea {...props}/>:<input {...props} type="number" min={min} step={step}/>}{error&&<small role="alert" className="timeline-field-error">{error}</small>}</label>;
}
function number(value:string,min:number,max=Number.MAX_SAFE_INTEGER){
  const n=Number(value);if(!value.trim()||!Number.isFinite(n)||n<min||n>max)throw new Error('请输入有效范围内的数值。');return n;
}
function time(value:string,positive=false){const n=number(value,0);if(positive&&n<=0)throw new Error('时长必须大于零。');const tick=Math.round(n*TICKS/FRAME)*FRAME;if(!Number.isSafeInteger(tick))throw new Error('时间超出有效范围。');return positive?Math.max(FRAME,tick):tick}
export function TimelineClipInspector({row,asset,unavailable,nodeId,trackVolume=1,trackMuted=false,sourceVersion,blocked,send,update,ref}:{row:TimelineRow;asset?:ProjectAsset;unavailable:boolean;nodeId:string;trackVolume?:number;trackMuted?:boolean;sourceVersion?:number;blocked:boolean;send:Submit;update:()=>void;ref?:Ref<TimelineInspectorHandle>}){
  const fields=useRef(new Map<string,FieldCommit>()),clip=row.clip;
  const value={volume:'volume' in clip?clip.volume:1,muted:'muted' in clip?clip.muted:false};
  const [gain,setGain]=useState(value),[gainError,setGainError]=useState('');
  const gainRef=useRef(gain),previousGain=useRef(value),submittedGain=useRef<typeof value|null>(null);
  useEffect(()=>{const old=previousGain.current,saved=submittedGain.current;previousGain.current=value;submittedGain.current=null;
    const draft=gainRef.current;if(draft.volume===old.volume&&draft.muted===old.muted||saved&&draft.volume===saved.volume&&draft.muted===saved.muted){gainRef.current=value;setGain(value)}
  },[value.volume,value.muted]);
  function changeGain(next:typeof gain){gainRef.current=next;setGain(next);setGainError('')}
  function commitGain(){const draft=gainRef.current,saved=submittedGain.current;
    if(draft.volume===value.volume&&draft.muted===value.muted||saved&&draft.volume===saved.volume&&draft.muted===saved.muted)return true;
    if(!send({key:'volume',clipId:row.id,...draft})){setGainError('当前编辑暂时无法保存，请先处理保存状态。');return false}
    submittedGain.current=draft;return true;
  }
  useLayoutEffect(()=>{if(!('volume' in clip))return;fields.current.set('片段音量',commitGain);return()=>{fields.current.delete('片段音量')}});
  function commit(){for(const check of fields.current.values())if(!check())return false;return true}
  useImperativeHandle(ref,()=>({commit}));
  return <div className="timeline-clip-inspector" aria-label="片段属性">
    {row.kind!=='text'&&<TimelineClipPreview key={asset?.id??'missing'} asset={asset} unavailable={unavailable} nodeId={nodeId} clipId={row.id} sourceIn={'sourceIn' in clip?clip.sourceIn:0} sourceOut={'sourceOut' in clip?clip.sourceOut:0} volume={gain.volume*trackVolume} muted={gain.muted||trackMuted}/>}
    {'text' in clip&&<Field label="字幕正文" value={clip.text} multiline disabled={blocked} fields={fields.current} send={send} operation={value=>{
      const text=value.replace(/\r\n?/g,'\n').normalize('NFC');
      if(!text.trim())throw new Error('字幕正文不能为空。');
      if(/[\p{Cc}]/u.test(text.replace(/\n/g,'')))throw new Error('字幕包含不支持的控制字符。');
      if(text.split('\n').length>2)throw new Error('字幕最多显示两行。');
      if([...new Intl.Segmenter(undefined,{granularity:'grapheme'}).segment(text.replace(/\n/g,''))].length>60)throw new Error('单条字幕最多60个字符。');
      return {key:'subtitle.edit',clipId:row.id,text};
    }}/>}
    {['audio','text'].includes(row.kind)&&<Field label="片段开始时间" caption="开始（秒）" value={String(row.start/TICKS)} min={0} disabled={blocked} fields={fields.current} send={send} operation={value=>({key:'move',clipId:row.id,start:time(value)})}/>}
    {['image','text'].includes(row.kind)&&<Field label="片段持续时间" caption="时长（秒）" value={String((row.end-row.start)/TICKS)} min={0} disabled={blocked} fields={fields.current} send={send} operation={value=>({key:'duration',clipId:row.id,duration:time(value,true)})}/>}
    {row.kind==='motion'&&'transform' in clip&&<>
      <dl className="timeline-motion-source"><dt>来源</dt><dd title={clip.source?.title??asset?.name??'动效'}>{clip.source?.title??asset?.name??'动效'}</dd><dt>固定版本</dt><dd title={clip.source?.resultVersionId}>{sourceVersion===undefined?'固定素材':`V${sourceVersion}`}</dd><dt>原分镜时长</dt><dd>{asset&&'duration' in asset.metadata?(asset.metadata.duration.ticks/asset.metadata.duration.ticksPerSecond).toFixed(2):'—'} 秒</dd><dt>有效时长</dt><dd>{((row.end-row.start)/TICKS).toFixed(2)} 秒</dd><dt>结束时间</dt><dd>{(row.end/TICKS).toFixed(2)} 秒</dd></dl>
      <div className="timeline-motion-fields">
        <Field label="动效源入点" caption="源入点（秒）" value={String(clip.sourceIn/TICKS)} min={0} disabled={blocked} fields={fields.current} send={send} operation={v=>{const sourceIn=time(v);if(sourceIn>=clip.sourceOut)throw Error('源入点须小于源出点。');return {key:'trim',clipId:row.id,sourceIn,sourceOut:clip.sourceOut}}}/>
        <Field label="动效源出点" caption="源出点（秒）" value={String(clip.sourceOut/TICKS)} min={0} disabled={blocked} fields={fields.current} send={send} operation={v=>{const sourceOut=time(v,true),end=asset&&'duration' in asset.metadata?asset.metadata.duration.ticks/asset.metadata.duration.ticksPerSecond*TICKS:clip.sourceOut;if(sourceOut<=clip.sourceIn||sourceOut>end)throw Error('源出点须大于源入点且不超出原分镜。');return {key:'trim',clipId:row.id,sourceIn:clip.sourceIn,sourceOut}}}/>
        <Field className="timeline-motion-field-wide" label="片段开始时间" caption="出现时间（秒）" value={String(row.start/TICKS)} min={0} disabled={blocked} fields={fields.current} send={send} operation={value=>({key:'move',clipId:row.id,start:time(value)})}/>
        <Field label="动效 X" caption="X（像素）" value={String(clip.transform.x)} min={-1000000} disabled={blocked} fields={fields.current} send={send} operation={v=>({key:'transform',clipId:row.id,transform:{...clip.transform,x:number(v,-1000000,1000000)}})}/>
        <Field label="动效 Y" caption="Y（像素）" value={String(clip.transform.y)} min={-1000000} disabled={blocked} fields={fields.current} send={send} operation={v=>({key:'transform',clipId:row.id,transform:{...clip.transform,y:number(v,-1000000,1000000)}})}/>
        <Field className="timeline-motion-field-wide" label="动效等比缩放" caption="等比缩放（%）" value={String(clip.transform.scale*100)} min={1} step={1} disabled={blocked} fields={fields.current} send={send} operation={v=>({key:'transform',clipId:row.id,transform:{...clip.transform,scale:number(v,1,10000)/100}})}/>
      </div>
    </>}
    {'volume' in clip&&<div className="timeline-clip-volume"><span>片段音量</span><div>
      <button type="button" aria-label={gain.muted?'取消片段静音':'片段静音'} aria-pressed={gain.muted} disabled={blocked} onClick={()=>{if(commit()){changeGain({...gainRef.current,muted:!gainRef.current.muted});commitGain()}}}><Icon name={gain.muted?'muted':'volume'}/></button>
      <input className="timeline-white-range" aria-label="片段音量" type="range" min={0} max={4} step={.05} value={gain.volume} disabled={blocked} style={{'--range-progress':`${gain.volume/4*100}%`} as import('react').CSSProperties}
        onChange={e=>changeGain({...gainRef.current,volume:Number(e.target.value)})} onPointerUp={commitGain} onKeyUp={e=>{if(['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','End','PageUp','PageDown'].includes(e.key))commitGain()}} onBlur={commitGain} onPointerCancel={()=>changeGain(value)}/>
      <output aria-label="片段音量百分比">{Math.round(gain.volume*100)}%</output>
    </div>{gainError&&<small role="alert" className="timeline-field-error">{gainError}</small>}</div>}
    {'source' in clip&&clip.source&&<button disabled={blocked} onClick={()=>{if(commit())update()}}>更新为来源当前版本</button>}
  </div>;
}
