"""Public HTTP/CLI observation over actual persisted Agent records."""
import asyncio
from copy import deepcopy
import json
import subprocess
import sys
from uuid import uuid4

import httpx
import pytest

from opendirector_contracts import ContractError
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_local.bootstrap import create_runtime
from opendirector_local.transport import create_app


def uid():return str(uuid4())


def seed(runtime):
    s=runtime.assistant
    pid=runtime.projects.create('M8-01 传输验收')['id']
    session=s.create_session(pid)
    run=s.accept(dict(contractVersion=1,projectId=pid,sessionId=session['sessionId'],requestId=uid(),
        text='测试运行记录',references=[],previousRunId=None),
        model=dict(modelId=uid(),connectionId=uid(),modelRevision=1,providerId='deepseek',modelName='controlled-test'),
        tool_catalog=dict(version='test-v1',toolNames=[]),authorization=dict(mode='read',toolNames=[]))
    run=s.transition(pid,run['runId'],'running',expected_revision=run['revision'])
    step=s.begin_model(pid,run['runId'],dict(contextEpoch=0,messages=[{'role':'user','content':'测试'}],
        basisRefs=[],skillEvidenceIds=[],toolCatalogVersion='test-v1'))
    s.save_partial(pid,run['runId'],step['id'],text='尚未完成的回复',reasoning='')
    return pid,session,run


def close(runtime):
    runtime.jobs.stop();runtime.archives.close();runtime.processes.shutdown();runtime.projects.close_all()


def request(pid,name,**payload):
    return dict(contractVersion=1,projectId=pid,query=name,payload=payload)


def test_agent_http_security_empty_state_queries_and_no_fake_executor():
    r=create_runtime(generation_adapters=());app=create_app(r)
    pid=r.projects.create('空白运行查询')['id']
    async def check():
        nonlocal pid
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1') as c:
            value=request(pid,'agent.session.list',after=0,limit=10)
            assert (await c.post('/api/v1/agent/query',json=value)).status_code==401
            c.headers['Authorization']='Bearer '+app.state.host.auth.token
            result=await c.post('/api/v1/agent/query',json=value)
            assert result.status_code==200 and result.json()['items']==[]
            assert result.headers['cache-control']=='no-store'
            assert not r.assistant.store.path.exists()
            for path in ['/api/v1/agent/submit','/api/v1/agent/stop']:
                assert (await c.post(path,json={})).status_code==400
            assert (await c.post('/api/v1/agent/resume',json={})).status_code==400
            assert (await c.post('/api/v1/agent/query',json={**value,'force':True})).status_code==400
            secret=await c.post('/api/v1/agent/query',json={**value,'apiKey':'secret-never-echo'})
            assert secret.status_code==400 and 'secret-never-echo' not in secret.text
            assert (await c.post('/api/v1/agent/query',content='{}',headers={'Content-Type':'text/plain'})).status_code==400
            malformed=await c.post('/api/v1/agent/query',content='{"query":1,"query":2}',headers={'Content-Type':'application/json'})
            assert malformed.status_code==400 and malformed.json()['code']=='DUPLICATE_JSON_KEY'
            pid,session,run=seed(r)
            before=r.projects.read(pid)
            calls=[request(pid,'agent.session.get',sessionId=session['sessionId']),
                request(pid,'agent.session.thread',sessionId=session['sessionId'],before=None,limit=1),
                request(pid,'agent.run.get',runId=run['runId']),
                request(pid,'agent.run.records',runId=run['runId'],kind='model_step',after=0,limit=1),
                request(pid,'agent.run.events',runId=run['runId'],after=0,limit=1),
                request(pid,'agent.session.messages',sessionId=session['sessionId'],after=0,limit=1)]
            for value in calls:
                result=await c.post('/api/v1/agent/query',json=value)
                assert result.status_code==200,result.text
                assert result.json()==r.assistant.query(value)
            missing=await c.post('/api/v1/agent/query',json=request(pid,'agent.run.get',runId=uid()))
            assert missing.status_code==404 and missing.json()['code']=='AGENT_RUN_NOT_FOUND'
            capabilities=(await c.get('/api/v1/capabilities')).json()['capabilities']
            assert len([v for v in capabilities if v['key'].startswith('agent.') and v['kind']=='query' and v['availability']['available']])==8
            assert r.projects.read(pid)==before
    try:asyncio.run(check())
    finally:close(r)


