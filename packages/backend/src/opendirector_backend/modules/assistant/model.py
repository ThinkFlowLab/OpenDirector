"""A real provider stream behind the SDK model interface, with durable gates."""
import asyncio
from copy import deepcopy
from contextlib import aclosing
import time

from opendirector_contracts import ContractError
from .context import ContextAssembler
from .rules import encoded, require
from .stream import ModelTextBuffer

ARGUMENT_ERRORS = frozenset({'INVALID_JSON', 'DUPLICATE_JSON_KEY', 'SCHEMA_VALIDATION_FAILED',
                             'INVALID_JSON_NUMBER', 'INVALID_UNICODE'})
MAX_ARGUMENT_CORRECTIONS = 2


def reject_argument_batch(owner, batch, errors):
    """Settle the complete unexecuted batch; corrections use ordinary budgets.

    The durable raw intents remain immutable. Neither a valid prefix nor an
    unknown/accepted write is replayed. Counting durable steps survives resume.
    """
    if not errors or any(e.code not in ARGUMENT_ERRORS for e in errors):
        return False
    previous = {v['stepId'] for v in owner.records('tool_call')
                if isinstance(v.get('result'), dict) and
                (v['result'].get('error') or {}).get('argumentCorrection')}
    if len(previous) >= MAX_ARGUMENT_CORRECTIONS:
        return False
    error = errors[0]
    for call in batch:
        result = owner.bridge._result(call['intent']['name'], 'not_executed',
            code=error.code, message='整批工具尚未执行。请纠正参数后重新调用；'+error.message)
        result['error'].update(argumentCorrection=True, path=error.path[:256])
        owner.bridge._checked_result(owner.current(), result)
        owner.ledger.settle_tool(owner.pid, owner.rid, call['id'], status='not_executed', result=result)
    return True


