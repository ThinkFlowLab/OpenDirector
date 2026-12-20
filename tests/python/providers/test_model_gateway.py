"""Exercise HTTP framing and interrupted model transport with real loopback clients."""
import asyncio
from contextlib import asynccontextmanager
import json

import httpx
import pytest

from opendirector.agent.model_gateway import ModelGateway
from opendirector.domain.projects import ProjectError


pytestmark = pytest.mark.cpu
COMPACTION_SYSTEM_PROMPT = (
    'You are a context summarization assistant. Your task is to read a conversation '
    'between a user and an AI assistant, then produce a structured summary following the exact format specified.'
)


class Stream(httpx.AsyncByteStream):
    def __init__(self, chunks, failure=None, gate=None):
        self.chunks, self.failure, self.gate = chunks, failure, gate
        self.closed = False

    async def __aiter__(self):
        for index, chunk in enumerate(self.chunks):
            yield chunk
            if index == 0 and self.gate:
                await self.gate.wait()
        if self.failure:
            raise self.failure

    async def aclose(self):
        self.closed = True


@asynccontextmanager
async def gateway_server(tmp_path, handler, *, broken_cleanup=False):
    trace = tmp_path / 'model.jsonl'
    gateway = ModelGateway(
        {'modelId': 'fixture', 'url': 'http://provider.invalid', 'authMode': 'none',
         'connectionType': 'self_hosted', 'selfHostedOptIn': True},
        'auto', 'local-token', 'project', 'turn', httpx.MockTransport(handler), trace_path=trace,
    )
    def connect(reader, writer):
        if broken_cleanup:
            wait_closed = writer.wait_closed
            async def disconnected():
                await wait_closed()
                raise BrokenPipeError('downstream disconnected during cleanup')
            writer.wait_closed = disconnected
        gateway.connect(reader, writer)
    server = await asyncio.start_server(connect, '127.0.0.1', 0)
    try:
        yield gateway, f'http://127.0.0.1:{server.sockets[0].getsockname()[1]}/chat/completions'
    finally:
        server.close()
        await server.wait_closed()
        tasks = list(gateway.active)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def records(tmp_path):
    return [json.loads(line) for line in (tmp_path / 'model.jsonl').read_text().splitlines()]


def request(client, url):
    return client.stream('POST', url, headers={'Authorization': 'Bearer local-token'},
                         json={'messages': [{'role': 'user', 'content': 'hello'}]})


def test_forwarding_is_incremental_and_terminates_after_upstream(tmp_path):
    async def run():
        gate = asyncio.Event()
        stream = Stream([b'first', '中文'.encode(), b'last'], gate=gate)
        async with gateway_server(tmp_path, lambda _: httpx.Response(
                200, headers={'content-type': 'text/event-stream'}, stream=stream)) as (_, url):
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                async with request(client, url) as response:
                    assert response.headers['transfer-encoding'] == 'chunked'
                    assert 'content-length' not in response.headers
                    body = response.aiter_bytes()
                    assert await anext(body) == b'first'
                    assert not stream.closed
                    gate.set()
                    rest = b''.join([chunk async for chunk in body])
                    assert rest == '中文'.encode() + b'last'
            assert stream.closed
        end = records(tmp_path)[-1]
        assert end['event'] == 'model.completed'
        assert end['forwardedBytes'] == len(b'firstlast') + len('中文'.encode())
    asyncio.run(run())


@pytest.mark.parametrize('failure', [httpx.ReadTimeout('private'), httpx.RemoteProtocolError('private')])
def test_mid_stream_failure_is_not_a_completed_response(tmp_path, failure):
    async def run():
        stream = Stream([b'partial'], failure=failure)
        async with gateway_server(tmp_path, lambda _: httpx.Response(
                200, headers={'content-type': 'text/event-stream'}, stream=stream)) as (_, url):
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                async with request(client, url) as response:
                    received = []
                    with pytest.raises(httpx.RemoteProtocolError):
                        async for chunk in response.aiter_bytes():
                            received.append(chunk)
                    assert b''.join(received) == b'partial'
            assert stream.closed
        rows = records(tmp_path)
        assert rows[-1]['event'] == 'model.error'
        assert rows[-1]['error'] == type(failure).__name__
        assert not any(row['event'] == 'model.completed' for row in rows)
        assert 'private' not in json.dumps(rows)
    asyncio.run(run())


@pytest.mark.parametrize('broken_cleanup', [False, True])
def test_cancellation_closes_upstream_without_completing_body(tmp_path, broken_cleanup):
    async def run():
        stream = Stream([b'partial', b'never'], gate=asyncio.Event())
        async with gateway_server(tmp_path, lambda _: httpx.Response(
                200, headers={'content-type': 'text/event-stream'}, stream=stream), broken_cleanup=broken_cleanup) as (gateway, url):
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                async with request(client, url) as response:
                    body = response.aiter_bytes()
                    assert await anext(body) == b'partial'
                    tasks = list(gateway.active)
                    assert len(tasks) == 1
                    tasks[0].cancel()
                    result = await asyncio.gather(*tasks, return_exceptions=True)
                    assert isinstance(result[0], asyncio.CancelledError)
                    with pytest.raises(httpx.RemoteProtocolError):
                        await anext(body)
            assert stream.closed
        assert records(tmp_path)[-1]['event'] == 'model.cancelled'
    asyncio.run(run())


def test_provider_error_body_has_a_complete_response_boundary(tmp_path):
    async def run():
        raw = b'{"error":{"message":"bad input"}}'
        async with gateway_server(tmp_path, lambda _: httpx.Response(
                400, headers={'content-type': 'application/json'}, stream=Stream([raw[:7], raw[7:]]))) as (_, url):
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                async with request(client, url) as response:
                    assert response.status_code == 400
                    assert await response.aread() == raw
        # This is transport completion of a 400 response, not successful generation.
        assert records(tmp_path)[-1]['event'] == 'model.completed'
    asyncio.run(run())


@pytest.mark.parametrize('kind, expected', [('transport', 502), ('validation', 413)])
def test_failure_before_response_headers_has_a_bounded_error(tmp_path, monkeypatch, kind, expected):
    async def run():
        def handler(_):
            raise httpx.ConnectError('private-token')
        if kind == 'validation':
            def rejected(*args, **kwargs):
                raise ProjectError('private-token', 413)
            monkeypatch.setattr('opendirector.agent.model_gateway.gateway_chat_payload', rejected)
        async with gateway_server(tmp_path, handler) as (_, url):
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                async with request(client, url) as response:
                    assert response.status_code == expected
                    assert response.headers['content-length'] == '0'
                    assert await response.aread() == b''
    asyncio.run(run())


def test_malformed_reasoning_metadata_cannot_break_forwarding(tmp_path):
    async def run():
        values = [{'choices': None}, {'choices': [None, {'delta': None}]}]
        raw = ''.join('data: ' + json.dumps(value) + '\n\n' for value in values).encode()
        async with gateway_server(tmp_path, lambda _: httpx.Response(
                200, headers={'content-type': 'text/event-stream'}, stream=Stream([raw]))) as (_, url):
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                async with request(client, url) as response:
                    assert await response.aread() == raw
        assert records(tmp_path)[-1]['event'] == 'model.completed'
    asyncio.run(run())


