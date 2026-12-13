import {useEffect,useState} from 'react';
import type {CanvasResultAssetStatus,CanvasResultDetailInput,CanvasResultDetailResponse,ProjectAsset} from '@opendirector/contracts';
import {canvasQuery} from '../client/canvas';
import {assetContentUrl,sessionFetch} from '../client/local';
import {PreviewMedia} from './PreviewMedia';
import {useAssetDeleted} from './AssetAvailability';
import {HistoricalInputs} from './HistoricalInputs';

const statuses:Record<CanvasResultAssetStatus,string>={available:'内容可用',deleted:'素材已删除',missing:'文件已缺失',corrupt:'文件校验失败',unavailable:'内容暂不可用',not_ready:'内容尚未就绪'};
const sources={uploaded:'上传',manual:'手动编辑',generated:'生成',edited:'编辑',rendered:'渲染',referenced:'素材库添加'};
const assetSources={downloaded:'网络下载',upload:'上传',manual:'手动编辑',generated:'生成',edited:'编辑',rendered:'渲染',imported:'跨工程导入'};
function Content({asset,status,nodeId,id}:{asset:ProjectAsset;status:CanvasResultAssetStatus;nodeId:string;id:string}){
  const deleted=useAssetDeleted(asset);
  if(deleted)return <p role="status">素材已删除</p>;
  return status==='available'?asset.kind==='text'?<FullText asset={asset}/>:<div className="result-media"><PreviewMedia asset={asset} nodeId={nodeId} id={id}/></div>:<p role="status">{statuses[status]}</p>;
}
function FullText({asset}:{asset:ProjectAsset}){
  const [text,setText]=useState<string|null>(null),[error,setError]=useState('');
  const limit=1024*1024,partial=asset.metadata.sizeBytes>limit;
  useEffect(()=>{const abort=new AbortController();setText(null);setError('');
    void sessionFetch(assetContentUrl(asset.projectId,asset.id),{signal:abort.signal,...(partial?{headers:{Range:`bytes=0-${limit-1}`}}:{})})
      .then(async response=>{if(!response.ok)throw new Error(response.status===410?'素材已删除':'正文无法读取');
        const value=new TextDecoder().decode(await response.arrayBuffer(),{stream:partial});if(!abort.signal.aborted)setText(value)})
      .catch(error=>{if(!abort.signal.aborted)setError(error instanceof Error?error.message:'正文无法读取')});
    return ()=>abort.abort();
  },[asset.id,partial]);
  return <div className="result-text">
    {partial&&<small>正文较大，仅展示前 1 MiB，可前往素材库下载全文。</small>}
    {error?<p role="status">{error}</p>:text===null?<p role="status">正在读取正文…</p>:<pre tabIndex={0} aria-label="历史完整正文">{text===''?'空文本':text}</pre>}
  </div>;
}
function Input({input,id}:{input:CanvasResultDetailInput;id:string}){
  const deleted=useAssetDeleted(input.asset);
  return <>
    {input.sourceNodeState==='deleted'&&<p>来源节点已删除</p>}
    <small>{input.asset?.name??'无正式内容'} · {deleted?'素材已删除':statuses[input.assetStatus]}</small>
    {input.asset&&<Content asset={input.asset} status={input.assetStatus} nodeId={input.sourceNodeId??input.asset.provenance.originNode.nodeId} id={id}/>}
  </>;
}

