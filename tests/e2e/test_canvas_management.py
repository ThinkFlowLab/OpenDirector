import json
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover, request_json

ROOT = Path(__file__).resolve().parents[2]


def open_page(browser, host):
    context = browser.new_context(viewport={'width': 1440, 'height': 900})
    page = context.new_page()
    page.goto(request_json(discover(), '/api/v1/host/bootstrap', {'contractVersion': 1})['url'])
    expect(page.get_by_role('button', name='重命名画布', exact=True)).to_be_enabled()
    choice=page.get_by_role('region',name='选择创作起点',exact=True)
    if choice.count():choice.get_by_role('button',name='从画布开始').click()
    return context, page


def rename(page, name):
    page.get_by_role('button', name='重命名画布', exact=True).click()
    page.get_by_role('textbox', name='画布名称', exact=True).fill(name)
    page.get_by_role('textbox', name='画布名称', exact=True).press('Enter')
    expect(page.get_by_role('button', name='重命名画布', exact=True)).to_have_text(name)


def choose(page, name):
    page.get_by_role('button', name='画布菜单', exact=True).click()
    page.get_by_role('menuitemradio', name=name, exact=True).click()
    expect(page.get_by_role('button', name='重命名画布', exact=True)).to_have_text(name)


def test_real_canvas_creation_switch_inline_rename_and_restart():
    host = HostControl()
    host.start(web_directory=ROOT / 'apps/web/dist', timeout=30)
    client = LocalClient()
    errors = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='chromium', chromium_sandbox=True)
            try:
                context, page = open_page(browser, host)
                page.on('pageerror', lambda error: errors.append(str(error)))
                expect(page.get_by_role('button', name='重命名画布', exact=True)).to_have_text('未命名画布')
                initial = client.workspace()
                assert len(initial['projects']) == 1
                first = initial['projects'][0]['id']
                database = Path(initial['projectsRoot']) / first / 'project.sqlite3'
                assert database.is_file()
                page.get_by_role('button', name='素材库', exact=True).click()
                page.keyboard.press('Escape')
                page.get_by_role('button', name='与 AI 对话', exact=True).click()
                page.get_by_role('button', name='画布菜单', exact=True).click()
                assert page.get_by_role('menuitem', name='打开工程').count() == 0
                assert page.get_by_role('menuitem', name='关闭工程').count() == 0
                expect(page.get_by_role('menuitem', name='导入项目',exact=True)).to_be_enabled()
                expect(page.get_by_role('menuitem', name='导出项目',exact=True)).to_be_enabled()
                page.get_by_role('menuitem', name='新建项目', exact=True).click()
                expect(page.get_by_role('button', name='重命名画布', exact=True)).to_have_text('未命名画布 (2)')
                expect(page.get_by_role('dialog', name='素材库', exact=True)).to_have_count(0)
                expect(page.get_by_role('complementary', name='AI 助手', exact=True)).to_have_count(0)
                second = next(p['id'] for p in client.workspace()['projects'] if p['id'] != first)
                rename(page, '画布 B')
                choose(page, '未命名画布')
                expect(page.get_by_role('dialog', name='素材库', exact=True)).to_have_count(0)
                expect(page.get_by_role('complementary', name='AI 助手', exact=True)).to_be_visible()
                page.get_by_role('button', name='关闭AI 助手', exact=True).click()
                rename(page, '画布 A')
                assert client.snapshot(first)['project']['name'] == '画布 A' and database.is_file()
                page.get_by_role('button', name='重命名画布', exact=True).click()
                editor = page.get_by_role('textbox', name='画布名称', exact=True)
                editor.fill('   '); editor.press('Enter')
                expect(page.get_by_role('alert').filter(has_text='画布名称不能为空')).to_be_visible()
                expect(editor).to_have_value('   ')
                editor.press('Escape')
                expect(editor).to_have_value('   ')
                assert client.snapshot(first)['project']['name']=='画布 A'
                editor.fill('画布 A');editor.press('Escape')
                expect(page.get_by_role('button', name='重命名画布', exact=True)).to_have_text('画布 A')
                page.get_by_role('button', name='重命名画布', exact=True).click()
                editor.fill('我的草稿')
                revision = client.snapshot(first)['project']['revision']
                client.submit({'contractVersion': 1, 'projectId': first, 'operationId': str(uuid4()),
                    'command': 'project.rename', 'expectedVersions': [{'objectType': 'project', 'id': first, 'revision': revision}],
                    'payload': {'name': '外部修改'}})
                page.wait_for_function('document.querySelector(".project-sync-status").textContent === "已同步"')
                expect(editor).to_have_value('我的草稿')
                editor.press('Enter')
                expect(page.get_by_role('alert').filter(has_text='其他入口修改')).to_be_visible()
                expect(editor).to_have_value('我的草稿')
                page.get_by_role('button', name='更新编辑基线', exact=True).click()
                editor.press('Enter')
                expect(page.get_by_role('button', name='重命名画布', exact=True)).to_have_text('我的草稿')

                def refuse_switch(route):
                    if route.request.post_data_json['projectId'] == second:
                        route.fulfill(status=409, content_type='application/json', body=json.dumps({'contractVersion': 1,
                            'code': 'PROJECT_BUSY', 'message': 'Occupied', 'capability': None, 'path': ''}))
                    else: route.continue_()
                page.route('**/api/v1/workspace/enter', refuse_switch)
                page.get_by_role('button', name='画布菜单', exact=True).click()
                page.get_by_role('menuitemradio', name='画布 B', exact=True).click()
                expect(page.get_by_role('alert').filter(has_text='正在使用')).to_be_visible()
                expect(page.get_by_role('button', name='重命名画布', exact=True)).to_have_text('我的草稿')
                assert client.workspace()['projectId'] == first
                page.unroute('**/api/v1/workspace/enter', refuse_switch)
                page.get_by_role('menuitemradio', name='画布 B', exact=True).click()
                expect(page.get_by_role('button', name='重命名画布', exact=True)).to_have_text('画布 B')
                page.reload()
                expect(page.get_by_role('button', name='重命名画布', exact=True)).to_have_text('画布 B')
                extra = context.new_page(); extra.goto(discover()['url'])
                expect(extra.get_by_role('button', name='重命名画布', exact=True)).to_have_text('画布 B')
                assert {p['id'] for p in client.workspace()['projects']} == {first, second}
                extra.close()
                page.get_by_role('button', name='画布菜单', exact=True).click()
                output = ROOT / '.local/m1-07'
                output.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(output / 'canvas-menu.png'))
                context.close()
                host.stop(timeout=15)
                host.start(web_directory=ROOT / 'apps/web/dist', timeout=30)
                restored_context, restored = open_page(browser, host)
                expect(restored.get_by_role('button', name='重命名画布', exact=True)).to_have_text('画布 B')
                assert {p['id'] for p in LocalClient().workspace()['projects']} == {first, second}
                restored_context.close()
                assert not errors
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)


