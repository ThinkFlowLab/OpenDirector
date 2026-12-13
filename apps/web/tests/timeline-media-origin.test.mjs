import test,{after} from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {build} from 'vite';
const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:resolve(import.meta.dirname,'../src/workbench/timelineMediaOrigin.ts'),formats:['es']}}});
const output=(Array.isArray(result)?result[0]:result).output.find(c=>c.type==='chunk');
const {timelineMediaOrigin:origin,resetTimelineMediaOrigin:reset}=await import('data:text/javascript;base64,'+Buffer.from(output.code).toString('base64'));
const response=(ticks,rate=1000000)=>Response.json({sourceOffsetTicks:ticks,ticksPerSecond:rate});
const previousFetch=globalThis.fetch;globalThis.fetch=(url,options)=>url==='/api/v1/session'?Promise.resolve(Response.json({contractVersion:1,instanceId:'00000000-0000-4000-8000-000000000001',csrfToken:'x'.repeat(43)})):globalThis.clockTransport(url,options);after(()=>{globalThis.fetch=previousFetch});

test('explicit media retry invalidates a previously successful clock read',async()=>{
 const previous=globalThis.clockTransport;let calls=0;
 try{globalThis.clockTransport=async()=>response(++calls*1000000);assert.equal(await origin('cached','movie'),1);assert.equal(await origin('cached','movie'),1);reset('cached','movie');assert.equal(await origin('cached','movie'),2);assert.equal(calls,2)}finally{globalThis.clockTransport=previous}
});
test('a rejected old read cannot evict a replacement started by explicit retry',async()=>{
 const previous=globalThis.clockTransport;let rejectOld,entered,calls=0;const started=new Promise(resolve=>{entered=resolve});
 try{globalThis.clockTransport=()=>++calls===1?new Promise((resolve,reject)=>{rejectOld=reject;entered()}):Promise.resolve(response(7000000));const old=origin('race','movie');await started;reset('race','movie');const replacement=origin('race','movie');rejectOld(Error('old request failed'));await assert.rejects(old,/old request/);assert.equal(await replacement,7);assert.equal(await origin('race','movie'),7);assert.equal(calls,2)}finally{globalThis.clockTransport=previous}
});
test('clock errors preserve HTTP status and invalid clock values never enter playback',async()=>{
 const previous=globalThis.clockTransport;
 try{globalThis.clockTransport=async()=>new Response('',{status:503});await assert.rejects(origin('status','movie'),e=>e.httpStatus===503&&e.message.includes('503'));globalThis.clockTransport=async()=>response(0,0);await assert.rejects(origin('invalid','movie'),/无效/);globalThis.clockTransport=async()=>response(0);assert.equal(await origin('invalid','movie'),0)}finally{globalThis.clockTransport=previous}
});
