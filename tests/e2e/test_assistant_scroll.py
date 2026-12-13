"""Persisted long history, native scrolling, explicit layout anchoring and streaming follow."""
import json
from uuid import uuid4
import pytest
from playwright.sync_api import sync_playwright,expect
from opendirector_local.bootstrap import create_runtime
from ..integration.test_task_closure import TaskHost
from .test_node_content import opened,settle
from .test_model_settings_chat import provider,workbench
from .test_assistant_width import open_assistant,assistant
from .test_workbench_layout import settle_layout


def seed_turn(service,pid,sid,index,long=True):
    model=dict(modelId=str(uuid4()),connectionId=str(uuid4()),modelRevision=1,providerId='deepseek',modelName='offline-scroll')
    run=service.accept(dict(contractVersion=1,projectId=pid,sessionId=sid,requestId=str(uuid4()),text=f'第{index}轮：讨论创作方案',references=[],previousRunId=None),model=model,tool_catalog=dict(version='scroll-v1',toolNames=['project_overview']),authorization=dict(mode='read',toolNames=['project_overview']))
    run=service.transition(pid,run['runId'],'running',expected_revision=run['revision'])
    def step():return service.begin_model(pid,run['runId'],dict(contextEpoch=0,messages=[{'role':'user','content':'PRIVATE_CONTEXT_'*1000}],basisRefs=[],skillEvidenceIds=[],toolCatalogVersion='scroll-v1'))
    for k in range(4 if long else 0):
        current=step();calls=service.complete_model(pid,run['runId'],current['id'],response=dict(text=f'步骤{k+1}：'+('核对素材和镜头衔接，保持叙事一致。'*8),reasoning='先分析再执行。',providerFields=dict(finishReason='tool_calls'),usage={}),tools=[dict(providerCallId=str(uuid4()),name='project_overview',arguments='{}',basisRefs=[])])
        service.dispatch_tool(pid,run['runId'],calls[0]['id']);service.settle_tool(pid,run['runId'],calls[0]['id'],status='succeeded',result=dict(status='succeeded',tool='project_overview',data=dict(nodeCount=0)))
    text=f'## 第{index}轮正式回复\n\n'+'\n\n'.join(f'阅读段落{index}-{j}：我们讨论画面构图、人物行动、镜头衔接与音乐节奏，保持主题和视觉风格一致。' for j in range(14 if long else 1))
    current=step();service.complete_model(pid,run['runId'],current['id'],response=dict(text=text,reasoning='核对完成。' if long else '',providerFields=dict(finishReason='stop'),usage={}),tools=[])
    service.finish(pid,run['runId'],status='succeeded',completion='complete',summary=text+'\n\n正式操作结果：测试摘要附加信息')


@pytest.fixture
def long_history(tmp_path):
    r=create_runtime(generation_adapters=());pid=r.projects.create('滚动回归隔离项目')['id'];s=r.assistant;long=s.create_session(pid,'长会话');short=s.create_session(pid,'短会话')
    try:
        for i in range(36):seed_turn(s,pid,long['sessionId'],i+1)
        seed_turn(s,pid,short['sessionId'],1,False)
    finally:r.jobs.stop();r.archives.close();r.processes.shutdown();r.projects.close_all()
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host');c=host.start();c.enter_workspace(pid)
    try:
        with sync_playwright() as p:
            b=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(b);errors=[];requests=[];page.on('pageerror',lambda e:errors.append(str(e)))
                page.evaluate('(v)=>sessionStorage.setItem(v.key,v.sid)',dict(key=f'opendirector:agent:{c.workspace()["projectsRoot"]}:{pid}:selected',sid=long['sessionId']))
                page.on('request',lambda q:requests.append(q.post_data_json) if q.url.endswith('/api/v1/agent/query') else None)
                page.get_by_role('button',name='与 AI 对话',exact=True).click();panel=page.locator('.assistant-panel');expect(panel.locator('.agent-run')).to_have_count(30)
                yield c,pid,page,panel,requests,errors
            finally:b.close()
    finally:host.stop()


