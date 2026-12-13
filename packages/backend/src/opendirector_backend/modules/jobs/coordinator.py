"""Bounded host execution, resource-aware dispatch and fenced manual recovery."""
from copy import deepcopy
from collections import Counter,deque
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime
from threading import Event,RLock,Thread
from time import monotonic
from uuid import uuid4

from opendirector_contracts import ContractError
from ..projects.service import utc_now
from .events import record_event
from .executors import ExecutionContext,ExecutionCancelled,ExecutionFailure,ExecutionInterrupted,ExecutionDeferred
from .rules import actions,holds_resources,TERMINAL
from .resources import Resources,CURRENT_OWNER,CURRENT_CHECK
from .scheduling import requirements,Requirements

READY={'state':'ready','reason':None}


def held(reason):return {'state':'held','reason':reason}


def timestamp(value):return datetime.fromisoformat(value.replace('Z','+00:00'))


@dataclass
class Run:
    execution_id: str
    signal: Event
    context: object=None
    profile: object=None
    lease: object=None
    remote: object=None
    writes: tuple=()
    next_at: float|None=None
    thread: object=None
    timing_base: object=None


class JobCoordinator:
    def __init__(self,projects,publication,executors,outputs,*,poll_interval=0.25,output_consumer=None,policy=None):
        self.projects,self.publication,self.executors,self.outputs=projects,publication,executors,outputs
        self.poll_interval,self.output_consumer=poll_interval,output_consumer
        self.resources=Resources(policy)
        from .work_budget import WorkBudget
        self.work_budget=WorkBudget(projects,self.resources)
        self._lock=RLock();self._wake=Event();self._stop=Event()
        self._active={};self._owned=set();self._recovered=set();self._thread=None
        self._workers=set();self._ready={};self._last_project=None;self._remote_owned={}
        self._started_at=None;self._stopping=False;self.issues=[]
        self.controls=None;self.imports=None
        self._dirty_lock=RLock();self._dirty=set();self._scan_all=True;self._next_scan=0
        self.projects.store.commit_listeners.append(self._committed)

    def _committed(self,pid,changes):
        if any(c['objectType']=='job' for c in changes):
            with self._dirty_lock:self._dirty.add(pid)
            self._wake.set()

    @property
    def accepting(self):return not self._stopping

    @property
    def active_count(self):
        with self._lock:return len(self._active)+(self.controls.active_count if self.controls else 0)

    def notify(self,*_):
        with self._dirty_lock:self._scan_all=True
        self._wake.set()
        with self._lock:
            if self._started_at is not None and not self._stopping and self._thread is None:
                self._thread=Thread(target=self._loop,name='opendirector-job-executor',daemon=True);self._thread.start()

    def validate_admission(self,profile):
        if self.executors.resolve({'executorKey':profile.executor_key,'kind':'generation'},
                                  {'configuration':{'model':profile.model}}) is None:
            raise ContractError('EXECUTOR_UNAVAILABLE','Matching executor is not installed')

    def _issue(self,pid,code):
        item={'projectId':pid,'code':code}
        with self._lock:
            if item not in self.issues:self.issues.append(item)

    def _records(self,pid,jid):
        state=self.projects.read(pid)
        job=next((j for j in state['jobs'] if j['id']==jid),None)
        if job is None:raise ContractError('NOT_FOUND','Task does not exist')
        snapshot=self.snapshot(job,state)
        return job,snapshot

    @staticmethod
    def snapshot(job,state):
        if job['kind']=='asset_import':return dict(jobKind='asset_import',configuration=deepcopy(job['networkImport']),resolvedInputs=[])
        if job['kind']=='task_plan':return dict(jobKind='task_plan',configuration=dict(plan=deepcopy(job['plan'])),resolvedInputs=[])
        return next(s for s in state['inputSnapshots'] if s['id']==job['inputSnapshotId'])

    def _change(self,pid,jid,event,mutate,*,revision=None,context=None):
        # Lock order is coordinator -> project service -> session. Project open
        # callbacks must not acquire the coordinator lock or run a task inline.
        with self._lock:
            if context is not None:self._authorize(context)
            session=self.projects.open(pid)
            with session.transaction() as tx:
                before=tx.get('jobs',jid)
                if revision is not None and before['revision']!=revision:
                    raise ContractError('REVISION_CONFLICT','Task changed; read it again')
                if context is not None and (before['status']!='running' or before.get('executionId')!=context.execution_id):
                    raise ExecutionInterrupted()
                after=deepcopy(before);mutate(after)
                if context is not None and before['status'] not in TERMINAL:
                    cp=after.get('checkpoint')
                    if cp is not None:cp['scheduling']=self.scheduling(after)
                if after==before:return after
                after.update(revision=before['revision']+1,updatedAt=utc_now())
                tx.update('jobs',after,before['revision'])
                record_event(tx,before,after,event)
            return after

    def scheduling(self,job):
        key=(job['projectId'],job['id']);run=self._active.get(key)
        if job['status'] in TERMINAL:run=None
        saved=(job.get('checkpoint') or {}).get('scheduling',{})
        base=(run.timing_base or {}) if run else saved
        owner=(*key,run.execution_id if run else 'dispatch')
        observed=self.resources.observation(owner)
        if not run and job['status'] not in {'queued','interrupted'}:observed={}
        resources=observed.get('resources',[])
        reason=('finished' if job['status'] in TERMINAL else 'needs_attention' if job.get('dispatch',{}).get('state')=='held'
            or job['status']=='interrupted' else 'resources' if resources else
            'dependencies' if run and run.next_at is not None and job['kind']=='task_plan' else
            'remote' if run and run.next_at is not None and run.context.mode=='poll_remote' else
            'executing' if run and run.next_at is None else 'worker' if not run else 'queued')
        phases=Counter(base.get('phaseMilliseconds',{}))
        phases.update(observed.get('phaseMilliseconds',{}))
        return dict(waitReason=reason,resources=resources,phaseMilliseconds=dict(phases),
            queueWaitMilliseconds=max(0,round(1000*(timestamp(job['startedAt'] or job['finishedAt'] or utc_now())-timestamp(job['acceptedAt'])).total_seconds(),3)),
            resourceWaitMilliseconds=base.get('resourceWaitMilliseconds',0)+observed.get('resourceWaitMilliseconds',0))

    def _authorize(self,context):
        run=self._active.get((context.project_id,context.job_id))
        if self._stopping or run is None or run.execution_id!=context.execution_id:
            raise ExecutionInterrupted()

    def running_job(self,context):
        with self._lock:
            self._authorize(context)
            job,_=self._records(context.project_id,context.job_id)
            if job['status']!='running' or job.get('executionId')!=context.execution_id:
                raise ExecutionInterrupted()
            return job

    def capabilities(self,job,snapshot):
        profile=self.executors.resolve(job,snapshot)
        registering=(job['checkpoint'] or {}).get('recovery',{}).get('mode')=='register_outputs' and self.output_consumer is not None
        if profile is None and not registering:return None
        caps=deepcopy(profile.capabilities) if profile else {'cancel':False,'reconcile':False,'resumeModes':[]}
        if registering and 'register_outputs' not in caps['resumeModes']:caps['resumeModes'].append('register_outputs')
        if self.output_consumer is None:
            caps['resumeModes']=[m for m in caps['resumeModes'] if m!='register_outputs']
        if job['status']=='interrupted' and job['submission']['state']!='not_submitted' and (profile is None or profile.cancel is None):
            caps['cancel']=False
        return caps

    def registration_job(self,context):
        with self._lock:
            self._authorize(context)
            job,_=self._records(context.project_id,context.job_id)
            if (job.get('executionId')!=context.execution_id or job['status'] not in {'running','interrupted'}
                    or (job['checkpoint'] or {}).get('recovery',{}).get('mode')!='register_outputs'):
                raise ExecutionInterrupted()
            return job

    def _register(self,context):
        if self.output_consumer is None:return
        # Existing bytes must still settle cancellation and late publication.
        # Fence process/resource work against stale ownership or host shutdown,
        # without treating a user's cancel flag as a new execution interruption.
        check=CURRENT_CHECK.set(lambda:self.registration_job(context))
        try:
            job=self.registration_job(context)
            self.output_consumer(context,self.outputs.recover(job))
        except ExecutionInterrupted:pass
        except (ContractError,OSError) as error:
            self._registration_failed(context,error)
        except Exception:
            self._registration_failed(context,None)
        finally:CURRENT_CHECK.reset(check)

    def _registration_failed(self,context,error):
        code=getattr(error,'code','JOB_REGISTRATION_REQUIRED')
        reason=error.message if isinstance(error,ContractError) else error.strerror if isinstance(error,OSError) and error.strerror else '无法完成结果校验或保存。'
        self._issue(context.project_id,code)
        try:
            with self._lock:
                # Cleanup failures after a committed result must not regress success.
                self.registration_job(context)
                def failed(job):
                    checkpoint=self._checkpoint(job,'awaiting_registration')
                    checkpoint['registrationError']={'code':code,'message':'结果保存失败：'+reason+'\n已生成的结果保留，可在任务面板继续保存；不会重新生成。'}
                    job.update(status='interrupted',phase='awaiting_registration',dispatch=held('registration_failed'),checkpoint=checkpoint)
                self._change(context.project_id,context.job_id,'registration_failed',failed,context=context)
        except ExecutionInterrupted:pass
        except (ContractError,OSError):self._issue(context.project_id,'JOB_REGISTRATION_ERROR_PERSIST_FAILED')

    def _recover_registration(self,pid,jid):
        if self.output_consumer is None:return
        with self._lock:
            job,snapshot=self._records(pid,jid)
            if (self._stopping or (pid,jid) in self._active or job['status']!='interrupted'
                    or (job['checkpoint'] or {}).get('recovery',{}).get('mode')!='register_outputs'):
                return
            if job.get('executionId') is None:
                self._issue(pid,'JOB_RECOVERY_BASIS_MISSING')
                return
            self._change(pid,jid,'registration_recovery',lambda value:value.update(dispatch=deepcopy(READY)))
            claimed=self._claim(pid,jid)
            if claimed is None:return
            _,context=claimed
        owner=CURRENT_OWNER.set((pid,jid,context.execution_id));check=CURRENT_CHECK.set(context.check_stop)
        try:self._register(context)
        finally:
            CURRENT_CHECK.reset(check);CURRENT_OWNER.reset(owner)
            with self._lock:
                run=self._active.pop((pid,jid),None)
                if run:
                    if run.lease:run.lease.close()
                    if run.remote:run.remote.close()

    def _checkpoint(self,job,phase):
        checkpoint=deepcopy(job['checkpoint']) if job['checkpoint'] else {'stage':phase,'attempt':1}
        checkpoint['stage']=phase
        return checkpoint

    def report(self,context,phase,progress):
        def update(job):
            job.update(phase=phase,progress=progress,checkpoint=self._checkpoint(job,phase))
        return self._change(context.project_id,context.job_id,'progress',update,context=context)

    def submission(self,context,state,remote_task_id):
        def update(job):
            job['submission']={'state':state,'remoteTaskId':remote_task_id}
            checkpoint=self._checkpoint(job,job['phase'])
            if checkpoint.get('recovery',{}).get('mode')!='register_outputs':
                checkpoint.pop('recovery',None)
                profile=self.executors.resolve(job,context._snapshot)
                if state=='accepted' and remote_task_id and 'poll_remote' in profile.capabilities['resumeModes']:
                    checkpoint['recovery']={'mode':'poll_remote'}
            job['checkpoint']=checkpoint
        return self._change(context.project_id,context.job_id,'submission',update,context=context)

    def confirm_cancel(self,context):
        def update(job):
            if not job['cancelRequested']:raise ContractError('JOB_CANCEL_NOT_REQUESTED','No cancellation request')
            job['remoteCancellation']='confirmed'
        return self._change(context.project_id,context.job_id,'cancel_confirm',update,context=context)

    def download_ready(self,context):
        def update(job):
            profile=self.executors.resolve(job,context._snapshot)
            if profile is None or 'download_outputs' not in profile.capabilities['resumeModes']:
                raise ContractError('JOB_RECOVERY_UNSUPPORTED','Output download recovery is not installed')
            checkpoint=self._checkpoint(job,'downloading')
            checkpoint['recovery']={'mode':'download_outputs'}
            job.update(submission={'state':'accepted','remoteTaskId':job['submission']['remoteTaskId']},phase='downloading',checkpoint=checkpoint)
        return self._change(context.project_id,context.job_id,'progress',update,context=context)

    def output(self,context,index,kind,source,*,check=None):
        self.running_job(context)
        if context._snapshot['jobKind']=='generation' and kind!=context._snapshot['targetNode']['kind']:
            raise ContractError('OUTPUT_KIND_MISMATCH','Output kind does not match the fixed target')
        def verify():
            with self._lock:
                self._authorize(context)
                if check:check()
        prepared=self.outputs.prepare(context.project_id,source,check=verify)
        try:
            with self._lock:
                verify()
                job=self.running_job(context)
                manifest=self.outputs.publish(job,context.execution_id,index,kind,prepared)
                manifests=self.outputs.recover(job)
                def update(value):
                    checkpoint=self._checkpoint(value,'outputs_ready')
                    checkpoint['recovery']={'mode':'register_outputs','publicationIds':[m['id'] for m in manifests]}
                    value.update(phase='outputs_ready',checkpoint=checkpoint)
                self._change(context.project_id,context.job_id,'outputs_ready',update,context=context)
                return manifest
        finally:self.outputs.discard_unplanned(context.project_id,prepared)

    def _recover_one(self,pid,job):
        if job['status'] in TERMINAL:return
        if job['kind']=='asset_import':return self.imports.recover(pid,job)
        try:
            manifests=self.outputs.recover(job)
            _,snapshot=self._records(pid,job['id']);profile=self.executors.resolve(job,snapshot)
            if profile and profile.recover_checkpoint:
                observed=profile.recover_checkpoint(deepcopy(job),deepcopy(snapshot))
                if observed:
                    from .executors import validate_observation
                    validate_observation(observed,profile)
                    self._change(pid,job['id'],'reconcile',lambda value:self.apply_observation(value,observed,profile),revision=job['revision'])
                    job,snapshot=self._records(pid,job['id'])
            downloaded=bool(not manifests and profile and profile.recover_download and profile.recover_download(job,snapshot))
        except (ContractError,OSError) as error:
            self._issue(pid,getattr(error,'code','OUTPUT_RECOVERY_FAILED'))
            def corrupt(value):
                value['dispatch']=held('resume_required')
                if value['status']=='running':value['status']='interrupted'
                if value['checkpoint']:
                    value['checkpoint'].pop('recovery',None)
                    value['checkpoint'].pop('registrationError',None)
                if value['status']=='interrupted':value['error']={'code':'OUTPUT_RECOVERY_FAILED','message':'产物交接需要核对，未重新执行。'}
            self._change(pid,job['id'],'interrupt',corrupt)
            return
        def recover(value):
            if manifests and self._partial_local(snapshot,manifests):
                checkpoint=self._checkpoint(value,'processing')
                checkpoint['recovery']={'mode':'restart_local','publicationIds':[m['id'] for m in manifests]}
                checkpoint.pop('registrationError',None)
                value.update(status='interrupted',phase='processing',checkpoint=checkpoint,dispatch=held('host_restart'))
                return
            if downloaded:
                checkpoint=self._checkpoint(value,'downloading');checkpoint['recovery']={'mode':'download_outputs'}
                checkpoint.pop('registrationError',None)
                value.update(submission={'state':'accepted','remoteTaskId':value['submission']['remoteTaskId']},checkpoint=checkpoint,phase='downloading')
            if manifests:
                checkpoint=self._checkpoint(value,'awaiting_registration')
                checkpoint['recovery']={'mode':'register_outputs','publicationIds':[m['id'] for m in manifests]}
                checkpoint.setdefault('executionOutcome','interrupted')
                if snapshot['jobKind'] in {'media_edit','timeline_render'}:checkpoint['executionOutcome']='completed'
                value.update(checkpoint=checkpoint,phase='awaiting_registration')
                if (value['error'] or {}).get('code')=='OUTPUT_RECOVERY_FAILED':value['error']=None
            if value['status']=='running':
                value['status']='interrupted'
                if value['submission']['state']=='submitting':value['submission']['state']='unknown'
                if value['remoteCancellation']=='requested':value['remoteCancellation']='unknown'
            value['dispatch']=held('awaiting_registration' if manifests else 'host_restart')
        self._change(pid,job['id'],'interrupt' if job['status']=='running' else 'hold',recover)

    def recover_project(self,pid):
        cleanup=getattr(self.output_consumer,'cleanup_committed',None)
        if cleanup:cleanup(pid)
        state=self.projects.read(pid)
        for job in state['jobs']:
            if job['kind']=='asset_import' and job['status'] in TERMINAL and self.imports:self.imports.cleanup(job)
            if job['status']=='queued' and timestamp(job['acceptedAt'])>timestamp(self._started_at):continue
            with self._lock:
                if (pid,job['id']) in self._active:continue
                current,_=self._records(pid,job['id'])
                if current['status'] in TERMINAL:continue
                self._recover_one(pid,current)
            self._recover_registration(pid,job['id'])
        self._observe_remote(pid,self.projects.read(pid))
        self._recovered.add(pid)

    @staticmethod
    def _remote_pending(job):
        return (job['submission']['state'] in {'submitting','unknown'} or
            job['status'] not in TERMINAL and job['submission']['state']=='accepted'
            and job['submission']['remoteTaskId'] is not None and
            (job.get('checkpoint') or {}).get('recovery',{}).get('mode')!='download_outputs')

    def _observe_remote(self,pid,state):
        with self._lock:
            if self._stopping:return
            for job in state['jobs']:
                key=(pid,job['id'])
                if key in self._active:continue
                pending=self._remote_pending(job)
                if not pending:
                    lease=self._remote_owned.pop(key,None)
                    if lease:lease.close()
                elif key not in self._remote_owned:
                    needs=requirements(job,self.snapshot(job,state)).remote
                    if needs:self._remote_owned[key]=self.resources.adopt(needs,(*key,'remote'))

    def needs_recovery(self,pid):
        """Read-only discovery; full validation still precedes any execution."""
        headers=getattr(self.projects.store,'record_headers',None)
        if headers is None:return True
        import json
        for row in headers(pid,'jobs',['status','submission','remoteCancellation','controlRequests']):
            if row['status'] not in TERMINAL:return True
            submission=row['submission'];controls=row['controlRequests']
            # controlRequests is optional: no control history means no pending
            # external control, rather than an incomplete recovery operation.
            if controls is None:controls=[]
            try:
                if isinstance(submission,str):submission=json.loads(submission)
                if isinstance(controls,str):controls=json.loads(controls)
            except (ValueError,TypeError):return True
            if not isinstance(submission,dict) or not isinstance(controls,list):return True
            if submission.get('state') in {'submitting','unknown'} or row['remoteCancellation'] in {'requested','unknown'}:return True
            if any(not isinstance(c,dict) or c.get('state') in {'pending','running'} for c in controls):return True
        # A crash after committing a terminal job may still leave handoff bytes.
        stage=self.projects.store.directory(pid)/'staging'
        for name in ('job-outputs','job-publications'):
            folder=stage/name
            if folder.exists() and any(p.suffix!='.lock' for p in folder.iterdir()):return True
        return False

    @property
    def busy_hint(self):
        # Advisory only: idle preparation must never acquire coordinator locks
        # while a foreground command waits for that same preparation.
        return bool(self._active or self._ready or (self.controls and self.controls._active))

    def start(self):
        with self._lock:
            if self._stopping:raise ContractError('HOST_STOPPING','Coordinator has stopped')
            if self._started_at is not None:return
            self._started_at=utc_now()
        # Opening each recoverable project is independent of which canvas the UI shows.
        for project in self.projects.list_projects()['projects']:
            try:
                if self.needs_recovery(project['id']):self.recover_project(project['id'])
                else:self._recovered.add(project['id'])
            except (ContractError,OSError) as error:self._issue(project['id'],getattr(error,'code','JOB_RECOVERY_FAILED'))
        if self.controls:self.controls.recover()
        with self._lock:
            if self._stopping or not self.executors.available or self._thread is not None:return
            self._thread=Thread(target=self._loop,name='opendirector-job-executor',daemon=True)
            self._thread.start()

    def _candidates(self):
        rows=[]
        with self._dirty_lock:
            pids,self._dirty=self._dirty,set()
            scan=self._scan_all or monotonic()>=self._next_scan
            self._scan_all=False
        dirty=set(pids)
        if scan:
            pids.update(project['id'] for project in self.projects.list_projects()['projects'])
            self._next_scan=monotonic()+30
        for pid in sorted(pids):
            if self._stop.is_set():break
            try:
                if pid not in self._recovered:
                    if not self.needs_recovery(pid):
                        self._recovered.add(pid);continue
                    self.recover_project(pid)
                if pid not in dirty:
                    headers=getattr(self.projects.store,'record_headers',None)
                    if headers and not any(row['status'] not in TERMINAL for row in headers(pid,'jobs',['status'])):
                        continue
                state=self.projects.read(pid)
                if self._stop.is_set():break
                self._observe_remote(pid,state)
                previous={key for key in self._ready if key[0]==pid}
                self._ready={key:value for key,value in self._ready.items() if key[0]!=pid}
                for job in state['jobs']:
                    if job['status']=='running' and job.get('executionId') in self._owned and (pid,job['id']) not in self._active:
                        # The worker can finish after this scan's snapshot. A
                        # stale running row must not rewrite its final facts.
                        with self._lock:
                            current,_=self._records(pid,job['id'])
                            if (current['status']=='running' and current.get('executionId') in self._owned
                                    and (pid,job['id']) not in self._active):self._recover_one(pid,current)
                    elif ((job['status']=='queued' and job.get('dispatch',READY)['state']=='ready')
                          or (job['status']=='interrupted' and job.get('dispatch',{})==READY)):
                        self._ready[(pid,job['id'])]=timestamp(job['acceptedAt'])
                for key in previous-set(self._ready):
                    self.resources.forget((*key,'dispatch'))
                    self.resources.discard_observation((*key,'dispatch'))
            except (ContractError,OSError) as error:self._issue(pid,getattr(error,'code','JOB_SCAN_FAILED'))
        rows=sorted((when,jid,pid) for (pid,jid),when in self._ready.items())
        # One pass per project before the next round, preserving FIFO within it.
        groups={}
        for row in rows:groups.setdefault(row[2],[]).append(row)
        pids=sorted(groups)
        if self._last_project in pids:
            offset=pids.index(self._last_project)+1;pids=pids[offset:]+pids[:offset]
        ordered=[]
        while any(groups.values()):
            for pid in pids:
                if groups[pid]:ordered.append(groups[pid].pop(0))
        return ordered

    def _claim(self,pid,jid):
        with self._lock:
            if self._stopping:return None
            if (pid,jid) in self._active:return None
            job,snapshot=self._records(pid,jid)
            if job['status'] not in {'queued','interrupted'} or job.get('dispatch',READY)['state']!='ready':return None
            mode=(job['checkpoint'] or {}).get('recovery',{}).get('mode') if job['status']=='interrupted' else None
            if job['cancelRequested'] and mode!='register_outputs':return None
            profile=self.executors.resolve(job,snapshot)
            if profile is None and not (mode=='register_outputs' and self.output_consumer is not None):
                self._change(pid,jid,'hold',lambda j:j.update(dispatch=held('executor_unavailable')))
                return None
            if job['status']=='interrupted' and not actions(job,self.capabilities(job,snapshot))['resume']['available']:
                self._change(pid,jid,'hold',lambda j:j.update(dispatch=held('resume_required')))
                return None
            needs=requirements(job,snapshot)
            if mode=='register_outputs':needs=Requirements(writes=needs.writes)
            elif mode=='download_outputs':needs=Requirements({'transfer':1},needs.writes)
            if any(set(needs.writes)&set(run.writes) for run in self._active.values()):return None
            retained=self._remote_owned.get((pid,jid))
            owner=retained.owner if retained else (pid,jid,'dispatch')
            lease=self.resources.step(needs.resources,owner,timeout=False)
            if lease is None:return None
            remote=retained or (self.resources.try_acquire(needs.remote,owner) if needs.remote else None)
            if needs.remote and remote is None:lease.close();return None
            execution_id=str(uuid4());self._owned.add(execution_id)
            def claim(value):
                phase='awaiting_registration' if mode=='register_outputs' else 'starting'
                checkpoint=self._checkpoint(value,phase)
                if mode=='register_outputs':checkpoint.pop('registrationError',None)
                if value['status']=='interrupted':checkpoint['attempt']+=1
                elif 'restart_local' in profile.capabilities['resumeModes']:
                    checkpoint['recovery']={'mode':'restart_local'}
                if mode!='register_outputs':checkpoint.pop('executionOutcome',None)
                value.update(status='running',phase=phase,progress=None,executionId=execution_id,
                             startedAt=value['startedAt'] or utc_now(),dispatch=deepcopy(READY),checkpoint=checkpoint,
                             error=value['error'] if mode=='register_outputs' else None)
            try:job=self._change(pid,jid,'claim',claim,revision=job['revision'])
            except BaseException:
                lease.close()
                if remote and not retained:remote.close()
                raise
            run=Run(execution_id,Event(),lease=lease,remote=remote,writes=needs.writes,
                timing_base=deepcopy((job.get('checkpoint') or {}).get('scheduling',{})))
            self._remote_owned.pop((pid,jid),None)
            self._active[(pid,jid)]=run
            context=ExecutionContext(self,job,snapshot,self._stop,run.signal,mode)
            # The same owner is used by nested providers and model event loops.
            self.resources.move_owner(owner,(pid,jid,execution_id))
            lease.owner=(pid,jid,execution_id)
            if remote:remote.owner=lease.owner
            run.context,run.profile=context,profile
            return profile,context

    def _complete(self,context,outcome,error=None):
        with self._lock:
            job=self.running_job(context)
            manifests=self.outputs.recover(job)
            inspection=context.snapshot['jobKind']=='motion_inspect'
            if inspection and job['cancelRequested']:outcome='cancelled'
            def finish(value):
                if context.snapshot['jobKind']=='task_plan' and outcome=='finished':
                    facts=(value['checkpoint'] or {}).get('taskPlan',{}).get('steps',[])
                    if not facts or any(s['status']!='completed' for s in facts):
                        raise ContractError('TASK_PLAN_INCOMPLETE','计划步骤未全部完成。')
                    cp=self._checkpoint(value,'completed');cp['executionOutcome']='completed';cp.pop('recovery',None)
                    value.update(status='succeeded',phase='completed',checkpoint=cp,progress=1,error=None,finishedAt=utc_now())
                elif inspection and outcome=='finished' and (value['checkpoint'] or {}).get('motionInspection'):
                    cp=self._checkpoint(value,'completed');cp['executionOutcome']='completed';cp.pop('recovery',None)
                    value.update(status='succeeded',phase='completed',checkpoint=cp,progress=1,error=None,finishedAt=utc_now())
                elif manifests and self._partial_local(context.snapshot,manifests):
                    cp=self._checkpoint(value,'processing')
                    cp['recovery']={'mode':'restart_local','publicationIds':[m['id'] for m in manifests]}
                    value.update(checkpoint=cp,status='cancelled' if outcome=='cancelled' else 'interrupted',
                        phase='cancelled' if outcome=='cancelled' else 'processing',dispatch=held('resume_required'),error=error)
                    if outcome=='cancelled':value['finishedAt']=utc_now()
                elif manifests:
                    cp=self._checkpoint(value,'awaiting_registration')
                    cp['recovery']={'mode':'register_outputs','publicationIds':[m['id'] for m in manifests]}
                    cp['executionOutcome']='completed' if outcome=='finished' else outcome
                    cp.pop('registrationError',None)
                    automatic=self.output_consumer is not None
                    value.update(status='running' if automatic else 'interrupted',phase='awaiting_registration',checkpoint=cp,
                                 dispatch=deepcopy(READY) if automatic else held('awaiting_registration'),error=error)
                    if value['submission']['state']=='submitting':value['submission']['state']='unknown'
                    if value['remoteCancellation']=='requested':value['remoteCancellation']='unknown'
                elif outcome=='cancelled' and (value['submission']['state']=='not_submitted' or value['remoteCancellation']=='confirmed'):
                    value.update(status='cancelled',phase='cancelled',finishedAt=utc_now())
                elif (outcome=='interrupted' or (value['submission']['state']=='not_submitted' and (error or {}).get('code')=='MODEL_UPLOAD_FAILED') or
                      (value['submission']['state'] in {'submitting','unknown'} and
                       (error or {}).get('code')!='REMOTE_SUBMISSION_REJECTED') or
                      (value['submission']['state']=='accepted' and (error or {}).get('code') in
                       {'EXECUTION_FAILED','MODEL_TIMEOUT','MODEL_CONNECTION_FAILED','MODEL_STREAM_INTERRUPTED','MODEL_DOWNLOAD_FAILED','MODEL_QUERY_FAILED'})):
                    value.update(status='interrupted',dispatch=held('resume_required'),error=error)
                    if value['submission']['state']=='submitting':value['submission']['state']='unknown'
                    if value['remoteCancellation']=='requested':value['remoteCancellation']='unknown'
                else:
                    if ((error or {}).get('code')=='REMOTE_SUBMISSION_REJECTED' and value['submission']['remoteTaskId'] is None
                            and value['submission']['state'] in {'submitting','unknown'}):
                        value['submission']['state']='not_submitted'
                    value.update(status='failed',phase='failed',finishedAt=utc_now(),
                                 error=error or {'code':'OUTPUT_MISSING','message':'执行结束但未提供可登记产物。'})
            self._change(context.project_id,context.job_id,
                         'progress' if inspection and outcome=='finished' else 'outputs_ready' if manifests else 'cancel_confirm' if outcome=='cancelled' else 'interrupt' if outcome=='interrupted' else 'fail',
                         finish,context=context)

    @staticmethod
    def _partial_local(snapshot,manifests):
        if snapshot['jobKind']=='motion_render':
            from ..motion.results import expected_outputs
            return set(m['outputIndex'] for m in manifests)!=set(range(expected_outputs(snapshot)))
        if snapshot['jobKind']!='media_edit' or 'operation' not in snapshot['configuration']:return False
        operation=snapshot['configuration']['operation']
        count=len(operation['positions']) if operation['key']=='video.extract_frames' else 1
        return set(m['outputIndex'] for m in manifests)!=set(range(count))

    def _execute(self,profile,context):
        key=(context.project_id,context.job_id)
        with self._lock:run=self._active.get(key)
        if run is None:return
        owner=CURRENT_OWNER.set((*key,context.execution_id));check=CURRENT_CHECK.set(context.check_stop)
        try:self._execute_body(profile,context)
        except ExecutionDeferred as deferred:
            with self._lock:
                self._authorize(context)
                if deferred.mode:context.mode=deferred.mode
                run.next_at=monotonic()+deferred.seconds
        except ExecutionInterrupted:pass
        finally:
            CURRENT_CHECK.reset(check);CURRENT_OWNER.reset(owner)
            with self._lock:
                if run.lease:run.lease.close();run.lease=None
                if run.next_at is None or self._stopping:
                    pending=False
                    if run.remote and not self._stopping:
                        try:pending=self._remote_pending(self._records(*key)[0])
                        except (ContractError,OSError):pending=True
                    if pending:self._remote_owned[key]=run.remote
                    elif run.remote:run.remote.close()
                    self.resources.forget((*key,context.execution_id))
                    if not pending:self.resources.discard_observation((*key,context.execution_id))
                    if self._active.get(key) is run:self._active.pop(key,None)
                self._workers.discard(run.thread)
            with self._dirty_lock:self._dirty.add(context.project_id)
            self._wake.set()

    def _execute_body(self,profile,context):
        if context.snapshot['jobKind']=='asset_import':
            try:self.imports.execute(context)
            finally:pass
            return
        if context.mode=='register_outputs':
            try:self._register(context)
            finally:pass
            return
        outcome='finished';error=None
        try:
            with ExitInputs(self,context):
                context.check_stop()
                if self.resources.expand(requirements(context.job(),context.snapshot).resources).get('workspace'):
                    try:self.work_budget.check(context.project_id)
                    except ContractError as failure:raise ExecutionFailure(failure.code,failure.message,recoverable=True) from failure
                if context.mode is not None:profile.resume(context)
                else:profile.execute(context)
        except ExecutionCancelled:outcome='cancelled'
        except ExecutionDeferred:raise
        except ExecutionInterrupted:outcome='interrupted'
        except ExecutionFailure as failure:
            outcome='interrupted' if failure.recoverable else 'failed';error={'code':failure.code,'message':failure.message}
        except ContractError as failure:
            outcome='failed';error={'code':failure.code,'message':failure.message if context.snapshot['jobKind'] in {'media_edit','timeline_render'} else '固定输入、状态或产物校验失败。'}
        except Exception:
            outcome='failed';error={'code':'EXECUTION_FAILED','message':'执行器未能完成任务。'}
        try:
            self._complete(context,outcome,error)
            self._register(context)
            cleanup=getattr(self.output_consumer,'cleanup_terminal',None)
            if cleanup:cleanup(self._records(context.project_id,context.job_id)[0])
        except ExecutionInterrupted:pass
        except (ContractError,OSError):self._issue(context.project_id,'JOB_FINALIZATION_REQUIRED')
        finally:pass

    def _launch(self,profile,context):
        run=self._active[(context.project_id,context.job_id)]
        run.thread=Thread(target=self._execute,args=(profile,context),name='opendirector-job-worker',daemon=True)
        self._workers.add(run.thread);run.thread.start()

    def _loop(self):
        prefer_resume=False
        while not self._stop.is_set():
            self._wake.clear()
            queued=deque(self._candidates())
            with self._lock:
                due=deque(run for run in self._active.values() if run.next_at is not None and run.next_at<=monotonic()
                          and run.thread not in self._workers)
            while (queued or due) and not self._stop.is_set():
                try:
                    with self._lock:
                        if len(self._workers)>=self.resources.policy.workers:break
                        # Timed retries must not consume every worker before a
                        # newly ready, independent operation gets a turn.
                        if due and (prefer_resume or not queued):
                            run=due.popleft();prefer_resume=False
                            if self._active.get((run.context.project_id,run.context.job_id)) is run and run.next_at is not None:
                                run.next_at=None;self._launch(run.profile,run.context)
                            continue
                        _,jid,pid=queued.popleft()
                        claimed=self._claim(pid,jid)
                        if claimed is not None:
                            prefer_resume=True
                            self._last_project=pid;self._ready.pop((pid,jid),None);self._launch(*claimed)
                except (ContractError,OSError) as error:self._issue(None,getattr(error,'code','JOB_DISPATCH_FAILED'))
            self._wake.wait(self.poll_interval)

    def cancel(self,pid,jid,revision):
        with self._lock:
            if self._stopping:raise ContractError('HOST_STOPPING','Coordinator is stopping')
            job,snapshot=self._records(pid,jid);caps=self.capabilities(job,snapshot)
            if job['revision']!=revision:raise ContractError('REVISION_CONFLICT','Task changed')
            allowed=actions(job,caps)['cancel']
            if not allowed['available']:raise ContractError(allowed['reason'],'Cancellation is not available')
            def request(value):
                value['cancelRequested']=True
                pending_outputs=(value['checkpoint'] or {}).get('recovery',{}).get('mode')=='register_outputs'
                if value['status']=='queued' or (value['status']=='interrupted' and value['submission']['state']=='not_submitted' and not pending_outputs):
                    value.update(status='cancelled',phase='cancelled',finishedAt=utc_now())
                elif value['submission']['state']!='not_submitted':value['remoteCancellation']='requested'
            result=self._change(pid,jid,'cancel_request',request,revision=revision)
            run=self._active.get((pid,jid))
            if run:run.signal.set()
            profile=self.executors.resolve(job,snapshot)
        if job['status']=='interrupted' and result['status']!='cancelled' and profile.cancel is not None:
            status=profile.cancel(deepcopy(snapshot),deepcopy(result))
            def confirm(value):
                value['remoteCancellation']=status
                if status=='confirmed' and (value['checkpoint'] or {}).get('recovery',{}).get('mode')!='register_outputs':
                    value.update(status='cancelled',phase='cancelled',finishedAt=utc_now())
            with self._lock:
                if self._stopping:raise ContractError('HOST_STOPPING','Cancellation will be reconciled on restart')
                result=self._change(pid,jid,'cancel_confirm',confirm,revision=result['revision'])
        self.notify();return result

    def resume(self,pid,jid,revision):
        with self._lock:
            if self._stopping:raise ContractError('HOST_STOPPING','Coordinator is stopping')
            job,snapshot=self._records(pid,jid)
            if job['revision']!=revision:raise ContractError('REVISION_CONFLICT','Task changed')
            allowed=actions(job,self.capabilities(job,snapshot))['resume']
            if not allowed['available']:raise ContractError(allowed['reason'],'Safe continuation is unavailable')
            manifests=self.outputs.recover(job)
            mode=(job['checkpoint'] or {}).get('recovery',{}).get('mode')
            recovery=(job['checkpoint'] or {}).get('recovery',{})
            partial=(mode=='restart_local' and self._partial_local(snapshot,manifests)
                     and set(recovery.get('publicationIds',[]))=={m['id'] for m in manifests})
            if manifests and mode!='register_outputs' and not partial:
                self._recover_one(pid,job)
                raise ContractError('JOB_OUTPUTS_PENDING','Existing output must be registered; execution was not repeated')
            result=self._change(pid,jid,'resume',lambda value:value.update(dispatch=deepcopy(READY)),revision=revision)
        self.notify();return result

    def reconcile(self,pid,jid,revision):
        if self._stopping:raise ContractError('HOST_STOPPING','Coordinator is stopping')
        job,snapshot=self._records(pid,jid)
        if job['revision']!=revision:raise ContractError('REVISION_CONFLICT','Task changed')
        allowed=actions(job,self.capabilities(job,snapshot))['reconcile']
        if not allowed['available']:raise ContractError(allowed['reason'],'Reconciliation is unavailable')
        profile=self.executors.resolve(job,snapshot)
        observed=profile.reconcile(deepcopy(snapshot),deepcopy(job))
        from .executors import validate_observation
        validate_observation(observed,profile)
        def update(value):
            self.apply_observation(value,observed,profile)
        with self._lock:
            if self._stopping:raise ContractError('HOST_STOPPING','Facts will be reconciled on restart')
            return self._change(pid,jid,'reconcile',update,revision=revision)

    def apply_observation(self,value,observed,profile):
        value.update(deepcopy({k:v for k,v in observed.items() if k!='failure'}))
        if 'checkpoint' in observed:value['error']=None
        if observed.get('failure'):
            value.update(status='failed',phase='failed',finishedAt=utc_now(),error=deepcopy(observed['failure']))
        if (value['status']=='interrupted' and value['cancelRequested'] and value['remoteCancellation']=='confirmed'
                and (value['checkpoint'] or {}).get('recovery',{}).get('mode')!='register_outputs'):
            value.update(status='cancelled',phase='cancelled',finishedAt=utc_now())
        if value['status']=='interrupted' and value['submission']['state']=='accepted' and value['submission']['remoteTaskId']:
            cp=self._checkpoint(value,value['phase'])
            if cp.get('recovery',{}).get('mode') not in {'register_outputs','download_outputs'} and 'poll_remote' in profile.capabilities['resumeModes']:
                cp['recovery']={'mode':'poll_remote'}
            value['checkpoint']=cp

    def has_pending(self,pid):
        return any(holds_resources(job) for job in self.projects.read(pid)['jobs'])

    def begin_stop(self):
        with self._lock:
            if self._stopping:return
            self._stopping=True;self._stop.set();self._wake.set()
            self.resources.stop()
            if self.controls:
                try:self.controls.begin_stop()
                except (ContractError,OSError):self._issue(None,'JOB_CONTROL_RECOVERY_REQUIRED')
            for (pid,jid),run in list(self._active.items()):
                run.signal.set()
                try:
                    job,_=self._records(pid,jid)
                    self._recover_one(pid,job)
                except (ContractError,OSError):self._issue(pid,'JOB_SHUTDOWN_CHECKPOINT_REQUIRED')
                if run.lease:run.lease.close()
                if run.remote:run.remote.close()
                self.resources.forget((pid,jid,run.execution_id))
            self._active.clear()  # All old contexts are fenced before project resources close.
            for pid,jid in self._ready:self.resources.forget((pid,jid,'dispatch'))
            self._ready.clear()
            for lease in self._remote_owned.values():lease.close()
            self._remote_owned.clear()

    def stop(self,timeout=2):
        deadline=monotonic()+max(0,timeout)
        self.begin_stop()
        thread=self._thread
        if thread is not None:thread.join(timeout=max(0,timeout))
        for worker in list(self._workers):worker.join(timeout=max(0,deadline-monotonic()))
        if self.controls:self.controls.stop(timeout)
        return (thread is None or not thread.is_alive()) and not any(t.is_alive() for t in self._workers)


class ExitInputs:
    """Verify fixed files outside write transactions and close every acquired lease."""
    def __init__(self,coordinator,context):
        self.coordinator,self.context=coordinator,context
        self.resources=ExitStack()
    def __enter__(self):
        try:
            for row in self.context._snapshot['resolvedInputs']:
                self.context.check_stop()
                content=self.coordinator.publication.open_content(self.context.project_id,row['asset']['assetId'])
                self.resources.callback(content.close)
                if content.fingerprint!=row['asset']['fingerprint'] or content.metadata!=row['metadata']:
                    raise ExecutionFailure('INPUT_CHANGED','固定输入文件不符合原快照。')
            return self
        except BaseException:
            self.__exit__(None,None,None);raise
    def __exit__(self,*_):
        self.resources.close()
