"""Explicit failed-candidate repair through the ordinary generation admission.

Never resumes a terminal Job, guesses an unknown request, or registers staging
files as media. The new Job owns copies before admission can dispatch it.
"""
from copy import deepcopy
import shutil
from uuid import uuid4

from opendirector_contracts import ContractError
from ...kernel.commands import CommandDefinition, Rejection
from ..canvas.references import target_versions
from .generation_contract import fingerprint, require, SCHEMA


class MotionRecovery:
    def __init__(self, acceptance, generator, jobs):
        self.acceptance,self.generator,self.jobs=acceptance,generator,jobs
        self.projects=acceptance.projects
        self.catalog=self.projects.store.registry.catalog
        self.candidates=generator.candidates

    def checked(self, state, payload, *, files=True):
        source=next((j for j in state['jobs'] if j['id']==payload['sourceJobId']),None)
        require(source is not None and source['targetNodeId']==payload['nodeId'] and source['kind']=='generation',
                'MOTION_RECOVERY_SOURCE','原任务不属于该动效目标。')
        require(source['status']=='failed','MOTION_RECOVERY_STATE','只有已明确失败的任务可继续修复；中断或未知任务请先核对。')
        cp=(source.get('checkpoint') or {}).get('motionGeneration') or {}
        require(cp and cp.get('rounds') and all(r['state'] in {'completed','rejected','not_submitted'} for r in cp['rounds'])
                and source['submission']['state']!='unknown','MOTION_GENERATION_REQUEST_UNKNOWN','原请求尚未全部结算，未提交新请求。')
        require(not source['outputs'] and cp.get('stage')!='outputs_ready','JOB_OUTPUTS_PENDING','已有产物须先核对登记，不重新生成。')
        original=next(s for s in state['inputSnapshots'] if s['id']==source['inputSnapshotId'])
        old=original['configuration'].get('motionGeneration')
        require(old is not None,'MOTION_RECOVERY_SOURCE','原任务不是动效生成。')
        seed={key:deepcopy(cp.get(key)) for key in ['candidate','author','compilation']}
        if seed['candidate'] is None and seed['compilation']:
            # A rejected atomic patch leaves its unchanged author and the prior
            # compiled baseline. Reuse only that fingerprint-bound baseline.
            prior=cp['rounds'][-1].get('baseCandidate')
            if prior is not None:seed['candidate']=deepcopy(prior)
        require(seed['candidate'] is not None or seed['author'] is not None,'MOTION_RECOVERY_UNAVAILABLE','原任务没有可继续利用的候选。')
        args=dict(nodeId=payload['nodeId'],source='generation',specId=original['configuration']['spec']['id'])
        basis,profile=self.acceptance.basis(state,args)
        require(basis['node']['kind']=='motion','MOTION_RECOVERY_SOURCE','继续修复仅适用于动效。')
        current=basis['motionGeneration']
        require(basis['spec']==original['configuration']['spec'] and profile.model==original['configuration']['model']
                and all(current[k]==old[k] for k in ['output','resources','base','fontFingerprint'])
                and basis['node']['selectionRevision']==original['adoptionGuard']['selectionRevision'],
                'MOTION_RECOVERY_INPUT_CHANGED','目标内容、配置、素材或模型已变化，请重新读取并明确继续创作，不覆盖新内容。')
        if files:
            for artifact in seed.values():
                if artifact is not None:self.candidates.read(state['project']['id'],source['id'],artifact)
            if seed['compilation']:
                from opendirector_contracts.catalog import loads
                compiled=loads(self.candidates.read(state['project']['id'],source['id'],seed['compilation']))
                require(seed['candidate'] is not None and compiled['candidateFingerprint']==seed['candidate']['fingerprint']
                        and seed['author'] is not None and compiled['authorFingerprint']==seed['author']['fingerprint'],
                        'MOTION_CANDIDATE_CHANGED','恢复的作者、来源映射与执行候选身份不一致。')
        proof=fingerprint(dict(sourceJobId=source['id'],revision=source['revision'],seed=seed,
                               feedback=payload.get('feedback'),
                               currentInput=self.acceptance.input_basis_fingerprint(basis,profile)))
        versions=[dict(objectType='job',id=source['id'],revision=source['revision'])]
        collections={d['recordType']:d['collection'] for d in self.projects.store.registry.definitions()}
        for kind,identity in sorted(target_versions(state,basis['node'])):
            row=next(v for v in state[collections[kind]] if v['id']==identity)
            versions.append(dict(objectType=kind,id=identity,revision=row['revision']))
        return source,original,seed,args,proof,versions

    def plan(self, state, payload):
        value=dict(nodeId=payload['nodeId'],sourceJobId=payload['sourceJobId'],canRepair=False,reason=None,
                   inputFingerprint=None,expectedVersions=[],diagnostics=[])
        try:
            source,_original,_seed,_args,proof,versions=self.checked(state,payload)
            value.update(canRepair=True,inputFingerprint=proof,expectedVersions=versions,
                         diagnostics=deepcopy(source['checkpoint']['motionGeneration']['diagnostics']))
        except ContractError as error:value['reason']=error.code
        return value

    def prepare(self, command, operation_fingerprint):
        state=self.projects.read(command['projectId'])
        source,_original,seed,args,proof,_versions=self.checked(state,command['payload'])
        require(command['payload']['inputFingerprint']==proof,'INPUT_CHANGED','恢复预检依据已变化。')
        require(not self.jobs.outputs.recover(source),'JOB_OUTPUTS_PENDING','原任务已有待登记产物，请先核对。')
        internal={**command,'command':'creation.submit','payload':args}
        prepared=self.acceptance.prepare(internal,operation_fingerprint)
        prepared.job_id=str(uuid4());prepared.motion_committed=False
        def cleanup():
            if not prepared.motion_committed:
                directory=self.candidates.directory(command['projectId'],prepared.job_id)
                shutil.rmtree(directory)
        prepared.resources.callback(cleanup)
        try:
            copies={}
            for key,artifact in seed.items():
                copies[key]=self.candidates.put(command['projectId'],prepared.job_id,
                    self.candidates.read(command['projectId'],source['id'],artifact)) if artifact else None
            prepared.motion_recovery=dict(sourceJobId=source['id'],sourceInputFingerprint=state['inputSnapshots'][
                next(i for i,s in enumerate(state['inputSnapshots']) if s['id']==source['inputSnapshotId'])]['inputFingerprint'],
                candidate=copies['candidate'],author=copies['author'],compilation=copies['compilation'],
                diagnostics=deepcopy(source['checkpoint']['motionGeneration']['diagnostics']))
            if command['payload'].get('feedback'):
                prepared.motion_recovery['feedback']=command['payload']['feedback']
            prepared.motion_internal=internal
            return prepared
        except BaseException:
            prepared.close();raise

    def accept(self, tx, command, prepared):
        _s,_o,_seed,_a,proof,_v=self.checked(tx.snapshot(),command['payload'],files=False)
        require(proof==command['payload']['inputFingerprint'],'INPUT_CHANGED','恢复受理前内容已变化。')
        result=self.acceptance.accept(tx,prepared.motion_internal,prepared)
        prepared.motion_committed=True
        return result

    def definitions(self):
        return [CommandDefinition('motion.repair',SCHEMA+'RepairCommand',self.accept,
            required_versions=lambda command,tx:target_versions(tx.snapshot(),tx.get('nodes',command['payload']['nodeId']))|{('job',command['payload']['sourceJobId'])},
            prepare=self.prepare,release_prepared=lambda prepared:prepared.close(),
            transaction_guard=(lambda _command:self.acceptance.admissions.guard()) if hasattr(self.acceptance.admissions,'guard') else None,
            after_commit=lambda _command,receipt:self.acceptance.notify() if receipt['outcome']=='accepted' else None)]
