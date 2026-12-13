/* Explicit 3D validation controls; shared skill APIs and ordinary composer parts. */
'use strict';
(function(root){
 const base64=text=>{const bytes=new TextEncoder().encode(text);let s='';for(const b of bytes)s+=String.fromCharCode(b);return btoa(s);};
 class CreativeInput {
  constructor(panel){
   this.p=panel;this.parts=[];this.target=null;this.preview=null;this.pending=JSON.parse(sessionStorage.getItem('opendirector-3d-skill-pending')||'null');
   this.el=id=>document.getElementById(id);const act=(id,fn)=>this.el(id).onclick=()=>panel.action(fn);
   act('skill-refresh',()=>this.refresh());act('skill-preview',()=>this.inspect());act('skill-import',()=>this.importSkill());
   act('skill-retry',()=>this.mutate(this.pending));act('skill-delete',()=>this.deleteSkill());act('skill-export',()=>this.exportSkill());
   act('skill-clear-target',()=>{this.target=null;this.preview=null;this.el('skill-detail').textContent='未选择技能';});
   act('skill-zip-fixture',()=>this.fixture());act('skill-export-check',()=>this.checkExport());
   act('chat-reference-refresh',()=>this.references());act('chat-reference-add',()=>this.addReference());
   act('chat-context-session',()=>this.validationSession());
  }
  changed(){this.p.dirty=true;this.p.controls();this.p.onEdit();this.render();}
  restore(parts){this.parts=parts.filter(v=>v.type!=='text').map(v=>({...v}));this.render();}
  clear(){this.parts=[];this.render();}
  render(){
   const box=this.el('chat-selected-inputs');box.replaceChildren();
   for(const part of this.parts){const b=document.createElement('button');b.textContent=(part.type==='skill'?'技能 ':'参考 ')+part.label+(part.type==='skill'?' · v'+part.version:'')+' ×';
    b.onclick=()=>{this.parts=this.parts.filter(v=>v!==part);this.changed();};box.append(b);}
  }
  controls(ready,session){
   for(const id of ['skill-refresh','skill-preview','skill-import','skill-clear-target','skill-zip-fixture'])this.el(id).disabled=!ready||this.p.busy;
   for(const id of ['skill-delete','skill-export'])this.el(id).disabled=!ready||this.p.busy||!this.target;
   this.el('skill-fixture-import').disabled=!ready||this.p.busy||!this.fixturePackage;
   this.el('chat-reference-node').disabled=!session;
   this.el('skill-retry').disabled=!ready||this.p.busy||!this.pending;
   this.el('skill-export-check').disabled=!ready||this.p.busy||!this.exported;
   for(const id of ['chat-reference-refresh','chat-reference-add'])this.el(id).disabled=!session||this.p.busy;
   this.el('chat-context-session').disabled=!ready||this.p.busy||this.p.dirty||this.p.sending;
   for(const b of this.el('chat-selected-inputs').querySelectorAll('button'))b.disabled=!session;
  }
  async refresh(){
   const pid=this.p.pid;const pending=await this.p.api('/api/v1/skills/requests');
   const retained=this.el('skill-pending');retained.replaceChildren();
   if(this.pending){
    try{const old=await this.p.api('/api/v1/skills/requests/'+this.pending.operationId);
     if(['confirmed','refused'].includes(old.record.state)){this.pending=null;sessionStorage.removeItem('opendirector-3d-skill-pending');}
    }catch(e){if(e.status!==404)throw e;}
   }
   for(const row of pending.items){const b=document.createElement('button');b.textContent='取回原技能操作 '+row.request.operationId;b.onclick=()=>{this.pending=row.request;sessionStorage.setItem('opendirector-3d-skill-pending',JSON.stringify(row.request));this.p.controls();};retained.append(b);}
   if(pending.issues.length){const p=document.createElement('p');p.textContent=pending.issues.join('；');retained.append(p);}
   let after=null,items=[];
   do{const page=await this.p.api('/api/v1/skills/list',{contractVersion:1,source:'all',search:this.el('skill-search').value,after,limit:100});items.push(...page.items);after=page.nextCursor;}while(after!==null);
   if(pid!==this.p.pid)return;const box=this.el('skill-list');box.replaceChildren();
   for(const skill of items){
    const row=document.createElement('div');row.className='node-card';const info=document.createElement('p');info.textContent=skill.name+' · v'+skill.version+' · '+skill.description;row.append(info);
    for(const [label,fn] of [['只读详情',()=>this.detail(skill)],['本轮使用',()=>{if(!this.p.session)throw Error('请先选择会话');this.parts=this.parts.filter(v=>v.type!=='skill');this.parts.push({type:'skill',skillId:skill.skillId,version:skill.version,label:skill.name});this.changed();}]]){
     const b=document.createElement('button');b.textContent=label;b.onclick=()=>this.p.action(fn);row.append(b);}
    box.append(row);
   }if(!items.length)box.textContent='暂无技能；内置清单为空，可粘贴文本登记用户技能。';this.p.controls();
  }
  async detail(skill){
   const result=await this.p.api('/api/v1/skills/get',{contractVersion:1,skillId:skill.skillId,version:skill.version});
   if(result.skill.skillId!==skill.skillId||result.skill.version!==skill.version)throw Error('技能详情身份不符');
   this.target=result.skill;this.el('skill-detail').textContent=JSON.stringify(result,null,2);this.preview=null;
   this.el('skill-confirm').checked=false;this.p.controls();
  }
  importValue(){return {contractVersion:1,filename:'用户规范.txt',contentBase64:base64(this.el('skill-body').value),targetSkillId:this.target?.skillId||null};}
  async inspect(){const value=this.importValue();this.preview=await this.p.api('/api/v1/skills/preview',value);this.el('skill-preview-result').textContent=JSON.stringify(this.preview,null,2);return {value,preview:this.preview};}
  async importSkill(){
   const {value,preview}=await this.inspect();const match=preview.match;
   if(match?.source==='builtin')throw Error('名称属于内置技能，不能上传同名技能。');
   if(this.target&&!preview.targetMatchesName&&!this.el('skill-confirm').checked)throw Error('文件名称与详情技能不同；请勾选确认，按预检目标另行添加或更新。');
   if(match&&!this.el('skill-confirm').checked)throw Error('存在同名用户技能，请核对预检结果并勾选确认更新。');
   await this.mutate({contractVersion:1,operationId:crypto.randomUUID(),action:'import',skillId:match?.skillId||null,expectedVersion:match?.version||null,filename:value.filename,contentBase64:value.contentBase64});
  }
  async mutate(value){
   if(!value)throw Error('没有待核对技能请求');
   if(this.pending&&JSON.stringify(this.pending)!==JSON.stringify(value))throw Error('上一项技能操作尚未确认，请按原请求核对。');
   this.pending=value;sessionStorage.setItem('opendirector-3d-skill-pending',JSON.stringify(value));this.p.controls();
   try{
    const result=await this.p.api('/api/v1/skills/action',value);
    if(result.operationId!==value.operationId||result.action!==value.action)throw Error('技能操作回执身份不符，原请求保留');
    this.pending=null;sessionStorage.removeItem('opendirector-3d-skill-pending');this.preview=null;this.el('skill-confirm').checked=false;
    if(value.action==='delete')this.target=null;else this.target=result.skill;
    await this.refresh();if(this.target)await this.detail(this.target);this.p.status('技能操作已确认；本轮已选择的版本不会自动替换。');
   }catch(e){if(e.status>=400&&e.status<500){this.pending=null;sessionStorage.removeItem('opendirector-3d-skill-pending');}throw e;}
  }
  async deleteSkill(){if(!this.target||!this.el('skill-confirm').checked)throw Error('请先选择详情技能并勾选确认删除');await this.mutate({contractVersion:1,operationId:crypto.randomUUID(),action:'delete',skillId:this.target.skillId,expectedVersion:this.target.version});}
  async exportSkill(){this.exported=await this.p.api('/api/v1/skills/export',{contractVersion:1,skillId:this.target.skillId,version:this.target.version});
   this.el('skill-export-result').value=JSON.stringify(this.exported,null,2);this.el('skill-export-result').hidden=false;this.p.controls();}
  async checkExport(){const r=this.exported;if(!r)throw Error('请先导出技能包');const preview=await this.p.api('/api/v1/skills/preview',{contractVersion:1,filename:r.filename,contentBase64:r.contentBase64,targetSkillId:null});
   if(preview.documentFingerprint!==r.skill.fingerprint)throw Error('ZIP 回读指纹不符');this.el('skill-preview-result').textContent='ZIP 回读通过：'+r.filename+'\n'+JSON.stringify(preview,null,2);}
  async fixture(){const value=await this.p.api('/api/v1/validation/skill-3d');this.el('skill-body').value=value.markdown;
   this.el('skill-fixture-result').textContent=JSON.stringify(await this.p.api('/api/v1/skills/preview',{contractVersion:1,filename:value.filename,contentBase64:value.contentBase64,targetSkillId:null}),null,2);
   this.fixturePackage=value;this.el('skill-fixture-import').disabled=false;this.el('skill-fixture-import').onclick=()=>this.p.action(async()=>{
    const p=await this.p.api('/api/v1/skills/preview',{contractVersion:1,filename:value.filename,contentBase64:value.contentBase64,targetSkillId:null});
    if(p.match&&!this.el('skill-confirm').checked)throw Error('样本重名，请勾选确认更新');
    await this.mutate({contractVersion:1,action:'import',operationId:crypto.randomUUID(),skillId:p.match?.skillId||null,expectedVersion:p.match?.version||null,filename:value.filename,contentBase64:value.contentBase64});});
  }
  async references(){const pid=this.p.pid;const state=(await this.p.api('/api/v1/query',{contractVersion:1,projectId:pid,query:'project.snapshot',payload:{}})).state;
   if(pid!==this.p.pid)return;this.nodes=state.nodes.filter(n=>n.kind==='text'&&n.presentation.visible&&n.currentResultVersionId);const select=this.el('chat-reference-node');select.replaceChildren();
   for(const n of this.nodes){const o=document.createElement('option');o.value=n.id;o.textContent=n.title+' · 当前正式版本 '+n.currentResultVersionId;select.append(o);}
  }
  addReference(){const n=this.nodes?.find(n=>n.id===this.el('chat-reference-node').value);if(!n)throw Error('请刷新并选择有正式正文的文本节点');
   if(!this.parts.some(p=>p.type==='reference'&&p.nodeId===n.id))this.parts.push({type:'reference',nodeId:n.id,kind:'text',label:n.title});this.changed();}
  async profile(){const pid=this.p.pid,sid=this.p.sid;if(!sid)return;
   const result=await this.p.api('/api/v1/validation/context-3d?projectId='+pid+'&sessionId='+sid);
   if(pid!==this.p.pid||sid!==this.p.sid)return;
   if(result.projectId!==pid||result.sessionId!==sid)throw Error('上下文配置身份不符');
   this.currentProfile=result.profile;this.el('chat-context-profile').textContent=result.profile?'固定验收会话：32768 token／48 KiB；受控历史不计实际模型调用。下一次显式发送会请求真实模型完成摘要及创作。':'普通会话：128000 token 工作预算，按模型窗口进一步收紧。';
  }
  async validationSession(){
   if(this.p.dirty)throw Error('请先保存草稿');
   let value=JSON.parse(sessionStorage.getItem('opendirector-3d-context-create')||'null');
   if(value&&value.projectId!==this.p.pid)throw Error('另一个项目的验收会话创建待核对，请回到原项目再次点击');
   value=value||{contractVersion:1,projectId:this.p.pid,requestId:crypto.randomUUID()};sessionStorage.setItem('opendirector-3d-context-create',JSON.stringify(value));
   const result=await this.p.api('/api/v1/validation/context-3d',value);
   if(result.projectId!==value.projectId||result.profile.requestId!==value.requestId)throw Error('验收会话创建身份不符');
   sessionStorage.removeItem('opendirector-3d-context-create');await this.p.refreshSessions();await this.p.choose(result.sessionId);
  }
 }
 root.OpenDirectorCreativeInput={CreativeInput};
})(typeof window!=='undefined'?window:globalThis);
