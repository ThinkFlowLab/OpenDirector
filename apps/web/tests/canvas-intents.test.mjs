import {test} from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {randomUUID} from 'node:crypto';
import {build} from 'vite';
const output=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:resolve(import.meta.dirname,'../src/client/canvasIntents.ts'),formats:['es']}}});
const chunk=(Array.isArray(output)?output[0]:output).output.find(v=>v.type==='chunk');
const {CanvasIntents}=await import('data:text/javascript;base64,'+Buffer.from(chunk.code).toString('base64'));
const input=(kind='text')=>({kind,position:{x:100,y:100},size:{width:300,height:300},label:kind,binding:{role:kind==='text'?'text':'empty',generationSpecId:null}});
const deferred=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve}};
function setup({prepare=async()=>true}={}){
  let state={project:{id:randomUUID()},changeCursor:0,nodes:[],generationSpecs:[],references:[],editorDocuments:[],groups:[]};
  const memory=new Map(),storage={getItem:k=>memory.get(k)??null,setItem:(k,v)=>memory.set(k,v),removeItem:k=>memory.delete(k)};
  const sent=[],errors=[],moves=[],receipts=new Map();let gate=null,reject=false,rejectOnce=null,afterApply=null,onMove=null,changes=0;
  const baseNode=(kind,id)=>({id,projectId:state.project.id,revision:1,kind,title:kind,presentation:{...input().position,...input().size,visible:true,groupId:null},binding:{role:'text',generationSpecId:null},currentResultVersionId:null});
  function apply(c){
    if(receipts.has(c.operationId))return receipts.get(c.operationId);
    if(rejectOnce){const code=rejectOnce;rejectOnce=null;return {operationId:c.operationId,projectId:state.project.id,command:c.command,outcome:'rejected',changeCursor:state.changeCursor,changes:[],error:{code,message:code}}}
    const changes=[];
    for(const v of c.expectedVersions){const actual=(v.objectType==='node'?state.nodes:state.generationSpecs).find(n=>n.id===v.id);if(!actual||actual.revision!==v.revision)reject=true}
    if(reject)return {operationId:c.operationId,projectId:state.project.id,command:c.command,outcome:'rejected',changeCursor:state.changeCursor,changes:[],error:{message:'VERSION_CONFLICT'}};
    let created=null;
    if(c.command.startsWith('node.create')){created=baseNode(c.payload.kind,randomUUID());created.presentation={...created.presentation,...c.payload.position};state={...state,nodes:[...state.nodes,created]};changes.push({objectType:'node',id:created.id,revision:1,action:'created'})}
    let source,target;
    if(c.command==='reference.add'){source=c.payload.sourceNodeId;target=c.payload.targetNodeId}
    if(c.command==='node.create_connected'){source=c.payload.direction==='downstream'?c.payload.anchorNodeId:created.id;target=c.payload.direction==='downstream'?created.id:c.payload.anchorNodeId}
    if(source){
      const node=state.nodes.find(n=>n.id===target),spec=state.generationSpecs.find(s=>s.ownerNodeId===target);
      if(!spec){const s={id:randomUUID(),ownerNodeId:target,revision:1};state.generationSpecs.push(s);node.binding={role:'text',generationSpecId:s.id};changes.push({objectType:'generation_spec',id:s.id,revision:1,action:'created'})}
      else {spec.revision++;changes.push({objectType:'generation_spec',id:spec.id,revision:spec.revision,action:'updated'})}
      node.revision++;changes.push({objectType:'node',id:node.id,revision:node.revision,action:'updated'});
      state.references.push({id:randomUUID(),sourceNodeId:source,targetSpecId:node.binding.generationSpecId,role:'reference'});
    }
    state={...state,changeCursor:state.changeCursor+1};
    const receipt={operationId:c.operationId,projectId:state.project.id,command:c.command,outcome:'applied',changeCursor:state.changeCursor,changes,location:{nodeId:created?.id??target??null},error:null};
    receipts.set(c.operationId,receipt);return receipt;
  }
  const queue=()=>new CanvasIntents('test',()=>state,async c=>{sent.push(structuredClone(c));if(gate){const wait=gate;gate=null;await wait.promise}const r=apply(c);afterApply?.(r,c);return r.outcome==='rejected'?(q.acknowledge(r,c),null):r},()=>{changes++},()=>false,t=>errors.push(t),storage,prepare,(s,id,p,steps)=>{moves.push({id,...p});onMove?.(s,id,p,steps)});
  let q=queue();
  return {get q(){return q},get state(){return state},sent,errors,memory,moves,apply,storage,
    get changes(){return changes},onMove(callback){onMove=callback},
    afterApply(callback){afterApply=callback},block(){gate=deferred();return gate},reject(){reject=true},rejectNext(code){rejectOnce=code},restore(){q.detach();q=queue();return q},existing(){const n=baseNode('text',randomUUID());state.nodes.push(n);return n}};
}

