"""Browser image controls, references, full provider errors and historical evidence."""
from playwright.sync_api import expect,sync_playwright

from ..integration.test_task_closure import TaskHost,query,eventually,envelope
from ..integration.test_image_generation_transport import configure
from ..image_generation_host import ERROR
from .test_canvas_references import create
from .test_generation_panel import open_panel,configuration,click_content
from .test_node_content import opened,settle,version


def test_image_parameters_generation_reference_validation_history_and_reopen(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];model=configure(client)
        target=create(client,pid,'image',450,80)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                panel,prompt=open_panel(page,target)
                expect(panel.get_by_role('button',name='生成模型',exact=True)).to_contain_text(model['modelName'])
                expect(panel.get_by_role('button',name='生成方式',exact=True)).to_have_text('文生图')
                params=panel.get_by_role('button',name='图片参数',exact=True);expect(params).to_contain_text('智能比例 · 1K')
                params.click();picker=panel.get_by_label('图片参数选择',exact=True)
                expect(picker.get_by_role('group',name='画面比例')).to_be_visible()
                expect(picker.get_by_role('group',name='分辨率').get_by_role('button')).to_have_count(3)
                expect(picker.get_by_text('生成数量',exact=True)).to_have_count(0)
                picker.get_by_role('button',name='16:9',exact=True).click();picker.get_by_role('button',name='2K',exact=True).click()
                expect(params).to_contain_text('16:9 · 2K')
                page.screenshot(path=str(tmp_path/'image-parameter-popup.png'))
                zoom=page.get_by_role('combobox',name='当前缩放比例',exact=True);zoom.select_option('50')
                expect(panel).to_have_attribute('data-canvas-zoom','0.5');expect(picker).to_be_visible()
                zoom.select_option('100');prompt.press('Escape');expect(picker).to_have_count(0)
                prompt.fill('画一个简单图标');prompt.press('Escape');expect(panel).to_have_count(0)
                eventually(lambda:configuration(client,pid,target)['spec'],lambda spec:spec and spec['parameters']['area']=='2K')
                settle(page)
                page.reload();settle(page);panel,prompt=open_panel(page,target)
                expect(panel.get_by_role('button',name='图片参数',exact=True)).to_contain_text('16:9 · 2K')
                panel.get_by_role('button',name='生成方式',exact=True).click();panel.get_by_role('button',name='图片编辑',exact=True).click()
                panel.get_by_role('button',name='生成',exact=True).click()
                expect(page.locator('.notification-message').filter(has_text='图片编辑需要图片参考')).to_be_visible()
                assert not client.snapshot(pid)['jobs']
                panel.get_by_role('button',name='生成方式',exact=True).click();panel.get_by_role('button',name='文生图',exact=True).click()
                panel.get_by_role('button',name='生成',exact=True).click()
                def jobs():return query(client,pid,'job.list',targetNodeId=target)['items']
                first=eventually(jobs,lambda items:items and items[0]['job']['status']=='succeeded')[0]['job']
                expect(page.get_by_test_id('canvas-node-'+target).locator('img.node-media')).to_be_visible()
                panel,prompt=open_panel(page,target)
                panel.get_by_role('button',name='添加生成参考',exact=True).click()
                refs=page.get_by_role('dialog',name='选择生成参考',exact=True);refs.get_by_role('option').first.click()
                expect(panel.locator('.generation-reference')).to_have_count(1)
                panel.get_by_role('button',name='生成',exact=True).click()
                expect(page.locator('.notification-message').filter(has_text='文生图不接受图片参考')).to_be_visible()
                assert len(jobs())==1
                panel.get_by_role('button',name='生成方式',exact=True).click();panel.get_by_role('button',name='图片编辑',exact=True).click()
                panel.get_by_role('button',name='生成',exact=True).click()
                second=eventually(jobs,lambda items:len(items)==2 and items[0]['job']['status']=='succeeded')[0]['job']
                snapshot=query(client,pid,'job.get',jobId=second['id'])['inputSnapshot'];assert len(snapshot['resolvedInputs'])==1
                rid=second['outputs'][0]['resultVersionId'];detail=query(client,pid,'node.result_detail',nodeId=target,resultVersionId=rid)
                assert detail['snapshot']['configuration']['spec']['parameters']['mode']=='image_edit'
                page.reload();settle(page);panel,prompt=open_panel(page,target)
                expect(panel.get_by_role('button',name='生成方式',exact=True)).to_have_text('图片编辑')
                click_content(page,target,button='right')
                page.get_by_role('menuitem',name='查看版本详情',exact=True).click()
                history=page.get_by_role('dialog',name='节点历史版本',exact=True)
                options=history.get_by_label('历史模型参数',exact=True)
                expect(options).to_contain_text('图片编辑');expect(options).to_contain_text('16:9');expect(options).to_contain_text('2K')
                expect(options).not_to_contain_text('output_compression')
                assert len(client.snapshot(pid)['resultVersions'])==2 and errors==[]
            finally:browser.close()
    finally:(host.directory/'release').touch();host.stop()


def test_image_full_error_notification_keeps_plain_multiline_reason_and_old_output(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];configure(client)
        target=create(client,pid,'image',450,80)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                panel,prompt=open_panel(page,target);expect(panel.get_by_role('button',name='生成',exact=True)).to_be_enabled()
                prompt.fill('FAIL 测试服务商原因');panel.get_by_role('button',name='生成',exact=True).click()
                notice=page.locator('.canvas-notification.notification--error').filter(has_text='服务商完整错误最后一行')
                expect(notice).to_be_visible();expect(notice.locator('.notification-message')).to_have_text('模型服务：'+ERROR)
                expect(notice).to_have_attribute('data-persistent','true')
                assert notice.locator('parameter').count()==0
                assert notice.locator('.notification-message').evaluate("el=>getComputedStyle(el).whiteSpace")=='pre-wrap'
                page.screenshot(path=str(tmp_path/'image-service-full-error.png'))
                expect(prompt).to_have_text('FAIL 测试服务商原因')
                notice.get_by_role('button',name='关闭提示',exact=True).click();expect(notice).to_have_count(0)
                panel,prompt=open_panel(page,target)
                expect(prompt).to_have_text('FAIL 测试服务商原因')
                assert not client.snapshot(pid)['assets'] and errors==[]
            finally:browser.close()
    finally:(host.directory/'release').touch();host.stop()
