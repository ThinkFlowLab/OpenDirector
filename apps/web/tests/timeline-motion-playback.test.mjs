import test from 'node:test';
import assert from 'node:assert/strict';
import {TimelinePlaybackIndex} from '../src/workbench/timelinePlaybackIndex.ts';
import {timelineAt,playbackBoundary,TICKS,FRAME} from '../src/workbench/timelinePlayback.ts';
import {motionPlacement} from '../src/workbench/timelineMotionGeometry.ts';
const motion=(n,start,end,assetId='asset'+n)=>({clipId:'c'+n,assetId,fingerprint:'fixed'+n,start,end,sourceIn:2*TICKS,sourceOut:2*TICKS+end-start,width:320,height:180,transform:{x:-.5,y:2.5,scale:.501},available:true});
test('motion is end-exclusive, has gaps and contributes scheduling boundaries',()=>{
  const plan={duration:8*TICKS,visual:[],motion:[motion(0,TICKS,3*TICKS),motion(1,4*TICKS,5*TICKS)],audio:[],subtitles:[]};
  const index=new TimelinePlaybackIndex(plan);
  assert.equal(index.at(0).motion,null);assert.equal(index.at(TICKS).motion.clipId,'c0');assert.equal(index.at(3*TICKS).motion,null);
  assert.equal(timelineAt(plan,5*TICKS).motion,null);assert.equal(index.boundary(0,8*TICKS),TICKS);assert.equal(index.boundary(TICKS,8*TICKS),3*TICKS);
  assert.equal(playbackBoundary(plan,3*TICKS,8*TICKS),4*TICKS);
});
test('motion drawing preparation keeps at most two source identities',()=>{
  const plan={duration:100*TICKS,visual:[],audio:[],subtitles:[],motion:Array.from({length:100},(_,n)=>motion(n,n*TICKS,n*TICKS+FRAME))};
  const index=new TimelinePlaybackIndex(plan);assert.equal(index.window(0,null).motions.length,2);assert.equal(index.window(50*TICKS,null).motions[0].assetId,'asset50');
});
test('nearest-pixel placement preserves logical decimals and rounds negative ties upward',()=>{
  assert.deepEqual(motionPlacement(320,180,{x:-.5,y:2.5,scale:.501}),{x:0,y:3,width:160,height:90});
});
