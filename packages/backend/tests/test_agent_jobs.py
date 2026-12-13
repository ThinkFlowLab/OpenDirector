"""Task observations, host waits and original controls over public task facts."""
from copy import deepcopy
import json
from uuid import uuid4
import pytest
from opendirector_contracts import ContractError
from .test_agent_tools import h, start, pending, records


def uid():return str(uuid4())


def task_view(pid):
    return dict(jobId=uid(),projectId=pid,targetNodeId=uid(),targetTitle='视频 1',targetExists=True,currentOutputAdopted=False,revision=1,kind='generation',status='queued',
        phase='queued',progress=None,submissionState='not_submitted',cancelRequested=False,remoteCancellation='not_requested',
        actions={'cancel':{'available':True,'reason':None},'reconcile':{'available':False,'reason':'NOT_NEEDED'},'resume':{'available':False,'reason':'NOT_NEEDED'}},
        error=None,holdsResources=True,outputs=[],outputCount=0,adoptions=[],adoptionKnown=True,controls=[],attention=False,detailsTruncated=False)


def test_observing_existing_tasks_never_forges_submission_or_charges_jobs(h):
    run=start(h);call=pending(h,'node_read',{'nodeId':uid()});s=h['s'];pid=h['pid'];rid=run['runId']
    s.dispatch_tool(pid,rid,call['id']);task=task_view(pid)
    one=s.observe_task(pid,rid,call['id'],task,waiting=True)
    assert s.observe_task(pid,rid,call['id'],task,waiting=True)==one
    assert not records(h,'job_link') and not records(h,'operation_link')
    assert h['bridge']._state(pid,rid,call['id'])[0]['usage']['jobs']==0
    wrong=deepcopy(task);wrong['projectId']=uid()
    with pytest.raises(ContractError,match='AGENT_RECORD_MISMATCH'):s.observe_task(pid,rid,call['id'],wrong)
    task['revision']=2;s.observe_task(pid,rid,call['id'],task,waiting=True)
    task['revision']=1
    with pytest.raises(ContractError,match='AGENT_RECORD_MISMATCH'):s.observe_task(pid,rid,call['id'],task)
    task['revision']=2
    wait=s.begin_job_wait(pid,rid,call['id'],[task['jobId']])
    assert h['bridge']._state(pid,rid,call['id'])[0]['status']=='waiting_jobs'
    assert s.complete_job_wait(pid,rid,wait['id'],[task],'stopped')['state']=='stopped'
    assert not records(h,'job_observation')[0]['waiting']
    assert h['bridge']._state(pid,rid,call['id'])[0]['status']=='running'


def test_wait_requires_all_tasks_read_and_has_immutable_result(h):
    run=start(h);call=pending(h,'node_read',{'nodeId':uid()});s=h['s'];pid=h['pid'];rid=run['runId'];s.dispatch_tool(pid,rid,call['id'])
    task=task_view(pid)
    with pytest.raises(ContractError,match='AGENT_RECORD_MISMATCH'):s.begin_job_wait(pid,rid,call['id'],[task['jobId']])
    s.observe_task(pid,rid,call['id'],task,waiting=True)
    wait=s.begin_job_wait(pid,rid,call['id'],[task['jobId']])
    done=s.complete_job_wait(pid,rid,wait['id'],[task],'timeout')
    assert s.complete_job_wait(pid,rid,wait['id'],[task],'timeout')==done
    with pytest.raises(ContractError,match='AGENT_RECORD_MISMATCH'):s.complete_job_wait(pid,rid,wait['id'],[task],'completed')


@pytest.mark.parametrize('name,args',[('JobGet',{'jobId':uid()}),('AwaitJobs',{'jobIds':[uid(),uid()]}),('JobCancel',{'jobId':uid(),'basisRef':uid()}),('JobList',{'bucket':'active','limit':4})])
def test_job_arguments_reject_extra_fields_and_cross_project_authority(h,name,args):
    catalog=h['r'].nodes.catalog;schema='urn:opendirector:contracts:v1:assistant-tools#/$defs/'+name+'Arguments'
    catalog.validate(schema,args)
    with pytest.raises(ContractError):catalog.validate(schema,dict(args,projectId=uid()))
    if name=='AwaitJobs':
        with pytest.raises(ContractError):catalog.validate(schema,{'jobIds':[args['jobIds'][0]]*2})

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from .test_job_acceptance import harness, target
from .test_job_results import execution, done
from .test_job_coordinator import accepted, job
from opendirector_backend.modules.assistant.tool_bridge import ToolBridge
from opendirector_backend.modules.jobs.queries import JobQueries


