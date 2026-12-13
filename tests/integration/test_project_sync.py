import asyncio
from copy import deepcopy
import json
from threading import Event
import time
from uuid import uuid4

import httpx
import pytest

from opendirector_cli.client import LocalClient
from opendirector_cli.sync import sse_batches
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover
from opendirector_contracts import ContractCatalog, ContractError
from opendirector_local.bootstrap import create_runtime
from opendirector_local.transport import create_app


def create(client):
    return client.submit({'contractVersion': 1, 'projectId': None, 'operationId': str(uuid4()),
        'command': 'project.create', 'expectedVersions': [], 'payload': {'name': '同步测试'}})['projectId']


def rename(client, project_id, name):
    revision = client.snapshot(project_id)['project']['revision']
    return client.submit({'contractVersion': 1, 'projectId': project_id, 'operationId': str(uuid4()),
        'command': 'project.rename', 'expectedVersions': [{'objectType': 'project', 'id': project_id, 'revision': revision}],
        'payload': {'name': name}})


@pytest.fixture
def host():
    control = HostControl()
    control.start(timeout=30)
    try:
        yield control, LocalClient()
    finally:
        try:
            control.stop(timeout=20)
        except ContractError as error:
            if error.code != 'HOST_NOT_RUNNING': raise


def test_real_snapshot_sse_gap_reconnect_and_observer_close(host):
    control, client = host
    identity = create(client)
    initial = client.snapshot(identity)
    renamed = rename(client, identity, '订阅之前的修改')
    observer = client.watch(identity, initial['changeCursor'])
    try:
        batch = next(observer)
        assert batch['cursor'] == renamed['changeCursor'] == 2
        assert batch['changes'][0]['operationId'] == renamed['operationId']
    finally:
        observer.close()
    assert control.status()['state'] == 'ready'
    later = rename(client, identity, '断线期间的修改')
    resumed = client.watch(identity, batch['cursor'])
    try:
        assert next(resumed)['changes'][0]['operationId'] == later['operationId']
    finally:
        resumed.close()
    assert client.snapshot(identity)['project']['name'] == '断线期间的修改'
    assert client.changes(identity, 0, limit=2)['cursor'] == 2


def test_idle_observer_does_not_prevent_project_close_or_host_exit(host):
    control, client = host
    identity = create(client)
    client._post(f'/api/v1/projects/{identity}/open', {'contractVersion': 1})
    observer = client.watch(identity, 1)
    try:
        assert next(observer)['changes'] == []
        deadline = time.monotonic() + 5
        while True:
            try:
                assert client._post(f'/api/v1/projects/{identity}/close', {'contractVersion': 1})['closed']
                break
            except ContractError as error:
                assert error.code == 'PROJECT_BUSY' and time.monotonic() < deadline
                time.sleep(.05)
        assert control.status()['openProjects'] == []
        # Queries and observers must not re-open the project; a later write can open it.
        assert client.snapshot(identity)['changeCursor'] == 1
        assert client.changes(identity, 1)['changes'] == []
        assert control.status()['openProjects'] == []
        rename(client, identity, '关闭后的正式修改')
        try:
            batch = next(observer)
        except StopIteration:
            # Opening for the write can briefly enter recovery; EOF is resumable.
            observer.close()
            observer = client.watch(identity, 1)
            batch = next(observer)
        assert batch['cursor'] == 2
        assert control.status()['openProjects'] == [identity]
        started = time.monotonic()
        control.stop(timeout=10)
        assert time.monotonic() - started < 10
        assert list(observer) == []
    finally:
        observer.close()


def test_real_sse_authentication_last_event_id_and_structured_errors(host):
    _control, client = host
    identity = create(client)
    rename(client, identity, '第二版')
    with httpx.Client(base_url=client.url, trust_env=False, timeout=5) as http:
        path = f'/api/v1/projects/{identity}/changes'
        assert http.get(path).status_code == 401
        headers = {'Authorization': 'Bearer ' + discover()['token'], 'Origin': 'https://outside.example'}
        assert http.get(path, headers=headers).status_code == 403
        headers.pop('Origin')
        bad = http.get(path + '?after=-1', headers=headers)
        assert bad.status_code == 400 and bad.json()['code'] == 'INVALID_ARGUMENT'
        missing = http.get(f'/api/v1/projects/{uuid4()}/changes?after=0', headers=headers)
        assert missing.status_code == 404
        with http.stream('GET', path, headers=dict(headers, **{'Last-Event-ID': '1'})) as response:
            assert response.status_code == 200
            assert response.headers['cache-control'] == 'no-store'
            lines = response.iter_lines()
            assert next(lines) == 'id: 2'
            assert next(lines) == 'event: changes'
            value = json.loads(next(lines).removeprefix('data: '))
            assert value['after'] == 1 and value['cursor'] == 2