def test_empty_upstream_body_is_explicitly_terminated(tmp_path):
    async def run():
        async with gateway_server(tmp_path, lambda _: httpx.Response(
                400, headers={'content-type': 'application/json'}, stream=Stream([]))) as (_, url):
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                async with request(client, url) as response:
                    assert response.status_code == 400
                    assert await response.aread() == b''
        assert records(tmp_path)[-1]['forwardedBytes'] == 0
    asyncio.run(run())


def test_openai_gpt5_replaces_incoming_max_tokens_and_deepseek_matches_admission(tmp_path):
    from opendirector.integrations.chat_completions import GATEWAY_MAX_TOKENS, gateway_output_limit
    from opendirector_api.agent import _assistant_request

    seen_payloads = []
    cases = [
        ({'id': 'c1', 'kind': 'agent', 'modelId': 'gpt-5', 'url': 'https://api.openai.com/v1', 'apiKey': 'sk-test'}, 'auto', {'max_tokens': 4096}, ('max_completion_tokens', 32768), 32768),
        ({'id': 'c2', 'kind': 'agent', 'modelId': 'gpt-5', 'url': 'https://api.openai.com/v1', 'apiKey': 'sk-test'}, 'high', {'max_tokens': 4096}, ('max_completion_tokens', 65536), 65536),
        ({'id': 'c3', 'kind': 'agent', 'modelId': 'gpt-4o', 'url': 'https://api.openai.com/v1', 'apiKey': 'sk-test'}, 'high', {'max_tokens': 4096}, ('max_completion_tokens', 8192), 8192),
        ({'id': 'c4', 'kind': 'agent', 'modelId': 'gpt-4.1', 'url': 'https://api.openai.com/v1', 'apiKey': 'sk-test'}, 'high', {'max_tokens': 4096}, ('max_completion_tokens', 8192), 8192),
        ({'id': 'c5', 'kind': 'agent', 'modelId': 'deepseek-reasoner', 'url': 'https://api.deepseek.com/v1', 'apiKey': 'sk-ds'}, 'auto', {'max_completion_tokens': 1024}, ('max_tokens', 65536), 65536),
        ({'id': 'c6', 'kind': 'agent', 'modelId': 'deepseek-reasoner', 'url': 'https://api.deepseek.com/v1', 'apiKey': 'sk-ds'}, 'high', {'max_tokens': 1024}, ('max_tokens', 131072), 131072),
        ({'id': 'c7', 'kind': 'agent', 'modelId': 'deepseek-chat', 'url': 'https://api.deepseek.com/v1', 'apiKey': 'sk-ds'}, 'auto', {'max_tokens': 1024}, ('max_tokens', 57344), 57344),
        ({'id': 'c8', 'kind': 'agent', 'modelId': 'deepseek-chat', 'url': 'https://api.deepseek.com/v1', 'apiKey': 'sk-ds'}, 'high', {'max_tokens': 1024}, ('max_tokens', 65536), 65536),
        ({'id': 'c9', 'kind': 'agent', 'modelId': 'qwen-plus', 'url': 'https://dashscope.aliyuncs.com/compatible-mode/v1', 'apiKey': 'sk-q'}, 'auto', {'max_tokens': 1024}, ('max_tokens', 8192), 8192),
        ({'id': 'c10', 'kind': 'agent', 'modelId': 'deepseek-r1-distill-7b', 'url': 'http://localhost:8000/v1', 'apiKey': '', 'connectionType': 'self_hosted', 'selfHostedOptIn': True}, 'high', {'max_tokens': 1024}, ('max_tokens', GATEWAY_MAX_TOKENS), 8192),
        ({'id': 'c11', 'kind': 'agent', 'modelId': 'gpt-5', 'url': 'http://localhost:8000/v1', 'apiKey': '', 'connectionType': 'self_hosted', 'selfHostedOptIn': True}, 'high', {'max_tokens': 1024}, ('max_completion_tokens', GATEWAY_MAX_TOKENS), 8192),
        ({'id': 'c12', 'kind': 'agent', 'modelId': 'qwen-plus', 'url': 'https://models.example.com/v1', 'apiKey': 'sk-x'}, 'high', {'max_tokens': 1024}, ('max_tokens', 8192), 8192),
        ({'id': 'c13', 'kind': 'agent', 'modelId': 'qwen-plus', 'url': 'https://dashscope-intl.aliyuncs.com/compatible-mode/v1', 'apiKey': 'sk-q'}, 'high', {'max_tokens': 1024}, ('max_tokens', 8192), 8192),
        ({'id': 'c14', 'kind': 'agent', 'modelId': 'qwen-plus', 'url': 'https://llm-example.cn-beijing.maas.aliyuncs.com/compatible-mode/v1', 'apiKey': 'sk-q'}, 'high', {'max_tokens': 1024}, ('max_tokens', 8192), 8192),
        ({'id': 'c15', 'kind': 'agent', 'modelId': 'deepseek-r1-distill-7b', 'url': 'http://localhost:8000/v1', 'apiKey': '', 'connectionType': 'self_hosted'}, 'high', {'max_tokens': 1024}, ('max_tokens', 8192), 8192),
        ({'id': 'c16', 'kind': 'agent', 'modelId': 'gpt-5', 'url': 'http://localhost:8000/v1', 'apiKey': '', 'connectionType': 'self_hosted'}, 'high', {'max_tokens': 1024}, ('max_completion_tokens', 8192), 8192),
    ]

    def capture_handler(req: httpx.Request) -> httpx.Response:
        seen_payloads.append(json.loads(req.content.decode('utf-8')))
        return httpx.Response(200, headers={'content-type': 'text/event-stream'}, stream=Stream([b'data: [DONE]\n\n']))

    async def run():
        async with gateway_server(tmp_path, capture_handler) as (gateway, url):
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                for cfg, thinking, incoming, _, _ in cases:
                    gateway.config = cfg
                    gateway.thinking = thinking
                    async with client.stream(
                        'POST',
                        url,
                        headers={'Authorization': 'Bearer local-token'},
                        json={'model': cfg['modelId'], 'messages': [{'role': 'user', 'content': 'hello'}], **incoming},
                    ) as response:
                        assert response.status_code == 200
                        await response.aread()

    asyncio.run(run())
    assert len(seen_payloads) == len(cases)
    for (cfg, thinking, _, (field, limit), admitted), payload in zip(cases, seen_payloads, strict=True):
        other = 'max_tokens' if field == 'max_completion_tokens' else 'max_completion_tokens'
        assert payload[field] == limit
        assert other not in payload
        assert gateway_output_limit(cfg, thinking) == (field, admitted)
        assert _assistant_request(cfg, thinking).parameters == ((field, admitted),)


