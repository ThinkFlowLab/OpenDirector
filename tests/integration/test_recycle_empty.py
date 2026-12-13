"""The same irreversible recycle UI and public endpoints on both compositions."""
from pathlib import Path
from uuid import uuid4

import pytest
from playwright.sync_api import expect
from opendirector_contracts import ContractError
from tests.integration.test_canvas_history_closure import platform_workbench,agent_web,desktop_agent_web
from tests.e2e.test_project_recycle import recycle_dialog
from tests.e2e.test_node_content import settle,command


def archived(h,name):
    c=h['client'];pid=command(c,None,'project.create',{'name':name})['projectId']
    value=c.snapshot(pid)['project']
    from time import monotonic,sleep
    identity=str(uuid4());deadline=monotonic()+10
    while True:
        try:c.trash_project(pid,value['revision'],operation_id=identity);break
        except ContractError as error:
            if error.code!='PROJECT_BUSY' or monotonic()>=deadline:raise
            sleep(.05)
    return next(e for e in c.trash_projects()['items'] if e['project']['id']==pid)


def confirm(page,dialog):
    dialog.get_by_role('button',name='清空回收区',exact=True).click()
    prompt=page.get_by_role('dialog',name='清空回收区',exact=True)
    expect(prompt).to_be_visible();return prompt


def test_confirm_cancel_and_clear_keeps_active_project_and_old_requests_are_terminal(platform_workbench):
    _platform,h=platform_workbench;c=h['client'];page=h['page'];active=c.snapshot(h['pid'])
    e1=archived(h,'永久清理一');e2=archived(h,'永久清理二');settle(page)
    dialog=recycle_dialog(page);expect(dialog.get_by_role('button',name='清空回收区',exact=True)).to_be_enabled()
    prompt=confirm(page,dialog);expect(prompt).to_contain_text('2 个工程');prompt.get_by_role('button',name='取消',exact=True).click()
    assert len(c.trash_projects()['items'])==2
    prompt=confirm(page,dialog)
    with page.expect_response(lambda r:r.url.endswith('/api/v1/projects/trash/empty') and r.request.method=='POST') as response:
        prompt.get_by_role('button',name='永久清空',exact=True).click()
    assert response.value.ok,response.value.text()
    expect(page.locator('.notification-message').filter(has_text='已永久清理 2 个工程。')).to_be_visible(timeout=20000)
    expect(dialog.locator('.recycle-cleanup')).to_have_count(0,timeout=15000)
    expect(dialog).to_contain_text('回收区为空')
    expect(dialog.get_by_role('button',name='清空回收区',exact=True)).to_be_disabled()
    assert c.snapshot(h['pid'])==active and c.trash_projects()['items']==[]
    for entry in [e1,e2]:
        with pytest.raises(ContractError,match='PROJECT_PURGED'):
            c.restore_project(entry['project']['id'],entry['trashId'],entry['project']['revision'])
    expect(page.locator('.notification-message').filter(has_text='已永久清理')).to_have_count(0,timeout=6500)
    dialog.get_by_role('button',name='刷新',exact=True).click()
    page.wait_for_timeout(1500)
    expect(page.locator('.notification-message').filter(has_text='已永久清理')).to_have_count(0)
    assert h['requests']==[] and h['errors']==[]


def test_failed_files_remain_unrestorable_and_retry_never_expands_batch(platform_workbench,tmp_path):
    _platform,h=platform_workbench;c=h['client'];page=h['page'];entry=archived(h,'文件待处理')
    root=Path(c.workspace()['projectsRoot']);archive=root/'.trash'/entry['trashId']
    external=tmp_path/'keep';external.mkdir();(external/'untouched').write_bytes(b'original')
    (archive/'external-link').symlink_to(external,target_is_directory=True)
    settle(page);dialog=recycle_dialog(page);prompt=confirm(page,dialog)
    prompt.get_by_role('button',name='永久清空',exact=True).click()
    expect(dialog).to_contain_text('失败 1',timeout=15000)
    expect(dialog.get_by_role('button',name='恢复画布“文件待处理”',exact=True)).to_have_count(0)
    assert (external/'untouched').read_bytes()==b'original'
    later=archived(h,'后来移入')
    (archive/'external-link').unlink()
    dialog.get_by_role('button',name='重试剩余清理',exact=True).click()
    expect(page.locator('.notification-message').filter(has_text='已永久清理 1 个工程。')).to_be_visible(timeout=15000)
    expect(dialog.locator('.recycle-cleanup')).to_have_count(0,timeout=15000)
    expect(dialog.get_by_role('button',name='恢复画布“后来移入”',exact=True)).to_be_visible(timeout=15000)
    assert [e['trashId'] for e in c.trash_projects()['items']]==[later['trashId']]
    assert (external/'untouched').is_file() and h['requests']==[] and h['errors']==[]


