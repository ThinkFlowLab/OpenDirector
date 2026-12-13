import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {build} from 'vite';

const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:resolve(import.meta.dirname,'../src/client/index.ts'),formats:['es']}}});
const output=(Array.isArray(result)?result[0]:result).output.find(chunk=>chunk.type==='chunk');
const client=await import('data:text/javascript;base64,'+Buffer.from(output.code).toString('base64'));
const fixtures=JSON.parse(await readFile(resolve(import.meta.dirname,'../../../packages/contracts/examples/files.example.json'),'utf8'));
const fixture=name=>structuredClone(fixtures.valid.find(x=>x.name===`asset-browse-${name}-response`).value);
const projectId=fixture('AssetList').projectId,assetId=fixture('AssetGet').assetId;
const other='00000000-0000-4000-8000-000000009999';
function transport(handler){client.clearSession();globalThis.fetch=(url,options)=>url==='/api/v1/session'?
  Promise.resolve(Response.json({contractVersion:1,instanceId:projectId,csrfToken:'x'.repeat(43)})):handler(url,options)}

test('asset queries share checked contracts and reject mismatched project and asset identities',async()=>{
  const previous=globalThis.fetch;
  try{
    transport(async(url,options)=>{
      assert.equal(url,'/api/v1/query');assert.equal(options.credentials,'same-origin');assert.equal(options.headers.get('X-OpenDirector-CSRF'),'x'.repeat(43));
      const query=JSON.parse(options.body);return Response.json(fixture({'asset.list':'AssetList','asset.get':'AssetGet','asset.usages':'AssetUsages'}[query.query]));
    });
    assert.equal((await client.assetQuery(projectId,'asset.list')).total,1);
    assert.equal((await client.assetQuery(projectId,'asset.get',{assetId})).entry.asset.id,assetId);
    assert.equal((await client.assetQuery(projectId,'asset.usages',{assetId})).assetId,assetId);
    for(const alter of [v=>v.projectId=other,v=>v.entry.asset.projectId=other,v=>v.assetId=other,v=>v.entry.asset.id=other]){
      transport(async()=>{const value=fixture('AssetGet');alter(value);return Response.json(value)});
      await assert.rejects(client.assetQuery(projectId,'asset.get',{assetId}),/不匹配|不属于/);
    }
    transport(async()=>Response.json({contractVersion:1,code:'SNAPSHOT_CHANGED',message:'changed',capability:null,path:''},{status:409}));
    await assert.rejects(client.assetQuery(projectId,'asset.list'),e=>e instanceof client.SubmissionError&&e.code==='SNAPSHOT_CHANGED');
  }finally{globalThis.fetch=previous}
});

test('file inspection checks actual bytes through HEAD and distinguishes missing and corrupt content',async()=>{
  const previous=globalThis.fetch;
  try{
    for(const [status,state] of [[200,'available'],[404,'missing'],[409,'corrupt']]){
      transport(async(url,options)=>{assert.equal(options.method,'HEAD');assert.ok(url.endsWith('/content'));return new Response(null,{status})});
      assert.equal(await client.inspectAssetFile(projectId,assetId),state);
    }
    transport(async()=>new Response(null,{status:503}));
    await assert.rejects(client.inspectAssetFile(projectId,assetId),/无法核验/);
  }finally{globalThis.fetch=previous}
});
