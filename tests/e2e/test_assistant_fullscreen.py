"""Workspace fullscreen retains chat identity and uses acknowledged editor exit."""
import pytest
import re
from uuid import uuid4
from playwright.sync_api import expect
from .test_model_settings_chat import provider,workbench
from .test_assistant_width import assistant,handle,drag,width,open_assistant
from .test_node_content import command,png,settle
from .test_node_toolbar import imported
from .test_timeline_editor import edit,read
from .test_canvas_references import create
from .test_workbench_layout import settle_layout


def expand(page):
    assistant(page).get_by_role('button',name='全屏展示 AI 助手',exact=True).click()
    expect(assistant(page)).to_have_attribute('data-display-mode','fullscreen')
    settle_layout(page)


def geometry(page):
    page.wait_for_function('''()=>{
      const p=document.querySelector('.assistant-panel').getBoundingClientRect();
      const h=document.querySelector('.workspace-heading').getBoundingClientRect(),t=document.querySelector('.workspace-actions').getBoundingClientRect();
      return Math.abs(p.left)<1&&Math.abs(p.right-innerWidth)<1&&Math.abs(p.bottom-innerHeight)<1&&
        (innerWidth>=1640?Math.abs(p.top)<1:p.top>=Math.max(h.bottom,t.bottom)+7);
    }''')
    expect(page.locator('.creation-rail,.viewport-controls').first).to_be_hidden()
    assert page.get_by_test_id('workspace-canvas').evaluate('el=>el.inert')


def test_drag_threshold_modes_buttons_full_coverage_and_fit_on_restore(workbench,tmp_path):
    c,pid,page,errors=workbench
    ids=[create(c,pid,'text',200,150),create(c,pid,'image',1600,950)]
    before=c.snapshot(pid);open_assistant(page)
    page.get_by_label('当前缩放比例',exact=True).select_option('200')
    drag(page,-32);expect(assistant(page)).to_have_attribute('data-display-mode','sidebar');width(page,420)
    drag(page,-33);expect(assistant(page)).to_be_hidden();open_assistant(page);width(page,420)
    drag(page,413,release=False)
    expect(assistant(page).get_by_text('松手全屏',exact=True)).to_be_visible()
    expect(assistant(page)).to_have_attribute('data-display-mode','sidebar')
    page.keyboard.press('Escape');page.mouse.up();width(page,420)
    drag(page,413);expect(assistant(page)).to_have_attribute('data-display-mode','fullscreen');geometry(page)
    expect(handle(page)).to_have_count(0)
    page.screenshot(path=str(tmp_path/'assistant-fullscreen.png'))
    assistant(page).get_by_role('button',name='恢复最小宽度',exact=True).click();width(page,420)
    page.wait_for_function('()=>Number(document.querySelector(".canvas-surface").dataset.viewportZoom)<2')
    for nid in ids:
        page.wait_for_function('''id=>{
          const n=document.querySelector(`[data-node-id="${id}"]`).getBoundingClientRect();
          const a=document.querySelector('.assistant-panel').getBoundingClientRect();
          return n.left>=88&&n.right<a.left-10&&n.top>=84&&n.bottom<innerHeight-60;
        }''',arg=nid)
    assistant(page).get_by_role('button',name='关闭AI 助手',exact=True).click();expect(assistant(page)).to_be_hidden()
    assert c.snapshot(pid)==before and errors==[]