test('rejected timeline admission cancels its dependent placeholders and continues unrelated queued work',async()=>{
  const t=setup(),source=t.existing(),gate=t.block();t.rejectNext('SUBTITLE_TOO_LONG');
  const timeline=t.q.create(input('timeline'),t.state,{anchorNodeId:source.id,direction:'downstream'});
  const dependent=t.q.create(input(),t.state,{anchorNodeId:timeline,direction:'upstream'});
  const independent=t.q.create(input(),t.state);
  gate.resolve();assert.equal(await t.q.flush(),true);
  assert.deepEqual(t.sent.map(c=>c.command),['node.create_connected','node.create']);
  assert.equal(t.q.paused,false);assert.equal(t.q.pending,false);assert.equal(t.q.command,null);
  assert.equal(t.q.project(t.state).nodes.some(n=>n.id===timeline||n.id===dependent),false);
  assert.ok(t.state.nodes.some(n=>n.id===t.q.resolve(independent)));assert.equal(t.memory.size,0);
  assert.equal(t.errors.length,0);
});

test('timeline source version conflicts still pause instead of dropping the original operation',async()=>{
  const t=setup(),source=t.existing();t.rejectNext('VERSION_CONFLICT');
  t.q.create(input('timeline'),t.state,{anchorNodeId:source.id,direction:'downstream'});
  assert.equal(await t.q.flush(),false);assert.equal(t.q.paused,true);assert.equal(t.sent.length,1);
  assert.equal(t.errors[0],'VERSION_CONFLICT');
});

test('temporary A→B→C and reference cycle wait for real identities, preserving atomic connected commands',async()=>{
  const t=setup(),gate=t.block(),a=t.q.create(input(),t.state);
  const b=t.q.create(input('image'),t.state,{anchorNodeId:a,direction:'downstream'});
  const c=t.q.create(input(),t.state,{anchorNodeId:b,direction:'downstream'});
  t.q.connect(c,a,t.state);
  assert.equal(t.q.project(t.state).nodes.length,3);assert.equal(t.q.edges(t.state).length,3);
  await new Promise(r=>setImmediate(r));assert.equal(t.sent.length,1);
  gate.resolve();assert.equal(await t.q.flush(),true);
  assert.deepEqual(t.sent.map(c=>c.command),['node.create','node.create_connected','node.create_connected','reference.add']);
  assert.equal(t.state.nodes.length,3);assert.equal(t.state.references.length,3);
  assert.equal(t.sent[1].payload.anchorNodeId,t.q.resolve(a));assert.notEqual(t.sent[1].payload.anchorNodeId,a);
  assert.equal(t.q.project(t.state).nodes.length,3);assert.equal(t.q.pending,false);assert.equal(t.memory.size,0);
});

