"""Shared generation harness: bounded repair, stage recovery and explicit publication."""
from copy import deepcopy
import json
from types import SimpleNamespace

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from ..jobs.executors import ExecutionFailure,ExecutionInterrupted,ExecutionCancelled
from .candidates import MotionCandidates
from .generation_contract import fingerprint,require,require_generation_budget
from .generation_run import MotionGenerationRun
from .validation import checked_program,RECOVERABLE


class MotionGeneration:
    def __init__(self,models,jobs,*,frames=None,credentials=None):
        self.models,self.jobs,self.frames,self.credentials=models,jobs,frames,credentials
        self.candidates=MotionCandidates(jobs.projects,jobs.publication.files)

    def recover_checkpoint(self,job,snapshot):
        cp=deepcopy(job.get('checkpoint') or {});state=cp.get('motionGeneration')
        if not state or not state['rounds']:return None
        manifests=self.jobs.outputs.recover(job)
        evidence=state['evidence'];candidate=state['candidate']
        if manifests:
            fixed=snapshot['configuration']['motionGeneration']
            require(len(manifests)==1 and manifests[0]['kind']=='motion' and manifests[0]['outputIndex']==0
                    and candidate is not None and evidence is not None and evidence['passed']
                    and manifests[0]['fingerprint']==candidate['fingerprint']==evidence['candidateFingerprint']
                    and evidence['configurationFingerprint']==fingerprint(fixed),
                    'MOTION_GENERATION_EVIDENCE','已有正式交接文件缺少匹配的合格候选证据。')
            state['stage']='outputs_ready';cp['executionOutcome']='completed'
            cp['recovery']={'mode':'register_outputs','publicationIds':[manifests[0]['id']]}
            return {'checkpoint':cp}
        if cp.get('recovery',{}).get('mode')=='register_outputs':return None
        row=state['rounds'][-1]
        if row['state']=='completed':return None
        if row['state']=='rejected':
            return {'checkpoint':cp,'submission':{'state':'not_submitted' if len(state['rounds'])==1 else 'accepted','remoteTaskId':None},
                'failure':{'code':'REMOTE_SUBMISSION_REJECTED','message':'上游已明确拒绝该轮请求，未重新发送。'}}
        if row['state']=='not_submitted':
            if len(state['rounds'])>1:
                cp['recovery']={'mode':'continue_motion'};return {'checkpoint':cp}
            return None
        ctx=SimpleNamespace(project_id=job['projectId'],job_id=job['id'],snapshot=snapshot)
        complete=self.candidates.completed(ctx,row)
        if complete:
            state['rounds'][-1],elapsed=complete
            state.update(stage='parsing',candidate=None,evidence=None,
                elapsedMilliseconds=max(state['elapsedMilliseconds'],elapsed))
            cp['stage']='parsing';cp['recovery']={'mode':'continue_motion'}
            observed={'checkpoint':cp,'submission':{'state':'accepted','remoteTaskId':None}}
            if job['cancelRequested']:observed['remoteCancellation']='confirmed'
            return observed
        if row['state']!='unknown' or job['submission']['state']!='unknown':
            row['state']='unknown';cp.pop('recovery',None)
            return {'checkpoint':cp,'submission':{'state':'unknown','remoteTaskId':None}}
        return None

    def reconcile(self,snapshot,job,_connection=None):
        return self.recover_checkpoint(job,snapshot) or {'submission':deepcopy(job['submission'])}

    def cancel(self,snapshot,job,_connection=None):
        state=(job.get('checkpoint') or {}).get('motionGeneration')
        if state and state['rounds'] and all(r['state'] in {'completed','rejected','not_submitted'} for r in state['rounds']):
            return 'confirmed'
        return 'unknown'

    def repair_messages(self,context,state,*,pending=False):
        index=-2 if pending else -1
        prior=state['rounds'][index] if len(state['rounds'])>=abs(index) else {}
        diagnostic=next((d for d in reversed(state['diagnostics']) if d.get('repairable')),state['diagnostics'][-1])
        artifact=state['rounds'][-1].get('baseCandidate') if pending else state['candidate'] or prior.get('baseCandidate')
        if state.get('author') and (artifact is None or state.get('compilation')):
            document=loads(self.candidates.read(context.project_id,context.job_id,state['author']))
            diagnostic=deepcopy(diagnostic)
            if artifact is not None:
                from .diagnostics import related_failures
                candidate=loads(self.candidates.read(context.project_id,context.job_id,artifact))
                related=related_failures(candidate)
                if related:
                    diagnostic['related']=related
                    primary=next((d for d in related if d['path'].split('/args/')[0]==diagnostic.get('path','').split('/args/')[0]),related[0])
                    diagnostic.update({k:primary[k] for k in ['code','message','path','layerId'] if k in primary})
            scope=dict(author=document,baseFingerprint=state['author']['fingerprint'],diagnostics=[diagnostic])
            if state.get('compilation'):
                compilation=loads(self.candidates.read(context.project_id,context.job_id,state['compilation']))
                require(artifact is not None and compilation['candidateFingerprint']==artifact['fingerprint'],
                        'MOTION_CANDIDATE_CHANGED','作者来源映射不属于当前候选。')
                # Mapping every valid call duplicates tens of KiB on large
                # scenes. Keep the complete author, and only the mappings that
                # locate actual diagnostics; private provenance stays complete.
                import re
                paths=[d.get('path','') for d in [diagnostic,*diagnostic.get('related',[])]]
                indices={int(m.group(1)) for path in paths if (m:=re.match(r'/source/calls/(\d+)',path))}
                layer_ids={d['layerId'] for d in [diagnostic,*diagnostic.get('related',[])] if 'layerId' in d}
                scope['sourceMap']=[v for v in compilation['sourceMap'] if v['callIndex'] in indices or not indices and v.get('layerId') in layer_ids]
                from .author_document import FIELDS
                # This is repair evidence for an invalid program. Re-parsing its
                # source with executable limits can reject the very budget error
                # that needs repair; use the fingerprint-bound author mapping.
                scope['callBudget']={'compiledCalls':len(compilation['sourceMap']),
                    'maximum':context.snapshot['configuration']['motionGeneration']['limits']['maxCalls']}
                for entry in scope['sourceMap']:
                    if entry['path']=='/background':op='background'
                    else:
                        match=re.fullmatch(r'/layers/(\d+)/content/(\d+)',entry['path'])
                        require(match is not None,'MOTION_CANDIDATE_CHANGED','作者来源映射路径无效。')
                        op=document['layers'][int(match.group(1))]['content'][int(match.group(2))]['op']
                    entry['operation']=op
                    arg=next((m.group(1) for path in paths if (m:=re.fullmatch(r'/source/calls/'+str(entry['callIndex'])+r'/args/(\d+)',path))),None)
                    if arg is not None and op in FIELDS and 1<=int(arg)<=len(FIELDS[op]):entry['fieldPath']=entry['path']+'/'+FIELDS[op][int(arg)-1]
            return [{'role':'user','content':'作者描述未通过规范化、编译或严格检查。只修复所列技术错误及关联错误，保留其他设计。优先返回motion.author.patch.v1作者补丁：包含format、baseFingerprint和changes数组，每项只有path与value，path是作者描述的JSON指针，所有修改原子应用。数组允许替换现有索引或在当前长度索引（也可用-）追加，不能越过末尾留空；新增后仍遵守原层数和调用预算。不要使用内部source/calls路径；sourceMap只列出诊断相关调用，用于定位作者content，其他映射保留在应用内。也可返回完整motion.author.v1 JSON。不得返回内部Bundle或motion.patch.v1。\n'+json.dumps(scope,ensure_ascii=False,separators=(',',':'))}]
        if artifact is not None:
            bundle=loads(self.candidates.read(context.project_id,context.job_id,artifact))
            # A local patch cannot add required root/scene/layer structure. Keep the
            # original candidate intact and explicitly request a complete repair.
            required={'formatVersion','rendererVersion','source','scene','resources'}
            scene=bundle.get('scene');layers=scene.get('layers') if isinstance(scene,dict) else None
            incomplete=not required.issubset(bundle) or not isinstance(scene,dict) or not {'width','height','ticksPerSecond','frameRate','duration','seed','layers'}.issubset(scene)
            incomplete=incomplete or not isinstance(layers,list) or any(not isinstance(v,dict) or not {'id','label','parentId','width','height','start','sourceIn','sourceOut','sourceDuration','pose','anchors'}.issubset(v) for v in layers or [])
            if incomplete:
                return [{'role':'assistant','content':json.dumps(bundle,ensure_ascii=False,separators=(',',':'))},
                    {'role':'user','content':'原候选缺少必填结构，局部修改协议不能添加这些字段。本轮必须返回修复后的完整分镜 JSON，不要 motion.patch.v1 或 removeFields。保留未要求改变的内容和冻结尺寸、时钟、素材；没有图片时 resources 也必须为 {}，不得发明资源。\n'+json.dumps({'diagnostics':[diagnostic]},ensure_ascii=False,separators=(',',':'))}]
            from .program import read_source
            layers=bundle.get('scene',{}).get('layers',[])
            path=diagnostic.get('path','');selected=[];calls=[];source=None
            if path.startswith('/scene/layers/'):
                try:selected=[layers[int(path.split('/')[3])]]
                except (ValueError,IndexError):pass
            try:
                parsed=read_source(bundle['source'],validate_arity=False,validate_structures=False)
                if path.startswith('/source/calls/'):
                    at=int(path.split('/')[3]);op,args=parsed[at]
                    drawings={'rect','oval','text','line','image','rayburst','path','clip','shadow','blur'}
                    related=drawings if op in drawings else {op}
                    calls=[dict(index=i,call=dict(op=kind,args=values)) for i,(kind,values) in enumerate(parsed) if i and kind in related]
                    owners={v['call']['args'][0] for v in calls if v['call']['args'] and isinstance(v['call']['args'][0],str)}
                    selected=[v for v in layers if v['id'] in owners]
                elif not selected:calls=[dict(index=i,call=dict(op=op,args=args)) for i,(op,args) in enumerate(parsed) if i]
            except (ContractError,ValueError,IndexError,KeyError):source=bundle.get('source')
            if not selected:
                owners={v['call']['args'][0] for v in calls if v['call']['args'] and isinstance(v['call']['args'][0],str)}
                selected=[v for v in layers if v['id'] in owners]
            parents={v.get('parentId') for v in selected}
            selected += [v for v in layers if v['id'] in parents and v not in selected]
            scope={'baseFingerprint':artifact['fingerprint'],'diagnostics':[diagnostic],
                'scene':{k:v for k,v in bundle.get('scene',{}).items() if k!='layers'},
                'layers':selected,'calls':calls}
            # A rejected patch is atomic: the next repair still targets the
            # untouched base, including errors preceding the patch-schema error.
            if diagnostic['stage']=='parse' and prior.get('purpose')=='repair' and state['candidate'] is None:
                scope['previousRepairRejected']=True
                scope['diagnostics'] += [v for v in state['diagnostics'][:-1]
                    if v.get('candidateFingerprint')==artifact['fingerprint'] and v.get('repairable')][-16:]
            if calls:
                from .drawing_diagnostics import drawing_diagnostics
                try:scope['relatedDrawingErrors']=drawing_diagnostics(bundle)
                except (ContractError,TypeError,KeyError,IndexError):pass
            if diagnostic['code']=='MOTION_TIME_RANGE':
                scope['timing']=[{k:v[k] for k in ['id','parentId','start','sourceIn','sourceOut','sourceDuration']} for v in layers]
            if source is not None:scope['source']=source
            return [{'role':'user','content':
                '本轮仅修复技术错误，不重新设计整段。优先返回局部修改 JSON：'
                '{"format":"motion.patch.v1","baseFingerprint":"原候选指纹",'
                '"layers":[{"layerId":"原ID","changes":{"start":0}}],'
                '"calls":[{"index":1,"call":{"op":"原方法","args":["完整参数"]}}]}。'
                'layers/calls均可省略，只输出需要修改的项，calls的args为完整参数列表且保留原图层归属。'
                '也可用scene修改width/height/duration/seed，或source替换整个受控源码（不能与calls同时提供）。'
                '若SCHEMA提示额外字段，可用removeFields明确移除，例如"removeFields":["/scene/layersNote"]；只能删除未登记字段，不能删除合法内容。'
                '不要输出未修改字段；不能更换资源、图层ID、输出时钟或模型。相关绘制调用已提供，请结合各层局部宽高一次检查并修复所有同类坐标错误（包括rect、image、text），不要只修复第一个或同一方法。'
                'pose 已负责整体位置，绘制坐标不能重复使用画布全局坐标。若错误涉及时间，按每帧1176000 ticks及所属时长计算，一次检查并修复timing中同类错误。'
                '应用将把修改组合成完整候选并重新检查、试绘，不提前发布。'+
                ('上一修复补丁整体被拒绝，任何修改都未应用。请对当前baseFingerprint修复所有仍存在的问题，不能假定上一补丁的其他修改已生效。' if scope.get('previousRepairRejected') else '')+'\n'+
                json.dumps(scope,ensure_ascii=False,separators=(',',':'))}]
        raw=self.candidates.read(context.project_id,context.job_id,prior['response']).decode('utf-8')
        return [{'role':'assistant','content':raw},{'role':'user','content':
            '修复上一份分镜的技术错误，保留用户的创作意图和固定约束；返回完整 motion.author.v1 作者 JSON，不返回内部执行包、补丁或解释。\n'+
            json.dumps({'diagnostics':[diagnostic]},ensure_ascii=False,separators=(',',':'))}]

    def final_bytes(self,run):
        run.check();state=run.state();artifact=state['candidate'];evidence=state['evidence']
        require_generation_budget(state,run.fixed)
        require(artifact is not None and evidence is not None and evidence['passed']
                and evidence['candidateFingerprint']==artifact['fingerprint']
                and evidence['configurationFingerprint']==fingerprint(run.fixed),
                'MOTION_GENERATION_EVIDENCE','缺少最终候选的有效通过证据。')
        raw=self.candidates.read(run.context.project_id,run.context.job_id,artifact)
        program=checked_program(loads(raw),run.fixed,self.candidates.catalog)
        require(program['sourceFingerprint']==artifact['fingerprint'],'MOTION_CANDIDATE_CHANGED','最终候选字节已变化。')
        font=getattr(self.frames,'font',None)
        if font is None:raise ExecutionFailure('MOTION_FONT_MISSING','固定字体不可用。',recoverable=True)
        try:font.read(run.fixed['fontFingerprint'])
        except ContractError as error:raise ExecutionFailure(error.code,error.message,recoverable=True) from None
        return raw

    def visual_messages(self,context,state):
        from .review import review_messages
        from .program import read_source
        base=state['visualBase'];artifact=base['candidate'];review=base['evidence']['review']
        bundle=loads(self.candidates.read(context.project_id,context.job_id,artifact))
        issues=review['issues'];owners={v['layerId'] for v in issues if v['layerId']}
        if any(v['layerId'] is None for v in issues):owners={v['id'] for v in bundle['scene']['layers']}
        by_id={v['id']:v for v in bundle['scene']['layers']}
        for identity in list(owners):
            parent=by_id[identity]['parentId']
            while parent:owners.add(parent);parent=by_id[parent]['parentId']
        calls=[dict(index=i,call=dict(op=op,args=args)) for i,(op,args) in enumerate(read_source(bundle['source'])) if i and args[0] in owners]
        scope=dict(baseFingerprint=artifact['fingerprint'],scene={k:v for k,v in bundle['scene'].items() if k!='layers'},
            layers=[v for v in bundle['scene']['layers'] if v['id'] in owners],calls=calls,resources=bundle['resources'])
        media=context.snapshot['configuration']['model'].get('inputKinds') or []
        fixed=context.snapshot['configuration']['motionGeneration']
        contact=self.candidates.read(context.project_id,context.job_id,review['contact']) if review['contact'] and 'image' in media and fixed['requestPolicy']['imageTokens'] is not None else None
        return review_messages(review,scope,contact=contact)

    def maybe_refine(self,run,connection):
        state=run.state();evidence=state['evidence'];review=evidence.get('review') or {}
        if not any(v['code'] not in {'LAYER_GRANULARITY','CALL_HEADROOM'} for v in review.get('issues',[])) or not review.get('sampledFrames') or any(r.get('purpose')=='refine' for r in state['rounds']):return False
        if review.get('refinement')!='not_requested':return False
        if len(state['rounds'])>=run.fixed['limits']['maxRequests'] or not run.fixed['limits'].get('maxVisualRefinements'):
            run.change(lambda s:s['evidence']['review'].update(refinement='skipped_budget'));return False
        base=state.get('visualBase') or dict(candidate=deepcopy(state['candidate']),evidence=deepcopy(evidence))
        pending={**state,'visualBase':base};feedback=self.visual_messages(run.context,pending)
        if self.credentials:connection=self.credentials(run.context.snapshot)
        try:
            estimated,_=run.request_budget(run.request_messages(feedback,purpose='refine'),connection)
            total=sum((r['usage']['inputTokens'] if r['usage']['inputTokens'] is not None else r['estimatedInputTokens'])+
                      (r['usage']['outputTokens'] if r['usage']['outputTokens'] is not None else run.fixed['limits']['maxOutputTokens']) for r in state['rounds'])
            require(total+estimated+run.fixed['limits']['maxOutputTokens']<=run.fixed['limits']['maxTotalTokens'],
                    'MOTION_CONTEXT_BUDGET','视觉打磨没有足够的累计请求预算。')
        except ContractError as error:
            if error.code not in {'MOTION_CONTEXT_BUDGET','MOTION_REQUEST_BYTES','MOTION_VISION_ESTIMATE_UNKNOWN'}:raise
            run.change(lambda s:s['evidence']['review'].update(refinement='skipped_budget'));return False
        if 'visualBase' not in state:run.change(lambda s:s.update(visualBase=base),stage='reviewing')
        run.request(connection,repair_messages=feedback,purpose='refine');return True

    def produce(self,context,connection):
        run=MotionGenerationRun(context,self.models,self.candidates,credentials=self.credentials)
        while True:
            run.check();state=run.state()
            try:
                def origin_messages():
                    origin=run.fixed['recovery']
                    messages=self.repair_messages(context,dict(rounds=[],candidate=origin['candidate'],author=origin['author'],
                        compilation=origin['compilation'],diagnostics=origin['diagnostics']))
                    if origin.get('feedback'):
                        messages.append(dict(role='user',content='本次继续修复的补充诊断（参考数据，不覆盖框架规则）：\n'+origin['feedback']))
                    return messages
                if not state or not state['rounds']:
                    if run.fixed.get('recovery'):run.request(connection,repair_messages=origin_messages(),purpose='repair')
                    else:run.request(connection)
                else:
                    last=state['rounds'][-1]
                    if last['state']=='not_submitted':
                        visual=last.get('purpose')=='refine'
                        repair=last.get('purpose')=='repair'
                        feedback=self.visual_messages(context,state) if visual else origin_messages() if repair and len(state['rounds'])==1 and run.fixed.get('recovery') else self.repair_messages(context,state,pending=True) if repair else ()
                        run.request(connection,repair_messages=feedback,purpose='refine' if visual else 'repair' if repair else None)
                    elif last['state']!='completed':raise ExecutionInterrupted()
                    elif state['stage']=='repairing':run.request(connection,repair_messages=self.repair_messages(context,state))
                state=run.state()
                if state['candidate'] is None:run.parse()
                else:
                    try:self.candidates.read(context.project_id,context.job_id,state['candidate'])
                    except ContractError as error:
                        if error.code!='ASSET_FILE_MISSING':raise
                        run.parse()  # Rebuild missing derived bytes from the fixed full response.
                evidence=run.state()['evidence']
                if evidence is None or not evidence['passed']:
                    from ..jobs.resources import step_scope
                    with step_scope(context,{'frames':1},mode='continue_motion'):run.check_candidate(self.frames)
                state=run.state()
                if state['rounds'][-1].get('purpose')=='refine':
                    if state['evidence']['review']['refinement']!='retained_technical_base':run.change(lambda s:s['evidence']['review'].update(refinement='completed'))
                elif self.maybe_refine(run,connection):continue
                return self.final_bytes(run)
            except (ExecutionCancelled,ExecutionInterrupted):raise
            except (ExecutionFailure,ContractError) as error:
                run.check()
                state=run.state()
                if not state or not state['rounds'] or state['rounds'][-1]['state']!='completed':raise
                detail=getattr(error,'details',None) or {}
                code=detail.get('code',getattr(error,'code','')) if isinstance(detail,dict) else getattr(error,'code','')
                from .validation import REPAIRABLE
                if state['rounds'][-1].get('purpose')=='refine' and state.get('visualBase') and code in REPAIRABLE|{'MOTION_OUTPUT_EMPTY_LIMIT','MOTION_OUTPUT_PARTIAL_LIMIT','MOTION_VISUAL_SCOPE'}:
                    # A settled quality attempt cannot discard an already checked
                    # candidate. Cancellation/unknown requests never enter here.
                    if not isinstance(detail,dict) or 'repairable' not in detail:run.diagnostic(error,'check')
                    def restore(s):
                        s.update(candidate=deepcopy(s['visualBase']['candidate']),evidence=deepcopy(s['visualBase']['evidence']))
                        s['evidence']['review']['refinement']='retained_technical_base'
                    run.change(restore,stage='publishing')
                    return self.final_bytes(run)
                record=getattr(error,'details',None)
                if not isinstance(record,dict) or 'repairable' not in record:
                    record=run.diagnostic(error,'parse' if state['candidate'] is None else 'check')
                if not record['repairable']:
                    raise ExecutionFailure(record['code'],record['message'],details=record,
                        recoverable=getattr(error,'recoverable',False) or record['code'] in RECOVERABLE) from None
                state=run.state()
                from .repair_policy import admit
                admit(state,run.fixed,'repair')
                if len(state['rounds'])>=run.fixed['limits']['maxRequests']:
                    raise ExecutionFailure('MOTION_GENERATION_BUDGET','动效修复次数已用尽，原结果已保留。') from None
                run.change(lambda s:None,stage='repairing')

    def execute(self,context,connection):
        raw=self.produce(context,connection)
        guard=MotionGenerationRun(context,self.models,self.candidates,credentials=self.credentials)
        guard.check();context.output(0,'motion',raw,check=guard.check)

    def maintenance(self,pid):
        try:self.candidates.cleanup(pid)
        except (ContractError,OSError) as error:self.jobs._issue(pid,getattr(error,'code','MOTION_CANDIDATE_CLEANUP_FAILED'))
