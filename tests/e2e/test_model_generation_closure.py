"""One canvas crosses all four real adapters with controlled provider responses."""
import json

from playwright.sync_api import expect,sync_playwright
from ..integration.test_task_closure import TaskHost,query,cli,envelope,eventually
from ..integration.test_text_generation_transport import submission
from ..integration.test_model_generation_closure import configure_all,save,reference,finish
from .test_generation_panel import open_panel
from .test_node_content import opened,settle


def test_four_kind_composers_cli_handoff_page_close_history_and_host_reopen(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.model_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];models=configure_all(client)
        positions={'text':(250,150),'image':(1000,150),'video':(1000,800),'audio':(250,800)}
        nodes={kind:client.submit(envelope(pid,'node.create',{'kind':kind,'position':{'x':xy[0],'y':xy[1]}}))['location']['nodeId'] for kind,xy in positions.items()}
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            errors=[];jobs={}
            def reopen():
                page=opened(browser);page.on('pageerror',lambda error:errors.append(str(error)))
                page.get_by_role('combobox',name='当前缩放比例').select_option('50')
                return page
            try:
                page=reopen()
                for kind,nid in nodes.items():
                    parts=[{'type':'text','text':'WAIT image' if kind=='image' else '旁白。' if kind=='text' else ''}]
                    if kind!='text':
                        source=nodes['image' if kind=='video' else 'text'];rid=reference(client,pid,source,nid)
                        parts.append({'type':'reference','referenceId':rid})
                    save(client,pid,nid,models[kind],parts)
                    expect(page.get_by_test_id('canvas-node-'+nid)).to_be_attached()
                    panel,prompt=open_panel(page,nid)
                    expect(panel.get_by_role('button',name='生成模型',exact=True)).to_contain_text(models[kind]['modelName'])
                    panel.get_by_role('button',name='生成模型',exact=True).click()
                    menu=panel.get_by_label('生成模型选择',exact=True)
                    expect(menu.get_by_role('menuitemradio')).to_have_count(1)
                    menu.get_by_role('menuitemradio').click()
                    if kind!='text':
                        expect(panel.locator('.generation-reference')).to_have_count(1)
                        expect(prompt.locator('[data-prompt-reference]')).to_have_count(1)
                    if kind=='video':
                        expect(panel.get_by_role('button',name='生成方式',exact=True)).to_have_text('首尾帧')
                        prompt.press('Escape');expect(panel).to_have_count(0);settle(page)
                        path=tmp_path/'video-submit.json';path.write_text(json.dumps(submission(client,pid,nid)))
                        receipt=cli('command','submit','--file',str(path))
                    else:
                        with page.expect_response(lambda response:response.url.endswith('/commands') and response.request.post_data_json['command']=='creation.submit') as result:
                            panel.get_by_role('button',name='生成',exact=True).click()
                        receipt=result.value.json()
                    assert receipt['outcome']=='accepted';jid=receipt['jobIds'][0];jobs[kind]=jid
                    if kind=='image':
                        eventually(lambda:(host.directory/'waiting-image').exists(),bool)
                        page.close();assert cli('job','get',jid,'--project',pid)['task']['job']['status']=='running'
                        (host.directory/'release-image').touch()
                    detail=finish(client,pid,jid)
                    assert detail==cli('job','get',jid,'--project',pid) and detail['adoptions'][0]['outcome']=='adopted'
                    if kind=='image':page=reopen()
                    else:
                        # Close any composer before switching nodes; this exercises existing save guards.
                        active=page.get_by_role('dialog',name='节点生成配置',exact=True)
                        if active.count():active.get_by_role('textbox',name='生成提示词').press('Escape')
                        settle(page)
                    card=page.get_by_test_id('canvas-node-'+nid)
                    expect(card.locator({'text':'.node-text','image':'img.node-media','video':'video.node-media','audio':'audio'}[kind])).to_be_attached()
                    history=query(client,pid,'node.result_detail',nodeId=nid,resultVersionId=detail['task']['job']['outputs'][0]['resultVersionId'])
                    assert history['snapshot']==detail['inputSnapshot']
                page.get_by_role('button',name='任务',exact=True).click();tasks=page.locator('#tasks-panel')
                expect(tasks.locator('.task-row')).to_have_count(4)
                expect(tasks.locator('.task-row .task-status')).to_have_text(['已完成']*4)
                expect(tasks.get_by_role('progressbar')).to_have_count(0)
                page.screenshot(path=str(tmp_path/'four-kind-task-results.png'))
                page.mouse.click(1450,870);settle(page);page.close()
                saved=client.snapshot(pid);assert len(saved['jobs'])==4 and len(saved['resultVersions'])==4 and len(saved['references'])==3
                host.kill();host.log.close();host.log=(host.directory/'host.log').open('a');client=host.start()
                assert client.snapshot(pid)==saved
                page=reopen()
                for kind,nid in nodes.items():
                    assert cli('job','get',jobs[kind],'--project',pid)['task']['job']['status']=='succeeded'
                    panel,prompt=open_panel(page,nid)
                    expect(panel.get_by_role('button',name='生成模型',exact=True)).to_contain_text(models[kind]['modelName'])
                    prompt.press('Escape');settle(page)
                records=[json.loads(line) for line in (host.directory/'requests.jsonl').read_text().splitlines()]
                assert [row['kind'] for row in records if row['kind'] in models]==list(models)
                assert errors==[]
                page.screenshot(path=str(tmp_path/'four-kind-canvas-reopened.png'))
            finally:browser.close()
    finally:
        for kind in models if 'models' in locals() else []:(host.directory/('release-'+kind)).touch()
        host.stop()