def test_gateway_budget_expands_only_for_the_self_hosted_choice_or_declared_routes():
    from opendirector.integrations.chat_completions import (
        CHAT_MAX_TOKENS,
        GATEWAY_MAX_TOKENS,
        HOSTED_PROVIDER_HOSTS,
        STRUCTURED_OUTPUT_HOSTS,
        gateway_max_tokens,
        gateway_wait_seconds,
        hosted_provider_host,
        self_hosted_opt_in,
    )

    def config(url, **extra):
        return {'kind': 'agent', 'modelId': 'model', 'url': url, 'apiKey': 'k', **extra}

    assert HOSTED_PROVIDER_HOSTS == STRUCTURED_OUTPUT_HOSTS | {
        'api.minimax.cn', 'api.minimax.io', 'dashscope-intl.aliyuncs.com'}
    assert hosted_provider_host('llm-example.cn-beijing.maas.aliyuncs.com')
    assert hosted_provider_host('ws-example.ap-southeast-1.maas.alibabacloud.com')
    assert not hosted_provider_host('models.example.com')
    assert hosted_provider_host('DASHSCOPE-INTL.ALIYUNCS.COM:443')
    assert hosted_provider_host('llm-example.cn-beijing.maas.aliyuncs.com:8000')
    assert not hosted_provider_host('models.example.com:8000')
    assert not hosted_provider_host('evil.maas.aliyuncs.com.attacker.example')
    assert not self_hosted_opt_in(config('https://models.example.com/v1', connectionType='self_hosted'))
    assert not self_hosted_opt_in(config('https://models.example.com/v1', selfHostedOptIn=False))
    assert not self_hosted_opt_in(config('https://models.example.com/v1', selfHostedOptIn='true'))
    assert not self_hosted_opt_in(config('https://models.example.com/v1', selfHostedOptIn=True))
    assert not self_hosted_opt_in(config('https://models.example.com/v1', connectionType='api', selfHostedOptIn=True))
    assert self_hosted_opt_in(config('https://models.example.com/v1', connectionType='self_hosted', selfHostedOptIn=True))
    for url in ('https://dashscope.aliyuncs.com/compatible-mode/v1',
                'https://dashscope-intl.aliyuncs.com/compatible-mode/v1',
                'https://llm-example.cn-beijing.maas.aliyuncs.com/compatible-mode/v1',
                'https://ws-example.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1',
                'https://open.bigmodel.cn/api/paas/v4', 'https://api.moonshot.cn/v1',
                'https://api.minimax.cn/v1', 'https://api.minimax.io/v1'):
        assert gateway_max_tokens(config(url)) == CHAT_MAX_TOKENS
        assert gateway_max_tokens(config(url), ceiling=65536) == CHAT_MAX_TOKENS
        assert gateway_max_tokens(config(url, connectionType='self_hosted')) == CHAT_MAX_TOKENS
        assert gateway_max_tokens(config(url, selfHostedOptIn=True)) == CHAT_MAX_TOKENS
        assert gateway_max_tokens(config(url, selfHostedOptIn=True), ceiling=65536) == CHAT_MAX_TOKENS
        assert gateway_max_tokens(config(url, connectionType='self_hosted', selfHostedOptIn=True)) == CHAT_MAX_TOKENS
        assert gateway_wait_seconds(config(url)) == 180
        assert gateway_wait_seconds(config(url, connectionType='self_hosted', selfHostedOptIn=True)) == 180
    for url in ('https://models.example.com/v1', 'http://localhost:8000/v1'):
        chosen = config(url, connectionType='self_hosted', selfHostedOptIn=True)
        assert gateway_max_tokens(config(url)) == CHAT_MAX_TOKENS
        assert gateway_max_tokens(config(url, connectionType='api')) == CHAT_MAX_TOKENS
        assert gateway_max_tokens(config(url, connectionType='self_hosted')) == CHAT_MAX_TOKENS
        assert gateway_max_tokens(config(url, selfHostedOptIn=True)) == CHAT_MAX_TOKENS
        assert gateway_max_tokens(config(url, connectionType='api', selfHostedOptIn=True)) == CHAT_MAX_TOKENS
        assert gateway_wait_seconds(config(url)) == 180
        assert gateway_wait_seconds(config(url, connectionType='self_hosted')) == 180
        assert gateway_wait_seconds(config(url, connectionType='api', selfHostedOptIn=True)) == 180
        assert gateway_max_tokens(chosen) == GATEWAY_MAX_TOKENS
        assert gateway_max_tokens(config(url), ceiling=65536) == GATEWAY_MAX_TOKENS
        assert gateway_max_tokens(config(url), ceiling=16384) == 16384
        assert gateway_max_tokens(chosen, ceiling=16384) == 16384
        assert gateway_max_tokens(chosen, ceiling=4096) == CHAT_MAX_TOKENS
        assert gateway_wait_seconds(chosen) == 720
        assert gateway_wait_seconds(config(url), ceiling=16384) == 360


def test_motion_max_tokens_preserves_self_hosted_and_openai_ceilings():
    from opendirector.application.motion.motion_generation import _motion_max_tokens
    from opendirector.integrations.chat_completions import CHAT_MAX_TOKENS, GATEWAY_MAX_TOKENS, gateway_max_tokens

    local_gpt5 = {'url': 'http://localhost:8000/v1', 'modelId': 'gpt-5'}
    local_ds_flash = {'url': 'http://localhost:8000/v1', 'modelId': 'deepseek-flash'}
    local_ds_chat = {'url': 'http://localhost:8000/v1', 'modelId': 'deepseek-chat'}
    openai_legacy = {'url': 'https://api.openai.com/v1', 'modelId': 'gpt-4o'}

    assert _motion_max_tokens(local_gpt5, 'auto') == 32768
    assert _motion_max_tokens(local_gpt5, 'high') == 65536

    assert _motion_max_tokens(local_ds_flash, 'off') == 32768
    assert _motion_max_tokens(local_ds_flash, 'auto') == 65536
    assert _motion_max_tokens(local_ds_flash, 'high') == 131072

    assert _motion_max_tokens(local_ds_chat, 'off') == 16384
    assert _motion_max_tokens(local_ds_chat, 'auto') == 32768

    assert _motion_max_tokens(openai_legacy, 'auto') == 32768
    assert _motion_max_tokens(openai_legacy, 'high') == 65536
    assert gateway_max_tokens(openai_legacy, 'high') == CHAT_MAX_TOKENS

    for config in (local_gpt5, local_ds_flash, local_ds_chat):
        assert gateway_max_tokens(config, 'high') == CHAT_MAX_TOKENS
        assert gateway_max_tokens({**config, 'connectionType': 'self_hosted'}, 'high') == CHAT_MAX_TOKENS
        assert gateway_max_tokens({**config, 'selfHostedOptIn': True}, 'high') == CHAT_MAX_TOKENS
        assert gateway_max_tokens({**config, 'connectionType': 'self_hosted', 'selfHostedOptIn': True}, 'high') == GATEWAY_MAX_TOKENS