@pytest.mark.parametrize('fullscreen',[False,True])
def test_first_history_scroll_has_no_position_rewrites_or_expanding_records(long_history,tmp_path,fullscreen):
    c,pid,page,panel,requests,errors=long_history;before=c.snapshot(pid)
    if fullscreen:panel.get_by_role('button',name='全屏展示 AI 助手',exact=True).click();expect(panel).to_have_attribute('data-display-mode','fullscreen');settle_layout(page)
    page.wait_for_timeout(500);body=panel.locator('.assistant-body');initial=body.evaluate('e=>e.scrollHeight')
    page.evaluate('''()=>{window.historyWrites=[];window.readingHistory=false;document.querySelector('.assistant-body').addEventListener('wheel',e=>{if(e.deltaY<0)readingHistory=true},{capture:true,passive:true});const d=Object.getOwnPropertyDescriptor(Element.prototype,'scrollTop');Object.defineProperty(Element.prototype,'scrollTop',{...d,set(v){if(readingHistory&&this.matches?.('.assistant-body')&&Math.abs(this.scrollTop-v)>1)historyWrites.push({from:this.scrollTop,to:v});return d.set.call(this,v)}})}''')
    box=body.bounding_box();page.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2)
    for _ in range(45):page.mouse.wheel(0,-180);page.wait_for_timeout(25)
    page.wait_for_timeout(400);assert body.evaluate('e=>e.scrollHeight')==initial;assert page.evaluate('historyWrites')==[]
    assert not any(q['query']=='agent.run.events' or q['query']=='agent.run.records' and q['payload']['kind']=='model_step' for q in requests)
    expect(panel.locator('.chat-message--assistant .chat-markdown').first).not_to_contain_text('测试摘要附加信息')
    # Detailed model records stay available, but only one explicit expansion reads them.
    details=panel.locator('.agent-history-process').first;details.locator('summary').first.click();expect(details).to_contain_text('步骤1',timeout=10000)
    model_reads=[q for q in requests if q['query']=='agent.run.records' and q['payload']['kind']=='model_step'];assert len(model_reads)==1
    assert 'PRIVATE_CONTEXT_' not in details.inner_text();details.locator('summary').first.click();details.locator('summary').first.click();page.wait_for_timeout(250)
    assert len([q for q in requests if q['query']=='agent.run.records' and q['payload']['kind']=='model_step'])==1
    # Expanding details at the bottom is a reading action, not a request to follow its tail.
    page.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2);page.mouse.wheel(0,100000);page.wait_for_timeout(150)
    last=panel.locator('.agent-history-process').last;position=last.bounding_box()['y']-body.bounding_box()['y'];last.locator('summary').first.click();expect(last).to_contain_text('步骤1',timeout=10000)
    assert abs(last.bounding_box()['y']-body.bounding_box()['y']-position)<3
    page.screenshot(path=str(tmp_path/'stable-history.png'));assert c.snapshot(pid)==before and not errors


def test_older_page_and_session_switch_preserve_scope_and_reading_position(long_history):
    c,pid,page,panel,requests,errors=long_history;before=c.snapshot(pid);body=panel.locator('.assistant-body');body.evaluate('e=>e.scrollTop=0');page.wait_for_timeout(100)
    old=panel.locator('.agent-run').first;old_id=old.get_attribute('data-agent-run');offset=old.bounding_box()['y']-body.bounding_box()['y']
    panel.get_by_role('button',name='加载较早对话',exact=True).click();expect(panel.locator('.agent-run')).to_have_count(36)
    original=panel.locator('[data-agent-run="'+old_id+'"]');assert abs(original.bounding_box()['y']-body.bounding_box()['y']-offset)<3
    panel.get_by_role('button',name='会话历史',exact=True).click();panel.locator('.assistant-sessions>button').filter(has_text='短会话').click();expect(panel.locator('.agent-run')).to_have_count(1)
    panel.get_by_role('button',name='会话历史',exact=True).click();panel.locator('.assistant-sessions>button').filter(has_text='长会话').click();expect(panel.locator('.agent-run')).to_have_count(30)
    page.wait_for_function('()=>{let e=document.querySelector(".assistant-body");return e.scrollHeight-e.clientHeight-e.scrollTop<2}')
    # An older-page response from the previous session must not enter the new session.
    pending=[]
    def hold(route):
        q=route.request.post_data_json
        if q.get('query')=='agent.session.thread' and q['payload'].get('before') is not None:pending.append(route)
        else:route.continue_()
    page.route('**/api/v1/agent/query',hold);panel.get_by_role('button',name='加载较早对话',exact=True).click();expect(panel.get_by_role('button',name='加载较早对话',exact=True)).to_be_disabled()
    panel.get_by_role('button',name='会话历史',exact=True).click();panel.locator('.assistant-sessions>button').filter(has_text='短会话').click();expect(panel.locator('.agent-run')).to_have_count(1)
    assert len(pending)==1
    try:pending[0].continue_()
    except Exception:pass  # A session change also aborts the old in-flight HTTP read.
    page.wait_for_timeout(300);expect(panel.locator('.agent-run')).to_have_count(1)
    assert c.snapshot(pid)==before and not errors