def test_fullscreen_header_tools_narrow_layout_and_explicit_node_location(workbench,tmp_path):
    c,pid,page,errors=workbench;nid=create(c,pid,'text',200,150);before=c.snapshot(pid)
    open_assistant(page);expand(page);geometry(page)
    page.get_by_role('button',name='任务',exact=True).click();expect(page.locator('#tasks-panel')).to_be_visible()
    page.locator('#tasks-panel').click(position={'x':50,'y':25});page.keyboard.press('Escape')
    expect(page.locator('#tasks-panel')).to_have_count(0);expect(assistant(page)).to_have_attribute('data-display-mode','fullscreen')
    page.get_by_role('button',name='素材库',exact=True).click();expect(page.get_by_role('dialog',name='素材库',exact=True)).to_be_visible()
    page.keyboard.press('Escape');expect(assistant(page)).to_have_attribute('data-display-mode','fullscreen')
    page.get_by_role('button',name='设置',exact=True).click();page.get_by_role('menuitem',name='模型设置',exact=True).click()
    expect(page.get_by_role('dialog',name='模型接入',exact=True)).to_be_visible();page.keyboard.press('Escape')
    page.get_by_role('button',name='搜索',exact=True).click()
    search=page.get_by_role('dialog',name='搜索节点',exact=True)
    search.get_by_role('button',name='定位节点：text',exact=True).click()
    expect(assistant(page)).to_have_attribute('data-display-mode','sidebar');width(page,420)
    expect(page.get_by_test_id('canvas-node-'+nid)).to_have_class(re.compile('is-selected'))
    search.get_by_label('搜索节点',exact=True).press('Escape')
    page.set_viewport_size({'width':390,'height':800});settle_layout(page)
    expect(handle(page)).to_have_count(0);expand(page);geometry(page)
    page.screenshot(path=str(tmp_path/'assistant-fullscreen-mobile.png'))
    page.keyboard.press('Escape');expect(assistant(page)).to_have_attribute('data-display-mode','sidebar');width(page,358)
    page.keyboard.press('Escape');expect(assistant(page)).to_be_hidden()
    assert c.snapshot(pid)==before and errors==[]


def test_chat_stream_and_draft_survive_display_modes(workbench,provider):
    c,pid,page,errors=workbench;_,calls=provider
    c.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':c.model_list()['revision'],
        'config':{'kind':'text','id':None,'providerId':'deepseek','modelName':'slow','keyAction':'replace','apiKey':'browser-secret'},'testToken':None})
    open_assistant(page);text=assistant(page).get_by_role('textbox',name='创作想法',exact=True)
    expect(page.get_by_test_id('assistant-model-trigger')).to_contain_text('slow')
    text.fill('模式切换保持回复');assistant(page).get_by_role('button',name='发送消息',exact=True).click()
    content=page.get_by_label('助手回复',exact=True).locator('.chat-message-content:not(.chat-reasoning *)');expect(content).to_contain_text('部分内容')
    page.evaluate('window.chatIdentity=document.querySelector(".assistant-panel")')
    previous=len(content.inner_text());expand(page)
    assert page.evaluate('window.chatIdentity===document.querySelector(".assistant-panel")')
    expect(assistant(page).get_by_role('button',name='停止执行',exact=True)).to_be_visible()
    page.wait_for_function('n=>document.querySelector(".chat-message--assistant .chat-message-content:not(.chat-reasoning *)").textContent.length>n',arg=previous)
    assistant(page).get_by_role('button',name='恢复最小宽度',exact=True).click();width(page,420)
    previous=len(content.inner_text())
    assistant(page).get_by_role('button',name='关闭AI 助手',exact=True).click();expect(assistant(page)).to_be_hidden();open_assistant(page)
    assert page.evaluate('window.chatIdentity===document.querySelector(".assistant-panel")')
    page.wait_for_function('n=>document.querySelector(".chat-message--assistant .chat-message-content:not(.chat-reasoning *)").textContent.length>n',arg=previous)
    assistant(page).get_by_role('button',name='停止执行',exact=True).click();expect(assistant(page).get_by_role('button',name='发送消息',exact=True)).to_be_visible()
    text.fill('未发送的想法');expand(page);expect(text).to_have_text('未发送的想法')
    assistant(page).get_by_role('button',name='恢复最小宽度',exact=True).click();width(page,420)
    assistant(page).get_by_role('button',name='关闭AI 助手',exact=True).click();open_assistant(page)
    expect(text).to_have_text('未发送的想法');assert len(calls)==1
    assert errors==[]


