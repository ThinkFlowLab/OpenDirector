import type {CanvasGenerationCatalogResponse,ProjectAsset,ProjectProjectState} from '@opendirector/contracts';
import type {GenerationDraft} from './generationModel';

/** Actual display facts; coded dimensions remain available for local editing. */
export function mediaDisplaySize(metadata:ProjectAsset['metadata'],scale=.4){
  if(!('width' in metadata))return null;
  if('displaySize' in metadata&&metadata.displaySize)return {width:metadata.displaySize.width*scale,height:metadata.displaySize.height*scale};
  let {width,height}=metadata;
  if('displayAspectRatio' in metadata&&metadata.displayAspectRatio){
    const ratio=metadata.displayAspectRatio.numerator/metadata.displayAspectRatio.denominator;
    if(Math.abs(ratio-height/width)<1e-9&&Math.abs(ratio-width/height)>1e-9)[width,height]=[height,width];
    else width=height*ratio;
  }
  return {width:width*scale,height:height*scale};
}

/** Interpret adapter presets; the frontend does not derive provider resolutions. */
export function generationSizePreview(state:ProjectProjectState|null,draft:GenerationDraft|null,catalog:CanvasGenerationCatalogResponse|null,scale=.4){
  if(!state||!draft)return null;
  const node=state.nodes.find(n=>n.id===draft.base.nodeId);
  if(!node||node.currentResultVersionId||!['image','video','motion'].includes(node.kind)||draft.status==='conflict')return null;
  const capability=catalog?.items.find(item=>item.modelConfigId===draft.values.modelBinding?.modelConfigId)?.capabilities.find(c=>c.key===draft.values.modelBinding?.capabilityKey);
  const rule=capability?.outputSizing;
  const size=rule?.presets.find(p=>rule.parameterKeys.every((key,i)=>p.selection[i]===String(draft.values.parameters[key]??capability?.defaults[key])));
  return size?{id:node.id,width:size.width*scale,height:size.height*scale}:null;
}
