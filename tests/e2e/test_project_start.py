"""New project entry choices are local views, with real project persistence and no model calls."""
import os
import pytest
from playwright.sync_api import sync_playwright,expect
from ..integration.test_task_closure import TaskHost
from .test_node_content import opened,settle


@pytest.fixture
def workbench(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host');c=host.start();pid=c.enter_workspace()['workspace']['projectId']
    try:
        with sync_playwright() as p:
            b=p.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or p.chromium.executable_path,chromium_sandbox=False)
            try:
                page=opened(b);errors=[];page.on('pageerror',lambda error:errors.append(str(error)));yield c,pid,page,errors
            finally:b.close()
    finally:host.stop()


def start(page):return page.get_by_role('region',name='选择创作起点',exact=True)
def new_project(page):
    page.get_by_role('button',name='画布菜单',exact=True).click()
    expect(page.get_by_role('menuitem',name='导入项目')).to_be_enabled();expect(page.get_by_role('menuitem',name='导出项目')).to_be_enabled()
    page.get_by_role('menuitem',name='新建项目',exact=True).click();expect(start(page)).to_be_visible();settle(page)


def test_choice_settings_refresh_keyboard_canvas_and_empty_again(workbench,tmp_path):
    c,original,page,errors=workbench;original_state=c.snapshot(original);assert start(page).count()==0
    new_project(page);pid=c.workspace()['projectId'];assert pid!=original and len(c.workspace()['projects'])==2;before=c.snapshot(pid)
    expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('未命名画布 (2)')
    for selector in ['.creation-rail','.viewport-controls','.chat-trigger','.assistant-panel']:expect(page.locator(selector)).to_be_hidden()
    for name in ['搜索','撤销','重做','任务','设置']:expect(page.get_by_role('button',name=name,exact=True)).to_be_visible()
    assert page.get_by_test_id('workspace-canvas').evaluate('e=>e.inert');expect(page.locator('.react-flow__background')).to_be_visible();expect(start(page).get_by_role('button',name='从画布开始')).to_be_focused()
    page.screenshot(path=str(tmp_path/'project-start-desktop.png'))
    start(page).get_by_role('button',name='模型设置',exact=True).click();models=page.get_by_role('dialog',name='模型接入',exact=True);expect(models).to_be_visible();expect(start(page)).to_be_visible()
    models.get_by_role('button',name='关闭模型接入',exact=True).click();expect(start(page).get_by_role('button',name='模型设置',exact=True)).to_be_focused();assert c.snapshot(pid)==before
    page.reload();settle(page);expect(start(page)).to_be_visible()
    page.mouse.dblclick(800,740);page.mouse.click(800,740,button='right');page.keyboard.press('Escape');page.keyboard.press('Control+v');page.keyboard.press('Control+z')
    page.evaluate('''()=>{const transfer=new DataTransfer();transfer.items.add(new File(['content'],'sample.txt',{type:'text/plain'}));document.querySelector('.workbench').dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:transfer}));}''')
    assert c.snapshot(pid)==before;expect(page.get_by_role('menu',name='画布菜单',exact=True)).to_have_count(0)
    page.set_viewport_size({'width':390,'height':740});a=start(page).get_by_role('button',name='从画布开始').bounding_box();b=start(page).get_by_role('button',name='从对话开始').bounding_box();assert b['y']>=a['y']+a['height'];assert page.evaluate('document.documentElement.scrollWidth===innerWidth');page.screenshot(path=str(tmp_path/'project-start-mobile.png'))
    page.set_viewport_size({'width':1600,'height':1000});start(page).get_by_role('button',name='从画布开始').focus();page.keyboard.press('Tab');expect(start(page).get_by_role('button',name='从对话开始')).to_be_focused();page.keyboard.press('Shift+Tab');page.keyboard.press('Enter')
    expect(start(page)).to_have_count(0);expect(page.locator('.creation-rail')).to_be_visible();expect(page.locator('.viewport-controls')).to_be_visible();expect(page.locator('.chat-trigger')).to_be_visible();assert c.snapshot(pid)==before
    page.get_by_role('navigation',name='创作工具',exact=True).get_by_role('button',name='文本',exact=True).click();settle(page);card=page.locator('[data-node-id]');expect(card).to_have_count(1)
    page.get_by_test_id('workspace-canvas').focus();page.keyboard.press('Delete');settle(page);expect(card).to_have_count(0);expect(start(page)).to_have_count(0)
    page.reload();settle(page);expect(start(page)).to_have_count(0);expect(page.locator('.creation-rail')).to_be_visible();assert c.snapshot(original)==original_state;assert not errors


def test_chat_choice_uses_fullscreen_and_switching_does_not_reset_pending_project(workbench,tmp_path):
    c,original,page,errors=workbench;new_project(page);first=c.workspace()['projectId'];first_name=c.snapshot(first)['project']['name'];before=c.snapshot(first)
    start(page).get_by_role('button',name='从对话开始').click();chat=page.locator('.assistant-panel');expect(chat).to_have_attribute('data-display-mode','fullscreen');expect(start(page)).to_have_count(0);expect(chat).to_be_visible()
    expect(page.locator('.creation-rail')).to_be_hidden();expect(page.locator('.viewport-controls')).to_be_hidden();expect(page.get_by_role('button',name='素材库',exact=True)).to_be_visible();expect(page.get_by_role('button',name='技能库',exact=True)).to_be_visible();assert c.snapshot(first)==before
    page.screenshot(path=str(tmp_path/'project-start-conversation.png'));chat.get_by_role('button',name='恢复最小宽度',exact=True).click();expect(chat).to_have_attribute('data-display-mode','sidebar');chat.get_by_role('button',name='关闭AI 助手',exact=True).click();expect(chat).to_be_hidden()
    new_project(page);second=c.workspace()['projectId'];name=c.snapshot(second)['project']['name'];page.get_by_role('button',name='画布菜单',exact=True).click();page.get_by_role('menuitemradio',name=first_name,exact=True).click();settle(page);expect(start(page)).to_have_count(0)
    page.get_by_role('button',name='画布菜单',exact=True).click();page.get_by_role('menuitemradio',name=name,exact=True).click();settle(page);expect(start(page)).to_be_visible();page.reload();settle(page);expect(start(page)).to_be_visible();assert len(c.workspace()['projects'])==3
    start(page).get_by_role('button',name='从对话开始').click();expect(chat).to_have_attribute('data-display-mode','fullscreen');page.reload();settle(page);expect(start(page)).to_have_count(0);assert not errors


def test_lost_creation_receipt_reconciles_to_one_project_and_choice_page(workbench):
    c,original,page,errors=workbench;sent=[]
    def lose(route):
        command=route.request.post_data_json
        if command.get('command')=='project.create':sent.append(command);route.fetch();route.abort('failed')
        else:route.continue_()
    page.route('**/api/v1/commands',lose);page.get_by_role('button',name='画布菜单',exact=True).click();page.get_by_role('menuitem',name='新建项目',exact=True).click()
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对');assert start(page).count()==0;assert len(sent)==1
    page.unroute('**/api/v1/commands',lose);page.reload();expect(page.get_by_role('button',name='核对结果',exact=True)).to_be_visible();page.get_by_role('button',name='核对结果',exact=True).click();expect(start(page)).to_be_visible();settle(page)
    assert len(c.workspace()['projects'])==2;assert c.workspace()['projectId']!=original;assert len(sent)==1;assert not errors
