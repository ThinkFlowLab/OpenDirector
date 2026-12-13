import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {build} from 'vite';

const output=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:resolve(import.meta.dirname,'../src/client/index.ts'),formats:['es']}}});
const code=(Array.isArray(output)?output[0]:output).output.find(c=>c.type==='chunk').code;
const {LayoutQueue,cachedQuery,queryScope,invalidateRead}=await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'));
const fixture=JSON.parse(await readFile(resolve(import.meta.dirname,'../../../packages/contracts/examples/complete-project.example.json'),'utf8'));
const deferred=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no});return {promise,resolve,reject}};
const tick=()=>new Promise(resolve=>setTimeout(resolve,0));
function harness(){
  let state=structuredClone(fixture),unknown=false;
  const sent=[],errors=[],journal=new Map(),gates=[];
  const storage={getItem:k=>journal.get(k)??null,setItem:(k,v)=>journal.set(k,v),removeItem:k=>journal.delete(k)};
  const accept=command=>{
    for(const value of command.payload.nodes){const node=state.nodes.find(n=>n.id===value.nodeId);const {nodeId,...box}=value;node.presentation={...node.presentation,...box};node.revision++}
    state.changeCursor++;
    return {operationId:command.operationId,outcome:'applied'};
  };
  const make=()=>new LayoutQueue('test',()=>state,async command=>{
    const gate=deferred();sent.push(command);gates.push(gate);return gate.promise;
  },()=>{},()=>unknown,message=>errors.push(message),storage);
  const queue=make(),id=state.nodes[0].id;
  const move=(x,y=40,q=queue)=>q.enqueue(q.project(state),{nodes:[{nodeId:id,x,y}],groups:[]});
  return {queue,make,move,sent,gates,journal,errors,accept,id,get state(){return state},set unknown(v){unknown=v}};
}

test('slow receipt does not roll back later gestures; only unstarted intents coalesce',async()=>{
  const h=harness();h.move(100);await tick();assert.equal(h.sent.length,1);
  h.move(200);h.move(300);assert.equal(h.queue.project(h.state).nodes[0].presentation.x,300);
  assert.equal(h.sent[0].payload.nodes[0].x,100);
  h.gates[0].resolve(h.accept(h.sent[0]));await tick();
  assert.equal(h.sent.length,2);assert.equal(h.sent[1].payload.nodes[0].x,300);
  assert.equal(h.sent[1].expectedVersions[0].revision,h.state.nodes[0].revision);
  assert.equal(h.queue.project(h.state).nodes[0].presentation.x,300);
  h.gates[1].resolve(h.accept(h.sent[1]));assert.equal(await h.queue.flush(),true);
  assert.equal(h.state.nodes[0].presentation.x,300);assert.equal(h.journal.size,0);
});

test('foreign geometry/lock/deletion conflicts preserve latest intention without overwriting',async()=>{
  for(const change of [h=>h.state.nodes[0].presentation.x=999,h=>h.state.nodes[0].locked=true,h=>h.state.nodes.shift()]){
    const h=harness();h.move(100);await tick();h.move(300);
    const receipt=h.accept(h.sent[0]);change(h);h.gates[0].resolve(receipt);
    assert.equal(await h.queue.flush(),false);assert.equal(h.sent.length,1);assert.ok(h.errors.length);
    assert.equal(h.queue.pending,true);h.queue.discard();assert.equal(h.queue.pending,false);
  }
});

test('unrelated content revisions can advance a proven unchanged layout baseline',async()=>{
  const h=harness();h.move(100);await tick();h.move(250);
  const receipt=h.accept(h.sent[0]);h.state.nodes[0].title='新名称';h.state.nodes[0].revision++;
  h.gates[0].resolve(receipt);await tick();assert.equal(h.sent.length,2);
  assert.equal(h.sent[1].expectedVersions[0].revision,h.state.nodes[0].revision);
  h.gates[1].resolve(h.accept(h.sent[1]));assert.equal(await h.queue.flush(),true);
  assert.equal(h.state.nodes[0].title,'新名称');
});

