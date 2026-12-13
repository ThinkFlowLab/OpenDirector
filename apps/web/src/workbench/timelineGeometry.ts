import type {Bounds} from './viewport';

/** Fit logical preview size at canvas zoom, then avoid edges in actual screen space. */
export function timelinePreviewPlacement(anchor:Bounds,bounds:Bounds,zoom:number,ratio:number){
  const scale=zoom,gap=10*scale;
  const above=anchor.y-bounds.y-gap,below=bounds.y+bounds.height-anchor.y-anchor.height-gap;
  const placeAbove=above>=below,outsideRoom=Math.max(above,below);
  // A tall multi-track node can fill the viewport; keep its preview usable within the canvas.
  const room=outsideRoom>=Math.min(120*scale,bounds.height)?outsideRoom:bounds.height;
  const width=Math.max(1,Math.min(640,bounds.width/scale,room*ratio/scale));
  const height=width/ratio,screenWidth=width*scale,screenHeight=height*scale;
  const left=Math.max(bounds.x,Math.min(bounds.x+bounds.width-screenWidth,anchor.x+anchor.width/2-screenWidth/2));
  const desired=placeAbove?anchor.y-screenHeight-gap:anchor.y+anchor.height+gap;
  const top=Math.max(bounds.y,Math.min(bounds.y+bounds.height-screenHeight,desired));
  return {left,top,width,height,scale};
}
