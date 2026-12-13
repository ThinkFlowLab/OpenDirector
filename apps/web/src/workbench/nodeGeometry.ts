import type {CoreNode,ProjectGroup,ProjectProjectState,CoreObjectVersion} from '@opendirector/contracts';
import type {Point,Bounds} from './viewport';

export const NODE_TITLE_HEIGHT=32;
/** Rendering includes the external title; stored coordinates and dimensions describe the content frame. */
export function nodeBounds(node:CoreNode,groups:ProjectGroup[]):Bounds {
  const p=worldPosition(node,groups);return {x:p.x,y:p.y-NODE_TITLE_HEIGHT,width:node.presentation.width,height:node.presentation.height+NODE_TITLE_HEIGHT};
}

export function groupAncestors(groups:ProjectGroup[],id:string|null):string[] {
  const found=new Map(groups.map(g=>[g.id,g])),ids:string[]=[];
  while(id){if(ids.includes(id)||!found.has(id))throw new Error('分组层级无效');ids.push(id);id=found.get(id)!.parentGroupId}
  return ids;
}
export function groupOrigin(groups:ProjectGroup[],id:string|null):Point {
  const ids=new Set(groupAncestors(groups,id));
  return groups.filter(g=>ids.has(g.id)).reduce((p,g)=>({x:p.x+g.position.x,y:p.y+g.position.y}),{x:0,y:0});
}
export function worldPosition(node:CoreNode,groups:ProjectGroup[]):Point {
  const p=groupOrigin(groups,node.presentation.groupId);return {x:p.x+node.presentation.x,y:p.y+node.presentation.y};
}
export function groupMembers(state:ProjectProjectState,id:string):CoreNode[] {
  return state.nodes.filter(n=>groupAncestors(state.groups,n.presentation.groupId).includes(id));
}
export function groupBounds(state:ProjectProjectState,id:string):Bounds {
  const children=groupMembers(state,id).filter(n=>n.presentation.visible);
  const origin=groupOrigin(state.groups,id);
  if(!children.length)return {...origin,width:360,height:240};
  const bounds=children.map(n=>nodeBounds(n,state.groups));
  const x=Math.min(...bounds.map(b=>b.x))-24,y=Math.min(...bounds.map(b=>b.y))-56;
  return {x,y,width:Math.max(...bounds.map(b=>b.x+b.width))-x+24,height:Math.max(...bounds.map(b=>b.y+b.height))-y+24};
}
export function version(record:CoreNode|ProjectGroup,objectType:'node'|'group'='node'):CoreObjectVersion {
  return {objectType,id:record.id,revision:record.revision};
}
/** Only selected roots are persisted; their descendants already follow the group's origin. */
export function movementRoots(state:ProjectProjectState,ids:string[]):{nodes:CoreNode[];groups:ProjectGroup[]} {
  const selected=new Set(ids),hasParent=(id:string|null)=>groupAncestors(state.groups,id).some(i=>selected.has(i));
  return {nodes:state.nodes.filter(n=>selected.has(n.id)&&!hasParent(n.presentation.groupId)),
    groups:state.groups.filter(g=>selected.has(g.id)&&!hasParent(g.parentGroupId))};
}
