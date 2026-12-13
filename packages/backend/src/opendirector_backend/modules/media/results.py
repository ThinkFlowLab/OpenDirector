"""Local edits reuse the task publication channel and register a batch atomically."""
from copy import deepcopy
from uuid import UUID,uuid5
from opendirector_contracts import ContractError
from ..jobs.results import JobResults,identity
from ..jobs.events import record_event
from ..jobs.outputs import NAMESPACE
from ..jobs.rules import adoption_reasons
from ..projects.records import ProjectView
from ..projects.service import utc_now
from ..canvas.naming import NodeNames
from ..canvas.commands import absolute_group
from ..canvas.sizing import initial_size

def is_frames(snapshot):return snapshot['configuration'].get('operation',{}).get('key')=='video.extract_frames'
def frame_node_id(job_id,index):return identity(job_id,'frame-node/'+str(index))
def expected_outputs(snapshot):return len(snapshot['configuration']['operation']['positions']) if is_frames(snapshot) else 1

class MediaJobResults(JobResults):
    def __init__(self,*args,types,**kwargs):
        super().__init__(*args,**kwargs);self.types=types

    def _asset(self,job,snapshot,manifest,metadata):
        asset=super()._asset(job,snapshot,manifest,metadata)
        if job['kind']=='media_edit':asset['provenance']['sourceKind']='edited'
        return asset

    def _validate(self,plan,job,snapshot,manifests=None):
        if job['kind']!='media_edit':return super()._validate(plan,job,snapshot,manifests)
        if plan['projectId']!=job['projectId'] or plan['jobId']!=job['id'] or plan['inputSnapshotId']!=snapshot['id']:
            raise ContractError('INVALID_PUBLICATION','编辑产物身份不匹配。')
        checks={c['outputIndex']:c for c in plan['checks']};entries={e['output']['outputIndex']:e for e in plan['entries']}
        if set(checks)!=set(range(expected_outputs(snapshot))) or len(checks)!=len(plan['checks']) or len(entries)!=len(plan['entries']):
            raise ContractError('INVALID_PUBLICATION','编辑产物数量不匹配。')
        if set(entries)!={i for i,c in checks.items() if c['status']=='passed'}:raise ContractError('INVALID_PUBLICATION','编辑批次校验不完整。')
        if plan['executionOutcome']!=(job['checkpoint'] or {}).get('executionOutcome','interrupted'):raise ContractError('INVALID_PUBLICATION','编辑完成依据已变化。')
        for index,check in checks.items():
            if check['manifestId']!=str(uuid5(NAMESPACE,job['id']+'/'+str(index))):
                raise ContractError('INVALID_PUBLICATION','编辑产物校验身份不匹配。')
        kind='image' if is_frames(snapshot) else snapshot['targetNode']['kind']
        for index,entry in entries.items():
            output=entry['output'];self.outputs._identity(output,job)
            if (output['kind']!=kind or entry['asset']!=self._asset(job,snapshot,output,entry['asset']['metadata'])
                or entry['resultVersionId']!=identity(job['id'],'result/'+str(index))
                or checks[index]['manifestId']!=output['id'] or checks[index]['fingerprint']!=output['fingerprint']):
                raise ContractError('INVALID_PUBLICATION','编辑产物依据不匹配。')
        if manifests is not None:
            by_index={m['outputIndex']:m for m in manifests}
            if set(by_index)!=set(checks) or any(c['manifestId']!=by_index[i]['id'] or c['fingerprint']!=by_index[i]['fingerprint'] for i,c in checks.items()) or any(entry['output']!=by_index[i] for i,entry in entries.items()):
                raise ContractError('INVALID_PUBLICATION','编辑产物交接不匹配。')

    def _commit(self,context,plan):
        if context.snapshot['jobKind']!='media_edit':return super()._commit(context,plan)
        coordinator=context.coordinator
        with coordinator._lock:
            job=coordinator.registration_job(context)
            with self.projects.open(job['projectId']).transaction() as tx:
                before=tx.get('jobs',job['id']);state=tx.snapshot();snapshot=context.snapshot;self._validate(plan,before,snapshot)
                source=next((n for n in state['nodes'] if n['id']==before['targetNodeId']),None)
                status=self._status(before,plan);now=utc_now();outputs=deepcopy(before['outputs']);existing={o['outputIndex'] for o in outputs}
                reasons=adoption_reasons(snapshot,source,configuration_versions=[],input_fingerprint=snapshot['inputFingerprint'])
                if source and source['currentResultVersionId']!=snapshot['configuration']['sourceResultVersionId']:reasons.append('SELECTION_CHANGED')
                if status!='succeeded':reasons.append('TASK_'+status.upper())
                names=NodeNames(state['nodes']);profile=self.types.get('image');occupied=[]
                groups={g['id']:g for g in state['groups']}
                for n in state['nodes']:
                    gx,gy=absolute_group(groups,n['presentation']['groupId'])
                    occupied.append((gx+n['presentation']['x'],gy+n['presentation']['y'],n['presentation']['width'],n['presentation']['height']))
                gx,gy=absolute_group(groups,source['presentation']['groupId']) if source else (0,0)
                origin=source['presentation'] if source else {'x':0,'y':0,'width':300,'height':300}
                x,y=gx+origin['x']+origin['width']+80,gy+origin['y']
                for entry in sorted(plan['entries'],key=lambda e:e['output']['outputIndex']):
                    index=entry['output']['outputIndex']
                    if index in existing:continue
                    asset=entry['asset'];ref={'assetId':asset['id'],'kind':asset['kind'],'fingerprint':asset['fingerprint']}
                    tx.insert('assets',asset)
                    frames=is_frames(snapshot);nid=frame_node_id(before['id'],index) if frames else before['targetNodeId']
                    sequence=1 if frames else max((r['sequence'] for r in tx.snapshot()['resultVersions'] if r['nodeId']==nid),default=0)+1
                    result={'id':entry['resultVersionId'],'projectId':before['projectId'],'schemaVersion':1,'createdAt':now,
                        'nodeId':nid,'sequence':sequence,'kind':'edited','asset':ref,'operationId':before['operationId'],
                        'jobId':before['id'],'inputSnapshotId':snapshot['id'],'outputIndex':index,
                        'sourceResultVersionId':snapshot['configuration']['sourceResultVersionId']}
                    tx.insert('resultVersions',result)
                    if frames:
                        role=snapshot['configuration']['sourceRole'];spec_id=identity(before['id'],'spec/'+str(index)) if role=='generation' else None
                        if spec_id:
                            tx.insert('generationSpecs',{'id':spec_id,'projectId':before['projectId'],'schemaVersion':1,'revision':1,
                                'createdAt':now,'updatedAt':now,'ownerNodeId':nid,'kind':'image','promptParts':[],
                                'modelBinding':None,'parameterSchemaKey':None,'parameters':{}})
                        node={'id':nid,'projectId':before['projectId'],'schemaVersion':2,'revision':1,'createdAt':now,'updatedAt':now,
                            'kind':'image','title':names.take(profile),'presentation':{'x':x,'y':y,**initial_size(profile),
                                'initialSize':initial_size(profile),'zIndex':0,'groupId':None,'visible':True},
                            'locked':False,'binding':{'role':role,'generationSpecId':spec_id},'currentResultVersionId':result['id'],
                            'selectionRevision':1,'runEpoch':0}
                        node=self.projects.store.registry.normalize_record('nodes',node,ProjectView(tx.snapshot()))
                        w,h=node['presentation']['width'],node['presentation']['height']
                        while any(x<ox+ow+40 and x+w+40>ox and y<oy+oh+40 and y+h+40>oy for ox,oy,ow,oh in occupied):
                            y=max(oy+oh+60 for ox,oy,ow,oh in occupied if x<ox+ow+40 and x+w+40>ox and y<oy+oh+40 and y+h+40>oy)
                        node['presentation']['y']=y;occupied.append((x,y,w,h));y+=h+60
                        tx.insert('nodes',node);why=[]
                        selection,previous=0,None
                    else:
                        why=list(reasons);selection=source['selectionRevision'] if source else snapshot['adoptionGuard']['selectionRevision']
                        previous=source['currentResultVersionId'] if source else None
                        if not why:
                            changed={**source,'revision':source['revision']+1,'updatedAt':now,'currentResultVersionId':result['id'],'selectionRevision':selection+1}
                            changed=self.projects.store.registry.normalize_record('nodes',changed,ProjectView(tx.snapshot()))
                            tx.update('nodes',changed,source['revision'])
                    tx.insert('adoptionRecords',{'id':identity(before['id'],'adoption/'+str(index)),'projectId':before['projectId'],
                        'schemaVersion':1,'createdAt':now,'nodeId':nid,'operationId':before['operationId'],'jobId':before['id'],
                        'resultVersionId':result['id'],'mode':'auto','outcome':'retained' if why else 'adopted',
                        'previousResultVersionId':previous,'selectionRevisionBefore':selection,'selectionRevisionAfter':selection+int(not why),'reasons':why})
                    outputs.append({'outputIndex':index,'asset':ref,'resultVersionId':result['id'],'technicalCheck':{'status':'passed','synthetic':False}})
                cp=deepcopy(before['checkpoint']);cp.update(stage='outputs_registered',outputChecks=plan['checks']);cp.pop('recovery',None);cp.pop('registrationError',None)
                after={**before,'revision':before['revision']+1,'updatedAt':now,'status':status,'phase':'completed' if status=='succeeded' else status,
                    'outputs':outputs,'checkpoint':cp,'finishedAt':now,'progress':1 if status=='succeeded' else None,
                    'dispatch':{'state':'ready','reason':None}}
                if status=='succeeded':after['error']=None
                elif status=='failed' and not after['error']:after['error']={'code':'OUTPUT_VALIDATION_FAILED','message':'编辑产物未全部通过校验，本批次未登记。'}
                tx.update('jobs',after,before['revision']);record_event(tx,before,after,'outputs_registered')
        return after

    def _cleanup(self,job,plan):
        super()._cleanup(job,plan)
        if job['kind'] in {'media_edit','timeline_render'} and job['status'] in {'succeeded','failed','cancelled'}:
            import shutil
            directory=self.projects.store.directory(job['projectId'])/'staging'/'local-media'/job['id']
            if directory.is_dir() and not directory.is_symlink():shutil.rmtree(directory)

    def cleanup_terminal(self,job):
        if job['kind'] not in {'media_edit','timeline_render'} or job['status'] not in {'cancelled','failed'} or job['outputs']:return
        import shutil
        for manifest in self.outputs.recover(job):
            directory=self.outputs.directory(job['projectId'])
            for suffix in ('.content','.json','.plan.json'):self.files.remove(directory/(manifest['id']+suffix))
        directory=self.projects.store.directory(job['projectId'])/'staging'/'local-media'/job['id']
        if directory.is_dir() and not directory.is_symlink():shutil.rmtree(directory)

    def cleanup_committed(self,pid):
        super().cleanup_committed(pid)
        for job in self.projects.read(pid)['jobs']:self.cleanup_terminal(job)
