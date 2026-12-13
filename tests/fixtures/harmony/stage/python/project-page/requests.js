/* Receipt checks for the staged validation UI. No credential or port is persisted. */
'use strict';
(function(root){
 const uuid=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
 function invalid(){const e=Error('回执或请求身份不完整，保留原操作并继续核对');e.code='RECEIPT_UNKNOWN';throw e;}
 function canonical(value){if(Array.isArray(value))return value.map(canonical);if(value&&typeof value==='object')return Object.fromEntries(Object.keys(value).sort().map(k=>[k,canonical(value[k])]));return value;}
 function equivalent(a,b){const norm=c=>{c=structuredClone(c);c.expectedVersions?.sort((a,b)=>(a.objectType+':'+a.id).localeCompare(b.objectType+':'+b.id));return canonical(c);};return JSON.stringify(norm(a))===JSON.stringify(norm(b));}
 function receipt(value,record){
  const command=record.request;
  if(!value||value.contractVersion!==1||value.operationId!==command.operationId||value.command!==command.command||value.projectId!==record.targetProjectId||
   !['applied','accepted','rejected'].includes(value.outcome)||!Number.isSafeInteger(value.changeCursor)||value.changeCursor<0||
   !Array.isArray(value.changes)||!Array.isArray(value.jobIds)||value.jobIds.some(id=>!uuid.test(id))||
   !('location'in value)||!('error'in value))invalid();
  if(value.changes.some(c=>!c||!uuid.test(c.id)||typeof c.objectType!=='string'||!['created','updated','deleted'].includes(c.action)||(c.revision!==null&&(!Number.isSafeInteger(c.revision)||c.revision<0))))invalid();
  if(value.location!==null&&(!value.location||['nodeId','resultVersionId','jobId'].some(k=>!(k in value.location)||value.location[k]!==null&&!uuid.test(value.location[k]))))invalid();
  if(value.outcome==='rejected'){
   if(!value.error||typeof value.error.code!=='string'||typeof value.error.message!=='string'||!Array.isArray(value.error.violations)||typeof value.error.recovery!=='string')invalid();
  }else if(value.error!==null||value.outcome==='accepted'&&!value.jobIds.length)invalid();
  return value;
 }
 function record(value,dataKey,original=null){
  if(!value||value.formatVersion!==1||value.dataKey!==dataKey||!uuid.test(value.id)||!uuid.test(value.targetProjectId)||
   !/^sha256:[0-9a-f]{64}$/.test(value.requestFingerprint)||!['prepared','submitting','unknown','confirmed','refused','cancelled'].includes(value.state)||
   typeof value.processing!=='boolean'||typeof value.acknowledged!=='boolean'||!Number.isSafeInteger(value.attempts)||value.attempts<0)invalid();
  const command=value.request;
  if(!command||command.contractVersion!==1||!uuid.test(command.operationId)||(command.projectId!==null&&!uuid.test(command.projectId))||
   !['project.create','project.rename','node.create','node.save_text','node.import_file','generation.save','creation.submit','job.cancel','job.reconcile','job.resume'].includes(command.command)||!Array.isArray(command.expectedVersions)||!command.payload||typeof command.payload!=='object'||
   (command.projectId!==null&&value.targetProjectId!==command.projectId))invalid();
  if(original){
   if(original.request){if(value.id!==original.id||value.requestFingerprint!==original.requestFingerprint||value.targetProjectId!==original.targetProjectId||!equivalent(command,original.request))invalid();}
   else if(!equivalent(command,original))invalid();
  }
  if(value.state==='confirmed')receipt(value.receipt,value);
  else if(value.receipt!==null)invalid();
  if(value.state==='refused'&&(!value.failure||typeof value.failure.code!=='string'||typeof value.failure.message!=='string'))invalid();
  return value;
 }
 function listing(value,dataKey){
  if(!value||value.contractVersion!==1||value.dataKey!==dataKey||!Array.isArray(value.requests)||!Array.isArray(value.recent)||!Array.isArray(value.issues)||typeof value.validationFaultsEnabled!=='boolean')invalid();
  for(const item of [...value.requests,...value.recent])record(item,dataKey);
  if(new Set(value.requests.map(r=>r.id)).size!==value.requests.length)invalid();return value;
 }
 root.OpenDirectorRequests={record,receipt,listing,equivalent};
})(globalThis);