def test_gateway_budget_follows_the_declared_ceiling_and_the_admitted_floor():
    from opendirector.integrations.chat_completions import (
        CHAT_MAX_TOKENS,
        GATEWAY_MAX_TOKENS,
        gateway_chat_payload,
        gateway_max_tokens,
    )

    self_hosted = {'url': 'http://localhost:8000/v1', 'modelId': 'reasoning-model', 'apiKey': '',
                   'connectionType': 'self_hosted', 'selfHostedOptIn': True}

    assert gateway_max_tokens(self_hosted) == GATEWAY_MAX_TOKENS
    assert gateway_max_tokens(self_hosted, ceiling=16384) == 16384
    assert gateway_max_tokens(self_hosted, ceiling=8192) == CHAT_MAX_TOKENS
    assert gateway_max_tokens(self_hosted, ceiling=1024) == CHAT_MAX_TOKENS
    assert gateway_chat_payload(self_hosted, [], ceiling=16384)['max_tokens'] == 16384
    known = {'url': 'https://dashscope.aliyuncs.com/compatible-mode/v1', 'modelId': 'qwen-plus'}
    assert gateway_max_tokens(known, ceiling=65536) == CHAT_MAX_TOKENS
    undeclared = {'url': 'http://localhost:8000/v1', 'modelId': 'reasoning-model', 'apiKey': ''}
    assert gateway_max_tokens(undeclared) == CHAT_MAX_TOKENS
    assert gateway_chat_payload(undeclared, [])['max_tokens'] == CHAT_MAX_TOKENS


def test_gateway_wait_follows_the_output_budget():
    from opendirector.integrations.chat_completions import (
        CHAT_MAX_TOKENS,
        gateway_max_tokens,
        gateway_wait_seconds,
    )

    self_hosted = {'url': 'http://localhost:8000/v1', 'modelId': 'reasoning-model', 'apiKey': '',
                   'connectionType': 'self_hosted', 'selfHostedOptIn': True}
    assert gateway_wait_seconds(self_hosted) == 720
    assert gateway_wait_seconds(self_hosted, ceiling=16384) == 360
    assert gateway_wait_seconds(self_hosted, ceiling=8192) == 180
    legacy = {'url': 'http://localhost:8000/v1', 'modelId': 'reasoning-model', 'apiKey': '',
              'connectionType': 'self_hosted'}
    assert gateway_wait_seconds(legacy) == 180
    known = {'url': 'https://api.openai.com/v1', 'modelId': 'gpt-5'}
    assert gateway_max_tokens(known) > CHAT_MAX_TOKENS
    assert gateway_wait_seconds(known) == 180


def test_saved_agent_connection_decides_the_budget_the_gateway_asks_for(tmp_path):
    from opendirector.infrastructure.model_configs import ModelConfigs

    configs = ModelConfigs(tmp_path)
    saved = [configs.save('agent', 'http://localhost:8000/v1', 'reasoning-model', '',
                          connection_type=connection_type, auth_mode='none',
                          self_hosted_opt_in=connection_type == 'self_hosted')
             for connection_type in ('self_hosted', 'api')]
    assert [row['connectionType'] for row in saved] == ['self_hosted', 'api']
    assert [row.get('selfHostedOptIn') for row in saved] == [True, None]
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)['max_tokens'])
        return httpx.Response(200, json={'text': 'ok'})

    async def run():
        for row in saved:
            gateway = ModelGateway(configs.resolve(row['id'], 'agent'), 'auto',
                                   'local-token', 'project', 'turn', httpx.MockTransport(handler))
            server = await asyncio.start_server(gateway.connect, '127.0.0.1', 0)
            try:
                url = f'http://127.0.0.1:{server.sockets[0].getsockname()[1]}/chat/completions'
                async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                    response = await client.post(url, headers={'Authorization': 'Bearer local-token'},
                                                 json={'messages': [{'role': 'user', 'content': 'hello'}]})
                    assert response.status_code == 200
            finally:
                server.close()
                await server.wait_closed()
                await asyncio.gather(*list(gateway.active))

    asyncio.run(run())
    assert sent == [32768, 8192]


def test_switching_back_to_provider_api_removes_the_self_hosted_budget(tmp_path):
    from opendirector.infrastructure.model_configs import ModelConfigs

    configs = ModelConfigs(tmp_path)
    saved = configs.save('agent', 'http://localhost:8000/v1', 'reasoning-model', '',
                         connection_type='self_hosted', auth_mode='none', self_hosted_opt_in=True)
    assert saved['connectionType'] == 'self_hosted' and saved['selfHostedOptIn'] is True
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)['max_tokens'])
        return httpx.Response(200, json={'text': 'ok'})

    async def ask(config):
        gateway = ModelGateway(config, 'auto', 'local-token', 'project', 'turn', httpx.MockTransport(handler))
        wait = gateway._wait_seconds()
        server = await asyncio.start_server(gateway.connect, '127.0.0.1', 0)
        try:
            url = f'http://127.0.0.1:{server.sockets[0].getsockname()[1]}/chat/completions'
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                response = await client.post(url, headers={'Authorization': 'Bearer local-token'},
                                             json={'messages': [{'role': 'user', 'content': 'hello'}]})
                assert response.status_code == 200
        finally:
            server.close()
            await server.wait_closed()
            await asyncio.gather(*list(gateway.active))
        return wait

    assert asyncio.run(ask(configs.resolve(saved['id'], 'agent'))) == 720

    switched = configs.save('agent', 'http://localhost:8000/v1', 'reasoning-model', '', saved['id'],
                            connection_type='api', auth_mode='none')
    assert switched['connectionType'] == 'api' and 'selfHostedOptIn' not in switched
    stored = ModelConfigs(tmp_path).resolve(saved['id'], 'agent')
    assert stored['connectionType'] == 'api' and 'selfHostedOptIn' not in stored
    assert asyncio.run(ask(stored)) == 180

    chosen = configs.save_many('agent', 'http://localhost:8000/v1', ['reasoning-model'], '', saved['id'],
                               connection_type='self_hosted', protocol='openai', auth_mode='none',
                               proxy_mode='direct', self_hosted_opt_in=True)[0]
    assert chosen['connectionType'] == 'self_hosted' and chosen['selfHostedOptIn'] is True
    batch = configs.save_many('agent', 'http://localhost:8000/v1', ['reasoning-model'], '', saved['id'],
                              connection_type='api', protocol='openai', auth_mode='none', proxy_mode='direct')[0]
    assert batch['connectionType'] == 'api' and 'selfHostedOptIn' not in batch
    assert 'selfHostedOptIn' not in ModelConfigs(tmp_path).resolve(saved['id'], 'agent')
    assert sent == [32768, 8192]


