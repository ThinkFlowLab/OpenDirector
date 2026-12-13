import type {Bounds,Point,Viewport} from './viewport';

/** Anchor is frozen in canvas coordinates; all fitting uses actual scaled sizes. */
export function historyPlacement(anchor:Bounds|Point,viewport:Viewport,canvas:Bounds,screen:{width:number;height:number},contentHeight=470){
  const scale=viewport.zoom,margin=16;
  const minX=Math.max(margin,canvas.x+margin),minY=Math.max(margin,canvas.y+margin);
  const maxX=Math.min(screen.width-margin,canvas.x+canvas.width-margin);
  const maxY=Math.min(screen.height-margin,canvas.y+canvas.height-margin);
  const width=Math.min(390,Math.max(1,maxX-minX)/scale);
  const maxHeight=Math.min(470,Math.max(1,maxY-minY)/scale);
  const height=Math.min(contentHeight,maxHeight);
  let desiredX=canvas.x+viewport.x+anchor.x*scale;
  // Canvas history belongs beside the node. The editor's export history uses
  // an explicit point inside its own surface, without a canvas node to flank.
  if('width' in anchor){
    const nodeLeft=desiredX,nodeRight=nodeLeft+anchor.width*scale;
    const right=nodeRight+10*scale,left=nodeLeft-(width+10)*scale;
    const fits=(x:number)=>x>=minX&&x+width*scale<=maxX;
    desiredX=fits(right)?right:fits(left)?left:maxX-nodeRight>=nodeLeft-minX?right:left;
  }
  const desiredY=canvas.y+viewport.y+anchor.y*scale;
  return {left:Math.max(minX,Math.min(desiredX,maxX-width*scale)),
    top:Math.max(minY,Math.min(desiredY,maxY-height*scale)),width,maxHeight,scale};
}

/** Editor menus follow their button in screen coordinates, within the editor surface. */
export function exportHistoryPlacement(anchor:Bounds,surface:Bounds,screen:{width:number;height:number},contentHeight=470){
  const minX=Math.max(8,surface.x+8),maxX=Math.min(screen.width-8,surface.x+surface.width-8);
  const minY=Math.max(8,surface.y+8),maxY=Math.min(screen.height-8,surface.y+surface.height-8);
  const width=Math.min(390,Math.max(1,maxX-minX));
  const below=Math.max(0,maxY-anchor.y-anchor.height-8),above=Math.max(0,anchor.y-8-minY);
  const down=below>=Math.min(contentHeight,470)||below>=above;
  const maxHeight=Math.max(1,Math.min(470,down?below:above));
  const height=Math.min(contentHeight,maxHeight);
  return {left:Math.max(minX,Math.min(maxX-width,anchor.x+anchor.width-width)),
    top:down?anchor.y+anchor.height+8:Math.max(minY,anchor.y-8-height),width,maxHeight,scale:1};
}
