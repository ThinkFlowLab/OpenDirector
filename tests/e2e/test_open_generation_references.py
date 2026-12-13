"""Cross-kind body drops, mentions, model rejection and confirmed material conversion."""
import subprocess
import wave
from playwright.sync_api import expect,sync_playwright
from ..integration.test_task_closure import TaskHost,envelope,query,eventually
from ..integration.test_image_generation_transport import configure
from .test_canvas_references import create,begin,center
from .test_generation_panel import open_panel,configuration
from .test_node_content import opened,settle,upload,png


def test_cross_kind_references_keep_model_preflight_and_upload_confirmation(tmp_path):
    movie=tmp_path/'input.mp4';sound=tmp_path/'input.wav'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=teal:s=320x240:r=1:d=1',
        '-c:v','libx264','-threads','1','-pix_fmt','yuv420p',str(movie)],check=True,capture_output=True,timeout=15)
    with wave.open(str(sound),'wb') as out:
        out.setparams((1,2,16000,0,'NONE','not compressed'));out.writeframes(b'\0\0'*16000)
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];configure(client)
        target=create(client,pid,'image',650,100);video=create(client,pid,'video',100,100)
        audio=create(client,pid,'audio',100,600);downstream=create(client,pid,'text',1150,600)
        base=query(client,pid,'generation.get',nodeId=downstream)
        assert client.submit(envelope(pid,'reference.add',{'sourceNodeId':target,'targetNodeId':downstream,'role':'reference'},base['expectedVersions']))['outcome']=='applied'
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                upload(page,page.get_by_test_id('canvas-node-'+video),str(movie));settle(page)
                expect(page.get_by_test_id('canvas-node-'+video).locator('video')).to_have_count(1)
                upload(page,page.get_by_test_id('canvas-node-'+audio),str(sound));settle(page)
                expect(page.get_by_test_id('canvas-node-'+audio).locator('audio')).to_have_count(1)
                begin(page,video,'out')
                page.mouse.move(*center(page.get_by_test_id('canvas-node-'+target).locator('.node-content')),steps=12)
                page.mouse.up()
                expect(page.locator('[data-reference-id]')).to_have_count(2)
                panel,editor=open_panel(page,target)
                expect(panel.locator('.prompt-reference')).to_have_count(1)
                expect(panel).to_have_attribute('data-status','saved')
                editor.fill('请参考');editor.press('End');editor.press('@')
                picker=page.get_by_role('dialog',name='选择生成参考',exact=True)
                expect(picker.get_by_role('button',name='视频',exact=True)).to_be_enabled()
                picker.get_by_role('button',name='音频',exact=True).click()
                picker.get_by_role('option',name='audio').click()
                expect(panel.locator('.generation-reference')).to_have_count(2)
                # Removing the original body chip did not remove the video relation.
                panel.get_by_role('button',name='添加生成参考',exact=True).click()
                picker.get_by_role('option',name='video').click()
                expect(panel.locator('.prompt-reference')).to_have_count(2)
                panel.get_by_role('button',name='生成',exact=True).click()
                expect(page.locator('.notification-message').filter(has_text='请重新调整参考内容')).to_be_visible()
                assert not client.snapshot(pid)['jobs'] and not (host.directory/'requests.jsonl').exists()
                expect(panel.locator('.prompt-reference')).to_have_count(2)
                editor.press('Escape');expect(panel).to_have_count(0);settle(page)
                eventually(lambda:configuration(client,pid,target)['spec']['promptParts'],lambda parts:sum(p['type']=='reference' for p in parts)==2)
                page.reload();settle(page);panel,editor=open_panel(page,target)
                expect(panel.locator('.generation-reference')).to_have_count(2)
                expect(panel.locator('.prompt-reference')).to_have_count(2)
                editor.press('Escape');expect(panel).to_have_count(0)
                before=client.snapshot(pid);card=page.get_by_test_id('canvas-node-'+target)
                file={'name':'material.png','mimeType':'image/png','buffer':png(128,128)}
                upload(page,card,file)
                notice=page.locator('.canvas-notification').filter(has_text='上传将移除')
                expect(notice.get_by_role('button',name='取消',exact=True)).to_be_visible()
                notice.get_by_role('button',name='取消',exact=True).click()
                assert client.snapshot(pid)==before
                upload(page,card,file);notice.get_by_role('button',name='确认',exact=True).click()
                expect(card.locator('img.node-media')).to_be_visible();settle(page)
                state=client.snapshot(pid)
                assert len(state['references'])==1 and state['references'][0]['sourceNodeId']==target
                spec=next(s for s in state['generationSpecs'] if s['ownerNodeId']==target)
                assert not any(p['type']=='reference' for p in spec['promptParts'])
                card.locator('.node-content').click(position={'x':25,'y':25})
                expect(panel).to_have_count(0)
                expect(card.locator('.node-port[data-handleid="in"]')).to_have_count(0)
                assert errors==[]
            finally:browser.close()
    finally:host.stop()
