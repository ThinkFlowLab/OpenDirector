"""Durable local-edit acceptance; never persists an unsubmitted edit session."""
from copy import deepcopy
from dataclasses import dataclass
from uuid import uuid4
from opendirector_contracts import ContractError
from ...kernel.commands import CommandDefinition,CommandResult,Rejection,COMMANDS
from ..projects.service import utc_now
from ..jobs.inputs import snapshot_fingerprint
from .operations import validate_operation,VERSION

@dataclass
class PreparedEdit:
    basis:dict
    content:object
    def close(self):self.content.close()

class MediaEdits:
    def __init__(self,projects,publication,coordinator,video_frames=None):
        self.projects,self.publication,self.coordinator=projects,publication,coordinator
        self.video_frames=video_frames

    def basis(self,state,p):
        if not self.coordinator.accepting:raise Rejection('HOST_STOPPING','宿主正在退出。')
        node=next((n for n in state['nodes'] if n['id']==p['nodeId']),None)
        if node is None:raise Rejection('NOT_FOUND','源节点已不存在。')
        if node['locked']:raise Rejection('NODE_LOCKED','节点已锁定。')
        if node['binding']['role'] not in ('material','generation'):raise Rejection('EDIT_SOURCE_KIND','当前节点没有可编辑的正式媒体。')
        if node['currentResultVersionId']!=p['sourceResultVersionId'] or node['selectionRevision']!=p['selectionRevision']:
            raise Rejection('EDIT_SOURCE_CHANGED','当前版本已变化，请重新进入编辑。')
        result=next(r for r in state['resultVersions'] if r['id']==p['sourceResultVersionId'])
        asset=next(a for a in state['assets'] if a['id']==result['asset']['assetId'])
        from ..assets.lifecycle import require_available
        require_available(state,asset['id'])
        changed=validate_operation(node['kind'],asset['metadata'],p['operation'])
        return {'node':node,'result':result,'asset':asset,'changed':changed}

    def prepare(self,command,_fingerprint):
        b=self.basis(self.projects.read(command['projectId']),command['payload'])
        content=self.publication.open_content(command['projectId'],b['asset']['id'])
        if content.fingerprint!=b['asset']['fingerprint']:
            content.close();raise Rejection('INPUT_CHANGED','来源文件已变化。')
        try:
            op=command['payload']['operation']
            b['operation']=self.video_frames.normalize(command['projectId'],b['asset']['id'],op) if self.video_frames and b['node']['kind']=='video' else deepcopy(op)
            validate_operation(b['node']['kind'],b['asset']['metadata'],b['operation'])
            return PreparedEdit(deepcopy(b),content)
        except BaseException:
            content.close();raise

    def accept(self,tx,command,prepared):
        b=self.basis(tx.snapshot(),command['payload']);old=prepared.basis
        if b['result']!=old['result'] or b['asset']!=old['asset']:raise Rejection('INPUT_CHANGED','准备期间来源内容已变化。')
        if not validate_operation(b['node']['kind'],b['asset']['metadata'],old['operation']):return CommandResult(location={'nodeId':b['node']['id'],'resultVersionId':b['result']['id'],'jobId':None})
        n=b['node'];now=utc_now();sid,jid=str(uuid4()),str(uuid4())
        # Batch extraction creates image nodes; trim/transform replace source content.
        writes_source=old['operation']['key']!='video.extract_frames'
        epoch=n['runEpoch']+int(writes_source)
        snapshot={'id':sid,'projectId':command['projectId'],'schemaVersion':1,'createdAt':now,'operationId':command['operationId'],
            'jobKind':'media_edit','targetNode':{'nodeId':n['id'],'kind':n['kind'],'title':n['title']},
            'configuration':{'type':'media_edit','operation':deepcopy(old['operation']),
                'sourceResultVersionId':b['result']['id'],'sourceRole':n['binding']['role'],'processorVersion':VERSION},
            'resolvedInputs':[{'referenceId':None,'role':'source','order':0,'subjectSlot':None,'asset':deepcopy(b['result']['asset']),
                'metadata':deepcopy(b['asset']['metadata']),'sourceTrace':{'nodeId':n['id'],'kind':n['kind'],'title':n['title'],
                    'revision':n['revision'],'resultVersionId':b['result']['id']}}],
            'inputFingerprint':'','fingerprintVersion':'input-v1',
            'adoptionGuard':{'selectionRevision':n['selectionRevision'],'runEpoch':epoch,'configurationVersions':[]}}
        snapshot['inputFingerprint']=snapshot_fingerprint(snapshot)
        job={'id':jid,'projectId':command['projectId'],'schemaVersion':1,'revision':1,'createdAt':now,'updatedAt':now,
            'operationId':command['operationId'],'targetNodeId':n['id'],'kind':'media_edit','executorKey':'local.media',
            'inputSnapshotId':sid,'status':'queued','phase':'queued','progress':None,'acceptedAt':now,'startedAt':None,'finishedAt':None,
            'submission':{'state':'not_submitted','remoteTaskId':None},'checkpoint':None,'error':None,
            'cancelRequested':False,'remoteCancellation':'not_requested','outputs':[]}
        tx.insert('inputSnapshots',snapshot);tx.insert('jobs',job)
        if writes_source:tx.update('nodes',{**n,'revision':n['revision']+1,'runEpoch':epoch,'updatedAt':now},n['revision'])
        return CommandResult(outcome='accepted',job_ids=(jid,),location={'nodeId':n['id'],'resultVersionId':None,'jobId':jid})

    def definitions(self):
        return [CommandDefinition('media.edit',COMMANDS+'MediaEditCommand',self.accept,
            lambda command,_tx:{('node',command['payload']['nodeId'])},prepare=self.prepare,release_prepared=lambda p:p.close(),
            transaction_guard=lambda _command:self.coordinator._lock,
            after_commit=lambda _command,receipt:self.coordinator.notify() if receipt['outcome']=='accepted' else None)]
