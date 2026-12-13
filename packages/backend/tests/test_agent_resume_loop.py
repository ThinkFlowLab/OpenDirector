"""Resume at real durable boundaries using the real pinned ReAct loop."""
import asyncio
from copy import deepcopy
import importlib.util
import json
from threading import Barrier, Event
from concurrent.futures import ThreadPoolExecutor
import time

import httpx
import pytest

from opendirector_contracts import ContractError
from opendirector_backend.modules.assistant.runtime import AgentRuntime
from .test_agent_loop import h, uid, request, frames, call, script, wait, records

pytestmark=pytest.mark.skipif(importlib.util.find_spec('openjiuwen') is None,reason='requires pinned joint Agent environment')


def seed(h,*,args=None,name='node_create',final=None):
    r=h['r'];s=r.assistant;value=request(h);binding,config=r.agent_engine._model(None)
    tools=r.agent_tools.registry.binding()
    run=s.accept(value['input'],model=binding,tool_catalog=tools,authorization=dict(mode='write',toolNames=tools['toolNames']))
    s.transition(h['pid'],run['runId'],'running',expected_revision=run['revision'])
    step=s.begin_model(h['pid'],run['runId'],dict(contextEpoch=0,messages=[],basisRefs=[],skillEvidenceIds=[],toolCatalogVersion=tools['version']))
    intents=[] if final is not None else [dict(providerCallId='original-call',name=name,arguments=json.dumps(
        dict(kind='text',title='中断前的剧本') if args is None else args),basisRefs=r.agent_tools.registry.basis_refs(args or {}))]
    calls=s.complete_model(h['pid'],run['runId'],step['id'],response=dict(text=final or '',reasoning='原始思考',
        providerFields={'finishReason':'stop' if final is not None else 'tool_calls'},usage={}),tools=intents)
    return run,calls


def resume(h,run,manager=None,cid=None):
    req=dict(contractVersion=1,projectId=h['pid'],runId=run['runId'],requestId=cid or uid())
    return (manager or h['r'].agent_engine).resume(req),req


def test_resume_saved_batch_continues_original_call_then_model(h):
    run,calls=seed(h);h['r'].assistant.interrupt_active()
    def respond(body,n):
        out=json.loads(body['messages'][-1]['content'])
        if n==1:
            assert out['tool']=='node_create' and out['status']=='succeeded'
            assert body['messages'][-2]['reasoning_content']=='原始思考'
            return call('text_save',dict(nodeId=out['location']['nodeId'],basisRef=out['basisRef'],text='恢复后保存的剧本'))
        return frames({'content':'已保存完整剧本。'})
    requests=script(h,respond);accepted,req=resume(h,run);result=wait(h,run)
    assert result['status']=='succeeded',result
    state=h['r'].projects.read(h['pid']);assert len(state['nodes'])==len(state['assets'])==1
    assert result['usage']['modelRequests']==3 and len(requests)==2
    assert records(h,run,'tool_call')[0]['id']==calls[0]['id']
    assert h['r'].agent_engine.resume(req)['run']==result
    assert len(requests)==2 and len(records(h,run,'run_control'))==1


def test_resume_unknown_success_does_not_recreate_node(h,monkeypatch):
    run,calls=seed(h);r=h['r'];original=r.commands.submit
    def lost(*a,**k):original(*a,**k);raise ConnectionError('lost reply')
    with monkeypatch.context() as m:
        m.setattr(r.commands,'submit',lost)
        assert r.agent_tools.execute(h['pid'],run['runId'],calls[0]['id'])['status']=='unknown'
    r.assistant.interrupt_active();original_id=records(h,run,'operation_link')[0]['operationId']
    requests=script(h,lambda *_:frames({'content':'已核对，原节点已经创建。'}))
    resume(h,run);out=wait(h,run)
    assert out['status']=='succeeded' and len(r.projects.read(h['pid'])['nodes'])==1
    assert len(records(h,run,'operation_link'))==1 and records(h,run,'operation_link')[0]['operationId']==original_id
    assert len(requests)==1 and out['usage']['modelRequests']==2


