"""Durable dependency steps using existing domain commands and job ownership.

The tracking Job owns no model request or material output. Each step has one
stable command identity; uncertain delivery is reconciled by the same dispatcher.
"""
from copy import deepcopy
from contextvars import ContextVar
from uuid import UUID,uuid4,uuid5

import rfc8785
from opendirector_contracts import ContractError
from ...kernel.commands import CommandDefinition,CommandResult,ReceiptUnknown
from ..projects.service import utc_now
from .executors import Executor,ExecutionDeferred,ExecutionFailure
from .rules import TERMINAL

SCHEMA='urn:opendirector:contracts:v1:jobs#/$defs/'
CURRENT_PLAN_STEP=ContextVar('opendirector_plan_step',default=None)


def identity(jid,step):return str(uuid5(UUID(jid),'step/'+step))


def validate_plan(plan):
    if len(rfc8785.dumps(plan))>2*1024**2:raise ContractError('TASK_PLAN_TOO_LARGE','计划超过内容预算。')
    names=[s['id'] for s in plan['steps']]
    for step in plan['steps']:
        if step.get('requireNoIssues') and step['command']!='motion.inspect':
            raise ContractError('TASK_PLAN_CHECK_REQUIRED','无问题检查条件仅用于动效检查步骤。')
        for binding in step.get('bindings',[]):
            if binding.get('requireCurrent') and binding['value'] not in {'asset','resultVersionId','nodeId'}:
                raise ContractError('TASK_PLAN_BINDING','采用条件仅用于正式结果绑定。')
            if binding.get('when')=='candidate' and (step['command'] not in {'motion.inspect','motion.repair'} or binding['value'] not in {'jobId','candidateFingerprint'}):
                raise ContractError('TASK_PLAN_CANDIDATE_SCOPE','候选只能用于固定来源的检查或修复。')
    if len(names)!=len(set(names)):raise ContractError('TASK_PLAN_DUPLICATE','计划步骤名称重复。')
    edges={s['id']:set(s.get('dependsOn',[]))|{b['source'] for b in s.get('bindings',[])} for s in plan['steps']}
    if any(not refs<=set(names) for refs in edges.values()):raise ContractError('TASK_PLAN_DEPENDENCY','计划包含不存在的前置步骤。')
    visiting=set();visited=set()
    def visit(name):
        if name in visiting:raise ContractError('TASK_PLAN_CYCLE','计划依赖不能成环。')
        if name in visited:return
        visiting.add(name)
        for source in edges[name]:visit(source)
        visiting.remove(name);visited.add(name)
    for name in names:visit(name)


def pointer(value,path):
    for part in path.strip('/').split('/'):
        part=part.replace('~1','/').replace('~0','~')
        value=value[int(part)] if isinstance(value,list) else value[part]
    return value


def assign(value,path,item):
    parts=path.strip('/').split('/');last=parts.pop().replace('~1','/').replace('~0','~')
    for part in parts:
        part=part.replace('~1','/').replace('~0','~')
        value=value[int(part)] if isinstance(value,list) else value.setdefault(part,{})
    if isinstance(value,list):value[int(last)]=deepcopy(item)
    else:value[last]=deepcopy(item)


