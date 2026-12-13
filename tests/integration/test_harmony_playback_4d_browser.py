"""Real shared players with transport exercises, repeat, native visibility and disposal evidence."""

from tests.support.artifacts import artifact_directory
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from opendirector_local.harmony import create_host_runtime
from tests.integration.test_harmony_agent_3c_browser import application
from tests.integration.test_harmony_media_4a import fixture_bundle
from tests.integration.test_harmony_playback_4d import source

ROOT=Path(__file__).resolve().parents[2]

def test_real_three_modes_lifecycle_repeat_and_durable_observations(tmp_path):
    bundle=fixture_bundle(tmp_path)
    def setup(old,pid):
        old.agent_engine.close();old.projects.close_all();old.processes.shutdown()
        r=create_host_runtime(old.paths.files,old.paths.cache,validation_faults=True,media_bundle=bundle);source(r);return r
    with application(tmp_path,before_start=setup) as (r,pid,link,wire),sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox']);page=browser.new_page();errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(link);expect(page.locator('#connection')).to_contain_text('已连接',timeout=30000)
        page.locator('a[href="/media-check"]').click();section=page.get_by_role('region',name='4D 播放与交付');section.get_by_role('button',name='读取 4C 小样',exact=True).click()
        expect(section.get_by_test_id('playback-check-state')).to_contain_text('原 4C 项目未改写',timeout=15000)
        before=r.projects.read(r.playback_validation.report['projectId']);preview=section.get_by_test_id('playback-preview')
        page.wait_for_function("document.querySelector('[data-testid=playback-preview] video')?.readyState>=2")
        preview.get_by_role('button',name='取消静音',exact=True).click()
        section.get_by_role('button',name='运行当前播放检查',exact=True).click()
        expect(section.get_by_role('status')).to_contain_text('媒体状态检查通过',timeout=25000)
        section.get_by_label('当前场景观看试听确认').check()
        section.get_by_role('button',name='单素材预览',exact=True).click()
        for key in ['wide','bgm','mp4']:
            section.get_by_label('4D 单素材').select_option(key)
            if key=='wide':page.wait_for_function("document.querySelector('[data-testid=playback-preview] img')?.naturalWidth>0")
            else:page.wait_for_function("document.querySelector('[data-testid=playback-preview] audio, [data-testid=playback-preview] video')?.readyState>=2")
            section.get_by_role('button',name='运行当前播放检查',exact=True).click()
            expect(section.get_by_role('button',name='运行当前播放检查',exact=True)).to_be_enabled(timeout=25000)
        section.get_by_role('button',name='实时多轨编排',exact=True).click();expect(preview.get_by_test_id('timeline-player')).to_be_visible()
        if preview.get_by_role('button',name='取消时间线静音',exact=True).count():preview.get_by_role('button',name='取消时间线静音',exact=True).click()
        section.get_by_role('button',name='运行当前播放检查',exact=True).click()
        expect(section.get_by_role('button',name='运行当前播放检查',exact=True)).to_be_enabled(timeout=35000)
        # Gain change must affect actual graph nodes, without writing the formal plan.
        preview.get_by_role('button',name='播放时间线',exact=True).click()
        section.get_by_label('4D BGM 音量',exact=True).fill('0.2');page.wait_for_timeout(1800)
        page.evaluate("window.dispatchEvent(new CustomEvent('opendirector-visibility',{detail:{hidden:true}}))")
        page.wait_for_timeout(300)
        assert preview.locator('video,audio').evaluate_all('(nodes)=>nodes.every(n=>n.paused)')
        page.evaluate("window.dispatchEvent(new CustomEvent('opendirector-visibility',{detail:{hidden:false}}))");page.wait_for_timeout(400)
        assert preview.locator('video,audio').evaluate_all('(nodes)=>nodes.every(n=>n.paused)')
        section.get_by_role('button',name='重复播放约两分钟',exact=True).click()
        expect(section.get_by_role('status')).to_contain_text('重复播放完成',timeout=180000)
        section.get_by_role('button',name='关闭播放预览',exact=True).click();expect(preview.locator('video,audio')).to_have_count(0)
        section.get_by_role('button',name='复制 4D 摘要',exact=True).click();field=section.get_by_label('4D 验收摘要');expect(field).to_be_visible()
        data=json.loads(field.input_value());evidence=data['evidence']
        assert not evidence['errors'],evidence['errors']
        assert any(e['event']=='repeat-completed' for e in evidence['repeat'])
        assert evidence['graphConnectedKeys'] and evidence['drift']['samples']>40
        assert any(e['detail'].get('contextState')=='closed' and e['detail']['sourcesRemaining']==0 for e in evidence['cleanup'])
        assert any(abs(g['gain']-.2)<.001 for g in evidence['gains'])
        page.reload();expect(page.get_by_test_id('playback-check-state')).to_contain_text('原 4C 项目未改写',timeout=15000)
        assert before==r.projects.read(before['project']['id']) and not wire and not errors,errors
        (artifact_directory('harmony-4d')/'browser-observation.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
        browser.close()


def test_stopped_probe_never_claims_render_is_still_running(tmp_path):
    bundle=fixture_bundle(tmp_path)
    def setup(old,pid):
        old.agent_engine.close();old.projects.close_all();old.processes.shutdown()
        return create_host_runtime(old.paths.files,old.paths.cache,validation_faults=True,media_bundle=bundle)
    with application(tmp_path,before_start=setup) as (r,pid,link,wire),sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox']);page=browser.new_page()
        page.goto(link);expect(page.locator('#connection')).to_contain_text('已连接',timeout=30000)
        page.locator('a[href="/media-check"]').click();section=page.get_by_role('region',name='4D 播放与交付')
        section.get_by_role('button',name='准备退出检查',exact=True).click()
        expect(section.get_by_test_id('playback-work-state')).to_contain_text('可退出',timeout=20000)
        section.get_by_role('button',name='停止退出检查',exact=True).click()
        expect(section.get_by_test_id('playback-work-state')).to_contain_text('stopped',timeout=15000)
        expect(section.get_by_test_id('playback-work-state')).not_to_contain_text('可退出')
        assert not r.timeline_validation.report and not wire
        browser.close()
