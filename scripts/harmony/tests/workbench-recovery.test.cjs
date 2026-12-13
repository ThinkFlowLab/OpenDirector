const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const {stripTypeScriptTypes}=require('node:module');
const {randomUUID}=require('node:crypto');
const root=path.resolve(__dirname,'../../..');
function code(file){return stripTypeScriptTypes(fs.readFileSync(path.join(root,file),'utf8'),{mode:'transform'}).replace(/^export /gm,'');}
const native=code('apps/harmony/entry/src/main/ets/services/WorkbenchRecovery.ets');
const frontend=code('apps/web/src/client/harmonyConnection.ts');
const settle=()=>new Promise(resolve=>setImmediate(resolve));
function harness(options={}){
  let clock=0,url='resource://startup',identity='instance-a',state='ready',running=true,view={},linkCalls=0,startCalls=0;
  const loads=[],exchanges=[],origins=[];
  const context=vm.createContext({window:{},crypto:{randomUUID},URL,URLSearchParams,location:{origin:'http://127.0.0.1:32123'},setTimeout,clearTimeout,
    fetch:async(request,init)=>{exchanges.push({request,init});return {ok:!options.rejectExchange}}});
  const api=vm.runInContext(`(()=>{${frontend};${native};return {WorkbenchRecovery,installWorkbenchConnection,exchangeWorkbenchConnection,sessionExpired};})()`,context);
  let binding=null;
  const host={read:()=>JSON.stringify({state,running,livenessJson:JSON.stringify({instanceId:identity}),startupPhase:'http'}),
    start:()=>{startCalls++;if(!running){state='ready';running=true;}return host.read()},
    projectLink:async()=>{linkCalls++;if(options.rejectLink)throw Error('failed');return options.link??`http://127.0.0.1:32123/bootstrap#code=one-use-${linkCalls}`}};
  const page={getUrl:()=>url,runJavaScript:async script=>{if(options.deadPage)throw Error('renderer exited');const value=vm.runInContext(script,context);return value===undefined?'null':String(value)},
    loadUrl:next=>{loads.push(next);url=new URL(next).origin+'/';context.location.origin=new URL(next).origin;binding?.dispose();binding=null}};
  const service=new api.WorkbenchRecovery(host,page,{setOrigin:value=>origins.push(value)},value=>{view=value},()=>clock);
  function mount({phase='ready',id=identity,prepare=async()=>true}={}){
    binding=api.installWorkbenchConnection(async(link,expected)=>{await api.exchangeWorkbenchConnection(link);if(expected!==identity)throw Error('wrong instance');},prepare);
    binding.identify(id);binding.update(id,phase);return binding;
  }
  service.start();service.attach();
  return {api,service,host,page,context,loads,exchanges,origins,mount,options,
    tick:()=>service.tick(),advance:n=>{clock+=n},view:()=>view,links:()=>linkCalls,starts:()=>startCalls,
    hostState:(value,active=true)=>{state=value;running=active},instance:value=>{identity=value}};
}
async function ready(h){await h.tick();h.mount();await h.tick();assert.equal(h.view().phase,'connected');}
test('initial page load is not readiness; a matching React/session report is required',async()=>{
  const h=harness();await h.tick();assert.equal(h.loads.length,1);assert.equal(h.view().phase,'connecting');
  await h.tick();assert.equal(h.view().phase,'connecting');h.mount();await h.tick();assert.equal(h.view().phase,'connected');
});
test('wrong instance report cannot mark a page ready and the wait stays bounded',async()=>{
  const h=harness();await h.tick();h.mount({id:'other-instance'});h.advance(30001);await h.tick();assert.equal(h.view().phase,'failed');
});
test('session expiry renews in the mounted page without loading or replaying business operations',async()=>{
  const h=harness();await ready(h);const document=h.context.window.__opendirectorWorkbench.report.documentId;
  h.context.window.unsavedDraft='保留正文';h.api.sessionExpired();await h.tick();await settle();await h.tick();
  assert.equal(h.view().phase,'connected');assert.equal(h.loads.length,1);assert.equal(h.exchanges.length,1);
  assert.equal(h.starts(),1);assert.equal(h.origins.length,1);
  assert.equal(h.context.window.unsavedDraft,'保留正文');assert.equal(h.context.window.__opendirectorWorkbench.report.documentId,document);
  assert.equal(h.exchanges[0].request,'/api/v1/session/exchange');
});
test('failed automatic recovery stops; manual retry obtains a fresh one-use link',async()=>{
  const h=harness({rejectExchange:true});await ready(h);h.api.sessionExpired();await h.tick();await settle();await h.tick();
  assert.equal(h.view().phase,'failed');const n=h.links();await h.tick();await h.tick();assert.equal(h.links(),n);
  h.options.rejectExchange=false;h.service.retry();await h.tick();await settle();await h.tick();assert.equal(h.view().phase,'connected');assert.equal(h.links(),n+1);
});
test('changing origin is blocked when a draft or pending request cannot be left safely',async()=>{
  const h=harness();await h.tick();h.mount({prepare:async()=>false});await h.tick();h.options.link='http://127.0.0.1:32124/bootstrap#code=new';h.instance('instance-b');
  await h.tick();await settle();await h.tick();assert.equal(h.view().phase,'protected');assert.equal(h.loads.length,1);
  h.service.retry();await settle();await h.tick();assert.equal(h.view().phase,'connected');assert.equal(h.loads.length,1);
});
test('safe origin change loads once and waits for a new document identity',async()=>{
  const h=harness();await ready(h);h.options.link='http://127.0.0.1:32124/bootstrap#code=new';h.instance('instance-b');
  await h.tick();await settle();await h.tick();assert.equal(h.loads.length,2);assert.equal(h.view().phase,'connecting');
  h.mount();await h.tick();assert.equal(h.view().phase,'connected');
});
test('a pending preparation cannot repeatedly issue bootstrap links or reset its timeout',async()=>{
  const h=harness();await h.tick();h.mount({prepare:()=>new Promise(()=>{})});await h.tick();
  h.options.link='http://127.0.0.1:32124/bootstrap#code=new';h.instance('instance-b');await h.tick();const calls=h.links();
  h.advance(30001);await h.tick();assert.equal(h.view().phase,'failed');assert.equal(h.links(),calls);
});
test('renderer failure has a native recovery path without requiring JavaScript',async()=>{
  const h=harness();await ready(h);h.options.deadPage=true;h.service.pageFailed();assert.equal(h.view().phase,'failed');
  h.service.retry();await h.tick();assert.equal(h.loads.length,2);h.options.deadPage=false;h.mount();await h.tick();assert.equal(h.view().phase,'connected');
});
test('intentional exit is not automatically restarted',async()=>{
  const h=harness();await ready(h);h.context.window.__opendirectorWorkbench.report.phase='stopped';h.hostState('stopped',false);
  const calls=h.starts();await h.tick();assert.equal(h.view().phase,'stopped');assert.equal(h.starts(),calls);
});
test('manual reopen after exit uses a fresh page so the old React stopped flag is discarded',async()=>{
  const h=harness();await ready(h);h.context.window.__opendirectorWorkbench.report.phase='stopped';h.hostState('stopped',false);await h.tick();
  h.service.retry();await h.tick();await settle();await h.tick();assert.equal(h.loads.length,2);h.mount();await h.tick();assert.equal(h.view().phase,'connected');
});
test('retry waits for an owned stopping process instead of starting duplicates',async()=>{
  const h=harness();await ready(h);h.hostState('failed',true);await h.tick();const calls=h.starts();h.service.retry();await h.tick();assert.equal(h.starts(),calls);
  h.hostState('stopped',false);await h.tick();assert.equal(h.starts(),calls+1);
});
test('disposal ignores an outstanding late connection result',async()=>{
  const h=harness();let resolve;h.host.projectLink=()=>new Promise(r=>{resolve=r});const pending=h.tick();h.service.dispose();resolve('http://127.0.0.1:32123/bootstrap#code=late');await pending;assert.equal(h.loads.length,0);
});
test('external connection handoff is rejected before any exchange',async()=>{
  const h=harness();await assert.rejects(h.api.exchangeWorkbenchConnection('https://example.com/bootstrap#code=x'));assert.equal(h.exchanges.length,0);
});
test('page recovery does not turn a stopped report back into ready when an old async renewal completes',async()=>{
  const h=harness();let resolve;const b=h.api.installWorkbenchConnection(()=>new Promise(r=>{resolve=r}),async()=>true);
  h.context.window.__opendirectorWorkbench.reconnect('ignored','instance-a');b.update('instance-a','stopped');resolve();await settle();assert.equal(h.context.window.__opendirectorWorkbench.report.phase,'stopped');
});

test('application rendering origin survives page recovery and clears on host loss or replacement',async()=>{
 const h=harness();await ready(h);assert.equal(h.service.executionOrigin(),'http://127.0.0.1:32123');
 h.service.pageFailed();assert.equal(h.view().phase,'failed');assert.equal(h.service.executionOrigin(),'http://127.0.0.1:32123');
 h.service.retry();await h.tick();assert.equal(h.view().phase,'connecting');assert.equal(h.service.executionOrigin(),'http://127.0.0.1:32123');
 h.instance('replacement');assert.equal(h.service.executionOrigin(),'');
 h.instance('instance-a');h.hostState('stopped',false);assert.equal(h.service.executionOrigin(),'');
});
