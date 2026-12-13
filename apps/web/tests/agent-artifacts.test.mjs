import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
import {resolve} from 'node:path';
const output=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:resolve(import.meta.dirname,'../src/workbench/agentArtifacts.ts'),formats:['es']}}});
const chunk=(Array.isArray(output)?output[0]:output).output.find(c=>c.type==='chunk');
const {collectArtifacts,timelineArtifactStatus}=await import('data:text/javascript;base64,'+Buffer.from(chunk.code).toString('base64'));
const call=(name,nodeId,resultVersionId=null,status='succeeded')=>({status,intent:{name},result:{status:'succeeded',location:{nodeId,resultVersionId},data:null}});
test('library addition is an ordinary created motion artifact; library reads and catalog management do not claim canvas changes',()=>{
 const added=call('motion_library_add','motion','scene');added.result.data={node:{nodeId:'motion',title:'内置动效'}};
 assert.deepEqual(collectArtifacts([added]),[{nodeId:'motion',resultId:'scene',assetId:null,created:true,title:'内置动效'}]);
 assert.deepEqual(collectArtifacts([call('motion_library_get','motion'),call('motion_library_save','motion'),call('motion_library_delete','motion')]),[]);
});
test('formal results deduplicate create/save/rewrite and retain last successful version',()=>{
 const a=call('node_create','one');a.result.data={node:{nodeId:'one',title:'剧本'}};
 const failed=call('text_save','one','bad','failed');
 const query=call('node_read','two');query.result.data={node:{nodeId:'two',title:'现有正文'}};
 const values=collectArtifacts([a,call('text_save','one','v1'),call('text_save','one','v2'),failed,query,call('text_save','two','v3')]);
 assert.deepEqual(values,[{nodeId:'one',resultId:'v2',assetId:null,created:true,title:'剧本'},{nodeId:'two',resultId:'v3',assetId:null,created:false,title:'现有正文'}]);
});
test('unknown, rejected, unexecuted and readonly calls never claim artifacts',()=>{
 for(const status of ['unknown','pending','dispatched','rejected','not_executed','failed'])assert.deepEqual(collectArtifacts([call('text_save','x','v',status)]),[]);
 assert.deepEqual(collectArtifacts([call('node_read','x','v')]),[]);
 const partial=collectArtifacts([call('node_create','x'),call('text_save','x','bad','failed')]);assert.equal(partial[0].resultId,null);assert.equal(partial[0].created,true);
});

test('generation and explicit adoption use fixed formal output locations',()=>{
 const created=call('node_create','media');created.result.data={node:{nodeId:'media',title:'图片 1'}};
 const out=call('creation_submit','media','image-version');out.result.location.assetId='image-asset';
 const other=call('job_get','existing','other-version');
 const values=collectArtifacts([created,out,other,call('node_select_result','media','chosen-version')]);
 assert.deepEqual(values,[{nodeId:'media',resultId:'chosen-version',assetId:null,created:true,title:'图片 1'}]);
});

test('frame outputs create distinct readonly artifacts in extraction order, never claim source video changed',()=>{
 const frame=call('media_edit','video');frame.result.data={noChange:false,outputs:[
  {nodeId:'tail1',resultVersionId:'r1',assetId:'a1',created:true,title:'图片 1'},
  {nodeId:'first',resultVersionId:'r2',assetId:'a2',created:true,title:'图片 2'},
  {nodeId:'tail2',resultVersionId:'r3',assetId:'a3',created:true,title:'图片 3'}]};
 const values=collectArtifacts([frame]);assert.deepEqual(values.map(v=>v.nodeId),['tail1','first','tail2']);assert.ok(values.every(v=>v.created));
});
test('same-type edits replace fixed artifact versions; unchanged edits do not claim changes',()=>{
 const edited=call('media_edit','image');edited.result.data={noChange:false,outputs:[{nodeId:'image',resultVersionId:'new',assetId:'new-asset',created:false,title:'图片 1'}]};
 assert.equal(collectArtifacts([edited])[0].created,false);assert.equal(collectArtifacts([edited])[0].resultId,'new');
 const noop=call('media_edit','image','old');noop.result.data={noChange:true,outputs:[]};assert.deepEqual(collectArtifacts([noop]),[]);
});

test('explicitly resumed media Jobs show their completed outputs while unrelated task queries do not claim artifacts',()=>{
 const task={jobId:'edit-job',kind:'media_edit',status:'succeeded',targetNodeId:'video',outputs:[{nodeId:'image',resultVersionId:'version',assetId:'asset',title:'图片 1'}]};
 const query=call('job_get','video');query.result.data={task};assert.deepEqual(collectArtifacts([query]),[]);
 const resume=call('job_resume','video');resume.result.data={task:{...task,status:'queued',outputs:[]}};
 const wait=call('await_jobs','video');wait.result.data={tasks:[task]};
 assert.deepEqual(collectArtifacts([resume,wait]),[{nodeId:'image',resultId:'version',assetId:'asset',created:true,title:'图片 1'}]);
});


