"""Pinned ReAct + public generation workflow, with controlled provider transport."""
import importlib.util
import json
from threading import Event
from time import monotonic,sleep
from uuid import uuid4
import pytest
from .test_agent_generation import access,adapter,model
from .test_agent_loop import script,call,frames,wait
from opendirector_backend.modules.assistant.runtime import AgentRuntime

pytestmark=pytest.mark.skipif(importlib.util.find_spec('openjiuwen') is None,reason='requires pinned Agent environment')
def uid():return str(uuid4())


def setup(access,release):
    def execute(ctx,_config):assert release.wait(30);ctx.output(0,'text',b'formal generated text')
    r=access(adapter(execute));model(r);r.jobs.start();pid=r.projects.create('M8-08 真实框架')['id']
    h=dict(r=r,pid=pid,session=r.assistant.create_session(pid));memo={}
    def respond(body,n):
        if n==1:return call('node_create',{'kind':'text','title':'节点模型生成的文本'})
        out=json.loads(body['messages'][-1]['content'])
        if n==2:
            memo['nid']=out['location']['nodeId'];return call('generation_get',{'nodeId':memo['nid']})
        if n==3:return call('generation_save',{'nodeId':memo['nid'],'basisRef':out['basisRef'],'promptParts':[{'type':'text','text':'使用节点模型生成一段正式创作文本。'}],'parameters':{'count':1}})
        if n==4:return call('creation_preflight',{'nodeId':memo['nid']})
        if n==5:return call('creation_submit',{'nodeId':memo['nid'],'basisRef':out['basisRef']})
        assert out['data']['waitResult']['outcome']=='completed',out
        return frames({'content':'节点模型生成完成，正式版本已保存。'})
    requests=script(h,respond)
    req=dict(contractVersion=1,input=dict(contractVersion=1,projectId=pid,sessionId=h['session']['sessionId'],requestId=uid(),
        text='明确使用文本节点配置的生成模型生成一份文本，不要由助手直接撰写。',references=[],previousRunId=None),mode='write',modelId=None)
    return h,req,requests


def waiting(h,run):
    until=monotonic()+15
    while monotonic()<until:
        current=h['r'].agent_engine.reconciler.current(h['pid'],run['runId'])
        if current['status']=='waiting_jobs':return current
        if current['finishedAt']:raise AssertionError((current['stopReason'],current['summary']))
        sleep(.02)
    raise AssertionError('did not reach original Job wait')


def test_full_generation_loop_preserves_rich_raw_parameters_and_waits_without_model_polling(access):
    release=Event();h,req,requests=setup(access,release);r=h['r']
    try:
        run=r.agent_engine.submit(req)['run'];current=waiting(h,run)
        assert len(requests)==5 and current['usage']['jobs']==1
        active=current['usage']['activeTimeMs'];sleep(.6)
        assert r.agent_engine.reconciler.current(h['pid'],run['runId'])['usage']['activeTimeMs']==active
        release.set();out=wait(h,run);assert out['status']=='succeeded',out
        state=r.projects.read(h['pid']);assert len(state['jobs'])==len(state['assets'])==len(state['resultVersions'])==1
        assert state['generationSpecs'][0]['parameters']=={'count':1} and len(requests)==6
        assert state['jobs'][0]['id'] in out['summary'] and state['resultVersions'][0]['id'] in out['summary']
    finally:release.set();r.agent_engine.close()


def test_default_submit_wait_recovers_accepted_job_and_checkpoint_after_host_restart(access):
    release=Event();h,req,requests=setup(access,release);r=h['r'];replacement=None
    try:
        run=r.agent_engine.submit(req)['run'];waiting(h,run);r.agent_engine.close()
        replacement=AgentRuntime(r.assistant,r.agent_tools,r.models)
        checked=replacement.reconcile(dict(contractVersion=1,projectId=h['pid'],runId=run['runId']))
        assert checked['recovery']['canResume'] and len(requests)==5,checked
        replacement.resume(dict(contractVersion=1,projectId=h['pid'],runId=run['runId'],requestId=uid()))
        release.set();out=wait(h,run);assert out['status']=='succeeded',out
        with r.assistant.store.transaction() as db:
            jobs=r.assistant._records(db,run['runId'],'job_link');waits=r.assistant._records(db,run['runId'],'job_wait')
        assert len(jobs)==len(waits)==1 and len(requests)==6
        assert len(r.projects.read(h['pid'])['jobs'])==1
    finally:
        release.set()
        if replacement:replacement.close()
        if not r.agent_engine.closing:r.agent_engine.close()


def test_stop_during_default_creation_wait_keeps_original_job_and_registered_output(access):
    release=Event();h,req,requests=setup(access,release);r=h['r']
    try:
        run=r.agent_engine.submit(req)['run'];waiting(h,run)
        r.agent_engine.stop(dict(contractVersion=1,projectId=h['pid'],runId=run['runId']))
        stopped=wait(h,run);assert stopped['status']=='stopped',stopped
        assert len(requests)==5 and not r.projects.read(h['pid'])['jobs'][0]['cancelRequested']
        release.set()
        deadline=monotonic()+10
        while monotonic()<deadline:
            state=r.projects.read(h['pid'])
            if state['jobs'][0]['status']=='succeeded':break
            sleep(.03)
        assert state['jobs'][0]['status']=='succeeded' and len(state['assets'])==1
        with r.assistant.store.transaction() as db:checkpoint=r.assistant._records(db,run['runId'],'job_wait')[0]
        assert checkpoint['state']=='stopped' and len(requests)==5
    finally:release.set();r.agent_engine.close()


from .test_text_generation import runtime,configure as text_model
from .test_video_generation import configure as video_model


def test_sdk_can_query_unsaved_dynamic_mode_with_full_authoritative_arguments(runtime):
    r=runtime;text_model(r);video_model(r);pid=r.projects.create('动态能力框架读取')['id']
    h=dict(r=r,pid=pid,session=r.assistant.create_session(pid))
    def respond(body,n):
        if n==1:return call('generation_catalog',dict(kind='video',parameters={'mode':'frames'}))
        out=json.loads(body['messages'][-1]['content'])
        assert out['status']=='succeeded' and out['data']['items'][0]['capabilities'][0]['defaults']['ratio']=='adaptive',out
        return frames({'content':'首帧模式的动态默认比例已查询，没有保存或生成。'})
    requests=script(h,respond)
    req=dict(contractVersion=1,input=dict(contractVersion=1,projectId=pid,sessionId=h['session']['sessionId'],requestId=uid(),text='只查询首帧模式的动态选项，不生成。',references=[],previousRunId=None),mode='read',modelId=None)
    try:
        run=r.agent_engine.submit(req)['run'];result=wait(h,run)
        assert result['status']=='succeeded' and len(requests)==2 and not r.projects.read(pid)['nodes']
        assert result['usage']['jobs']==0
    finally:r.agent_engine.close()
