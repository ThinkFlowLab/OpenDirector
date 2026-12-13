import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
import {resolve} from 'node:path';
const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:resolve(import.meta.dirname,'../src/workbench/nodeGeometry.ts'),formats:['es']}}});
const output=(Array.isArray(result)?result[0]:result).output.find(c=>c.type==='chunk');
const geo=await import('data:text/javascript;base64,'+Buffer.from(output.code).toString('base64'));
const groups=[{id:'a',parentGroupId:null,position:{x:-100,y:50}},{id:'b',parentGroupId:'a',position:{x:20,y:30}}];
const node=(id,groupId,x,y,visible=true)=>({id,presentation:{groupId,x,y,width:300,height:200,visible}});
const state={groups,nodes:[node('one','b',10,20),node('two','a',400,100),node('hidden','b',-5000,-5000,false),node('free',null,600,500)]};
test('nested group origins, negative positions and visual group bounds preserve world coordinates',()=>{
  assert.deepEqual(geo.groupOrigin(groups,'b'),{x:-80,y:80});
  assert.deepEqual(geo.worldPosition(state.nodes[0],groups),{x:-70,y:100});
  assert.deepEqual(geo.groupBounds(state,'b'),{x:-94,y:12,width:348,height:312});
  assert.deepEqual(geo.groupBounds({...state,nodes:[]},'b'),{x:-80,y:80,width:360,height:240});
  assert.throws(()=>geo.groupOrigin([{id:'x',parentGroupId:'x',position:{x:0,y:0}}],'x'));
});
test('group and descendant multi-selection moves each world object once',()=>{
  const roots=geo.movementRoots(state,['a','b','one','two','free']);
  assert.deepEqual(roots.groups.map(g=>g.id),['a']);assert.deepEqual(roots.nodes.map(n=>n.id),['free']);
  assert.deepEqual(geo.groupMembers(state,'a').map(n=>n.id),['one','two','hidden']);
  const child=geo.movementRoots(state,['b','two']);
  assert.deepEqual(child.groups.map(g=>g.id),['b']);assert.deepEqual(child.nodes.map(n=>n.id),['two']);
});

test('external titles are included in selection and fit bounds without moving stored body coordinates',()=>{
  const n=state.nodes[0];const bounds=geo.nodeBounds(n,groups);
  assert.deepEqual(bounds,{x:-70,y:68,width:300,height:232});
  assert.equal(n.presentation.y,20);
});
