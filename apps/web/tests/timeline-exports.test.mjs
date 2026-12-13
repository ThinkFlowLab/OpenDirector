import test from 'node:test';
import assert from 'node:assert/strict';
import {TimelineExports} from '../src/client/timelineExports.ts';
const pid='11111111-1111-4111-8111-111111111111',nid='22222222-2222-4222-8222-222222222222',op='33333333-3333-4333-8333-333333333333',jid='44444444-4444-4444-8444-444444444444',aid='55555555-5555-4555-8555-555555555555';
function rig(storage=new Map()){
 const downloads=[],notices=[];let receipt=null,job={id:jid,projectId:pid,targetNodeId:nid,operationId:op,kind:'timeline_render',status:'running',outputs:[]};let fail=false;
 const ports={key:'export',storage:{getItem:k=>storage.get(k)??null,setItem:(k,v)=>storage.set(k,v)},operation:async()=>receipt,job:async()=>structuredClone(job),download:async(p,a)=>{if(fail)throw Error('offline');downloads.push([p,a])},notify:n=>notices.push(n)};
 const manager=new TimelineExports(ports);manager.start();
 return {manager,storage,downloads,notices,accept:()=>{receipt={operationId:op,projectId:pid,outcome:'accepted',jobIds:[jid]};manager.accept(op,receipt)},finish:()=>{job.status='succeeded';job.outputs=[{outputIndex:0,asset:{assetId:aid,kind:'video'},technicalCheck:{status:'passed'}}]},failDownload:v=>{fail=v},wrongJob:()=>{job.operationId=nid}};
}
test('only explicit accepted render outputs download, with duplicate clicks blocked',async()=>{
 const r=rig();try{
  await r.manager.check();assert.equal(r.downloads.length,0);
  r.manager.register(pid,nid,op);assert.throws(()=>r.manager.register(pid,nid,nid));r.accept();await r.manager.check();assert.equal(r.downloads.length,0);
  r.finish();await r.manager.check();await r.manager.check();assert.deepEqual(r.downloads,[[pid,aid]]);assert.equal(r.manager.busy(pid,nid),false);
 }finally{r.manager.stop()}
});
test('refresh follows the original job, not a current node version or a new render',async()=>{
 const r=rig();r.manager.register(pid,nid,op);r.accept();r.manager.stop();
 const restored=rig(r.storage);try{restored.finish();await restored.manager.check();assert.deepEqual(restored.downloads,[[pid,aid]])}finally{restored.manager.stop()}
});
test('download failure retries the same file without resubmitting a render',async()=>{
 const r=rig();try{r.manager.register(pid,nid,op);r.accept();r.finish();r.failDownload(true);await r.manager.check();assert.equal(r.downloads.length,0);assert.equal(r.manager.busy(pid,nid),false);
  r.failDownload(false);await r.notices.at(-1).actions[0].run();assert.deepEqual(r.downloads,[[pid,aid]]);
 }finally{r.manager.stop()}
});
test('unknown receipts and mismatched job identities never trigger a download',async()=>{
 const r=rig();try{r.manager.register(pid,nid,op);r.manager.uncertain(op);await r.manager.check();assert.equal(r.downloads.length,0);r.accept();r.finish();r.wrongJob();await r.manager.check();assert.equal(r.downloads.length,0);assert.equal(r.manager.busy(pid,nid),true)}finally{r.manager.stop()}
});
test('a refresh during a browser download requires explicit retry instead of duplicating it',async()=>{
 const storage=new Map([['export',JSON.stringify([{projectId:pid,nodeId:nid,operationId:op,jobId:jid,assetId:aid,stage:'claimed'}])]]);
 const r=rig(storage);try{await r.manager.check();assert.equal(r.downloads.length,0);await r.notices[0].actions[0].run();assert.deepEqual(r.downloads,[[pid,aid]])}finally{r.manager.stop()}
});
test('restoring an interrupted status query rechecks the original job without another submission',async()=>{
 const storage=new Map([['export',JSON.stringify([{projectId:pid,nodeId:nid,operationId:op,jobId:jid,assetId:null,stage:'attention',error:'Failed to fetch'}])]]);
 const r=rig(storage);try{r.finish();await r.manager.check();assert.deepEqual(r.downloads,[[pid,aid]])}finally{r.manager.stop()}
});

test('motion temporary deliveries reuse the request ledger without requiring a formal asset',async()=>{
 const downloads=[],storage=new Map();let job={id:jid,projectId:pid,targetNodeId:nid,operationId:op,kind:'motion_render',status:'succeeded',outputs:[],delivery:{target:'download',file:{token:'private'}}};
 const m=new TimelineExports({kind:'motion_render',key:'motion',storage:{getItem:k=>storage.get(k)??null,setItem:(k,v)=>storage.set(k,v)},operation:async()=>null,job:async()=>job,
  output:j=>{assert.equal(j.outputs.length,0);if(!j.delivery?.file)throw Error('not ready');return j.id},download:async(p,id)=>downloads.push([p,id]),notify:()=>{}});
 m.start();try{await m.check();assert.equal(downloads.length,0);m.register(pid,nid,op);m.accept(op,{projectId:pid,operationId:op,outcome:'accepted',jobIds:[jid]});await m.check();await m.check();assert.deepEqual(downloads,[[pid,jid]])}finally{m.stop()}
});
