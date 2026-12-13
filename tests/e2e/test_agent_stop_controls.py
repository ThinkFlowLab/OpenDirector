"""One composer stop control, real host admission, controlled provider waits."""
import asyncio
from contextlib import contextmanager
import json
from threading import Event
from time import monotonic

import httpx
import pytest
from playwright.sync_api import expect

from .test_agent_web import agent_web,assistant,query,sse


@contextmanager
def held_reply(h):
    release=Event();original=h['state']['respond']
    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            while not release.is_set():await asyncio.sleep(.02)
            yield sse('讨论完成。').encode()
    def respond(_body):
        if 'runtime' in h:return httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=Stream())
        assert release.wait(25)
        return sse('讨论完成。')
    h['state']['respond']=respond
    try:yield
    finally:release.set();h['state']['respond']=original


@pytest.mark.parametrize('result',['accepted','rejected','lost_receipt'])
def test_only_composer_stops_once_and_waits_for_real_result(agent_web,result):
    h=agent_web;page=h['page'];panel,editor=assistant(h);held=[];sent=[]
    if result=='accepted':
        panel.get_by_role('button',name='全屏展示 AI 助手',exact=True).click()
        expect(panel).to_have_attribute('data-display-mode','fullscreen')
    with held_reply(h):
        editor.fill('讨论镜头，不修改画布。');panel.get_by_role('button',name='发送消息',exact=True).click()
        stop=panel.locator('.assistant-composer-toolbar').get_by_role('button',name='停止执行',exact=True)
        expect(stop).to_be_visible(timeout=20000);expect(stop).to_have_attribute('title','停止执行')
        expect(panel.locator('.agent-run').get_by_role('button',name='停止执行',exact=True)).to_have_count(0)
        run=query(h,'agent.run.list',sessionId=None,after=0,limit=10)['items'][0]
        editor.fill('停止时仍保留的新草稿')
        def hold(route):sent.append(route.request.post_data_json);held.append(route)
        page.route('**/api/v1/agent/stop',hold,times=1)
        stop.click()
        pending=panel.locator('.assistant-composer-toolbar').get_by_role('button',name='正在停止',exact=True)
        expect(pending).to_be_disabled();expect(pending).to_have_attribute('aria-busy','true')
        expect(panel.locator('[data-run-status="stopped"]')).to_have_count(0)
        pending.evaluate('(element)=>{for(let i=0;i<5;i++)element.click()}');page.wait_for_timeout(150)
        deadline=monotonic()+5
        while not held and monotonic()<deadline:page.wait_for_timeout(25)
        assert len(held)==len(sent)==1 and sent[0]['runId']==run['runId']
        assert not query(h,'agent.run.get',runId=run['runId'])['run']['stopRequested']
        if result=='accepted':held[0].continue_()
        elif result=='rejected':
            held[0].fulfill(status=503,content_type='application/json',body=json.dumps(dict(contractVersion=1,code='HOST_BUSY',message='受控停止失败',path='/',capability=None)))
            expect(panel.locator('.chat-error')).to_have_text('受控停止失败')
            expect(panel.locator('[data-run-status="stopped"]')).to_have_count(0)
            stop=panel.locator('.assistant-composer-toolbar').get_by_role('button',name='停止执行',exact=True)
            expect(stop).to_be_enabled();stop.click()
        else:
            held[0].fetch();held[0].abort('connectionreset')
        expect(panel.locator('[data-run-status="stopped"]')).to_have_count(1,timeout=20000)
        expect(panel.locator('.assistant-composer-toolbar').get_by_role('button',name='发送消息',exact=True)).to_be_visible()
        expect(editor).to_have_text('停止时仍保留的新草稿')
        assert h['client'].snapshot(h['pid'])['nodes']==[] and h['errors']==[]


def test_other_session_returns_to_original_run_for_composer_stop(agent_web):
    h=agent_web;page=h['page'];panel,editor=assistant(h)
    first=query(h,'agent.session.list',after=0,limit=100)['items'][0]['sessionId']
    panel.get_by_role('button',name='新建会话',exact=True).click();expect(editor).to_have_attribute('aria-readonly','false')
    with held_reply(h):
        editor.fill('保留此会话的运行');panel.get_by_role('button',name='发送消息',exact=True).click()
        expect(panel.get_by_role('button',name='停止执行',exact=True)).to_be_visible(timeout=20000)
        run=query(h,'agent.run.list',sessionId=None,after=0,limit=10)['items'][0]
        panel.get_by_role('button',name='会话历史',exact=True).click();panel.locator('[data-agent-session="'+first+'"]').click()
        expect(panel.locator('.agent-external-running')).to_be_visible()
        expect(panel.get_by_role('button',name='停止执行',exact=True)).to_have_count(0)
        editor.fill('另一会话的草稿')
        panel.get_by_role('button',name='查看运行',exact=True).click()
        stop=panel.locator('.assistant-composer-toolbar').get_by_role('button',name='停止执行',exact=True)
        expect(stop).to_be_enabled();sent=[]
        page.on('request',lambda request:sent.append(request.post_data_json) if request.url.endswith('/api/v1/agent/stop') else None)
        stop.click();expect(panel.locator('[data-run-status="stopped"]')).to_have_count(1,timeout=20000)
        assert len(sent)==1 and sent[0]['runId']==run['runId']
        panel.get_by_role('button',name='会话历史',exact=True).click();panel.locator('[data-agent-session="'+first+'"]').click()
        expect(editor).to_have_text('另一会话的草稿')
        assert h['client'].snapshot(h['pid'])['nodes']==[] and h['errors']==[]


def test_late_stop_receipt_cannot_regress_finished_run_or_target_new_run(agent_web):
    h=agent_web;page=h['page'];panel,editor=assistant(h);held=[];sent=[]
    with held_reply(h):
        editor.fill('第一轮讨论');panel.get_by_role('button',name='发送消息',exact=True).click()
        stop=panel.locator('.assistant-composer-toolbar').get_by_role('button',name='停止执行',exact=True)
        expect(stop).to_be_visible(timeout=20000)
        first=query(h,'agent.run.list',sessionId=None,after=0,limit=10)['items'][0]
        page.on('request',lambda request:sent.append(request.post_data_json['runId']) if request.url.endswith('/api/v1/agent/stop') else None)
        def hold(route):held.append((route,route.fetch()))
        page.route('**/api/v1/agent/stop',hold,times=1);stop.click()
        old=panel.locator('[data-agent-run="'+first['runId']+'"]')
        expect(old).to_have_attribute('data-run-status','stopped',timeout=20000)
        editor.fill('第二轮讨论');panel.get_by_role('button',name='发送消息',exact=True).click()
        expect(panel.locator('[data-agent-run]')).to_have_count(2)
        expect(stop).to_be_enabled();second=next(r for r in query(h,'agent.run.list',sessionId=None,after=0,limit=10)['items'] if r['runId']!=first['runId'])
        old.evaluate("element=>{window.stopRegressions=[];new MutationObserver(()=>{if(element.dataset.runStatus!=='stopped')window.stopRegressions.push(element.dataset.runStatus)}).observe(element,{attributes:true,attributeFilter:['data-run-status']})}")
        assert len(held)==1;route,response=held[0];route.fulfill(response=response)
        page.wait_for_timeout(750)
        assert page.evaluate('window.stopRegressions')==[]
        expect(old).to_have_attribute('data-run-status','stopped');expect(stop).to_be_enabled()
        stop.click();expect(panel.locator('[data-run-status="stopped"]')).to_have_count(2,timeout=20000)
        assert sent==[first['runId'],second['runId']] and h['errors']==[]
