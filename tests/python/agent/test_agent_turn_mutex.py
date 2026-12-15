"""A project may run only one agent turn at a time, including across processes (#658)."""
import asyncio
import json
import threading
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4, uuid5

from fastapi.testclient import TestClient
import pytest

from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_inference import LocalInferenceBackend
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector_api import agent
from opendirector_api.main import create_app


pytestmark = pytest.mark.cpu


def _backend(tmp_path, name):
    """Give each app its own local-model manager root.

    Since #759 one manager owns a local-model root at a time, so two apps that
    model two backend instances in one test process need separate roots. The
    project repository, which carries the agent lease, is still shared.
    """
    backend = LocalInferenceBackend(tmp_path)
    backend.root = tmp_path / f'local-inference-{name}'
    backend.runtime = backend.root / 'runtime'
    backend.state_file = backend.root / 'local-models.json'
    return backend


def _start(store, project_id, path, session):
    with store.transaction() as db:
        store.start_agent_session(db, project_id, path, session)


def test_two_local_project_instances_cannot_start_overlapping_turns(tmp_path):
    first, second = LocalProjects(tmp_path), LocalProjects(tmp_path)
    project_id, path = uuid4(), tmp_path / 'projects' / 'demo'
    session_a, session_b = str(uuid4()), str(uuid4())
    _start(first, project_id, path, session_a)
    with pytest.raises(ProjectError) as error:
        _start(second, project_id, path, session_b)
    assert error.value.status == 409
    assert str(error.value) == '当前工程已有回复正在执行。'
    with pytest.raises(ProjectError) as same_process:
        _start(first, project_id, path, session_b)
    assert same_process.value.status == 409
    first.release_agent_session(session_a)
    _start(second, project_id, path, session_b)


def test_an_expired_agent_session_does_not_block_a_new_turn(tmp_path):
    import time
    first, second = LocalProjects(tmp_path), LocalProjects(tmp_path)
    project_id, path = uuid4(), tmp_path / 'projects' / 'demo'
    session_a, session_b = str(uuid4()), str(uuid4())
    _start(first, project_id, path, session_a)
    with first.transaction() as db:
        db.execute(
            'UPDATE sessions SET expires=? WHERE id=?',
            (time.time() - 1, first.agent_session_key(session_a)),
        )
    _start(second, project_id, path, session_b)
    with first.transaction() as db:
        rows = db.execute(
            'SELECT id FROM sessions WHERE project_id=? AND id LIKE ? AND expires>?',
            (str(project_id), first._AGENT_SESSION_PREFIX + '%', time.time()),
        ).fetchall()
    assert [row['id'] for row in rows] == [second.agent_session_key(session_b)]


def test_a_queued_successor_may_replace_its_predecessor_in_one_transaction(tmp_path):
    first, second = LocalProjects(tmp_path), LocalProjects(tmp_path)
    project_id, path = uuid4(), tmp_path / 'projects' / 'demo'
    session_a, session_b, session_c = str(uuid4()), str(uuid4()), str(uuid4())
    _start(first, project_id, path, session_a)
    with first.transaction() as db:
        first.start_agent_session(db, project_id, path, session_b, predecessor=session_a)
    with pytest.raises(ProjectError) as error:
        with second.transaction() as db:
            second.start_agent_session(db, project_id, path, session_c, predecessor=session_a)
    assert error.value.status == 409
    first.release_agent_session(session_a)
    with pytest.raises(ProjectError):
        _start(second, project_id, path, session_c)
    first.release_agent_session(session_b)
    _start(second, project_id, path, session_c)


def test_agent_sessions_on_different_projects_do_not_conflict(tmp_path):
    first, second = LocalProjects(tmp_path), LocalProjects(tmp_path)
    path = tmp_path / 'projects' / 'demo'
    _start(first, uuid4(), path, str(uuid4()))
    _start(second, uuid4(), path, str(uuid4()))


async def _empty_skills(*args):
    return []


def _mock_runtime(monkeypatch, stream):
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    monkeypatch.setattr(agent, 'runtime_available', lambda _: True)
    monkeypatch.setattr(agent, 'skills', _empty_skills)
    config = {'id': str(uuid4()), 'modelId': 'test-model', 'kind': 'agent', 'url': 'http://models.test/v1',
              'connectionType': 'api', 'protocol': 'openai', 'authMode': 'none', 'apiKey': ''}
    monkeypatch.setattr(ModelConfigs, 'resolve', lambda *args: dict(config))


