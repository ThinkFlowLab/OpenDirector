import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {build} from 'vite';

async function moduleAt(entry){
  const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry,formats:['es']}}});
  return import('data:text/javascript;base64,'+Buffer.from((Array.isArray(result)?result[0]:result).output.find(v=>v.type==='chunk').code).toString('base64'));
}
const cache=await moduleAt('apps/web/src/motion/previewCache.ts');
const {MotionPreviewPlayback}=await moduleAt('apps/web/src/motion/previewPlayback.ts');
const fixture=JSON.parse(await readFile('packages/contracts/examples/motion.example.json','utf8'));
const program=fixture.valid.find(v=>v.schema==='CompiledProgram').value;
const pid='10000000-0000-4000-8000-000000000001';
const asset=n=>({id:`10000000-0000-4000-8000-${String(n).padStart(12,'0')}`,projectId:pid,kind:'motion',fingerprint:program.sourceFingerprint});
const response=(a,p=program)=>({contractVersion:1,projectId:pid,changeCursor:1,assetId:a.id,fingerprint:a.fingerprint,program:p});
const settle=()=>new Promise(resolve=>setTimeout(resolve,0));

test('poster selection uses a visible frame when the midpoint is empty, including a one-frame scene',()=>{
  const p=structuredClone(program);p.scene.layers[0].start=0;p.scene.layers[0].sourceOut=p.scene.ticksPerSecond;
  p.calls=p.calls.filter(c=>c.op!=='tween');
  assert.equal(cache.motionPosterFrame(p),0);
  p.scene.duration=p.scene.ticksPerSecond/30;p.scene.layers[0].sourceOut=p.scene.duration;
  assert.equal(cache.motionPosterFrame(p),0);
});

test('poster owners share pending work; the last detached owner aborts it and a later reader can retry',async()=>{
  const previous=globalThis.fetch;let queries=0,signal;const a=asset(2);
  globalThis.fetch=async(url,options)=>{
    if(url==='/api/v1/session')return Response.json({contractVersion:1,instanceId:pid,csrfToken:'a'.repeat(43)});
    queries++;signal=options.signal;
    return new Promise((resolve,reject)=>{options.signal.addEventListener('abort',()=>reject(options.signal.reason),{once:true})});
  };
  try{
    const first=cache.acquireMotionPoster(a),second=cache.acquireMotionPoster(a);
    const rejected=assert.rejects(first.task,{name:'AbortError'});
    for(let i=0;i<30&&!signal;i++)await settle();
    assert.equal(queries,1);assert.equal(first.task,second.task);
    first.release();assert.equal(signal.aborted,false);second.release();assert.equal(signal.aborted,true);await rejected;
    const third=cache.acquireMotionPoster(a);const failed=assert.rejects(third.task,{name:'AbortError'});
    for(let i=0;i<30&&queries<2;i++)await settle();assert.equal(queries,2);third.release();await failed;
  }finally{globalThis.fetch=previous}
});

test('completed covers are reused and never re-run source or retain a drawing surface',async()=>{
  const previousFetch=globalThis.fetch,previousDocument=globalThis.document;let queries=0,canvases=0;
  const a=asset(3),ctx={setLineDash(){},save(){},restore(){},setTransform(){},clearRect(){},transform(){},beginPath(){},roundRect(){},fill(){}};
  globalThis.document={fonts:{ready:Promise.resolve()},createElement(){canvases++;return {width:0,height:0,style:{},getContext:()=>ctx,toBlob:done=>done(new Blob(['poster']))}}};
  globalThis.fetch=async(url)=>{
    if(url==='/api/v1/session')return Response.json({contractVersion:1,instanceId:pid,csrfToken:'a'.repeat(43)});
    queries++;return Response.json(response(a));
  };
  try{
    const first=cache.acquireMotionPoster(a);const poster=await first.task;first.release();
    assert.ok(poster.url.startsWith('blob:'));assert.equal(queries,1);assert.equal(canvases,1);
    const second=cache.acquireMotionPoster(a);assert.equal(await second.task,poster);second.release();
    assert.equal(queries,1);assert.equal(canvases,1);
  }finally{globalThis.fetch=previousFetch;globalThis.document=previousDocument}
});

test('motion playback is compatible with media pause, seek and ended observation',()=>{
  let stops=0;const clock=new MotionPreviewPlayback(()=>stops++),events=[];
  for(const name of ['play','pause','seeked','ended'])clock.addEventListener(name,()=>events.push(name));
  clock.play();clock.seek(2);assert.equal(clock.paused,false);clock.pause();
  assert.equal(stops,1);assert.equal(clock.paused,true);
  clock.play();clock.ended();assert.equal(clock.currentTime,0);
  assert.deepEqual(events,['play','seeked','pause','play','pause','ended']);
});
