"""Production UI: transient feedback queue and persistent operation recovery."""
from pathlib import Path
from playwright.sync_api import expect,sync_playwright
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover,request_json

ROOT=Path(__file__).resolve().parents[2]


def open_page(browser):
    page=browser.new_page(viewport={'width':1440,'height':1000})
    page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url'])
    expect(page.locator('.project-sync-status')).to_have_text('已同步')
    choice=page.get_by_role('region',name='选择创作起点',exact=True)
    if choice.count():choice.get_by_role('button',name='从画布开始').click()
    return page


def text_node(page):
    page.get_by_role('navigation',name='创作工具').get_by_role('button',name='文本',exact=True).click()
    expect(page.locator('[data-node-kind="text"]')).to_have_count(1)
    expect(page.locator('[data-pending-creation]')).to_have_count(0)
    expect(page.locator('.project-sync-status')).to_have_text('已同步')
    expect(page.get_by_role('navigation',name='创作工具').get_by_role('button',name='文本',exact=True)).to_be_enabled()


def context_action(page,name):
    box=page.locator('[data-node-id]').first.bounding_box()
    page.mouse.click(box['x']+70,box['y']+20,button='right')
    page.get_by_role('menu',name='节点操作菜单').get_by_role('menuitem',name=name,exact=True).click()


def fail_delete(page):
    expect(page.get_by_role('navigation',name='创作工具').get_by_role('button',name='文本',exact=True)).to_be_enabled()
    page.get_by_test_id('workspace-canvas').focus()
    with page.expect_response(lambda response:response.url.endswith('/api/v1/query') and response.request.post_data_json.get('query')=='nodes.delete_preview'):
        page.keyboard.press('Delete')
    expect(page.get_by_role('navigation',name='创作工具').get_by_role('button',name='文本',exact=True)).to_be_enabled()
    page.evaluate('()=>new Promise(requestAnimationFrame)')


def test_notifications_queue_lifetimes_pause_and_smooth_exit():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=open_page(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                text_node(page);context_action(page,'锁定内容')
                expect(page.locator('.node-lock')).to_be_visible()
                toasts=page.locator('.canvas-notification')
                for _ in range(4):fail_delete(page)
                expect(toasts).to_have_count(3)
                assert page.get_by_role('dialog').count()==0
                ids=page.locator('.notification-slot').evaluate_all('els=>els.map(el=>el.dataset.notificationId)')
                motion=page.evaluate('''async()=>{
                  const slots=[...document.querySelectorAll('.notification-slot')],followers=slots.slice(1);
                  const before=followers.map(el=>el.getBoundingClientRect().top);
                  slots[0].querySelector('button[aria-label="关闭提示"]').click();
                  const frames=[],start=performance.now();
                  while(performance.now()-start<400){await new Promise(requestAnimationFrame);frames.push(followers.map(el=>el.getBoundingClientRect().top))}
                  return {before,frames};
                }''')
                expect(toasts).to_have_count(3)
                new_ids=page.locator('.notification-slot').evaluate_all('els=>els.map(el=>el.dataset.notificationId)')
                assert new_ids[:2]==ids[1:] and new_ids[-1] not in ids
                for index,before in enumerate(motion['before']):
                    positions=[frame[index] for frame in motion['frames']]
                    assert positions[-1]<before-10
                    assert any(positions[-1]+1<value<before-1 for value in positions)
                page.locator('.notification-close').evaluate_all('buttons=>buttons.forEach(button=>button.click())')
                expect(toasts).to_have_count(0)
                fail_delete(page);expect(toasts).to_have_count(1)
                toasts.hover();page.wait_for_timeout(4300);expect(toasts).to_have_count(1)
                toasts.get_by_role('button',name='关闭提示').focus();page.mouse.move(1300,900)
                page.wait_for_timeout(4300);expect(toasts).to_have_count(1)
                page.get_by_test_id('workspace-canvas').focus()
                expect(toasts).to_have_count(0,timeout=2700)
                # Workspace catalog polling must not recreate an already expired error.
                page.wait_for_timeout(2300);expect(toasts).to_have_count(0)
                assert errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_unknown_delete_stays_recoverable_after_close_reload_and_panel_changes():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=open_page(browser);errors=[];requests=[];page.on('pageerror',lambda e:errors.append(str(e)))
                text_node(page)
                def lose(route):
                    requests.append(route.request.post_data_json);route.fetch();route.abort('failed')
                page.route('**/api/v1/commands',lose)
                context_action(page,'删除选中节点')
                expect(page.get_by_role('dialog',name='删除节点')).to_have_count(0)
                expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
                expect(page.locator('[data-node-id]')).to_have_count(0)
                page.unroute('**/api/v1/commands',lose)
                toast=page.locator('.canvas-notification[data-persistent="true"]')
                expect(toast).to_have_count(1);page.wait_for_timeout(4300);expect(toast).to_have_count(1)
                page.get_by_role('button',name='素材库',exact=True).click()
                expect(page.get_by_role('dialog',name='素材库',exact=True)).to_be_visible()
                page.keyboard.press('Escape')
                page.get_by_role('button',name='与 AI 对话',exact=True).click()
                page.wait_for_function("() => !document.querySelector('.assistant-panel').getAnimations().some(a=>a.playState==='running')")
                bounds=toast.bounding_box();chat=page.locator('.assistant-panel').bounding_box()
                assert bounds['x']>=0 and bounds['x']+bounds['width']<=chat['x']
                output=ROOT/'.local/notifications';output.mkdir(parents=True,exist_ok=True)
                page.screenshot(path=str(output/'recovery-with-panels.png'))
                toast.get_by_role('button',name='关闭提示').click();expect(toast).to_have_count(0)
                expect(page.get_by_role('navigation',name='创作工具').get_by_role('button',name='文本',exact=True)).to_be_disabled()
                page.get_by_role('button',name='查看待核对操作').click();expect(toast).to_have_count(1)
                page.reload();expect(toast).to_have_count(1)
                toast.get_by_role('button',name='核对结果',exact=True).click()
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                expect(page.locator('.notification-message').filter(has_text='已删除 1 个节点')).to_have_count(1)
                assert len(requests)==1 and requests[0]['command']=='nodes.delete'
                page.set_viewport_size({'width':360,'height':640})
                expect(toast).to_have_count(0)
                assert page.evaluate('document.documentElement.scrollWidth===innerWidth')
                page.screenshot(path=str(output/'notification-mobile.png'))
                assert errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_reconnecting_during_delete_preflight_never_submits_a_late_delete():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=open_page(browser);text_node(page);held={};commands=[]
                page.on('request',lambda r:commands.append(r.post_data_json) if r.url.endswith('/api/v1/commands') else None)
                def hold(route):
                    if route.request.post_data_json.get('query')=='nodes.delete_preview':held.update(route=route,response=route.fetch())
                    else:route.continue_()
                page.route('**/api/v1/query',hold)
                context_action(page,'删除选中节点')
                expect(page.get_by_role('navigation',name='创作工具').get_by_role('button',name='文本',exact=True)).to_be_disabled()
                page.get_by_role('button',name='设置',exact=True).click()
                with page.expect_response(lambda r:r.url.endswith('/api/v1/workspace/enter')):
                    page.get_by_role('menuitem',name='重新连接',exact=True).click()
                held['route'].fulfill(response=held['response'])
                expect(page.locator('.project-sync-status')).to_have_text('已同步')
                expect(page.locator('[data-node-id]')).to_have_count(1)
                assert commands==[] and page.get_by_role('dialog').count()==0
            finally:browser.close()
    finally:host.stop(timeout=20)
