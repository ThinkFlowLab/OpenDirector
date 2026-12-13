"""Frozen timeline render admission using the common durable task channel."""
from contextlib import ExitStack
from copy import deepcopy
from uuid import uuid4
from opendirector_contracts import ContractError
from ...kernel.commands import COMMANDS,CommandDefinition,CommandResult,Rejection
from ..projects.service import utc_now
from ..assets.lifecycle import require_available
from ..jobs.inputs import snapshot_fingerprint
from .service import owned,entries
from .plan import compile_plan,VERSION
from ..motion.program import VERSION as MOTION_VERSION


def frozen(state,node_id,*,motion_font=None,delivery='video_node'):
    node,doc,sub=owned(state,node_id)
    if node['locked']:raise Rejection('NODE_LOCKED','时间线已锁定。')
    assets={a['id']:a for a in state['assets']};nodes={n['id']:n for n in state['nodes']}
    plan=compile_plan(doc,sub,assets)
    if plan['issues']:raise Rejection(plan['issues'][0]['code'],plan['issues'][0]['message'])
    if not plan['duration']:raise Rejection('TIMELINE_EMPTY','时间线为空，无法导出。')
    if any(m['width']*m['height']>8294400 for m in plan['motion']):
        raise Rejection('MOTION_OUTPUT_TOO_LARGE','分镜原画幅超过宿主供帧像素预算。')
    resolved=[]
    for clip,_,kind,start in entries(doc['data'],sub['data']):
        if 'asset' not in clip:continue
        asset=assets[clip['asset']['assetId']];require_available(state,asset['id']);source=clip.get('source');source_node=nodes.get(source['nodeId']) if source else None
        resolved.append({'referenceId':None,'role':kind,'order':len(resolved),'subjectSlot':None,'asset':deepcopy(clip['asset']),
            'metadata':deepcopy(asset['metadata']),'sourceTrace':{'nodeId':source['nodeId'] if source else node_id,
            'kind':source['kind'] if source else node['kind'],'title':source['title'] if source else node['title'],
            'revision':source_node['revision'] if source_node else 1,'resultVersionId':source['resultVersionId'] if source else None}})
    dependencies={ref['assetId']:ref for row in resolved if row['asset']['kind']=='motion' for ref in row['metadata']['dependencies']}
    for ref in dependencies.values():
        require_available(state,ref['assetId']);asset=assets[ref['assetId']]
        if asset['fingerprint']!=ref['fingerprint'] or asset['kind']!=ref['kind']:raise Rejection('INPUT_CHANGED','动效依赖身份已变化。')
        resolved.append({'referenceId':None,'role':'motion.resource','order':len(resolved),'subjectSlot':None,
            'asset':deepcopy(ref),'metadata':deepcopy(asset['metadata']),
            'sourceTrace':{'nodeId':node_id,'kind':'timeline','title':node['title'],'revision':node['revision'],'resultVersionId':None}})
    if plan['motion'] and motion_font is None:raise Rejection('MOTION_FONT_MISSING','动效绘制字体不可用。')
    config={'type':'timeline_render','delivery':delivery,'document':deepcopy(doc),'subtitles':[deepcopy(sub)],
            'fonts':sorted({c['fontFingerprint'] for c in plan['subtitles']}),'compilerVersion':VERSION,
            'motionRendererVersion':MOTION_VERSION,'motionFontFingerprint':motion_font.fingerprint() if plan['motion'] else None}
    versions=[{'objectType':'editor_document','id':d['id'],'revision':d['revision']} for d in [doc,sub]]
    return node,config,resolved,versions


