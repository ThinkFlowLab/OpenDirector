"""Durable public control intents; remote calls never run in a write transaction."""
from copy import deepcopy
from threading import Event,Thread

from opendirector_contracts import ContractError
from ...kernel.commands import CommandDefinition,CommandResult,Rejection
from ..projects.service import utc_now
from .rules import validate_control

JOBS='urn:opendirector:contracts:v1:jobs#/$defs/'


class JobControls:
    def __init__(self,coordinator):
        self.coordinator=coordinator;self.projects=coordinator.projects
        self._wake=Event();self._thread=None
        self._active=set()

    @property
    def active_count(self):return len(self._active)

    def _prepare(self,command,_fingerprint):
        if command['command']!='job.resume':return None
        job,snapshot=self.coordinator._records(command['projectId'],command['payload']['jobId'])
        manifests=self.coordinator.outputs.recover(job)
        recovery=(job['checkpoint'] or {}).get('recovery',{})
        partial=(recovery.get('mode')=='restart_local' and self.coordinator._partial_local(snapshot,manifests)
                 and set(recovery.get('publicationIds',[]))=={m['id'] for m in manifests})
        if manifests and recovery.get('mode')!='register_outputs' and not partial:
            raise Rejection('JOB_OUTPUTS_PENDING','已有产物需先恢复登记，未重新执行。')

    def _apply(self,tx,command,prepared=None):
        manager=self.coordinator
        if not manager.accepting:raise Rejection('HOST_STOPPING','宿主正在退出。')
        state=tx.snapshot();job=tx.get('jobs',command['payload']['jobId'])
        snapshot=manager.snapshot(job,state)
        validate_control(command,job,manager.capabilities(job,snapshot),catalog=self.projects.store.registry.catalog)
        action=command['command'].split('.')[1];value=deepcopy(job);external=False
        if action=='resume':value['dispatch']={'state':'ready','reason':None}
        elif action=='cancel':
            value['cancelRequested']=True
            pending=(job['checkpoint'] or {}).get('recovery',{}).get('mode')=='register_outputs'
            if job['status']=='queued' or (job['status']=='interrupted' and job['submission']['state']=='not_submitted' and not pending):
                value.update(status='cancelled',phase='cancelled',finishedAt=utc_now())
            elif job['submission']['state']!='not_submitted':
                value['remoteCancellation']='requested'
                external=job['status']=='interrupted'
        else:external=True
        value.setdefault('controlRequests',[]).append({'operationId':command['operationId'],'action':action,
            'state':'pending' if external else 'completed','createdAt':utc_now(),'error':None})
        value.update(revision=job['revision']+1,updatedAt=utc_now())
        tx.update('jobs',value,job['revision'])
        return CommandResult(location={'nodeId':job['targetNodeId'],'jobId':job['id'],'resultVersionId':None})

    def definitions(self):
        return [CommandDefinition('job.'+action,JOBS+name,self._apply,
            required_versions=lambda command,_tx:{('job',command['payload']['jobId'])},
            prepare=self._prepare,guard=lambda _command:self.coordinator._lock,after_commit=self._after)
            for action,name in [('cancel','CancelCommand'),('reconcile','ReconcileCommand'),('resume','ResumeCommand')]]

    def _after(self,command,receipt):
        if receipt['outcome']=='rejected':return
        manager=self.coordinator
        with manager._lock:
            run=manager._active.get((command['projectId'],command['payload']['jobId']))
            if run and command['command']=='job.cancel':
                from time import monotonic
                run.signal.set()
                if run.next_at is not None:run.next_at=monotonic()
        cleanup=getattr(manager.output_consumer,'cleanup_terminal',None)
        if cleanup:
            with manager._lock:
                if (command['projectId'],command['payload']['jobId']) not in manager._active:
                    cleanup(manager._records(command['projectId'],command['payload']['jobId'])[0])
        manager.notify();self.wake()

    def _pending(self):
        rows=[]
        for project in self.projects.list_projects()['projects']:
            try:
                if not self.coordinator.needs_recovery(project['id']):continue
                for job in self.projects.read(project['id'])['jobs']:
                    rows += [(project['id'],job['id'],c['operationId']) for c in job.get('controlRequests',[]) if c['state']=='pending']
            except (ContractError,OSError):self.coordinator._issue(project['id'],'JOB_CONTROL_RECOVERY_REQUIRED')
        return rows

    def wake(self):
        manager=self.coordinator
        with manager._lock:
            if not manager.accepting:return
            self._recover_running()
            self._wake.set()
            if self._thread is None and self._pending():
                self._thread=Thread(target=self._loop,name='opendirector-job-controls',daemon=True);self._thread.start()

    def _change_request(self,pid,jid,operation_id,mutate):
        def update(job):
            request=next(c for c in job['controlRequests'] if c['operationId']==operation_id)
            mutate(job,request)
        return self.coordinator._change(pid,jid,'control',update)

    @staticmethod
    def _basis(job):return {key:job[key] for key in ['status','submission','remoteCancellation','cancelRequested']}

    def _run(self,pid,jid,oid):
        manager=self.coordinator
        with manager._lock:
            if not manager.accepting:return
            job,snapshot=manager._records(pid,jid)
            request=next(c for c in job['controlRequests'] if c['operationId']==oid)
            if request['state']!='pending':return
            profile=manager.executors.resolve(job,snapshot)
            callback=(profile.reconcile if request['action']=='reconcile' else profile.cancel) if profile else None
            if callback is None:
                self._change_request(pid,jid,oid,lambda _j,c:c.update(state='failed',error={'code':'EXECUTOR_UNAVAILABLE','message':'原执行器不可用，未发送外部请求。'}))
                return
            claimed=self._change_request(pid,jid,oid,lambda _j,c:c.update(state='running'))
            basis=deepcopy(self._basis(claimed));action=request['action']
        try:
            observed=callback(deepcopy(snapshot),deepcopy(claimed))
            if action=='cancel':observed={'remoteCancellation':observed}
            from .executors import validate_observation
            validate_observation(observed,profile)
            with manager._lock:
                if not manager.accepting:return  # Shutdown persisted unknown and fenced this callback.
                def finish(value,control):
                    if control['state']!='running':return
                    if self._basis(value)!=basis or 'checkpoint' in observed and value['checkpoint']!=claimed['checkpoint']:
                        control.update(state='failed',error={'code':'JOB_CONTROL_STATE_CHANGED','message':'任务事实已变化，请读取当前状态后再核对。'});return
                    manager.apply_observation(value,observed,profile)
                    control.update(state='completed',error=None)
                self._change_request(pid,jid,oid,finish)
        except Exception:
            with manager._lock:
                if not manager.accepting:return
                def unknown(value,control):
                    control.update(state='unknown',error={'code':'JOB_CONTROL_OUTCOME_UNKNOWN','message':'外部请求结果待核对，未自动重发。'})
                    if action=='cancel' and value['remoteCancellation']!='confirmed':value['remoteCancellation']='unknown'
                self._change_request(pid,jid,oid,unknown)

    def _loop(self):
        manager=self.coordinator
        while manager.accepting:
            self._wake.clear();rows=self._pending()
            for pid,jid,oid in rows:
                try:
                    with manager._lock:self._active.add((pid,jid,oid))
                    self._run(pid,jid,oid)
                except (ContractError,OSError):manager._issue(pid,'JOB_CONTROL_RECOVERY_REQUIRED')
                finally:
                    with manager._lock:self._active.discard((pid,jid,oid))
            with manager._lock:
                if not self._wake.is_set():self._thread=None;return

    def _recover_running(self):
        for project in self.projects.list_projects()['projects']:
            pid=project['id']
            try:
                if not self.coordinator.needs_recovery(pid):continue
                for job in self.projects.read(pid)['jobs']:
                    for request in job.get('controlRequests',[]):
                        if request['state']!='running':continue
                        if (pid,job['id'],request['operationId']) in self._active and self.coordinator.accepting:continue
                        def unknown(value,control):
                            control.update(state='unknown',error={'code':'JOB_CONTROL_OUTCOME_UNKNOWN','message':'宿主退出时外部请求尚未确认，未自动重发。'})
                            if control['action']=='cancel' and value['remoteCancellation']!='confirmed':value['remoteCancellation']='unknown'
                        self._change_request(pid,job['id'],request['operationId'],unknown)
            except (ContractError,OSError) as error:
                self.coordinator._issue(pid,getattr(error,'code','JOB_CONTROL_RECOVERY_REQUIRED'))

    def recover(self):
        self._recover_running();self.wake()

    def begin_stop(self):
        # Coordinator lock fences external callbacks before these facts are saved.
        self.recover()

    def stop(self,timeout):
        thread=self._thread
        if thread:thread.join(timeout=max(0,timeout))
