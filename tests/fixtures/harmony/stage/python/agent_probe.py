"""Non-billable 3A checks. The SDK and tools are real; the model is scripted.

This module operates only in a temporary diagnostic directory. It neither
enables the application Agent nor creates a formal project or generation Job.
"""
import asyncio
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.metadata as metadata
import json
from pathlib import Path
import threading


def framework(_):
    from opendirector_backend.modules.assistant.sdk import load
    load()
    return dict(version=metadata.version('openjiuwen'),
                model='controlled fixture; no live requests')


def tokenizer(_):
    from opendirector_backend.modules.assistant.context_budget import deepseek_tokenizer, WORKING_INPUT_TOKENS, TOKENIZER_SHA256
    value = deepseek_tokenizer()
    text = '鸿蒙 Agent：保留剧本与版本。👩‍🚀\nHello, OpenDirector!'
    ids = value.encode(text, add_special_tokens=False).ids
    assert ids and ids == value.encode(text, add_special_tokens=False).ids
    assert value.decode(ids) == text
    assert WORKING_INPUT_TOKENS == 128000
    return dict(version=metadata.version('tokenizers'), offline=True,
                dataSha256=TOKENIZER_SHA256, sampleTokens=len(ids), workingInputTokens=WORKING_INPUT_TOKENS)


def profile(_):
    """Check the exact selected profile, explicitly accounting for omissions."""
    from packaging.markers import default_environment
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name
    manifest = json.loads((Path(__file__).parent / 'vendor/manifest.json').read_text())
    expected = manifest['agentRuntimeProfile']
    packages = {canonicalize_name(p['name']): p for p in manifest['packages'] + manifest['firstParty']}
    omissions = []
    # Both plausible target platform markers are checked; Python reports linux
    # on some Harmony runtimes. Never assume an invented marker disables a dep.
    environments = [{**default_environment(), 'sys_platform': p, 'extra': ''} for p in ('ohos', 'linux')]
    for name, package in packages.items():
        assert metadata.version(name) == package['version'], name
        for raw in package['requiresDist']:
            requirement = Requirement(raw)
            if requirement.marker and not any(requirement.marker.evaluate(e) for e in environments):
                continue
            dependency = canonicalize_name(requirement.name)
            if dependency in packages:
                assert packages[dependency]['version'] in requirement.specifier, (name, raw)
            else:
                omissions.append(dict(package=name, requirement=raw))
    omissions.sort(key=lambda x: (x['package'], x['requirement']))
    assert omissions == expected['metadataOmissions'], 'Unreviewed dependency omission'
    return dict(distributions=len(packages), upstreamMetadataUnchanged=True,
                fullSdkPipCheckClaimed=False, reviewedMetadataOmissions=omissions)


def loops(work):
    from agent_fixture import Probe, answer, call

    async def run():
        first = Probe(work / 'sequential', [answer(call('read_fixture'), call('write_fixture', {'value': '鸿蒙剧本'}),
                                                call('read_fixture')), answer(text='done')])
        try:
            result = await first.run()
            assert result['output'] == 'done'
            assert list(first.journal.effects().values()) == ['鸿蒙剧本']
            assert first.max_active == 1 and len(first.model.requests) == 2
            assert len(first.journal.events('tool_intent')) == len(first.journal.events('tool_result')) == 3
        finally:
            await first.close()
        stream = Probe(work / 'stream', [answer(call('write_fixture', {'value': 'streamed'})), answer(text='stream done')])
        try:
            events = await stream.run(streaming=True)
            assert 'stream done' in json.dumps(events)
            assert list(stream.journal.effects().values()) == ['streamed']
            assert len(stream.journal.events('tool_intent')) == len(stream.journal.events('tool_result')) == 1
        finally:
            await stream.close()
        broken = Probe(work / 'truncated', [answer()], stream_mode='truncated')
        try:
            try:
                await broken.run(streaming=True)
            except Exception:
                pass
            assert broken.model.chunk_started.is_set()
            assert not broken.journal.effects() and not broken.journal.events('tool_intent')
        finally:
            await broken.close()
        return dict(sequentialCalls=3, streamCalls=1, truncatedEffects=0, temporaryFixtures=True,
                    liveModelRequests=0, formalProjectWrites=0, generationJobs=0)
    return asyncio.run(run())


def aiohttp_client(_):
    import aiohttp
    from aiohttp.http_parser import HttpResponseParser
    assert metadata.version('aiohttp') == '3.14.5'
    assert HttpResponseParser.__module__ == 'aiohttp.http_parser', 'Expected audited pure parser'

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = 'event: probe\ndata: {"text":"鸿蒙"}\n\n'.encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            # Exercise streamed, split UTF-8 input without assuming chunk sizes.
            self.wfile.write(body[:12]); self.wfile.flush(); self.wfile.write(body[12:])

        def log_message(self, *args):
            pass

    server = HTTPServer(('127.0.0.1', 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()

    async def read():
        timeout = aiohttp.ClientTimeout(total=4)
        async with aiohttp.ClientSession(timeout=timeout, trust_env=False) as session:
            async with session.get(f'http://127.0.0.1:{server.server_port}/probe') as response:
                assert response.status == 200
                body = b''.join([part async for part in response.content.iter_chunked(7)])
                assert body.decode() == 'event: probe\ndata: {"text":"鸿蒙"}\n\n'
    try:
        asyncio.run(read())
    finally:
        server.shutdown(); server.server_close(); worker.join(3)
    assert not worker.is_alive()
    return dict(version=aiohttp.__version__, purePython=True, loopbackStream=True,
                publicNetworkRequested=False, frameworkMinimum='>=3.14.4', versionConstraintPreserved=True)


CHECKS = [('agent-profile', profile), ('agent-framework', framework),
          ('agent-offline-tokenizer', tokenizer), ('agent-react-loops', loops),
          ('agent-aiohttp-client', aiohttp_client)]
