import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {build} from 'vite';

async function moduleAt(path){
  const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
    lib:{entry:resolve(import.meta.dirname,path),formats:['es']}}});
  const output=(Array.isArray(result)?result[0]:result).output.find(chunk=>chunk.type==='chunk');
  return import('data:text/javascript;base64,'+Buffer.from(output.code).toString('base64'));
}
const model=await moduleAt('../src/workbench/referenceModel.ts'),client=await moduleAt('../src/client/index.ts');
const menus=await moduleAt('../src/workbench/menuGeometry.ts');
const fixture=JSON.parse(await readFile(resolve(import.meta.dirname,'../../../packages/contracts/examples/complete-project.example.json'),'utf8'));
const definitions=JSON.parse(await readFile(resolve(import.meta.dirname,'../../../packages/contracts/definitions/nodes.json'),'utf8'));
const targetKinds=definitions.filter(p=>p.capabilityKeys.includes('reference.add')&&
  (p.allowedBindings.some(role=>['text','empty','generation'].includes(role))||p.capabilityKeys.includes('generation.save'))).map(p=>p.kind);
const profiles=new Map(definitions.map(p=>[p.kind,{...p,referenceTargets:p.capabilityKeys.includes('reference.add')?targetKinds:undefined}]));

test('creation menu fits scaled dimensions and measured loading/content heights at canvas edges',()=>{
  const canvas={x:40,y:20,width:800,height:600};
  for(const scale of [.1,.25,.5,1,2,4])for(const direction of [undefined,'upstream','downstream'])for(const height of [60,240,800]){
    const result=menus.canvasMenuPlacement({x:835,y:615},canvas,scale,height,direction);
    assert.equal(result.scale,scale);
    assert.ok(result.left>=56&&result.top>=36);
    assert.ok(result.left+result.width*scale<=824+1e-6);
    assert.ok(result.top+Math.min(height,result.maxHeight)*scale<=604+1e-6);
    assert.equal(result.width,Math.min(224,768/scale));
  }
  const left=menus.canvasMenuPlacement({x:500,y:100},canvas,.5,240,'upstream');
  const right=menus.canvasMenuPlacement({x:500,y:100},canvas,.5,240,'downstream');
  assert.equal(left.left+left.width*.5,496);
  assert.equal(right.left,504);
  assert.equal(menus.canvasMenuPlacement({x:200,y:580},canvas,1,60).top,544);
  assert.equal(menus.canvasMenuPlacement({x:200,y:580},canvas,1,240).top,364);
});

test('reference projection allows cross-kind participants while preserving roles, locks and duplicate identities',()=>{
  const state=structuredClone(fixture),a=state.nodes.find(n=>n.kind==='image'),b=state.nodes.find(n=>n.kind==='video');
  assert.equal(model.connectionIssue(state,profiles,a.id,b.id),'REFERENCE_DUPLICATE');
  state.references=[];assert.equal(model.connectionIssue(state,profiles,a.id,b.id),null);
  assert.equal(model.connectionIssue(state,profiles,b.id,a.id),'CREATION_MODE_CONFLICT');
  a.binding.role='empty';a.currentResultVersionId=null;
  assert.equal(model.connectionIssue(state,profiles,b.id,a.id),null);
  b.locked=true;assert.equal(model.connectionIssue(state,profiles,a.id,b.id),'NODE_LOCKED');
  b.locked=false;assert.equal(model.connectionIssue(state,profiles,b.id,b.id),null);
  assert.equal(model.connectionIssue(state,profiles,'missing',b.id),'NOT_FOUND');
  // A registered additional source does not require a new fixed kind branch.
  const source=structuredClone(a);source.id='extension';source.kind='extension.scene';state.nodes.push(source);
  profiles.set(source.kind,{kind:source.kind,referenceTargets:['video']});
  assert.equal(model.connectionIssue(state,profiles,source.id,b.id),null);
});

