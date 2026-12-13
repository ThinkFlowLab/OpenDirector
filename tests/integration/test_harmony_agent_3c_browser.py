"""Real browser and loopback app; both provider SSE responses are controlled."""
import asyncio
from contextlib import contextmanager
import json
import os
from queue import Queue
from threading import Thread
import time

import httpx
from playwright.sync_api import sync_playwright,expect

from opendirector_local.harmony import create_host_runtime,HarmonyHostPlatform
from opendirector_local.host import run_host
from opendirector_local.host_transport import create_host_app
from opendirector_local.harmony_connection import project_link
from opendirector_connection.discovery import discovery_path,read_private_json
from packages.backend.tests.test_agent_loop import frames,call
from tests.integration.test_harmony_agent_3c import PAGE


@contextmanager
def application(tmp_path,*,before_start=None):
    files=tmp_path/'files';cache=tmp_path/'cache';files.mkdir();cache.mkdir();wire=[];controllers=[];states=Queue()
    r=create_host_runtime(files,cache,validation_faults=True)
    pid=r.projects.create('3C browser project')['id']
    class Slow(httpx.AsyncByteStream):
        async def __aiter__(self):
            for text in ['先讨论雨夜小猫。','保留猫和雨，不写节点。']:
                yield ('data: '+json.dumps({'choices':[{'delta':{'content':text}}]})+'\n\n').encode()
                await asyncio.sleep(.8)
            yield ('data: '+json.dumps({'choices':[{'delta':{},'finish_reason':'stop'}],'usage':{'total_tokens':12}})+'\n\ndata: [DONE]\n\n').encode()
    def respond(req):
        body=json.loads(req.content);wire.append(body)
        users=[m['content'] for m in body['messages'] if m['role']=='user'];text=users[-1]
        if text=='Reply with OK only.':return frames({'content':'OK'})
        if '只讨论' in text:return httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=Slow())
        last=body['messages'][-1]
        if '修改' in text:
            if last['role']!='tool':return call('node_read',{'nodeId':r.projects.read(pid)['nodes'][0]['id']})
            result=json.loads(last['content'])
            if result['tool']=='node_read':return call('text_save',dict(nodeId=result['data']['node']['nodeId'],basisRef=result['basisRef'],text='第二版：小猫在雨停后找到了温暖的家。'))
            return frames({'content':'已修改原节点并保留旧版。'})
        if last['role']!='tool':return call('node_create',dict(kind='text',title='3C 浏览器剧本'))
        result=json.loads(last['content'])
        if result['tool']=='node_create':return call('text_save',dict(nodeId=result['location']['nodeId'],basisRef=result['basisRef'],text='第一版：雨夜的小猫遇到了撑伞的孩子。'))
        return frames({'content':'剧本已保存为正式文本节点。'})
    r.models.adapter.transport=httpx.MockTransport(respond)
    if before_start:r=before_start(r,pid)
    errors=[]
    def serve():
        try:run_host(runtime=r,platform=HarmonyHostPlatform(),app_factory=create_host_app,web_directory=PAGE,
                     on_state=states.put,on_controller=controllers.append,reuse_existing=False)
        except BaseException as error:errors.append(error)
    thread=Thread(target=serve,daemon=True);thread.start()
    try:
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            state=states.get(timeout=30)
            if state['state']=='ready':break
        record=read_private_json(discovery_path(r.paths.application_paths()))
        with httpx.Client(base_url=record['url'],headers={'Authorization':'Bearer '+record['token']},trust_env=False,timeout=10) as client:
            response=client.post('/api/v1/workspace/enter',json={'contractVersion':1,'projectId':pid});assert response.status_code==200,response.text
        yield r,pid,project_link(files,cache)['url'],wire
    finally:
        if controllers:controllers[0].request_stop()
        thread.join(timeout=20)
        assert not thread.is_alive() and not errors,errors


