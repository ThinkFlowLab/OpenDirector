"""Selected source interval previews and persisted clip gain are independent of monitoring."""
from playwright.sync_api import sync_playwright,expect
from ..integration.test_task_closure import TaskHost,eventually
from .test_node_content import opened
from .test_timeline_editor import read,edit
from .test_timeline_editor_refresh import setup
from .test_timeline_editor_six import editor
from .test_timeline_ui import text_source
from .test_timeline_playback import TICKS


def test_details_preview_trim_bounds_coordination_and_cleanup(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid,_=setup(c,pid,tmp_path)
        text=text_source(c,pid);edit(c,pid,nid,{'key':'add','sourceNodeId':text})
        audio_id=read(c,pid,nid)['document']['data']['audioTracks'][0]['clips'][0]['id'];edit(c,pid,nid,{'key':'trim','clipId':audio_id,'sourceIn':TICKS//5,'sourceOut':4*TICKS//5});before=c.snapshot(pid)
        with sync_playwright() as pw:
            b=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(b);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));e=editor(page,nid)
                clips=e.locator('.timeline-edit-track.is-visual .timeline-edit-clip');clips.first.click()
                image=e.locator('.timeline-clip-preview>img');expect(image).to_be_visible();assert image.evaluate('i=>i.naturalWidth>0')
                main=e.get_by_test_id('timeline-player');main.evaluate('el=>el.dataset.retained="yes"')
                clips.nth(1).click();preview=e.get_by_label('片段预览',exact=True);video=preview.locator('video')
                expect(preview).to_have_attribute('data-ready','true');assert video.evaluate('v=>v.paused&&Math.abs(v.currentTime-.5)<.05')
                assert video.evaluate('v=>v.getBoundingClientRect().height<=v.parentElement.getBoundingClientRect().height+1')
                monitor=preview.get_by_role('slider',name='片段试听音量',exact=True);expect(monitor).to_be_hidden()
                sound=preview.get_by_role('button',name='片段试听静音',exact=True);sound.hover();expect(monitor).to_be_visible();expect(monitor).to_have_attribute('aria-orientation','vertical')
                box=monitor.bounding_box();button_box=sound.bounding_box();assert box['height']>box['width']*3 and box['y']+box['height']<=button_box['y']
                # The native vertical range increases upward; dragging outside keeps pointer capture.
                page.mouse.move(box['x']+box['width']/2,box['y']+box['height']-5);page.mouse.down();page.mouse.move(box['x']+box['width']/2,box['y']+5,steps=8);page.mouse.up();assert float(monitor.input_value())>.85
                e.locator('.timeline-detail-heading strong').click();expect(monitor).to_be_hidden();sound.focus();expect(monitor).to_be_visible();sound.press('Tab');expect(monitor).to_be_focused();monitor.press('Home');expect(monitor).to_have_value('0');monitor.press('End');expect(monitor).to_have_value('1')
                e.locator('.timeline-detail-heading strong').click();expect(monitor).to_be_hidden()
                assert e.locator('.timeline-clip-inspector').evaluate('el=>el.scrollHeight<=el.clientHeight+1')
                pixels=video.evaluate('v=>{let c=document.createElement("canvas");c.width=c.height=1;let x=c.getContext("2d");x.drawImage(v,0,0,1,1);return [...x.getImageData(0,0,1,1).data]}');assert pixels[1]>50 and pixels[2]>50
                e.get_by_role('button',name='播放时间线',exact=True).click();page.wait_for_timeout(120)
                preview.get_by_role('button',name='播放片段',exact=True).click();expect(e.get_by_role('button',name='播放时间线',exact=True)).to_be_visible()
                page.wait_for_function('()=>{const v=document.querySelector(".timeline-clip-preview video");return v&&!v.paused&&v.currentTime>.6}')
                page.wait_for_function('()=>{const v=document.querySelector(".timeline-clip-preview video");return v&&v.paused&&v.currentTime>=1.45}')
                assert video.evaluate('v=>v.currentTime')<1.6
                expect(preview.get_by_role('slider',name='片段播放进度')).to_have_value('1')
                preview.get_by_role('button',name='播放片段',exact=True).click();page.wait_for_function('()=>{const v=document.querySelector(".timeline-clip-preview video");return v&&!v.paused&&v.currentTime<1}')
                e.get_by_role('button',name='播放时间线',exact=True).click();assert video.evaluate('v=>v.paused')
                e.get_by_role('button',name='暂停时间线',exact=True).click();preview.get_by_role('slider',name='片段播放进度').fill('0.4');assert abs(video.evaluate('v=>v.currentTime')-.9)<.05
                preview.get_by_role('button',name='播放片段',exact=True).click();video.evaluate('v=>window.retiredClip=v')
                clips.nth(2).click();expect(preview).to_have_attribute('data-ready','true');assert page.evaluate('()=>retiredClip.paused');assert abs(video.evaluate('v=>v.currentTime')-1.5)<.05
                e.get_by_role('button',name='返回素材区').click();expect(preview).to_have_count(0);expect(main).to_have_attribute('data-retained','yes')
                audio=e.locator('.timeline-edit-track.is-audio .timeline-edit-clip');audio.click();preview=e.get_by_label('片段预览',exact=True)
                expect(preview.locator('.audio-waveform')).to_be_visible();expect(preview).to_have_attribute('data-ready','true');assert preview.locator('audio').evaluate('v=>v.paused&&Math.abs(v.currentTime-.2)<.01');assert abs(float(preview.get_by_role('slider',name='片段播放进度').get_attribute('max'))-.6)<1e-6
                sound=preview.get_by_role('button',name='片段试听静音',exact=True);sound.hover();monitor=preview.get_by_role('slider',name='片段试听音量',exact=True);expect(monitor).to_be_visible()
                assert monitor.bounding_box()['y']>=preview.bounding_box()['y']
                assert e.locator('.timeline-clip-inspector').evaluate('el=>el.scrollHeight<=el.clientHeight+1')
                preview.get_by_role('button',name='播放片段',exact=True).click();preview.locator('audio').evaluate('v=>window.retiredAudio=v')
                e.get_by_role('button',name='返回素材区').click();assert page.evaluate('()=>retiredAudio.paused')
                e.locator('.timeline-edit-track.is-text .timeline-edit-clip').click();expect(e.get_by_role('textbox',name='字幕正文')).to_be_visible();expect(e.get_by_label('片段预览',exact=True)).to_have_count(0)
                page.keyboard.press('Escape');expect(e).to_have_count(0);assert not errors,errors
            finally:b.close()
        assert c.snapshot(pid)==before
    finally:host.stop()


def test_preview_failure_narrow_layout_and_paused_idle(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid,aid=setup(c,pid,tmp_path);before=c.snapshot(pid)
        with sync_playwright() as pw:
            b=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(b);page.set_viewport_size({'width':1100,'height':520});e=editor(page,nid)
                def fail(route):route.abort('failed')
                page.route(f'**/assets/{aid}/content',fail)
                e.locator('.timeline-edit-track.is-visual .timeline-edit-clip').nth(1).click();preview=e.get_by_label('片段预览',exact=True)
                expect(preview.locator('.timeline-clip-preview-unavailable')).to_be_visible();expect(preview.get_by_role('button',name='播放片段',exact=True)).to_be_disabled()
                e.get_by_role('button',name='返回素材区').click();page.unroute(f'**/assets/{aid}/content',fail)
                e.locator('.timeline-edit-track.is-visual .timeline-edit-clip').nth(1).click();expect(preview).to_have_attribute('data-ready','true')
                # Sidebar scrolls its properties, never its pinned return entry.
                panel=e.locator('.timeline-clip-inspector');assert panel.evaluate('el=>el.scrollHeight>el.clientHeight')
                gain=e.get_by_role('slider',name='片段音量',exact=True);gain.scroll_into_view_if_needed();expect(e.get_by_role('button',name='返回素材区')).to_be_in_viewport()
                assert preview.locator('button').evaluate_all('els=>els.every(e=>getComputedStyle(e).borderWidth==="0px")')
                assert gain.evaluate('e=>getComputedStyle(e).backgroundImage.includes("rgb(238, 238, 238)")')
                panel.evaluate('el=>el.scrollTop=0');page.wait_for_timeout(600)
                page.evaluate('()=>{window.idleFrames=0;window.savedRAF=window.requestAnimationFrame;window.requestAnimationFrame=f=>{idleFrames++;return savedRAF(f)}}');page.wait_for_timeout(500)
                assert page.evaluate('()=>idleFrames')==0
                page.evaluate('()=>window.requestAnimationFrame=savedRAF')
                e.get_by_role('button',name='关闭时间线编辑器').click();expect(e).to_have_count(0)
            finally:b.close()
        assert c.snapshot(pid)==before
    finally:host.stop()


def test_clip_volume_live_gain_single_commit_monitor_and_retry(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid,_=setup(c,pid,tmp_path)
        data=read(c,pid,nid)['document']['data'];clip_id=data['visualTrack']['clips'][1]['id']
        edit(c,pid,nid,{'key':'volume','trackId':data['visualTrack']['id'],'volume':1.5,'muted':False})
        with sync_playwright() as pw:
            b=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=b.new_page(viewport={'width':1600,'height':1000})
                page.add_init_script('''(()=>{const source=AudioContext.prototype.createMediaElementSource,gain=AudioContext.prototype.createGain;AudioContext.prototype.createMediaElementSource=function(v){this.previewMedia=v;return source.call(this,v)};AudioContext.prototype.createGain=function(){const g=gain.call(this);if(this.previewMedia)this.previewMedia.previewGain=g;return g}})()''')
                from opendirector_connection.discovery import discover,request_json
                page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url']);expect(page.locator('.project-sync-status')).to_have_text('已同步')
                choice=page.get_by_role('region',name='选择创作起点',exact=True)
                if choice.count():choice.get_by_role('button',name='从画布开始').click()
                e=editor(page,nid)
                e.locator('.timeline-edit-track.is-visual .timeline-edit-clip').nth(1).click();preview=e.get_by_label('片段预览',exact=True);expect(preview).to_have_attribute('data-ready','true')
                gain=e.get_by_role('slider',name='片段音量',exact=True);expect(gain).to_have_attribute('max','4');expect(e.get_by_role('spinbutton',name='片段音量')).to_have_count(0)
                preview.get_by_role('button',name='播放片段',exact=True).click();page.wait_for_function('()=>!!document.querySelector(".timeline-clip-preview video").previewGain')
                before=read(c,pid,nid);gain.fill('2.5');expect(e.get_by_label('片段音量百分比')).to_have_text('250%');expect(preview).to_have_attribute('data-gain','3.75')
                assert read(c,pid,nid)['document']==before['document'];assert preview.locator('video').evaluate('v=>v.previewGain.gain.value')==3.75
                gain.dispatch_event('pointerup');gain.dispatch_event('blur')
                def clip(q):return next(x for x in q['document']['data']['visualTrack']['clips'] if x['id']==clip_id)
                saved=eventually(lambda:read(c,pid,nid),lambda q:clip(q)['volume']==2.5);assert saved['document']['revision']==before['document']['revision']+1
                preview.get_by_role('button',name='片段试听静音',exact=True).hover();preview.get_by_role('slider',name='片段试听音量',exact=True).fill('0.4');assert abs(preview.locator('video').evaluate('v=>v.previewGain.gain.value')-1.5)<.001
                preview.get_by_role('button',name='片段试听静音',exact=True).click();assert preview.locator('video').evaluate('v=>v.previewGain.gain.value')==0
                assert read(c,pid,nid)['document']==saved['document'];preview.get_by_role('button',name='取消片段试听静音',exact=True).click()
                e.get_by_role('button',name='片段静音',exact=True).click();eventually(lambda:read(c,pid,nid),lambda q:clip(q)['muted'] is True);assert preview.locator('video').evaluate('v=>v.previewGain.gain.value')==0
                e.get_by_role('button',name='取消片段静音',exact=True).click();eventually(lambda:read(c,pid,nid),lambda q:clip(q)['muted'] is False)
                # A completed keyboard adjustment saves once; monitor changes never enter history.
                gain.focus();gain.press('Home');eventually(lambda:read(c,pid,nid),lambda q:clip(q)['volume']==0);gain.press('End');eventually(lambda:read(c,pid,nid),lambda q:clip(q)['volume']==4)
                def fail(route):route.abort('failed')
                page.route('**/api/v1/commands',fail);gain.fill('1.5');gain.dispatch_event('pointerup');expect(e.get_by_role('button',name='重试保存')).to_be_visible(timeout=15000);expect(gain).to_have_value('1.5')
                page.unroute('**/api/v1/commands',fail);e.get_by_role('button',name='重试保存').click();eventually(lambda:read(c,pid,nid),lambda q:clip(q)['volume']==1.5)
                e.get_by_role('button',name='关闭时间线编辑器').click();expect(e).to_have_count(0);e=editor(page,nid);e.locator('.timeline-edit-track.is-visual .timeline-edit-clip').nth(1).click();expect(e.get_by_role('slider',name='片段音量',exact=True)).to_have_value('1.5')
            finally:b.close()
    finally:host.stop()
