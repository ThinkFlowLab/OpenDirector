"""Actual openJiuwen ReAct execution, with host-owned facts and side effects."""
import asyncio
from datetime import datetime, timezone
import time
from contextlib import suppress
from uuid import UUID, uuid5

from opendirector_contracts import ContractError
from .model import LedgerModel
from .rules import FINAL, require


def _check_model_response(received, batch, response):
    """Keep exact authority checks; diagnostics never echo tool arguments."""
    prefix = '框架组装结果与正式模型批次不符：'
    suffix = '已停止本批操作，已完成的内容保留。'
    def check(condition, detail):
        require(condition, 'AGENT_RECORD_MISMATCH', prefix + detail + '。' + suffix)
    check(response is not None, '缺少已保存的模型响应')
    expected = [(c['intent']['providerCallId'], c['intent']['name'], c['intent']['arguments']) for c in batch]
    actual = [(c.id, c.name, c.arguments) for c in received.tool_calls or []]
    check(len(actual) == len(expected), '工具调用数量不同')
    ids, expected_ids = [c[0] for c in actual], [c[0] for c in expected]
    check(ids == expected_ids, '工具调用顺序不同' if set(ids) == set(expected_ids) else '工具调用身份不同')
    check([c[1] for c in actual] == [c[1] for c in expected], '工具名称不同')
    check([c[2] for c in actual] == [c[2] for c in expected], '工具原始参数不同')
    check(received.content == response['text'], '回复正文不同')


