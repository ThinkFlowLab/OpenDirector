import type {Bounds,Point} from './viewport';
import type {ReferenceDirection} from '../client/references';

/** Fit in screen coordinates using the menu's measured, unscaled content height. */
export function canvasMenuPlacement(anchor:Point,canvas:Bounds,scale:number,contentHeight:number,direction?:ReferenceDirection){
  const margin=16,minX=canvas.x+margin,minY=canvas.y+margin;
  const maxX=canvas.x+canvas.width-margin,maxY=canvas.y+canvas.height-margin;
  const width=Math.min(224,Math.max(1,maxX-minX)/scale),maxHeight=Math.max(1,maxY-minY)/scale;
  const height=Math.min(contentHeight,maxHeight);
  const x=direction==='upstream'?anchor.x-(width+8)*scale:direction==='downstream'?anchor.x+8*scale:anchor.x;
  return {left:Math.max(minX,Math.min(x,maxX-width*scale)),top:Math.max(minY,Math.min(anchor.y,maxY-height*scale)),
    width,maxHeight,scale};
}
