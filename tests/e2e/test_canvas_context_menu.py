"""Pointer-opened canvas menus must not select text or retain a default focused item."""
from pathlib import Path

from playwright.sync_api import expect,sync_playwright

from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover,request_json

ROOT=Path(__file__).resolve().parents[2]


def test_canvas_menu_pointer_selection_and_keyboard_focus():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=browser.new_page(viewport={'width':1440,'height':1000});errors=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url'])
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                choice=page.get_by_role('region',name='选择创作起点',exact=True)
                if choice.count():choice.get_by_role('button',name='从画布开始').click()
                menu=page.get_by_role('menu',name='添加节点')
                for mode in ['double','right','double','right']:
                    if mode=='double':page.mouse.dblclick(620,350)
                    else:page.mouse.click(620,350,button='right')
                    expect(menu).to_be_visible()
                    expect(menu).to_be_focused()
                    assert page.evaluate('getSelection().toString()')==''
                    text=menu.get_by_role('menuitem',name='文本',exact=True)
                    image=menu.get_by_role('menuitem',name='图片',exact=True)
                    image.hover()
                    assert not text.evaluate("el=>el.matches(':focus')")
                    assert text.evaluate('el=>getComputedStyle(el).backgroundColor')=='rgba(0, 0, 0, 0)'
                    page.mouse.move(1100,700)
                    assert not text.evaluate("el=>el.matches(':focus')")
                    assert text.evaluate('el=>getComputedStyle(el).outlineStyle')=='none'
                    # A drag through the menu is an interaction surface, not document text selection.
                    caption=menu.locator('.menu-caption').bounding_box()
                    last=menu.get_by_role('menuitem',name='音频',exact=True).bounding_box()
                    page.mouse.move(caption['x']+12,caption['y']+caption['height']/2);page.mouse.down()
                    page.mouse.move(last['x']+75,last['y']+last['height']/2,steps=8);page.mouse.up()
                    assert page.evaluate('getSelection().toString()')==''
                    page.keyboard.press('Escape');expect(menu).to_have_count(0)
                    expect(page.get_by_test_id('workspace-canvas')).to_be_focused()
                # Keyboard navigation remains visible and activates exactly the focused choice.
                page.mouse.click(620,350,button='right');expect(menu).to_be_focused()
                page.keyboard.press('ArrowUp')
                expect(menu.get_by_role('menuitem').last).to_be_focused()
                page.keyboard.press('Home');expect(text).to_be_focused()
                assert text.evaluate('el=>getComputedStyle(el).outlineStyle')=='solid'
                page.keyboard.press('ArrowDown');expect(image).to_be_focused()
                page.keyboard.press('Enter');expect(menu).to_have_count(0)
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                choice=page.get_by_role('region',name='选择创作起点',exact=True)
                if choice.count():choice.get_by_role('button',name='从画布开始').click()
                expect(page.locator('[data-node-kind="image"]')).to_have_count(1)
                expect(page.locator('[data-node-id]')).to_have_count(1)
                expect(page.get_by_role('navigation',name='节点操作')).to_have_count(0)
                card=page.locator('[data-node-id]')
                # A pane ancestor also contains node content. Only the blank pane itself may open creation.
                assert card.locator('.node-card-heading').inner_text()=='图片 1'
                for target in [card.locator('.node-card-body'),card.locator('.node-content>.icon')]:
                    target.dblclick()
                    expect(menu).to_have_count(0)
                card.locator('.node-card-heading').dblclick()
                rename=card.get_by_role('textbox',name='节点名称')
                expect(rename).to_be_visible();expect(menu).to_have_count(0)
                expect(page.get_by_role('dialog',name='重命名节点')).to_have_count(0)
                rename.press('Escape')
                expect(rename).to_have_count(0)
                page.locator('[data-node-id]').click(button='right')
                operations=page.get_by_role('menu',name='节点操作菜单')
                expect(operations.get_by_role('menuitem',name='定位选中节点',exact=True)).to_be_visible()
                expect(operations.get_by_role('menuitem',name='重命名',exact=True)).to_be_enabled()
                operations.get_by_role('menuitem',name='定位选中节点',exact=True).click()
                expect(operations).to_have_count(0)
                assert float(page.get_by_test_id('workspace-canvas').get_attribute('data-viewport-zoom'))>1
                assert errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)
