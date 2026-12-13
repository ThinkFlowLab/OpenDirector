import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {build} from 'vite';

async function bundle(path){
  const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:resolve(import.meta.dirname,path),formats:['es']}}});
  const output=(Array.isArray(result)?result[0]:result).output.find(c=>c.type==='chunk');
  return import('data:text/javascript;base64,'+Buffer.from(output.code).toString('base64'));
}
const client=await bundle('../src/client/index.ts');
const geometry=await bundle('../src/workbench/searchGeometry.ts');
const examples=JSON.parse(await readFile(resolve(import.meta.dirname,'../../../packages/contracts/examples/canvas.example.json'),'utf8'));
const fixture=()=>structuredClone(examples.valid.find(x=>x.schema==='SearchResponse').value);
const pid=fixture().projectId,other='00000000-0000-4000-8000-000000009999';

test('node search uses checked public queries, session authentication and nested project identity validation',async()=>{
  const previous=globalThis.fetch;
  const transport=handler=>{client.clearSession();globalThis.fetch=(url,options)=>url==='/api/v1/session'?Promise.resolve(Response.json({contractVersion:1,instanceId:pid,csrfToken:'x'.repeat(43)})):handler(url,options)};
  try{
    transport(async(url,options)=>{
      assert.equal(url,'/api/v1/query');assert.equal(options.headers.get('X-OpenDirector-CSRF'),'x'.repeat(43));
      assert.deepEqual(JSON.parse(options.body),{contractVersion:1,projectId:pid,query:'node.search',payload:{search:'text',kind:'text',limit:50}});
      return Response.json(fixture());
    });
    assert.equal((await client.searchNodes(pid,{search:'text',kind:'text',limit:50})).items[0].asset,null);
    for(const change of [v=>v.projectId=other,v=>v.items[0].node.projectId=other]){
      transport(async()=>{const value=fixture();change(value);return Response.json(value)});
      await assert.rejects(client.searchNodes(pid),/身份不匹配/);
    }
    transport(async()=>Response.json({contractVersion:1,code:'SNAPSHOT_CHANGED',message:'changed',capability:null,path:''},{status:409}));
    await assert.rejects(client.searchNodes(pid),e=>e instanceof client.SubmissionError&&e.code==='SNAPSHOT_CHANGED');
  }finally{globalThis.fetch=previous}
});

test('search and preview stay inside normal and narrow browser bounds independently of canvas zoom',()=>{
  for(const screen of [{width:1600,height:1000},{width:900,height:600},{width:390,height:640},{width:390,height:300},{width:1600,height:300}]){
    const p=geometry.searchPlacement({x:screen.width-320,y:22,width:298,height:36},screen);
    assert.ok(p.left>=0&&p.left+p.width<=screen.width&&p.top+p.maxHeight<=screen.height-geometry.SEARCH_BOTTOM_CLEARANCE);
    assert.ok(p.maxHeight<=screen.height-(screen.width<=640?120:84)-84);
    for(const aspect of [16/9,9/16,1,20,1/20,0,NaN]){
      const preview=geometry.searchPreviewPlacement({x:p.left,y:p.top,width:p.width,height:p.maxHeight},{x:p.left,y:screen.height-80,width:p.width,height:80},aspect,screen);
      assert.ok(preview.left>=0&&preview.top>=0&&preview.left+preview.width<=screen.width&&preview.top+preview.height<=screen.height);
      assert.ok(Math.max(preview.width,preview.height)<=560);
    }
  }
});
