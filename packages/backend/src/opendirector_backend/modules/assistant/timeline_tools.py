"""Bounded timeline facts and frozen public-command evidence, independent of UI/CLI."""
from collections import Counter
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP
from opendirector_contracts import ContractError
from .rules import fingerprint,require
from .tool_reads import node_view,cursor_encode,cursor_decode
from .tools import TOOLS
from .submitted_jobs import SubmittedJobs
from ..timeline.rules import TICKS,FRAME,SAMPLE,MAX_INTEGER
from ..timeline.service import entries

READS={'timeline_get','timeline_plan','history_status'}
WRITES={'timeline_create':'timeline.create','timeline_edit':'timeline.edit','history_undo':'history.undo','history_redo':'history.redo','timeline_render':'timeline.render'}


def seconds(value,quantum):
    """Decimal input -> nearest valid playback unit, ties toward later time."""
    raw=Decimal(str(value))*TICKS
    require(0<=raw<=MAX_INTEGER,'INVALID_TIMELINE_TIME','时间超出时间线支持范围。')
    return int((raw/quantum).to_integral_value(rounding=ROUND_HALF_UP))*quantum


def to_seconds(ticks):return ticks/TICKS


def render_payload(args):
    """Use the same normalized request for initial submission and recovery."""
    return dict(nodeId=args['nodeId'],delivery=args.get('delivery','video_node'))


