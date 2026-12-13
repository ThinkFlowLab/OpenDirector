"""Host resource leases shared by jobs, model streams and local request work.

No external I/O or project transaction runs under the resource mutex. Leases are
atomic across resource names; owners allow a streaming encoder and its frame
provider to reuse the same reservation without acquiring in opposite orders.
"""
import asyncio
from collections import Counter
from contextlib import contextmanager, asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from hashlib import sha256
from threading import Condition
from time import monotonic
from uuid import uuid4
from functools import wraps

from opendirector_contracts import ContractError

CURRENT_OWNER=ContextVar('opendirector_resource_owner',default=None)
CURRENT_CHECK=ContextVar('opendirector_resource_check',default=lambda:None)


@dataclass(frozen=True)
class SchedulingPolicy:
    workers:int=4
    model_requests:int=4
    connection_requests:int=2
    remote_tasks:int=8
    connection_remote_tasks:int=2
    frames:int=1
    heavy:int=1
    transfers:int=2
    pending:int=128
    project_pending:int=64
    wait_seconds:float=1800
    request_interval_seconds:float=.25
    working_memory_mb:int=1024
    working_disk_mb:int=12288

    def __post_init__(self):
        for name,value in vars(self).items():
            if type(value) not in {int,float} or value<0 or (value==0 and name!='request_interval_seconds') or name not in {'wait_seconds','request_interval_seconds'} and type(value) is not int:
                raise ValueError('Invalid scheduling policy: '+name)


def connection_key(config):
    binding=config.get('settingsBinding') or config
    identity=binding.get('connectionId') or config.get('connectionId') or config.get('providerId','unknown')
    endpoint=(config.get('publicEndpoint') or config.get('url') or '').rstrip('/')
    return sha256((str(identity)+'\n'+endpoint).encode()).hexdigest()


class ResourceLease:
    def __init__(self,manager,owner,added):self.manager,self.owner,self.added,self.started=manager,owner,added,monotonic()
    def close(self):
        with self.manager.condition:
            for name,count in self.added.items():
                self.manager.held[self.owner][name]-=count
                self.manager.used[name]-=count
                if name in {'model','remote','frames','heavy','transfer'} and count:self.manager.durations.setdefault(self.owner,Counter())[name]+=monotonic()-self.started
            self.manager.live_leases.discard(self)
            self.added={}
            if not any(self.manager.held.get(self.owner,{}).values()):self.manager.held.pop(self.owner,None)
            self.manager.condition.notify_all()
    def __enter__(self):return self
    def __exit__(self,*_):self.close()


