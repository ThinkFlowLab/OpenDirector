"""Durable controls and consistent public observations over isolated executors."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic,sleep
from uuid import uuid4

import pytest
from opendirector_contracts import ContractError
from opendirector_backend.kernel.commands import CommandDispatcher,ReceiptUnknown
from opendirector_backend.modules.jobs.controls import JobControls
from opendirector_backend.modules.jobs.queries import JobQueries
from opendirector_backend.modules.jobs.executors import Executor,Executors,ExecutionInterrupted
from opendirector_backend.modules.jobs.coordinator import JobCoordinator
from opendirector_backend.modules.jobs.outputs import JobOutputs
from .test_job_acceptance import harness,target,submission
from .test_job_coordinator import accepted,job,wait


@pytest.fixture
def public(harness):
    h=harness;managers=[]
    def configure(run,*,start=True,capabilities=None,reconcile=None,cancel=None):
        profile=Executor('controlled-only.generate.v1','1.0',('generation',),capabilities or
            {'cancel':True,'reconcile':False,'resumeModes':['restart_local']},run,run,reconcile,cancel)
        manager=JobCoordinator(h.r.projects,h.r.assets,Executors(h.catalog,[profile]),
            JobOutputs(h.r.projects,h.r.assets.files),poll_interval=.03)
        manager.controls=JobControls(manager);managers.append(manager)
        h.dispatcher=CommandDispatcher(h.r.projects,[*[d for d in h.dispatcher.definitions.values() if not d.name.startswith('job.')],*manager.controls.definitions()])
        h.dispatcher.lifecycle=h.r.recycle
        h.service.accepting=lambda:manager.accepting;h.service.notify=manager.notify;h.service.validate_profile=manager.validate_admission
        h.queries=JobQueries(manager)
        if start:manager.start()
        return manager
    yield h,configure
    for manager in managers:manager.stop(timeout=2)


def query(h,pid,name,**payload):return h.queries.execute({'contractVersion':1,'projectId':pid,'query':'job.'+name,'payload':payload})
def control(h,pid,jid,action):
    value=job(h,pid,jid)
    return {'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':'job.'+action,
            'expectedVersions':[{'objectType':'job','id':jid,'revision':value['revision']}],'payload':{'jobId':jid}}


@pytest.mark.parametrize('failure,code',[(ContractError('SCHEMA_VALIDATION_FAILED','isolated invalid project'),'SCHEMA_VALIDATION_FAILED'),
    (OSError('isolated unavailable project'),'JOB_CONTROL_RECOVERY_REQUIRED')])
def test_control_recovery_isolates_one_project_and_other_jobs_can_resume_cancel_and_stop(public,monkeypatch,failure,code):
    h,configure=public;entered=Event()
    def execute(ctx):entered.set();ctx.wait(10)
    manager=configure(execute,start=False)
    bad=h.r.projects.create('不可用工程')['id'];pid,node=target(h);_,jid=accepted(h,pid,node)
    headers=manager.projects.store.record_headers
    def isolated(identity,*args):
        if identity==bad:raise failure
        return headers(identity,*args)
    # Idle projects are discovered through headers, without full state reads.
    monkeypatch.setattr(manager.projects.store,'record_headers',isolated)
    manager.start()
    assert {'projectId':bad,'code':code} in manager.issues
    assert h.dispatcher.submit(control(h,pid,jid,'resume'))['outcome']=='applied'
    assert entered.wait(5)
    assert h.dispatcher.submit(control(h,pid,jid,'cancel'))['outcome']=='applied'
    assert wait(h,pid,jid,lambda j:j['status']=='cancelled')['cancelRequested']
    manager.controls.recover();manager.begin_stop()


def test_queries_page_filter_get_wait_and_never_open_or_write(public):
    h,configure=public;manager=configure(lambda ctx:None,start=False)
    pid,node=target(h);commands=[accepted(h,pid,node) for _ in range(3)]
    h.r.projects.close_all();before=h.r.projects.read(pid)
    one=query(h,pid,'list',limit=2);two=query(h,pid,'list',limit=2,after=one['nextCursor'])
    assert len(one['items'])==2 and len(two['items'])==1 and two['nextCursor'] is None
    assert {i['job']['id'] for i in one['items']+two['items']}=={jid for _,jid in commands}
    jid=commands[0][1];detail=query(h,pid,'get',jobId=jid)
    assert detail['inputSnapshot']['id']==detail['task']['job']['inputSnapshotId']
    assert len(query(h,pid,'list',targetNodeId=node['id'],statuses=['queued'])['items'])==3
    assert not query(h,pid,'list',bucket='finished')['items']
    waited=query(h,pid,'wait',jobId=jid,afterRevision=detail['task']['job']['revision'],timeoutMs=15)
    assert waited['timedOut'] and job(h,pid,jid)==detail['task']['job']
    with pytest.raises(ContractError,match='JOB_REVISION_AHEAD'):query(h,pid,'wait',jobId=jid,afterRevision=99,timeoutMs=0)
    assert h.r.projects.read(pid)==before and not h.r.projects.open_ids()


def test_cancel_has_atomic_receipt_replay_conflict_and_wait_observation(public):
    h,configure=public;configure(lambda ctx:None,start=False)
    pid,node=target(h);_,jid=accepted(h,pid,node);command=control(h,pid,jid,'cancel')
    receipt=h.dispatcher.submit(command,origin='cli')
    assert receipt['outcome']=='applied' and receipt['location']['jobId']==jid
    saved=job(h,pid,jid);assert saved['status']=='cancelled' and saved['controlRequests'][0]['operationId']==command['operationId']
    assert h.dispatcher.submit(command,origin='ui')==receipt
    stale=deepcopy(command);stale['operationId']=str(uuid4())
    assert h.dispatcher.submit(stale)['error']['code']=='VERSION_CONFLICT'
    assert query(h,pid,'wait',jobId=jid,afterRevision=saved['revision'],timeoutMs=30000)['timedOut'] is False
    assert query(h,pid,'list',bucket='finished')['items'][0]['job']['id']==jid


def test_running_cancel_wakes_executor_and_does_not_claim_finished_early(public):
    h,configure=public;entered=Event()
    def run(ctx):entered.set();ctx.wait(10)
    configure(run);pid,node=target(h);_,jid=accepted(h,pid,node);assert entered.wait(5)
    receipt=h.dispatcher.submit(control(h,pid,jid,'cancel'))
    assert receipt['outcome']=='applied'
    assert wait(h,pid,jid,lambda j:j['status']=='cancelled')['cancelRequested']


def test_held_queue_continues_same_job_with_public_command(public):
    h,configure=public;calls=[]
    def run(ctx):calls.append(ctx.job_id);ctx.output(0,'text',b'output')
    manager=configure(run,start=False);pid,node=target(h);_,jid=accepted(h,pid,node)
    manager.start();value=job(h,pid,jid);assert value['dispatch']['state']=='held'
    receipt=h.dispatcher.submit(control(h,pid,jid,'resume'));assert receipt['outcome']=='applied'
    final=wait(h,pid,jid,lambda j:j['phase']=='awaiting_registration')
    assert calls==[jid] and final['checkpoint']['attempt']==1


def test_reconcile_intent_is_durable_network_is_outside_transaction_and_replay_does_not_repeat(public):
    h,configure=public;entered=Event();release=Event();calls=[]
    def run(ctx):ctx.submission('submitting');raise OSError('unknown delivery')
    def reconcile(snapshot,value):
        calls.append(value['id'])
        # Another worker may be writing this project concurrently. The network
        # callback must not own a project transaction on its calling thread.
        assert not h.r.projects.open(value['projectId']).mutex._is_owned()
        entered.set();assert release.wait(6)
        return {'submission':{'state':'accepted','remoteTaskId':'original'}}
    manager=configure(run,capabilities={'cancel':False,'reconcile':True,'resumeModes':['poll_remote']},reconcile=reconcile)
    pid,node=target(h);_,jid=accepted(h,pid,node);wait(h,pid,jid,lambda j:j['status']=='interrupted')
    command=control(h,pid,jid,'reconcile');receipt=h.dispatcher.submit(command)
    assert receipt['outcome']=='applied',receipt
    assert entered.wait(5),(calls,job(h,pid,jid),manager.issues)
    assert h.r.projects.store.operation(pid,command['operationId'])['receipt']==receipt
    assert query(h,pid,'get',jobId=jid)['task']['actions']['resume']['reason']=='JOB_CONTROL_PENDING'
    assert h.dispatcher.submit(command)==receipt and calls==[jid]
    release.set();final=wait(h,pid,jid,lambda j:j['controlRequests'][0]['state']=='completed')
    assert final['submission']['remoteTaskId']=='original' and final['status']=='interrupted'
    assert h.dispatcher.submit(command)==receipt and calls==[jid]


def test_control_write_failure_rolls_back_intent_and_original_request_is_retryable(public):
    h,configure=public;configure(lambda ctx:None,start=False)
    pid,node=target(h);_,jid=accepted(h,pid,node);command=control(h,pid,jid,'cancel')
    session=h.r.projects.open(pid);before=session.snapshot()
    session.connection.execute("CREATE TEMP TRIGGER fail_control BEFORE INSERT ON operations BEGIN SELECT RAISE(ABORT,'fault'); END")
    with pytest.raises(ReceiptUnknown):h.dispatcher.submit(command)
    assert session.snapshot()==before
    session.connection.execute('DROP TRIGGER fail_control')
    assert h.dispatcher.submit(command)['outcome']=='applied'


def test_shutdown_marks_external_request_unknown_and_never_replays_it(public):
    h,configure=public;entered=Event();release=Event();calls=[]
    def run(ctx):ctx.submission('submitting');raise OSError('lost')
    def reconcile(_snapshot,value):calls.append(value['id']);entered.set();assert release.wait(8);return {'submission':{'state':'accepted','remoteTaskId':'late'}}
    manager=configure(run,capabilities={'cancel':False,'reconcile':True,'resumeModes':['poll_remote']},reconcile=reconcile)
    pid,node=target(h);_,jid=accepted(h,pid,node);wait(h,pid,jid,lambda j:j['status']=='interrupted')
    command=control(h,pid,jid,'reconcile');receipt=h.dispatcher.submit(command);assert entered.wait(5)
    manager.stop(timeout=.01);saved=job(h,pid,jid)
    assert saved['controlRequests'][0]['state']=='unknown'
    release.set();manager.stop(timeout=2)
    assert job(h,pid,jid)==saved and calls==[jid]
    assert h.dispatcher.submit(command)==receipt and calls==[jid]


def test_orphaned_remote_control_after_storage_failure_is_marked_unknown_on_original_replay(public):
    h,configure=public;calls=[];returned=Event()
    def run(ctx):ctx.submission('submitting');raise OSError('lost')
    def reconcile(_snapshot,value):
        calls.append(value['id'])
        if len(calls)==1:
            session=h.r.projects.open(value['projectId'])
            # Raw fault injection must own the session, just like normal transactions.
            # Otherwise a concurrent read can roll back the TEMP trigger itself.
            with session.mutex:
                session.connection.execute("CREATE TEMP TRIGGER fail_control_result BEFORE UPDATE ON records_jobs WHEN json_extract(NEW.payload,'$.controlRequests[0].state') != 'running' BEGIN SELECT RAISE(ABORT,'fault'); END")
        returned.set();return {'submission':{'state':'accepted','remoteTaskId':'original'}}
    manager=configure(run,capabilities={'cancel':False,'reconcile':True,'resumeModes':['poll_remote']},reconcile=reconcile)
    pid,node=target(h);_,jid=accepted(h,pid,node);wait(h,pid,jid,lambda j:j['status']=='interrupted')
    command=control(h,pid,jid,'reconcile');receipt=h.dispatcher.submit(command)
    assert receipt['outcome']=='applied',receipt
    assert returned.wait(5),(calls,job(h,pid,jid),manager.issues)
    wait(h,pid,jid,lambda j:manager.controls._thread is None)
    assert job(h,pid,jid)['controlRequests'][0]['state']=='running'
    session=h.r.projects.open(pid)
    with session.mutex:session.connection.execute('DROP TRIGGER fail_control_result')
    assert h.dispatcher.submit(command)==receipt
    assert job(h,pid,jid)['controlRequests'][0]['state']=='unknown' and calls==[jid]
    assert h.dispatcher.submit(control(h,pid,jid,'reconcile'))['outcome']=='applied'
    assert wait(h,pid,jid,lambda j:j['controlRequests'][-1]['state']=='completed')['submission']['remoteTaskId']=='original'
    assert calls==[jid,jid]


def test_remote_cancel_failure_remains_unknown_and_never_resends_original_intent(public):
    h,configure=public;calls=[]
    def run(ctx):ctx.submission('submitting');ctx.submission('accepted','original');raise ExecutionInterrupted()
    def cancel(_snapshot,value):calls.append(value['id']);raise OSError('delivery unknown')
    configure(run,capabilities={'cancel':True,'reconcile':True,'resumeModes':['poll_remote']},
        cancel=cancel,reconcile=lambda _s,_j:{'remoteCancellation':'confirmed'})
    pid,node=target(h);_,jid=accepted(h,pid,node);wait(h,pid,jid,lambda j:j['status']=='interrupted')
    command=control(h,pid,jid,'cancel');receipt=h.dispatcher.submit(command)
    value=wait(h,pid,jid,lambda j:j['controlRequests'][0]['state']=='unknown')
    assert value['status']=='interrupted' and value['remoteCancellation']=='unknown' and calls==[jid]
    assert h.dispatcher.submit(command)==receipt and calls==[jid]
    assert h.dispatcher.submit(control(h,pid,jid,'reconcile'))['outcome']=='applied'
    assert wait(h,pid,jid,lambda j:j['status']=='cancelled')['remoteCancellation']=='confirmed'


def test_wait_is_released_by_control_and_waiter_does_not_hold_write_transaction(public):
    h,configure=public;configure(lambda ctx:None,start=False)
    pid,node=target(h);_,jid=accepted(h,pid,node);before=job(h,pid,jid)
    with ThreadPoolExecutor(1) as pool:
        waiter=pool.submit(query,h,pid,'wait',jobId=jid,afterRevision=before['revision'],timeoutMs=3000)
        receipt=h.dispatcher.submit(control(h,pid,jid,'cancel'));assert receipt['outcome']=='applied'
        value=waiter.result(timeout=5)
    assert not value['timedOut'] and value['task']['job']['status']=='cancelled'