test('unknown result survives reload with original request identity, no automatic resend',async()=>{
  const h=harness();h.move(100);await tick();h.move(280);h.unknown=true;h.gates[0].resolve(null);
  assert.equal(await h.queue.flush(),false);
  const restored=h.make();assert.deepEqual(restored.command,h.sent[0]);assert.equal(await restored.flush(),false);
  assert.equal(h.sent.length,1);assert.equal(restored.project(h.state).nodes[0].presentation.x,280);
  assert.equal(await restored.retry(),false);
  h.unknown=false;restored.recovered(h.accept(h.sent[0]));await tick();assert.equal(h.sent.length,2);
  assert.notEqual(h.sent[0].operationId,h.sent[1].operationId);
  h.gates[1].resolve(h.accept(h.sent[1]));assert.equal(await restored.flush(),true);
});

test('known rejection retains and explicitly reapplies only latest positions',async()=>{
  const h=harness();h.move(100);await tick();h.move(220);h.gates[0].resolve(null);
  assert.equal(await h.queue.flush(),false);assert.equal(h.queue.command,null);
  const retry=h.queue.retry();await tick();assert.equal(h.sent[1].payload.nodes[0].x,220);
  h.gates[1].resolve(h.accept(h.sent[1]));assert.equal(await retry,true);
});

test('group membership, descendants and ancestor positions are guarded across deferred saves',async()=>{
  const h=harness(),id='00000000-0000-4000-8000-000000009123';
  const group={id,projectId:h.state.project.id,schemaVersion:1,revision:1,createdAt:h.state.nodes[0].createdAt,
    updatedAt:h.state.nodes[0].updatedAt,title:'组',position:{x:0,y:0},parentGroupId:null};
  h.state.groups.push(group);h.state.nodes[0].presentation.groupId=id;
  h.queue.enqueue(h.state,{nodes:[],groups:[{groupId:id,x:80,y:30}]});await tick();
  assert.ok(h.sent[0].expectedVersions.some(v=>v.id===h.id&&v.objectType==='node'));
  assert.deepEqual(h.sent[0].payload.groupContexts,[{groupId:id,nodeIds:[h.id],childGroupIds:[]}]);
  h.queue.enqueue(h.queue.project(h.state),{nodes:[],groups:[{groupId:id,x:180,y:30}]});
  group.position={x:80,y:30};group.revision++;h.state.nodes[0].presentation.groupId=null;
  h.gates[0].resolve({operationId:h.sent[0].operationId,outcome:'applied'});
  assert.equal(await h.queue.flush(),false);assert.equal(h.sent.length,1);
  const other=harness();other.state.groups.push(structuredClone({...group,position:{x:0,y:0}}));
  other.state.nodes[0].presentation.groupId=id;other.move(100);
  other.state.groups[0].position.x=400;
  assert.equal(await other.queue.flush(),false);assert.equal(other.sent.length,0);
});

test('query consumers share reads; abort detaches one consumer, invalidation rejects stale refill',async()=>{
  queryScope('cache-test');let reads=0;const first=deferred();
  const abort=new AbortController();
  const one=cachedQuery('models:test',()=>{reads++;return first.promise},abort.signal);
  const two=cachedQuery('models:test',()=>{throw Error('duplicate')});
  abort.abort();await assert.rejects(one,{name:'AbortError'});await tick();assert.equal(reads,1);
  invalidateRead('models:');assert.equal(await cachedQuery('models:test',async()=>2),2);
  first.resolve(1);assert.equal(await two,1);
  assert.equal(await cachedQuery('models:test',async()=>3),2);
  queryScope('another-host');assert.equal(await cachedQuery('models:test',async()=>4),4);
});

