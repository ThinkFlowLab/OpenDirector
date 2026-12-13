"""Native media editors: real browser input and real local processor output."""
from playwright.sync_api import expect,sync_playwright
from ..integration.test_task_closure import TaskHost,eventually
from .test_node_toolbar import imported,toolbar
from .test_node_content import opened,png,node,command,version


def test_image_editor_discard_rotate_crop_confirm_history_and_reopen(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId']
        nid=imported(c,pid,'image',png(240,160),'source.png',600,300)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                before=c.snapshot(pid);tools=toolbar(page,nid);tools.get_by_role('button',name='裁剪旋转翻转',exact=True).click()
                editor=page.get_by_role('dialog',name='裁剪旋转翻转',exact=True);expect(editor).to_be_visible()
                expect(page.get_by_role('toolbar',name='节点工具栏')).to_have_count(0)
                selection=editor.get_by_role('group',name='裁剪区域');expect(selection).to_have_attribute('data-rectangle','0,0,240,160')
                editor.get_by_role('button',name='16:9',exact=True).click();expect(selection).to_have_attribute('data-rectangle','0,13,240,135')
                editor.get_by_role('button',name='右旋90°').click();expect(selection).to_have_attribute('data-rectangle','12,0,135,240')
                editor.get_by_role('button',name='水平翻转').click();expect(selection).to_have_attribute('data-rectangle','13,0,135,240')
                page.keyboard.press('Escape');expect(editor).to_have_count(0);assert c.snapshot(pid)==before
                tools=page.get_by_role('toolbar',name='节点工具栏');tools.get_by_role('button',name='裁剪旋转翻转').click()
                expect(selection).to_have_attribute('data-rectangle','0,0,240,160')
                # Actual crop handle dragging, then preview is abandoned outside without saving.
                handle=editor.get_by_role('slider',name='裁剪边界 se',exact=True);box=handle.bounding_box()
                page.mouse.move(box['x']+3,box['y']+3);page.mouse.down();page.mouse.move(box['x']-100,box['y']-60,steps=8);page.mouse.up()
                assert selection.get_attribute('data-rectangle')!='0,0,240,160'
                page.mouse.click(110,850);expect(editor).to_have_count(0);assert c.snapshot(pid)==before
                toolbar(page,nid).get_by_role('button',name='裁剪旋转翻转').click()
                editor.get_by_role('button',name='1:1',exact=True).click();editor.get_by_role('button',name='确认',exact=True).click()
                expect(editor).to_have_count(0,timeout=20000)
                state=eventually(lambda:c.snapshot(pid),lambda s:len(s['resultVersions'])==2)
                latest=next(v for v in state['resultVersions'] if v['id']==node(c,pid,nid)['currentResultVersionId'])
                assert latest['kind']=='edited';asset=next(a for a in state['assets'] if a['id']==latest['asset']['assetId'])
                assert (asset['metadata']['width'],asset['metadata']['height'])==(160,160)
                assert node(c,pid,nid)['presentation']['x']==600 and node(c,pid,nid)['binding']['role']=='material'
                toolbar(page,nid).get_by_role('button',name='裁剪旋转翻转').click()
                expect(selection).to_have_attribute('data-rectangle','0,0,160,160');page.keyboard.press('Escape')
                assert len(c.snapshot(pid)['jobs'])==1 and errors==[]
            finally:browser.close()
    finally:host.stop()


def test_video_trim_and_ordered_repeated_frames(tmp_path):
    import subprocess
    path=tmp_path/'clip.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=160x96:r=10:d=3','-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=3',
        '-c:v','libx264','-threads','1','-pix_fmt','yuv420p','-c:a','aac',str(path)],check=True,capture_output=True)
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid=imported(c,pid,'video',path.read_bytes(),'source.mp4',600,300)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                toolbar(page,nid).get_by_role('button',name='裁剪',exact=True).click()
                editor=page.get_by_role('dialog',name='视频裁剪',exact=True);expect(editor).to_be_visible()
                play=editor.get_by_role('button',name='播放编辑预览');expect(play).to_be_enabled(timeout=20000)
                assert editor.locator('video').evaluate('el=>el.paused')
                handle=editor.get_by_role('button',name='裁剪终点');handle.focus();handle.press('ArrowLeft')
                selected=editor.locator('.media-time-selection');expect(selected).to_have_attribute('data-end','2900000')
                handle=editor.get_by_role('button',name='裁剪起点');handle.focus();handle.press('ArrowRight')
                expect(selected).to_have_attribute('data-start','100000');assert float(editor.locator('.media-time-clock').get_attribute('data-time'))<110000
                play.click();page.wait_for_function('()=>!document.querySelector("[data-media-editor] video").paused')
                assert editor.locator('video').evaluate('el=>!el.muted&&el.volume===1')
                editor.get_by_role('button',name='暂停编辑预览').click()
                editor.get_by_role('button',name='确认',exact=True).click();expect(editor).to_have_count(0,timeout=30000)
                result=node(c,pid,nid)['currentResultVersionId'];s=c.snapshot(pid);a=next(a for a in s['assets'] if a['id']==next(r['asset']['assetId'] for r in s['resultVersions'] if r['id']==result))
                assert abs(a['metadata']['duration']['ticks']/a['metadata']['duration']['ticksPerSecond']-2.8)<.02 and a['metadata']['hasAudio']
                page.get_by_role('toolbar',name='节点工具栏').get_by_role('button',name='取帧',exact=True).click()
                editor=page.get_by_role('dialog',name='视频取帧',exact=True);expect(editor.get_by_role('button',name='确定',exact=True)).to_be_disabled()
                first=editor.get_by_role('button',name='首帧',exact=True);last=editor.get_by_role('button',name='尾帧',exact=True)
                expect(last).to_be_enabled(timeout=20000);last.click();expect(editor.locator('.media-frame-entry')).to_have_count(1)
                expect(first).to_be_enabled();first.click();expect(editor.locator('.media-frame-entry')).to_have_count(2)
                expect(first).to_be_enabled();first.click();expect(editor.locator('.media-frame-entry')).to_have_count(3)
                editor.locator('.media-frame-entry').nth(1).hover();editor.get_by_role('button',name='移除帧 2').click();expect(editor.locator('.media-frame-entry')).to_have_count(2)
                expected=editor.locator('.media-frame-entry').evaluate_all('els=>els.map(el=>Number(el.dataset.tick))');assert expected[0]>expected[1]
                for i in range(3):
                    expect(first).to_be_enabled();first.click();expect(editor.locator('.media-frame-entry')).to_have_count(3+i)
                expect(first).to_be_disabled();editor.get_by_role('button',name='确定',exact=True).click();expect(editor).to_have_count(0,timeout=30000)
                s=eventually(lambda:c.snapshot(pid),lambda s:len([n for n in s['nodes'] if n['kind']=='image'])==5)
                images=sorted([n for n in s['nodes'] if n['kind']=='image'],key=lambda n:n['presentation']['y'])
                assert [n['title'] for n in images]==['图片 1','图片 2','图片 3','图片 4','图片 5']
                assert page.get_by_test_id('canvas-node-'+nid).evaluate('el=>el.classList.contains("is-selected")')
                assert node(c,pid,nid)['currentResultVersionId']==result and errors==[]
            finally:browser.close()
    finally:host.stop()