test('reference revisions freeze targets while state cache keys ignore layout and track adopted content',()=>{
  const state=structuredClone(fixture),ref=state.references[0],spec=state.generationSpecs[0],target=state.nodes.find(n=>n.id===spec.ownerNodeId);
  const revisions=model.referenceVersions(state,target.id,ref.id);
  assert.deepEqual(revisions.map(v=>v.objectType),['node','generation_spec','reference']);
  assert.ok(!revisions.some(v=>v.objectType==='node'&&v.id===ref.sourceNodeId));
  const key=model.referenceKey(state,ref),source=state.nodes.find(n=>n.id===ref.sourceNodeId);
  source.title='moved';source.presentation.x+=200;source.revision++;
  assert.equal(model.referenceKey(state,ref),key);
  source.currentResultVersionId=state.resultVersions.find(r=>r.nodeId===source.id&&r.id!==source.currentResultVersionId).id;
  assert.notEqual(model.referenceKey(state,ref),key);
  assert.throws(()=>model.referenceVersions(state,target.id,'missing'));
  assert.deepEqual(model.connectedPosition({x:-100,y:50},{width:300,height:200},'upstream',96),{x:-496,y:-50});
  assert.deepEqual(model.connectedPosition({x:-100,y:50},{width:300,height:200},'downstream',96),{x:-4,y:-50});
  const placed=model.availableConnectedPosition({x:100,y:50},{width:300,height:200},[{x:100,y:0,width:300,height:1800}]);
  assert.ok(placed.y>1800&&placed.x===100);
});

test('motion editor inputs accept upstream and self references with the existing lock and duplicate rules',()=>{
  const state=structuredClone(fixture),source=state.nodes.find(n=>n.kind==='video');
  const motion={...structuredClone(source),id:'motion-node',kind:'motion',currentResultVersionId:null,
    binding:{role:'editor',documentId:'motion-document',generationSpecId:'motion-spec'}};
  state.nodes.push(motion);state.references=[];
  state.generationSpecs.push({...structuredClone(state.generationSpecs[0]),id:'motion-spec',ownerNodeId:motion.id,kind:'motion'});
  assert.equal(model.hasReferenceInput(motion),true);
  assert.equal(model.connectionIssue(state,profiles,source.id,motion.id),null);
  assert.equal(model.connectionIssue(state,profiles,motion.id,motion.id),null);
  assert.deepEqual(model.referenceVersions(state,motion.id).map(v=>[v.objectType,v.id]),
    [['node',motion.id],['generation_spec','motion-spec']]);
  state.references.push({targetSpecId:'motion-spec',sourceNodeId:source.id,role:'reference'});
  assert.equal(model.connectionIssue(state,profiles,source.id,motion.id),'REFERENCE_DUPLICATE');
  motion.locked=true;
  assert.equal(model.connectionIssue(state,profiles,source.id,motion.id),'NODE_LOCKED');
  const material=state.nodes.find(n=>n.kind==='image');
  assert.equal(model.hasReferenceInput(material),false);
  assert.equal(model.connectionIssue(state,profiles,motion.id,material.id),'CREATION_MODE_CONFLICT');
  assert.equal(model.hasReferenceInput(state.nodes.find(n=>n.kind==='subject')),false);
  assert.equal(model.hasReferenceInput(state.nodes.find(n=>n.kind==='timeline')),true);
});

function transport(handler){client.clearSession();globalThis.fetch=(url,options)=>url==='/api/v1/session'?
  Promise.resolve(Response.json({contractVersion:1,instanceId:fixture.project.id,csrfToken:'x'.repeat(43)})):handler(url,options)}
test('reference clients validate response project, target, specification and candidate direction',async()=>{
  const previous=globalThis.fetch,pid=fixture.project.id,ref=fixture.references[0],spec=fixture.generationSpecs[0],target=spec.ownerNodeId;
  const status={contractVersion:1,projectId:pid,changeCursor:1,targetNodeId:target,specId:spec.id,currentResultVersionId:null,
    items:[{reference:ref,targetNodeId:target,state:'unavailable',reason:'INPUT_NOT_READY',currentInput:null,usedInput:null}]};
  try{
    transport(async(url,options)=>{assert.equal(url,'/api/v1/query');assert.equal(options.headers.get('X-OpenDirector-CSRF'),'x'.repeat(43));return Response.json(status)});
    assert.equal((await client.readReferenceStatus(pid,target)).items[0].state,'unavailable');
    for(const alter of [s=>s.projectId=ref.id,s=>s.targetNodeId=ref.id,s=>s.specId=ref.id,s=>s.items[0].reference.projectId=ref.id]){
      transport(async()=>{const value=structuredClone(status);alter(value);return Response.json(value)});
      await assert.rejects(client.readReferenceStatus(pid,target),/不匹配/);
    }
    const candidate={contractVersion:1,projectId:pid,changeCursor:1,anchorNodeId:target,direction:'upstream',typeCandidates:[],nodeCandidates:[]};
    transport(async()=>Response.json(candidate));assert.equal((await client.readReferenceCandidates(pid,target,'upstream')).direction,'upstream');
    transport(async()=>Response.json({...candidate,direction:'downstream'}));
    await assert.rejects(client.readReferenceCandidates(pid,target,'upstream'),/不匹配/);
  }finally{globalThis.fetch=previous}
});
