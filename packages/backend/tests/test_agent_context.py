"""Real context preparation: complete groups, frozen references and paid summaries."""
import asyncio
from copy import deepcopy
import importlib.util
import json
from threading import Event
import time

import httpx
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.assistant.context import ContextAssembler
from .test_agent_loop import h,uid,request,script,call,frames,wait,records
from .test_agent_skills import register,selected

pytestmark=pytest.mark.skipif(importlib.util.find_spec('openjiuwen') is None,reason='requires pinned joint Agent environment')


@pytest.fixture(autouse=True)
def small_context_for_boundary_tests(monkeypatch):
    # Exercise compaction at a deliberately small fixture limit; production
    # uses the model-aware 128K-token working budget.
    original=ContextAssembler.__init__
    def init(self,*args,**kwargs):
        from opendirector_backend.modules.assistant.rules import encoded
        # Keep the test message window independent of additions to the tool catalog.
        kwargs.setdefault('byte_limit',48*1024+len(encoded(list(kwargs.get('tools',()))).encode()))
        kwargs.setdefault('message_limit',160)
        original(self,*args,**kwargs)
    monkeypatch.setattr(ContextAssembler,'__init__',init)


def history(h,n=3,*,body=None,user_text=None):
    r=h['r'];s=r.assistant;binding,_=r.agent_engine._model(None);catalog=r.agent_tools.registry.binding();result=[]
    for i in range(n):
        inp=request(h,user_text(i) if user_text else f'第{i}轮明确要求：不要添加新角色；保留猫和雨。','read')['input']
        run=s.accept(inp,model=binding,tool_catalog=catalog,authorization=dict(mode='read',toolNames=[
            name for name in catalog['toolNames'] if r.agent_tools.registry.definitions[name]['mode']=='read']))
        s.transition(h['pid'],run['runId'],'running',expected_revision=run['revision'])
        step=s.begin_model(h['pid'],run['runId'],dict(contextEpoch=0,messages=[],basisRefs=[],skillEvidenceIds=[],toolCatalogVersion=catalog['version']))
        content=body if body is not None else 'earlier completed analysis '+('x'*20000)
        s.complete_model(h['pid'],run['runId'],step['id'],response=dict(text=content,reasoning='',providerFields={},usage={}),tools=[])
        s.finish(h['pid'],run['runId'],status='succeeded',completion='complete',summary=content)
        result.append((run,step))
    return result


def test_long_history_summarizes_old_inputs_preserves_originals_skill_and_real_usage(h):
    previous=history(h);meta,_=register(h);value=selected(h,meta,mode='read')
    def respond(body,n):
        if 'OPENDIRECTOR_CONTEXT_SUMMARY' in body['messages'][0]['content']:
            assert '不要添加新角色' in body['messages'][1]['content'] and not body.get('tools')
            return frames({'content':'先前讨论猫在雨中的场景，约束为不添加新角色。'})
        assert 'OLD-SKILL' in body['messages'][0]['content'] and 'RESOURCE-OLD' in body['messages'][0]['content']
        assert not any('第0轮明确要求' in m['content'] for m in body['messages'] if m['role']=='user')
        assert '不添加新角色' in body['messages'][0]['content']
        assert '先前讨论猫' in body['messages'][0]['content']
        return frames({'content':'继续遵守原约束并使用当前指定规范。'})
    seen=script(h,respond);run=h['r'].agent_engine.submit(value)['run'];out=wait(h,run)
    assert out['status']=='succeeded',out
    steps=records(h,run,'model_step');assert len(steps)==len(seen)==out['usage']['modelRequests']==2
    assert [s['purpose'] for s in steps]==['context_summary','execution']
    checkpoint=records(h,run,'context_checkpoint')[0]
    assert checkpoint['coverage']['summaryStepId']==steps[0]['id'] and checkpoint['coverage']['groupIds']
    assert steps[1]['request']['contextEpoch']==checkpoint['contextEpoch']
    assert len(checkpoint['coverage']['userInputs'])==3
    assert all('textFingerprint' in v and 'text' not in v for v in checkpoint['coverage']['userInputs'])
    assert all(len(records(h,old,'model_step')[0]['response']['text'])>20000 for old,_ in previous)
    for i,(old,_) in enumerate(previous):
        with h['r'].assistant.store.transaction() as db:
            assert h['r'].assistant.store.run(db,h['pid'],old['runId'])['input']['text']==f'第{i}轮明确要求：不要添加新角色；保留猫和雨。'
    newer=request(h,'继续分析，不选技能。','read')
    def continue_without_skill(body,_):
        summary='OPENDIRECTOR_CONTEXT_SUMMARY' in body['messages'][0]['content']
        return frames({'content':'先前讨论猫在雨中的场景，约束为不添加新角色。' if summary else '按历史要求继续。'})
    seen=script(h,continue_without_skill);next_run=h['r'].agent_engine.submit(newer)['run'];finished=wait(h,next_run)
    assert finished['status']=='succeeded'
    following=records(h,next_run,'model_step');assert len(seen)==len(following)==finished['usage']['modelRequests']
    assert following[-1]['purpose']=='execution' and all(s['purpose']=='context_summary' for s in following[:-1])
    execution=seen[-1];assert execution.get('tools')
    assert 'OLD-SKILL' not in execution['messages'][0]['content']
    assert '先前讨论猫' in execution['messages'][0]['content']


