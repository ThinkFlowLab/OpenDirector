import type {CanvasGenerationGetResponse,CommandsCommand,CommandsReceipt,CorePromptPart,CoreNode} from '@opendirector/contracts';
import {generationSaveCommand,type GenerationValues} from '../client/generation';
import {checked} from '../client/contracts';
import type {Viewport,Bounds} from './viewport';

export function supportsGenerationConfig(node:CoreNode|undefined):boolean{
  return !!node&&(['text','empty','generation'].includes(node.binding.role)||
    node.kind==='motion'&&node.binding.role==='editor'&&'generationSpecId' in node.binding&&!!node.binding.generationSpecId);
}

export function generationValues(configuration:CanvasGenerationGetResponse):GenerationValues{
  if(!configuration.spec)return {promptParts:[],modelBinding:null,parameterSchemaKey:null,parameters:{}};
  const {promptParts,modelBinding,parameterSchemaKey,parameters}=configuration.spec;
  return structuredClone({promptParts,modelBinding,parameterSchemaKey,parameters});
}

/** Explicit conflict resolution preserves a local model choice as one parameter block. */
export function rebaseGenerationValues(draft:GenerationDraft,configuration:CanvasGenerationGetResponse,useSaved=false):GenerationValues{
  const values=generationValues(configuration);if(useSaved)return values;
  const original=generationValues(draft.base),keys=['modelBinding','parameterSchemaKey','parameters'] as const;
  if(keys.some(key=>JSON.stringify(draft.values[key])!==JSON.stringify(original[key]))){
    values.modelBinding=structuredClone(draft.values.modelBinding);
    values.parameterSchemaKey=draft.values.parameterSchemaKey;values.parameters=structuredClone(draft.values.parameters);
  }
  values.promptParts=cleanPrompt(draft.values.promptParts,configuration);return values;
}