def test_resume_unsubmitted_write_reuses_frozen_identity_and_position(h,monkeypatch):
    run,calls=seed(h);r=h['r']
    with monkeypatch.context() as m:
        def lost(*a,**k):raise ConnectionError('never submitted')
        m.setattr(r.commands,'submit',lost)
        r.agent_tools.execute(h['pid'],run['runId'],calls[0]['id'])
    r.assistant.interrupt_active();before=deepcopy(records(h,run,'operation_link')[0]['envelope'])
    r.commands.submit(dict(contractVersion=1,projectId=h['pid'],operationId=uid(),command='node.create',expectedVersions=[],
        payload=dict(kind='text',position=dict(x=900,y=900),title='用户新节点')),origin='ui')
    script(h,lambda *_:frames({'content':'已完成原创建操作。'}))
    resume(h,run);assert wait(h,run)['status']=='succeeded'
    assert records(h,run,'operation_link')[0]['envelope']==before
    assert len(r.projects.read(h['pid'])['nodes'])==2


def test_resume_cached_final_response_uses_no_additional_model_call(h):
    run,_=seed(h,final='已经完整返回的回复。');h['r'].assistant.interrupt_active()
    requests=script(h,lambda *_:pytest.fail('cached final must not request model'))
    resume(h,run);out=wait(h,run)
    assert out['status']=='succeeded' and out['usage']['modelRequests']==1 and not requests
    assert out['summary']=='已经完整返回的回复。'


def test_partial_stream_host_shutdown_is_resumable_and_does_not_execute_fragments(h):
    r=h['r'];entered=Event()
    class Blocked(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"content":"partial","tool_calls":[{"index":0,"id":"half","function":{"name":"node_create","arguments":"{\\\"kind\\\":"}}]}}]}\n\n'
            entered.set();await asyncio.sleep(60)
    r.models.adapter.transport=httpx.MockTransport(lambda _:httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=Blocked()))
    run=r.agent_engine.submit(request(h))['run'];assert entered.wait(5)
    time.sleep(1.1)
    r.agent_engine.close()
    with r.assistant.store.transaction() as db:parked=r.assistant.store.run(db,h['pid'],run['runId'])
    assert parked['status']=='interrupted' and not parked['stopRequested']
    assert parked['usage']['activeTimeMs']>=1000 and not records(h,run,'tool_call')
    manager=AgentRuntime(r.assistant,r.agent_tools,r.models)
    requests=script(h,lambda *_:frames({'content':'恢复后的完整回复。'}))
    try:
        resume(h,run,manager);out=wait(h,run)
        assert out['status']=='succeeded' and out['usage']['modelRequests']==2
        assert out['usage']['activeTimeMs']>=parked['usage']['activeTimeMs']
        assert [m['role'] for m in requests[0]['messages']]==['system','user']
        assert len(records(h,run,'model_step'))==2 and not r.projects.read(h['pid'])['nodes']
    finally:manager.close()


def test_concurrent_duplicate_resume_requests_accept_one_execution(h):
    run,_=seed(h);h['r'].assistant.interrupt_active();barrier=Barrier(2);cid=uid()
    requests=script(h,lambda *_:frames({'content':'原操作完成。'}))
    def run_resume(_):barrier.wait();return resume(h,run,cid=cid)[0]
    with ThreadPoolExecutor(2) as pool:out=list(pool.map(run_resume,range(2)))
    assert all(v['requestId']==cid for v in out)
    assert wait(h,run)['status']=='succeeded'
    assert len(requests)==1 and len(records(h,run,'run_control'))==1
    assert len(h['r'].projects.read(h['pid'])['nodes'])==1


def test_stop_interrupted_batch_never_requests_model_or_submits(h):
    run,_=seed(h);h['r'].assistant.interrupt_active()
    requests=script(h,lambda *_:pytest.fail('stop cannot request model'))
    out=h['r'].agent_engine.stop(dict(contractVersion=1,projectId=h['pid'],runId=run['runId']))['run']
    assert out['status']=='stopped' and not requests
    assert records(h,run,'tool_call')[0]['status']=='not_executed'
    assert not h['r'].projects.read(h['pid'])['nodes']