def _open_project(client, project_id, name='Mutex'):
    root = f'/api/creation/projects/{project_id}'
    assert client.post(root + '/commands', json={'type': 'project.create', 'projectId': project_id,
        'commandId': str(uuid4()), 'payload': {'name': name}}).status_code == 200
    assert client.post(root + '/open').status_code == 200
    return root + '/assistant'


def test_two_apps_sharing_a_repository_cannot_run_overlapping_turns(tmp_path, monkeypatch):
    started, release = threading.Event(), threading.Event()

    async def stream(self, run):
        started.set()
        await asyncio.to_thread(release.wait, 10)
        yield {'type': 'delta', 'text': '第一轮'}

    _mock_runtime(monkeypatch, stream)
    session = str(uuid4())
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session}
    project_id = str(uuid4())
    first_store, second_store = LocalProjects(tmp_path), LocalProjects(tmp_path)
    with TestClient(create_app(first_store, local_inference_backend=_backend(tmp_path, 'first')), headers=headers) as first, \
            TestClient(create_app(second_store, local_inference_backend=_backend(tmp_path, 'second')), headers=headers) as second:
        path = _open_project(first, project_id)
        conversation = first.get(path).json()['conversationId']
        first_turn, second_turn = str(uuid4()), str(uuid4())
        with ThreadPoolExecutor() as pool:
            pending = pool.submit(first.post, path + '/turns', json={
                'id': first_turn, 'runtime': 'default', 'conversationId': conversation, 'text': '先发'})
            assert started.wait(5)
            busy = second.post(path + '/turns', json={
                'id': second_turn, 'runtime': 'default', 'conversationId': conversation, 'text': '后发'})
            assert busy.status_code == 409, busy.text
            assert busy.json()['detail'] == '当前工程已有回复正在执行。'
            queued = second.post(path + '/messages', json={
                'id': str(uuid4()), 'runtime': 'default', 'conversationId': conversation, 'text': '排队'})
            assert queued.status_code == 409, queued.text
            assert queued.json()['detail'] == '当前工程已有回复正在执行。'
            assert first.post(path + f'/turns/{first_turn}/stop').status_code == 200
            release.set()
            assert pending.result(timeout=5).status_code == 200
        async def done(self, run):
            yield {'type': 'delta', 'text': '第二轮'}
        monkeypatch.setattr(agent.AgentRuntimes, 'stream', done)
        accepted = second.post(path + '/turns', json={
            'id': str(uuid4()), 'runtime': 'default',
            'conversationId': first.get(path).json()['conversationId'], 'text': '后发'})
        assert accepted.status_code == 200, accepted.text
        saved = first.get(path).json()['messages']
        texts = [item['text'] for item in saved if item['role'] == 'user']
        assert texts == ['先发', '后发']
        disk = next(tmp_path.glob('**/agent-runs/conversation.json'))
        on_disk = [item['text'] for item in json.loads(disk.read_text(encoding='utf-8'))['messages']
                   if item['role'] == 'user']
        assert on_disk == ['先发', '后发']


def test_old_turn_finish_is_rejected_after_ownership_is_handed_over(tmp_path):
    session = str(uuid4())
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session}
    project_id = str(uuid4())
    store = LocalProjects(tmp_path)
    with TestClient(create_app(store), headers=headers) as client:
        _open_project(client, project_id)
        project = UUID(project_id)
        conversations = agent.Conversations(CreationProjects(store))
        turn, session_a, session_b = str(uuid4()), str(uuid4()), str(uuid4())
        conversations.update(project, begin={
            'id': turn, 'role': 'user', 'text': '旧轮', 'runtime': 'default',
        }, agent_session=session_a)
        directory = next(tmp_path.glob('projects/*'))
        with store.transaction() as db:
            db.execute(
                'UPDATE sessions SET expires=? WHERE id=?',
                (time.time() - 1, store.agent_session_key(session_a)),
            )
        with store.transaction() as db:
            store.start_agent_session(db, project, directory, session_b)
        with pytest.raises(ProjectError) as error:
            conversations.update(project, finish={
                'id': str(uuid5(UUID(turn), 'assistant')),
                'role': 'assistant', 'text': '旧轮写回', 'status': 'complete',
                'runtime': 'default',
            }, agent_session=session_a)
        assert error.value.status == 409
        assert str(error.value) == '本轮已失去项目执行权，结果未写入。'
        saved = conversations.update(project)
        reply = next(item for item in saved['messages']
                     if item['id'] == str(uuid5(UUID(turn), 'assistant')))
        assert reply['status'] == 'streaming'
        assert '旧轮写回' not in (reply.get('text') or '')


