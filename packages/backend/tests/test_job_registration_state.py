"""Observe slow registration and genuine failures through public task queries."""
import errno
from threading import Event

import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.jobs.executors import ExecutionFailure
from opendirector_backend.modules.jobs.queries import JobQueries
from .test_job_results import execution,done,cleaned
from .test_job_acceptance import harness,target
from .test_job_coordinator import accepted,wait
from .test_asset_publication import media


def query(manager,pid,jid):
    return JobQueries(manager).execute({'contractVersion':1,'projectId':pid,'query':'job.get','payload':{'jobId':jid}})


@pytest.mark.parametrize('kind',['text','image'])
def test_slow_automatic_registration_stays_running_and_cannot_be_resumed(execution,media,kind):
    h,configure=execution;entered=Event();release=Event();calls=[]
    def run(ctx):calls.append(ctx.job_id);ctx.output(0,kind,media[kind])
    manager,results=configure(run,start=False)
    def consume(ctx,manifests):entered.set();assert release.wait(15);results(ctx,manifests)
    manager.output_consumer=consume;manager.start();pid,node=target(h,kind);_,jid=accepted(h,pid,node)
    try:
        assert entered.wait(10);detail=query(manager,pid,jid);job=detail['task']['job']
        assert job['status']=='running' and job['phase']=='awaiting_registration' and job['checkpoint']['executionOutcome']=='completed'
        assert job['error'] is None and 'registrationError' not in job['checkpoint']
        assert all(not action['available'] for action in detail['task']['actions'].values())
        listing=JobQueries(manager).execute({'contractVersion':1,'projectId':pid,'query':'job.list','payload':{'bucket':'active'}})
        assert [row['job']['id'] for row in listing['items']]==[jid]
        with pytest.raises(ContractError,match='JOB_REGISTRATION_IN_PROGRESS'):manager.resume(pid,jid,job['revision'])
    finally:release.set()
    final=done(h,pid,jid);assert final['status']=='succeeded' and final['checkpoint']['attempt']==1 and calls==[jid]
    cleaned(results,pid)


@pytest.mark.parametrize('producer_failed',[False,True])
def test_registration_failure_is_durable_and_continue_only_registers_existing_output(execution,producer_failed):
    h,configure=execution;calls=[]
    def run(ctx):
        calls.append(ctx.job_id);ctx.output(0,'text',b'kept output')
        if producer_failed:raise ExecutionFailure('PRODUCER_FAILED','original producer reason')
    manager,results=configure(run,start=False)
    def fail(*_):raise OSError(errno.ENOSPC,'No space left on device')
    manager.output_consumer=fail;manager.start();pid,node=target(h);_,jid=accepted(h,pid,node)
    failed=wait(h,pid,jid,lambda job:bool((job['checkpoint'] or {}).get('registrationError')))
    detail=query(manager,pid,jid);error=failed['checkpoint']['registrationError']
    assert failed['status']=='interrupted' and failed['phase']=='awaiting_registration'
    assert error['code']=='JOB_REGISTRATION_REQUIRED' and 'No space left on device' in error['message']
    assert detail['task']['actions']['resume']['available'] and detail['task']['holdsResources']
    h.r.projects.close_all();assert query(manager,pid,jid)['task']['job']['checkpoint']['registrationError']==error
    manager.output_consumer=results;manager.resume(pid,jid,failed['revision'])
    final=done(h,pid,jid)
    assert final['status']==('failed' if producer_failed else 'succeeded') and calls==[jid]
    assert 'registrationError' not in final['checkpoint'] and len(final['outputs'])==1
    assert final['error']==({'code':'PRODUCER_FAILED','message':'original producer reason'} if producer_failed else None)


def test_corrupt_recovery_basis_replaces_obsolete_registration_error(execution,monkeypatch):
    h,configure=execution
    manager,results=configure(lambda ctx:ctx.output(0,'text',b'kept output'),start=False)
    def fail(*_):raise OSError(errno.ENOSPC,'No space left on device')
    manager.output_consumer=fail;manager.start();pid,node=target(h);_,jid=accepted(h,pid,node)
    wait(h,pid,jid,lambda job:bool((job['checkpoint'] or {}).get('registrationError')) and manager.active_count==0)
    def corrupt(*_):raise ContractError('INVALID_PUBLICATION','Invalid saved output')
    monkeypatch.setattr(manager.outputs,'recover',corrupt)
    manager.output_consumer=results;manager.recover_project(pid)
    detail=query(manager,pid,jid);job=detail['task']['job']
    assert job['status']=='interrupted' and job['error']['code']=='OUTPUT_RECOVERY_FAILED'
    assert 'registrationError' not in job['checkpoint'] and 'recovery' not in job['checkpoint']
    assert not detail['task']['actions']['resume']['available']
