/** Small page status contract read by the application owner, with no native API exposure. */
export interface WorkbenchReport {
  version:1;
  documentId:string;
  instanceId:string;
  phase:'loading'|'ready'|'recover'|'failed'|'stopped';
  reason:'session'|'connection'|'workspace'|'';
  reload:'idle'|'checking'|'allowed'|'blocked';
}
interface WorkbenchConnection {
  report:WorkbenchReport;
  reconnect:(url:string,instanceId:string)=>void;
  prepareReload:()=>void;
  cancel:()=>void;
}
declare global { interface Window { __opendirectorWorkbench?:WorkbenchConnection } }

export function hasWorkbenchConnection():boolean {return typeof window!=='undefined'&&!!window.__opendirectorWorkbench}
export function sessionExpired():void {
  const report=typeof window==='undefined'?undefined:window.__opendirectorWorkbench?.report;
  if(report&&report.phase!=='stopped'&&!(report.phase==='loading'&&report.reason==='connection')){report.phase='recover';report.reason='session'}
}

export function installWorkbenchConnection(renew:(url:string,instanceId:string)=>Promise<void>,prepare:()=>Promise<boolean>,ready:()=>boolean=()=>true) {
  let alive=true,working=false;
  const report:WorkbenchReport={version:1,documentId:crypto.randomUUID(),instanceId:'',phase:'loading',reason:'',reload:'idle'};
  const connection:WorkbenchConnection={report,
    reconnect(url,instanceId){
      if(working||!alive)return;
      working=true;report.phase='loading';report.reason='connection';report.reload='idle';
      void renew(url,instanceId).then(()=>{if(alive&&report.phase!=='stopped'){report.instanceId=instanceId;report.phase=ready()?'ready':'loading';report.reason=''}})
        .catch(()=>{if(alive){report.phase='failed';report.reason='connection'}})
        .finally(()=>{working=false});
    },
    prepareReload(){
      if(working||!alive)return;
      working=true;report.phase='loading';report.reload='checking';
      void prepare().then(ok=>{if(alive)report.reload=ok?'allowed':'blocked'})
        .catch(()=>{if(alive)report.reload='blocked'}).finally(()=>{working=false});
    },
    cancel(){if(!working){report.phase='ready';report.reason='';report.reload='idle'}}
  };
  window.__opendirectorWorkbench=connection;
  return {
    update(instanceId:string,phase:WorkbenchReport['phase'],reason:WorkbenchReport['reason']=''){
      if(alive&&phase==='stopped'){report.phase=phase;return}
      if(!alive||working||report.phase==='recover'||report.reload!=='idle')return;
      report.instanceId=instanceId;report.phase=phase;report.reason=reason;
    },
    identify(instanceId:string){if(alive)report.instanceId=instanceId},
    request(reason:WorkbenchReport['reason']='connection'){if(alive&&report.phase!=='stopped'){report.phase='recover';report.reason=reason}},
    dispose(){alive=false;if(window.__opendirectorWorkbench===connection)delete window.__opendirectorWorkbench}
  };
}

/** Only exchange a one-use connection issued for this exact page origin. */
export async function exchangeWorkbenchConnection(url:string,signal?:AbortSignal):Promise<void>{
  const target=new URL(url);
  if(target.origin!==location.origin||target.pathname!=='/bootstrap'||target.search||target.username||target.password)
    throw new Error('工作台连接来源不匹配');
  const code=new URLSearchParams(target.hash.slice(1)).get('code');
  if(!code)throw new Error('工作台连接已失效');
  const response=await fetch('/api/v1/session/exchange',{method:'POST',credentials:'same-origin',signal,
    headers:{'Content-Type':'application/json'},body:JSON.stringify({contractVersion:1,code})});
  if(!response.ok)throw new Error('工作台连接未完成');
}