def test_finish_is_accepted_while_the_same_agent_session_is_live(tmp_path):
    session = str(uuid4())
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session}
    project_id = str(uuid4())
    store = LocalProjects(tmp_path)
    with TestClient(create_app(store), headers=headers) as client:
        _open_project(client, project_id)
        project = UUID(project_id)
        conversations = agent.Conversations(CreationProjects(store))
        turn, session_a = str(uuid4()), str(uuid4())
        conversations.update(project, begin={
            'id': turn, 'role': 'user', 'text': '本轮', 'runtime': 'default',
        }, agent_session=session_a)
        done = conversations.update(project, finish={
            'id': str(uuid5(UUID(turn), 'assistant')),
            'role': 'assistant', 'text': '本轮写回', 'status': 'complete',
            'runtime': 'default',
        }, agent_session=session_a)
        reply = next(item for item in done['messages']
                     if item['id'] == str(uuid5(UUID(turn), 'assistant')))
        assert reply['status'] == 'complete'
        assert reply['text'] == '本轮写回'


def test_losing_the_agent_lease_stops_the_old_turn_and_rejects_its_finish(tmp_path, monkeypatch):
    started, continued, renew_blocked, allow_renew = (
        threading.Event(), threading.Event(), threading.Event(), threading.Event())
    calls = {'n': 0}
    original_renew = CreationProjects.renew_agent_turn_lease
    real_sleep = asyncio.sleep

    def gated_renew(self, project_id, session, expected_path, *, still_active=None):
        if not renew_blocked.is_set():
            renew_blocked.set()
            allow_renew.wait(5)
        return original_renew(self, project_id, session, expected_path, still_active=still_active)

    async def sleep(delay, *args, **kwargs):
        if delay == LocalProjects.LEASE_SECONDS / 3:
            return
        await real_sleep(delay, *args, **kwargs)

    async def stream(self, run):
        calls['n'] += 1
        if calls['n'] == 1:
            started.set()
            await asyncio.sleep(10)
            continued.set()
            yield {'type': 'delta', 'text': '旧轮不应写回'}
            return
        yield {'type': 'delta', 'text': '新轮'}

    _mock_runtime(monkeypatch, stream)
    monkeypatch.setattr(CreationProjects, 'renew_agent_turn_lease', gated_renew)
    monkeypatch.setattr(agent.asyncio, 'sleep', sleep)
    session = str(uuid4())
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session}
    project_id = str(uuid4())
    first_store, second_store = LocalProjects(tmp_path), LocalProjects(tmp_path)
    with TestClient(create_app(first_store, local_inference_backend=_backend(tmp_path, 'first')), headers=headers) as first, \
            TestClient(create_app(second_store, local_inference_backend=_backend(tmp_path, 'second')), headers=headers) as second:
        path = _open_project(first, project_id)
        conversation = first.get(path).json()['conversationId']
        first_turn, second_turn = str(uuid4()), str(uuid4())
        with ThreadPoolExecutor() as pool:
            pending = pool.submit(first.post, path + '/turns', json={
                'id': first_turn, 'runtime': 'default', 'conversationId': conversation, 'text': '先发'})
            assert started.wait(5) and renew_blocked.wait(5)
            with first_store.transaction() as db:
                row = first_store.active_agent_session(db, project_id)
                assert row is not None
                db.execute('UPDATE sessions SET expires=? WHERE id=?', (time.time() - 1, row['id']))
            accepted = second.post(path + '/turns', json={
                'id': second_turn, 'runtime': 'default',
                'conversationId': conversation, 'text': '后发'})
            assert accepted.status_code == 200, accepted.text
            allow_renew.set()
            assert pending.result(timeout=5).status_code == 200
            assert not continued.is_set()
        saved = first.get(path).json()['messages']
        texts = [item['text'] for item in saved if item['role'] == 'assistant']
        assert '旧轮不应写回' not in texts
        assert '新轮' in texts
        first_reply = next(item for item in saved
                           if item['id'] == str(uuid5(UUID(first_turn), 'assistant')))
        assert first_reply['status'] == 'streaming'
        assert '旧轮不应写回' not in (first_reply.get('text') or '')