def dependencies(record,view):
    from ..projects.records import Dependency,fixed_asset
    usage='history' if record['status'] in TERMINAL else 'current'
    def walk(value,path):
        if isinstance(value,dict):
            if {'assetId','kind','fingerprint'}<=value.keys() and value['assetId'] in view.maps.get('assets',{}):
                yield fixed_asset({k:value[k] for k in ['assetId','kind','fingerprint']},path,usage)
            for key,item in value.items():
                if key=='inputResults' and isinstance(item,dict):
                    for ref_id,rid in item.items():
                        if rid in view.maps.get('resultVersions',{}):
                            result=view.maps['resultVersions'][rid]
                            yield Dependency('resultVersions',rid,path+'/inputResults/'+ref_id,False,usage)
                            yield fixed_asset(result['asset'],path+'/inputResults/'+ref_id+'/asset',usage)
                if key in {'nodeId','sourceNodeId','targetNodeId'} and isinstance(item,str):
                    yield Dependency('nodes',item,path+'/'+key,False,usage)
                if isinstance(item,str) and key in {'resultVersionId','sourceResultVersionId'} and item in view.maps.get('resultVersions',{}):
                    result=view.maps['resultVersions'][item]
                    yield Dependency('resultVersions',item,path+'/'+key,False,usage)
                    yield fixed_asset(result['asset'],path+'/'+key+'/asset',usage)
                yield from walk(item,path+'/'+key)
        elif isinstance(value,list):
            for index,item in enumerate(value):yield from walk(item,path+'/'+str(index))
    yield from walk(record['plan'],'plan')
    for step in (record.get('checkpoint') or {}).get('taskPlan',{}).get('steps',[]):
        yield from walk(step,'checkpoint/taskPlan/'+step['stepId'])
        for jid in step['jobIds']:
            yield Dependency('jobs',jid,'checkpoint/taskPlan/'+step['stepId']+'/jobIds',usage=usage)
            for output in view.maps.get('jobs',{}).get(jid,{}).get('outputs',[]):
                yield fixed_asset(output['asset'],'checkpoint/taskPlan/'+step['stepId']+'/output/'+str(output['outputIndex']),usage)


def validate_job(record,view):
    validate_plan(record['plan'])
    plan={s['id']:s for s in record['plan']['steps']}
    facts=(record.get('checkpoint') or {}).get('taskPlan',{}).get('steps',[])
    if facts:view.require(len(facts)==len(plan) and {s['stepId'] for s in facts}==set(plan),'TASK_PLAN_STEP_MISMATCH',record['id'])
    for step in facts:
        view.require(step['operationId']==identity(record['id'],step['stepId']),'TASK_PLAN_STEP_MISMATCH',record['id'])
        request=step.get('request');receipt=step.get('receipt')
        if step['status'] in {'submitted','completed'}:
            view.require(request is not None and receipt is not None and receipt['outcome'] in {'applied','accepted'},'TASK_PLAN_STEP_MISMATCH',record['id'])
        if step['status']=='submitted':view.require(bool(step['jobIds']),'TASK_PLAN_STEP_MISMATCH',record['id'])
        if request:view.require(request['projectId']==record['projectId'] and request['operationId']==step['operationId']
            and request['command']==plan[step['stepId']]['command'],'TASK_PLAN_STEP_MISMATCH',record['id'])
        if receipt:view.require(request is not None and receipt['projectId']==record['projectId'] and receipt['operationId']==step['operationId']
            and receipt['command']==request['command'] and receipt['jobIds']==step['jobIds'],'TASK_PLAN_STEP_MISMATCH',record['id'])
        for jid in step['jobIds']:
            child=view.get('jobs',jid)
            if step['status']=='completed':view.require(child['status']=='succeeded','TASK_PLAN_STEP_MISMATCH',record['id'])
            reused=False
            if request and request['command']=='motion.inspect' and child['kind']=='motion_inspect':
                snap=view.get('inputSnapshots',child['inputSnapshotId'])
                reused=snap['inputFingerprint']==request['payload']['inputFingerprint'] and child['targetNodeId']==request['payload']['nodeId']
            view.require((child['operationId']==step['operationId'] or reused) and child['kind']!='task_plan','TASK_PLAN_STEP_MISMATCH',record['id'])
    if record['status']=='succeeded':view.require(bool(facts) and all(s['status']=='completed' for s in facts),'TASK_PLAN_INCOMPLETE',record['id'])


