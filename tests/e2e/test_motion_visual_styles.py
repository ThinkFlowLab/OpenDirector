"""Shared style selection and fixed editor layout, with no real model requests."""
from playwright.sync_api import expect
from .test_assistant_selection_preview import app, desktop_agent_web, harmony_agent_web
from .test_motion_editor import setup, open_editor
from .test_generation_panel import open_panel, configuration
from .test_node_content import settle
from ..integration.test_text_generation_transport import configure


def test_style_selection_is_shared_keyboard_accessible_and_keeps_editor_size(app,tmp_path):
    h=app;page=h['page'];configure(h['client'],name='deepseek-flash-with-a-long-model-name')
    nid=setup(h);panel,_=open_panel(page,nid)
    trigger=panel.get_by_role('button',name='动效视觉风格',exact=True)
    expect(trigger).to_have_text('无预设风格');trigger.click()
    menu=panel.get_by_role('dialog',name='动效风格选择',exact=True)
    expect(menu.get_by_role('menuitemradio')).to_have_count(8)
    expect(menu.get_by_role('menuitemradio',name='无预设风格',exact=False)).to_be_focused()
    for _ in range(4):page.keyboard.press('ArrowDown')
    page.keyboard.press('Enter');expect(menu).to_have_count(0)
    expect(trigger).to_have_text('商业发布质感');expect(trigger).to_be_focused()
    editor=open_editor(h,nid);panel=editor.get_by_label('动效生成配置',exact=True)
    trigger=panel.get_by_role('button',name='动效视觉风格',exact=True)
    expect(trigger).to_have_text('商业发布质感');trigger.click()
    menu=panel.get_by_role('dialog',name='动效风格选择',exact=True)
    expect(menu.get_by_role('menuitemradio',name='商业发布质感',exact=False)).to_be_focused()
    page.keyboard.press('Escape');expect(menu).to_have_count(0);expect(trigger).to_be_focused()
    trigger.click();menu.get_by_role('menuitemradio',name='精准数据科普',exact=False).click()
    for width,height in [(2560,1440),(1440,1000),(900,650)]:
        page.set_viewport_size(dict(width=width,height=height));page.wait_for_timeout(100)
        geometry=panel.evaluate('''el=>{
          const b=x=>x.getBoundingClientRect(),row=b(el.querySelector('.motion-generation-main-options')),
            style=b(el.querySelector('.generation-visual-style')),options=b(el.querySelector('.motion-generation-options')),
            status=b(el.querySelector('.generation-save-status')),send=b(el.querySelector('.generation-send'));
          return {secondRow:style.top>=row.bottom,aligned:Math.abs(style.left-row.left)<1,
            statusDelta:Math.abs(status.top+status.height/2-options.top-options.height/2),
            sendDelta:Math.abs(send.top+send.height/2-options.top-options.height/2),
            overflow:el.scrollWidth>el.clientWidth+1};
        }''')
        assert geometry['secondRow'] and geometry['aligned'] and not geometry['overflow'],geometry
        assert geometry['statusDelta']<1 and geometry['sendDelta']<1,geometry
        before=panel.bounding_box();trigger.click();expect(menu).to_be_visible()
        assert panel.bounding_box()==before
        params=panel.get_by_role('button',name='动效参数',exact=True).bounding_box();popup=menu.bounding_box()
        assert popup['y']+popup['height']<=params['y']+1
        page.keyboard.press('Escape')
    page.set_viewport_size(dict(width=1440,height=1000))
    page.screenshot(path=str(tmp_path/'motion-style-editor.png'))
    editor.get_by_role('button',name='关闭动效编辑器',exact=True).click();expect(editor).to_have_count(0,timeout=15000)
    assert configuration(h['client'],h['pid'],nid)['spec']['parameters']['visualStyle']=='explainer'
    assert not h['client'].snapshot(h['pid'])['jobs']
    page.reload();settle(page);panel,_=open_panel(page,nid)
    expect(panel.get_by_role('button',name='动效视觉风格',exact=True)).to_have_text('精准数据科普')
