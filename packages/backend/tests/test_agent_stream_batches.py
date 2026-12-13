"""Provider-fragment compatibility through the real SDK, not a mock Agent loop."""
import asyncio
import json
from uuid import uuid4

import pytest
from opendirector_local.bootstrap import create_runtime
from .test_agent_loop import request,wait,script,frames,records


@pytest.fixture
def batch_runtime():
    r=create_runtime()
    try:yield r
    finally:
        r.agent_engine.close();r.jobs.stop();r.archives.close();r.processes.shutdown();r.projects.close_all()


def configured(r,provider='minimax'):
    model='MiniMax-M3.1-Flash' if provider=='minimax' else 'deepseek-flash'
    result=asyncio.run(r.models.action(dict(contractVersion=1,action='save',operationId=str(uuid4()),
        expectedRevision=r.models.listing()['revision'],config=dict(kind='text',id=None,providerId=provider,
        modelName=model,keyAction='replace',apiKey='isolated-stream-batch-key'),testToken=None)))
    pid=r.projects.create('工具批次回归')['id']
    return dict(r=r,pid=pid,session=r.assistant.create_session(pid),model=result['catalog']['models'][-1])


def fragmented(calls,pattern='all_fragmented',*,text='',reasoning=''):
    """calls are (provider ID, tool name, exact original JSON string)."""
    deltas=[]
    if text or reasoning:deltas.append(dict(content=text,reasoning_content=reasoning))
    if pattern in {'complete','out_of_order'}:
        indices=list(range(len(calls)))
        if pattern=='out_of_order':indices.reverse()
        deltas.append(dict(tool_calls=[dict(index=i,id=calls[i][0],type='function',
            function=dict(name=calls[i][1],arguments=calls[i][2])) for i in indices]))
    else:
        # Interleave every call's fields, including two calls with the same
        # name. Arrival order never determines the authoritative batch order.
        indices=list(range(len(calls)))
        if pattern=='all_fragmented':indices.reverse()
        tails=[]
        for i in indices:
            identity,name,args=calls[i]
            id_split=len(identity)//2 if pattern in {'split_id','all_fragmented'} else len(identity)
            name_split=len(name)//2 if pattern in {'split_name','all_fragmented'} else len(name)
            arg_split=len(args)//2
            deltas.append(dict(tool_calls=[dict(index=i,id=identity[:id_split],type='function',
                function=dict(name=name[:name_split],arguments=args[:arg_split]))]))
            tails.append((i,identity[id_split:],name[name_split:],args[arg_split:]))
        for i,identity,name,args in sorted(tails):
            row=dict(index=i,function=dict(name=name,arguments=args))
            if identity:row['id']=identity
            deltas.append(dict(tool_calls=[row]))
    return frames(*deltas,finish='tool_calls')


@pytest.mark.parametrize('provider',['deepseek','minimax'])
@pytest.mark.parametrize('pattern',['complete','interleaved','split_name','split_id','out_of_order','all_fragmented','single'])
def test_exact_batches_and_original_arguments_survive_provider_fragmentation(batch_runtime,provider,pattern):
    r=batch_runtime;h=configured(r,provider)
    # Whitespace, literal Unicode and escapes must survive byte-for-byte.
    args=['{ "search" : "音频1\\n核对" }','{\n"search": "时间线1"\n}']
    calls=[('call-'+str(i),'node_search',value) for i,value in enumerate(args)]
    if pattern=='single':calls=calls[:1]
    def respond(body,n):
        if n==1:return fragmented(calls,pattern,text='先核对。',reasoning='按调用序号读取。')
        messages=body['messages'];assistant=messages[-len(calls)-1]
        assert assistant['content']=='先核对。' and assistant['reasoning_content']=='按调用序号读取。'
        assert [(c['id'],c['function']['name'],c['function']['arguments']) for c in assistant['tool_calls']]==calls
        assert [m['tool_call_id'] for m in messages[-len(calls):]]==[c[0] for c in calls]
        return frames(dict(content='名称核对完成。'))
    seen=script(h,respond);value=request(h);value['modelId']=h['model']['id']
    run=r.agent_engine.submit(value)['run'];result=wait(h,run,20)
    assert result['status']=='succeeded',result
    assert len(seen)==2 and result['usage']['toolCalls']==len(calls)
    saved=records(h,run,'tool_call')
    assert [(c['intent']['providerCallId'],c['intent']['name'],c['intent']['arguments']) for c in saved]==calls
    assert all(c['status']=='succeeded' for c in saved)
    assert records(h,run,'model_step')[0]['response']['text']=='先核对。'
    assert not r.projects.read(h['pid'])['nodes']


@pytest.mark.parametrize('mutation,detail',[
    ('count','数量'),('identity','身份'),('order','顺序'),('name','名称'),('arguments','参数'),('text','正文')])
