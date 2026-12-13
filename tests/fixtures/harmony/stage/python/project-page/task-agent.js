/* Formal text Jobs and explicit control over public commands/queries. */
'use strict';
(function(root){
 class TaskPanel {
  constructor({api,command,selected,allowed,run,refresh,chat}){
   Object.assign(this,{api,command,selected,allowed,run,refresh,chat});this.pid=null;this.nid=null;this.configuration=null;this.dirty=false;this.closed=false;this.generation=0;
   this.el=id=>document.getElementById(id);const act=(id,fn)=>this.el(id).onclick=()=>this.run(fn);
   act('task-refresh',()=>this.project(true));act('task-new-node',()=>this.newNode());act('task-config-read',()=>this.readConfig());
   act('task-config-save',()=>this.saveConfig());act('task-submit',()=>this.submit());act('task-copy',()=>this.copy());
   this.el('task-node').onchange=()=>this.run(()=>this.choose(this.el('task-node').value));
   for(const id of ['task-model','task-prompt'])this.el(id).oninput=()=>{this.dirty=true;this.controls();};
   root.addEventListener?.('pagehide',()=>{this.closed=true;clearTimeout(this.timer);});
  }
  controls(){
   const ready=this.allowed()&&!this.closed;
   for(const id of ['task-refresh','task-new-node','task-copy'])this.el(id).disabled=!ready;
   for(const id of ['task-node','task-model','task-prompt','task-hold'])this.el(id).disabled=!ready;
   this.el('task-config-read').disabled=!ready||!this.nid;
   this.el('task-config-save').disabled=!ready||!this.nid||!this.configuration;
   this.el('task-submit').disabled=!ready||this.dirty||!this.configuration?.spec?.modelBinding;
   for(const b of this.el('task-list').querySelectorAll('button'))b.disabled=!ready||b.dataset.unavailable==='true';
  }
  async query(name,payload,pid=this.pid){
   const result=await this.api('/api/v1/query',{contractVersion:1,projectId:pid,query:name,payload});
   if(result.contractVersion!==1||result.projectId!==pid)throw Error('任务／生成查询项目身份不符');return result;
  }
  async project(force=false){
   const pid=this.selected()?.id;if(!force&&pid===this.pid){this.controls();return;}
   ++this.generation;clearTimeout(this.timer);
   if(pid!==this.pid){this.pid=pid||null;this.nid=null;this.configuration=null;this.tasks=[];this.detailValue=null;this.dirty=false;this.el('task-node').replaceChildren();this.el('task-detail').textContent='';this.el('task-outputs').replaceChildren();}
   if(!pid){this.el('task-list').replaceChildren();this.controls();return;}
   const gen=this.generation;const snapshot=(await this.query('project.snapshot',{},pid)).state;
   if(pid!==this.pid||gen!==this.generation)return;
   const nodes=snapshot.nodes.filter(n=>n.kind==='text'&&n.presentation.visible),select=this.el('task-node');select.replaceChildren();
   for(const n of nodes){const o=document.createElement('option');o.value=n.id;o.textContent=n.title;select.append(o);}
   const chosen=nodes.some(n=>n.id===this.nid)?this.nid:nodes[0]?.id||null;
   select.value=chosen||'';
   const current=this.el('task-model').value;this.el('task-model').replaceChildren();
   for(const m of this.chat.catalog?.models||[]){const o=document.createElement('option');o.value=m.id;o.textContent=m.providerId+' / '+m.modelName;this.el('task-model').append(o);}
   this.el('task-model').value=current||this.chat.catalog?.defaultModelIds.text||'';
   if(chosen!==this.nid)await this.choose(chosen);else if(chosen&&!this.dirty)await this.readConfig();
   await this.observe();this.schedule();this.controls();
  }
  async choose(nid){if(this.dirty&&nid!==this.nid){this.el('task-node').value=this.nid;throw Error('请先保存生成配置，或点击“读取配置”放弃当前填写。');}this.nid=nid;this.configuration=null;this.controls();if(nid)await this.readConfig();}
  async readConfig(){
   const pid=this.pid,nid=this.nid;if(!nid)return;const base=await this.query('generation.get',{nodeId:nid},pid);
   if(pid!==this.pid||nid!==this.nid)return;if(base.nodeId!==nid)throw Error('生成配置节点身份不符');
   if(base.references.length)throw Error('验证入口不修改带生成参考连线的配置，请选独立文本节点；助手文本参考可照常使用。');
   this.configuration=base;this.dirty=false;this.el('task-prompt').value=(base.spec?.promptParts||[]).map(p=>p.type==='text'?p.text:'').join('');
   if(base.spec?.modelBinding)this.el('task-model').value=base.spec.modelBinding.modelConfigId;
   this.el('task-config-state').textContent='已读取节点 '+nid+'；配置 '+(base.spec?.id||'尚未保存')+'。提交将使用该正式配置及版本依据。';this.controls();
  }
  async newNode(){
   if(this.dirty)throw Error('请先保存生成配置');
   const pid=this.pid;const receipt=await this.command('node.create',pid,{kind:'text',title:'3EF 文本生成任务',position:{x:80,y:80}},[]);
   if(pid!==this.pid)return;await this.refresh();await this.project(true);await this.choose(receipt.location.nodeId);
  }
  async saveConfig(){
   const pid=this.pid,nid=this.nid,base=this.configuration;
   const m=this.chat.catalog?.models.find(m=>m.id===this.el('task-model').value);if(!m)throw Error('请先配置并选择文本模型');
   await this.command('generation.save',pid,{nodeId:nid,specId:base.spec?.id||null,promptParts:[{type:'text',text:this.el('task-prompt').value}],
    modelBinding:{modelConfigId:m.id,modelId:m.modelName,capabilityKey:'openai.text.'+m.providerId},parameterSchemaKey:null,parameters:{}},base.expectedVersions);
   if(pid===this.pid&&nid===this.nid){this.dirty=false;await this.readConfig();}await this.refresh();
  }
  async submit(){
   if(this.dirty)throw Error('请先保存生成配置');const base=this.configuration,pid=this.pid;
   if(this.el('task-hold').checked)this.el('request-mode').value='hold_task_after_accept';
   const receipt=await this.command('creation.submit',pid,{nodeId:this.nid,specId:base.spec.id,source:'generation'},base.expectedVersions);
   if(pid!==this.pid)return;this.el('task-detail').textContent='已接受正式任务 '+receipt.jobIds.join('、')+'；接受不等于完成。';await this.readConfig();await this.observe();await this.refresh();
  }
  schedule(){clearTimeout(this.timer);if(!this.closed&&this.pid)this.timer=setTimeout(async()=>{try{await this.observe();}catch(e){this.el('task-observation').textContent='任务观察中断：'+e.message+'；不会重新提交任务。';}finally{this.schedule();}},1000);}
  async observe(){
   const pid=this.pid,gen=this.generation;if(!pid||this.observing===gen)return;this.observing=gen;
   try{const page=await this.query('job.list',{limit:20},pid);if(pid!==this.pid||gen!==this.generation)return;
    this.tasks=page.items;this.nextCursor=page.nextCursor;const box=this.el('task-list');box.replaceChildren();
    for(const row of page.items){
     const j=row.job,card=document.createElement('div');card.className='node-card';const info=document.createElement('p');
     info.textContent=j.id+' · '+j.status+' / '+j.phase+' · 提交 '+j.submission.state+' · '+(j.outputs.length?'正式产物 '+j.outputs.length:'尚无正式产物');card.append(info);
     const inspect=document.createElement('button');inspect.textContent='读取任务与成果';inspect.onclick=()=>this.run(()=>this.detail(j.id));card.append(inspect);
     const fill=document.createElement('button');fill.textContent='将任务编号填入助手（不发送）';fill.onclick=()=>this.run(()=>this.fill(j.id));card.append(fill);
     for(const [action,label] of [['cancel','取消任务'],['reconcile','核对任务'],['resume','恢复／释放任务']]){
      const b=document.createElement('button');b.textContent=label+(row.actions[action].available?'':'（'+row.actions[action].reason+'）');b.dataset.unavailable=String(!row.actions[action].available);b.disabled=!row.actions[action].available;
      b.onclick=()=>this.run(()=>this.control(action,j));card.append(b);
     }box.append(card);
    }
    this.el('task-observation').textContent='显示最近 '+page.items.length+' 项正式任务'+(page.nextCursor?'；更早记录保留在公共分页查询中。':'。');this.controls();
   }finally{if(this.observing===gen)this.observing=null;}
  }
  async detail(jid){
   const pid=this.pid;const d=await this.query('job.get',{jobId:jid},pid);if(pid!==this.pid)return;
   if(d.task.job.id!==jid)throw Error('任务详情身份不符');this.detailValue=d;this.el('task-detail').textContent=JSON.stringify(d,null,2);
   const box=this.el('task-outputs');box.replaceChildren();
   for(const output of d.task.job.outputs){const p=document.createElement('p');p.textContent='正式结果 '+output.resultVersionId+' · 素材 '+output.asset.assetId;box.append(p);
    if(output.asset.kind==='text'){const b=document.createElement('button');b.textContent='只读预览正文';b.onclick=()=>this.run(async()=>{
     const response=await fetch('/api/v1/projects/'+pid+'/assets/'+output.asset.assetId+'/content',{cache:'no-store'});if(!response.ok)throw Error('正文读取失败 '+response.status);
     const text=await response.text();if(pid!==this.pid)return;const pre=document.createElement('pre');pre.textContent=text;box.append(pre);b.disabled=true;});box.append(b);}
   }
  }
  fill(jid){const p=this.chat;if(!p.session)throw Error('请先选择一个真实助手会话');if(p.dirty||p.el('chat-body').value)throw Error('助手中已有草稿，请先保存或清空，不覆盖当前输入');
   p.el('chat-body').value='请用 job_get 读取任务 '+jid+'，再用 await_jobs 等待完成；核对正式产物和采用状态，不创建或重新提交任务。';p.dirty=true;p.controls();p.onEdit();}
  async control(action,job){const pid=this.pid;await this.command('job.'+action,pid,{jobId:job.id},[{objectType:'job',id:job.id,revision:job.revision}]);if(pid===this.pid){await this.observe();await this.detail(job.id);}}
  async copy(){const host=await this.api('/api/v1/host/status');const value={stage:'3EF',scope:'device-task-observation-summary',userAcceptancePending:true,observedAt:new Date().toISOString(),host,projectId:this.pid,
   tools:(await this.api('/api/v1/agent/tools')).tools.map(t=>t.name),tasks:(this.tasks||[]).map(t=>({jobId:t.job.id,nodeId:t.job.targetNodeId,status:t.job.status,phase:t.job.phase,submission:t.job.submission,dispatch:t.job.dispatch,revision:t.job.revision,error:t.job.error,outputs:t.job.outputs,actions:t.actions})),
   selectedTask:this.detailValue?{jobId:this.detailValue.task.job.id,adoptions:this.detailValue.adoptions,inputSnapshotId:this.detailValue.inputSnapshot?.id}:null};
   const text=JSON.stringify(value,null,2);this.el('task-report').hidden=false;this.el('task-report').value=text;this.el('task-report').select();try{await navigator.clipboard.writeText(text);}catch{this.el('task-observation').textContent='请复制下方已选中的任务验收摘要。';}}
 }
 root.OpenDirectorTaskAgent={TaskPanel};
})(typeof window!=='undefined'?window:globalThis);
