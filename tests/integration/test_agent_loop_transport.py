"""M8-03 public API, real CLI process, startup and command handoff."""
import asyncio
from copy import deepcopy
from datetime import datetime, timezone
import importlib.util
import json
import os
import socket
import subprocess
import sys
from threading import Thread
import time
from uuid import uuid4

import httpx
import pytest
import uvicorn

from opendirector_cli.client import LocalClient
from opendirector_connection.discovery import discovery_path
from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime
from opendirector_local.transport import create_app


def uid():return str(uuid4())


def cleanup(r):
    r.agent_engine.close();r.jobs.stop();r.archives.close();r.processes.shutdown();r.projects.close_all()


def test_new_routes_validate_security_structure_and_missing_engine_without_accepting(monkeypatch):
    r=create_runtime(generation_adapters=());app=create_app(r)
    pid=r.projects.create('M8-03 准入校验')['id']
    def unavailable():raise ContractError('AGENT_ENGINE_UNAVAILABLE','test unavailable')
    monkeypatch.setattr(r.agent_engine,'prepare',unavailable)
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1') as c:
            assert (await c.post('/api/v1/agent/session',json={})).status_code==401
            c.headers['Authorization']='Bearer '+app.state.host.auth.token
            new=await c.post('/api/v1/agent/session',json=dict(contractVersion=1,projectId=pid,title='新对话'))
            assert new.status_code==200 and new.headers['cache-control']=='no-store'
            session=new.json()['session']
            value=dict(contractVersion=1,modelId=None,mode='read',input=dict(contractVersion=1,projectId=pid,
                sessionId=session['sessionId'],requestId=uid(),text='分析',references=[],previousRunId=None))
            invalid=await c.post('/api/v1/agent/submit',json={**value,'apiKey':'never-echo'})
            assert invalid.status_code==400 and 'never-echo' not in invalid.text
            assert (await c.post('/api/v1/agent/submit',json=value)).json()['code']=='AGENT_ENGINE_UNAVAILABLE'
            runs=await c.post('/api/v1/agent/query',json=dict(contractVersion=1,projectId=pid,query='agent.run.list',
                payload=dict(sessionId=None,after=0,limit=10)))
            assert runs.json()['items']==[]
            assert (await c.post('/api/v1/agent/stop',json=dict(contractVersion=1,projectId=pid,runId=uid()))).status_code==404
            assert (await c.post('/api/v1/agent/resume',json={})).status_code==400
            csrf=app.state.host.auth.bootstrap()
            origin='http://127.0.0.1'
            exchange=await c.post('/api/v1/session/exchange',json=dict(contractVersion=1,code=csrf),headers={'Origin':origin})
            assert exchange.status_code==200
            del c.headers['Authorization']
            assert (await c.post('/api/v1/agent/session',json=dict(contractVersion=1,projectId=pid,title='拒绝'),headers={'Origin':origin})).status_code==403
    try:asyncio.run(check())
    finally:cleanup(r)