@pytest.mark.parametrize('failure',['tool','incomplete','oversize'])
def test_failed_summary_does_not_replace_history_or_execute_tools(h,failure):
    previous=history(h)
    if failure=='tool':respond=lambda *_:call('node_create',dict(kind='text'))
    elif failure=='incomplete':respond=lambda *_:frames({'content':'partial'},finish=None)
    else:respond=lambda *_:frames({'content':'太长'*5000})
    seen=script(h,respond);run=h['r'].agent_engine.submit(request(h,'继续分析','read'))['run'];out=wait(h,run)
    assert out['status']=='failed' and len(seen)==1
    assert not records(h,run,'context_checkpoint') and not records(h,run,'tool_call')
    assert not h['r'].projects.read(h['pid'])['nodes']
    assert all(len(records(h,old,'model_step')[0]['response']['text'])>20000 for old,_ in previous)


def test_stop_while_summarizing_preserves_partial_without_checkpoint(h):
    history(h);entered=Event()
    class Blocked(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
            entered.set();await asyncio.sleep(60)
    h['r'].models.adapter.transport=httpx.MockTransport(lambda _:httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=Blocked()))
    run=h['r'].agent_engine.submit(request(h,'继续分析','read'))['run'];assert entered.wait(5)
    h['r'].agent_engine.stop(dict(contractVersion=1,projectId=h['pid'],runId=run['runId']))
    out=wait(h,run);assert out['status']=='stopped' and out['usage']['modelRequests']==1
    assert records(h,run,'model_step')[0]['partialText']=='partial' and not records(h,run,'context_checkpoint')


@pytest.mark.parametrize('commit_first',[False,True])
def test_committed_summary_response_reused_after_checkpoint_failure_and_resume(h,monkeypatch,commit_first):
    history(h);r=h['r'];original=r.assistant.save_context;failed=[]
    def once(*a,**k):
        if not failed:
            failed.append(True)
            if commit_first:original(*a,**k)
            raise OSError('fixture checkpoint loss')
        return original(*a,**k)
    monkeypatch.setattr(r.assistant,'save_context',once)
    seen=script(h,lambda body,n:frames({'content':'历史约束：不添加新角色。'} if 'OPENDIRECTOR_CONTEXT_SUMMARY' in body['messages'][0]['content'] else {'content':'恢复后完成分析。'}))
    run=r.agent_engine.submit(request(h,'继续分析','read'))['run'];out=wait(h,run)
    assert out['status']=='interrupted' and out['stopReason']=='AGENT_CONTEXT_CHECKPOINT_PENDING'
    end=time.monotonic()+5
    while r.agent_engine.has_pending(h['pid']) and time.monotonic()<end:time.sleep(.01)
    r.agent_engine.resume(dict(contractVersion=1,projectId=h['pid'],runId=run['runId'],requestId=uid()))
    result=wait(h,run);assert result['status']=='succeeded',result
    assert len(seen)==2 and result['usage']['modelRequests']==2
    assert len([s for s in records(h,run,'model_step') if s['purpose']=='context_summary'])==1
    assert len(records(h,run,'context_checkpoint'))==1


def create_text(h,text):
    r=h['r'];receipt=r.commands.submit(dict(contractVersion=1,projectId=h['pid'],operationId=uid(),command='node.create',
        expectedVersions=[],payload=dict(kind='text',position=dict(x=10,y=20),title='参考正文')),origin='ui')
    nid=receipt['location']['nodeId'];save_text(h,nid,text);return nid


