"""Resizable assistant: browser preferences, real canvas geometry and controlled local chat."""
from uuid import uuid4

from playwright.sync_api import expect
from .test_prompt_mentions import create
from .test_model_settings_chat import provider,workbench
from .test_node_content import settle
from .test_workbench_layout import settle_layout


def assistant(page):return page.get_by_role('complementary',name='AI 助手',exact=True)
def handle(page):return page.get_by_role('separator',name='调整助手宽度',exact=True)
def open_assistant(page):
    if not assistant(page).is_visible():page.get_by_role('button',name='与 AI 对话',exact=True).click()
    settle_layout(page)
    return assistant(page)


def width(page,value):
    expect(assistant(page)).to_have_css('width',str(value)+'px')


def drag(page,delta,release=True):
    box=handle(page).bounding_box();x=box['x']+box['width']/2;y=box['y']+box['height']/2
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x-delta,y,steps=8)
    if release:page.mouse.up()


def preference(page):
    return page.evaluate('''()=>Object.keys(localStorage).filter(key=>key.startsWith('opendirector:assistant-width:v1:'))
      .map(key=>JSON.parse(localStorage.getItem(key)))''')


def clear_of_tools(page):
    page.wait_for_function('''()=>{
      const panel=document.querySelector('.assistant-panel').getBoundingClientRect();
      const tools=document.querySelector('.workspace-actions').getBoundingClientRect();
      const heading=document.querySelector('.workspace-heading').getBoundingClientRect();
      return tools.left>=0&&tools.right<=innerWidth&&panel.left>=0&&panel.right<=innerWidth&&
        (tools.bottom<=panel.top||tools.right+12<=panel.left)&&heading.right+10<=tools.left;
    }''')


def test_width_bounds_preference_window_clamp_keyboard_and_project_switch(workbench):
    c,pid,page,errors=workbench;before=c.snapshot(pid);open_assistant(page);width(page,420)
    view=page.get_by_test_id('workspace-canvas');viewport=[view.get_attribute('data-viewport-'+k) for k in ['x','y','zoom']]
    right=assistant(page).bounding_box()['x']+420
    drag(page,240,release=False);width(page,660);assert preference(page)==[]
    assert abs(assistant(page).bounding_box()['x']+660-right)<1
    page.mouse.up();assert preference(page)==[{'version':1,'width':660}]
    drag(page,140);width(page,800);clear_of_tools(page)
    drag(page,-380);width(page,420)
    handle(page).focus();handle(page).press('End');width(page,800)
    handle(page).press('ArrowRight');width(page,780)
    handle(page).press('Home');width(page,420)
    handle(page).press('ArrowLeft');width(page,440)
    handle(page).press('End');width(page,800)
    assert c.snapshot(pid)==before
    assert [view.get_attribute('data-viewport-'+k) for k in ['x','y','zoom']]==viewport
    for window,expected in [(800,480),(360,328),(1920,800),(1280,768),(1600,800)]:
        page.set_viewport_size({'width':window,'height':900});width(page,expected);settle_layout(page)
        assert preference(page)==[{'version':1,'width':800}]
        assert page.evaluate('document.documentElement.scrollWidth===innerWidth')
        if window==360:expect(handle(page)).to_have_count(0)
        else:expect(handle(page)).to_have_count(1)
    page.get_by_role('button',name='关闭AI 助手',exact=True).click();open_assistant(page);width(page,800)
    page.reload();settle(page);expect(assistant(page)).to_be_visible();width(page,800)
    page.get_by_role('button',name='画布菜单',exact=True).click();page.get_by_test_id('create-project').click();settle(page)
    page.get_by_role('region',name='选择创作起点',exact=True).get_by_role('button',name='从画布开始').click()
    assert c.workspace()['projectId']!=pid
    open_assistant(page);width(page,800);clear_of_tools(page)
    page.screenshot(path='/tmp/opendirector-assistant-width-wide.png')
    assert errors==[]


