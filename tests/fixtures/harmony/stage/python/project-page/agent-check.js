/* Fixed 3B validation UI; entering/refreshing only reads persisted facts. */
'use strict';
(function(root){
 class Panel {
  constructor({api,run,refresh,selected,log,allowed}){
   Object.assign(this,{api,run,refresh,selected,log,allowed});this.value=null;this.projectId=null;this.generation=0;
   this.el=id=>document.getElementById(id);
   this.el('agent-run').onclick=()=>run(()=>this.start());
   this.el('agent-read').onclick=()=>run(()=>this.read());
   this.el('agent-reconcile').onclick=()=>run(()=>this.reconcile());
   this.el('agent-copy').onclick=()=>this.copy();
  }
  controls(){
   const state=this.allowed(),same=this.projectId===this.selected()?.id,pending=same&&this.value?.report&&!['completed','abandoned'].includes(this.value.report.status);
   this.el('agent-run').disabled=!state||pending;
   this.el('agent-read').disabled=!state;
   this.el('agent-reconcile').disabled=!state||!pending;
   this.el('agent-copy').disabled=!same||!this.value;
  }
  render(){
   const value=this.value,report=value?.report;
   this.el('agent-status').textContent=!this.projectId?'请先选择并打开一个项目。':!value?'尚未读取 3B 记录。':!report?'尚未运行 3B；读取和刷新不会创建会话或节点。':
    report.status==='completed'&&report.passed?'固定检查通过，共 '+report.checks.length+' 项；仍待用户确认重开与原数据回归。':
    '检查状态：'+report.status+'。'+(report.failure||'')+' 请读取或显式核对原检查，不会自动重做。';
   this.el('agent-status').className=report?.passed?'ok':report?.failure?'error':'';
   this.el('agent-tools').textContent=value?value.toolCatalog.tools.map(t=>t.name).join(' · '):'';
   this.el('agent-details').textContent=value?JSON.stringify(value,null,2):'';
   const target=this.el('agent-artifacts');target.replaceChildren();
   for(const item of value?.persistedArtifacts||[]){
    const box=document.createElement('div');box.className='node-card';
    const title=document.createElement('strong');title.textContent='正式节点 '+item.nodeId;box.append(title);
    for(const version of item.versions){
     const label=document.createElement('p');label.textContent='结果版本 '+version.resultVersionId+' · '+version.assetStatus;
     const text=document.createElement('pre');text.className='saved-text';text.textContent=version.content?.text||'无可读正文';box.append(label,text);
    }
    target.append(box);
   }
   this.controls();
  }
  async read(){
   const pid=this.selected()?.id,generation=++this.generation;
   if(!pid){this.projectId=null;this.value=null;this.render();return;}
   if(this.projectId!==pid){this.projectId=pid;this.value=null;this.render();}
   const value=await this.api('/api/v1/validation/agent-3b?projectId='+encodeURIComponent(pid));
   if(generation!==this.generation||pid!==this.selected()?.id)return;
   if(value.projectId!==pid||value.stage!=='3B')throw Error('3B 记录项目身份不符');
   this.projectId=pid;this.value=value;this.render();this.log('agent-3b-read',{projectId:pid,report:value.report});
  }
  async start(){
   const pid=this.selected()?.id;if(!pid)throw Error('请先选择项目');
   const requestId=crypto.randomUUID();
   // Exact request identity is retained by the server before any check effects.
   this.log('agent-3b-explicit-start',{projectId:pid,requestId});
   try{
    await this.api('/api/v1/validation/agent-3b',{contractVersion:1,projectId:pid,requestId});
   }finally{await this.read();}
   await this.refresh();
   if(this.value?.report&&!this.value.report.passed)throw Error('3B 检查尚未通过，请保留记录并核对。');
  }
  async reconcile(){
   const pid=this.selected()?.id,report=this.value?.report;
   if(!report||report.projectId!==pid)throw Error('请先读取当前项目的原检查');
   await this.api('/api/v1/validation/agent-3b/reconcile',{contractVersion:1,projectId:pid,requestId:report.requestId});
   await this.read();await this.refresh();
  }
  async copy(){
   const text=JSON.stringify({stage:'3B',scope:'device-observation',userAcceptancePending:true,observedAt:new Date().toISOString(),...this.value},null,2);
   this.el('agent-report').hidden=false;this.el('agent-report').value=text;this.el('agent-report').select();
   try{await navigator.clipboard.writeText(text);}catch{this.el('agent-status').textContent='请复制下方已选中的 3B 验收记录。';}
  }
 }
 root.OpenDirectorAgentCheck={Panel};
})(typeof window!=='undefined'?window:globalThis);
