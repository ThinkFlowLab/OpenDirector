"""Real audio completion on the shared UI and both production compositions."""
from io import BytesIO
import os
import subprocess
import wave

import pytest
from playwright.sync_api import BrowserType,expect,sync_playwright

from tests.integration.test_harmony_media_5d_browser import production_entry,details,layout
from tests.e2e import test_local_media_edit as media
from tests.e2e.test_node_content import opened
from tests.e2e.test_node_search import search,row as search_row,preview as search_preview,upload
from tests.e2e.test_asset_browser import open_library,enter,row as library_row
from tests.e2e.test_node_toolbar import imported
from tests.e2e.test_timeline_editor import edit,read
from tests.e2e.test_timeline_editor_six import editor
from tests.e2e.test_timeline_editor_refresh import setup
from tests.e2e.test_timeline_playback import TICKS


@pytest.fixture(params=['desktop','harmony'])
def composition(request):
    if request.param=='harmony':request.getfixturevalue('production_entry')
    return request.param


def launch(pw):
    options={'executable_path':os.environ['CHROMIUM_PATH'],'chromium_sandbox':False} if os.environ.get('CHROMIUM_PATH') else {'channel':'chromium','chromium_sandbox':True}
    return pw.chromium.launch(**options)


def audio_bytes():
    body=BytesIO()
    with wave.open(body,'wb') as f:
        f.setparams((1,2,16000,0,'NONE','not compressed'));f.writeframes(b'\0\0'*32000)
    return body.getvalue()


def complete_preview(root):
    root.hover();audio=root.locator('audio')
    expect(root.locator('.audio-waveform')).to_have_attribute('data-waveform-state','ready')
    audio.evaluate('a=>{a.completed=0;a.addEventListener("ended",()=>a.completed++);a.identity="retained"}')
    root.get_by_role('slider',name='音量',exact=True).fill('0.35')
    root.get_by_role('slider',name='播放进度',exact=True).fill('1.65')
    expect(audio).to_have_js_property('seeking',False)
    root.get_by_role('button',name='播放',exact=True).click()
    expect(audio).to_have_js_property('completed',1)
    expect(audio).to_have_js_property('paused',True)
    expect(audio).to_have_js_property('currentTime',0)
    expect(root.locator('.audio-waveform')).to_have_attribute('data-progress','0')
    expect(root.get_by_role('slider',name='播放进度',exact=True)).to_have_value('0')
    expect(root.locator('.playback-time')).to_have_text('0:00 / 0:02')
    expect(audio).to_have_js_property('volume',0.35)
    expect(audio).to_have_js_property('identity','retained')
    # A second full playback needs no reload or extra click and never loops.
    root.get_by_role('button',name='播放',exact=True).click()
    expect(audio).to_have_js_property('completed',2)
    expect(audio).to_have_js_property('currentTime',0)
    expect(audio).to_have_js_property('paused',True)


def test_audio_completion_canvas_search_library_history_and_details(composition,tmp_path):
    host=media.TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId']
        nid=imported(c,pid,'audio',audio_bytes(),'preview.wav',500,250)
        upload(c,pid,nid,'audio','second.wav',audio_bytes())
        before=c.snapshot(pid);asset=before['assets'][0]['id']
        with sync_playwright() as pw:
            b=launch(pw)
            try:
                page=opened(b);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                card=page.get_by_test_id('canvas-node-'+nid);root=card.locator('.preview-media')
                root.hover();slider=root.get_by_role('slider',name='播放进度',exact=True)
                slider.fill('0.5');root.get_by_role('button',name='播放',exact=True).click()
                expect(root.locator('audio')).to_have_js_property('paused',False)
                root.get_by_role('button',name='暂停',exact=True).click()
                held=root.locator('audio').evaluate('a=>a.currentTime')
                page.mouse.move(1400,850);page.wait_for_timeout(150)
                assert held>=0.5 and abs(root.locator('audio').evaluate('a=>a.currentTime')-held)<.03
                complete_preview(root)
                search(page);search_row(page,nid).hover();complete_preview(search_preview(page))
                page.keyboard.press('Escape')
                open_library(page);enter(page,before['project']['name']);complete_preview(library_row(page,asset))
                page.keyboard.press('Escape')
                card.locator('.node-history-trigger').click();history=page.get_by_role('dialog',name='节点历史版本')
                complete_preview(history.locator('.history-thumbnail').first)
                history.get_by_role('button',name='查看版本 1 详情',exact=True).click()
                complete_preview(history.locator('.result-media'))
                page.keyboard.press('Escape');assert not errors,errors
            finally:b.close()
        assert c.snapshot(pid)==before
    finally:host.stop()


