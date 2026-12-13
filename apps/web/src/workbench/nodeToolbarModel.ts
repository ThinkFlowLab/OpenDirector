import type {CoreNode} from '@opendirector/contracts';
import type {Bounds,Viewport} from './viewport';

export type NodeFileAction='upload'|'replace'|'import'|'download';
export interface NodeToolbarTools {editing:('imageTransform'|'trim'|'extractFrame'|'exportVideo')[];files:NodeFileAction[]}
export function nodeToolbarTools(node:CoreNode):NodeToolbarTools{
  if(node.kind==='motion')return {editing:['extractFrame','exportVideo'],files:['download']};
  if(node.kind==='text')return {editing:[],files:node.currentResultVersionId?['import','download']:['import']};
  if(!['image','video','audio'].includes(node.kind))return {editing:[],files:[]};
  if(node.binding.role==='empty')return {editing:[],files:['upload']};
  const editing:NodeToolbarTools['editing']=node.kind==='image'?['imageTransform']:node.kind==='video'?['trim','extractFrame']:['trim'];
  return {editing,files:[...(node.binding.role==='material'?['replace' as const]:[]),...(node.currentResultVersionId?['download' as const]:[])]};
}

/** Bounds include the title row. Keep a fixed world-space offset, regardless of view edges. */
export function nodeToolbarPlacement(node:Bounds,viewport:Viewport,canvas:Bounds,naturalWidth:number){
  const scale=viewport.zoom,center=canvas.x+viewport.x+(node.x+node.width/2)*scale;
  const height=38,bottom=canvas.y+viewport.y+(node.y-8)*scale;
  return {left:center-naturalWidth*scale/2,top:bottom-height*scale,width:naturalWidth,height,scale};
}
