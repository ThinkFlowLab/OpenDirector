"""Read-only motion evidence as a bounded, durable local compute Job.

No generated assets, result versions, node edits or model requests. The normal
coordinator supplies cancellation, ownership fences, restart and task receipts.
"""
from copy import deepcopy
from contextlib import closing
from time import monotonic
from uuid import uuid4
import base64

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from ...kernel.commands import CommandDefinition, CommandResult
from ..assets.lifecycle import require_available
from ..jobs.executors import Executor, ExecutionFailure
from ..jobs.inputs import snapshot_fingerprint
from ..projects.service import utc_now
from .program import compile_program, FRAME, VERSION, needs_font
from .generation_contract import fingerprint, require
from .review import ReviewFrames, review_program
from .review_analysis import review_frames
from .candidates import MotionCandidates

VERSION_INSPECT='motion-inspection-v1'
SCHEMA='urn:opendirector:contracts:v1:motion#/$defs/'


class MotionInspections:
    def __init__(self, projects, motions, publication, frames, jobs):
        self.projects,self.motions,self.publication,self.frames,self.jobs=projects,motions,publication,frames,jobs
        self.catalog=projects.store.registry.catalog
        self.files=MotionCandidates(projects,publication.files)

    def frozen(self,state,payload):
        nid=payload['nodeId'];scope=payload.get('scope','formal');source={}
        node=next((n for n in state['nodes'] if n['id']==nid and n['kind']=='motion'),None)
        require(node is not None,'MOTION_INSPECTION_SOURCE','检查目标不是当前工程的动效节点。')
        require(not (scope=='candidate' and 'resultVersionId' in payload) and
                not (scope!='candidate' and 'sourceJobId' in payload),'MOTION_INSPECTION_SOURCE','检查来源选择不能混用。')
        if scope=='candidate':
            source_job=next((j for j in state['jobs'] if j['id']==payload.get('sourceJobId') and j['targetNodeId']==nid),None)
            require(source_job is not None,'MOTION_INSPECTION_SOURCE','候选不属于当前目标。')
            cp=(source_job.get('checkpoint') or {}).get('motionGeneration') or {}
            artifact=cp.get('candidate')
            require(artifact is not None,'MOTION_INSPECTION_SOURCE','没有可执行的规范化候选。')
            require(payload.get('expectedCandidateFingerprint',artifact['fingerprint'])==artifact['fingerprint'],
                    'INPUT_CHANGED','指定候选已变化，未检查另一个候选。')
            bundle=loads(self.files.read(state['project']['id'],source_job['id'],artifact))
            source=dict(scope=scope,sourceJobId=source_job['id'],candidateFingerprint=artifact['fingerprint'])
            versions=[dict(objectType='node',id=nid,revision=node['revision']),dict(objectType='job',id=source_job['id'],revision=source_job['revision'])]
        else:
            value=self.motions.query(state,{k:v for k,v in payload.items() if k in {'nodeId','scope','resultVersionId'}})
            require(value['bundle'] is not None,'MOTION_EMPTY','没有可检查的动效内容。')
            require(value['diagnostic'] is None,'MOTION_INSPECTION_SOURCE','当前内容无效，请先修复结构。')
            bundle=value['bundle'];node=next(n for n in state['nodes'] if n['id']==nid)
            source=dict(scope=scope,resultVersionId=value['resultVersionId'])
            if scope=='working':source.update(documentId=node['binding']['documentId'],revision=value['working']['revision'])
            versions=value['expectedVersions']
        require(node['kind']=='motion','MOTION_INSPECTION_SOURCE','只检查动效节点。')
        program=compile_program(bundle,self.catalog);count=program['scene']['duration']//FRAME
        selected=payload.get('frames',review_frames(count,7))
        require(all(type(n) is int and 0<=n<count for n in selected),'MOTION_FRAME_RANGE','检查帧须位于分镜有效区间。')
        require(1<=len(selected)<=7 and len(set(selected))==len(selected),'MOTION_FRAME_RANGE','一次检查1至7个不同帧。')
        source['sourceFingerprint']=program['sourceFingerprint']
        refs={ref['assetId']:ref for ref in bundle['resources'].values()};assets={a['id']:a for a in state['assets']};inputs=[]
        for ref in refs.values():
            require_available(state,ref['assetId']);asset=assets[ref['assetId']]
            require(asset['fingerprint']==ref['fingerprint'] and asset['kind']==ref['kind'],'MOTION_RESOURCE_INVALID','检查资源身份变化。')
            inputs.append(dict(referenceId=None,role='motion.resource',order=len(inputs),subjectSlot=None,
                asset=deepcopy(ref),metadata=deepcopy(asset['metadata']),sourceTrace=dict(nodeId=nid,kind='motion',title=node['title'],revision=node['revision'],resultVersionId=None)))
        config=dict(type='motion_inspect',inspectionVersion=VERSION_INSPECT,rendererVersion=VERSION,
            bundle=deepcopy(bundle),source=source,frames=selected,
            fontFingerprint=self.frames.font.fingerprint() if needs_font(program) else None)
        proof=snapshot_fingerprint(dict(configuration=config,resolvedInputs=inputs))
        return node,config,inputs,versions,proof

    def cached(self,state,proof):
        for job in reversed(state['jobs']):
            if job['kind']!='motion_inspect' or job['status'] in {'failed','cancelled'}:continue
            snap=next(s for s in state['inputSnapshots'] if s['id']==job['inputSnapshotId'])
            if snap['inputFingerprint']!=proof:continue
            if job['status']!='succeeded':return job['id']
            report=(job['checkpoint'] or {}).get('motionInspection')
            if not report:continue
            try:self.files.read(job['projectId'],job['id'],report['contact'])
            except ContractError:continue
            return job['id']
        return None

    def plan(self,state,payload):
        value=dict(nodeId=payload['nodeId'],canInspect=False,reason=None,inputFingerprint=None,expectedVersions=[],frames=[],cachedJobId=None)
        try:
            _n,config,_inputs,versions,proof=self.frozen(state,payload)
            cached=self.cached(state,proof)
            value.update(canInspect=bool(cached or self.frames.available()),reason=None if cached or self.frames.available() else 'MOTION_RENDERER_UNAVAILABLE',
                inputFingerprint=proof,expectedVersions=versions,frames=config['frames'],cachedJobId=cached)
        except ContractError as error:value['reason']=error.code
        return value

    def prepare(self,command,_fingerprint):
        state=self.projects.read(command['projectId'])
        payload={k:v for k,v in command['payload'].items() if k!='inputFingerprint'}
        data=self.frozen(state,payload)
        require(data[-1]==command['payload']['inputFingerprint'],'INPUT_CHANGED','检查预检后输入已变化。')
        if self.cached(state,data[-1]):return data
        require(self.frames.available(),'MOTION_RENDERER_UNAVAILABLE','供帧执行端不可用。')
        for row in data[2]:
            with closing(self.publication.open_content(command['projectId'],row['asset']['assetId'])) as content:
                require(content.fingerprint==row['asset']['fingerprint'] and content.metadata==row['metadata'],'INPUT_CHANGED','检查依赖变化。')
        return data

    def accept(self,tx,command,prepared):
        node,config,inputs,_versions,proof=prepared
        state=tx.snapshot()
        for version in _versions:
            collection={'node':'nodes','editor_document':'editorDocuments','job':'jobs'}[version['objectType']]
            current=next((v for v in state[collection] if v['id']==version['id']),None)
            require(current is not None and current['revision']==version['revision'],'VERSION_CONFLICT','检查来源在受理前已变化。')
        for row in inputs:
            require_available(state,row['asset']['assetId'])
            asset=next(v for v in state['assets'] if v['id']==row['asset']['assetId'])
            require(asset['fingerprint']==row['asset']['fingerprint'] and asset['metadata']==row['metadata'],'INPUT_CHANGED','检查资源变化。')
        require(proof==prepared[-1]==command['payload']['inputFingerprint'],'INPUT_CHANGED','检查受理前输入已变化。')
        cached=self.cached(tx.snapshot(),proof)
        if cached:return CommandResult(job_ids=(cached,),location=dict(nodeId=node['id'],jobId=cached,resultVersionId=None))
        now=utc_now();jid=str(uuid4());sid=str(uuid4())
        snapshot=dict(id=sid,projectId=command['projectId'],schemaVersion=1,createdAt=now,operationId=command['operationId'],
            jobKind='motion_inspect',targetNode=dict(nodeId=node['id'],kind='motion',title=node['title']),configuration=config,
            resolvedInputs=inputs,inputFingerprint=proof,fingerprintVersion='input-v1',
            adoptionGuard=dict(selectionRevision=node['selectionRevision'],runEpoch=node['runEpoch'],configurationVersions=[]))
        job=dict(id=jid,projectId=command['projectId'],schemaVersion=1,revision=1,createdAt=now,updatedAt=now,
            operationId=command['operationId'],targetNodeId=node['id'],kind='motion_inspect',executorKey='local.motion.inspect',inputSnapshotId=sid,
            status='queued',phase='queued',progress=None,acceptedAt=now,startedAt=None,finishedAt=None,submission=dict(state='not_submitted',remoteTaskId=None),
            checkpoint=None,error=None,cancelRequested=False,remoteCancellation='not_requested',outputs=[])
        tx.insert('inputSnapshots',snapshot);tx.insert('jobs',job)
        return CommandResult(outcome='accepted',job_ids=(jid,),location=dict(nodeId=node['id'],jobId=jid,resultVersionId=None))

    def execute(self,context):
        config=context.snapshot['configuration'];bundle=config['bundle'];program=compile_program(bundle,self.catalog)
        capture=ReviewFrames(program['scene']['duration']//FRAME,selected=config['frames'])
        report=review_program(program,context.snapshot['resolvedInputs'])
        with self.frames.session(context,candidate=bundle) as surface:
            start=monotonic()
            for index,frame in enumerate(config['frames']):
                context.check_stop()
                if monotonic()-start>120:raise ExecutionFailure('MOTION_CHECK_TIMEOUT','只读画面检查超过两分钟执行预算。')
                capture.add(frame,surface.frame(frame));context.report('motion_inspecting',(index+1)/len(config['frames'])*.9)
        contact=capture.finish(report)
        require(contact is not None and len(report['sampledFrames'])==len(config['frames']),'MOTION_FRAME_FORMAT','检查图像或联系表不完整。')
        artifact=self.files.put(context.project_id,context.job_id,contact)
        evidence=dict(version=VERSION_INSPECT,inputFingerprint=context.snapshot['inputFingerprint'],source=deepcopy(config['source']),
                      frames=config['frames'],contact=artifact,review=report)
        def update(job):
            cp=context.coordinator._checkpoint(job,'motion_inspection_ready');cp['motionInspection']=evidence
            job.update(checkpoint=cp,phase='motion_inspection_ready')
        context.coordinator._change(context.project_id,context.job_id,'progress',update,context=context)

    def result(self,state,payload):
        job=next((j for j in state['jobs'] if j['id']==payload['jobId'] and j['kind']=='motion_inspect'),None)
        require(job is not None,'NOT_FOUND','检查任务不存在。')
        report=(job['checkpoint'] or {}).get('motionInspection') if job['status']=='succeeded' else None
        value=dict(jobId=job['id'],nodeId=job['targetNodeId'],status=job['status'],evidence=deepcopy(report),contact=None)
        if report:
            try:
                raw=self.files.read(job['projectId'],job['id'],report['contact'])
                if payload.get('includeContact'):value['contact']='data:image/png;base64,'+base64.b64encode(raw).decode('ascii')
            except ContractError:
                value.update(evidence=None);value['status']='expired'
        return value

    def contact(self,pid,jid,artifact):
        state=self.projects.read(pid);job=next((j for j in state['jobs'] if j['id']==jid and j['kind']=='motion_inspect'),None)
        report=(job.get('checkpoint') or {}).get('motionInspection') if job and job['status']=='succeeded' else None
        require(report is not None and report['contact']==artifact,'MOTION_INSPECTION_SOURCE','图像检查依据不符。')
        return self.files.read(pid,jid,artifact)

    def definitions(self):
        def versions(command,tx):
            payload=command['payload']
            if payload.get('scope')=='candidate':return {('node',payload['nodeId']),('job',payload.get('sourceJobId'))}
            node,doc=self.motions.context(tx.snapshot(),payload)
            return {('node',node['id']),('editor_document',doc['id'])}
        return [CommandDefinition('motion.inspect',SCHEMA+'InspectCommand',self.accept,versions,prepare=self.prepare,
            after_commit=lambda _command,receipt:self.jobs.notify() if receipt['outcome']=='accepted' else None)]

    def profile(self):
        return Executor('local.motion.inspect',VERSION_INSPECT,('motion_inspect',),
            dict(cancel=True,reconcile=False,resumeModes=['restart_local']),self.execute,resume=self.execute,available=self.frames.available)
