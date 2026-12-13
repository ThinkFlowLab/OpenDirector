"""Real ReAct + real public tools/ledger. Only the provider network is controlled."""
import asyncio
from copy import deepcopy
import importlib.util
import json
from threading import Event
import time
from uuid import uuid4

import httpx
import pytest

from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.modules.assistant.rules import DEFAULT_BUDGET

pytestmark = pytest.mark.skipif(importlib.util.find_spec('openjiuwen') is None, reason='requires pinned joint Agent environment')


def uid():return str(uuid4())


def configure(r, provider='deepseek', **changes):
    request = dict(contractVersion=1, action='save', operationId=uid(), expectedRevision=r.models.listing()['revision'],
        config=dict(kind='text', id=None, providerId=provider, modelName='controlled', keyAction='replace',
                    apiKey='private-agent-test-key', **changes), testToken=None)
    return asyncio.run(r.models.action(request))['catalog']['models'][-1]


@pytest.fixture
def h():
    r=create_runtime(generation_adapters=())
    pid=r.projects.create('M8-03 顺序循环验收')['id']
    model=configure(r)
    session=r.assistant.create_session(pid)
    yield dict(r=r, pid=pid, model=model, session=session)
    r.agent_engine.close();r.jobs.stop();r.archives.close();r.processes.shutdown();r.projects.close_all()


def request(h, text='帮我写一份短片剧本。', mode='write'):
    return dict(contractVersion=1, input=dict(contractVersion=1, projectId=h['pid'], sessionId=h['session']['sessionId'],
        requestId=uid(), text=text, references=[], previousRunId=None), modelId=None, mode=mode)


def records(h, run, kind):
    return h['r'].assistant.query(dict(contractVersion=1, projectId=h['pid'], query='agent.run.records',
        payload=dict(runId=run['runId'], kind=kind, after=0, limit=100)))['items']


def wait(h, run, timeout=12):
    start=time.monotonic()
    while time.monotonic()-start<timeout:
        with h['r'].assistant.store.transaction() as db:
            current=h['r'].assistant.store.run(db,h['pid'],run['runId'])
        if current['finishedAt'] or current['status']=='interrupted':return current
        time.sleep(.01)
    raise AssertionError(('run did not finish',current))


def frames(*deltas, finish='stop'):
    values=[dict(choices=[dict(index=0,delta=d)]) for d in deltas]
    if finish:values.append(dict(choices=[dict(index=0,delta={},finish_reason=finish)],usage={'total_tokens':12}))
    return httpx.Response(200,headers={'Content-Type':'text/event-stream'},content=''.join(
        'data: '+json.dumps(value,ensure_ascii=False)+'\n\n' for value in values)+('data: [DONE]\n\n' if finish else ''))


def call(name, args, cid='tool-1'):
    raw=args if isinstance(args,str) else json.dumps(args,ensure_ascii=False)
    split=len(raw)//2
    return frames({'tool_calls':[dict(index=0,id=cid,type='function',function=dict(name=name,arguments=raw[:split]))]},
        {'tool_calls':[dict(index=0,function=dict(arguments=raw[split:]))]},finish='tool_calls')


def script(h, respond):
    requests=[]
    def handler(req):
        body=json.loads(req.content);requests.append(body)
        return respond(body,len(requests))
    h['r'].models.adapter.transport=httpx.MockTransport(handler)
    return requests


def test_script_creation_uses_real_nodes_assets_versions_receipts_and_complete_pairs(h):
    def respond(body,n):
        if n==1:return call('node_create',dict(kind='text',title='短片剧本'))
        out=json.loads(body['messages'][-1]['content'])
        if n==2:return call('text_save',dict(nodeId=out['location']['nodeId'],basisRef=out['basisRef'],text='第一幕：清晨，主角走入花园。'))
        return frames({'reasoning_content':'已核对正式结果。'},{'content':'剧本已保存。'})
    requests=script(h,respond)
    value=request(h);run=h['r'].agent_engine.submit(value)['run'];result=wait(h,run)
    assert result['status']=='succeeded',result
    state=h['r'].projects.read(h['pid'])
    assert len(state['nodes'])==1 and len(state['assets'])==1 and len(state['resultVersions'])==1
    assert state['jobs']==[] and result['usage']['jobs']==0
    assert len(requests)==3 and result['usage']['modelRequests']==3
    assert requests[0]['tools'][0]['function']['name']=='project_overview'
    assert {v['function']['name'] for v in requests[0]['tools']}==set(run['authorization']['toolNames'])
    assert [m['role'] for m in requests[-1]['messages']]==['system','user','assistant','tool','assistant','tool']
    assert all(c['status']=='succeeded' for c in records(h,run,'tool_call'))
    assert all(link['receipt']['outcome']=='applied' for link in records(h,run,'operation_link'))
    assert state['nodes'][0]['id'] in result['summary']
    steps=records(h,run,'model_step')
    assert steps[-1]['response']['reasoning']=='已核对正式结果。'
    assert steps[-1]['request']['messages']==requests[-1]['messages']
    assert 'private-agent-test-key' not in json.dumps(steps,ensure_ascii=False)
    assert h['r'].agent_engine.submit(value)['run']['runId']==run['runId']
    assert len(requests)==3