def test_layout_changes_preserve_the_visible_text_line(long_history):
    c,pid,page,panel,requests,errors=long_history;before=c.snapshot(pid);body=panel.locator('.assistant-body');body.evaluate('e=>e.scrollTop=6000');page.wait_for_timeout(200)
    page.evaluate('''()=>{const b=document.querySelector('.assistant-body'),r=b.getBoundingClientRect();let p=[...b.querySelectorAll('.chat-markdown p')].find(p=>{let a=p.getBoundingClientRect();return a.bottom>r.top+8&&a.top<r.bottom});let a=p.getBoundingClientRect();window.readingLine=document.caretRangeFromPoint(a.left+8,Math.max(a.top+3,r.top+6));window.lineOffset=readingLine.getBoundingClientRect().top-r.top}''')
    panel.get_by_role('button',name='全屏展示 AI 助手',exact=True).click();settle_layout(page)
    drift=page.evaluate('()=>readingLine.getBoundingClientRect().top-document.querySelector(".assistant-body").getBoundingClientRect().top-lineOffset');assert abs(drift)<3,drift
    panel.get_by_role('button',name='恢复最小宽度',exact=True).click();settle_layout(page)
    drift=page.evaluate('()=>readingLine.getBoundingClientRect().top-document.querySelector(".assistant-body").getBoundingClientRect().top-lineOffset');assert abs(drift)<3,drift
    assert c.snapshot(pid)==before and not errors


def test_streaming_follows_bottom_but_does_not_pull_history_reader(workbench):
    c,pid,page,errors=workbench
    c.model_action(dict(contractVersion=1,action='save',operationId=str(uuid4()),expectedRevision=c.model_list()['revision'],config=dict(kind='text',id=None,providerId='deepseek',modelName='slow',keyAction='replace',apiKey='browser-secret'),testToken=None))
    open_assistant(page);panel=assistant(page);editor=panel.get_by_role('textbox',name='创作想法',exact=True);editor.fill('\n'.join(f'历史阅读行{i}' for i in range(100)));panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(panel.get_by_role('button',name='停止执行',exact=True)).to_be_visible()
    expect(panel.get_by_role('button',name='发送消息',exact=True)).to_be_visible(timeout=15000);body=panel.locator('.assistant-body')
    page.wait_for_function('()=>{let e=document.querySelector(".assistant-body");return e.scrollHeight-e.clientHeight-e.scrollTop<2}')
    editor.fill('继续讨论');panel.get_by_role('button',name='发送消息',exact=True).click();expect(panel.get_by_role('button',name='停止执行',exact=True)).to_be_visible()
    page.wait_for_timeout(1100);assert body.evaluate('e=>e.scrollHeight-e.clientHeight-e.scrollTop')<3
    box=body.bounding_box();page.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2);page.mouse.wheel(0,-800);page.wait_for_timeout(200);top=body.evaluate('e=>e.scrollTop');page.wait_for_timeout(1300)
    assert abs(body.evaluate('e=>e.scrollTop')-top)<3;assert body.evaluate('e=>e.scrollHeight-e.clientHeight-e.scrollTop')>100
    page.mouse.wheel(0,100000);page.wait_for_timeout(200);page.wait_for_timeout(1100);assert body.evaluate('e=>e.scrollHeight-e.clientHeight-e.scrollTop')<3
    expect(panel.get_by_role('button',name='发送消息',exact=True)).to_be_visible(timeout=15000);assert not errors