def test_canceled_resize_preserves_text_draft_and_does_not_operate_canvas(workbench):
    c,pid,page,errors=workbench;nid=create(c,pid,'text','编辑保护',220);settle(page);open_assistant(page)
    card=page.get_by_test_id('canvas-node-'+nid);card.locator('.node-card-body').dblclick()
    editor=card.get_by_role('textbox',name='正文编辑',exact=True);expect(editor).to_be_focused();editor.fill('尚未提交的正文')
    before=c.snapshot(pid)
    drag(page,160,release=False);width(page,580);page.keyboard.press('Escape');width(page,420);page.mouse.up()
    expect(assistant(page)).to_be_visible();expect(editor).to_have_value('尚未提交的正文');assert c.snapshot(pid)==before
    assert preference(page)==[]
    drag(page,100,release=False);page.evaluate("window.dispatchEvent(new Event('blur'))");page.mouse.up();width(page,420)
    drag(page,100,release=False);handle(page).dispatch_event('pointercancel');page.mouse.up();width(page,420)
    drag(page,120,release=False);page.set_viewport_size({'width':1400,'height':900});page.mouse.up();width(page,420)
    assert preference(page)==[] and c.snapshot(pid)==before
    drag(page,180);width(page,600);expect(editor).to_have_value('尚未提交的正文')
    assert c.snapshot(pid)==before
    editor.press('Escape');expect(editor).to_have_count(0);assert len(c.snapshot(pid)['resultVersions'])==1 and errors==[]


def test_search_and_persistent_notification_follow_actual_assistant_width(workbench):
    c,pid,page,errors=workbench;nid=create(c,pid,'text','查找与提示',220);settle(page);open_assistant(page)
    card=page.get_by_test_id('canvas-node-'+nid);card.locator('.node-card-body').dblclick()
    editor=card.get_by_role('textbox',name='正文编辑',exact=True);editor.fill('保持核对入口');sent=[]
    def lose(route):sent.append(route.request.post_data_json);route.fetch();route.abort('failed')
    page.route('**/api/v1/commands',lose);editor.press('Escape')
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对');page.unroute('**/api/v1/commands',lose)
    toast=page.locator('.canvas-notification').filter(has=page.get_by_role('button',name='核对结果',exact=True));expect(toast).to_be_visible()
    for delta in [180,200,-250]:
        drag(page,delta)
        page.wait_for_function('''()=>{
          const panel=document.querySelector('.assistant-panel').getBoundingClientRect();
          const stack=document.querySelector('.notification-stack').getBoundingClientRect();return stack.right<=panel.left-10;
        }''')
        expect(editor).to_have_value('保持核对入口')
    page.get_by_role('button',name='搜索',exact=True).click();search=page.get_by_role('dialog',name='搜索节点',exact=True)
    expect(search).to_be_visible();before=search.bounding_box()['x'];drag(page,150)
    expect(search).to_be_visible()
    page.wait_for_function('''()=>{
      const panel=document.querySelector('.node-search').getBoundingClientRect();
      const tools=document.querySelector('.workspace-actions').getBoundingClientRect();return Math.abs(panel.right-tools.right)<2;
    }''')
    assert abs(search.bounding_box()['x']-before)>50
    assert len(sent)==1 and len(c.snapshot(pid)['resultVersions'])==1
    search.get_by_role('textbox',name='搜索节点',exact=True).press('Escape')
    toast.get_by_role('button',name='核对结果',exact=True).click();expect(editor).to_have_count(0);settle(page)
    assert errors==[]


def test_streaming_chat_and_composer_survive_resize(workbench,provider):
    c,pid,page,errors=workbench;url,calls=provider
    c.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':c.model_list()['revision'],
        'config':{'kind':'text','id':None,'providerId':'deepseek','modelName':'slow','keyAction':'replace','apiKey':'browser-secret'},'testToken':None})
    open_assistant(page);text=assistant(page).get_by_role('textbox',name='创作想法',exact=True)
    expect(page.get_by_test_id('assistant-model-trigger')).to_contain_text('slow')
    text.fill('拖动中继续回复');assistant(page).get_by_role('button',name='发送消息',exact=True).click()
    content=page.get_by_label('助手回复',exact=True).locator('.chat-message-content:not(.chat-reasoning *)');expect(content).to_contain_text('部分内容')
    previous=content.inner_text();drag(page,250);width(page,670)
    expect(assistant(page).get_by_role('button',name='停止执行',exact=True)).to_be_visible()
    page.wait_for_function('(previous)=>document.querySelector(".chat-message--assistant .chat-message-content:not(.chat-reasoning *)").textContent.length>previous',arg=len(previous))
    assistant(page).get_by_role('button',name='停止执行',exact=True).click()
    expect(assistant(page).get_by_role('button',name='发送消息',exact=True)).to_be_visible()
    text.fill('未发送的想法');drag(page,-100);width(page,570);expect(text).to_have_text('未发送的想法')
    page.get_by_test_id('assistant-model-trigger').click();menu=page.get_by_role('menu',name='对话模型选择',exact=True)
    expect(menu).to_be_visible();bounds=menu.bounding_box();button=page.get_by_test_id('assistant-model-trigger').bounding_box()
    assert bounds['x']>=0 and bounds['x']+bounds['width']<=1600 and bounds['y']+bounds['height']<=button['y']-4
    assert len(calls)==1 and errors==[]
