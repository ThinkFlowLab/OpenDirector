import {test} from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {build} from 'vite';
async function moduleAt(path){
  const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:resolve(import.meta.dirname,path),formats:['es']}}});
  const chunk=(Array.isArray(result)?result[0]:result).output.find(i=>i.type==='chunk');
  return import('data:text/javascript;base64,'+Buffer.from(chunk.code).toString('base64'));
}
const [{RecycleCompletionTracker},{NotificationCenter}]=await Promise.all([moduleAt('../src/notifications/recycleNotifications.ts'),moduleAt('../src/notifications/store.ts')]);
const id='00000000-0000-4000-8000-000000000001';
const batch=(status='completed',updatedAt='2026-11-29T12:00:00Z')=>({contractVersion:1,operationId:id,createdAt:updatedAt,updatedAt,status,
  items:[{trashId:id,projectId:id,name:'清理测试',status:status==='completed'?'deleted':status==='running'?'clearing':'failed',error:null}]});
function storage(){const saved=new Map();return {getItem:key=>saved.get(key)??null,setItem:(key,value)=>saved.set(key,value)}}

test('historical completions remain silent on startup and replay',()=>{
  const center=new NotificationCenter(),tracker=new RecycleCompletionTracker('root',storage());
  tracker.observe(center,[batch()]);tracker.begin(id);tracker.observe(center,[batch()]);
  assert.equal(center.getState().length,0);assert.deepEqual(tracker.pending(),[]);
});
test('a fast submitted completion notifies once and does not reappear after reload',()=>{
  const saved=storage(),center=new NotificationCenter(),tracker=new RecycleCompletionTracker('root',saved);
  tracker.begin(id);tracker.observe(center,[batch()]);
  assert.equal(center.getState().length,1);assert.equal(center.getState()[0].level,'success');assert.equal(center.getState()[0].persistent,false);
  assert.equal(center.getState()[0].message,'已永久清理 1 个工程。');
  center.remove(center.getState()[0].id);tracker.observe(center,[batch()]);
  const reopened=new RecycleCompletionTracker('root',saved);reopened.begin(id);reopened.observe(center,[batch()]);
  assert.equal(center.getState().length,0);
});
test('running work survives reload and completes without an open dialog',()=>{
  const saved=storage(),center=new NotificationCenter(),tracker=new RecycleCompletionTracker('root',saved);
  let wakes=0;tracker.subscribe(()=>wakes++);
  tracker.observe(center,[batch('running')]);assert.equal(wakes,1);assert.equal(center.getState().length,0);
  const reopened=new RecycleCompletionTracker('root',saved);reopened.observe(center,[batch()]);
  assert.equal(center.getState().length,1);assert.deepEqual(reopened.pending(),[]);
});
test('partial work is quiet and retry ignores the stale partial result',()=>{
  const center=new NotificationCenter(),tracker=new RecycleCompletionTracker('root',storage());
  tracker.begin(id);tracker.observe(center,[batch('partial')]);assert.deepEqual(tracker.pending(),[]);
  const old=batch('partial');tracker.begin(id,old.updatedAt);tracker.observe(center,[old]);assert.deepEqual(tracker.pending(),[id]);
  tracker.observe(center,[batch('running','2026-11-29T12:00:01Z')]);tracker.observe(center,[batch('completed','2026-11-29T12:00:02Z')]);
  assert.equal(center.getState().length,1);
});
test('display state is workspace scoped and blocked storage does not break feedback',()=>{
  const saved=storage(),center=new NotificationCenter(),a=new RecycleCompletionTracker('a',saved),b=new RecycleCompletionTracker('b',saved);
  a.observe(center,[batch()]);b.begin(id);b.observe(center,[batch()]);assert.equal(center.getState().length,1);
  const blocked={getItem(){throw Error('blocked')},setItem(){throw Error('blocked')}};
  const tracker=new RecycleCompletionTracker('blocked',blocked);tracker.begin(id);tracker.observe(center,[batch()]);assert.equal(center.getState().length,2);
});
