const {test}=require('node:test');const assert=require('node:assert/strict');
require('../stage/python/project-page/project-sync.js');
const {Follower,frames,validate}=globalThis.OpenDirectorProjectSync;
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn){for(let i=0;i<150;i++){if(fn())return;await sleep(10);}assert.fail('condition not reached');}
const snapshot=(pid,cursor)=>({project:{id:pid},changeCursor:cursor});
const batch=(pid,after,cursor)=>({contractVersion:1,projectId:pid,after,cursor,headCursor:cursor,floorCursor:0,status:'ok',changes:Array.from({length:cursor-after},(_,i)=>({projectId:pid,cursor:after+i+1}))});
function fixture(){
 const requests=[],applied=[],statuses=[],failures=[];let head=1,next=[],failApply=false;
 const t={snapshot:async pid=>snapshot(pid,head),verify:async()=>{},status:s=>statuses.push(s),failure:e=>failures.push(e),
  apply:async(s,live)=>{if(failApply){failApply=false;throw Error('controlled render failure');}if(live())applied.push(s);},
  watch:async function*(pid,after,signal){requests.push({pid,after});const events=next;next=[];for(const e of events)yield e;await new Promise(resolve=>{signal.addEventListener('abort',resolve,{once:true});if(signal.aborted)resolve();});}};
 return {t,requests,applied,statuses,failures,setHead:n=>head=n,events:e=>next=e,fail:()=>failApply=true};
}
test('SSE parses chunked UTF-8/CRLF, skips heartbeat, discards incomplete tail',async()=>{
 const source=': keepalive\r\n\r\nid: 2\r\nevent: changes\r\ndata: {"text":"中文"}\r\n\r\nevent: changes\ndata: unfinished';
 const bytes=new TextEncoder().encode(source);let activity=0;const stream=new ReadableStream({start(c){for(const b of bytes)c.enqueue(new Uint8Array([b]));c.close();}});
 const result=[];for await(const f of frames(stream,()=>activity++))result.push(f);
 assert.deepEqual(result,[{event:'changes',id:'2',data:'{"text":"中文"}'}]);assert.ok(activity>20);
});
test('identity, out-of-order cursor and sequence gaps are rejected',()=>{
 assert.throws(()=>validate(batch('a',1,2),'b',1));assert.throws(()=>validate(batch('a',1,2),'a',0));
 const gap=batch('a',1,3);gap.changes.pop();assert.throws(()=>validate(gap,'a',1));
});
test('failed apply retains applied cursor; reconnect retries from it',async()=>{
 const f=fixture(),client=new Follower(f.t);await client.start('a');await until(()=>f.requests.length===1);
 client.pause();f.setHead(2);f.events([batch('a',1,2)]);f.fail();client.resume();
 await until(()=>f.requests.length===3);assert.equal(f.requests[2].after,1);assert.equal(client.state.appliedCursor,1);assert.equal(client.state.receivedCursor,2);
 client.pause();f.events([batch('a',1,2)]);client.resume();await until(()=>client.state.appliedCursor===2);client.stop();
 assert.deepEqual(f.applied.map(s=>s.changeCursor),[1,2]);assert.equal(f.failures.length,0);
});
test('duplicate/stale batch does not reapply; one batch coalesces many changes',async()=>{
 const f=fixture(),client=new Follower(f.t);await client.start('a');await until(()=>f.requests.length===1);
 client.pause();f.setHead(4);f.events([batch('a',1,4),batch('a',4,4)]);client.resume();await until(()=>client.state.appliedCursor===4);
 assert.deepEqual(f.applied.map(s=>s.changeCursor),[1,4]);client.stop();
});
test('late snapshot of previous project cannot apply after switch',async()=>{
 const f=fixture();let release;const original=f.t.snapshot;
 f.t.snapshot=pid=>pid==='a'?new Promise(resolve=>{release=()=>resolve(snapshot('a',8));}):original(pid);
 const client=new Follower(f.t),old=client.start('a');await until(()=>!!release);
 const next=client.start('b');release();await Promise.all([old,next]);
 assert.deepEqual(f.applied.map(s=>s.project.id),['b']);assert.equal(client.state.projectId,'b');client.stop();
});
test('resync uses authoritative snapshot and never rewinds applied state',async()=>{
 const f=fixture(),client=new Follower(f.t);await client.start('a');await until(()=>f.requests.length===1);client.pause();f.setHead(3);
 f.events([{...batch('a',0,0),status:'resync_required',after:Number.MAX_SAFE_INTEGER,cursor:3,headCursor:3,reason:'cursor_ahead'}]);client.resume(true);
 await until(()=>client.state.appliedCursor===3);assert.equal(client.state.resyncs,1);assert.equal(f.requests[1].after,Number.MAX_SAFE_INTEGER);client.stop();
});
test('fatal session/identity error stops retries and delegates reconnection',async()=>{
 const f=fixture();f.t.verify=async()=>{const e=Error('instance changed');e.fatal=true;throw e;};
 const client=new Follower(f.t);await client.start('a');await until(()=>f.failures.length===1);assert.equal(client.state.status,'error');assert.equal(f.requests.length,0);client.stop();
});
test('production watch skips repeated/stale frames and rejects a gap',async()=>{
 const {watch}=globalThis.OpenDirectorProjectSync,original=global.fetch;
 function stream(values){const encoder=new TextEncoder();return new Response(new ReadableStream({start(c){for(const value of values)c.enqueue(encoder.encode('id: '+value.cursor+'\nevent: changes\ndata: '+JSON.stringify(value)+'\n\n'));c.close();}}),{headers:{'Content-Type':'text/event-stream'}});}
 try{
  global.fetch=async()=>stream([batch('a',1,2),batch('a',1,2),batch('a',2,3),batch('a',1,2)]);
  const result=[];for await(const b of watch('a',1,new AbortController().signal))result.push(b.cursor);
  assert.deepEqual(result,[2,3]);
  global.fetch=async()=>stream([batch('a',2,3)]);
  await assert.rejects(async()=>{for await(const b of watch('a',1,new AbortController().signal)){}},/缺口/);
 }finally{global.fetch=original;}
});
