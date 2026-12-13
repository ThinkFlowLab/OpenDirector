import test from 'node:test';
import assert from 'node:assert/strict';
import {timelineTransportIdentity,automateTimelineGain,AUDIO_JOIN} from '../src/workbench/timelineAudioPlayback.ts';
const plan={motion:[],fingerprint:'formal-v1',duration:100,output:{width:1280,height:720},visual:[{clipId:'v',kind:'video',assetId:'movie',start:0,end:100,sourceIn:0,sourceOut:100,available:true}],audio:[{clipId:'a',assetId:'bed',start:0,end:100,sourceIn:0,sourceOut:100,available:true,native:false,volume:.3,muted:false}],subtitles:[]};
test('formal mix edits keep transport identity while source and timing edits reset it',()=>{
 const mix=structuredClone(plan);mix.fingerprint='formal-v2';mix.audio[0].muted=true;mix.audio[0].volume=0;assert.equal(timelineTransportIdentity(mix),timelineTransportIdentity(plan));
 for(const update of [p=>p.audio[0].assetId='replacement',p=>p.audio[0].start=3,p=>p.visual[0].sourceIn=5,p=>p.duration=200,p=>p.audio[0].available=false,p=>p.visual[0].color='#ffffff',p=>p.subtitles.push({clipId:'caption',text:'new',start:0,end:50})]){const changed=structuredClone(plan);update(changed);assert.notEqual(timelineTransportIdentity(changed),timelineTransportIdentity(plan))}
});
test('gain transitions ramp once rather than restart on every playback frame',()=>{
 const calls=[],param={value:.3,cancelScheduledValues:t=>calls.push(['cancel',t]),setValueAtTime:(v,t)=>calls.push(['set',v,t]),linearRampToValueAtTime:(v,t)=>calls.push(['ramp',v,t])};
 let previous=automateTimelineGain(param,1,0,.3);assert.deepEqual(calls,[['cancel',1],['set',.3,1],['ramp',0,1+AUDIO_JOIN.fadeSeconds]]);
 automateTimelineGain(param,1.01,0,previous);assert.equal(calls.length,3);automateTimelineGain(param,2,.6,previous);assert.equal(calls.at(-1)[0],'ramp');
});
