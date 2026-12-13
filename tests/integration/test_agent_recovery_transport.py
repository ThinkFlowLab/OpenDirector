"""M8-04 HTTP/CLI control, startup reconciliation and actual process failure."""
import asyncio
from contextlib import contextmanager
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

from opendirector_contracts import ContractError
from opendirector_cli.client import LocalClient
from opendirector_connection.discovery import discovery_path
from opendirector_local.bootstrap import create_runtime
from opendirector_local.transport import create_app


def uid():return str(uuid4())


def close(r):
    r.agent_engine.close();r.jobs.stop();r.archives.close();r.processes.shutdown();r.projects.close_all()


def seed(r):
    pid=r.projects.create('M8-04 传输验收')['id'];s=r.assistant;session=s.create_session(pid)
    binding=r.agent_tools.registry.binding()
    state=r.models.generation_state()
    model,_=r.agent_engine._model(None) if state['models'] else (dict(modelId=uid(),connectionId=uid(),modelRevision=1,providerId='deepseek',modelName='controlled'),None)
    run=s.accept(dict(contractVersion=1,projectId=pid,sessionId=session['sessionId'],requestId=uid(),
        text='创建一份剧本',references=[],previousRunId=None),model=model,tool_catalog=binding,authorization=dict(mode='write',toolNames=binding['toolNames']))
    s.transition(pid,run['runId'],'running',expected_revision=run['revision'])
    step=s.begin_model(pid,run['runId'],dict(contextEpoch=0,messages=[],basisRefs=[],skillEvidenceIds=[],toolCatalogVersion=binding['version']))
    call=s.complete_model(pid,run['runId'],step['id'],response=dict(text='',reasoning='原思考',providerFields={},usage={}),tools=[
        dict(providerCallId='seed',name='node_create',arguments='{"kind":"text","title":"恢复剧本"}',basisRefs=[])])[0]
    return pid,run,call


def configure(r):
    asyncio.run(r.models.action(dict(contractVersion=1,action='save',operationId=uid(),expectedRevision=0,
        config=dict(kind='text',id=None,providerId='deepseek',modelName='controlled-recovery',keyAction='replace',apiKey='fake-test-key'),testToken=None)))


@contextmanager
def server(r):
    app=create_app(r);sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    instance=uvicorn.Server(uvicorn.Config(app,log_level='critical',access_log=False,ws='none'))
    thread=Thread(target=lambda:instance.run(sockets=[sock]),daemon=True);thread.start()
    end=time.monotonic()+10
    while not instance.started and time.monotonic()<end:time.sleep(.02)
    assert instance.started
    path=discovery_path(r.paths.application_paths());path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    path.write_text(json.dumps(dict(contractVersion=1,instanceId=app.state.host.instance_id,dataKey=app.state.host.data_key,
        pid=os.getpid(),url=f'http://127.0.0.1:{port}',token=app.state.host.auth.token,
        startedAt=datetime.now(timezone.utc).isoformat().replace('+00:00','Z'),state='ready')))
    path.chmod(0o600)
    try:yield app
    finally:instance.should_exit=True;thread.join(timeout=15);sock.close()


def cli(*args):
    p=subprocess.run([sys.executable,'-m','opendirector_cli',*args],capture_output=True,text=True,timeout=45)
    assert p.returncode==0,(p.stdout,p.stderr)
    return json.loads(p.stdout)