/** Merge adjacent text without trimming user input. A reference occupies one logical caret unit. */
export function normalizePrompt(parts:CorePromptPart[]):CorePromptPart[]{
  const result:CorePromptPart[]=[];
  for(const part of parts){
    if(part.type==='text'){
      if(!part.text)continue;
      const previous=result.at(-1);if(previous?.type==='text')previous.text+=part.text;else result.push({type:'text',text:part.text});
    }else result.push(structuredClone(part));
  }
  return result;
}
export const promptLength=(parts:CorePromptPart[])=>parts.reduce((sum,p)=>sum+(p.type==='text'?p.text.length:1),0);
/** Delete one visible character, or one whole reference, without splitting Unicode clusters. */
export function promptCharacterDeletion(parts:CorePromptPart[],caret:{start:number;end:number},backward:boolean){
  const size=promptLength(parts),start=Math.max(0,Math.min(size,caret.start)),end=Math.max(start,Math.min(size,caret.end));
  if(start!==end)return {start,end};
  const index=backward?start-1:start;
  let at=0;
  for(const part of parts){
    const count=part.type==='text'?part.text.length:1;
    if(index>=at&&index<at+count){
      if(part.type!=='text')return {start:at,end:at+1};
      for(const segment of new Intl.Segmenter(undefined,{granularity:'grapheme'}).segment(part.text))
        if(index-at>=segment.index&&index-at<segment.index+segment.segment.length)
          return {start:at+segment.index,end:at+segment.index+segment.segment.length};
    }
    at+=count;
  }
  return {start,end};
}
export interface PromptReferenceInsertion {start:number;end:number;snapshot:string;mode:'insert'|'mention'}
/** Part order and values identify an insertion; JSON object member order does not. */
export function promptSnapshot(parts:CorePromptPart[]):string{return stableJson(normalizePrompt(parts))}
export function promptInsertion(parts:CorePromptPart[],caret:{start:number;end:number},mode:PromptReferenceInsertion['mode']='insert'):PromptReferenceInsertion{
  return {...caret,snapshot:promptSnapshot(parts),mode};
}
export function promptMention(parts:CorePromptPart[],caret:{start:number;end:number}):PromptReferenceInsertion|null{
  if(caret.start!==caret.end||caret.start<1)return null;
  let at=0;
  for(const part of parts){
    const end=at+(part.type==='text'?part.text.length:1);
    if(caret.start>at&&caret.start<=end)return part.type==='text'&&part.text[caret.start-at-1]==='@'?
      promptInsertion(parts,{start:caret.start-1,end:caret.start},'mention'):null;
    at=end;
  }
  return null;
}
export function applyPromptReference(parts:CorePromptPart[],referenceId:string,intent:PromptReferenceInsertion){
  if(intent.snapshot!==promptSnapshot(parts)||!Number.isSafeInteger(intent.start)||!Number.isSafeInteger(intent.end)||
    intent.start<0||intent.end<intent.start||intent.end>promptLength(parts)||
    intent.mode==='mention'&&(intent.end!==intent.start+1||!promptMention(parts,{start:intent.end,end:intent.end})))return null;
  return {promptParts:splicePrompt(parts,intent.start,intent.end,[{type:'reference',referenceId}]),caret:{start:intent.start+1,end:intent.start+1}};
}
export function splicePrompt(parts:CorePromptPart[],start:number,end:number,insert:CorePromptPart[]):CorePromptPart[]{
  let cursor=0;const before:CorePromptPart[]=[],after:CorePromptPart[]=[];
  for(const part of parts){
    const length=part.type==='text'?part.text.length:1,next=cursor+length;
    if(next<=start)before.push(part);
    else if(cursor<start&&part.type==='text')before.push({type:'text',text:part.text.slice(0,start-cursor)});
    if(cursor>=end)after.push(part);
    else if(next>end&&part.type==='text')after.push({type:'text',text:part.text.slice(end-cursor)});
    cursor=next;
  }
  return normalizePrompt([...before,...insert,...after]);
}
export function cleanPrompt(parts:CorePromptPart[],configuration:CanvasGenerationGetResponse){
  const referenceIds=new Set(configuration.references.map(r=>r.id));
  return normalizePrompt(parts.filter(p=>p.type!=='reference'||referenceIds.has(p.referenceId)));
}
export function retainPrompt(parts:CorePromptPart[],referenceIds:Set<string>,caret:{start:number;end:number}){
  let cursor=0,start=caret.start,end=caret.end;
  for(const part of parts){
    const count=part.type==='text'?part.text.length:1;
    if(part.type==='reference'&&!referenceIds.has(part.referenceId)){
      if(cursor<caret.start)start--;if(cursor<caret.end)end--;
    }
    cursor+=count;
  }
  const promptParts=normalizePrompt(parts.filter(p=>p.type!=='reference'||referenceIds.has(p.referenceId))),size=promptLength(promptParts);
  return {promptParts,caret:{start:Math.max(0,Math.min(size,start)),end:Math.max(0,Math.min(size,end))}};
}
export function sameBaseline(left:CanvasGenerationGetResponse,right:CanvasGenerationGetResponse){
  return left.projectId===right.projectId&&left.nodeId===right.nodeId&&(left.spec?.id??null)===(right.spec?.id??null)&&
    (left.node?.kind!=='motion'||JSON.stringify(generationValues(left))===JSON.stringify(generationValues(right)))&&
    left.expectedVersions.length===right.expectedVersions.length&&left.expectedVersions.every(v=>right.expectedVersions.some(n=>
      n.id===v.id&&n.objectType===v.objectType&&n.revision===v.revision));
}
/** Adopted output may change the node revision without changing editable generation input. */
export function resultOnlyBaselineChange(left:CanvasGenerationGetResponse,right:CanvasGenerationGetResponse){
  if(left.projectId!==right.projectId||left.nodeId!==right.nodeId||right.changeCursor<left.changeCursor||
    left.node.currentResultVersionId===right.node.currentResultVersionId||!left.spec||!right.spec||
    left.references.some(r=>r.sourceNodeId===left.nodeId)||right.references.some(r=>r.sourceNodeId===right.nodeId))return false;
  const nodeInput=(node:CanvasGenerationGetResponse['node'])=>{
    const {revision:_revision,updatedAt:_updated,currentResultVersionId:_result,selectionRevision:_selection,...rest}=node;
    return {...rest,binding:{...node.binding,role:['empty','generation'].includes(node.binding.role)?'generation':node.binding.role}};
  };
  return stableJson(left.spec)===stableJson(right.spec)&&stableJson(left.references)===stableJson(right.references)&&
    stableJson(nodeInput(left.node))===stableJson(nodeInput(right.node));
}

/** Other confirmed edits require the original command and receipt to bridge versions. */
export function receiptBridges(base:CanvasGenerationGetResponse,next:CanvasGenerationGetResponse,command:CommandsCommand,receipt:CommandsReceipt){
  if(base.projectId!==command.projectId||next.projectId!==base.projectId||next.nodeId!==base.nodeId||receipt.outcome==='rejected')return false;
  const versions=structuredClone(base.expectedVersions);
  for(const expected of command.expectedVersions){
    const previous=versions.find(v=>v.id===expected.id&&v.objectType===expected.objectType);
    if(previous&&previous.revision!==expected.revision)return false;
  }
  for(const change of receipt.changes){
    const previous=versions.find(v=>v.id===change.id&&v.objectType===change.objectType);
    if(previous){if(change.revision===null)return false;previous.revision=change.revision}
    else if(change.objectType==='generation_spec'&&change.id===next.spec?.id&&change.action==='created')
      versions.push({objectType:'generation_spec',id:change.id,revision:change.revision!});
  }
  return versions.length===next.expectedVersions.length&&versions.every(v=>next.expectedVersions.some(n=>
    n.id===v.id&&n.objectType===v.objectType&&n.revision===v.revision));
}