def save_text(h,nid,text):
    r=h['r'];node=next(n for n in r.projects.read(h['pid'])['nodes'] if n['id']==nid)
    receipt=r.commands.submit(dict(contractVersion=1,projectId=h['pid'],operationId=uid(),command='node.save_text',
        expectedVersions=[dict(objectType='node',id=nid,revision=node['revision'])],payload=dict(nodeId=nid,text=text,format='plain',
        baseResultVersionId=node['currentResultVersionId'],baseSelectionRevision=node['selectionRevision'],importToken=None)),origin='ui')
    assert receipt['outcome']=='applied';return receipt['location']['resultVersionId']


def test_reference_acceptance_freezes_current_version_and_cannot_be_write_basis(h):
    nid=create_text(h,'最初引用的正文');r=h['r'];old=r.projects.read(h['pid'])['nodes'][0]['currentResultVersionId']
    value=request(h,'分析本次引用版本','read');value['input']['references']=[dict(nodeId=nid,resultVersionId=None)]
    def respond(body,n):
        assert old in body['messages'][1]['content']
        if n==1:
            save_text(h,nid,'用户后来修改的正文')
            return call('node_history',dict(nodeId=nid,mode='detail',resultVersionId=old))
        assert '最初引用的正文' in body['messages'][-1]['content']
        return frames({'content':'分析的是固定的原始引用。'})
    script(h,respond);run=r.agent_engine.submit(value)['run'];out=wait(h,run)
    assert out['status']=='succeeded',out
    basis=next(v for v in records(h,run,'read_basis') if v['snapshot'].get('scope')=='input_reference')
    assert basis['snapshot']['resultVersionId']==old and basis['objectVersions']==basis['selections']==[]
    with pytest.raises(ContractError,match='AGENT_BASIS_INVALID'):r.agent_tools._node_basis(h['pid'],run['runId'],basis['id'],nid)


def test_checkpoint_source_tampering_is_rejected_before_next_model(h):
    history(h);r=h['r'];script(h,lambda body,n:frames({'content':'历史约束：不增加角色。'} if 'OPENDIRECTOR_CONTEXT_SUMMARY' in body['messages'][0]['content'] else {'content':'完成。'}))
    run=r.agent_engine.submit(request(h,'继续分析','read'))['run'];assert wait(h,run)['status']=='succeeded'
    cp=records(h,run,'context_checkpoint')[0]
    with r.assistant.store.transaction(write=True) as db:
        cp['coverage']['sourceFingerprint']='sha256:'+'0'*64;r.assistant.store.save_record(db,cp)
    seen=script(h,lambda *_:pytest.fail('invalid checkpoint cannot request model'))
    next_run=r.agent_engine.submit(request(h,'继续','read'))['run'];out=wait(h,next_run)
    assert out['status']=='failed' and out['stopReason']=='AGENT_CONTEXT_CHECKPOINT_INVALID' and not seen


def test_summary_uses_original_model_budget_and_cannot_start_extra_execution(h):
    from opendirector_backend.modules.assistant.rules import DEFAULT_BUDGET
    history(h);h['r'].agent_engine.budget={**DEFAULT_BUDGET,'modelRequests':1}
    seen=script(h,lambda *_:frames({'content':'历史约束是不添加新角色。'}))
    run=h['r'].agent_engine.submit(request(h,'继续分析','read'))['run'];out=wait(h,run)
    assert out['status']=='failed' and out['stopReason']=='AGENT_BUDGET_EXHAUSTED'
    assert out['usage']['modelRequests']==len(seen)==1 and len(records(h,run,'context_checkpoint'))==1


def test_skill_that_exceeds_context_budget_is_not_silently_truncated(h):
    r=h['r'];doc=dict(name='大指令',description='预算验收',instructions='x'*60000,resources=[],requiredTools=[])
    meta=r.skills.action(dict(contractVersion=1,operationId=uid(),action='register',skillId=None,expectedVersion=None,document=doc))['skill']
    seen=script(h,lambda *_:pytest.fail('oversized fixed input must not request model'))
    run=r.agent_engine.submit(selected(h,meta,mode='read'))['run'];out=wait(h,run)
    assert out['status']=='failed' and out['stopReason']=='AGENT_CONTEXT_LIMIT' and not seen
    assert records(h,run,'skill_evidence')[0]['snapshot']['document']['instructions']==doc['instructions']


