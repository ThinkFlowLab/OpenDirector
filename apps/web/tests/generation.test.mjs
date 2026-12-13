import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {build} from 'vite';

const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:resolve(import.meta.dirname,'../src/client/index.ts'),formats:['es']}}});
const output=(Array.isArray(result)?result[0]:result).output.find(c=>c.type==='chunk');
const client=await import('data:text/javascript;base64,'+Buffer.from(output.code).toString('base64'));
const fixture=JSON.parse(await readFile(resolve(import.meta.dirname,'../../../packages/contracts/examples/complete-project.example.json'),'utf8'));
const operationId='10000000-0000-4000-8000-000000000001';

test('generation catalog keeps configuration and execution distinct and rejects mixed identities',async()=>{
  const previous=globalThis.fetch;
  const examples=JSON.parse(await readFile(resolve(import.meta.dirname,'../../../packages/contracts/examples/canvas.example.json'),'utf8'));
  const value=examples.valid.find(e=>e.name==='generation-catalog-metadata-without-executor').value;
  try{
    transport(value);
    const catalog=await client.readGenerationCatalog(value.projectId,value.nodeId);
    assert.equal(catalog.items[0].hasKey,true);
    assert.deepEqual(catalog.items[0].capabilities[0].execution,{available:false,reason:'EXECUTOR_UNAVAILABLE'});
    for(const change of ['project','node','duplicate','default','kind']){
      const bad=structuredClone(value);
      if(change==='project')bad.projectId=operationId;
      if(change==='node')bad.nodeId=operationId;
      if(change==='duplicate')bad.items.push(structuredClone(bad.items[0]));
      if(change==='default')bad.defaultModelConfigId=operationId;
      if(change==='kind')bad.items[0].capabilities[0].kind='image';
      transport(bad);await assert.rejects(client.readGenerationCatalog(value.projectId,value.nodeId));
    }
  }finally{globalThis.fetch=previous;client.clearSession()}
});

function configuration(configured=false){
  const spec=configured?structuredClone(fixture.generationSpecs[0]):null;
  const node=structuredClone(fixture.nodes.find(n=>configured?n.id===spec.ownerNodeId:n.kind==='text'));
  return {contractVersion:1,projectId:fixture.project.id,changeCursor:4,nodeId:node.id,node,spec,
    references:configured?structuredClone(fixture.references.filter(r=>r.targetSpecId===spec.id)):[],
    expectedVersions:[{objectType:'node',id:node.id,revision:node.revision},
      ...(spec?[{objectType:'generation_spec',id:spec.id,revision:spec.revision}]:[])],
    operations:[{key:'generation.save',available:true,reason:null}],
    modelAvailability:{available:false,reason:spec?'model_unavailable':'not_configured'}};
}
function transport(value,requests=[]){
  client.clearSession();globalThis.fetch=async(url,options)=>{
    if(url==='/api/v1/session')return Response.json({contractVersion:1,instanceId:fixture.project.id,csrfToken:'s'.repeat(43)});
    requests.push({url,body:JSON.parse(options.body)});return Response.json(value);
  };
}

test('configuration reads do not write and save envelopes freeze an explicit empty baseline',async()=>{
  const previous=globalThis.fetch,value=configuration(),requests=[];
  try{
    transport(value,requests);
    const read=await client.readGenerationConfiguration(value.projectId,value.nodeId);
    assert.deepEqual(requests,[{url:'/api/v1/query',body:{contractVersion:1,projectId:value.projectId,query:'generation.get',payload:{nodeId:value.nodeId}}}]);
    const values={promptParts:[{type:'text',text:'  提示词\n'}],modelBinding:null,parameterSchemaKey:null,parameters:{}};
    const command=client.generationSaveCommand(read,values,operationId);
    assert.equal(command.command,'generation.save');assert.equal(command.payload.specId,null);
    assert.deepEqual(command.expectedVersions,value.expectedVersions);
    const scoped=client.generationSaveCommand(read,{...values,nodeId:operationId,specId:operationId},operationId);
    assert.equal(scoped.payload.nodeId,value.nodeId);assert.equal(scoped.payload.specId,null);
    values.promptParts[0].text='later edit';read.expectedVersions[0].revision++;
    assert.equal(command.payload.promptParts[0].text,'  提示词\n');
    assert.equal(command.expectedVersions[0].revision,value.node.revision);
    assert.throws(()=>client.generationSaveCommand(read,values,operationId),/版本不匹配/);
  }finally{globalThis.fetch=previous}
});

test('opaque saved model blocks and reference token identities roundtrip without rewriting',async()=>{
  const previous=globalThis.fetch,value=configuration(true);
  try{
    transport(value);const read=await client.readGenerationConfiguration(value.projectId,value.nodeId);
    const {promptParts,modelBinding,parameterSchemaKey,parameters}=read.spec;
    const command=client.generationSaveCommand(read,{promptParts,modelBinding,parameterSchemaKey,parameters},operationId);
    assert.equal(command.payload.specId,value.spec.id);
    for(const key of ['promptParts','modelBinding','parameterSchemaKey','parameters'])assert.deepEqual(command.payload[key],value.spec[key]);
    assert.deepEqual(command.expectedVersions,value.expectedVersions);
    assert.ok(!('references' in command.payload));
  }finally{globalThis.fetch=previous}
});

test('configuration client refuses crossed node/spec/reference identities and stale baselines',async()=>{
  const previous=globalThis.fetch,base=configuration(true),other='10000000-0000-4000-8000-000000000099';
  try{
    for(const alter of [v=>v.projectId=other,v=>v.nodeId=other,v=>v.node.id=other,v=>v.node.projectId=other,
      v=>v.spec.ownerNodeId=other,v=>v.spec.id=other,v=>v.spec.projectId=other,
      v=>v.expectedVersions[0].revision++,v=>v.expectedVersions.push(v.expectedVersions[0]),
      v=>v.references[0].targetSpecId=other,v=>v.references[0].projectId=other,v=>v.references.push(v.references[0])]){
      const value=structuredClone(base);alter(value);transport(value);
      await assert.rejects(client.readGenerationConfiguration(base.projectId,base.nodeId),/不匹配/);
    }
  }finally{globalThis.fetch=previous}
});
