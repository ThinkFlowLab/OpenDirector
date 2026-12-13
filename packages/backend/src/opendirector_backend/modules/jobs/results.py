"""Verified task outputs, atomic history registration and guarded automatic adoption."""
import codecs
from copy import deepcopy
from uuid import UUID,uuid5

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from ..assets.lifecycle import deletion_map,require_available
from ..assets.publication import encoded
from ..canvas.references import incoming,owned_spec
from ..projects.records import ProjectView
from ..projects.service import utc_now
from .events import record_event
from .inputs import snapshot_fingerprint
from .rules import adoption_reasons,unsettled_remote,TERMINAL
from .outputs import NAMESPACE

SCHEMA='urn:opendirector:contracts:v1:jobs#/$defs/PublicationManifest'
SUFFIX={'text/plain':'.txt','image/png':'.png','image/jpeg':'.jpg','image/webp':'.webp',
        'video/mp4':'.mp4','video/webm':'.webm','audio/wav':'.wav','audio/mpeg':'.mp3',
        'audio/ogg':'.ogg','audio/flac':'.flac'}


def identity(job_id,part):return str(uuid5(UUID(job_id),part))


class JobResults:
    def __init__(self,projects,publication,outputs,*,resolve_model,timeline_basis=None):
        self.projects,self.publication,self.outputs=projects,publication,outputs
        self.files,self.catalog=publication.files,projects.store.registry.catalog
        self.resolve_model=resolve_model
        self.timeline_basis=timeline_basis
        self.freeze_basis=None
        publication.pending_hooks.append(self.pending_ids)

    def directory(self,pid):
        root=self.projects.store.directory(pid)
        self.files.check_directory(root)
        self.files.directory(root/'staging')
        self.files.directory(root/'staging'/'job-publications')
        return root/'staging'/'job-publications'

    def _read(self,path):
        with self.files.read(path) as handle:raw=handle.read(16*1024**2+1)
        if len(raw)>16*1024**2:raise ContractError('INVALID_PUBLICATION','Task publication plan is oversized')
        return self.catalog.validate(SCHEMA,loads(raw))

    def _body(self,pid,manifest):return self.outputs.directory(pid)/(manifest['id']+'.content')

    def _facts(self,pid,manifest):
        path=self._body(pid,manifest)
        self.outputs._verify(path,manifest)
        facts=self.publication.probe.describe(path,manifest['kind'],manifest['sizeBytes'],browser_only=True)
        if manifest['kind']=='text':
            decoder=codecs.getincrementaldecoder('utf-8-sig')('strict');nonempty=False
            with self.files.read(path) as handle:
                while block:=handle.read(1024*1024):nonempty=bool(decoder.decode(block).strip()) or nonempty
                nonempty=bool(decoder.decode(b'',final=True).strip()) or nonempty
            if not nonempty:raise ContractError('INVALID_MEDIA','Generated text is empty')
        self.outputs._verify(path,manifest)
        return facts

    def _asset(self,job,snapshot,manifest,metadata):
        aid=identity(job['id'],'asset/'+str(manifest['outputIndex']))
        target=snapshot['targetNode'];now=manifest['createdAt']
        sources={row['asset']['assetId']:deepcopy(row['asset']) for row in snapshot['resolvedInputs']}
        return {'id':aid,'projectId':job['projectId'],'schemaVersion':1,'revision':1,'createdAt':now,'updatedAt':now,
            'kind':manifest['kind'],'name':target['title']+SUFFIX.get(metadata['mimeType'],''),
            'fingerprint':manifest['fingerprint'],'metadata':metadata,'storageKey':'assets/'+aid,
            'provenance':{'sourceKind':'rendered' if job['kind']=='timeline_render' else 'generated','originNode':{'nodeId':target['nodeId'],
                'kind':target['kind'],'titleAtCreation':target['title']},'operationId':job['operationId'],
                'jobId':job['id'],'inputSnapshotId':snapshot['id'],'sourceAssets':list(sources.values())}}

    def _validate(self,plan,job,snapshot,manifests=None):
        if (plan['projectId']!=job['projectId'] or plan['jobId']!=job['id'] or plan['inputSnapshotId']!=snapshot['id']
                or plan['executionOutcome']!=(job['checkpoint'] or {}).get('executionOutcome','interrupted')):
            raise ContractError('INVALID_PUBLICATION','Task publication identity or completion evidence differs')
        checks={c['outputIndex']:c for c in plan['checks']}
        entries={e['output']['outputIndex']:e for e in plan['entries']}
        if (len(checks)!=len(plan['checks']) or len(entries)!=len(plan['entries'])
                or set(entries)!={i for i,c in checks.items() if c['status']=='passed'}):
            raise ContractError('INVALID_PUBLICATION','Task output checks or slots differ')
        for index,check in checks.items():
            if check['manifestId']!=str(uuid5(NAMESPACE,job['id']+'/'+str(index))):
                raise ContractError('INVALID_PUBLICATION','Task output check identity differs')
        for index,entry in entries.items():
            output=entry['output'];check=checks[index]
            self.outputs._identity(output,job)
            if (entry['asset']!=self._asset(job,snapshot,output,entry['asset']['metadata'])
                    or entry['resultVersionId']!=identity(job['id'],'result/'+str(index))
                    or entry['asset']['kind']!=('video' if snapshot['jobKind']=='timeline_render' else snapshot['targetNode']['kind'])
                    or check['manifestId']!=output['id'] or check['fingerprint']!=output['fingerprint']):
                raise ContractError('INVALID_PUBLICATION','Task output asset or result identity differs')
        if manifests is not None:
            expected={m['outputIndex']:m for m in manifests}
            if set(expected)!=set(checks):raise ContractError('INVALID_PUBLICATION','Task output set changed')
            for index,manifest in expected.items():
                check=checks[index]
                if (check['manifestId']!=manifest['id'] or check['fingerprint']!=manifest['fingerprint']
                        or (index in entries and entries[index]['output']!=manifest)):
                    raise ContractError('INVALID_PUBLICATION','Task handoff differs from its publication plan')

    def _prepare(self,context,job,snapshot,manifests):
        if job['kind'] not in {'generation','media_edit','timeline_render','motion_render'}:raise ContractError('JOB_KIND_UNSUPPORTED','Task output adapter is not installed')
        path=self.directory(job['projectId'])/(job['id']+'.json')
        if path.exists():plan=self._read(path);self._validate(plan,job,snapshot,manifests)
        else:
            checks=[];entries=[]
            for manifest in manifests:
                context.coordinator.registration_job(context)
                check={'manifestId':manifest['id'],'outputIndex':manifest['outputIndex'],
                       'fingerprint':manifest['fingerprint'],'status':'passed','error':None}
                try:
                    metadata=self._facts(job['projectId'],manifest)
                    asset=self._asset(job,snapshot,manifest,metadata)
                    self.catalog.validate('urn:opendirector:contracts:v1:project#/$defs/Asset',asset)
                    entries.append({'output':deepcopy(manifest),'asset':asset,
                                    'resultVersionId':identity(job['id'],'result/'+str(manifest['outputIndex']))})
                except ContractError as error:
                    # Tool failure or integrity uncertainty is recoverable, not a rejected output.
                    if error.code not in {'INVALID_MEDIA','UNSUPPORTED_MEDIA_CODEC'}:raise
                    check.update(status='failed',error={'code':error.code,'message':'任务产物未通过内容验证。'})
                checks.append(check)
            if (job['kind'] in {'media_edit','motion_render'} or job.get('delivery')) and (any(c['status']=='failed' for c in checks) or job['cancelRequested']
                or job['kind'] in {'motion_render','timeline_render'} and job['checkpoint'].get('executionOutcome')=='failed'):
                entries=[]
                for check in checks:check.update(status='failed',error={'code':'OUTPUT_VALIDATION_FAILED','message':'编辑批次未全部通过校验。'})
            plan={'schemaVersion':1,'projectId':job['projectId'],'jobId':job['id'],
                  'inputSnapshotId':snapshot['id'],'executionOutcome':job['checkpoint'].get('executionOutcome','interrupted'),
                  'entries':entries,'checks':checks}
            self.catalog.validate(SCHEMA,plan);self._validate(plan,job,snapshot,manifests)
            raw=encoded(plan)
            if len(raw)>16*1024**2:raise ContractError('INVALID_PUBLICATION','Task publication plan is oversized')
            with context.coordinator._lock:
                context.coordinator.registration_job(context)
                self.files.write_once(path,raw)
        registered={o['outputIndex']:o for o in job['outputs']}
        for entry in plan['entries']:
            if entry['output']['outputIndex'] in registered:continue
            context.coordinator.registration_job(context)
            if self._facts(job['projectId'],entry['output'])!=entry['asset']['metadata']:
                raise ContractError('INVALID_PUBLICATION','Task output media facts changed')
            # Serialize final file publication against host shutdown and stale contexts.
            with context.coordinator._lock:
                context.coordinator.registration_job(context)
                self.publication.publish_verified_file(job['projectId'],self._body(job['projectId'],entry['output']),entry['asset'])
        return plan

    def _current_basis(self,state,snapshot,node):
        if snapshot['jobKind']=='timeline_render':
            try:
                if self.timeline_basis is None:return [],None
                _n,config,inputs,versions=self.timeline_basis(state,node['id'])
                return versions,snapshot_fingerprint({'configuration':config,'resolvedInputs':inputs})
            except ContractError:return [],None
        spec=owned_spec(state,node)
        refs=incoming(state,spec)
        versions=([{'objectType':'generation_spec','id':spec['id'],'revision':spec['revision']}] if spec else [])
        versions += [{'objectType':'reference','id':r['id'],'revision':r['revision']} for r in refs]
        if node['kind']=='motion':
            doc=next(d for d in state['editorDocuments'] if d['id']==node['binding']['documentId'])
            versions.append({'objectType':'editor_document','id':doc['id'],'revision':doc['revision']})
        try:
            if spec is None:raise ContractError('CONFIGURATION_CHANGED','Generation configuration is missing')
            profile=self.resolve_model(node['kind'],spec)
            nodes={n['id']:n for n in state['nodes']};results={r['id']:r for r in state['resultVersions']}
            resolved=[]
            for ref in refs:
                source=nodes.get(ref['sourceNodeId'])
                result=results.get(snapshot['configuration'].get('inputResults',{}).get(ref['id'],source['currentResultVersionId'])) if source else None
                if result is None:raise ContractError('INPUTS_CHANGED','Current input has no result')
                require_available(state,result['asset']['assetId'])
                asset=next(a for a in state['assets'] if a['id']==result['asset']['assetId'])
                resolved.append({'referenceId':ref['id'],'role':ref['role'],'order':ref['order'],
                    'subjectSlot':None,'asset':result['asset'],'metadata':asset['metadata'],
                    'sourceTrace':{'nodeId':source['id'],'kind':source['kind'],'title':source['title'],
                                   'revision':source['revision'],'resultVersionId':result['id']}})
            basis={'node':node,'spec':spec,'inputs':resolved,'configurationVersions':versions}
            basis['acceptedLibraryInputs']=[row for row in snapshot['resolvedInputs'] if 'library' in row['sourceTrace']]
            if self.freeze_basis:self.freeze_basis(state,basis)
            current={'configuration':{'type':'generation','spec':spec,'model':profile.model},'resolvedInputs':resolved}
            if 'motionGeneration' in basis:current['configuration']['motionGeneration']=basis['motionGeneration']
            origin=snapshot['configuration'].get('motionGeneration',{}).get('recovery')
            if origin is not None and 'motionGeneration' in current['configuration']:
                # Immutable repair provenance is not a mutable generation setting.
                # All current content/model/resource facts above are still checked.
                current['configuration']['motionGeneration']['recovery']=deepcopy(origin)
            return versions,snapshot_fingerprint(current)
        except ContractError:
            return versions,None  # No current execution basis is safer than assuming equivalence.

    def _status(self,job,plan):
        outcome=plan['executionOutcome']
        if unsettled_remote(job):return 'interrupted'
        if job['cancelRequested']:
            if job['submission']['state']=='not_submitted' or job['remoteCancellation']=='confirmed':return 'cancelled'
            return 'interrupted'
        if outcome=='completed':
            checks=[*(job['checkpoint'] or {}).get('outputChecks',[]),*plan['checks']]
            return 'succeeded' if (plan['entries'] or job['outputs']) and all(c['status']=='passed' for c in checks) else 'failed'
        if outcome=='failed':return 'failed'
        return 'interrupted'

    def _commit(self,context,plan,*,adopt=None):
        coordinator=context.coordinator
        with coordinator._lock:
            job=coordinator.registration_job(context)
            with self.projects.open(job['projectId']).transaction() as tx:
                before=tx.get('jobs',job['id']);state=tx.snapshot()
                if before['revision']!=job['revision']:raise ContractError('REVISION_CONFLICT','Task changed before output registration')
                snapshot=next(s for s in state['inputSnapshots'] if s['id']==before['inputSnapshotId'])
                self._validate(plan,before,snapshot)
                node=next((n for n in state['nodes'] if n['id']==before['targetNodeId']),None)
                status=self._status(before,plan)
                versions,semantic=self._current_basis(state,snapshot,node) if node else ([],None)
                reasons=adoption_reasons(snapshot,node,configuration_versions=versions,input_fingerprint=semantic)
                if status!='succeeded':reasons.append('TASK_'+status.upper())
                registered={o['outputIndex']:o for o in before['outputs']}
                sequence=max((r['sequence'] for r in state['resultVersions'] if r['nodeId']==before['targetNodeId']),default=0)
                outputs=deepcopy(before['outputs']);new=[];now=utc_now()
                for entry in sorted(plan['entries'],key=lambda e:e['output']['outputIndex']):
                    index=entry['output']['outputIndex'];asset=entry['asset']
                    ref={'assetId':asset['id'],'kind':asset['kind'],'fingerprint':asset['fingerprint']}
                    output={'outputIndex':index,'asset':ref,'resultVersionId':entry['resultVersionId'],
                            'technicalCheck':{'status':'passed','synthetic':False}}
                    if index in registered:
                        if registered[index]!=output:raise ContractError('OUTPUT_SLOT_CONFLICT','Registered output differs')
                        continue
                    tx.insert('assets',asset);sequence+=1
                    result={'id':entry['resultVersionId'],'projectId':before['projectId'],'schemaVersion':1,
                        'createdAt':entry['output']['createdAt'],'nodeId':before['targetNodeId'],'sequence':sequence,
                        'kind':'rendered' if before['kind']=='timeline_render' else 'generated','asset':ref,'operationId':before['operationId'],'jobId':before['id'],
                        'inputSnapshotId':snapshot['id'],'outputIndex':index,'sourceResultVersionId':None}
                    tx.insert('resultVersions',result);outputs.append(output);new.append(result)
                    if before['kind']=='timeline_render' and status=='succeeded':
                        from .render_products import reference_video
                        reference_video(tx,self.projects,before,snapshot,result)
                changed=deepcopy(node) if node else None
                if changed and new and changed['binding']['role']=='empty':
                    changed['binding']={**changed['binding'],'role':'generation'}
                # One immutable automatic decision per candidate; replay never re-adopts.
                chosen=min((o['outputIndex'] for o in outputs),default=None)
                for result in new:
                    why=list(reasons)
                    if not why and result['outputIndex']!=chosen:why=['OTHER_CANDIDATE_SELECTED']
                    selection=node['selectionRevision'] if node else snapshot['adoptionGuard']['selectionRevision']
                    previous=node['currentResultVersionId'] if node else None
                    adopted=not why
                    tx.insert('adoptionRecords',{'id':identity(before['id'],'adoption/'+str(result['outputIndex'])),
                        'projectId':before['projectId'],'schemaVersion':1,'createdAt':now,'nodeId':before['targetNodeId'],
                        'operationId':before['operationId'],'jobId':before['id'],'resultVersionId':result['id'],
                        'mode':'auto','outcome':'adopted' if adopted else 'retained','previousResultVersionId':previous,
                        'selectionRevisionBefore':selection,'selectionRevisionAfter':selection+int(adopted),'reasons':why})
                    if adopted:
                        changed.update(currentResultVersionId=result['id'],selectionRevision=selection+1)
                        if adopt:adopt(tx,changed,result)
                if changed is not None and changed!=node:
                    changed.update(revision=node['revision']+1,updatedAt=now)
                    changed=self.projects.store.registry.normalize_record('nodes',changed,ProjectView(tx.snapshot()))
                    tx.update('nodes',changed,node['revision'])
                after=deepcopy(before);checkpoint=deepcopy(before['checkpoint'])
                checked={c['outputIndex']:c for c in checkpoint.get('outputChecks',[])}
                for check in plan['checks']:
                    if check['outputIndex'] in checked and checked[check['outputIndex']]!=check:
                        raise ContractError('OUTPUT_SLOT_CONFLICT','Output check cannot be replaced')
                    checked[check['outputIndex']]=deepcopy(check)
                checkpoint['outputChecks']=[checked[i] for i in sorted(checked)]
                checkpoint['stage']='awaiting_reconciliation' if unsettled_remote(before) else 'outputs_registered'
                checkpoint.pop('registrationError',None)
                if not unsettled_remote(before):checkpoint.pop('recovery',None)
                after.update(outputs=outputs,status=status,checkpoint=checkpoint,revision=before['revision']+1,updatedAt=now,
                             phase='completed' if status=='succeeded' else status if status in TERMINAL else checkpoint['stage'])
                if status in TERMINAL:after['finishedAt']=now
                if status=='succeeded':after.update(progress=1,error=None)
                elif status=='failed' and before['error'] is None:
                    after['error']={'code':'OUTPUT_VALIDATION_FAILED','message':'任务产物未全部通过验证，有效结果已保留。'}
                after['dispatch']=({'state':'ready','reason':None} if status in TERMINAL
                                   else {'state':'held','reason':'resume_required'})
                tx.update('jobs',after,before['revision'])
                record_event(tx,before,after,'outputs_registered')
        return after

    def _committed(self,job,plan):
        return (all(c in (job['checkpoint'] or {}).get('outputChecks',[]) for c in plan['checks'])
                and all(any(o['outputIndex']==e['output']['outputIndex'] and o['resultVersionId']==e['resultVersionId']
                    and o['asset']['assetId']==e['asset']['id'] for o in job['outputs']) for e in plan['entries']))

    def _cleanup(self,job,plan):
        if unsettled_remote(job) or not self._committed(job,plan):return
        state=self.projects.read(job['projectId']);saved={a['id']:a for a in state['assets']}
        deleted=deletion_map(state)
        for entry in plan['entries']:
            asset=saved.get(entry['asset']['id'])
            fixed=['id','projectId','createdAt',*self.projects.store.registry.definition('assets')['immutableFields']]
            if asset is None or any(asset[key]!=entry['asset'][key] for key in fixed):
                raise ContractError('INVALID_PUBLICATION','Registered task asset differs')
            if asset['id'] not in deleted:
                handle,_=self.publication._verify(self.projects.store.directory(job['projectId'])/'assets'/asset['id'],
                                                 asset['fingerprint'],asset['metadata']['sizeBytes'])
                handle.close()
        directory=self.outputs.directory(job['projectId'])
        for check in plan['checks']:
            self.files.remove(directory/(check['manifestId']+'.content'))
            self.files.remove(directory/(check['manifestId']+'.json'))
            self.files.remove(directory/(check['manifestId']+'.plan.json'))
        self.files.remove(self.directory(job['projectId'])/(job['id']+'.json'))

    def __call__(self,context,manifests):
        job=context.coordinator.registration_job(context)
        if not manifests:raise ContractError('OUTPUT_MISSING','No handoff outputs to register')
        plan=self._prepare(context,job,context.snapshot,manifests)
        saved=self._commit(context,plan)
        self._cleanup(saved,plan)

    def pending_ids(self,pid):
        result=set()
        for path in self.directory(pid).glob('*.json'):
            plan=self._read(path)
            if plan['projectId']!=pid or path.stem!=plan['jobId']:raise ContractError('INVALID_PUBLICATION','Publication plan path differs')
            result.update(e['asset']['id'] for e in plan['entries'])
        return result

    def cleanup_committed(self,pid):
        state=self.projects.read(pid);jobs={j['id']:j for j in state['jobs']};snapshots={s['id']:s for s in state['inputSnapshots']}
        for path in self.directory(pid).glob('*.json'):
            plan=self._read(path);job=jobs.get(plan['jobId'])
            if job is None or path.stem!=job['id']:raise ContractError('INVALID_PUBLICATION','Publication task is missing')
            self._validate(plan,job,snapshots[job['inputSnapshotId']])
            if self._committed(job,plan):self._cleanup(job,plan)
