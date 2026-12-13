import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
import {resolve} from 'node:path';

const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:resolve(import.meta.dirname,'../src/client/index.ts'),formats:['es']}}});
const output=(Array.isArray(result)?result[0]:result).output.find(c=>c.type==='chunk');
const client=await import('data:text/javascript;base64,'+Buffer.from(output.code).toString('base64'));
const id='10000000-0000-4000-8000-000000000001',other='10000000-0000-4000-8000-000000000002';
const catalog=()=>({contractVersion:1,revision:0,providers:[{id:'deepseek',name:'DeepSeek',defaultUrl:'https://api.deepseek.com',kinds:['text']}],models:[],defaultModelIds:{text:null,image:null,video:null,audio:null}});
function transport(handler){client.clearSession();globalThis.fetch=async(url,options)=>url==='/api/v1/session'?Response.json({contractVersion:1,instanceId:id,csrfToken:'s'.repeat(43)}):handler(url,options)}

test('model catalog identities and configuration response action identities are checked',async()=>{
  const old=globalThis.fetch,requests=[];
  try{
    transport((url,options)=>{requests.push(url);return Response.json(catalog())});
    assert.deepEqual(await client.readModels(),catalog());assert.deepEqual(requests,['/api/v1/models']);
    transport(()=>Response.json({...catalog(),defaultModelIds:{text:id,image:null,video:null,audio:null}}));await assert.rejects(client.readModels(),/身份/);
    const value={contractVersion:1,action:'default',operationId:id,expectedRevision:0,id};
    transport(()=>Response.json({contractVersion:1,action:'delete',operationId:id,catalog:catalog()}));
    await assert.rejects(client.modelAction(value),/身份/);
    transport(()=>Response.json({contractVersion:1,action:'default',operationId:other,catalog:catalog()}));
    await assert.rejects(client.modelAction(value),/身份/);
    await assert.rejects(client.modelAction({...value,apiKey:'do-not-echo'}),error=>!error.message.includes('do-not-echo'));
  }finally{globalThis.fetch=old}
});

test('model clients reject a different category in defaults, receipts and discovery',async()=>{
  const old=globalThis.fetch;
  const image={id,kind:'image',connectionId:other,providerId:'minimax',url:'https://api.minimax.cn/v1',modelName:'manual-image',
    revision:1,verification:'untested',testedAt:null,hasKey:true,usageCount:0,
    capabilities:{chat:'unknown',streaming:'unknown',toolCalls:'unknown',mediaInputs:Object.fromEntries(['image','video','audio'].map(kind=>[kind,{model:'unknown',adapter:kind==='image',status:kind==='image'?'unknown':'unsupported',scope:kind==='image'?'visual':'none'}]))}};
  const valid={...catalog(),models:[image],defaultModelIds:{text:null,image:id,video:null,audio:null}};
  const invalid={...valid,defaultModelIds:{text:id,image:null,video:null,audio:null}};
  try{
    transport(()=>Response.json(valid));assert.deepEqual(await client.readModels(),valid);
    transport(()=>Response.json(invalid));await assert.rejects(client.readModels(),/身份/);
    const value={contractVersion:1,action:'default',operationId:other,expectedRevision:0,id};
    const receipt={contractVersion:1,action:'default',operationId:other,catalog:invalid};
    transport(()=>Response.json(receipt));await assert.rejects(client.modelAction(value),/身份/);
    transport(()=>Response.json({contractVersion:1,action:'operation',operationId:other,receipt}));
    await assert.rejects(client.modelAction({contractVersion:1,action:'operation',operationId:other}),/身份/);
    transport(()=>Response.json({contractVersion:1,action:'discover',kind:'text',source:'remote',models:[]}));
    await assert.rejects(client.modelAction({contractVersion:1,action:'discover',config:{id:null,kind:'image',providerId:'minimax',modelName:'',keyAction:'keep'}}),/类别/);
  }finally{globalThis.fetch=old}
});

test('chat stream validates identities and completion without retrying interrupted delivery',async()=>{
  const old=globalThis.fetch,request={contractVersion:1,projectId:id,sessionId:null,modelId:id,requestId:id,text:'hello'};
  const session={id,projectId:id,modelId:id,requestId:id,messages:[],state:'completed',error:''};
  const started={type:'started',sessionId:id,requestId:id,modelId:id};let calls=0;
  function events(frames){transport(()=>{calls++;return new Response(frames.map(frame=>'data: '+JSON.stringify(frame)+'\n\n').join(''),{headers:{'Content-Type':'text/event-stream'}})})}
  async function read(){return Array.fromAsync(client.sendChat(request,new AbortController().signal))}
  try{
    events([started,{type:'delta',content:'正文',reasoning:'思考'},{type:'finished',session,usage:{total_tokens:5},finishReason:'stop'}]);
    assert.equal((await read())[1].content,'正文');assert.equal(calls,1);
    events([started,{type:'delta',content:'部分回复',reasoning:''}]);await assert.rejects(read(),/中断/);assert.equal(calls,2);
    events([{...started,requestId:other}]);await assert.rejects(read(),/身份/);
    events([started,{type:'finished',session:{...session,projectId:other},usage:{},finishReason:'stop'}]);await assert.rejects(read(),/身份/);
    transport(()=>Response.json({contractVersion:1,session:{...session,projectId:other}}));await assert.rejects(client.readChat(id),/工程身份/);
  }finally{globalThis.fetch=old}
});

test('operation reconciliation and version conflicts invalidate a warm model directory immediately',async()=>{
  const old=globalThis.fetch;let reads=0,revision=0,conflict=false;
  try{
    transport(url=>{
      if(url==='/api/v1/models'){reads++;return Response.json({...catalog(),revision})}
      if(conflict)return Response.json({contractVersion:1,code:'VERSION_CONFLICT',message:'changed',capability:null,path:''},{status:409});
      return Response.json({contractVersion:1,action:'operation',operationId:other,receipt:{contractVersion:1,action:'default',operationId:other,catalog:{...catalog(),revision}}});
    });
    await client.readModels();await client.readModels();assert.equal(reads,1);
    revision=1;await client.modelAction({contractVersion:1,action:'operation',operationId:other});
    assert.equal((await client.readModels()).revision,1);assert.equal(reads,2);
    revision=2;conflict=true;
    await assert.rejects(client.modelAction({contractVersion:1,action:'default',id,operationId:other,expectedRevision:1}),e=>e.code==='VERSION_CONFLICT');
    assert.equal((await client.readModels()).revision,2);assert.equal(reads,3);
  }finally{globalThis.fetch=old;client.clearSession()}
});
