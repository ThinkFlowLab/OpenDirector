import type {AssistantComposerPart,AssistantComposerParts,AssistantComposerDraft,CorePromptPart} from '@opendirector/contracts';
import {promptLength,promptSnapshot,splicePrompt,promptTokenKey,type PromptReferenceInsertion} from './generationModel';
export const emptyAssistantDraft=():AssistantComposerDraft=>({parts:[],modelId:null,mode:'write'});
export const partKey=(p:Exclude<AssistantComposerPart,{type:'text'}>)=>p.type==='reference'?'node:'+p.nodeId:p.type==='motion_library'?`library:${p.libraryId}:${p.version}`:`skill:${p.skillId}:${p.version}`;
export function displayParts(parts:AssistantComposerParts):CorePromptPart[]{return parts.map(p=>p.type==='text'?p:{type:'reference',referenceId:partKey(p)})}
export function fromDisplay(parts:CorePromptPart[],tokens:Map<string,Exclude<AssistantComposerPart,{type:'text'}>>):AssistantComposerParts{
  return parts.map(p=>p.type==='text'?p:tokens.get(promptTokenKey(p))).filter((p):p is AssistantComposerPart=>!!p);
}
export function resolveComposer(parts:AssistantComposerParts){
  const references:{nodeId:string;resultVersionId:null}[]=[],motionLibraries:{libraryId:string;version:number}[]=[];let skill:{skillId:string;version:number}|null=null;
  const text=parts.map(p=>{if(p.type==='text')return p.text;
    if(p.type==='skill'){if(skill)throw Error('每次输入只能选择一个技能。');skill={skillId:p.skillId,version:p.version};return `【技能：${p.label}】`}
    if(p.type==='motion_library'){if(!motionLibraries.some(r=>r.libraryId===p.libraryId&&r.version===p.version))motionLibraries.push({libraryId:p.libraryId,version:p.version});return `【动效库：${p.label}】`}
    if(!references.some(r=>r.nodeId===p.nodeId))references.push({nodeId:p.nodeId,resultVersionId:null});return `【参考：${p.label}】`;
  }).join('');if(references.length+motionLibraries.length>64)throw Error('单次最多引用 64 个节点或动效库版本。');return {text,references,skill,...(motionLibraries.length?{motionLibraries}:{})};
}
export function assistantMention(parts:CorePromptPart[],caret:{start:number;end:number}):PromptReferenceInsertion|null{
  if(caret.start!==caret.end)return null;let at=0;
  for(const p of parts){const n=p.type==='text'?p.text.length:1;
    if(p.type==='text'&&caret.start>at&&caret.start<=at+n){const before=p.text.slice(0,caret.start-at),m=/([@$])([^\s@$]*)$/.exec(before);
      const hash=/(?:^|\s)(#[^\s#@$]*)$/.exec(before);
      if(hash)return {start:caret.start-hash[1].length,end:caret.start,snapshot:promptSnapshot(parts),mode:'mention'};
      if(m)return {start:caret.start-m[0].length,end:caret.start,snapshot:promptSnapshot(parts),mode:'mention'};return null}
    at+=n;
  }return null;
}
export function mentionQuery(parts:CorePromptPart[],intent:PromptReferenceInsertion){let at=0;let value='';for(const p of parts){const n=p.type==='text'?p.text.length:1;if(p.type==='text')value+=p.text.slice(Math.max(0,intent.start-at),Math.max(0,intent.end-at));at+=n}return {symbol:value[0],search:value.slice(1)}}
export function insertAssistantToken(parts:AssistantComposerParts,token:Exclude<AssistantComposerPart,{type:'text'}>,intent:PromptReferenceInsertion){
  const wire=displayParts(parts);if(promptSnapshot(wire)!==intent.snapshot)return null;
  const key=partKey(token),tokens=new Map(parts.filter((p):p is Exclude<AssistantComposerPart,{type:'text'}>=>p.type!=='text').map(p=>[partKey(p),p]));tokens.set(key,token);
  let at=0,start=intent.start,end=intent.end;
  const retained=token.type==='skill'?wire.filter(p=>{const n=p.type==='text'?p.text.length:1;const remove=p.type==='reference'&&p.referenceId.startsWith('skill:');if(remove){if(at<start)start--;if(at<end)end--}at+=n;return !remove}):wire;
  const duplicate=token.type==='motion_library'&&parts.some(p=>p.type!=='text'&&partKey(p)===key);
  const next=splicePrompt(retained,start,end,duplicate?[]:[{type:'reference',referenceId:key}]),nextAt=start+(duplicate?0:1);
  return {parts:fromDisplay(next,tokens),caret:{start:nextAt,end:nextAt}};
}
export const composerLength=(parts:AssistantComposerParts)=>promptLength(displayParts(parts));

/** Object field order is not part of a draft identity; ordered parts remain significant. */
export function composerSignature(value:unknown):string{
  function canonical(v:unknown):unknown{if(Array.isArray(v))return v.map(canonical);if(v&&typeof v==='object')return Object.fromEntries(Object.entries(v).sort(([a],[b])=>a.localeCompare(b)).map(([k,x])=>[k,canonical(x)]));return v}
  return JSON.stringify(canonical(value));
}
