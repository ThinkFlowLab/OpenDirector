"""3A-only deterministic fixture over the real openJiuwen loop.

Extracted from the historical controlled SDK harness. Temporary SQLite
fixtures are not formal projects; no live model, credential or billable job."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
import time
from uuid import NAMESPACE_URL, uuid4, uuid5

from jsonschema import Draft202012Validator
from openjiuwen.core.context_engine import ContextEngineConfig
from openjiuwen.core.foundation.llm import AssistantMessage, ToolCall
from openjiuwen.core.foundation.llm.schema.message_chunk import AssistantMessageChunk
from openjiuwen.core.foundation.tool import LocalFunction, ToolCard
from openjiuwen.core.runner import Runner
from openjiuwen.core.single_agent import AgentCard, ReActAgent, ReActAgentConfig
from openjiuwen.core.single_agent.rail import AgentRail


SCHEMAS = {
    "read_fixture": {"type": "object", "properties": {}, "additionalProperties": False},
    "write_fixture": {
        "type": "object", "properties": {"value": {"type": "string"}},
        "required": ["value"], "additionalProperties": False,
    },
}


def plain(value):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def call(name, arguments=None, *, identity=None):
    return ToolCall(id=identity or str(uuid4()), type="function", name=name,
                    arguments=arguments if isinstance(arguments, str) else json.dumps(arguments or {}))


def answer(*calls, text=""):
    return AssistantMessage(content=text, tool_calls=list(calls), finish_reason="tool_calls" if calls else "stop")


class Journal:
    """Only disposable probe data; not the M8-01 production persistence contract."""

    def __init__(self, path: Path):
        self.path = path
        self.fail_kind = None
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY,kind TEXT,call_id TEXT,payload TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS effects(operation_id TEXT PRIMARY KEY,value TEXT)")

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path)
        connection.execute("PRAGMA synchronous=FULL")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def append(self, kind, call_id=None, **payload):
        if kind == self.fail_kind:
            raise sqlite3.OperationalError("injected durable record failure: " + kind)
        with self.connect() as db:
            db.execute("INSERT INTO events(kind,call_id,payload) VALUES(?,?,?)",
                       (kind, call_id, json.dumps(plain(payload), ensure_ascii=False)))

    def events(self, kind=None):
        with self.connect() as db:
            rows = db.execute("SELECT seq,kind,call_id,payload FROM events ORDER BY seq").fetchall()
        return [{"seq": row[0], "kind": row[1], "callId": row[2], "payload": json.loads(row[3])}
                for row in rows if kind is None or row[1] == kind]

    def write_effect(self, operation_id, value):
        with self.connect() as db:
            db.execute("INSERT INTO effects VALUES(?,?) ON CONFLICT(operation_id) DO NOTHING", (operation_id, value))
            actual = db.execute("SELECT value FROM effects WHERE operation_id=?", (operation_id,)).fetchone()[0]
            if actual != value:
                raise ValueError("operation identity reused with different input")

    def effects(self):
        with self.connect() as db:
            return dict(db.execute("SELECT operation_id,value FROM effects ORDER BY rowid").fetchall())


class ScriptedModel:
    """Model boundary only. ReAct, context, streams and tools remain real."""

    model_config = None
    model_client_config = None

    def __init__(self, responses, *, stream_mode="normal"):
        self.responses = list(responses)
        self.requests = []
        self.stream_mode = stream_mode
        self.chunk_started = asyncio.Event()
        self.release = asyncio.Event()

    async def invoke(self, *, messages, tools=None, **kwargs):
        self.requests.append({"messages": plain(deepcopy(messages)), "tools": plain(tools)})
        if len(self.requests) > len(self.responses):
            raise AssertionError("Unexpected extra model request")
        response = self.responses[len(self.requests) - 1]
        if isinstance(response, BaseException):
            raise response
        return deepcopy(response)

    async def stream(self, *, messages, tools=None, **kwargs):
        response = await self.invoke(messages=messages, tools=tools, **kwargs)
        if self.stream_mode in {"truncated", "blocked"}:
            yield AssistantMessageChunk(content="", tool_calls=[
                ToolCall(id="partial", type="function", name="write_fixture", arguments='{"value":', index=0),
            ])
            self.chunk_started.set()
            if self.stream_mode == "blocked":
                await self.release.wait()
            raise ConnectionError("fixture stream interrupted before complete tool arguments")
        for index, tool in enumerate(response.tool_calls or []):
            midpoint = max(1, len(tool.arguments) // 2)
            yield AssistantMessageChunk(content="", tool_calls=[
                tool.model_copy(update={"index": index, "arguments": tool.arguments[:midpoint]}),
            ])
            await asyncio.sleep(0)
            yield AssistantMessageChunk(content="", tool_calls=[
                ToolCall(id=None, type="function", name="", arguments=tool.arguments[midpoint:], index=index),
            ])
        if response.content:
            yield AssistantMessageChunk(content=response.content)
        yield AssistantMessageChunk(content="", finish_reason=response.finish_reason)


class HostRail(AgentRail):
    """Proof of host-owned validation, durability and stop gates via public hooks."""

    priority = 100

    def __init__(self, probe):
        self.probe = probe

    def finish_if_blocked(self, ctx):
        probe = self.probe
        if probe.stop.is_set() or probe.fatal:
            ctx.request_force_finish({"output": probe.fatal or "stopped", "result_type": "host_stopped"})
            return True
        return False

    async def before_model_call(self, ctx):
        if self.finish_if_blocked(ctx):
            return
        self.probe.step += 1
        self.probe.journal.append("model_dispatched", step=self.probe.step)

    async def after_model_call(self, ctx):
        response = ctx.inputs.response
        if not isinstance(response, AssistantMessage):
            return
        probe = self.probe
        try:
            if response.tool_calls and response.finish_reason != "tool_calls":
                raise ValueError("tool batch has no successful terminal tool-call marker")
            seen = set()
            for tool in response.tool_calls or []:
                if not tool.id or tool.id in seen:
                    raise ValueError("missing or duplicate tool-call identity")
                seen.add(tool.id)
                if tool.name not in SCHEMAS:
                    raise ValueError("tool not allowed: " + tool.name)
                arguments = json.loads(tool.arguments)
                Draft202012Validator(SCHEMAS[tool.name]).validate(arguments)
            probe.journal.append("model_completed", step=probe.step, response=response)
        except Exception as exc:
            probe.fatal = str(exc)
            raise

    async def before_tool_call(self, ctx):
        if self.finish_if_blocked(ctx):
            return
        probe = self.probe
        if probe.tool_count >= probe.tool_limit:
            probe.fatal = "tool_budget_exhausted"
            self.finish_if_blocked(ctx)
            return
        tool = ctx.inputs.tool_call
        identity = f"{probe.step}:{tool.id}"
        try:
            probe.journal.append("tool_intent", identity, name=tool.name, arguments=tool.arguments)
        except Exception as exc:
            probe.fatal = str(exc)
            raise
        probe.current_call = identity
        probe.tool_count += 1

    async def after_tool_call(self, ctx):
        if self.probe.fatal or ctx.inputs.tool_call is None:
            return
        identity = f"{self.probe.step}:{ctx.inputs.tool_call.id}"
        if not any(row["callId"] == identity for row in self.probe.journal.events("tool_intent")):
            return
        try:
            self.probe.journal.append("tool_result", identity, result=ctx.inputs.tool_result,
                                      message=ctx.inputs.tool_msg, error=str(ctx.exception) if ctx.exception else None)
        except Exception as exc:
            self.probe.fatal = str(exc)
            raise

    async def on_tool_exception(self, ctx):
        cause = ctx.exception
        causes = set()
        while cause is not None and id(cause) not in causes:
            causes.add(id(cause))
            if isinstance(cause, (ConnectionError, sqlite3.OperationalError)):
                break
            cause = cause.__cause__
        if isinstance(cause, (ConnectionError, sqlite3.OperationalError)):
            self.probe.fatal = "unsettled_tool_effect: " + str(ctx.exception)
            self.probe.journal.append("tool_uncertain", self.probe.current_call, error=str(ctx.exception))


class Probe:
    def __init__(self, directory, responses, *, name=None, stream_mode="normal", tool_limit=8, iterations=4):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.identity = name or str(uuid4())
        self.journal = Journal(self.directory / "journal.sqlite3")
        self.model = ScriptedModel(responses, stream_mode=stream_mode)
        self.stop = asyncio.Event()
        self.effect_started = asyncio.Event()
        self.release_effect = asyncio.Event()
        self.pause_after_effect = False
        self.stop_after_effect = False
        self.raise_after_effect = False
        self.crash_after_effect = False
        self.step = self.tool_count = 0
        self.tool_limit = tool_limit
        self.current_call = None
        self.fatal = None
        self.active = self.max_active = 0
        self.timings = []
        self.rail = HostRail(self)
        self.agent = ReActAgent(card=AgentCard(id=self.identity, name="opendirector_m8_probe"))
        self.agent.configure(ReActAgentConfig(
            model_name="m8-fixture", parallel_tool_calls=False,
            max_iterations=iterations, max_iterations_hard_limit=iterations,
            prompt_template=[{"role": "system", "content": "Use only the two explicitly registered fixture tools."}],
            context_engine_config=ContextEngineConfig(context_window_tokens=8192),
        ))
        self.agent.set_llm(self.model)
        self.tools = []
        for tool_name, function in [("read_fixture", self.read), ("write_fixture", self.write)]:
            card = ToolCard(id=tool_name, name=tool_name, description=tool_name, input_params=SCHEMAS[tool_name],
                            parallel_safe=False, stateless=False, idempotent=False)
            resource = LocalFunction(card, function)
            result = self.agent.ability_manager.add_ability(card, resource)
            assert result.added
            self.tools.append(resource)

    async def read(self):
        return {"effects": self.journal.effects()}

    async def write(self, value):
        # Once dispatched, a write belongs to the host's settlement path. Do not
        # tear down the SDK's sequential batch halfway through its coroutine list.
        owned = asyncio.create_task(self._write_owned(value))
        while True:
            try:
                return await asyncio.shield(owned)
            except asyncio.CancelledError:
                self.stop.set()
                if owned.cancelled():
                    raise

    async def _write_owned(self, value):
        identity = self.current_call
        assert self.journal.events("model_completed"), "complete model batch must be durable before tool execution"
        assert any(row["callId"] == identity for row in self.journal.events("tool_intent"))
        self.active += 1
        self.max_active = max(self.active, self.max_active)
        self.timings.append(("start", identity, time.monotonic()))
        try:
            await asyncio.sleep(0.002)
            operation_id = str(uuid5(NAMESPACE_URL, self.identity + "/" + identity))
            self.journal.write_effect(operation_id, value)
            self.effect_started.set()
            if self.crash_after_effect:
                os._exit(17)
            if self.stop_after_effect:
                self.stop.set()
            if self.pause_after_effect:
                await self.release_effect.wait()
            if self.raise_after_effect:
                raise ConnectionError("fixture side effect committed but reply lost")
            return {"operationId": operation_id, "value": value, "outcome": "applied"}
        finally:
            self.timings.append(("end", identity, time.monotonic()))
            self.active -= 1

    async def run(self, *, streaming=False):
        await self.agent.register_rail(self.rail)
        inputs = {"query": "run the fixture scenario", "conversation_id": self.identity}
        try:
            if streaming:
                return [plain(event) async for event in self.agent.stream(inputs)]
            return plain(await self.agent.invoke(inputs))
        finally:
            await self.agent.unregister_rail(self.rail)

    async def close(self):
        self.agent.ability_manager.remove_ability(["read_fixture", "write_fixture"])
        for tool in self.tools:
            assert Runner.resource_mgr.get_tool(tool.card.id) is None, "owned tool registration leaked"
        await Runner.release(self.identity)