def test_resume_keeps_original_model_binding_and_rejects_changes(h):
    run,_=seed(h);r=h['r'];r.assistant.interrupt_active()
    model=r.models.listing()['models'][0]
    asyncio.run(r.models.action(dict(contractVersion=1,action='save',operationId=uid(),expectedRevision=r.models.listing()['revision'],
        config=dict(kind='text',id=model['id'],providerId='deepseek',modelName='changed',keyAction='keep'),testToken=None)))
    with pytest.raises(ContractError,match='MODEL_CONFIGURATION_CHANGED'):resume(h,run)
    assert not records(h,run,'run_control') and not r.projects.read(h['pid'])['nodes']


@pytest.mark.parametrize('budget',['modelRequests','activeTimeMs','wallTimeMs'])
def test_resume_does_not_reset_exhausted_budget(h,budget):
    run,_=seed(h);r=h['r'];r.assistant.interrupt_active()
    with r.assistant.store.transaction(write=True) as db:
        current=r.assistant.store.run(db,h['pid'],run['runId'])
        if budget=='activeTimeMs':current['usage'][budget]=current['budget'][budget]
        elif budget=='modelRequests':current['budget'][budget]=current['usage'][budget]
        else:current['createdAt']='2020-01-01T00:00:00Z'
        r.assistant.store.save_run(db,current)
    requests=script(h,lambda *_:pytest.fail('budget exhaustion cannot request model'))
    with pytest.raises(ContractError,match='AGENT_BUDGET_EXHAUSTED'):resume(h,run)
    with r.assistant.store.transaction() as db:out=r.assistant.store.run(db,h['pid'],run['runId'])
    assert out['status']=='needs_input' and not requests and not r.projects.read(h['pid'])['nodes']
    assert not records(h,run,'run_control')


def test_resume_releases_original_submitter_guard_before_enqueueing(h,monkeypatch):
    run,_=seed(h);h['r'].assistant.interrupt_active()
    original=asyncio.run_coroutine_threadsafe
    def checked(coro,loop):
        def probe():
            with h['r'].assistant.execution_guard(run['runId'],blocking=False) as acquired:return acquired
        with ThreadPoolExecutor(1) as pool:assert pool.submit(probe).result(timeout=2)
        return original(coro,loop)
    monkeypatch.setattr(asyncio,'run_coroutine_threadsafe',checked)
    script(h,lambda *_:frames({'content':'完成。'}))
    resume(h,run)
    assert wait(h,run)['status']=='succeeded'


def test_resume_rejects_stale_text_write_and_preserves_user_content(h):
    run,calls=seed(h);r=h['r'];s=r.assistant
    created=r.agent_tools.execute(h['pid'],run['runId'],calls[0]['id'])
    args=dict(nodeId=created['location']['nodeId'],basisRef=created['basisRef'],text='旧任务想保存的正文')
    step=s.begin_model(h['pid'],run['runId'],dict(contextEpoch=0,messages=[],basisRefs=[],skillEvidenceIds=[],toolCatalogVersion=run['toolCatalog']['version']))
    s.complete_model(h['pid'],run['runId'],step['id'],response=dict(text='',reasoning='',providerFields={},usage={}),tools=[
        dict(providerCallId='save',name='text_save',arguments=json.dumps(args),basisRefs=[created['basisRef']])])
    s.interrupt_active()
    node=r.projects.read(h['pid'])['nodes'][0]
    saved=r.commands.submit(dict(contractVersion=1,projectId=h['pid'],operationId=uid(),command='node.save_text',
        expectedVersions=[dict(objectType='node',id=node['id'],revision=node['revision'])],payload=dict(nodeId=node['id'],
            text='用户后来亲自修改的正文',format='plain',baseResultVersionId=node['currentResultVersionId'],
            baseSelectionRevision=node['selectionRevision'],importToken=None)),origin='ui')
    assert saved['outcome']=='applied';before=r.projects.read(h['pid'])
    requests=script(h,lambda *_:pytest.fail('cannot silently replan over newer user text'))
    resume(h,run);out=wait(h,run)
    assert out['status']=='needs_input' and out['stopReason']=='AGENT_RESUME_CONFLICT'
    assert r.projects.read(h['pid'])==before and not requests
    assert records(h,run,'operation_link')[-1]['receipt']['outcome']=='rejected'
