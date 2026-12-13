import test from 'node:test';
import assert from 'node:assert/strict';
import {timelineRows,projectOperation,snapTick,canCut,audioTrackName,timelineWaveformRange,TICKS,FRAME} from '../src/workbench/timelineEditorModel.ts';
const image={id:'i',kind:'image',durationFrames:90};
const video={id:'v',kind:'video',sourceIn:TICKS,sourceOut:3*TICKS};
const audio={id:'a',sourceIn:0,sourceOut:TICKS,start:2*TICKS};
const data={motionTrack:{id:'motion',clips:[]},visualTrack:{id:'visual',clips:[image,video]},audioTracks:[{id:'one',clips:[audio]},{id:'two',clips:[]}]},sub={cues:[{id:'s',start:0,end:TICKS,text:'字幕'}]};
test('waveform intervals follow source bounds across independent asset and timeline tick rates',()=>{
 for(const [ticks,ticksPerSecond] of [[10000,1000],[441000,44100],[10,1]]){
  const asset={metadata:{duration:{ticks,ticksPerSecond}}};
  assert.deepEqual(timelineWaveformRange(asset,2*TICKS,5*TICKS),{start:.2,end:.5});
  assert.deepEqual(timelineWaveformRange(asset,0,10*TICKS),{start:0,end:1});
  assert.deepEqual(timelineWaveformRange(asset,-TICKS,11*TICKS),{start:0,end:1});
 }
 assert.equal(timelineWaveformRange({metadata:{duration:{ticks:0,ticksPerSecond:1000}}},0,TICKS),undefined);
 assert.equal(timelineWaveformRange({metadata:{}},0,TICKS),undefined);
});
test('cut states reject image/subtitle split and exact shared boundaries',()=>{
 const rows=timelineRows(data,sub),i=rows[0],v=rows[1];
 assert.equal(canCut(i,TICKS,true),false);assert.equal(canCut(i,TICKS),true);
 assert.equal(canCut(v,3*TICKS,true),false);assert.equal(canCut(v,4*TICKS,true),true);assert.equal(canCut(v,5*TICKS,true),false);
});
test('snap uses screen distance and output quantum',()=>{
 assert.equal(snapTick(1.1*TICKS,[TICKS],50,true),TICKS);
 assert.notEqual(snapTick(1.1*TICKS,[TICKS],180,true),TICKS);
 assert.equal(snapTick(1.1*TICKS,[TICKS],50,false),1.1*TICKS);
});
test('local completed gesture ripples visual only, cross track keeps explicit audio time',()=>{
 const result=projectOperation(data,sub,{key:'duration',clipId:'i',duration:TICKS});
 assert.equal(timelineRows(result.data,result.sub)[1].start,TICKS);
 assert.equal(result.data.audioTracks[0].clips[0].start,2*TICKS);
 assert.equal(data.visualTrack.clips[0].durationFrames,90);
 const moved=projectOperation(data,sub,{key:'move',clipId:'a',trackId:'two',start:2*TICKS});
 assert.equal(moved.data.audioTracks[0].clips.length,0);assert.equal(moved.data.audioTracks[1].clips[0].start,2*TICKS);
});
test('deleting the last clip removes its track while preserving manually empty tracks and identities',()=>{
 const before=structuredClone(data),removed=projectOperation(data,sub,{key:'remove',clipId:'a'});
 assert.deepEqual(removed.data.audioTracks.map(t=>[t.id,t.name]),[['two','音频1']]);
 assert.deepEqual(data,before);
 const moved=projectOperation(data,sub,{key:'move',clipId:'a',trackId:'two',start:TICKS});
 assert.equal(moved.data.audioTracks.length,2);assert.equal(moved.data.audioTracks[0].clips.length,0);
 const deleted=projectOperation(moved.data,moved.sub,{key:'remove',clipId:'a'});
 assert.deepEqual(deleted.data.audioTracks.map(t=>[t.id,t.name]),[['one','音频1']]);
});
test('batch source removal cleans only newly empty tracks and renumbers controls by position',()=>{
 const a={...audio,source:{nodeId:'source'}},b={...audio,id:'b',start:4*TICKS,source:{nodeId:'other'}};
 const d={...data,audioTracks:[{id:'one',name:'音频1',clips:[a]},{id:'two',name:'音频2',clips:[{...a,id:'a2'},b],muted:true,volume:.4},{id:'empty',name:'音频3',clips:[]}]};
 const result=projectOperation(d,sub,{key:'source.remove',sourceNodeId:'source',confirmedCount:2});
 assert.deepEqual(result.data.audioTracks.map(t=>[t.id,t.name]),[['two','音频1'],['empty','音频2']]);
 assert.deepEqual(result.data.audioTracks[0].clips,[b]);assert.equal(result.data.audioTracks[0].volume,.4);assert.equal(result.data.audioTracks[0].muted,true);
 const reordered=projectOperation(result.data,sub,{key:'track.reorder',trackId:'empty',index:0});
 assert.deepEqual(reordered.data.audioTracks.map(t=>[t.id,t.name]),[['empty','音频1'],['two','音频2']]);
 const removed=projectOperation(reordered.data,sub,{key:'track.remove',trackId:'empty'});
 assert.deepEqual(removed.data.audioTracks.map(t=>[t.id,t.name]),[['two','音频1']]);
 assert.equal(audioTrackName(2),'音频3');
});
