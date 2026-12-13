"""Real video continuity and graph gains across warm, cold and failed sound changes."""

from tests.support.artifacts import artifact_directory
import json,os
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from opendirector_local.harmony import create_host_runtime
from tests.integration.test_harmony_agent_3c_browser import application
from tests.integration.test_harmony_media_4a import fixture_bundle
from tests.integration.test_harmony_playback_4d import source
ROOT=Path(__file__).resolve().parents[2]
GAIN_PROBE='''(()=>{window.mixNodes={};const make=AudioContext.prototype.createMediaElementSource;AudioContext.prototype.createMediaElementSource=function(element){const source=make.call(this,element),connect=source.connect.bind(source);source.connect=function(target,...args){if(target instanceof GainNode)mixNodes[element.dataset.assetId]={element,gain:target};return connect(target,...args)};return source}})()'''
VIDEO_PROBE='''movie=>{window.mixVideo=document.querySelector('video[data-asset-id="'+movie+'"]');window.mixVideoEvents=[];for(const name of ['pause','seeking','error'])mixVideo.addEventListener(name,()=>mixVideoEvents.push({event:name,time:mixVideo.currentTime,at:performance.now()}));window.mixStart=Number(document.querySelector('[aria-label=时间线播放进度]').value)/35280000}'''


