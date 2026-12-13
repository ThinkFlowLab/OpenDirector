"""Compact task controls and independent assistant state in the actual workbench."""
from uuid import uuid4

from playwright.sync_api import expect
from .test_model_settings_chat import provider,workbench
from .test_assistant_width import assistant,open_assistant,handle,width
from .test_node_content import settle
from .test_workbench_layout import settle_layout


def test_compact_tasks_coexist_resize_escape_and_restore_without_project_changes(workbench,tmp_path):
    client,pid,page,errors=workbench;before=client.snapshot(pid);open_assistant(page)
    composer=assistant(page).get_by_role('textbox',name='创作想法',exact=True);composer.fill('保留这段未发送的想法')
    task_button=page.get_by_role('button',name='任务',exact=True);task_button.click();tasks=page.locator('#tasks-panel')
    expect(tasks).to_be_visible();expect(assistant(page)).to_be_visible();expect(composer).to_have_text('保留这段未发送的想法')
    expect(tasks.get_by_text(before['project']['name'],exact=True)).to_have_count(0)
    heading=tasks.locator('.panel-heading').bounding_box();toolbar=tasks.locator('.task-toolbar').bounding_box()
    assert heading['height']<=54 and toolbar['y']-heading['y']-heading['height']<=2
    refresh=tasks.get_by_role('button',name='刷新任务',exact=True).bounding_box()
    assert toolbar['y']<=refresh['y'] and refresh['y']+refresh['height']<=toolbar['y']+toolbar['height']
    assert tasks.bounding_box()['x']+tasks.bounding_box()['width']+10<=assistant(page).bounding_box()['x']
    original=tasks.bounding_box()['x'];handle(page).focus();handle(page).press('End');width(page,800)
    assert original-tasks.bounding_box()['x']>300
    assert tasks.bounding_box()['x']+tasks.bounding_box()['width']+10<=assistant(page).bounding_box()['x']
    page.screenshot(path=str(tmp_path/'tasks-and-assistant-wide.png'))
    for viewport in [800,360,1600]:
        page.set_viewport_size({'width':viewport,'height':900});settle_layout(page)
        expect(tasks).to_be_visible();expect(assistant(page)).to_be_visible()
        box=tasks.bounding_box();assert box['x']>=0 and box['x']+box['width']<=viewport
        assert page.evaluate('document.documentElement.scrollWidth===innerWidth')
    tasks.get_by_role('button',name='关闭任务',exact=True).focus();page.keyboard.press('Escape')
    expect(tasks).to_have_count(0);expect(assistant(page)).to_be_visible();expect(task_button).to_be_focused()
    page.keyboard.press('Escape');expect(assistant(page)).not_to_be_visible()
    open_assistant(page);task_button.click();expect(tasks).to_be_visible()
    assistant(page).get_by_role('button',name='关闭AI 助手',exact=True).focus();page.keyboard.press('Escape')
    expect(tasks).to_be_visible();expect(assistant(page)).not_to_be_visible()
    open_assistant(page);task_button.click();page.reload();settle(page);settle_layout(page)
    expect(tasks).to_be_visible();expect(assistant(page)).to_be_visible();expect(composer).to_have_text('保留这段未发送的想法')
    page.get_by_role('button',name='画布菜单',exact=True).click();page.get_by_test_id('create-project').click();settle(page)
    expect(tasks).to_have_count(0);expect(assistant(page)).not_to_be_visible()
    client.enter_workspace(pid);page.reload();settle(page)
    expect(tasks).to_have_count(0);expect(assistant(page)).to_be_visible();expect(composer).to_have_text('保留这段未发送的想法')
    assert client.snapshot(pid)==before and errors==[]


def test_opening_tasks_preserves_streaming_reply_and_composer(workbench,provider):
    client,pid,page,errors=workbench;url,calls=provider
    client.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':client.model_list()['revision'],
        'config':{'kind':'text','id':None,'providerId':'deepseek','modelName':'slow','keyAction':'replace','apiKey':'browser-secret'},'testToken':None})
    open_assistant(page);composer=assistant(page).get_by_role('textbox',name='创作想法',exact=True)
    expect(page.get_by_test_id('assistant-model-trigger')).to_contain_text('slow')
    composer.fill('任务面板打开期间继续回复');assistant(page).get_by_role('button',name='发送消息',exact=True).click()
    reply=page.get_by_label('助手回复',exact=True).locator('.chat-message-content:not(.chat-reasoning *)');expect(reply).to_contain_text('部分内容')
    previous=len(reply.inner_text());page.get_by_role('button',name='任务',exact=True).click()
    expect(page.locator('#tasks-panel')).to_be_visible();expect(assistant(page)).to_be_visible()
    page.wait_for_function('(length)=>document.querySelector(".chat-message--assistant .chat-message-content:not(.chat-reasoning *)").textContent.length>length',arg=previous)
    assistant(page).get_by_role('button',name='停止执行',exact=True).click()
    expect(assistant(page).get_by_role('button',name='发送消息',exact=True)).to_be_visible()
    expect(page.locator('#tasks-panel')).to_have_count(0)
    composer.fill('下次继续讨论')
    expect(composer).to_have_text('下次继续讨论');expect(assistant(page)).to_be_visible()
    assert len(calls)==1 and errors==[]