test('multiple connections bridge only acknowledged local revisions including the newly created spec',async()=>{
  const t=setup(),target=t.existing(),sources=[t.existing(),t.existing(),t.existing()],baseline=structuredClone(t.state);
  for(const s of sources)t.q.connect(s.id,target.id,baseline);
  assert.equal(await t.q.flush(),true);
  assert.equal(t.sent.length,3);
  assert.deepEqual(t.sent.map(c=>c.expectedVersions.find(v=>v.objectType==='node').revision),[1,2,3]);
  assert.deepEqual(t.sent.slice(1).map(c=>c.expectedVersions.find(v=>v.objectType==='generation_spec').revision),[1,2]);
});

test('committed event preceding HTTP replaces one placeholder without duplication or resubmission',async()=>{
  const t=setup(),gate=t.block(),id=t.q.create(input(),t.state);
  await new Promise(r=>setImmediate(r));const command=t.sent[0];
  const receipt=t.apply(command);
  t.q.observe({projectId:t.state.project.id,operationId:command.operationId,cursor:receipt.changeCursor,changes:receipt.changes});
  assert.equal(t.q.project(t.state).nodes.length,1);assert.equal(t.q.resolve(id),receipt.location.nodeId);
  t.q.detach();gate.resolve(); // Detached owner cannot install a late HTTP result.
});

test('failed creation removes its placeholder, keeps successful work, and blocks dependent sends',async()=>{
  const t=setup(),existing=t.existing(),gate=t.block(),a=t.q.create(input(),t.state);
  t.q.create(input(),t.state,{anchorNodeId:a,direction:'downstream'});
  t.reject();gate.resolve();assert.equal(await t.q.flush(),false);
  assert.equal(t.sent.length,1);assert.equal(t.state.nodes[0].id,existing.id);
  assert.equal(t.q.project(t.state).nodes.some(n=>n.id===a),false);
  assert.equal(await t.q.resume(),false);assert.equal(t.sent.length,1);
});

test('unsent dependent cancellation never cancels the in-flight request',async()=>{
  const t=setup(),gate=t.block(),a=t.q.create(input(),t.state),b=t.q.create(input(),t.state,{anchorNodeId:a,direction:'downstream'});
  await new Promise(r=>setImmediate(r));assert.equal(t.q.cancel(a),false);assert.equal(t.q.cancel(b),true);
  gate.resolve();assert.equal(await t.q.flush(),true);assert.equal(t.sent.length,1);assert.equal(t.state.nodes.length,1);
});

test('reload retains exact original request and pauses downstream intentions until explicit continuation',async()=>{
  const t=setup(),gate=t.block(),a=t.q.create(input(),t.state);
  t.q.create(input(),t.state,{anchorNodeId:a,direction:'downstream'});
  await new Promise(r=>setImmediate(r));const original=structuredClone(t.sent[0]);
  const previous=t.q,q=t.restore();assert.equal(q.paused,true);assert.deepEqual(q.command,original);assert.equal(t.sent.length,1);
  const receipt=t.apply(original);q.acknowledge(receipt,original);
  assert.equal(t.sent.length,1);assert.equal(await q.resume(),true);assert.equal(t.sent.length,2);
  assert.equal(t.state.nodes.length,2);gate.resolve();await previous.flush();
  assert.equal(t.memory.size,0); // A detached owner cannot resurrect an already reconciled recovery record.
});

test('drag during save retains latest position without changing the submitted original request',async()=>{
  const t=setup(),gate=t.block(),id=t.q.create(input(),t.state);
  await new Promise(r=>setImmediate(r));const original=structuredClone(t.sent[0]);
  assert.equal(t.q.move(id,{x:570,y:280}),true);
  assert.equal(t.q.project(t.state).nodes[0].presentation.x,570);
  assert.deepEqual(t.sent[0],original);gate.resolve();await t.q.flush();
  assert.deepEqual(t.moves,[{id:t.q.resolve(id),x:570,y:280}]);
});

test('foreign target revision is rejected instead of silently rebased',async()=>{
  const t=setup(),target=t.existing(),source=t.existing(),gate=t.block();
  t.q.create(input(),t.state);t.q.connect(source.id,target.id,structuredClone(t.state));
  target.revision++;gate.resolve();assert.equal(await t.q.flush(),false);
  assert.equal(t.sent[1].expectedVersions[0].revision,1);assert.equal(t.state.references.length,0);assert.equal(t.state.nodes.length,3);
});

