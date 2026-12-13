import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
import {resolve} from 'node:path';
const out=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:resolve(import.meta.dirname,'../src/workbench/assistantComposer.ts'),formats:['es']}}});
const c=(Array.isArray(out)?out[0]:out).output.find(c=>c.type==='chunk');
const m=await import('data:text/javascript;base64,'+Buffer.from(c.code).toString('base64'));
const node={type:'reference',nodeId:'n1',label:'视频1',kind:'video'},skill={type:'skill',skillId:'s1',version:2,label:'规范'};
test('ordered wire representation keeps repeated mention positions but deduplicates reference identity',()=>{
 const value=m.resolveComposer([{type:'text',text:'根据'},node,{type:'text',text:'和'},node,skill]);
 assert.equal(value.text,'根据【参考：视频1】和【参考：视频1】【技能：规范】');assert.deepEqual(value.references,[{nodeId:'n1',resultVersionId:null}]);assert.deepEqual(value.skill,{skillId:'s1',version:2});
 assert.throws(()=>m.resolveComposer([skill,skill]),/一个技能/);
});
test('caret reentry handles both symbols and refuses selection or moving before trigger',()=>{
 for(const s of ['@','$']){const p=[{type:'text',text:'前'+s+'后'}];assert.equal(m.assistantMention(p,{start:1,end:1}),null);assert.equal(m.assistantMention(p,{start:1,end:2}),null);const at=m.assistantMention(p,{start:2,end:2});assert.equal(at.start,1);assert.deepEqual(m.mentionQuery(p,at),{symbol:s,search:''})}
});
test('replacement is snapshot-bound and retains ordinary text plus one active skill',()=>{
 const p=[skill,{type:'text',text:'前$后'}],wire=m.displayParts(p),at=m.assistantMention(wire,{start:3,end:3});
 const next=m.insertAssistantToken(p,{...skill,skillId:'s2',label:'另一规范'},at);
 assert.deepEqual(next.parts,[{type:'text',text:'前'},{...skill,skillId:'s2',label:'另一规范'},{type:'text',text:'后'}]);assert.deepEqual(next.caret,{start:2,end:2});
 assert.equal(m.insertAssistantToken([{type:'text',text:'已更改'}],node,at),null);
});

test('draft comparison ignores JSON member order while preserving token order and values',()=>{
 const a={parts:[node,skill],modelId:null,mode:'write'},b={mode:'write',modelId:null,parts:[{label:node.label,kind:node.kind,nodeId:node.nodeId,type:'reference'},{version:2,label:'规范',skillId:'s1',type:'skill'}]};
 assert.equal(m.composerSignature(a),m.composerSignature(b));assert.notEqual(m.composerSignature(a),m.composerSignature({...b,parts:[skill,node]}));
});
