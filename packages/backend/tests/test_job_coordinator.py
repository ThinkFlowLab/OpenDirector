"""Host task execution with real handoff bytes, never a paid model or UI test entry."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import json
import subprocess
import sys
from threading import Event
from time import monotonic,sleep

import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.jobs.coordinator import JobCoordinator
from opendirector_backend.modules.jobs.executors import (
    Executor,Executors,ExecutionInterrupted,ExecutionFailure,
)
from opendirector_backend.modules.jobs.outputs import JobOutputs
from opendirector_backend.modules.jobs.resources import SchedulingPolicy
from opendirector_backend.modules.jobs.rules import actions
from opendirector_local.lifecycle import HostLifecycle
from .test_job_acceptance import harness,target,source,submission,operation
from .test_references import add
from .test_node_content import current,text_request


CAPS={'cancel':True,'reconcile':False,'resumeModes':['restart_local']}


@pytest.fixture
def managers(harness):
    h=harness;created=[]
    def configure(execute,*,resume=None,capabilities=None,reconcile=None,cancel=None,version='1.0',start=True,policy=None):
        profile=Executor('controlled-only.generate.v1',version,('generation',),capabilities or deepcopy(CAPS),
                         execute,resume or execute,reconcile,cancel)
        manager=JobCoordinator(h.r.projects,h.r.assets,Executors(h.catalog,[profile]),
                               JobOutputs(h.r.projects,h.r.assets.files),poll_interval=0.03,policy=policy or SchedulingPolicy(workers=1))
        created.append(manager)
        h.service.notify=manager.notify
        h.service.accepting=lambda:manager.accepting
        h.service.validate_profile=manager.validate_admission
        if start:manager.start()
        return manager
    yield h,configure
    for manager in created:manager.stop(timeout=2)


def job(h,pid,jid):return next(j for j in h.r.projects.read(pid)['jobs'] if j['id']==jid)


def wait(h,pid,jid,predicate,timeout=10):
    deadline=monotonic()+timeout;latest=None
    while monotonic()<deadline:
        latest=job(h,pid,jid)
        if predicate(latest):return latest
        sleep(0.02)
    pytest.fail('Task did not reach expected state: '+str(latest))


def accepted(h,pid,node):
    command=submission(h,pid,node['id']);out=h.dispatcher.submit(command)
    assert out['outcome']=='accepted',out
    return command,out['jobIds'][0]


def handoff(h,pid,jid):return wait(h,pid,jid,lambda j:j['phase']=='awaiting_registration')


def test_execution_reads_frozen_input_writes_real_output_and_audits_stages(managers):
    h,configure=managers;entered=Event();release=Event();seen=[]
    def execute(ctx):
        seen.append(ctx.snapshot)
        ctx.report('working',None);entered.set()
        assert release.wait(5)
        ctx.output(0,'text',b'actual handoff')
    manager=configure(execute)
    pid,node=target(h);a=source(h,pid,'原参考');add(h.r,pid,a['id'],node['id'])
    baseline=h.r.projects.read(pid)['changeCursor']
    command,jid=accepted(h,pid,node)
    assert entered.wait(5),(manager.issues,job(h,pid,jid))
    running=job(h,pid,jid)
    assert running['status']=='running' and running['progress'] is None
    assert running['executionId'] and running['checkpoint']['attempt']==1
    assert h.r.commands.submit(text_request(pid,a,'新的参考'))['outcome']=='applied'
    release.set();finished=handoff(h,pid,jid)
    assert finished['status']=='interrupted' and finished['outputs']==[]
    assert finished['checkpoint']['executionOutcome']=='completed'
    assert finished['checkpoint']['recovery']['mode']=='register_outputs'
    assert not actions(finished,manager.capabilities(finished,seen[0]))['resume']['available']
    manifests=manager.outputs.recover(finished)
    assert len(manifests)==1
    assert (manager.outputs.directory(pid)/(manifests[0]['id']+'.content')).read_bytes()==b'actual handoff'
    snapshot=next(s for s in h.r.projects.read(pid)['inputSnapshots'] if s['id']==finished['inputSnapshotId'])
    assert seen==[snapshot] and snapshot['resolvedInputs'][0]['sourceTrace']['resultVersionId']==a['currentResultVersionId']
    batch=h.r.projects.changes(pid,baseline,256)
    assert batch['status']=='ok'
    assert [c['cursor'] for c in batch['changes']]==list(range(baseline+1,batch['headCursor']+1))
    records=[h.r.projects.open(pid).operation(c['operationId']) for c in batch['changes']]
    events=[r for r in records if r['origin']=='system' and r['request']['command']=='job.record_event']
    assert {'claim','progress','outputs_ready'}<={r['request']['payload']['event'] for r in events}
    with pytest.raises(ContractError):h.dispatcher.submit(events[0]['request'])
    assert h.dispatcher.submit(command)==operation(h,pid,command)['receipt']
    assert not h.r.assets.deletions.readers


def test_restart_queue_is_held_until_explicit_continue(managers):
    h,configure=managers;called=Event()
    def execute(ctx):called.set();ctx.output(0,'text',b'continued')
    manager=configure(execute,start=False)
    pid,node=target(h);_,jid=accepted(h,pid,node)
    manager.start();held=wait(h,pid,jid,lambda j:j.get('dispatch',{}).get('state')=='held')
    for _ in range(10):manager.notify()
    assert not called.wait(0.1) and held['status']=='queued' and held['checkpoint'] is None
    manager.resume(pid,jid,held['revision'])
    finished=handoff(h,pid,jid)
    assert called.is_set() and finished['checkpoint']['attempt']==1
    assert current(h.r,pid,node['id'])['runEpoch']==1


def test_stopping_refuses_new_admission_but_preserves_accepted_replay(managers):
    h,configure=managers
    manager=configure(lambda ctx:None,start=False)
    pid,node=target(h);command,jid=accepted(h,pid,node)
    original=operation(h,pid,command)['receipt']
    manager.stop()
    assert h.dispatcher.submit(command)==original
    fresh=submission(h,pid,node['id'])
    refused=h.dispatcher.submit(fresh)
    assert refused['outcome']=='rejected' and refused['error']['code']=='HOST_STOPPING'
    assert [row['id'] for row in h.r.projects.read(pid)['jobs']]==[jid]
    assert current(h.r,pid,node['id'])['runEpoch']==1


def test_single_worker_and_duplicate_wakes_never_repeat_a_ready_job(managers):
    h,configure=managers;entered=Event();release=Event();order=[]
    def execute(ctx):
        order.append(ctx.job_id)
        if len(order)==1:entered.set();assert release.wait(5)
        ctx.output(0,'text',b'one')
    manager=configure(execute)
    first_pid,first=target(h);_,one=accepted(h,first_pid,first)
    assert entered.wait(5)
    second_pid,second=target(h);_,two=accepted(h,second_pid,second)
    third_pid,third=target(h);_,three=accepted(h,third_pid,third)
    for _ in range(20):manager.notify()
    assert order==[one] and manager.active_count==1
    release.set()
    for pid,jid in [(first_pid,one),(second_pid,two),(third_pid,three)]:handoff(h,pid,jid)
    assert order[0]==one and len(order)==3 and set(order)=={one,two,three}


def test_cancel_queued_never_starts_and_running_cancel_is_confirmed(managers):
    h,configure=managers;entered=Event();calls=[]
    def execute(ctx):
        calls.append(ctx.job_id);entered.set();ctx.wait(10)
    manager=configure(execute)
    pid,node=target(h);_,one=accepted(h,pid,node);assert entered.wait(5)
    other_pid,other=target(h);_,two=accepted(h,other_pid,other)
    queued=job(h,other_pid,two)
    cancelled=manager.cancel(other_pid,two,queued['revision'])
    assert cancelled['status']=='cancelled' and cancelled['startedAt'] is None
    running=job(h,pid,one);manager.cancel(pid,one,running['revision'])
    final=wait(h,pid,one,lambda j:j['status']=='cancelled')
    assert final['cancelRequested'] and final['finishedAt'] and calls==[one]


def test_shutdown_checkpoints_without_user_cancel_and_resume_uses_original_job(managers):
    h,configure=managers;entered=Event();calls=[]
    def execute(ctx):calls.append('execute');ctx.report('working',0.2);entered.set();ctx.wait(10)
    def resume(ctx):
        calls.append('resume');assert ctx.mode=='restart_local';ctx.output(0,'text',b'resumed')
    manager=configure(execute,resume=resume)
    pid,node=target(h);command,jid=accepted(h,pid,node);assert entered.wait(5)
    original=deepcopy(h.r.projects.read(pid)['inputSnapshots'][0])
    assert manager.stop(timeout=2)
    interrupted=job(h,pid,jid)
    assert interrupted['status']=='interrupted' and not interrupted['cancelRequested']
    assert interrupted['dispatch']['state']=='held'
    h.r.projects.close_all()
    restarted=configure(execute,resume=resume)
    current_job=job(h,pid,jid)
    assert calls==['execute']
    restarted.resume(pid,jid,current_job['revision'])
    final=handoff(h,pid,jid)
    assert calls==['execute','resume'] and final['checkpoint']['attempt']==2
    assert h.r.projects.read(pid)['inputSnapshots']==[original]
    assert h.dispatcher.submit(command)['jobIds']==[jid]


def test_unknown_remote_submission_only_reconciles_then_resumes_polling(managers):
    h,configure=managers;calls=[]
    def execute(ctx):calls.append('submit');ctx.submission('submitting');raise OSError('delivery lost')
    def reconcile(snapshot,value):
        calls.append('reconcile')
        return {'submission':{'state':'accepted','remoteTaskId':'original-remote'}}
    def resume(ctx):
        calls.append('poll');assert ctx.mode=='poll_remote'
        assert ctx.job()['submission']['remoteTaskId']=='original-remote'
        ctx.output(0,'text',b'remote result')
    caps={'cancel':False,'reconcile':True,'resumeModes':['poll_remote']}
    manager=configure(execute,resume=resume,reconcile=reconcile,capabilities=caps)
    pid,node=target(h);_,jid=accepted(h,pid,node)
    interrupted=wait(h,pid,jid,lambda j:j['status']=='interrupted')
    assert interrupted['submission']=={'state':'unknown','remoteTaskId':None}
    assert interrupted['error']=={'code':'EXECUTION_FAILED','message':'执行器未能完成任务。'}
    with pytest.raises(ContractError,match='JOB_RECONCILIATION_REQUIRED'):manager.resume(pid,jid,interrupted['revision'])
    observed=manager.reconcile(pid,jid,interrupted['revision'])
    assert calls==['submit','reconcile']
    manager.resume(pid,jid,observed['revision']);handoff(h,pid,jid)
    assert calls==['submit','reconcile','poll']


@pytest.mark.parametrize('confirmed',[True,False])
def test_remote_cancel_requires_confirmation_and_unknown_is_reconciled(managers,confirmed):
    h,configure=managers;entered=Event();calls=[]
    def execute(ctx):
        calls.append('submit');ctx.submission('submitting');ctx.submission('accepted','original-id');entered.set()
        deadline=monotonic()+5
        while not ctx.cancel_requested and monotonic()<deadline:sleep(0.02)
        assert ctx.cancel_requested
        if confirmed:ctx.confirm_cancel()
        ctx.check_stop()
    def reconcile(_snapshot,_value):calls.append('reconcile');return {'remoteCancellation':'confirmed'}
    manager=configure(execute,reconcile=reconcile,capabilities={'cancel':True,'reconcile':True,'resumeModes':['poll_remote']})
    pid,node=target(h);_,jid=accepted(h,pid,node);assert entered.wait(5)
    current_job=job(h,pid,jid);manager.cancel(pid,jid,current_job['revision'])
    final=wait(h,pid,jid,lambda j:j['status'] in {'cancelled','interrupted'})
    assert final['submission']['remoteTaskId']=='original-id' and final['cancelRequested']
    if confirmed:assert final['status']=='cancelled' and final['remoteCancellation']=='confirmed'
    else:
        assert final['status']=='interrupted' and final['remoteCancellation']=='unknown'
        final=manager.reconcile(pid,jid,final['revision'])
        assert final['status']=='cancelled' and final['remoteCancellation']=='confirmed'
    assert calls==(['submit'] if confirmed else ['submit','reconcile'])


def test_executor_version_mismatch_cannot_continue_but_queue_can_be_cancelled(managers):
    h,configure=managers;called=Event()
    manager=configure(lambda ctx:called.set(),start=False)
    pid,node=target(h);_,jid=accepted(h,pid,node)
    wrong=Executor('controlled-only.generate.v1','2.0',('generation',),{'cancel':False,'reconcile':False,'resumeModes':[]},lambda ctx:called.set())
    manager.executors=Executors(h.catalog,[wrong]);manager.start()
    value=job(h,pid,jid)
    with pytest.raises(ContractError,match='REVISION_CONFLICT'):manager.resume(pid,jid,value['revision']-1)
    with pytest.raises(ContractError,match='EXECUTOR_UNAVAILABLE'):manager.resume(pid,jid,value['revision'])
    result=manager.cancel(pid,jid,value['revision'])
    assert result['status']=='cancelled' and not called.is_set()


@pytest.mark.parametrize('fault,expected',[(False,'OUTPUT_MISSING'),(True,'CONTROLLED_FAILURE')])
def test_no_fake_success_or_automatic_retry(managers,fault,expected):
    h,configure=managers;calls=[]
    def execute(ctx):
        calls.append(ctx.job_id)
        if fault:raise ExecutionFailure('CONTROLLED_FAILURE','明确的测试失败。')
    manager=configure(execute)
    pid,node=target(h);_,jid=accepted(h,pid,node)
    failed=wait(h,pid,jid,lambda j:j['status']=='failed')
    assert failed['error']['code']==expected and failed['outputs']==[]
    for _ in range(10):manager.notify()
    assert calls==[jid]


def test_stale_context_is_fenced_after_bounded_stop_and_new_attempt(managers):
    h,configure=managers;entered=Event();release=Event();old=[]
    def execute(ctx):old.append(ctx);entered.set();assert release.wait(8)
    manager=configure(execute)
    pid,node=target(h);_,jid=accepted(h,pid,node);assert entered.wait(5)
    assert not manager.stop(timeout=0.01)
    before=job(h,pid,jid)
    with pytest.raises(ExecutionInterrupted):old[0].report('late',1)
    with pytest.raises(ExecutionInterrupted):old[0].output(0,'text',b'late')
    assert job(h,pid,jid)==before
    restarted=configure(lambda ctx:ctx.output(0,'text',b'new attempt'))
    restarted.resume(pid,jid,job(h,pid,jid)['revision']);finished=handoff(h,pid,jid)
    assert finished['executionId']!=old[0].execution_id
    release.set();assert manager.stop(timeout=2)


def test_handoff_recovers_file_publish_before_manifest_without_rerun(managers,monkeypatch):
    h,configure=managers;calls=[];fail=Event();fail.set()
    def execute(ctx):calls.append(ctx.job_id);ctx.output(0,'text',b'preserved output')
    manager=configure(execute)
    original=h.r.assets.files.write_once
    def write(path,content):
        if path.parent.name=='job-outputs' and path.name.endswith('.json') and not path.name.endswith('.plan.json') and fail.is_set():
            raise OSError('interrupted manifest publication')
        return original(path,content)
    monkeypatch.setattr(h.r.assets.files,'write_once',write)
    pid,node=target(h);_,jid=accepted(h,pid,node)
    wait(h,pid,jid,lambda j:j['status']=='interrupted')
    fail.clear();manager.recover_project(pid)
    finished=handoff(h,pid,jid);manifests=manager.outputs.recover(finished)
    assert calls==[jid] and len(manifests)==1
    assert (manager.outputs.directory(pid)/(manifests[0]['id']+'.content')).read_bytes()==b'preserved output'
    assert not list(manager.outputs.directory(pid).glob('*.plan.json'))


def test_slots_cannot_overwrite_content_and_partial_outputs_preserve_failure(managers):
    h,configure=managers
    def execute(ctx):
        one=ctx.output(0,'text',b'first')
        assert ctx.output(0,'text',b'first')==one
        with pytest.raises(ContractError,match='OUTPUT_SLOT_CONFLICT'):ctx.output(0,'text',b'changed')
        raise ExecutionFailure('PARTIAL_FAILURE','部分输出后执行失败。')
    manager=configure(execute)
    pid,node=target(h);_,jid=accepted(h,pid,node)
    finished=handoff(h,pid,jid)
    assert finished['checkpoint']['executionOutcome']=='failed' and finished['error']['code']=='PARTIAL_FAILURE'
    manifest=manager.outputs.recover(finished)[0]
    assert (manager.outputs.directory(pid)/(manifest['id']+'.content')).read_bytes()==b'first'


def test_host_exit_orders_checkpoint_before_process_shutdown_and_closes_resources(managers,monkeypatch):
    h,configure=managers;entered=Event();order=[]
    def execute(ctx):ctx.report('working');entered.set();ctx.wait(10)
    manager=configure(execute,start=False)
    controlled=replace(h.r,jobs=manager,admissions=h.service,commands=h.dispatcher)
    controller=HostLifecycle(controlled);controller.restore()
    pid,node=target(h);_,jid=accepted(h,pid,node);assert entered.wait(5)
    with pytest.raises(ContractError,match='PROJECT_BUSY'):controller.close_project(pid)
    def shutdown():
        current_job=job(h,pid,jid)
        assert current_job['status']=='interrupted' and not current_job['cancelRequested']
        order.append('processes')
    monkeypatch.setattr(h.r.processes,'shutdown',shutdown)
    controller.finish()
    assert order==['processes'] and controller.state=='stopped' and not h.r.projects.open_ids()
    assert not manager.accepting and not h.r.assets.deletions.readers


def test_corrupt_handoff_cannot_continue_without_valid_evidence(managers):
    h,configure=managers;calls=[]
    def execute(ctx):calls.append(ctx.job_id);ctx.output(0,'text',b'valid')
    manager=configure(execute)
    pid,node=target(h);_,jid=accepted(h,pid,node);finished=handoff(h,pid,jid)
    manifest=manager.outputs.recover(finished)[0]
    (manager.outputs.directory(pid)/(manifest['id']+'.content')).write_bytes(b'corrupt')
    manager.recover_project(pid)
    after=job(h,pid,jid)
    assert after['error']['code']=='OUTPUT_RECOVERY_FAILED' and calls==[jid]
    with pytest.raises(ContractError):manager.resume(pid,jid,after['revision'])


def test_killed_host_recovers_running_as_interrupted_without_automatic_execution(managers,tmp_path):
    h,configure=managers
    manager=configure(lambda ctx:ctx.output(0,'text',b'after kill'),start=False)
    pid,node=target(h);_,jid=accepted(h,pid,node)
    h.r.projects.close_all();ready=tmp_path/'worker-ready'
    code='''import sys,time
from pathlib import Path
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.modules.jobs.executors import Executor,Executors
from opendirector_backend.modules.jobs.coordinator import JobCoordinator
from opendirector_backend.modules.jobs.outputs import JobOutputs
r=create_runtime()
def execute(ctx):
    ctx.report('before_crash',0.2)
    Path(sys.argv[3]).write_text(ctx.execution_id)
    time.sleep(120)
e=Executor('controlled-only.generate.v1','1.0',('generation',),{'cancel':True,'reconcile':False,'resumeModes':['restart_local']},execute,execute)
c=JobCoordinator(r.projects,r.assets,Executors(r.nodes.catalog,[e]),JobOutputs(r.projects,r.assets.files),poll_interval=0.03)
c.start()
j=next(j for j in r.projects.read(sys.argv[1])['jobs'] if j['id']==sys.argv[2])
c.resume(sys.argv[1],sys.argv[2],j['revision'])
time.sleep(120)
'''
    child=subprocess.Popen([sys.executable,'-c',code,pid,jid,str(ready)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        deadline=monotonic()+15
        while not ready.exists() and child.poll() is None and monotonic()<deadline:sleep(0.05)
        assert ready.exists(),child.communicate(timeout=1) if child.poll() is not None else 'child did not start'
        child.kill();child.wait(timeout=5)
        manager.start();restored=job(h,pid,jid)
        assert restored['status']=='interrupted' and restored['phase']=='before_crash'
        assert restored['dispatch']['state']=='held' and not restored['cancelRequested']
        manager.resume(pid,jid,restored['revision'])
        assert handoff(h,pid,jid)['checkpoint']['attempt']==2
    finally:
        if child.poll() is None:child.kill();child.wait(timeout=5)