test('cancel while editor preparation is awaiting prevents a request that has not been sent',async()=>{
  const gate=deferred(),t=setup({prepare:async()=>{await gate.promise;return true}}),id=t.q.create(input(),t.state);
  await new Promise(r=>setImmediate(r));assert.equal(t.q.cancel(id),true);gate.resolve();
  assert.equal(await t.q.flush(),true);assert.equal(t.sent.length,0);
});

test('a local layout acknowledgement cannot hide a foreign revision gap on a newly created endpoint',async()=>{
  const t=setup(),gate=t.block(),a=t.q.create(input(),t.state);
  t.q.create(input(),t.state,{anchorNodeId:a,direction:'downstream'});
  t.afterApply((receipt,c)=>{
    if(c.command!=='node.create')return;
    t.q.acknowledge(receipt,c);
    const node=t.state.nodes[0];node.revision=3;
    const local={command:'canvas.layout',projectId:t.state.project.id,operationId:randomUUID(),expectedVersions:[{objectType:'node',id:node.id,revision:2}],payload:{nodes:[{nodeId:node.id,x:300,y:200}],groups:[]}};
    t.q.acknowledge({...receipt,operationId:local.operationId,changes:[{objectType:'node',id:node.id,revision:3,action:'updated'}]},local);
  });
  gate.resolve();assert.equal(await t.q.flush(),false);assert.equal(t.sent.length,1);
  assert.ok(t.errors.some(e=>e.includes('其他入口修改')));
});

test('an empty creation queue never re-enters unrelated editor lifecycle guards',async()=>{
  let preparations=0;const t=setup({prepare:async()=>{preparations++;return false}});
  assert.equal(await t.q.flush(),true);assert.equal(preparations,0);
});

test('discard drops a retained unsent move after an external position change without deleting its saved node',async()=>{
  const t=setup(),gate=t.block(),id=t.q.create(input(),t.state);
  await new Promise(r=>setImmediate(r));t.q.move(id,{x:900,y:400});
  t.afterApply((r,c)=>{if(c.command==='node.create')t.state.nodes[0].presentation.x=500});
  gate.resolve();assert.equal(await t.q.flush(),false);assert.equal(t.moves.length,0);
  assert.equal(t.q.discard(),true);assert.equal(t.q.pending,false);
  assert.equal(t.state.nodes.length,1);assert.equal(t.state.nodes[0].presentation.x,500);
});

test('timeline placeholders restore using their own public schema version before their document exists',async()=>{
  const t=setup(),gate=t.block(),id=t.q.create(input('timeline'),t.state);
  await new Promise(r=>setImmediate(r));const original=structuredClone(t.sent[0]);
  const q=t.restore();assert.equal(q.paused,true);assert.deepEqual(q.command,original);
  assert.equal(q.project(t.state).nodes[0].schemaVersion,1);assert.ok(q.status(id));
  q.detach();gate.resolve();
});

test('gesture metadata never enters public commands or recovery records, in either direction for all basic types',async()=>{
  for(const direction of ['upstream','downstream'])for(const kind of ['text','image','video','audio']){
    const gate=deferred(),t=setup({prepare:async()=>{await gate.promise;return true}}),anchor=t.existing();
    const connection={anchorNodeId:anchor.id,direction,state:{privateSnapshot:'must not persist'},departed:true,release:()=>{}};
    t.q.create(input(kind),t.state,connection);
    const record=JSON.parse(t.memory.get('test'));
    assert.deepEqual(Object.keys(record.items[0].connection).sort(),['anchorNodeId','direction']);
    assert.equal(t.memory.get('test').includes('privateSnapshot'),false);
    connection.direction='invalid'; // Caller mutation must not change the queued business intent.
    gate.resolve();assert.equal(await t.q.flush(),true);
    assert.deepEqual(Object.keys(t.sent[0].payload).sort(),['anchorNodeId','direction','kind','position']);
    assert.equal(t.sent[0].payload.direction,direction);assert.deepEqual(t.errors,[]);
  }
});

