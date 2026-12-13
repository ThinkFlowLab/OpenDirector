"""Pinned SDK drives public timeline editing and original-Job render recovery."""
from dataclasses import replace
from threading import Event
from time import monotonic,sleep
from uuid import uuid4
import importlib.util,json
import pytest
from .test_text_generation import runtime,configure,imported
from .test_node_content import png,current,version
from .test_timeline_commands import make,edit,get
from .test_agent_loop import script,call,frames,wait,records
from .test_agent_generation_loop import waiting
from opendirector_backend.modules.assistant.runtime import AgentRuntime

pytestmark=pytest.mark.skipif(importlib.util.find_spec('openjiuwen') is None,reason='requires pinned Agent environment')


@pytest.fixture
def bounded_context(monkeypatch,request):
    # Exercise compaction under a deliberately small development budget. The
    # production 128k-token window no longer compacts these short conversations.
    from opendirector_backend.modules.assistant.context import ContextAssembler
    original=ContextAssembler.__init__
    def bounded(self,*args,**kwargs):
        # Keep a fixed conversation allowance as the public tool catalog grows;
        # the old 50 KiB total left less than one required recent batch.
        tool_bytes=len(json.dumps(kwargs.get('tools',[]),ensure_ascii=False,separators=(',',':')).encode())
        kwargs['byte_limit']=tool_bytes+getattr(request,'param',24*1024)
        original(self,*args,**kwargs)
    monkeypatch.setattr(ContextAssembler,'__init__',bounded)


def setup(r,*,release=None,delivery=None):
    configure(r);pid=r.projects.create('M8-10 SDK 编排导出')['id'];n=imported(r,pid,'image',png(120,80),'source.png');n=current(r,pid,n['id']);nid=make(r,pid)
    assert edit(r,pid,nid,dict(key='add',sourceNodeId=n['id']),[version(n)])['outcome']=='applied'
    h=dict(r=r,pid=pid,session=r.assistant.create_session(pid))
    if release:
        profile=r.jobs.executors._profiles['local.timeline']
        def held(ctx):assert release.wait(45);return profile.execute(ctx)
        r.jobs.executors._profiles['local.timeline']=replace(profile,execute=held)
    r.jobs.start()
    def respond(body,_):
        if 'OPENDIRECTOR_CONTEXT_SUMMARY' in body['messages'][0]['content']:return frames({'content':'用户要求导出现有时间线，沿原任务等待；已保存编排保留，禁止重复提交。'})
        if body['messages'][-1]['role']!='tool':return call('timeline_plan',dict(nodeId=nid))
        out=json.loads(body['messages'][-1]['content'])
        if out['tool']=='timeline_plan':return call('timeline_render',dict(nodeId=nid,basisRef=out['basisRef'],**({'delivery':delivery} if delivery is not None else {})))
        assert out['tool']=='timeline_render' and out['data']['waitResult']['outcome']=='completed',out
        return frames({'content':'成片导出完成，正式素材和历史已保存。'})
    requests=script(h,respond);req=dict(contractVersion=1,input=dict(contractVersion=1,projectId=pid,sessionId=h['session']['sessionId'],requestId=str(uuid4()),text='导出该时间线并等待成片，不调用生成模型。',references=[],previousRunId=None),modelId=None,mode='write')
    return h,req,requests,nid


def assert_video_delivery(state,nid):
    assert sorted(n['kind'] for n in state['nodes'])==['image','timeline','video']
    job=state['jobs'][0];assert job['status']=='succeeded'
    video=next(n for n in state['nodes'] if n['id']==job['outputNodeId'])
    result=next(v for v in state['resultVersions'] if v['id']==video['currentResultVersionId'])
    timeline_result=next(v for v in state['resultVersions'] if v['id']==job['outputs'][0]['resultVersionId'])
    assert timeline_result['nodeId']==nid and result['nodeId']==video['id']
    assert result['sourceResultVersionId']==timeline_result['id'] and result['asset']==timeline_result['asset']


