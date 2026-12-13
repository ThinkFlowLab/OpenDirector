/** Browser view preferences and world coordinates; independent of React Flow's serialized graph. */
export interface Viewport {x:number;y:number;zoom:number}
export interface Point {x:number;y:number}
export interface Bounds extends Point {width:number;height:number}
export const MIN_ZOOM=.1;
export const MAX_ZOOM=4;
export const INITIAL_VIEWPORT:Readonly<Viewport>=Object.freeze({x:0,y:0,zoom:1});

export function viewportKey(root:string,projectId:string):string {
  return `opendirector:viewport:v1:${root}:${projectId}`;
}
export function validViewport(value:unknown):value is Viewport {
  if(!value||typeof value!=='object')return false;
  const v=value as Viewport;
  return [v.x,v.y,v.zoom].every(n=>typeof n==='number'&&Number.isFinite(n))&&v.zoom>0&&v.zoom<=MAX_ZOOM;
}
export function loadViewport(key:string):{viewport:Viewport;writable:boolean;found:boolean} {
  try {
    const raw=key?localStorage.getItem(key):null;
    if(raw===null)return {viewport:{...INITIAL_VIEWPORT},writable:!!key,found:false};
    const value=JSON.parse(raw);
    if(value.version===1&&validViewport(value.viewport))return {viewport:value.viewport,writable:true,found:true};
  } catch { /* An unreadable preference never prevents opening the project. */ }
  return {viewport:{...INITIAL_VIEWPORT},writable:false,found:false};
}
export function saveViewport(key:string,viewport:Viewport):void {
  if(!key||!validViewport(viewport))return;
  try {localStorage.setItem(key,JSON.stringify({version:1,viewport}))}catch { /* Device preferences do not affect saved creation data. */ }
}
export function canvasPoint(point:Point,viewport:Viewport):Point {
  return {x:(point.x-viewport.x)/viewport.zoom,y:(point.y-viewport.y)/viewport.zoom};
}
export function zoomAt(viewport:Viewport,zoom:number,anchor:Point):Viewport {
  const next=Math.min(MAX_ZOOM,Math.max(Math.min(MIN_ZOOM,viewport.zoom),zoom));
  const world=canvasPoint(anchor,viewport);
  return {x:anchor.x-world.x*next,y:anchor.y-world.y*next,zoom:next};
}
export function fitBounds(bounds:Bounds,region:Bounds,padding=32):Viewport {
  // Fitting all consumers may require a scale below the manual zoom floor.
  const zoom=Math.min(MAX_ZOOM,Math.min(
    Math.max(1,region.width-padding*2)/Math.max(1,bounds.width),
    Math.max(1,region.height-padding*2)/Math.max(1,bounds.height)));
  return {x:region.x+region.width/2-(bounds.x+bounds.width/2)*zoom,
    y:region.y+region.height/2-(bounds.y+bounds.height/2)*zoom,zoom};
}
