from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from opendirector_contracts import ContractError
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover, request_json

ROOT=Path(__file__).resolve().parents[2]


def open_page(browser):
    page=browser.new_page(viewport={'width':1440,'height':900})
    page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url'])
    expect(page.get_by_role('button',name='重命名画布',exact=True)).to_be_enabled()
    choice=page.get_by_role('region',name='选择创作起点',exact=True)
    if choice.count():choice.get_by_role('button',name='从画布开始').click()
    return page


def delete_dialog(page,name):
    page.get_by_role('button',name='画布菜单',exact=True).click()
    button=page.get_by_role('menuitem',name=f'删除画布“{name}”',exact=True)
    button.focus();button.click()
    dialog=page.get_by_role('dialog',name='删除画布',exact=True)
    expect(dialog).to_be_visible()
    return dialog


def recycle_dialog(page):
    page.get_by_role('button',name='设置',exact=True).click()
    page.get_by_role('menuitem',name='回收区',exact=True).click()
    dialog=page.get_by_role('dialog',name='回收区',exact=True)
    expect(dialog).to_be_visible()
    return dialog


def test_delete_cancel_other_current_last_and_restore_with_original_identity():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    errors=[]
    try:
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=open_page(browser);page.on('pageerror',lambda error:errors.append(str(error)))
                client=LocalClient();first=client.workspace()['projectId']
                dialog=delete_dialog(page,'未命名画布')
                dialog.get_by_role('button',name='取消',exact=True).click()
                assert client.workspace()['projectId']==first and client.trash_projects()['items']==[]
                page.get_by_role('button',name='素材库',exact=True).click()
                page.keyboard.press('Escape')
                page.get_by_role('button',name='画布菜单',exact=True).click()
                page.get_by_role('menuitem',name='新建项目',exact=True).click()
                expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('未命名画布 (2)')
                page.get_by_role('region',name='选择创作起点',exact=True).get_by_role('button',name='从画布开始').click()
                second=client.workspace()['projectId']
                page.get_by_role('button',name='与 AI 对话',exact=True).click()
                dialog=delete_dialog(page,'未命名画布')
                expect(dialog.get_by_role('button',name='移入回收区',exact=True)).to_be_enabled()
                output=ROOT/'.local/m1-07';output.mkdir(parents=True,exist_ok=True)
                page.screenshot(path=str(output/'delete-canvas.png'))
                dialog.get_by_role('button',name='移入回收区',exact=True).click()
                expect(dialog).to_have_count(0)
                expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('未命名画布 (2)')
                expect(page.get_by_role('complementary',name='AI 助手',exact=True)).to_be_visible()
                assert client.workspace()['projectId']==second
                dialog=recycle_dialog(page)
                expect(dialog.get_by_role('button',name='恢复画布“未命名画布”',exact=True)).to_be_visible()
                page.screenshot(path=str(output/'recycle-canvas.png'))
                dialog.get_by_role('button',name='恢复画布“未命名画布”',exact=True).click()
                expect(dialog).to_contain_text('回收区为空')
                assert client.workspace()['projectId']==second
                assert {p['id'] for p in client.workspace()['projects']}=={first,second}
                dialog.get_by_role('button',name='完成',exact=True).click()
                dialog=delete_dialog(page,'未命名画布 (2)')
                dialog.get_by_role('button',name='移入回收区',exact=True).click()
                expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('未命名画布')
                expect(page.get_by_role('dialog',name='素材库',exact=True)).to_have_count(0)
                assert client.workspace()['projectId']==first
                dialog=delete_dialog(page,'未命名画布')
                dialog.get_by_role('button',name='移入回收区',exact=True).click()
                expect(dialog).to_have_count(0)
                expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('未命名画布')
                replacement=client.workspace()['projectId']
                assert replacement not in {first,second} and len(client.workspace()['projects'])==1
                assert len(client.trash_projects()['items'])==2
                page.reload()
                expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('未命名画布')
                assert client.workspace()['projectId']==replacement
                assert not errors
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_external_delete_refreshes_open_tab_and_unacknowledged_writes_block_confirmation():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=open_page(browser);client=LocalClient();identity=client.workspace()['projectId']
                request={'contractVersion':1,'projectId':identity,'operationId':str(uuid4()),'command':'project.rename',
                    'expectedVersions':[{'objectType':'project','id':identity,'revision':1}],'payload':{'name':'外部画布'}}
                # Raw HTTP caller deliberately leaves the receipt unacknowledged.
                receipt=request_json(discover(),'/api/v1/commands',request)
                assert receipt['outcome']=='applied'
                expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('外部画布')
                dialog=delete_dialog(page,'外部画布')
                expect(dialog).to_contain_text('尚未核对')
                expect(dialog.get_by_role('button',name='移入回收区',exact=True)).to_be_disabled()
                dialog.get_by_role('button',name='核对操作',exact=True).click()
                expect(dialog.get_by_role('button',name='移入回收区',exact=True)).to_be_enabled()
                dialog.get_by_role('button',name='取消',exact=True).click()
                operation_id=str(uuid4())
                for attempt in range(20):
                    try:
                        removed=client.trash_project(identity,2,operation_id=operation_id)
                        break
                    except ContractError as error:
                        # Browser reads may briefly occupy the host before lifecycle admission.
                        # Retry only an explicit refusal, preserving the original operation ID.
                        if error.code!='PROJECT_BUSY' or attempt==19:raise
                        page.wait_for_timeout(50)
                assert removed['outcome']=='applied'
                expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('未命名画布',timeout=12000)
                assert client.workspace()['projectId']!=identity
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_lost_delete_and_restore_responses_reconcile_after_reload_without_duplicate_effects():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=open_page(browser);client=LocalClient();identity=client.workspace()['projectId'];sent=[]
                def lose_response(route):
                    sent.append(route.request.post_data_json);route.fetch();route.abort()
                page.route('**/api/v1/commands',lose_response)
                delete_dialog(page,'未命名画布').get_by_role('button',name='移入回收区',exact=True).click()
                expect(page.get_by_role('button',name='核对结果',exact=True)).to_be_visible()
                page.unroute_all(behavior='wait');page.reload()
                expect(page.get_by_role('button',name='核对结果',exact=True)).to_be_visible()
                page.get_by_role('button',name='核对结果',exact=True).click()
                expect(page.get_by_role('button',name='核对结果',exact=True)).to_have_count(0)
                assert len(sent)==1 and len(client.trash_projects()['items'])==1
                replacement=client.workspace()['projectId'];assert replacement!=identity
                page.route('**/api/v1/commands',lose_response)
                recycle_dialog(page).get_by_role('button',name='恢复画布“未命名画布”',exact=True).click()
                expect(page.get_by_role('button',name='核对结果',exact=True)).to_be_visible()
                page.unroute_all(behavior='wait');page.reload()
                page.get_by_role('button',name='核对结果',exact=True).click()
                expect(page.get_by_role('button',name='核对结果',exact=True)).to_have_count(0)
                assert len(sent)==2 and client.trash_projects()['items']==[]
                assert client.workspace()['projectId']==replacement
                assert {p['id'] for p in client.workspace()['projects']}=={identity,replacement}
                for request in sent:assert client.operation(request['projectId'],request['operationId'])['receipt']['outcome']=='applied'
            finally:browser.close()
    finally:host.stop(timeout=20)