def agent_for(tasks, pid, *, mode='write'):
    r=tasks.r;r.queries.jobs=tasks.queries
    bridge=ToolBridge(r.assistant,r.queries,tasks.dispatcher,r.assets,r.nodes)
    a=dict(r=r,s=r.assistant,pid=pid,session=r.assistant.create_session(pid),bridge=bridge)
    start(a,mode=mode);return a


def call(a,name,args):
    c=pending(a,name,args)
    return a['bridge'].execute(a['pid'],a['run']['runId'],c['id'])


def test_task_queries_reuse_public_facts_with_control_basis_and_no_project_write(execution):
    t,configure=execution;manager,_=configure(lambda ctx:ctx.output(0,'text',b'output'),start=False)
    t.queries=JobQueries(manager);pid,node=target(t);_,jid=accepted(t,pid,node);a=agent_for(t,pid,mode='read')
    before=deepcopy(t.r.projects.read(pid));listed=call(a,'job_list',{'targetNodeId':node['id'],'limit':1})
    assert listed['status']=='succeeded',listed
    assert listed['data']['items'][0]['jobId']==jid and not listed['data']['items'][0]['adoptionKnown']
    read=call(a,'job_get',{'jobId':jid});assert read['status']=='succeeded',read
    assert read['basisRef'] and read['data']['task']['actions']['cancel']['available']
    assert call(a,'job_get',{'jobId':uid()})['error']['code']=='NOT_FOUND'
    assert t.r.projects.read(pid)==before
    assert not records(a,'job_link') and not records(a,'operation_link')


def test_wait_for_completed_jobs_preserves_registered_outputs_and_retained_adoption(execution):
    t,configure=execution;manager,_=configure(lambda ctx:ctx.output(0,'text',b'real registered output'))
    t.queries=JobQueries(manager);pid,node=target(t);_,first=accepted(t,pid,node);done(t,pid,first)
    node=next(n for n in t.r.projects.read(pid)['nodes'] if n['id']==node['id']);_,second=accepted(t,pid,node);done(t,pid,second)
    a=agent_for(t,pid);out=call(a,'await_jobs',{'jobIds':[second,first]})
    assert out['status']=='succeeded',out
    assert out['data']['outcome']=='completed'
    assert [j['jobId'] for j in out['data']['tasks']]==[second,first]
    assert all(j['outputCount']==1 and j['outputs'] and j['adoptionKnown'] for j in out['data']['tasks'])
    assert len(records(a,'job_wait'))==1 and not any(j['waiting'] for j in records(a,'job_observation'))
    assert a['bridge']._state(pid,a['run']['runId'],records(a,'tool_call')[0]['id'])[0]['usage']['jobs']==0


def test_wait_is_commit_driven_and_stop_does_not_cancel_task(execution,monkeypatch):
    t,configure=execution;entered=Event();release=Event()
    def execute(ctx):entered.set();assert release.wait(10);ctx.output(0,'text',b'kept')
    manager,_=configure(execute);t.queries=JobQueries(manager);pid,node=target(t);_,jid=accepted(t,pid,node)
    assert entered.wait(5);a=agent_for(t,pid);c=pending(a,'await_jobs',{'jobIds':[jid]});seen=[]
    original=a['bridge'].tasks.views
    def views(*args):seen.append(monotonic());return original(*args)
    monkeypatch.setattr(a['bridge'].tasks,'views',views)
    listeners=len(t.r.projects.store.commit_listeners)
    try:
        with ThreadPoolExecutor() as pool:
            future=pool.submit(a['bridge'].execute,pid,a['run']['runId'],c['id'])
            until=monotonic()+5
            while not records(a,'job_wait') and monotonic()<until:sleep(.02)
            sleep(.6)
            assert len(seen)==1,seen
            a['s'].request_stop(pid,a['run']['runId'])
            out=future.result(timeout=3)
        assert out['data']['outcome']=='stopped' and not job(t,pid,jid)['cancelRequested']
        assert len(t.r.projects.store.commit_listeners)==listeners
        assert len(records(a,'model_step'))==1 and len(records(a,'job_wait'))==1
    finally:release.set()
    done(t,pid,jid)


def test_wait_resumes_after_commit_and_reads_one_batch(execution,monkeypatch):
    t,configure=execution;entered=Event();release=Event()
    def execute(ctx):entered.set();assert release.wait(10);ctx.output(0,'text',b'joined')
    manager,_=configure(execute);t.queries=JobQueries(manager);pid,node=target(t);_,jid=accepted(t,pid,node)
    assert entered.wait(5);a=agent_for(t,pid);c=pending(a,'await_jobs',{'jobIds':[jid]})
    try:
        with ThreadPoolExecutor() as pool:
            future=pool.submit(a['bridge'].execute,pid,a['run']['runId'],c['id'])
            until=monotonic()+5
            while not records(a,'job_wait') and monotonic()<until:sleep(.02)
            release.set();out=future.result(timeout=8)
        assert out['data']['outcome']=='completed',out
        assert out['data']['tasks'][0]['outputs'][0]['resultVersionId']==job(t,pid,jid)['outputs'][0]['resultVersionId']
        assert a['bridge']._state(pid,a['run']['runId'],c['id'])[0]['status']=='running'
    finally:release.set()