def test_reading_position_and_model_choice_survive_fullscreen(workbench,provider):
    c,pid,page,errors=workbench;_,calls=provider
    c.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':c.model_list()['revision'],
        'config':{'kind':'text','id':None,'providerId':'deepseek','modelName':'model-a','keyAction':'replace','apiKey':'browser-secret'},'testToken':None})
    open_assistant(page);text=assistant(page).get_by_role('textbox',name='创作想法',exact=True)
    expect(page.get_by_test_id('assistant-model-trigger')).to_contain_text('model-a')
    text.fill('\n'.join(f'保留阅读行 {i}' for i in range(250)))
    assistant(page).get_by_role('button',name='发送消息',exact=True).click()
    expect(assistant(page).get_by_role('button',name='发送消息',exact=True)).to_be_visible()
    body=assistant(page).locator('.assistant-body');expect(body.locator('.chat-message')).to_have_count(2)
    body.evaluate('el=>el.scrollTop=400');page.wait_for_function('()=>document.querySelector(".assistant-body").scrollTop===400')
    text.fill('保留输入选区');text.evaluate('el=>{const r=document.createRange();r.setStart(el.firstChild,2);r.setEnd(el.firstChild,5);const s=getSelection();s.removeAllRanges();s.addRange(r);el.dispatchEvent(new Event("pointerup",{bubbles:true}))}')
    expand(page);assert abs(body.evaluate('el=>el.scrollTop')-400)<3
    expect(text).to_have_text('保留输入选区');expect(page.get_by_test_id('assistant-model-trigger')).to_contain_text('model-a')
    assistant(page).get_by_role('button',name='恢复最小宽度',exact=True).click();width(page,420);settle_layout(page)
    assert abs(body.evaluate('el=>el.scrollTop')-400)<3
    assert text.evaluate('el=>{const s=getSelection();return [s.anchorOffset,s.focusOffset]}')==[2,5]
    assert len(calls)==1 and errors==[]


def timeline_setup(c,pid,page):
    image=imported(c,pid,'image',png(160,90),'source.png',40,50)
    nid=command(c,pid,'timeline.create',{'position':{'x':600,'y':450}})['location']['nodeId']
    edit(c,pid,nid,{'key':'add','sourceNodeId':image})
    card=page.get_by_test_id('canvas-node-'+nid)
    card.get_by_role('button',name='进入时间线编辑器',exact=True).click()
    editor=page.get_by_test_id('timeline-editor')
    expect(editor.locator('.timeline-edit-clip')).to_have_count(1)
    page.locator('.timeline-chat-entry').get_by_role('button',name='AI 助手',exact=True).click()
    page.wait_for_function('()=>document.querySelector(".assistant-panel").getAnimations().every(a=>a.playState!=="running")')
    return nid,editor


@pytest.mark.parametrize('cancel',['none','escape','close'],ids=['save-before-fullscreen','escape-cancels-transition','collapse-cancels-transition'])
def test_timeline_fullscreen_waits_for_save_and_can_be_canceled(workbench,cancel):
    c,pid,page,errors=workbench;nid,editor=timeline_setup(c,pid,page);held=[]
    def delay(route):
        if route.request.post_data_json.get('command')=='timeline.edit':held.append(route)
        else:route.continue_()
    page.route('**/api/v1/commands',delay)
    editor.locator('.timeline-source-card').click()
    expect(editor.locator('header small')).to_have_text('正在保存')
    assistant(page).get_by_role('button',name='全屏展示 AI 助手',exact=True).click()
    expect(editor).to_have_attribute('aria-busy','true');expect(assistant(page)).to_have_attribute('data-display-mode','sidebar')
    if cancel=='escape':page.keyboard.press('Escape')
    elif cancel=='close':assistant(page).get_by_role('button',name='关闭AI 助手',exact=True).click()
    if cancel!='none':expect(editor).to_have_attribute('aria-busy','false')
    assert len(held)==1;held[0].continue_()
    if cancel!='none':
        expect(editor.locator('header small')).to_have_text('已保存')
        expect(editor).to_be_visible()
        if cancel=='close':
            expect(assistant(page)).to_be_hidden()
            page.locator('.timeline-chat-entry').get_by_role('button',name='AI 助手',exact=True).click()
        expect(assistant(page)).to_have_attribute('data-display-mode','sidebar');expand(page)
    expect(editor).to_have_count(0);expect(assistant(page)).to_have_attribute('data-display-mode','fullscreen');geometry(page)
    assert len(read(c,pid,nid)['document']['data']['visualTrack']['clips'])==2
    assistant(page).get_by_role('button',name='恢复最小宽度',exact=True).click();width(page,420)
    expect(editor).to_have_count(0);assert errors==[]