@pytest.mark.parametrize('text,mode',[('请分析这个剧本方向是否合理。','read'),('帮我写一个剧本，只在对话中展示。','write')])
def test_discussion_and_explicit_chat_only_make_no_canvas_writes(h,text,mode):
    requests=script(h,lambda *_:frames({'content':'这是对话中的建议。'}))
    run=h['r'].agent_engine.submit(request(h,text,mode))['run']
    assert wait(h,run)['status']=='succeeded'
    assert {v['function']['name'] for v in requests[0]['tools']}==set(run['authorization']['toolNames'])
    assert not h['r'].projects.read(h['pid'])['nodes']
    assert not records(h,run,'operation_link')


@pytest.mark.parametrize('bad', ['{"kind":"text",}', '{"kind":"text","kind":"text"}', '{"kind":"text","x":5}'])
def test_invalid_raw_arguments_cannot_be_repaired_into_side_effects(h,bad):
    requests=script(h,lambda *_:call('node_create',bad))
    run=h['r'].agent_engine.submit(request(h))['run']
    result=wait(h,run)
    assert result['status']=='failed'
    assert len(requests)==3 and not h['r'].projects.read(h['pid'])['nodes'], (result.get('reason'),result.get('summary'),[(c['status'],c.get('result')) for c in records(h,run,'tool_call')])
    calls=records(h,run,'tool_call')
    assert calls[0]['intent']['arguments']==bad and calls[0]['status']=='not_executed'
    assert calls[0]['result']['error']['argumentCorrection']


def test_invalid_batch_is_settled_before_model_explicitly_supplies_new_correct_arguments(h):
    def respond(body,n):
        if n==1:
            return frames({'tool_calls':[
                dict(index=0,id='valid-prefix',type='function',function=dict(name='node_create',arguments='{"kind":"text","title":"不得执行"}')),
                dict(index=1,id='bad',type='function',function=dict(name='node_create',arguments='{"kind":"text","kind":"text"}'))]},finish='tool_calls')
        if n==2:
            assert len([m for m in body['messages'] if m['role']=='tool'])==2
            assert all(json.loads(m['content'])['status']=='not_executed' for m in body['messages'] if m['role']=='tool')
            return call('node_create',dict(kind='text',title='纠正后创建'),cid='corrected')
        return frames({'content':'已完成。'})
    requests=script(h,respond)
    run=h['r'].agent_engine.submit(request(h))['run'];result=wait(h,run)
    assert result['status']=='succeeded',result
    nodes=h['r'].projects.read(h['pid'])['nodes']
    assert len(nodes)==1 and nodes[0]['title']=='纠正后创建'
    assert len(requests)==3
    assert [c['status'] for c in records(h,run,'tool_call')]==['not_executed','not_executed','succeeded']
    assert len(records(h,run,'operation_link'))==1


@pytest.mark.parametrize('finish',[None,'length','content_filter','stop'])
def test_truncated_or_wrong_terminal_tool_stream_never_executes(h,finish):
    script(h,lambda *_:frames({'tool_calls':[dict(index=0,id='half',function=dict(name='node_create',arguments='{"kind":'))]},finish=finish))
    run=h['r'].agent_engine.submit(request(h))['run']
    assert wait(h,run)['status']=='failed'
    assert not h['r'].projects.read(h['pid'])['nodes'] and not records(h,run,'tool_call')
    assert records(h,run,'model_step')[0]['status']=='failed'


def test_whole_batch_is_rejected_before_executing_valid_prefix(h):
    script(h,lambda *_:frames({'tool_calls':[
        dict(index=0,id='a',function=dict(name='node_create',arguments='{"kind":"text"}')),
        dict(index=1,id='b',function=dict(name='shell',arguments='{}'))]},finish='tool_calls'))
    run=h['r'].agent_engine.submit(request(h))['run']
    assert wait(h,run)['status']=='failed'
    assert not h['r'].projects.read(h['pid'])['nodes']
    assert len(records(h,run,'tool_call'))==2


