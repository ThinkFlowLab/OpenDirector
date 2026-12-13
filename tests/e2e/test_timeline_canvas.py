from playwright.sync_api import expect,sync_playwright
from ..integration.test_task_closure import TaskHost,eventually
from .test_node_content import opened,node,command,version,png,settle
from .test_node_toolbar import imported


def timelines(client,pid):return [n for n in client.snapshot(pid)['nodes'] if n['kind']=='timeline']


def test_timeline_three_creation_entries_picker_keyboard_preview_and_terminal_port(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId']
        image=imported(c,pid,'image',png(640,360),'source.png',80,350)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                page.get_by_role('navigation',name='创作工具').get_by_role('button',name='时间线',exact=True).click()
                first=eventually(lambda:timelines(c,pid),lambda ns:len(ns)==1)[0]
                card=page.get_by_test_id('canvas-node-'+first['id']);expect(card.get_by_test_id('timeline-overview')).to_be_visible()
                assert card.locator('.node-port--in').count()==1 and card.locator('.node-port--out').count()==0
                card.get_by_role('button',name='添加时间线节点',exact=True).click()
                picker=page.get_by_role('dialog',name='选择时间线素材');expect(picker).to_be_visible()
                expect(picker.get_by_role('option').first).to_be_enabled(timeout=15000)
                page.keyboard.press('ArrowRight');expect(picker.get_by_role('button',name='图片',exact=True)).to_have_attribute('aria-pressed','true')
                page.keyboard.press('Enter');expect(picker).to_have_count(0)
                eventually(lambda:c.query({'contractVersion':1,'projectId':pid,'query':'timeline.get','payload':{'nodeId':first['id']}}),lambda q:len(q['document']['data']['visualTrack']['clips'])==1)
                expect(card.locator('.timeline-overview-row.is-visual>div')).to_have_count(1)
                card.get_by_role('button',name='添加时间线节点').click();expect(picker).to_be_visible()
                expect(picker.get_by_role('option').first).to_be_enabled(timeout=15000)
                page.keyboard.press('Enter')
                expect(picker).to_have_count(0)
                expect(card.locator('.timeline-overview-row.is-visual>div')).to_have_count(2)
                expect(page.locator('.reference-edge')).to_have_count(1)
                card.locator('.timeline-overview-ruler').click();preview=page.get_by_role('region',name=first['title']+' · 时间线预览');expect(preview).to_be_visible(timeout=15000)
                preview.hover();expect(preview.get_by_role('button',name='取消时间线静音')).to_be_visible()
                preview.get_by_role('button',name='取消时间线静音').click()
                page.mouse.move(120,900);expect(preview).to_be_visible();page.mouse.click(1450,850);expect(preview).to_have_count(0,timeout=5000)
                card.locator('.timeline-overview-ruler').click();expect(preview).to_be_visible();preview.hover();expect(preview.get_by_role('button',name='时间线静音',exact=True)).to_be_visible(timeout=10000)
                card.get_by_role('button',name='进入时间线编辑器',exact=True).click()
                editor=page.get_by_role('dialog',name='时间线编辑器');expect(editor).to_be_visible()
                editor.get_by_role('button',name='关闭时间线编辑器').click();expect(editor).to_have_count(0)
                page.mouse.move(120,900)
                page.get_by_role('combobox',name='当前缩放比例',exact=True).select_option('50')
                canvas=page.get_by_test_id('workspace-canvas')
                for mode in ['right','double']:
                    before=len(timelines(c,pid))
                    page.mouse.move(100,900)
                    page.wait_for_timeout(300)
                    point=page.evaluate("""() => {for(const y of [800,700,250,600])for(const x of [1300,250,900,450]){const e=document.elementFromPoint(x,y);if(e?.classList.contains('react-flow__pane'))return [x,y]}throw Error('no blank point')}""")
                    if mode=='right':page.mouse.click(*point,button='right')
                    else:page.mouse.dblclick(*point)
                    menu=page.get_by_role('menu',name='添加节点',exact=True);expect(menu).to_be_visible()
                    menu.get_by_role('menuitem',name='时间线',exact=True).click()
                    eventually(lambda:timelines(c,pid),lambda ns:len(ns)==before+1)
                    expect(menu).to_have_count(0)
                assert len(timelines(c,pid))==3 and errors==[]
            finally:browser.close()
    finally:host.stop()
