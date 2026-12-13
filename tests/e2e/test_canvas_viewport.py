import json
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect,sync_playwright

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover,request_json

ROOT=Path(__file__).resolve().parents[2]


def open_page(browser):
    page=browser.new_page(viewport={'width':1440,'height':900})
    page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url'])
    expect(page.locator('.project-sync-status')).to_have_text('已同步')
    choice=page.get_by_role('region',name='选择创作起点',exact=True)
    if choice.count():choice.get_by_role('button',name='从画布开始').click()
    expect(page.get_by_role('button',name='平移工具',exact=True)).to_be_enabled()
    return page


def viewport(page):
    return page.get_by_test_id('workspace-canvas').evaluate('(el)=>({x:Number(el.dataset.viewportX),y:Number(el.dataset.viewportY),zoom:Number(el.dataset.viewportZoom)})')


def drag(page,button='left'):
    page.mouse.move(650,400);page.mouse.down(button=button)
    page.mouse.move(780,465,steps=12);page.mouse.up(button=button)


def settled(page):
    page.wait_for_function('''()=>{const el=document.querySelector('[data-testid="workspace-canvas"]');
    return Object.entries(localStorage).some(([key,raw])=>{
      if(!key.startsWith('opendirector:viewport:v1:'))return false;
      const v=JSON.parse(raw).viewport;
      return v.x===Number(el.dataset.viewportX)&&v.y===Number(el.dataset.viewportY)&&v.zoom===Number(el.dataset.viewportZoom)
    })}''')


