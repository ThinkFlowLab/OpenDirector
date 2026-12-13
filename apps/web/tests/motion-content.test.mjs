import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
import {resolve} from 'node:path';
const output=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:resolve(import.meta.dirname,'../src/workbench/motionContentModel.ts'),formats:['es']}}});
const chunk=(Array.isArray(output)?output[0]:output).output.find(v=>v.type==='chunk');
const {contentDraft,contentOperation,contentFieldKey}=await import('data:text/javascript;base64,'+Buffer.from(chunk.code).toString('base64'));
const text={path:[4],label:'文案',kind:'text',value:'原文',maxLength:1024};
const content={calls:[{op:'text',args:['title',0,50,32,'原文','#ffffff']},{op:'tween',args:['title','opacity',0,1,0,30,'linear']}],items:[]};
const item={id:'title:text:0',layerId:'title',label:'文字',callIndex:0,fields:[text]};
test('literal content edit preserves unrelated animation and encodes hostile text as data',()=>{
 const before=structuredClone(content),draft=contentDraft(item);assert.equal(contentOperation(content,item,draft,'sha256:base'),null);
 draft[contentFieldKey(text)]='文字 ");fetch("network");\n<script>';
 const op=contentOperation(content,item,draft,'sha256:base');assert.equal(op.key,'patch');assert.equal(op.patch.baseFingerprint,'sha256:base');
 const calls=[];const api=new Proxy({}, {get:(_,op)=>(...args)=>calls.push({op,args})});
 new Function('api',op.patch.source.replace('export default function motion(api)','function motion(api)')+';motion(api);')(api);
 assert.equal(calls[0].args[4],draft[contentFieldKey(text)]);assert.deepEqual(calls[1],content.calls[1]);assert.deepEqual(content,before);
});
test('invalid numeric, color, enum, and prototype paths never produce edits',()=>{
 for(const field of [{path:[3],label:'字号',kind:'number',value:32,minimum:1,maximum:512},{...text,kind:'color'},{...text,kind:'choice',options:[{value:'原文',label:'原文'}]}]){
  const row={...item,fields:[field]};const draft=contentDraft(row);draft[contentFieldKey(field)]='invalid';assert.throws(()=>contentOperation(content,row,draft,'base'));
 }
 const field={...text,path:['__proto__','polluted']};assert.throws(()=>contentOperation(content,{...item,fields:[field]},{[contentFieldKey(field)]:'yes'},'base'));assert.equal({}.polluted,undefined);
});
test('new style is appended only on an actual change',()=>{
 const field={path:[1,'fontWeight'],label:'字重',kind:'choice',value:700,options:[{value:400,label:'常规'},{value:700,label:'粗体'}]};
 const row={...item,callIndex:null,call:{op:'style',args:['title',{fontWeight:700}]},fields:[field]};const draft=contentDraft(row);
 assert.equal(contentOperation(content,row,draft,'base'),null);draft[contentFieldKey(field)]='400';assert.match(contentOperation(content,row,draft,'base').patch.source,/api.style\("title",\{"fontWeight":400\}\)/);
});