def _expire_agent_lease(store, project_id):
    with store.transaction() as db:
        row = store.active_agent_session(db, project_id)
        assert row is not None
        db.execute('UPDATE sessions SET expires=? WHERE id=?', (time.time() - 1, row['id']))


def _agent_lease_rows(store):
    with store.transaction() as db:
        return [row['id'] for row in db.execute("SELECT id FROM sessions WHERE id LIKE 'agent:%'")]


def test_renewal_errors_past_the_confirmed_lease_stop_the_old_turn(tmp_path, monkeypatch):
    started, continued = threading.Event(), threading.Event()
    lease = 0.9

    def failing_renew(self, project_id, session, expected_path, *, still_active=None):
        raise OSError('catalog unavailable')

    async def stream(self, run):
        started.set()
        await asyncio.sleep(lease * 3)
        continued.set()
        yield {'type': 'delta', 'text': '过期后不应继续'}

    _mock_runtime(monkeypatch, stream)
    monkeypatch.setattr(CreationProjects, 'renew_agent_turn_lease', failing_renew)
    monkeypatch.setattr(LocalProjects, 'LEASE_SECONDS', lease)
    session = str(uuid4())
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session}
    project_id = str(uuid4())
    store = LocalProjects(tmp_path)
    with TestClient(create_app(store), headers=headers) as client:
        path = _open_project(client, project_id)
        conversation = client.get(path).json()['conversationId']
        turn = str(uuid4())
        began = time.monotonic()
        response = client.post(path + '/turns', json={
            'id': turn, 'runtime': 'default', 'conversationId': conversation, 'text': '开始'})
        elapsed = time.monotonic() - began
        assert response.status_code == 200, response.text
        assert started.is_set()
        assert not continued.is_set(), 'the old stream kept running past its last confirmed lease'
        assert elapsed < lease * 2.5
        reply = next(item for item in client.get(path).json()['messages']
                     if item['id'] == str(uuid5(UUID(turn), 'assistant')))
        assert reply['status'] == 'interrupted'
        assert '过期后不应继续' not in (reply.get('text') or '')


def test_renewal_that_does_not_answer_stops_the_old_turn_at_the_confirmed_lease(tmp_path, monkeypatch):
    started, continued, release = threading.Event(), threading.Event(), threading.Event()
    lease = 0.9
    original_renew = CreationProjects.renew_agent_turn_lease

    def hanging_renew(self, project_id, session, expected_path, *, still_active=None):
        release.wait(10)
        return original_renew(self, project_id, session, expected_path, still_active=still_active)

    async def stream(self, run):
        started.set()
        await asyncio.sleep(lease * 3)
        continued.set()
        yield {'type': 'delta', 'text': '过期后不应继续'}

    _mock_runtime(monkeypatch, stream)
    monkeypatch.setattr(CreationProjects, 'renew_agent_turn_lease', hanging_renew)
    monkeypatch.setattr(LocalProjects, 'LEASE_SECONDS', lease)
    session = str(uuid4())
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session}
    project_id = str(uuid4())
    store = LocalProjects(tmp_path)
    try:
        with TestClient(create_app(store), headers=headers) as client:
            path = _open_project(client, project_id)
            conversation = client.get(path).json()['conversationId']
            turn = str(uuid4())
            with ThreadPoolExecutor() as pool:
                pending = pool.submit(client.post, path + '/turns', json={
                    'id': turn, 'runtime': 'default', 'conversationId': conversation, 'text': '开始'})
                assert started.wait(5)
                deadline = time.monotonic() + lease * 2
                interrupted = False
                while time.monotonic() < deadline and not interrupted:
                    reply = next((item for item in client.get(path).json()['messages']
                                  if item['id'] == str(uuid5(UUID(turn), 'assistant'))), None)
                    interrupted = reply is not None and reply['status'] == 'interrupted'
                    if not interrupted:
                        time.sleep(0.05)
                stopped_before_answer = interrupted and not continued.is_set()
                release.set()
                assert pending.result(timeout=15).status_code == 200
            assert stopped_before_answer, 'the old stream waited for a renewal past its confirmed lease'
            reply = next(item for item in client.get(path).json()['messages']
                         if item['id'] == str(uuid5(UUID(turn), 'assistant')))
            assert reply['status'] == 'interrupted'
    finally:
        release.set()


