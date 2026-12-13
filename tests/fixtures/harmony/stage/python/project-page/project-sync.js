/* Read-only validation-page follower. Business writes never enter this module. */
'use strict';
(function(root){
 function fatal(message){const e=new Error(message);e.fatal=true;return e;}
 async function request(path,value,csrf,signal,timeoutMs=8000){
  const controller=new AbortController(),abort=()=>controller.abort();
  signal?.addEventListener('abort',abort,{once:true});if(signal?.aborted)abort();
  if(!Number.isInteger(timeoutMs)||timeoutMs<1||timeoutMs>120000)throw Error('请求超时范围无效');
  const timer=setTimeout(abort,timeoutMs);
  try{
   const response=await fetch(path,{method:value===undefined?'GET':'POST',signal:controller.signal,
    headers:value===undefined?{}:{'Content-Type':'application/json','X-OpenDirector-CSRF':csrf},
    body:value===undefined?undefined:JSON.stringify(value),cache:'no-store'});
   const data=await response.json();
   if(!response.ok){const e=new Error(data.message||data.code||'请求失败');Object.assign(e,{code:data.code,status:response.status,fatal:response.status===401||response.status===403});throw e;}
   return data;
  }finally{clearTimeout(timer);signal?.removeEventListener('abort',abort);}
 }
 function validate(batch,projectId,after){
  const ints=['after','cursor','headCursor','floorCursor'];
  if(!batch||batch.contractVersion!==1||batch.projectId!==projectId||ints.some(k=>!Number.isSafeInteger(batch[k])||batch[k]<0)||
     batch.after!==after||batch.floorCursor>batch.headCursor||batch.cursor>batch.headCursor||!Array.isArray(batch.changes))throw Error('事件身份或游标不匹配');
  if(batch.status==='ok'){
   if(after<batch.floorCursor||after>batch.headCursor||batch.cursor!==after+batch.changes.length||
      batch.changes.some((c,i)=>c.projectId!==projectId||c.cursor!==after+i+1)||(!batch.changes.length&&batch.headCursor!==after))throw Error('事件顺序不连续');
  }else if(batch.status!=='resync_required'||batch.cursor!==batch.headCursor)throw Error('未知同步事件');
  return batch;
 }
 // Match the existing workbench decoder's 8 MiB event safety boundary.
 async function* frames(body,activity){
  const reader=body.getReader(),decoder=new TextDecoder('utf-8',{fatal:true});
  let buffer='',event='',data=[],id=null,size=0;
  function line(value){
   size+=value.length;if(size>8*1024*1024)throw Error('变化通知过大，请重新读取项目');
   if(value===''){const message=data.length?{event:event||'message',data:data.join('\n'),id}:null;event='';data=[];id=null;size=0;return message;}
   if(value.startsWith(':'))return null;
   const split=value.indexOf(':'),field=split<0?value:value.slice(0,split);let content=split<0?'':value.slice(split+1);
   if(content.startsWith(' '))content=content.slice(1);
   if(field==='event')event=content;
   if(field==='data')data.push(content);
   if(field==='id'&&!content.includes('\0'))id=content;
   return null;
  }
  try{
   while(true){
    const {done,value}=await reader.read();if(done){decoder.decode();break;}
    activity();buffer+=decoder.decode(value,{stream:true});
    if(buffer.length>8*1024*1024)throw Error('变化通知过大，请重新读取项目');
    let end;while((end=buffer.search(/[\r\n]/))>=0){
     if(buffer[end]==='\r'&&end===buffer.length-1)break;
     const length=buffer[end]==='\r'&&buffer[end+1]==='\n'?2:1;
     const message=line(buffer.slice(0,end));buffer=buffer.slice(end+length);if(message)yield message;
    }
   }
   // A partial frame at EOF is discarded, never acknowledged.
  }finally{await reader.cancel().catch(()=>{});reader.releaseLock();}
 }
 async function* watch(projectId,after,signal){
  const connection=new AbortController(),abort=()=>connection.abort();let timer;
  const activity=()=>{clearTimeout(timer);timer=setTimeout(abort,20000);};
  signal.addEventListener('abort',abort,{once:true});if(signal.aborted)abort();activity();
  try{
   const response=await fetch('/api/v1/projects/'+projectId+'/changes?after='+after,{signal:connection.signal,cache:'no-store',headers:{Accept:'text/event-stream'}});
   if(!response.ok){const e=new Error('变更连接失败：'+response.status);e.fatal=[401,403,404].includes(response.status);throw e;}
   if(!response.body||!response.headers.get('content-type')?.startsWith('text/event-stream'))throw Error('变更通道格式错误');
   for await(const message of frames(response.body,activity)){
    const batch=JSON.parse(message.data);validate(batch,projectId,batch.after);
    if(message.event!==(batch.status==='ok'?'changes':'resync_required')||(message.id!==null&&message.id!==String(batch.cursor)))throw Error('事件类型与游标不符');
    if(batch.status==='ok'&&batch.cursor<=after&&batch.after<after)continue;
    if(batch.after!==after)throw Error('事件缺口，重新连接核对');
    yield batch;if(batch.status!=='ok')return;after=batch.cursor;
   }
  }finally{clearTimeout(timer);signal.removeEventListener('abort',abort);abort();}
 }
 const wait=(ms,signal)=>new Promise(resolve=>{const end=()=>{clearTimeout(timer);signal.removeEventListener('abort',end);resolve();};const timer=setTimeout(end,ms);signal.addEventListener('abort',end,{once:true});if(signal.aborted)end();});
 class Follower{
  constructor(transport){this.t=transport;this.generation=0;this.controller=null;this.serial=Promise.resolve();this.state={projectId:null,status:'stopped',receivedCursor:null,appliedCursor:null,reconnects:0,resyncs:0,lastError:null};}
  emit(status,details={}){Object.assign(this.state,{status},details);this.t.status({...this.state});}
  live(g){return this.generation===g&&!this.controller?.signal.aborted;}
  stop(){this.generation++;this.controller?.abort();this.controller=null;this.emit('stopped',{projectId:null});}
  async start(projectId,paused=false){
   this.stop();const g=this.generation,controller=this.controller=new AbortController();this.paused=paused;
   this.emit('loading',{projectId,receivedCursor:null,appliedCursor:null,reconnects:0,resyncs:0,lastError:null});
   try{await this.load(g,0);if(this.live(g)){if(paused)this.emit('paused');else this.loop(g,controller.signal);}}
   catch(e){if(this.live(g)){this.emit('error',{lastError:e.message});this.t.failure(e);}throw e;}
  }
  load(g,minimum){
   const signal=this.controller.signal,projectId=this.state.projectId;
   const task=this.serial.catch(()=>{}).then(async()=>{
    if(!this.live(g)||minimum>0&&this.state.appliedCursor>=minimum)return;
    const state=await this.t.snapshot(projectId,signal);
    if(!this.live(g))return;
    if(state.project.id!==projectId||!Number.isSafeInteger(state.changeCursor)||state.changeCursor<Math.max(minimum,this.state.appliedCursor??0))throw Error('快照身份或游标倒退');
    await this.t.apply(state,()=>this.live(g),signal);
    if(!this.live(g))return;
    this.emit(this.state.status,{appliedCursor:state.changeCursor,lastError:null});
   });this.serial=task;return task;
  }
  refresh(){return this.controller?this.load(this.generation,0):Promise.resolve();}
  pause(){if(!this.controller)return;this.generation++;this.controller.abort();this.controller=new AbortController();this.paused=true;this.emit('paused');}
  resume(invalid=false){
   if(!this.state.projectId)return;this.generation++;this.controller?.abort();this.controller=new AbortController();this.paused=false;
   this.loop(this.generation,this.controller.signal,invalid?Number.MAX_SAFE_INTEGER:null);
  }
  async loop(g,signal,forced=null){
   let failures=0;
   while(this.live(g)&&!this.paused){
    try{
     await this.t.verify(signal);if(!this.live(g))return;
     this.emit('connecting');
     let after=forced??this.state.appliedCursor;forced=null;
     for await(const batch of this.t.watch(this.state.projectId,after,signal)){
      if(!this.live(g))return;
      validate(batch,this.state.projectId,after);after=batch.cursor;
      this.emit('connected',{receivedCursor:batch.cursor});
      if(batch.status==='resync_required'){
       this.emit('resyncing',{resyncs:this.state.resyncs+1,lastResyncReason:batch.reason});
       await this.load(g,0);break;
      }
      if(batch.cursor>this.state.appliedCursor)await this.load(g,batch.cursor);
      if(!this.live(g))return;
      failures=0;
     }
     if(!this.live(g))return;
     this.emit('reconnecting',{reconnects:this.state.reconnects+1});
     await wait(250,signal);
    }catch(e){
     if(!this.live(g))return;
     if(e.fatal||++failures>=5){this.emit('error',{lastError:e.message});this.t.failure(e);return;}
     this.emit('reconnecting',{reconnects:this.state.reconnects+1,lastError:e.message});
     await wait(Math.min(250*2**failures,4000),signal);
    }
   }
  }
 }
 root.OpenDirectorProjectSync={Follower,request,watch,frames,validate,fatal};
 if(typeof module!=='undefined')module.exports=root.OpenDirectorProjectSync;
})(globalThis);
