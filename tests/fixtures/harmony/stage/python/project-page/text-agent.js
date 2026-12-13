/* 3C: real text Agent UI over durable sessions, input receipts and event cursors. */
'use strict';
(function(root){
 const final=s=>['succeeded','stopped','failed','needs_input'].includes(s);
 const canonical=v=>Array.isArray(v)?v.map(canonical):v&&typeof v==='object'?Object.fromEntries(Object.keys(v).sort().map(k=>[k,canonical(v[k])])):v;
 const equal=(a,b)=>JSON.stringify(canonical(a))===JSON.stringify(canonical(b));
 class Panel {
  constructor({api,selected,allowed,log,onEdit=()=>{}}){
   Object.assign(this,{api,selected,allowed,log,onEdit});this.el=id=>document.getElementById(id);
   this.pid=null;this.sid=null;this.session=null;this.catalog=null;this.runs=[];this.inputs=[];this.cards=new Map();
   this.streams=new Map();this.artifacts=new Map();this.busy=false;this.sending=false;this.dirty=false;this.generation=0;
   this.before=null;this.timer=null;this.polling=false;this.closed=false;this.requestAbort=new AbortController();
   this.editingModel=null;this.testToken=null;this.testConfig=null;this.modelPending=sessionStorage.getItem('opendirector-3c-model-operation');this.clearedInputs=new Set();
   const act=(id,fn)=>{this.el(id).onclick=()=>this.action(fn);};
   act('chat-model-refresh',()=>this.models());act('chat-model-save',()=>this.saveModel());act('chat-model-test',()=>this.testModel());
   act('chat-model-query',()=>this.checkModelOperation());
   this.el('chat-model-new').onclick=()=>this.editModel(null);
   act('chat-new-session',()=>this.newSession());act('chat-refresh',()=>this.refreshSessions());
   this.el('chat-sessions').onchange=()=>this.action(()=>this.choose(this.el('chat-sessions').value));
   this.el('chat-body').oninput=()=>{this.dirty=true;this.controls();this.onEdit();};
   for(const id of ['chat-model','chat-mode'])this.el(id).onchange=()=>{this.dirty=true;this.controls();this.onEdit();};
   act('chat-draft-save',()=>this.saveDraft());act('chat-draft-clear',()=>this.clearDraft());
   this.el('chat-send').onclick=()=>this.send();
   act('chat-stop',()=>this.control('stop'));act('chat-reconcile',()=>this.control('reconcile'));
   act('chat-resume',()=>this.resume());act('chat-resume-read',()=>this.readResume());
   act('chat-older',()=>this.older());act('chat-input-older',()=>this.readInputs(true));
   act('chat-copy',()=>this.copy());
   this.creative=root.OpenDirectorCreativeInput?new root.OpenDirectorCreativeInput.CreativeInput(this):null;
   root.addEventListener?.('pagehide',()=>this.close());
  }
  status(message,error=false){this.el('chat-status').textContent=message;this.el('chat-status').className=error?'error':'';}
  async action(fn){if(this.busy||this.closed)return;this.busy=true;this.controls();try{await fn();}catch(e){this.status((e.code?e.code+'：':'')+e.message,true);}finally{this.busy=false;this.controls();}}
  controls(){
   const ready=this.allowed()&&!this.closed,session=ready&&!!this.sid&&!!this.session,active=this.activeRun;
   const pending=this.inputs.some(v=>!v.run&&v.state!=='cancelled');
   for(const id of ['chat-model-save','chat-model-test','chat-model-query','chat-model-new','chat-model-refresh','chat-new-session','chat-refresh'])this.el(id).disabled=!ready||this.busy;
   this.el('chat-sessions').disabled=!ready||this.busy||this.sending;
   this.el('chat-new-session').disabled=!ready||this.busy||this.dirty||this.sending;
   for(const id of ['chat-body','chat-model','chat-mode'])this.el(id).disabled=!session;
   for(const id of ['chat-draft-save','chat-draft-clear'])this.el(id).disabled=!session||this.busy||this.sending;
   const unresolved=this.runs.some(r=>r.status==='interrupted');
   this.el('chat-send').disabled=!session||this.busy||this.sending||!!active||pending||unresolved||!this.el('chat-body').value.trim()||!this.el('chat-model').value;
   this.el('chat-stop').disabled=!session||!this.controlRun()||final(this.controlRun()?.status)||this.busy;
   this.el('chat-reconcile').disabled=!session||this.controlRun()?.status!=='interrupted'||this.busy;
   this.el('chat-resume').disabled=!session||this.controlRun()?.status!=='interrupted'||this.busy||!this.recovery?.recovery?.canResume||this.recovery.run.runId!==this.controlRun()?.runId;
   this.el('chat-resume-read').disabled=!session||!(this.controlRun()||this.runs.at(-1))||this.busy;
   this.el('chat-older').disabled=!session||!this.before||this.busy;
   this.el('chat-input-older').disabled=!session||!this.inputBefore||this.busy;
   this.el('chat-copy').disabled=!session||this.busy;this.creative?.controls(ready,session);
  }
  controlRun(){return this.activeRun?.sessionId===this.sid?this.activeRun:this.runs.findLast(r=>r.status==='interrupted');}
  async project(){
   const pid=this.selected()?.id;if(pid===this.pid){this.controls();return;}
   ++this.generation;clearTimeout(this.timer);this.requestAbort.abort();this.requestAbort=new AbortController();
   this.pid=pid||null;this.sid=null;this.session=null;this.runs=[];this.inputs=[];this.dirty=false;this.activeRun=null;
   this.cards.clear();this.streams.clear();this.artifacts.clear();this.el('chat-thread').replaceChildren();this.el('chat-inputs').replaceChildren();
   this.el('chat-body').value='';this.el('chat-sessions').replaceChildren();this.controls();
   if(pid){await this.models();await this.creative?.refresh();await this.refreshSessions();}else this.status('请先选择并打开一个项目。');
  }
  async models(){
   const catalog=await this.api('/api/v1/models');this.catalog=catalog;
   const current=this.el('chat-model').value;this.el('chat-model').replaceChildren();
   for(const m of catalog.models){const o=document.createElement('option');o.value=m.id;o.textContent=m.providerId+' / '+m.modelName+(m.id===catalog.defaultModelIds.text?'（默认）':'');this.el('chat-model').append(o);}
   this.el('chat-model').value=catalog.models.some(m=>m.id===current)?current:catalog.defaultModelIds.text||'';
   const box=this.el('chat-model-list');box.replaceChildren();
   for(const m of catalog.models){
    const row=document.createElement('div');row.className='node-card';const info=document.createElement('p');
    info.textContent=m.providerId+' / '+m.modelName+' · '+(m.hasKey?'已配置密钥':'未配置密钥')+' · '+m.verification+(m.id===catalog.defaultModelIds.text?' · 默认':'');row.append(info);
    for(const [label,fn] of [['编辑',()=>this.editModel(m)],['设为默认',()=>this.mutateModel('default',m.id)],['删除',()=>this.mutateModel('delete',m.id)]]){
     const b=document.createElement('button');b.textContent=label;b.onclick=()=>this.action(fn);row.append(b);
    }box.append(row);
   }
   this.controls();return catalog;
  }
  editModel(model){
   this.editingModel=model?.id||null;this.el('chat-provider').value=model?.providerId||'deepseek';
   this.el('chat-model-name').value=model?.modelName||'';this.el('chat-key').value='';this.el('chat-key-action').value=model?'keep':'replace';
   this.testToken=null;this.testConfig=null;this.el('chat-model-config').open=true;
   this.el('chat-model-hint').textContent=model?'正在编辑现有模型；留空密钥并选择“保留”即可沿用。':'新增文本模型：填写实际模型名称和设备端 API Key。';
  }
  config(){
   const c={kind:'text',id:this.editingModel,providerId:this.el('chat-provider').value,modelName:this.el('chat-model-name').value.trim(),keyAction:this.el('chat-key-action').value};
   if(c.keyAction==='replace')c.apiKey=this.el('chat-key').value;
   return c;
  }
  async testModel(){
   const config=this.config();this.el('chat-model-hint').textContent='正在发起真实连接测试，可能产生少量模型用量；不会自动重试。';
   const result=await this.api('/api/v1/models/actions',{contractVersion:1,action:'test',config},undefined,120000);
   this.testToken=result.token;this.testConfig=config;this.el('chat-model-hint').textContent=result.message;
   if(result.state!=='passed')throw Error(result.message);
  }
  async mutateModel(action,id,config){
   if(this.modelPending){await this.checkModelOperation();if(this.modelPending)throw Error('上一项模型配置结果仍待核对，当前填写已保留。');}
   const value={contractVersion:1,action,operationId:crypto.randomUUID(),expectedRevision:this.catalog.revision};
   if(action==='save'){value.config=config;value.testToken=equal(config,this.testConfig)?this.testToken:null;}else value.id=id;
   this.modelPending=value.operationId;
   // Only the operation identity is persisted in browser storage, never a key.
   sessionStorage.setItem('opendirector-3c-model-operation',value.operationId);
   try{
    const result=await this.api('/api/v1/models/actions',value);
    if(result.operationId!==value.operationId)throw Error('模型配置回执身份不符，请核对原操作');
    this.catalog=result.catalog;this.modelPending=null;sessionStorage.removeItem('opendirector-3c-model-operation');
    if(action==='save'){this.el('chat-key').value='';this.el('chat-key-action').value='keep';this.editingModel=result.catalog.models.findLast(m=>m.providerId===config.providerId&&m.modelName===config.modelName)?.id||this.editingModel;this.testConfig=null;this.testToken=null;}
    await this.models();this.el('chat-model-hint').textContent='配置已保存。连接测试与实际工具调用分别验证。';
   }catch(e){
    if(e.status>=400&&e.status<500&&e.code!=='OPERATION_ID_REUSED'){this.modelPending=null;sessionStorage.removeItem('opendirector-3c-model-operation');await this.models();this.el('chat-model-hint').textContent='配置未保存，当前填写内容保留：'+e.message;}
    else this.el('chat-model-hint').textContent='配置结果待核对，填写内容保留；请点击“核对配置操作”。';throw e;}
  }
  async saveModel(){return this.mutateModel('save',null,this.config());}
  async checkModelOperation(){
   const id=this.modelPending||sessionStorage.getItem('opendirector-3c-model-operation');if(!id)return;
   const result=await this.api('/api/v1/models/actions',{contractVersion:1,action:'operation',operationId:id});
   if(result.operationId!==id||result.receipt&&result.receipt.operationId!==id)throw Error('原模型配置回执身份不符');
   if(result.receipt){this.modelPending=null;sessionStorage.removeItem('opendirector-3c-model-operation');await this.models();this.el('chat-model-hint').textContent='原配置操作已确认，请核对当前列表。';}
   else{this.modelPending=id;this.el('chat-model-hint').textContent='尚未查到原配置回执，操作身份 '+id+' 已保留。';}
  }
  async query(name,payload,pid=this.pid,signal){
   const result=await this.api('/api/v1/agent/query',{contractVersion:1,projectId:pid,query:name,payload},signal);
   if(result.contractVersion!==1||result.projectId!==pid||name.startsWith('agent.session.')&&payload.sessionId&&(result.sessionId||result.session?.sessionId)!==payload.sessionId||name.startsWith('agent.run.')&&payload.runId&&(result.runId||result.run?.runId)!==payload.runId)throw Error('Agent 查询响应身份不符');
   return result;
  }
  async refreshSessions(){
   const pid=this.pid;if(!pid)return;const generation=this.generation;let after=0,sessions=[];
   do{const page=await this.query('agent.session.list',{after,limit:100},pid);sessions.push(...page.items);after=page.nextCursor;}while(after!==null);
   if(pid!==this.pid||generation!==this.generation)return;
   const previous=this.sid;this.sessions=sessions;const select=this.el('chat-sessions');select.replaceChildren();
   const empty=document.createElement('option');empty.value='';empty.textContent='选择会话，或新建真实对话';select.append(empty);
   for(const s of sessions){const o=document.createElement('option');o.value=s.sessionId;o.textContent=s.title+(s.title.startsWith('3B 固定受控')?'（受控验收）':'');select.append(o);}
   const candidate=sessions.some(s=>s.sessionId===previous)?previous:sessions.findLast(s=>!s.title.startsWith('3B 固定受控'))?.sessionId||'';
   select.value=candidate;if(candidate!==this.sid)await this.choose(candidate);else if(candidate)await this.pollOnce();
   this.controls();
  }
  async newSession(){
   if(this.dirty)throw Error('请先保存当前草稿');
   const pid=this.pid,title=this.el('chat-session-title').value.trim()||'3C 实际对话 · '+new Date().toLocaleString();
   const response=await this.api('/api/v1/agent/session',{contractVersion:1,projectId:pid,title});
   if(pid!==this.pid)return;await this.refreshSessions();if(this.sid!==response.session.sessionId)await this.choose(response.session.sessionId);
  }
  async choose(sid){
   if(this.dirty&&this.sid&&sid!==this.sid){this.el('chat-sessions').value=this.sid;throw Error('当前草稿尚未保存，请先保存草稿再切换会话。');}
   clearTimeout(this.timer);this.requestAbort.abort();this.requestAbort=new AbortController();++this.generation;
   this.before=null;this.inputBefore=null;this.creative?.clear();
   this.recovery=null;this.resumeRequests=[];this.sid=sid||null;this.session=null;this.runs=[];this.inputs=[];this.cards.clear();this.streams.clear();this.artifacts.clear();this.activeRun=null;
   this.el('chat-thread').replaceChildren();this.el('chat-inputs').replaceChildren();this.el('chat-sessions').value=sid||'';this.el('chat-body').value='';this.dirty=false;this.presentations=new Map();this.controls();
   if(!sid){this.status('请新建或选择一个真实对话会话。');this.controls();return;}
   await this.pollOnce(true);await this.creative?.profile();this.schedule();
  }
  draftValue(){const text=this.el('chat-body').value;return {parts:[...(text?[{type:'text',text}]:[]),...(this.creative?.parts||[])],modelId:this.el('chat-model').value||null,mode:this.el('chat-mode').value};}
  async saveDraft(value=this.draftValue(),expected=this.draftRevision){
   const pid=this.pid,sid=this.sid;if(!sid)throw Error('请先选择会话');
   const result=await this.api('/api/v1/agent/draft',{contractVersion:1,projectId:pid,sessionId:sid,expectedRevision:expected,draft:value});
   if(result.projectId!==pid||result.session.sessionId!==sid)throw Error('草稿保存响应身份不符，保留本地填写');
   if(pid===this.pid&&sid===this.sid){this.session=result.session;this.draftRevision=result.session.revision;if(equal(value,this.draftValue()))this.dirty=false;this.status('草稿已保存。');this.onEdit();}
   return result.session;
  }
  async clearDraft(){
   const fresh=await this.query('agent.session.get',{sessionId:this.sid});
   await this.saveDraft({parts:[],modelId:this.el('chat-model').value||null,mode:this.el('chat-mode').value},fresh.session.revision);
   this.el('chat-body').value='';this.creative?.clear();this.dirty=false;this.controls();this.onEdit();
  }
  async send(){
   if(this.el('chat-send').disabled||this.sending)return;
   const pid=this.pid,sid=this.sid,draft=this.draftValue(),text=this.el('chat-body').value;
   this.sending=true;this.controls();this.status('正在可靠保留原输入…');
   try{
    await this.saveDraft(draft);
    if(pid!==this.pid||sid!==this.sid)return;
    let resolvedText='',references=[],skill=null;
    for(const part of draft.parts){
     if(part.type==='text')resolvedText+=part.text;
     else if(part.type==='reference'){resolvedText+='【参考：'+part.label+'】';references.push({nodeId:part.nodeId,resultVersionId:null});}
     else{resolvedText+='【技能：'+part.label+'】';skill={skillId:part.skillId,version:part.version};}
    }
    const request={contractVersion:1,input:{contractVersion:1,projectId:pid,sessionId:sid,requestId:crypto.randomUUID(),text:resolvedText,references,parts:draft.parts,previousRunId:this.runs.at(-1)?.runId||null},modelId:draft.modelId,mode:draft.mode};
    if(skill)request.input.skill=skill;
    const prepared=await this.api('/api/v1/agent/inputs/prepare',request);
    if(prepared.projectId!==pid||prepared.input.requestId!==request.input.requestId||!equal(prepared.input.request,request))throw Error('原输入保留响应身份不符，请核对记录');
    this.ownedInput=prepared.input.requestId;this.ownedDraft=draft;
    await this.readInputs();this.status('原输入已保留，正在加载框架或接受运行…');
    try{await this.api('/api/v1/agent/submit',request,undefined,45000);}finally{if(pid===this.pid&&sid===this.sid){await this.readInputs();await this.pollOnce();}}
   }catch(e){this.status((e.code?e.code+'：':'')+e.message+' 原输入与草稿保留，请核对后继续。',true);}
   finally{this.sending=false;this.controls();}
  }
  async clearAcknowledged(){
   const row=this.inputs.find(v=>v.input.requestId===this.ownedInput&&v.run);
   if(!row||this.clearedInputs.has(row.input.requestId)||!equal(this.draftValue(),this.ownedDraft))return;
   const pid=this.pid,sid=this.sid;
   if(!equal(this.session.draft,this.ownedDraft))return;
   try{
    const empty={parts:[],modelId:this.ownedDraft.modelId,mode:this.ownedDraft.mode};
    const result=await this.api('/api/v1/agent/draft',{contractVersion:1,projectId:pid,sessionId:sid,expectedRevision:this.session.revision,draft:empty});
    if(result.projectId!==pid||result.session.sessionId!==sid)throw Error('草稿清理响应身份不符');
    this.clearedInputs.add(row.input.requestId);
    if(pid===this.pid&&sid===this.sid&&equal(this.draftValue(),this.ownedDraft)){
     this.el('chat-body').value='';this.creative?.clear();this.session=result.session;this.draftRevision=result.session.revision;this.dirty=false;this.onEdit();
    }
   }catch(e){this.status('运行已接受，清理已发送草稿未确认；草稿保留，请核对。',true);}
  }
  async readInputs(older=false){
   const pid=this.pid,sid=this.sid;if(!sid)return;
   const value=await this.api('/api/v1/agent/inputs?projectId='+pid+'&sessionId='+sid+'&before='+(older?this.inputBefore||0:0));
   if(pid!==this.pid||sid!==this.sid)return;
   if(value.projectId!==pid||value.sessionId!==sid||value.items.some(v=>v.projectId!==pid||v.input.sessionId!==sid||v.run&&(v.run.requestId!==v.input.requestId||v.run.projectId!==pid||v.run.sessionId!==sid)))throw Error('保留输入响应身份不符');
   this.inputs=older?[...this.inputs,...value.items]:value.items;this.inputBefore=value.nextCursor;
   const box=this.el('chat-inputs');box.replaceChildren();
   for(const row of this.inputs){
    if(row.run||row.state==='cancelled')continue;
    const card=document.createElement('div');card.className='node-card';const info=document.createElement('p');
    info.textContent='保留输入 '+row.input.requestId+' · '+row.state+(row.input.lastError?' · '+row.input.lastError:'');card.append(info);
    const text=document.createElement('pre');text.textContent=row.input.request.input.text;card.append(text);
    for(const [label,fn] of [['核对原输入',()=>this.readInputs()],['按原输入发送',()=>this.retry(row)],['结束未接受输入',()=>this.discard(row)]]){
     const b=document.createElement('button');b.textContent=label;b.disabled=row.processing;b.onclick=()=>this.action(fn);card.append(b);
    }box.append(card);
   }this.controls();
  }
  async retry(row){
   const value=await this.api('/api/v1/agent/inputs/'+row.input.requestId+'?projectId='+this.pid);
   if(value.run){await this.pollOnce();return;}
   if(value.processing)throw Error('原输入仍在处理中');
   try{await this.api('/api/v1/agent/submit',value.input.request,undefined,45000);}finally{await this.readInputs();await this.pollOnce();}
  }
  async discard(row){await this.api('/api/v1/projects/'+this.pid+'/agent-inputs/'+row.input.requestId+'/discard',{contractVersion:1});await this.readInputs();}
  async control(action){const r=this.controlRun();if(!r)throw Error('请选择本会话待处理的运行');
   const pid=this.pid,sid=this.sid;const result=await this.api('/api/v1/agent/'+action,{contractVersion:1,projectId:pid,runId:r.runId});
   if(result.projectId!==pid||result.run.runId!==r.runId)throw Error('运行控制响应身份不符');
   if(pid===this.pid&&sid===this.sid){if(action==='reconcile')this.recovery=result;await this.pollOnce();}
  }
  async readResume(){
   const run=this.controlRun()||this.runs.at(-1);if(!run)return;const pid=this.pid,sid=this.sid;
   const result=await this.api('/api/v1/agent/resume-requests?projectId='+pid+'&runId='+run.runId);
   if(result.projectId!==pid||result.runId!==run.runId)throw Error('原恢复请求查询身份不符');
   if(pid===this.pid&&sid===this.sid){this.resumeRequests=result.items;
    const key='opendirector-agent-resume-pending:'+pid+':'+run.runId,pending=JSON.parse(sessionStorage.getItem(key)||'null');
    if(pending&&result.items.some(i=>i.request.requestId===pending.requestId&&i.control))sessionStorage.removeItem(key);
    this.status('原恢复请求：'+(result.items.map(i=>i.request.requestId+' · '+i.state+(i.lastError?' · '+i.lastError:'')).join('；')||'暂无记录')+'。读取不会恢复执行。');}
  }
  async resume(){
   const run=this.controlRun();if(!run||run.status!=='interrupted'||!this.recovery?.recovery?.canResume)throw Error('请先核对可恢复的原运行');
   const pid=this.pid,sid=this.sid;await this.readResume();
   const key='opendirector-agent-resume-pending:'+pid+':'+run.runId;
   let original=this.resumeRequests.find(v=>v.state!=='accepted')?.request||JSON.parse(sessionStorage.getItem(key)||'null');
   if(original&&(original.projectId!==pid||original.runId!==run.runId))throw Error('另一个运行的原恢复请求待核对，请先处理原运行');
   original=original||{contractVersion:1,projectId:pid,runId:run.runId,requestId:crypto.randomUUID()};
   sessionStorage.setItem(key,JSON.stringify(original));
   try{const result=await this.api('/api/v1/agent/resume',original,undefined,45000);
    if(result.projectId!==pid||result.requestId!==original.requestId||result.run.runId!==run.runId)throw Error('原恢复响应身份不符');
    sessionStorage.removeItem(key);this.recovery=null;
   }finally{if(pid===this.pid&&sid===this.sid){await this.readResume();await this.pollOnce();}}
  }
  schedule(){clearTimeout(this.timer);if(!this.closed&&this.sid)this.timer=setTimeout(async()=>{try{await this.pollOnce();}catch(e){this.status('观察连接暂不可用：'+e.message+'；不会重新发送输入。',true);}finally{this.schedule();}},700);}
  async pollOnce(initial=false){
   if(!this.sid||this.pollingGeneration===this.generation)return;
   this.pollingGeneration=this.generation;
   const pid=this.pid,sid=this.sid,generation=this.generation,signal=this.requestAbort.signal;
   try{
    const thread=await this.query('agent.session.thread',{sessionId:sid,before:null,limit:20},pid,signal);
    if(pid!==this.pid||sid!==this.sid||generation!==this.generation)return;
    this.session=thread.session;this.activeRun=thread.activeRun;
    if(initial){this.draftRevision=thread.session.revision;this.el('chat-body').value=thread.session.draft.parts.map(p=>p.type==='text'?p.text:'').join('');this.el('chat-mode').value=thread.session.draft.mode;
     this.creative?.restore(thread.session.draft.parts);
     if(thread.session.draft.modelId)this.el('chat-model').value=thread.session.draft.modelId;this.dirty=false;}
    this.merge(thread);this.before=this.before||thread.nextBefore;
    for(const r of thread.items)await this.observe(r,signal);
    if(generation!==this.generation)return;
    await this.readInputs();await this.clearAcknowledged();this.render();
    if(!this.sending)this.status(this.activeRun?'运行中：'+this.activeRun.status:this.runs.some(r=>r.status==='interrupted')?'原运行已中断，请核对并显式停止后继续。':'已读取正式会话与运行记录。');
   }finally{if(this.pollingGeneration===generation)this.pollingGeneration=null;this.controls();}
  }
  merge(thread){
   const map=new Map(this.runs.map(r=>[r.runId,r]));for(const r of thread.items)map.set(r.runId,r);
   this.runs=[...map.values()].sort((a,b)=>a.createdAt.localeCompare(b.createdAt));
   this.presentations=this.presentations||new Map();for(const p of thread.presentations||[])this.presentations.set(p.runId,p);
  }
  async older(){const pid=this.pid,sid=this.sid;const page=await this.query('agent.session.thread',{sessionId:sid,before:this.before,limit:20});if(pid!==this.pid||sid!==this.sid)return;this.merge(page);this.before=page.nextBefore;for(const r of page.items)await this.observe(r);this.render();}
  async observe(run,signal){
   const rid=run.runId,pid=this.pid;let state=this.streams.get(rid);
   if(state?.finished&&final(run.status))return;
   if(!state){state={after:0,steps:new Map(),calls:[],finished:false,events:[]};this.streams.set(rid,state);}
   let more;
   do{
    const batch=await this.query('agent.run.events',{runId:rid,after:state.after,limit:100},pid,signal);
    if(batch.runId!==rid||batch.after!==state.after)throw Error('运行事件身份或游标不符');
    for(const event of batch.events){
     if(event.eventSequence!==state.after+1)throw Error('运行事件不连续');state.after=event.eventSequence;
     const d=event.payload;
     if(event.type==='model.partial'){
      const step=state.steps.get(d.stepId)||{text:'',reasoning:''};step.text+=d.textDelta;step.reasoning+=d.reasoningDelta;state.steps.set(d.stepId,step);
     }
     state.events.push(event);if(state.events.length>200)state.events.shift();
    }more=batch.hasMore;
   }while(more);
   state.calls=[];let after=0;
   do{const page=await this.query('agent.run.records',{runId:rid,kind:'tool_call',after,limit:100},pid,signal);state.calls.push(...page.items);after=page.nextCursor;}while(after!==null);
   if(final(run.status)){
    let cursor=0,items=[];
    do{const page=await this.api('/api/v1/agent/artifacts?projectId='+pid+'&runId='+rid+'&after='+cursor,undefined,signal);items.push(...page.items);cursor=page.nextCursor;}while(cursor!==null);
    if(pid!==this.pid||run.sessionId!==this.sid)return;
    const evidence={};
    for(const kind of ['skill_evidence','read_basis','context_checkpoint','job_observation','job_wait','job_link','run_control']){
     let after=0,list=[];do{const page=await this.query('agent.run.records',{runId:rid,kind,after,limit:20},pid,signal);list.push(...page.items);after=page.nextCursor;}while(after!==null);evidence[kind]=list;
    }
    if(pid!==this.pid||run.sessionId!==this.sid)return;
    state.evidence=evidence;this.artifacts.set(rid,items);state.finished=true;
   }
  }
  render(){
   const thread=this.el('chat-thread'),stick=thread.scrollHeight-thread.clientHeight-thread.scrollTop<60;
   for(const run of this.runs){
    let card=this.cards.get(run.runId);
    if(!card){
     const box=document.createElement('article');box.className='node-card';const user=document.createElement('pre'),reply=document.createElement('pre'),meta=document.createElement('p');
     const details=document.createElement('details'),summary=document.createElement('summary'),process=document.createElement('pre'),artifacts=document.createElement('div');
     summary.textContent='查看工具过程与中间回复';details.append(summary,process);box.append(user,reply,meta,details,artifacts);card={box,user,reply,meta,process,artifacts};this.cards.set(run.runId,card);thread.append(box);
    }
    const stream=this.streams.get(run.runId),steps=[...(stream?.steps.values()||[])],presentation=this.presentations?.get(run.runId);
    card.user.textContent='你：'+run.input.text;
    const reply=final(run.status)?run.status!=='succeeded'&&steps.at(-1)?.text?steps.at(-1).text+'\n\n'+run.summary:presentation?.text||run.summary:steps.at(-1)?.text||'正在等待模型或工具…';if(card.reply.textContent!==reply)card.reply.textContent=reply;
    card.meta.textContent=run.status+' · '+run.model.providerId+' / '+run.model.modelName+' · Run '+run.runId;
    card.process.textContent=steps.map(s=>s.text).filter(Boolean).join('\n\n')+'\n'+(stream?.calls||[]).map(c=>c.intent.name+' · '+c.status+(c.result?.error?' · '+c.result.error.message:'')).join('\n');
    if(stream?.evidence)card.process.textContent+='\n固定技能／引用与上下文检查点：\n'+JSON.stringify(stream.evidence,null,2);
    if(this.artifacts.has(run.runId)&&!card.artifactsLoaded){
     card.artifactsLoaded=true;
     for(const item of this.artifacts.get(run.runId)){
      if(!item.resultVersionId&&this.artifacts.get(run.runId).some(v=>v.nodeId===item.nodeId&&v.resultVersionId))continue;
      const node=document.createElement('div');node.className='node-card';const title=document.createElement('p'),body=document.createElement('pre');
      title.textContent='正式成果 · 节点 '+item.nodeId+(item.resultVersionId?' · 版本 '+item.resultVersionId:'（尚无正文保存回执）');body.textContent=item.content?.text||item.error||'';node.append(title,body);
      if(item.content?.nextOffset!==null&&item.content?.nextOffset!==undefined){
       const button=document.createElement('button');button.textContent='读取后续正文';let offset=item.content.nextOffset;const pid=this.pid;
       button.onclick=()=>this.action(async()=>{const page=await this.api('/api/v1/agent/artifacts/'+item.operationId+'?projectId='+pid+'&runId='+run.runId+'&offset='+offset);if(page.item.error)throw Error(page.item.error);body.textContent+=page.item.content.text;offset=page.item.content.nextOffset;button.disabled=offset===null;});node.append(button);
      }card.artifacts.append(node);
     }
    }
   }
   // Reorder existing nodes for older-page insertion without replacing message DOM.
   for(let i=0;i<this.runs.length;i++){const box=this.cards.get(this.runs[i].runId).box;if(thread.children[i]!==box)thread.insertBefore(box,thread.children[i]||null);}
   if(stick)thread.scrollTop=thread.scrollHeight;this.controls();
  }
  async copy(){
   const pid=this.pid,sid=this.sid,modelSteps=[];
   for(const run of this.runs){let after=0;
    do{const page=await this.query('agent.run.records',{runId:run.runId,kind:'model_step',after,limit:1},pid);
     for(const step of page.items)modelSteps.push({runId:run.runId,stepId:step.id,status:step.status,purpose:step.purpose||'execution',usage:step.response?.usage??null,finishReason:step.response?.providerFields?.finishReason??null,error:step.error??null,contextBudget:step.request?.contextBudget??null,controlledFixture:step.response?.providerFields?.controlledFixture===true});
     after=page.nextCursor;
    }while(after!==null);
   }
   if(pid!==this.pid||sid!==this.sid)throw Error('会话已切换，请重新复制');
   const host=await this.api('/api/v1/host/status');const value={stage:'3EF',scope:'device-observation-summary',userAcceptancePending:true,observedAt:new Date().toISOString(),host,projectId:this.pid,sessionId:this.sid,
    models:this.catalog,modelSteps,contextProfile:this.creative?.currentProfile||null,
    runs:this.runs.map(r=>({runId:r.runId,requestId:r.requestId,model:r.model,status:r.status,completion:r.completion,stopReason:r.stopReason,usage:r.usage,skill:r.input.skill||null,references:r.input.references,finishedAt:r.finishedAt})),
    evidence:[...this.streams.entries()].map(([runId,s])=>({runId,
     skills:(s.evidence?.skill_evidence||[]).map(e=>({evidenceId:e.id,skillId:e.input.skillId,version:e.input.version,fingerprint:e.snapshot?.skill.fingerprint,resources:e.input.resources})),
     references:(s.evidence?.read_basis||[]).filter(e=>e.snapshot.scope==='input_reference').map(e=>({basisRef:e.id,...e.snapshot})),
     taskObservations:s.evidence?.job_observation||[],taskWaits:s.evidence?.job_wait||[],jobLinks:s.evidence?.job_link||[],runControls:s.evidence?.run_control||[],
     checkpoints:(s.evidence?.context_checkpoint||[]).map(e=>({checkpointId:e.id,contextEpoch:e.contextEpoch,fingerprint:e.fingerprint,summary:e.summary,summaryStepId:e.coverage.summaryStepId,coveredGroups:e.coverage.groupIds.length}))})),
    toolCalls:[...this.streams.entries()].map(([runId,s])=>({runId,calls:s.calls.map(c=>({callId:c.id,name:c.intent.name,status:c.status,operationId:c.operationId||null,error:c.result?.error||null}))})),
    artifacts:[...this.artifacts.entries()].map(([runId,items])=>({runId,items:items.map(i=>({nodeId:i.nodeId,resultVersionId:i.resultVersionId,operationId:i.operationId,error:i.error}))})),
    inputReceipts:this.inputs.map(v=>({requestId:v.input.requestId,state:v.state,runId:v.run?.runId||null,processing:v.processing,lastError:v.input.lastError})),
    productionAgentExecutionEnabled:true,fullOriginalsRetainedInLedger:true,resumeRequests:(this.resumeRequests||[]).map(r=>({request:r.request,state:r.state,controlId:r.control?.id||null,lastError:r.lastError}))};
   const text=JSON.stringify(value,null,2);this.el('chat-report').hidden=false;this.el('chat-report').value=text;this.el('chat-report').select();
   try{await navigator.clipboard.writeText(text);}catch{this.status('请复制下方已选中的 3EF 验收记录。');}
  }
  close(){this.closed=true;clearTimeout(this.timer);this.requestAbort.abort();}
 }
 root.OpenDirectorTextAgent={Panel};
})(typeof window!=='undefined'?window:globalThis);
