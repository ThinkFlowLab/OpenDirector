"""Host-prepared background execution and public admission, independent of UI."""
import asyncio
import json
import time
from copy import deepcopy
from threading import Event, RLock, Thread
from uuid import uuid4

from opendirector_contracts import ContractError
from .engine import RunExecution
from .rules import ASSISTANT, FINAL, fingerprint, require
from . import sdk
from .recovery import Reconciler


class AgentRuntime:
    def __init__(self, ledger, bridge, models, *, capacity=4, budget=None, skills=None, context_options=None):
        self.ledger, self.bridge, self.models = ledger, bridge, models
        self.capacity, self.budget = capacity, budget
        self.skills=skills
        self.context_options=context_options
        self.lock = RLock()
        self.close_lock = RLock()
        self.thread = self.loop = None
        self.ready = Event()
        self.load_error = None
        self.closing = False
        self.owned = {}
        self.owner_id = str(uuid4())
        self.reconciler = Reconciler(ledger,bridge)
        self.recovery_thread = None
        self.recovery_stop = Event()

    def _worker(self):
        try:
            sdk.load()
            with self.lock:
                # Import can outlive an interrupted/expired startup wait. A
                # stopped owner must never acquire a new execution loop later.
                if self.closing:
                    self.ready.set()
                    return
                self.loop = asyncio.new_event_loop()
                asyncio.set_event_loop(self.loop)
        except Exception as error:
            self.load_error = error if isinstance(error, ContractError) else ContractError(
                'AGENT_ENGINE_UNAVAILABLE', '无法初始化助手，请检查运行环境后重新启动工作台。')
            self.ready.set()
            return
        try:
            # Readiness means the loop has actually started, not merely that
            # its object exists. stop() may safely be queued before this runs.
            self.loop.call_soon(self.ready.set)
            self.loop.run_forever()
        finally:
            self.loop.run_until_complete(self.loop.shutdown_asyncgens())
            self.loop.run_until_complete(self.loop.shutdown_default_executor())
            self.loop.close()

    def prepare(self, *, timeout=30):
        with self.lock:
            require(not self.closing, 'HOST_STOPPING', '宿主正在停止。')
            if self.thread is None:
                self.thread = Thread(target=self._worker, name='opendirector-agent', daemon=True)
                self.thread.start()
        deadline = time.monotonic()+timeout
        while not self.ready.wait(min(.05,max(0,deadline-time.monotonic()))):
            with self.lock:
                require(not self.closing, 'HOST_STOPPING', '宿主正在停止。')
            require(time.monotonic()<deadline, 'AGENT_ENGINE_UNAVAILABLE', '助手初始化尚未完成，请稍后重新检查；尚未接受运行。')
        with self.lock:
            require(not self.closing, 'HOST_STOPPING', '宿主正在停止。')
            if self.load_error:
                raise self.load_error

    def availability_error(self):
        """Observe readiness without loading the SDK, reading models or retrying."""
        with self.lock:
            if self.closing:
                return ContractError('HOST_STOPPING', '宿主正在停止。')
            if self.load_error:
                return self.load_error
            if not self.ready.is_set() or self.loop is None or not self.loop.is_running():
                return ContractError('AGENT_ENGINE_UNAVAILABLE', '助手初始化尚未完成，请稍后重新检查；尚未接受运行。')
        return None

    def _checked(self, name, value):
        try:
            return self.ledger.store.validate(name, value)
        except ContractError as error:
            raise ContractError(error.code, 'Agent 请求不符合公共契约，请检查字段。', error.path) from None

    def create_session(self, request):
        self._checked('SessionCreateRequest', request)
        session = self.ledger.create_session(request['projectId'], request['title'])
        return dict(contractVersion=1, projectId=request['projectId'], session=session)

    def _existing(self, request):
        with self.ledger.store.transaction() as db:
            row = db.execute('SELECT value FROM runs WHERE request_id=?', (request['input']['requestId'],)).fetchone() if db else None
            if not row:
                return None
            import json
            run = json.loads(row[0])
        require(run['projectId'] == request['input']['projectId'] and run['inputFingerprint'] == fingerprint(request['input'])
                and run['authorization']['mode'] == request['mode']
                and (request['modelId'] is None or run['model']['modelId'] == request['modelId']),
                'AGENT_REQUEST_ID_REUSED', '原 requestId 已用于不同的输入、模型或权限。')
        return run

    def _model(self, model_id):
        state = self.models.generation_state()
        model_id = model_id or state['defaultModelIds']['text']
        row = next((row for row in state['models'] if row['id'] == model_id), None)
        require(row is not None, 'MODEL_CONFIG_NOT_FOUND', '请先配置并选择对话与文本模型。')
        require(row['kind'] == 'text', 'MODEL_KIND_MISMATCH', 'Agent 仅使用对话与文本模型。')
        config = self.models.config(model_id)
        self.models.adapter.headers(config)
        require(config['modelRevision'] == row['revision'] and config['id'] == row['connectionId'],
                'MODEL_CONFIGURATION_CHANGED', '模型配置已变化，请重新提交。')
        return dict(modelId=row['id'], connectionId=row['connectionId'], modelRevision=row['revision'],
                    providerId=row['providerId'], modelName=row['modelName']), config

    def _references(self, request, config):
        from ..models.media_inputs import accepts_media
        from .media import validate_media, read_content
        pid = request['projectId']
        snapshots=[]
        # Use the same public content and history facts as the tool bridge.
        # No arbitrary path, temporary node, or another node's result identity.
        for reference in request['references']:
            _state, node, result, asset = self.bridge.reads.node_context(pid, reference['nodeId'])
            if reference['resultVersionId'] is not None:
                detail=self.bridge.reads.queries.execute(dict(contractVersion=1, projectId=pid, query='node.result_detail',
                    payload=dict(nodeId=node['id'], resultVersionId=reference['resultVersionId'])))
                result,asset=detail['result'],detail['asset']
            if asset:self.bridge.reads.asset_entry(pid,asset['id'])
            snapshot=dict(scope='input_reference',nodeId=node['id'],title=node['title'],kind=node['kind'],
                resultVersionId=result['id'] if result else None,assetId=asset['id'] if asset else None,
                fingerprint=asset['fingerprint'] if asset else None,selectionRevision=node['selectionRevision'],
                contentAccess='text' if node['kind']=='text' else 'node_facts')
            if asset and node['kind'] in {'image','video'} and asset['kind']==node['kind'] and accepts_media(config,asset['kind']):
                snapshot.update(contentAccess=asset['kind'],metadata=deepcopy(asset['metadata']))
            snapshots.append(snapshot)
        media=[s for s in snapshots if s['contentAccess'] in {'image','video'}]
        validate_media(config,media)
        # Invalid explicit media fails before acceptance; the browser retains
        # its whole draft. Never pretend that a filename supplies media content.
        for snapshot in media:read_content(self.bridge.reads,pid,snapshot)
        return snapshots

    def submit(self, request, *, origin='internal', expected_model=None):
        self._checked('SubmitRequest', request)
        from .composer import check_parts
        check_parts(request['input'])
        require(request['input']['text'].strip(), 'INVALID_ARGUMENT', '请输入消息。')
        self.ledger._project(request['input']['projectId'])
        with self.lock:
            existing = self._existing(request)
            if existing:
                return dict(contractVersion=1, projectId=existing['projectId'], run=existing)
        # Prepare before durable acceptance: missing SDK never leaves a queued
        # Run that has no executor. Heavy import is off the HTTP event loop.
        self.prepare()
        model, config = self._model(request['modelId'])
        require(expected_model is None or model==expected_model,
                'MODEL_CONFIGURATION_CHANGED','模型配置与保留的原请求不符，请核对后建立新的输入。')
        references=self._references(request['input'], config)
        libraries=[]
        selected=request['input'].get('motionLibraries',[])
        require(len(selected)+len(request['input']['references'])<=64,'AGENT_INPUT_INVALID','单次最多引用64个节点或动效库版本。')
        for selection in selected:
            require(self.bridge.library is not None,'MOTION_LIBRARY_UNAVAILABLE','动效库尚未装配。')
            libraries.append(self.bridge.library.project_fixed(selection,request['input']['projectId'])['item'])
        with self.lock:
            require(not self.closing, 'HOST_STOPPING', '宿主正在停止。')
            existing = self._existing(request)
            if existing:
                return dict(contractVersion=1, projectId=existing['projectId'], run=existing)
            require(len(self.owned) < self.capacity, 'AGENT_CAPACITY', '后台 Agent 已达到并发上限，请稍后提交。')
            binding = self.bridge.registry.binding()
            names = [name for name in binding['toolNames'] if request['mode'] == 'write' or
                     self.bridge.registry.definitions[name]['mode'] == 'read']
            network=self.bridge.web.binding() if self.bridge.web is not None else None
            skills,snapshots=[],[]
            if request['input'].get('skill') is not None:
                require(self.skills is not None,'SKILL_LIBRARY_UNAVAILABLE','技能库尚未装配。')
                skill,snapshot=self.skills.resolve(request['input']['skill'],names)
                skills.append(skill);snapshots.append(snapshot)
            run = self.ledger.accept(request['input'], model=model, tool_catalog=binding,
                authorization=dict(mode=request['mode'], toolNames=names), budget=self.budget, origin=origin,
                skills=skills,skill_snapshots=snapshots,reference_snapshots=references,network_snapshot=network,library_snapshots=libraries)
            run,lease,_=self.ledger.claim_execution(run['projectId'],run['runId'],self.owner_id)
            owner = RunExecution(self, run, deepcopy(config),lease)
            self.owned[run['runId']] = owner
            asyncio.run_coroutine_threadsafe(self._execute(owner), self.loop)
        return dict(contractVersion=1, projectId=run['projectId'], run=run)

    async def _execute(self, owner):
        with self.ledger.execution_scope(owner.rid,owner.lease):
            try:
                await owner.execute()
            except Exception:
                try:
                    owner.fatal = owner.fatal or ContractError('AGENT_EXECUTION_FAILED', '运行或记录失败，已有内容保留。')
                    owner.finish()
                except Exception:
                    pass  # A failed final checkpoint never authorizes replay.
            finally:
                try:self.ledger.release_execution(owner.rid,owner.lease)
                finally:
                    owner.config.clear()
                    with self.lock:
                        if self.owned.get(owner.rid) is owner:self.owned.pop(owner.rid,None)

    def stop(self, request):
        self._checked('StopRequest', request)
        pid, rid = request['projectId'], request['runId']
        with self.lock:
            with self.ledger.store.transaction() as db:
                run = self.ledger.store.run(db, pid, rid)
            if run['status'] not in FINAL:
                run = self.ledger.request_stop(pid, rid)
                if rid in self.owned:
                    self.loop.call_soon_threadsafe(self.owned[rid].signal_stop)
                else:
                    self.ledger.park_unowned_run(pid,rid)
                    run=self.reconciler.reconcile(pid,rid)['run']
        return dict(contractVersion=1, projectId=pid, run=run)

    def reconcile(self, request):
        self._checked('ReconcileRequest',request)
        self.ledger._project(request['projectId'])
        with self.lock:
            if request['runId'] not in self.owned:self.ledger.park_unowned_run(request['projectId'],request['runId'])
            return self.reconciler.reconcile(request['projectId'],request['runId'])

    def resume(self, request):
        self._checked('ResumeRequest',request)
        pid,rid=request['projectId'],request['runId']
        self.ledger._project(pid)
        def response():
            return dict(contractVersion=1,projectId=pid,requestId=request['requestId'],run=self.reconciler.current(pid,rid))
        with self.lock:
            if self.ledger.control(request):return response()
            require(rid not in self.owned,'AGENT_RUN_OWNED','原执行器仍在结算，请稍后核对。')
            run=self.reconciler.current(pid,rid)
            require(run['status']=='interrupted' and not run['stopRequested'],'AGENT_RESUME_UNAVAILABLE',
                    '只有未停止的中断运行可以恢复；终态请建立关联的新任务。')
            checked=self.reconciler.reconcile(pid,rid)
            require(checked['recovery']['canResume'],'AGENT_RECONCILIATION_REQUIRED','原执行结果仍需核对，尚不能恢复。')
            run=checked['run']
            with self.ledger.store.transaction() as db:
                steps=[s for s in self.ledger._records(db,rid,'model_step') if s.get('purpose','execution')=='execution'];calls=self.ledger._records(db,rid,'tool_call')
            cached=bool(steps and steps[-1]['status']=='completed' and steps[-1]['response']['text'].strip() and
                        not any(c['stepId']==steps[-1]['id'] for c in calls))
            if (not cached and run['usage']['modelRequests']>=run['budget']['modelRequests'] or
                    run['usage']['toolCalls']>run['budget']['toolCalls'] or
                    run['usage']['activeTimeMs']>=run['budget']['activeTimeMs'] or RunExecution.wall_remaining(run)<=0):
                self.ledger.finish(pid,rid,status='needs_input',completion='partial' if checked['recovery']['completed'] else 'none',
                    summary=run['summary']+' 原运行预算已耗尽，请基于已完成结果建立关联的新任务。',reason='AGENT_BUDGET_EXHAUSTED')
                raise ContractError('AGENT_BUDGET_EXHAUSTED','原运行预算已耗尽，已保留成果并结束；请建立关联的新任务。')
        self.prepare()
        binding,config=self._model(run['model']['modelId'])
        require(binding==run['model'],'MODEL_CONFIGURATION_CHANGED','原模型绑定已变化，不能静默替换后恢复。')
        require(self.bridge.registry.binding()==run['toolCatalog'],'AGENT_TOOL_CATALOG_CHANGED','原工具目录已变化，不能静默替换后恢复。')
        with self.lock:
            with self.ledger.execution_guard(rid,blocking=False) as acquired:
                require(acquired,'AGENT_RUN_OWNED','原写入仍在结算，请稍后核对。')
                if self.ledger.control(request):return response()
                require(not self.closing,'HOST_STOPPING','宿主正在停止。')
                require(len(self.owned)<self.capacity,'AGENT_CAPACITY','后台 Agent 已达到并发上限。')
                run,lease,_control=self.ledger.claim_execution(pid,rid,self.owner_id,request=request)
                if lease is None:return response()
                owner=RunExecution(self,run,deepcopy(config),lease)
                self.owned[rid]=owner
            # A worker can start immediately. Release the original-submitter
            # guard before enqueueing, or it can mistake admission for a live
            # competing write and fail its first restored call.
            asyncio.run_coroutine_threadsafe(self._execute(owner),self.loop)
            return response()

    @property
    def active_count(self):
        with self.lock:
            return len(self.owned)

    def start_reconciliation(self, project_ids, *, work=lambda fn,*a:fn(*a), limit=16):
        """One bounded startup pass over already-open projects; never load SDK."""
        allowed=sorted(set(project_ids))[:64]
        if not allowed:return
        with self.lock:
            if self.closing or self.recovery_thread and self.recovery_thread.is_alive():return
            def inspect():
                started=time.monotonic()
                with self.ledger.store.transaction() as db:
                    rows=[] if db is None else [json.loads(row[0]) for row in db.execute(
                        "SELECT value FROM runs WHERE status='interrupted' AND project_id IN ("+
                        ','.join('?' for _ in allowed)+') ORDER BY serial LIMIT ?',(*allowed,min(limit,16)))]
                for run in rows:
                    if self.recovery_stop.is_set() or time.monotonic()-started>2:break
                    if run['projectId'] not in allowed:continue
                    try:work(self.reconcile,dict(contractVersion=1,projectId=run['projectId'],runId=run['runId']))
                    except Exception:pass  # Original facts stay queryable for explicit reconciliation.
            self.recovery_thread=Thread(target=inspect,name='opendirector-agent-reconcile',daemon=True)
            self.recovery_thread.start()

    def has_pending(self, project_id):
        with self.lock:
            return any(owner.pid == project_id for owner in self.owned.values())

    def close(self):
        # Both host stop and ASGI shutdown can reach this method concurrently.
        with self.close_lock:
            self._close()

    def _close(self):
        self.recovery_stop.set()
        with self.lock:
            self.closing = True
            loop, thread = self.loop, self.thread
            owners = list(self.owned.values())
            recovery_thread=self.recovery_thread
        if recovery_thread:recovery_thread.join(timeout=5)
        if loop is None or loop.is_closed():
            if thread:thread.join(timeout=5)
            return
        if not owners:
            loop.call_soon_threadsafe(loop.stop)
            thread.join(timeout=5)
            return
        for owner in owners:
            try:
                owner.suspending=True
                self.ledger.suspend_execution(owner.pid,owner.rid)
                loop.call_soon_threadsafe(owner.signal_stop)
            except Exception:
                pass
        async def drain():
            while self.active_count:
                await asyncio.sleep(.02)
        try:
            asyncio.run_coroutine_threadsafe(drain(), loop).result(timeout=10)
        except TimeoutError:
            # An in-flight write is never torn down by stopping the SDK batch.
            # Keep its owner alive to settle; host must not close the project.
            raise ContractError('AGENT_SHUTDOWN_PENDING', '已派发的 Agent 操作仍在结算，请等待后再关闭宿主。') from None
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=5)
