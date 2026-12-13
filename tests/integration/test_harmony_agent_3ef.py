"""Formal text tasks, Agent waiting and original recovery over Harmony composition."""
import asyncio
from copy import deepcopy
import json
from threading import Event
import time
import httpx
import pytest
from opendirector_contracts import ContractError
from tests.integration.test_harmony_agent_3c import r,model,session,request,wait,script,uid,PAGE
from packages.backend.tests.test_agent_loop import frames,call
from opendirector_local.harmony_request_faults import FAULT


def query(r,pid,name,payload):return r.queries.execute(dict(contractVersion=1,projectId=pid,query=name,payload=payload))


def command(r,pid,name,payload,versions=()):
    return dict(contractVersion=1,projectId=pid,operationId=uid(),command=name,payload=payload,expectedVersions=list(versions))


def submit(r,value):return r.commands.submit(value,origin='ui')


def configured(r,provider='deepseek'):
    m=model(r,provider);pid,s=session(r)
    made=submit(r,command(r,pid,'node.create',dict(kind='text',position={'x':1,'y':2},title='3EF 正式文本任务')))
    assert made['outcome']=='applied',made
    nid=made['location']['nodeId'];base=query(r,pid,'generation.get',{'nodeId':nid})
    saved=submit(r,command(r,pid,'generation.save',dict(nodeId=nid,specId=None,promptParts=[dict(type='text',text='只返回正式生成正文')],
        modelBinding=dict(modelConfigId=m['id'],modelId=m['modelName'],capabilityKey='openai.text.'+provider),parameters={},parameterSchemaKey=None),base['expectedVersions']))
    assert saved['outcome']=='applied',saved
    return pid,s,nid,m


def accepted(r,pid,nid,held=False):
    base=query(r,pid,'generation.get',{'nodeId':nid});value=command(r,pid,'creation.submit',dict(nodeId=nid,specId=base['spec']['id'],source='generation'),base['expectedVersions'])
    token=FAULT.set('hold_task_after_accept' if held else 'none')
    try:receipt=submit(r,value)
    finally:FAULT.reset(token)
    assert receipt['outcome']=='accepted',json.dumps(receipt,ensure_ascii=False,indent=2)
    return value,receipt


def task_done(r,pid,jid):
    until=time.monotonic()+20
    while time.monotonic()<until:
        response=query(r,pid,'job.get',{'jobId':jid})
        if response['task']['job']['status'] in {'succeeded','failed','cancelled'}:return response
        time.sleep(.03)
    raise AssertionError(response)


def cleanup_jobs(r):r.jobs.stop()


@pytest.mark.parametrize('provider',['deepseek','minimax'])
def test_formal_text_job_outputs_and_repeated_original_submission(r,provider):
    pid,s,nid,m=configured(r,provider);r.models.adapter.transport=httpx.MockTransport(lambda _:frames({'content':'正式文本任务生成结果'}))
    try:
        r.jobs.start();value,receipt=accepted(r,pid,nid,held=True);jid=receipt['jobIds'][0]
        task=query(r,pid,'job.get',{'jobId':jid})['task'];assert task['job']['dispatch']['state']=='held'
        resumed=submit(r,command(r,pid,'job.resume',{'jobId':jid},[dict(objectType='job',id=jid,revision=task['job']['revision'])]))
        assert resumed['outcome']=='applied',resumed
        result=task_done(r,pid,jid);assert result['task']['job']['status']=='succeeded',result
        assert len(result['task']['job']['outputs'])==1 and result['adoptions'][0]['outcome']=='adopted'
        assert submit(r,value)==receipt and len(r.projects.read(pid)['jobs'])==1
    finally:cleanup_jobs(r)


def state_until(get,check):
    until=time.monotonic()+20
    while time.monotonic()<until:
        out=get()
        if check(out):return out
        time.sleep(.03)
    raise AssertionError(out)


