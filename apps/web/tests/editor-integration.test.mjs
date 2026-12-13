import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {build} from 'vite';

async function bundle(entry){
  const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
    lib:{entry:resolve(import.meta.dirname,entry),formats:['es']}}});
  const output=(Array.isArray(result)?result[0]:result).output.find(c=>c.type==='chunk');
  return import('data:text/javascript;base64,'+Buffer.from(output.code).toString('base64'));
}
const client=await bundle('../src/client/index.ts');
const {EditorRegistry,EditorLifecycle}=await bundle('../src/workbench/editorRegistry.ts');
const {renderAdapter}=await bundle('./fixtures/editor-host.tsx');
const fixture=JSON.parse(await readFile(resolve(import.meta.dirname,'../../../packages/contracts/examples/complete-project.example.json'),'utf8'));
const other='10000000-0000-4000-8000-000000000099';
function documentValue(){
  const document=structuredClone(fixture.editorDocuments[0]),node=fixture.nodes.find(n=>n.id===document.ownerNodeId);
  return {contractVersion:1,projectId:document.projectId,changeCursor:4,nodeId:node.id,nodeRevision:node.revision,
    documentId:document.id,document,context:{documentId:document.id,kind:document.kind,revision:document.revision,
      primary:node.binding.documentId===document.id,editor:null,editable:false,editingReason:'not_implemented',
      operations:[{key:'document.get',available:true,reason:null}]}};
}
function transport(value,requests=[]){
  client.clearSession();globalThis.fetch=async(url,options)=>{
    if(url==='/api/v1/session')return Response.json({contractVersion:1,instanceId:fixture.project.id,csrfToken:'s'.repeat(43)});
    requests.push({url,body:JSON.parse(options.body)});
    return typeof value==='function'?value(url,options):Response.json(value);
  };
}

test('custom kind/operation adapter registers without modifying the host or mutating records',()=>{
  const registry=new EditorRegistry(),node={...structuredClone(fixture.nodes[0]),kind:'test.director'};
  const before=structuredClone(node),component=({node,document})=>`${node.id}:${document.data.title}`;
  registry.register('test.director','test.scene.edit',{render:component},node=>!node.locked);
  assert.equal(registry.resolve(node,'test.scene.edit').render({node,document:{data:{title:'第一幕'}}}),`${node.id}:第一幕`);
  assert.equal(registry.resolve(node,'content.preview'),null);
  assert.equal(registry.resolve({...node,locked:true},'test.scene.edit'),null);
  assert.equal(registry.resolve({...node,kind:'unknown'},'test.scene.edit'),null);
  assert.throws(()=>registry.register('test.director','test.scene.edit',{}),/重复/);
  assert.throws(()=>registry.register('','test.scene.edit',{}),/声明/);
  assert.deepEqual(node,before);
});

test('the actual React host renders a registered custom component and an explicit unavailable fallback',()=>{
  const node={...structuredClone(fixture.nodes[0]),kind:'test.director'},asset=fixture.assets[0];
  const html=renderAdapter({node,asset,id:'test-preview',nodeId:node.id,operationKey:'test.scene.edit'});
  assert.ok(html.includes(`data-editor-node="${node.id}"`));assert.ok(html.includes(asset.name));
  assert.match(renderAdapter({node:{...node,kind:'test.unknown'},asset,id:'test-preview',nodeId:node.id}),/暂不支持内容预览/);
});

test('save coordination stops on a failed draft, preserves replacement guards and avoids own-save recursion',async()=>{
  const lifecycle=new EditorLifecycle(),calls=[];
  let dirty=true;
  const old=lifecycle.register('test.scene.save',async()=>{calls.push('old');return false});
  lifecycle.register('test.scene.save',async()=>{calls.push('scene');return !dirty});old();
  lifecycle.register('node.save_text',async()=>{calls.push('text')});
  lifecycle.register('generation.save',async()=>{calls.push('prompt')});
  assert.equal(await lifecycle.prepare(),false);assert.deepEqual(calls,['scene']);
  calls.length=0;dirty=false;
  assert.equal(await lifecycle.prepare({except:['test.scene.save']}),true);assert.deepEqual(calls,['text','prompt']);
  calls.length=0;
  await lifecycle.prepare({only:['generation.save']});assert.deepEqual(calls,['prompt']);
  const dispose=lifecycle.register('test.reject',async()=>{throw new Error('VERSION_CONFLICT')});
  await assert.rejects(lifecycle.prepare(),/VERSION_CONFLICT/);dispose();
  assert.equal(await lifecycle.prepare(),true);
});

