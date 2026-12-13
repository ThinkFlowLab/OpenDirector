'use strict';
const el=id=>document.getElementById(id),events=[],Sync=OpenDirectorProjectSync,Requests=OpenDirectorRequests;
let csrf='',instance='',workspace=null,host=null,current=null,busy=false,refreshGeneration=0,agentCheck=null,textChat=null,taskPanel=null;
let snapshot=null,selectedNodeId=null,textBaseline=null,textDirty=false,textConflict=false,foundationReport=null;
const previewErrors=[],textCache=new Map(),cards=new Map();
let requestState={requests:[],recent:[],issues:[],validationFaultsEnabled:false},journalReady=false;
function blocked(pid=current?.id,target=null){
 return !journalReady||requestState.issues.length>0||requestState.requests.some(r=>r.request.projectId===pid&&!['confirmed','refused'].includes(r.state)&&
  (target===null||r.request.command===target||r.request.payload.nodeId===target));
}
function log(type,value){events.push({observedAt:new Date().toISOString(),type,value});if(events.length>150)events.shift();el('observations').textContent=JSON.stringify(events.slice(-12),null,2);}
function connectionFailed(error){
 csrf='';refreshGeneration++;follower.pause();follower.emit('error',{lastError:error.message});
 el('connection').textContent='连接不可用，请通过上方“项目存储检查”重新打开。不会重新提交业务写入。';
 el('message').textContent=error.message;el('message').className='error';log('connection-required',{message:error.message});controls();
}
const follower=new Sync.Follower({
 snapshot:async(pid,signal)=>(await api('/api/v1/query',{contractVersion:1,projectId:pid,query:'project.snapshot',payload:{}},signal)).state,
 watch:Sync.watch,
 verify:async signal=>{const h=await api('/api/v1/host/status',undefined,signal);if(h.instanceId!==instance||['stopping','stopped','failed'].includes(h.state))throw Sync.fatal('宿主实例或状态已变化，请通过原生入口重新连接');if(h.state!=='ready')throw Error('宿主正在恢复，等待重新连接');host=h;},
 apply:applySnapshot,
 status:s=>{el('sync-state').textContent=JSON.stringify(s,null,2);log('sync-state',s);controls();},
 failure:connectionFailed
});
function controls(){
 taskPanel?.controls();
 const connected=!!csrf;
 agentCheck?.controls();
 textChat?.controls();
 el('create').disabled=!connected||busy||blocked(null)||textDirty;
 for(const id of ['rename','external-rename'])el(id).disabled=!connected||busy||blocked(current?.id,'project.rename')||!current||textDirty;
 for(const id of ['create-text','create-image'])el(id).disabled=!connected||busy||blocked(current?.id,'node.create')||!current||textDirty;
 el('foundation').disabled=!connected||busy||!current||textDirty;
 el('close').disabled=!connected||busy||!current||textDirty;
 el('refresh').disabled=!connected||busy;el('copy').disabled=!instance;el('reconcile').disabled=!connected||busy||!journalReady;
 const chosen=snapshot?.nodes.find(n=>n.id===selectedNodeId);
 el('save-text').disabled=!connected||busy||blocked(current?.id,selectedNodeId)||!textBaseline;
 el('discard-text').disabled=busy||!textDirty;
 el('external-save-text').disabled=!connected||busy||blocked(current?.id,selectedNodeId)||chosen?.kind!=='text';
 el('import-png').disabled=!connected||busy||blocked(current?.id,selectedNodeId)||chosen?.kind!=='image';
 // Local drafting remains possible while a submitted save is being observed.
 el('text-body').disabled=!textBaseline;
 el('draft-status').textContent=textDirty?(textConflict?'当前节点已被其他操作修改，草稿与原编辑基线均已保留；保存将进行正式冲突校验，请先核对或放弃草稿。':'正文尚未保存，自动同步与刷新均保留草稿及原编辑基线。'):'显示已保存内容；修改后请点击保存正文。';
 el('draft-status').className=textConflict?'error':'';
 for(const b of el('projects').querySelectorAll('button'))b.disabled=!connected||busy||textDirty||!!textChat?.dirty||!!taskPanel?.dirty;
 for(const b of el('nodes').querySelectorAll('button'))b.disabled=!connected||busy||textDirty;
 for(const b of el('requests').querySelectorAll('button'))b.disabled=!connected||busy;
 const active=connected&&current&&host?.openProjects.includes(current.id)&&follower.state.projectId===current.id&&Number.isSafeInteger(follower.state.appliedCursor);
 el('pause-sync').disabled=!active||follower.state.status==='paused';el('resume-sync').disabled=!active||follower.state.status!=='paused';el('resync-test').disabled=!active||busy;
 el('request-mode').disabled=!connected||busy||!journalReady||!requestState.validationFaultsEnabled;
 el('pending-message').textContent=!journalReady?'原请求记录尚未就绪，暂停提交；项目与内容仍可浏览。':requestState.issues.length?'原请求记录不可读取，暂停提交并保留原文件，请复制验收记录。':requestState.requests.length?'有 '+requestState.requests.length+' 项操作等待处理，各项独立保留。尚未发送可以取消；已发送或未知结果先核对。':'';
}
async function api(path,value,signal,timeoutMs=8000){
 try{return await Sync.request(path,value,csrf,signal,timeoutMs);}catch(e){if(e.fatal&&instance)connectionFailed(e);throw e;}
}
function renderWorkspace(){
 const w=workspace,h=host;if(!w||!h)return;
 el('root').textContent='项目目录：'+w.projectsRoot;
 const issues=[...w.issues,...h.issues];el('issues').textContent=issues.length?JSON.stringify(issues,null,2):'';
 const list=el('projects');list.replaceChildren();
 for(const project of w.projects){
  const row=document.createElement('div');row.className='project'+(project.id===current?.id?' selected':'');
  const title=document.createElement('div');title.className='name';title.textContent=project.name;
  const info=document.createElement('p');info.textContent=project.id+' · 修订 '+project.revision+' · '+(h.openProjects.includes(project.id)?'已打开':'已关闭');
  const button=document.createElement('button');button.textContent='打开项目';button.disabled=!csrf||busy||textDirty;
  button.onclick=()=>run(async()=>{follower.stop();await api('/api/v1/workspace/enter',{contractVersion:1,projectId:project.id});await refresh();log('project-opened',project.id);});
  row.append(title,info,button);list.append(row);
 }
 if(!w.projects.length)list.textContent='暂无项目，请创建一个验收项目。';
 el('current').textContent=current?JSON.stringify({project:current,open:h.openProjects.includes(current.id),instanceId:instance},null,2):'尚未选择项目';
}
async function refresh(){
 const generation=++refreshGeneration;
 const [w,h]=await Promise.all([api('/api/v1/workspace'),api('/api/v1/host/status')]);
 if(generation!==refreshGeneration)return;
 if(h.instanceId!==instance||h.state!=='ready'){const e=Sync.fatal('宿主已变化，请通过上方入口重新打开项目检查');connectionFailed(e);throw e;}
 workspace=w;host=h;el('connection').textContent='已连接 · '+instance+' · '+h.state;
 const next=w.projects.find(p=>p.id===(textDirty&&current?current.id:w.projectId))||null;
 if(current?.id!==next?.id){snapshot=null;selectedNodeId=null;textBaseline=null;textDirty=false;textConflict=false;cards.clear();textCache.clear();el('nodes').replaceChildren();}
 current=next;await refreshRequests(false);renderWorkspace();
 if(!current){follower.stop();chooseNode(null);}
 else if(follower.state.projectId!==current.id){await follower.start(current.id,!h.openProjects.includes(current.id));}
 else{if(!h.openProjects.includes(current.id))follower.pause();await follower.refresh();}
 if(generation!==refreshGeneration)return;
 log('workspace-read',{projects:w.projects,selected:w.projectId,openProjects:h.openProjects,instanceId:instance,issues:[...w.issues,...h.issues]});await agentCheck?.read();await textChat?.project();await taskPanel?.project();controls();
}
async function run(action){
 if(busy||!csrf)return;busy=true;controls();el('message').textContent='处理中…';
 try{await action();if(csrf){el('message').textContent='已完成';el('message').className='ok';}}
 catch(error){el('message').textContent=(error.code?error.code+'：':'')+error.message;el('message').className=error.held?'':'error';log(error.held?'request-held':'error',{code:error.code||'UNKNOWN',message:error.message});}
 finally{busy=false;controls();}
}
const stateLabels={prepared:'尚未发送',submitting:'处理中',unknown:'结果待确认',confirmed:'已确认',refused:'提交被拒绝',cancelled:'已取消未发送请求'};
function renderRequests(){
 const container=el('requests');container.replaceChildren();
 for(const record of requestState.requests){
  const card=document.createElement('div');card.className='node-card';card.dataset.requestId=record.id;
  const title=document.createElement('strong');title.textContent=record.request.command+' · '+(record.processing?'处理中':stateLabels[record.state]);
  const info=document.createElement('pre');info.textContent=JSON.stringify({operationId:record.request.operationId,projectId:record.request.projectId,targetProjectId:record.targetProjectId,requestFingerprint:record.requestFingerprint,attempts:record.attempts,lastCheck:record.lastCheck,receipt:record.receipt,failure:record.failure},null,2);
  card.append(title,info);
  const button=(label,action)=>{const b=document.createElement('button');b.textContent=label;b.onclick=()=>run(action);card.append(b);};
  button('核对原操作',()=>reconcileOne(record));
  if(record.state==='prepared'){
   button('发送原请求',()=>sendAndRefresh(record));
   button('取消未发送请求',async()=>{Requests.record(await api('/api/v1/requests/'+record.id+'/cancel',{contractVersion:1}),host.dataKey,record);await refreshRequests(false);});
  }else if(record.state==='unknown'&&!record.processing){
   button('按原请求重试',()=>sendAndRefresh(record));
  }
  if(['confirmed','refused'].includes(record.state))button('确认处理结果',()=>acceptRecord(record));
  container.append(card);
 }
 if(!requestState.requests.length)container.textContent='没有待处理的原请求。';
 el('request-results').textContent=JSON.stringify(requestState.recent,null,2);controls();
}
async function refreshRequests(reconcile){
 try{
  requestState=Requests.listing(await api('/api/v1/requests'),host.dataKey);journalReady=true;
  if(reconcile&&!requestState.issues.length){
   for(const original of [...requestState.requests]){
    const result=Requests.record(await api('/api/v1/requests/'+original.id+'/reconcile',{contractVersion:1}),host.dataKey,original);
    log('request-lookup',result);
    if(['confirmed','refused'].includes(result.state))await acknowledgeRecord(result);
   }
   requestState=Requests.listing(await api('/api/v1/requests'),host.dataKey);
  }
 }catch(e){journalReady=false;log('request-journal-error',{code:e.code||'UNKNOWN',message:e.message});throw e;}
 finally{renderRequests();}
}
async function acknowledgeRecord(record){
 Requests.record(record,host.dataKey);
 requestState.requests=requestState.requests.map(r=>r.id===record.id?record:r);
 log('request-confirmed',record);
 try{
  Requests.record(await api('/api/v1/requests/'+record.id+'/acknowledge',{contractVersion:1,requestFingerprint:record.requestFingerprint}),host.dataKey,record);
  return true;
 }catch(e){log('request-acknowledgement-pending',{id:record.id,knownState:record.state,code:e.code||'NETWORK',message:e.message});return false;}
}
async function acceptRecord(record){await acknowledgeRecord(record);await refresh();}
async function reconcileOne(record){
 const result=Requests.record(await api('/api/v1/requests/'+record.id+'/reconcile',{contractVersion:1}),host.dataKey,record);
 log('request-lookup',result);
 if(['confirmed','refused'].includes(result.state)){await acceptRecord(result);return;}
 await refreshRequests(false);
 if(result.state!=='prepared')throw Error(result.processing?'原操作仍在处理中，请等待核对；不会自动重发。':'暂未查到原回执，保留原请求；这不代表保存失败，可稍后核对或明确按原请求重试。');
}
async function sendOriginal(record,mode){
 // Retry deliberately uses the stored immutable request; it never rebases it.
 let result;
 try{
  result=Requests.record(await api('/api/v1/requests/'+record.id+'/submit',{contractVersion:1,validationFault:mode}),host.dataKey,record);
  if(!['confirmed','refused'].includes(result.state))throw Error('结果待确认，请核对原操作。');
  await acknowledgeRecord(result);
 }catch(e){
  if(typeof e.code!=='string'||e.status>=500||e.code==='RECEIPT_UNKNOWN'){e=Object.assign(new Error('提交结果待确认，请核对原操作。'+e.message),{code:'RECEIPT_UNKNOWN',status:e.status});}
  log('request-result-unknown',{id:record.id,operationId:record.request.operationId,code:e.code,message:e.message});throw e;
 }
 finally{if(csrf)try{await refreshRequests(false);}catch(e){log('request-refresh-pending',{message:e.message});}}
 if(result.state==='refused')throw Error(result.failure.code+'：'+result.failure.message);
 if(result.receipt.outcome==='rejected')throw Error(result.receipt.error.code+'：'+result.receipt.error.message);
 return result.receipt;
}
async function sendAndRefresh(record){
 const receipt=await sendOriginal(record,'none');
 if(record.request.projectId===current?.id)await follower.refresh();else await refresh();
 return receipt;
}
async function command(name,projectId,payload,versions){
 const mode=el('request-mode').value;el('request-mode').value='none';
 const original={contractVersion:1,projectId,operationId:crypto.randomUUID(),command:name,expectedVersions:versions,payload};
 let record;
 try{record=Requests.record(await api('/api/v1/requests/prepare',original),host.dataKey,original);}
 catch(e){if(typeof e.code!=='string')e=Object.assign(new Error('原请求保留结果待核对，尚未继续业务提交。'+e.message),{code:'REQUEST_PREPARE_UNKNOWN'});throw e;}
 finally{if(csrf)await refreshRequests(false);}
 log('request-prepared',record);
 if(mode==='prepare_only'){const e=Error('原请求已可靠保留，尚未发送。请在原请求面板发送或取消。');e.code='REQUEST_PREPARED';e.held=true;throw e;}
 return sendOriginal(record,mode);
}
function assetOf(state,n){const r=state.resultVersions.find(r=>r.id===n.currentResultVersionId);return r?state.assets.find(a=>a.id===r.asset.assetId):null;}
function contentUrl(pid,asset){return '/api/v1/projects/'+pid+'/assets/'+asset.id+'/content';}
function chooseNode(id){
 const n=snapshot?.nodes.find(n=>n.id===id);selectedNodeId=n?.id||null;
 el('selected-node').textContent=n?JSON.stringify(n,null,2):'尚未选择节点';
 textBaseline=n?.kind==='text'?structuredClone(n):null;textDirty=false;textConflict=false;
 el('text-body').value=textBaseline&&assetOf(snapshot,n)?textCache.get(assetOf(snapshot,n).id)||'':'';controls();
}
async function readText(pid,asset,signal){
 const controller=new AbortController(),abort=()=>controller.abort();signal.addEventListener('abort',abort,{once:true});if(signal.aborted)abort();
 const timer=setTimeout(abort,8000);
 try{const response=await fetch(contentUrl(pid,asset),{cache:'no-store',signal:controller.signal});
  if(!response.ok){const e=new Error('正文读取失败：'+response.status);e.fatal=[401,403].includes(response.status);throw e;}return await response.text();
 }finally{clearTimeout(timer);signal.removeEventListener('abort',abort);}
}
async function applySnapshot(state,live,signal){
 const texts=new Map();
 await Promise.all(state.nodes.filter(n=>n.kind==='text').map(async n=>{
  const asset=assetOf(state,n);if(!asset)return;
  if(textCache.has(asset.id)){texts.set(asset.id,textCache.get(asset.id));return;}
  texts.set(asset.id,await readText(state.project.id,asset,signal));
 }));
 if(!live()||current?.id!==state.project.id)return;
 textCache.clear();for(const [id,text] of texts)textCache.set(id,text);
 snapshot=state;current=state.project;workspace.projects=workspace.projects.map(p=>p.id===current.id?current:p);renderWorkspace();
 const container=el('nodes'),present=new Set();
 for(const n of state.nodes){
  present.add(n.id);const asset=assetOf(state,n),key=JSON.stringify([n,asset,state.resultVersions.filter(r=>r.nodeId===n.id)]);
  if(cards.get(n.id)?.key===key)continue;
  const card=document.createElement('div');card.className='node-card';card.dataset.nodeId=n.id;
  const title=document.createElement('strong');title.textContent=n.title+' · '+n.kind;
  const info=document.createElement('pre');info.textContent=JSON.stringify({nodeId:n.id,revision:n.revision,currentResultVersionId:n.currentResultVersionId,selectionRevision:n.selectionRevision,resultVersionCount:state.resultVersions.filter(r=>r.nodeId===n.id).length,asset:asset?{id:asset.id,fingerprint:asset.fingerprint,metadata:asset.metadata}:null},null,2);
  const select=document.createElement('button');select.textContent='选择节点';select.onclick=()=>run(()=>chooseNode(n.id));card.append(title,info,select);
  if(asset&&n.kind==='image'){
   const old=cards.get(n.id),same=old?.assetId===asset.id,img=same?old.element.querySelector('img'):document.createElement('img');
   const caption=same?old.element.querySelector('.image-caption'):document.createElement('p');caption.className='image-caption';
   if(!same){img.className='preview';img.alt=n.title+' 已保存图片';caption.textContent='正在读取正式 PNG 素材…';
    img.onload=()=>{if(current?.id!==state.project.id||!img.isConnected)return;caption.textContent='正式图片已读取 · '+img.naturalWidth+'×'+img.naturalHeight;log('image-preview-loaded',{nodeId:n.id,assetId:asset.id,width:img.naturalWidth,height:img.naturalHeight});};
    img.onerror=()=>{if(current?.id!==state.project.id||!img.isConnected)return;const failure={nodeId:n.id,assetId:asset.id};previewErrors.push(failure);caption.textContent='正式图片读取失败，请复制验收记录。';caption.className='image-caption error';log('image-preview-failed',failure);};img.src=contentUrl(state.project.id,asset);
   }card.append(img,caption);
  }else if(asset&&n.kind==='text'){const pre=document.createElement('pre');pre.className='saved-text';pre.textContent=texts.get(asset.id);card.append(pre);}
  const old=cards.get(n.id);if(old)old.element.replaceWith(card);else container.append(card);
  cards.set(n.id,{key,element:card,assetId:asset?.id});
 }
 for(const [id,card] of cards)if(!present.has(id)){card.element.remove();cards.delete(id);}
 if(!state.nodes.length)container.textContent='当前项目暂无节点。';
 else if(container.firstChild?.nodeType===Node.TEXT_NODE)container.firstChild.remove();
 if(textDirty){const n=state.nodes.find(n=>n.id===textBaseline?.id);textConflict=!n||n.revision!==textBaseline.revision;}
 else{const selected=state.nodes.find(n=>n.id===selectedNodeId)||state.nodes[0];if(selected?.id!==selectedNodeId||selected?.revision!==textBaseline?.revision)chooseNode(selected?.id||null);}
 controls();log('content-applied',{projectId:current.id,cursor:state.changeCursor,nodeCount:state.nodes.length,resultVersionCount:state.resultVersions.length});
}
el('text-body').oninput=()=>{textDirty=true;controls();};
el('discard-text').onclick=()=>run(async()=>{textDirty=false;chooseNode(selectedNodeId);await follower.refresh();});
el('foundation').onclick=()=>run(async()=>{foundationReport=await api('/api/v1/projects/'+current.id+'/publication-check',{contractVersion:1});el('foundation-report').textContent=JSON.stringify(foundationReport,null,2);log('publication-check',foundationReport);if(!foundationReport.passed)throw new Error('发布底座检查未通过，请先不继续写入内容。');});
for(const [id,kind] of [['create-text','text'],['create-image','image']])el(id).onclick=()=>run(async()=>{const r=await command('node.create',current.id,{kind,position:{x:20+snapshot.nodes.length*40,y:40}},[]);await follower.refresh();if(!textDirty)chooseNode(r.location.nodeId);});
el('save-text').onclick=()=>run(async()=>{
 const n=textBaseline,pid=current.id,text=el('text-body').value;if(!n)throw Error('请选择文本节点');
 const r=await command('node.save_text',pid,{nodeId:n.id,text,format:'plain',baseResultVersionId:n.currentResultVersionId,baseSelectionRevision:n.selectionRevision,importToken:null},[{objectType:'node',id:n.id,revision:n.revision}]);
 if(current?.id!==pid||selectedNodeId!==n.id)return;
 await follower.refresh();const latest=snapshot.nodes.find(v=>v.id===n.id),revision=r.changes.find(c=>c.objectType==='node'&&c.id===n.id)?.revision??n.revision;
 if(latest?.revision===revision&&latest.currentResultVersionId===r.location?.resultVersionId&&textBaseline?.revision===n.revision){
  textBaseline=structuredClone(latest);textConflict=false;
  if(el('text-body').value===text){textDirty=false;chooseNode(n.id);}else textDirty=true;
 }
});
el('import-png').onclick=()=>run(async()=>{
 const n=snapshot.nodes.find(n=>n.id===selectedNodeId);if(n?.kind!=='image')throw new Error('请选择图片节点');
 const source=await fetch('/api/v1/validation/sample.png',{cache:'no-store'});if(!source.ok)throw new Error('内置 PNG 读取失败');
 const response=await fetch('/api/v1/projects/'+current.id+'/uploads?kind=image',{method:'POST',headers:{'Content-Type':'application/octet-stream','X-OpenDirector-CSRF':csrf},body:await source.arrayBuffer()});
 const upload=await response.json();if(!response.ok)throw new Error(upload.message||upload.code||'PNG 上传失败');log('png-upload',upload);
 await command('node.import_file',current.id,{nodeId:n.id,importToken:upload.importToken,name:'sample.png',incomingPolicy:'reject',impactFingerprint:null},[{objectType:'node',id:n.id,revision:n.revision}]);await follower.refresh();
});
el('create').onclick=()=>run(async()=>{const name=el('create-name').value.trim();if(!name)throw new Error('请输入项目名称');const receipt=await command('project.create',null,{name},[]);if(!textDirty){follower.stop();await api('/api/v1/workspace/enter',{contractVersion:1,projectId:receipt.projectId});}await refresh();});
el('rename').onclick=()=>run(async()=>{const name=el('rename-name').value.trim();if(!name||!current)throw new Error('请选择项目并填写新名称');await command('project.rename',current.id,{name},[{objectType:'project',id:current.id,revision:current.revision}]);await follower.refresh();});
el('close').onclick=()=>run(async()=>{if(!current)throw new Error('请选择项目');follower.stop();const result=await api('/api/v1/projects/'+current.id+'/close',{contractVersion:1});log('project-closed',result);await refresh();});
el('refresh').onclick=()=>run(refresh);
el('pause-sync').onclick=()=>{follower.pause();log('subscription-paused',follower.state.appliedCursor);};
el('resume-sync').onclick=()=>{log('subscription-resumed',follower.state.appliedCursor);follower.resume();};
el('resync-test').onclick=()=>{log('invalid-cursor-test',{after:Number.MAX_SAFE_INTEGER});follower.resume(true);};
el('external-rename').onclick=()=>run(async()=>{
 const name=el('external-name').value.trim(),pid=current.id;if(!name)throw Error('请输入第二客户端修改后的名称');
 const state=(await api('/api/v1/query',{contractVersion:1,projectId:pid,query:'project.snapshot',payload:{}})).state;
 await command('project.rename',pid,{name},[{objectType:'project',id:pid,revision:state.project.revision}]);
 log('observation-command-only',{projectId:pid,name});
});
el('external-save-text').onclick=()=>run(async()=>{
 const pid=current.id,nid=selectedNodeId,text=el('external-text').value;
 if(!text)throw Error('请输入并行写入的正文');
 const state=(await api('/api/v1/query',{contractVersion:1,projectId:pid,query:'project.snapshot',payload:{}})).state;
 const n=state.nodes.find(n=>n.id===nid);if(n?.kind!=='text')throw Error('请选择文本节点');
 await command('node.save_text',pid,{nodeId:n.id,text,format:'plain',baseResultVersionId:n.currentResultVersionId,baseSelectionRevision:n.selectionRevision,importToken:null},[{objectType:'node',id:n.id,revision:n.revision}]);
 log('parallel-text-command-only',{projectId:pid,nodeId:nid});
});
el('reconcile').onclick=()=>run(async()=>{await refreshRequests(true);await refresh();});
el('copy').onclick=async()=>{const text=JSON.stringify({stage:'2E',scope:'device-observation',userAcceptancePending:true,instanceId:instance,host,workspace,contentSnapshot:snapshot,sync:{...follower.state},draft:{dirty:textDirty,conflict:textConflict,baseline:textBaseline},publicationCheck:foundationReport,previewErrors,retainedRequests:requestState,journalReady,observations:events},null,2);el('report').hidden=false;el('report').value=text;el('report').select();try{await navigator.clipboard.writeText(text);}catch{el('message').textContent='请复制下方已选中的验收记录。';}};
agentCheck=new OpenDirectorAgentCheck.Panel({api,run,refresh,selected:()=>current,log,allowed:()=>!!csrf&&!busy&&!!current&&!!host?.openProjects.includes(current.id)&&!textDirty&&!blocked(current.id)});
textChat=new OpenDirectorTextAgent.Panel({api,selected:()=>current,log,onEdit:controls,allowed:()=>!!csrf&&!busy&&!!current&&!!host?.openProjects.includes(current.id)&&!textDirty&&!blocked(current.id)});
taskPanel=new OpenDirectorTaskAgent.TaskPanel({api,command,selected:()=>current,allowed:()=>!!csrf&&!busy&&!!current&&!!host?.openProjects.includes(current.id)&&!textDirty&&!blocked(current.id),run,refresh,chat:textChat});
window.addEventListener('pagehide',()=>follower.stop());
(async()=>{try{const session=await api('/api/v1/session');csrf=session.csrfToken;instance=session.instanceId;await run(async()=>{await refresh();await refreshRequests(true);await refresh();});}catch(error){el('message').textContent='会话不可用，请通过上方“项目存储检查”重新打开。';}finally{controls();}})();
