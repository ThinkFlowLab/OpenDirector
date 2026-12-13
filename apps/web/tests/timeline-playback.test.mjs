import test from 'node:test';
import assert from 'node:assert/strict';
import {TimelineClock,timelineAt,mediaTime,timelineFrame,playbackRateForDrift,TICKS,FRAME} from '../src/workbench/timelinePlayback.ts';
const plan={duration:15*TICKS,motion:[],visual:[{start:0,end:8*TICKS,available:true,kind:'video'}],
  audio:[{start:0,end:12*TICKS,available:true,muted:false,volume:1},{start:0,end:15*TICKS,available:true,muted:true,volume:1}],
  subtitles:[{start:12*TICKS,end:15*TICKS,available:true,text:'尾部字幕'}]};
test('timeline end-exclusive boundaries, black tail and subtitle tail',()=>{
  assert.equal(timelineAt(plan,8*TICKS).visual,null);
  assert.equal(timelineAt(plan,11*TICKS).audio.length,1);
  assert.equal(timelineAt(plan,12*TICKS).audio.length,0);
  assert.equal(timelineAt(plan,12*TICKS).subtitles[0].text,'尾部字幕');
  assert.equal(timelineAt(plan,15*TICKS).subtitles.length,0);
});
test('source offset and output frame alignment',()=>{
  assert.equal(mediaTime({sourceIn:2*TICKS,start:3*TICKS},4*TICKS,10),13);
  assert.equal(timelineFrame(FRAME*.6,3*TICKS),FRAME);
  assert.equal(timelineFrame(-1,3*TICKS),0);
});
test('small drift adjusts rate but preserves the existing hard seek boundary',()=>{
 assert.equal(playbackRateForDrift(.01),1);assert.equal(playbackRateForDrift(.06),1.025);assert.equal(playbackRateForDrift(-.06),.975);
 assert.equal(playbackRateForDrift(.071),null);assert.equal(playbackRateForDrift(-.071),null);
});
test('wall clock pause, seek and restart do not accumulate drift',()=>{
  let now=0;const clock=new TimelineClock(3*TICKS,()=>now);
  clock.play();now=1000;assert.equal(clock.current(),TICKS);
  clock.pause();now=2000;assert.equal(clock.current(),TICKS);
  clock.seek(2*TICKS);clock.play();now=5000;assert.equal(clock.current(),3*TICKS);
  clock.pause();clock.play();assert.equal(clock.current(),0);
});

test('delayed clock visits the next clip before skipping a short video',async()=>{
  const {playbackBoundary}=await import('../src/workbench/timelinePlayback.ts');
  const p={motion:[],visual:[{start:0},{start:TICKS},{start:2*TICKS}],audio:[]};
  assert.equal(playbackBoundary(p,TICKS/2,3*TICKS),TICKS);
  assert.equal(playbackBoundary(p,TICKS,3*TICKS),2*TICKS);
  assert.equal(playbackBoundary(p,2*TICKS,3*TICKS),3*TICKS);
});
test('media seeks wait for metadata and coalesce in-flight destinations',async()=>{
  const {prepareMedia}=await import('../src/workbench/timelinePlayback.ts');
  let time=0;const writes=[];const media={readyState:0,seeking:false,get currentTime(){return time},set currentTime(v){writes.push(v);time=v;this.seeking=true}};
  assert.equal(prepareMedia(media,1),false);assert.deepEqual(writes,[]);
  media.readyState=4;assert.equal(prepareMedia(media,1),false);
  assert.equal(prepareMedia(media,2),false);assert.deepEqual(writes,[1]);
  media.seeking=false;assert.equal(prepareMedia(media,2),false);assert.deepEqual(writes,[1,2]);
  media.seeking=false;assert.equal(prepareMedia(media,2),true);
  assert.equal(prepareMedia(media,2.04),true);assert.deepEqual(writes,[1,2]);
});

test('position subscribers receive frame-aligned changes independently of editor documents',async()=>{
  const {TimelinePosition}=await import('../src/workbench/timelinePlayback.ts');
  const position=new TimelinePosition(),values=[];
  const off=position.subscribe(()=>values.push(position.getSnapshot()));
  position.set(FRAME*.6);position.set(FRAME*.8);position.set(FRAME*1.7);
  assert.deepEqual(values,[FRAME,2*FRAME]);off();position.set(0);assert.deepEqual(values,[FRAME,2*FRAME]);
});

test('demand frames coalesce wakes, settle idle and reject callbacks after cleanup',async()=>{
  const {TimelineFrames}=await import('../src/workbench/timelinePlayback.ts');
  let next=0;const callbacks=new Map(),cancelled=[],runs=[];
  const frames=new TimelineFrames(t=>runs.push(t),f=>{callbacks.set(++next,f);return next},id=>cancelled.push(id));
  frames.wake();assert.equal(next,0);frames.start();frames.wake();frames.wake();assert.equal(next,1);
  callbacks.get(1)(10);assert.deepEqual(runs,[10]);assert.equal(next,1);
  frames.wake();frames.stop();assert.deepEqual(cancelled,[2]);frames.start();callbacks.get(2)(20);
  assert.deepEqual(runs,[10]);callbacks.get(3)(30);assert.deepEqual(runs,[10,30]);assert.equal(next,3);
});
