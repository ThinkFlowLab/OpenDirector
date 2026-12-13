"""Browser submission, page closure and historical handoff over an isolated live host."""
import json
from playwright.sync_api import expect,sync_playwright
from opendirector_cli.client import LocalClient
from ..integration.test_task_closure import task_host,seed,generation,query,finished,cli,envelope,version,node
from .test_node_content import opened,settle


def test_browser_submission_close_reopen_cli_completion_and_manual_history_adoption(task_host,tmp_path):
    pid,_sid,(nid,)=seed();client=task_host.start();client.enter_workspace(pid)
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
        try:
            page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            # Exercise the existing browser session/CSRF transport without adding a product test button.
            command=generation(client,pid,nid)
            receipt=page.evaluate('''async command=>{
                const session=await (await fetch('/api/v1/session')).json();
                return await (await fetch('/api/v1/commands',{method:'POST',headers:{
                    'Content-Type':'application/json','X-OpenDirector-CSRF':session.csrfToken},body:JSON.stringify(command)})).json();
            }''',command)
            assert receipt['outcome']=='accepted';jid=receipt['jobIds'][0];task_host.entered(jid)
            page.get_by_role('button',name='任务',exact=True).click();panel=page.locator('#tasks-panel')
            panel.locator('[data-job-id="'+jid+'"]').click()
            expect(panel.locator('.task-status')).to_have_text('进行中')
            page.close()
            before=cli('job','get',jid,'--project',pid)
            assert before['task']['job']['status']=='running'
            path=tmp_path/'lock.json';path.write_text(json.dumps(envelope(pid,'node.set_lock',
                {'nodeId':nid,'locked':True},[version(node(client,pid,nid))])))
            assert cli('command','submit','--file',str(path))['outcome']=='applied'
            task_host.release(jid);detail=finished(client,pid,jid)
            assert detail['task']['job']['status']=='succeeded' and detail['adoptions'][0]['reasons']==['TARGET_LOCKED']
            saved=client.snapshot(pid);task_host.kill();client=task_host.start()
            assert client.snapshot(pid)==saved and client.submit(command)==receipt
            page=opened(browser);page.on('pageerror',lambda e:errors.append(str(e)))
            page.get_by_role('button',name='任务',exact=True).click();panel=page.locator('#tasks-panel')
            panel.locator('[data-job-id="'+jid+'"]').click()
            expect(panel.locator('.task-status')).to_have_text('已完成')
            expect(panel.locator('.task-phase')).to_have_count(0)
            expect(panel.get_by_text('目标已锁定',exact=True)).to_be_visible()
            panel.get_by_role('button',name='查看结果',exact=True).click()
            expect(panel.get_by_label('历史完整正文',exact=True)).to_have_text('frozen:original|original reference')
            assert client.submit(envelope(pid,'node.set_lock',{'nodeId':nid,'locked':False},[version(node(client,pid,nid))]))['outcome']=='applied'
            settle(page)
            card=page.get_by_test_id('canvas-node-'+nid);expect(card).to_be_attached()
            expect(card.locator('.node-lock')).to_have_count(0)  # Wait for the external unlock event before capturing history's baseline.
            panel.get_by_role('button',name='在节点历史中选择版本',exact=True).click()
            history=page.get_by_role('dialog',name='节点历史版本');expect(history).to_be_visible()
            history.locator('.history-info').click();settle(page)
            selected=node(client,pid,nid)['currentResultVersionId']
            assert selected==detail['task']['job']['outputs'][0]['resultVersionId']
            final=query(client,pid,'job.get',jobId=jid)
            assert final['task']['job']==detail['task']['job'] and final['inputSnapshot']==before['inputSnapshot']
            assert final['adoptions'][0]['reasons']==['TARGET_LOCKED']
            page.screenshot(path=str(tmp_path/'task-history-handoff.png'))
            assert errors==[]
        finally:browser.close()