class TimelineRenders:
    def __init__(self,projects,publication,coordinator,motion_frames):
        self.projects,self.publication,self.coordinator,self.motion_frames=projects,publication,coordinator,motion_frames
    def basis(self,state,node_id):
        """One semantic basis for admission, result comparison and reuse queries."""
        return frozen(state,node_id,motion_font=self.motion_frames.font)
    def frozen(self,state,node_id,delivery='video_node'):
        result=frozen(state,node_id,motion_font=self.motion_frames.font,delivery=delivery)
        if result[1]['document']['data']['motionTrack']['clips'] and not self.motion_frames.available():
            raise Rejection('MOTION_RENDERER_UNAVAILABLE','当前宿主动效供帧器尚未就绪。')
        return result
    def matching_outputs(self,state,node_id):
        """Verified registered outputs for exactly the current semantic inputs.

        Read-only evidence, not automatic adoption or a render prohibition.
        """
        try:
            node,config,inputs,_versions=self.basis(state,node_id)
        except ContractError:
            return []
        wanted=snapshot_fingerprint({'configuration':config,'resolvedInputs':inputs})
        snapshots={s['id']:s for s in state['inputSnapshots']}
        versions={v['id']:v for v in state['resultVersions']}
        assets={a['id']:a for a in state['assets']}
        adoptions={a['resultVersionId']:a for a in state['adoptionRecords']}
        result=[]
        for job in sorted(state['jobs'],key=lambda j:(j['acceptedAt'],j['id']),reverse=True):
            fixed=snapshots.get(job['inputSnapshotId'])
            if job['kind']!='timeline_render' or job['targetNodeId']!=node_id or job['status']!='succeeded' or not fixed or fixed['inputFingerprint']!=wanted:
                continue
            for output in job['outputs']:
                version=versions.get(output['resultVersionId']);asset=assets.get(output['asset']['assetId'])
                if not version or version['nodeId']!=node_id or not asset or asset['fingerprint']!=output['asset']['fingerprint']:
                    continue
                try:require_available(state,asset['id'])
                except ContractError:continue
                adoption=adoptions.get(version['id'])
                result.append(dict(jobId=job['id'],resultVersionId=version['id'],assetId=asset['id'],
                    currentlyAdopted=node['currentResultVersionId']==version['id'],
                    reasons=deepcopy(adoption['reasons'] if adoption else [])))
                if len(result)==8:return result
        return result
    def versions(self,command,tx):
        node,doc,sub=owned(tx.snapshot(),command['payload']['nodeId'])
        return {('node',node['id']),('editor_document',doc['id']),('editor_document',sub['id'])}
    def prepare(self,command,_fingerprint):
        if not self.coordinator.accepting:raise Rejection('HOST_STOPPING','宿主正在退出。')
        state=self.projects.read(command['projectId']);node,config,inputs,versions=self.frozen(state,command['payload']['nodeId'],command['payload']['delivery']);resources=ExitStack()
        try:
            seen=set()
            for row in inputs:
                aid=row['asset']['assetId']
                if aid in seen:continue
                seen.add(aid);content=self.publication.open_content(command['projectId'],aid);resources.callback(content.close)
                if content.fingerprint!=row['asset']['fingerprint']:raise Rejection('INPUT_CHANGED','固定素材文件已变化。')
            return {'fingerprint':snapshot_fingerprint({'configuration':config,'resolvedInputs':inputs}),'resources':resources}
        except BaseException:resources.close();raise
    def accept(self,tx,command,prepared):
        if not self.coordinator.accepting:raise Rejection('HOST_STOPPING','宿主正在退出。')
        n,config,inputs,versions=self.frozen(tx.snapshot(),command['payload']['nodeId'],command['payload']['delivery'])
        fingerprint=snapshot_fingerprint({'configuration':config,'resolvedInputs':inputs})
        if fingerprint!=prepared['fingerprint']:raise Rejection('INPUT_CHANGED','准备期间编排或素材已变化。')
        now=utc_now();sid,jid=str(uuid4()),str(uuid4())
        # Only a formal export appends timeline history; a download is a reader.
        writes_source=config['delivery']!='download'
        epoch=n['runEpoch']+int(writes_source)
        snapshot={'id':sid,'projectId':command['projectId'],'schemaVersion':1,'createdAt':now,'operationId':command['operationId'],
            'jobKind':'timeline_render','targetNode':{'nodeId':n['id'],'kind':n['kind'],'title':n['title']},
            'configuration':config,'resolvedInputs':inputs,'inputFingerprint':fingerprint,'fingerprintVersion':'input-v1',
            'adoptionGuard':{'selectionRevision':n['selectionRevision'],'runEpoch':epoch,'configurationVersions':versions}}
        job={'id':jid,'projectId':command['projectId'],'schemaVersion':1,'revision':1,'createdAt':now,'updatedAt':now,
            'operationId':command['operationId'],'targetNodeId':n['id'],'kind':'timeline_render','executorKey':'local.timeline',
            'inputSnapshotId':sid,'status':'queued','phase':'queued','progress':None,'acceptedAt':now,'startedAt':None,'finishedAt':None,
            'submission':{'state':'not_submitted','remoteTaskId':None},'checkpoint':None,'error':None,
            'cancelRequested':False,'remoteCancellation':'not_requested','outputs':[]}
        from ..jobs.render_products import output_node,video_node_id
        if config['delivery']=='download':job['delivery']={'target':'download','file':None}
        else:job['outputNodeId']=video_node_id(jid,'timeline_render')
        tx.insert('inputSnapshots',snapshot);tx.insert('jobs',job)
        if job.get('outputNodeId'):
            tx.insert('nodes',output_node(tx.snapshot(),self.publication.nodes,'video',job['outputNodeId'],n['id'],config['document']['data']['output'],now))
        if writes_source:tx.update('nodes',{**n,'revision':n['revision']+1,'updatedAt':now,'runEpoch':epoch},n['revision'])
        return CommandResult(outcome='accepted',job_ids=(jid,),location={'nodeId':n['id'],'resultVersionId':None,'jobId':jid})
    def definitions(self):
        return [CommandDefinition('timeline.render',COMMANDS+'TimelineRenderCommand',self.accept,self.versions,
            prepare=self.prepare,release_prepared=lambda p:p['resources'].close(),transaction_guard=lambda _c:self.coordinator._lock,
            after_commit=lambda _c,r:self.coordinator.notify() if r['outcome']=='accepted' else None)]
