"""Real pinned SDK driving local edit Jobs, with controlled dialogue transport."""
from dataclasses import replace
from threading import Event
from time import monotonic,sleep
from uuid import uuid4
import importlib.util,json
import pytest
from .test_text_generation import runtime,configure,imported
from .test_node_content import png
from .test_agent_media_edit import av_source
from .test_agent_loop import script,call,frames,wait,records
from .test_agent_generation_loop import waiting
from opendirector_backend.modules.assistant.runtime import AgentRuntime

pytestmark=pytest.mark.skipif(importlib.util.find_spec('openjiuwen') is None,reason='requires pinned Agent environment')


def setup(r,tmp_path,*,extract=False,release=None):
    configure(r);pid=r.projects.create('M8-09 SDK 本地编辑')['id']
    source=av_source(r,pid,tmp_path,'video') if extract else imported(r,pid,'image',png(120,80),'source.png')
    h=dict(r=r,pid=pid,session=r.assistant.create_session(pid));operation=dict(key='video.extract_frames',frames=['last',0,'last']) if extract else dict(key='image.transform',rotation=90,aspectRatio='1:1')
    if release:
        profile=r.jobs.executors._profiles['local.media']
        def execute(ctx):assert release.wait(30);return profile.execute(ctx)
        r.jobs.executors._profiles['local.media']=replace(profile,execute=execute)
    r.jobs.start()
    def respond(body,n):
        if n==1:return call('media_edit_context',dict(nodeId=source['id']))
        out=json.loads(body['messages'][-1]['content'])
        if n==2:return call('media_edit',dict(nodeId=source['id'],basisRef=out['basisRef'],operation=operation))
        assert out['data']['waitResult']['outcome']=='completed',out
        assert len(out['data']['outputs'])==(3 if extract else 1)
        return frames({'content':'本地编辑完成，原文件已保留，正式结果可在下方预览。'})
    requests=script(h,respond)
    req=dict(contractVersion=1,input=dict(contractVersion=1,projectId=pid,sessionId=h['session']['sessionId'],requestId=str(uuid4()),text='按指定参数进行本地编辑，禁止调用生成模型。',references=[],previousRunId=None),modelId=None,mode='write')
    return h,req,requests


@pytest.mark.parametrize('extract',[False,True])
def test_real_framework_edits_and_extracts_with_fixed_results_without_generation(runtime,tmp_path,extract):
    r=runtime;h,req,requests=setup(r,tmp_path,extract=extract)
    try:
        run=r.agent_engine.submit(req)['run'];out=wait(h,run,timeout=25);assert out['status']=='succeeded',out
        state=r.projects.read(h['pid']);assert len(state['jobs'])==1 and state['jobs'][0]['kind']=='media_edit' and len(requests)==3
        assert all(v['nodeId'] in out['summary'] and v['id'] in out['summary'] for v in state['resultVersions'] if v['kind']=='edited')
        assert len(records(h,run,'job_link'))==len(records(h,run,'job_wait'))==1
    finally:r.agent_engine.close()


def test_default_media_wait_recovers_original_job_after_host_restart(runtime,tmp_path):
    r=runtime;release=Event();h,req,requests=setup(r,tmp_path,release=release);replacement=None
    try:
        run=r.agent_engine.submit(req)['run'];current=waiting(h,run);active=current['usage']['activeTimeMs'];sleep(.6)
        assert r.agent_engine.reconciler.current(h['pid'],run['runId'])['usage']['activeTimeMs']==active
        r.agent_engine.close();replacement=AgentRuntime(r.assistant,r.agent_tools,r.models)
        out=replacement.reconcile(dict(contractVersion=1,projectId=h['pid'],runId=run['runId']));assert out['recovery']['canResume'],out
        replacement.resume(dict(contractVersion=1,projectId=h['pid'],runId=run['runId'],requestId=str(uuid4())))
        release.set();out=wait(h,run,timeout=25);assert out['status']=='succeeded',out
        assert len(requests)==3 and len(r.projects.read(h['pid'])['jobs'])==1 and len(records(h,run,'job_wait'))==1
    finally:
        release.set()
        if replacement:replacement.close()
        if not r.agent_engine.closing:r.agent_engine.close()


def test_stopping_assistant_wait_does_not_cancel_local_edit(runtime,tmp_path):
    r=runtime;release=Event();h,req,requests=setup(r,tmp_path,release=release)
    try:
        run=r.agent_engine.submit(req)['run'];waiting(h,run)
        r.agent_engine.stop(dict(contractVersion=1,projectId=h['pid'],runId=run['runId']));stopped=wait(h,run);assert stopped['status']=='stopped',stopped
        assert len(requests)==2 and not r.projects.read(h['pid'])['jobs'][0]['cancelRequested']
        release.set();until=monotonic()+12
        while monotonic()<until:
            state=r.projects.read(h['pid'])
            if state['jobs'][0]['status']=='succeeded':break
            sleep(.02)
        assert state['jobs'][0]['status']=='succeeded' and len(state['assets'])==2
    finally:release.set();r.agent_engine.close()


def test_lost_media_receipt_is_reconciled_and_resumed_without_second_edit(runtime,tmp_path,monkeypatch):
    r=runtime;h,req,requests=setup(r,tmp_path);original=r.commands.submit;sent=[]
    def lost(command,**kwargs):
        result=original(command,**kwargs)
        if command['command']=='media.edit':sent.append(command['operationId']);raise OSError('lost after local acceptance')
        return result
    monkeypatch.setattr(r.commands,'submit',lost)
    try:
        run=r.agent_engine.submit(req)['run'];out=wait(h,run,timeout=20);assert out['status']=='interrupted',out
        until=monotonic()+12
        while monotonic()<until:
            checked=r.agent_engine.reconcile(dict(contractVersion=1,projectId=h['pid'],runId=run['runId']))
            if checked['recovery']['canResume']:break
            sleep(.03)
        assert checked['recovery']['canResume'],checked
        r.agent_engine.resume(dict(contractVersion=1,projectId=h['pid'],runId=run['runId'],requestId=str(uuid4())))
        out=wait(h,run,timeout=25);assert out['status']=='succeeded',out
        assert len(sent)==1 and len(requests)==3 and len(r.projects.read(h['pid'])['jobs'])==1
    finally:r.agent_engine.close()
