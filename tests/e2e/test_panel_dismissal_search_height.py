"""Outside task clicks preserve their target; long searches leave the assistant entry usable."""
import re

from playwright.sync_api import expect

from .test_model_settings_chat import provider,workbench
from .test_node_search import create,png,upload,search,panel,preview,row
from .test_assistant_width import assistant
from .test_workbench_layout import settle_layout


def test_tasks_dismiss_on_outside_click_without_consuming_actions_or_focus(workbench):
    client,pid,page,errors=workbench
    nid=create(client,pid,'text','外部点击节点');before=client.snapshot(pid)
    trigger=page.get_by_role('button',name='任务',exact=True);tasks=page.locator('#tasks-panel')
    trigger.click();expect(tasks).to_be_visible()
    trigger.click();expect(tasks).to_have_count(0)
    trigger.click();expect(tasks).to_be_visible()
    page.mouse.click(1000,700);expect(tasks).to_have_count(0)
    trigger.click();page.get_by_test_id('canvas-node-'+nid).click()
    expect(tasks).to_have_count(0)
    expect(page.get_by_test_id('canvas-node-'+nid)).to_have_class(re.compile(r'\bis-selected\b'))
    trigger.click();page.get_by_role('button',name='搜索',exact=True).click()
    expect(tasks).to_have_count(0);expect(panel(page).get_by_label('搜索节点',exact=True)).to_be_focused()
    page.keyboard.press('Escape')
    trigger.click();page.get_by_role('button',name='设置',exact=True).click()
    expect(tasks).to_have_count(0);expect(page.get_by_role('menuitem',name='模型设置',exact=True)).to_be_visible()
    page.keyboard.press('Escape')
    trigger.click();page.get_by_role('button',name='与 AI 对话',exact=True).click()
    expect(tasks).to_have_count(0);expect(assistant(page)).to_be_visible()
    composer=assistant(page).get_by_role('textbox',name='创作想法',exact=True)
    composer.click();composer.fill('保留想法');trigger.click()
    expect(tasks).to_be_visible();expect(assistant(page)).to_be_visible()
    composer.click();expect(tasks).to_have_count(0);expect(composer).to_be_focused();expect(composer).to_have_text('保留想法')
    assert client.snapshot(pid)==before and errors==[]


def test_long_search_matches_task_height_scrolls_and_never_covers_assistant_entry(workbench,tmp_path):
    client,pid,page,errors=workbench
    for index in range(14):create(client,pid,'text',f'搜索节点 {index+1}')
    image=create(client,pid,'image','预览图片');upload(client,pid,image,'image','preview.png',png(24,36))
    before=client.snapshot(pid)
    for width,height in [(1600,1000),(800,600),(390,640)]:
        page.set_viewport_size({'width':width,'height':height});settle_layout(page)
        page.get_by_role('button',name='任务',exact=True).click()
        task_box=page.locator('#tasks-panel').bounding_box()
        search(page);expect(page.locator('#tasks-panel')).to_have_count(0)
        expect(panel(page).locator('[data-search-node]')).to_have_count(15)
        box=panel(page).bounding_box();launcher=page.get_by_role('button',name='与 AI 对话',exact=True)
        entry=launcher.bounding_box()
        assert box['height']<=task_box['height']+1
        assert abs(box['y']+box['height']-(height-84))<1
        assert box['y']+box['height']+10<=entry['y']
        assert launcher.evaluate('el=>{const r=el.getBoundingClientRect();return el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}')
        results=panel(page).locator('.search-results')
        assert results.evaluate('el=>el.scrollHeight>el.clientHeight')
        row(page,image).scroll_into_view_if_needed();row(page,image).hover()
        expect(preview(page).locator('img')).to_be_visible()
        large=preview(page).bounding_box();assert large['y']+large['height']<=height-84+1
        expect(panel(page).get_by_label('搜索节点',exact=True)).to_be_visible()
        page.screenshot(path=str(tmp_path/f'node-search-safe-height-{width}.png'))
        launcher.click();expect(panel(page)).to_have_count(0);expect(assistant(page)).to_be_visible()
        assistant(page).get_by_role('button',name='关闭AI 助手',exact=True).click()
    assert client.snapshot(pid)==before and errors==[]