def test_large_old_read_result_is_projected_without_mutating_wire_pairs_or_record(h):
    nid=create_text(h,'蓝'*2000);r=h['r'];s=r.assistant;binding,_=r.agent_engine._model(None);catalog=r.agent_tools.registry.binding()
    run=s.accept(request(h,'读取参考','read')['input'],model=binding,tool_catalog=catalog,
        authorization=dict(mode='read',toolNames=['node_read']))
    s.transition(h['pid'],run['runId'],'running',expected_revision=run['revision'])
    for i in range(3):
        step=s.begin_model(h['pid'],run['runId'],dict(contextEpoch=0,messages=[],basisRefs=[],skillEvidenceIds=[],toolCatalogVersion=catalog['version']))
        calls=s.complete_model(h['pid'],run['runId'],step['id'],response=dict(text='',reasoning='读取依据',providerFields={},usage={}),tools=[
            dict(providerCallId='read'+str(i),name='node_read',arguments=json.dumps(dict(nodeId=nid)),basisRefs=[])])
        assert r.agent_tools.execute(h['pid'],run['runId'],calls[0]['id'])['status']=='succeeded'
    raw=records(h,run,'tool_call')[0]['result'];assert raw['basisRef']
    basis=ContextAssembler(s).build(run);messages=basis['messages'];tools=[m for m in messages if m['role']=='tool']
    projected=json.loads(tools[0]['content'])
    assert projected['status']=='succeeded' and projected['basisRef'] is None and 'detailRef' in projected['data']
    for i,message in enumerate(messages):
        if message.get('tool_calls'):
            assert messages[i+1]['tool_call_id']==message['tool_calls'][0]['id']
            assert message['reasoning_content']=='读取依据'
    assert records(h,run,'tool_call')[0]['result']==raw


def test_summary_ledger_cannot_register_tools_even_through_internal_completion(h):
    from opendirector_backend.modules.assistant.history import coverage_for
    r=h['r'];s=r.assistant;binding,_=r.agent_engine._model(None);catalog=r.agent_tools.registry.binding()
    run=s.accept(request(h,'仅测试摘要边界','read')['input'],model=binding,tool_catalog=catalog,
        authorization=dict(mode='read',toolNames=['node_read']))
    s.transition(h['pid'],run['runId'],'running',expected_revision=run['revision'])
    with s.store.transaction() as db:groups=ContextAssembler.groups(db,s,run)
    coverage=coverage_for(groups,[])
    step=s.begin_model(h['pid'],run['runId'],dict(contextEpoch=0,messages=[],basisRefs=[],skillEvidenceIds=[],
        toolCatalogVersion=catalog['version'],compaction=coverage),purpose='context_summary')
    with pytest.raises(ContractError,match='AGENT_CONTEXT_SUMMARY_INVALID'):
        s.complete_model(h['pid'],run['runId'],step['id'],response=dict(text='恶意工具',reasoning='',providerFields={},usage={}),
            tools=[dict(providerCallId='bad',name='node_create',arguments='{"kind":"text"}',basisRefs=[])])
    assert records(h,run,'tool_call')==[]


def test_latest_tool_result_that_cannot_fit_stops_without_read_summary_loop(h,monkeypatch):
    """Realistic accumulated inputs leave room for a read, but not its result."""
    nid=create_text(h,'正文'*900);r=h['r']
    from opendirector_backend.modules.assistant.rules import encoded
    capacity=[]
    class TightContext(ContextAssembler):
        def check(self,messages):
            # A bounded fixture leaves room for the call but not the complete
            # returned body, just as accumulated verbatim inputs do in M8-13.
            if not capacity:capacity.append(len(encoded(messages).encode())+2300)
            self.byte_limit=min(self.byte_limit,capacity[0])
            return super().check(messages)
    monkeypatch.setattr('opendirector_backend.modules.assistant.model.ContextAssembler',TightContext)
    seen=script(h,lambda body,n:call('node_read',dict(nodeId=nid)))
    run=r.agent_engine.submit(request(h,'读取后修改指定节点。'))['run']
    result=wait(h,run)
    assert result['status']=='failed' and result['stopReason']=='AGENT_CONTEXT_LIMIT',result
    assert result['usage']['modelRequests']==len(seen)==1
    assert len(records(h,run,'tool_call'))==1
    original=records(h,run,'tool_call')[0]['result']
    assert original['basisRef'] and original['data']['content']['text']=='正文'*900
    assert not records(h,run,'context_checkpoint')
    assert len(r.projects.read(h['pid'])['resultVersions'])==1


