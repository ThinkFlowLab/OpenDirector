"""Codec diagnostic UI and actual browser output playback; not device listening."""

from tests.support.artifacts import artifact_directory
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from opendirector_local.harmony import create_host_runtime
from tests.integration.test_harmony_agent_3c_browser import application
from tests.integration.test_harmony_media_4a import fixture_bundle


def test_codec_page_processes_previews_seeks_and_reload_does_not_replay(tmp_path):
    b=fixture_bundle(tmp_path)
    def setup(old,pid):
        old.projects.close_all();old.processes.shutdown()
        return create_host_runtime(old.paths.files,old.paths.cache,validation_faults=True,media_bundle=b)
    with application(tmp_path,before_start=setup) as (r,pid,link,wire),sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox']);page=browser.new_page();errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(link);expect(page.locator('#connection')).to_contain_text('已连接',timeout=30000)
        page.locator('a[href="/media-check"]').click()
        page.get_by_role('button',name='已通过的编码器专项',exact=True).click()
        section=page.get_by_role('region',name='4B 编码器专项')
        section.get_by_role('button',name='运行编码器专项',exact=True).click()
        expect(section.get_by_text('编码器专项：finished · 自动检查通过',exact=False)).to_be_visible(timeout=180000)
        fixture=r.codec_validation.read()['fixture'];assets=r.projects.read(fixture['projectId'])['assets']
        chooser=section.get_by_label('编码器专项素材',exact=True);preview=section.get_by_test_id('codec-preview')
        for name in ['edited-alpha.webp','edited-tone.mp3','edited-tone-vorbis.ogg','edited-tone-opus.ogg','edited-flash.mp4','edited-flash.webm']:
            asset=next(a for a in assets if a['name']==name);chooser.select_option(asset['id'])
            if asset['kind']=='image':
                expect(preview.locator('img')).to_be_visible();page.wait_for_function("document.querySelector('.codec-preview img')?.naturalWidth===96")
                continue
            media=preview.locator('audio,video');media.wait_for(state='attached')
            page.wait_for_function("document.querySelector('.codec-preview audio,.codec-preview video')?.readyState>=2")
            # Existing video preview starts on hover; do not toggle it back to pause.
            preview.hover(position={'x':100,'y':100})
            if media.evaluate('(el)=>el.paused'):
                preview.get_by_role('button',name='播放',exact=True).click()
            page.wait_for_function("document.querySelector('.codec-preview audio,.codec-preview video')?.currentTime>.2")
            preview.get_by_role('button',name='暂停',exact=True).click()
            preview.get_by_role('slider',name='播放进度',exact=True).fill('1')
            page.wait_for_function("Math.abs(document.querySelector('.codec-preview audio,.codec-preview video').currentTime-1)<.15")
            section.get_by_role('button',name='关闭专项预览',exact=True).click();expect(preview.locator('audio,video')).to_have_count(0)
            section.get_by_role('button',name='重新打开专项预览',exact=True).click()
        section.get_by_role('button',name='复制编码器记录',exact=True).click()
        record=json.loads(section.get_by_label('4B 编码器验收记录',exact=True).input_value())
        assert record['backend']['report']['passed'] and record['userAcceptancePending']
        assert len([x for x in record['observations'] if x['event']=='play'])>=5
        assert not [x for x in record['observations'] if x.get('error')]
        request=record['backend']['report']['requestId'];before=len(r.projects.list_projects()['projects'])
        page.reload();page.get_by_role('button',name='已通过的编码器专项',exact=True).click();expect(page.get_by_role('region',name='4B 编码器专项').get_by_label('编码器专项素材',exact=True)).to_be_visible(timeout=20000)
        assert r.codec_validation.read()['report']['requestId']==request
        assert len(r.projects.list_projects()['projects'])==before and not errors and not wire
        (artifact_directory('harmony-4b-codecs')/'browser-observation.json').write_text(json.dumps(record,ensure_ascii=False,indent=2))
        browser.close()