def test_switching_one_row_of_a_service_back_to_provider_api_clears_every_row(tmp_path):
    from opendirector.infrastructure.model_configs import ModelConfigs

    configs = ModelConfigs(tmp_path)
    rows = configs.save_many('agent', 'http://localhost:8000/v1', ['reasoning-model', 'second-model'], '', None,
                             connection_type='self_hosted', protocol='openai', auth_mode='none',
                             proxy_mode='direct', self_hosted_opt_in=True)
    assert [row['selfHostedOptIn'] for row in rows] == [True, True]
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)['max_tokens'])
        return httpx.Response(200, json={'text': 'ok'})

    async def ask(config):
        gateway = ModelGateway(config, 'auto', 'local-token', 'project', 'turn', httpx.MockTransport(handler))
        wait = gateway._wait_seconds()
        server = await asyncio.start_server(gateway.connect, '127.0.0.1', 0)
        try:
            url = f'http://127.0.0.1:{server.sockets[0].getsockname()[1]}/chat/completions'
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                response = await client.post(url, headers={'Authorization': 'Bearer local-token'},
                                             json={'messages': [{'role': 'user', 'content': 'hello'}]})
                assert response.status_code == 200
        finally:
            server.close()
            await server.wait_closed()
            await asyncio.gather(*list(gateway.active))
        return wait

    def stored_rows():
        return [(row['connectionType'], row.get('selfHostedOptIn')) for row in ModelConfigs(tmp_path).list()]

    def stored_file_holds_marker():
        return 'selfHostedOptIn' in (tmp_path / '.opendirector' / 'models.json').read_text(encoding='utf-8')

    assert asyncio.run(ask(configs.resolve(rows[0]['id'], 'agent'))) == 720

    switched = configs.save('agent', 'http://localhost:8000/v1', 'reasoning-model', '', rows[0]['id'],
                            connection_type='api', auth_mode='none')
    assert switched['connectionType'] == 'api' and 'selfHostedOptIn' not in switched
    assert stored_rows() == [('api', None), ('api', None)]
    assert not stored_file_holds_marker()
    assert asyncio.run(ask(ModelConfigs(tmp_path).resolve(rows[1]['id'], 'agent'))) == 180

    chosen = configs.save_many('agent', 'http://localhost:8000/v1', ['reasoning-model', 'second-model'], '',
                               rows[0]['id'], connection_type='self_hosted', protocol='openai',
                               auth_mode='none', proxy_mode='direct', self_hosted_opt_in=True)
    assert [row['selfHostedOptIn'] for row in chosen] == [True, True]
    assert stored_rows() == [('self_hosted', True), ('self_hosted', True)]
    assert stored_file_holds_marker()

    batch = configs.save_many('agent', 'http://localhost:8000/v1', ['reasoning-model', 'second-model'], '',
                              rows[0]['id'], connection_type='api', protocol='openai', auth_mode='none',
                              proxy_mode='direct')
    assert [row['connectionType'] for row in batch] == ['api', 'api']
    assert stored_rows() == [('api', None), ('api', None)]
    assert not stored_file_holds_marker()
    assert asyncio.run(ask(ModelConfigs(tmp_path).resolve(rows[1]['id'], 'agent'))) == 180
    assert sent == [32768, 8192, 8192]


def test_legacy_self_hosted_record_keeps_the_admitted_budget_until_the_choice_is_saved(tmp_path):
    from opendirector.infrastructure.model_configs import ModelConfigs

    configs = ModelConfigs(tmp_path)
    config_id = '2f1c9a0e-0f2d-4a5e-9a1b-6f3c8d2e4b70'
    provider_id = '9c0b1d2e-3f4a-4b5c-8d6e-7f8091a2b3c4'
    configs.path.write_text(json.dumps({
        'version': 1,
        'models': [{
            'id': config_id, 'kind': 'agent', 'modelId': 'reasoning-model', 'protocol': 'openai',
            'proxyMode': 'direct', 'providerId': provider_id, 'videoAdapter': 'auto',
            'inputModalities': ['text'], 'videoCapabilities': None,
        }],
        'services': {provider_id: {
            'url': 'https://llm.example.com/v1', 'apiKey': 'sk-legacy',
            'connectionType': 'self_hosted', 'authMode': 'bearer',
        }},
    }), encoding='utf-8')
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)['max_tokens'])
        return httpx.Response(200, json={'text': 'ok'})

    async def ask(config):
        gateway = ModelGateway(config, 'auto', 'local-token', 'project', 'turn', httpx.MockTransport(handler))
        server = await asyncio.start_server(gateway.connect, '127.0.0.1', 0)
        try:
            url = f'http://127.0.0.1:{server.sockets[0].getsockname()[1]}/chat/completions'
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                response = await client.post(url, headers={'Authorization': 'Bearer local-token'},
                                             json={'messages': [{'role': 'user', 'content': 'hello'}]})
                assert response.status_code == 200
        finally:
            server.close()
            await server.wait_closed()
            await asyncio.gather(*list(gateway.active))
        return gateway._wait_seconds()

    def save(chosen):
        return configs.save_many('agent', 'https://llm.example.com/v1', ['reasoning-model'], '', config_id,
                                 connection_type='self_hosted', protocol='openai', auth_mode='bearer',
                                 proxy_mode='direct', self_hosted_opt_in=chosen)[0]

    legacy = configs.resolve(config_id, 'agent')
    assert legacy['connectionType'] == 'self_hosted' and 'selfHostedOptIn' not in legacy
    assert 'selfHostedOptIn' not in configs.list()[0]
    assert asyncio.run(ask(legacy)) == 180

    untouched = save(False)
    assert untouched['connectionType'] == 'self_hosted' and 'selfHostedOptIn' not in untouched
    reloaded = ModelConfigs(tmp_path).resolve(config_id, 'agent')
    assert reloaded['connectionType'] == 'self_hosted' and 'selfHostedOptIn' not in reloaded
    assert asyncio.run(ask(reloaded)) == 180

    chosen = save(True)
    assert chosen['connectionType'] == 'self_hosted' and chosen['selfHostedOptIn'] is True
    reloaded = ModelConfigs(tmp_path).resolve(config_id, 'agent')
    assert reloaded['selfHostedOptIn'] is True
    assert ModelConfigs(tmp_path).list()[0]['selfHostedOptIn'] is True
    assert asyncio.run(ask(reloaded)) == 720
    assert sent == [8192, 8192, 32768]


def test_refused_output_budget_falls_back_once_per_request(tmp_path):
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        budget = body['max_tokens']
        prompt = body['messages'][0]['content']
        sent.append((prompt, budget))
        if budget > 8192 and prompt == 'long prompt':
            return httpx.Response(400, json={'error': {'message': 'prompt plus max_tokens exceeds context', 'type': 'invalid_request_error'}})
        return httpx.Response(200, json={'text': 'ok'})

    async def run():
        gateway = ModelGateway({'modelId': 'small-context', 'url': 'http://localhost:8000/v1', 'apiKey': '',
                                'connectionType': 'self_hosted', 'selfHostedOptIn': True}, 'auto',
                               'local-token', 'project', 'turn', httpx.MockTransport(handler))
        assert gateway._wait_seconds() == 720
        server = await asyncio.start_server(gateway.connect, '127.0.0.1', 0)
        try:
            url = f'http://127.0.0.1:{server.sockets[0].getsockname()[1]}/chat/completions'
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                for prompt in ('long prompt', 'short prompt'):
                    response = await client.post(url, headers={'Authorization': 'Bearer local-token'},
                                                 json={'messages': [{'role': 'user', 'content': prompt}]})
                    assert response.status_code == 200 and response.json() == {'text': 'ok'}
        finally:
            server.close()
            await server.wait_closed()
            await asyncio.gather(*list(gateway.active))
        assert sent == [('long prompt', 32768), ('long prompt', 8192), ('short prompt', 32768)]
        assert gateway._wait_seconds() == 720

    asyncio.run(run())


