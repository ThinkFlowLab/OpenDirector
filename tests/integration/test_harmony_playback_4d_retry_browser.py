"""Actual media failures at the first video cut, explicit retry, and durable snapshots."""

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


def test_failed_video_cut_reports_actual_element_and_retries_without_rendering(tmp_path):
    bundle=fixture_bundle(tmp_path)
    def setup(old,pid):
        old.agent_engine.close();old.projects.close_all();old.processes.shutdown()
        runtime=create_host_runtime(old.paths.files,old.paths.cache,validation_faults=True,media_bundle=bundle)
        source(runtime);return runtime
    with application(tmp_path,before_start=setup) as (runtime,pid,link,wire),sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox'])
        context=browser.new_context();page=context.new_page();page.goto(link)
        expect(page.locator('#connection')).to_contain_text('已连接',timeout=30000)
        page.locator('a[href="/media-check"]').click();section=page.get_by_role('region',name='4D 播放与交付')
        section.get_by_role('button',name='读取 4C 小样',exact=True).click()
        expect(section.get_by_test_id('playback-check-state')).to_contain_text('原 4C 项目未改写',timeout=15000)
        source_report=runtime.timeline_validation.report;aid=next(i['assetId'] for i in source_report['fixture']['items'] if i['key']=='mp4')
        before=runtime.projects.read(source_report['projectId']);url=page.url;page.close();observations=[];page_errors=[]
        for kind in ['invalid-media','source-clock','audio-graph','persistent-media']:
            page=context.new_page();page.on('pageerror',lambda error:page_errors.append(str(error)))
            requests=[]
            if kind in {'invalid-media','persistent-media'}:
                def invalid(route):
                    requests.append(route.request.url)
                    route.fulfill(status=200,content_type='video/mp4',body=b'controlled invalid media; original asset untouched')
                pattern=f'**/assets/{aid}/content*';page.route(pattern,invalid)
            elif kind=='source-clock':
                def clock_failure(route):
                    requests.append(route.request.url)
                    route.fulfill(status=503,content_type='application/json',body='{"code":"HOST_RECOVERING"}')
                pattern=f'**/assets/{aid}/video-frames';page.route(pattern,clock_failure)
            else:
                page.add_init_script('''(()=>{const make=AudioContext.prototype.createMediaElementSource;window.rejectNativeAudio=true;AudioContext.prototype.createMediaElementSource=function(element){if(window.rejectNativeAudio&&element instanceof HTMLVideoElement)throw new DOMException('controlled native-audio graph failure','NotSupportedError');return make.call(this,element)}})()''')
            page.goto(url);section=page.get_by_role('region',name='4D 播放与交付')
            expect(section.get_by_test_id('playback-check-state')).to_contain_text('原 4C 项目未改写',timeout=15000)
            previous_failures=len(runtime.playback_validation.read()['evidence']['failureSnapshots'])
            section.get_by_role('button',name='实时多轨编排',exact=True).click();player=section.get_by_test_id('playback-preview')
            if player.get_by_role('button',name='取消时间线静音',exact=True).count():player.get_by_role('button',name='取消时间线静音',exact=True).click()
            player.get_by_role('button',name='播放时间线',exact=True).click()
            alert=player.get_by_role('note').first if kind=='audio-graph' else player.get_by_role('alert')
            expect(alert).to_contain_text('音轨播放失败' if kind=='audio-graph' else '预览已停止',timeout=20000)
            if kind=='audio-graph':
                expect(player.get_by_role('button',name='暂停时间线',exact=True)).to_be_visible()
            else:
                expect(section.get_by_role('status')).to_contain_text('停止',timeout=10000)
                held=player.get_by_role('slider',name='时间线播放进度').input_value();assert 2.9<float(held)/35280000<3.3
                page.wait_for_timeout(500);assert player.get_by_role('slider',name='时间线播放进度').input_value()==held
            page.evaluate('window.previousVideo=document.querySelector(".timeline-player video")')
            section.get_by_role('button',name='复制 4D 摘要',exact=True).click()
            field=section.get_by_label('4D 验收摘要');expect(field).to_be_visible();first=json.loads(field.input_value())
            snapshot=first['evidence']['failureSnapshots'][-1]['detail']
            assert len(first['evidence']['failureSnapshots'])>previous_failures
            assert snapshot['triggerKey'].startswith('video:')
            failed=next(m for m in snapshot['media'] if m['key']==snapshot['triggerKey'])
            assert (kind=='audio-graph' or failed['assetId']==aid) and failed['sourceUrl'].split('?')[0].endswith('/content')
            assert failed['kind']=='video'
            assert failed['graphError'] if kind=='audio-graph' else failed['mediaError']['message']
            if kind=='source-clock':assert failed['clockHttpStatus']==503 and failed['stage']=='source-clock-error'
            elif kind=='audio-graph':assert failed['audioPath']=='shared-video' and failed['mediaError'] is None
            else:
                assert failed['mediaError']['code']==4 and first['evidence']['mediaIssues']
                event=next(e for e in runtime.playback_validation.report['events'] if e['kind']=='media' and e['detail']['event']=='error' and e['detail'].get('assetId')==aid)
                assert event['detail']['kind'] in {'video','audio'}
            if kind in {'invalid-media','source-clock'}:page.unroute(pattern)
            if kind=='audio-graph':page.evaluate('window.rejectNativeAudio=false')
            if kind=='invalid-media':player.get_by_role('button',name='播放时间线',exact=True).click()
            elif kind=='audio-graph':
                for _ in range(player.get_by_role('button',name='重新准备此音轨',exact=True).count()):player.get_by_role('button',name='重新准备此音轨',exact=True).first.click()
            else:alert.get_by_role('button',name='重新加载并继续播放',exact=True).click()
            if kind=='persistent-media':
                expect(alert).to_be_visible();page.wait_for_timeout(800)
                assert player.get_by_role('button',name='播放时间线',exact=True).is_visible()
                count=len(requests);page.wait_for_timeout(1200);assert len(requests)==count
            else:
                expect(alert).to_have_count(0)
                page.wait_for_function('Number(document.querySelector(".timeline-player input[aria-label=时间线播放进度]").value)/35280000>3.7',timeout=20000)
                player.get_by_role('button',name='暂停时间线',exact=True).click()
            assert page.evaluate('window.previousVideo'+('===' if kind=='audio-graph' else '!==')+'document.querySelector(".timeline-player video")')
            previous_copy=field.input_value();section.get_by_role('button',name='复制 4D 摘要',exact=True).click()
            expect(field).not_to_have_value(previous_copy);data=json.loads(field.input_value())
            assert data['evidence']['retryEvents'] and data['evidence']['failureSnapshots']
            assert data['report']['sourceUnchanged']
            observations.append(dict(case=kind,beforeRetry=first['evidence']['failureSnapshots'][-1],afterRetry=data['evidence']['retryEvents'][-2:],permanent=kind=='persistent-media'))
            page.close()
        assert not page_errors and not wire,page_errors
        assert before==runtime.projects.read(source_report['projectId'])
        out=artifact_directory('harmony-4d-native-audio-fix');out.mkdir(exist_ok=True)
        (out/'retry-browser-observation.json').write_text(json.dumps(dict(scope='development-controlled-failure-retry',deviceExecuted=False,passed=True,sourceUnchanged=True,cases=observations),ensure_ascii=False,indent=2)+'\n')
        browser.close()
