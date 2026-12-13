import {createContext,useContext,useRef} from 'react';
import {BaseEdge,ViewportPortal,useInternalNode,type EdgeProps,type ConnectionLineComponentProps,type InternalNode} from '@xyflow/react';
import type {ConnectedMenu} from '../client/references';
import type {ReferenceEdge} from './useCanvasReferences';
import {bodyBounds,connectedBounds,connectedReferencePath,referencePath,type ReferenceBounds,type RouteDirection} from './referenceGeometry';
import './reference-visual.css';

export const ReferenceVisualContext=createContext<{targetId:string|null;valid:boolean}>({targetId:null,valid:false});
function LinePaint({id,path}:{id:string;path:string}){
  const points=path.match(/-?\d+(?:\.\d+)?(?:e[+-]?\d+)?/gi)!.map(Number),last=points.length;
  return <defs><marker id={id} viewBox="0 0 10 10" refX="10" refY="5" markerWidth="7" markerHeight="7" orient="auto" markerUnits="userSpaceOnUse">
    <path d="M 0 0 L 10 5 L 0 10 Z" fill="var(--reference-line-color)"/></marker>
    <linearGradient id={`${id}-fade`} gradientUnits="userSpaceOnUse" x1={points[0]} y1={points[1]} x2={points[last-2]} y2={points[last-1]}>
      <stop offset="0" stopColor="var(--reference-line-color)" stopOpacity={.3}/><stop offset="1" stopColor="var(--reference-line-color)" stopOpacity={1}/>
    </linearGradient></defs>;
}
function nodeReferencePath(source:InternalNode,target:InternalNode,options:Parameters<typeof referencePath>[2]={}){
  return referencePath(bodyBounds(source),bodyBounds(target),{...options,self:source.id===target.id});
}
export function ReferenceMotion({path}:{path:string}){
  return <g className="reference-motion" aria-hidden="true">
    {['glow','tail','blue','cyan','mint','lime','head'].map(layer=><path key={layer} className={`reference-comet reference-comet--${layer}`} d={path} pathLength={100}/>)}
  </g>;
}
export function ReferenceEdgeView({id,source,target,style,selected,data}:EdgeProps<ReferenceEdge>){
  const sourceNode=useInternalNode(source),targetNode=useInternalNode(target),previous=useRef<RouteDirection|undefined>(undefined);
  if(!sourceNode||!targetNode)return null;
  const route=nodeReferencePath(sourceNode,targetNode,{bidirectional:data?.bidirectional,
    previous:previous.current,tie:source<target?1:-1});
  previous.current=route.route;
  const motion=!!data?.emphasized,arrow=`reference-arrow-${id}`;
  return <g className={`reference-edge${selected?' is-selected':''}`} data-reference-id={id} data-reference-state={data?.state}
    data-motion-active={motion} data-route-axis={route.route.horizontal?'horizontal':'vertical'} data-testid={`reference-edge-${id}`}>
    <title>{data?.label}</title><LinePaint id={arrow} path={route.path}/><BaseEdge id={id} path={route.path} markerEnd={`url(#${arrow})`} interactionWidth={24}
      style={{...style,stroke:`url(#${arrow}-fade)`,strokeWidth:selected?2.8:style?.strokeWidth}}/>
    {motion&&<ReferenceMotion path={route.path}/>}
  </g>;
}
export const referenceEdgeTypes={reference:ReferenceEdgeView};

function Preview({path,invalid=false,waiting=false,marker='reference-preview-arrow'}:{path:string;invalid?:boolean;waiting?:boolean;marker?:string}){
  return <g className={`reference-preview${invalid?' is-invalid':''}`} data-motion-active={!invalid&&!waiting}>
    <LinePaint id={marker} path={path}/><path className="react-flow__connection-path" d={path} fill="none" style={{stroke:`url(#${marker}-fade)`,strokeWidth:2}} markerEnd={`url(#${marker})`}/>
    {!invalid&&!waiting&&<ReferenceMotion path={path}/>}
  </g>;
}
export function ReferenceConnectionLine({fromNode,fromHandle,toX,toY,toNode,toHandle,connectionStatus}:ConnectionLineComponentProps){
  const hover=useContext(ReferenceVisualContext),targetId=hover.targetId??(toHandle&&toHandle.type!==fromHandle.type?toNode?.id:null)??null;
  const target=useInternalNode(targetId??fromNode.id);
  const reverse=fromHandle.type==='target',anchor=bodyBounds(fromNode),hasTarget=targetId!==null;
  const route=hasTarget&&target?(reverse?nodeReferencePath(target,fromNode):nodeReferencePath(fromNode,target)):null;
  const direction=reverse?'upstream':'downstream';
  const path=route?.path??connectedReferencePath(anchor,connectedBounds(anchor,{x:toX,y:toY},undefined,direction),direction).path;
  const invalid=hover.targetId!==null?!hover.valid:connectionStatus==='invalid';
  return <g data-testid="reference-connection-preview" data-direction={reverse?'upstream':'downstream'} data-drop-target={hover.targetId??''}>
    <Preview path={path} invalid={invalid}/>
  </g>;
}

export interface MenuReferencePreview {connection:ConnectedMenu;bounds:ReferenceBounds;waiting?:boolean}
export function ReferenceMenuPreview({preview}:{preview:MenuReferencePreview}){
  const anchor=useInternalNode(preview.connection.anchorNodeId);
  if(!anchor)return null;
  const {path}=connectedReferencePath(bodyBounds(anchor),preview.bounds,preview.connection.direction);
  return <ViewportPortal><svg className="reference-interaction-overlay" aria-hidden="true">
    <g data-testid="reference-menu-preview" data-direction={preview.connection.direction} data-waiting={!!preview.waiting}>
      <Preview path={path} waiting={preview.waiting} marker="reference-menu-arrow"/>
    </g>
  </svg></ViewportPortal>;
}
