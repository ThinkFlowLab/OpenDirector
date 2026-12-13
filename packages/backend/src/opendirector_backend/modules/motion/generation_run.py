"""One execution attempt of a motion generation Job; not registered until complete."""
import asyncio
from copy import deepcopy
import json
import re
from time import monotonic
from uuid import uuid4
import rfc8785

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from ..assistant.context_budget import ContextBudget
from ..jobs.executors import ExecutionFailure,ExecutionInterrupted,ExecutionCancelled
from ..projects.service import utc_now
from .authoring import messages
from .generation_contract import require,require_generation_budget,fingerprint,PROMPT_VERSION,CAPABILITY_VERSION
from .validation import checked_program,probe_frames,REPAIRABLE,RECOVERABLE
from .candidates import digest


class MotionGenerationRun:
    def __init__(self,context,models,candidates,*,credentials=None):
        self.context,self.models,self.files,self.credentials=context,models,candidates,credentials
        self.fixed=context.snapshot['configuration']['motionGeneration']
        self.clock=monotonic()

    def state(self):return deepcopy((self.context.job().get('checkpoint') or {}).get('motionGeneration'))

    def check(self,*,resource_wait=0):
        job=self.context.job();state=(job.get('checkpoint') or {}).get('motionGeneration')
        settled=bool(state and state['rounds']) and all(r['state'] in {'completed','rejected','not_submitted'} for r in state['rounds'])
        if job['cancelRequested'] and settled and job['submission']['state']!='not_submitted' and job['remoteCancellation']!='confirmed':
            self.context.confirm_cancel()
        self.context.check_stop()
        elapsed=(state['elapsedMilliseconds'] if state else 0)+max(0,monotonic()-self.clock-resource_wait)*1000
        if elapsed>self.fixed['limits']['taskTimeoutSeconds']*1000:
            raise ExecutionFailure('MOTION_GENERATION_TIMEOUT','动效生成的累计执行耗时超过预算。')

    def change(self,mutate,*,stage=None,top=None):
        now=monotonic();delta=max(0,int((now-self.clock)*1000))
        def update(job):
            cp=self.context.coordinator._checkpoint(job,stage or job['phase'])
            state=cp.get('motionGeneration') or {'policyVersion':self.fixed['policyVersion'],'startedAt':utc_now(),
                'elapsedMilliseconds':0,'stage':'requesting','rounds':[],'candidate':None,'evidence':None,'diagnostics':[]}
            if not state['rounds'] and self.fixed.get('recovery'):
                for key in ['author','compilation']:state[key]=deepcopy(self.fixed['recovery'][key])
            state['elapsedMilliseconds']+=delta
            timings=state.setdefault('stageMilliseconds',{})
            previous=state['stage'];timings[previous]=timings.get(previous,0)+delta
            mutate(state)
            if stage:state['stage']=stage;job['phase']='motion_'+stage
            cp['motionGeneration']=state
            if state['rounds'] and (state['rounds'][-1]['state']=='completed' or
                    len(state['rounds'])>1 and state['rounds'][-1]['state']=='not_submitted'):
                cp['recovery']={'mode':'continue_motion'}
            elif cp.get('recovery',{}).get('mode')=='continue_motion':cp.pop('recovery',None)
            job['checkpoint']=cp
            if top:job['submission']={'state':top,'remoteTaskId':None}
        result=self.context.coordinator._change(self.context.project_id,self.context.job_id,'progress',update,context=self.context)
        self.clock=now;return result

    def request_budget(self,payload,connection):
        budget=ContextBudget(connection,working_tokens=self.fixed['limits']['maxInputTokens'],
            output_tokens=self.fixed['limits']['maxOutputTokens'])
        policy=self.fixed['requestPolicy']
        wire_bytes=len(json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode('utf-8'))+4096
        require(wire_bytes<=policy['maxRequestBytes'],'MOTION_REQUEST_BYTES','动效请求传输大小超过预算，请减少参考图片；未压缩或删除原素材。')
        projection=deepcopy(payload);media=0
        for message in projection:
            if isinstance(message['content'],list):
                for block in message['content']:
                    if block['type']=='image_url':
                        block['image_url']['url']='fixed-image-reference';media+=1
        require(not media or policy['imageTokens'] is not None,'MOTION_VISION_ESTIMATE_UNKNOWN',
            '该动效模型尚无已核实的图片预算策略，请选择已支持图片估算的模型。')
        measure=budget.measure(projection)
        visual=media*(policy['imageTokens'] or 0);total=measure['estimatedInputTokens']+visual
        require(total<=budget.input_limit,'MOTION_CONTEXT_BUDGET',
            f'动效输入估算超限：文本 {measure["estimatedInputTokens"]}、图片预留 {visual}、上限 {budget.input_limit} token；请减少参考或缩短提示词。')
        return total,dict(textTokens=measure['estimatedInputTokens'],imageTokens=visual,imageCount=media,
            requestBytes=wire_bytes,inputTokenLimit=budget.input_limit,imageEstimateSource=policy['imageEstimateSource'])

    def request_messages(self,repair_messages=(),*,purpose=None):
        spatial=True;state=self.state()
        if repair_messages and state:
            artifact=state['candidate'] or (state['rounds'][-1].get('baseCandidate') if state['rounds'] else None)
            if artifact:
                base=loads(self.files.read(self.context.project_id,self.context.job_id,artifact))
                from .program import read_source
                try:spatial='spatialPolicy' in base or any(op in {'viewport','object','spatial'} for op,_ in read_source(base['source'],validate_arity=False))
                except (ContractError,KeyError):pass
        stage=purpose or ('repair' if repair_messages else None)
        author_repair=bool(repair_messages and stage!='refine' and state and
            (state.get('author') and state.get('compilation') or
             not (state.get('candidate') or (state['rounds'][-1].get('baseCandidate') if state['rounds'] else None))))
        if repair_messages and stage!='refine' and not state and self.fixed.get('recovery'):
            origin=self.fixed['recovery']
            author_repair=bool(origin['author'] and (origin['compilation'] or not origin['candidate']))
        return [*messages(self.context,include_media=not bool(repair_messages),include_motion_base=not bool(repair_messages),include_spatial=spatial,stage=stage,author_output=author_repair),*deepcopy(list(repair_messages))]

    def request(self,connection,*,repair_messages=(),purpose=None):
        if self.credentials:connection=self.credentials(self.context.snapshot)
        waiting=monotonic()
        from ..jobs.resources import model_scope
        with model_scope(self.context,connection,mode='continue_motion'):
            self.clock+=monotonic()-waiting
            return self._request(connection,repair_messages=repair_messages,purpose=purpose)

    def _request(self,connection,*,repair_messages=(),purpose=None):
        self.check()
        if self.fixed['promptVersion']!=PROMPT_VERSION or self.fixed['capabilityVersion']!=CAPABILITY_VERSION:
            raise ExecutionFailure('MOTION_AUTHORING_CHANGED','冻结的生成能力与当前应用不同，未重新发送模型请求。',recoverable=True)
        if self.credentials:connection=self.credentials(self.context.snapshot)
        from .request_policy import request_policy
        if self.fixed.get('requestPolicy')!=request_policy(connection):
            raise ExecutionFailure('MOTION_REQUEST_POLICY_CHANGED','冻结的动效请求策略不可执行，未重新发送模型请求。',recoverable=True)
        payload=self.request_messages(repair_messages,purpose=purpose)
        try:estimated,measurement=self.request_budget(payload,connection)
        except ContractError as error:raise ExecutionFailure(error.code,error.message) from None
        request_fingerprint=fingerprint(dict(messages=payload,requestPolicy=self.fixed['requestPolicy'],outputTokens=self.fixed['limits']['maxOutputTokens']))
        state=self.state()
        pending=state['rounds'][-1] if state and state['rounds'] and state['rounds'][-1]['state']=='not_submitted' else None
        if not pending:
            from .repair_policy import admit
            admit(state or {},self.fixed,purpose or ('repair' if repair_messages else 'generate'))
        if state:
            require(not state['rounds'] or state['rounds'][-1]['state']=='completed' or pending is not None,
                    'MOTION_GENERATION_REQUEST_UNKNOWN','前轮请求尚未确定完成，未重新发送。')
            require_generation_budget(state,self.fixed)
            require(pending is not None or len(state['rounds'])<self.fixed['limits']['maxRequests'],'MOTION_GENERATION_BUDGET','动效生成请求次数已用尽。')
        previous=(state['rounds'][:-1] if pending else state['rounds']) if state else []
        reserved=sum((r['usage']['inputTokens'] if r['usage']['inputTokens'] is not None else r['estimatedInputTokens'])+
                     (r['usage']['outputTokens'] if r['usage']['outputTokens'] is not None else self.fixed['limits']['maxOutputTokens']) for r in previous)
        require(reserved+estimated+self.fixed['limits']['maxOutputTokens']<=self.fixed['limits']['maxTotalTokens'],
                'MOTION_GENERATION_BUDGET','累计预算不足以预留下一轮模型输出，未提交新请求。')
        row=pending or {'round':len(state['rounds']) if state else 0,'requestId':str(uuid4()),'executionId':self.context.execution_id,
             'estimatedInputTokens':estimated,'state':'not_submitted','response':None,'finishReason':None,
             'usage':{'inputTokens':None,'outputTokens':None}}
        if not pending:
            row.update(budget=measurement,purpose=purpose or ('repair' if repair_messages else 'generate'),requestFingerprint=request_fingerprint)
            base=(state['candidate'] or (state['rounds'][-1].get('baseCandidate') if state['rounds'] else None)) if state and repair_messages else self.fixed.get('recovery',{}).get('candidate') if repair_messages else None
            if base is not None:row['baseCandidate']=deepcopy(base)
            if row['purpose']=='repair':
                base_author=(state or {}).get('author') or self.fixed.get('recovery',{}).get('author')
                if base_author is not None:row['baseAuthor']=deepcopy(base_author)
        if pending:
            require(pending['estimatedInputTokens']==estimated and pending.get('requestFingerprint')==request_fingerprint,
                    'MOTION_GENERATION_POLICY','恢复的请求与原准备内容不一致，未重新发送。')
        else:self.change(lambda s:(s['rounds'].append(deepcopy(row)),s.update(candidate=None,evidence=None)),stage='requesting')
        self.check()
        def transition(value,*,top=None):self.change(lambda s:s['rounds'][-1].update(state=value),top=top)
        transition('submitting',top='submitting' if self.context.job()['submission']['state']=='not_submitted' else None)
        requested_at=monotonic()
        async def consume():
            chunks=[];size=0;finish='';usage={}
            def accepted():transition('accepted',top='accepted')
            async with asyncio.timeout(self.fixed['limits']['requestTimeoutSeconds']):
                async for frame in self.models.adapter.stream(connection,payload,on_response=accepted,
                        output_tokens=self.fixed['limits']['maxOutputTokens'],request_policy=self.fixed['requestPolicy']):
                    # The watcher fences/cancels the stream independently of token rate.
                    # Avoid cloning the whole project for every reasoning/content token.
                    delta=frame['delta']
                    if delta.get('tool_calls') or delta.get('function_call'):
                        raise ExecutionFailure('MODEL_TOOL_CALL_UNSUPPORTED','动效生成不接受工具调用。')
                    content=delta.get('content') or '';size+=len(content.encode('utf-8'))
                    if size>self.fixed['limits']['maxResponseBytes']:
                        raise ExecutionFailure('MOTION_RESPONSE_BUDGET','模型响应超过动效预算，已停止读取；远端结果尚未确定。')
                    chunks.append(content);finish=frame['finishReason'] or finish;usage.update(frame['usage'])
            def count(key):
                value=usage.get(key)
                return value if isinstance(value,int) and not isinstance(value,bool) and 0<=value<=9007199254740991 else None
            result=''.join(chunks).encode('utf-8')
            observed={'inputTokens':count('prompt_tokens'),'outputTokens':count('completion_tokens'),'contentBytes':len(result)}
            details=usage.get('completion_tokens_details')
            if isinstance(details,dict):
                value=details.get('reasoning_tokens')
                if isinstance(value,int) and not isinstance(value,bool) and 0<=value<=9007199254740991:observed['reasoningTokens']=value
            return result,finish,observed
        async def stream():
            async def watch():
                while True:self.check();await asyncio.sleep(.05)
            consumer=asyncio.create_task(consume());watcher=asyncio.create_task(watch())
            try:
                done,_=await asyncio.wait((consumer,watcher),return_when=asyncio.FIRST_COMPLETED)
                if watcher in done:return await watcher
                return await consumer
            finally:
                consumer.cancel();watcher.cancel()
                await asyncio.gather(consumer,watcher,return_exceptions=True)
        try:
            raw,finish,usage=asyncio.run(stream())
            self.context.coordinator.running_job(self.context)
            artifact=self.files.put(self.context.project_id,self.context.job_id,raw,token=row['requestId'])
            complete={**row,'state':'completed','response':artifact,'finishReason':finish or None,'usage':usage,
                      'elapsedMilliseconds':max(0,int((monotonic()-requested_at)*1000))}
            elapsed=self.state()['elapsedMilliseconds']+max(0,int((monotonic()-self.clock)*1000))
            self.files.receipt(self.context,complete,elapsed)
            self.change(lambda s:s['rounds'].__setitem__(-1,complete),stage='parsing',top='accepted')
            require_generation_budget(self.state(),self.fixed)
            self.check()
            return artifact
        except BaseException as error:
            current=self.state()['rounds'][-1]
            if current['state'] not in {'completed','rejected'}:
                rejected=isinstance(error,ContractError) and error.code=='REMOTE_SUBMISSION_REJECTED'
                self.change(lambda s:s['rounds'][-1].update(state='rejected' if rejected else 'unknown',
                    finishReason='REMOTE_SUBMISSION_REJECTED' if rejected else None),top=None if rejected else 'unknown')
            if isinstance(error,ContractError):raise ExecutionFailure(error.code,error.message) from None
            if isinstance(error,TimeoutError):raise ExecutionFailure('MODEL_TIMEOUT','动效模型请求超时，未自动重新发送。') from None
            raise

    def parse(self):
        self.check();state=self.state();row=state['rounds'][-1]
        require(row['state']=='completed' and row['response'] is not None,'MOTION_GENERATION_RESPONSE_MISSING','缺少完整模型响应。')
        raw=self.files.read(self.context.project_id,self.context.job_id,row['response'])
        if row['finishReason']=='length':
            code='MOTION_OUTPUT_EMPTY_LIMIT' if not raw.strip() else 'MOTION_OUTPUT_PARTIAL_LIMIT'
            raise ExecutionFailure(code,'动效输出预算已耗尽'+('且没有正文' if not raw.strip() else '，正文未完成')+'；已保留原请求与响应，未按相同策略自动重发。')
        if row['finishReason']!='stop':raise ExecutionFailure('MODEL_OUTPUT_INCOMPLETE','模型未正常完成分镜输出。')
        text=raw.decode('utf-8').strip().removeprefix('\ufeff').strip()
        if not text:raise ExecutionFailure('MODEL_OUTPUT_EMPTY','模型未返回分镜内容。')
        match=re.fullmatch(r'```(?:json)?\s*\n(.*?)\n```',text,re.S|re.I)
        if match:text=match[1].strip()
        try:
            bundle=loads(text.encode('utf-8'))
            require(isinstance(bundle,dict),'MOTION_PACKAGE_INVALID','模型应返回完整分镜 JSON 对象。')
        except ContractError as error:raise ExecutionFailure('MOTION_PACKAGE_INVALID',error.message) from None
        if row.get('purpose')=='refine':
            require(bundle.get('format')=='motion.patch.v1','MOTION_VISUAL_SCOPE','视觉打磨仅接受绑定基础的局部修改。')
        from .author_document import FORMAT,COMPILER,PATCH_FORMAT,compile_author,apply_author_patch
        if bundle.get('format')==PATCH_FORMAT:
            require(row.get('purpose')=='repair' and row.get('baseAuthor') is not None,
                    'MOTION_PATCH_BASE','作者补丁缺少固定的作者基础。')
            base=loads(self.files.read(self.context.project_id,self.context.job_id,row['baseAuthor']))
            bundle=apply_author_patch(base,bundle,self.files.catalog)
        if row.get('purpose')!='refine' and row.get('baseCandidate') is None:
            require(bundle.get('format')==FORMAT,'MOTION_PACKAGE_INVALID','首次生成须返回当前作者描述，不直接输出内部执行包。')
        compilation=None
        if bundle.get('format')==FORMAT:
            require(self.fixed.get('authorFormat')==FORMAT and self.fixed.get('authorCompiler')==COMPILER,
                    'MOTION_AUTHORING_CHANGED','作者协议与冻结编译器不一致。')
            author=self.files.put(self.context.project_id,self.context.job_id,rfc8785.dumps(bundle))
            self.change(lambda s:s.update(author=author,compilation=None))
            result=compile_author(bundle,self.fixed['output'],self.fixed['resources'],
                                  catalog=self.files.catalog,spatial_policy=self.fixed.get('spatialPolicy'))
            bundle=result.pop('bundle')
            compilation=self.files.put(self.context.project_id,self.context.job_id,rfc8785.dumps(result))
        if bundle.get('format')=='motion.patch.v1':
            require(row.get('baseCandidate') is not None,'MOTION_PATCH_BASE','局部修复缺少冻结的原候选。')
            from .patching import apply_patch
            base=loads(self.files.read(self.context.project_id,self.context.job_id,row['baseCandidate']))
            bundle=apply_patch(base,bundle,self.files.catalog)
            if row.get('purpose')=='refine':
                from .review import validate_visual_scope
                validate_visual_scope(base,bundle,state['visualBase']['evidence']['review'])
        artifact=self.files.put(self.context.project_id,self.context.job_id,rfc8785.dumps(bundle))
        self.change(lambda s:s.update(candidate=artifact,evidence=None,compilation=compilation),stage='checking')
        return bundle

    def diagnostic(self,error,stage,*,frame=None):
        detail=getattr(error,'details',None)
        detail=detail if isinstance(detail,dict) else {}
        code=detail.get('code') or getattr(error,'code','MOTION_CHECK_FAILED')
        if not detail and (str(code).startswith('ASSET_') or code in {'MOTION_INPUT_CHANGED','MOTION_RESOURCE_INVALID','MOTION_FONT_MISSING','MOTION_FONT_CHANGED'}):stage='resource'
        record={'stage':detail.get('stage',stage),'code':str(code)[:128],
            'message':str(detail.get('message') or getattr(error,'message',str(error)))[:2048],
            'repairable':code in REPAIRABLE,
            'candidateFingerprint':(self.state().get('candidate') or {}).get('fingerprint')}
        state=self.state();record['round']=state['rounds'][-1]['round']
        if state.get('author'):record['authorFingerprint']=state['author']['fingerprint']
        if state.get('author') and (stage=='parse' and code=='SCHEMA_VALIDATION_FAILED' or code=='MOTION_SOURCE_BUDGET'):
            from .diagnostics import author_failures
            author=loads(self.files.read(self.context.project_id,self.context.job_id,state['author']))
            related=author_failures(author,self.fixed['limits']['maxDiagnostics'],self.files.catalog)
            if related:record['related']=related
            if code=='MOTION_SOURCE_BUDGET':
                count=next((v for v in related if v.get('field')=='totalCalls'),None)
                if count:
                    record.update({key:count[key] for key in ['message','path','field','expected','actual']})
        if state.get('candidate') and stage=='check':
            from .diagnostics import related_failures
            bundle=loads(self.files.read(self.context.project_id,self.context.job_id,state['candidate']))
            related=related_failures(bundle,self.fixed['limits']['maxDiagnostics'],self.files.catalog)
            if related:record['related']=[*record.get('related',[]),*related][:self.fixed['limits']['maxDiagnostics']]
        path=getattr(error,'path','')
        if path:record['path']=path[:256]
        for key in ['layerId','resourceId','frame','field','expected','actual']:
            if key in detail:record[key]=detail[key]
        if frame is not None and 'frame' not in record:record['frame']=frame
        self.change(lambda s:s.update(diagnostics=[*s['diagnostics'],record][-self.fixed['limits']['maxDiagnostics']:]))
        return record

    def check_candidate(self,frames):
        self.check();state=self.state();artifact=state['candidate']
        require(artifact is not None,'MOTION_GENERATION_RESPONSE_MISSING','缺少待检查候选。')
        bundle=loads(self.files.read(self.context.project_id,self.context.job_id,artifact))
        started=monotonic()
        try:
            program=checked_program(bundle,self.fixed,self.files.catalog)
            require(program['sourceFingerprint']==artifact['fingerprint'],'MOTION_CANDIDATE_CHANGED','候选与检查输入不一致。')
            require(monotonic()-started<=self.fixed['limits']['checkTimeoutSeconds'],'MOTION_CHECK_TIMEOUT','候选检查超过预算。')
        except ContractError as error:
            record=self.diagnostic(error,'check')
            raise ExecutionFailure(record['code'],record['message'],details=record,
                recoverable=record['code'] in RECOVERABLE) from None
        self.change(lambda s:s.update(evidence=None),stage='probing')
        deadline=None;parent=self.context;run=self;waiting_at=monotonic()
        class ProbeContext:
            project_id=parent.project_id;job_id=parent.job_id
            # A candidate session has its own native ownership directory. Parent
            # Job fencing remains in check_stop; no child Job is created.
            execution_id=str(uuid4());snapshot=parent.snapshot
            coordinator=parent.coordinator
            def resource_acquired(self):
                nonlocal deadline
                if deadline is None:
                    # Capacity wait is not time spent executing the candidate.
                    run.clock+=monotonic()-waiting_at
                    deadline=monotonic()+run.fixed['limits']['probeTimeoutSeconds']
            def check_stop(self):
                if deadline is None:run.check(resource_wait=monotonic()-waiting_at)
                else:run.check()
                if deadline is not None and monotonic()>deadline:raise ExecutionFailure('MOTION_PROBE_TIMEOUT','候选试绘超过预算。',recoverable=True)
            def wait(self,seconds):
                self.check_stop()
                try:parent.wait(min(seconds,max(0,deadline-monotonic())) if deadline is not None else seconds)
                except ExecutionInterrupted:
                    self.check_stop();raise
                self.check_stop()
        from .review import ReviewFrames,review_program
        review=review_program(program,self.context.snapshot['resolvedInputs']);capture=ReviewFrames(program['scene']['duration']//1176000)
        selected=probe_frames(program,self.fixed['limits']['maxProbeFrames']);hashes={};at=None
        from .pixel_consistency import compare_frames
        repeats=[selected[-1],selected[0],selected[len(selected)//2]];originals={};repeat_checks=[]
        try:
            probe=ProbeContext()
            with frames.session(probe,candidate=bundle) as surface:
                probe.resource_acquired()
                for at in [*selected,selected[-1],selected[0],selected[len(selected)//2]]:
                    raw=surface.frame(at);identity=digest(raw)
                    capture.add(at,raw)
                    if at in hashes:
                        repeat_checks.append(compare_frames(originals[at],raw,at))
                    if at in repeats and at not in originals:originals[at]=raw
                    hashes[at]=identity
            self.check()
        except (ExecutionCancelled,ExecutionInterrupted):raise
        except (ContractError,ExecutionFailure,OSError) as error:
            record=self.diagnostic(error,'draw',frame=at)
            raise ExecutionFailure(record['code'],record['message'],details=record,
                recoverable=record['code'] in RECOVERABLE) from None
        evidence={'candidateFingerprint':artifact['fingerprint'],'configurationFingerprint':fingerprint(self.fixed),
            'rendererVersion':self.fixed['rendererVersion'],'checkerVersion':self.fixed['checkerVersion'],
            'frames':selected,'passed':True,'repeatChecks':repeat_checks}
        contact=capture.finish(review)
        if contact:review['contact']=self.files.put(self.context.project_id,self.context.job_id,contact)
        evidence['review']=review
        self.change(lambda s:s.update(evidence=evidence),stage='publishing')
        return bundle