def assert_resumed_delivery(h,run,nid,delivery):
    state=h['r'].projects.read(h['pid'])
    assert len(state['jobs'])==1 and state['jobs'][0]['status']=='succeeded'
    links=records(h,run,'operation_link');assert len(links)==1
    assert links[0]['envelope']['payload']==dict(nodeId=nid,delivery=delivery or 'video_node')
    waits=records(h,run,'job_wait');assert len(waits)==1 and waits[0]['state']=='completed'
    if delivery=='download':
        assert sorted(n['kind'] for n in state['nodes'])==['image','timeline']
        assert len(state['assets'])==1 and not state['jobs'][0]['outputs']
        assert current(h['r'],h['pid'],nid)['currentResultVersionId'] is None
        assert state['jobs'][0]['delivery']['file']
    else:assert_video_delivery(state,nid)


def test_sdk_render_uses_real_executor_fixed_results_and_original_timeline(runtime):
    r=runtime;h,req,requests,nid=setup(r)
    try:
        run=r.agent_engine.submit(req)['run'];out=wait(h,run,timeout=35);assert out['status']=='succeeded',out
        state=r.projects.read(h['pid']);assert len(state['jobs'])==1 and state['jobs'][0]['kind']=='timeline_render'
        assert_video_delivery(state,nid)
        assert len(records(h,run,'job_link'))==len(records(h,run,'job_wait'))==1
        assert current(r,h['pid'],nid)['currentResultVersionId'] in out['summary']
    finally:r.agent_engine.close()


@pytest.mark.parametrize('delivery',[None,'video_node','download'])
def test_sdk_render_wait_after_host_restart_does_not_submit_again(runtime,delivery):
    r=runtime;release=Event();h,req,requests,nid=setup(r,release=release,delivery=delivery);replacement=None
    try:
        run=r.agent_engine.submit(req)['run'];active=waiting(h,run)['usage']['activeTimeMs'];sleep(.4)
        assert r.agent_engine.reconciler.current(h['pid'],run['runId'])['usage']['activeTimeMs']==active
        r.agent_engine.close();replacement=AgentRuntime(r.assistant,r.agent_tools,r.models)
        checked=replacement.reconcile(dict(contractVersion=1,projectId=h['pid'],runId=run['runId']));assert checked['recovery']['canResume'],checked
        replacement.resume(dict(contractVersion=1,projectId=h['pid'],runId=run['runId'],requestId=str(uuid4())));release.set()
        out=wait(h,run,timeout=35);assert out['status']=='succeeded',out
        assert_resumed_delivery(h,run,nid,delivery)
    finally:
        release.set()
        if replacement:replacement.close()
        if not r.agent_engine.closing:r.agent_engine.close()


def test_sdk_stop_ends_assistant_wait_but_render_completes(runtime):
    r=runtime;release=Event();h,req,requests,nid=setup(r,release=release)
    try:
        run=r.agent_engine.submit(req)['run'];waiting(h,run);r.agent_engine.stop(dict(contractVersion=1,projectId=h['pid'],runId=run['runId']))
        stopped=wait(h,run);assert stopped['status']=='stopped' and not r.projects.read(h['pid'])['jobs'][0]['cancelRequested']
        release.set();deadline=monotonic()+18
        while monotonic()<deadline:
            state=r.projects.read(h['pid'])
            if state['jobs'][0]['status']=='succeeded':break
            sleep(.03)
        assert state['jobs'][0]['status']=='succeeded' and len(state['assets'])==2
    finally:release.set();r.agent_engine.close()


@pytest.mark.parametrize('delivery',[None,'video_node','download'])
def test_sdk_lost_render_receipt_reconciles_original_job_and_wait(runtime,monkeypatch,delivery):
    r=runtime;h,req,requests,nid=setup(r,delivery=delivery);original=r.commands.submit;sent=[]
    def lost(command,**kwargs):
        receipt=original(command,**kwargs)
        if command['command']=='timeline.render':sent.append(command['operationId']);raise OSError('lost after render acceptance')
        return receipt
    monkeypatch.setattr(r.commands,'submit',lost)
    try:
        run=r.agent_engine.submit(req)['run'];out=wait(h,run,timeout=30);assert out['status']=='interrupted',out
        deadline=monotonic()+15
        while monotonic()<deadline:
            checked=r.agent_engine.reconcile(dict(contractVersion=1,projectId=h['pid'],runId=run['runId']))
            if checked['recovery']['canResume']:break
            sleep(.03)
        assert checked['recovery']['canResume'],checked
        r.agent_engine.resume(dict(contractVersion=1,projectId=h['pid'],runId=run['runId'],requestId=str(uuid4())))
        out=wait(h,run,timeout=35);assert out['status']=='succeeded',out
        assert len(sent)==1 and len(r.projects.read(h['pid'])['jobs'])==1
        assert_resumed_delivery(h,run,nid,delivery)
    finally:r.agent_engine.close()