test('malformed recovery metadata is rejected atomically without rewriting or migrating the original record',async()=>{
  const t=setup({prepare:async()=>false}),anchor=t.existing();
  t.q.create(input('image'),t.state,{anchorNodeId:anchor.id,direction:'downstream'});await t.q.flush();
  const value=JSON.parse(t.memory.get('test'));value.items[0].connection.state={unexpected:'snapshot'};
  const raw=JSON.stringify(value);t.memory.set('test',raw);
  const q=t.restore();assert.equal(q.pending,true);assert.equal(q.paused,true);
  assert.equal(q.project(t.state).nodes.length,1);assert.equal(await q.resume(),false);
  assert.equal(t.memory.get('test'),raw);assert.equal(t.sent.length,0);
  assert.ok(q.reason.includes('恢复记录无法读取'));
  assert.equal(q.discard(),true);assert.equal(t.memory.size,0);assert.equal(t.state.nodes.length,1);
});

test('valid unsent recovery retains its specific cause and resumes exactly once',async()=>{
  let ready=false;const t=setup({prepare:async()=>ready}),anchor=t.existing();
  t.q.create(input(),t.state,{anchorNodeId:anchor.id,direction:'downstream'});await t.q.flush();
  const before=JSON.parse(t.memory.get('test')),q=t.restore();
  assert.equal(q.reason,before.reason);assert.ok(q.reason.includes('编辑内容尚未保存'));
  ready=true;assert.equal(await q.resume(),true);assert.equal(t.sent.length,1);
  assert.equal(t.sent[0].operationId,before.items[0].id);assert.equal(q.paused,false);assert.equal(q.reason,'');
});

test('resuming an already empty rejected queue publishes its unblocked state',async()=>{
  const t=setup();t.reject();t.q.create(input(),t.state);await t.q.flush();
  assert.equal(t.q.pending,false);assert.equal(t.q.paused,true);
  const before=t.changes;assert.equal(await t.q.resume(),true);
  assert.equal(t.q.paused,false);assert.equal(t.q.reason,'');assert.ok(t.changes>before);
});

test('a drag that ends after creation is synchronized hands off its final position',async()=>{
  const t=setup(),gate=t.block(),id=t.q.create(input(),t.state),release=t.q.retainGesture();
  const captured=t.q.project(t.state);assert.equal(captured.nodes[0].revision,0);
  gate.resolve();await t.q.flush();assert.equal(t.q.pending,false);
  const real=t.q.resolve(id);assert.equal(t.q.move(real,{x:750,y:420}),true);
  release();assert.equal(await t.q.flush(),true);
  assert.deepEqual(t.moves,[{id:real,x:750,y:420}]);assert.deepEqual(t.errors,[]);
});

test('late moves during another request are drained and recognize previously acknowledged local positions',async()=>{
  const t=setup(),gateA=t.block(),a=t.q.create(input(),t.state),release=t.q.retainGesture();
  await new Promise(r=>setImmediate(r));t.q.move(a,{x:570,y:280});
  let gateB;t.afterApply((_r,c)=>{if(c.operationId===a)gateB=t.block()});
  t.q.create(input('image'),t.state);gateA.resolve();await new Promise(r=>setImmediate(r));
  assert.equal(t.sent.length,2);assert.equal(t.moves.length,1);
  const node=t.state.nodes.find(n=>n.id===t.q.resolve(a));node.presentation={...node.presentation,x:570,y:280};node.revision=2;
  const local={command:'canvas.layout',projectId:t.state.project.id,operationId:randomUUID(),expectedVersions:[{objectType:'node',id:node.id,revision:1}],payload:{nodes:[{nodeId:node.id,x:570,y:280}],groups:[]}};
  t.q.acknowledge({operationId:local.operationId,projectId:local.projectId,outcome:'applied',changeCursor:t.state.changeCursor,changes:[{objectType:'node',id:node.id,revision:2,action:'updated'}]},local);
  t.q.move(node.id,{x:650,y:300});gateB.resolve();assert.equal(await t.q.flush(),true);release();
  assert.deepEqual(t.moves,[{id:node.id,x:570,y:280},{id:node.id,x:650,y:300}]);
  assert.equal(t.q.paused,false);assert.equal(t.q.pending,false);assert.deepEqual(t.errors,[]);
});

