"""M8-04: durable ownership and reconciliation over real public commands."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from threading import Barrier, Event
from uuid import uuid4

import pytest
from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime


def uid():return str(uuid4())


@pytest.fixture
def h():
    r=create_runtime(generation_adapters=());s=r.assistant
    pid=r.projects.create('M8-04 核对与恢复验收')['id'];session=s.create_session(pid)
    binding=r.agent_tools.registry.binding()
    run=s.accept(dict(contractVersion=1,projectId=pid,sessionId=session['sessionId'],requestId=uid(),
        text='写一份剧本并保存',references=[],previousRunId=None),
        model=dict(modelId=uid(),connectionId=uid(),modelRevision=1,providerId='deepseek',modelName='controlled'),
        tool_catalog=binding,authorization=dict(mode='write',toolNames=binding['toolNames']))
    yield dict(r=r,s=s,pid=pid,run=run)
    r.agent_engine.close();r.jobs.stop();r.archives.close();r.processes.shutdown();r.projects.close_all()


def get(h):
    with h['s'].store.transaction() as db:return h['s'].store.run(db,h['pid'],h['run']['runId'])


def start(h):
    run=get(h)
    return h['s'].transition(h['pid'],run['runId'],'running',expected_revision=run['revision'])


def pause(h):
    run=get(h)
    return h['s'].transition(h['pid'],run['runId'],'interrupted',expected_revision=run['revision'],reason='test_interruption')


def resume_request(h):return dict(contractVersion=1,projectId=h['pid'],runId=h['run']['runId'],requestId=uid())


def test_execution_lease_is_unique_and_old_epoch_cannot_dispatch(h):
    s=h['s'];rid=h['run']['runId'];owner=uid()
    _,lease,_=s.claim_execution(h['pid'],rid,owner)
    with pytest.raises(ContractError,match='AGENT_RUN_OWNED'):s.claim_execution(h['pid'],rid,uid())
    start(h)
    with s.execution_scope(rid,lease):s.check_execution(h['pid'],rid)
    pause(h);s.release_execution(rid,lease)
    run,next_lease,control=s.claim_execution(h['pid'],rid,uid(),request=resume_request(h))
    assert next_lease['epoch']==lease['epoch']+1 and run['status']=='running'
    assert control['executionEpoch']==next_lease['epoch']
    with s.execution_scope(rid,lease),pytest.raises(ContractError,match='AGENT_EXECUTION_STALE'):
        s.check_execution(h['pid'],rid)
    with s.execution_scope(rid,next_lease):s.check_execution(h['pid'],rid)


def test_resume_control_is_durable_and_idempotent(h):
    start(h);pause(h);request=resume_request(h);s=h['s'];rid=h['run']['runId']
    run,lease,control=s.claim_execution(h['pid'],rid,uid(),request=request)
    again,missing,original=s.claim_execution(h['pid'],rid,uid(),request=request)
    assert original==control and missing is None and again==run
    assert s.control(request)==control
    other=deepcopy(request);other['runId']=uid()
    with pytest.raises(ContractError,match='AGENT_CONTROL_ID_REUSED'):s.control(other)
    assert get(h)['usage']==h['run']['usage']


def test_two_resumes_cannot_own_same_run(h):
    start(h);pause(h);barrier=Barrier(2)
    def claim(_):
        barrier.wait()
        try:return h['s'].claim_execution(h['pid'],h['run']['runId'],uid(),request=resume_request(h))
        except ContractError as error:return error.code
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(claim,range(2)))
    assert len([r for r in results if isinstance(r,tuple)])==1
    assert 'AGENT_RESUME_UNAVAILABLE' in results


@pytest.mark.parametrize('status',['stopped','failed','needs_input','succeeded'])
def test_terminal_runs_cannot_be_resumed(h,status):
    start(h)
    h['s'].finish(h['pid'],h['run']['runId'],status=status,completion='complete' if status=='succeeded' else 'none',summary='结束')
    with pytest.raises(ContractError,match='AGENT_RESUME_UNAVAILABLE'):
        h['s'].claim_execution(h['pid'],h['run']['runId'],uid(),request=resume_request(h))


def test_stopped_interruption_cannot_be_resumed(h):
    start(h);h['s'].request_stop(h['pid'],h['run']['runId']);pause(h)
    with pytest.raises(ContractError,match='AGENT_RESUME_UNAVAILABLE'):
        h['s'].claim_execution(h['pid'],h['run']['runId'],uid(),request=resume_request(h))


def test_stale_owner_cannot_finish_resumed_run_or_remove_new_lease(h):
    s=h['s'];rid=h['run']['runId'];_,old,_=s.claim_execution(h['pid'],rid,uid());start(h)
    pause(h);s.release_execution(rid,old)
    _,new,_=s.claim_execution(h['pid'],rid,uid(),request=resume_request(h))
    with s.execution_scope(rid,old),pytest.raises(ContractError,match='AGENT_EXECUTION_STALE'):
        s.finish(h['pid'],rid,status='failed',completion='none',summary='late callback')
    s.release_execution(rid,old)
    with s.execution_scope(rid,new):s.check_execution(h['pid'],rid)
    assert get(h)['status']=='running'


def test_execution_guard_is_nonblocking_for_reconciler(h):
    entered,release=Event(),Event();s=h['s'];rid=h['run']['runId']
    def hold():
        with s.execution_guard(rid):entered.set();assert release.wait(5)
    with ThreadPoolExecutor(1) as pool:
        future=pool.submit(hold);assert entered.wait(5)
        try:
            with s.execution_guard(rid,blocking=False) as acquired:assert not acquired
        finally:release.set()
        future.result()


def test_host_interrupt_fences_previous_execution_epoch(h):
    s=h['s'];rid=h['run']['runId'];_,lease,_=s.claim_execution(h['pid'],rid,uid());start(h)
    assert s.interrupt_active()==[rid]
    assert not s.owner_active(rid)
    with s.execution_scope(rid,lease),pytest.raises(ContractError,match='AGENT_EXECUTION_STALE'):
        s.check_execution(h['pid'],rid)
    with s.store.transaction() as db:
        assert not s._records(db,rid,'run_control')


def records(h,kind):
    with h['s'].store.transaction() as db:return h['s']._records(db,h['run']['runId'],kind)


def pending(h,name='node_create',args=None):
    s=h['s'];rid=h['run']['runId'];run=get(h)
    if run['status']=='queued':start(h)
    step=s.begin_model(h['pid'],rid,dict(contextEpoch=0,messages=[],basisRefs=[],skillEvidenceIds=[],
        toolCatalogVersion=run['toolCatalog']['version']))
    args=dict(kind='text',title='恢复验收文本') if args is None else args
    call=s.complete_model(h['pid'],rid,step['id'],response=dict(text='',reasoning='',providerFields={},usage={}),tools=[
        dict(providerCallId='call',name=name,arguments=json.dumps(args,ensure_ascii=False),basisRefs=h['r'].agent_tools.registry.basis_refs(args))])[0]
    return call


def reconciler(h):
    from opendirector_backend.modules.assistant.recovery import Reconciler
    return Reconciler(h['s'],h['r'].agent_tools)


def unknown(h,monkeypatch,*,commit=True):
    r=h['r'];call=pending(h);original=r.commands.submit
    def lost(*args,**kwargs):
        if commit:original(*args,**kwargs)
        raise ConnectionError('fixture lost result')
    with monkeypatch.context() as m:
        m.setattr(r.commands,'submit',lost)
        out=r.agent_tools.execute(h['pid'],h['run']['runId'],call['id'])
        assert out['status']=='unknown'
    pause(h)
    return call


def test_known_receipt_repairs_lost_reply_without_second_write(h,monkeypatch):
    call=unknown(h,monkeypatch);r=h['r'];before=r.projects.read(h['pid'])
    monkeypatch.setattr(r.commands,'submit',lambda *a,**k:pytest.fail('reconcile cannot submit'))
    out=reconciler(h).reconcile(h['pid'],h['run']['runId'])
    assert out['run']['status']=='interrupted'
    assert out['recovery']['completed']==1 and out['recovery']['unknown']==0 and out['recovery']['canResume']
    assert r.projects.read(h['pid'])==before
    link=records(h,'operation_link')[0];result=records(h,'tool_call')[0]
    assert link['status']=='settled' and result['status']=='succeeded'
    assert result['result']['location']['nodeId']==before['nodes'][0]['id']
    assert result['result']['basisRef'] is None  # A recovery receipt cannot refresh a stale baseline.
    assert get(h)['usage']['modelRequests']==1


def test_absent_operation_is_only_reprepared_after_a_fenced_inspection(h,monkeypatch):
    call=unknown(h,monkeypatch,commit=False);r=h['r'];before=r.projects.read(h['pid'])
    monkeypatch.setattr(r.commands,'submit',lambda *a,**k:pytest.fail('reconcile cannot submit'))
    out=reconciler(h).reconcile(h['pid'],h['run']['runId'])
    link=records(h,'operation_link')[0]
    assert link['status']=='prepared' and link['receipt'] is None
    assert link['recoveryEvidence']['source']=='command_queue_fence'
    assert records(h,'tool_call')[0]['status']=='pending'
    assert out['recovery']['canResume'] and not before['nodes'] and r.projects.read(h['pid'])==before


def test_queue_busy_does_not_prove_absence_or_allow_resume(h,monkeypatch):
    import sqlite3
    unknown(h,monkeypatch,commit=False);r=h['r']
    session=r.projects.open(h['pid']);path=r.projects.store.directory(h['pid'])/'project.sqlite3'
    db=sqlite3.connect(path);db.execute('BEGIN IMMEDIATE')
    try:
        out=reconciler(h).reconcile(h['pid'],h['run']['runId'])
        assert not out['recovery']['canResume'] and out['recovery']['unknown']==1
        assert out['run']['stopReason']=='reconcile/COMMAND_PENDING'
        assert records(h,'operation_link')[0]['status']=='unknown'
    finally:db.rollback();db.close()
    assert reconciler(h).reconcile(h['pid'],h['run']['runId'])['recovery']['canResume']


def test_stopping_unknown_absent_operation_never_first_submits_it(h,monkeypatch):
    unknown(h,monkeypatch,commit=False);r=h['r'];h['s'].request_stop(h['pid'],h['run']['runId'])
    before=r.projects.read(h['pid'])
    monkeypatch.setattr(r.commands,'submit',lambda *a,**k:pytest.fail('stopping cannot replay'))
    out=reconciler(h).reconcile(h['pid'],h['run']['runId'])
    assert out['run']['status']=='stopped' and out['run']['completion']=='none'
    assert records(h,'operation_link')[0]['status']=='not_executed'
    assert records(h,'operation_link')[0]['receipt'] is None
    assert r.projects.read(h['pid'])==before


def test_stopping_lost_success_keeps_the_real_node_and_partial_completion(h,monkeypatch):
    unknown(h,monkeypatch);r=h['r'];h['s'].request_stop(h['pid'],h['run']['runId'])
    out=reconciler(h).reconcile(h['pid'],h['run']['runId'])
    assert out['run']['status']=='stopped' and out['run']['completion']=='partial'
    assert records(h,'operation_link')[0]['receipt']['outcome']=='applied'
    assert len(r.projects.read(h['pid'])['nodes'])==1


def test_receipt_fingerprint_mismatch_remains_unknown(h,monkeypatch):
    unknown(h,monkeypatch);r=h['r'];link=records(h,'operation_link')[0]
    # Corrupt the Agent copy, never the public business journal.
    with h['s'].store.transaction(write=True) as db:
        link['envelope']['payload']['title']='different original'
        h['s'].store.save_record(db,link)
    out=reconciler(h).reconcile(h['pid'],h['run']['runId'])
    assert out['recovery']['unknown']==1 and not out['recovery']['canResume']
    assert out['run']['stopReason']=='reconcile/OPERATION_ID_REUSED'


def test_missing_project_cannot_be_reported_as_unsubmitted(h,monkeypatch):
    unknown(h,monkeypatch,commit=False)
    def unavailable(*_):raise ContractError('PROJECT_NOT_FOUND','fixture project unavailable')
    monkeypatch.setattr(h['r'].commands,'inspect_original',unavailable)
    out=reconciler(h).reconcile(h['pid'],h['run']['runId'])
    assert out['recovery']['unknown']==1 and records(h,'operation_link')[0]['status']=='unknown'


def test_reconciliation_does_not_reset_live_writer_or_wait_for_it(h,monkeypatch):
    r=h['r'];call=pending(h);started,release=Event(),Event();original=r.commands.submit
    def slow(*args,**kwargs):
        out=original(*args,**kwargs);started.set();assert release.wait(5);return out
    monkeypatch.setattr(r.commands,'submit',slow)
    with ThreadPoolExecutor(1) as pool:
        future=pool.submit(r.agent_tools.execute,h['pid'],h['run']['runId'],call['id'])
        assert started.wait(5)
        pause(h)
        try:
            out=reconciler(h).reconcile(h['pid'],h['run']['runId'])
            assert out['recovery']['unknown']==1 and not out['recovery']['canResume']
        finally:release.set()
        assert future.result()['status']=='succeeded'
    assert len(r.projects.read(h['pid'])['nodes'])==1


def test_original_prepared_envelope_survives_external_changes(h,monkeypatch):
    call=unknown(h,monkeypatch,commit=False);s=h['s'];r=h['r'];rid=h['run']['runId']
    original=deepcopy(records(h,'operation_link')[0]['envelope'])
    reconciler(h).reconcile(h['pid'],rid)
    external=r.commands.submit(dict(contractVersion=1,projectId=h['pid'],operationId=uid(),command='node.create',
        expectedVersions=[],payload=dict(kind='text',position=dict(x=800,y=300),title='用户新建')),origin='ui')
    assert external['outcome']=='applied'
    _,lease,_=s.claim_execution(h['pid'],rid,uid(),request=resume_request(h))
    with s.execution_scope(rid,lease):out=r.agent_tools.execute(h['pid'],rid,call['id'])
    assert out['status']=='succeeded'
    assert records(h,'operation_link')[0]['envelope']==original
    assert len(r.projects.read(h['pid'])['nodes'])==2


def test_interrupted_read_is_a_lost_read_result_not_a_fake_write(h):
    call=pending(h,'project_overview',{});s=h['s'];rid=h['run']['runId']
    s.dispatch_tool(h['pid'],rid,call['id']);s.interrupt_active()
    out=reconciler(h).reconcile(h['pid'],rid)
    assert out['recovery']['failed']==1 and out['recovery']['canResume']
    assert records(h,'tool_call')[0]['result']['error']['code']=='AGENT_READ_INTERRUPTED'
    assert not records(h,'operation_link')


def test_active_clock_checkpoints_add_deltas_and_settle_idempotently(h):
    s=h['s'];rid=h['run']['runId'];entry=uid();start(h)
    s.open_active_clock(h['pid'],rid,entry)
    s.checkpoint_active_clock(h['pid'],rid,entry,1000)
    s.checkpoint_active_clock(h['pid'],rid,entry,1500)
    s.checkpoint_active_clock(h['pid'],rid,entry,1500)
    assert get(h)['usage']['activeTimeMs']==1500
    settled=s.account_active_time(h['pid'],rid,entry,2000)
    assert s.account_active_time(h['pid'],rid,entry,2000)==settled
    assert settled['usage']['activeTimeMs']==2000
    with pytest.raises(ContractError,match='AGENT_RECORD_MISMATCH'):s.account_active_time(h['pid'],rid,entry,2100)


def test_checkpoints_survive_new_store_and_new_execution_does_not_reset_usage(h):
    from opendirector_backend.modules.assistant.service import AgentService
    from opendirector_backend.modules.assistant.storage import AgentStore
    s=h['s'];rid=h['run']['runId'];start(h);entry=uid()
    s.open_active_clock(h['pid'],rid,entry);s.checkpoint_active_clock(h['pid'],rid,entry,1200)
    another=AgentService(AgentStore(s.store.path,s.store.catalog),h['r'].projects)
    next_entry=uid();another.open_active_clock(h['pid'],rid,next_entry)
    another.account_active_time(h['pid'],rid,next_entry,500)
    assert get(h)['usage']['activeTimeMs']==1700


def test_accepted_resume_survives_restart_without_scheduling_same_control_again(h):
    from opendirector_backend.modules.assistant.service import AgentService
    from opendirector_backend.modules.assistant.storage import AgentStore
    s=h['s'];rid=h['run']['runId'];start(h);pause(h);request=resume_request(h)
    _,lease,control=s.claim_execution(h['pid'],rid,uid(),request=request)
    # Crash after admission, before any worker/model/tool has started.
    another=AgentService(AgentStore(s.store.path,s.store.catalog),h['r'].projects)
    assert another.interrupt_active()==[rid]
    before=get(h)
    current,new_lease,replayed=another.claim_execution(h['pid'],rid,uid(),request=request)
    assert new_lease is None and replayed==control and current==before
    assert current['status']=='interrupted' and current['usage']==h['run']['usage']
    assert len(records(h,'run_control'))==1 and not h['r'].projects.read(h['pid'])['nodes']


def test_stale_model_callbacks_cannot_mutate_restarted_execution(h):
    s=h['s'];rid=h['run']['runId'];_,lease,_=s.claim_execution(h['pid'],rid,uid());start(h)
    step=s.begin_model(h['pid'],rid,dict(contextEpoch=0,messages=[],basisRefs=[],skillEvidenceIds=[],
        toolCatalogVersion=h['run']['toolCatalog']['version']))
    s.interrupt_active();before=records(h,'model_step')
    with s.execution_scope(rid,lease):
        with pytest.raises(ContractError,match='AGENT_EXECUTION_STALE'):
            s.complete_model(h['pid'],rid,step['id'],response=dict(text='late',reasoning='',providerFields={},usage={}),tools=[])
        with pytest.raises(ContractError,match='AGENT_EXECUTION_STALE'):
            s.fail_model(h['pid'],rid,step['id'],dict(code='LATE',message='late'))
    assert records(h,'model_step')==before and not records(h,'tool_call')


@pytest.mark.parametrize('boundary',['model','write'])
def test_restart_fences_lease_left_after_run_was_already_parked(h,boundary):
    s=h['s'];rid=h['run']['runId'];_,lease,_=s.claim_execution(h['pid'],rid,uid());start(h)
    if boundary=='model':
        s.begin_model(h['pid'],rid,dict(contextEpoch=0,messages=[],basisRefs=[],skillEvidenceIds=[],
            toolCatalogVersion=h['run']['toolCatalog']['version']))
    else:
        call=pending(h);s.dispatch_tool(h['pid'],rid,call['id'])
        link=s.prepare_operation(h['pid'],rid,call['id'],sub_index=0,envelope=dict(
            contractVersion=1,projectId=h['pid'],operationId=uid(),command='node.create',expectedVersions=[],
            payload=dict(kind='text',title='恢复验收文本',position=dict(x=10,y=20))))
        s.dispatch_operation(h['pid'],rid,link['id'])
    s.suspend_execution(h['pid'],rid)
    assert get(h)['status']=='interrupted' and s.owner_active(rid)
    before=h['r'].projects.read(h['pid'])
    assert s.interrupt_active()==[rid]
    assert not s.owner_active(rid)
    if boundary=='model':assert records(h,'model_step')[0]['status']=='interrupted'
    else:
        assert records(h,'operation_link')[0]['status']=='unknown'
        assert records(h,'tool_call')[0]['status']=='unknown'
    with s.execution_scope(rid,lease),pytest.raises(ContractError,match='AGENT_EXECUTION_STALE'):
        s.check_execution(h['pid'],rid)
    out=reconciler(h).reconcile(h['pid'],rid)
    assert out['recovery']['canResume'] and h['r'].projects.read(h['pid'])==before
    last=get(h)
    assert s.interrupt_active()==[] and get(h)==last