def test_transient_renewal_error_before_the_deadline_keeps_the_turn_running(tmp_path, monkeypatch):
    lease = 1.2
    original_renew = CreationProjects.renew_agent_turn_lease
    failures = {'left': 1}

    def flaky_renew(self, project_id, session, expected_path, *, still_active=None):
        if failures['left']:
            failures['left'] -= 1
            raise OSError('catalog busy')
        return original_renew(self, project_id, session, expected_path, still_active=still_active)

    async def stream(self, run):
        await asyncio.sleep(lease * 1.5)
        yield {'type': 'delta', 'text': '继续完成'}

    _mock_runtime(monkeypatch, stream)
    monkeypatch.setattr(CreationProjects, 'renew_agent_turn_lease', flaky_renew)
    monkeypatch.setattr(LocalProjects, 'LEASE_SECONDS', lease)
    session = str(uuid4())
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session}
    project_id = str(uuid4())
    store = LocalProjects(tmp_path)
    with TestClient(create_app(store), headers=headers) as client:
        path = _open_project(client, project_id)
        conversation = client.get(path).json()['conversationId']
        turn = str(uuid4())
        response = client.post(path + '/turns', json={
            'id': turn, 'runtime': 'default', 'conversationId': conversation, 'text': '开始'})
        assert response.status_code == 200, response.text
        assert failures['left'] == 0
        reply = next(item for item in client.get(path).json()['messages']
                     if item['id'] == str(uuid5(UUID(turn), 'assistant')))
        assert reply['status'] == 'complete'
        assert reply['text'] == '继续完成'


def test_expired_lease_is_not_recovered_after_another_turn_took_over(tmp_path):
    project_id = str(uuid4())
    old, new = str(uuid4()), str(uuid4())
    first, second = LocalProjects(tmp_path), LocalProjects(tmp_path)
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': str(uuid4())}
    with TestClient(create_app(first), headers=headers) as client:
        _open_project(client, project_id)
    path = next(p for p in (tmp_path / 'projects').iterdir() if p.is_dir())
    _start(first, project_id, path, old)
    projects = CreationProjects(first)
    # Nobody else claimed the project: the running turn may recover its own lease.
    _expire_agent_lease(first, project_id)
    assert projects.renew_agent_turn_lease(project_id, old, path) is True
    assert _agent_lease_rows(first) == [first.agent_session_key(old)]

    _expire_agent_lease(first, project_id)
    _start(second, project_id, path, new)
    assert projects.renew_agent_turn_lease(project_id, old, path) is False
    assert _agent_lease_rows(first) == [first.agent_session_key(new)]

    # The successor finished and released the project; the old turn still stays out.
    second.release_agent_session(new)
    assert projects.renew_agent_turn_lease(project_id, old, path) is False
    assert _agent_lease_rows(first) == []



def test_finish_after_lease_expiry_depends_on_whether_another_turn_took_over(tmp_path):
    session = str(uuid4())
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session}
    project_id = str(uuid4())
    store = LocalProjects(tmp_path)
    with TestClient(create_app(store), headers=headers) as client:
        _open_project(client, project_id)
        project = UUID(project_id)
        conversations = agent.Conversations(CreationProjects(store))
        directory = None
        turn, old = str(uuid4()), str(uuid4())
        conversations.update(project, begin={
            'id': turn, 'role': 'user', 'text': '本轮', 'runtime': 'default',
        }, agent_session=old)
        with store.transaction() as db:
            directory = Path(db.execute('SELECT path FROM sessions WHERE id=?',
                                        (store.agent_session_key(old),)).fetchone()['path'])
        _expire_agent_lease(store, project_id)
        done = conversations.update(project, finish={
            'id': str(uuid5(UUID(turn), 'assistant')),
            'role': 'assistant', 'text': '过期但无人接手', 'status': 'complete',
            'runtime': 'default',
        }, agent_session=old)
        reply = next(item for item in done['messages']
                     if item['id'] == str(uuid5(UUID(turn), 'assistant')))
        assert reply['status'] == 'complete'

        later, successor = str(uuid4()), str(uuid4())
        _start(store, project_id, directory, successor)
        store.release_agent_session(successor)
        with pytest.raises(ProjectError) as error:
            conversations.update(project, finish={
                'id': str(uuid5(UUID(turn), 'assistant')),
                'role': 'assistant', 'text': '被接手后写回', 'status': 'complete',
                'runtime': 'default',
            }, agent_session=old)
        assert error.value.status == 409
        saved = conversations.update(project)
        reply = next(item for item in saved['messages']
                     if item['id'] == str(uuid5(UUID(turn), 'assistant')))
        assert '被接手后写回' not in (reply.get('text') or '')