test('a second live gesture starts its history at the acknowledged local layout position',async()=>{
  const t=setup(),gate=t.block(),id=t.q.create(input(),t.state),release=t.q.retainGesture(),handoffs=[];
  t.onMove((_state,_id,_position,steps)=>handoffs.push(structuredClone(steps)));
  await new Promise(r=>setImmediate(r));t.q.move(id,{x:200,y:140});gate.resolve();await t.q.flush();
  const record=t.state.nodes[0],first=handoffs[0][0],revision=record.revision;
  record.presentation={...record.presentation,x:200,y:140};record.revision++;t.state.changeCursor++;
  const layout={command:'canvas.layout',projectId:t.state.project.id,operationId:randomUUID(),
    expectedVersions:[{objectType:'node',id:record.id,revision}],payload:{nodes:[{nodeId:record.id,x:200,y:140}],groups:[],
      gestures:[{id:first.id,nodes:[{nodeId:record.id,before:first.before,after:first.after}],groups:[]}]}};
  t.q.acknowledge({operationId:layout.operationId,projectId:layout.projectId,outcome:'applied',changeCursor:t.state.changeCursor,
    changes:[{objectType:'node',id:record.id,revision:record.revision,action:'updated'}]},layout);
  t.q.move(record.id,{x:260,y:180});assert.equal(await t.q.flush(),true);
  assert.deepEqual(handoffs[1][0].before,{x:200,y:140});
  assert.deepEqual(handoffs[1][0].after,{x:260,y:180});
  assert.deepEqual(t.sent[0].payload.position,{x:100,y:100});assert.deepEqual(t.errors,[]);release();
});

test('a live gesture retains its captured origin while the preceding layout receipt is pending',async()=>{
  const t=setup(),gate=t.block(),id=t.q.create(input(),t.state),release=t.q.retainGesture(),handoffs=[];
  t.onMove((_state,_id,_position,steps)=>handoffs.push(structuredClone(steps)));
  await new Promise(r=>setImmediate(r));t.q.move(id,{x:200,y:140});gate.resolve();await t.q.flush();
  assert.equal(t.state.nodes[0].presentation.x,100); // Its earlier layout has not been acknowledged yet.
  t.q.move(t.q.resolve(id),{x:260,y:180},{x:200,y:140});assert.equal(await t.q.flush(),true);
  assert.deepEqual(handoffs[1][0].before,{x:200,y:140});
  assert.deepEqual(handoffs[1][0].after,{x:260,y:180});assert.deepEqual(t.errors,[]);release();
});

test('a temporary connection gesture keeps its creation revision after the queue becomes empty',async()=>{
  const t=setup(),gate=t.block(),a=t.q.create(input(),t.state),release=t.q.retainGesture(),captured=t.q.project(t.state);
  gate.resolve();await t.q.flush();const real=t.state.nodes[0];real.revision++;
  t.q.create(input('image'),captured,{anchorNodeId:a,direction:'upstream'});release();
  assert.equal(await t.q.flush(),false);assert.equal(t.sent.length,1);
  assert.ok(t.q.reason.includes('其他入口修改'));
});

test('a late formal connection keeps its captured version and cannot overwrite a foreign update',async()=>{
  const t=setup(),source=t.existing(),target=t.existing(),release=t.q.retainGesture(),captured=structuredClone(t.state);
  target.revision++;t.q.connect(source.id,target.id,captured);release();await t.q.flush();
  assert.equal(t.sent[0].expectedVersions[0].revision,1);assert.equal(t.state.references.length,0);
  assert.equal(t.q.paused,true);assert.ok(t.q.reason.includes('VERSION_CONFLICT'));
});