def test_agent_reads_releases_and_waits_for_formal_task_with_real_receipts(r):
    pid,s,nid,m=configured(r);r.jobs.start();original,receipt=accepted(r,pid,nid,held=True);jid=receipt['jobIds'][0];agent_wire=[];task_wire=[]
    def respond(req):
        body=json.loads(req.content)
        if not body.get('tools'):task_wire.append(body);return frames({'content':'正式生成的任务正文'})
        agent_wire.append(body);n=len(agent_wire)
        if n==1:return call('job_get',dict(jobId=jid))
        if n==2:return call('job_resume',dict(jobId=jid,basisRef=json.loads(body['messages'][-1]['content'])['basisRef']))
        if n==3:return call('await_jobs',dict(jobIds=[jid]))
        return frames({'content':'任务已完成，正式产物已采用。'})
    r.models.adapter.transport=httpx.MockTransport(respond)
    try:
        run=r.text_agent.submit(request(pid,s['sessionId'],'读取并释放待执行任务，再等待正式结果。',m['id']))['run'];out=wait(r,pid,run['runId'])
        assert out['status']=='succeeded',out
        assert len(agent_wire)==4 and len(task_wire)==1 and out['usage']['jobs']==0
        with r.assistant.store.transaction() as db:
            assert r.assistant._records(db,run['runId'],'job_wait')[0]['state']=='completed'
            links=r.assistant._records(db,run['runId'],'operation_link');assert len(links)==1 and links[0]['receipt']['command']=='job.resume'
        assert len(r.projects.read(pid)['jobs'])==len(r.projects.read(pid)['resultVersions'])==1
    finally:cleanup_jobs(r)


@pytest.mark.parametrize('stop_agent',[False,True])
def test_host_wait_is_not_model_polling_and_stop_does_not_cancel_job(r,stop_agent):
    pid,s,nid,m=configured(r);started=Event();release=Event();agent_wire=[];task_wire=[]
    class Waiting(httpx.AsyncByteStream):
        async def __aiter__(self):
            started.set()
            while not release.is_set():await asyncio.sleep(.02)
            yield b'data: {"choices":[{"delta":{"content":"formal task output"}}]}\n\n'
            yield b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
    def respond(req):
        body=json.loads(req.content)
        if not body.get('tools'):task_wire.append(body);return httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=Waiting())
        agent_wire.append(body);return call('await_jobs',dict(jobIds=[jid])) if len(agent_wire)==1 else frames({'content':'已等待任务完成并核对产物。'})
    r.models.adapter.transport=httpx.MockTransport(respond);r.jobs.start()
    try:
        _,receipt=accepted(r,pid,nid);jid=receipt['jobIds'][0];assert started.wait(10)
        run=r.text_agent.submit(request(pid,s['sessionId'],'等待这项正式任务。',m['id']))['run']
        observed=state_until(lambda:r.agent_engine.reconciler.current(pid,run['runId']),lambda v:v['status']=='waiting_jobs')
        before=observed['usage']['activeTimeMs'];time.sleep(.4)
        assert len(agent_wire)==1 and r.agent_engine.reconciler.current(pid,run['runId'])['usage']['activeTimeMs']==before
        if stop_agent:
            r.agent_engine.stop(dict(contractVersion=1,projectId=pid,runId=run['runId']))
            assert wait(r,pid,run['runId'])['status']=='stopped'
            assert not query(r,pid,'job.get',{'jobId':jid})['task']['job']['cancelRequested'] and len(agent_wire)==1
        release.set();assert task_done(r,pid,jid)['task']['job']['status']=='succeeded'
        if not stop_agent:assert wait(r,pid,run['runId'])['status']=='succeeded' and len(agent_wire)==2
        assert len(task_wire)==1
    finally:release.set();cleanup_jobs(r)


def test_held_task_cancel_and_restart_release_do_not_submit_twice(r):
    from opendirector_local.harmony import create_host_runtime
    pid,s,nid,m=configured(r);calls=[];r.models.adapter.transport=httpx.MockTransport(lambda req:(calls.append(req),frames({'content':'once'}))[1]);r.jobs.start()
    original,receipt=accepted(r,pid,nid,held=True);jid=receipt['jobIds'][0];job=query(r,pid,'job.get',{'jobId':jid})['task']['job']
    assert submit(r,command(r,pid,'job.cancel',{'jobId':jid},[dict(objectType='job',id=jid,revision=job['revision'])]))['outcome']=='applied'
    assert not calls and task_done(r,pid,jid)['task']['job']['status']=='cancelled'
    original2,receipt2=accepted(r,pid,nid,held=True);second=receipt2['jobIds'][0]
    r.agent_engine.close();r.jobs.stop();r.projects.close_all()
    new=create_host_runtime(r.paths.files,r.paths.cache,validation_faults=True,model_transport=r.models.adapter.transport)
    try:
        new.jobs.start();assert not calls and submit(new,original2)==receipt2
        current=query(new,pid,'job.get',{'jobId':second})['task'];assert current['actions']['resume']['available']
        assert submit(new,command(new,pid,'job.resume',{'jobId':second},[dict(objectType='job',id=second,revision=current['job']['revision'])]))['outcome']=='applied'
        assert task_done(new,pid,second)['task']['job']['status']=='succeeded' and len(calls)==1
    finally:new.agent_engine.close();new.jobs.stop();new.projects.close_all();new.processes.shutdown()