def test_audio_clip_completion_returns_to_trim_start_but_paused_seek_is_retained(composition,tmp_path):
    host=media.TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid,_=setup(c,pid,tmp_path)
        clip=read(c,pid,nid)['document']['data']['audioTracks'][0]['clips'][0]
        edit(c,pid,nid,{'key':'trim','clipId':clip['id'],'sourceIn':TICKS//5,'sourceOut':4*TICKS//5})
        before=c.snapshot(pid)
        with sync_playwright() as pw:
            b=launch(pw)
            try:
                page=opened(b);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));e=editor(page,nid)
                e.locator('.timeline-edit-track.is-audio .timeline-edit-clip').click()
                preview=e.get_by_label('片段预览',exact=True);a=preview.locator('audio');progress=preview.get_by_role('slider',name='片段播放进度')
                expect(preview).to_have_attribute('data-ready','true')
                # Seeking to the right edge while paused must not rewind.
                progress.fill('0.6');expect(a).to_have_js_property('seeking',False)
                assert a.evaluate('a=>a.paused&&a.currentTime>.79')
                progress.fill('0.15');preview.get_by_role('button',name='播放片段',exact=True).click()
                expect(preview).to_have_attribute('data-playing','true')
                preview.get_by_role('button',name='暂停片段',exact=True).click()
                held=a.evaluate('a=>a.currentTime');page.wait_for_timeout(100)
                assert held>.3 and abs(a.evaluate('a=>a.currentTime')-held)<.03
                for _ in range(2):
                    preview.get_by_role('button',name='播放片段',exact=True).click()
                    expect(preview).to_have_attribute('data-playing','true')
                    expect(progress).to_have_value('0')
                    expect(a).to_have_js_property('currentTime',0.2)
                    expect(a).to_have_js_property('paused',True)
                    expect(preview.locator('.audio-waveform')).to_have_attribute('data-progress','0')
                # A full-file end follows the same rule, not just the early interval boundary.
                e.get_by_role('button',name='关闭时间线编辑器').click()
                assert c.snapshot(pid)==before
                edit(c,pid,nid,{'key':'trim','clipId':clip['id'],'sourceIn':0,'sourceOut':TICKS})
                expected=c.snapshot(pid);e=editor(page,nid);e.locator('.timeline-edit-track.is-audio .timeline-edit-clip').click()
                preview=e.get_by_label('片段预览',exact=True);expect(preview).to_have_attribute('data-ready','true')
                preview.get_by_role('button',name='播放片段',exact=True).click();expect(preview).to_have_attribute('data-playing','true')
                expect(preview.get_by_role('slider',name='片段播放进度')).to_have_value('0')
                expect(preview.locator('audio')).to_have_js_property('currentTime',0)
                expect(preview.locator('audio')).to_have_js_property('paused',True)
                assert not errors,errors
            finally:b.close()
        assert c.snapshot(pid)==expected
    finally:host.stop()


def test_video_completion_retains_last_frame(composition,tmp_path):
    movie=tmp_path/'video.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=teal:s=160x90:r=25:d=1',
                    '-c:v','libx264','-threads','1','-pix_fmt','yuv420p','-movflags','+faststart',str(movie)],check=True,capture_output=True)
    host=media.TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId']
        nid=imported(c,pid,'video',movie.read_bytes(),'video.mp4',500,250);before=c.snapshot(pid)
        with sync_playwright() as pw:
            b=launch(pw)
            try:
                page=opened(b);root=page.get_by_test_id('canvas-node-'+nid).locator('.preview-media');root.hover()
                video=root.locator('video');expect(video).to_have_js_property('ended',True)
                expect(video).to_have_js_property('paused',True)
                assert video.evaluate('v=>v.currentTime>=v.duration-.05')
                assert float(root.get_by_role('slider',name='播放进度',exact=True).input_value())>=.95
            finally:b.close()
        assert c.snapshot(pid)==before
    finally:host.stop()


@pytest.mark.parametrize('scenario',[
    details.test_details_preview_trim_bounds_coordination_and_cleanup,
    layout.test_sources_counts_lazy_media_and_mutual_playback,
    media.test_audio_waveform_range_playback_discard_and_new_history,
],ids=lambda f:f.__name__)
def test_existing_editing_and_timeline_workflows(composition,tmp_path,monkeypatch,scenario):
    if os.environ.get('CHROMIUM_PATH'):
        original=BrowserType.launch
        def explicit_browser(self,**kwargs):
            kwargs.pop('channel',None);kwargs.update(executable_path=os.environ['CHROMIUM_PATH'],chromium_sandbox=False)
            return original(self,**kwargs)
        monkeypatch.setattr(BrowserType,'launch',explicit_browser)
    scenario(tmp_path)
