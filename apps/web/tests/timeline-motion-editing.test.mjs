import test from 'node:test';
import assert from 'node:assert/strict';
import {timelineRows,timelineTracks,projectOperation,canCut,TICKS,FRAME} from '../src/workbench/timelineEditorModel.ts';
import {motionGesture} from '../src/workbench/timelineMotionGeometry.ts';
import {rowScrollTop} from '../src/workbench/timelineTrackLayout.ts';
const fixture=()=>({data:{visualTrack:{id:'visual',clips:[]},motionTrack:{id:'motion',clips:[{id:'clip',asset:{assetId:'asset'},start:TICKS,sourceIn:FRAME,sourceOut:2*TICKS,transform:{x:10.5,y:-2.25,scale:1}}]},audioTracks:[]},sub:{cues:[]}});
test('motion source intervals project continuously without touching source identity',()=>{
  const {data,sub}=fixture(),row=timelineRows(data,sub)[0];assert.equal(row.kind,'motion');assert.equal(row.end,3*TICKS-FRAME);assert.ok(canCut(row,2*TICKS,true));
  const moved=projectOperation(data,sub,{key:'move',clipId:'clip',start:3*TICKS});assert.equal(moved.data.motionTrack.clips[0].start,3*TICKS);assert.equal(data.motionTrack.clips[0].start,TICKS);
  const trim=projectOperation(data,sub,{key:'trim',clipId:'clip',sourceIn:2*FRAME,sourceOut:TICKS,start:4*TICKS});const clipped=trim.data.motionTrack.clips[0];assert.equal(clipped.start,4*TICKS);assert.equal(clipped.sourceOut,TICKS);
  const transform=projectOperation(data,sub,{key:'transform',clipId:'clip',transform:{x:25,y:8,scale:.5}});assert.equal(transform.data.motionTrack.clips[0].transform.scale,.5);assert.deepEqual(transform.data.motionTrack.clips[0].asset,row.clip.asset);
  assert.equal(projectOperation(data,sub,{key:'remove',clipId:'clip'}).data.motionTrack.clips.length,0);
});
test('source removal includes motion but retains other sources and track identity',()=>{
  const {data,sub}=fixture();data.motionTrack.clips[0].source={nodeId:'node'};
  const removed=projectOperation(data,sub,{key:'source.remove',sourceNodeId:'node',confirmedCount:1});assert.deepEqual(removed.data.motionTrack,{id:'motion',clips:[]});
});
test('full-scene corner scaling preserves center and fractional translation',()=>{
  const initial={x:-12.5,y:2.25,scale:1},changed=motionGesture(initial,1280,720,320,180,[1,1]);
  assert.equal(changed.scale,1.5);assert.equal(changed.x+1280*changed.scale/2,initial.x+640);assert.equal(changed.y+720*changed.scale/2,initial.y+360);
  assert.deepEqual(motionGesture(initial,1280,720,1.25,-2.5),{...initial,x:-11.25,y:-.25});
});
test('selection scroll keeps the chosen row below the sticky ruler',()=>{
  assert.equal(rowScrollTop(600,644,0,220),424);assert.equal(rowScrollTop(100,144,200,220),74);
});
test('visual and manually created audio tracks remain visible while empty overlay tracks disappear',()=>{
  const {data,sub}=fixture();data.audioTracks=[{id:'empty-audio',clips:[]}];
  assert.deepEqual(timelineTracks(data,sub).map(t=>t.kind),['visual','motion','audio']);
  const removed=projectOperation(data,sub,{key:'remove',clipId:'clip'});
  assert.deepEqual(timelineTracks(removed.data,removed.sub).map(t=>t.kind),['visual','audio']);
  removed.sub.cues.push({id:'subtitle',start:0,end:FRAME,text:'字幕'});
  assert.deepEqual(timelineTracks(removed.data,removed.sub).map(t=>t.kind),['visual','audio','text']);
  assert.equal(data.motionTrack.id,removed.data.motionTrack.id);
});
