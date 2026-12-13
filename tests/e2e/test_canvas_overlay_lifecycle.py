"""Canvas portals leave with their owning view, over both production runtimes."""
import re

from playwright.sync_api import expect

from .test_assistant_selection_preview import app, desktop_agent_web, harmony_agent_web
from .test_motion_editor import setup, open_editor, count
from .test_node_content import settle, png
from .test_node_toolbar import imported
from .test_timeline_editor import read
from tests.support.motion_acceptance import command, query, save_motion
from packages.backend.tests.test_motion import sample


def motion_with_history(h):
    nid=setup(h)
    bundle=sample();bundle['scene']['layers'][0]['label']='第二版图层'
    save_motion(h['client'],h['pid'],nid,bundle)
    h['page'].reload();settle(h['page'])
    return nid


def canvas_overlays_absent(page):
    expect(page.get_by_role('toolbar',name='节点工具栏',exact=True)).to_have_count(0)
    expect(page.locator('.canvas-context-menu,.timeline-picker,.generation-panel')).to_have_count(0)


def test_selected_toolbar_unmounts_and_returns_without_losing_draft_or_selection(app):
    h=app;page=h['page'];nid=motion_with_history(h)
    image=command(h['client'],h['pid'],'node.create',dict(kind='image',title='另一选中节点',position=dict(x=80,y=520)))['location']['nodeId']
    settle(page);card=page.get_by_test_id('canvas-node-'+nid)
    for selected,keyboard in [(nid,False),(image,True)]:
        page.get_by_test_id('canvas-node-'+selected).locator('.node-card-heading').click(position=dict(x=12,y=8))
        toolbar=page.get_by_role('toolbar',name='节点工具栏',exact=True)
        expect(toolbar).to_have_attribute('data-toolbar-node',selected)
        trigger=card.get_by_role('button',name='进入动效编辑器',exact=True)
        if keyboard:trigger.focus();trigger.press('Enter')
        else:trigger.click()
        editor=page.get_by_role('dialog',name='动效编辑器',exact=True)
        expect(editor).to_be_visible();canvas_overlays_absent(page)
        expect(page.get_by_test_id('workspace-canvas')).to_have_attribute('data-suspended','true')
        prompt=editor.get_by_role('textbox',name='动效生成提示词',exact=True)
        expect(prompt).to_have_attribute('aria-readonly','false',timeout=15000)
        if not keyboard:prompt.fill('切换视图仍保留生成草稿')
        else:expect(prompt).to_have_text('切换视图仍保留生成草稿')
        # Editor-owned generation popovers and history must remain usable.
        parameters=editor.get_by_role('button',name='动效参数',exact=True)
        expect(parameters).to_be_enabled(timeout=15000);parameters.click()
        expect(editor.get_by_label('动效参数选择',exact=True)).to_be_visible()
        page.keyboard.press('Escape');expect(editor.get_by_label('动效参数选择',exact=True)).to_have_count(0)
        expect(editor).to_be_visible()
        editor.get_by_role('button',name='动效历史',exact=True).click()
        history=page.get_by_role('dialog',name='节点历史版本',exact=True)
        expect(history).to_be_visible();expect(history.locator('.history-entry')).to_have_count(2)
        page.keyboard.press('Escape');expect(history).to_have_count(0);expect(editor).to_be_visible()
        editor.get_by_role('button',name='关闭动效编辑器',exact=True).click()
        expect(editor).to_have_count(0,timeout=15000)
        expect(toolbar).to_have_attribute('data-toolbar-node',selected)
        expect(page.locator(f'.react-flow__node[data-id="{selected}"]')).to_have_class(re.compile(r'\bselected\b'))
        expect(history).to_have_count(0)
    spec=query(h['client'],h['pid'],'generation.get',nodeId=nid)['spec']
    assert spec['promptParts']==[dict(type='text',text='切换视图仍保留生成草稿')]
    assert count(h,nid)==2 and not h['errors'],h['errors']


def test_canvas_history_closes_on_keyboard_entry_and_does_not_steal_escape(app):
    h=app;page=h['page'];nid=motion_with_history(h);card=page.get_by_test_id('canvas-node-'+nid)
    card.locator('.node-card-heading').click(position=dict(x=12,y=8))
    card.locator('.node-history-trigger').click()
    history=page.get_by_role('dialog',name='节点历史版本',exact=True);expect(history).to_be_visible()
    trigger=card.get_by_role('button',name='进入动效编辑器',exact=True);trigger.focus();trigger.press('Enter')
    editor=page.get_by_role('dialog',name='动效编辑器',exact=True);expect(editor).to_be_visible()
    expect(editor.get_by_role('textbox',name='动效生成提示词',exact=True)).to_have_attribute('aria-readonly','false',timeout=15000)
    expect(history).to_have_count(0);canvas_overlays_absent(page)
    # One Escape now belongs to the active editor, rather than a hidden canvas listener.
    editor.focus();page.keyboard.press('Escape');expect(editor).to_have_count(0,timeout=15000)
    expect(history).to_have_count(0)
    editor=open_editor(h,nid);expect(history).to_have_count(0)
    editor.get_by_role('button',name='关闭动效编辑器',exact=True).click();expect(editor).to_have_count(0,timeout=15000)
    assert count(h,nid)==2 and not h['errors'],h['errors']


def test_timeline_picker_closes_on_keyboard_entry_and_can_add_after_return(app):
    h=app;page=h['page'];c=h['client'];pid=h['pid']
    source=imported(c,pid,'image',png(),'source.png',80,400)
    nid=command(c,pid,'timeline.create',dict(position=dict(x=850,y=180)))['location']['nodeId']
    page.reload();settle(page);page.get_by_role('button',name='适应视图',exact=True).click();page.wait_for_timeout(350)
    card=page.get_by_test_id('canvas-node-'+nid)
    card.get_by_role('button',name='添加时间线节点',exact=True).click()
    picker=page.get_by_role('dialog',name='选择时间线素材',exact=True);expect(picker).to_be_visible()
    expect(picker.get_by_role('option')).to_have_count(1)
    trigger=card.get_by_role('button',name='进入时间线编辑器',exact=True);trigger.focus();trigger.press('Enter')
    editor=page.get_by_role('dialog',name='时间线编辑器',exact=True);expect(editor).to_be_visible()
    expect(picker).to_have_count(0);canvas_overlays_absent(page)
    page.evaluate('id=>window.dispatchEvent(new CustomEvent("opendirector-timeline-picker",{detail:id}))',nid)
    expect(picker).to_have_count(0)
    assert read(c,pid,nid)['document']['data']['visualTrack']['clips']==[]
    editor.focus();page.keyboard.press('Escape');expect(editor).to_have_count(0,timeout=15000)
    expect(picker).to_have_count(0)
    card.get_by_role('button',name='添加时间线节点',exact=True).click();expect(picker).to_be_visible()
    option=picker.get_by_role('option');expect(option).to_be_enabled(timeout=15000);option.click()
    expect(picker).to_have_count(0,timeout=15000)
    expect(card.locator('.timeline-overview-row.is-visual>div')).to_have_count(1,timeout=15000)
    clips=read(c,pid,nid)['document']['data']['visualTrack']['clips']
    assert len(clips)==1 and clips[0]['source']['nodeId']==source
    assert c.snapshot(pid)['jobs']==[] and not h['errors'],h['errors']
