import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import socket
from threading import Thread
from urllib.request import Request, urlopen
from uuid import uuid4

import httpx
import pytest

from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime
from opendirector_local.transport import create_app
from opendirector_cli.client import LocalClient
from opendirector_connection.discovery import discover
from opendirector_connection.control import HostControl


def create_command():
    return {'contractVersion': 1, 'projectId': None, 'operationId': str(uuid4()), 'command': 'project.create',
            'expectedVersions': [], 'payload': {'name': '入口测试'}}


def rename_command(identity):
    return {'contractVersion': 1, 'projectId': identity, 'operationId': str(uuid4()), 'command': 'project.rename',
        'expectedVersions': [{'objectType': 'project', 'id': identity, 'revision': 1}], 'payload': {'name': '修改名称'}}


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_DATA_HOME', str(tmp_path))
    runtime = create_runtime()
    yield runtime
    runtime.projects.close_all()


def test_http_and_python_use_one_dispatcher_and_one_transaction(runtime):
    app=create_app(runtime)
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://127.0.0.1',
            headers={'Authorization':'Bearer '+app.state.host.auth.token}) as client:
            request = create_command()
            response = await client.post('/api/v1/commands', json=request)
            assert response.status_code == 200
            created = response.json()
            assert runtime.commands.submit(request) == created
            assert not runtime.projects._sessions  # operation.get must not implicitly open a project.
            queried = await client.post('/api/v1/query', json={'contractVersion': 1, 'projectId': None,
                'query': 'operation.get', 'payload': {'operationId': request['operationId']}})
            assert queried.json()['receipt'] == created
            assert not runtime.projects._sessions
            first, second = rename_command(created['projectId']), rename_command(created['projectId'])
            a, b = await asyncio.gather(client.post('/api/v1/commands', json=first),
                asyncio.to_thread(runtime.commands.submit, second, origin='agent'))
            assert sorted([a.json()['outcome'], b['outcome']]) == ['applied', 'rejected']
            assert runtime.projects.read(created['projectId'])['project']['revision'] == 2
            reused = dict(first, payload={'name': '不同内容'})
            result = await client.post('/api/v1/commands', json=reused)
            assert result.status_code == 409 and result.json()['code'] == 'OPERATION_ID_REUSED'
    asyncio.run(check())


def test_transport_rejections_and_unknown_receipts_do_not_forge_durable_outcomes(runtime):
    app=create_app(runtime)
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://127.0.0.1',
            headers={'Authorization':'Bearer '+app.state.host.auth.token}) as client:
            request = create_command()
            wrong_type = await client.post('/api/v1/commands', content=json.dumps(request), headers={'Content-Type': 'text/plain'})
            assert wrong_type.status_code == 400
            foreign = await client.post('/api/v1/commands', json=request, headers={'Origin': 'https://example.com'})
            assert foreign.status_code == 403 and foreign.json()['code'] == 'ORIGIN_REJECTED'
            invalid = await client.post('/api/v1/commands', json=dict(request, bypass=True))
            assert invalid.status_code == 400
            assert runtime.projects.list_projects()['projects'] == []
            created = (await client.post('/api/v1/commands', json=request, headers={'Origin': 'http://127.0.0.1'})).json()
            session = runtime.projects.open(created['projectId'])
            session.connection.execute("CREATE TEMP TRIGGER fail_ledger BEFORE INSERT ON operations BEGIN SELECT RAISE(ABORT,'disk fault'); END")
            change = rename_command(created['projectId'])
            failed = await client.post('/api/v1/commands', json=change)
            assert failed.status_code == 503
            assert failed.json()['code'] == 'RECEIPT_UNKNOWN'
            assert failed.json()['operationId'] == change['operationId'] and failed.json()['recovery'] == 'query_operation'
            query = {'contractVersion': 1, 'projectId': created['projectId'], 'query': 'operation.get',
                'payload': {'operationId': change['operationId']}}
            assert (await client.post('/api/v1/query', json=query)).json()['status'] == 'not_found'
            session.connection.execute('DROP TRIGGER fail_ledger')
            assert (await client.post('/api/v1/commands', json=change)).json()['outcome'] == 'applied'
            assert len(session.change_sets(0)) == 2
    asyncio.run(check())


@pytest.fixture
def actual_host():
    # Use the same isolated discovery/readiness lifecycle as the other real-host
    # tests. Reserving and releasing a port, then allowing only 10 s of ad-hoc
    # health polling made this fixture fail before the relay scenario could run.
    control = HostControl()
    try:
        yield control.start(timeout=30)['url']
    finally:
        control.stop(timeout=20)


@pytest.mark.parametrize('failure', ['disconnect', 'malformed', 'wrong_identity'])
def test_real_client_resolves_a_lost_or_invalid_response_with_original_operation(actual_host, failure):
    state = {'first': True, 'commands': 0}
    token=discover()['token']
    class Relay(BaseHTTPRequestHandler):
        def log_message(self, *_args): pass
        def do_POST(self):
            body = self.rfile.read(int(self.headers['Content-Length']))
            with urlopen(Request(actual_host + self.path, data=body, headers={'Content-Type': 'application/json','Authorization':'Bearer '+token}), timeout=5) as upstream:
                payload = upstream.read()
            if self.path.endswith('/commands'):
                state['commands'] += 1
                if state['first']:
                    state['first'] = False
                    if failure == 'disconnect':
                        self.connection.shutdown(socket.SHUT_RDWR)
                        self.connection.close()
                        return
                    if failure == 'malformed': payload = b'{invalid json'
                    if failure == 'wrong_identity':
                        value = json.loads(payload)
                        value['operationId'] = str(uuid4())
                        payload = json.dumps(value).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
    relay = ThreadingHTTPServer(('127.0.0.1', 0), Relay)
    worker = Thread(target=relay.serve_forever, daemon=True)
    worker.start()
    try:
        client = LocalClient(f'http://127.0.0.1:{relay.server_port}',token=token)
        request = create_command()
        with pytest.raises(ContractError, match='RECEIPT_UNKNOWN'): client.submit(request)
        assert state['commands'] == 1  # The client must not replace an uncertain operation with a new one.
        queried = client.operation(None, request['operationId'])
        assert queried['status'] == 'found'
        assert client.submit(request) == queried['receipt']
        assert state['commands'] == 2
        receipt = client.submit(rename_command(queried['projectId']))
        assert receipt['outcome'] == 'applied' and receipt['changeCursor'] == 2
    finally:
        relay.shutdown()
        relay.server_close()
        worker.join(timeout=5)
