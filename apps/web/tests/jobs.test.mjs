import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {build} from 'vite';

const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:resolve(import.meta.dirname,'../src/client/index.ts'),formats:['es']}}});
const output=(Array.isArray(result)?result[0]:result).output.find(c=>c.type==='chunk');
const client=await import('data:text/javascript;base64,'+Buffer.from(output.code).toString('base64'));
const project=JSON.parse(await readFile(resolve(import.meta.dirname,'../../../packages/contracts/examples/complete-project.example.json'),'utf8'));
const other='10000000-0000-4000-8000-000000000099';
test('motion authoring stages use shared task labels without altering video or timeline rendering',()=>{
  const job=structuredClone(project.jobs[0]);Object.assign(job,{kind:'generation',status:'running',cancelRequested:false,dispatch:{state:'ready',reason:null}});
  for(const [phase,label] of Object.entries({motion_requesting:'正在生成分镜',motion_checking:'正在检查分镜',motion_probing:'正在试绘分镜',motion_repairing:'正在修复分镜',motion_publishing:'正在保存结果'})){
    job.phase=phase;assert.equal(client.jobPhaseLabel(job),label);
  }
  job.phase='motion_drawing';job.kind='motion_render';assert.equal(client.jobPhaseLabel(job),'正在逐帧绘制与编码');
});
function detail(){
  const job=structuredClone(project.jobs[0]);
  const unavailable={available:false,reason:'JOB_FINISHED'};
  return {contractVersion:1,projectId:project.project.id,changeCursor:1,
    task:{job,actions:{cancel:unavailable,reconcile:unavailable,resume:unavailable},holdsResources:false},
    inputSnapshot:structuredClone(project.inputSnapshots.find(s=>s.id===job.inputSnapshotId)),
    adoptions:structuredClone(project.adoptionRecords.filter(a=>a.jobId===job.id))};
}
function transport(value,requests=[]){
  client.clearSession();globalThis.fetch=async(url,options)=>{
    if(url==='/api/v1/session')return Response.json({contractVersion:1,instanceId:project.project.id,csrfToken:'s'.repeat(43)});
    requests.push({url,body:JSON.parse(options.body)});return Response.json(value);
  };
}

test('motion task details validate the separate video node and guarded adoption identity',async()=>{
  const previous=globalThis.fetch,base=detail(),job=base.task.job;
  const dest='4f3f660b-7fea-5a04-8903-ab2f8be93bd9'; // UUIDv5(job.id, motion-video-node/0)
  job.kind='motion_render';job.executorKey='local.motion';job.outputNodeId=dest;
  job.submission={state:'not_submitted',remoteTaskId:null};
  base.inputSnapshot.jobKind='motion_render';base.inputSnapshot.targetNode.kind='motion';
  base.inputSnapshot.configuration={type:'motion_render',sourceResultVersionId:other,rendererVersion:'motion-2d-v1',background:'#000000',
    output:{delivery:'video_node',width:1280,height:720,frameRate:30,frame:null}};
  const adoption=structuredClone(project.adoptionRecords[0]);Object.assign(adoption,{nodeId:dest,jobId:job.id,resultVersionId:job.outputs[0].resultVersionId});base.adoptions=[adoption];
  try{
    transport(base);assert.equal((await client.getJob(base.projectId,job.id)).adoptions[0].nodeId,dest);
    for(const mutate of [v=>v.task.job.outputNodeId=other,v=>v.adoptions[0].nodeId=other]){
      const bad=structuredClone(base);mutate(bad);transport(bad);await assert.rejects(client.getJob(base.projectId,job.id),/不匹配/);
    }
  }finally{globalThis.fetch=previous}
});

test('task clients validate shared public queries, evidence identity and stable control envelopes',async()=>{
  const previous=globalThis.fetch,base=detail(),requests=[];
  try{
    transport(base,requests);const read=await client.getJob(base.projectId,base.task.job.id);
    assert.deepEqual(requests[0].body,{contractVersion:1,projectId:base.projectId,query:'job.get',payload:{jobId:base.task.job.id}});
    const command=client.jobControl(read.task,'cancel',other);
    assert.equal(command.operationId,other);assert.equal(command.command,'job.cancel');
    assert.deepEqual(command.expectedVersions,[{objectType:'job',id:read.task.job.id,revision:read.task.job.revision}]);
    read.task.job.revision++;assert.notEqual(command.expectedVersions[0].revision,read.task.job.revision);
    for(const mutate of [v=>v.projectId=other,v=>v.task.job.projectId=other,v=>v.task.job.id=other,
      v=>v.inputSnapshot.id=other,v=>v.inputSnapshot.projectId=other,v=>v.inputSnapshot.operationId=other,
      v=>v.inputSnapshot.targetNode.nodeId=other]){
      const value=structuredClone(base);mutate(value);transport(value);
      await assert.rejects(client.getJob(base.projectId,base.task.job.id),/不匹配/);
    }
    const listing={contractVersion:1,projectId:base.projectId,items:[base.task],nextCursor:null,changeCursor:1};
    transport(listing);assert.equal((await client.listJobs(base.projectId)).items[0].job.id,base.task.job.id);
    transport({...listing,items:[base.task,base.task]});await assert.rejects(client.listJobs(base.projectId),/重复/);
    transport(listing);await assert.rejects(client.listJobs(base.projectId,{targetNodeId:other}),/不匹配/);
  }finally{globalThis.fetch=previous}
});