class Resources:
    def __init__(self,policy=None):
        self.policy=policy or SchedulingPolicy();self.condition=Condition()
        self.used=Counter();self.held={};self.waiters={};self.wait_seconds=Counter();self.stopping=False
        self.deferred={}
        self.last_request={};self.durations={};self.live_leases=set()

    def capacity(self,name):
        if name.startswith('model:'):return self.policy.connection_requests
        if name.startswith('remote:'):return self.policy.connection_remote_tasks
        return {'model':self.policy.model_requests,'remote':self.policy.remote_tasks,'frames':self.policy.frames,
                'heavy':self.policy.heavy,'transfer':self.policy.transfers,'memory':self.policy.working_memory_mb,
                'workspace':self.policy.working_disk_mb}[name]

    @staticmethod
    def expand(needs):
        value=dict(needs)
        memory=sum(needs.get(k,0)*v for k,v in {'model':64,'frames':384,'heavy':512,'transfer':64}.items())
        workspace=needs.get('heavy',0)*1024+needs.get('transfer',0)*512
        if memory:value['memory']=max(memory,value.get('memory',0))
        if workspace:value['workspace']=max(workspace,value.get('workspace',0))
        return value

    def try_acquire(self,needs,owner,*,ticket=None):
        needs=self.expand(needs)
        with self.condition:
            if self.stopping:raise ContractError('HOST_STOPPING','宿主正在退出。')
            extra={k:max(0,v-self.held.get(owner,{}).get(k,0)) for k,v in needs.items()}
            for key,count in needs.items():
                if type(count) is not int or count<1 or count>self.capacity(key):
                    raise ContractError('RESOURCE_REQUEST_INVALID','执行阶段的资源需求超过宿主容量。')
            if any(self.used[k]+v>self.capacity(k) for k,v in extra.items()):return None
            keys=[k for k,v in extra.items() if k.startswith('model:') and v]
            if any(monotonic()-self.last_request.get(k,float('-inf'))<self.policy.request_interval_seconds for k in keys):return None
            for earlier,(other,requested,_) in self.waiters.items():
                if earlier==ticket:break
                if other!=owner and any(extra.get(k,0) for k in requested):return None
            held=self.held.setdefault(owner,Counter())
            for key,count in extra.items():held[key]+=count;self.used[key]+=count
            for key in keys:self.last_request[key]=monotonic()
            lease=ResourceLease(self,owner,extra);self.live_leases.add(lease);return lease

    def _begin(self,needs,owner):
        ticket=str(uuid4());start=monotonic()
        with self.condition:self.waiters[ticket]=(owner,dict(needs),start)
        return ticket,start

    def _end(self,ticket,owner,start):
        with self.condition:
            self.waiters.pop(ticket,None);self.wait_seconds[owner]+=monotonic()-start
            if isinstance(owner,tuple) and owner[0]=='request':self.discard_observation(owner)
            self.condition.notify_all()

    @contextmanager
    def scope(self,needs,*,owner=None,check=lambda:None,timeout=None):
        owner=owner or CURRENT_OWNER.get() or ('request',str(uuid4()))
        ticket,start=self._begin(needs,owner);lease=None
        try:
            while lease is None:
                check();lease=self.try_acquire(needs,owner,ticket=ticket)
                if lease is not None:break
                if monotonic()-start>=(timeout or self.policy.wait_seconds):
                    raise ContractError('RESOURCE_WAIT_TIMEOUT','等待执行资源超时，未开始该阶段。')
                with self.condition:self.condition.wait(.05)
        finally:self._end(ticket,owner,start)
        token=CURRENT_OWNER.set(owner)
        try:yield lease
        finally:
            CURRENT_OWNER.reset(token);lease.close()
            if isinstance(owner,tuple) and owner[0]=='request':self.discard_observation(owner)

    @asynccontextmanager
    async def async_scope(self,needs,*,owner=None,check=lambda:None,timeout=None,bind_owner=True):
        owner=owner or CURRENT_OWNER.get() or ('request',str(uuid4()))
        ticket,start=self._begin(needs,owner);lease=None
        try:
            while lease is None:
                check();lease=self.try_acquire(needs,owner,ticket=ticket)
                if lease is not None:break
                if monotonic()-start>=(timeout or self.policy.wait_seconds):
                    raise ContractError('RESOURCE_WAIT_TIMEOUT','等待执行资源超时，未开始该阶段。')
                await asyncio.sleep(.05)
        finally:self._end(ticket,owner,start)
        token=CURRENT_OWNER.set(owner) if bind_owner else None
        try:yield lease
        finally:
            if token is not None:CURRENT_OWNER.reset(token)
            lease.close()
            if isinstance(owner,tuple) and owner[0]=='request':self.discard_observation(owner)

    def model(self,config,**options):return self.scope({'model':1,'model:'+connection_key(config):1},**options)
    def async_model(self,config,**options):return self.async_scope({'model':1,'model:'+connection_key(config):1},**options)

    def observation(self,owner):
        with self.condition:
            waits=[(needs,started) for other,needs,started in self.waiters.values() if other==owner]
            durations=Counter(self.durations.get(owner,{}))
            for lease in self.live_leases:
                if lease.owner==owner:
                    for key,count in lease.added.items():
                        if key in {'model','remote','frames','heavy','transfer'} and count:durations[key]+=monotonic()-lease.started
            return dict(resources=sorted({k.split(':')[0] for needs,_ in waits for k in needs}),
                        resourceWaitMilliseconds=round(1000*(self.wait_seconds[owner]+sum(monotonic()-s for _,s in waits)),3),
                        phaseMilliseconds={k:round(1000*v,3) for k,v in durations.items()})

    def stop(self):
        with self.condition:self.stopping=True;self.condition.notify_all()

    def move_owner(self,before,after):
        with self.condition:
            self.held[after]=self.held.pop(before,Counter())
            self.wait_seconds[after]+=self.wait_seconds.pop(before,0)
            self.durations.setdefault(after,Counter()).update(self.durations.pop(before,{}))

    def adopt(self,needs,owner):
        """Account already accepted remote work even after lowering a limit."""
        with self.condition:
            held=self.held.setdefault(owner,Counter());added={}
            for key,count in needs.items():
                extra=max(0,count-held[key]);held[key]+=extra;self.used[key]+=extra;added[key]=extra
            lease=ResourceLease(self,owner,added);self.live_leases.add(lease);return lease

    def step(self,needs,owner,*,timeout=True):
        with self.condition:
            pending=self.deferred.get(owner)
            if timeout and pending and monotonic()-pending[1]>self.policy.wait_seconds:
                self.forget(owner)
                raise ContractError('RESOURCE_WAIT_TIMEOUT','等待执行资源超时，未开始该阶段。')
            lease=self.try_acquire(needs,owner,ticket=pending[0] if pending else None)
            if lease is None:
                if pending is None:self.deferred[owner]=self._begin(needs,owner)
            elif pending:
                self._end(pending[0],owner,pending[1]);self.deferred.pop(owner,None)
            return lease

    def forget(self,owner):
        with self.condition:
            pending=self.deferred.pop(owner,None)
            if pending:self._end(pending[0],owner,pending[1])

    def discard_observation(self,owner):
        with self.condition:
            self.wait_seconds.pop(owner,None);self.durations.pop(owner,None)


@contextmanager
def step_scope(context,needs,*,mode=None):
    from .executors import ExecutionDeferred,ExecutionFailure
    resources=context.coordinator.resources;owner=(context.project_id,context.job_id,context.execution_id)
    context.check_stop()
    try:lease=resources.step(needs,owner)
    except ContractError as failure:
        raise ExecutionFailure(failure.code,failure.message,recoverable=True) from failure
    if lease is None:raise ExecutionDeferred(.25,mode)
    token=CURRENT_OWNER.set(owner)
    try:
        if resources.expand(needs).get('workspace'):
            try:context.coordinator.work_budget.check(context.project_id)
            except ContractError as failure:raise ExecutionFailure(failure.code,failure.message,recoverable=True) from failure
        yield
    finally:CURRENT_OWNER.reset(token);lease.close()


def model_scope(context,config,*,mode=None):
    return step_scope(context,{'model':1,'model:'+connection_key(config):1},mode=mode)


def download_stage(callback):
    @wraps(callback)
    def download(self,context,*args,**kwargs):
        with step_scope(context,{'transfer':1},mode='download_outputs'):
            return callback(self,context,*args,**kwargs)
    return download


@contextmanager
def resource_scope(context,needs):
    resources=getattr(getattr(context,'coordinator',None),'resources',None)
    if resources is None:yield;return
    owner=CURRENT_OWNER.get() or (context.project_id,context.job_id,context.execution_id)
    with resources.scope(needs,owner=owner,check=context.check_stop):yield