def test_refused_start_does_not_supersede_the_running_turn(tmp_path):
    project_id = str(uuid4())
    running, refused = str(uuid4()), str(uuid4())
    first, second = LocalProjects(tmp_path), LocalProjects(tmp_path)
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': str(uuid4())}
    with TestClient(create_app(first), headers=headers) as client:
        _open_project(client, project_id)
    path = next(p for p in (tmp_path / 'projects').iterdir() if p.is_dir())
    _start(first, project_id, path, running)
    with pytest.raises(ProjectError) as error:
        _start(second, project_id, path, refused)
    assert error.value.code == 'agent_turn_active'
    with first.transaction() as db:
        assert not first.agent_session_superseded(db, project_id, running)
    # Its lease can still be recovered, and it still owns its finish.
    _expire_agent_lease(first, project_id)
    assert CreationProjects(first).renew_agent_turn_lease(project_id, running, path) is True


def _owner_rows(store):
    with store.transaction() as db:
        return [tuple(row) for row in db.execute('SELECT project_id, id FROM agent_turn_owners')]


def test_lease_fencing_state_stays_bounded_across_many_turns(tmp_path):
    project_id, other_id = str(uuid4()), str(uuid4())
    store = LocalProjects(tmp_path)
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': str(uuid4())}
    with TestClient(create_app(store), headers=headers) as client:
        _open_project(client, project_id)
        _open_project(client, other_id, name='Other')
    directory = tmp_path / 'projects' / 'Mutex'
    sessions = [str(uuid4()) for _ in range(40)]
    for session in sessions:
        _start(store, project_id, directory, session)
        store.release_agent_session(session)
        assert len(_owner_rows(store)) == 1
    other_session = str(uuid4())
    _start(store, other_id, directory, other_session)
    assert len(_owner_rows(store)) == 2
    with store.transaction() as db:
        assert db.execute("SELECT 1 FROM sqlite_master WHERE name='agent_turn_sessions'").fetchone() is None
        # Every earlier turn stays fenced; only the latest admitted one is current.
        for old in sessions[:-1]:
            assert store.agent_session_superseded(db, project_id, old)
        assert not store.agent_session_superseded(db, project_id, sessions[-1])
    projects = CreationProjects(store)
    store.release_agent_session(sessions[-1])
    assert projects.renew_agent_turn_lease(UUID(project_id), sessions[0], directory) is False
    assert projects.renew_agent_turn_lease(UUID(project_id), sessions[-1], directory) is True


def test_upgrade_from_the_previous_history_table_keeps_new_turns_working(tmp_path):
    import sqlite3
    project_id = str(uuid4())
    store = LocalProjects(tmp_path)
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': str(uuid4())}
    with TestClient(create_app(store), headers=headers) as client:
        _open_project(client, project_id)
    # A catalog written by the earlier revision of this branch.
    with sqlite3.connect(store.database) as db:
        db.execute('CREATE TABLE IF NOT EXISTS agent_turn_sessions ('
                   'id TEXT PRIMARY KEY, project_id TEXT NOT NULL, superseded INTEGER NOT NULL DEFAULT 0)')
        db.execute("INSERT OR REPLACE INTO agent_turn_sessions VALUES ('agent:legacy', ?, 0)", (project_id,))
    upgraded = LocalProjects(tmp_path)
    directory = next(p for p in (tmp_path / 'projects').iterdir() if p.is_dir())
    session = str(uuid4())
    _start(upgraded, project_id, directory, session)
    with upgraded.transaction() as db:
        assert not upgraded.agent_session_superseded(db, project_id, session)
        # Turns recorded only in the old table are not resurrected as owners.
        assert upgraded.agent_session_superseded(db, project_id, str(uuid4()))


