"""Trusted executor declarations and cooperative execution contexts."""
from copy import deepcopy
from dataclasses import dataclass,replace
from typing import Callable

from opendirector_contracts import ContractError


class ExecutionInterrupted(Exception):
    pass


class ExecutionCancelled(Exception):
    """Raised only after local work stopped or remote cancellation was confirmed."""


class ExecutionDeferred(Exception):
    """Yield a known execution to the host timer without releasing ownership."""
    def __init__(self,seconds,mode=None):self.seconds,self.mode=max(.05,seconds),mode


class ExecutionFailure(Exception):
    def __init__(self,code,message,*,details=None,recoverable=False):
        self.code,self.message=code,message
        self.details=details
        self.recoverable=recoverable
        super().__init__(code)


@dataclass(frozen=True)
class Executor:
    key: str
    version: str
    kinds: tuple[str,...]
    capabilities: dict
    execute: Callable
    resume: Callable | None = None
    reconcile: Callable | None = None
    cancel: Callable | None = None
    recover_download: Callable | None = None
    available: Callable | None = None
    recover_checkpoint: Callable | None = None


def validate_observation(observed,profile):
    allowed={'submission','remoteCancellation'}
    if profile.recover_checkpoint is not None:allowed.update({'checkpoint','failure'})
    if not isinstance(observed,dict) or set(observed)-allowed:
        raise ContractError('JOB_RECONCILIATION_INVALID','核对结果只能包含已登记执行器支持的事实。')


class Executors:
    def __init__(self,catalog,profiles=()):
        self.catalog=catalog
        self._profiles={}
        for original in profiles:
            profile=replace(original,kinds=tuple(original.kinds),capabilities=deepcopy(original.capabilities))
            catalog.validate('urn:opendirector:contracts:v1:jobs#/$defs/ExecutorCapabilities',profile.capabilities)
            if (not profile.key.strip() or not profile.version.strip() or not profile.kinds
                    or not set(profile.kinds)<= {'generation','media_edit','timeline_render','asset_import','motion_render','motion_inspect','task_plan'}
                    or profile.key in self._profiles or not callable(profile.execute)):
                raise ContractError('INVALID_EXECUTOR','Invalid or duplicate executor')
            modes=profile.capabilities['resumeModes']
            if any(mode!='register_outputs' for mode in modes) and profile.resume is None:
                raise ContractError('INVALID_EXECUTOR','Safe resume requires a distinct resume handler')
            if profile.capabilities['reconcile'] and profile.reconcile is None:
                raise ContractError('INVALID_EXECUTOR','Reconciliation capability requires a handler')
            self._profiles[profile.key]=profile

    @property
    def available(self):return bool(self._profiles)

    def extended(self,*profiles):
        # Retain trusted resolver policies (notably frozen model credentials)
        # when local media/timeline/motion executors extend the same registry.
        return type(self)(self.catalog,(*self._profiles.values(),*profiles))

    def resolve(self,job,snapshot):
        profile=self._profiles.get(job['executorKey'])
        if profile is None or job['kind'] not in profile.kinds:return None
        if profile.available is not None and not profile.available():return None
        if job['kind']=='generation' and snapshot['configuration']['model'].get('adapterVersion')!=profile.version:
            return None
        if job['kind']=='media_edit' and 'operation' in snapshot['configuration'] and snapshot['configuration'].get('processorVersion')!=profile.version:return None
        if job['kind']=='timeline_render' and snapshot['configuration'].get('compilerVersion')!=profile.version:return None
        if job['kind']=='motion_render' and snapshot['configuration'].get('rendererVersion')!=profile.version:return None
        return profile


class ExecutionContext:
    def __init__(self,coordinator,job,snapshot,stop,signal,mode=None):
        self.coordinator=coordinator
        self.project_id,self.job_id,self.execution_id=job['projectId'],job['id'],job['executionId']
        self._snapshot=deepcopy(snapshot)
        self._stop,self._signal,self.mode=stop,signal,mode

    @property
    def snapshot(self):
        return deepcopy(self._snapshot)

    @property
    def cancel_requested(self):
        return self.job()['cancelRequested']

    def wait(self,timeout):
        self._signal.wait(timeout)
        self.check_stop()

    def job(self):
        return self.coordinator.running_job(self)

    def check_stop(self):
        if self._stop.is_set():raise ExecutionInterrupted()
        job=self.job()
        if job['cancelRequested']:
            state=(job.get('checkpoint') or {}).get('motionGeneration')
            if (self._snapshot.get('configuration',{}).get('motionGeneration') and state and state['rounds']
                    and all(r['state'] in {'completed','rejected','not_submitted'} for r in state['rounds'])
                    and job['remoteCancellation']!='confirmed'):
                job=self.confirm_cancel()
            if job['submission']['state']!='not_submitted' and job['remoteCancellation']!='confirmed':
                raise ExecutionInterrupted()
            raise ExecutionCancelled()

    def report(self,phase,progress=None):
        return self.coordinator.report(self,phase,progress)

    def submission(self,state,remote_task_id=None):
        """Persist submitting before remote I/O; unknown delivery must never be resent."""
        return self.coordinator.submission(self,state,remote_task_id)

    def download_ready(self):
        return self.coordinator.download_ready(self)

    def confirm_cancel(self):
        return self.coordinator.confirm_cancel(self)

    def output(self,index,kind,source,*,check=None):
        return self.coordinator.output(self,index,kind,source,check=check)
