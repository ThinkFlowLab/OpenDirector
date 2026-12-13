import {test} from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {build} from 'vite';

const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:resolve(import.meta.dirname,'fixtures/harmony-session.ts'),formats:['es']}}});
const code=(Array.isArray(result)?result[0]:result).output.find(c=>c.type==='chunk').code;
const api=await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'));
const identity='00000000-0000-4000-8000-000000000001';
const session=n=>new Response(JSON.stringify({contractVersion:1,instanceId:identity,csrfToken:String(n).repeat(32)}),{headers:{'Content-Type':'application/json'}});
const next=()=>new Promise(resolve=>setImmediate(resolve));
function setup(t,native=true){
  const previousFetch=globalThis.fetch,previousWindow=globalThis.window;
  globalThis.window={};api.clearSession();
  const binding=native?api.installWorkbenchConnection(async()=>{},async()=>true):null;
  binding?.update(identity,'ready');
  t.after(()=>{binding?.dispose();api.clearSession();globalThis.fetch=previousFetch;
    if(previousWindow===undefined)delete globalThis.window;else globalThis.window=previousWindow;});
  return binding;
}
test('Harmony ignores an old request 401 after a fresh session was established',async t=>{
  setup(t);let count=0,release;
  globalThis.fetch=async path=>path==='/api/v1/session'?session(++count):new Promise(resolve=>{release=resolve});
  await api.sessionState();const old=api.sessionFetch('/held');await next();
  api.clearSession();const fresh=await api.sessionState();release(new Response('',{status:401}));await old;
  assert.equal(window.__opendirectorWorkbench.report.phase,'ready');assert.equal(await api.sessionState(),fresh);assert.equal(count,2);
});
test('Harmony ignores a late rejected session lookup without clearing the replacement',async t=>{
  setup(t);let count=0,release;
  globalThis.fetch=async()=>++count===1?new Promise(resolve=>{release=resolve}):session(count);
  const old=api.sessionState().then(()=>false,()=>true);await next();api.clearSession();const fresh=await api.sessionState();
  release(new Response('',{status:401}));assert.equal(await old,true);assert.equal(await api.sessionState(),fresh);
  assert.equal(window.__opendirectorWorkbench.report.phase,'ready');assert.equal(count,2);
});
test('a current Harmony session rejection still requests native recovery',async t=>{
  setup(t);globalThis.fetch=async path=>path==='/api/v1/session'?session(1):new Response('',{status:401});
  await api.sessionFetch('/expired');assert.equal(window.__opendirectorWorkbench.report.phase,'recover');
});
test('an expired response during renewal cannot start a second automatic recovery',async t=>{
  setup(t);let release;
  const binding=api.installWorkbenchConnection(()=>new Promise(resolve=>{release=resolve}),async()=>true);
  window.__opendirectorWorkbench.reconnect('ignored',identity);api.sessionExpired();
  assert.equal(window.__opendirectorWorkbench.report.phase,'loading');release();await next();
  assert.equal(window.__opendirectorWorkbench.report.phase,'ready');binding.dispose();
});
test('desktop keeps its normal unauthorized-session invalidation without a native page contract',async t=>{
  setup(t,false);let count=0;
  globalThis.fetch=async path=>path==='/api/v1/session'?session(++count):new Response('',{status:401});
  await api.sessionState();await api.sessionFetch('/expired');await api.sessionState();
  assert.equal(count,2);assert.equal(window.__opendirectorWorkbench,undefined);
});
test('initial session renewal cannot announce ready before workspace initialization',async t=>{
  setup(t);let initialized=false;
  const binding=api.installWorkbenchConnection(async()=>{},async()=>true,()=>initialized);
  window.__opendirectorWorkbench.reconnect('ignored',identity);await next();
  assert.equal(window.__opendirectorWorkbench.report.phase,'loading');
  initialized=true;binding.update(identity,'ready');assert.equal(window.__opendirectorWorkbench.report.phase,'ready');binding.dispose();
});