class TaskPlans:
    def __init__(self,projects,jobs,commands):
        self.projects,self.jobs,self.commands=projects,jobs,commands
        self.catalog=projects.store.registry.catalog

    def prepare(self,command,_fingerprint):
        if not self.jobs.accepting:raise ContractError('HOST_STOPPING','宿主正在退出。')
        validate_plan(command['payload'])
        for step in command['payload']['steps']:
            if step['command'] not in self.commands.available_commands():
                raise ContractError('CAPABILITY_UNAVAILABLE','计划中的领域命令不可用。')
        return deepcopy(command['payload'])

    def accept(self,tx,command,plan):
        if not self.jobs.accepting:raise ContractError('HOST_STOPPING','宿主正在退出。')
        now=utc_now();jid=str(uuid4())
        tx.insert('jobs',dict(id=jid,projectId=command['projectId'],schemaVersion=1,revision=1,
            createdAt=now,updatedAt=now,operationId=command['operationId'],targetNodeId=None,kind='task_plan',
            executorKey='local.task_plan',inputSnapshotId=None,plan=plan,status='queued',phase='queued',progress=None,
            acceptedAt=now,startedAt=None,finishedAt=None,submission=dict(state='not_submitted',remoteTaskId=None),
            checkpoint=None,error=None,cancelRequested=False,remoteCancellation='not_requested',outputs=[]))
        return CommandResult(outcome='accepted',job_ids=(jid,),location=dict(nodeId=None,resultVersionId=None,jobId=jid))

    def definitions(self):
        return [CommandDefinition('task.plan.submit',SCHEMA+'PlanSubmitCommand',self.accept,prepare=self.prepare,
            transaction_guard=lambda _c:self.jobs._lock,
            after_commit=lambda _c,r:self.jobs.notify() if r['outcome']=='accepted' else None)]

    def _save(self,context,sid=None,**fields):
        def update(job):
            cp=self.jobs._checkpoint(job,'plan_running')
            plan=cp.setdefault('taskPlan',dict(steps=[dict(stepId=s['id'],operationId=identity(job['id'],s['id']),
                status='pending',jobIds=[]) for s in job['plan']['steps']]))
            if sid is not None:
                step=next(s for s in plan['steps'] if s['stepId']==sid)
                step.update(deepcopy(fields))
                if fields.get('status') in {'submitted','completed'}:step.pop('error',None)
            job.update(checkpoint=cp,phase='plan_running',progress=sum(s['status']=='completed' for s in plan['steps'])/len(plan['steps']))
        self.jobs._change(context.project_id,context.job_id,'progress',update,context=context)

    def _source(self,state,execution,binding):
        jobs={j['id']:j for j in state['jobs']};kind=binding['value']
        children=[jobs[jid] for jid in execution['jobIds']]
        if binding.get('when')=='candidate':
            if not children and execution['status'] not in {'completed','failed','blocked'}:raise ExecutionDeferred(.5)
            if len(children)!=1:raise ContractError('TASK_PLAN_OUTPUT','候选来源必须为一个生成任务。')
            job=children[0];candidate=(job.get('checkpoint') or {}).get('motionGeneration',{}).get('candidate')
            if candidate is None:
                if job['status'] in TERMINAL:raise ContractError('TASK_PLAN_OUTPUT','来源任务没有可执行候选。')
                raise ExecutionDeferred(.5)
            if kind=='jobId':return job['id']
            if kind=='candidateFingerprint':return candidate['fingerprint']
            raise ContractError('TASK_PLAN_OUTPUT','候选仅可用于绑定原任务与候选指纹。')
        if kind=='receipt':value=execution['receipt']
        elif kind=='jobId':
            if len(children)!=1:raise ContractError('TASK_PLAN_OUTPUT','任务来源不唯一。')
            value=children[0]['id']
        elif kind in {'inspection','download'}:
            if len(children)!=1:raise ContractError('TASK_PLAN_OUTPUT','交付来源不唯一。')
            job=children[0]
            if kind=='inspection':
                service=getattr(self.jobs,'inspections',None)
                value=service.result(state,dict(jobId=job['id'],includeContact=False)) if service else {}
                if value.get('status')!='succeeded' or not value.get('evidence'):
                    raise ContractError('TASK_PLAN_REPORT_UNAVAILABLE','检查报告已失效或尚未完成。')
                value=value['evidence']
            else:
                value=job.get('delivery',{}).get('file')
                if not value:raise ContractError('TASK_PLAN_OUTPUT','上游没有临时下载交付。')
                from datetime import datetime,timezone
                if datetime.fromisoformat(value['expiresAt'].replace('Z','+00:00'))<=datetime.now(timezone.utc):
                    raise ContractError('TASK_PLAN_DELIVERY_EXPIRED','上游临时下载已过期。')
                downloads=getattr(self.jobs.output_consumer,'downloads',None)
                if downloads:
                    content=downloads.open(job['projectId'],job['id'],value['token'])
                    content.close()
        else:
            if 'outputIndex' not in binding and any(len(job['outputs'])>1 for job in children):
                raise ContractError('TASK_PLAN_OUTPUT_SLOT_REQUIRED','多产物来源必须明确指定输出槽位。')
            outputs=[o for job in children for o in job['outputs'] if o['outputIndex']==binding.get('outputIndex',0)]
            if not outputs and not children:
                receipt=execution['receipt'];location=receipt['location'] or {}
                rid=location.get('resultVersionId')
                if rid:
                    result=next((v for v in state['resultVersions'] if v['id']==rid),None)
                    if result:outputs=[dict(asset=result['asset'],resultVersionId=rid)]
                if kind=='nodeId' and location.get('nodeId') and not binding.get('requireCurrent'):return location['nodeId']
            if len(outputs)!=1:raise ContractError('TASK_PLAN_OUTPUT','上游正式输出槽位不存在或不唯一。')
            output=outputs[0]
            result=next((v for v in state['resultVersions'] if v['id']==output['resultVersionId']),None)
            if result is None:raise ContractError('TASK_PLAN_OUTPUT','上游正式结果不存在。')
            if binding.get('requireCurrent'):
                node=next((n for n in state['nodes'] if n['id']==result['nodeId']),None)
                if node is None or node['currentResultVersionId']!=result['id']:
                    raise ContractError('TASK_PLAN_RESULT_NOT_SELECTED','计划要求的确切上游结果未被节点采用，请确认结果后继续原计划。')
            from ..assets.lifecycle import require_available
            require_available(state,output['asset']['assetId'])
            value=result['nodeId'] if kind=='nodeId' else output[kind]
        return pointer(value,binding['select']) if binding.get('select') else value

    def _request(self,context,step,execution,facts,state):
        request=dict(contractVersion=1,projectId=context.project_id,operationId=execution['operationId'],command=step['command'],
            payload=deepcopy(step['payload']),expectedVersions=deepcopy(step['expectedVersions']))
        for binding in step.get('bindings',[]):
            try:assign(request,binding['path'],self._source(state,facts[binding['source']],binding))
            except ContractError:raise
            except (KeyError,IndexError,ValueError,TypeError,AttributeError) as error:
                raise ContractError('TASK_PLAN_BINDING_PATH','步骤的绑定路径或输出选择不存在。') from error
        if request['command']=='motion.inspect':
            payload=request['payload'];plan=self.jobs.inspections.plan(state,payload)
            if not plan['canInspect']:raise ContractError(plan['reason'],'动效检查的固定来源尚不可用。')
            payload.setdefault('inputFingerprint',plan['inputFingerprint'])
            if not request['expectedVersions']:
                if not payload.get('resultVersionId') and not payload.get('expectedCandidateFingerprint'):
                    raise ContractError('TASK_PLAN_FIXED_INPUT_REQUIRED','延后检查须固定正式版本或候选指纹。')
                request['expectedVersions']=plan['expectedVersions']
        elif request['command'] in {'motion.render','motion.extract_frame'} and not request['expectedVersions']:
            payload=request['payload']
            if not payload.get('resultVersionId'):raise ContractError('TASK_PLAN_FIXED_INPUT_REQUIRED','延后输出须绑定正式分镜版本。')
            request['expectedVersions']=self.jobs.motion_renders.motions.query(state,payload)['expectedVersions']
        self.catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/Command',request)
        return request

    def execute(self,context):
        context.check_stop()
        if not (context.job().get('checkpoint') or {}).get('taskPlan'):self._save(context)
        plan=context.job()['plan'];attention=False
        for step in plan['steps']:
            context.check_stop();state=self.projects.read(context.project_id)
            own=next(j for j in state['jobs'] if j['id']==context.job_id)
            facts={s['stepId']:s for s in own['checkpoint']['taskPlan']['steps']};current=facts[step['id']]
            if current['status'] in {'completed','failed','blocked'}:continue
            if current['status']=='submitted':
                children=[next(j for j in state['jobs'] if j['id']==jid) for jid in current['jobIds']]
                if any(j['status'] in {'failed','cancelled'} for j in children):
                    self._save(context,step['id'],status='failed',error=dict(code='TASK_PLAN_UPSTREAM_FAILED',message='步骤任务失败或已取消。'));continue
                if any(j['status']=='interrupted' or j.get('dispatch',{}).get('state')=='held' for j in children):attention=True;continue
                if all(j['status']=='succeeded' for j in children):
                    if step.get('requireNoIssues'):
                        reports=[self.jobs.inspections.result(state,dict(jobId=j['id'],includeContact=False)) for j in children]
                        if not reports or any(v['status']!='succeeded' or not v.get('evidence') or v['evidence']['review'].get('issues') for v in reports):
                            self._save(context,step['id'],status='failed',error=dict(code='TASK_PLAN_CHECK_REJECTED',message='检查未满足计划要求。'));continue
                    self._save(context,step['id'],status='completed')
                continue
            dependencies=set(step.get('dependsOn',[]))|{b['source'] for b in step.get('bindings',[]) if b.get('when','completed')=='completed'}
            if any(facts[name]['status'] in {'failed','blocked'} for name in dependencies):
                self._save(context,step['id'],status='blocked');continue
            if any(facts[name]['status']!='completed' for name in dependencies):continue
            try:
                request=current.get('request') or self._request(context,step,current,facts,state)
                if 'request' not in current:self._save(context,step['id'],request=request)
                # Domain admission and the original operation ledger own replay,
                # input freezing, conflicts and all material publication.
                token=CURRENT_PLAN_STEP.set((context,step['id']))
                try:receipt=self.commands.submit(request,origin='system')
                finally:CURRENT_PLAN_STEP.reset(token)
                if receipt['outcome']=='rejected':
                    self._save(context,step['id'],receipt=receipt,status='failed',error={k:receipt['error'][k] for k in ['code','message']})
                else:self._save(context,step['id'],receipt=receipt,jobIds=receipt['jobIds'],status='submitted' if receipt['jobIds'] else 'completed')
            except ExecutionDeferred:continue
            except ReceiptUnknown:
                self._save(context,step['id'],status='attention');attention=True
            except ContractError as error:
                needs_attention=error.code=='TASK_PLAN_RESULT_NOT_SELECTED'
                self._save(context,step['id'],status='attention' if needs_attention else 'failed',error=dict(code=error.code,message=error.message))
                attention=attention or needs_attention
        context.check_stop()
        facts=context.job()['checkpoint']['taskPlan']['steps']
        if all(s['status']=='completed' for s in facts):return
        if attention:raise ExecutionFailure('TASK_PLAN_ATTENTION','计划依赖或原提交需要核对；其他已接受任务保留。',recoverable=True)
        if all(s['status'] in {'completed','failed','blocked'} for s in facts):
            raise ExecutionFailure('TASK_PLAN_STEP_FAILED','计划部分步骤失败，独立分支的已完成内容保留。')
        raise ExecutionDeferred(.5)

    def profile(self):
        return Executor('local.task_plan','1',('task_plan',),dict(cancel=True,reconcile=False,resumeModes=['restart_local']),self.execute,resume=self.execute)
