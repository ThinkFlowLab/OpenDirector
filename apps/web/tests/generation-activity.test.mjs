import {test} from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {build} from 'vite';
const built=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:resolve(import.meta.dirname,'../src/workbench/generationActivity.ts'),formats:['es']}}});
const chunk=(Array.isArray(built)?built[0]:built).output.find(v=>v.type==='chunk');
const {generationActivities,sameActivity}=await import('data:text/javascript;base64,'+Buffer.from(chunk.code).toString('base64'));
const job=(id='j',targetNodeId='image',status='running',phase='generating',extra={})=>({id,projectId:'p',kind:'generation',targetNodeId,status,phase,acceptedAt:'2026-11-21T00:00:00Z',outputs:[],submission:{state:'accepted'},remoteCancellation:'not_requested',cancelRequested:false,...extra});
const state=jobs=>({project:{id:'p'},nodes:['text','image','video','audio','motion','timeline'].map(kind=>({id:kind,kind})),jobs});

test('all five generation kinds share factual phases and exclude editing or another project',()=>{
  const s=state(['text','image','video','audio','motion'].map(id=>job(id,id,'running','downloading')));
  s.jobs.push(job('edit','image','running','generating',{kind:'media_edit'}),job('other','image','running','generating',{projectId:'elsewhere'}));
  const {activity}=generationActivities(s);assert.equal(activity.size,5);
  for(const a of activity.values()){assert.equal(a.label,'正在下载结果');assert.equal(a.moving,true)}
});
test('unknown, interrupted, held and pending cancellation are static and terminal candidates stop',()=>{
  for(const extra of [{submission:{state:'unknown'}},{status:'interrupted',phase:'awaiting_registration'},{dispatch:{state:'held'}},{cancelRequested:true},{remoteCancellation:'unknown'},{phase:'awaiting_reconciliation'}]){
    const a=generationActivities(state([job('j','image','running','generating',extra)])).activity.get('image');
    assert.equal(a.moving,false,JSON.stringify(extra));assert.ok(a.label);
  }
  for(const status of ['failed','cancelled','succeeded'])assert.equal(generationActivities(state([job('j','image',status)])).activity.size,0);
});
test('an older completed run cannot clear a new active run; multiple runs choose active ahead of paused',()=>{
  const a=job('a'),b=job('b','image','interrupted','awaiting_reconciliation',{acceptedAt:'2026-11-21T00:00:01Z'}),c=job('c','image','succeeded');
  const result=generationActivities(state([b,c,a])).activity.get('image');assert.equal(result.jobId,'a');assert.equal(result.moving,true);
  assert.equal(sameActivity(result,{...result}),true);assert.equal(sameActivity(result,{...result,label:'正在保存结果'}),false);
});
test('only a result in generation outputs is eligible for presentation fade, not an edit or manual result',()=>{
  const s=state([job('j','image','succeeded','completed',{outputs:[{resultVersionId:'generated'}]}),job('edit','image','succeeded','completed',{kind:'media_edit',outputs:[{resultVersionId:'edited'}]})]);
  const {activity,generatedResults}=generationActivities(s);assert.equal(activity.size,0);assert.deepEqual([...generatedResults],['generated']);
});

test('motion exports animate their persistent video target and leave source and downloads alone',()=>{
  const render=job('render','motion','running','motion_drawing',{kind:'motion_render',outputNodeId:'video'});
  const s=state([render,job('download','motion','running','motion_drawing',{kind:'motion_render',delivery:{target:'download',file:null}})]);
  const {activity}=generationActivities(s);assert.equal(activity.size,1);
  assert.deepEqual(activity.get('video'),{jobId:'render',label:'正在逐帧绘制与编码',moving:true});
  render.status='interrupted';assert.equal(generationActivities(s).activity.get('video').moving,false);
  render.status='failed';assert.equal(generationActivities(s).activity.size,0);
  render.status='succeeded';render.outputs=[{resultVersionId:'rendered'}];
  assert.deepEqual([...generationActivities(s).generatedResults],['rendered']);
  s.nodes=s.nodes.filter(n=>n.id!=='video');assert.equal(generationActivities(s).activity.size,0);
});

test('motion generation keeps the common sheen through requesting, repair and checks, then stops',()=>{
  for(const phase of ['motion_requesting','motion_parsing','motion_checking','motion_probing','motion_repairing','motion_reviewing','motion_publishing']){
    const running=job('motion-job','motion','running',phase);
    const value=generationActivities(state([running])).activity.get('motion');
    assert.equal(value.moving,true,phase);assert.ok(value.label.startsWith('正在'),value.label);
    running.status='interrupted';assert.equal(generationActivities(state([running])).activity.get('motion').moving,false);
    running.status='succeeded';running.outputs=[{resultVersionId:'motion-result'}];
    const completed=generationActivities(state([running]));assert.equal(completed.activity.size,0);assert.ok(completed.generatedResults.has('motion-result'));
  }
});
