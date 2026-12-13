"""Real browser over formal render artifacts; reload and polling do not restart work."""

from tests.support.artifacts import artifact_directory
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from opendirector_local.harmony import create_host_runtime
from tests.integration.test_harmony_agent_3c_browser import application
from tests.integration.test_harmony_media_4a import fixture_bundle


def test_formal_timeline_page_renders_plays_and_reloads_without_replay(tmp_path):
    bundle=fixture_bundle(tmp_path)
    def setup(old,pid):
        old.agent_engine.close();old.projects.close_all();old.processes.shutdown()
        return create_host_runtime(old.paths.files,old.paths.cache,validation_faults=True,media_bundle=bundle)
    with application(tmp_path,before_start=setup) as (r,pid,link,wire),sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox']);page=browser.new_page();errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(link);expect(page.locator('#connection')).to_contain_text('已连接',timeout=30000)
        page.locator('a[href="/media-check"]').click();page.get_by_role('button',name='4C 时间线合成',exact=True).click();section=page.get_by_role('region',name='4C 时间线合成')
        section.get_by_role('button',name='运行 4C 检查',exact=True).click()
        expect(section.get_by_test_id('timeline-check-state')).to_contain_text('检查完成 · 自动检查通过',timeout=180000)
        preview=section.get_by_test_id('timeline-composition-preview')
        page.wait_for_function("document.querySelector('[data-testid=timeline-composition-preview] video')?.readyState>=2")
        preview.scroll_into_view_if_needed();preview.hover();page.wait_for_timeout(250)
        # Shared PreviewMedia starts video on hover; avoid toggling that playback off.
        if preview.locator('video').evaluate('(v)=>v.paused'):preview.get_by_role('button',name='播放',exact=True).click()
        page.wait_for_function("document.querySelector('[data-testid=timeline-composition-preview] video')?.currentTime>2.2")
        # A polling response must not replace the media element or reset playback.
        page.wait_for_timeout(2200)
        assert preview.locator('video').evaluate('(v)=>v.currentTime')>3
        preview.get_by_role('button',name='暂停',exact=True).click()
        section.get_by_role('button',name='实时多轨编排',exact=True).click()
        expect(preview.locator('.timeline-screen')).to_be_visible()
        section.get_by_role('button',name='关闭合成预览',exact=True).click();expect(preview.locator('video,audio')).to_have_count(0)
        section.get_by_role('button',name='重新打开合成预览',exact=True).click();expect(preview.locator('.timeline-screen')).to_be_visible()
        section.get_by_role('button',name='正式导出成片',exact=True).click()
        section.get_by_role('button',name='复制 4C 摘要',exact=True).click();field=section.get_by_label('4C 验收摘要',exact=True);expect(field).to_be_visible()
        data=json.loads(field.input_value());assert data['report']['passed'] and len(data['report']['checks'])==16 and len(data['jobs'])==7
        before=r.timeline_validation.read()['report'];identities=before['jobIds'];page.reload();page.get_by_role('button',name='4C 时间线合成',exact=True).click()
        expect(page.get_by_test_id('timeline-check-state')).to_contain_text('自动检查通过',timeout=20000)
        after=r.timeline_validation.read()['report'];assert after['requestId']==before['requestId'] and after['projectId']==before['projectId'] and after['jobIds']==identities
        page.get_by_role('button',name='4B 正式媒体编辑',exact=True).click();expect(page.get_by_role('region',name='4B 正式媒体编辑')).to_be_visible()
        page.get_by_role('button',name='4C 时间线合成',exact=True).click();expect(page.get_by_test_id('timeline-check-state')).to_contain_text('自动检查通过')
        assert not wire and not errors,errors
        (artifact_directory('harmony-4c')/'browser-observation.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
        browser.close()
