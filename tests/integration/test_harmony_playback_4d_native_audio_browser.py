"""Shared native audio signal, and recoverable slow standalone seek/start calibration."""

from tests.support.artifacts import artifact_directory
import json,os
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from opendirector_local.harmony import create_host_runtime
from tests.integration.test_harmony_agent_3c_browser import application
from tests.integration.test_harmony_media_4a import fixture_bundle
from tests.integration.test_harmony_playback_4d import source
from tests.integration.test_harmony_playback_4d_mix_browser import GAIN_PROBE,VIDEO_PROBE
ROOT=Path(__file__).resolve().parents[2]
DELAY=r'''({aid,mode})=>{
 const e=mixNodes[aid].element,time=Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype,'currentTime'),seek=Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype,'seeking'),play=e.play.bind(e);let until=0;window.slowSeeks=[];
 e.pause();time.set.call(e,Math.max(0,time.get.call(e)-.4));
 Object.defineProperty(e,'currentTime',{get(){return time.get.call(e)},set(value){slowSeeks.push(value);if(mode==='seek'||mode==='stall')until=performance.now()+250;if(mode==='stall')e.pause();time.set.call(e,value);if(mode==='stall')setTimeout(()=>play(),250)}});
 Object.defineProperty(e,'seeking',{get(){return performance.now()<until||seek.get.call(e)}});
 if(mode==='start')e.play=()=>new Promise((resolve,reject)=>setTimeout(()=>play().then(resolve,reject),250));
}'''


def test_slow_audio_rejoins_and_native_sound_uses_the_visible_video(tmp_path):
 bundle=fixture_bundle(tmp_path)
 def setup(old,pid):
  old.agent_engine.close();old.projects.close_all();old.processes.shutdown();r=create_host_runtime(old.paths.files,old.paths.cache,validation_faults=True,media_bundle=bundle);source(r);return r
 with application(tmp_path,before_start=setup) as (runtime,pid,link,wire),sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox']);context=browser.new_context();context.add_init_script(GAIN_PROBE);page=context.new_page();page.goto(link);expect(page.locator('#connection')).to_contain_text('已连接',timeout=30000);page.locator('a[href="/media-check"]').click();section=page.get_by_role('region',name='4D 播放与交付');section.get_by_role('button',name='读取 4C 小样',exact=True).click();expect(section.get_by_test_id('playback-check-state')).to_contain_text('原 4C 项目未改写',timeout=15000);url=page.url;page.close()
  report=runtime.timeline_validation.report;items={i['key']:i['assetId'] for i in report['fixture']['items']};before=runtime.projects.read(report['projectId']);observations=[]
  for track,mode in [('bgm','control'),('bgm','seek'),('bgm','start'),('voice','seek'),('voice','start'),('voice','stall'),('voice','cancel'),('mp4','signal')]:
   page=context.new_page();page.goto(url);section=page.get_by_role('region',name='4D 播放与交付');expect(section.get_by_test_id('playback-check-state')).to_contain_text('原 4C 项目未改写',timeout=15000);section.get_by_role('button',name='实时多轨编排',exact=True).click();player=section.get_by_test_id('playback-preview');player.get_by_role('slider',name='时间线监听音量',exact=True).fill('1');player.get_by_role('button',name='播放时间线',exact=True).click();page.wait_for_function('Number(document.querySelector("[aria-label=时间线播放进度]").value)/35280000>3.3',timeout=20000);page.evaluate(VIDEO_PROBE,items['mp4'])
   assert player.locator('audio[data-asset-id="'+items['mp4']+'"]').count()==0
   assert page.evaluate('aid=>mixNodes[aid].element===mixVideo',items['mp4'])
   if mode=='cancel':
    page.evaluate(DELAY,dict(aid=items[track],mode='start'));page.wait_for_timeout(50);player.get_by_role('button',name='暂停时间线',exact=True).click();held=player.get_by_role('slider',name='时间线播放进度').input_value();page.wait_for_timeout(450)
    assert player.locator('video,audio').evaluate_all('nodes=>nodes.every(e=>e.paused)')
    assert player.get_by_role('slider',name='时间线播放进度').input_value()==held
    section.get_by_role('button',name='关闭播放预览',exact=True).click();expect(player.locator('video,audio')).to_have_count(0)
    observations.append(dict(track=track,mode=mode,artificialDelayMs=250,pendingStartCancelled=True,mediaReleased=True));page.close();continue
   if mode=='signal':
    page.evaluate('''aid=>{const gain=mixNodes[aid].gain;window.nativeAnalyser=gain.context.createAnalyser();gain.connect(nativeAnalyser);window.nativeLevels=[];window.signalTimer=setInterval(()=>{const data=new Float32Array(nativeAnalyser.fftSize);nativeAnalyser.getFloatTimeDomainData(data);nativeLevels.push(Math.sqrt(data.reduce((s,v)=>s+v*v,0)/data.length))},15)}''',items['mp4']);page.wait_for_timeout(1500);peak=page.evaluate('Math.max(...nativeLevels)');assert peak>.005,peak
    player.get_by_role('button',name='时间线静音',exact=True).click();page.wait_for_timeout(100);page.evaluate('nativeLevels=[]');page.wait_for_timeout(150);assert page.evaluate('Math.max(...nativeLevels)')<.00001
    player.get_by_role('button',name='取消时间线静音',exact=True).click();page.evaluate('clearInterval(signalTimer)');result=dict(signalPeak=peak,sharedElement=True)
   else:
    page.evaluate(DELAY,dict(aid=items[track],mode=mode));page.wait_for_timeout(1800)
    expect(player).not_to_contain_text('音轨播放失败');page.wait_for_function('aid=>mixNodes[aid].gain.gain.value>.1',arg=items[track],timeout=5000)
    drift=page.evaluate('({aid,start})=>Math.abs(mixNodes[aid].element.currentTime-(Number(document.querySelector("[aria-label=时间线播放进度]").value)/35280000-start))',dict(aid=items[track],start=2 if track=='voice' else 0))
    assert drift<.07,(track,mode,drift)
    result=dict(seeks=page.evaluate('slowSeeks'),driftSeconds=drift);assert len(result['seeks'])<=3
   assert page.evaluate('mixVideoEvents')==[];assert page.evaluate('Number(document.querySelector("[aria-label=时间线播放进度]").value)/35280000-mixStart')>1.4
   observations.append(dict(track=track,mode=mode,artificialDelayMs=0 if mode in {'control','signal'} else 250,videoEvents=[],**result));page.close()
  assert before==runtime.projects.read(report['projectId']) and not wire
  out=artifact_directory('harmony-4d-native-audio-fix');out.mkdir(exist_ok=True);(out/'native-browser-observation.json').write_text(json.dumps(dict(deviceExecuted=False,passed=True,sourceUnchanged=True,cases=observations),ensure_ascii=False,indent=2)+'\n');browser.close()