def test_real_cli_and_host_restart_read_same_records_without_resuming():
    r=create_runtime(generation_adapters=())
    pid,session,run=seed(r)
    before=r.projects.read(pid)
    close(r)
    control=HostControl()
    def cli(*args):
        p=subprocess.run([sys.executable,'-m','opendirector_cli','agent',*args,'--project',pid],
            text=True,capture_output=True,timeout=30)
        assert p.returncode==0,(p.stdout,p.stderr)
        return json.loads(p.stdout)
    try:
        control.start(timeout=30)
        assert cli('sessions')['items'][0]['sessionId']==session['sessionId']
        assert cli('session',session['sessionId'])['session']['draft']==dict(parts=[],modelId=None,mode='write')
        assert cli('runs','--session',session['sessionId'])['items'][0]['runId']==run['runId']
        saved=cli('run',run['runId'])['run']
        assert saved['status']=='interrupted' and saved['usage']['modelRequests']==1
        steps=cli('records',run['runId'],'--kind','model_step')['items']
        assert steps[0]['status']=='interrupted' and steps[0]['partialText']=='尚未完成的回复'
        assert len(cli('messages',session['sessionId'])['items'])==1
        events=[];cursor=0
        while True:
            page=cli('events',run['runId'],'--after',str(cursor),'--limit','2')
            events.extend(page['events']);cursor=page['nextSequence']
            if not page['hasMore']:break
        interrupted=next(i for i,event in enumerate(events) if event['type']=='run.interrupted')
        assert not any(event['type'] in {'model.started','tool.dispatched','operation.dispatched'} for event in events[interrupted+1:])
        assert all(event['type']=='run.reconciled' for event in events[interrupted+1:])
        assert LocalClient().snapshot(pid)==before
        control.stop(timeout=20);control.start(timeout=30)
        assert cli('run',run['runId'])['run']==saved
        assert cli('events',run['runId'],'--after',str(cursor))['events']==[]
    finally:control.stop(timeout=20)


@pytest.mark.parametrize('mutation',[
    lambda value:value.update(projectId=uid()),
    lambda value:value['run'].update(runId=uid()),
    lambda value:value['run'].update(projectId=uid()),
])
def test_agent_cli_rejects_wrong_response_scope(monkeypatch,mutation):
    r=create_runtime(generation_adapters=())
    try:
        pid,_,run=seed(r)
        q=request(pid,'agent.run.get',runId=run['runId'])
        reply=deepcopy(r.assistant.query(q));mutation(reply)
        client=LocalClient('http://127.0.0.1:12345',token='test')
        monkeypatch.setattr(client,'_post',lambda *_:reply)
        with pytest.raises(ContractError,match='QUERY_RESPONSE_MISMATCH'):client.agent_query(q)
    finally:close(r)


def test_host_import_does_not_load_agent_sdk():
    p=subprocess.run([sys.executable,'-c',
        'import sys; from opendirector_local.bootstrap import create_runtime; '
        'assert not any(k.startswith("openjiuwen") for k in sys.modules)'],
        text=True,capture_output=True,timeout=15)
    assert p.returncode==0,p.stderr


def test_structured_draft_endpoint_revision_scope_and_strict_fields():
    r=create_runtime(generation_adapters=());app=create_app(r)
    pid=r.projects.create('网页草稿')['id'];session=r.assistant.create_session(pid)
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1') as c:
            request=dict(contractVersion=1,projectId=pid,sessionId=session['sessionId'],expectedRevision=1,
                draft=dict(parts=[dict(type='text',text='保留输入')],modelId=None,mode='write'))
            assert (await c.post('/api/v1/agent/draft',json=request)).status_code==401
            c.headers['Authorization']='Bearer '+app.state.host.auth.token
            result=await c.post('/api/v1/agent/draft',json=request)
            assert result.status_code==200 and result.json()['session']['draft']==request['draft']
            assert result.headers['cache-control']=='no-store'
            assert (await c.post('/api/v1/agent/draft',json=request)).json()['code']=='VERSION_CONFLICT'
            assert (await c.post('/api/v1/agent/draft',json={**request,'projectId':r.projects.create('别的工程')['id']})).status_code==404
            assert (await c.post('/api/v1/agent/draft',json={**request,'draft':'字符串'})).status_code==400
            assert (await c.post('/api/v1/agent/draft',json={**request,'force':True})).status_code==400
    try:asyncio.run(check())
    finally:close(r)


def test_cli_thread_and_structured_draft_use_same_cas_interface(tmp_path):
    from .test_agent_recovery_transport import server,cli
    r=create_runtime(generation_adapters=());pid=r.projects.create('结构化 CLI 草稿')['id']
    try:
        with server(r):
            session=cli('agent','new','--project',pid)['session'];sid=session['sessionId']
            request=dict(contractVersion=1,projectId=pid,sessionId=sid,expectedRevision=session['revision'],draft=dict(parts=[dict(type='text',text='CLI 草稿')],modelId=None,mode='read'))
            path=tmp_path/'draft.json';path.write_text(json.dumps(request,ensure_ascii=False))
            saved=cli('agent','draft','--file',str(path))['session']
            assert saved['revision']==2 and saved['draft']==request['draft']
            thread=cli('agent','thread',sid,'--project',pid,'--limit','2')
            assert thread['session']==saved and thread['items']==[] and thread['nextBefore'] is None
    finally:close(r)