test('task labels distinguish held queues, cancellation requests, unknown remote work and completed results',()=>{
  const value=detail().task.job;
  value.status='queued';value.submission={state:'not_submitted',remoteTaskId:null};value.cancelRequested=false;
  value.dispatch={state:'held',reason:'host_restart'};
  assert.equal(client.jobLabel(value),'等待继续');assert.equal(client.jobBucket(value),'attention');
  value.status='running';delete value.dispatch;value.cancelRequested=true;
  assert.equal(client.jobLabel(value),'取消处理中');assert.equal(client.jobBucket(value),'active');
  value.remoteCancellation='unknown';assert.equal(client.jobLabel(value),'取消状态待核对');
  assert.equal(client.jobBucket(value),'attention');
  value.status='succeeded';value.cancelRequested=false;value.remoteCancellation='not_requested';
  assert.equal(client.jobLabel(value),'已完成');assert.equal(client.jobBucket(value),'finished');
  value.controlRequests=[{state:'running'}];assert.equal(client.jobBucket(value),'attention');
});

test('live submission and registration remain active while genuine pauses retain specific reasons',()=>{
  const job=detail().task.job;job.status='running';job.phase='generating';job.error=null;job.cancelRequested=false;
  job.remoteCancellation='not_requested';job.dispatch={state:'ready',reason:null};job.controlRequests=[];
  job.submission={state:'submitting',remoteTaskId:null};
  assert.equal(client.jobBucket(job),'active');assert.equal(client.jobAlert(job),null);
  job.submission.state='accepted';job.phase='awaiting_registration';
  job.checkpoint={stage:job.phase,attempt:1,executionOutcome:'completed',recovery:{mode:'register_outputs',publicationIds:[other]}};
  assert.equal(client.jobBucket(job),'active');assert.equal(client.jobLabel(job),'进行中');assert.equal(client.jobAlert(job),null);
  assert.equal(client.jobPhaseLabel(job),'正在保存结果');
  job.status='interrupted';job.dispatch={state:'held',reason:'registration_failed'};
  job.checkpoint.registrationError={code:'LOCAL_WRITE_FAILED',message:'登记失败\n实际原因'};
  assert.equal(client.jobBucket(job),'attention');assert.equal(client.jobLabel(job),'保存失败');
  assert.equal(client.jobPhaseLabel(job),'保存失败');assert.equal(client.jobAlert(job).message,'登记失败\n实际原因');
  delete job.checkpoint.registrationError;job.phase='downloading';job.checkpoint.recovery={mode:'download_outputs'};
  job.error={code:'MODEL_DOWNLOAD_FAILED',message:'下载连接已断开'};
  assert.equal(client.jobPhaseLabel(job),'下载待继续');assert.match(client.jobAlert(job).message,/下载连接已断开/);
  job.submission.state='unknown';job.checkpoint=null;assert.equal(client.jobBucket(job),'attention');
});


test('shared task stages stay consistent across transport styles and terminal facts hide stale phases',()=>{
  const job=detail().task.job;Object.assign(job,{status:'running',cancelRequested:false,checkpoint:null,dispatch:{state:'ready',reason:null}});
  job.phase='generating';const synchronous=client.jobPhaseLabel(job);
  job.phase='remote_running';assert.equal(client.jobPhaseLabel(job),synchronous);
  job.phase='downloading';assert.equal(client.jobLabel(job),'进行中');assert.equal(client.jobPhaseLabel(job),'正在下载结果');
  assert.equal(client.jobAlert(job),null);
  job.phase='outputs_ready';const outputReady=client.jobPhaseLabel(job);
  job.phase='awaiting_registration';assert.equal(client.jobPhaseLabel(job),outputReady);assert.equal(outputReady,'正在保存结果');
  for(const status of ['succeeded','failed','cancelled']){
    job.status=status;job.phase='downloading';assert.equal(client.jobPhaseLabel(job),'');
  }
  job.status='running';job.cancelRequested=true;assert.equal(client.jobPhaseLabel(job),client.jobLabel(job));
});
