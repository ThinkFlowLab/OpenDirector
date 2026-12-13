"""Canvas selection, persistent timeline previews and the sole explicit editor entry."""
import re
from playwright.sync_api import expect,sync_playwright
from ..integration.test_task_closure import TaskHost,eventually
from .test_node_content import opened,command,png,node
from .test_node_toolbar import imported
from .test_timeline_editor import read,edit
TICKS=35280000


def seed(c,pid,y=500):
    image=imported(c,pid,'image',png(160,90),'source.png',40,50)
    nid=command(c,pid,'timeline.create',{'position':{'x':500,'y':y}},[])['location']['nodeId']
    for _ in range(2):edit(c,pid,nid,{'key':'add','sourceNodeId':image})
    return nid


def click_body(card):card.locator('.timeline-overview-ruler').click(position={'x':8,'y':8})

def blank(page):
    point=page.evaluate("""()=>{for(const y of [850,200,900])for(const x of [1450,1400,180]){const el=document.elementFromPoint(x,y);if(el?.classList.contains('react-flow__pane'))return [x,y]}throw Error('No blank canvas point')}""")
    page.mouse.click(*point)


def test_click_preview_preserves_focus_progress_and_delete_retains_materials(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid=seed(c,pid)
        receipt=command(c,pid,'timeline.render',{'delivery':'video_node','nodeId':nid},read(c,pid,nid)['expectedVersions'])
        eventually(lambda:c.snapshot(pid)['jobs'],lambda rows:next(j for j in rows if j['id']==receipt['jobIds'][0])['status']=='succeeded',timeout=40)
        baseline=c.snapshot(pid)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                card=page.get_by_test_id('canvas-node-'+nid);preview=page.get_by_role('region',name='时间线 1 · 时间线预览')
                card.hover();page.wait_for_timeout(300);expect(preview).to_have_count(0)
                click_body(card);expect(card).to_have_class(re.compile('is-selected'));expect(preview.get_by_test_id('timeline-player')).to_be_visible(timeout=15000)
                expect(page.get_by_role('dialog',name='时间线编辑器')).to_have_count(0);expect(page.get_by_test_id('workspace-canvas')).to_be_focused()
                page.mouse.move(1450,900);page.wait_for_timeout(300);expect(preview).to_be_visible()
                preview.hover();preview.get_by_role('button',name='暂停时间线',exact=True).click()
                progress=preview.get_by_role('slider',name='时间线播放进度');progress.fill(str(2*TICKS))
                player=preview.get_by_test_id('timeline-player');player.evaluate("el=>el.dataset.identity='retained'")
                click_body(card);expect(player).to_have_attribute('data-identity','retained');expect(progress).to_have_value(str(2*TICKS));expect(preview.get_by_role('button',name='播放时间线',exact=True)).to_have_count(1)
                card.locator('.timeline-overview-ruler').dblclick(position={'x':8,'y':8});expect(page.get_by_role('dialog',name='时间线编辑器')).to_have_count(0)
                expect(page.get_by_test_id('workspace-canvas')).to_be_focused();page.keyboard.press('Delete')
                expect(card).to_have_count(0);expect(preview).to_have_count(0)
                after=c.snapshot(pid);assert after['assets']==baseline['assets'] and after['resultVersions']==baseline['resultVersions']
                assert errors==[]
            finally:browser.close()
    finally:host.stop()


def test_toolbar_only_editor_entry_close_restore_multiselect_and_locate(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid=seed(c,pid,y=400)
        second=command(c,pid,'timeline.create',{'position':{'x':500,'y':720}},[])['location']['nodeId']
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);card=page.get_by_test_id('canvas-node-'+nid);other=page.get_by_test_id('canvas-node-'+second)
                preview=page.get_by_role('region',name='时间线 1 · 时间线预览');click_body(card);expect(preview).to_be_visible()
                card.get_by_role('button',name='添加时间线节点',exact=True).click();expect(preview).to_have_count(0)
                picker=page.get_by_role('dialog',name='选择时间线素材');expect(picker).to_be_visible();page.keyboard.press('Escape');expect(picker).to_have_count(0);expect(preview).to_have_count(0)
                expect(page.get_by_role('dialog',name='时间线编辑器')).to_have_count(0)
                click_body(card);expect(preview).to_be_visible();transform=page.locator('.react-flow__viewport').get_attribute('style')
                card.get_by_role('button',name='进入时间线编辑器',exact=True).click();editor=page.get_by_role('dialog',name='时间线编辑器');expect(editor).to_be_visible();expect(editor).to_be_focused();expect(preview).to_have_count(0)
                editor.get_by_role('button',name='关闭时间线编辑器').click();expect(editor).to_have_count(0);expect(preview).to_have_count(0)
                expect(card).to_have_class(re.compile('is-selected'));assert page.locator('.react-flow__viewport').get_attribute('style')==transform
                click_body(card);expect(preview).to_be_visible()
                other.locator('.timeline-overview-ruler').click(position={'x':8,'y':8},modifiers=['Control']);expect(preview).to_have_count(0)
                expect(page.locator('.timeline-hover-preview')).to_have_count(0)
                page.get_by_test_id('workspace-canvas').focus();page.keyboard.press('Escape')
                # Locating a single timeline must not autoplay it.
                page.get_by_role('button',name='搜索',exact=True).click();search=page.locator('.node-search');search.get_by_role('button',name='定位节点：时间线 1',exact=True).click();page.keyboard.press('Escape');expect(preview).to_have_count(0)
                click_body(card);expect(preview).to_be_visible();blank(page);expect(preview).to_have_count(0)
                click_body(other);expect(page.get_by_role('region',name='时间线 2 · 时间线预览')).to_be_visible();expect(preview).to_have_count(0)
                page.get_by_test_id('workspace-canvas').focus();page.keyboard.press('Escape');expect(page.locator('.timeline-hover-preview')).to_have_count(0)
                # An empty timeline has the same explicit editor entry.
                page.get_by_role('button',name='平移工具',exact=True).click()
                other.get_by_role('button',name='进入时间线编辑器',exact=True).click();expect(editor).to_be_visible();expect(editor.locator('.timeline-edit-clip')).to_have_count(0)
            finally:browser.close()
    finally:host.stop()


def test_preview_controls_guard_delete_escape_and_real_node_drag_closes_preview(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid=seed(c,pid)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);card=page.get_by_test_id('canvas-node-'+nid);click_body(card)
                preview=page.get_by_role('region',name='时间线 1 · 时间线预览');expect(preview).to_be_visible();preview.hover()
                slider=preview.get_by_role('slider',name='时间线播放进度');slider.focus();page.keyboard.press('Delete');expect(card).to_be_visible()
                page.keyboard.press('Escape');expect(preview).to_have_count(0);expect(page.get_by_test_id('workspace-canvas')).to_be_focused()
                assert len([n for n in c.snapshot(pid)['nodes'] if n['id']==nid])==1
                click_body(card);expect(preview).to_be_visible();before=node(c,pid,nid)['presentation']
                ruler=card.locator('.timeline-overview-ruler').bounding_box();page.mouse.move(ruler['x']+8,ruler['y']+8);page.mouse.down();page.mouse.move(ruler['x']+48,ruler['y']+38,steps=5);page.mouse.up()
                expect(preview).to_have_count(0)
                eventually(lambda:node(c,pid,nid)['presentation'],lambda p:p['x']!=before['x'] or p['y']!=before['y'])
                card.hover();page.wait_for_timeout(300);expect(preview).to_have_count(0)
                card.get_by_role('button',name='添加上游节点',exact=True).click();expect(page.get_by_role('dialog',name='选择时间线素材')).to_be_visible();expect(preview).to_have_count(0)
            finally:browser.close()
    finally:host.stop()