@pytest.mark.parametrize('budget,expected', [('toolCalls',1),('modelRequests',1)])
def test_durable_budgets_stop_without_unrecorded_finalization(h,budget,expected):
    h['r'].agent_engine.budget={**DEFAULT_BUDGET,budget:1}
    if budget=='toolCalls':
        script(h,lambda *_:frames({'tool_calls':[
            dict(index=i,id=str(i),function=dict(name='node_create',arguments='{"kind":"text"}')) for i in range(2)]},finish='tool_calls'))
    else:script(h,lambda *_:call('node_create',dict(kind='text')))
    run=h['r'].agent_engine.submit(request(h))['run'];out=wait(h,run)
    assert out['status']=='failed',out
    assert out['usage']['modelRequests']==expected
    assert len(h['r'].projects.read(h['pid'])['nodes'])==(0 if budget=='toolCalls' else 1)


def test_read_scope_cannot_execute_write_returned_by_model(h):
    script(h,lambda *_:call('node_create',dict(kind='text')))
    run=h['r'].agent_engine.submit(request(h,'请分析','read'))['run']
    assert wait(h,run)['status']=='failed'
    assert not h['r'].projects.read(h['pid'])['nodes']


def test_multi_turn_context_retains_complete_pairs_and_requires_fresh_basis(h):
    requests=script(h,lambda *_:frames({'content':'第一轮建议。'}))
    first=h['r'].agent_engine.submit(request(h,'分析一下','read'))['run'];wait(h,first)
    second=request(h,'进一步分析','read');second['input']['previousRunId']=first['runId']
    run=h['r'].agent_engine.submit(second)['run'];assert wait(h,run)['status']=='succeeded'
    assert [m['role'] for m in requests[-1]['messages']]==['system','user','assistant','user']
    assert requests[-1]['messages'][2]['content']=='第一轮建议。'


def test_stop_during_provider_stream_is_prompt_and_no_half_tool_runs(h):
    entered=Event()
    class Blocked(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
            entered.set()
            await asyncio.sleep(60)
    h['r'].models.adapter.transport=httpx.MockTransport(lambda _:httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=Blocked()))
    run=h['r'].agent_engine.submit(request(h))['run']
    assert entered.wait(5)
    t=time.monotonic();h['r'].agent_engine.stop(dict(contractVersion=1,projectId=h['pid'],runId=run['runId']))
    result=wait(h,run)
    assert result['status']=='stopped' and time.monotonic()-t<2
    assert records(h,run,'model_step')[0]['partialText']=='partial'
    assert not h['r'].projects.read(h['pid'])['nodes']


def test_edit_existing_text_uses_fresh_basis_and_creates_only_a_new_version(h):
    r=h['r'];pid=h['pid']
    def respond(body,n):
        if n==1:return call('node_create',dict(kind='text'))
        if n==2:
            out=json.loads(body['messages'][-1]['content'])
            return call('text_save',dict(nodeId=out['location']['nodeId'],basisRef=out['basisRef'],text='原来的剧本'))
        return frames({'content':'已保存。'})
    script(h,respond)
    first=r.agent_engine.submit(request(h))['run'];assert wait(h,first)['status']=='succeeded'
    nid=r.projects.read(pid)['nodes'][0]['id']
    def edit(body,n):
        if n==1:return call('node_read',dict(nodeId=nid))
        if n==2:
            read=json.loads(body['messages'][-1]['content'])
            return call('text_save',dict(nodeId=nid,basisRef=read['basisRef'],text='修改后的剧本'))
        return frames({'content':'已修改原剧本。'})
    script(h,edit)
    value=request(h,'修改指定剧本');value['input']['references']=[dict(nodeId=nid,resultVersionId=None)]
    second=r.agent_engine.submit(value)['run'];assert wait(h,second)['status']=='succeeded'
    state=r.projects.read(pid)
    assert len(state['nodes'])==1 and len(state['resultVersions'])==2 and len(state['assets'])==2
    assert not state['jobs']
    old={b['id'] for b in records(h,first,'read_basis')}
    assert not old.intersection({b['id'] for b in records(h,second,'read_basis')})