test('a fresh formal gesture may use an already observed foreign version without inheriting an old gesture baseline',async()=>{
  const t=setup(),a=t.q.create(input(),t.state),release=t.q.retainGesture();await t.q.flush();
  const real=t.state.nodes[0];real.revision++;
  t.q.create(input('image'),structuredClone(t.state),{anchorNodeId:real.id,direction:'upstream'});
  assert.equal(await t.q.flush(),true);release();assert.equal(t.sent[1].expectedVersions[0].revision,2);
});

test('an expired temporary identity cannot silently acquire a fresh business baseline',async()=>{
  const t=setup(),a=t.q.create(input(),t.state),captured=t.q.project(t.state);await t.q.flush();
  t.state.nodes[0].revision++;t.q.create(input(),captured,{anchorNodeId:a,direction:'upstream'});await t.q.flush();
  assert.equal(t.sent.length,1);assert.ok(t.q.reason.includes('手势已结束'));
});

test('a fresh gesture from a just-replaced DOM identity uses the captured formal version',async()=>{
  const t=setup(),a=t.q.create(input(),t.state);await t.q.flush();
  const formal=t.state.nodes[0];formal.revision++;
  t.q.create(input(),structuredClone(t.state),{anchorNodeId:a,direction:'upstream'});
  assert.equal(await t.q.flush(),true);assert.equal(t.sent[1].payload.anchorNodeId,formal.id);
  assert.equal(t.sent[1].expectedVersions[0].revision,2);
});

test('an aliased placeholder before snapshot replacement still uses its creation evidence',async()=>{
  const t=setup(),gate=t.block(),a=t.q.create(input(),t.state),release=t.q.retainGesture();
  await new Promise(r=>setImmediate(r));const original=structuredClone(t.sent[0]),old=structuredClone(t.state);
  const receipt=t.apply(original);
  t.q.observe({operationId:a,projectId:t.state.project.id,cursor:receipt.changeCursor,changes:receipt.changes});
  const captured=t.q.project(old),real=t.q.resolve(a);assert.equal(captured.nodes[0].id,real);assert.equal(captured.nodes[0].revision,0);
  t.q.acknowledge(receipt,original);t.state.nodes[0].revision++;
  t.q.create(input(),captured,{anchorNodeId:real,direction:'upstream'});
  release();t.q.detach();gate.resolve();await t.q.flush();
  const q=t.restore();assert.equal(await q.resume(),false);
  assert.equal(t.sent.length,1);assert.ok(q.reason.includes('其他入口修改'));
});

test('invalid local request feedback identifies an unsent request rather than a host response',async()=>{
  const t=setup();t.q.create(input('unsupported'),t.state);assert.equal(await t.q.flush(),false);
  assert.equal(t.sent.length,0);assert.ok(t.q.reason.includes('请求格式无效'));assert.ok(t.q.reason.includes('尚未发送'));
  assert.equal(t.q.reason.includes('响应格式'),false);
});

test('restored committed moves wait for their snapshot without spinning or issuing a duplicate create',async()=>{
  const t=setup(),gate=t.block(),id=t.q.create(input(),t.state);
  await new Promise(r=>setImmediate(r));const original=structuredClone(t.sent[0]),receipt=t.apply(original);
  t.q.acknowledge(receipt,original);t.q.move(t.q.resolve(id),{x:600,y:420});t.state.changeCursor=0;
  t.q.detach();gate.resolve();await t.q.flush();
  const q=t.restore();assert.equal(await q.resume(),false);assert.ok(q.reason.includes('等待同步'));
  assert.equal(t.sent.length,1);assert.equal(t.moves.length,0);
  t.state.changeCursor=receipt.changeCursor;assert.equal(await q.resume(),true);
  assert.deepEqual(t.moves,[{id:q.resolve(id),x:600,y:420}]);assert.equal(t.sent.length,1);
});

