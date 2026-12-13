import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {build} from 'vite';

async function moduleAt(path){
  const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:resolve(import.meta.dirname,path),formats:['es']}}});
  const chunk=(Array.isArray(result)?result[0]:result).output.find(item=>item.type==='chunk');
  return import('data:text/javascript;base64,'+Buffer.from(chunk.code).toString('base64'));
}
const [{updateJobNotifications},{NotificationCenter}]=await Promise.all([
  moduleAt('../src/notifications/jobNotifications.ts'),moduleAt('../src/notifications/store.ts')]);
const fixture=JSON.parse(await readFile(resolve(import.meta.dirname,'../../../packages/contracts/examples/complete-project.example.json'),'utf8'));
function running(){
  return {...structuredClone(fixture.jobs[0]),status:'running',phase:'awaiting_registration',error:null,cancelRequested:false,
    submission:{state:'accepted',remoteTaskId:null},remoteCancellation:'not_requested',dispatch:{state:'ready',reason:null},
    checkpoint:{stage:'awaiting_registration',attempt:1,executionOutcome:'completed',recovery:{mode:'register_outputs',publicationIds:[fixture.jobs[0].id]}}};
}
test('normal registration is silent; errors update within the same status and clear on recovery',()=>{
  const job=running(),center=new NotificationCenter(),seen=new Map();center.setProject(job.projectId);
  updateJobNotifications(center,[job],seen);assert.equal(center.getState().length,0);
  job.status='interrupted';job.dispatch={state:'held',reason:'registration_failed'};
  job.checkpoint.registrationError={code:'DISK_FULL',message:'登记失败\n磁盘空间不足'};
  updateJobNotifications(center,[job],seen);assert.equal(center.getState()[0].message,'登记失败\n磁盘空间不足');
  const id=center.getState()[0].id;job.checkpoint.registrationError.message='登记失败\n目录无法写入';
  updateJobNotifications(center,[job],seen);assert.equal(center.getState().length,1);assert.equal(center.getState()[0].id,id);
  assert.equal(center.getState()[0].message,'登记失败\n目录无法写入');
  center.dismiss(id);center.remove(id);job.revision++;updateJobNotifications(center,[job],seen);
  assert.equal(center.getState().length,0); // Background revisions do not undo explicit dismissal.
  job.checkpoint.attempt++;updateJobNotifications(center,[job],seen);
  assert.equal(center.getState()[0].message,'登记失败\n目录无法写入'); // A new attempt is visible even if its brief running update was missed.
  center.remove(center.getState()[0].id);
  job.status='running';delete job.checkpoint.registrationError;updateJobNotifications(center,[job],seen);
  job.status='interrupted';job.phase='downloading';job.checkpoint.recovery={mode:'download_outputs'};
  job.error={code:'MODEL_DOWNLOAD_FAILED',message:'下载暂停原因'};updateJobNotifications(center,[job],seen);
  assert.match(center.getState()[0].message,/下载暂停原因/);assert.equal(center.getState()[0].persistent,true);
  job.status='running';job.error=null;updateJobNotifications(center,[job],seen);
  assert.equal(center.getState()[0].phase,'exiting');
  job.status='succeeded';updateJobNotifications(center,[job],seen);assert.equal(center.getState().filter(i=>i.phase==='visible').length,0);
});
test('initial history is quiet and obsolete interrupted notices are retired',()=>{
  const job=running(),center=new NotificationCenter(),seen=new Map();center.setProject(job.projectId);
  job.status='failed';job.error={code:'MODEL_REMOTE_ERROR',message:'历史失败'};
  updateJobNotifications(center,[job],seen,true);assert.equal(center.getState().length,0);
  const id=center.notify({key:'job-interrupted:'+job.id,projectId:job.projectId,message:'旧中断提示',persistent:true});
  job.status='succeeded';updateJobNotifications(center,[job],seen);assert.equal(center.getState().find(i=>i.id===id).phase,'exiting');
});