def test_refusal_at_or_below_the_admitted_budget_is_relayed_without_retry(tmp_path):
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)['max_tokens'])
        return httpx.Response(400, json={'error': 'bad request'})

    async def run():
        gateway = ModelGateway({'modelId': 'fixture', 'url': 'http://provider.invalid', 'authMode': 'none'},
                               'auto', 'local-token', 'project', 'turn', httpx.MockTransport(handler), ceiling=8192)
        server = await asyncio.start_server(gateway.connect, '127.0.0.1', 0)
        try:
            url = f'http://127.0.0.1:{server.sockets[0].getsockname()[1]}/chat/completions'
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                async with request(client, url) as response:
                    assert response.status_code == 400
                    await response.aread()
        finally:
            server.close()
            await server.wait_closed()
            await asyncio.gather(*list(gateway.active))
        assert sent == [8192]

    asyncio.run(run())


def test_undeclared_host_asks_for_the_admitted_budget_and_is_not_retried(tmp_path):
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)['max_tokens'])
        return httpx.Response(400, json={'error': {'message': 'max_tokens exceeds the context window'}})

    async def run():
        trace = tmp_path / 'model.jsonl'
        gateway = ModelGateway({'modelId': 'fixture', 'url': 'http://localhost:8000/v1', 'apiKey': ''}, 'auto',
                               'local-token', 'project', 'turn', httpx.MockTransport(handler),
                               trace_path=trace)
        server = await asyncio.start_server(gateway.connect, '127.0.0.1', 0)
        try:
            url = f'http://127.0.0.1:{server.sockets[0].getsockname()[1]}/chat/completions'
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                async with request(client, url) as response:
                    assert response.status_code == 400
                    await response.aread()
        finally:
            server.close()
            await server.wait_closed()
            await asyncio.gather(*list(gateway.active))
        assert sent == [8192]
        assert gateway._wait_seconds() == 180
        traced = records(tmp_path)
        assert [record['event'] for record in traced] == ['model.request', 'model.response', 'model.completed']

    asyncio.run(run())


def test_refusal_that_persists_at_the_admitted_budget_is_relayed_after_the_retry(tmp_path):
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)['max_tokens'])
        return httpx.Response(422, json={'detail': 'messages: unsupported content type'})

    async def run():
        trace = tmp_path / 'model.jsonl'
        gateway = ModelGateway({'modelId': 'fixture', 'url': 'http://localhost:8000/v1', 'apiKey': '',
                                'connectionType': 'self_hosted', 'selfHostedOptIn': True}, 'auto',
                               'local-token', 'project', 'turn', httpx.MockTransport(handler),
                               trace_path=trace)
        server = await asyncio.start_server(gateway.connect, '127.0.0.1', 0)
        try:
            url = f'http://127.0.0.1:{server.sockets[0].getsockname()[1]}/chat/completions'
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                async with request(client, url) as response:
                    assert response.status_code == 422
                    await response.aread()
        finally:
            server.close()
            await server.wait_closed()
            await asyncio.gather(*list(gateway.active))
        assert sent == [32768, 8192]
        assert gateway._wait_seconds() == 720
        traced = records(tmp_path)
        assert [record['event'] for record in traced] == [
            'model.request', 'model.budget_retried', 'model.response', 'model.completed']
        assert (traced[1]['status'], traced[1]['budget']) == (422, 8192)

    asyncio.run(run())


@pytest.mark.parametrize('status', [400, 413, 422])
def test_refused_output_budget_is_retried_for_request_rejection_statuses(tmp_path, status):
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        budget = json.loads(request.content)['max_tokens']
        sent.append(budget)
        if budget > 8192:
            return httpx.Response(status, json={'error': {'message': 'max_tokens exceeds the context window'}})
        return httpx.Response(200, json={'text': 'ok'})

    async def run():
        trace = tmp_path / 'model.jsonl'
        gateway = ModelGateway({'modelId': 'fixture', 'url': 'http://localhost:8000/v1', 'apiKey': '',
                                'connectionType': 'self_hosted', 'selfHostedOptIn': True}, 'auto',
                               'local-token', 'project', 'turn', httpx.MockTransport(handler),
                               trace_path=trace)
        server = await asyncio.start_server(gateway.connect, '127.0.0.1', 0)
        try:
            url = f'http://127.0.0.1:{server.sockets[0].getsockname()[1]}/chat/completions'
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                response = await client.post(url, headers={'Authorization': 'Bearer local-token'},
                                             json={'messages': [{'role': 'user', 'content': 'hello'}]})
                assert response.status_code == 200 and response.json() == {'text': 'ok'}
        finally:
            server.close()
            await server.wait_closed()
            await asyncio.gather(*list(gateway.active))
        assert sent == [32768, 8192]
        traced = records(tmp_path)
        assert [record['event'] for record in traced] == [
            'model.request', 'model.budget_retried', 'model.response', 'model.completed']
        assert (traced[1]['status'], traced[1]['budget']) == (status, 8192)

    asyncio.run(run())


@pytest.mark.parametrize('status', [401, 403, 404, 408, 429, 500, 502, 503])
def test_failures_unrelated_to_the_output_budget_are_not_retried(tmp_path, status):
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)['max_tokens'])
        return httpx.Response(status, json={'error': {'message': 'provider failure'}})

    async def run():
        trace = tmp_path / 'model.jsonl'
        gateway = ModelGateway({'modelId': 'fixture', 'url': 'http://localhost:8000/v1', 'apiKey': '',
                                'connectionType': 'self_hosted', 'selfHostedOptIn': True}, 'auto',
                               'local-token', 'project', 'turn', httpx.MockTransport(handler),
                               trace_path=trace)
        server = await asyncio.start_server(gateway.connect, '127.0.0.1', 0)
        try:
            url = f'http://127.0.0.1:{server.sockets[0].getsockname()[1]}/chat/completions'
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                async with request(client, url) as response:
                    assert response.status_code == status
                    assert json.loads(await response.aread()) == {'error': {'message': 'provider failure'}}
        finally:
            server.close()
            await server.wait_closed()
            await asyncio.gather(*list(gateway.active))
        assert sent == [32768]
        traced = records(tmp_path)
        assert [record['event'] for record in traced] == ['model.request', 'model.response', 'model.completed']
        assert traced[1]['status'] == status

    asyncio.run(run())