@pytest.mark.skipif(importlib.util.find_spec('openjiuwen') is None,reason='requires pinned Agent environment')
def test_real_cli_creates_submits_observes_stops_and_hands_off_public_content(tmp_path):
    r=create_runtime(generation_adapters=())
    pid=r.projects.create('M8-03 CLI 交接')['id']
    asyncio.run(r.models.action(dict(contractVersion=1,action='save',operationId=uid(),expectedRevision=0,
        config=dict(kind='text',id=None,providerId='deepseek',modelName='controlled-cli',keyAction='replace',apiKey='fake-cli-key'),testToken=None)))
    def handler(req):
        body=json.loads(req.content)
        count=len([m for m in body['messages'] if m['role']=='tool'])
        if count==0:
            delta={'tool_calls':[dict(index=0,id='create',type='function',function=dict(name='node_create',arguments='{"kind":"text","title":"CLI 剧本"}'))]}
        elif count==1:
            out=json.loads(body['messages'][-1]['content'])
            delta={'tool_calls':[dict(index=0,id='save',type='function',function=dict(name='text_save',arguments=json.dumps(
                dict(nodeId=out['location']['nodeId'],basisRef=out['basisRef'],text='真实公共命令保存的 CLI 剧本'))))]}
        else:delta={'content':'已保存。'}
        finish='tool_calls' if count<2 else 'stop'
        return httpx.Response(200,headers={'Content-Type':'text/event-stream'},content=
            'data: '+json.dumps({'choices':[{'delta':delta}]})+'\n\ndata: '+json.dumps({'choices':[{'delta':{},'finish_reason':finish}]})+'\n\ndata: [DONE]\n\n')
    r.models.adapter.transport=httpx.MockTransport(handler)
    app=create_app(r)
    sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,log_level='critical',access_log=False,ws='none'))
    thread=Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
    deadline=time.monotonic()+10
    while not server.started and time.monotonic()<deadline:time.sleep(.02)
    assert server.started
    paths=r.paths.application_paths();record=discovery_path(paths)
    record.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    record.write_text(json.dumps(dict(contractVersion=1,instanceId=app.state.host.instance_id,dataKey=app.state.host.data_key,
        pid=os.getpid(),url=f'http://127.0.0.1:{port}',token=app.state.host.auth.token,
        startedAt=datetime.now(timezone.utc).isoformat().replace('+00:00','Z'),state='ready')))
    record.chmod(0o600)
    def cli(*args,input=None):
        value=subprocess.run([sys.executable,'-m','opendirector_cli',*args],text=True,input=input,capture_output=True,timeout=40)
        assert value.returncode==0,(value.stdout,value.stderr)
        return json.loads(value.stdout)
    try:
        session=cli('agent','new','--project',pid,'--title','CLI 创作')['session']
        request=dict(contractVersion=1,modelId=None,mode='write',input=dict(contractVersion=1,projectId=pid,
            sessionId=session['sessionId'],requestId=uid(),text='写一个剧本',references=[],previousRunId=None))
        run=cli('agent','submit','--file','-',input=json.dumps(request))['run']
        deadline=time.monotonic()+12
        while time.monotonic()<deadline:
            current=cli('agent','run',run['runId'],'--project',pid)['run']
            if current['finishedAt']:break
            time.sleep(.05)
        assert current['status']=='succeeded',current
        assert current['origin']=='cli'
        links=cli('agent','records',run['runId'],'--project',pid,'--kind','operation_link')['items']
        assert [l['envelope']['command'] for l in links]==['node.create','node.save_text']
        assert cli('agent','stop',run['runId'],'--project',pid)['run']==current
        assert cli('agent','submit','--file','-',input=json.dumps(request))['run']==current
        messages=cli('agent','messages',session['sessionId'],'--project',pid)['items']
        assert len(messages)==2
        assert cli('agent','events',run['runId'],'--project',pid)['latestSequence']>0
        state=LocalClient().snapshot(pid);node=state['nodes'][0]
        assert len(state['assets'])==1 and not state['jobs']
        original=dict(contractVersion=1,projectId=pid,command='node.rename',operationId=uid(),
            expectedVersions=[dict(objectType='node',id=node['id'],revision=node['revision'])],payload=dict(nodeId=node['id'],title='人工接手'))
        assert cli('command','submit','--file','-',input=json.dumps(original))['outcome']=='applied'
        assert LocalClient().snapshot(pid)['nodes'][0]['title']=='人工接手'
        assert cli('agent','run',run['runId'],'--project',pid)['run']==current
        assert r.chat.read(pid)['session'] is None
    finally:
        server.should_exit=True;thread.join(timeout=15);sock.close();cleanup(r)


def test_cli_rejects_malformed_agent_request_without_echoing_secrets():
    result=subprocess.run([sys.executable,'-m','opendirector_cli','agent','submit','--file','-','--url','http://127.0.0.1:1'],
        input=json.dumps(dict(apiKey='hidden-key')),text=True,capture_output=True,timeout=20)
    assert result.returncode!=0 and 'hidden-key' not in result.stderr


def test_cli_preserves_original_request_identity_on_lost_admission(monkeypatch):
    client=LocalClient('http://127.0.0.1:1',token='test')
    value=dict(contractVersion=1,modelId=None,mode='write',input=dict(contractVersion=1,projectId=uid(),sessionId=uid(),requestId=uid(),
        text='写剧本',references=[],previousRunId=None))
    def lost(*_,**__):raise ContractError('LOCAL_HOST_UNAVAILABLE','lost')
    monkeypatch.setattr(client,'_post',lost)
    before=deepcopy(value)
    with pytest.raises(ContractError,match='AGENT_ACCEPTANCE_UNKNOWN'):client.agent_action('submit',value)
    assert value==before
