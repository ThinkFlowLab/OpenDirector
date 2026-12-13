"""Real ledger transactions and public commands, without model/network calls."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import sqlite3
from uuid import uuid4

import pytest

from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.modules.assistant.rules import ASSISTANT, DEFAULT_BUDGET
from opendirector_backend.modules.assistant.service import AgentService
from opendirector_backend.modules.assistant.storage import AgentStore
from opendirector_backend.modules.assistant.stream import ModelTextBuffer
from .test_job_acceptance import harness as generation_harness, target, submission


def uid():
    return str(uuid4())


@pytest.fixture
def harness():
    runtime = create_runtime(generation_adapters=())
    pid = runtime.projects.create('M8-01 隔离验收')['id']
    service = runtime.assistant
    session = service.create_session(pid)
    try:
        yield runtime, service, pid, session
    finally:
        runtime.jobs.stop()
        runtime.archives.close()
        runtime.processes.shutdown()
        runtime.projects.close_all()


def input_for(pid, session, text='整理当前画布'):
    return dict(contractVersion=1, projectId=pid, sessionId=session['sessionId'],
                requestId=uid(), text=text, references=[], previousRunId=None)


def bindings():
    return dict(model=dict(modelId=uid(), connectionId=uid(), modelRevision=1,
                           providerId='deepseek', modelName='controlled-test'),
                tool_catalog=dict(version='controlled-v1', toolNames=['node_create', 'node_read']),
                authorization=dict(mode='write', toolNames=['node_create', 'node_read']))


def accept(h, **kwargs):
    _, service, pid, session = h
    return service.accept(input_for(pid, session), **bindings(), **kwargs)


def start(h, **kwargs):
    run = accept(h, **kwargs)
    return h[1].transition(h[2], run['runId'], 'running', expected_revision=run['revision'])


def query(h, name, **payload):
    return h[1].query(dict(contractVersion=1, projectId=h[2], query=name, payload=payload))


def get(h, run):
    return query(h, 'agent.run.get', runId=run['runId'])['run']


def records(h, run, kind):
    return query(h, 'agent.run.records', runId=run['runId'], kind=kind, after=0, limit=100)['items']


def model(h, run):
    return h[1].begin_model(h[2], run['runId'], dict(contextEpoch=0,
        messages=[{'role':'user', 'content':run['input']['text']}], basisRefs=[],
        skillEvidenceIds=[], toolCatalogVersion='controlled-v1'))


def response(text='已读取', **provider):
    return dict(text=text, reasoning='', providerFields=provider, usage={'inputTokens':12})


def test_thread_projects_stable_final_text_without_model_request_contexts(harness):
    r,s,pid,session=harness
    run=start(harness)
    step=s.begin_model(pid,run['runId'],dict(contextEpoch=0,messages=[{'role':'user','content':'PRIVATE_CONTEXT_'*10000}],
        basisRefs=[],skillEvidenceIds=[],toolCatalogVersion='controlled-v1'))
    s.complete_model(pid,run['runId'],step['id'],response=dict(text='# 正式回复',reasoning='核对需求',providerFields={'finishReason':'stop'},usage={}),tools=[])
    s.finish(pid,run['runId'],status='succeeded',completion='complete',summary='# 正式回复\n\n正式操作结果：保留API摘要')
    before=query(harness,'agent.run.events',runId=run['runId'],after=0,limit=100)
    out=query(harness,'agent.session.thread',sessionId=session['sessionId'],before=None,limit=30)
    assert out['presentations']==[dict(runId=run['runId'],text='# 正式回复',hasDetails=True)]
    assert 'PRIVATE_CONTEXT_' not in json.dumps(out)
    assert out['items'][0]['summary'].endswith('保留API摘要')
    assert query(harness,'agent.run.events',runId=run['runId'],after=0,limit=100)==before
    assert records(harness,run,'model_step')[0]['request']['messages'][0]['content'].startswith('PRIVATE_CONTEXT_')


def test_thread_paging_budgets_projected_text_and_keeps_run_identity(harness):
    _,s,pid,session=harness;ids=[]
    for _ in range(6):
        run=start(harness);step=model(harness,run);ids.append(run['runId'])
        s.complete_model(pid,run['runId'],step['id'],response=response('界'*250000,finishReason='stop'),tools=[])
        s.finish(pid,run['runId'],status='succeeded',completion='complete',summary='较长回复的摘要')
    out=query(harness,'agent.session.thread',sessionId=session['sessionId'],before=None,limit=30)
    assert [v['runId'] for v in out['items']]==ids[1:]
    assert [v['runId'] for v in out['presentations']]==ids[1:] and all(len(v['text'])==250000 for v in out['presentations'])
    assert out['nextBefore'] is not None
    earlier=query(harness,'agent.session.thread',sessionId=session['sessionId'],before=out['nextBefore'],limit=30)
    assert [v['runId'] for v in earlier['items']]==[ids[0]]
    assert earlier['presentations'][0]['runId']==ids[0] and earlier['nextBefore'] is None


def intent(name='node_create', provider_id='provider-call', arguments='{}', basis=()):
    return dict(providerCallId=provider_id, name=name, arguments=arguments, basisRefs=list(basis))


def call(h, run, **options):
    step = model(h, run)
    return h[1].complete_model(h[2], run['runId'], step['id'], response=response(), tools=[intent(**options)])[0]


def envelope(pid):
    return dict(contractVersion=1, projectId=pid, operationId=uid(), command='node.create',
                expectedVersions=[], payload={'kind':'text', 'position':{'x':0, 'y':0}})


def write(h, run):
    c = call(h, run)
    h[1].dispatch_tool(h[2], run['runId'], c['id'])
    command = envelope(h[2])
    link = h[1].prepare_operation(h[2], run['runId'], c['id'], sub_index=0, envelope=command)
    h[1].dispatch_operation(h[2], run['runId'], link['id'])
    return c, link, command


def test_admission_replay_freezes_input_model_tools_skills_and_preserves_project(harness):
    r, s, pid, session = harness
    before = r.projects.read(pid)
    request = input_for(pid, session)
    config = bindings()
    skill = dict(skillId='test.storyboard', version='1', source='controlled-fixture',
                 instructions='使用已开放的工具整理分镜。', resources=[])
    run = s.accept(request, **config, skills=[skill])
    config['model']['modelName'] = 'changed-after-accept'
    skill['instructions'] = 'changed-after-accept'
    replay = s.accept(request, **config, skills=[skill])
    assert replay == run
    assert records(harness, run, 'skill_evidence')[0]['input']['instructions'] != skill['instructions']
    assert r.projects.read(pid) == before
    assert not (r.models.store.path.parent / 'agent.sqlite3').exists()
    assert s.store.path.parent.name == 'assistant'
    assert s.store.path.stat().st_mode & 0o777 == 0o600
    assert s.store.path.parent.stat().st_mode & 0o777 == 0o700
    with pytest.raises(ContractError, match='AGENT_REQUEST_ID_REUSED'):
        s.accept({**request, 'text':'不同任务'}, **config)
    assert len(query(harness, 'agent.session.messages', sessionId=session['sessionId'], after=0, limit=100)['items']) == 1


def test_atomic_admission_across_store_instances(harness):
    r, s, pid, session = harness
    request = input_for(pid, session)
    config = bindings()
    services = [AgentService(AgentStore(s.store.path, s.store.catalog), r.projects) for _ in range(2)]
    with ThreadPoolExecutor(2) as pool:
        runs = list(pool.map(lambda svc:svc.accept(request, **config), services))
    assert runs[0] == runs[1]
    other = s.create_session(pid)
    with pytest.raises(ContractError, match='AGENT_PROJECT_BUSY'):
        s.accept(input_for(pid, other), **config)
    pid2 = r.projects.create('另一个画布')['id']
    session2 = s.create_session(pid2)
    assert s.accept(input_for(pid2, session2), **config)['projectId'] == pid2


def test_draft_compare_and_swap_is_independent_of_run_and_context(harness):
    _, s, pid, session = harness
    draft = s.save_draft(pid, session['sessionId'], dict(parts=[dict(type='text',text='未发送内容')],modelId=None,mode='write'), session['revision'])
    run = start(harness)
    current = query(harness, 'agent.session.get', sessionId=session['sessionId'])['session']
    assert current['draft']['parts'] == [dict(type='text',text='未发送内容')]
    with pytest.raises(ContractError, match='VERSION_CONFLICT'):
        s.save_draft(pid, session['sessionId'], dict(parts=[],modelId=None,mode='write'), draft['revision'])
    assert current['contextEpoch'] == 0 and get(harness, run)['status'] == 'running'


def test_full_batch_protocol_identity_invalid_json_and_immutable_results(harness):
    _, s, pid, _ = harness
    run = start(harness)
    step = model(harness, run)
    s.save_partial(pid, run['runId'], step['id'], text='已', reasoning='')
    calls = s.complete_model(pid, run['runId'], step['id'], response=response(), tools=[
        intent(arguments='{bad'), intent(name='unknown_tool', provider_id='second')])
    assert [c['sequence'] for c in calls] == [1, 2]
    assert calls[0]['intent']['arguments'] == '{bad'
    assert s.complete_model(pid, run['runId'], step['id'], response=response(), tools=[
        intent(arguments='{bad'), intent(name='unknown_tool', provider_id='second')]) == calls
    with pytest.raises(ContractError, match='AGENT_RECORD_MISMATCH'):
        s.complete_model(pid, run['runId'], step['id'], response=response('different'), tools=[])
    with pytest.raises(ContractError, match='AGENT_TOOL_SCOPE'):
        s.dispatch_tool(pid, run['runId'], calls[1]['id'])
    with pytest.raises(ContractError, match='AGENT_UNSETTLED_WORK'):
        model(harness, run)
    for c in calls:
        s.settle_tool(pid, run['runId'], c['id'], status='rejected', result={'code':'invalid_call'})
    next_step = model(harness, run)
    c2 = s.complete_model(pid, run['runId'], next_step['id'], response=response(), tools=[intent()])[0]
    assert c2['id'] != calls[0]['id'] and c2['intent']['providerCallId'] == calls[0]['intent']['providerCallId']
    assert get(harness, run)['usage']['toolCalls'] == 3


def test_batch_rolls_back_on_storage_failure(harness, monkeypatch):
    _, s, pid, _ = harness
    run = start(harness)
    step = model(harness, run)
    real = s.store.insert_record
    def failing(db, value, **kwargs):
        if value['kind'] == 'tool_call' and value['sequence'] == 2:
            raise OSError('controlled disk failure')
        return real(db, value, **kwargs)
    monkeypatch.setattr(s.store, 'insert_record', failing)
    with pytest.raises(OSError):
        s.complete_model(pid, run['runId'], step['id'], response=response(), tools=[intent(), intent(provider_id='second')])
    assert records(harness, run, 'tool_call') == []
    assert records(harness, run, 'model_step')[0]['status'] == 'dispatched'
    assert get(harness, run)['usage']['toolCalls'] == 0


def test_pending_tool_dispatch_is_strictly_sequential(harness):
    _, s, pid, _ = harness
    run = start(harness)
    step = model(harness, run)
    calls = s.complete_model(pid, run['runId'], step['id'], response=response(), tools=[intent(), intent(provider_id='next')])
    with pytest.raises(ContractError, match='AGENT_UNSETTLED_WORK'):
        s.dispatch_tool(pid, run['runId'], calls[1]['id'])
    s.dispatch_tool(pid, run['runId'], calls[0]['id'])
    with pytest.raises(ContractError, match='AGENT_STATE_CONFLICT'):
        s.dispatch_tool(pid, run['runId'], calls[0]['id'])
    s.settle_tool(pid, run['runId'], calls[0]['id'], status='succeeded', result={'text':'read'})
    s.dispatch_tool(pid, run['runId'], calls[1]['id'])


def test_original_operation_survives_lost_receipt_without_replay(harness):
    r, s, pid, _ = harness
    run = start(harness)
    c, link, command = write(harness, run)
    actual = r.commands.submit(command, origin='agent')
    assert actual['outcome'] == 'applied'
    project = r.projects.read(pid)
    reopened = AgentService(AgentStore(s.store.path, s.store.catalog), r.projects)
    assert reopened.interrupt_active() == [run['runId']]
    assert reopened.interrupt_active() == []
    assert get(harness, run)['status'] == 'interrupted'
    assert records(harness, run, 'operation_link')[0]['status'] == 'unknown'
    assert records(harness, run, 'tool_call')[0]['status'] == 'unknown'
    with pytest.raises(ContractError, match='AGENT_RECONCILIATION_REQUIRED'):
        accept(harness)
    with pytest.raises(ContractError, match='AGENT_NOT_DISPATCHABLE'):
        s.dispatch_operation(pid, run['runId'], link['id'])
    with pytest.raises(ContractError, match='AGENT_RECORD_MISMATCH'):
        s.settle_operation(pid, run['runId'], link['id'], {**actual,'operationId':uid()})
    stored = s.settle_operation(pid, run['runId'], link['id'], actual)
    assert s.settle_operation(pid, run['runId'], link['id'], actual) == stored
    s.settle_tool(pid, run['runId'], c['id'], status='succeeded', result={'nodeId':actual['location']['nodeId']})
    assert r.projects.read(pid) == project
    assert records(harness, run, 'operation_link')[0]['envelope'] == command


def test_stop_gates_new_work_but_allows_dispatched_write_settlement(harness):
    r, s, pid, _ = harness
    run = start(harness)
    c, link, command = write(harness, run)
    stopped = s.request_stop(pid, run['runId'])
    assert s.request_stop(pid, run['runId']) == stopped
    with pytest.raises(ContractError, match='AGENT_UNSETTLED_WORK'):
        s.finish(pid, run['runId'], status='stopped', completion='none', summary='stopped')
    actual = r.commands.submit(command, origin='agent')
    s.settle_operation(pid, run['runId'], link['id'], actual)
    s.settle_tool(pid, run['runId'], c['id'], status='succeeded', result={'outcome':'applied'})
    final = s.finish(pid, run['runId'], status='stopped', completion='partial', summary='已创建节点，后续已停止')
    assert final['stopRequested'] and final['finishedAt']
    assert s.finish(pid, run['runId'], status='stopped', completion='partial', summary=final['summary']) == final
    with pytest.raises(ContractError, match='AGENT_NOT_DISPATCHABLE'):
        model(harness, run)
    with pytest.raises(ContractError, match='AGENT_RECORD_MISMATCH'):
        s.finish(pid, run['runId'], status='succeeded', completion='complete', summary='changed')


def test_stop_during_model_response_persists_but_never_dispatches_batch(harness):
    _, s, pid, _ = harness
    run = start(harness)
    step = model(harness, run)
    s.request_stop(pid, run['runId'])
    calls = s.complete_model(pid, run['runId'], step['id'], response=response(), tools=[intent()])
    assert calls[0]['status'] == 'not_executed'
    s.finish(pid, run['runId'], status='stopped', completion='none', summary='已停止')


def test_restart_preserves_partial_text_and_does_not_execute_partial_tools(harness):
    r, s, pid, _ = harness
    run = start(harness)
    step = model(harness, run)
    s.save_partial(pid, run['runId'], step['id'], text='生成中', reasoning='考虑')
    before = r.projects.read(pid)
    assert s.interrupt_active() == [run['runId']]
    saved = records(harness, run, 'model_step')[0]
    assert saved['partialText'] == '生成中' and saved['status'] == 'interrupted'
    assert records(harness, run, 'tool_call') == []
    assert r.projects.read(pid) == before
    assert get(harness, run)['usage']['modelRequests'] == 1


def test_stream_buffer_coalesces_text_without_rewriting_session_or_project(harness):
    r,s,pid,session=harness
    run=start(harness);step=model(harness,run)
    project=r.projects.read(pid)
    saved_session=query(harness,'agent.session.get',sessionId=session['sessionId'])
    clock=[0.0]
    buffer=ModelTextBuffer(s,pid,run['runId'],step['id'],clock=lambda:clock[0],threshold=100)
    for _ in range(10):buffer.append(text='字')
    assert records(harness,run,'model_step')[0]['partialText']==''
    clock[0]=.11;buffer.append(reasoning='思考')
    assert records(harness,run,'model_step')[0]['partialText']=='字'*10
    buffer.append(text='末尾');buffer.flush();buffer.flush()
    events=query(harness,'agent.run.events',runId=run['runId'],after=0,limit=100)['events']
    assert len([e for e in events if e['type']=='model.partial'])==2
    assert ''.join(e['payload']['textDelta'] for e in events if e['type']=='model.partial')=='字'*10+'末尾'
    assert query(harness,'agent.session.get',sessionId=session['sessionId'])==saved_session
    assert r.projects.read(pid)==project


def test_budgets_are_durable_and_all_returned_calls_are_counted(harness):
    _, s, pid, _ = harness
    run = start(harness, budget={**DEFAULT_BUDGET,'modelRequests':1,'toolCalls':1})
    step = model(harness, run)
    calls = s.complete_model(pid, run['runId'], step['id'], response=response(), tools=[intent(),intent(provider_id='next')])
    assert len(calls) == 2 and all(c['status'] == 'not_executed' for c in calls)
    assert get(harness, run)['usage'] == dict(modelRequests=1,toolCalls=2,jobs=0,activeTimeMs=0)
    s.interrupt_active()
    current = get(harness, run)
    s.transition(pid, run['runId'], 'reconciling', expected_revision=current['revision'])
    current = get(harness, run)
    s.transition(pid, run['runId'], 'running', expected_revision=current['revision'])
    with pytest.raises(ContractError, match='AGENT_BUDGET_EXHAUSTED'):
        model(harness, run)
    entry = uid()
    charged = s.account_active_time(pid, run['runId'], entry, 600100)
    assert s.account_active_time(pid, run['runId'], entry, 600100) == charged
    assert charged['usage']['activeTimeMs'] == 600100


def test_immutable_basis_and_skill_checkpoint_have_run_scoped_ownership(harness):
    _, s, pid, session = harness
    run = start(harness, skills=[dict(skillId='test',version='1',source='fixture',instructions='固定指令',resources=[])])
    facts = {'nodeText':'原文'}
    basis = s.save_basis(pid, run['runId'], object_versions=[], selections=[], snapshot=facts)
    facts['nodeText'] = 'changed'
    evidence = records(harness, run, 'skill_evidence')[0]
    checkpoint = s.save_context(pid, run['runId'], summary='摘要', basis_refs=[basis['id']],
        skill_evidence_ids=[evidence['id']], pending_call_ids=[], job_ids=[])
    assert checkpoint['contextEpoch'] == 1
    with pytest.raises(ContractError, match='AGENT_RECORD_MISMATCH'):
        model(harness, run)  # epoch 0 is stale
    step = s.begin_model(pid, run['runId'], dict(contextEpoch=1,messages=[],basisRefs=[basis['id']],
        skillEvidenceIds=[evidence['id']],toolCatalogVersion='controlled-v1'))
    assert step['request']['basisRefs'] == [basis['id']]
    assert records(harness, run, 'read_basis')[0]['snapshot']['nodeText'] == '原文'
    with pytest.raises(ContractError, match='AGENT_RECORD_NOT_FOUND'):
        s.save_context(pid, run['runId'], summary='invalid',basis_refs=[uid()],skill_evidence_ids=[],pending_call_ids=[],job_ids=[])
    assert query(harness,'agent.session.get',sessionId=session['sessionId'])['session']['contextEpoch'] == 1


def test_events_page_and_cross_project_queries_do_not_change_engineering_history(harness):
    r, s, pid, session = harness
    run = start(harness)
    call(harness, run)
    before = r.projects.read(pid)
    seen, cursor = [], 0
    while True:
        page = query(harness,'agent.run.events',runId=run['runId'],after=cursor,limit=2)
        seen.extend(page['events']);cursor=page['nextSequence']
        if not page['hasMore']:break
    assert [e['eventSequence'] for e in seen] == list(range(1,cursor+1))
    assert not query(harness,'agent.run.events',runId=run['runId'],after=cursor,limit=2)['events']
    with pytest.raises(ContractError, match='AGENT_EVENT_CURSOR_INVALID'):
        query(harness,'agent.run.events',runId=run['runId'],after=cursor+1,limit=2)
    pid2=r.projects.create('其他画布')['id']
    for name,payload in [('agent.run.get',{'runId':run['runId']}),('agent.session.get',{'sessionId':session['sessionId']})]:
        with pytest.raises(ContractError,match='NOT_FOUND'):
            s.query(dict(contractVersion=1,projectId=pid2,query=name,payload=payload))
    assert r.projects.read(pid) == before


def test_large_query_pages_are_bounded_and_resume_without_dropping_sessions(harness):
    _,s,pid,_=harness
    for i in range(26):
        session=s.create_session(pid,'大草稿 '+str(i))
        s.save_draft(pid,session['sessionId'],dict(parts=[dict(type='text',text='界'*60000)],modelId=None,mode='write'),session['revision'])
    first=query(harness,'agent.session.list',after=0,limit=100)
    assert len(first['items'])<27 and first['nextCursor'] is not None
    second=query(harness,'agent.session.list',after=first['nextCursor'],limit=100)
    assert second['nextCursor'] is None
    assert len({v['sessionId'] for v in first['items']+second['items']})==27


@pytest.mark.parametrize('mutation',[
    lambda cfg:cfg['model'].update(apiKey='do-not-store'),
    lambda cfg:cfg['model'].update(providerId=''),
    lambda cfg:cfg['authorization'].update(toolNames=['unregistered']),
    lambda cfg:cfg.update(budget={**DEFAULT_BUDGET,'jobs':-1}),
])
def test_invalid_binding_authorization_and_secret_fields_leave_no_run(harness,mutation):
    _,s,pid,session=harness
    cfg=bindings();mutation(cfg)
    with pytest.raises(ContractError):s.accept(input_for(pid,session),**cfg)
    assert query(harness,'agent.run.list',sessionId=None,after=0,limit=100)['items']==[]


def test_record_failure_cannot_publish_a_false_event_or_partial_acceptance(harness,monkeypatch):
    _,s,pid,session=harness
    def fail(*args,**kwargs):raise OSError('controlled event storage failure')
    monkeypatch.setattr(s.store,'event',fail)
    with pytest.raises(OSError):accept(harness)
    assert query(harness,'agent.run.list',sessionId=None,after=0,limit=100)['items']==[]
    assert query(harness,'agent.session.messages',sessionId=session['sessionId'],after=0,limit=100)['items']==[]


def test_private_store_version_is_explicit_and_unknown_versions_are_not_migrated(harness):
    _,s,_,_=harness
    with sqlite3.connect(s.store.path) as db:db.execute('PRAGMA user_version=999')
    store=AgentStore(s.store.path,s.store.catalog)
    with pytest.raises(ContractError,match='AGENT_STORE_VERSION'):
        with store.transaction():pass


@pytest.mark.parametrize('job_limit',[0,1,2])
def test_job_reservation_precedes_real_admission_and_survives_stop(generation_harness,job_limit):
    gh=generation_harness;r=gh.r;s=r.assistant
    pid,node=target(gh)
    session=s.create_session(pid)
    h=(r,s,pid,session)
    run=start(h,budget={**DEFAULT_BUDGET,'jobs':job_limit})
    c=call(h,run)
    s.dispatch_tool(pid,run['runId'],c['id'])
    command=submission(gh,pid,node['id'])
    link=s.prepare_operation(pid,run['runId'],c['id'],sub_index=0,envelope=command)
    if job_limit==0:
        with pytest.raises(ContractError,match='AGENT_BUDGET_EXHAUSTED'):
            s.dispatch_operation(pid,run['runId'],link['id'])
        assert records(h,run,'operation_link')[0]['status']=='prepared'
        assert r.projects.read(pid)['jobs']==[]
        return
    s.dispatch_operation(pid,run['runId'],link['id'])
    assert get(h,run)['usage']['jobs']==1
    receipt=gh.dispatcher.submit(command,origin='agent')
    assert receipt['outcome']=='accepted'
    if job_limit==1:s.request_stop(pid,run['runId'])
    s.settle_operation(pid,run['runId'],link['id'],receipt)
    job=s.link_job(pid,run['runId'],c['id'],command['operationId'])
    assert job['jobId']==receipt['jobIds'][0]
    assert s.link_job(pid,run['runId'],c['id'],command['operationId'])==job
    observation=r.queries.execute({'contractVersion':1,'projectId':pid,'query':'job.get','payload':{'jobId':job['jobId']}})
    s.observe_job(pid,run['runId'],job['id'],observation,waiting=True)
    s.settle_tool(pid,run['runId'],c['id'],status='succeeded',result={'jobId':job['jobId'],'status':'accepted'})
    if job_limit==1:
        s.finish(pid,run['runId'],status='stopped',completion='partial',summary='已提交任务，助手已停止')
    else:
        with pytest.raises(ContractError,match='AGENT_UNSETTLED_WORK'):
            s.finish(pid,run['runId'],status='succeeded',completion='complete',summary='完成')
        s.observe_job(pid,run['runId'],job['id'],observation,waiting=False)
        s.finish(pid,run['runId'],status='succeeded',completion='complete',summary='仅提交，任务仍在运行')
    assert r.projects.read(pid)['jobs'][0]['status']=='queued'
    assert get(h,run)['usage']['jobs']==1
    assert records(h,run,'job_link')[0]['observation']['task']['job']['status']=='queued'
