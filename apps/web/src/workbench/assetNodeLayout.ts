import type {CommandsAssetNodeInput,ProjectAsset} from '@opendirector/contracts';
import type {Bounds,Viewport} from './viewport';
import {mediaDisplaySize} from './nodeSizing';
export type LayoutAsset=Pick<ProjectAsset,'id'|'kind'|'fingerprint'|'metadata'>;

/** Plan with the same fixed display scale as persisted node frames. */
export function assetNodeLayout(assets:LayoutAsset[],sizes:Map<string,{width:number;height:number;scale?:number}>,viewport:Viewport,region:Bounds,occupied:Bounds[]=[]):CommandsAssetNodeInput[]{
  if(!assets.length)return [];
  const gap=48,titleHeight=32;
  const boxes=assets.map(asset=>{
    const base=sizes.get(asset.kind)??{width:300,height:300};let {width,height}=base;
    if((asset.kind==='image'||asset.kind==='video')&&'width' in asset.metadata){
      const actual=mediaDisplaySize(asset.metadata,'scale' in base?base.scale:undefined);
      if(actual){width=actual.width;height=actual.height}
    }
    return {asset,width,height:height+titleHeight};
  });
  const area=boxes.reduce((sum,box)=>sum+(box.width+gap)*(box.height+gap),0);
  const limit=Math.max(region.width/viewport.zoom,Math.sqrt(area*region.width/region.height),...boxes.map(box=>box.width));
  const rows:{boxes:typeof boxes;width:number;height:number}[]=[];
  for(const box of boxes){
    let row=rows.at(-1);
    if(!row||row.width+gap+box.width>limit){row={boxes:[],width:0,height:0};rows.push(row)}
    row.width+=(row.boxes.length?gap:0)+box.width;row.height=Math.max(row.height,box.height);row.boxes.push(box);
  }
  const totalWidth=Math.max(0,...rows.map(row=>row.width)),totalHeight=rows.reduce((sum,row)=>sum+row.height,0)+Math.max(0,rows.length-1)*gap;
  const left=(region.x+region.width/2-viewport.x)/viewport.zoom-totalWidth/2;
  let y=(region.y+region.height/2-viewport.y)/viewport.zoom-totalHeight/2;
  // Translate only this incoming batch. Use verified display sizes and titles;
  // never move existing nodes, including children of canvas groups.
  for(let i=0;i<=occupied.length;i++){
    const overlaps=occupied.filter(b=>left<b.x+b.width+gap&&left+totalWidth>b.x-gap&&y<b.y+b.height+gap&&y+totalHeight>b.y-gap);
    if(!overlaps.length)break;
    y=Math.max(...overlaps.map(b=>b.y+b.height+gap));
  }
  const items:CommandsAssetNodeInput[]=[];
  for(const row of rows){let x=left+(totalWidth-row.width)/2;
    for(const box of row.boxes){const asset=box.asset;
      items.push({asset:{assetId:asset.id,kind:asset.kind,fingerprint:asset.fingerprint},
        position:{x,y:y+titleHeight}});x+=box.width+gap;
    }
    y+=row.height+gap;
  }
  return items;
}