class RunExecution:
    def __init__(self, manager, run, config, lease=None):
        self.manager = manager
        self.ledger, self.bridge, self.models = manager.ledger, manager.bridge, manager.models
        self.pid, self.rid = run['projectId'], run['runId']
        self.binding, self.config = run['model'], config
        self.lease = lease
        self.suspending = False
        self.needs_input = False
        self.stop = asyncio.Event()
        self.fatal = None
        self.call = None
        self.model = LedgerModel(self)

    def current(self):
        with self.ledger.store.transaction() as db:
            return self.ledger.store.run(db, self.pid, self.rid)

    def clean(self, text):
        secret = self.config.get('apiKey')
        return text.replace(secret, '[已隐藏]') if secret else text

    def resolve_model(self):
        value = self.models.config(self.binding['modelId'])
        require(value == self.config, 'MODEL_CONFIGURATION_CHANGED',
                '助手模型配置已变化，原运行不会切换模型或自动重发。')
        return value

    @staticmethod
    def wall_remaining(run):
        elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(run['createdAt'].replace('Z', '+00:00'))).total_seconds() * 1000
        return max(0, run['budget']['wallTimeMs'] - elapsed)

    def signal_stop(self):
        self.stop.set()
        self.model.cancel_network()

    def begin_clock(self, entry_id, start):
        self.ledger.open_active_clock(self.pid,self.rid,entry_id)
        async def heartbeat():
            try:
                while True:
                    await asyncio.sleep(1)
                    self.ledger.checkpoint_active_clock(self.pid,self.rid,entry_id,max(0,round((time.monotonic()-start)*1000)))
            except ContractError as error:
                if error.code!='AGENT_EXECUTION_STALE':
                    self.fatal=ContractError('AGENT_CHECKPOINT_FAILED','执行时间检查点保存失败，停止后续调度。')
                    self.signal_stop()
            except Exception:
                self.fatal=ContractError('AGENT_CHECKPOINT_FAILED','执行时间检查点保存失败，停止后续调度。')
                self.signal_stop()
        return asyncio.create_task(heartbeat())

    async def end_clock(self, entry_id, start, heartbeat):
        if heartbeat is not None:
            heartbeat.cancel()
            with suppress(asyncio.CancelledError):await heartbeat
        self.ledger.account_active_time(self.pid,self.rid,entry_id,max(0,round((time.monotonic()-start)*1000)))

    async def tool(self, **_args):
        # Parsed SDK arguments are deliberately NOT execution authority: the
        # bridge consumes the original durable JSON and validates it again.
        require(self.call is not None, 'AGENT_RECORD_MISMATCH', '工具缺少正式调用身份。')
        start = time.monotonic()
        call_id = self.call['id']
        clock_id=str(uuid5(UUID(call_id),'execution/'+str(self.lease['epoch']))) if self.lease else call_id
        waiting=self.call['intent']['name'] in {'await_jobs','creation_submit','media_edit','timeline_render','asset_import_url','motion_render','motion_extract_frame','motion_repair','motion_inspect'}
        heartbeat=None if waiting else self.begin_clock(clock_id,start)
        try:
            result = await asyncio.to_thread(self.bridge.execute, self.pid, self.rid, call_id)
            if waiting and result['status'] not in {'succeeded','not_executed'}:
                self.needs_input=True
                self.fatal=ContractError('AGENT_WAIT_FAILED','任务等待未能确认结果，已停止依赖这些产物的后续执行；原任务未重新提交。')
            if self.call['intent']['name'] in {'media_edit','timeline_render','asset_import_url','motion_render','motion_extract_frame','motion_repair','motion_inspect'} and result['status'] in {'failed','rejected'}:
                self.needs_input=True
                self.fatal=ContractError(result['error']['code'],result['error']['message'])
            if waiting and result['status']=='succeeded':
                wait_data=result['data'] if self.call['intent']['name']=='await_jobs' else result['data'].get('waitResult')
                outcome=wait_data['outcome'] if wait_data else None
                if outcome in {'attention','timeout'}:
                    self.needs_input=outcome=='attention'
                    self.fatal=ContractError('AGENT_TASK_ATTENTION' if outcome=='attention' else 'AGENT_BUDGET_EXHAUSTED',
                        '等待任务需要处理，其他任务与已有产物保留；未自动重试。' if outcome=='attention' else '运行总时限已到，已结束等待；后台任务继续执行，可稍后重新查询。')
            if result['status'] == 'unknown':
                self.fatal = ContractError('AGENT_RECONCILIATION_REQUIRED', '原写入结果未知，已停止后续执行；请核对原操作。')
            return result
        except Exception:
            self.fatal = ContractError('AGENT_TOOL_SETTLEMENT_FAILED', '工具执行或记录结算失败，已停止后续执行。')
            raise self.fatal from None
        finally:
            if not waiting:await self.end_clock(clock_id,start,heartbeat)

    def records(self, kind):
        with self.ledger.store.transaction() as db:
            return self.ledger._records(db, self.rid, kind)

    def finish(self):
        run = self.current()
        if run['status'] in FINAL:
            return run
        if self.suspending and not run['stopRequested']:
            return self.ledger.suspend_execution(self.pid,self.rid)
        links = self.records('operation_link')
        calls = self.records('tool_call')
        uncertain = any(link['status'] in {'dispatched', 'unknown'} for link in links) or any(
            call['status'] in {'dispatched', 'unknown'} for call in calls)
        if uncertain:
            if run['status']=='interrupted':return run
            return self.ledger.transition(self.pid,self.rid,'interrupted',expected_revision=run['revision'],reason='reconciliation_required')
        stopped = run['stopRequested']
        error = self.fatal
        if not stopped and error and error.code=='AGENT_CONTEXT_CHECKPOINT_PENDING':
            if run['status']=='interrupted':return run
            return self.ledger.transition(self.pid,self.rid,'interrupted',expected_revision=run['revision'],reason=error.code)
        if stopped:
            status, summary, reason = 'stopped', '已停止本次运行，已完成的操作和内容保留。', 'user_stop'
        elif error:
            status, summary, reason = 'needs_input' if self.needs_input else 'failed', self.clean(error.message), error.code
        else:
            status, reason = 'succeeded', None
            summary = (self.model.response or {}).get('text', '').strip()
            if not summary:
                status, summary, reason = 'failed', '循环未返回完整的最终回复，已有操作保留。', 'AGENT_NO_FINAL_REPLY'
        applied = [link for link in links if link['status'] == 'settled' and link['receipt']['outcome'] == 'applied']
        accepted = [link for link in links if link['status'] == 'settled' and link['receipt']['outcome'] == 'accepted']
        from .rules import settled_library_writes
        library_writes=settled_library_writes(calls)
        # Attach trusted facts to the API/CLI final message. UI rendering of
        # these existing location objects arrives in M8-06, no fake deep links.
        results = []
        for call in library_writes:
            action='保存' if call['intent']['name']=='motion_library_save' else '删除'
            results.append(f"动效库{action}已完成；操作 {call['result']['operationId']}")
        for link in applied:
            receipt = link['receipt']
            location = receipt.get('location')
            if location and location.get('nodeId'):
                text = f"节点 {location['nodeId']}"
                if location.get('resultVersionId'):
                    text += f"；版本 {location['resultVersionId']}"
                if text not in results:
                    results.append(text)
        for link in accepted:
            call = next((c for c in calls if c['id']==link['callId']),None)
            location = (call.get('result') or {}).get('location') if call else None
            for job_id in link['receipt']['jobIds']:
                text = f'已提交任务 {job_id}'
                node_id = location.get('nodeId') if location and location.get('resultVersionId') else link['envelope']['payload'].get('nodeId')
                if node_id:text += f'；节点 {node_id}'
                if location and location.get('resultVersionId'):
                    text += f"；正式产物版本 {location['resultVersionId']}"
                results.append(text)
            if call and call['intent']['name'] in {'media_edit','asset_import_url'}:
                for output in ((call.get('result') or {}).get('data') or {}).get('outputs',[]):
                    text=f"节点 {output['nodeId']}；版本 {output['resultVersionId']}"
                    if text not in results:results.append(text)
            if call and call['intent']['name'] in {'motion_render','motion_extract_frame','motion_repair','motion_inspect'}:
                data=((call.get('result') or {}).get('data') or {})
                tasks=(data.get('waitResult') or {}).get('tasks',[]) or ([data['task']] if data.get('task') else [])
                for task in tasks:
                    if task['status']!='succeeded' or task['jobId'] not in link['receipt']['jobIds']:continue
                    for output in task['outputs']:
                        if not output['nodeId']:continue
                        text=f"节点 {output['nodeId']}；版本 {output['resultVersionId']}"
                        if text not in results:results.append(text)
        if len(summary) > 50000:
            summary = summary[:50000] + '\n（回复较长，完整响应见模型步骤记录。）'
        if results:
            summary += '\n\n正式操作结果：\n' + '\n'.join(results)
        completion = 'complete' if status == 'succeeded' else 'partial' if applied or accepted or library_writes else 'none'
        return self.ledger.finish(self.pid, self.rid, status=status, completion=completion,
                                  summary=summary[:65536], reason=reason)

    async def continue_recorded(self):
        """Settle a durable boundary before rebuilding the framework loop."""
        run=self.current();calls=self.records('tool_call');steps=[s for s in self.records('model_step') if s.get('purpose','execution')=='execution']
        try:
            require(self.bridge.registry.binding()==run['toolCatalog'],'AGENT_TOOL_CATALOG_CHANGED','工具目录与原运行不符。')
            for checkpoint in self.records('job_wait'):
                if checkpoint['state'] in {'attention','timeout'}:
                    self.needs_input=checkpoint['state']=='attention'
                    self.fatal=ContractError('AGENT_TASK_ATTENTION' if self.needs_input else 'AGENT_BUDGET_EXHAUSTED',
                        '原任务等待需要处理或已到时限；已有任务及产物保留，未自动重复提交。')
                    return
            for call in calls:
                if call['status']!='pending':continue
                args=self.bridge.registry.arguments(call['intent']['name'],call['intent']['arguments'])
                self.bridge.registry.authorize(run,call['intent']['name'])
                require(set(self.bridge.registry.basis_refs(args))==set(call['intent']['basisRefs']),
                        'AGENT_RECORD_MISMATCH','原调用读取依据不符。')
                with self.ledger.store.transaction() as db:
                    self.ledger._refs(db,run,call['intent']['basisRefs'],'read_basis')
            for call in calls:
                if self.stop.is_set() or self.current()['stopRequested']:return
                if call['status']=='pending':
                    self.call=call
                    result=await self.tool()
                    if result.get('error') and result['error']['code'] in {'VERSION_CONFLICT','NODE_LOCKED','NOT_FOUND','ASSET_DELETED'}:
                        self.needs_input=True
                        self.fatal=ContractError('AGENT_RESUME_CONFLICT','目标内容、版本或锁定状态已变化，原操作未采用；请确认当前内容后建立关联的新任务。')
                    if self.fatal:return
            if steps:
                last=steps[-1]
                if last['status']=='completed' and last['response']['text'].strip() and not any(c['stepId']==last['id'] for c in calls):
                    self.model.response=last['response']
        except ContractError as error:self.fatal=error

    async def execute(self):
        run=self.current()
        if run['status']=='queued':
            self.ledger.transition(self.pid,self.rid,'running',expected_revision=run['revision'])
        await self.continue_recorded()
        if self.fatal or self.stop.is_set() or self.model.response is not None or self.current()['stopRequested']:
            return self.finish()
        from .sdk import tool_schema
        from openjiuwen.core.context_engine import ContextEngineConfig
        from openjiuwen.core.foundation.tool import LocalFunction, ToolCard
        from openjiuwen.core.runner import Runner
        from openjiuwen.core.single_agent import AgentCard, ReActAgent, ReActAgentConfig
        from openjiuwen.core.single_agent.rail import AgentRail

        owner = self

        class HostRail(AgentRail):
            priority = 100

            def blocked(self, ctx):
                if owner.fatal or owner.stop.is_set() or owner.current()['stopRequested']:
                    ctx.request_force_finish({'output': 'host_stopped', 'result_type': 'host_stopped'})
                    return True
                return False

            async def before_model_call(self, ctx):
                self.blocked(ctx)

            async def after_model_call(self, ctx):
                if self.blocked(ctx):
                    return
                try:
                    _check_model_response(ctx.inputs.response, owner.model.batch, owner.model.response)
                except ContractError as error:
                    owner.fatal = error
                except Exception:
                    owner.fatal = ContractError('AGENT_RECORD_MISMATCH', '无法核对框架组装结果，已停止本批操作，已完成的内容保留。')
                if owner.fatal:
                    self.blocked(ctx)
                elif owner.model.correction_pending:
                    # The whole raw batch is already durably not_executed.
                    # End before SDK JSON parsing; a fresh ordinary model step
                    # will consume those exact saved tool results and budgets.
                    ctx.request_force_finish({'output':'arguments_rejected','result_type':'arguments_rejected'})

            async def before_tool_call(self, ctx):
                if self.blocked(ctx):
                    return
                item = ctx.inputs.tool_call
                calls = [call for call in owner.model.batch if call['intent']['providerCallId'] == item.id]
                if len(calls) != 1 or calls[0]['intent']['name'] != item.name or calls[0]['intent']['arguments'] != item.arguments:
                    owner.fatal = ContractError('AGENT_RECORD_MISMATCH', '框架工具调用不属于原模型批次。')
                    self.blocked(ctx)
                else:
                    owner.call = calls[0]

            async def on_tool_exception(self, ctx):
                owner.fatal = owner.fatal or ContractError('AGENT_TOOL_FAILED', '工具执行未正常结算，停止后续调度。')

        class HostFunction(LocalFunction):
            async def invoke(self, inputs, **kwargs):
                # Rich JSON Schema unions/dynamic parameter objects must not
                # pass through the SDK's lossy Pydantic formatter. The complete
                # original batch and every dispatch are validated by OpenDirector.
                return await owner.tool()

        rail = HostRail()
        resource_id=self.rid+'-e'+str(self.lease['epoch']) if self.lease else self.rid
        agent = ReActAgent(card=AgentCard(id=resource_id, name='OpenDirector'))
        run = self.current()
        # Request budget is enforced in the ledger, not by SDK retry/finalizer.
        # One extra iteration permits the ledger to reject the next request
        # instead of silently asking an unrecorded finalization model call.
        iterations = run['budget']['modelRequests'] + 1
        agent.configure(ReActAgentConfig(model_name=self.binding['modelName'], parallel_tool_calls=False,
            max_iterations=iterations, max_iterations_hard_limit=iterations, on_max_iterations='error',
            # Formal tool facts and stop/recovery remain owned by the host
            # ledger; the published SDK has no retain_tool_facts_on_abort option.
            prompt_template=[{'role':'system','content':'Follow the host creation contract.'}],
            context_engine_config=ContextEngineConfig(context_window_tokens=1000000)))
        agent.set_llm(self.model)
        names = []
        try:
            for descriptor in self.bridge.registry.describe()['tools']:
                if descriptor['name'] not in run['authorization']['toolNames']:
                    continue
                card = ToolCard(id=descriptor['name'], name=descriptor['name'], description=descriptor['description'],
                    input_params=tool_schema(descriptor['inputSchema']), parallel_safe=False, stateless=False, idempotent=False,
                    # SDK otherwise aborts even non-idempotent tools after 300s.
                    # The host waiter owns the durable wall deadline and stop gate.
                    properties={'resilience':{'timeout_s':run['budget']['wallTimeMs']/1000+5}}
                    if descriptor['name'] in {'await_jobs','creation_submit','media_edit','timeline_render','asset_import_url','motion_render','motion_extract_frame','motion_repair','motion_inspect'} else {})
                require(agent.ability_manager.add_ability(card, HostFunction(card, self.tool)).added,
                        'AGENT_TOOL_UNAVAILABLE', '工具资源注册失败。')
                names.append(descriptor['name'])
            await agent.register_rail(rail)
            if run['status'] == 'queued':
                run = self.ledger.transition(self.pid, self.rid, 'running', expected_revision=run['revision'])
            async for _event in agent.stream({'query':run['input']['text'], 'conversation_id':resource_id}):
                pass  # The durable event ledger is the public stream authority.
        except Exception:
            self.fatal = self.fatal or ContractError('AGENT_ENGINE_FAILED', 'Agent 循环未正常结束；不会自动重复模型或工具调用。')
        finally:
            try:
                await agent.unregister_rail(rail)
            finally:
                agent.ability_manager.remove_ability(names)
                await Runner.release(resource_id)
        if self.model.correction_pending and self.fatal is None and not self.stop.is_set() and not self.current()['stopRequested']:
            self.model = LedgerModel(self)
            return await self.execute()
        return self.finish()