def test_refused_budget_retry_waits_only_as_long_as_the_admitted_budget(tmp_path, monkeypatch):
    from opendirector.agent import model_gateway as gateway_module

    monkeypatch.setattr(
        gateway_module, 'gateway_wait_seconds',
        lambda config, thinking=None, ceiling=None: 0.3 if ceiling == 8192 else 3.0,
    )
    sent = []

    class Trickle(httpx.AsyncByteStream):
        def __init__(self):
            self.closed = False

        async def __aiter__(self):
            while not self.closed:
                yield b'data: {"choices":[{"index":0,"delta":{"content":"."}}]}\n\n'
                await asyncio.sleep(0.02)

        async def aclose(self):
            self.closed = True

    def handler(request: httpx.Request) -> httpx.Response:
        budget = json.loads(request.content)['max_tokens']
        sent.append(budget)
        if budget > 8192:
            return httpx.Response(400, json={'error': {'message': 'max_tokens exceeds the context window'}})
        return httpx.Response(200, headers={'content-type': 'text/event-stream'}, stream=Trickle())

    async def run():
        trace = tmp_path / 'model.jsonl'
        gateway = ModelGateway({'modelId': 'fixture', 'url': 'http://localhost:8000/v1', 'apiKey': '',
                                'connectionType': 'self_hosted', 'selfHostedOptIn': True}, 'auto',
                               'local-token', 'project', 'turn', httpx.MockTransport(handler),
                               trace_path=trace)
        server = await asyncio.start_server(gateway.connect, '127.0.0.1', 0)
        try:
            url = f'http://127.0.0.1:{server.sockets[0].getsockname()[1]}/chat/completions'
            loop = asyncio.get_running_loop()
            started = loop.time()
            async with httpx.AsyncClient(trust_env=False, timeout=10) as client:
                async with request(client, url) as response:
                    assert response.status_code == 200
                    with pytest.raises(httpx.RemoteProtocolError):
                        await response.aread()
            elapsed = loop.time() - started
        finally:
            server.close()
            await server.wait_closed()
            await asyncio.gather(*list(gateway.active))
        assert sent == [32768, 8192]
        assert elapsed < 1.5
        traced = records(tmp_path)
        assert [record['event'] for record in traced] == [
            'model.request', 'model.budget_retried', 'model.response', 'model.error']
        assert traced[-1]['error'] == 'TimeoutError'

    asyncio.run(run())


def test_sse_and_json_usage_observability_with_turn_summary(tmp_path):
    async def run():
        responses = iter([
            httpx.Response(
                200,
                headers={'content-type': 'text/event-stream'},
                stream=Stream([
                    b'data: {"choices":[{"index":0,"delta":{"reasoning_content":"step 1"}}]}\n\n',
                    b'data: {"choices":[],"usage":{"prompt_tokens":1000,"completion_tokens":120,"total_tokens":1120,'
                    b'"prompt_tokens_details":{"cached_tokens":750},'
                    b'"completion_tokens_details":{"reasoning_tokens":45}}}'
                ]),
            ),
            httpx.Response(
                200,
                headers={'content-type': 'application/json; charset=utf-8'},
                stream=Stream([
                    json.dumps({
                        'choices': [{'message': {'role': 'assistant', 'content': 'done'}}],
                        'usage': {
                            'prompt_tokens': 600,
                            'completion_tokens': 80,
                            'prompt_cache_hit_tokens': 450,
                            'prompt_cache_miss_tokens': 150,
                        },
                    }).encode()
                ]),
            ),
            httpx.Response(
                400,
                headers={'content-type': 'application/json'},
                stream=Stream([b'{"error":"bad request"}']),
            ),
            httpx.Response(
                400,
                headers={'content-type': 'application/json'},
                stream=Stream([b'{"error":"bad request"}']),
            ),
        ])
        async with gateway_server(tmp_path, lambda _: next(responses)) as (gateway, url):
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                for expected_status in (200, 200, 400):
                    async with request(client, url) as response:
                        assert response.status_code == expected_status
                        await response.aread()
            summary = gateway.close()
            assert gateway.close() == summary

        rows = records(tmp_path)
        assert [row['budget'] for row in rows if row['event'] == 'model.budget_retried'] == [8192]
        completed = [row for row in rows if row['event'] == 'model.completed']
        assert len(completed) == 3
        assert completed[0]['usage'] == {
            'promptTokens': 1000,
            'completionTokens': 120,
            'totalTokens': 1120,
            'cachedPromptTokens': 750,
            'cacheMissPromptTokens': 250,
            'reasoningTokens': 45,
        }
        assert completed[1]['usage'] == {
            'promptTokens': 600,
            'completionTokens': 80,
            'totalTokens': 680,
            'cachedPromptTokens': 450,
            'cacheMissPromptTokens': 150,
        }
        assert 'usage' not in completed[2]

        summaries = [row for row in rows if row['event'] == 'turn.usage']
        assert len(summaries) == 1
        assert summaries[0]['requestCount'] == 3
        assert summaries[0]['completedRequests'] == 2
        assert summaries[0]['usageReportedRequests'] == 2
        assert summaries[0]['promptTokens'] == 1600
        assert summaries[0]['completionTokens'] == 200
        assert summaries[0]['totalTokens'] == 1800
        assert summaries[0]['cachedPromptTokens'] == 1200
        assert summaries[0]['reasoningTokens'] == 45
        assert summaries[0]['cacheHitRate'] == 0.75
    asyncio.run(run())


def test_malformed_or_oversized_json_usage_never_breaks_forwarding(tmp_path):
    from opendirector.agent.model_gateway import MAX_JSON_USAGE_BYTES, normalize_usage

    assert normalize_usage(None) is None
    assert normalize_usage({'prompt_tokens': True, 'completion_tokens': -1}) is None

    async def run():
        oversized = b'{"padding":"' + (b'x' * (MAX_JSON_USAGE_BYTES + 32)) + b'","usage":{"prompt_tokens":10}}'
        async with gateway_server(tmp_path, lambda _: httpx.Response(
                200, headers={'content-type': 'application/json'}, stream=Stream([oversized[:4096], oversized[4096:]]))) as (gateway, url):
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                async with request(client, url) as response:
                    assert response.status_code == 200
                    assert await response.aread() == oversized
            summary = gateway.close()
            assert summary['completedRequests'] == 1
            assert summary['usageReportedRequests'] == 0
            assert summary['cacheHitRate'] is None
    asyncio.run(run())


def test_split_sse_chunks_and_cache_read_write_token_dialects(tmp_path):
    async def run():
        stream = Stream([
            b'data: {"choices":[{"index":0,"delta":{"content":"hello"}}],"usage":{"input_tokens":800,"cache_read_input_tokens":600,"cache_creation_input_tokens":120}}\n\n',
            b'data: {"choices":[{"index":0,"delta":{"content":" world"}}],"usage":null}\n\n',
            b'data: {"choices":[],"usage":{"output_tokens":95,"output_tokens_details":{"reasoning_tokens":30}}}\n\n',
            b'data: [DONE]\n\n',
        ])
        async with gateway_server(
            tmp_path, lambda _: httpx.Response(200, headers={'content-type': 'text/event-stream'}, stream=stream)
        ) as (gateway, url):
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                async with request(client, url) as response:
                    assert response.status_code == 200
                    await response.aread()
            summary = gateway.close()

        completed = [row for row in records(tmp_path) if row['event'] == 'model.completed']
        assert len(completed) == 1
        assert completed[0]['usage'] == {
            'promptTokens': 800,
            'completionTokens': 95,
            'totalTokens': 895,
            'cachedPromptTokens': 600,
            'cacheWritePromptTokens': 120,
            'cacheMissPromptTokens': 200,
            'reasoningTokens': 30,
        }
        assert summary['cachedPromptTokens'] == 600
        assert summary['cacheWritePromptTokens'] == 120
        assert summary['cacheHitRate'] == 0.75
    asyncio.run(run())