test('storage failures remain visible independently of the deduplicated queue recovery notice',async()=>{
  const state={project:{id:randomUUID()},changeCursor:0,nodes:[],generationSpecs:[],references:[],editorDocuments:[],groups:[]};
  const errors=[],gate=deferred();
  const q=new CanvasIntents('test',()=>state,async()=>null,()=>{},()=>false,(message,code)=>errors.push({message,code}),
    {getItem:()=>null,setItem(){throw Error('quota')},removeItem(){}},async()=>{await gate.promise;return true});
  const id=q.create(input(),state);
  assert.ok(errors.some(e=>e.code==='CANVAS_INTENT_STORAGE_ERROR'&&e.message.includes('无法写入')));
  assert.equal(q.project(state).nodes[0].id,id);assert.equal(q.cancel(id),true);gate.resolve();await q.flush();
});

test('unsent creation undo retains local redo without clearing other intentions',async()=>{
  const prep=deferred(),t=setup({prepare:()=>prep.promise});
  const a=t.q.create(input(),t.state),b=t.q.create(input('image'),t.state);
  assert.equal(t.q.cancelAction(b),true);assert.equal(t.q.project(t.state).nodes.length,1);
  assert.ok(t.q.localRedo);prep.resolve(true);await t.q.flush();
  assert.equal(t.sent.length,1);assert.equal(t.q.redoLocal(),true);await t.q.flush();
  assert.equal(t.sent.length,2);assert.equal(t.state.nodes.length,2);assert.notEqual(a,b);
});

test('every completed move of an unconfirmed node is handed to layout in order',async()=>{
  const prep=deferred(),t=setup({prepare:()=>prep.promise}),id=t.q.create(input(),t.state),steps=[];
  t.onMove((state,nid,p)=>steps.push({...p}));
  t.q.move(id,{x:200,y:100});const first=t.q.latestAction;
  t.q.move(id,{x:300,y:100});const second=t.q.latestAction;
  assert.notEqual(first.id,second.id);assert.equal(t.q.cancelAction(second.id),true);
  assert.equal(t.q.project(t.state).nodes[0].presentation.x,200);
  assert.equal(t.q.redoLocal(),true);prep.resolve(true);await t.q.flush();
  assert.equal(t.sent[0].payload.position.x,100);
  assert.equal(steps.at(-1).x,300);
});

test('an acknowledged layout handoff is not repeated after queue recovery',async()=>{
  const t=setup(),gate=t.block(),id=t.q.create(input(),t.state);
  await new Promise(r=>setImmediate(r));
  const creation=t.sent[0],receipt=t.apply(creation);t.q.acknowledge(receipt,creation);
  const real=t.q.resolve(id);t.q.move(real,{x:200,y:100});const gesture=t.q.latestAction;
  const record=t.state.nodes[0],revision=record.revision;
  record.presentation.x=200;record.revision++;t.state.changeCursor++;
  const layout={command:'canvas.layout',projectId:t.state.project.id,operationId:randomUUID(),
    expectedVersions:[{objectType:'node',id:real,revision}],payload:{nodes:[{nodeId:real,x:200,y:100}],groups:[],
      gestures:[{id:gesture.id,nodes:[{nodeId:real,before:{x:100,y:100},after:{x:200,y:100}}],groups:[]}]}};
  t.q.acknowledge({...receipt,operationId:layout.operationId,command:'canvas.layout',changeCursor:t.state.changeCursor,
    changes:[{objectType:'node',id:real,revision:record.revision,action:'updated'}]},layout);
  assert.equal(t.q.latestAction,null);
  const previous=t.q;previous.detach();gate.resolve();await previous.flush();
  const q=t.restore();assert.equal(await q.resume(),true);
  assert.equal(t.sent.length,1);assert.equal(t.moves.length,0);assert.equal(q.pending,false);
});
