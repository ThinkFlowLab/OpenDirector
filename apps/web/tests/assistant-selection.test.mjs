import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
const result=await build({configFile:false,logLevel:'silent',build:{write:false,lib:{entry:'apps/web/src/workbench/assistantSelection.ts',formats:['es'],fileName:'selection'},minify:false}});
const m=await import('data:text/javascript;base64,'+Buffer.from((Array.isArray(result)?result[0]:result).output[0].code).toString('base64'));
const composer=await build({configFile:false,logLevel:'silent',build:{write:false,lib:{entry:'apps/web/src/workbench/assistantComposer.ts',formats:['es'],fileName:'composer'},minify:false}});
const {resolveComposer}=await import('data:text/javascript;base64,'+Buffer.from((Array.isArray(composer)?composer[0]:composer).output[0].code).toString('base64'));
const node=(id,kind='text')=>({id,kind,title:id}),token=id=>({type:'reference',nodeId:id,label:id,kind:'text'});
test('click additions retain order; bulk additions use stable canvas order and duplicates disappear',()=>{
 assert.deepEqual(m.orderCanvasSelection(['b'],['a','b','c','a']),['b','a','c']);
 const prior=['b','a'];assert.equal(m.orderCanvasSelection(prior,['a','b']),prior);
 assert.deepEqual(m.orderCanvasSelection(prior,['a','c']),['a','c']);
});
test('eligible persisted node identities deduplicate against manual references without reading contents',()=>{
 const nodes=new Map(['text','image','video','audio','motion','timeline','subject','group'].map(id=>[id,node(id,id)]));
 assert.deepEqual(m.selectionReferences([...nodes.keys(),'missing','image'],nodes,[token('text')]).map(t=>t.nodeId),['image','video','audio','motion','timeline']);
});
test('one batch preserves text, skill, existing references and inserts at selection end, never replacing text',()=>{
 const skill={type:'skill',skillId:'s',version:1,label:'规范'},parts=[{type:'text',text:'前后'},skill,token('a')];
 const out=m.insertSelectionReferences(parts,[token('a'),token('b'),token('c')],1);
 assert.deepEqual(out.parts,[{type:'text',text:'前'},token('b'),token('c'),{type:'text',text:'后'},skill,token('a')]);
 assert.deepEqual(out.caret,{start:3,end:3});assert.deepEqual(out.tokens.map(t=>t.nodeId),['b','c']);assert.equal(parts[0].text,'前后');
});
test('fallback clamps positions and never splits a grapheme including emoji and combining sequences',()=>{
 const parts=[{type:'text',text:'前👨‍👩‍👧‍👦é后'}];
 assert.equal(m.selectionInsertionPoint(parts,2),12);assert.equal(m.selectionInsertionPoint(parts,13),14);
 assert.equal(m.selectionInsertionPoint(parts,NaN),15);assert.equal(m.selectionInsertionPoint(parts,-1),0);
});
test('confirmation allows more than 64 tags; existing save/send resolution retains its limit',()=>{
 for(const count of [1,32,64,65,128]){
  const out=m.insertSelectionReferences([{type:'text',text:'比较'}],Array.from({length:count},(_,i)=>token('n'+i)),2);
  assert.equal(out.tokens.length,count);assert.equal(out.parts.length,count+1);
  if(count>64)assert.throws(()=>resolveComposer(out.parts),/64/);else assert.equal(resolveComposer(out.parts).references.length,count);
 }
});
