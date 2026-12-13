import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
import {resolve} from 'node:path';
const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:resolve(import.meta.dirname,'../src/notifications/store.ts'),formats:['es']}}});
const output=(Array.isArray(result)?result[0]:result).output.find(c=>c.type==='chunk');
const {NotificationCenter,notificationDuration}=await import('data:text/javascript;base64,'+Buffer.from(output.code).toString('base64'));

test('messages use 2–4 second durations and queued items get slots only after an exit finishes',()=>{
  assert.equal(notificationDuration('已删除。'),2000);assert.equal(notificationDuration('长'.repeat(80)),4000);
  assert.equal(notificationDuration('字'.repeat(35)),2800);
  const center=new NotificationCenter();const ids=Array.from({length:5},(_,i)=>center.notify({message:`消息 ${i}`}));
  assert.deepEqual(center.getState().map(i=>i.phase),['visible','visible','visible','queued','queued']);
  center.dismiss(ids[1]);assert.equal(center.getState()[3].phase,'queued');
  center.remove(ids[1]);assert.equal(center.getState().find(i=>i.id===ids[3]).phase,'visible');
  assert.equal(center.getState().find(i=>i.id===ids[4]).phase,'queued');
});
test('operation feedback deduplicates and action updates do not restart a message lifetime',()=>{
  const center=new NotificationCenter();
  const id=center.notify({key:'operation:one',message:'已保存。'});
  center.notify({key:'operation:one',message:'已保存。',actions:[{label:'查看',run:()=>{}}]});
  assert.equal(center.getState().length,1);assert.equal(center.getState()[0].timerVersion,0);
  center.notify({key:'operation:one',message:'已保存新内容。'});assert.equal(center.getState()[0].timerVersion,1);
  assert.deepEqual(center.getState()[0].actions,[]);
  center.dismiss(id);center.notify({key:'operation:one',message:'已保存新内容。'});
  assert.equal(center.getState()[0].phase,'visible');assert.equal(center.getState()[0].timerVersion,2);
});
test('an explicit notice duration stays within 2–4 seconds and identical updates keep its timer',()=>{
  const center=new NotificationCenter();
  center.notify({key:'autoplay',message:'请点击播放。',durationMs:3000});
  assert.equal(center.getState()[0].duration,3000);
  center.notify({key:'autoplay',message:'请点击播放。',durationMs:3000});
  assert.equal(center.getState()[0].timerVersion,0);
  center.notify({key:'autoplay',message:'请点击播放。',actions:[{label:'查看',run:()=>{}}]});
  assert.equal(center.getState()[0].duration,3000);assert.equal(center.getState()[0].timerVersion,0);
  center.notify({key:'autoplay',message:'请点击播放。',durationMs:100});
  assert.equal(center.getState()[0].duration,2000);assert.equal(center.getState()[0].timerVersion,1);
  center.notify({key:'autoplay',message:'请点击播放。',durationMs:9000});
  assert.equal(center.getState()[0].duration,4000);
  center.notify({message:'普通提示',durationMs:NaN});
  assert.equal(center.getState()[1].duration,notificationDuration('普通提示'));
});
test('recovery notifications get priority and project changes discard old queued and late feedback',()=>{
  const center=new NotificationCenter();center.setProject('a');
  for(let i=0;i<3;i++)center.notify({message:'普通消息',projectId:'a'});
  const pending=center.notify({key:'pending',message:'待核对',persistent:true});
  const retiring=center.getState().find(i=>i.phase==='exiting');assert.ok(retiring);
  center.remove(retiring.id);assert.equal(center.getState().find(i=>i.id===pending).phase,'visible');
  center.notify({message:'排队消息',projectId:'a'});
  center.setProject('b');assert.deepEqual(center.getState().map(i=>i.id),[pending]);
  assert.equal(center.notify({message:'迟到的旧工程消息',projectId:'a'}),null);
  assert.equal(center.getState().length,1);
});
test('confirmations remain reachable ahead of a full recovery queue without discarding recovery actions',()=>{
  const center=new NotificationCenter();
  const recovery=Array.from({length:3},(_,index)=>center.notify({key:`recovery:${index}`,message:`待核对 ${index}`,persistent:true}));
  const confirmation={id:'model-delete',title:'删除模型配置',onCancel:()=>{}};
  const id=center.notify({key:'delete',message:'删除模型？',confirmation});
  const notice=()=>center.getState().find(item=>item.id===id);
  assert.equal(notice().phase,'visible');assert.equal(notice().persistent,true);
  assert.equal(center.getState().filter(item=>item.phase==='visible').length,3);
  assert.ok(recovery.every(identity=>center.getState().some(item=>item.id===identity)));
  center.notify({key:'delete',message:'删除模型？',confirmation:{...confirmation,busy:true},actions:[{label:'删除',disabled:true,run:()=>{}}]});
  assert.equal(notice().timerVersion,0);assert.equal(center.getState().filter(item=>item.confirmation).length,1);
  center.dismiss(id);center.remove(id);
  assert.deepEqual(center.getState().map(item=>item.phase),['visible','visible','visible']);
});

test('complete multiline and long errors stay available until dismissed',()=>{
  const center=new NotificationCenter(),message='第一行 <parameter>\n'+'完整错误'.repeat(100)+'\n最后一行';
  const id=center.notify({level:'error',message});
  assert.equal(center.getState()[0].message,message);assert.equal(center.getState()[0].persistent,true);
  center.dismiss(id);assert.equal(center.getState()[0].phase,'exiting');center.remove(id);
  center.notify({level:'error',message:'短错误'});assert.equal(center.getState()[0].persistent,false);
});