export interface GenerationDraft {
  base:CanvasGenerationGetResponse;values:GenerationValues;caret:{start:number;end:number};
  status:'saved'|'dirty'|'saving'|'conflict'|'error'|'unknown';appliedOperations:string[];
  submitted:Extract<CommandsCommand,{command:'generation.save'}>|null;
}
export function newGenerationDraft(base:CanvasGenerationGetResponse):GenerationDraft{
  const values=generationValues(base),end=promptLength(values.promptParts);
  return {base,values,caret:{start:end,end},status:'saved',appliedOperations:[],submitted:null};
}
function stableJson(value:unknown):string{
  return JSON.stringify(value,(_key,item)=>item&&typeof item==='object'&&!Array.isArray(item)?
    Object.fromEntries(Object.keys(item).sort().map(key=>[key,item[key]])):item);
}
export const draftDirty=(draft:GenerationDraft)=>stableJson({...draft.values,promptParts:normalizePrompt(draft.values.promptParts)})!==
  stableJson({...generationValues(draft.base),promptParts:normalizePrompt(draft.base.spec?.promptParts??[])});

export class GenerationDraftStore {
  constructor(private root:string,private projectId:string,private storage:Pick<Storage,'getItem'|'setItem'|'removeItem'>=localStorage){}
  private key(id:string){return `opendirector:generation-draft:v1:${encodeURIComponent(this.root)}:${this.projectId}:${id}`}
  read(id:string):GenerationDraft|null{
    const raw=this.storage.getItem(this.key(id));if(!raw)return null;
    const value=JSON.parse(raw) as GenerationDraft;
    generationSaveCommand(value.base,value.values);
    if(value.base.projectId!==this.projectId||value.base.nodeId!==id||!value.caret||
      !Number.isSafeInteger(value.caret.start)||!Number.isSafeInteger(value.caret.end)||value.caret.start<0||value.caret.end<value.caret.start||
      !Array.isArray(value.appliedOperations)||value.appliedOperations.some(op=>typeof op!=='string')||
      !['saved','dirty','saving','conflict','error','unknown'].includes(value.status))throw new Error('提示词草稿身份或格式不匹配，原记录已保留。');
    if(value.submitted){checked('CommandsGenerationSaveCommand',value.submitted);
      if(value.submitted.projectId!==this.projectId||value.submitted.payload.nodeId!==id)throw new Error('提示词待核对请求身份不匹配。');
      value.status='unknown';
    }else if(value.status==='saving')value.status='error';
    return value;
  }
  write(id:string,value:GenerationDraft){this.storage.setItem(this.key(id),JSON.stringify(value))}
  remove(id:string){this.storage.removeItem(this.key(id))}
}

export function generationPlacement(node:Bounds,viewport:Viewport,canvas:Bounds,expanded:boolean,visible:Bounds=canvas){
  const scale=viewport.zoom,margin=16;
  if(!expanded)return {scale,width:720,height:280,
    left:canvas.x+viewport.x+(node.x+node.width/2-360)*scale,
    top:canvas.y+viewport.y+(node.y+node.height+18)*scale};
  const width=Math.max(1,Math.min(900,(visible.width-margin*2)/scale));
  const height=Math.max(1,Math.min(470,(visible.height-margin*2)/scale));
  return {scale,width,height,left:visible.x+(visible.width-width*scale)/2,top:visible.y+(visible.height-height*scale)/2};
}

/** A separate popup, above the composer when possible; never clipped by its scroll area. */
export function referencePickerPlacement(panel:Bounds,canvas:Bounds,scale:number){
  const margin=16,gap=12*scale,leftBound=canvas.x+margin,topBound=canvas.y+margin;
  const rightBound=canvas.x+canvas.width-margin,bottomBound=canvas.y+canvas.height-margin;
  let width=Math.max(1,Math.min(460*scale,rightBound-leftBound)),height=Math.max(1,Math.min(420*scale,bottomBound-topBound));
  let left=panel.x,top=topBound,side:'above'|'left'|'right'|'viewport'='above';
  const above=panel.y-gap-topBound;
  if(above>=Math.min(height,170*scale)){
    height=Math.min(height,above);top=panel.y-gap-height;
  }else {
    const leftSpace=panel.x-gap-leftBound,rightSpace=rightBound-panel.x-panel.width-gap;
    if(Math.max(leftSpace,rightSpace)>=Math.min(width,240*scale)){
      side=rightSpace>=leftSpace?'right':'left';width=Math.min(width,Math.max(leftSpace,rightSpace));
      left=side==='right'?panel.x+panel.width+gap:panel.x-gap-width;top=panel.y;
    }else side='viewport';
  }
  return {left:Math.max(leftBound,Math.min(rightBound-width,left)),top:Math.max(topBound,Math.min(bottomBound-height,top)),
    width:width/scale,height:height/scale,scale,side};
}

export const promptTokenKey=(part:Exclude<CorePromptPart,{type:'text'}>)=>part.type==='motion_library'?`library:${part.libraryId}:${part.version}`:part.referenceId;
