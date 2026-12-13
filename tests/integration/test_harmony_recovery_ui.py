"""Original desktop UI stays intact; Harmony renews the actual cookie without navigation."""
import pytest
from playwright.sync_api import expect
from opendirector_local.harmony_connection import project_link
from tests.e2e.test_agent_web import agent_web as desktop_agent_web, assistant
from tests.integration.test_harmony_agent_5c import agent_web


@pytest.fixture(params=['desktop','harmony'])
def platform_workbench(request):
    return request.param,request.getfixturevalue('desktop_agent_web' if request.param=='desktop' else 'agent_web')


def test_settings_help_and_ready_status_are_scoped_to_the_actual_host_platform(platform_workbench):
    platform,h=platform_workbench;page=h['page']
    expect(page.locator('.project-sync-status')).to_have_text('已同步')
    page.get_by_role('button',name='设置',exact=True).click()
    reconnect=page.get_by_role('menuitem',name='重新连接',exact=True)
    if platform=='desktop':
        expect(reconnect).to_be_visible()
        assert page.evaluate('window.__opendirectorWorkbench===undefined')
        with page.expect_response(lambda response:response.url.endswith('/api/v1/health')):reconnect.click()
        expect(page.locator('.project-sync-status')).to_have_text('已同步')
    else:
        expect(reconnect).to_have_count(0)
        page.wait_for_function("window.__opendirectorWorkbench?.report.phase==='ready' && !!window.__opendirectorWorkbench.report.instanceId")
        page.get_by_role('menuitem',name='帮助',exact=True).click()
        expect(page.get_by_role('button',name='恢复工作台',exact=True)).to_have_count(0)
    assert h['requests']==[] and h['errors']==[]


def test_expired_cookie_renews_in_place_and_keeps_unsent_assistant_draft(agent_web):
    h=agent_web;page=h['page'];panel,editor=assistant(h)
    editor.fill('会话恢复后仍保留的未发送草稿\n第二行')
    page.wait_for_function("window.__opendirectorWorkbench?.report.phase==='ready' && !!window.__opendirectorWorkbench.report.instanceId")
    document=page.evaluate('window.__opendirectorWorkbench.report.documentId')
    before=h['client'].snapshot(h['pid']);writes=[]
    page.on('request',lambda r:writes.append(r.post_data_json) if r.url.endswith('/api/v1/commands') and r.method=='POST' else None)
    page.context.clear_cookies()
    # The normal model revision watcher performs a real authenticated read.
    page.wait_for_function("window.__opendirectorWorkbench?.report.phase==='recover'",timeout=12000)
    paths=h['runtime'].paths;link=project_link(paths.files,paths.cache)
    page.evaluate('value=>window.__opendirectorWorkbench.reconnect(value.url,value.instanceId)',link)
    page.wait_for_function("window.__opendirectorWorkbench?.report.phase==='ready'",timeout=15000)
    expect(page.locator('.project-sync-status')).to_have_text('已同步',timeout=15000)
    expect(editor).to_have_text('会话恢复后仍保留的未发送草稿\n第二行')
    assert page.evaluate('window.__opendirectorWorkbench.report.documentId')==document
    assert h['client'].snapshot(h['pid'])==before and writes==[] and h['requests']==[] and h['errors']==[]


def test_unknown_original_operation_blocks_navigation_and_remains_reconcilable(agent_web):
    h=agent_web;page=h['page'];sent=[]
    def lose(route):
        value=route.request.post_data_json
        if value['command']=='project.rename':
            sent.append(value);route.fetch();route.abort('failed')
        else:route.continue_()
    page.route('**/api/v1/commands',lose)
    page.get_by_role('button',name='重命名画布',exact=True).click()
    title=page.get_by_role('textbox',name='画布名称',exact=True)
    title.fill('恢复界面仍保护原操作');title.press('Enter')
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对',timeout=15000)
    assert len(sent)==1
    page.evaluate('window.__opendirectorWorkbench.prepareReload()')
    page.wait_for_function("window.__opendirectorWorkbench.report.reload==='blocked'")
    assert len(sent)==1
    page.unroute('**/api/v1/commands',lose)
    page.evaluate('window.__opendirectorWorkbench.cancel()')
    page.get_by_role('button',name='核对结果',exact=True).click()
    expect(page.locator('.project-sync-status')).to_have_text('已同步')
    expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('恢复界面仍保护原操作')
    assert len(sent)==1 and h['requests']==[] and h['errors']==[]


def test_model_failure_does_not_request_native_connection_recovery(agent_web):
    h=agent_web;page=h['page'];panel,editor=assistant(h)
    from tests.integration.test_task_closure import eventually
    h['state']['respond']=lambda _: 'data: {"error":{"message":"controlled provider failure"}}\n\n'
    editor.fill('仅验证模型失败的原界面提示')
    with page.expect_response(lambda response:response.url.endswith('/api/v1/agent/submit')) as accepted:
        panel.get_by_role('button',name='发送消息',exact=True).click()
    run_id=accepted.value.json()['run']['runId']
    run=eventually(lambda:h['client'].agent_query(dict(contractVersion=1,projectId=h['pid'],query='agent.run.get',payload=dict(runId=run_id)))['run'],lambda run:run['status']=='failed',timeout=15)
    assert run['status']=='failed'
    page.wait_for_function("window.__opendirectorWorkbench?.report.phase==='ready'")
    assert len(h['requests'])==1 and h['errors']==[]


def test_initial_unauthenticated_page_waits_for_real_workspace_initialization(agent_web):
    h=agent_web;context=h['page'].context.browser.new_context();page=context.new_page();held=[]
    page.route('**/api/v1/workspace/enter',lambda route:held.append(route))
    page.goto(h['client'].url+'/')
    page.wait_for_function("window.__opendirectorWorkbench?.report.phase==='recover'",timeout=10000)
    paths=h['runtime'].paths;link=project_link(paths.files,paths.cache)
    page.evaluate('value=>window.__opendirectorWorkbench.reconnect(value.url,value.instanceId)',link)
    import time
    deadline=time.monotonic()+10
    while not held and time.monotonic()<deadline:page.wait_for_timeout(20)
    assert held
    assert page.evaluate('window.__opendirectorWorkbench.report.phase')=='loading'
    for route in held:route.continue_()
    page.unroute('**/api/v1/workspace/enter')
    page.wait_for_function("window.__opendirectorWorkbench.report.phase==='ready' && !!window.__opendirectorWorkbench.report.instanceId")
    expect(page.locator('.project-sync-status')).to_have_text('已同步')
    assert h['requests']==[]
    context.close()