def test_existing_output_registration_resume_does_not_generate_again(r):
    pid,s,nid,m=configured(r);wire=[];r.models.adapter.transport=httpx.MockTransport(lambda req:(wire.append(req),frames({'content':'already generated output'}))[1]);original_consumer=r.jobs.output_consumer
    r.jobs.output_consumer=lambda *_:(_ for _ in ()).throw(OSError('controlled registration failure'))
    r.jobs.start()
    try:
        _,receipt=accepted(r,pid,nid);jid=receipt['jobIds'][0]
        detail=state_until(lambda:query(r,pid,'job.get',{'jobId':jid}),lambda v:v['task']['job']['status']=='interrupted')
        assert detail['task']['job']['checkpoint']['recovery']['mode']=='register_outputs' and detail['task']['actions']['resume']['available']
        r.jobs.output_consumer=original_consumer
        assert submit(r,command(r,pid,'job.resume',{'jobId':jid},[dict(objectType='job',id=jid,revision=detail['task']['job']['revision'])]))['outcome']=='applied'
        assert task_done(r,pid,jid)['task']['job']['status']=='succeeded' and len(wire)==1
    finally:r.jobs.output_consumer=original_consumer;cleanup_jobs(r)


def test_unknown_remote_text_job_cannot_be_replayed_as_resume(r):
    pid,s,nid,m=configured(r);entered=Event();release=Event();wire=[]
    class Waiting(httpx.AsyncByteStream):
        async def __aiter__(self):
            entered.set()
            while not release.is_set():await asyncio.sleep(.02)
            yield b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
    r.models.adapter.transport=httpx.MockTransport(lambda req:(wire.append(req),httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=Waiting()))[1]);r.jobs.start()
    try:
        _,receipt=accepted(r,pid,nid);jid=receipt['jobIds'][0];assert entered.wait(10)
        r.jobs.begin_stop();detail=query(r,pid,'job.get',{'jobId':jid})
        assert detail['task']['job']['status']=='interrupted' and not detail['task']['actions']['resume']['available'] and not detail['task']['actions']['reconcile']['available']
        assert len(wire)==1 and not r.projects.read(pid)['resultVersions']
    finally:release.set();cleanup_jobs(r)


def interrupted_agent(r):
    model(r);pid,s=session(r);entered=Event()
    class Partial(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
            entered.set()
            while True:await asyncio.sleep(.03)
    r.models.adapter.transport=httpx.MockTransport(lambda _:httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=Partial()))
    run=r.text_agent.submit(request(pid,s['sessionId'],'继续按原要求讨论。'))['run'];assert entered.wait(15)
    r.agent_engine.close();assert r.agent_engine.reconciler.current(pid,run['runId'])['status']=='interrupted'
    return pid,s,run


