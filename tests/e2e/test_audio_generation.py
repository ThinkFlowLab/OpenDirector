"""Audio composer, six official voices, references, playback and frozen history."""
from playwright.sync_api import expect,sync_playwright
from ..integration.test_task_closure import TaskHost,query,eventually,envelope,cli
from ..integration.test_audio_generation_transport import configure
from ..image_generation_host import ERROR
from .test_canvas_references import create
from .test_generation_panel import open_panel,configuration
from .test_node_content import opened,settle,node,version,png


NAMES=['沉稳高管','新闻女声','温润男声','温暖闺蜜','播报男声','甜美女声']


def test_audio_voice_controls_generation_history_and_saved_choice_reopen(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.audio_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];first=configure(client);configure(client,'speech-2.8-turbo')
        target=create(client,pid,'audio',450,80)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));panel,prompt=open_panel(page,target)
                expect(panel.get_by_role('button',name='生成模型',exact=True)).to_contain_text(first['modelName'])
                voice=panel.get_by_role('button',name='音色',exact=True);expect(voice).to_have_text('甜美女声')
                expect(panel.get_by_role('button',name='生成',exact=True)).to_be_enabled();voice.click()
                assert not (host.directory/'requests.jsonl').exists()
                picker=panel.get_by_label('音色选择',exact=True);expect(picker.get_by_role('menuitemradio')).to_have_text(NAMES)
                expect(picker.get_by_role('menuitemradio',name='甜美女声',exact=True)).to_have_attribute('aria-checked','true')
                zoom=page.get_by_role('combobox',name='当前缩放比例',exact=True);zoom.select_option('50');expect(panel).to_have_attribute('data-canvas-zoom','0.5')
                zoom.select_option('100');page.screenshot(path=str(tmp_path/'audio-voice-picker.png'))
                picker.get_by_role('menuitemradio',name='播报男声',exact=True).click()
                panel.get_by_role('button',name='生成模型',exact=True).click()
                panel.get_by_role('menuitemradio').filter(has_text='speech-2.8-turbo').click()
                expect(voice).to_have_text('播报男声');prompt.fill('欢迎来到缪思秀。');prompt.press('Escape');expect(panel).to_have_count(0)
                eventually(lambda:configuration(client,pid,target)['spec'],lambda s:s and s['parameters'].get('voice_id')=='Chinese (Mandarin)_Male_Announcer')
                settle(page);panel,prompt=open_panel(page,target)
                expect(panel).to_have_attribute('data-status','saved');prompt.press('Escape')
                page.reload();settle(page);panel,prompt=open_panel(page,target);expect(voice).to_have_text('播报男声')
                expect(panel.get_by_role('button',name='生成',exact=True)).to_be_enabled();panel.get_by_role('button',name='生成',exact=True).click()
                rows=eventually(lambda:query(client,pid,'job.list',targetNodeId=target)['items'],lambda items:items and items[0]['job']['status']=='succeeded')
                jid=rows[0]['job']['id'];detail=cli('job','get',jid,'--project',pid)
                assert detail['inputSnapshot']['configuration']['spec']['parameters']['voice_id']=='Chinese (Mandarin)_Male_Announcer'
                expect(page.get_by_test_id('canvas-node-'+target).locator('audio')).to_have_count(1)
                page.screenshot(path=str(tmp_path/'audio-generated.png'))
                panel,prompt=open_panel(page,target);prompt.press('Escape');settle(page)
                page.get_by_test_id('canvas-node-'+target).locator('.node-content').click(button='right',position={'x':25,'y':25})
                page.get_by_role('menuitem',name='查看版本详情',exact=True).click()
                history=page.get_by_label('历史模型参数',exact=True);expect(history).to_contain_text('播报男声')
                expect(history).not_to_contain_text('sample_rate');expect(history).not_to_contain_text('voice_id');history.scroll_into_view_if_needed();expect(history).to_be_visible()
                page.screenshot(path=str(tmp_path/'audio-historical-input.png'))
                assert errors==[]
            finally:browser.close()
    finally:host.stop()


def test_audio_reference_picker_uses_canvas_rules_then_reports_unsupported_input(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.audio_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];configure(client)
        target=create(client,pid,'audio',450,100);source=create(client,pid,'image',1100,100)
        token=client.upload(pid,'image',png())['importToken']
        assert client.submit(envelope(pid,'node.import_file',{'nodeId':source,'importToken':token,'name':'reference.png','incomingPolicy':'reject','impactFingerprint':None},[version(node(client,pid,source))]))['outcome']=='applied'
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));panel,prompt=open_panel(page,target)
                panel.get_by_role('button',name='添加生成参考',exact=True).click();picker=page.get_by_role('dialog',name='选择生成参考',exact=True)
                expect(picker.get_by_role('button',name='图片',exact=True)).to_be_enabled();picker.get_by_role('button',name='图片',exact=True).click();picker.get_by_role('option').first.click()
                expect(panel.locator('.generation-reference')).to_have_count(1);expect(panel.get_by_role('button',name='生成',exact=True)).to_be_enabled()
                panel.get_by_role('button',name='生成',exact=True).click()
                expect(page.locator('.notification-message').filter(has_text='请重新调整参考内容')).to_be_visible()
                assert len(client.snapshot(pid)['references'])==1 and not client.snapshot(pid)['jobs']
                expect(prompt.locator('[data-prompt-reference]')).to_have_count(1)
                assert not (host.directory/'requests.jsonl').exists() and errors==[]
            finally:browser.close()
    finally:host.stop()


def test_audio_complete_provider_error_retains_previous_result_and_editor(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.audio_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];configure(client);target=create(client,pid,'audio',450,80)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));panel,prompt=open_panel(page,target)
                expect(panel.get_by_role('button',name='生成',exact=True)).to_be_enabled();prompt.fill('正常语音。');panel.get_by_role('button',name='生成',exact=True).click()
                rows=eventually(lambda:query(client,pid,'job.list',targetNodeId=target)['items'],lambda items:items and items[0]['job']['status']=='succeeded')
                rid=rows[0]['job']['outputs'][0]['resultVersionId']
                expect(page.get_by_test_id('canvas-node-'+target).locator('audio')).to_have_count(1)
                settle(page);panel,prompt=open_panel(page,target);expect(panel).to_have_attribute('data-status','saved')
                prompt.fill('FAIL 完整失败原因');panel.get_by_role('button',name='生成',exact=True).click()
                notice=page.locator('.canvas-notification.notification--error').filter(has_text='服务商完整错误最后一行')
                expect(notice).to_be_visible();expect(notice.locator('.notification-message')).to_have_text('模型服务：'+ERROR)
                assert notice.locator('parameter').count()==0
                expect(prompt).to_have_text('FAIL 完整失败原因')
                assert node(client,pid,target)['currentResultVersionId']==rid and len(client.snapshot(pid)['assets'])==1
                page.screenshot(path=str(tmp_path/'audio-provider-error.png'));assert errors==[]
            finally:browser.close()
    finally:host.stop()
