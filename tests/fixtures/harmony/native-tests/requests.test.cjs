const {test}=require('node:test'),assert=require('node:assert/strict');
require('../stage/python/project-page/requests.js');const check=globalThis.OpenDirectorRequests;
const a='00000000-0000-4000-8000-000000000001',b='00000000-0000-4000-8000-000000000002',c='00000000-0000-4000-8000-000000000003',key='0123456789abcdef01234567';
function fixture(){const request={contractVersion:1,projectId:a,operationId:b,command:'node.create',expectedVersions:[],payload:{kind:'text',position:{x:0,y:0}}};
 const receipt={contractVersion:1,projectId:a,operationId:b,command:'node.create',outcome:'applied',changeCursor:2,changes:[{objectType:'resultVersion',id:c,action:'created',revision:null}],jobIds:[],location:{nodeId:c,resultVersionId:null,jobId:null},error:null};
 return {formatVersion:1,id:c,dataKey:key,targetProjectId:a,requestFingerprint:'sha256:'+'0'.repeat(64),state:'confirmed',processing:false,acknowledged:false,attempts:1,request,receipt,failure:null};}
test('valid immutable records may have null change revision',()=>assert.equal(check.record(fixture(),key).receipt.outcome,'applied'));
test('wrong operation, command and target project are unknown, never acknowledged',()=>{
 for(const field of ['operationId','projectId','command']){const r=fixture();r.receipt[field]=field==='command'?'project.rename':c;assert.throws(()=>check.record(r,key),e=>e.code==='RECEIPT_UNKNOWN');}
});
test('incomplete and structurally invalid successful responses are rejected',()=>{
 for(const field of ['changeCursor','jobIds','location','error']){const r=fixture();delete r.receipt[field];assert.throws(()=>check.record(r,key));}
 const r=fixture();r.receipt.outcome='rejected';assert.throws(()=>check.record(r,key));
});
test('original parameters and baseline cannot be changed on retry',()=>{
 const original=fixture(),changed=fixture();changed.request.payload.position.x=10;
 assert.throws(()=>check.record(changed,key,original));assert.equal(original.request.payload.position.x,0);
 const changedFingerprint=fixture();changedFingerprint.requestFingerprint='sha256:'+'1'.repeat(64);assert.throws(()=>check.record(changedFingerprint,key,original));
});
test('workspace identity and duplicate records cannot be accepted',()=>{
 assert.throws(()=>check.record(fixture(),'different workspace'));
 const r=fixture();assert.throws(()=>check.listing({contractVersion:1,dataKey:key,requests:[r,r],recent:[],issues:[],validationFaultsEnabled:true},key));
});
test('equivalent expected-version ordering is accepted without mutating inputs',()=>{
 const first=fixture();first.request.expectedVersions=[{objectType:'node',id:a,revision:1},{objectType:'node',id:c,revision:2}];
 const second=structuredClone(first);second.request.expectedVersions.reverse();assert.ok(check.record(second,key,first));assert.equal(first.request.expectedVersions[0].id,a);
});
test('formal generation and task controls retain exact request and receipt identity',()=>{
 for(const command of ['generation.save','creation.submit','job.cancel','job.reconcile','job.resume']){
  const r=fixture();r.request.command=command;r.receipt.command=command;
  if(command==='creation.submit'){r.receipt.outcome='accepted';r.receipt.jobIds=[a];}
  assert.equal(check.record(r,key,r).receipt.command,command);
  const changed=structuredClone(r);changed.request.expectedVersions=[{objectType:'job',id:a,revision:1}];
  assert.throws(()=>check.record(changed,key,r),e=>e.code==='RECEIPT_UNKNOWN');
 }
});
test('unsupported commands and accepted task receipts without Job IDs remain unknown',()=>{
 const unsupported=fixture();unsupported.request.command='shell';assert.throws(()=>check.record(unsupported,key));
 const missing=fixture();missing.request.command=missing.receipt.command='creation.submit';missing.receipt.outcome='accepted';assert.throws(()=>check.record(missing,key));
});