def test_reconcile_http_is_authenticated_read_only_and_does_not_load_framework(monkeypatch):
    r=create_runtime(generation_adapters=());pid,run,call=seed(r);original=r.commands.submit
    def lost(*a,**k):original(*a,**k);raise ConnectionError('lost response')
    with monkeypatch.context() as m:
        m.setattr(r.commands,'submit',lost);r.agent_tools.execute(pid,run['runId'],call['id'])
    r.assistant.interrupt_active();before=r.projects.read(pid);app=create_app(r)
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1') as c:
            request=dict(contractVersion=1,projectId=pid,runId=run['runId'])
            assert (await c.post('/api/v1/agent/reconcile',json=request)).status_code==401
            c.headers['Authorization']='Bearer '+app.state.host.auth.token
            invalid=await c.post('/api/v1/agent/reconcile',json={**request,'apiKey':'never-echo'})
            assert invalid.status_code==400 and 'never-echo' not in invalid.text
            out=await c.post('/api/v1/agent/reconcile',json=request)
            assert out.status_code==200,out.text
            assert out.headers['cache-control']=='no-store' and out.json()['recovery']['completed']==1
            assert out.json()['recovery']['unknown']==0 and r.agent_engine.thread is None
            def unavailable():raise ContractError('AGENT_ENGINE_UNAVAILABLE','not installed')
            monkeypatch.setattr(r.agent_engine,'prepare',unavailable)
            response=await c.post('/api/v1/agent/resume',json={**request,'requestId':uid()})
            assert response.json()['code']=='AGENT_ENGINE_UNAVAILABLE'
            assert r.projects.read(pid)==before
            stopped=await c.post('/api/v1/agent/stop',json=request)
            assert stopped.json()['run']['status']=='stopped' and stopped.json()['run']['completion']=='partial'
            csrf=app.state.host.auth.bootstrap()
            await c.post('/api/v1/session/exchange',json=dict(contractVersion=1,code=csrf),headers={'Origin':'http://127.0.0.1'})
            del c.headers['Authorization']
            for name in ('reconcile','resume'):
                value={**request,'requestId':uid()} if name=='resume' else request
                assert (await c.post('/api/v1/agent/'+name,json=value,headers={'Origin':'http://127.0.0.1'})).status_code==403
    try:asyncio.run(check())
    finally:close(r)


@pytest.mark.skipif(importlib.util.find_spec('openjiuwen') is None,reason='requires pinned Agent environment')
def test_real_cli_reconciles_resumes_and_replays_one_control(h=None):
    r=create_runtime(generation_adapters=());configure(r);pid,run,call=seed(r)
    r.assistant.interrupt_active()
    seen=[]
    def handler(req):
        body=json.loads(req.content);seen.append(body)
        count=sum(m['role']=='tool' for m in body['messages'])
        if count==1:
            result=json.loads(body['messages'][-1]['content'])
            delta={'tool_calls':[dict(index=0,id='save',type='function',function=dict(name='text_save',arguments=json.dumps(dict(
                nodeId=result['location']['nodeId'],basisRef=result['basisRef'],text='CLI 恢复后的正式剧本'))))]}
            reason='tool_calls'
        else:delta={'content':'已保存恢复剧本。'};reason='stop'
        return httpx.Response(200,headers={'Content-Type':'text/event-stream'},content='data: '+json.dumps({'choices':[{'delta':delta}]})+
            '\n\ndata: '+json.dumps({'choices':[{'delta':{},'finish_reason':reason}]})+'\n\ndata: [DONE]\n\n')
    r.models.adapter.transport=httpx.MockTransport(handler)
    try:
        with server(r):
            before=r.projects.read(pid)
            checked=cli('agent','reconcile',run['runId'],'--project',pid)
            assert checked['recovery']['pending']==1 and checked['recovery']['canResume']
            assert r.projects.read(pid)==before and not seen
            cid=uid()
            accepted=cli('agent','resume',run['runId'],'--project',pid,'--request-id',cid)
            assert accepted['requestId']==cid
            end=time.monotonic()+15
            while time.monotonic()<end:
                current=cli('agent','run',run['runId'],'--project',pid)['run']
                if current['finishedAt']:break
                time.sleep(.02)
            assert current['status']=='succeeded',current
            assert len(seen)==2 and len(r.projects.read(pid)['nodes'])==len(r.projects.read(pid)['assets'])==1
            assert cli('agent','resume',run['runId'],'--project',pid,'--request-id',cid)['run']==current
            controls=cli('agent','records',run['runId'],'--project',pid,'--kind','run_control')['items']
            assert len(controls)==1 and controls[0]['request']['requestId']==cid
            assert len(seen)==2
            assert cli('agent','stop',run['runId'],'--project',pid)['run']==current
            assert r.chat.read(pid)['session'] is None
    finally:close(r)