def test_unknown_rename_receipt_survives_reload_and_reconciles_without_repeating():
    host = HostControl()
    host.start(web_directory=ROOT / 'apps/web/dist', timeout=30)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='chromium', chromium_sandbox=True)
            try:
                _context, page = open_page(browser, host)
                sent = []
                def lose_response(route):
                    sent.append(route.request.post_data_json)
                    route.fetch()  # Commit once, then discard only the observation of its response.
                    route.abort()
                page.route('**/api/v1/commands', lose_response)
                page.get_by_role('button', name='重命名画布', exact=True).click()
                page.get_by_role('textbox', name='画布名称', exact=True).fill('已提交但响应丢失')
                page.get_by_role('textbox', name='画布名称', exact=True).press('Enter')
                expect(page.get_by_role('button', name='核对结果', exact=True)).to_be_visible()
                assert len(sent) == 1
                page.unroute('**/api/v1/commands', lose_response)
                page.reload()
                expect(page.get_by_role('button', name='核对结果', exact=True)).to_be_visible()
                page.get_by_role('button', name='核对结果', exact=True).click()
                expect(page.get_by_role('button', name='重命名画布', exact=True)).to_have_text('已提交但响应丢失')
                expect(page.get_by_role('button', name='核对结果', exact=True)).to_have_count(0)
                client = LocalClient()
                receipt = client.operation(sent[0]['projectId'], sent[0]['operationId'])['receipt']
                assert receipt['outcome'] == 'applied'
                assert client.snapshot(sent[0]['projectId'])['project']['revision'] == 2
                assert len(client.workspace()['projects']) == 1
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)


def test_uncertain_create_retry_preserves_original_request_and_creates_one_canvas():
    host = HostControl()
    host.start(web_directory=ROOT / 'apps/web/dist', timeout=30)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='chromium', chromium_sandbox=True)
            try:
                _context, page = open_page(browser, host)
                sent = []
                page.on('request', lambda request: sent.append(request.post_data_json) if request.url.endswith('/api/v1/commands') else None)
                page.route('**/api/v1/commands', lambda route: route.abort())
                page.get_by_role('button', name='画布菜单', exact=True).click()
                page.get_by_role('menuitem', name='新建项目', exact=True).click()
                expect(page.get_by_role('button', name='按原请求重试', exact=True)).to_be_visible()
                assert len(sent) == 1
                original = sent[0]
                page.unroute('**/api/v1/commands')
                page.reload()
                page.get_by_role('button', name='核对结果', exact=True).click()
                expect(page.get_by_role('alert').filter(has_text='暂未找到原回执')).to_be_visible()
                page.get_by_role('button', name='按原请求重试', exact=True).click()
                expect(page.get_by_role('button', name='重命名画布', exact=True)).to_have_text('未命名画布 (2)')
                assert len(sent) == 2 and sent[1] == original
                client = LocalClient()
                assert len(client.workspace()['projects']) == 2
                assert client.operation(None, original['operationId'])['receipt']['outcome'] == 'applied'
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)