def projection(value):
    doc,sub=value['document'],value['subtitle'];data=doc['data'];rows=[]
    tracks=[dict(trackId=data['visualTrack']['id'],kind='visual',index=0,clipCount=len(data['visualTrack']['clips']),volume=data['visualTrack'].get('volume',1),muted=data['visualTrack'].get('muted',False))]
    tracks.append(dict(trackId=data['motionTrack']['id'],kind='motion',index=0,clipCount=len(data['motionTrack']['clips']),volume=None,muted=None))
    tracks += [dict(trackId=t['id'],kind='audio',index=i,clipCount=len(t['clips']),volume=t['volume'],muted=t['muted']) for i,t in enumerate(data['audioTracks'])]
    tracks.append(dict(trackId=sub['id'],kind='subtitle',index=0,clipCount=len(sub['data']['cues']),volume=None,muted=None))
    owners={c['id']:(t['id'],i) for t in [data['visualTrack'],data['motionTrack'],*data['audioTracks']] for i,c in enumerate(t['clips'])}
    owners.update({c['id']:(sub['id'],i) for i,c in enumerate(sub['data']['cues'])})
    material=list(entries(data,sub['data']));counts=Counter(c['source']['nodeId'] for c,_,_,_ in material if c.get('source'))
    for clip,_,kind,start in material:
        span=clip['end']-start if kind=='text' else clip['durationFrames']*FRAME if kind in {'image','color'} else clip['sourceOut']-clip['sourceIn']
        if kind=='video':span=((span+FRAME-1)//FRAME)*FRAME
        source=clip.get('source',{});tid,index=owners[clip['id']]
        rows.append(dict(clipId=clip['id'],trackId=tid,index=index,kind=kind,startSeconds=to_seconds(start),endSeconds=to_seconds(start+span),durationSeconds=to_seconds(span),
            sourceInSeconds=to_seconds(clip['sourceIn']) if 'sourceIn' in clip else None,sourceOutSeconds=to_seconds(clip['sourceOut']) if 'sourceOut' in clip else None,
            assetId=clip.get('asset',{}).get('assetId'),sourceNodeId=source.get('nodeId'),sourceResultVersionId=source.get('resultVersionId'),sourceUseCount=counts[source['nodeId']] if source else 0,
            text=clip.get('text'),volume=clip.get('volume'),muted=clip.get('muted'),transform=deepcopy(clip.get('transform'))))
    summary=dict(node=node_view(value['node']),documentId=doc['id'],documentRevision=doc['revision'],subtitleDocumentId=sub['id'],subtitleRevision=sub['revision'],
        output=deepcopy(data['output']),durationSeconds=to_seconds(value['duration']),capabilities=deepcopy(value['capabilities']),tracks=tracks,
        history=dict(undoAvailable=bool(data['undoStack']),redoAvailable=bool(data['redoStack'])),changeCursor=value['changeCursor'])
    return summary,rows


class TimelineTools(SubmittedJobs):
    def __init__(self,bridge):self.bridge=bridge;self.ledger=bridge.ledger

    def query(self,pid,key,args):return self.bridge.reads.query(pid,key,args)

    def read(self,pid,rid,run,name,args):
        if name=='history_status':
            data=self.query(pid,'history.status',{});result=self.bridge._result(name,data=data,basis='00000000-0000-4000-8000-000000000000')
            self.bridge._checked_result(run,result)
            result['basisRef']=self.bridge._save_basis(pid,rid,dict(scope='canvas_history',projectId=pid,status=deepcopy(data)),[],[])
            return result
        value=self.query(pid,'timeline.get',dict(nodeId=args['nodeId']));snapshot=None
        scope=dict(tool=name,nodeId=args['nodeId'],clipId=args.get('clipId'),trackId=args.get('trackId'))
        cursor=cursor_decode(scope,args.get('cursor'));offset=cursor.get('after',0)
        require(isinstance(offset,int) and not isinstance(offset,bool) and offset>=0,'AGENT_CURSOR_INVALID','无效时间线续读位置。')
        require(not cursor or cursor['changeCursor']==value['changeCursor'],'SNAPSHOT_CHANGED','时间线查询期间工程已变化，请重新读取。')
        if name=='timeline_get':
            summary,rows=projection(value)
            if 'clipId' in args:rows=[r for r in rows if r['clipId']==args['clipId']]
            if 'trackId' in args:rows=[r for r in rows if r['trackId']==args['trackId']]
            if args.get('clipId'):require(bool(rows),'NOT_FOUND','片段不在当前时间线。')
            if args.get('trackId'):require(any(t['trackId']==args['trackId'] for t in summary['tracks']),'NOT_FOUND','轨道不在当前时间线。')
            plan=None
        else:
            public=self.query(pid,'timeline.plan',dict(nodeId=args['nodeId']))
            require(public['changeCursor']==value['changeCursor'],'SNAPSHOT_CHANGED','编排与计划读取基线不同，请重新读取。')
            plan=public['plan'];rows=[]
            for group,kind in [('visual',None),('motion','motion'),('audio','audio'),('subtitles','text')]:
                for item in plan[group]:rows.append(dict(clipId=item['clipId'],kind=kind or item['kind'],nativeAudio=item.get('native',False),startSeconds=to_seconds(item['start']),endSeconds=to_seconds(item['end']),available=item['available']))
            summary=dict(nodeId=args['nodeId'],fingerprint=plan['fingerprint'],output=plan['output'],durationSeconds=to_seconds(plan['duration']),visualEndSeconds=to_seconds(plan['visualEnd']),
                matchingOutputs=deepcopy(public['matchingOutputs']),canRender=bool(plan['duration']) and not plan['issues'] and not value['node']['locked'],issueCount=len(plan['issues']),changeCursor=value['changeCursor'])
        limit=args.get('limit',5)
        while True:
            page=deepcopy(rows[offset:offset+limit]);next_offset=offset+len(page)
            data=dict(**summary,items=page,totalItems=len(rows),nextCursor=cursor_encode(scope,next_offset if next_offset<len(rows) else None,value['changeCursor']))
            if plan is not None:data['issues']=[dict(code=i['code'],message=i['message'],clipId=i.get('clipId')) for i in plan['issues'][:limit]]
            usable=not value['node']['locked'] and (plan is None or data['canRender'])
            result=self.bridge._result(name,data=data,basis='00000000-0000-4000-8000-000000000000' if usable else None)
            try:self.bridge._checked_result(run,result)
            except ContractError as error:
                if error.code!='AGENT_RECORD_TOO_LARGE' or limit<=1:raise
                limit=max(1,limit//2);continue
            if usable:snapshot=dict(scope='timeline_current' if plan is None else 'timeline_plan',projectId=pid,nodeId=args['nodeId'],expectedVersions=value['expectedVersions'],context=deepcopy(data),planFingerprint=plan['fingerprint'] if plan else None)
            result['basisRef']=self.bridge._save_basis(pid,rid,snapshot,value['expectedVersions'],[]) if snapshot else None
            return result

    def basis(self,pid,rid,args,scope='timeline_current'):
        with self.ledger.store.transaction() as db:value=self.ledger.store.record(db,rid,args['basisRef'],'read_basis')
        require(value['projectId']==pid and value['fingerprint']==fingerprint({k:value[k] for k in ['objectVersions','selections','snapshot']}),'AGENT_BASIS_INVALID','时间线依据身份或指纹不符。')
        try:self.bridge.registry.catalog.validate(TOOLS+'TimelineBasisSnapshot',value['snapshot'])
        except ContractError:raise ContractError('AGENT_BASIS_INVALID','请读取当前时间线，不能混用其他节点或工具依据。') from None
        snap=value['snapshot']
        require(snap['projectId']==pid and snap['nodeId']==args['nodeId'] and snap['scope']==scope and snap['expectedVersions']==value['objectVersions'],'AGENT_BASIS_INVALID','时间线依据与目标、用途或版本条件不符。')
        return value

    def source(self,pid,rid,reference,nid):
        value=self.bridge._node_basis(pid,rid,reference,nid);node=value['snapshot']['node']
        require(node['kind'] in {'text','image','video','audio','motion'} and node['currentResultVersionId'] is not None,'TIMELINE_SOURCE_UNAVAILABLE','需要具有正式内容的文本、图片、视频、音频或动效来源。')
        self.fixed_source(pid,rid,nid,node['currentResultVersionId'])
        versions=[dict(objectType='node',id=nid,revision=node['revision'])]
        if node['kind']=='motion':
            current=self.query(pid,'motion.get',dict(nodeId=nid,scope='working',includeBundle=False))
            require(versions[0] in current['expectedVersions'],'VERSION_CONFLICT','源动效在读取后已变化。')
            require(not current['working']['dirty'] and not current['working']['conflict'],'MOTION_PUBLISH_REQUIRED','动效有未发布或冲突草稿，请先明确保存正式版本再入轨。')
            versions=current['expectedVersions']
        return node,versions

    def operation(self,pid,rid,args,basis):
        intent=deepcopy(args['operation']);key=intent['key'];ctx=basis['snapshot']['context'];versions=deepcopy(basis['objectVersions'])
        allowed={'add','add_asset','source.update','source.remove','remove','reorder','move','duration','trim','split','trim_left','trim_right','subtitle.edit','subtitle.time','track.add','track.remove','track.reorder','volume','transform','undo','redo'}
        require(key in allowed,'TIMELINE_OPERATION_UNSUPPORTED','此操作尚未接入。')
        clip=None;kind=None
        if 'clipId' in intent:
            clip=next((c for c in ctx['items'] if c['clipId']==intent['clipId']),None)
            require(clip is not None,'AGENT_BASIS_INVALID','请通过 timeline_get 读取目标片段后再修改。');kind=clip['kind']
        if key=='add':
            source,source_versions=self.source(pid,rid,intent.pop('sourceBasisRef'),intent['sourceNodeId']);kind=source['kind']
            versions.extend(v for v in source_versions if v not in versions)
            intent['sourceResultVersionId']=source['currentResultVersionId']
        elif key=='source.update':
            require(clip['sourceNodeId'] is not None,'AGENT_BASIS_INVALID','片段没有固定来源。')
            source,source_versions=self.source(pid,rid,intent.pop('sourceBasisRef'),clip['sourceNodeId'])
            versions.extend(v for v in source_versions if v not in versions)
        elif key=='add_asset':
            used=next((c for c in ctx['items'] if c['assetId']==intent['assetId']),None)
            require(used is not None,'AGENT_BASIS_INVALID','只能重复加入当前已读取的时间线素材版本。');kind=used['kind']
        elif key=='source.remove':
            used=next((c for c in ctx['items'] if c['sourceNodeId']==intent['sourceNodeId']),None)
            require(used is not None and used['sourceUseCount']==intent['confirmedCount'],'IMPACT_CHANGED','来源使用数量与已读取依据不符。')
        if key in {'add','add_asset'}:
            require(not ('startSeconds' in intent and kind in {'image','video'}) and not ('index' in intent and kind not in {'image','video'}) and not ('trackId' in intent and kind!='audio'),'TIMELINE_OPERATION_UNSUPPORTED',f'来源类型为 {kind}：画面不能传 startSeconds 或 trackId；动效和文本不能传 index 或 trackId；音频不能传 index。请省略不适用字段。')
            if 'index' in intent:require(intent['index']<=ctx['tracks'][0]['clipCount'],'SOURCE_OUT_OF_BOUNDS','画面插入位置超出轨道。')
        if key=='reorder':require(kind in {'image','video'} and intent['index']<ctx['tracks'][0]['clipCount'],'SOURCE_OUT_OF_BOUNDS','画面排序位置无效。')
        if intent.get('trackId'):
            track=next((t for t in ctx['tracks'] if t['trackId']==intent['trackId']),None)
            require(track is not None and (track['kind']=='audio' or key=='volume' and track['kind']=='visual'),'AGENT_BASIS_INVALID','指定轨道不在读取依据或不支持该操作。')
            if key=='track.reorder':require(intent['index']<sum(t['kind']=='audio' for t in ctx['tracks']),'SOURCE_OUT_OF_BOUNDS','音轨排序位置无效。')
        quantum=SAMPLE if kind=='audio' else FRAME
        times={'startSeconds':'start','endSeconds':'end','durationSeconds':'duration','sourceInSeconds':'sourceIn','sourceOutSeconds':'sourceOut','positionSeconds':'position'}
        for field,target in times.items():
            if field in intent:intent[target]=seconds(intent.pop(field),quantum)
        return intent,versions

    def envelope(self,pid,rid,call_id,name,args):
        from uuid import UUID,uuid5
        from .placement import position
        if name=='timeline_render':
            basis=self.basis(pid,rid,args,'timeline_plan');ctx=basis['snapshot']['context']
            require(ctx['canRender'] and ctx['issueCount']==0,'TIMELINE_RENDER_UNAVAILABLE','当前播放计划不允许导出。')
            current=self.query(pid,'timeline.plan',dict(nodeId=args['nodeId']))['plan']
            require(current['fingerprint']==basis['snapshot']['planFingerprint'] and not current['issues'],'INPUT_CHANGED','播放计划已变化或存在素材问题，请重新检查。')
            versions=basis['objectVersions'];payload=render_payload(args)
        elif name in {'history_undo','history_redo'}:
            status=self.history_basis(pid,rid,args)['snapshot']['status'];direction=name.removeprefix('history_');entry=status[direction]
            require(entry['available'] and entry['actionId']==args['actionId'],'HISTORY_ORDER','只能执行已读取的下一项画布撤销或重做。')
            versions=[];payload=dict(actionId=args['actionId'],historyRevision=status['revision'])
        elif name=='timeline_create':
            state=self.bridge.reads.snapshot(pid);anchor=args.get('anchor');versions=[]
            if anchor:
                basis=self.bridge._node_basis(pid,rid,anchor['basisRef'],anchor['nodeId']);n=basis['snapshot']['node']
                versions=[dict(objectType='node',id=n['id'],revision=n['revision']),*basis['snapshot']['groupVersions']]
            payload=dict(position=position(state,self.bridge.nodes.get('timeline'),anchor['nodeId'] if anchor else None))
            if 'title' in args:payload['title']=args['title']
        else:
            basis=self.basis(pid,rid,args);operation,versions=self.operation(pid,rid,args,basis);payload=dict(nodeId=args['nodeId'],operation=operation)
        value=dict(contractVersion=1,projectId=pid,operationId=str(uuid5(UUID(call_id),'public-operation/0')),command=WRITES[name],expectedVersions=versions,payload=payload)
        self.bridge.commands.catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/Command',value)
        return value

    def write(self,pid,rid,call_id,run,name,args):
        from uuid import UUID,uuid5
        from opendirector_backend.kernel.commands import request_fingerprint
        with self.ledger.store.transaction() as db:links=[v for v in self.ledger._records(db,rid,'operation_link') if v['callId']==call_id]
        command=deepcopy(links[0]['envelope']) if links else self.envelope(pid,rid,call_id,name,args)
        if links:
            require(len(links)==1 and command['operationId']==str(uuid5(UUID(call_id),'public-operation/0')) and command['projectId']==pid and command['command']==WRITES[name],
                'AGENT_RECORD_MISMATCH','原时间线操作身份不符。')
            if name=='timeline_render':
                basis=self.basis(pid,rid,args,'timeline_plan')
                require(command['payload']==render_payload(args) and command['expectedVersions']==basis['objectVersions'],'AGENT_RECORD_MISMATCH','原渲染与固定编排依据不符。')
            elif name=='timeline_edit':
                basis=self.basis(pid,rid,args);op,versions=self.operation(pid,rid,args,basis)
                require(command['payload']==dict(nodeId=args['nodeId'],operation=op) and command['expectedVersions']==versions,'AGENT_RECORD_MISMATCH','原时间线操作与固定读取依据不符。')
            elif name in {'history_undo','history_redo'}:
                status=self.history_basis(pid,rid,args)['snapshot']['status'];direction=name.removeprefix('history_')
                require(status[direction]['actionId']==args['actionId'] and command['payload']==dict(actionId=args['actionId'],historyRevision=status['revision']) and command['expectedVersions']==[],'AGENT_RECORD_MISMATCH','原撤销／重做操作与读取依据不符。')
            elif name=='timeline_create':require(command['payload'].get('title')==args.get('title'),'AGENT_RECORD_MISMATCH','原时间线名称不符。')
            require(not links[0].get('recoveryEvidence') or links[0]['recoveryEvidence']['requestFingerprint']==request_fingerprint(command),'AGENT_RECORD_MISMATCH','原操作核对指纹不符。')
        link=self.ledger.prepare_operation(pid,rid,call_id,sub_index=0,envelope=command)
        if link['status']!='settled':
            self.ledger.dispatch_operation(pid,rid,link['id'])
            try:
                receipt=self.bridge.commands.submit(command,origin='agent');self.ledger.settle_operation(pid,rid,link['id'],receipt)
            except Exception:
                self.ledger.mark_operation_unknown(pid,rid,link['id'])
                return self.bridge._result(name,'unknown',operation=command['operationId'],code='AGENT_RECONCILIATION_REQUIRED',message='原时间线操作已派发，先核对原操作，不重复提交。')
        else:receipt=link['receipt']
        return self.receipt_result(pid,rid,run,name,command,link,receipt)

    def receipt_result(self,pid,rid,run,name,command,link,receipt):
        if receipt['outcome']=='rejected':return self.bridge._result(name,'rejected',code=receipt['error']['code'],message=receipt['error']['message'],operation=command['operationId'])
        if name=='timeline_render':return self.submission_result(pid,rid,run,command,link,receipt)
        require(receipt['outcome']=='applied','AGENT_RECORD_MISMATCH','时间线编辑应返回正式保存回执。')
        if name in {'history_undo','history_redo'}:
            with self.ledger.store.transaction() as db:call=self.ledger.store.record(db,rid,link['callId'],'tool_call')
            args=self.bridge.registry.arguments(name,call['intent']['arguments']);status=self.history_basis(pid,rid,args)['snapshot']['status']
            return self.bridge._result(name,data=dict(actionId=command['payload']['actionId'],detailRef=link['id'],nodeIds=status[name.removeprefix('history_')]['nodeIds']),operation=command['operationId'])
        nid=receipt['location']['nodeId'];state=self.bridge.reads.snapshot(pid)
        doc_versions=[v for v in state['documentVersions'] if v['ownerNodeId']==nid and v['operationId']==command['operationId']]
        unchanged=not receipt['changes']
        if unchanged:
            versions={(v['id'],v['revision']) for v in command['expectedVersions'] if v['objectType']=='editor_document'}
            doc_versions=[v for v in state['documentVersions'] if (v['documentId'],v['documentRevision']) in versions]
        doc=next(v for v in doc_versions if v['kind']=='timeline');sub=next(v for v in doc_versions if v['kind']=='subtitle')
        node=next((n for n in state['nodes'] if n['id']==nid),None);title=node['title'] if node else command['payload'].get('title','时间线')
        if name=='timeline_create':data=dict(nodeId=nid,title=title,documentVersionId=doc['id'],subtitleVersionId=sub['id'],detailRef=link['id'])
        else:
            operation=command['payload']['operation'];actual={}
            for key,target in [('start','startSeconds'),('end','endSeconds'),('sourceIn','sourceInSeconds'),('sourceOut','sourceOutSeconds'),('position','positionSeconds'),('duration','durationSeconds')]:
                if key in operation:actual[target]=to_seconds(operation[key])
            data=dict(nodeId=nid,title=title,documentVersionId=doc['id'],subtitleVersionId=sub['id'],documentRevision=doc['documentRevision'],subtitleRevision=sub['documentRevision'],noChange=unchanged,detailRef=link['id'],operation=deepcopy(operation),actualTimes=actual)
        return self.bridge._result(name,data=data,operation=command['operationId'],location=dict(nodeId=nid,resultVersionId=None,assetId=None))


    def history_basis(self,pid,rid,args):
        with self.ledger.store.transaction() as db:value=self.ledger.store.record(db,rid,args['basisRef'],'read_basis')
        require(value['projectId']==pid and value['fingerprint']==fingerprint({k:value[k] for k in ['objectVersions','selections','snapshot']}),'AGENT_BASIS_INVALID','画布历史依据身份或指纹不符。')
        try:self.bridge.registry.catalog.validate(TOOLS+'HistoryBasisSnapshot',value['snapshot'])
        except ContractError:raise ContractError('AGENT_BASIS_INVALID','请先读取 history_status，时间线撤销不能混用画布历史。') from None
        require(value['snapshot']['projectId']==pid and value['snapshot']['status']['projectId']==pid,'AGENT_BASIS_INVALID','历史依据属于其他工程。')
        return value


    def submission_result(self,pid,rid,run,command,link,receipt,*,wait_result=None):
        require(receipt['outcome']=='accepted' and len(receipt['jobIds'])==1,'AGENT_RECORD_MISMATCH','正式导出必须返回唯一 Job。')
        with self.ledger.store.transaction() as db:call=self.ledger.store.record(db,rid,link['callId'],'tool_call')
        args=self.bridge.registry.arguments('timeline_render',call['intent']['arguments']);requested=args.get('wait',True)
        self.ledger.link_job(pid,rid,call['id'],command['operationId'],waiting=requested)
        waits=self.waits(rid,call['id'])
        if wait_result is None and waits and waits[0]['state']!='waiting':wait_result=waits[0]['result']
        task=None
        if wait_result:task=wait_result['tasks'][0]
        else:
            try:task=self.bridge.tasks.views(pid,receipt['jobIds'])[0][0]
            except ContractError:pass
        data=dict(nodeId=command['payload']['nodeId'],jobId=receipt['jobIds'][0],submitted=True,waitingRequested=requested,detailRef=link['id'],task=task if wait_result is None else None,waitResult=wait_result)
        if command['payload']['delivery']=='video_node':
            from ..jobs.render_products import video_node_id
            data['outputNodeId']=video_node_id(receipt['jobIds'][0],'timeline_render')
        location=None
        if task and task['outputs']:
            output=task['outputs'][0];location=dict(nodeId=data['nodeId'],resultVersionId=output['resultVersionId'],assetId=output['assetId'])
        return self.bound_submission(run,self.bridge._result('timeline_render',data=data,operation=command['operationId'],location=location))