def test_timeline_save_failure_preserves_editor_until_retry(workbench):
    c,pid,page,errors=workbench;nid,editor=timeline_setup(c,pid,page);sent=[]
    def fail(route):
        if route.request.post_data_json.get('command')=='timeline.edit':sent.append(route.request.post_data_json);route.abort('failed')
        else:route.continue_()
    page.route('**/api/v1/commands',fail);editor.locator('.timeline-source-card').click()
    expect(editor.locator('header small')).to_have_text('保存失败')
    assistant(page).get_by_role('button',name='全屏展示 AI 助手',exact=True).click()
    expect(page.locator('.notification-message').filter(has_text='再展开 AI 助手')).to_be_visible()
    expect(editor).to_be_visible();expect(assistant(page)).to_have_attribute('data-display-mode','sidebar')
    page.unroute('**/api/v1/commands',fail);editor.get_by_role('button',name='重试保存',exact=True).click()
    expect(editor.locator('header small')).to_have_text('已保存');expand(page);expect(editor).to_have_count(0)
    assert len(read(c,pid,nid)['document']['data']['visualTrack']['clips'])==2 and len(sent)==1 and errors==[]


def test_fullscreen_does_not_leak_across_refresh_or_project_switch(workbench):
    c,pid,page,errors=workbench;before=c.snapshot(pid);open_assistant(page);expand(page)
    page.reload();settle(page);expect(assistant(page)).to_have_attribute('data-display-mode','sidebar');width(page,420)
    expand(page)
    page.get_by_role('button',name='画布菜单',exact=True).click();page.get_by_test_id('create-project').click();settle(page)
    page.get_by_role('region',name='选择创作起点',exact=True).get_by_role('button',name='从画布开始').click()
    page.wait_for_function('()=>!document.querySelector(".workbench").classList.contains("workbench--assistant-fullscreen")')
    assert c.workspace()['projectId']!=pid
    open_assistant(page);expect(assistant(page)).to_have_attribute('data-display-mode','sidebar');width(page,420)
    assert c.snapshot(pid)==before and errors==[]


def test_mode_transition_has_intermediate_frames_and_honors_reduced_motion(workbench):
    c,pid,page,errors=workbench;before=c.snapshot(pid);open_assistant(page)
    page.emulate_media(reduced_motion='no-preference')
    frames=page.evaluate('''async()=>{
      const panel=document.querySelector('.assistant-panel');
      panel.querySelector('[aria-label="全屏展示 AI 助手"]').click();
      const frames=[],start=performance.now();
      while(performance.now()-start<450){await new Promise(requestAnimationFrame);const r=panel.getBoundingClientRect();frames.push({width:r.width,top:r.top})}
      return frames;
    }''')
    geometry(page)
    assert any(421<f['width']<1599 for f in frames),frames
    assert any(19<f['top']<83 for f in frames),frames
    assistant(page).get_by_role('button',name='恢复最小宽度',exact=True).click();width(page,420);settle_layout(page)
    page.emulate_media(reduced_motion='reduce');expand(page);geometry(page)
    expect(assistant(page)).to_have_css('transition-duration','0s')
    assert c.snapshot(pid)==before and errors==[]
