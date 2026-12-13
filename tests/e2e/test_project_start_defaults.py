"""First-visit and last-deletion entry choices over both production compositions."""
from contextlib import ExitStack
import os
from uuid import uuid4

import pytest
from playwright.sync_api import expect, sync_playwright
from opendirector_connection.discovery import discover, request_json
from opendirector_local.harmony_connection import project_link
from tests.integration.test_task_closure import TaskHost, eventually
from tests.integration.test_harmony_agent_5c import product_host
from .test_node_content import settle
from .test_project_recycle import delete_dialog
from .test_project_start import start


@pytest.fixture(params=['desktop', 'harmony'])
def fresh_workbench(request, tmp_path):
    with ExitStack() as stack:
        if request.param == 'desktop':
            host = TaskHost(tmp_path / 'host', module='tests.image_generation_host')
            stack.callback(host.stop)
            client = host.start()
            link = lambda: request_json(discover(), '/api/v1/host/bootstrap', {'contractVersion': 1})['url']
        else:
            def no_model(_):raise AssertionError('Entry choice must not call a model')
            _runtime, client, _url = stack.enter_context(product_host(tmp_path, no_model))
            link = lambda: project_link(tmp_path / 'files', tmp_path / 'cache')['url']
        assert client.workspace()['projects'] == []
        playwright = stack.enter_context(sync_playwright())
        browser = playwright.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or playwright.chromium.executable_path,
                                             chromium_sandbox=False)
        stack.callback(browser.close)
        page = browser.new_page(viewport={'width': 1600, 'height': 1000})
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        yield client, page, browser, link, errors
        assert not errors


@pytest.mark.parametrize('mode', ['canvas', 'chat'])
def test_first_default_lost_enter_reply_refresh_and_completed_choice(fresh_workbench, mode):
    client, page, browser, link, _errors = fresh_workbench
    lost = []
    def lose_once(route):
        response = route.fetch()
        lost.append(response.json()['workspace']['projectId'])
        route.abort('failed')
    page.route('**/api/v1/workspace/enter', lose_once, times=1)
    page.goto(link())
    expect(page.get_by_role('button', name='重命名画布', exact=True)).to_have_text('暂无可用画布')
    assert len(lost) == 1
    identity = lost[0]
    assert client.workspace()['pendingStartProjectIds'] == [identity]
    page.reload();settle(page)
    expect(start(page)).to_be_visible()
    assert page.get_by_test_id('workspace-canvas').evaluate('element=>element.inert')
    assert len(client.workspace()['projects']) == 1
    page.reload();settle(page);expect(start(page)).to_be_visible()
    before = client.snapshot(identity)
    choose = start(page).get_by_role('button', name='从画布开始' if mode == 'canvas' else '从对话开始')
    if mode == 'canvas':
        # Losing the local presentation acknowledgement must not undo a choice.
        page.route('**/api/v1/workspace/start/complete', lambda route: route.abort('failed'), times=1)
        with page.expect_event('requestfailed', predicate=lambda req: req.url.endswith('/workspace/start/complete')):
            choose.click()
        expect(start(page)).to_have_count(0)
        assert client.workspace()['pendingStartProjectIds'] == [identity]
        page.reload();settle(page)
    else:choose.click()
    expect(start(page)).to_have_count(0)
    if mode == 'chat':expect(page.locator('.assistant-panel')).to_have_attribute('data-display-mode', 'fullscreen')
    else:expect(page.locator('.creation-rail')).to_be_visible()
    eventually(client.workspace, lambda info: info['pendingStartProjectIds'] == [])
    assert client.snapshot(identity) == before
    page.reload();settle(page);expect(start(page)).to_have_count(0)
    # Host acknowledgement also prevents a fresh browser storage context asking again.
    context = browser.new_context()
    try:
        reopened = context.new_page();reopened.goto(link());settle(reopened)
        expect(start(reopened)).to_have_count(0)
        assert len(client.workspace()['projects']) == 1
    finally:context.close()


def test_delete_last_project_marks_only_replacement_and_refresh_keeps_choice(fresh_workbench):
    client, page, _browser, link, _errors = fresh_workbench
    page.goto(link());settle(page);expect(start(page)).to_be_visible()
    original = client.workspace()['projectId']
    start(page).get_by_role('button', name='从画布开始').click()
    eventually(client.workspace, lambda info: info['pendingStartProjectIds'] == [])
    delete_dialog(page, '未命名画布').get_by_role('button', name='移入回收区', exact=True).click()
    expect(start(page)).to_be_visible();settle(page)
    info = client.workspace();replacement = info['projectId']
    assert replacement != original and len(info['projects']) == 1
    assert info['pendingStartProjectIds'] == [replacement]
    page.reload();settle(page);expect(start(page)).to_be_visible()
    assert client.workspace()['projectId'] == replacement
    start(page).get_by_role('button', name='从画布开始').click()
    eventually(client.workspace, lambda info: info['pendingStartProjectIds'] == [])
    page.reload();settle(page);expect(start(page)).to_have_count(0)
    assert len(client.trash_projects()['items']) == 1


def test_explicit_existing_empty_project_has_no_default_start_hint(fresh_workbench):
    client, page, _browser, link, _errors = fresh_workbench
    receipt = client.submit({'contractVersion': 1, 'projectId': None, 'operationId': str(uuid4()),
                             'command': 'project.create', 'expectedVersions': [], 'payload': {'name': '已有空工程'}})
    identity = receipt['projectId']
    page.goto(link());settle(page);expect(start(page)).to_have_count(0)
    assert client.workspace()['pendingStartProjectIds'] == []
    assert client.workspace()['projectId'] == identity
    assert client.snapshot(identity)['nodes'] == []
    expect(page.locator('.creation-rail')).to_be_visible()