def test_framework_corruption_is_rejected_before_any_write(batch_runtime,monkeypatch,mutation,detail):
    from opendirector_backend.modules.assistant.sdk import load
    load()
    from openjiuwen.core.foundation.llm.schema.message_chunk import AssistantMessageChunk
    r=batch_runtime;h=configured(r);original=AssistantMessageChunk.__add__
    private='do-not-echo-tool-arguments'
    def altered(left,right):
        result=original(left,right)
        if right.tool_calls:
            if mutation=='count':result.tool_calls.pop()
            elif mutation=='identity':result.tool_calls[0].id='different-call'
            elif mutation=='order':result.tool_calls.reverse()
            elif mutation=='name':result.tool_calls[0].name='text_save'
            elif mutation=='arguments':result.tool_calls[0].arguments=private
            else:result.content=private
        return result
    monkeypatch.setattr(AssistantMessageChunk,'__add__',altered)
    calls=[('call-'+str(i),'node_create',json.dumps(dict(kind='text',title='片段'+str(i)))) for i in range(2)]
    seen=script(h,lambda *_:fragmented(calls,text='准备创建。'))
    value=request(h);value['modelId']=h['model']['id'];run=r.agent_engine.submit(value)['run'];out=wait(h,run,20)
    assert out['status']=='failed' and out['stopReason']=='AGENT_RECORD_MISMATCH',out
    assert detail in out['summary'] and private not in out['summary']
    assert len(seen)==1 and not r.projects.read(h['pid'])['nodes'] and not records(h,run,'operation_link')
    assert all(c['status']=='not_executed' for c in records(h,run,'tool_call'))
    assert [c['intent']['arguments'] for c in records(h,run,'tool_call')]==[c[2] for c in calls]


def test_sdk_receives_no_partial_tools_or_uncommitted_batch(batch_runtime,monkeypatch):
    from opendirector_backend.modules.assistant.sdk import load
    load()
    from openjiuwen.core.foundation.llm.schema.message_chunk import AssistantMessageChunk
    r=batch_runtime;h=configured(r);observed=[];original=AssistantMessageChunk.__add__
    def tracked(left,right):
        if right.tool_calls:observed.extend(right.tool_calls)
        return original(left,right)
    monkeypatch.setattr(AssistantMessageChunk,'__add__',tracked)
    def failed_commit(*_args,**_kwargs):raise OSError('controlled batch commit failure')
    monkeypatch.setattr(r.assistant,'complete_model',failed_commit)
    script(h,lambda *_:fragmented([('call-0','node_create','{"kind":"text"}')],text='正文保持流式。'))
    value=request(h);value['modelId']=h['model']['id'];run=r.agent_engine.submit(value)['run'];out=wait(h,run,20)
    assert out['status']=='failed' and not observed
    assert not records(h,run,'tool_call') and not r.projects.read(h['pid'])['nodes']
    assert records(h,run,'model_step')[0]['partialText']=='正文保持流式。'


@pytest.mark.parametrize('phase',['before_commit','after_commit','suspend_after_commit'])
def test_fragmented_batch_stop_and_saved_batch_resume_preserve_identity(batch_runtime,monkeypatch,phase):
    from tests.integration.test_task_closure import eventually
    r=batch_runtime;h=configured(r);original=r.assistant.complete_model
    calls=[('call-'+str(i),'node_create',json.dumps(dict(kind='text',title='片段'+str(i)))) for i in range(2)]
    seen=script(h,lambda body,n:fragmented(calls,text='准备两个节点。') if n==1 else frames(dict(content='原批次已完成。')))
    def stopped(pid,rid,step,**kwargs):
        if phase=='before_commit':r.agent_engine.stop(dict(contractVersion=1,projectId=pid,runId=rid))
        batch=original(pid,rid,step,**kwargs)
        if phase=='after_commit':r.agent_engine.stop(dict(contractVersion=1,projectId=pid,runId=rid))
        elif phase=='suspend_after_commit':
            owner=r.agent_engine.owned[rid];owner.suspending=True;owner.signal_stop()
        return batch
    monkeypatch.setattr(r.assistant,'complete_model',stopped)
    value=request(h);value['modelId']=h['model']['id'];run=r.agent_engine.submit(value)['run'];out=wait(h,run,20)
    assert not r.projects.read(h['pid'])['nodes'] and len(seen)==1
    saved=records(h,run,'tool_call');assert len(saved)==2
    assert [c['intent']['providerCallId'] for c in saved]==[c[0] for c in calls]
    if phase!='suspend_after_commit':
        assert out['status']=='stopped' and all(c['status']=='not_executed' for c in saved)
        return
    assert out['status']=='interrupted' and all(c['status']=='pending' for c in saved)
    eventually(lambda:r.agent_engine.active_count,lambda count:count==0)
    monkeypatch.setattr(r.assistant,'complete_model',original)
    command=dict(contractVersion=1,projectId=h['pid'],runId=run['runId'],requestId=str(uuid4()))
    r.agent_engine.resume(command);out=wait(h,run,20)
    assert out['status']=='succeeded' and len(seen)==2
    final=records(h,run,'tool_call');assert [c['id'] for c in final]==[c['id'] for c in saved]
    assert all(c['status']=='succeeded' for c in final) and len(records(h,run,'operation_link'))==2
    assert len(r.projects.read(h['pid'])['nodes'])==2
    assert r.agent_engine.resume(command)['run']==out and len(seen)==2