def test_rejected_idle_message_is_neither_persisted_nor_run_later(tmp_path, monkeypatch):
    calls = []

    async def stream(self, run):
        calls.append(run.turn_id)
        yield {'type': 'delta', 'text': '回复'}

    _mock_runtime(monkeypatch, stream)
    session = str(uuid4())
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session}
    project_id = str(uuid4())
    first_store, second_store = LocalProjects(tmp_path), LocalProjects(tmp_path)
    with TestClient(create_app(first_store, local_inference_backend=_backend(tmp_path, 'first')), headers=headers) as first, \
            TestClient(create_app(second_store, local_inference_backend=_backend(tmp_path, 'second')), headers=headers) as second:
        path = _open_project(first, project_id)
        conversation = first.get(path).json()['conversationId']
        directory = next(p for p in (tmp_path / 'projects').iterdir() if p.is_dir())
        # Another backend takes the project after this request checked it was idle,
        # but before the request accepts its message.
        winner = str(uuid4())
        original = agent.Conversations.queue_and_dispatch

        def racing(self, *args, **kwargs):
            _start(second_store, project_id, directory, winner)
            return original(self, *args, **kwargs)

        monkeypatch.setattr(agent.Conversations, 'queue_and_dispatch', racing)
        rejected_id = str(uuid4())
        refused = first.post(path + '/messages', json={
            'id': rejected_id, 'runtime': 'default', 'conversationId': conversation, 'text': '被拒绝的消息'})
        assert refused.status_code == 409, refused.text
        assert refused.json().get('code') == 'agent_turn_active'
        disk = directory / 'agent-runs' / 'conversation.json'
        stored = json.loads(disk.read_text(encoding='utf-8'))['messages'] if disk.exists() else []
        assert rejected_id not in [item['id'] for item in stored]
        assert not any(item.get('status') == 'queued' for item in stored)
        # The winning backend finishes and releases the project.
        second_store.release_agent_session(winner)
        monkeypatch.setattr(agent.Conversations, 'queue_and_dispatch', original)
        later = first.post(path + '/messages', json={
            'id': str(uuid4()), 'runtime': 'default', 'conversationId': conversation, 'text': '之后的消息'})
        assert later.status_code == 200, later.text
        saved = first.get(path).json()['messages']
        assert '被拒绝的消息' not in [item['text'] for item in saved]
        assert UUID(rejected_id) not in calls


def test_idle_message_still_starts_behind_a_stranded_queued_message(tmp_path, monkeypatch):
    async def stream(self, run):
        yield {'type': 'delta', 'text': '回复'}

    _mock_runtime(monkeypatch, stream)
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': str(uuid4())}
    project_id = str(uuid4())
    store = LocalProjects(tmp_path)
    with TestClient(create_app(store), headers=headers) as client:
        path = _open_project(client, project_id)
        conversation = client.get(path).json()['conversationId']
        conversations = agent.Conversations(CreationProjects(store))
        stranded = str(uuid4())
        conversations.queue(UUID(project_id), headers['X-OpenDirector-Session'], {
            'id': stranded, 'role': 'user', 'text': '滞留的消息', 'runtime': 'default'}, UUID(conversation))
        response = client.post(path + '/messages', json={
            'id': str(uuid4()), 'runtime': 'default', 'conversationId': conversation, 'text': '新消息'})
        assert response.status_code == 200, response.text
        users = [item['text'] for item in client.get(path).json()['messages'] if item['role'] == 'user']
        assert users[0] == '滞留的消息'




