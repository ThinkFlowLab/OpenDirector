"""Browser generation uses production commands/executor with isolated HTTP transport."""

from playwright.sync_api import expect,sync_playwright

from ..integration.test_task_closure import TaskHost,query,eventually,envelope
from ..integration.test_text_generation_transport import configure
from .test_canvas_references import create
from .test_generation_panel import open_panel,configuration
from .test_node_content import opened,settle,node,version,png


def test_browser_models_send_reference_errors_history_and_reopen(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.text_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId']
        first=configure(client);second=configure(client,'minimax','MiniMax-M3.1-Flash')
        target=create(client,pid,'text',450,100)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                dialog,prompt=open_panel(page,target)
                expect(dialog.get_by_role('button',name='生成模型',exact=True)).to_contain_text(first['modelName'])
                expect(dialog.locator('.generation-parameters')).to_have_count(0)
                dialog.get_by_role('button',name='生成模型',exact=True).click()
                menu=dialog.get_by_label('生成模型选择');expect(menu.get_by_role('menuitemradio')).to_have_count(2)
                page.screenshot(path=str(tmp_path/'generation-model-menu.png'))
                menu.get_by_role('menuitemradio',name=second['modelName']).click()
                prompt.fill('网页提示词')
                dialog.get_by_role('button',name='生成',exact=True).click()
                def latest():return query(client,pid,'job.list',targetNodeId=target)['items']
                jobs=eventually(latest,lambda items:items and items[0]['job']['status']=='succeeded')
                output=jobs[0]['job']['outputs'][0]['asset']['assetId']
                expect(page.get_by_test_id('canvas-node-'+target).locator('.node-text')).to_contain_text('隔离生成：网页提示词')
                assert configuration(client,pid,target)['spec']['modelBinding']['modelConfigId']==second['id']
                page.screenshot(path=str(tmp_path/'generation-complete.png'))
                # Reopen after refresh and preserve model, configuration and formal result.
                page.reload();settle(page);dialog,prompt=open_panel(page,target)
                expect(prompt).to_have_text('网页提示词')
                expect(dialog.get_by_role('button',name='生成模型',exact=True)).to_contain_text(second['modelName'])
                prompt.fill('FAIL 服务商拒绝')
                dialog.get_by_role('button',name='生成',exact=True).click()
                eventually(latest,lambda items:items[0]['job']['status']=='failed')
                expect(page.locator('.notification-message').filter(has_text='Isolated unsupported reference')).to_be_visible()
                assert next(n for n in client.snapshot(pid)['nodes'] if n['id']==target)['currentResultVersionId']==jobs[0]['job']['outputs'][0]['resultVersionId']
                expect(prompt).to_have_text('FAIL 服务商拒绝')
                assert len(client.snapshot(pid)['assets'])==1
                assert 'isolated-generation-secret' not in (host.directory/'requests.jsonl').read_text()
                assert output and errors==[]
            finally:browser.close()
    finally:host.stop()


def test_browser_reference_selection_ignores_model_limit_but_send_reports_it(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.text_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];configure(client,name='deepseek-v4-pro')
        target=create(client,pid,'text',450,100);source=create(client,pid,'image',1100,100)
        staged=client.upload(pid,'image',png())
        receipt=client.submit(envelope(pid,'node.import_file',{'nodeId':source,'importToken':staged['importToken'],
            'name':'reference.png','incomingPolicy':'reject','impactFingerprint':None},[version(node(client,pid,source))]))
        assert receipt['outcome']=='applied'
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                dialog,prompt=open_panel(page,target);prompt.fill('根据图片写一段描述')
                dialog.get_by_role('button',name='添加生成参考').click()
                picker=page.get_by_role('dialog',name='选择生成参考')
                expect(picker.get_by_role('button',name='图片',exact=True)).to_be_enabled()
                picker.get_by_role('button',name='图片',exact=True).click()
                picker.get_by_role('option').first.click()
                expect(dialog.locator('.generation-reference')).to_have_count(1)
                expect(dialog.get_by_role('button',name='生成',exact=True)).to_be_enabled()
                dialog.get_by_role('button',name='生成',exact=True).click()
                expect(page.locator('.notification-message').filter(has_text='当前模型不支持参考')).to_be_visible()
                assert not client.snapshot(pid)['jobs'] and len(client.snapshot(pid)['references'])==1
                expect(prompt.locator('[data-prompt-reference]')).to_have_count(1)
                assert not (host.directory/'requests.jsonl').exists() and errors==[]
            finally:browser.close()
    finally:host.stop()