def test_stopping_dispatched_write_settles_it_before_finishing_and_skips_next(h,monkeypatch):
    started,release=Event(),Event();original=h['r'].commands.submit
    def blocked(*args,**kwargs):
        result=original(*args,**kwargs)
        started.set();assert release.wait(5)
        return result
    monkeypatch.setattr(h['r'].commands,'submit',blocked)
    requests=script(h,lambda *_:frames({'tool_calls':[
        dict(index=i,id=str(i),function=dict(name='node_create',arguments='{"kind":"text"}')) for i in range(2)]},finish='tool_calls'))
    run=h['r'].agent_engine.submit(request(h))['run']
    try:
        assert started.wait(5)
        for _ in range(3):h['r'].agent_engine.stop(dict(contractVersion=1,projectId=h['pid'],runId=run['runId']))
    finally:release.set()
    result=wait(h,run)
    assert result['status']=='stopped' and result['completion']=='partial'
    assert len(h['r'].projects.read(h['pid'])['nodes'])==1 and len(requests)==1
    links=records(h,run,'operation_link');assert len(links)==1 and links[0]['status']=='settled'
    assert [c['status'] for c in records(h,run,'tool_call')]==['succeeded','not_executed']


def test_unknown_write_interrupts_run_without_replay_or_next_tool(h,monkeypatch):
    original=h['r'].commands.submit
    def unknown(*args,**kwargs):
        original(*args,**kwargs)
        raise ConnectionError('simulated lost post-commit result')
    monkeypatch.setattr(h['r'].commands,'submit',unknown)
    requests=script(h,lambda *_:frames({'tool_calls':[
        dict(index=i,id=str(i),function=dict(name='node_create',arguments='{"kind":"text"}')) for i in range(2)]},finish='tool_calls'))
    value=request(h);run=h['r'].agent_engine.submit(value)['run'];result=wait(h,run)
    assert result['status']=='interrupted'
    assert len(h['r'].projects.read(h['pid'])['nodes'])==1 and len(requests)==1
    assert h['r'].agent_engine.submit(value)['run']['runId']==run['runId']
    with pytest.raises(ContractError,match='AGENT_RECONCILIATION_REQUIRED'):
        h['r'].agent_engine.submit(request(h))
    assert records(h,run,'operation_link')[0]['status']=='unknown'


def test_critical_batch_storage_failure_has_no_tool_side_effects(h,monkeypatch):
    def fail(*args,**kwargs):raise OSError('injected durable batch failure')
    monkeypatch.setattr(h['r'].assistant,'complete_model',fail)
    requests=script(h,lambda *_:call('node_create',dict(kind='text')))
    run=h['r'].agent_engine.submit(request(h))['run'];out=wait(h,run)
    assert out['status']=='failed'
    assert not h['r'].projects.read(h['pid'])['nodes'] and len(requests)==1


def test_provider_rejection_preserves_redacted_reason_without_retry(h):
    requests=script(h,lambda *_:httpx.Response(401,json={'error':{'message':'denied private-agent-test-key'}}))
    run=h['r'].agent_engine.submit(request(h))['run'];out=wait(h,run)
    assert out['status']=='failed' and 'denied' in out['summary'] and 'private-agent-test-key' not in out['summary']
    assert len(requests)==1


def test_changed_model_binding_stops_without_switching_or_retry(h,monkeypatch):
    def respond(body,n):
        if n==1:
            current=h['r'].models.config
            def changed(identity):return {**current(identity),'modelRevision':2}
            monkeypatch.setattr(h['r'].models,'config',changed)
            return call('project_overview',{})
        raise AssertionError('must not contact changed configuration')
    requests=script(h,respond)
    run=h['r'].agent_engine.submit(request(h))['run'];out=wait(h,run)
    assert out['status']=='failed' and out['stopReason']=='MODEL_CONFIGURATION_CHANGED'
    assert len(requests)==1


def test_model_timeout_does_not_repeat_the_request(h):
    class Delayed(httpx.AsyncByteStream):
        async def __aiter__(self):
            await asyncio.sleep(60)
            yield b''
    h['r'].agent_engine.budget={**DEFAULT_BUDGET,'modelTimeoutMs':30}
    h['r'].models.adapter.transport=httpx.MockTransport(lambda _:httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=Delayed()))
    run=h['r'].agent_engine.submit(request(h))['run'];out=wait(h,run)
    assert out['status']=='failed' and out['stopReason']=='MODEL_TIMEOUT'
    assert out['usage']['modelRequests']==1


