"""Bounded assistant projections of the shared motion queries and commands."""
from copy import deepcopy
import json
import re
from uuid import UUID,uuid5
from opendirector_contracts import ContractError
from opendirector_backend.kernel.commands import request_fingerprint
from .rules import fingerprint,require
from .tool_reads import node_view,cursor_encode,cursor_decode
from .submitted_jobs import SubmittedJobs
from .timeline_tools import seconds,to_seconds
from ..motion.program import FRAME
from ..motion.generation_contract import fingerprint as bundle_fingerprint

READS={'motion_get','motion_plan','motion_repair_plan','motion_inspect_plan','motion_inspection_get'}
WRITES={'motion_edit':'motion.edit','motion_render':'motion.render','motion_extract_frame':'motion.extract_frame','motion_repair':'motion.repair','motion_inspect':'motion.inspect'}


def basis_scope(name):
    return 'motion_working' if name=='motion_edit' else 'motion_repair' if name=='motion_repair' else 'motion_inspect' if name=='motion_inspect' else 'motion_plan'


class MotionTools(SubmittedJobs):
    def __init__(self,bridge):self.bridge=bridge;self.ledger=bridge.ledger

    def query(self,pid,key,payload):return self.bridge.reads.query(pid,key,payload)

    def current(self,pid,args,*,content=False):
        payload={k:args[k] for k in ['nodeId','resultVersionId','scope'] if k in args}
        value=self.query(pid,'motion.get',{**payload,'includeBundle':True,'includeContent':content})
        state,n,_,_=self.bridge.reads.node_context(pid,args['nodeId'])
        require(value['changeCursor']==state['changeCursor'],'SNAPSHOT_CHANGED','读取期间分镜已变化，请重新读取。')
        return value,state,n

    def basis(self,pid,rid,args,scope='motion_working'):
        with self.ledger.store.transaction() as db:value=self.ledger.store.record(db,rid,args['basisRef'],'read_basis')
        require(value['fingerprint']==fingerprint({k:value[k] for k in ['objectVersions','selections','snapshot']}),'AGENT_BASIS_INVALID','动效读取依据指纹不符。')
        try:self.bridge.registry.catalog.validate('urn:opendirector:contracts:v1:assistant-tools#/$defs/MotionBasisSnapshot',value['snapshot'])
        except ContractError:raise ContractError('AGENT_BASIS_INVALID','请先读取当前动效工作内容，不能混用正式历史或其他工具依据。') from None
        snap=value['snapshot']
        require(value['projectId']==pid and snap['projectId']==pid and snap['nodeId']==args['nodeId'] and snap['scope']==scope
                and snap['expectedVersions']==value['objectVersions'],'AGENT_BASIS_INVALID','动效依据的工程、目标、范围或版本不符。')
        return value

    def content_operation(self,pid,args,snapshot):
        op=args['operation'];data=snapshot['context']['data']
        require(data['section']=='content','AGENT_BASIS_INVALID','请先用 section=content 读取目标字段。')
        item=next((v for v in data['items'] if v['id']==op['itemId']),None)
        field=next((v for v in item['fields'] if v['path']==op['path']),None) if item else None
        require(field is not None,'AGENT_BASIS_INVALID','只能修改本次实际读取的内容字段。')
        value=op['value'];kind=field['kind']
        valid=(type(value) in {int,float} if kind=='number' else type(value) is bool if kind=='boolean' else
               any(type(value) is type(v['value']) and value==v['value'] for v in field.get('options',[])) if kind=='choice' else isinstance(value,str))
        require(valid,'INVALID_ARGUMENT','字段值的类型或选项不符，请保留读取结果中的类型。')
        if kind=='number':require(('minimum' not in field or value>=field['minimum']) and ('maximum' not in field or value<=field['maximum'])
            and (field.get('step')!=1 or int(value)==value),'INVALID_ARGUMENT','字段值超出支持范围。')
        if kind=='color':require(re.fullmatch(r'#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?',value) is not None,'INVALID_ARGUMENT','颜色需要 #RRGGBB 或 #RRGGBBAA。')
        if isinstance(value,str):require(len(value)<=field.get('maxLength',1024),'INVALID_ARGUMENT','字段文字过长。')
        current,_,_=self.current(pid,dict(nodeId=args['nodeId'],scope='working'),content=True)
        require(current['expectedVersions']==snapshot['expectedVersions'] and bundle_fingerprint(current['bundle'])==data['sourceFingerprint'],
                'VERSION_CONFLICT','工作内容在读取后已变化，请重新读取，不覆盖外部修改。')
        if value==field['value'] and type(value) is type(field['value']):
            return dict(key='patch',patch=dict(format='motion.patch.v1',baseFingerprint=data['sourceFingerprint'],source=current['bundle']['source']))
        projection=current['content'];current_item=next((v for v in projection['items'] if v['id']==item['id']),None)
        require(current_item==item,'AGENT_BASIS_INVALID','内容字段依据不符。')
        calls=deepcopy(projection['calls']);call=deepcopy(item['call'] if item['callIndex'] is None else calls[item['callIndex']]);owner=call['args']
        for key in field['path'][:-1]:owner=owner[key]
        owner[field['path'][-1]]=value
        if item['callIndex'] is None:calls.append(call)
        else:calls[item['callIndex']]=call
        # Encode the public parser's checked calls, as the editor does; never run JS.
        source='export default function motion(api) { '+''.join('api.'+v['op']+'('+','.join(json.dumps(a,ensure_ascii=False,separators=(',',':')) for a in v['args'])+');' for v in calls)+' }'
        return dict(key='patch',patch=dict(format='motion.patch.v1',baseFingerprint=data['sourceFingerprint'],source=source))

    def envelope(self,pid,rid,call_id,name,args):
        if name=='motion_inspect':
            basis=self.basis(pid,rid,args,'motion_inspect');payload=deepcopy(basis['snapshot']['context']['payload'])
            plan=self.query(pid,'motion.inspect_plan',{k:v for k,v in payload.items() if k!='inputFingerprint'})
            require(plan['canInspect'] and not plan['cachedJobId'],'MOTION_INSPECTION_UNAVAILABLE','请读取已有检查或重新预检。')
            require(plan['inputFingerprint']==payload['inputFingerprint'] and plan['expectedVersions']==basis['objectVersions'],
                    'VERSION_CONFLICT','检查来源在读取后已变化。')
            return dict(contractVersion=1,projectId=pid,operationId=str(uuid5(UUID(call_id),'public-operation/0')),
                        command=WRITES[name],expectedVersions=deepcopy(basis['objectVersions']),payload=payload)
        if name=='motion_repair':
            basis=self.basis(pid,rid,args,'motion_repair');context=basis['snapshot']['context']
            payload=deepcopy(context['payload'])
            plan=self.query(pid,'motion.repair_plan',{k:v for k,v in payload.items() if k!='inputFingerprint'})
            require(plan['canRepair'],plan['reason'] or 'MOTION_RECOVERY_UNAVAILABLE','当前候选不能继续修复。')
            require(plan['inputFingerprint']==payload['inputFingerprint'] and plan['expectedVersions']==basis['objectVersions'],
                    'VERSION_CONFLICT','恢复预检后内容已变化，请重新读取。')
            return dict(contractVersion=1,projectId=pid,operationId=str(uuid5(UUID(call_id),'public-operation/0')),
                        command=WRITES[name],expectedVersions=deepcopy(basis['objectVersions']),payload=payload)
        if name!='motion_edit':
            basis=self.basis(pid,rid,args,'motion_plan');context=basis['snapshot']['context']
            target='image_node' if name=='motion_extract_frame' else 'video_node'
            require(context['delivery']==target,'AGENT_BASIS_INVALID','输出依据不属于该交付类型，请重新预检。')
            payload=deepcopy(context['payload'])
            plan=self.query(pid,'motion.plan',{**payload,'delivery':target})
            require(plan['canRender'],plan['reason'] or 'MOTION_RENDERER_UNAVAILABLE','当前动效无法输出，请核对原分镜及宿主。')
            require(plan['expectedVersions']==basis['objectVersions'] and plan['plan']['inputFingerprint']==context['inputFingerprint'],
                    'VERSION_CONFLICT','动效或工作修订在预检后已变化，请重新读取，不输出其他版本。')
            command=dict(contractVersion=1,projectId=pid,operationId=str(uuid5(UUID(call_id),'public-operation/0')),command=WRITES[name],expectedVersions=deepcopy(basis['objectVersions']),payload=payload)
            self.bridge.commands.catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/Command',command)
            return command
        basis=self.basis(pid,rid,args);snap=basis['snapshot'];data=snap['context']['data'];operation=deepcopy(args['operation']);key=operation['key']
        if key in {'transform','move','trim'}:
            require(data['section']=='layers' and any(v['layerId']==operation['layerId'] for v in data['items']),
                    'AGENT_BASIS_INVALID','只能编辑本次实际读取的图层。')
            for field in ['start','sourceIn','sourceOut']:
                if field+'Seconds' in operation:operation[field]=seconds(operation.pop(field+'Seconds'),FRAME)
        elif key=='content':operation=self.content_operation(pid,args,snap)
        payload=dict(nodeId=args['nodeId'],baseResultVersionId=data['resultVersionId'],
            baseSelectionRevision=snap['context']['selectionRevision'],operation=operation)
        command=dict(contractVersion=1,projectId=pid,operationId=str(uuid5(UUID(call_id),'public-operation/0')),command=WRITES[name],expectedVersions=deepcopy(basis['objectVersions']),payload=payload)
        self.bridge.commands.catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/Command',command)
        return command

    def write(self,pid,rid,call_id,run,name,args):
        with self.ledger.store.transaction() as db:links=[v for v in self.ledger._records(db,rid,'operation_link') if v['callId']==call_id]
        command=deepcopy(links[0]['envelope']) if links else self.envelope(pid,rid,call_id,name,args)
        if links:
            basis=self.basis(pid,rid,args,basis_scope(name))
            require(len(links)==1 and command['projectId']==pid and command['command']==WRITES[name] and command['payload']['nodeId']==args['nodeId']
                    and command['operationId']==str(uuid5(UUID(call_id),'public-operation/0')) and command['expectedVersions']==basis['objectVersions'],
                    'AGENT_RECORD_MISMATCH','原动效操作与固定调用依据不符。')
            require(not links[0].get('recoveryEvidence') or links[0]['recoveryEvidence']['requestFingerprint']==request_fingerprint(command),
                    'AGENT_RECORD_MISMATCH','原动效操作的核对指纹不符。')
            if name!='motion_edit':require(command['payload']==basis['snapshot']['context']['payload'],'AGENT_RECORD_MISMATCH','原输出与固定计划不符。')
        link=self.ledger.prepare_operation(pid,rid,call_id,sub_index=0,envelope=command)
        if link['status']!='settled':
            self.ledger.dispatch_operation(pid,rid,link['id'])
            try:
                receipt=self.bridge.commands.submit(command,origin='agent');self.ledger.settle_operation(pid,rid,link['id'],receipt)
            except Exception:
                self.ledger.mark_operation_unknown(pid,rid,link['id'])
                return self.bridge._result(name,'unknown',operation=command['operationId'],code='AGENT_RECONCILIATION_REQUIRED',message='原动效操作已派发，先核对原回执，不重复提交。')
        else:receipt=link['receipt']
        return self.receipt_result(pid,rid,run,name,command,link,receipt)

    def receipt_result(self,pid,rid,run,name,command,link,receipt):
        if receipt['outcome']=='rejected':return self.bridge._result(name,'rejected',code=receipt['error']['code'],message=receipt['error']['message'],operation=command['operationId'])
        if name!='motion_edit':return self.submission_result(pid,rid,run,command,link,receipt)
        require(receipt['outcome']=='applied','AGENT_RECORD_MISMATCH','动效编辑应返回正式保存回执。')
        nid=command['payload']['nodeId'];identity=receipt['location']['resultVersionId'];revision=dirty=None
        try:
            current=self.query(pid,'motion.get',dict(nodeId=nid,scope='working',includeBundle=False))
            expected=next((v['revision'] for v in receipt['changes'] if v['objectType']=='editor_document'),
                          next(v['revision'] for v in command['expectedVersions'] if v['objectType']=='editor_document'))
            if current['working']['revision']==expected:revision=current['working']['revision'];dirty=current['working']['dirty']
        except Exception:pass # A committed write stays successful even if a later observation is unavailable.
        published=command['payload']['operation']['key']=='publish' and bool(receipt['changes'])
        return self.bridge._result(name,data=dict(nodeId=nid,resultVersionId=identity,workingRevision=revision,dirty=dirty,published=published,noChange=not receipt['changes'],detailRef=link['id']),
            operation=command['operationId'],location=dict(nodeId=nid,resultVersionId=identity,assetId=None))

    def read(self,pid,rid,run,name,args):
        if name=='motion_inspect_plan':
            planned=self.query(pid,'motion.inspect_plan',args)
            data={k:deepcopy(v) for k,v in planned.items() if k not in {'contractVersion','projectId','expectedVersions'}}
            result=self.bridge._result(name,data=data)
            if planned['canInspect'] and not planned['cachedJobId']:
                payload={**args,'frames':planned['frames'],'inputFingerprint':planned['inputFingerprint']}
                snapshot=dict(scope='motion_inspect',projectId=pid,nodeId=args['nodeId'],expectedVersions=planned['expectedVersions'],context=dict(payload=payload))
                result['basisRef']=self.bridge._save_basis(pid,rid,snapshot,planned['expectedVersions'],[])
            return result
        if name=='motion_inspection_get':
            value=self.query(pid,'motion.inspection',args)
            result=self.bridge._result(name,data={k:v for k,v in value.items() if k not in {'contractVersion','projectId','contact'}})
            if value['evidence']:
                from io import BytesIO
                from PIL import Image
                evidence=value['evidence'];service=self.bridge.reads.queries.motion_inspections
                raw=service.contact(pid,value['jobId'],evidence['contact'])
                with Image.open(BytesIO(raw)) as image:width,height=image.size
                snapshot=dict(scope='motion_inspection',projectId=pid,nodeId=value['nodeId'],jobId=value['jobId'],
                    contactArtifact=evidence['contact'],sourceFingerprint=evidence['source']['sourceFingerprint'],
                    contentAccess='image',title='动效检查联系表（帧号见图）',
                    metadata=dict(mimeType='image/png',sizeBytes=len(raw),width=width,height=height))
                result['basisRef']=self.bridge._save_basis(pid,rid,snapshot,[],[])
            return result
        if name=='motion_repair_plan':
            planned=self.query(pid,'motion.repair_plan',args)
            data={k:deepcopy(planned[k]) for k in ['nodeId','sourceJobId','canRepair','reason','inputFingerprint','changeCursor']}
            data['diagnostics']=[{k:d[k] for k in ['stage','code','path','layerId'] if k in d}|
                                 dict(message=d['message'][:256]) for d in planned['diagnostics'][-8:]]
            result=self.bridge._result(name,data=data)
            if planned['canRepair']:
                payload={k:planned[k] for k in ['nodeId','sourceJobId','inputFingerprint']}
                if args.get('feedback'):payload['feedback']=args['feedback']
                snapshot=dict(scope='motion_repair',projectId=pid,nodeId=args['nodeId'],expectedVersions=planned['expectedVersions'],context=dict(payload=payload))
                result['basisRef']=self.bridge._save_basis(pid,rid,snapshot,planned['expectedVersions'],[])
            return result
        if name=='motion_plan':return self.plan(pid,rid,run,args)
        section=args.get('section','layers');scope=args.get('scope','formal')
        value,state,n=self.current(pid,args,content=section=='content');bundle=value['bundle'];scene=bundle['scene'] if bundle else None
        identity=value['resultVersionId'];self.fixed_source(pid,rid,n['id'],identity)
        namespace=dict(tool=name,nodeId=n['id'],scope=scope,resultVersionId=identity,section=section,layerId=args.get('layerId'))
        cursor=cursor_decode(namespace,args.get('cursor'));offset=cursor.get('after',0)
        require(isinstance(offset,int) and not isinstance(offset,bool) and offset>=0,'AGENT_CURSOR_INVALID','续读位置无效。')
        require(not cursor or cursor['changeCursor']==state['changeCursor'],'SNAPSHOT_CHANGED','分镜在分页期间已变化，请重新读取。')
        rows=[];source=bundle['source'] if bundle and section=='source' else None
        if scene and section=='layers':
            for layer in scene['layers']:
                rows.append(dict(layerId=layer['id'],label=layer['label'],parentId=layer['parentId'],width=layer['width'],height=layer['height'],pose=deepcopy(layer['pose']),
                    **{f+'Seconds':to_seconds(layer[f]) for f in ['start','sourceIn','sourceOut','sourceDuration']}))
        elif bundle and section=='content':rows=deepcopy(value.get('content',{}).get('items',[]))
        if args.get('layerId'):
            require(scene and any(v['id']==args['layerId'] for v in scene['layers']),'NOT_FOUND','图层不存在。')
            rows=[v for v in rows if v.get('layerId')==args['layerId']]
        total=len(source) if source is not None else len(rows)
        require(offset<=total,'AGENT_CURSOR_INVALID','续读位置超过内容范围。')
        limit=min(args.get('limit',2048 if source is not None else 10),4096 if source is not None else 40)
        usable=scope=='working' and section in {'layers','content'} and not n['locked']
        while True:
            end=min(offset+limit,total)
            data=dict(node=node_view(n),resultVersionId=identity,scope=scope,section=section,sourceFingerprint=bundle_fingerprint(bundle) if bundle else None,
                width=scene['width'] if scene else 0,height=scene['height'] if scene else 0,durationSeconds=to_seconds(scene['duration']) if scene else 0,
                frameCount=scene['duration']//FRAME if scene else 0,working=value['working'],diagnostic=value['diagnostic'],
                items=rows[offset:end] if source is None else [],source=dict(text=source[offset:end],format='plain',offset=offset,totalCharacters=total,nextOffset=end if end<total else None) if source is not None else None,
                totalItems=total,nextCursor=cursor_encode(namespace,end if end<total else None,state['changeCursor']),changeCursor=state['changeCursor'])
            result=self.bridge._result(name,data=data,basis='00000000-0000-4000-8000-000000000000' if usable else None)
            try:self.bridge._checked_result(run,result)
            except ContractError as error:
                if error.code!='AGENT_RECORD_TOO_LARGE' or limit<=1:raise
                limit=max(1,limit//2);continue
            if usable:
                snapshot=dict(scope='motion_working',projectId=pid,nodeId=n['id'],expectedVersions=value['expectedVersions'],context=dict(data=deepcopy(data),selectionRevision=n['selectionRevision']))
                result['basisRef']=self.bridge._save_basis(pid,rid,snapshot,value['expectedVersions'],[])
            return result

    def plan(self,pid,rid,run,args):
        value,state,n=self.current(pid,{k:args[k] for k in ['nodeId','resultVersionId'] if k in args})
        self.fixed_source(pid,rid,n['id'],value['resultVersionId'])
        bundle=value['bundle'];scene=bundle['scene'] if bundle else None;delivery=args.get('delivery','video_node');frames=[]
        require(delivery=='image_node' or 'frames' not in args,'INVALID_ARGUMENT','视频导出不接受取帧位置。')
        if scene and delivery=='image_node':
            count=scene['duration']//FRAME
            for selector in args.get('frames',['first']):
                if isinstance(selector,str):frame=0 if selector=='first' else count-1
                else:
                    require(selector<to_seconds(scene['duration']),'MOTION_FRAME_RANGE','取帧时间须在最后有效帧范围内，尾帧请使用 last。')
                    frame=min(count-1,seconds(selector,FRAME)//FRAME)
                frames.append(frame)
        payload={k:args[k] for k in ['nodeId','resultVersionId'] if k in args}
        if delivery=='image_node':payload['frames']=frames or [0]
        else:payload.update(delivery='video_node',background='#000000')
        planned=self.query(pid,'motion.plan',{**payload,'delivery':delivery})
        require(planned['changeCursor']==state['changeCursor'],'SNAPSHOT_CHANGED','动效和输出预检不属于同一读取，请重新预检。')
        plan=planned['plan'];output=plan['output'] if plan else {}
        data=dict(nodeId=n['id'],resultVersionId=plan['sourceResultVersionId'] if plan else value['resultVersionId'],canRender=planned['canRender'],reason=planned['reason'],
            delivery=delivery,frames=frames,width=output.get('width',scene['width'] if scene else 0),height=output.get('height',scene['height'] if scene else 0),
            durationSeconds=to_seconds(scene['duration']) if scene else 0,inputFingerprint=plan['inputFingerprint'] if plan else None,changeCursor=state['changeCursor'])
        result=self.bridge._result('motion_plan',data=data)
        if planned['canRender']:
            payload['resultVersionId']=plan['sourceResultVersionId']
            snapshot=dict(scope='motion_plan',projectId=pid,nodeId=n['id'],expectedVersions=planned['expectedVersions'],
                context=dict(delivery=delivery,payload=payload,inputFingerprint=plan['inputFingerprint']))
            result['basisRef']=self.bridge._save_basis(pid,rid,snapshot,planned['expectedVersions'],[])
        return result

    def submission_result(self,pid,rid,run,command,link,receipt,*,wait_result=None):
        require(receipt['outcome']=='accepted' and len(receipt['jobIds'])==1,'AGENT_RECORD_MISMATCH','动效输出须返回唯一正式任务。')
        name=next(k for k,v in WRITES.items() if v==command['command'])
        with self.ledger.store.transaction() as db:call=self.ledger.store.record(db,rid,link['callId'],'tool_call')
        args=self.bridge.registry.arguments(name,call['intent']['arguments']);requested=args.get('wait',True)
        self.ledger.link_job(pid,rid,call['id'],command['operationId'],waiting=requested)
        waits=self.waits(rid,call['id'])
        if wait_result is None and waits and waits[0]['state']!='waiting':wait_result=waits[0]['result']
        task=wait_result['tasks'][0] if wait_result else None
        if task is None:
            try:task=self.bridge.tasks.views(pid,receipt['jobIds'])[0][0]
            except ContractError:pass
        data=dict(nodeId=command['payload']['nodeId'],jobId=receipt['jobIds'][0],submitted=True,waitingRequested=requested,detailRef=link['id'],task=task if wait_result is None else None,waitResult=wait_result)
        location=None
        if task and task['status']=='succeeded' and task['outputs']:
            output=task['outputs'][0]
            if output['nodeId']:location={k:output[k] for k in ['nodeId','resultVersionId','assetId']}
        return self.bound_submission(run,self.bridge._result(name,data=data,operation=command['operationId'],location=location))