test('detached layout owner cannot clear the original journal with a late receipt',async()=>{
  const h=harness();h.move(100);await tick();const raw=h.journal.get('test');h.queue.detach();
  const receipt=h.accept(h.sent[0]);h.gates[0].resolve(receipt);assert.equal(await h.queue.flush(),false);
  assert.equal(h.journal.get('test'),raw);
  const restored=h.make();assert.equal(restored.command.operationId,h.sent[0].operationId);
  restored.recovered(receipt);assert.equal(h.journal.size,0);
});

test('unreadable recovery records remain untouched until explicit discard',async()=>{
  const h=harness();h.journal.set('test','unreadable-original');const restored=h.make();
  assert.equal(restored.pending,true);h.move(200,40,restored);
  assert.equal(await restored.retry(),false);assert.equal(h.sent.length,0);
  assert.equal(h.journal.get('test'),'unreadable-original');restored.discard();assert.equal(h.journal.size,0);
});

test('retry against a deleted object retains a visible recovery error and original intent',async()=>{
  const h=harness();h.move(100);await tick();h.gates[0].resolve(null);await h.queue.flush();
  h.state.nodes.shift();assert.equal(await h.queue.retry(),false);
  assert.match(h.errors.at(-1),/布局对象已删除/);assert.equal(h.queue.pending,true);
  h.queue.discard();assert.equal(h.journal.size,0);
});

test('completed gestures survive coalescing, local undo/redo and a reload',async()=>{
  const h=harness();h.move(100);await tick();h.move(200);h.move(300);
  const latest=h.queue.latestAction;assert.equal(latest.queued,true);
  assert.equal(h.queue.cancelAction(latest.id),true);
  assert.equal(h.queue.project(h.state).nodes[0].presentation.x,200);
  assert.equal(h.sent.length,1);assert.ok(h.queue.localRedo);
  h.gates[0].resolve(h.accept(h.sent[0]));await tick();
  assert.equal(h.sent[1].payload.gestures.length,1);
  h.gates[1].resolve(h.accept(h.sent[1]));await h.queue.flush();
  h.queue.detach();const restored=h.make();assert.ok(restored.localRedo);
  restored.redoLocal();await tick();assert.equal(h.sent[2].payload.nodes[0].x,300);
  assert.equal(h.sent[2].payload.gestures[0].id,latest.id);
  h.gates[2].resolve(h.accept(h.sent[2]));await restored.flush();
});

test('a hold lets later gestures remain visible and rebases them after acknowledged undo',async()=>{
  const h=harness();h.move(100);await tick();const release=h.queue.hold();h.move(200);h.move(300);
  h.gates[0].resolve(h.accept(h.sent[0]));await tick();assert.equal(h.sent.length,1);
  const before=structuredClone(h.state);h.state.nodes[0].presentation.x=50;h.state.nodes[0].revision++;
  h.queue.rebaseHistory(before,h.state);
  assert.equal(h.queue.project(h.state).nodes[0].presentation.x,300);
  release();await tick();assert.equal(h.sent.length,2);
  assert.equal(h.sent[1].payload.gestures[0].nodes[0].before.x,50);
  assert.equal(h.sent[1].payload.gestures[1].nodes[0].before.x,200);
  h.gates[1].resolve(h.accept(h.sent[1]));await h.queue.flush();
});

test('more than 100 pending gestures are submitted in bounded ordered batches',async()=>{
  const h=harness(),release=h.queue.hold();
  for(let x=100;x<250;x++)h.move(x);
  release();await tick();assert.equal(h.sent[0].payload.gestures.length,100);
  assert.equal(h.sent[0].payload.nodes[0].x,199);
  h.gates[0].resolve(h.accept(h.sent[0]));await tick();
  assert.equal(h.sent[1].payload.gestures.length,50);assert.equal(h.sent[1].payload.nodes[0].x,249);
  h.gates[1].resolve(h.accept(h.sent[1]));await h.queue.flush();assert.equal(h.errors.length,0);
});
