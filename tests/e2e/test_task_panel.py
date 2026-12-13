from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect,sync_playwright
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from ..job_support import seed_tasks
from .test_node_content import opened,settle
from .test_reference_content_handoff import cli

WEB=Path(__file__).resolve().parents[2]/'apps/web/dist'


def test_task_panel_real_evidence_cancel_cli_sync_and_empty_other_project(tmp_path):
    pid,rows=seed_tasks();host=HostControl()
    try:
        host.start(web_directory=WEB,timeout=30);client=LocalClient();client.enter_workspace(pid)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                page.get_by_role('button',name='任务',exact=True).click();panel=page.locator('#tasks-panel')
                expect(panel.locator('.task-row')).to_have_count(4)
                panel.locator('[data-job-id="'+rows['已完成任务']['jobId']+'"]').click()
                expect(panel.locator('.task-status')).to_have_text('已完成')
                expect(panel.get_by_text('已自动采用',exact=True)).to_be_visible()
                panel.get_by_role('button',name='查看结果',exact=True).click()
                expect(panel.get_by_label('历史完整正文',exact=True)).to_have_text('隔离执行器保存的真实正文。')
                panel.get_by_role('button',name='‹ 返回任务详情',exact=True).click()
                panel.get_by_role('button',name='‹ 返回任务列表',exact=True).click()
                panel.get_by_role('button',name='待处理',exact=True).click();expect(panel.locator('.task-row')).to_have_count(2)
                one=rows['待处理任务一']['jobId'];two=rows['待处理任务二']['jobId']
                panel.locator('[data-job-id="'+one+'"]').click()
                expect(panel.get_by_role('button',name='继续',exact=True)).to_be_disabled()
                page.get_by_role('button',name='关闭任务',exact=True).click()
                assert next(j for j in client.snapshot(pid)['jobs'] if j['id']==one)['status']=='queued'
                page.get_by_role('button',name='任务',exact=True).click();panel.locator('[data-job-id="'+one+'"]').click()
                current=cli('job','get',one,'--project',pid)['task']['job']
                cli('job','cancel',one,'--project',pid,'--expected-revision',str(current['revision']))
                expect(panel.locator('.task-status')).to_have_text('已取消')
                panel.get_by_role('button',name='‹ 返回任务列表',exact=True).click()
                panel.get_by_role('button',name='待处理',exact=True).click();panel.locator('[data-job-id="'+two+'"]').click()
                panel.get_by_role('button',name='取消',exact=True).click()
                expect(panel.locator('.task-status')).to_have_text('已取消')
                assert cli('job','get',two,'--project',pid)['task']['job']['status']=='cancelled'
                page.screenshot(path=str(tmp_path/'task-details.png'))
                empty=client.submit({'contractVersion':1,'projectId':None,'operationId':str(uuid4()),
                    'command':'project.create','expectedVersions':[],'payload':{'name':'空任务画布'}})['projectId']
                client.enter_workspace(empty);page.reload();settle(page)
                page.get_by_role('button',name='任务',exact=True).click()
                expect(panel.get_by_text('当前画布暂无任务',exact=True)).to_be_visible()
                assert errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)
