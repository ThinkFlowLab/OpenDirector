import type {Bounds} from './viewport';

/** Clip to the visible canvas, while keeping the surface origin for world positioning. */
export function visibleCanvasBounds(surface:Bounds,window:Bounds,assistantLeft?:number):Bounds{
  const x=Math.max(surface.x,window.x),y=Math.max(surface.y,window.y);
  const right=Math.min(surface.x+surface.width,window.x+window.width,assistantLeft??Infinity);
  const bottom=Math.min(surface.y+surface.height,window.y+window.height);
  return {x,y,width:Math.max(0,right-x),height:Math.max(0,bottom-y)};
}

/** Insets can be negative: descendants such as menus may extend outside the panel. */
export function canvasOverlayClip(panel:{left:number;top:number;width:number;height:number;scale:number},canvas:Bounds):string{
  const {left,top,width,height,scale}=panel;
  return `inset(${(canvas.y-top)/scale}px ${(left+width*scale-canvas.x-canvas.width)/scale}px ${(top+height*scale-canvas.y-canvas.height)/scale}px ${(canvas.x-left)/scale}px)`;
}

export function canvasPopoverShift(popup:Bounds,canvas:Bounds,margin=16){
  const x=Math.max(canvas.x+margin,Math.min(popup.x,canvas.x+canvas.width-margin-popup.width));
  const y=Math.max(canvas.y+margin,Math.min(popup.y,canvas.y+canvas.height-margin-popup.height));
  return {x:x-popup.x,y:y-popup.y};
}
