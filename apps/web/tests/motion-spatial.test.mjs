import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
const built=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:'apps/web/src/motion/spatialEvaluation.ts',formats:['es']}}});
const {createSpatialEvaluator,distributionPoint}=await import('data:text/javascript;base64,'+Buffer.from((Array.isArray(built)?built[0]:built).output.find(c=>c.type==='chunk').code).toString('base64'));
const camera={projection:'perspective',position:[0,0,12],target:[0,0,0],up:[0,1,0],near:.1,far:100,fov:45};
test('spatial properties hold gaps and seek directly without mutating the frozen blueprint',()=>{
  const program={calls:[{op:'viewport',args:['view',camera]},
    {op:'object',args:['view','root',{kind:'group',parentId:null,pose:{position:[0,0,0],rotation:[0,0,0],scale:1}}]},
    {op:'spatial',args:['view','camera','position',[2,0,10],[4,0,8],60,90,'linear']},
    {op:'spatial',args:['view','camera','position',[0,0,12],[1,0,11],0,30,'linear']},
    {op:'spatial',args:['view','root','scale',1,2,0,30,'linear']}]};
  const original=structuredClone(program),at=createSpatialEvaluator(program);
  for(const [frame,position] of [[0,[0,0,12]],[15,[.5,0,11.5]],[45,[1,0,11]],[60,[2,0,10]],[75,[3,0,9]],[100,[4,0,8]]]){
    at('view',200);const result=at('view',frame);assert.deepEqual(result.camera.position,position);
    at('view',0);assert.deepEqual(at('view',frame),result);
  }
  assert.equal(at('view',15).objects.get('root').pose.scale,1.5);
  assert.deepEqual(program,original);
});
test('particle seeds and indices determine all distributions independent of evaluation order',()=>{
  for(const type of ['grid','box','sphere','ring']){
    const before=Array.from({length:128},(_,i)=>distributionPoint(type,[10,5,2],i,128,123));
    for(let i=127;i>=0;i--)assert.deepEqual(distributionPoint(type,[10,5,2],i,128,123),before[i]);
    assert.ok(before.every(p=>p.every(Number.isFinite)));
    assert.notDeepEqual(distributionPoint(type,[10,5,2],0,128,124),before[0]);
  }
});

const poolBuild=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:'apps/web/src/motion/spatialSessions.ts',formats:['es']}}});
const {acquireSpatialSession,spatialSessionStatistics}=await import('data:text/javascript;base64,'+Buffer.from((Array.isArray(poolBuild)?poolBuild[0]:poolBuild).output.find(c=>c.type==='chunk').code).toString('base64'));
test('spatial lease queue is bounded in active sessions, cancels waiters and releases once',async()=>{
  const first=await acquireSpatialSession(new AbortController().signal),second=await acquireSpatialSession(new AbortController().signal);
  const cancelled=new AbortController(),third=new AbortController();
  const queued=acquireSpatialSession(cancelled.signal),rejected=assert.rejects(queued,{name:'AbortError'});
  const last=acquireSpatialSession(third.signal);
  assert.deepEqual(spatialSessionStatistics(),{active:2,waiting:2});cancelled.abort();await rejected;
  first();first();const release=await last;
  assert.deepEqual(spatialSessionStatistics(),{active:2,waiting:0});second();release();
  assert.deepEqual(spatialSessionStatistics(),{active:0,waiting:0});
});