from .test_job_controls import public, control as public_control
from opendirector_backend.modules.assistant.recovery import Reconciler


def test_agent_cancel_has_formal_receipt_no_new_job_and_rejects_stale_basis(public):
    t,configure=public;configure(lambda ctx:None,start=False);pid,node=target(t);_,jid=accepted(t,pid,node)
    a=agent_for(t,pid);read=call(a,'job_get',{'jobId':jid});before=set(j['id'] for j in t.r.projects.read(pid)['jobs'])
    out=call(a,'job_cancel',{'jobId':jid,'basisRef':read['basisRef']})
    assert out['status']=='succeeded',out
    assert out['data']['controlAccepted'] and out['data']['task']['status']=='cancelled'
    assert job(t,pid,jid)['controlRequests'][0]['operationId']==out['operationId']
    assert set(j['id'] for j in t.r.projects.read(pid)['jobs'])==before
    stale=call(a,'job_cancel',{'jobId':jid,'basisRef':read['basisRef']})
    assert stale['status']=='rejected' and stale['error']['code']=='VERSION_CONFLICT',stale
    wrong=call(a,'job_cancel',{'jobId':uid(),'basisRef':read['basisRef']})
    assert wrong['error']['code']=='AGENT_BASIS_INVALID'
    links=records(a,'operation_link');assert all(l['status']=='settled' for l in links)
    assert not records(a,'job_link')


def test_agent_controls_do_not_bypass_read_mode_or_advertise_unsupported_action(public):
    t,configure=public;configure(lambda ctx:None,start=False);pid,node=target(t);_,jid=accepted(t,pid,node)
    a=agent_for(t,pid,mode='read');read=call(a,'job_get',{'jobId':jid})
    out=call(a,'job_cancel',{'jobId':jid,'basisRef':read['basisRef']})
    assert out['status']=='rejected' and out['error']['code']=='AGENT_TOOL_SCOPE'
    assert not job(t,pid,jid)['cancelRequested']


def test_lost_control_response_reconciles_original_receipt_without_resubmitting(public,monkeypatch):
    t,configure=public;configure(lambda ctx:None,start=False);pid,node=target(t);_,jid=accepted(t,pid,node)
    a=agent_for(t,pid);read=call(a,'job_get',{'jobId':jid});c=pending(a,'job_cancel',{'jobId':jid,'basisRef':read['basisRef']})
    submit=t.dispatcher.submit;sent=[]
    def lose(command,**kwargs):
        sent.append(command['operationId']);submit(command,**kwargs);raise OSError('lost response')
    monkeypatch.setattr(t.dispatcher,'submit',lose)
    out=a['bridge'].execute(pid,a['run']['runId'],c['id']);assert out['status']=='unknown'
    a['s'].interrupt_active()
    result=Reconciler(a['s'],a['bridge']).reconcile(pid,a['run']['runId'])
    assert result['recovery']['unknown']==0 and result['recovery']['canResume'], result
    assert len(sent)==1 and len(job(t,pid,jid)['controlRequests'])==1
    assert records(a,'tool_call')[-1]['result']['data']['controlAccepted']


def test_interrupted_wait_reconciles_then_continues_same_checkpoint(public):
    t,configure=public;configure(lambda ctx:None,start=False);pid,node=target(t);_,jid=accepted(t,pid,node)
    a=agent_for(t,pid);c=pending(a,'await_jobs',{'jobIds':[jid]});rid=a['run']['runId']
    with ThreadPoolExecutor() as pool:
        future=pool.submit(a['bridge'].execute,pid,rid,c['id'])
        until=monotonic()+5
        while not records(a,'job_wait') and monotonic()<until:sleep(.02)
        original=records(a,'job_wait')[0]
        a['s'].suspend_execution(pid,rid)
        with pytest.raises(ContractError,match='AGENT_WAIT_SUSPENDED'):future.result(timeout=3)
    a['s'].interrupt_active();check=Reconciler(a['s'],a['bridge']).reconcile(pid,rid)
    assert check['recovery']['canResume'] and records(a,'tool_call')[-1]['status']=='pending'
    assert records(a,'job_wait')[0]['id']==original['id']
    assert records(a,'job_wait')[0]['deadlineAt']==original['deadlineAt']
    command=public_control(t,pid,jid,'cancel');t.dispatcher.submit(command)
    a['s'].transition(pid,rid,'reconciling',expected_revision=check['run']['revision'])
    current=a['bridge']._state(pid,rid,c['id'])[0]
    a['s'].transition(pid,rid,'running',expected_revision=current['revision'])
    out=a['bridge'].execute(pid,rid,c['id'])
    assert out['data']['outcome']=='attention' and out['data']['waitId']==original['id']
    assert len(records(a,'job_wait'))==1


