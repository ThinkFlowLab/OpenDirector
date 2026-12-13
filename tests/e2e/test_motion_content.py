"""Real content edits use the ordinary draft/history editor in both assemblies."""
from playwright.sync_api import expect
from .test_assistant_selection_preview import app,desktop_agent_web,harmony_agent_web
from .test_motion_editor import setup,open_editor,work,count
from tests.support.motion_acceptance import save_motion,query
from tests.support.spatial_samples import sample
from .test_node_content import settle


def test_texture_text_edit_keeps_public_tracks_and_one_close_publication(app):
    h=app;page=h['page'];nid=setup(h,False);save_motion(h['client'],h['pid'],nid,sample('parallax'))
    page.reload();settle(page);editor=open_editor(h,nid)
    editor.get_by_role('button',name='选择图层 透视场景',exact=True).click()
    editor.get_by_role('tab',name='内容',exact=True).click()
    content=editor.get_by_label('内容参数',exact=True);select=content.get_by_label('编辑内容',exact=True)
    option=select.locator('option').filter(has_text='卡片文案').first.get_attribute('value');select.select_option(option)
    text=content.get_by_role('textbox',name='文案',exact=True);expect(text).to_have_value('界面卡片 1')
    canvas=editor.get_by_label('动效画面',exact=True)
    expect(canvas).to_have_attribute('data-motion-frame','0',timeout=15000)
    before=canvas.evaluate('c=>c.toDataURL()')
    text.fill('修改后的中文标题');text.press('Control+Enter')
    expect(editor.get_by_role('status').filter(has_text='工作草稿已保存')).to_be_visible(timeout=15000)
    page.wait_for_function('(before)=>document.querySelector("canvas[aria-label=动效画面]")?.toDataURL()!==before',arg=before)
    value=work(h,nid);assert '修改后的中文标题' in value['bundle']['source'];assert len(value['bundle']['scene']['layers'])==2 and count(h,nid)==1
    editor.get_by_role('button',name='撤销动效编辑',exact=True).click()
    expect(text).to_have_value('界面卡片 1',timeout=15000)
    editor.get_by_role('button',name='重做动效编辑',exact=True).click();expect(text).to_have_value('修改后的中文标题',timeout=15000)
    text.fill('关闭时提交的文案');editor.get_by_role('button',name='关闭动效编辑器',exact=True).click()
    expect(editor).to_have_count(0,timeout=15000);assert count(h,nid)==2
    value=query(h['client'],h['pid'],'motion.get',nodeId=nid,includeProgram=True);assert '关闭时提交的文案' in value['bundle']['source'];assert value['program'].get('fontFingerprint')
