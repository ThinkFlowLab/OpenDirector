"""Existing media components with formal edited artifacts and derived previews."""

from tests.support.artifacts import artifact_directory
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from opendirector_local.harmony import create_host_runtime
from tests.integration.test_harmony_agent_3c_browser import application
from tests.integration.test_harmony_media_4a import fixture_bundle


def test_formal_checks_preview_waveform_frames_copy_and_reload(tmp_path):
    b=fixture_bundle(tmp_path)
    def setup(old,pid):
        old.projects.close_all();old.processes.shutdown()
        return create_host_runtime(old.paths.files,old.paths.cache,validation_faults=True,media_bundle=b)
    with application(tmp_path,before_start=setup) as (r,pid,link,wire),sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox']);page=browser.new_page();errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(link);expect(page.locator('#connection')).to_contain_text('已连接',timeout=30000)
        page.locator('a[href="/media-check"]').click();page.get_by_role('button',name='4B 正式媒体编辑',exact=True).click();section=page.get_by_role('region',name='4B 正式媒体编辑')
        section.get_by_role('button',name='运行 4B 检查',exact=True).click()
        expect(section.get_by_test_id('edit-check-state')).to_contain_text('检查完成 · 自动检查通过',timeout=150000)
        selector=section.get_by_label('4B 对照素材',exact=True);preview=section.get_by_test_id('edit-preview')
        selector.select_option('edit-png/0');expect(preview.locator('img')).to_be_visible()
        page.wait_for_function("document.querySelector('[data-testid=edit-preview] img')?.naturalWidth===50")
        section.get_by_text('正式素材缩略图',exact=True).click();expect(section.get_by_alt_text('4B 素材缩略图')).to_be_visible()
        selector.select_option('trim-mp3/0');audio=preview.locator('audio');audio.wait_for(state='attached');preview.scroll_into_view_if_needed()
        # PreviewMedia uses the existing shared waveform client and renderer.
        expect(preview.get_by_text('波形暂不可用',exact=False)).to_have_count(0)
        page.wait_for_function("document.querySelector('[data-testid=edit-preview] .audio-waveform')?.getAttribute('data-waveform-state')==='ready'")
        preview.get_by_role('button',name='播放',exact=True).click()
        page.wait_for_function("document.querySelector('[data-testid=edit-preview] audio')?.currentTime>.2")
        preview.get_by_role('button',name='暂停',exact=True).click()
        selector.select_option('trim-mp4/0');page.wait_for_function("document.querySelector('[data-testid=edit-preview] video')?.readyState>=2")
        expect(section.get_by_alt_text('4B 实际帧预览')).to_be_visible();section.get_by_role('button',name='末帧',exact=True).click()
        page.wait_for_function("document.querySelector('img[alt=\"4B 实际帧预览\"]')?.complete&&document.querySelector('img[alt=\"4B 实际帧预览\"]')?.naturalWidth>0")
        section.get_by_role('button',name='关闭编辑预览',exact=True).click();expect(preview.locator('audio,video')).to_have_count(0)
        section.get_by_role('button',name='重新打开编辑预览',exact=True).click();expect(preview.locator('video')).to_be_visible()
        section.get_by_role('button',name='复制 4B 记录',exact=True).click();field=section.get_by_label('4B 正式编辑验收记录',exact=True);expect(field).to_be_visible()
        data=json.loads(field.input_value());assert data['backend']['report']['passed'] and len(data['backend']['report']['checks'])==27
        assert not wire and not errors,errors
        before=r.edit_validation.read()['report'];pid=before['projectId'];jobs=set(before['jobIds'])
        page.reload();page.get_by_role('button',name='4B 正式媒体编辑',exact=True).click();section=page.get_by_role('region',name='4B 正式媒体编辑');expect(section.get_by_test_id('edit-check-state')).to_contain_text('自动检查通过',timeout=20000)
        after=r.edit_validation.read()['report'];assert after['requestId']==before['requestId'] and set(after['jobIds'])==jobs and after['projectId']==pid
        page.get_by_role('button',name='已通过的编码器专项',exact=True).click();expect(page.get_by_role('region',name='4B 编码器专项')).to_be_visible()
        page.get_by_role('button',name='4B 正式媒体编辑',exact=True).click();expect(page.get_by_test_id('edit-check-state')).to_contain_text('自动检查通过')
        (artifact_directory('harmony-4b-edit')/'browser-observation.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
        browser.close()


def test_failed_result_review_button_keeps_original_webm_job(tmp_path):
    b=fixture_bundle(tmp_path)
    saved={}
    def setup(old,pid):
        old.projects.close_all();old.processes.shutdown()
        runtime=create_host_runtime(old.paths.files,old.paths.cache,validation_faults=True,media_bundle=b)
        service=runtime.edit_validation;original=service._trim;saved['trim']=original
        def old_check(label):
            value=original(label)
            if label=='webm':raise RuntimeError('controlled prior boundary check')
            return value
        service._trim=old_check
        return runtime
    with application(tmp_path,before_start=setup) as (r,pid,link,wire),sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox']);page=browser.new_page()
        page.goto(link);expect(page.locator('#connection')).to_contain_text('已连接',timeout=30000)
        page.locator('a[href="/media-check"]').click();page.get_by_role('button',name='4B 正式媒体编辑',exact=True).click();section=page.get_by_role('region',name='4B 正式媒体编辑')
        section.get_by_role('button',name='运行 4B 检查',exact=True).click()
        expect(section.get_by_test_id('edit-check-state')).to_contain_text('检查失败',timeout=120000)
        before=r.edit_validation.read()['report'];jid=before['operations']['trim-webm']['receipt']['jobIds'][0]
        r.edit_validation._trim=saved['trim']
        section.get_by_role('button',name='复核并继续原 4B 检查',exact=True).click()
        expect(section.get_by_test_id('edit-check-state')).to_contain_text('自动检查通过',timeout=120000)
        after=r.edit_validation.read()['report'];assert after['requestId']==before['requestId'] and after['projectId']==before['projectId']
        assert after['operations']['trim-webm']['receipt']['jobIds']==[jid] and after['reviewHistory']
        assert not wire
        browser.close()
