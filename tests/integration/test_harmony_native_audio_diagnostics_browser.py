"""Device diagnostic paths, immutable audio packet references and correlated HTTP sends."""

from tests.support.artifacts import artifact_directory
import json,os
from pathlib import Path
from uuid import uuid4
from playwright.sync_api import sync_playwright,expect
from opendirector_local.harmony import create_host_runtime
from tests.integration.test_harmony_agent_3c_browser import application
from tests.integration.test_harmony_media_4a import fixture_bundle
from tests.integration.test_harmony_playback_4d import source
ROOT=Path(__file__).resolve().parents[2]


def test_native_audio_diagnostic_matrix_releases_media_and_preserves_project(tmp_path):
 bundle=fixture_bundle(tmp_path)
 def setup(old,pid):
  old.agent_engine.close();old.projects.close_all();old.processes.shutdown();r=create_host_runtime(old.paths.files,old.paths.cache,validation_faults=True,media_bundle=bundle);source(r);return r
 with application(tmp_path,before_start=setup) as (runtime,pid,link,wire),sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox']);page=browser.new_page();page.goto(link);expect(page.locator('#connection')).to_contain_text('已连接',timeout=30000);page.locator('a[href="/media-check"]').click();section=page.get_by_role('region',name='4D 播放与交付');section.get_by_role('button',name='读取 4C 小样',exact=True).click();expect(section.get_by_test_id('playback-check-state')).to_contain_text('原 4C 项目未改写',timeout=15000)
  before=runtime.projects.read(runtime.timeline_validation.report['projectId']);section.get_by_role('button',name='打开原声对照',exact=True).click();diag=section.get_by_role('region',name='原声路径对照');expect(section.get_by_test_id('playback-preview').locator('audio,video')).to_have_count(0);cases=[]
  for fmt in ['mp4','webm']:
   diag.get_by_label('原声对照来源',exact=True).select_option(fmt)
   ref='/api/v1/validation/media-4d/audio-reference/'+fmt
   response=page.request.get(page.url.split('/media-check')[0]+ref+'?playback='+str(uuid4()),headers={'Range':'bytes=0-99'});assert response.status==206 and len(response.body())==100
   assert response.headers['content-type'].startswith('audio/')
   for mode in ['video','audio','parallel','reference']:
    diag.get_by_label('原声对照路径',exact=True).select_option(mode)
    media=diag.locator('audio,video');expect(media).to_have_count(2 if mode=='parallel' else 1)
    for element in media.all():
     element.evaluate('e=>e.play()');page.wait_for_function('id=>document.querySelector(\'[data-element-id="\'+id+\'"]\')?.currentTime>.1',arg=element.get_attribute('data-element-id'),timeout=10000)
     assert element.evaluate('e=>e.error===null')
    cases.append(dict(format=fmt,mode=mode,loaded=True));page.evaluate('window.oldDiagnosticMedia=[...document.querySelectorAll("[aria-label=原声路径对照] audio,[aria-label=原声路径对照] video")]')
   diag.get_by_label('原声对照路径',exact=True).select_option('video');assert page.evaluate('oldDiagnosticMedia.every(e=>e.paused&&!e.getAttribute("src"))')
  section.get_by_role('button',name='关闭原声对照',exact=True).click();expect(diag).to_have_count(0)
  section.get_by_role('button',name='复制 4D 摘要',exact=True).click();field=section.get_by_label('4D 验收摘要');expect(field).to_be_visible();data=json.loads(field.input_value())
  # The diagnostic page is a frozen 0.21.0 test fixture, outside the shipped workbench.
  assert data['applicationVersion']=='0.21.0' and data['applicationVersionSource']=='bundled-media-page'
  assert data['evidence']['nativeAudioDiagnostics'] and data['mediaTransfers']['records']
  rows=data['mediaTransfers']['records'];assert any(r['source']=='audio-reference:mp4' and r['status']==206 and r['sentBytes']==100 for r in rows)
  assert all(r['error'] is None for r in rows) and before==runtime.projects.read(before['project']['id']) and not wire
  out=artifact_directory('harmony-4d-native-audio-fix');(out/'diagnostic-browser-observation.json').write_text(json.dumps(dict(passed=True,deviceExecuted=False,sourceUnchanged=True,cases=cases,transfers=data['mediaTransfers']),ensure_ascii=False,indent=2)+'\n');browser.close()
