"""Shared authoring UI, actual candidate drawing and checked Job publication."""
import json
from time import monotonic,sleep
from playwright.sync_api import expect
from .test_assistant_selection_preview import app,desktop_agent_web,harmony_agent_web
from .test_motion_editor import setup,open_editor,work,count,field
from tests.support.motion_samples import sample
from packages.backend.tests.motion_author_fixtures import author,canonical
from tests.support.motion_acceptance import query
from tests.e2e.test_agent_web import sse


def test_generate_from_editor_publishes_edits_then_adopts_checked_result_without_closing_editor(app,tmp_path):
    h=app;page=h['page'];good=canonical(sample('brand'))
    if 'runtime' in h:
        # The real Harmony backend uses the shared Chrome port on this development machine.
        # ArkWeb/device acceptance stays separate.
        from packages.backend.tests.test_motion_stage4_frames import desktop
        h['runtime'].jobs.output_consumer.motion_generation.frames=desktop(h['runtime'])
    h['state']['respond']=lambda _:sse(json.dumps(author(good),ensure_ascii=False))
    nid=setup(h);editor=open_editor(h,nid)
    editor.get_by_role('button',name='选择图层 卡片',exact=True).click()
    field(editor,'X（像素）',210)
    assert count(h,nid)==1 and work(h,nid)['working']['dirty']
    selected_frame=editor.get_by_label('动效画面',exact=True).get_attribute('data-motion-frame')
    editor.get_by_role('button',name='返回生成面板',exact=True).click()
    prompt=editor.get_by_role('textbox',name='动效生成提示词',exact=True);prompt.fill('生成品牌图文，保留编辑后的创意。')
    send=editor.get_by_role('button',name='生成动效',exact=True)
    expect(send).to_be_enabled(timeout=20000);send.click()
    until=monotonic()+60
    while monotonic()<until:
        state=work(h,nid)
        if state['bundle']==good and not state['working']['dirty']:break
        page.wait_for_timeout(150)
    assert state['bundle']==good and not state['working']['dirty'],state
    assert count(h,nid)==3  # Initial formal, explicit edited base, one model result.
    assert len(h['requests'])==1
    encoded='\n'.join(message['content'] if isinstance(message['content'],str) else '\n'.join(block.get('text','') for block in message['content']) for message in h['requests'][0]['messages'])
    assert '"x":210' in encoded and '当前正式分镜' in encoded
    expect(editor).to_be_visible();expect(editor.get_by_label('动效画面',exact=True)).to_have_attribute('data-motion-frame',selected_frame)
    expect(editor.get_by_role('button',name='选择图层 品牌卡片',exact=True)).to_be_visible()
    page.screenshot(path=str(tmp_path/'motion-generated-editor.png'))
    editor.get_by_role('button',name='关闭动效编辑器',exact=True).click()
    expect(editor).to_have_count(0,timeout=20000)
    assert count(h,nid)==3 and not h['errors'],h['errors']