export function ResultDetails({projectId,nodeId,resultId,cursor,onBack}:{projectId:string;nodeId:string;resultId:string;cursor:number;onBack:()=>void}){
  const [value,setValue]=useState<CanvasResultDetailResponse|null>(null),[error,setError]=useState(''),[reload,setReload]=useState(0);
  useEffect(()=>{const abort=new AbortController();setValue(null);setError('');
    void canvasQuery<CanvasResultDetailResponse>(projectId,'node.result_detail',{nodeId,resultVersionId:resultId},'CanvasResultDetailResponse',abort.signal)
      .then(value=>{if(!abort.signal.aborted){if(value.changeCursor!==cursor)setError('画布已变化，请重新读取详情。');else setValue(value)}})
      .catch(error=>{if(!abort.signal.aborted)setError(error instanceof Error?error.message:'详情读取失败。')});
    return ()=>abort.abort();
  },[projectId,nodeId,resultId,cursor,reload]);
  const network=value?.asset.provenance.networkSource??value?.asset.provenance.importSource?.networkSource;
  const configuration=value?.snapshot?.configuration,oldSpec=configuration?.type==='generation'?configuration.spec:null;
  return <div className="result-details" data-result-detail={resultId}>
    <div className="result-detail-actions"><button type="button" className="result-back" onClick={onBack}>‹ 返回版本列表</button>
      <button type="button" aria-label="刷新版本详情" disabled={!value&&!error} onClick={()=>setReload(n=>n+1)}>刷新</button></div>
    {error?<div role="alert"><p>{error}</p><button type="button" onClick={()=>setReload(n=>n+1)}>重新读取详情</button></div>:!value?<p role="status">正在读取版本详情…</p>:<>
      <h3>版本 {value.result.sequence}{value.isCurrent?' · 当前采用':''}{value.isLatest?' · 最新版本':''}</h3>
      <dl className="result-metadata"><div><dt>创建时间</dt><dd>{new Date(value.result.createdAt).toLocaleString('zh-CN')}</dd></div>
        <div><dt>来源方式</dt><dd>{value.asset.provenance.networkSource?'网络下载':value.asset.provenance.importSource?'跨工程导入':sources[value.result.kind]}</dd></div><div><dt>素材名称</dt><dd>{value.asset.name}</dd></div>
        {value.result.kind==='referenced'&&<div><dt>原素材来源</dt><dd>{assetSources[value.asset.provenance.importSource?.sourceKind??value.asset.provenance.sourceKind]}</dd></div>}
        <div><dt>来源节点</dt><dd>{value.origin.titleAtCreation}{value.origin.state==='deleted'?' · 节点已删除':value.origin.currentTitle!==value.origin.titleAtCreation?`（现名：${value.origin.currentTitle}）`:''}</dd></div>
        <div><dt>文件信息</dt><dd>{value.asset.metadata.mimeType} · {value.asset.metadata.sizeBytes.toLocaleString()} 字节{'width' in value.asset.metadata?` · ${value.asset.metadata.width} × ${value.asset.metadata.height}`:''}{'duration' in value.asset.metadata?` · ${(value.asset.metadata.duration.ticks/value.asset.metadata.duration.ticksPerSecond).toFixed(2)} 秒`:''}</dd></div>
      </dl>
      {value.asset.kind==='motion'&&'layerCount' in value.asset.metadata&&<dl className="result-metadata">
        <div><dt>分镜图层</dt><dd>{value.asset.metadata.layerCount} 层</dd></div>
        <div><dt>固定依赖</dt><dd>{value.asset.metadata.dependencies.length} 个素材</dd></div>
        <div><dt>绘制版本</dt><dd>{value.asset.metadata.rendererVersion}</dd></div>
      </dl>}
      {network&&<p className="result-import-source">来源：<a href={network.sourcePage??network.finalUrl} target="_blank" rel="noopener noreferrer">{network.title??network.finalUrl}</a> · 作者与许可未知</p>}
      {value.asset.provenance.importSource&&<p className="result-import-source">导入来源：{value.asset.provenance.importSource.projectName} / {value.asset.provenance.importSource.originNode.titleAtCreation} / {value.asset.provenance.importSource.assetName}</p>}
      <Content asset={value.asset} status={value.assetStatus} nodeId={nodeId} id={`detail:${resultId}`}/>
      <section className="result-evidence" aria-label="历史输入与参考"><h3>历史输入与参考</h3>
        {value.evidenceState==='not_applicable'?<p>该版本来自{network?'网络下载':sources[value.result.kind]}，无生成输入记录。</p>:value.evidenceState==='unavailable'?<p>该版本的历史输入暂不可核实。</p>:<>
          <HistoricalInputs spec={oldSpec??undefined} inputs={value.historicalInputs} model={configuration?.type==='generation'?configuration.model.modelId:undefined}
            renderPreview={input=><Input input={input} id={`detail:${resultId}:${input.referenceId??input.sourceNodeId}:historical`}/>}/>
          {configuration?.type==='media_edit'&&'operation' in configuration&&<dl className="result-metadata"><div><dt>编辑工具</dt><dd>{configuration.operation.key==='image.transform'?'裁剪旋转翻转':configuration.operation.key==='media.trim'?'裁剪':'视频取帧'}</dd></div><div><dt>处理依据</dt><dd>{configuration.operation.key==='media.trim'?`${(configuration.operation.sourceIn/1000000).toFixed(3)}～${(configuration.operation.sourceOut/1000000).toFixed(3)} 秒`:configuration.operation.key==='video.extract_frames'?`${(configuration.operation.positions[value.result.outputIndex??0]/1000000).toFixed(6)} 秒`:`旋转 ${configuration.operation.rotation}° · ${configuration.operation.flipHorizontal?'水平翻转 · ':''}${configuration.operation.flipVertical?'垂直翻转 · ':''}裁剪 ${configuration.operation.rectangle.width} × ${configuration.operation.rectangle.height}（${configuration.operation.rectangle.x}, ${configuration.operation.rectangle.y}）`}</dd></div></dl>}
          {configuration?.type==='timeline_render'&&<dl className="result-metadata"><div><dt>冻结编排</dt><dd>文档版本 {configuration.document.revision} · {configuration.compilerVersion}</dd></div><div><dt>输出规格</dt><dd>MP4 · H.264 / AAC · 30 fps · 48 kHz</dd></div></dl>}
        </>}
      </section>
    </>}
  </div>;
}
