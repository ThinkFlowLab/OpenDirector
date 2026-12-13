"""Deterministic slow/failing publication with a real Host, browser and CLI."""
from playwright.sync_api import expect,sync_playwright

from ..integration.test_task_closure import task_host,seed,generation,query,finished,cli,envelope,version,eventually
from .test_node_content import opened


def submit(client,pid,nid,task_host):
    receipt=client.submit(generation(client,pid,nid));assert receipt['outcome']=='accepted'
    jid=receipt['jobIds'][0];task_host.entered(jid);task_host.release(jid);return jid


def test_slow_registration_is_active_without_warning_or_continue_action(task_host,tmp_path):
    pid,_,(nid,)=seed();client=task_host.start();client.enter_workspace(pid)
    pause=task_host.directory/'pause-publication';pause.touch()
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
        try:
            page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            jid=submit(client,pid,nid,task_host)
            eventually(lambda:(task_host.directory/('published-'+jid)).exists(),bool)
            page.get_by_role('button',name='任务',exact=True).click();panel=page.locator('#tasks-panel')
            panel.get_by_role('button',name='进行中',exact=True).click()
            row=panel.locator('[data-job-id="'+jid+'"]');expect(row).to_be_visible()
            expect(row.locator('.task-status')).to_have_text('进行中');expect(row.locator('.task-phase')).to_have_text('正在保存结果');row.click()
            expect(panel.get_by_role('button',name='继续',exact=True)).to_be_disabled()
            expect(panel.get_by_role('button',name='核对状态',exact=True)).to_be_disabled()
            expect(page.locator('.notification-message').filter(has_text='中断')).to_have_count(0)
            read=cli('job','get',jid,'--project',pid)['task'];assert read['job']['status']=='running' and read['job']['phase']=='awaiting_registration'
            rejected=client.submit(envelope(pid,'job.resume',{'jobId':jid},[version(read['job'],'job')]))
            assert rejected['outcome']=='rejected' and rejected['error']['code']=='JOB_REGISTRATION_IN_PROGRESS'
            page.screenshot(path=str(tmp_path/'normal-registration.png'))
            pause.unlink();finished(client,pid,jid)
            expect(panel.locator('.task-status')).to_have_text('已完成')
            expect(panel.locator('.task-phase')).to_have_count(0)
            expect(page.locator('.notification-message').filter(has_text='中断')).to_have_count(0)
            assert len(task_host.calls())==1 and len([r for r in client.snapshot(pid)['resultVersions'] if r['jobId']==jid])==1 and errors==[]
        finally:
            pause.unlink(missing_ok=True);browser.close()


def test_failed_registration_reason_retry_and_old_alert_cleanup(task_host,tmp_path):
    pid,_,(nid,)=seed();client=task_host.start();client.enter_workspace(pid)
    failure=task_host.directory/'registration-fail';failure.touch()
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
        try:
            page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            jid=submit(client,pid,nid,task_host)
            eventually(lambda:query(client,pid,'job.get',jobId=jid)['task']['job']['checkpoint'].get('registrationError'),bool)
            notice=page.locator('.canvas-notification.notification--error').filter(has_text='结果保存失败')
            expect(notice).to_be_visible();expect(notice).to_contain_text('No space left on device')
            expect(notice).to_have_attribute('data-persistent','true')
            page.get_by_role('button',name='任务',exact=True).click();panel=page.locator('#tasks-panel')
            panel.get_by_role('button',name='待处理',exact=True).click();panel.locator('[data-job-id="'+jid+'"]').click()
            expect(panel.locator('.task-status')).to_have_text('保存失败');expect(panel.locator('.task-error')).to_contain_text('No space left on device')
            assert panel.locator('.task-error').evaluate('el=>getComputedStyle(el).whiteSpace')=='pre-wrap'
            expect(panel.get_by_role('button',name='继续',exact=True)).to_be_enabled()
            page.screenshot(path=str(tmp_path/'registration-failed.png'))
            notice.get_by_role('button',name='关闭提示',exact=True).click();expect(notice).to_have_count(0)
            expect(panel).to_be_visible()
            assert len(task_host.calls())==1  # Dismissing UI never retries the saved output.
            panel.get_by_role('button',name='继续',exact=True).click()
            expect(notice).to_be_visible();assert len(task_host.calls())==1  # A new failed attempt gets its own feedback.
            # Hold the successful retry so stale-error removal is observable before completion.
            pause=task_host.directory/'pause-publication';pause.touch();failure.unlink()
            panel.get_by_role('button',name='继续',exact=True).click()
            expect(panel.locator('.task-status')).to_have_text('进行中')
            expect(notice).to_have_count(0)
            expect(panel.get_by_role('button',name='继续',exact=True)).to_be_disabled()
            page.screenshot(path=str(tmp_path/'registration-recovered.png'))
            pause.unlink();final=finished(client,pid,jid)
            expect(panel.locator('.task-status')).to_have_text('已完成')
            expect(panel.locator('.task-phase')).to_have_count(0)
            assert 'registrationError' not in final['task']['job']['checkpoint']
            assert len(task_host.calls())==1 and len([r for r in client.snapshot(pid)['resultVersions'] if r['jobId']==jid])==1 and errors==[]
        finally:
            failure.unlink(missing_ok=True);(task_host.directory/'pause-publication').unlink(missing_ok=True);browser.close()
