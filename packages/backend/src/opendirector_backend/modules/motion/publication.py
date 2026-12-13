"""Independent motion products over the existing recoverable job publication protocol."""
from copy import deepcopy
from fractions import Fraction
from uuid import uuid5
from opendirector_contracts import ContractError
from ..media.results import MediaJobResults
from ..jobs.results import identity
from ..jobs.outputs import NAMESPACE
from ..jobs.events import record_event
from ..projects.service import utc_now
from ..projects.records import ProjectView
from .results import video_node_id,image_node_id,expected_outputs
from ..jobs.rules import adoption_reasons
from ..jobs.render_products import output_node


class MotionJobResults(MediaJobResults):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        from ..jobs.render_downloads import RenderDownloads
        self.downloads=RenderDownloads(self.projects,self.publication,self.outputs)
        self.motion_generation=None

    def __call__(self,context,manifests):
        job=context.coordinator.registration_job(context)
        if job.get('delivery',{}).get('target')=='download' and not job['cancelRequested'] and job['checkpoint'].get('executionOutcome')!='failed':
            try:return self.downloads.deliver(self,context,manifests)
            except ContractError as error:
                if error.code not in {'INVALID_MEDIA','UNSUPPORTED_MEDIA_CODEC'}:raise
        return super().__call__(context,manifests)

    def cleanup_committed(self,pid):
        super().cleanup_committed(pid)
        for job in self.projects.read(pid)['jobs']:self.downloads.clean_handoff(job)
        self.downloads.cleanup(pid)
        if self.motion_generation:self.motion_generation.maintenance(pid)

    def cleanup_terminal(self,job):
        super().cleanup_terminal(job)
        if self.motion_generation:self.motion_generation.maintenance(job['projectId'])
        if job['kind']!='motion_render' or job['status'] not in {'cancelled','failed'}:return
        import shutil
        for manifest in self.outputs.recover(job):
            for suffix in ('.content','.json','.plan.json'):self.files.remove(self.outputs.directory(job['projectId'])/(manifest['id']+suffix))
        directory=self.projects.store.directory(job['projectId'])/'staging'/'local-media'/job['id']
        if directory.is_dir() and not directory.is_symlink():shutil.rmtree(directory)
        self.downloads.cleanup(job['projectId'])

    def _status(self,job,plan):
        if job['kind']!='motion_render':return super()._status(job,plan)
        # A complete, decoded single local output is completion evidence after host loss.
        # It is never a remote submission, and cancellation still takes precedence.
        if not job['cancelRequested'] and plan['executionOutcome']=='interrupted':
            return 'succeeded' if bool(plan['entries']) and len(plan['entries'])==len(plan['checks']) and all(c['status']=='passed' for c in plan['checks']) else 'failed'
        return super()._status(job,plan)

    def _asset(self,job,snapshot,manifest,metadata):
        asset=super()._asset(job,snapshot,manifest,metadata)
        if job['kind']=='motion_render':
            output=snapshot['configuration']['output'];kind='image' if output['delivery']=='image_node' else 'video'
            if manifest['outputIndex'] not in range(expected_outputs(snapshot)) or manifest['kind']!=kind or (metadata.get('width'),metadata.get('height'))!=(output['width'],output['height']):
                raise ContractError('INVALID_MEDIA','动效产物类型、尺寸或槽位不符。')
            if kind=='video':
                expected=snapshot['resolvedInputs'][0]['metadata']['duration'];actual=metadata['duration']
                if (metadata['hasAudio'] or metadata['frameRate']!={'numerator':30,'denominator':1}
                    or Fraction(expected['ticks'],expected['ticksPerSecond'])!=Fraction(actual['ticks'],actual['ticksPerSecond'])):
                    raise ContractError('INVALID_MEDIA','动效视频时长、帧率或声音与输出规格不符。')
            asset['provenance']['sourceKind']='rendered'
        return asset

    def _validate(self,plan,job,snapshot,manifests=None):
        if snapshot['configuration'].get('spec',{}).get('kind')=='motion':
            from .generation_contract import require,fingerprint,require_generation_budget
            fixed=snapshot['configuration']['motionGeneration'];state=job['checkpoint'].get('motionGeneration')
            require(state is not None,'MOTION_GENERATION_EVIDENCE','缺少动效生成检查点。')
            require_generation_budget(state,fixed)
            evidence=state['evidence'];candidate=state['candidate']
            require(candidate is not None and evidence is not None and evidence['passed']
                and evidence['candidateFingerprint']==candidate['fingerprint']
                and evidence['configurationFingerprint']==fingerprint(fixed)
                and evidence['checkerVersion']==fixed['checkerVersion'] and evidence['rendererVersion']==fixed['rendererVersion']
                and len(plan['entries'])==len(plan['checks'])==1
                and plan['entries'][0]['output']['outputIndex']==0
                and plan['entries'][0]['output']['fingerprint']==candidate['fingerprint'],
                'MOTION_GENERATION_EVIDENCE','正式动效产物与最终通过的候选依据不符。')
        if job['kind']!='motion_render':return super()._validate(plan,job,snapshot,manifests)
        if (plan['projectId']!=job['projectId'] or plan['jobId']!=job['id'] or plan['inputSnapshotId']!=snapshot['id']
            or plan['executionOutcome']!=(job['checkpoint'] or {}).get('executionOutcome','interrupted')):
            raise ContractError('INVALID_PUBLICATION','动效产物提交身份不符。')
        checks={c['outputIndex']:c for c in plan['checks']};entries={e['output']['outputIndex']:e for e in plan['entries']}
        if set(checks)!=set(range(expected_outputs(snapshot))) or len(plan['checks'])!=expected_outputs(snapshot) or len(entries)!=len(plan['entries']) or set(entries)!={i for i,c in checks.items() if c['status']=='passed'}:
            raise ContractError('INVALID_PUBLICATION','动效产物槽位或校验不符。')
        for index,check in checks.items():
            if check['manifestId']!=str(uuid5(NAMESPACE,job['id']+'/'+str(index))):raise ContractError('INVALID_PUBLICATION','动效产物身份不符。')
        for index,entry in entries.items():
            output=entry['output'];self.outputs._identity(output,job)
            if (entry['asset']!=self._asset(job,snapshot,output,entry['asset']['metadata']) or entry['resultVersionId']!=identity(job['id'],'result/'+str(index))
                or checks[index]['fingerprint']!=output['fingerprint'] or checks[index]['manifestId']!=output['id']):
                raise ContractError('INVALID_PUBLICATION','动效产物依据不符。')
        if manifests is not None:
            by_index={m['outputIndex']:m for m in manifests}
            if set(by_index)!=set(checks) or any(c['fingerprint']!=by_index[i]['fingerprint'] or c['manifestId']!=by_index[i]['id'] for i,c in checks.items()) or any(e['output']!=by_index[i] for i,e in entries.items()):
                raise ContractError('INVALID_PUBLICATION','动效交接内容已变化。')

    def _commit(self,context,plan):
        if context.snapshot['configuration'].get('spec',{}).get('kind')=='motion':
            from opendirector_contracts.catalog import loads
            from ..jobs.results import JobResults
            from .validation import checked_program
            from .working import empty,write
            fixed=context.snapshot['configuration']['motionGeneration']
            entry=plan['entries'][0]
            path=self._body(context.project_id,entry['output'])
            self.outputs._verify(path,entry['output'])
            with self.files.read(path) as handle:raw=handle.read(fixed['limits']['maxCandidateBytes']+1)
            bundle=loads(raw);checked_program(bundle,fixed,self.catalog)
            def adopt(tx,node,result):
                doc=tx.get('editorDocuments',node['binding']['documentId'])
                write(tx,doc,empty(node,bundle),result['operationId'])
            return JobResults._commit(self,context,plan,adopt=adopt)
        if context.snapshot['jobKind']!='motion_render':return super()._commit(context,plan)
        coordinator=context.coordinator
        with coordinator._lock:
            job=coordinator.registration_job(context)
            with self.projects.open(job['projectId']).transaction() as tx:
                before=tx.get('jobs',job['id']);snapshot=context.snapshot;self._validate(plan,before,snapshot)
                state=tx.snapshot();status=self._status(before,plan);outputs=deepcopy(before['outputs']);now=utc_now()
                if status=='succeeded' and not outputs:
                    if before.get('delivery'):raise ContractError('INVALID_PUBLICATION','临时下载不能登记工程素材。')
                    for entry in sorted(plan['entries'],key=lambda row:row['output']['outputIndex']):
                        index=entry['output']['outputIndex'];asset=entry['asset'];kind=asset['kind']
                        nid=image_node_id(job['id'],index) if kind=='image' else video_node_id(job['id'])
                        ref={'assetId':asset['id'],'kind':kind,'fingerprint':asset['fingerprint']}
                        tx.insert('assets',asset)
                        pending=kind=='video' and 'outputNodeId' in before
                        existing=next((n for n in state['nodes'] if n['id']==nid),None)
                        result={'id':entry['resultVersionId'],'projectId':job['projectId'],'schemaVersion':1,'createdAt':now,
                            'nodeId':nid,'sequence':max((r['sequence'] for r in state['resultVersions'] if r['nodeId']==nid),default=0)+1,'kind':'rendered','asset':ref,'operationId':job['operationId'],
                            'jobId':job['id'],'inputSnapshotId':snapshot['id'],'outputIndex':index,
                            'sourceResultVersionId':snapshot['configuration']['sourceResultVersionId']}
                        tx.insert('resultVersions',result)
                        reasons=[];previous=None;selection=0
                        if pending:
                            guard={'targetNode':{'nodeId':nid,'kind':'video'},'inputFingerprint':snapshot['inputFingerprint'],
                                'adoptionGuard':{'selectionRevision':0,'runEpoch':0,'configurationVersions':[]}}
                            reasons=adoption_reasons(guard,existing,configuration_versions=[],input_fingerprint=snapshot['inputFingerprint'])
                            previous=existing['currentResultVersionId'] if existing else None
                            selection=existing['selectionRevision'] if existing else 0
                            if not reasons:
                                node={**existing,'revision':existing['revision']+1,'updatedAt':now,
                                    'currentResultVersionId':result['id'],'selectionRevision':selection+1,
                                    'binding':{'role':'material','generationSpecId':None}}
                                node=self.projects.store.registry.normalize_record('nodes',node,ProjectView(tx.snapshot()))
                                tx.update('nodes',node,existing['revision'])
                        else:
                            node=output_node(state,self.types,kind,nid,job['targetNodeId'],asset['metadata'],now,result_id=result['id'])
                            node=self.projects.store.registry.normalize_record('nodes',node,ProjectView(tx.snapshot()));tx.insert('nodes',node);state['nodes'].append(node)
                        tx.insert('adoptionRecords',{'id':identity(job['id'],'adoption/'+str(index)),'projectId':job['projectId'],'schemaVersion':1,
                            'createdAt':now,'nodeId':nid,'operationId':job['operationId'],'jobId':job['id'],'resultVersionId':result['id'],
                            'mode':'auto','outcome':'retained' if reasons else 'adopted','previousResultVersionId':previous,
                            'selectionRevisionBefore':selection,'selectionRevisionAfter':selection+int(not reasons),'reasons':reasons})
                        outputs.append({'outputIndex':index,'asset':ref,'resultVersionId':result['id'],'technicalCheck':{'status':'passed','synthetic':False}})
                cp=deepcopy(before['checkpoint']);cp.update(stage='outputs_registered',outputChecks=plan['checks']);cp.pop('recovery',None);cp.pop('registrationError',None)
                if status=='succeeded':cp['executionOutcome']='completed'
                after={**before,'revision':before['revision']+1,'updatedAt':now,'status':status,'phase':'completed' if status=='succeeded' else status,
                    'outputs':outputs,'checkpoint':cp,'finishedAt':now if status in {'succeeded','failed','cancelled'} else None,'progress':1 if status=='succeeded' else None,'dispatch':{'state':'ready','reason':None}}
                if status=='succeeded':after['error']=None
                elif status=='failed' and not after['error']:after['error']={'code':'OUTPUT_VALIDATION_FAILED','message':'动效产物未通过校验，未登记正式内容。'}
                tx.update('jobs',after,before['revision']);record_event(tx,before,after,'outputs_registered')
        return after