def test_audio_waveform_range_playback_discard_and_new_history(tmp_path):
    import subprocess
    path=tmp_path/'sound.wav'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=3','-c:a','pcm_s24le',str(path)],check=True,capture_output=True)
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid=imported(c,pid,'audio',path.read_bytes(),'source.wav',600,300)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));before=c.snapshot(pid)
                toolbar(page,nid).get_by_role('button',name='裁剪',exact=True).click()
                editor=page.get_by_role('dialog',name='音频裁剪',exact=True);expect(editor).to_be_visible()
                expect(editor.locator('.media-time-track .audio-waveform')).to_have_attribute('data-waveform-state','ready')
                assert editor.locator('audio').evaluate('el=>el.paused')
                end=editor.get_by_role('button',name='裁剪终点');end.focus();end.press('ArrowLeft')
                expect(editor.locator('.media-time-selection')).to_have_attribute('data-end','2900000')
                page.keyboard.press('Escape');expect(editor).to_have_count(0);assert c.snapshot(pid)==before
                page.get_by_role('toolbar',name='节点工具栏').get_by_role('button',name='裁剪',exact=True).click()
                expect(editor.locator('.media-time-selection')).to_have_attribute('data-end','3000000')
                end=editor.get_by_role('button',name='裁剪终点');end.focus()
                for _ in range(10):end.press('ArrowLeft')
                start=editor.get_by_role('button',name='裁剪起点');start.focus()
                for _ in range(5):start.press('ArrowRight')
                expect(editor.locator('.media-time-selection')).to_have_attribute('data-start','500000')
                expect(editor.locator('.media-time-selection')).to_have_attribute('data-end','2000000')
                editor.get_by_role('button',name='播放编辑预览').click()
                assert editor.locator('audio').evaluate('el=>!el.muted&&el.volume===1')
                page.wait_for_function('()=>document.querySelector("[data-media-editor] audio").paused',timeout=5000)
                editor.get_by_role('button',name='确认',exact=True).click();expect(editor).to_have_count(0,timeout=20000)
                state=c.snapshot(pid);assert len(state['resultVersions'])==2 and len(state['nodes'])==1
                asset=next(a for a in state['assets'] if a['id']==next(v['asset']['assetId'] for v in state['resultVersions'] if v['id']==node(c,pid,nid)['currentResultVersionId']))
                assert asset['metadata']['duration']['ticks']/asset['metadata']['duration']['ticksPerSecond']==1.5 and errors==[]
            finally:browser.close()
    finally:host.stop()


def test_failed_image_edit_keeps_selection_for_retry_and_assistant_layout(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.local_media_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid=imported(c,pid,'image',png(240,160),'source.png',600,300)
        (host.directory/'fail-once').touch()
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);page.get_by_role('button',name='与 AI 对话',exact=True).click()
                toolbar(page,nid).get_by_role('button',name='裁剪旋转翻转').click()
                editor=page.get_by_role('dialog',name='裁剪旋转翻转');editor.get_by_role('button',name='1:1',exact=True).click()
                expected=editor.get_by_role('group',name='裁剪区域').get_attribute('data-rectangle')
                box=editor.locator('canvas').bounding_box();assistant=page.locator('.assistant-panel.is-open').bounding_box()
                assert box['x']+box['width']<assistant['x']
                editor.get_by_role('button',name='确认',exact=True).click()
                expect(page.locator('.notification-message').filter(has_text='可重试的本地处理失败').first).to_be_visible(timeout=20000)
                expect(editor.get_by_role('button',name='确认',exact=True)).to_be_enabled()
                expect(editor.get_by_role('group',name='裁剪区域')).to_have_attribute('data-rectangle',expected)
                editor.get_by_role('button',name='确认',exact=True).click();expect(editor).to_have_count(0,timeout=20000)
                s=c.snapshot(pid);assert len(s['resultVersions'])==2 and len(s['assets'])==2 and len(s['jobs'])==2
                assert sorted(j['status'] for j in s['jobs'])==['failed','succeeded']
            finally:browser.close()
    finally:host.stop()