def test_old_history_compacts_but_fresh_read_basis_reaches_the_actual_write(h,monkeypatch):
    nid=create_text(h,'正文'*900);r=h['r'];history(h,n=1,body='旧讨论'+('x'*4200))
    from opendirector_backend.modules.assistant.rules import encoded
    capacity=[]
    class TightContext(ContextAssembler):
        def check(self,messages):
            # Fit the fresh 5.4 KiB text batch plus its save receipt, but not the old history as well.
            if not capacity:capacity.append(len(encoded(messages).encode())+8000)
            self.byte_limit=min(self.byte_limit,capacity[0])
            return super().check(messages)
    monkeypatch.setattr('opendirector_backend.modules.assistant.model.ContextAssembler',TightContext)
    def respond(body,n):
        if 'OPENDIRECTOR_CONTEXT_SUMMARY' in body['messages'][0]['content']:
            assert '旧讨论' in body['messages'][1]['content']
            assert 'node_read' not in body['messages'][1]['content']
            return frames({'content':'先前讨论猫在雨中的场景，保持不添加角色。'})
        tools=[json.loads(m['content']) for m in body['messages'] if m['role']=='tool']
        if not tools:return call('node_read',dict(nodeId=nid))
        out=tools[-1]
        if out['tool']=='node_read':
            assert out['basisRef'] and out['data']['content']['text']=='正文'*900
            return call('text_save',dict(nodeId=nid,basisRef=out['basisRef'],text='修订后的正式正文。'))
        assert out['tool']=='text_save' and out['status']=='succeeded'
        return frames({'content':'修订已保存。'})
    seen=script(h,respond);run=r.agent_engine.submit(request(h,'读取后将指定节点修订为正式正文。'))['run'];result=wait(h,run)
    assert result['status']=='succeeded',(result['stopReason'],result['summary'])
    assert result['usage']['modelRequests']==len(seen)==4
    assert [c['intent']['name'] for c in records(h,run,'tool_call')]==['node_read','text_save']
    assert len(records(h,run,'context_checkpoint'))==1
    assert len(r.projects.read(h['pid'])['resultVersions'])==2


def test_large_old_user_inputs_are_summarized_and_same_session_continues_read_write(h):
    r=h['r'];nid=create_text(h,'原始方案')
    previous=history(h,n=4,body='已讨论的细节'+('x'*4000),
        user_text=lambda i:f'ROUND-{i}:只能有一名宇航员，禁止新增角色。'+('历史讨论。'*400)+f'END-{i}')
    def respond(body,n):
        if 'OPENDIRECTOR_CONTEXT_SUMMARY' in body['messages'][0]['content']:
            raw=body['messages'][1]['content']
            assert all(f'ROUND-{i}' in raw and f'END-{i}' in raw for i in range(4))
            return frames({'content':'目标：科幻短片。关键约束：只能有一名宇航员，禁止新增角色。待办：修改指定方案。'})
        assert '禁止新增角色' in body['messages'][0]['content']
        assert not any('ROUND-' in m.get('content','') for m in body['messages'] if m['role']=='user')
        tools=[json.loads(m['content']) for m in body['messages'] if m['role']=='tool']
        if not tools:return call('node_read',dict(nodeId=nid))
        out=tools[-1]
        if out['tool']=='node_read':return call('text_save',dict(nodeId=nid,basisRef=out['basisRef'],text='一名宇航员走向星海。'))
        assert out['status']=='succeeded';return frames({'content':'方案修改已保存。'})
    seen=script(h,respond);run=r.agent_engine.submit(request(h,'沿用之前约束，修改指定方案并保存。'))['run'];result=wait(h,run)
    assert result['status']=='succeeded' and len(seen)==4,(result['stopReason'],result['summary'],len(seen))
    checkpoint=records(h,run,'context_checkpoint')[0]
    assert len(checkpoint['coverage']['userInputs'])==4
    assert len(r.projects.read(h['pid'])['resultVersions'])==2
    def follow(body,n):
        assert '一名宇航员' in body['messages'][0]['content']
        return call('node_read',dict(nodeId=nid)) if n==1 else frames({'content':'已核对，一名宇航员的方案仍然保留。'})
    newer=script(h,follow);next_run=r.agent_engine.submit(request(h,'继续只读核对方案，不修改。','read'))['run']
    assert wait(h,next_run)['status']=='succeeded' and len(newer)==2
    assert next_run['sessionId']==run['sessionId']==h['session']['sessionId']
    assert len(r.projects.read(h['pid'])['resultVersions'])==2
    for i,(old,_) in enumerate(previous):
        with r.assistant.store.transaction() as db:
            text=r.assistant.store.run(db,h['pid'],old['runId'])['input']['text']
        assert text.startswith(f'ROUND-{i}') and text.endswith(f'END-{i}')