def test_delayed_successor_does_not_start_after_another_backend_took_over(tmp_path, monkeypatch):
    lease = 3
    first_started, finish_first, successor_preparing = threading.Event(), threading.Event(), threading.Event()
    launched = []

    async def stream(self, run):
        launched.append(str(run.turn_id))
        if len(launched) == 1:
            first_started.set()
            await asyncio.to_thread(finish_first.wait, 10)
        yield {'type': 'delta', 'text': '回复'}

    _mock_runtime(monkeypatch, stream)
    monkeypatch.setattr(LocalProjects, 'LEASE_SECONDS', lease)
    session = str(uuid4())
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session}
    project_id = str(uuid4())
    first_store, second_store = LocalProjects(tmp_path), LocalProjects(tmp_path)
    first_turn, queued_turn, other_turn = str(uuid4()), str(uuid4()), str(uuid4())
    armed = {'on': False}

    async def skills_hook(*args):
        if armed['on'] and not successor_preparing.is_set():
            successor_preparing.set()
            # Successor preparation outlives the lease dispatch granted it.
            await asyncio.sleep(lease + 1)
        return []

    monkeypatch.setattr(agent, 'skills', skills_hook)
    with TestClient(create_app(first_store, local_inference_backend=_backend(tmp_path, 'first')), headers=headers) as first, \
            TestClient(create_app(second_store, local_inference_backend=_backend(tmp_path, 'second')), headers=headers) as second:
        path = _open_project(first, project_id)
        conversation = first.get(path).json()['conversationId']
        with ThreadPoolExecutor() as pool:
            pending = pool.submit(first.post, path + '/turns', json={
                'id': first_turn, 'runtime': 'default', 'conversationId': conversation, 'text': '先发'})
            assert first_started.wait(5)
            queued = first.post(path + '/messages', json={
                'id': queued_turn, 'runtime': 'default', 'conversationId': conversation, 'text': '排队'})
            assert queued.status_code == 202, queued.text
            armed['on'] = True
            finish_first.set()
            assert successor_preparing.wait(5)
            time.sleep(lease + 0.5)
            # The successor is still preparing past its lease; another backend takes over.
            assert second.post(f'/api/creation/projects/{project_id}/open').status_code == 200
            other = pool.submit(second.post, path + '/turns', json={
                'id': other_turn, 'runtime': 'default', 'conversationId': conversation, 'text': '另一后端'})
            assert other.result(timeout=10).status_code == 200, 'takeover: ' + other.result(timeout=10).text
            assert pending.result(timeout=20).status_code == 200
        assert queued_turn not in launched, 'the delayed successor launched its runtime after the takeover'
        assert other_turn in launched


def test_startup_revalidation_that_does_not_answer_does_not_hang_the_turn(tmp_path, monkeypatch):
    lease = 1.5
    first_started, finish_first, successor_preparing, release = (
        threading.Event(), threading.Event(), threading.Event(), threading.Event())
    launched = []

    async def stream(self, run):
        launched.append(str(run.turn_id))
        if len(launched) == 1:
            first_started.set()
            await asyncio.to_thread(finish_first.wait, 10)
        yield {'type': 'delta', 'text': '回复'}

    _mock_runtime(monkeypatch, stream)
    monkeypatch.setattr(LocalProjects, 'LEASE_SECONDS', lease)
    session = str(uuid4())
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session}
    project_id = str(uuid4())
    store = LocalProjects(tmp_path)
    first_turn, queued_turn = str(uuid4()), str(uuid4())
    armed = {'on': False}

    async def skills_hook(*args):
        if armed['on'] and not successor_preparing.is_set():
            successor_preparing.set()
            await asyncio.sleep(lease + 0.5)
        return []

    def hanging_renew(self, project_id, session, expected_path, *, still_active=None):
        release.wait(20)
        return False

    monkeypatch.setattr(agent, 'skills', skills_hook)
    try:
        with TestClient(create_app(store), headers=headers) as client:
            path = _open_project(client, project_id)
            conversation = client.get(path).json()['conversationId']
            with ThreadPoolExecutor() as pool:
                pending = pool.submit(client.post, path + '/turns', json={
                    'id': first_turn, 'runtime': 'default', 'conversationId': conversation, 'text': '先发'})
                assert first_started.wait(5)
                queued = client.post(path + '/messages', json={
                    'id': queued_turn, 'runtime': 'default', 'conversationId': conversation, 'text': '排队'})
                assert queued.status_code == 202, queued.text
                armed['on'] = True
                finish_first.set()
                assert successor_preparing.wait(5)
                # From here on, lease renewals (including the startup revalidation) never answer.
                monkeypatch.setattr(CreationProjects, 'renew_agent_turn_lease', hanging_renew)
                began = time.monotonic()
                try:
                    response = pending.result(timeout=lease * 4)
                    finished = True
                except TimeoutError:
                    finished = False
                elapsed = time.monotonic() - began
                release.set()
                if not finished:
                    pending.result(timeout=20)
            assert finished, 'the successor waited for a startup revalidation that never answered'
            assert response.status_code == 200, response.text
            assert elapsed < lease * 4
            assert queued_turn not in launched
    finally:
        release.set()
