"""Reference contracts through HTTP and the generic external-agent CLI entry."""
import asyncio
import json
import subprocess
import sys
from uuid import uuid4

import httpx

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_local.bootstrap import create_runtime
from opendirector_local.transport import create_app


def envelope(pid, name, payload, versions=()):
    return {'contractVersion': 1, 'projectId': pid, 'operationId': str(uuid4()), 'command': name,
            'payload': payload, 'expectedVersions': list(versions)}


def test_http_commands_queries_shared_sync_and_readonly():
    runtime = create_runtime()
    app = create_app(runtime)

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://127.0.0.1',
                                    headers={'Authorization': 'Bearer ' + app.state.host.auth.token}) as client:
            pid = runtime.projects.create('HTTP 参考')['id']

            async def command(value):
                out = await client.post('/api/v1/commands', json=value)
                assert out.status_code == 200, out.text
                return out.json()

            async def query(name, payload):
                out = await client.post('/api/v1/query', json={'contractVersion': 1, 'projectId': pid,
                                                              'query': name, 'payload': payload})
                assert out.status_code == 200, out.text
                return out.json()

            source = await command(envelope(pid, 'node.create', {'kind': 'text', 'title': '来源', 'position': {'x': 0, 'y': 0}}))
            sid = source['location']['nodeId']
            connected = envelope(pid, 'node.create_connected', {'kind': 'image', 'title': '目标', 'position': {'x': 400, 'y': 0},
                                                              'anchorNodeId': sid, 'direction': 'downstream'})
            out = await command(connected)
            assert out['outcome'] == 'applied' and await command(connected) == out
            tid = out['location']['nodeId']
            value = await query('reference.status', {'targetNodeId': tid})
            assert value['items'][0]['reason'] == 'INPUT_NOT_READY'
            ref = value['items'][0]['reference']
            before = runtime.projects.read(pid)
            assert (await query('reference.status', {'referenceId': ref['id']}))['items'] == value['items']
            candidates = await query('reference.candidates', {'anchorNodeId': sid, 'direction': 'downstream', 'candidateNodeIds': [tid]})
            assert candidates['nodeCandidates'][0]['reason'] == 'REFERENCE_DUPLICATE'
            assert not (await query('creation.preflight', {'nodeId': tid}))['executionAvailable']
            assert runtime.projects.read(pid) == before
            changes = runtime.projects.changes(pid, after=source['changeCursor'])
            assert len(changes['changes']) == 1
            assert {c['objectType'] for c in changes['changes'][0]['changes']} == {'node', 'generation_spec', 'reference', 'history_state'}
            spec = before['generationSpecs'][0]
            target = next(n for n in before['nodes'] if n['id'] == tid)
            versions = [{'objectType': kind, 'id': record['id'], 'revision': record['revision']}
                        for kind, record in [('node', target), ('generation_spec', spec), ('reference', ref)]]
            assert 'enabled' not in ref
            old = await client.post('/api/v1/commands', json=envelope(pid, 'reference.update',
                {'referenceId': ref['id'], 'role': 'reference', 'enabled': False}, versions))
            assert old.status_code == 400 and old.json()['code'] == 'SCHEMA_VALIDATION_FAILED'
            manual_order = await client.post('/api/v1/commands', json=envelope(pid, 'reference.add',
                {'sourceNodeId':sid,'targetNodeId':tid,'role':'reference','order':None}, versions[:2]))
            assert manual_order.status_code == 400 and manual_order.json()['code'] == 'SCHEMA_VALIDATION_FAILED'
            reorder = await client.post('/api/v1/commands', json=envelope(pid, 'reference.reorder',
                {'targetNodeId':tid,'referenceIds':[ref['id']]}, versions))
            assert reorder.status_code == 400 and reorder.json()['code'] == 'SCHEMA_VALIDATION_FAILED'
            assert runtime.projects.read(pid) == before
            removed = await command(envelope(pid, 'reference.remove', {'referenceId': ref['id']}, versions))
            assert removed['outcome'] == 'applied' and runtime.projects.read(pid)['references'] == []
            capabilities = (await client.get('/api/v1/capabilities')).json()['capabilities']
            expected = {'reference.add', 'reference.remove',
                        'node.create_connected', 'reference.status', 'reference.candidates', 'creation.preflight'}
            assert expected <= {c['key'] for c in capabilities if c['availability']['available']}
            assert 'reference.update' not in {c['key'] for c in capabilities}
            assert 'reference.reorder' not in {c['key'] for c in capabilities}
            assert next(c for c in capabilities if c['key'] == 'creation.submit')['availability']['available']
    try:
        asyncio.run(check())
    finally:
        runtime.projects.close_all()


def test_cli_reference_handoff_save_and_host_restart():
    host = HostControl()
    host.start(timeout=30)
    try:
        pid = LocalClient().enter_workspace()['workspace']['projectId']

        def run(arguments, value):
            result = subprocess.run([sys.executable, '-m', 'opendirector_cli', *arguments, '--file', '-'],
                                    input=json.dumps(value), text=True, capture_output=True, timeout=30)
            assert result.returncode == 0, (result.stdout, result.stderr)
            return json.loads(result.stdout)

        def command(name, payload, versions=()):
            return run(['command', 'submit'], envelope(pid, name, payload, versions))

        def query(name, payload):
            return run(['query'], {'contractVersion': 1, 'projectId': pid, 'query': name, 'payload': payload})

        sid = command('node.create', {'kind': 'text', 'title': 'CLI 来源', 'position': {'x': 0, 'y': 0}})['location']['nodeId']
        out = command('node.create_connected', {'kind': 'video', 'title': 'CLI 目标', 'position': {'x': 400, 'y': 0},
                                               'anchorNodeId': sid, 'direction': 'downstream'})
        tid = out['location']['nodeId']
        before = LocalClient().snapshot(pid)
        value = query('reference.status', {'targetNodeId': tid})
        assert value['items'][0]['state'] == 'unavailable'
        assert query('reference.candidates', {'anchorNodeId': tid, 'direction': 'upstream'})['typeCandidates']
        assert not query('creation.preflight', {'nodeId': tid})['inputsReady']
        ref = value['items'][0]['reference']
        rejected = subprocess.run([sys.executable, '-m', 'opendirector_cli', 'command', 'submit', '--file', '-'],
            input=json.dumps(envelope(pid, 'reference.update', {'referenceId':ref['id'],'role':'reference','enabled':False})),
            text=True, capture_output=True, timeout=30)
        assert rejected.returncode == 2, (rejected.stdout, rejected.stderr)
        assert json.loads(rejected.stderr)['code'] == 'SCHEMA_VALIDATION_FAILED'
        for name,payload in [('reference.reorder',{'targetNodeId':tid,'referenceIds':[ref['id']]}),
                             ('reference.add',{'sourceNodeId':sid,'targetNodeId':tid,'role':'reference','order':0})]:
            rejected = subprocess.run([sys.executable, '-m', 'opendirector_cli', 'command', 'submit', '--file', '-'],
                input=json.dumps(envelope(pid,name,payload)), text=True,capture_output=True,timeout=30)
            assert rejected.returncode == 2 and json.loads(rejected.stderr)['code'] == 'SCHEMA_VALIDATION_FAILED'
        assert LocalClient().snapshot(pid) == before
        host.stop(timeout=20)
        host.start(timeout=30)
        assert query('reference.status', {'targetNodeId': tid}) == value
        assert LocalClient().snapshot(pid) == before
    finally:
        host.stop(timeout=20)