def test_wait_finished_before_response_recovers_once_without_rewaiting(execution,monkeypatch):
    t,configure=execution;manager,_=configure(lambda ctx:ctx.output(0,'text',b'persisted'))
    t.queries=JobQueries(manager);pid,node=target(t);_,jid=accepted(t,pid,node);done(t,pid,jid)
    a=agent_for(t,pid);c=pending(a,'await_jobs',{'jobIds':[jid]});s=a['s'];settle=s.settle_tool
    def crash(*args,**kwargs):raise OSError('after wait checkpoint')
    monkeypatch.setattr(s,'settle_tool',crash)
    with pytest.raises(OSError):a['bridge'].execute(pid,a['run']['runId'],c['id'])
    checkpoint=records(a,'job_wait')[0];assert checkpoint['state']=='completed'
    monkeypatch.setattr(s,'settle_tool',settle);s.interrupt_active()
    check=Reconciler(s,a['bridge']).reconcile(pid,a['run']['runId'])
    assert check['recovery']['canResume'] and records(a,'tool_call')[-1]['status']=='succeeded'
    assert records(a,'tool_call')[-1]['result']['data']['waitId']==checkpoint['id']

from .test_job_coordinator import wait as wait_task


def test_agent_reconcile_reports_remote_acceptance_without_resubmitting_generation(public):
    t,configure=public;checks=[]
    def execute(ctx):ctx.submission('submitting');raise OSError('unknown original submit')
    def reconcile(_snapshot,value):checks.append(value['id']);return {'submission':{'state':'accepted','remoteTaskId':'original-task'}}
    configure(execute,capabilities={'cancel':False,'reconcile':True,'resumeModes':['poll_remote']},reconcile=reconcile)
    pid,node=target(t);_,jid=accepted(t,pid,node);wait_task(t,pid,jid,lambda j:j['status']=='interrupted')
    a=agent_for(t,pid);read=call(a,'job_get',{'jobId':jid})
    assert not read['data']['task']['actions']['cancel']['available']
    out=call(a,'job_reconcile',{'jobId':jid,'basisRef':read['basisRef']})
    assert out['status']=='succeeded' and out['data']['controlAccepted'],out
    final=wait_task(t,pid,jid,lambda j:j['controlRequests'][-1]['state']=='completed')
    assert final['submission']['remoteTaskId']=='original-task' and checks==[jid]
    assert len(t.r.projects.read(pid)['jobs'])==1 and not records(a,'job_link')


def test_agent_resume_held_job_keeps_original_identity(public):
    t,configure=public;executed=[]
    def execute(ctx):executed.append(ctx.job_id);ctx.output(0,'text',b'recovered')
    manager=configure(execute,start=False);pid,node=target(t);_,jid=accepted(t,pid,node);manager.start()
    assert job(t,pid,jid)['dispatch']['state']=='held'
    a=agent_for(t,pid);read=call(a,'job_get',{'jobId':jid})
    out=call(a,'job_resume',{'jobId':jid,'basisRef':read['basisRef']})
    assert out['status']=='succeeded',out
    wait_task(t,pid,jid,lambda j:j['phase']=='awaiting_registration')
    assert executed==[jid] and len(t.r.projects.read(pid)['jobs'])==1


def test_wait_timeout_keeps_job_and_does_not_reset_wall_budget(public):
    t,configure=public;configure(lambda ctx:None,start=False);pid,node=target(t);_,jid=accepted(t,pid,node)
    a=agent_for(t,pid);c=pending(a,'await_jobs',{'jobIds':[jid]});rid=a['run']['runId']
    from opendirector_backend.modules.projects.service import utc_now
    with a['s'].store.transaction(write=True) as db:
        run=a['s'].store.run(db,pid,rid);run['createdAt']=utc_now();run['budget']['wallTimeMs']=1500;a['s'].store.save_run(db,run)
    out=a['bridge'].execute(pid,rid,c['id'])
    assert out['status']=='succeeded' and out['data']['outcome']=='timeout',out
    assert job(t,pid,jid)['status']=='queued' and not job(t,pid,jid)['cancelRequested']
    assert records(a,'job_wait')[0]['state']=='timeout'
