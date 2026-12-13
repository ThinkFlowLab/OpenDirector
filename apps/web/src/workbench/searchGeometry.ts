import type {Bounds} from './viewport';

/** CSS pixels, independent of source resolution and current node dimensions. */
export const SEARCH_PREVIEW_SIZE=Object.freeze({base:240,maxEdge:560});
/** Match workspace panels and leave the assistant launcher below the search surface. */
export const SEARCH_BOTTOM_CLEARANCE=84;

/** Tool UI follows browser pixels, independently of canvas scale. */
export function searchPlacement(anchor:Bounds,screen:{width:number;height:number}){
  const margin=12,width=Math.max(1,Math.min(480,screen.width-margin*2));
  const left=Math.max(margin,Math.min(anchor.x+anchor.width-width,screen.width-margin-width));
  const panelTop=screen.width<=640?120:84;
  const top=Math.max(margin,Math.min(Math.max(panelTop,anchor.y+anchor.height+14),screen.height-SEARCH_BOTTOM_CLEARANCE-1));
  return {left,top,width,maxHeight:Math.max(1,screen.height-top-SEARCH_BOTTOM_CLEARANCE)};
}
export function searchPreviewPlacement(panel:Bounds,row:Bounds,aspect:number,screen:{width:number;height:number}){
  const margin=12,gap=12,ratio=Number.isFinite(aspect)&&aspect>0?aspect:1;
  const leftRoom=panel.x-gap-margin,rightStart=panel.x+panel.width+gap;
  const rightRoom=screen.width-margin-rightStart;
  // Narrow windows place a small preview inside the results surface rather than off-screen.
  const side=leftRoom>=180?'left':rightRoom>=180?'right':'inside';
  const room=side==='left'?leftRoom:side==='right'?rightRoom:panel.width-24;
  const initialWidth=SEARCH_PREVIEW_SIZE.base*Math.max(1,ratio),initialHeight=SEARCH_PREVIEW_SIZE.base*Math.max(1,1/ratio);
  const scale=Math.min(1,SEARCH_PREVIEW_SIZE.maxEdge/Math.max(initialWidth,initialHeight),
    Math.max(1,room)/initialWidth,Math.max(1,screen.height-margin*2)/initialHeight);
  const width=initialWidth*scale,height=initialHeight*scale;
  const left=side==='left'?panel.x-gap-width:side==='right'?rightStart:panel.x+(panel.width-width)/2;
  const desiredTop=side==='inside'?row.y+row.height+8:row.y+(row.height-height)/2;
  return {left:Math.max(margin,Math.min(left,screen.width-margin-width)),
    top:Math.max(margin,Math.min(desiredTop,screen.height-margin-height)),width,height};
}
