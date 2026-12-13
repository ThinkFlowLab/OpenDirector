"""Bounded Agent editing over the shared M5 media context and command."""
from copy import deepcopy
from decimal import Decimal
from fractions import Fraction
from opendirector_contracts import ContractError
from uuid import UUID,uuid5
from opendirector_backend.kernel.commands import request_fingerprint
from .submitted_jobs import SubmittedJobs
from .rules import fingerprint,require
from .tool_reads import node_view,asset_view
from .tools import TOOLS
from ..media.operations import validate_operation,TICKS,duration


def time_ticks(value):
    scaled=Decimal(str(value))*TICKS
    require(scaled==scaled.to_integral_value(),'EDIT_TIME_PRECISION','时间最多支持小数点后六位，不会静默四舍五入。')
    require(0<=scaled<=9007199254740991,'SOURCE_OUT_OF_BOUNDS','时间超出支持范围。')
    return int(scaled)


def geometry(asset):
    if not asset or asset['kind']!='image':return None
    m=asset['metadata'];w,h=m['width'],m['height'];ratio=m.get('displayAspectRatio')
    if ratio and Fraction(ratio['numerator'],ratio['denominator'])==Fraction(h,w) and w!=h:w,h=h,w
    return dict(width=w,height=h,coordinateSpace='oriented_then_rotated_flipped_pixels')


