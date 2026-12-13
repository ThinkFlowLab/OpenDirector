"""The shared desktop/Harmony UI yields idle loading during real editing and playback."""
from time import monotonic
from uuid import uuid4

from playwright.sync_api import expect
from .test_assistant_selection_preview import app, desktop_agent_web, harmony_agent_web
from .test_motion_editor import setup, open_editor
from .test_node_content import settle


def test_activity_hints_cover_idle_input_drag_playback_and_project_switch(app):
    h=app;page=h['page'];hints=[];responses=[]
    page.on('request',lambda request:hints.append(request.post_data_json) if request.url.endswith('/workspace/activity') else None)
    page.on('response',lambda response:responses.append(response.status) if response.url.endswith('/workspace/activity') else None)
    nid=setup(h);editor=open_editor(h,nid);page.mouse.move(20,20)
    def latest(busy,pid=h['pid']):
        deadline=monotonic()+12
        while not hints or hints[-1]['projectId']!=pid or hints[-1]['busy']!=busy:
            assert monotonic()<deadline,hints
            page.wait_for_timeout(100)
    latest(False)
    page.keyboard.press('Shift');latest(True);latest(False)
    page.mouse.move(30,30);page.mouse.down();latest(True)
    page.wait_for_timeout(3500);assert hints[-1]['busy']
    page.mouse.up();latest(False)
    editor.get_by_role('button',name='播放动效',exact=True).click();page.mouse.move(20,20)
    expect(editor.get_by_role('button',name='暂停动效',exact=True)).to_be_visible()
    latest(True);page.wait_for_timeout(3500)
    expect(editor.get_by_role('button',name='暂停动效',exact=True)).to_be_visible()
    assert hints[-1]['busy']  # Playing remains busy after the interaction grace period.
    editor.get_by_role('button',name='暂停动效',exact=True).click();page.mouse.move(20,20);latest(False)
    editor.get_by_role('button',name='关闭动效编辑器',exact=True).click()
    second=h['client'].submit(dict(contractVersion=1,projectId=None,operationId=str(uuid4()),command='project.create',
        expectedVersions=[],payload=dict(name='activity switch')))['projectId']
    # Refresh the project listing through the existing menu, then use its normal switch.
    page.reload();settle(page)
    old_clients={v['clientId'] for v in hints if v['projectId']==h['pid']}
    page.get_by_role('button',name='画布菜单',exact=True).click()
    page.get_by_role('menuitemradio').filter(has_text='activity switch').click()
    expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('activity switch')
    latest(False,second)
    assert any(v['projectId'] is None and v['clientId'] in old_clients for v in hints)
    assert hints[-1]['clientId'] not in old_clients
    assert responses and set(responses)=={200} and h['errors']==[]