def test_compaction_summary_requests_disable_turn_reasoning(tmp_path):
    seen = []

    def capture_handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            headers={'content-type': 'text/event-stream'},
            stream=Stream([b'data: [DONE]\n\n']),
        )

    summary = [
        {'role': 'system', 'content': COMPACTION_SYSTEM_PROMPT},
        {'role': 'user', 'content': [{'type': 'text', 'text': '<conversation>old work</conversation>'}]},
    ]
    ordinary = [
        {'role': 'system', 'content': 'OpenDirector agent instructions.'},
        {'role': 'user', 'content': f'Quote this instruction: {COMPACTION_SYSTEM_PROMPT} Output only the summary.'},
        {'role': 'assistant', 'content': 'Noted the context summarization assistant wording.'},
    ]

    async def run():
        async with gateway_server(tmp_path, capture_handler) as (gateway, url):
            configs = [
                {'modelId': 'glm-4.5', 'url': 'https://open.bigmodel.cn/api/paas/v4', 'authMode': 'none'},
                {'modelId': 'deepseek-chat', 'url': 'https://api.deepseek.com/v1', 'authMode': 'none'},
            ]
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                for cfg in configs:
                    gateway.config, gateway.thinking = cfg, 'high'
                    for messages in (ordinary, summary):
                        async with client.stream(
                            'POST',
                            url,
                            headers={'Authorization': 'Bearer local-token'},
                            json={'messages': messages},
                        ) as response:
                            assert response.status_code == 200
                            await response.aread()

    asyncio.run(run())
    assert len(seen) == 4
    glm_ordinary, glm_summary, deepseek_ordinary, deepseek_summary = seen
    assert glm_ordinary['reasoning_effort'] == 'max'
    assert 'reasoning_effort' not in glm_summary
    assert deepseek_ordinary['thinking'] == {'type': 'enabled'}
    assert deepseek_ordinary['reasoning_effort'] == 'max'
    assert deepseek_summary['thinking'] == {'type': 'disabled'}
    assert 'reasoning_effort' not in deepseek_summary
    assert glm_ordinary['max_tokens'] > 4096
    assert deepseek_ordinary['max_tokens'] > 4096
    assert glm_summary['max_tokens'] == 4096
    assert deepseek_summary['max_tokens'] == 4096


def test_compaction_summary_requests_cap_output_tokens(tmp_path):
    from opendirector.agent.model_gateway import COMPACTION_MAX_TOKENS
    from opendirector.integrations.chat_completions import gateway_max_tokens

    summary = [
        {'role': 'system', 'content': COMPACTION_SYSTEM_PROMPT},
        {'role': 'user', 'content': [{'type': 'text', 'text': '<conversation>old work</conversation>'}]},
    ]
    ordinary = [
        {'role': 'user', 'content': f'Please explain: {COMPACTION_SYSTEM_PROMPT} Output only the summary.'},
    ]
    seen = []

    def capture_handler(req: httpx.Request) -> httpx.Response:
        seen.append(json.loads(req.content))
        return httpx.Response(
            200,
            headers={'content-type': 'text/event-stream'},
            stream=Stream([b'data: [DONE]\n\n']),
        )

    configs = [
        ({'modelId': 'glm-4.5', 'url': 'https://open.bigmodel.cn/api/paas/v4', 'authMode': 'none'}, 'max_tokens'),
        ({'modelId': 'gpt-5', 'url': 'https://api.openai.com/v1', 'authMode': 'none'}, 'max_completion_tokens'),
    ]
    requests = [
        (summary, {}),
        (summary, {'max_tokens': 2048}),
        (summary, {'max_completion_tokens': 1024}),
        (ordinary, {'max_tokens': 2048}),
    ]

    async def run():
        async with gateway_server(tmp_path, capture_handler) as (gateway, url):
            async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
                for cfg, _ in configs:
                    gateway.config = cfg
                    gateway.thinking = 'high'
                    for messages, incoming in requests:
                        async with client.stream(
                            'POST',
                            url,
                            headers={'Authorization': 'Bearer local-token'},
                            json={'messages': messages, **incoming},
                        ) as response:
                            assert response.status_code == 200
                            await response.aread()

    asyncio.run(run())
    assert len(seen) == len(configs) * len(requests)
    for index, (cfg, field) in enumerate(configs):
        outputs = seen[index * len(requests):(index + 1) * len(requests)]
        assert [payload[field] for payload in outputs[:3]] == [COMPACTION_MAX_TOKENS, 2048, 1024]
        assert outputs[3][field] == gateway_max_tokens(cfg, 'high') > COMPACTION_MAX_TOKENS


def test_compaction_detection_requires_summarization_system_message():
    from opendirector.agent.model_gateway import is_compaction_request

    summary = [
        {'role': 'system', 'content': COMPACTION_SYSTEM_PROMPT},
        {'role': 'user', 'content': [{'type': 'text', 'text': '<conversation>old work</conversation>'}]},
    ]
    assert is_compaction_request(summary)
    assert is_compaction_request([
        {'role': 'developer', 'content': [{'type': 'text', 'text': f'  {COMPACTION_SYSTEM_PROMPT}'}]},
        {'role': 'user', 'content': 'summarize'},
    ])
    assert not is_compaction_request([
        {'role': 'system', 'content': 'OpenDirector agent instructions.'},
        {'role': 'user', 'content': COMPACTION_SYSTEM_PROMPT},
        {'role': 'assistant', 'content': f'Quoted: {COMPACTION_SYSTEM_PROMPT}'},
        {'role': 'tool', 'content': COMPACTION_SYSTEM_PROMPT},
    ])
    assert not is_compaction_request([
        {'role': 'system', 'content': f'Follow these notes: {COMPACTION_SYSTEM_PROMPT}'},
    ])
    assert not is_compaction_request(None)


def test_a_multi_category_connection_carries_the_self_hosted_opt_in(tmp_path):
    from opendirector.infrastructure.model_configs import ModelConfigs

    configs = ModelConfigs(tmp_path)
    entries = [{'kind': 'agent', 'protocol': 'openai', 'modelIds': ['reasoning-model']},
               {'kind': 'image', 'protocol': 'openai', 'modelIds': ['image-model']}]
    created = configs.save_connection('http://localhost:8000/v1', '', entries,
                                      connection_type='self_hosted', auth_mode='none',
                                      proxy_mode='direct', self_hosted_opt_in=True)
    assert [row['selfHostedOptIn'] for row in created['saved']] == [True, True]
    assert {row['connectionType'] for row in created['saved']} == {'self_hosted'}

    kept = configs.save_connection('http://localhost:8000/v1', '', entries,
                                   connection_type='self_hosted', auth_mode='none', proxy_mode='direct',
                                   provider_id=created['providerId'])
    assert [row['selfHostedOptIn'] for row in kept['saved']] == [True, True]

    switched = configs.save_connection('http://localhost:8000/v1', '', entries,
                                       connection_type='api', auth_mode='none', proxy_mode='direct',
                                       provider_id=created['providerId'])
    assert all('selfHostedOptIn' not in row for row in switched['saved'])
    assert 'selfHostedOptIn' not in (tmp_path / '.opendirector' / 'models.json').read_text(encoding='utf-8')
