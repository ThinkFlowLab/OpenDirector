import type {AssistantComposerPart,AssistantComposerParts,CoreNode} from '@opendirector/contracts';
import {displayParts,fromDisplay,partKey} from './assistantComposer';
import {promptLength,splicePrompt} from './generationModel';
import {referenceNodeCategories} from './nodePresentation';

export interface CanvasSelection {scope:string;revision:number;ids:string[]}
export type NodeReference=Extract<AssistantComposerPart,{type:'reference'}>;
export const emptyCanvasSelection:CanvasSelection={scope:'',revision:0,ids:[]};

/** Retain click order; simultaneous additions use the canvas's stable node order. */
export function orderCanvasSelection(previous:string[],next:string[]){
  const selected=new Set(next),retained=previous.filter(id=>selected.has(id)),known=new Set(retained);
  const ordered=[...retained];for(const id of next)if(!known.has(id)){ordered.push(id);known.add(id)}
  return ordered.length===previous.length&&ordered.every((id,index)=>id===previous[index])?previous:ordered;
}

export function nodeReference(node:CoreNode):NodeReference|null{
  return referenceNodeCategories.some(([kind])=>kind===node.kind)?{type:'reference',nodeId:node.id,label:node.title,kind:node.kind as NodeReference['kind']}:null;
}

export function selectionReferences(ids:string[],nodes:Map<string,CoreNode>,parts:AssistantComposerParts){
  const present=new Set(parts.filter(p=>p.type==='reference').map(p=>p.nodeId)),tokens:NodeReference[]=[];
  for(const id of ids){const node=nodes.get(id),token=node&&nodeReference(node);if(token&&!present.has(id)){tokens.push(token);present.add(id)}}
  return tokens;
}

export function selectionInsertionPoint(parts:AssistantComposerParts,position:number){
  const wire=displayParts(parts),size=promptLength(wire),at=Math.max(0,Math.min(size,Number.isSafeInteger(position)?position:size));
  let offset=0;
  for(const part of wire){const end=offset+(part.type==='text'?part.text.length:1);
    if(part.type==='text'&&at>offset&&at<end){
      for(const segment of new Intl.Segmenter(undefined,{granularity:'grapheme'}).segment(part.text))
        if(at-offset>segment.index&&at-offset<segment.index+segment.segment.length)return offset+segment.index+segment.segment.length;
    }offset=end;
  }return at;
}

/** One insertion without replacing a text range or imposing a new reference limit. */
export function insertSelectionReferences(parts:AssistantComposerParts,tokens:NodeReference[],position:number){
  const present=new Set(parts.filter(p=>p.type==='reference').map(p=>p.nodeId)),added=tokens.filter(token=>{if(present.has(token.nodeId))return false;present.add(token.nodeId);return true});
  const registry=new Map(parts.filter((p):p is Exclude<AssistantComposerPart,{type:'text'}>=>p.type!=='text').map(p=>[partKey(p),p]));
  for(const token of added)registry.set(partKey(token),token);
  const at=selectionInsertionPoint(parts,position),next=splicePrompt(displayParts(parts),at,at,added.map(p=>({type:'reference',referenceId:partKey(p)})));
  return {parts:fromDisplay(next,registry),tokens:added,caret:{start:at+added.length,end:at+added.length}};
}