def test_explicit_agent_resume_retains_original_identity_after_response_loss(r,monkeypatch):
    from opendirector_local.harmony import create_host_runtime
    pid,s,run=interrupted_agent(r);wire=[]
    new=create_host_runtime(r.paths.files,r.paths.cache,validation_faults=True,model_transport=httpx.MockTransport(lambda req:(wire.append(req),frames({'content':'显式恢复后继续讨论。'}))[1]))
    value=dict(contractVersion=1,projectId=pid,runId=run['runId'],requestId=uid());real=new.agent_engine.resume
    def dropped(v):real(v);raise OSError('controlled reply loss after resume acceptance')
    monkeypatch.setattr(new.agent_engine,'resume',dropped)
    try:
        assert not wire and new.agent_engine.thread is None
        checked=new.agent_engine.reconcile(dict(contractVersion=1,projectId=pid,runId=run['runId']));assert checked['recovery']['canResume']
        with pytest.raises(ContractError,match='AGENT_RESUME_UNKNOWN'):new.agent_recovery.resume(value)
        rows=new.agent_recovery.listing(pid,run['runId'])['items'];assert rows[0]['control'] and rows[0]['state']=='accepted'
        assert wait(new,pid,run['runId'])['status']=='succeeded'
        monkeypatch.setattr(new.agent_engine,'resume',real)
        assert new.agent_recovery.resume(value)['run']['runId']==run['runId'] and len(wire)==1
        assert new.agent_recovery.resume(value)['run']['usage']['modelRequests']==2
        wrong=dict(value,runId=uid())
        with pytest.raises(ContractError):new.agent_recovery.resume(wrong)
    finally:new.agent_engine.close();new.jobs.stop();new.projects.close_all();new.processes.shutdown()


def test_resume_refuses_changed_model_without_paid_retry(r):
    from opendirector_local.harmony import create_host_runtime
    pid,s,run=interrupted_agent(r);new=create_host_runtime(r.paths.files,r.paths.cache,validation_faults=True,model_transport=httpx.MockTransport(lambda _:pytest.fail('must not request changed model')))
    try:
        model(new,id=run['model']['modelId'],modelName='changed-alias')
        value=dict(contractVersion=1,projectId=pid,runId=run['runId'],requestId=uid())
        with pytest.raises(ContractError,match='MODEL_CONFIGURATION_CHANGED'):new.agent_recovery.resume(value)
        assert new.agent_recovery.listing(pid,run['runId'])['items'][0]['lastError']=='MODEL_CONFIGURATION_CHANGED'
        assert new.agent_engine.reconciler.current(pid,run['runId'])['usage']['modelRequests']==1
    finally:new.agent_engine.close();new.jobs.stop();new.projects.close_all();new.processes.shutdown()


def test_task_acceptance_response_loss_reconciles_original_receipt_without_new_job(r,monkeypatch):
    pid,s,nid,m=configured(r);base=query(r,pid,'generation.get',{'nodeId':nid})
    original=command(r,pid,'creation.submit',dict(nodeId=nid,specId=base['spec']['id'],source='generation'),base['expectedVersions'])
    retained=r.requests.prepare(original);real=r.commands.submit
    def dropped(value,**kwargs):real(value,**kwargs);raise OSError('controlled accepted reply loss')
    monkeypatch.setattr(r.commands,'submit',dropped)
    with pytest.raises(OSError):r.requests.submit(retained['id'],origin='ui',validation_fault='hold_task_after_accept')
    assert r.requests.get(retained['id'])['state']=='unknown'
    resolved=r.requests.reconcile(retained['id']);assert resolved['state']=='confirmed' and resolved['receipt']['outcome']=='accepted'
    assert len(r.projects.read(pid)['jobs'])==1
    assert r.requests.submit(retained['id'],origin='ui')['receipt']==resolved['receipt']
    assert r.projects.read(pid)['jobs'][0]['dispatch']['state']=='held'


def test_resume_refuses_old_eight_tool_binding_without_compatibility_execution(r):
    from opendirector_local.harmony import create_host_runtime,BASIC_AGENT_TOOLS
    from opendirector_backend.modules.assistant.tools import ToolRegistry
    r.agent_tools.registry=ToolRegistry(r.nodes.catalog,tool_names=BASIC_AGENT_TOOLS,node_create_kinds={'text'})
    pid,s,run=interrupted_agent(r)
    assert len(run['toolCatalog']['toolNames'])==8
    new=create_host_runtime(r.paths.files,r.paths.cache,validation_faults=True,model_transport=httpx.MockTransport(lambda _:pytest.fail('must not replace the accepted catalog')))
    try:
        value=dict(contractVersion=1,projectId=pid,runId=run['runId'],requestId=uid())
        with pytest.raises(ContractError,match='AGENT_TOOL_CATALOG_CHANGED'):new.agent_recovery.resume(value)
        assert new.agent_recovery.listing(pid,run['runId'])['items'][0]['control'] is None
        assert new.agent_engine.reconciler.current(pid,run['runId'])['usage']['modelRequests']==1
    finally:new.agent_engine.close();new.jobs.stop();new.projects.close_all();new.processes.shutdown()