def test_hot_mix_cold_join_and_failed_sound_never_pause_the_running_video(tmp_path):
 bundle=fixture_bundle(tmp_path)
 def setup(old,pid):
  old.agent_engine.close();old.projects.close_all();old.processes.shutdown();runtime=create_host_runtime(old.paths.files,old.paths.cache,validation_faults=True,media_bundle=bundle);source(runtime);return runtime
 with application(tmp_path,before_start=setup) as (runtime,pid,link,wire),sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox']);context=browser.new_context();page=context.new_page();page.goto(link)
  expect(page.locator('#connection')).to_contain_text('已连接',timeout=30000);page.locator('a[href="/media-check"]').click();section=page.get_by_role('region',name='4D 播放与交付');section.get_by_role('button',name='读取 4C 小样',exact=True).click();expect(section.get_by_test_id('playback-check-state')).to_contain_text('原 4C 项目未改写',timeout=15000)
  url=page.url;page.close();report=runtime.timeline_validation.report;items={i['key']:i['assetId'] for i in report['fixture']['items']};before=runtime.projects.read(report['projectId']);observations=[]
  for case,track in [('warm','both'),('cold','bgm'),('cold','voice'),('failed','bgm'),('unalignable','voice')]:
   page=context.new_page();page.add_init_script(GAIN_PROBE);held=[];released=[False];pattern=f'**/assets/{items.get(track,items["bgm"])}/content*'
   def hold(route):
    if released[0]:route.continue_()
    else:held.append(route)
   if case in {'cold','failed'}:page.route(pattern,hold)
   page.goto(url);section=page.get_by_role('region',name='4D 播放与交付');expect(section.get_by_test_id('playback-check-state')).to_contain_text('原 4C 项目未改写',timeout=15000);section.get_by_role('button',name='实时多轨编排',exact=True).click();player=section.get_by_test_id('playback-preview')
   label=lambda t:'4D BGM ' if t=='bgm' else '4D 旁白'
   if case in {'cold','failed'}:section.get_by_label(label(track)+'静音',exact=True).check()
   if player.get_by_role('button',name='取消时间线静音',exact=True).count():player.get_by_role('button',name='取消时间线静音',exact=True).click()
   player.get_by_role('button',name='播放时间线',exact=True).click();page.wait_for_function('Number(document.querySelector("[aria-label=时间线播放进度]").value)/35280000>3.3',timeout=20000);page.evaluate(VIDEO_PROBE,items['mp4'])
   identities=page.evaluate('()=>Object.fromEntries(Object.entries(mixNodes).map(([id,row])=>{row.element.__mixRetained=true;return[id,true]}))')
   if case=='warm':
    for _ in range(2):
     for t in ['bgm','voice']:
      aid=items[t];section.get_by_label(label(t)+'静音',exact=True).check();page.wait_for_function('(aid)=>mixNodes[aid].gain.gain.value<.00001',arg=aid)
      assert player.locator(f'audio[data-asset-id="{aid}"]').evaluate('e=>e.__mixRetained&&!e.paused')
      section.get_by_label(label(t)+'静音',exact=True).uncheck();page.wait_for_function('(aid)=>mixNodes[aid].gain.gain.value>.1',arg=aid)
      section.get_by_label(label(t)+'音量',exact=True).fill('0');page.wait_for_function('(aid)=>mixNodes[aid].gain.gain.value<.00001',arg=aid)
      section.get_by_label(label(t)+'音量',exact=True).fill('0.2');page.wait_for_function('(aid)=>Math.abs(mixNodes[aid].gain.gain.value-.2)<.001',arg=aid)
    assert page.evaluate('()=>Object.values(mixNodes).every(r=>r.element.__mixRetained)')
   elif case=='unalignable':
    aid=items[track];page.evaluate('''aid=>{const e=mixNodes[aid].element,d=Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype,'currentTime');window.joinSeekCount=0;Object.defineProperty(e,'currentTime',{get:()=>0,set:value=>{joinSeekCount++;d.set.call(e,value)}})}''',aid)
    expect(player).to_contain_text('声音未能与当前画面对齐',timeout=10000)
    count=page.evaluate('joinSeekCount');assert count==3
    page.wait_for_timeout(400);assert page.evaluate('joinSeekCount')==count
    player.get_by_role('button',name='重新准备此音轨',exact=True).click();page.wait_for_function('(aid)=>mixNodes[aid]?.gain.gain.value>.1',arg=aid,timeout=10000)
    expect(player).not_to_contain_text('音轨播放失败')
   else:
    assert held;aid=items[track]
    if case=='failed':
     for route in list(held):route.fulfill(status=200,content_type='audio/wav',body=b'controlled invalid wave')
     held.clear()
    section.get_by_label(label(track)+'静音',exact=True).uncheck();page.wait_for_timeout(700)
    expect(player).not_to_contain_text('正在加载预览')
    assert page.evaluate('Number(document.querySelector("[aria-label=时间线播放进度]").value)/35280000-mixStart')>.55
    if case=='cold':
     expect(player).to_contain_text('正在准备声音');released[0]=True
     for route in list(held):route.continue_()
     page.unroute(pattern)
    else:
     expect(player).to_contain_text('音轨播放失败');page.unroute(pattern);player.get_by_role('button',name='重新准备此音轨',exact=True).click()
    page.wait_for_function('(aid)=>mixNodes[aid]?.gain.gain.value>.1',arg=aid,timeout=12000)
    if case=='cold':assert page.evaluate('(aid)=>mixNodes[aid].element.__mixRetained',aid)
    else:expect(player).not_to_contain_text('音轨播放失败')
   assert page.evaluate('mixVideo===document.querySelector(\'video[data-asset-id="'+items['mp4']+'"]\')')
   events=page.evaluate('mixVideoEvents');assert not events,(case,track,events)
   expect(player.get_by_role('button',name='暂停时间线',exact=True)).to_be_visible()
   observations.append(dict(case=case,track=track,videoEvents=events,sourceUnchanged=True,gains=page.evaluate('()=>Object.fromEntries(Object.entries(mixNodes).map(([k,r])=>[k,r.gain.gain.value]))')))
   player.get_by_role('button',name='暂停时间线',exact=True).click();section.get_by_role('button',name='关闭播放预览',exact=True).click();expect(player.locator('audio,video')).to_have_count(0);page.close()
  assert before==runtime.projects.read(report['projectId']) and not wire
  data=runtime.playback_validation.read();assert any(e['detail']['event']=='audio-track-error' for e in data['evidence']['failureSnapshots']);assert any(e['detail']['event']=='audio-retry-requested' for e in data['evidence']['retryEvents'])
  out=artifact_directory('harmony-4d-mix-fix');(out/'mix-browser-observation.json').write_text(json.dumps(dict(scope='development-live-mixing-and-audio-isolation',deviceExecuted=False,passed=True,sourceUnchanged=True,cases=observations),ensure_ascii=False,indent=2)+'\n');browser.close()
