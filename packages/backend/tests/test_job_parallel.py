"""Parallel ownership and waits through ordinary durable admission."""
from threading import Event,Lock
from time import monotonic,sleep

from opendirector_backend.modules.jobs.executors import ExecutionDeferred
from opendirector_backend.modules.jobs.resources import SchedulingPolicy,step_scope
from .test_job_coordinator import managers,accepted,job,wait,handoff
from .test_job_acceptance import harness,target


def test_eight_independent_targets_overlap_but_never_exceed_worker_limit(managers):
    h,configure=managers;release=Event();four=Event();mutex=Lock();live=set();seen=[];peak=[0]
    def execute(ctx):
        with mutex:
            assert ctx.job_id not in live
            live.add(ctx.job_id);seen.append(ctx.job_id);peak[0]=max(peak[0],len(live))
            if len(live)==4:four.set()
        try:
            assert release.wait(15);ctx.output(0,'text',b'independent result')
        finally:
            with mutex:live.remove(ctx.job_id)
    manager=configure(execute,policy=SchedulingPolicy(workers=4));tasks=[]
    try:
        for _ in range(8):
            pid,node=target(h);_,jid=accepted(h,pid,node);tasks.append((pid,jid))
        assert four.wait(10),(manager.issues,seen)
        assert len(seen)==4 and sum(job(h,p,j)['status']=='queued' for p,j in tasks)==4
    finally:release.set()
    for pid,jid in tasks:handoff(h,pid,jid)
    assert len(seen)==len(set(seen))==8 and peak[0]==4


def test_remote_wait_keeps_execution_identity_while_other_work_uses_the_only_worker(managers):
    h,configure=managers;remote=[];identities=[];other=Event();targets=[]
    def execute(ctx):
        identities.append((ctx.job_id,ctx.execution_id))
        if ctx.project_id==targets[0][0]:
            if not remote:
                remote.append('submitted');ctx.submission('submitting');ctx.submission('accepted','remote-original')
                raise ExecutionDeferred(.5,'poll_remote')
            if not other.is_set():raise ExecutionDeferred(.2,'poll_remote')
            assert ctx.job()['submission']['remoteTaskId']=='remote-original'
        else:other.set()
        ctx.output(0,'text',b'done')
    manager=configure(execute,policy=SchedulingPolicy(workers=1),
        capabilities=dict(cancel=True,reconcile=False,resumeModes=['restart_local','poll_remote']))
    for _ in range(2):
        pid,node=target(h);targets.append((pid,node))
    tasks=[(p,accepted(h,p,n)[1]) for p,n in targets]
    for p,j in tasks:handoff(h,p,j)
    first=[identity for jid,identity in identities if jid==tasks[0][1]]
    assert len(first)>=2 and len(set(first))==1 and remote==['submitted'] and other.is_set()
    assert not manager.issues


def test_conflicting_target_writes_stay_in_order_with_parallel_workers(managers):
    h,configure=managers;entered=Event();release=Event();order=[]
    def execute(ctx):
        order.append(ctx.job_id)
        if len(order)==1:entered.set();assert release.wait(10)
        ctx.output(0,'text',b'version')
    manager=configure(execute,policy=SchedulingPolicy(workers=4));pid,node=target(h)
    _,one=accepted(h,pid,node);assert entered.wait(5)
    _,two=accepted(h,pid,node);sleep(.15)
    assert order==[one] and job(h,pid,two)['status']=='queued'
    release.set();handoff(h,pid,one);handoff(h,pid,two)
    assert order==[one,two]


def test_resource_wait_yields_worker_without_losing_a_queued_target(managers):
    h,configure=managers;owner=object();seen=[];blocked=[]
    def execute(ctx):
        if ctx.project_id==blocked[0]:
            with step_scope(ctx,{'frames':1}):ctx.output(0,'text',b'frame done')
        else:seen.append(ctx.job_id);ctx.output(0,'text',b'other done')
    manager=configure(execute,policy=SchedulingPolicy(workers=1));hold=manager.resources.try_acquire({'frames':1},owner)
    pid,node=target(h);blocked.append(pid);_,one=accepted(h,pid,node)
    other,n=target(h);_,two=accepted(h,other,n)
    try:
        handoff(h,other,two);assert seen==[two]
        observed=manager.scheduling(job(h,pid,one))
        assert observed['waitReason']=='resources' and 'frames' in observed['resources']
    finally:hold.close()
    handoff(h,pid,one)
    metrics=job(h,pid,one)['checkpoint']['scheduling']
    assert metrics['resourceWaitMilliseconds']>0 and metrics['phaseMilliseconds']['frames']>0
