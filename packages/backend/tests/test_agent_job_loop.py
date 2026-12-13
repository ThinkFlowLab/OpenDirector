"""Real pinned ReAct loop with real Jobs; only model HTTP is controlled."""
import asyncio
import importlib.util
import json
from threading import Event, Thread
from time import monotonic, sleep
from uuid import uuid4
import pytest
from .test_agent_loop import configure, script, call, frames, wait
from .test_agent_jobs import harness, execution, target, accepted, JobQueries

pytestmark=pytest.mark.skipif(importlib.util.find_spec('openjiuwen') is None,reason='requires pinned joint Agent environment')
def uid():return str(uuid4())


def setup(t,pid):
    t.r.queries.jobs=t.queries;t.r.agent_tools.commands=t.dispatcher
    configure(t.r)
    session=t.r.assistant.create_session(pid)
    return dict(r=t.r,pid=pid,session=session)


def request(h):
    return dict(contractVersion=1,input=dict(contractVersion=1,projectId=h['pid'],sessionId=h['session']['sessionId'],requestId=uid(),text='等待指定任务完成并报告实际输出。',references=[],previousRunId=None),mode='read',modelId=None)


def test_host_wait_uses_two_model_calls_and_excludes_idle_time(execution,monkeypatch):
    t,configure_tasks=execution;release=Event()
    def execute(ctx):
        ctx.submission('submitting');assert release.wait(20);ctx.submission('accepted','original-stream');ctx.output(0,'text',b'actual output')
    manager,_=configure_tasks(execute);t.queries=JobQueries(manager);pid,node=target(t);_,jid=accepted(t,pid,node);h=setup(t,pid)
    requests=script(h,lambda body,n:call('await_jobs',{'jobIds':[jid]}) if n==1 else frames({'content':'任务已完成，输出已正式登记。'}))
    try:
        run=t.r.agent_engine.submit(request(h))['run'];until=monotonic()+12
        while monotonic()<until:
            current=t.r.agent_engine.reconciler.current(pid,run['runId'])
            if current['status']=='waiting_jobs':break
            sleep(.02)
        assert current['status']=='waiting_jobs',(current['stopReason'],current['summary'])
        before=current['usage']['activeTimeMs'];sleep(1)
        current=t.r.agent_engine.reconciler.current(pid,run['runId'])
        assert current['usage']['activeTimeMs']==before and len(requests)==1
        release.set();result=wait(h,run)
        assert result['status']=='succeeded',result
        assert len(requests)==2 and result['usage']['jobs']==0
        out=json.loads(requests[-1]['messages'][-1]['content'])
        assert out['data']['outcome']=='completed' and out['data']['tasks'][0]['outputCount']==1
    finally:release.set();t.r.agent_engine.close()


def test_stop_wait_does_not_cancel_job_or_make_another_model_request(execution):
    t,configure_tasks=execution;release=Event()
    def execute(ctx):assert release.wait(20);ctx.output(0,'text',b'kept')
    manager,_=configure_tasks(execute);t.queries=JobQueries(manager);pid,node=target(t);_,jid=accepted(t,pid,node);h=setup(t,pid)
    requests=script(h,lambda *_:call('await_jobs',{'jobIds':[jid]}))
    try:
        run=t.r.agent_engine.submit(request(h))['run'];until=monotonic()+12
        while monotonic()<until:
            current=t.r.agent_engine.reconciler.current(pid,run['runId'])
            if current['status']=='waiting_jobs':break
            sleep(.02)
        assert current['status']=='waiting_jobs',(current['stopReason'],current['summary'])
        t.r.agent_engine.stop(dict(contractVersion=1,projectId=pid,runId=run['runId']))
        result=wait(h,run)
        assert result['status']=='stopped' and len(requests)==1
        assert not next(j for j in t.r.projects.read(pid)['jobs'] if j['id']==jid)['cancelRequested']
    finally:release.set();t.r.agent_engine.close()


def test_framework_array_translation_keeps_host_uniqueness_validation(execution):
    t,configure_tasks=execution;manager,_=configure_tasks(lambda ctx:None,start=False);t.queries=JobQueries(manager)
    pid,node=target(t);_,jid=accepted(t,pid,node);h=setup(t,pid)
    requests=script(h,lambda *_:call('await_jobs',{'jobIds':[jid,jid]}))
    try:
        run=t.r.agent_engine.submit(request(h))['run'];result=wait(h,run)
        # The existing assistant gives invalid arguments two correction turns.
        # Repeated duplicate IDs must still fail without starting a Job wait.
        assert result['status']=='failed' and result['stopReason']=='SCHEMA_VALIDATION_FAILED' and len(requests)==3,result
        calls=t.r.assistant._records
        with t.r.assistant.store.transaction() as db:
            records=calls(db,run['runId'],'tool_call');waits=calls(db,run['runId'],'job_wait')
        assert len(records)==3 and all(record['status']=='not_executed' for record in records)
        assert waits==[]
    finally:t.r.agent_engine.close()


def test_host_restart_requires_explicit_resume_of_original_wait(execution):
    from opendirector_backend.modules.assistant.runtime import AgentRuntime
    t,configure_tasks=execution;release=Event()
    def execute(ctx):assert release.wait(30);ctx.output(0,'text',b'original after restart')
    manager,_=configure_tasks(execute);t.queries=JobQueries(manager);pid,node=target(t);_,jid=accepted(t,pid,node);h=setup(t,pid)
    requests=script(h,lambda body,n:call('await_jobs',{'jobIds':[jid]}) if n==1 else frames({'content':'原任务完成，未重新提交。'}))
    replacement=None
    try:
        run=t.r.agent_engine.submit(request(h))['run'];until=monotonic()+12
        while monotonic()<until:
            current=t.r.agent_engine.reconciler.current(pid,run['runId'])
            if current['status']=='waiting_jobs':break
            sleep(.02)
        assert current['status']=='waiting_jobs',current
        t.r.agent_engine.close()
        replacement=AgentRuntime(t.r.assistant,t.r.agent_tools,t.r.models)
        checked=replacement.reconcile(dict(contractVersion=1,projectId=pid,runId=run['runId']))
        assert checked['recovery']['canResume'] and len(requests)==1
        out=replacement.resume(dict(contractVersion=1,projectId=pid,runId=run['runId'],requestId=uid()))
        assert out['run']['runId']==run['runId']
        release.set();result=wait(h,run)
        assert result['status']=='succeeded' and len(requests)==2,result
        with t.r.assistant.store.transaction() as db:waits=t.r.assistant._records(db,run['runId'],'job_wait')
        assert len(waits)==1 and waits[0]['jobIds']==[jid]
        assert len(t.r.projects.read(pid)['jobs'])==1
    finally:
        release.set()
        if replacement:replacement.close()
        if not t.r.agent_engine.closing:t.r.agent_engine.close()