def test_busy_project_and_other_project_execution_are_isolated(h):
    entered,release=Event(),Event()
    async def handler(_):
        entered.set()
        while not release.is_set():await asyncio.sleep(.01)
        return frames({'content':'完成。'})
    h['r'].models.adapter.transport=httpx.MockTransport(handler)
    first=h['r'].agent_engine.submit(request(h,'分析','read'))['run']
    try:
        assert entered.wait(5)
        with pytest.raises(ContractError,match='AGENT_PROJECT_BUSY'):h['r'].agent_engine.submit(request(h))
        pid=h['r'].projects.create('独立工程')['id'];session=h['r'].assistant.create_session(pid)
        other={**h,'pid':pid,'session':session}
        second=h['r'].agent_engine.submit(request(other,'分析','read'))['run']
        assert second['projectId']==pid
    finally:release.set()
    assert wait(h,first)['status']=='succeeded' and wait(other,second)['status']=='succeeded'


def test_context_limit_fails_without_partial_turn_or_tool_pairs(h,monkeypatch):
    from opendirector_backend.modules.assistant.context import ContextAssembler
    original=ContextAssembler.check
    def limited(self,messages):
        self.byte_limit=100
        return original(self,messages)
    monkeypatch.setattr(ContextAssembler,'check',limited)
    requests=script(h,lambda *_:frames({'content':'must never call'}))
    run=h['r'].agent_engine.submit(request(h))['run'];out=wait(h,run)
    assert out['status']=='failed' and out['stopReason']=='AGENT_CONTEXT_LIMIT'
    assert not requests and out['usage']['modelRequests']==0


def test_multiple_writes_in_one_batch_are_sequential_and_results_stay_paired(h,monkeypatch):
    original=h['r'].commands.submit
    active=maximum=0
    def tracked(*args,**kwargs):
        nonlocal active,maximum
        active+=1;maximum=max(active,maximum)
        try:
            time.sleep(.02)
            return original(*args,**kwargs)
        finally:active-=1
    monkeypatch.setattr(h['r'].commands,'submit',tracked)
    def respond(body,n):
        if n==1:return frames({'tool_calls':[
            dict(index=i,id='call-'+str(i),function=dict(name='node_create',arguments=json.dumps(dict(kind='text',title='分镜'+str(i)))))
            for i in range(2)]},finish='tool_calls')
        assert [m['tool_call_id'] for m in body['messages'] if m['role']=='tool']==['call-0','call-1']
        return frames({'content':'已创建两个分镜节点。'})
    script(h,respond)
    run=h['r'].agent_engine.submit(request(h,'创建两个分镜文本节点'))['run']
    assert wait(h,run)['status']=='succeeded'
    assert maximum==1 and len(h['r'].projects.read(h['pid'])['nodes'])==2
    assert len({link['operationId'] for link in records(h,run,'operation_link')})==2


def test_duplicate_provider_call_ids_never_execute(h):
    script(h,lambda *_:frames({'tool_calls':[
        dict(index=i,id='duplicate',function=dict(name='node_create',arguments='{"kind":"text"}')) for i in range(2)]},finish='tool_calls'))
    run=h['r'].agent_engine.submit(request(h))['run']
    assert wait(h,run)['status']=='failed'
    assert not h['r'].projects.read(h['pid'])['nodes']


def test_long_final_reply_retains_full_model_record_and_explicit_summary_limit(h):
    text='x'*70000
    script(h,lambda *_:frames({'content':text}))
    run=h['r'].agent_engine.submit(request(h,'只在对话中展示','read'))['run'];out=wait(h,run)
    assert out['status']=='succeeded'
    assert len(out['summary'])<65536 and '完整响应见模型步骤记录' in out['summary']
    assert records(h,run,'model_step')[0]['response']['text']==text


def test_oversize_provider_failure_still_settles_model_and_run(h):
    script(h,lambda *_:httpx.Response(401,json={'error':{'message':'x'*70000}}))
    run=h['r'].agent_engine.submit(request(h))['run'];out=wait(h,run)
    assert out['status']=='failed' and out['stopReason']=='MODEL_AUTH_FAILED'
    step=records(h,run,'model_step')[0]
    assert step['status']=='failed' and '上限' in step['error']['message']


def test_secret_split_between_tool_fragments_is_never_saved_or_executed(h):
    raw=json.dumps(dict(kind='text',title='private-agent-test-key'))
    script(h,lambda *_:call('node_create',raw))
    run=h['r'].agent_engine.submit(request(h))['run'];out=wait(h,run)
    assert out['status']=='failed' and out['stopReason']=='AGENT_SECRET_RESPONSE'
    assert not records(h,run,'tool_call') and not h['r'].projects.read(h['pid'])['nodes']