def normalize(context,frame_bounds,intent):
    key=intent['key'];asset=context['asset']
    require(asset is not None,'INPUT_NOT_READY','节点还没有正式媒体。')
    if key=='image.transform':
        require(context['node']['kind']=='image','EDIT_SOURCE_KIND','图片变换只接受图片。')
        rotation=intent.get('rotation',0);g=geometry(asset);w,h=g['width'],g['height']
        if rotation in (90,270):w,h=h,w
        rect=deepcopy(intent.get('rectangle',dict(x=0,y=0,width=w,height=h)))
        if 'aspectRatio' in intent:
            num,den=map(int,intent['aspectRatio'].split(':'))
            cw,ch=(h*num//den,h) if w*den>=h*num else (w,w*den//num)
            require(cw>0 and ch>0,'CROP_OUT_OF_BOUNDS','该比例无法形成有效像素选区。')
            rect=dict(x=(w-cw)//2,y=(h-ch)//2,width=cw,height=ch)
        operation=dict(key=key,rotation=rotation,flipHorizontal=intent.get('flipHorizontal',False),flipVertical=intent.get('flipVertical',False),rectangle=rect)
    elif key=='media.trim':
        operation=dict(key=key,sourceIn=time_ticks(intent['startSeconds']),sourceOut=time_ticks(intent['endSeconds']),ticksPerSecond=TICKS)
    else:
        require(context['node']['kind']=='video' and frame_bounds is not None,'EDIT_SOURCE_KIND','取帧需要视频真实帧依据。')
        operation=dict(key=key,positions=[frame_bounds[v] if isinstance(v,str) else time_ticks(v) for v in intent['frames']],ticksPerSecond=TICKS)
    validate_operation(context['node']['kind'],asset['metadata'],operation)
    return operation


class MediaTools(SubmittedJobs):
    def __init__(self,bridge):self.bridge=bridge;self.ledger=bridge.ledger;self.queries=bridge.reads.queries

    def read(self,pid,rid,run,args):
        ctx=self.bridge.reads.query(pid,'media.edit_context',dict(nodeId=args['nodeId']));asset=ctx['asset'];bounds=None
        self.fixed_source(pid,rid,args['nodeId'],ctx['sourceResultVersionId'])
        if asset and asset['kind']=='video' and any(o['available'] for o in ctx['operations']):
            timing=self.queries.video_frames.timing(pid,asset['id'])
            require(timing['fingerprint']==asset['fingerprint'],'INPUT_CHANGED','视频帧依据与正式素材不符。')
            bounds=dict(first=timing['positions'][0],last=timing['positions'][-1])
        g=geometry(asset);data=dict(node=node_view(ctx['node']),asset=asset_view(asset) if asset else None,
            sourceResultVersionId=ctx['sourceResultVersionId'],selectionRevision=ctx['selectionRevision'],operations=ctx['operations'],geometry=g,
            durationSeconds=int(duration(asset['metadata'])*TICKS)/TICKS if asset and asset['kind'] in {'video','audio'} else None,
            firstFrameSeconds=bounds['first']/TICKS if bounds else None,lastFrameSeconds=bounds['last']/TICKS if bounds else None,changeCursor=ctx['changeCursor'])
        usable=asset and ctx['sourceResultVersionId'] and any(o['available'] for o in ctx['operations'])
        result=self.bridge._result('media_edit_context',data=data,basis='00000000-0000-4000-8000-000000000000' if usable else None)
        self.bridge._checked_result(run,result)
        snapshot=dict(scope='media_edit_current',projectId=pid,nodeId=args['nodeId'],context=ctx,geometry=g,frameBounds=bounds) if usable else None
        result['basisRef']=self.bridge._save_basis(pid,rid,snapshot,ctx['expectedVersions'] if usable else [],
            [dict(nodeId=args['nodeId'],resultVersionId=ctx['sourceResultVersionId'],selectionRevision=ctx['selectionRevision'])] if usable else [])
        return result

    def basis(self,pid,rid,args):
        with self.ledger.store.transaction() as db:basis=self.ledger.store.record(db,rid,args['basisRef'],'read_basis')
        require(basis['fingerprint']==fingerprint({k:basis[k] for k in ['objectVersions','selections','snapshot']}),'AGENT_BASIS_INVALID','编辑依据指纹不符。')
        try:self.bridge.registry.catalog.validate(TOOLS+'MediaEditBasisSnapshot',basis['snapshot'])
        except ContractError:raise ContractError('AGENT_BASIS_INVALID','请先读取当前媒体编辑依据，不能混用节点或历史依据。') from None
        snap=basis['snapshot'];ctx=snap['context']
        require(snap['projectId']==pid and snap['nodeId']==args['nodeId'] and ctx['nodeId']==args['nodeId']
            and ctx['node']['projectId']==pid and basis['objectVersions']==ctx['expectedVersions'],'AGENT_BASIS_INVALID','编辑依据与目标或版本条件不符。')
        selected=next((o for o in ctx['operations'] if o['key']==args['operation']['key']),None)
        require(selected and selected['available'],'EDIT_OPERATION_UNAVAILABLE','该来源不支持当前编辑操作。')
        return basis

    def envelope(self,pid,rid,call_id,args):
        basis=self.basis(pid,rid,args);snap=basis['snapshot'];ctx=snap['context']
        operation=normalize(ctx,snap['frameBounds'],args['operation'])
        if ctx['node']['kind']=='video':operation=self.queries.video_frames.normalize(pid,ctx['asset']['id'],operation)
        validate_operation(ctx['node']['kind'],ctx['asset']['metadata'],operation)
        command=dict(contractVersion=1,projectId=pid,operationId=str(uuid5(UUID(call_id),'public-operation/0')),command='media.edit',
            expectedVersions=deepcopy(ctx['expectedVersions']),payload=dict(nodeId=args['nodeId'],sourceResultVersionId=ctx['sourceResultVersionId'],selectionRevision=ctx['selectionRevision'],operation=operation))
        self.bridge.commands.catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/Command',command)
        return command

    def write(self,pid,rid,call_id,run,args):
        with self.ledger.store.transaction() as db:links=[v for v in self.ledger._records(db,rid,'operation_link') if v['callId']==call_id]
        command=deepcopy(links[0]['envelope']) if links else self.envelope(pid,rid,call_id,args)
        if links:
            b=self.basis(pid,rid,args)['snapshot']['context'];p=command['payload']
            require(len(links)==1 and command['projectId']==pid and command['command']=='media.edit'
                and command['operationId']==str(uuid5(UUID(call_id),'public-operation/0')) and p['nodeId']==args['nodeId']
                and p['operation']['key']==args['operation']['key'] and p['sourceResultVersionId']==b['sourceResultVersionId']
                and p['selectionRevision']==b['selectionRevision'] and command['expectedVersions']==b['expectedVersions'],
                'AGENT_RECORD_MISMATCH','原编辑命令与固定来源不符。')
            evidence=links[0].get('recoveryEvidence')
            require(not evidence or evidence['requestFingerprint']==request_fingerprint(command),'AGENT_RECORD_MISMATCH','原编辑信封与已核对依据不符。')
        link=self.ledger.prepare_operation(pid,rid,call_id,sub_index=0,envelope=command)
        if link['status']!='settled':
            self.ledger.dispatch_operation(pid,rid,link['id'])
            try:
                receipt=self.bridge.commands.submit(command,origin='agent');self.ledger.settle_operation(pid,rid,link['id'],receipt)
            except Exception:
                self.ledger.mark_operation_unknown(pid,rid,link['id'])
                return self.bridge._result('media_edit','unknown',code='AGENT_RECONCILIATION_REQUIRED',message='原编辑已派发，先核对原回执，不重新提交编辑。',operation=command['operationId'])
        else:receipt=link['receipt']
        return self.receipt_result(pid,rid,run,'media_edit',command,link,receipt)

    def receipt_result(self,pid,rid,run,name,command,link,receipt):
        if receipt['outcome']=='rejected':return self.bridge._result(name,'rejected',code=receipt['error']['code'],message=receipt['error']['message'],operation=command['operationId'])
        if receipt['outcome']=='accepted':return self.submission_result(pid,rid,run,command,link,receipt)
        require(receipt['outcome']=='applied' and not receipt['jobIds'] and not receipt['changes']
            and receipt['location']['resultVersionId']==command['payload']['sourceResultVersionId'],
            'AGENT_RECORD_MISMATCH','无变化编辑回执不符。')
        with self.ledger.store.transaction() as db:call=self.ledger.store.record(db,rid,link['callId'],'tool_call')
        args=self.bridge.registry.arguments(name,call['intent']['arguments'])
        data=dict(nodeId=command['payload']['nodeId'],jobId=None,noChange=True,submitted=False,operation=command['payload']['operation'],outputs=[],
            waitingRequested=args.get('wait',True),detailRef=link['id'],task=None,waitResult=None)
        return self.bridge._result(name,data=data,operation=command['operationId'])

    def submission_result(self,pid,rid,run,command,link,receipt,*,wait_result=None):
        require(receipt['outcome']=='accepted' and len(receipt['jobIds'])==1,'AGENT_RECORD_MISMATCH','编辑提交必须接受唯一 Job。')
        jid=receipt['jobIds'][0]
        with self.ledger.store.transaction() as db:call=self.ledger.store.record(db,rid,link['callId'],'tool_call')
        args=self.bridge.registry.arguments('media_edit',call['intent']['arguments']);requested=args.get('wait',True)
        self.ledger.link_job(pid,rid,call['id'],command['operationId'],waiting=requested)
        checkpoints=self.waits(rid,call['id'])
        if wait_result is None and checkpoints and checkpoints[0]['state']!='waiting':wait_result=checkpoints[0]['result']
        task=wait_result['tasks'][0] if wait_result else self.bridge.tasks.views(pid,[jid])[0][0]
        state=self.bridge.reads.snapshot(pid);job=next(j for j in state['jobs'] if j['id']==jid)
        snapshot=next(s for s in state['inputSnapshots'] if s['id']==job['inputSnapshotId']);operation=snapshot['configuration']['operation']
        frames=operation['key']=='video.extract_frames';outputs=[];versions={v['id']:v for v in state['resultVersions']};nodes={n['id']:n for n in state['nodes']}
        # Only the fixed observation's outputs may become this call's artifacts.
        for output in sorted(task['outputs'],key=lambda o:o['outputIndex']):
            version=versions.get(output['resultVersionId'])
            require(version and version['jobId']==jid and version['asset']['assetId']==output['assetId'],'AGENT_RECORD_MISMATCH','编辑输出缺少正式结果版本依据。')
            node=nodes.get(version['nodeId'])
            outputs.append(dict(nodeId=version['nodeId'],resultVersionId=version['id'],assetId=output['assetId'],title=(node['title'] if node else '已删除节点')[:256],
                kind=version['asset']['kind'],created=frames,currentlyAdopted=bool(node and node['currentResultVersionId']==version['id']),nodeExists=node is not None))
        data=dict(nodeId=command['payload']['nodeId'],jobId=jid,noChange=False,submitted=True,operation=operation,outputs=outputs,
            waitingRequested=requested,detailRef=link['id'],task=task if wait_result is None else None,waitResult=wait_result)
        location={k:outputs[0][k] for k in ['nodeId','resultVersionId','assetId']} if outputs and not frames else None
        result=self.bridge._result('media_edit',data=data,operation=command['operationId'],location=location)
        return self.bound_submission(run,result)
