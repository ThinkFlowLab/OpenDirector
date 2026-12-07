"""A project may run only one agent turn at a time, including across processes (#658)."""
import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4, uuid5

from fastapi.testclient import TestClient
import pytest

from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector_api import agent
from opendirector_api.main import create_app


pytestmark = pytest.mark.cpu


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
    with TestClient(create_app(first_store), headers=headers) as first, \
            TestClient(create_app(second_store), headers=headers) as second:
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
    original_renew = LocalProjects.renew_agent_session
    real_sleep = asyncio.sleep

    def gated_renew(self, session):
        if not renew_blocked.is_set():
            renew_blocked.set()
            allow_renew.wait(5)
        return original_renew(self, session)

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
    monkeypatch.setattr(LocalProjects, 'renew_agent_session', gated_renew)
    monkeypatch.setattr(agent.asyncio, 'sleep', sleep)
    session = str(uuid4())
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session}
    project_id = str(uuid4())
    first_store, second_store = LocalProjects(tmp_path), LocalProjects(tmp_path)
    with TestClient(create_app(first_store), headers=headers) as first, \
            TestClient(create_app(second_store), headers=headers) as second:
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