def test_real_pan_zoom_anchor_limits_and_overlays_do_not_write_project():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=open_page(browser);errors=[];commands=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.on('request',lambda req:commands.append(req.url) if req.url.endswith('/commands') else None)
                client=LocalClient();identity=client.workspace()['projectId'];before=client.snapshot(identity)
                initial=viewport(page);drag(page);assert viewport(page)==initial
                page.get_by_role('button',name='平移工具',exact=True).click();drag(page)
                assert viewport(page)['x']>initial['x']+100
                page.get_by_role('button',name='选择工具',exact=True).click();prior=viewport(page);drag(page,'middle')
                assert viewport(page)['x']>prior['x']+100
                page.get_by_test_id('workspace-canvas').focus();page.keyboard.down('Space')
                prior=viewport(page);drag(page);page.keyboard.up('Space')
                assert viewport(page)['x']>prior['x']+100
                assert page.get_by_test_id('workspace-canvas').get_attribute('data-panning')=='false'
                prior=viewport(page);anchor={'x':710,'y':440};page.mouse.move(**anchor);page.mouse.wheel(0,-180)
                page.wait_for_function('Number(document.querySelector(".canvas-surface").dataset.viewportZoom)>1')
                settled(page);after=viewport(page)
                for axis in ['x','y']:
                    assert abs((anchor[axis]-prior[axis])/prior['zoom']-(anchor[axis]-after[axis])/after['zoom'])<1
                page.get_by_role('combobox',name='当前缩放比例',exact=True).select_option('400')
                expect(page.get_by_role('button',name='放大',exact=True)).to_be_disabled()
                page.get_by_role('combobox',name='当前缩放比例',exact=True).select_option('10')
                expect(page.get_by_role('button',name='缩小',exact=True)).to_be_disabled()
                page.get_by_role('combobox',name='当前缩放比例',exact=True).select_option('100')
                assert viewport(page)['zoom']==1
                page.get_by_role('button',name='适应视图',exact=True).click()
                assert viewport(page)=={'x':0,'y':0,'zoom':1}
                page.get_by_role('button',name='放大',exact=True).click();settled(page)
                saved=viewport(page)
                page.get_by_role('button',name='素材库',exact=True).click()
                page.get_by_role('dialog',name='素材库',exact=True).hover();page.mouse.wheel(0,500)
                page.keyboard.press('Escape')
                assert viewport(page)==saved
                page.get_by_role('button',name='与 AI 对话',exact=True).click()
                panel=page.get_by_role('complementary',name='AI 助手',exact=True)
                expect(panel).to_be_visible();panel.hover();page.mouse.wheel(0,500)
                page.get_by_role('button',name='关闭AI 助手',exact=True).focus();page.keyboard.press('Space')
                expect(panel).to_have_count(0)
                assert viewport(page)==saved
                page.get_by_role('button',name='重命名画布',exact=True).click()
                editor=page.get_by_role('textbox',name='画布名称',exact=True)
                editor.fill('输入 空格');editor.press('Space')
                # Escape saves names; restore the original so this remains a read-only viewport test.
                editor.fill(before['project']['name']);editor.press('Escape')
                assert viewport(page)==saved
                page.get_by_role('button',name='画布菜单',exact=True).click()
                page.get_by_role('menuitem',name='删除画布“未命名画布”',exact=True).click()
                dialog=page.get_by_role('dialog',name='删除画布',exact=True)
                dialog.hover();page.mouse.wheel(0,-500);dialog.get_by_role('button',name='取消',exact=True).click()
                assert viewport(page)==saved
                assert client.snapshot(identity)==before and commands==[] and errors==[]
                output=ROOT/'.local/m1-07';output.mkdir(parents=True,exist_ok=True)
                page.screenshot(path=str(output/'canvas-viewport.png'))
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_project_views_restore_after_switch_reload_and_new_host_port():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=open_page(browser);client=LocalClient();identity=client.workspace()['projectId']
                page.get_by_role('button',name='平移工具',exact=True).click();drag(page)
                page.get_by_role('combobox',name='当前缩放比例',exact=True).select_option('150');settled(page);first=viewport(page)
                page.get_by_role('button',name='画布菜单',exact=True).click()
                page.get_by_role('menuitem',name='新建项目',exact=True).click()
                expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('未命名画布 (2)')
                page.get_by_role('region',name='选择创作起点',exact=True).get_by_role('button',name='从画布开始').click()
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                choice=page.get_by_role('region',name='选择创作起点',exact=True)
                if choice.count():choice.get_by_role('button',name='从画布开始').click()
                expect(page.get_by_role('button',name='平移工具',exact=True)).to_be_enabled()
                assert viewport(page)=={'x':0,'y':0,'zoom':1}
                page.get_by_role('combobox',name='当前缩放比例',exact=True).select_option('50');settled(page);second=viewport(page)
                page.get_by_role('button',name='画布菜单',exact=True).click()
                page.get_by_role('menuitemradio',name='未命名画布',exact=True).click()
                expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('未命名画布')
                assert viewport(page)==first
                page.reload();expect(page.get_by_role('button',name='平移工具',exact=True)).to_be_enabled();assert viewport(page)==first
                page.get_by_role('button',name='画布菜单',exact=True).click()
                page.get_by_role('menuitemradio',name='未命名画布 (2)',exact=True).click()
                expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('未命名画布 (2)')
                assert viewport(page)==second
                # A fresh origin has no browser cache. The host's device preference is the fallback.
                old_port=urlsplit(discover()['url']).port
                assert request_json(discover(),f'/api/v1/projects/{identity}/view')['viewport']==first
                page.close();host.stop(timeout=20)
                host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
                assert urlsplit(discover()['url']).port!=old_port
                context=browser.new_context(viewport={'width':1440,'height':900})
                restored=context.new_page();url=request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url']
                restored.goto(url)
                expect(restored.get_by_role('button',name='平移工具',exact=True)).to_be_enabled()
                restored.wait_for_function('Number(document.querySelector(".canvas-surface").dataset.viewportZoom)===.5')
                assert viewport(restored)==second
                context.close()
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_late_view_load_does_not_overwrite_a_user_gesture_and_blocked_cache_does_not_block_canvas():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=browser.new_page(viewport={'width':1440,'height':900});pending=[]
                page.route('**/api/v1/projects/*/view',lambda route:pending.append(route) if route.request.method=='GET' else route.continue_())
                page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url'])
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                choice=page.get_by_role('region',name='选择创作起点',exact=True)
                if choice.count():choice.get_by_role('button',name='从画布开始').click()
                expect(page.get_by_role('button',name='平移工具',exact=True)).to_be_enabled()
                page.get_by_role('button',name='平移工具',exact=True).click();drag(page);saved=viewport(page)
                identity=LocalClient().workspace()['projectId']
                assert pending
                pending[0].fulfill(status=200,content_type='application/json',body=json.dumps({'contractVersion':1,'projectId':identity,'viewport':{'x':800,'y':600,'zoom':3}}))
                page.wait_for_timeout(100)
                assert viewport(page)==saved
                page.add_init_script("Storage.prototype.getItem=()=>{throw Error('blocked')};Storage.prototype.setItem=()=>{throw Error('blocked')}")
                page.unroute('**/api/v1/projects/*/view');page.reload()
                expect(page.get_by_role('button',name='画布菜单',exact=True)).to_be_enabled()
                choice=page.get_by_role('region',name='选择创作起点',exact=True)
                if choice.count():choice.get_by_role('button',name='从画布开始').click()
                expect(page.get_by_role('button',name='平移工具',exact=True)).to_be_enabled()
                page.get_by_role('button',name='平移工具',exact=True).click();prior=viewport(page);drag(page)
                assert viewport(page)['x']>prior['x']+100
            finally:browser.close()
    finally:host.stop(timeout=20)
