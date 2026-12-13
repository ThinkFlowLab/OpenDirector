"""Formal motion output admission; all platforms freeze the same immutable inputs."""
from contextlib import ExitStack
from copy import deepcopy
from uuid import uuid4

from opendirector_contracts import ContractError
from ...kernel.commands import CommandDefinition,CommandResult,Rejection
from ..assets.lifecycle import require_available
from ..jobs.inputs import snapshot_fingerprint
from ..projects.service import utc_now
from .program import FRAME,VERSION,compile_program,needs_font
from .results import selected_frames,expected_outputs
from ..jobs.render_products import output_node,video_node_id

SCHEMA='urn:opendirector:contracts:v1:motion#/$defs/'


def validate_output(output,scene):
    if output.get('padToEven') and (output['delivery']=='image_node' or (output['width'],output['height'])!=
        (scene['width']+scene['width']%2,scene['height']+scene['height']%2)):
        raise Rejection('MOTION_OUTPUT_INVALID','补边尺寸与分镜原始尺寸不符。')
    if output['width']*output['height']>8294400:
        raise Rejection('MOTION_OUTPUT_TOO_LARGE','输出画面超过像素预算。')
    if output['delivery']=='image_node':
        if any(frame is None or not 0<=frame<scene['duration']//FRAME for frame in selected_frames(output)):
            raise Rejection('MOTION_FRAME_RANGE','取帧位置超出分镜有效范围。')
        if 'frames' in output and (output['width'],output['height'])!=(scene['width'],scene['height']):
            raise Rejection('MOTION_OUTPUT_SIZE','批量取帧使用分镜原始尺寸。')
    elif output['frame'] is not None or output['width']%2 or output['height']%2:
        raise Rejection('MOTION_OUTPUT_INVALID','MP4 输出须使用偶数宽高且不指定单帧。')
    if abs(output['width']*scene['height']-output['height']*scene['width'])>max(scene['width'],scene['height'])*2:
        raise Rejection('MOTION_OUTPUT_ASPECT','输出尺寸须保持分镜画面比例。')


class MotionRenders:
    def __init__(self,projects,motions,publication,coordinator):
        self.projects,self.motions,self.publication,self.coordinator=projects,motions,publication,coordinator
        self.font=None

    def decorate(self,value):
        program=value.get('program')
        if program and needs_font(program) and self.font:
            program['fontFingerprint']=self.font.fingerprint()
        return value

    def available(self,delivery='video_node'):
        profile=self.coordinator.executors.resolve({'kind':'motion_render','executorKey':'local.motion'},
            {'configuration':{'rendererVersion':VERSION}})
        return profile is not None and delivery in profile.capabilities.get('motionDeliveries',['video_node'])

    def frozen(self,state,payload,*,image=False,bundle=None):
        from .working import dirty
        node,doc=self.motions.context(state,payload)
        if node['locked']:raise Rejection('NODE_LOCKED','动效节点已锁定。')
        if payload.get('scope')=='working':raise Rejection('MOTION_PUBLISH_REQUIRED','请先发布工作改动，再输出正式分镜。')
        if 'resultVersionId' not in payload and dirty(state,doc['data']):
            raise Rejection('MOTION_PUBLISH_REQUIRED','请先发布工作改动，再输出正式分镜。')
        rid=payload.get('resultVersionId',node['currentResultVersionId'])
        result=next((r for r in state['resultVersions'] if r['id']==rid and r['nodeId']==node['id']),None)
        if result is None:raise Rejection('MOTION_EMPTY' if rid is None else 'NOT_FOUND','没有可输出的正式分镜版本。')
        bundle=self.motions.read(node['projectId'],result) if bundle is None else bundle
        scene=bundle['scene']
        if ('width' in payload)!=('height' in payload):raise Rejection('MOTION_OUTPUT_INVALID','输出宽高须一起指定。')
        output={'delivery':'image_node' if image else payload.get('delivery','video_node'),
            'width':payload.get('width',scene['width']),'height':payload.get('height',scene['height']),
            'frameRate':30,'frame':payload.get('frame')}
        if not image and 'width' not in payload and (scene['width']%2 or scene['height']%2):
            output.update(width=scene['width']+scene['width']%2,height=scene['height']+scene['height']%2,padToEven=True)
        if 'frames' in payload:output['frames']=deepcopy(payload['frames'])
        self.motions.types.catalog.validate(SCHEMA+'OutputSettings',output)
        validate_output(output,scene)
        assets={a['id']:a for a in state['assets']};resolved=[]
        refs=[('motion.source',result['asset']),*[( 'motion.resource',ref) for ref in
            {r['assetId']:r for r in bundle['resources'].values()}.values()]]
        for role,ref in refs:
            require_available(state,ref['assetId']);asset=assets[ref['assetId']]
            if asset['fingerprint']!=ref['fingerprint'] or asset['kind']!=ref['kind']:
                raise Rejection('INPUT_CHANGED','动效固定素材身份已变化。')
            resolved.append({'referenceId':None,'role':role,'order':len(resolved),'subjectSlot':None,
                'asset':deepcopy(ref),'metadata':deepcopy(asset['metadata']),
                'sourceTrace':{'nodeId':node['id'],'kind':'motion','title':node['title'],'revision':node['revision'],
                    'resultVersionId':rid if role=='motion.source' else None}})
        config={'type':'motion_render','sourceResultVersionId':rid,'rendererVersion':VERSION,
            'background':payload.get('background','#000000'),'output':output}
        if self.font and needs_font(compile_program(bundle,self.motions.types.catalog)):
            config['fontFingerprint']=self.font.fingerprint()
        return node,doc,config,resolved,bundle

    def plan(self,state,payload):
        value=self.motions.query(state,{k:v for k,v in payload.items() if k in {'nodeId','resultVersionId','scope','includeProgram','includeBundle'}})
        value['plan']=None
        try:
            node,doc,config,inputs,bundle=self.frozen(state,payload,image=payload.get('delivery')=='image_node')
            fingerprint=snapshot_fingerprint({'configuration':config,'resolvedInputs':inputs})
            value['plan']={'sourceResultVersionId':config['sourceResultVersionId'],'sourceAsset':inputs[0]['asset'],
                'rendererVersion':VERSION,'output':config['output'],'background':config['background'],
                'frameCount':expected_outputs({'configuration':config}) if config['output']['delivery']=='image_node' else bundle['scene']['duration']//FRAME,
                'inputFingerprint':fingerprint}
            reason=None if self.available(config['output']['delivery']) else 'MOTION_RENDERER_UNAVAILABLE'
        except ContractError as error:reason=error.code
        value.update(canRender=reason is None,reason=reason)
        value['tools']=[{'key':key,'available':self.available(target) and reason in {None,'MOTION_RENDERER_UNAVAILABLE'},
            'reason':reason if reason not in {None,'MOTION_RENDERER_UNAVAILABLE'} else None if self.available(target) else 'MOTION_RENDERER_UNAVAILABLE'}
            for key,target in [('extractFrame','image_node'),('exportVideo','video_node'),('download','download')]]
        return value

    def versions(self,command,tx):
        node,doc=self.motions.context(tx.snapshot(),command['payload'])
        return {('node',node['id']),('editor_document',doc['id'])}

    def prepare(self,command,_fingerprint):
        if not self.coordinator.accepting:raise Rejection('HOST_STOPPING','宿主正在退出。')
        delivery='image_node' if command['command']=='motion.extract_frame' else command['payload'].get('delivery','video_node')
        if not self.available(delivery):raise Rejection('MOTION_RENDERER_UNAVAILABLE','当前宿主的动效输出执行器不可用。')
        _,_,config,inputs,bundle=self.frozen(self.projects.read(command['projectId']),command['payload'],image=command['command']=='motion.extract_frame')
        resources=ExitStack()
        try:
            for row in inputs:
                content=self.publication.open_content(command['projectId'],row['asset']['assetId']);resources.callback(content.close)
                if content.fingerprint!=row['asset']['fingerprint']:raise Rejection('INPUT_CHANGED','固定素材文件已变化。')
            return {'fingerprint':snapshot_fingerprint({'configuration':config,'resolvedInputs':inputs}),'resources':resources,'bundle':bundle}
        except BaseException:resources.close();raise

    def accept(self,tx,command,prepared):
        if not self.coordinator.accepting:raise Rejection('HOST_STOPPING','宿主正在退出。')
        delivery='image_node' if command['command']=='motion.extract_frame' else command['payload'].get('delivery','video_node')
        if not self.available(delivery):raise Rejection('MOTION_RENDERER_UNAVAILABLE','动效输出执行器不可用。')
        n,doc,config,inputs,_=self.frozen(tx.snapshot(),command['payload'],image=command['command']=='motion.extract_frame',bundle=prepared['bundle'])
        fingerprint=snapshot_fingerprint({'configuration':config,'resolvedInputs':inputs})
        if fingerprint!=prepared['fingerprint']:raise Rejection('INPUT_CHANGED','准备期间动效或输出依据已变化。')
        # Outputs read this version and write independent products. They must
        # not supersede a generation already targeting the source node.
        now=utc_now();sid,jid=str(uuid4()),str(uuid4());epoch=n['runEpoch']
        snapshot={'id':sid,'projectId':command['projectId'],'schemaVersion':1,'createdAt':now,'operationId':command['operationId'],
            'jobKind':'motion_render','targetNode':{'nodeId':n['id'],'kind':'motion','title':n['title']},
            'configuration':config,'resolvedInputs':inputs,'inputFingerprint':fingerprint,'fingerprintVersion':'input-v1',
            'adoptionGuard':{'selectionRevision':n['selectionRevision'],'runEpoch':epoch,
                'configurationVersions':[{'objectType':'editor_document','id':doc['id'],'revision':doc['revision']}]}}
        job={'id':jid,'projectId':command['projectId'],'schemaVersion':1,'revision':1,'createdAt':now,'updatedAt':now,
            'operationId':command['operationId'],'targetNodeId':n['id'],'kind':'motion_render','executorKey':'local.motion',
            'inputSnapshotId':sid,'status':'queued','phase':'queued','progress':None,'acceptedAt':now,'startedAt':None,'finishedAt':None,
            'submission':{'state':'not_submitted','remoteTaskId':None},'checkpoint':None,'error':None,
            'cancelRequested':False,'remoteCancellation':'not_requested','outputs':[]}
        if config['output']['delivery']=='download':job['delivery']={'target':'download','file':None}
        elif config['output']['delivery']=='video_node':
            job['outputNodeId']=video_node_id(jid)
        tx.insert('inputSnapshots',snapshot);tx.insert('jobs',job)
        if job.get('outputNodeId'):
            node=output_node(tx.snapshot(),self.motions.types,'video',job['outputNodeId'],n['id'],config['output'],now)
            tx.insert('nodes',node)
        return CommandResult(outcome='accepted',job_ids=(jid,),location={'nodeId':n['id'],'resultVersionId':None,'jobId':jid})

    def definitions(self):
        return [CommandDefinition(name,SCHEMA+schema,self.accept,self.versions,prepare=self.prepare,
            release_prepared=lambda p:p['resources'].close(),transaction_guard=lambda _c:self.coordinator._lock,
            after_commit=lambda _c,r:self.coordinator.notify() if r['outcome']=='accepted' else None)
            for name,schema in [('motion.render','RenderCommand'),('motion.extract_frame','ExtractFrameCommand')]]
