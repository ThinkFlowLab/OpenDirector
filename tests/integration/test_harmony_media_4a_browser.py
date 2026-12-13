"""Existing React players on real Chromium; not a Harmony device listening test."""

from tests.support.artifacts import artifact_directory
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from opendirector_local.harmony import create_host_runtime
from opendirector_backend.modules.timeline import fonts
from tests.integration.test_harmony_agent_3c_browser import application
from tests.integration.test_harmony_media_4a import fixture_bundle


def test_real_player_graph_range_seek_reopen_and_independent_volume(tmp_path,monkeypatch):
    b=fixture_bundle(tmp_path);monkeypatch.setenv('OPENDIRECTOR_SUBTITLE_FONT',str(b/'fonts/NotoSansCJKsc-Regular.otf'));fonts.font_file.cache_clear()
    def setup(old,pid):
        old.projects.close_all();old.processes.shutdown()
        return create_host_runtime(old.paths.files,old.paths.cache,validation_faults=True,media_bundle=b)
    try:
        with application(tmp_path,before_start=setup) as (r,pid,link,wire),sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox']);page=browser.new_page();errors=[];responses=[]
            page.on('pageerror',lambda e:errors.append(str(e)));page.on('response',lambda r:responses.append((r.url,r.status)))
            page.goto(link);expect(page.locator('#connection')).to_contain_text('已连接',timeout=30000)
            page.locator('a[href="/media-check"]').click()
            page.get_by_role('button',name='已通过的 4A 播放',exact=True).click()
            try:expect(page.get_by_role('button',name='准备／读取受控素材')).to_be_visible()
            except AssertionError:
                print('PAGE_DIAGNOSTIC',page.url,errors,page.locator('body').inner_text(),responses[-8:]);raise
            page.get_by_role('button',name='准备／读取受控素材').click();expect(page.get_by_test_id('timeline-player')).to_be_visible(timeout=30000)
            # Unmute through a genuine gesture; context and graph must actually exist.
            page.get_by_role('button',name='取消时间线静音',exact=True).click()
            page.get_by_role('button',name='播放时间线',exact=True).click()
            page.wait_for_function("document.querySelector('.timeline-current-time')?.textContent.startsWith('00:03')",timeout=20000)
            page.get_by_role('button',name='暂停时间线',exact=True).click()
            expect(page.get_by_text('已观察到音频图连接：2',exact=False)).to_be_visible()
            page.get_by_label('BGM 音量',exact=True).fill('0.2')
            page.get_by_label('旁白静音',exact=True).check()
            page.get_by_role('button',name='播放时间线',exact=True).click();page.wait_for_timeout(900)
            page.get_by_role('button',name='暂停时间线',exact=True).click()
            page.get_by_role('button',name='复制验收记录').click();record=json.loads(page.get_by_label('4A 验收记录').input_value())
            assert len(record['graphSeen'])==2 and not record['graphErrors']
            samples=[x['value'] for x in record['samples'] if isinstance(x['value'],dict) and x['value'].get('event')=='sample']
            assert any(v['contextState']=='running' and len([m for m in v['media'] if m['graphConnected']])==2 for v in samples)
            # Muted voice stays connected at zero gain so unmute cannot reset transport.
            assert any(sorted(round(m['gain'],3) for m in v['media'] if m['graphConnected'] and m['gain'] is not None)==[0,.2] for v in samples)
            page.get_by_role('slider',name='时间线播放进度').fill(str(7*35280000))
            expect(page.locator('.timeline-current-time')).to_have_text('00:07.00',timeout=10000)
            page.wait_for_function("Array.from(document.querySelectorAll('.timeline-screen video')).some(v=>getComputedStyle(v).visibility==='visible'&&Math.abs(v.currentTime-1)<.1&&!v.seeking)",timeout=10000)
            page.get_by_role('button',name='关闭预览',exact=True).click();expect(page.get_by_test_id('timeline-player')).to_have_count(0)
            page.get_by_role('button',name='重新打开预览',exact=True).click();expect(page.get_by_test_id('timeline-player')).to_be_visible()
            page.get_by_role('button',name='单素材预览',exact=True).click();expect(page.locator('.single video')).to_be_visible()
            f=r.media_validation.fixture();first=f['items'][0];url=f"/api/v1/projects/{f['projectId']}/assets/{first['assetId']}/content"
            response=page.request.get(page.url.split('/media-check')[0]+url,headers={'Range':'bytes=0-99'});assert response.status==206 and len(response.body())==100
            assert not wire and not errors,errors
            (artifact_directory('harmony-4a')/'browser-observation.json').write_text(json.dumps(record,ensure_ascii=False))
            browser.close()
    finally:fonts.font_file.cache_clear()