test('timeline saved documents are artifacts without claiming rendered media; render uses a fixed asset',()=>{
 const created=call('timeline_create','tl');created.result.data={nodeId:'tl',title:'新时间线',documentVersionId:'d1',subtitleVersionId:'s1'};
 const edited=call('timeline_edit','tl');edited.result.data={nodeId:'tl',title:'新时间线',documentVersionId:'d2',subtitleVersionId:'s2',noChange:false};
 const value=collectArtifacts([created,edited])[0];assert.equal(value.created,true);assert.equal(value.resultId,null);assert.equal(value.timeline.documentVersionId,'d2');
 const rendered=call('timeline_render','tl','film');rendered.result.data={jobId:'job'};rendered.result.location.assetId='mp4';
 const film=collectArtifacts([created,edited,rendered])[0];assert.equal(film.resultId,'film');assert.equal(film.assetId,'mp4');assert.equal(film.created,true);
 const noop=call('timeline_edit','tl');noop.result.data={noChange:true};assert.deepEqual(collectArtifacts([noop]),[]);
 assert.deepEqual(collectArtifacts([call('timeline_get','tl')]),[]);
});

test('timeline status separates unrendered, subsequent edits, current and retained films',()=>{
 const a={nodeId:'tl',resultId:null,timeline:{documentVersionId:'dv',subtitleVersionId:'sv'}};
 const state={nodes:[{id:'tl',kind:'timeline',currentResultVersionId:null}],documentVersions:[{id:'dv',documentRevision:2},{id:'sv',documentRevision:2}],editorDocuments:[{ownerNodeId:'tl',kind:'timeline',revision:2},{ownerNodeId:'tl',kind:'subtitle',revision:2}],resultVersions:[],inputSnapshots:[]};
 assert.equal(timelineArtifactStatus(a,state),'编排已保存，尚未导出');state.nodes[0].currentResultVersionId='film';assert.equal(timelineArtifactStatus(a,state),'编排已保存，已有成片需更新');
 state.editorDocuments[0].revision=3;assert.match(timelineArtifactStatus(a,state),/后续修改/);
 state.resultVersions=[{id:'film',inputSnapshotId:'snap'}];state.inputSnapshots=[{id:'snap',configuration:{type:'timeline_render',document:{revision:2},subtitles:[{revision:2}]}}];
 const film={...a,resultId:'film'};assert.match(timelineArtifactStatus(film,state),/后续修改/);state.editorDocuments[0].revision=2;assert.equal(timelineArtifactStatus(film,state),'成片已导出');state.nodes[0].currentResultVersionId='another';assert.equal(timelineArtifactStatus(film,state),'成片已保留，当前未采用');
});

test('explicitly resumed rendering produces a fixed film while unrelated observations do not',()=>{
 const task={jobId:'render-job',kind:'timeline_render',status:'succeeded',targetNodeId:'tl',outputs:[{nodeId:'tl',resultVersionId:'film',assetId:'mp4',title:'时间线 1'}]};
 const query=call('job_get','tl');query.result.data={task};assert.deepEqual(collectArtifacts([query]),[]);
 const resume=call('job_resume','tl');resume.result.data={task:{...task,status:'queued',outputs:[]}};
 const wait=call('await_jobs','tl');wait.result.data={tasks:[task]};assert.equal(collectArtifacts([resume,wait])[0].resultId,'film');
});

test('motion outputs locate all independent image/video owners, never the source or unrelated task',()=>{
 const task={jobId:'motion-job',kind:'motion_render',status:'succeeded',targetNodeId:'motion',outputs:[{nodeId:'frame-1',resultVersionId:'v1',assetId:'a1',title:'首帧'},{nodeId:'frame-2',resultVersionId:'v2',assetId:'a2',title:'尾帧'}]};
 const query=call('job_get','motion');query.result.data={task};assert.deepEqual(collectArtifacts([query]),[]);
 const output=call('motion_extract_frame','frame-1','v1');output.result.data={jobId:'motion-job',task:null,waitResult:{tasks:[task]}};
 const artifacts=collectArtifacts([output]);assert.deepEqual(artifacts.map(a=>a.nodeId),['frame-1','frame-2']);assert.ok(artifacts.every(a=>a.created));
 const submit=call('motion_render','motion');submit.result.location=null;submit.result.data={jobId:'motion-job',task:{...task,status:'queued',outputs:[]},waitResult:null};
 assert.deepEqual(collectArtifacts([submit]),[]);
 const waited=call('await_jobs','motion');waited.result.data={tasks:[task]};assert.equal(collectArtifacts([submit,waited]).length,2);
 const resume=call('job_resume','motion');resume.result.data={task:{...task,status:'queued',outputs:[]}};assert.equal(collectArtifacts([resume,waited]).length,2);
});
test('motion working saves do not claim an older published result was updated',()=>{
 const saved=call('motion_edit','motion');saved.result.data={nodeId:'motion',resultVersionId:null,workingRevision:4,dirty:true,published:false,noChange:false};
 const draft=collectArtifacts([saved])[0];assert.equal(draft.resultId,null);assert.equal(draft.motion.dirty,true);
 const published=call('motion_edit','motion','formal');published.result.data={...saved.result.data,resultVersionId:'formal',workingRevision:5,dirty:false,published:true};
 const final=collectArtifacts([saved,published])[0];assert.equal(final.resultId,'formal');assert.equal(final.motion.published,true);
 const noChange=call('motion_edit','motion');noChange.result.data={...saved.result.data,noChange:true};assert.deepEqual(collectArtifacts([noChange]),[]);
});