test('a registered domain draft participates in actual workspace switching and save exclusions',async()=>{
  const previous=globalThis.fetch,workspace=new client.WorkspaceController();
  let requests=0,checks=0;
  try{
    globalThis.fetch=async()=>{requests++;throw new Error('unexpected request')};
    const unregister=workspace.setEditorGuard('test.scene.save',async()=>{checks++;return false});
    assert.equal(await workspace.select(other),false);assert.equal(checks,1);assert.equal(requests,0);
    assert.equal(await workspace.prepareContent(['test.scene.save']),true);
    unregister();assert.equal(await workspace.prepareContent(),true);
  }finally{await workspace.disconnect();globalThis.fetch=previous}
});

test('owned document public read supplies domain save versions and rejects crossed identities',async()=>{
  const previous=globalThis.fetch,base=documentValue(),requests=[];
  try{
    transport(base,requests);
    const value=await client.readEditorDocument(base.projectId,base.nodeId,base.documentId,base.document.revision);
    assert.deepEqual(requests,[{url:'/api/v1/query',body:{contractVersion:1,projectId:base.projectId,query:'document.get',
      payload:{nodeId:base.nodeId,documentId:base.documentId,revision:base.document.revision}}}]);
    assert.deepEqual(client.editorVersions(value),[{objectType:'node',id:base.nodeId,revision:base.nodeRevision},
      {objectType:'editor_document',id:base.documentId,revision:base.document.revision}]);
    for(const alter of [v=>v.projectId=other,v=>v.nodeId=other,v=>v.documentId=other,v=>v.document.id=other,
      v=>v.document.ownerNodeId=other,v=>v.document.projectId=other,v=>v.context.documentId=other,
      v=>v.context.revision++,v=>v.context.kind=v.context.kind==='subject'?'timeline':'subject']){
      const value=structuredClone(base);alter(value);transport(value);
      await assert.rejects(client.readEditorDocument(base.projectId,base.nodeId,base.documentId),/不匹配/);
    }
    transport(base);
    await assert.rejects(client.readEditorDocument(base.projectId,base.nodeId,base.documentId,base.document.revision+1),/不匹配/);
  }finally{globalThis.fetch=previous}
});

test('document session rejects late loads after switching or closing and protects its baseline',async()=>{
  const previous=globalThis.fetch,base=documentValue(),session=new client.EditorDocumentSession();
  try{
    transport(base);const loaded=await session.load(base.projectId,base.nodeId,base.documentId);
    assert.equal(session.matches(base),true);loaded.document.revision++;
    assert.equal(session.baseline.document.revision,base.document.revision);
    const changed=structuredClone(base);changed.nodeRevision++;
    assert.equal(session.matches(changed),false);
    let release;
    transport(()=>new Promise(resolve=>release=()=>resolve(Response.json(base))));
    const slow=session.load(base.projectId,base.nodeId,base.documentId);
    const rejected=assert.rejects(slow,error=>error.name==='AbortError');
    while(!release)await new Promise(resolve=>setTimeout(resolve,0));
    transport(base);await session.load(base.projectId,base.nodeId,base.documentId);release();await rejected;
    transport(()=>new Promise(resolve=>release=()=>resolve(Response.json(base))));release=null;
    const closing=session.load(base.projectId,base.nodeId,base.documentId);
    const closed=assert.rejects(closing,error=>error.name==='AbortError');
    while(!release)await new Promise(resolve=>setTimeout(resolve,0));
    session.close();release();await closed;assert.equal(session.baseline,null);
  }finally{session.close();globalThis.fetch=previous}
});