@pytest.mark.parametrize('export',[False,True])
def test_sdk_creates_edits_and_optionally_renders_under_bounded_full_tool_context(runtime,export,bounded_context):
    from .test_agent_loop import request as request_run
    r=runtime;configure(r);pid=r.projects.create('SDK 多步编排')['id'];source=imported(r,pid,'image',png(120,80),'source.png');h=dict(r=r,pid=pid,session=r.assistant.create_session(pid));stage=dict(added=False,edits=0);r.jobs.start()
    def respond(body,_):
        if 'OPENDIRECTOR_CONTEXT_SUMMARY' in body['messages'][0]['content']:return frames({'content':'用户要求编排指定素材。已完成的创建、加入及若干时长编辑按正式结果保存，接下来继续当前步骤，未明确导出时不渲染。'})
        assert len(json.dumps(body['messages'],ensure_ascii=False,separators=(',',':')).encode())<24*1024
        if body['messages'][-1]['role']!='tool':return call('timeline_create',dict(title='多步编排'))
        out=json.loads(body['messages'][-1]['content']);assert out['status']=='succeeded',out
        key=out['tool']
        if key=='timeline_create':stage['nid']=out['data']['nodeId'];return call('node_read',dict(nodeId=source['id']))
        if key=='node_read':stage['sourceBasisRef']=out['basisRef'];return call('timeline_get',dict(nodeId=stage['nid']))
        if key=='timeline_get':
            if not stage['added']:return call('timeline_edit',dict(nodeId=stage['nid'],basisRef=out['basisRef'],operation=dict(key='add',sourceNodeId=source['id'],sourceBasisRef=stage['sourceBasisRef'])))
            return call('timeline_edit',dict(nodeId=stage['nid'],basisRef=out['basisRef'],operation=dict(key='duration',clipId=out['data']['items'][0]['clipId'],durationSeconds=round(.5+stage['edits']*.1,1))))
        if key=='timeline_edit':
            if out['data']['operation']['key']=='add':stage['added']=True
            else:stage['edits']+=1
            if stage['edits']<6:return call('timeline_get',dict(nodeId=stage['nid']))
            if not export:return frames({'content':'编排已保存，尚未导出。'})
            return call('timeline_plan',dict(nodeId=stage['nid']))
        if key=='timeline_plan':return call('timeline_render',dict(nodeId=stage['nid'],basisRef=out['basisRef']))
        assert key=='timeline_render' and out['data']['waitResult']['outcome']=='completed';return frames({'content':'正式成片已保存。'})
    requests=script(h,respond)
    try:
        run=r.agent_engine.submit(request_run(h,'按顺序编排素材并调整时长。'+('最后导出成片。' if export else '只保存编排，不导出。')))['run'];out=wait(h,run,timeout=75);assert out['status']=='succeeded',(out['stopReason'],out['summary'],out['usage'],stage,[s['purpose'] for s in records(h,run,'model_step')])
        state=r.projects.read(pid);assert len(state['nodes'])==2+int(export) and len(state['jobs'])==int(export) and stage['edits']==6
        if export:assert_video_delivery(state,stage['nid'])
        assert get(r,pid,stage['nid'])['duration']==35280000
        assert len(records(h,run,'operation_link'))==8+int(export)
    finally:r.agent_engine.close()


