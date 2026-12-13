const test=require('node:test'),assert=require('node:assert/strict');
require('../stage/python/project-page/text-agent.js');const Panel=globalThis.OpenDirectorTextAgent.Panel;
const run={runId:'r',sessionId:'s',status:'running'};
function fixture(){
 const p=Object.create(Panel.prototype);Object.assign(p,{pid:'p',sid:'s',streams:new Map(),artifacts:new Map()});
 p.query=async(name,value)=>name==='agent.run.events'?{runId:'r',after:value.after,events:[],hasMore:false}:{items:[],nextCursor:null};
 p.api=async()=>({items:[],nextCursor:null});return p;
}
test('durable model deltas are resumed by exact cursor, never appended twice',async()=>{
 const p=fixture();const afters=[];
 p.query=async(name,value)=>{
  if(name!=='agent.run.events')return {items:[],nextCursor:null};
  afters.push(value.after);return {runId:'r',after:value.after,events:value.after?[]:[
   {eventSequence:1,type:'model.partial',payload:{stepId:'m',textDelta:'甲',reasoningDelta:''}},
   {eventSequence:2,type:'model.partial',payload:{stepId:'m',textDelta:'乙',reasoningDelta:''}}],hasMore:false};
 };
 await p.observe(run);await p.observe(run);assert.deepEqual(afters,[0,2]);assert.equal(p.streams.get('r').steps.get('m').text,'甲乙');
});
test('a skipped event never advances the acknowledged cursor',async()=>{
 const p=fixture();p.query=async()=>({runId:'r',after:0,events:[{eventSequence:2,type:'model.partial',payload:{}}]});
 await assert.rejects(()=>p.observe(run),/不连续/);assert.equal(p.streams.get('r').after,0);
});
test('a failed artifact read remains retryable after a terminal run',async()=>{
 const p=fixture();p.api=async()=>{throw Error('controlled disconnection')};
 await assert.rejects(()=>p.observe({...run,status:'succeeded'}),/disconnection/);assert.equal(p.streams.get('r').finished,false);
 p.api=async()=>({items:[{nodeId:'n'}],nextCursor:null});await p.observe({...run,status:'succeeded'});
 assert.equal(p.streams.get('r').finished,true);assert.equal(p.artifacts.get('r')[0].nodeId,'n');
});
test('late results cannot attach artifacts to a different selected project',async()=>{
 const p=fixture();p.api=async()=>{p.pid='other';return {items:[{nodeId:'n'}],nextCursor:null}};
 await p.observe({...run,status:'succeeded'});assert.equal(p.artifacts.size,0);
});
test('wrong project or Run identity is rejected before rendering query output',async()=>{
 const p=fixture();p.api=async()=>({contractVersion:1,projectId:'other',run:{runId:'r'}});
 await assert.rejects(()=>Panel.prototype.query.call(p,'agent.run.get',{runId:'r'}),/身份不符/);
 p.api=async()=>({contractVersion:1,projectId:'p',run:{runId:'wrong'}});
 await assert.rejects(()=>Panel.prototype.query.call(p,'agent.run.get',{runId:'r'}),/身份不符/);
});
test('a wrong draft receipt cannot clear the local dirty flag',async()=>{
 const p=fixture();Object.assign(p,{dirty:true,draftRevision:1,draftValue:()=>({parts:[]}),api:async()=>({projectId:'other',session:{sessionId:'s'}})});
 await assert.rejects(()=>p.saveDraft(),/身份不符/);assert.equal(p.dirty,true);
});
test('a mismatched retained-input response never authorizes submit or clears text',async()=>{
 const p=fixture(),body={value:'保留正文'},calls=[];
 Object.assign(p,{sending:false,runs:[],el:id=>id==='chat-body'?body:{disabled:false},draftValue:()=>({modelId:'m',mode:'write',parts:[{type:'text',text:body.value}]}),
  controls:()=>{},status:message=>{p.message=message},saveDraft:async()=>{},api:async path=>{calls.push(path);return {projectId:'wrong'}}});
 await p.send();assert.deepEqual(calls,['/api/v1/agent/inputs/prepare']);assert.equal(body.value,'保留正文');assert.match(p.message,/身份不符/);
});
test('context checkpoints may advance session revision without changing the sent draft',async()=>{
 const p=fixture(),draft={parts:[{type:'text',text:'已发送'}],modelId:'m',mode:'write'},body={value:'已发送'},requests=[];
 Object.assign(p,{ownedInput:'i',ownedDraft:draft,inputs:[{input:{requestId:'i',draftRevision:2},run:{runId:'r'}}],clearedInputs:new Set(),
  session:{revision:7,draft},draftValue:()=>draft,el:()=>body,onEdit:()=>{},api:async(path,value)=>{requests.push(value);return {projectId:'p',session:{sessionId:'s',revision:8,draft:value.draft}}}});
 await p.clearAcknowledged();assert.equal(requests.length,1);assert.equal(requests[0].expectedRevision,7);assert.equal(body.value,'');assert.equal(p.clearedInputs.has('i'),true);
});
test('server draft changed by another writer is never cleared after acceptance',async()=>{
 const p=fixture(),draft={parts:[{type:'text',text:'已发送'}]};
 Object.assign(p,{ownedInput:'i',ownedDraft:draft,inputs:[{input:{requestId:'i'},run:{runId:'r'}}],clearedInputs:new Set(),session:{revision:7,draft:{parts:[{type:'text',text:'另一份草稿'}]}},draftValue:()=>draft,
  api:async()=>assert.fail('must not clear a newer draft')});
 await p.clearAcknowledged();assert.equal(p.clearedInputs.size,0);
});
test('observing an accepted resume clears only its matching retained browser request',async()=>{
 const p=fixture(),values=new Map(),key='opendirector-agent-resume-pending:p:r';
 globalThis.sessionStorage={getItem:k=>values.get(k),removeItem:k=>values.delete(k)};
 const request={projectId:'p',runId:'r',requestId:'original'};values.set(key,JSON.stringify(request));values.set('other','keep');
 Object.assign(p,{controlRun:()=>({...run,status:'interrupted'}),api:async()=>({projectId:'p',runId:'r',items:[{request,control:{requestId:'original'},state:'accepted'}]}),status:()=>{}});
 await p.readResume();assert.equal(values.has(key),false);assert.equal(values.get('other'),'keep');
});
test('unknown resume remains retained and a foreign response cannot authorize execution',async()=>{
 const p=fixture(),values=new Map(),key='opendirector-agent-resume-pending:p:r';
 globalThis.sessionStorage={getItem:k=>values.get(k),removeItem:k=>values.delete(k)};
 const request={projectId:'p',runId:'r',requestId:'original'};values.set(key,JSON.stringify(request));
 Object.assign(p,{controlRun:()=>({...run,status:'interrupted'}),api:async()=>({projectId:'p',runId:'r',items:[{request,control:null,state:'unknown'}]}),status:()=>{}});
 await p.readResume();assert.equal(values.has(key),true);
 p.api=async()=>({projectId:'other',runId:'r',items:[]});await assert.rejects(()=>p.readResume(),/身份不符/);assert.equal(values.has(key),true);
});
test('completed resumed runs retain the read-only recovery-record entry',()=>{
 const p=fixture(),elements=new Map();
 Object.assign(p,{allowed:()=>true,busy:false,session:{},inputs:[],runs:[{...run,status:'succeeded'}],el:id=>{
  if(!elements.has(id))elements.set(id,{value:'',disabled:true});return elements.get(id);
 }});
 p.controls();assert.equal(elements.get('chat-resume-read').disabled,false);assert.equal(elements.get('chat-resume').disabled,true);
});
