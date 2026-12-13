import type {InternalNode} from '@xyflow/react';
import type {CoreNode} from '@opendirector/contracts';
import {NODE_TITLE_HEIGHT} from './nodeGeometry';
import {connectedPosition,availableConnectedPosition} from './referenceModel';
import type {ReferenceDirection} from '../client/references';

export interface ReferenceBounds {x:number;y:number;width:number;height:number}
export interface RouteDirection {horizontal:boolean;direction:1|-1}
type Point={x:number;y:number};
export function bodyBounds(node:InternalNode):ReferenceBounds{
  const record=node.data.record as CoreNode;
  return {x:node.internals.positionAbsolute.x,y:node.internals.positionAbsolute.y+NODE_TITLE_HEIGHT,
    width:node.measured.width??record.presentation.width,
    height:Math.max(1,(node.measured.height??record.presentation.height+NODE_TITLE_HEIGHT)-NODE_TITLE_HEIGHT)};
}
export function routeDirection(source:ReferenceBounds,target:ReferenceBounds,previous?:RouteDirection,tie:1|-1=1):RouteDirection{
  const dx=target.x+target.width/2-source.x-source.width/2,dy=target.y+target.height/2-source.y-source.height/2;
  const overlapping=source.x<target.x+target.width&&source.x+source.width>target.x&&source.y<target.y+target.height&&source.y+source.height>target.y;
  if(previous&&overlapping)return previous;
  const x=Math.abs(dx)/(source.width+target.width),y=Math.abs(dy)/(source.height+target.height);
  let horizontal=x>=y;
  if(previous&&Math.max(x,y)<=Math.min(x,y)*1.15)horizontal=previous.horizontal;
  const offset=horizontal?dx:dy;
  return {horizontal,direction:offset===0?previous?.direction??tie:offset>0?1:-1};
}
export function referencePath(source:ReferenceBounds,target:ReferenceBounds,options:{self?:boolean;selfTargetRatio?:.5|.75;bidirectional?:boolean;previous?:RouteDirection;tie?:1|-1}={}){
  if(options.self){
    const start={x:source.x+source.width,y:source.y+source.height/2},end={x:source.x+source.width*(options.selfTargetRatio??.5),y:source.y};
    // OpenDirector's outward cubic, scaled enough to stay outside very wide/tall cards.
    const reach=Math.max(96,Math.min(160,Math.min(source.width,source.height)*.43),(start.x-end.x)*.5);
    const rise=Math.max(64,source.height*.3);
    const path=`M ${start.x} ${start.y} C ${start.x+reach} ${start.y}, ${start.x+reach} ${source.y-rise}, ${end.x} ${end.y}`;
    return {path,route:{horizontal:true,direction:1 as const},source:start,target:end};
  }
  const route=routeDirection(source,target,options.previous,options.tie),{horizontal,direction}=route;
  const a={x:source.x+source.width/2,y:source.y+source.height/2},b={x:target.x+target.width/2,y:target.y+target.height/2};
  if(horizontal){a.x+=direction*source.width/2;b.x-=direction*target.width/2}
  else{a.y+=direction*source.height/2;b.y-=direction*target.height/2}
  if(options.bidirectional){
    const lane=Math.min(18,(horizontal?Math.min(source.height,target.height):Math.min(source.width,target.width))/4);
    if(horizontal){a.y+=direction*lane;b.y+=direction*lane}else{a.x-=direction*lane;b.x-=direction*lane}
  }
  const gap=Math.abs(horizontal?b.x-a.x:b.y-a.y),bend=Math.min(120,gap/2);
  const ox=horizontal?direction*bend:0,oy=horizontal?0:direction*bend;
  return {path:`M ${a.x} ${a.y} C ${a.x+ox} ${a.y+oy}, ${b.x-ox} ${b.y-oy}, ${b.x} ${b.y}`,route,source:a,target:b};
}
export const DEFAULT_CONNECTED_SIZE={width:300,height:300};
/** Explicit drops place the facing boundary at the pointer, using the final adaptive routing rule. */
export function connectedBounds(anchor:ReferenceBounds,point:Point,size=DEFAULT_CONNECTED_SIZE,direction:ReferenceDirection='downstream',
  fromPort=false,occupied:ReferenceBounds[]=[]):ReferenceBounds{
  if(fromPort)return {...availableConnectedPosition(connectedPosition(point,size,direction,96),size,occupied),...size};
  const initial=routeDirection(anchor,{...point,width:0,height:0},undefined,direction==='downstream'?1:-1);
  for(const horizontal of [initial.horizontal,!initial.horizontal]){
    const offset=horizontal?point.x-anchor.x-anchor.width/2:point.y-anchor.y-anchor.height/2;
    const sign=offset===0?initial.direction:offset>0?1:-1;
    const bounds={x:point.x-(horizontal?(sign===1?0:size.width):size.width/2),
      y:point.y-(horizontal?size.height/2:(sign===1?0:size.height)),...size};
    const route=routeDirection(anchor,bounds);
    if(route.horizontal===horizontal&&route.direction===sign)return bounds;
  }
  throw new Error('无法确定关联节点位置');
}
export function connectedReferencePath(anchor:ReferenceBounds,bounds:ReferenceBounds,direction:ReferenceDirection){
  return direction==='upstream'?referencePath(bounds,anchor):referencePath(anchor,bounds);
}
/** Only the visible content rectangle is a drop target; overlays and external controls are excluded. */
export function referenceBodyAt(point:Point):string|null{
  const top=document.elementFromPoint(point.x,point.y);
  if(!top?.closest('.canvas-surface')||top.closest('[role="dialog"],.canvas-context-menu'))return null;
  const card=top.closest<HTMLElement>('[data-node-id]'),body=card?.querySelector<HTMLElement>('.node-card-body');
  if(!body)return null;
  const box=body.getBoundingClientRect();
  return point.x>=box.left&&point.x<=box.right&&point.y>=box.top&&point.y<=box.bottom?card!.dataset.nodeId??null:null;
}
