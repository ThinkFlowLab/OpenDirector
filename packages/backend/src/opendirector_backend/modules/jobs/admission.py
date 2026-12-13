"""Atomic host-wide queue reservations before domain preparation or side effects.

The mutex protects only accounting. Domain preparation, project writes, network
and resource waits never run under it. Persisted plan steps hand their existing
slot to a child operation rather than reserving twice.
"""
from collections import Counter
from dataclasses import dataclass
from threading import RLock

from opendirector_contracts import ContractError
from .plans import identity,CURRENT_PLAN_STEP
from .rules import holds_resources

ASYNC_COMMANDS={'creation.submit','media.edit','asset.import_url','motion.inspect','motion.render',
                'motion.extract_frame','motion.repair','timeline.render'}


@dataclass
class Reservation:
    project_id:str
    operation_id:str
    fingerprint:str
    count:int
    users:int=1


class QueueAdmission:
    def __init__(self,coordinator):
        self.coordinator=coordinator;self.projects=coordinator.projects;self.policy=coordinator.resources.policy
        self.lock=RLock();self.reservations={}

    def census(self):
        counts=Counter();known=set();steps={}
        for project in self.projects.list_projects()['projects']:
            pid=project['id']
            try:jobs=self.projects.read(pid)['jobs']
            except ContractError as error:
                # Invalid historical content must not block unrelated projects
                # when every independently validated Job is already settled.
                # Any live/unknown remote or control still fails closed: its
                # execution resources cannot be reconstructed from Jobs alone.
                jobs=self.projects.read_records(pid,'jobs')
                if any(holds_resources(job) for job in jobs):
                    raise ContractError('TASK_QUEUE_CENSUS_UNAVAILABLE',
                                        '存在无法核对的未结算工程任务，请先处理该工程。') from error
            operations={j['operationId'] for j in jobs};known.update((pid,oid) for oid in operations)
            for job in jobs:
                if not holds_resources(job):continue
                if job['kind']!='task_plan':counts[pid]+=1;continue
                facts={s['stepId']:s for s in (job.get('checkpoint') or {}).get('taskPlan',{}).get('steps',[])}
                for definition in job['plan']['steps']:
                    fact=facts.get(definition['id'],{});oid=identity(job['id'],definition['id'])
                    if fact.get('status') in {'completed','failed','blocked','submitted'}:continue
                    steps[(pid,oid)]=fact.get('request')
                    # A lost receipt may already have committed its child Job.
                    if oid not in operations:counts[pid]+=1
        return counts,known,steps

    def reserve(self,command,fingerprint):
        name=command['command']
        if name not in ASYNC_COMMANDS and name!='task.plan.submit':return None
        pid,oid=command['projectId'],command['operationId'];key=(pid,oid)
        count=len(command['payload']['steps']) if name=='task.plan.submit' else 1
        with self.lock:
            old=self.reservations.get(key)
            if old:
                if old.fingerprint!=fingerprint:raise ContractError('OPERATION_ID_REUSED','原提交身份与输入不符。')
                old.users+=1;return old
            counts,known,steps=self.census()
            if steps.get(key)==command:count=0
            if name=='motion.inspect':
                planned=self.coordinator.inspections.plan(self.projects.read(pid),command['payload'])
                if planned.get('cachedJobId'):count=0
            for other,reservation in self.reservations.items():
                if other not in known:counts[reservation.project_id]+=reservation.count
            if count and sum(counts.values())+count>self.policy.pending:
                raise ContractError('TASK_QUEUE_FULL','全局待处理任务已达上限，请等待已有任务完成。')
            if count and counts[pid]+count>self.policy.project_pending:
                raise ContractError('PROJECT_TASK_QUEUE_FULL','当前工程待处理任务已达上限，请等待已有任务完成。')
            value=Reservation(pid,oid,fingerprint,count);self.reservations[key]=value;return value

    def release(self,reservation):
        if reservation is None:return
        with self.lock:
            reservation.users-=1
            if not reservation.users:self.reservations.pop((reservation.project_id,reservation.operation_id),None)

    def validate(self,transaction,command):
        parent=CURRENT_PLAN_STEP.get()
        if parent is None:return
        context,sid=parent
        if not context.coordinator.accepting:
            # Abort without a known rejection: a restart may reconcile the same
            # saved request, which has not yet created any business state.
            raise ContractError('COMMAND_PENDING','宿主正在退出，步骤尚未接受。')
        root=transaction.get('jobs',context.job_id)
        if root['cancelRequested']:
            raise ContractError('TASK_PLAN_STOPPED','计划已停止，未接受新的步骤。')
        if root['status']!='running' or root.get('executionId')!=context.execution_id:
            raise ContractError('COMMAND_PENDING','计划执行身份已变化，原步骤待核对。')
        facts=(root.get('checkpoint') or {}).get('taskPlan',{}).get('steps',[])
        fact=next((s for s in facts if s['stepId']==sid),None)
        if root['projectId']!=command['projectId'] or fact is None or fact.get('request')!=command:
            raise ContractError('TASK_PLAN_STEP_MISMATCH','步骤不属于当前计划的固定提交。')
        definition=next(s for s in root['plan']['steps'] if s['id']==sid)
        for binding in definition.get('bindings',[]):
            if binding.get('requireCurrent'):
                source=next(s for s in facts if s['stepId']==binding['source'])
                try:context.coordinator.plans._source(transaction.snapshot(),source,binding)
                except ContractError as error:
                    if error.code=='TASK_PLAN_RESULT_NOT_SELECTED':
                        raise ContractError('COMMAND_PENDING','步骤要求的上游采用事实已变化，原步骤待核对。') from error
                    raise
