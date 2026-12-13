import {useId,useState,type ReactNode} from 'react';
import type {CanvasResultDetailInput,CoreGenerationSpec} from '@opendirector/contracts';
import {assetThumbnailUrl} from '../client/local';
import {Icon} from '../ui/Icon';
import {useAssetDeleted} from './AssetAvailability';
import './generation-sections.css';
import {audioSchemaKey,audioVoiceLabel} from './audioParameters';
import {videoSchemaKey,videoModeLabel,videoRatioLabel} from './videoParameters';
import {imageSchemaKey,imageModeLabel,imageRatioLabel} from './imageParameters';

/** Thumbnails always use the frozen input asset, never the source node's current result. */
function Thumbnail({input}:{input?:CanvasResultDetailInput}){
  const deleted=useAssetDeleted(input?.asset),[loaded,setLoaded]=useState(''),[failed,setFailed]=useState('');
  const asset=input?.asset,src=asset?.kind==='image'&&input?.assetStatus==='available'&&!deleted?assetThumbnailUrl(asset.projectId,asset.id):'';
  return <span className={`historical-reference-thumbnail${src&&loaded===src?' is-image-loaded':''}`} aria-hidden="true">
    <Icon name={asset?.kind??'node'}/>
    {src&&failed!==src&&<img src={src} alt="" draggable={false} onLoad={()=>setLoaded(src)} onError={()=>setFailed(src)}/>}
  </span>;
}
function Reference({input,selected,onClick,controls,frame}:{input:CanvasResultDetailInput;selected:boolean;onClick:()=>void;controls:string;frame?:string}){
  const deleted=useAssetDeleted(input.asset),unavailable=deleted||input.assetStatus!=='available';
  const label=deleted||input.assetStatus==='deleted'?'已删除':input.assetStatus==='not_ready'?'未就绪':'不可用';
  return <button type="button" className={`historical-reference${unavailable?' is-unavailable':''}`} aria-label={`查看历史参考：${input.sourceTitle}`}
    title={input.sourceTitle+(unavailable?` · ${label}`:'')+(input.sourceNodeState==='deleted'?' · 来源节点已删除':'')}
    aria-expanded={selected} aria-controls={selected?controls:undefined} onClick={onClick}>
    <Thumbnail input={input}/>{frame&&<span className="generation-reference-role">{frame}</span>}{unavailable&&<small>{label}</small>}
  </button>;
}
const key=(input:CanvasResultDetailInput)=>input.referenceId??`${input.sourceNodeId}:${input.role}:${input.order}`;

/** Read-only presentation shared by all result kinds, independent of the editable prompt. */
export function HistoricalInputs({spec,inputs,model,renderPreview}:{spec?:CoreGenerationSpec;inputs:CanvasResultDetailInput[];model?:string;
  renderPreview:(input:CanvasResultDetailInput)=>ReactNode}){
  const [selected,setSelected]=useState<string|null>(null),previewId=useId();
  const ordered=[...inputs].sort((a,b)=>a.order-b.order),names=new Map(inputs.filter(input=>input.referenceId).map(input=>[input.referenceId,input]));
  const frames=spec?.parameterSchemaKey===videoSchemaKey&&spec.parameters.mode==='frames'?ordered.filter(r=>r.asset?.kind==='image').slice(0,2):[];
  const preview=ordered.find(input=>key(input)===selected);
  return <div className="historical-generation">
    {ordered.length>0&&<div className="historical-references" aria-label="历史参考">{ordered.map(input=><Reference key={key(input)} input={input}
      frame={frames.includes(input)?frames[0]===input?'首':'尾':undefined} selected={selected===key(input)} controls={previewId} onClick={()=>setSelected(current=>current===key(input)?null:key(input))}/>)}</div>}
    {spec&&<div className="historical-prompt" aria-label="历史提示词" tabIndex={0}>{spec.promptParts.length?spec.promptParts.map((part,index)=>{
      if(part.type==='text')return part.text;
      const input=part.type==='motion_library'?inputs.find(i=>i.sourceLibrary?.libraryId===part.libraryId&&i.sourceLibrary.version===part.version&&i.role==='reference'):names.get(part.referenceId);
      return <span className="historical-prompt-reference" key={index} title={input?.sourceTitle??'参考记录不可用'}>
        <Thumbnail input={input}/><span>{input?.sourceTitle??'参考'}</span>
      </span>;
    }):<span className="historical-empty-prompt">无提示词</span>}</div>}
    {preview&&<section className="result-input" id={previewId} aria-label="历史参考内容">
      <header><h4>{preview.sourceTitle}</h4><button type="button" aria-label="收起历史参考预览" onClick={()=>setSelected(null)}><Icon name="close"/></button></header>
      {renderPreview(preview)}
    </section>}
    {spec&&<footer className="historical-generation-options generation-section-footer"><span className="historical-model" title={model??spec.modelBinding?.modelId}>{model??spec.modelBinding?.modelId??'未记录模型'}</span>
      {Object.keys(spec.parameters).length>0&&<dl aria-label="历史模型参数">{(spec.parameterSchemaKey===imageSchemaKey?
        [['生成方式',imageModeLabel(spec.parameters.mode)],['画面比例',imageRatioLabel(spec.parameters.aspect_ratio)],['分辨率',spec.parameters.area]]:
        spec.parameterSchemaKey===videoSchemaKey?
        [['生成方式',videoModeLabel(spec.parameters.mode)],['画面比例',videoRatioLabel(spec.parameters.ratio)],['分辨率',spec.parameters.resolution],['时长',String(spec.parameters.duration)+'s']]:
        spec.parameterSchemaKey===audioSchemaKey?[['音色',audioVoiceLabel(spec.parameters.voice_id)]]:
        Object.entries(spec.parameters)).map(([name,value])=><div key={String(name)}><dt>{String(name)}</dt><dd>{typeof value==='string'?value:JSON.stringify(value)}</dd></div>)}</dl>}
    </footer>}
  </div>;
}