def test_real_sized_tool_batches_can_compact_older_recent_batch_without_losing_pairs(runtime,bounded_context):
    from .test_agent_loop import request as request_run
    from .test_node_content import text_request
    from .test_references import create
    r=runtime;configure(r);pid=r.projects.create('近期大批次上下文')['id'];source=create(r,pid,'text');assert r.commands.submit(text_request(pid,source,'蓝'*1950))['outcome']=='applied';h=dict(r=r,pid=pid,session=r.assistant.create_session(pid));execution=[]
    def respond(body,_):
        if 'OPENDIRECTOR_CONTEXT_SUMMARY' in body['messages'][0]['content']:return frames({'content':'用户要求核对正文，两个读取批次均为只读成功。完整原文和依据仍保存，需要写入时重新读取。'})
        execution.append(body)
        if len(execution)<=2:
            return frames({'reasoning_content':'逐项核对读取结果。'*70},{'tool_calls':[dict(index=0,id='read-'+str(len(execution)),type='function',function=dict(name='node_read',arguments=json.dumps(dict(nodeId=source['id'],limit=2048))))]},finish='tool_calls')
        assert body['messages'][-1]['role']=='tool'
        return frames({'content':'已核对，正文未修改。'})
    seen=script(h,respond)
    try:
        run=r.agent_engine.submit(request_run(h,'读取并再次核对该正文，保持原文。'))['run'];out=wait(h,run,timeout=45);assert out['status']=='succeeded',(out['stopReason'],out['summary'])
        calls=records(h,run,'tool_call');assert len(calls)==2 and all(c['result']['basisRef'] and len(c['result']['data']['content']['text'])==1950 for c in calls)
        steps=records(h,run,'model_step');assert any(s['purpose']=='context_summary' for s in steps)
        for s in steps:
            if s['purpose']!='execution':continue
            messages=s['request']['messages']
            for i,m in enumerate(messages):
                if m.get('tool_calls'):assert messages[i+1]['role']=='tool' and messages[i+1]['tool_call_id']==m['tool_calls'][0]['id']
    finally:r.agent_engine.close()


@pytest.mark.parametrize('bounded_context',[40*1024],indirect=True)
def test_latest_settled_batch_stays_verbatim_before_final_reply(runtime,bounded_context):
    from .test_agent_loop import request as request_run
    from .test_node_content import text_request
    from .test_references import create
    r=runtime;configure(r);pid=r.projects.create('最新完整批次压缩')['id'];source=create(r,pid,'text');assert r.commands.submit(text_request(pid,source,'蓝'*1950))['outcome']=='applied'
    h=dict(r=r,pid=pid,session=r.assistant.create_session(pid));execution=[]
    def respond(body,_):
        if 'OPENDIRECTOR_CONTEXT_SUMMARY' in body['messages'][0]['content']:return frames({'content':'用户仅要求读取正文，正式 node_read 已成功，未进行任何修改，可以回复读取完成。'})
        execution.append(body)
        if len(execution)==1:return frames({'reasoning_content':'逐项核对读取结果。'*480},{'tool_calls':[dict(index=0,id='big-read',type='function',function=dict(name='node_read',arguments=json.dumps(dict(nodeId=source['id'],limit=2048))))]},finish='tool_calls')
        # The current policy protects the latest settled batch and its fresh
        # basisRef; summarizing it would force a read/summary/read cycle.
        messages=body['messages'];assert messages[-2]['tool_calls'][0]['id']=='big-read'
        assert messages[-1]['role']=='tool' and messages[-1]['tool_call_id']=='big-read'
        result=json.loads(messages[-1]['content']);assert result['status']=='succeeded'
        assert result['basisRef'] and result['data']['content']['text']=='蓝'*1950
        return frames({'content':'已读取，原文未修改。'})
    seen=script(h,respond)
    try:
        run=r.agent_engine.submit(request_run(h,'只读取并核对指定正文，不修改。'))['run'];out=wait(h,run,timeout=45);assert out['status']=='succeeded',(out['stopReason'],out['summary'])
        assert len(records(h,run,'tool_call'))==1 and records(h,run,'tool_call')[0]['result']['basisRef']
        assert not any(s['purpose']=='context_summary' for s in records(h,run,'model_step')) and len(execution)==2
    finally:r.agent_engine.close()
