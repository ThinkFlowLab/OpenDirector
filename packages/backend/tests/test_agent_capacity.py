"""Shared request limits do not create fictitious Agent model dispatches."""
from dataclasses import replace
from time import monotonic,sleep
import pytest
from opendirector_backend.modules.assistant.rules import DEFAULT_BUDGET
from .test_agent_loop import h,request,script,frames,records,wait,pytestmark


def waiting(r):
    deadline=monotonic()+10
    while monotonic()<deadline:
        with r.jobs.resources.condition:
            if r.jobs.resources.waiters:return
        sleep(.02)
    pytest.fail('Agent did not reach shared request admission')


def test_agent_waits_before_dispatch_and_model_timeout_starts_after_capacity(h):
    r=h['r'];r.jobs.resources.policy=replace(r.jobs.resources.policy,model_requests=1)
    r.agent_engine.budget={**DEFAULT_BUDGET,'modelTimeoutMs':1500}
    calls=script(h,lambda *_:frames({'content':'容量已释放。'}))
    lease=r.jobs.resources.try_acquire({'model':1},'other-model')
    try:
        run=r.agent_engine.submit(request(h,'只讨论，不修改工程。',mode='read'))['run']
        waiting(r);sleep(1.7)
        assert not records(h,run,'model_step') and not calls
    finally:lease.close()
    result=wait(h,run)
    assert result['status']=='succeeded' and result['usage']['modelRequests']==1,(result['status'],result['stopReason'],records(h,run,'model_step'))
    assert len(calls)==1 and not any(r.jobs.resources.used.values())


def test_stopping_agent_while_waiting_does_not_dispatch_or_charge_a_model_request(h):
    r=h['r'];r.jobs.resources.policy=replace(r.jobs.resources.policy,model_requests=1)
    calls=script(h,lambda *_:frames({'content':'不应发送'}));lease=r.jobs.resources.try_acquire({'model':1},'other-model')
    try:
        run=r.agent_engine.submit(request(h,'只讨论。',mode='read'))['run'];waiting(r)
        r.agent_engine.stop(dict(contractVersion=1,projectId=h['pid'],runId=run['runId']))
        result=wait(h,run)
        assert result['status']=='stopped' and result['usage']['modelRequests']==0,result
        assert not calls and not records(h,run,'model_step')
    finally:lease.close()
