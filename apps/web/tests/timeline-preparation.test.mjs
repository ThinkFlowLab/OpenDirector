import test from 'node:test';
import assert from 'node:assert/strict';
import {TimelinePlaybackIndex,PREVIEW_BUDGET} from '../src/workbench/timelinePlaybackIndex.ts';
import {TimelineImageCache} from '../src/workbench/timelineImageCache.ts';
import {timelineAt,TICKS} from '../src/workbench/timelinePlayback.ts';

test('indexed lookup handles long overlapping audio and avoids scanning a long preceding timeline',()=>{
 let reads=0;const visual=Array.from({length:10000},(_,i)=>({clipId:`v${i}`,get start(){reads++;return i*TICKS},end:(i+1)*TICKS,kind:'image',assetId:`i${i%20}`,available:true}));
 const audio=[{clipId:'bed',start:0,end:10000*TICKS,available:true,muted:false,volume:1},...Array.from({length:10000},(_,i)=>({clipId:`a${i}`,get start(){reads++;return i*TICKS},end:(i+.5)*TICKS,available:true,muted:false,volume:1}))];
 const plan={duration:10000*TICKS,motion:[],visual,audio,subtitles:[{start:9990*TICKS,end:10000*TICKS,text:'尾部字幕',available:true}]};
 const index=new TimelinePlaybackIndex(plan);reads=0;const result=index.at(8000.25*TICKS);assert.equal(result.visual.clipId,'v8000');assert.deepEqual(result.audio.map(a=>a.clipId),['bed','a8000']);assert.ok(reads<150,reads);
 for(const tick of [0,5.75*TICKS,9990.4*TICKS,10000*TICKS])assert.deepEqual(index.at(tick),timelineAt(plan,tick));
 assert.equal(index.boundary(8000.2*TICKS,9000*TICKS),8001*TICKS);
 const window=index.window(8000.25*TICKS,result.visual);assert.ok(window.pictures.length<=2);assert.ok(window.images.length<=12);assert.ok(window.audio.length<=8);
});

test('contiguous video and native sound share a stream, discontinuous source cuts are prepared separately',()=>{
 const v=(id,start,end,sourceIn,sourceOut)=>({clipId:id,start:start*TICKS,end:end*TICKS,sourceIn:sourceIn*TICKS,sourceOut:sourceOut*TICKS,kind:'video',assetId:'movie',available:true});
 const visual=[v('a',0,1,.5,1.5),v('b',1,2,1.5,2.5),v('c',2,3,.2,1.2)];
 const audio=visual.map(v=>({...v,volume:1,muted:false,native:true}));const index=new TimelinePlaybackIndex({duration:3*TICKS,motion:[],visual,audio,subtitles:[]});
 assert.equal(index.videoFor(visual[0]),index.videoFor(visual[1]));assert.notEqual(index.videoFor(visual[1]).key,index.videoFor(visual[2]).key);
 assert.equal(index.audioMediaKey(audio[0]),index.videoFor(visual[0]).key);assert.equal(index.audioMediaKey(audio[1]),index.videoFor(visual[1]).key);assert.ok(index.hasNativeAudio(index.videoFor(visual[0]).key));
 assert.equal(index.audioKey(audio[0]),index.audioKey(audio[1]));assert.notEqual(index.audioKey(audio[1]),index.audioKey(audio[2]));
 const window=index.window(0,visual[0]);assert.equal(window.videos.length,2);assert.equal(window.audio.length,2);assert.equal(window.audio[0].sourceIn,.5*TICKS);
 assert.equal(PREVIEW_BUDGET.lookAhead,6*TICKS);
});

test('decoded image cache bounds concurrent work and decoded bytes, drops old windows and disposes pending work',async()=>{
 const previous=globalThis.Image,created=[];
 globalThis.Image=class {naturalWidth=1000;naturalHeight=1000;onload=null;onerror=null;constructor(){created.push(this)}removeAttribute(){this.src=''}decode(){return Promise.resolve()}};
 try{
  const cache=new TimelineImageCache(id=>id,8_000_000,12);cache.setWindow(['a','b','c','d','e'],['a']);assert.equal(cache.stats().pending,2);
  for(let i=0;i<created.length;i++){created[i].onload?.();await Promise.resolve();await Promise.resolve();await Promise.resolve()}
  assert.ok(cache.stats().bytes<=8_000_000);assert.ok(cache.stats().pending<=2);
  cache.setWindow(['z'],['z']);assert.equal(cache.stats().entries,1);assert.equal(cache.stats().pending,1);cache.dispose();assert.deepEqual(cache.stats(),{entries:0,pending:0,bytes:0});assert.ok(created.every(i=>i.onload===null));
 }finally{globalThis.Image=previous}
});

test('muted and zero-gain tracks retain bounded preparation slots and scheduling',()=>{
 const rows=[{clipId:'bgm',assetId:'bed',start:0,end:12*TICKS,available:true,muted:true,volume:.3,native:false},{clipId:'voice',assetId:'voice',start:2*TICKS,end:8*TICKS,available:true,muted:false,volume:0,native:false}];
 const index=new TimelinePlaybackIndex({duration:12*TICKS,motion:[],visual:[],audio:rows,subtitles:[]});
 assert.deepEqual(index.at(4*TICKS).audio,[]);assert.deepEqual(index.scheduledAudio(4*TICKS).map(r=>r.clipId),['bgm','voice']);
 assert.equal(index.window(4*TICKS,null).audio.length,2);assert.equal(index.scheduledAudio(9*TICKS).length,1);
 const crowded=new TimelinePlaybackIndex({duration:12*TICKS,motion:[],visual:[],subtitles:[],audio:Array.from({length:20},(_,i)=>({...rows[0],clipId:'c'+i}))});assert.equal(crowded.window(0,null).audio.length,8);
});