def test_browser_configures_two_models_streams_creates_edits_and_refreshes_without_replay(tmp_path):
    with application(tmp_path) as (r,pid,link,wire),sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox'])
        page=browser.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(link);expect(page.locator('#chat-model-save')).to_be_enabled(timeout=20000)
        page.fill('#chat-model-name','deepseek-flash');page.fill('#chat-key','3c-fixture-secret')
        page.click('#chat-model-test');expect(page.locator('#chat-model-hint')).to_contain_text('连接成功',timeout=20000)
        page.click('#chat-model-save');expect(page.locator('#chat-model-list')).to_contain_text('deepseek-flash',timeout=20000)
        expect(page.locator('#chat-key')).to_have_value('')
        page.click('#chat-model-new');page.select_option('#chat-provider','minimax');page.fill('#chat-model-name','MiniMax-M3.1-Flash');page.fill('#chat-key','3c-fixture-secret')
        page.click('#chat-model-test');expect(page.locator('#chat-model-hint')).to_contain_text('连接成功',timeout=20000)
        page.click('#chat-model-save');expect(page.locator('#chat-model-list')).to_contain_text('MiniMax-M3.1-Flash',timeout=20000)
        page.fill('#chat-session-title','3C 浏览器真实会话');page.click('#chat-new-session');expect(page.locator('#chat-body')).to_be_enabled(timeout=20000)
        page.fill('#chat-body','只讨论雨夜小猫，暂不保存。');page.click('#chat-send')
        expect(page.locator('#chat-thread')).to_contain_text('先讨论雨夜小猫。',timeout=30000)
        expect(page.locator('#chat-thread article').first.locator('p').first).to_contain_text('succeeded',timeout=30000)
        assert not r.projects.read(pid)['nodes']
        expect(page.locator('#chat-body')).to_have_value('',timeout=20000)
        page.fill('#chat-body','请写一段剧本并保存。');page.click('#chat-send')
        expect(page.locator('#chat-thread')).to_contain_text('第一版：雨夜的小猫遇到了撑伞的孩子。',timeout=30000)
        expect(page.locator('#chat-body')).to_have_value('',timeout=20000)
        model=next(m for m in r.models.listing()['models'] if m['providerId']=='minimax')
        page.select_option('#chat-model',model['id']);page.fill('#chat-body','修改原剧本，让结尾更温暖。');page.click('#chat-send')
        expect(page.locator('#chat-thread')).to_contain_text('第二版：小猫在雨停后找到了温暖的家。',timeout=30000)
        expect(page.locator('#chat-body')).to_have_value('',timeout=20000)
        snapshot=r.projects.read(pid);assert len(snapshot['nodes'])==1 and len(snapshot['resultVersions'])==2
        before=len(wire);page.reload();expect(page.locator('#chat-thread')).to_contain_text('第二版：小猫在雨停后找到了温暖的家。',timeout=20000)
        page.wait_for_timeout(1600);assert len(wire)==before and r.projects.read(pid)==snapshot
        page.click('#chat-copy');expect(page.locator('#chat-report')).to_be_visible(timeout=10000)
        raw=page.locator('#chat-report').input_value();report=json.loads(raw)
        assert report['stage']=='3EF' and report['productionAgentExecutionEnabled']
        assert {v['model']['providerId'] for v in report['runs']}=={'deepseek','minimax'}
        assert '3c-fixture-secret' not in raw and not errors,errors
        page.fill('#chat-body','需要保留的未发送草稿')
        with page.expect_response(lambda response:response.url.endswith('/api/v1/agent/draft')) as saved:
            page.click('#chat-draft-save')
        assert saved.value.status==200,saved.value.text()
        assert saved.value.json()['session']['draft']['parts']==[dict(type='text',text='需要保留的未发送草稿')]

        page.reload();expect(page.locator('#chat-body')).to_have_value('需要保留的未发送草稿',timeout=20000)
        assert len(wire)==before
        browser.close()