def test_child_crash_after_real_commit_is_reconciled_on_host_startup(tmp_path):
    manifest=tmp_path/'crash.json'
    code='''
import json,os,sys
from uuid import uuid4
from opendirector_local.bootstrap import create_runtime
def uid():return str(uuid4())
r=create_runtime(generation_adapters=());s=r.assistant;pid=r.projects.create('M8-04 进程崩溃')['id'];session=s.create_session(pid)
binding=r.agent_tools.registry.binding()
run=s.accept(dict(contractVersion=1,projectId=pid,sessionId=session['sessionId'],requestId=uid(),text='创建剧本',references=[],previousRunId=None),
 model=dict(modelId=uid(),connectionId=uid(),modelRevision=1,providerId='deepseek',modelName='controlled'),tool_catalog=binding,
 authorization=dict(mode='write',toolNames=binding['toolNames']))
_,lease,_=s.claim_execution(pid,run['runId'],uid())
s.transition(pid,run['runId'],'running',expected_revision=run['revision'])
step=s.begin_model(pid,run['runId'],dict(contextEpoch=0,messages=[],basisRefs=[],skillEvidenceIds=[],toolCatalogVersion=binding['version']))
call=s.complete_model(pid,run['runId'],step['id'],response=dict(text='',reasoning='',providerFields={},usage={}),tools=[
 dict(providerCallId='call',name='node_create',arguments='{"kind":"text"}',basisRefs=[])])[0]
with open(sys.argv[1],'w') as f:json.dump(dict(projectId=pid,runId=run['runId']),f)
original=r.commands.submit
def crash(*a,**k):
 original(*a,**k)
 os._exit(17)
r.commands.submit=crash
with s.execution_scope(run['runId'],lease):r.agent_tools.execute(pid,run['runId'],call['id'])
'''
    child=subprocess.run([sys.executable,'-c',code,str(manifest)],capture_output=True,text=True,timeout=30)
    assert child.returncode==17,(child.stdout,child.stderr)
    value=json.loads(manifest.read_text());pid,rid=value['projectId'],value['runId']
    r=create_runtime(generation_adapters=());r.projects.open(pid);before=r.projects.read(pid)
    assert len(before['nodes'])==1
    try:
        with server(r):
            if r.agent_engine.recovery_thread:r.agent_engine.recovery_thread.join(timeout=10)
            out=cli('agent','reconcile',rid,'--project',pid)
            assert out['run']['status']=='interrupted' and out['recovery']['completed']==1 and out['recovery']['unknown']==0
            links=cli('agent','records',rid,'--project',pid,'--kind','operation_link')['items']
            assert len(links)==1 and links[0]['status']=='settled' and links[0]['receipt']['outcome']=='applied'
            assert r.projects.read(pid)==before and r.agent_engine.active_count==0
            assert out['run']['usage']['modelRequests']==1
            assert cli('agent','stop',rid,'--project',pid)['run']['status']=='stopped'
            assert r.projects.read(pid)==before
    finally:close(r)


def test_lost_resume_admission_keeps_original_control_identity(monkeypatch):
    client=LocalClient('http://127.0.0.1:1',token='test')
    value=dict(contractVersion=1,projectId=uid(),runId=uid(),requestId=uid());before=deepcopy(value)
    def lost(*_,**__):raise ContractError('LOCAL_HOST_UNAVAILABLE','lost')
    monkeypatch.setattr(client,'_post',lost)
    with pytest.raises(ContractError,match='AGENT_RESUME_UNKNOWN') as error:client.agent_action('resume',value)
    assert value==before and value['requestId'] in error.value.message