@pytest.mark.parametrize('accepted',[False,True])
def test_lost_submission_reopens_and_reuses_original_request(platform_workbench,accepted):
    _platform,h=platform_workbench;c=h['client'];page=h['page'];entry=archived(h,'原确认范围');settle(page)
    captured=[]
    def lose(route):
        captured.append(route.request.post_data_json)
        if accepted:route.fetch()
        route.abort('failed')
    page.route('**/api/v1/projects/trash/empty',lose)
    dialog=recycle_dialog(page);prompt=confirm(page,dialog);prompt.get_by_role('button',name='永久清空',exact=True).click()
    if accepted:
        expect(page.locator('.notification-message').filter(has_text='已永久清理 1 个工程。')).to_be_visible(timeout=20000)
    else:expect(dialog).to_contain_text('提交结果待核对',timeout=15000)
    assert len(captured)==1
    page.unroute('**/api/v1/projects/trash/empty',lose)
    later=archived(h,'确认后新移入');page.reload();settle(page);dialog=recycle_dialog(page)
    if not accepted:
        expect(dialog).to_contain_text('提交结果待核对',timeout=15000)
        with page.expect_request(lambda r:r.url.endswith('/api/v1/projects/trash/empty') and r.method=='POST') as original:
            dialog.get_by_role('button',name='重试原请求',exact=True).click()
        assert original.value.post_data_json==captured[0]
    if not accepted:expect(page.locator('.notification-message').filter(has_text='已永久清理 1 个工程。')).to_be_visible(timeout=20000)
    else:expect(page.locator('.notification-message').filter(has_text='已永久清理')).to_have_count(0)
    expect(dialog.locator('.recycle-cleanup')).to_have_count(0,timeout=15000)
    assert [e['trashId'] for e in c.trash_projects()['items']]==[later['trashId']]
    assert c.recycle_cleanup(captured[0]['operationId'])['items'][0]['trashId']==entry['trashId']
    assert h['requests']==[] and h['errors']==[]


def test_cleanup_api_is_authenticated_and_fixed_scope(platform_workbench):
    import httpx
    _platform,h=platform_workbench;c=h['client'];entry=archived(h,'接口清理')
    request=dict(contractVersion=1,operationId=str(uuid4()),items=[dict(trashId=entry['trashId'],projectId=entry['project']['id'],revision=entry['project']['revision'])])
    with httpx.Client(trust_env=False) as unauthenticated:
        response=unauthenticated.post(c.url+'/api/v1/projects/trash/empty',json=request)
        assert response.status_code==401
    assert c.trash_projects()['items']==[entry]
    result=c.empty_recycle(request);assert result['operationId']==request['operationId']
    from time import monotonic,sleep
    deadline=monotonic()+10
    while monotonic()<deadline:
        result=c.recycle_cleanup(request['operationId'])
        if result['status']!='running':break
        sleep(.03)
    assert result['status']=='completed'
    changed={**request,'items':[{**request['items'][0],'revision':999}]}
    with pytest.raises(ContractError,match='OPERATION_ID_REUSED'):c.empty_recycle(changed)
    with pytest.raises(ContractError,match='PROJECT_PURGED'):
        c.operation(entry['project']['id'],str(uuid4()))
    assert c.retry_recycle_cleanup(request['operationId'])==result
    assert h['requests']==[] and h['errors']==[]


def test_completion_after_dialog_close_is_transient_and_not_repeated(platform_workbench):
    from opendirector_backend.infrastructure.files.projects import LinuxProjectFiles
    _platform,h=platform_workbench;c=h['client'];page=h['page'];entry=archived(h,'关闭后通知');settle(page)
    root=Path(c.workspace()['projectsRoot']);dialog=recycle_dialog(page)
    with LinuxProjectFiles().lock(root/'.lifecycle'/'empty-worker.lock'):
        prompt=confirm(page,dialog);prompt.get_by_role('button',name='永久清空',exact=True).click()
        expect(dialog).to_contain_text('正在清理',timeout=15000)
        expect(dialog.get_by_role('button',name='完成',exact=True)).to_be_enabled(timeout=15000)
        dialog.get_by_role('button',name='完成',exact=True).click();expect(dialog).to_have_count(0)
    message=page.locator('.notification-message').filter(has_text='已永久清理 1 个工程。')
    expect(message).to_be_visible(timeout=20000)
    message.locator('xpath=..').get_by_role('button',name='关闭提示',exact=True).click()
    expect(message).to_have_count(0,timeout=5000)
    dialog=recycle_dialog(page);expect(dialog).to_contain_text('回收区为空')
    expect(dialog.locator('.recycle-cleanup')).to_have_count(0)
    dialog.get_by_role('button',name='刷新',exact=True).click();page.wait_for_timeout(1500)
    expect(message).to_have_count(0)
    page.reload();settle(page);dialog=recycle_dialog(page);expect(dialog).to_contain_text('回收区为空')
    page.wait_for_timeout(1500);expect(message).to_have_count(0)
    assert h['requests']==[] and h['errors']==[]