def test_public_query_endpoint_uses_readonly_contracts_and_does_not_open_projects():
    runtime = create_runtime()
    app = create_app(runtime)
    async def check():
        headers = {'Authorization': 'Bearer ' + app.state.host.auth.token}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://127.0.0.1', headers=headers) as http:
            receipt = (await http.post('/api/v1/commands', json={'contractVersion': 1, 'projectId': None,
                'operationId': str(uuid4()), 'command': 'project.create', 'expectedVersions': [], 'payload': {'name': '只读查询'}})).json()
            identity = receipt['projectId']
            query = {'contractVersion': 1, 'projectId': identity, 'query': 'project.snapshot', 'payload': {}}
            response = await http.post('/api/v1/query', json=query)
            assert response.status_code == 200 and response.json()['state']['changeCursor'] == 1
            assert runtime.projects.open_ids() == []
            query.update(query='project.changes', payload={'after': 1, 'limit': 128})
            assert (await http.post('/api/v1/query', json=query)).json()['changes'] == []
            query['payload']['limit'] = 0
            assert (await http.post('/api/v1/query', json=query)).status_code == 400
    try:
        asyncio.run(check())
    finally:
        runtime.projects.close_all()


def test_python_follower_reconnects_and_resets_without_mutating_or_resubmitting(monkeypatch):
    from opendirector_contracts.catalog import data_directory
    fixture = json.loads((data_directory('examples') / 'complete-project.example.json').read_text())
    identity = fixture['project']['id']
    client = LocalClient('http://127.0.0.1:1', token='unused')
    snapshots = []
    for cursor in [1, 3, 8]:
        state = deepcopy(fixture); state['changeCursor'] = cursor; snapshots.append(state)
    calls, statuses = [], []
    monkeypatch.setattr(client, 'snapshot', lambda _id: snapshots.pop(0))
    def watch(_id, after, **_options):
        calls.append(after)
        if len(calls) == 1:
            raise ContractError('LOCAL_HOST_UNAVAILABLE', 'Disconnected')
        if len(calls) == 2:
            yield {'status': 'ok', 'after': 1, 'cursor': 2}
            yield {'status': 'resync_required', 'after': 2, 'cursor': 8}
        else:
            yield {'status': 'ok', 'after': 8, 'cursor': 8}
    monkeypatch.setattr(client, 'watch', watch)
    monkeypatch.setattr(client, 'submit', lambda *_: pytest.fail('An observer must never submit a command'))
    follower = client.follow(identity, retry_delay=0, on_status=lambda status, error: statuses.append(status))
    try:
        assert next(follower)['changeCursor'] == 1
        second = next(follower)
        assert second['changeCursor'] == 3
        second['changeCursor'] = 999  # Returned snapshots are detached from the follower cache.
        assert next(follower)['changeCursor'] == 8
        assert calls == [1, 1] and 'reconnecting' in statuses and 'resyncing' in statuses
    finally:
        follower.close()


def test_python_sse_parser_rejects_foreign_identity_and_discards_partial_frames():
    from io import BytesIO
    catalog = ContractCatalog.builtin()
    identity = str(uuid4())
    def batch(after, cursor):
        return {'contractVersion': 1, 'projectId': identity, 'after': after, 'cursor': cursor,
                'headCursor': cursor, 'floorCursor': 0, 'status': 'ok', 'reason': None,
                'changes': [{'contractVersion': 1, 'projectId': identity, 'cursor': cursor,
                    'operationId': str(uuid4()), 'committedAt': '2026-11-07T00:00:00Z',
                    'changes': [{'objectType': 'project', 'id': identity, 'revision': 2, 'action': 'updated'}]}]}
    value = batch(1, 2)
    frame = ('event: changes\r\nid: 2\r\ndata: ' + json.dumps(value) + '\r\n\r\n').encode()
    assert len(list(sse_batches(BytesIO(frame + frame + b'data: incomplete'), catalog, identity, 1, Event()))) == 1
    with pytest.raises(ContractError, match='CHANGE_RESPONSE_MISMATCH'):
        list(sse_batches(BytesIO(frame), catalog, str(uuid4()), 1, Event()))
