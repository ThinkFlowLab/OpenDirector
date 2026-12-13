import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {build} from 'vite';
async function bundle(path){const r=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:resolve(import.meta.dirname,path),formats:['es']}}});
  const out=(Array.isArray(r)?r[0]:r).output.find(x=>x.type==='chunk');return import('data:text/javascript;base64,'+Buffer.from(out.code).toString('base64'))}
const client=await bundle('../src/client/index.ts');
const {libraryRequest}=await bundle('../src/workbench/libraryRequests.ts');
const examples=JSON.parse(await readFile(resolve(import.meta.dirname,'../../../packages/contracts/examples/files.example.json'),'utf8'));
const fixture=name=>structuredClone(examples.valid.find(x=>x.name==='library-'+name).value);
const pid=fixture('ArchivePrepared').projectId,ids=fixture('ArchivePrepared').assetIds,other='00000000-0000-4000-8000-000000009999';

test('library summaries and archive tickets validate identity and bounded selections',async()=>{
  const previous=globalThis.fetch;
  const transport=handler=>{client.clearSession();globalThis.fetch=(url,o)=>url==='/api/v1/session'?Promise.resolve(Response.json({contractVersion:1,instanceId:pid,csrfToken:'x'.repeat(43)})):handler(url,o)};
  try{
    transport(async()=>Response.json(fixture('AssetSummaryResponse')));assert.equal((await client.assetQuery(pid,'asset.summary')).total,1);
    transport(async()=>{const v=fixture('AssetSummaryResponse');v.cover.asset.projectId=other;return Response.json(v)});
    await assert.rejects(client.assetQuery(pid,'asset.summary'),/不属于/);
    transport(async(url,o)=>{assert.equal(url,`/api/v1/projects/${pid}/assets/archive`);assert.deepEqual(JSON.parse(o.body),{contractVersion:1,assetIds:ids});assert.equal(o.headers.get('X-OpenDirector-CSRF'),'x'.repeat(43));return Response.json(fixture('ArchivePrepared'))});
    assert.equal((await client.prepareAssetArchive(pid,ids)).assetIds[0],ids[0]);
    for(const change of [v=>v.projectId=other,v=>v.assetIds=[other]]){
      transport(async()=>{const v=fixture('ArchivePrepared');change(v);return Response.json(v)});
      await assert.rejects(client.prepareAssetArchive(pid,ids),/身份不匹配/);
    }
    transport(async()=>{throw Error('must not send invalid requests')});
    await assert.rejects(client.prepareAssetArchive(pid,[]),/不符合约定/);
    await assert.rejects(client.prepareAssetArchive(pid,[...ids,...ids]),/不符合约定/);
  }finally{globalThis.fetch=previous}
});

test('library requests bound concurrent reads and discard an aborted queued read',async()=>{
  const abort=new AbortController(),pending=[],running=[];let count=0,peak=0;
  const reads=Array.from({length:7},(_,i)=>libraryRequest(i===5?abort.signal:new AbortController().signal,async()=>{
    count++;peak=Math.max(peak,count);running.push(i);await new Promise(resolve=>pending.push(resolve));count--;return i;
  }).catch(e=>e.name));
  abort.abort();await new Promise(resolve=>setImmediate(resolve));assert.equal(peak,4);
  while(pending.length){pending.shift()();await new Promise(resolve=>setImmediate(resolve))}
  const results=await Promise.all(reads);assert.equal(results[5],'AbortError');assert.ok(!running.includes(5));assert.equal(peak,4);
});
