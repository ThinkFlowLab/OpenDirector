import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
import {resolve} from 'node:path';
const output=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:resolve(import.meta.dirname,'../src/workbench/agentTasks.ts'),formats:['es']}}});
const chunk=(Array.isArray(output)?output[0]:output).output.find(c=>c.type==='chunk');
const {collectTasks,adoptionText,cancellationText,withCurrentAdoption}=await import('data:text/javascript;base64,'+Buffer.from(chunk.code).toString('base64'));
const task=(revision,extra={})=>({jobId:'same',revision,outputCount:0,...extra});
const call=(data,name='job_get')=>({intent:{name},status:'succeeded',result:{status:'succeeded',data}});
test('task observations prefer latest revisions, preserve control updates and deduplicate',()=>{
 const values=collectTasks([call({items:[task(1)]}),call({task:task(3,{cancelRequested:true})})],[{observation:task(2)}],[]);
 assert.equal(values.length,1);assert.equal(values[0].task.revision,3);assert.equal(values[0].task.cancelRequested,true);
});
test('only an unresolved host checkpoint displays waiting',()=>{
 assert.equal(collectTasks([call({tasks:[task(1)]})],[],[{state:'waiting',jobIds:['same']}])[0].waiting,true);
 assert.equal(collectTasks([call({tasks:[task(1)]})],[],[{state:'stopped',jobIds:['same']}])[0].waiting,false);
 assert.deepEqual(collectTasks([{status:'unknown',result:{data:{task:task(1)}}}],[],[]),[]);
});
test('registered outputs and current adoption remain distinct',()=>{
 assert.equal(adoptionText(task(1)),'');
 assert.match(adoptionText(task(1,{outputCount:1,currentOutputAdopted:false})),/产物已保留，当前未采用/);
 assert.match(adoptionText(task(1,{outputCount:1,currentOutputAdopted:true})),/当前已采用/);
});

test('search results never become phantom jobs; generation includes settled wait tasks',()=>{
 assert.deepEqual(collectTasks([call({items:[{nodeId:'node',revision:2}]},'node_search'),call({items:[task(2)]},'asset_search')],[],[]),[]);
 const values=collectTasks([call({task:null,waitResult:{tasks:[task(4)]}},'creation_submit')],[],[]);
 assert.equal(values[0].task.jobId,'same');assert.equal(values[0].task.revision,4);
});

test('multi-node output adoption is counted across image owners, independently of source video',()=>{
 for(const count of [0,2,3])assert.equal(adoptionText(task(1,{outputCount:3,currentOutputAdoptedCount:count,currentOutputAdopted:count>0})),`正式产物 3 项 · 当前采用 ${count}/3 项`);
 const values=collectTasks([call({waitResult:{tasks:[task(2)]}},'media_edit')],[],[]);assert.equal(values.length,1);
});

test('local edit cancellation does not show unrelated remote-service states',()=>{
 assert.equal(cancellationText(task(1,{kind:'media_edit',status:'cancelled',remoteCancellation:'not_requested'})),'本地编辑任务已取消');
 assert.equal(cancellationText(task(1,{kind:'media_edit',status:'running'})),'已请求取消本地编辑任务');
 assert.equal(cancellationText(task(1,{kind:'generation',remoteCancellation:'unknown'})),'远端取消结果待核对');
});

test('old observations stay immutable while adoption labels follow actual canvas selections',()=>{
 const observed=task(1,{outputCount:1,currentOutputAdopted:true,outputs:[{resultVersionId:'old'}]});
 const current=withCurrentAdoption(observed,new Set(['new']));assert.equal(current.currentOutputAdopted,false);assert.equal(observed.currentOutputAdopted,true);
 const batch=task(1,{outputCount:3,outputs:[{resultVersionId:'a'},{resultVersionId:'b'},{resultVersionId:'c'}]});
 assert.equal(withCurrentAdoption(batch,new Set(['a','c','source-video'])).currentOutputAdoptedCount,2);
 const truncated=task(1,{outputCount:3,outputs:[],detailsTruncated:true});assert.equal(withCurrentAdoption(truncated,new Set()),truncated);
});

test('motion output tasks use the existing task list and local-render cancellation semantics',()=>{
 for(const name of ['motion_render','motion_extract_frame']){
  const values=collectTasks([call({task:null,waitResult:{tasks:[task(5,{kind:'motion_render'})]}},name)],[],[]);assert.equal(values.length,1);assert.equal(values[0].task.revision,5);
 }
 assert.equal(cancellationText(task(1,{kind:'motion_render',status:'cancelled'})),'本地渲染任务已取消');
});