class LedgerModel:
    model_config = None
    model_client_config = None

    def __init__(self, owner):
        self.owner = owner
        self.active_request = None
        self.step = None
        self.batch = []
        self.response = None
        self.correction_pending = False

    async def invoke(self, **kwargs):
        raise ContractError('AGENT_STREAM_REQUIRED', 'Agent 模型调用必须使用有记录的流式入口。')

    async def stream(self, **kwargs):
        from openjiuwen.core.foundation.llm import ToolCall
        from openjiuwen.core.foundation.llm.schema.message_chunk import AssistantMessageChunk
        owner = self.owner
        ledger, pid, rid = owner.ledger, owner.pid, owner.rid
        buffer = None
        heartbeat = None
        capacity = None
        self.step, self.batch, self.response = None, [], None
        start = time.monotonic()
        try:
            run = owner.current()
            ledger._dispatchable(run)
            require(owner.fatal is None, 'AGENT_EXECUTION_BLOCKED', '本次运行已停止后续派发。')
            # The durable host context is the actual request. SDK ephemeral
            # history/compression cannot silently change saved tool pairs.
            from .compaction import ContextCompactor
            descriptors = [d for d in owner.bridge.registry.describe()['tools'] if d['name'] in run['authorization']['toolNames']]
            projections=[]
            if owner.bridge.generation:
                descriptors,projections=await asyncio.to_thread(owner.bridge.generation.request_descriptors,pid,rid,descriptors)
            tools = [dict(type='function', function=dict(name=d['name'], description=d['description'], parameters=d['inputSchema']))
                     for d in descriptors if d['name'] in run['authorization']['toolNames']]
            options=owner.manager.context_options(run) if owner.manager.context_options else {}
            assembler=ContextAssembler(ledger,tools=tools,config=owner.resolve_model(),**options)
            basis = await ContextCompactor(owner,assembler).prepare()
            if projections:basis['toolProjections']=projections
            # Summary calls have their own clocks and reservations. The actual
            # execution request starts a fresh clock, never double-charges them.
            config = owner.resolve_model()
            from .request_capacity import reserve_request
            capacity=await reserve_request(owner,config)
            start=time.monotonic();run=owner.current();config=owner.resolve_model()
            self.step = ledger.begin_model(pid, rid, basis)
            heartbeat = owner.begin_clock(self.step['id'],start)
            buffer = ModelTextBuffer(ledger, pid, rid, self.step['id'])
            usage, extras, fragments, reason = {}, {}, {}, ''
            deadline = min(run['budget']['modelTimeoutMs'], run['budget']['activeTimeMs'] - run['usage']['activeTimeMs'],
                           owner.wall_remaining(run)) / 1000
            require(deadline > 0, 'AGENT_BUDGET_EXHAUSTED', 'Agent 时间预算已耗尽。')
            async with asyncio.timeout(deadline), aclosing(self._source(config,basis,tools)) as source:
                async for frame in self._frames(source):
                    delta = frame['delta']
                    if reason:
                        require(not delta, 'MODEL_RESPONSE_INVALID', '模型在完成标记后返回了额外内容。')
                    text, thinking = delta.get('content') or '', delta.get('reasoning_content') or ''
                    # A service must never reflect its configured secret into
                    # durable model text/tool arguments or final user messages.
                    require(not config['apiKey'] or config['apiKey'] not in encoded(delta),
                            'AGENT_SECRET_RESPONSE', '模型响应包含连接凭据，已停止且未保存该响应。')
                    require(not config['apiKey'] or all(config['apiKey'] not in value for value in
                            (buffer.text + text, buffer.reasoning + thinking)),
                            'AGENT_SECRET_RESPONSE', '模型响应包含连接凭据，已停止且未保存该响应。')
                    buffer.append(text=text, reasoning=thinking)
                    if frame['usage']:
                        usage = deepcopy(frame['usage'])
                    for key, value in delta.items():
                        if key not in {'content', 'reasoning_content', 'tool_calls', 'role'}:
                            extras[key] = deepcopy(value)
                    raw_tools = delta.get('tool_calls') or []
                    require(isinstance(raw_tools, list), 'MODEL_RESPONSE_INVALID', '模型工具片段不是列表。')
                    for raw in raw_tools:
                        require(isinstance(raw, dict), 'MODEL_RESPONSE_INVALID', '模型工具片段无效。')
                        index = raw.get('index')
                        require(type(index) is int and 0 <= index < 128,
                                'MODEL_RESPONSE_INVALID', '模型工具片段序号无效。')
                        part = raw.get('function') or {}
                        require(isinstance(part, dict), 'MODEL_RESPONSE_INVALID', '模型工具函数片段无效。')
                        fragment = fragments.setdefault(index, dict(id='', name='', arguments=''))
                        for key, value in [('id', raw.get('id') or ''), ('name', part.get('name') or ''),
                                           ('arguments', part.get('arguments') or '')]:
                            require(isinstance(value, str), 'MODEL_RESPONSE_INVALID', '工具身份和参数片段必须是字符串。')
                            fragment[key] += value
                        require(not config['apiKey'] or config['apiKey'] not in encoded(fragment),
                                'AGENT_SECRET_RESPONSE', '模型工具参数包含连接凭据，已停止且未执行。')
                        require(sum(len(encoded(v).encode('utf-8')) for v in fragments.values()) <= 512 * 1024,
                                'AGENT_RECORD_TOO_LARGE', '模型工具批次过大。')
                        require(raw.get('type', 'function') == 'function', 'MODEL_RESPONSE_INVALID', '仅支持 function 工具。')
                    # The pinned SDK merges partial calls against its last
                    # call, not the provider index. Keep raw fragments here;
                    # only text/reasoning flow before the durable batch gate.
                    if text or thinking:
                        yield AssistantMessageChunk(content=text, reasoning_content=thinking or None)
                    if frame['finishReason']:
                        reason = frame['finishReason']
            buffer.flush()
            require(reason == ('tool_calls' if fragments else 'stop'), 'MODEL_REPLY_INCOMPLETE',
                    '模型响应未完整结束，保留已有文字，不执行工具或自动重发。')
            require(fragments or buffer.text.strip(), 'MODEL_REPLY_INCOMPLETE', '模型没有返回完整正文。')
            require(sorted(fragments) == list(range(len(fragments))), 'MODEL_RESPONSE_INVALID', '工具批次序号不连续。')
            intents, errors = [], []
            seen = set()
            for index in sorted(fragments):
                fragment = fragments[index]
                require(fragment['id'] and len(fragment['id']) <= 512 and fragment['id'] not in seen,
                        'MODEL_RESPONSE_INVALID', '工具调用身份缺失或重复。')
                seen.add(fragment['id'])
                refs = []
                try:
                    owner.bridge.registry.authorize(run, fragment['name'])
                    args = owner.bridge.registry.arguments(fragment['name'], fragment['arguments'])
                    refs = owner.bridge.registry.basis_refs(args)
                except ContractError as error:
                    errors.append(error)
                intents.append(dict(providerCallId=fragment['id'], name=fragment['name'], arguments=fragment['arguments'], basisRefs=refs))
            self.response = dict(text=buffer.text, reasoning=buffer.reasoning,
                                 providerFields=dict(finishReason=reason, extensions=extras), usage=usage)
            self.batch = ledger.complete_model(pid, rid, self.step['id'], response=self.response, tools=intents)
            if any(call['status'] == 'not_executed' for call in self.batch):
                owner.fatal = ContractError('AGENT_BUDGET_EXHAUSTED', '工具批次已超限或运行已停止，整批未执行。')
            elif errors:
                self.correction_pending = reject_argument_batch(owner, self.batch, errors)
                if not self.correction_pending:
                    owner.fatal = errors[0]
            # Emit complete calls once, in the exact saved order, after the
            # entire raw batch has been validated and committed. Do not parse
            # and reserialize arguments or repeat already-streamed text.
            chunks = [ToolCall(id=call['intent']['providerCallId'], name=call['intent']['name'],
                               arguments=call['intent']['arguments'], type='function', index=index)
                      for index, call in enumerate(self.batch)] if owner.fatal is None else []
            yield AssistantMessageChunk(content='', tool_calls=chunks or None, finish_reason=reason)
        except BaseException as error:
            if isinstance(error, (GeneratorExit, asyncio.CancelledError)):
                error = ContractError('AGENT_STOP_REQUESTED', '已停止接收模型响应，远端可能已产生用量。')
            elif isinstance(error, TimeoutError):
                error = ContractError('MODEL_TIMEOUT', '模型响应超过本次运行时限；已有内容保留，不自动重发。')
            elif not isinstance(error, ContractError):
                error = ContractError('AGENT_MODEL_FAILED', '模型响应读取失败；不自动重发。')
            owner.fatal = owner.fatal or error
            if self.step:
                if buffer:
                    buffer.flush()
                with ledger.store.transaction() as db:
                    current = ledger.store.record(db, rid, self.step['id'], 'model_step')
                if current['status'] == 'dispatched':
                    message = owner.clean(error.message)
                    if len(message) > 65536:
                        message = message[:65480] + '\n（服务错误超过当前单条错误记录上限。）'
                    ledger.fail_model(pid, rid, self.step['id'], dict(code=error.code, message=message))
            raise error
        finally:
            try:
                if self.step:await owner.end_clock(self.step['id'],start,heartbeat)
            finally:
                if capacity is not None:await capacity.__aexit__(None,None,None)

    async def _source(self, config, basis, tools):
        from .media import materialize
        # File verification/base64 must not block the shared Agent event loop.
        messages=await asyncio.to_thread(materialize,self.owner,basis,config,tools)
        require(not self.owner.stop.is_set(),'AGENT_STOP_REQUESTED','已停止本次运行。')
        async with aclosing(self.owner.models.adapter.stream(config,messages,tools=tools)) as source:
            async for frame in source:yield frame

    async def _frames(self, source):
        iterator = source.__aiter__()
        try:
            while True:
                if self.owner.stop.is_set():
                    raise ContractError('AGENT_STOP_REQUESTED', '用户已停止本次运行。')
                self.active_request = asyncio.create_task(anext(iterator))
                try:
                    frame = await self.active_request
                except StopAsyncIteration:
                    return
                except asyncio.CancelledError:
                    if self.owner.stop.is_set():
                        raise ContractError('AGENT_STOP_REQUESTED', '已停止接收模型响应；不执行未完成工具。') from None
                    raise  # Let asyncio.timeout preserve the timeout reason.
                finally:
                    self.active_request = None
                yield frame
        finally:
            await iterator.aclose()

    def cancel_network(self):
        if self.active_request:
            self.active_request.cancel()
