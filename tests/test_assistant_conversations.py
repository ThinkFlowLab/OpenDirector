import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import threading
import time
from uuid import UUID, uuid4, uuid5

from fastapi.testclient import TestClient
import pytest

from opendirector.agent.native import NativeRuntime
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector_api.main import create_app
from opendirector_api import agent


pytestmark = pytest.mark.cpu
runtime_stream = agent.AgentRuntimes.stream


def frames(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]


async def empty_skills(*args):
    return []


@pytest.fixture
def assistant(tmp_path, monkeypatch):
    contexts = []
    async def stream(self, run):
        contexts.append(run.messages)
        yield {'type': 'delta', 'text': '先检查。'}
        yield {'type': 'tool', 'id': 'a', 'name': 'read_project', 'status': 'running'}
        yield {'type': 'tool', 'id': 'b', 'name': 'read_project', 'status': 'running'}
        yield {'type': 'tool', 'id': 'a', 'name': 'read_project', 'status': 'complete'}
        yield {'type': 'tool', 'id': 'b', 'name': 'read_project', 'status': 'failed', 'error': '读取失败'}
        yield {'type': 'delta', 'text': '\n已检查。'}
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    monkeypatch.setattr(agent, 'runtime_available', lambda _: True)
    monkeypatch.setattr(agent, 'skills', empty_skills)
    from opendirector.infrastructure.model_configs import ModelConfigs
    config = {'id': str(uuid4()), 'modelId': 'test-model', 'kind': 'agent', 'url': 'http://models.test/v1',
              'connectionType': 'api', 'protocol': 'openai', 'authMode': 'none', 'apiKey': ''}
    monkeypatch.setattr(ModelConfigs, 'resolve', lambda *args: dict(config))
    with TestClient(create_app(LocalProjects(tmp_path)), headers={
        'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': str(uuid4())}) as client:
        pid = str(uuid4())
        root = f'/api/creation/projects/{pid}'
        assert client.post(root + '/commands', json={'type': 'project.create', 'projectId': pid,
            'commandId': str(uuid4()), 'payload': {'name': '多对话'}}).status_code == 200
        assert client.post(root + '/open').status_code == 200
        yield client, root + '/assistant', contexts


def send(client, path, conversation_id, text):
    response = client.post(path + '/turns', json={'id': str(uuid4()), 'runtime': 'default',
        'conversationId': conversation_id, 'text': text})
    assert response.status_code == 200, response.text
    return response


def test_a_replaced_reply_streams_and_persists_the_final_text(assistant, monkeypatch, tmp_path):
    client, path, _ = assistant
    async def stream(self, run):
        yield {'type': 'delta', 'text': 'Draft that the harness revised'}
        yield {'type': 'replace', 'text': 'Final reply'}
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    cid = client.get(path).json()['conversationId']
    events = frames(send(client, path, cid, 'Revise'))
    assert [event['type'] for event in events if event['type'] in {'delta', 'replace'}] == ['delta', 'replace']
    saved = events[-1]['conversation']['messages'][-1]
    assert (saved['text'], saved['status']) == ('Final reply', 'complete')
    assert client.get(path).json()['messages'][-1]['text'] == 'Final reply'
    disk = next(tmp_path.glob('**/agent-runs/conversation.json'))
    assert json.loads(disk.read_text(encoding='utf-8'))['messages'][-1]['text'] == 'Final reply'


def test_conversation_reads_remain_available_during_canvas_publication(assistant, monkeypatch):
    client, path, _ = assistant
    project = path.removesuffix('/assistant')
    pid = project.rsplit('/', 1)[1]
    saved = client.put(path + '/draft', json={'draft': 'Keep this draft'}).json()
    journaled, resume = threading.Event(), threading.Event()

    def pause(self, stage):
        if stage == 'bundle_written':
            journaled.set()
            assert resume.wait(10)

    monkeypatch.setattr(CreationProjects, '_checkpoint', pause)
    command = {'type': 'canvas.show', 'commandId': str(uuid4()), 'projectId': pid, 'payload': {'item': {
        'id': str(uuid4()), 'projectId': pid, 'kind': 'text', 'title': 'Writing', 'binding': {'role': 'empty'}}}}
    with ThreadPoolExecutor() as pool:
        publication = pool.submit(client.post, project + '/commands', json=command)
        try:
            assert journaled.wait(5)
            response = client.get(path)
            assert response.status_code == 200, response.text
            assert response.json() == saved
            assert client.get(path + '/conversations').json()['activeId'] == saved['conversationId']
            refused = client.put(path + '/draft', json={'draft': 'Concurrent edit'})
            assert refused.status_code == 409 and refused.json()['code'] == 'storage_busy'
        finally:
            resume.set()
        assert publication.result(timeout=5).json()['status'] == 'applied'
    assert client.get(path).json() == saved



def test_timeline_edit_finishes_in_its_original_conversation_after_switching_projects(assistant, monkeypatch, tmp_path):
    client, path, _ = assistant
    project = path.removesuffix('/assistant')
    pid = project.rsplit('/', 1)[1]
    origin = client.get(path).json()['conversationId']
    other_id, editor_id, turn, follow_up = (str(uuid4()) for _ in range(4))
    other = f'/api/creation/projects/{other_id}'
    created = client.post(other + '/commands', json={'type': 'project.create', 'projectId': other_id,
        'commandId': str(uuid4()), 'payload': {'name': 'Other project'}}).json()
    assert created['status'] == 'applied', created
    assert client.post(project + '/open').status_code == 200
    document = {'id': editor_id, 'projectId': pid, 'kind': 'timeline', 'data': {
        'fps': 24, 'width': 128, 'height': 96, 'tracks': [{'id': 'v', 'kind': 'visual', 'title': 'Visual'}]}}
    created = client.post(project + '/commands', json={'type': 'editor.create', 'projectId': pid,
        'commandId': str(uuid4()), 'payload': {'document': document}}).json()
    assert created['status'] == 'applied', created

    resume = threading.Event()
    sessions = []
    async def edit(self, run, gateway):
        sessions.append(run.session)
        if str(run.turn_id) == follow_up:
            assert run.messages[-1]['content'] == 'Write the note'
            yield {'type': 'tool', 'id': 'note', 'name': 'execute_command', 'status': 'running'}
            result = await gateway.call('note', 'execute_command', {'type': 'asset.writeText',
                'payload': {'name': 'note.md', 'text': 'Follow-up'}})
            assert result.value.get('status') == 'applied', result
            yield {'type': 'tool', 'id': 'note', 'name': 'execute_command', 'status': 'complete'}
            yield {'type': 'delta', 'text': 'Note ready'}
            return
        assert str(run.turn_id) == turn
        yield {'type': 'delta', 'text': 'Editing'}
        assert await asyncio.to_thread(resume.wait, 10)
        yield {'type': 'tool', 'id': 'cut', 'name': 'execute_command', 'status': 'running'}
        result = await gateway.call('cut', 'execute_command', {'type': 'editor.save',
            'expectedVersions': [{'objectType': 'editor_document', 'id': editor_id, 'revision': 1}],
            'payload': {'document': {**document, 'revision': 1, 'data': {**document['data'], 'fps': 30}}}})
        assert result.value.get('status') == 'applied', result
        yield {'type': 'tool', 'id': 'cut', 'name': 'execute_command', 'status': 'complete'}
        yield {'type': 'delta', 'text': ' complete'}

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', runtime_stream)
    monkeypatch.setattr(NativeRuntime, 'stream', edit)
    monkeypatch.setattr(LocalProjects, 'LEASE_SECONDS', 1.5)
    store = LocalProjects(tmp_path)
    def agent_lease():
        with store.transaction() as db:
            return db.execute('SELECT project_id, expires FROM sessions WHERE id=?',
                              (store.agent_session_key(sessions[0]),)).fetchone()

    disconnect_turn(client, path, turn, conversation_id=origin)
    try:
        queued = client.post(path + '/messages', json={'id': follow_up, 'runtime': 'default',
            'conversationId': origin, 'text': 'Write the note', 'modelId': str(uuid4())})
        assert queued.status_code == 202 and queued.json()['turnId'] == turn, queued.text
        initial = agent_lease()
        assert initial[0] == pid
        assert client.post(other + '/open').status_code == 200
        other_chat = client.get(other + '/assistant').json()
        assert other_chat['conversationId'] != origin
        assert not other_chat['messages']
        late = client.post(path + '/messages', json={'id': str(uuid4()), 'runtime': 'default',
            'conversationId': origin, 'text': 'No longer editing this project'})
        assert late.status_code == 409 and late.json()['code'] == 'session_expired'
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and agent_lease()[1] == initial[1]:
            time.sleep(0.02)
        assert agent_lease()[1] > initial[1], 'the source project lease must renew while the browser is away'
    finally:
        resume.set()
    settled = client.get(path + f'/turns/{turn}/events')
    assert settled.status_code in (200, 404), settled.text
    if settled.status_code == 200:
        assert frames(settled)[-1]['error'] is None
    assert agent_lease() is None
    assert client.get(other + '/assistant').json() == other_chat
    snapshot = client.get(project).json()
    edited, = snapshot['editorDocuments']
    assert (edited['id'], edited['revision'], edited['data']['fps']) == (editor_id, 2, 30)
    user, reply, queued, note = client.get(path).json()['messages']
    assert [user['id'], queued['id']] == [turn, follow_up]
    assert [reply['id'], note['id']] == [str(uuid5(UUID(key), 'assistant')) for key in (turn, follow_up)]
    assert reply['status'] == 'complete' and reply['text'] == 'Editing complete'
    assert note['status'] == 'complete' and note['text'] == 'Note ready'
    assert 'publishedAssets' not in reply and 'publishedTimelines' not in note
    timeline = reply['publishedTimelines']
    assert timeline['projectId'] == pid and timeline['eventCursor'] < snapshot['eventCursor']
    assert timeline['timelines'] == [{'editorId': editor_id, 'revision': 2, 'itemId': None, 'title': ''}]
    asset, = snapshot['assets']
    assert asset['provenance']['agentRunId'] == follow_up
    assert note['publishedAssets'] == {'projectId': pid, 'eventCursor': snapshot['eventCursor'],
        'assets': [{key: asset[key] for key in ('id', 'name', 'fingerprint')}]}
    trace = client.get(f'{path}/conversations/{origin}/trace').json()['turns']
    assert [entry['id'] for entry in trace] == [turn, follow_up]
    for entry, message in zip(trace, [reply, note], strict=True):
        assert message['startedAt'] and message['finishedAt'] and message['durationMs'] >= 0
        assert all(entry[key] == message[key] for key in ('startedAt', 'finishedAt', 'durationMs'))
    assert len(set(sessions)) == 2
    with store.transaction() as db:
        assert db.execute('SELECT 1 FROM sessions WHERE project_id=?', (pid,)).fetchone() is None
    for key, call_id in [(turn, 'cut'), (follow_up, 'note')]:
        ledger = json.loads(next(tmp_path.glob(f'**/agent-runs/timing/{key}.json')).read_text(encoding='utf-8'))
        assert ledger['summary']['calls'] == ledger['summary']['measured'] == 1
        assert ledger['calls'][0]['id'] == call_id and ledger['calls'][0]['status'] == 'complete'
    assert client.post(project + '/open').status_code == 200
    assert client.post(path + '/conversations', json={'id': str(uuid4())}).json()['messages'] == []
    for key in (turn, follow_up):
        assert client.get(path + f'/traces/{key}/conversation').json() == {'conversationId': origin}
    assert client.post(path + f'/conversations/{origin}/activate').json()['messages'] == [user, reply, queued, note]


def test_timeline_reply_uses_committed_tool_versions_and_survives_reopening(assistant, monkeypatch):
    from opendirector.agent.gateway import ToolGateway
    client, path, _ = assistant
    cid = client.get(path).json()['conversationId']
    editor_id, item_id = str(uuid4()), str(uuid4())

    async def make_timeline(self, run):
        gateway = ToolGateway(self.business, run)
        document = {'id': editor_id, 'projectId': str(run.project_id), 'kind': 'timeline',
                    'data': {'fps': 24, 'width': 128, 'height': 96, 'tracks': [{'id': 'v', 'kind': 'visual', 'title': 'Visual'}]}}
        command = {'type': 'creation.batch', 'expectedVersions': [], 'payload': {'operations': [
            {'type': 'editor.create', 'payload': {'document': document}},
            {'type': 'canvas.show', 'payload': {'item': {'id': item_id, 'projectId': str(run.project_id),
                'kind': 'timeline', 'title': 'Cut', 'binding': {'role': 'editor',
                'objectRef': {'id': editor_id, 'kind': 'timeline'}}}}},
        ]}}
        try:
            for _ in range(2):
                outcome = await gateway.call('make-cut', 'execute_command', command)
                assert outcome.value.get('status') == 'applied', outcome
            # Another call with stale expectations cannot replace the committed revision.
            stale = {'type': 'editor.save', 'payload': {'document': {**document, 'revision': 9}},
                     'expectedVersions': [{'objectType': 'editor_document', 'id': editor_id, 'revision': 9}]}
            rejected = await gateway.call('stale-cut', 'execute_command', stale)
            assert rejected.value.get('status') == 'rejected', rejected
            yield {'type': 'delta', 'text': 'Cut'}
            raise RuntimeError('interrupted after the commit')
        finally:
            await gateway.close()

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', make_timeline)
    reply = frames(send(client, path, cid, 'Edit'))[-1]['conversation']['messages'][-1]
    assert reply['text'] == 'Cut'
    assert reply['status'] == 'interrupted'
    assert 'publishedAssets' not in reply
    assert reply['publishedTimelines'] == {
        'projectId': path.split('/')[-2],
        'eventCursor': client.get(path.removesuffix('/assistant')).json()['eventCursor'],
        'timelines': [{'editorId': editor_id, 'itemId': item_id, 'revision': 1, 'title': 'Cut'}],
    }
    async def discuss(self, run):
        yield {'type': 'delta', 'text': editor_id}
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', discuss)
    later = frames(send(client, path, cid, 'Discuss'))[-1]['conversation']['messages']
    assert 'publishedTimelines' not in later[-1]
    assert client.post(path + '/conversations', json={'id': str(uuid4())}).status_code == 200
    reopened = client.post(path + f'/conversations/{cid}/activate').json()
    assert reopened['messages'][1]['publishedTimelines'] == reply['publishedTimelines']


@pytest.mark.parametrize('interrupted', [False, True])
def test_direct_publication_identity_survives_deletion_and_reopening(assistant, monkeypatch, interrupted):
    client, path, _ = assistant
    project = path.removesuffix('/assistant')
    cid = client.get(path).json()['conversationId']
    async def publish(self, run):
        command = {'type': 'asset.writeText', 'payload': {'name': 'shot.md', 'text': 'wide shot'}}
        for _ in range(2):  # Replaying a tool call must still deliver one immutable output.
            receipt = await self.business.execute(run.project_id, run.turn_id, run.session,
                'write', 'execute_command', command, [], run.config)
            assert receipt['status'] == 'applied'
        yield {'type': 'delta', 'text': 'Written'}
        if interrupted:
            raise RuntimeError('injected failure after publication')
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', publish)
    saved = frames(send(client, path, cid, 'Write'))[-1]['conversation']['messages'][-1]
    snapshot = client.get(project).json()
    asset, = snapshot['assets']
    assert saved['status'] == ('interrupted' if interrupted else 'complete')
    assert saved['publishedAssets'] == {'projectId': snapshot['project']['id'],
        'eventCursor': snapshot['eventCursor'], 'assets': [{key: asset[key] for key in ('id', 'name', 'fingerprint')}]}

    # A different turn can discuss an existing file without delivering it again.
    async def discuss(self, run):
        yield {'type': 'delta', 'text': asset['id']}
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', discuss)
    assert 'publishedAssets' not in frames(send(client, path, cid, 'Discuss'))[-1]['conversation']['messages'][-1]
    assert client.post(path + '/conversations', json={'id': str(uuid4())}).status_code == 200
    payload = {'assetIds': [asset['id']], 'clearHistory': True}
    preview = client.post(project + '/asset-delete-preview', json=payload).json()
    assert preview['canDelete']
    deleted = client.post(project + '/commands', json={'type': 'asset.delete', 'commandId': str(uuid4()),
        'projectId': snapshot['project']['id'], 'payload': {**payload, 'clearHistory': preview['clearsAllUndoRedo']},
        'expectedVersions': [{'objectType': 'asset', 'id': asset['id'], 'revision': asset['revision']}],
        'expectedPreview': preview['fingerprint']}).json()
    assert deleted['status'] == 'applied', deleted
    assert client.get(project).json()['assets'] == []
    reopened = client.post(path + f'/conversations/{cid}/activate').json()
    assert reopened['messages'][1] == saved
    assert client.get(path).json()['messages'] == reopened['messages']


def test_citation_metadata_streams_and_persists_without_changing_raw_text_or_offsets(assistant, monkeypatch, tmp_path):
    client, path, _ = assistant
    source = {'id': 'turn1search0', 'url': 'https://example.test/source', 'title': 'Source'}
    prefix = '🌊结论\ue200cite\ue202turn1'
    suffix = 'search0\ue201'
    async def stream(self, run):
        yield {'type': 'sources', 'sources': [source]}
        yield {'type': 'delta', 'text': prefix}
        yield {'type': 'delta', 'text': suffix}
        yield {'type': 'tool', 'id': 'check', 'name': 'read_project', 'status': 'complete'}
        yield {'type': 'delta', 'text': '\nDone'}
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    cid = client.get(path).json()['conversationId']
    events = frames(send(client, path, cid, 'Search'))
    assert next(event for event in events if event['type'] == 'sources')['sources'] == [source]
    saved = events[-1]['conversation']['messages'][-1]
    assert saved['sources'] == [source]
    assert saved['text'] == prefix + suffix + '\nDone'
    assert saved['tools'][0]['textOffset'] == len(prefix + suffix)
    assert client.get(path).json()['messages'][-1] == saved
    disk = next(tmp_path.glob('**/agent-runs/conversation.json'))
    assert json.loads(disk.read_text(encoding='utf-8'))['messages'][-1] == saved
    # Archiving and restoring the conversation retains metadata too.
    assert client.post(path + '/conversations', json={'id': str(uuid4())}).status_code == 200
    restored = client.post(path + f'/conversations/{cid}/activate').json()
    assert restored['messages'][-1] == saved

    # A resumed native session can cite an earlier search without running it again.
    async def reuse(self, run):
        yield {'type': 'delta', 'text': 'Again\ue200cite\ue202turn1search0\ue201'}
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', reuse)
    again = frames(send(client, path, cid, 'Continue'))
    assert next(event for event in again if event['type'] == 'sources')['sources'] == [source]
    assert again[-1]['conversation']['messages'][-1]['sources'] == [source]


def test_threads_keep_drafts_history_and_independent_context(assistant):
    client, path, contexts = assistant
    first = client.get(path).json()
    assert first['conversationId']
    assert frames(send(client, path, first['conversationId'], '旧故事'))[-1]['error'] is None
    assert client.put(path + '/draft', json={'conversationId': first['conversationId'],
        'draft': '保留草稿', 'runtime': 'default'}).status_code == 200
    new_id = str(uuid4())
    second = client.post(path + '/conversations', json={'id': new_id}).json()
    assert second['messages'] == [] and second['runtime'] == 'default'
    assert frames(send(client, path, new_id, '新故事'))[-1]['error'] is None
    assert '旧故事' not in json.dumps(contexts[-1], ensure_ascii=False)
    listing = client.get(path + '/conversations').json()
    assert {item['title'] for item in listing['items']} == {'旧故事', '新故事'}
    restored = client.post(path + f"/conversations/{first['conversationId']}/activate").json()
    assert restored['draft'] == '保留草稿' and len(restored['messages']) == 2
    assert client.get(path).json() == restored
    tools = restored['messages'][-1]['tools']
    assert [(item['id'], item['status'], item['textOffset']) for item in tools] == [('a', 'complete', 4), ('b', 'failed', 4)]


def test_create_reuses_an_empty_active_session_instead_of_accumulating(assistant):
    """#246: New conversation is idempotent while the current session is empty."""
    client, path, _ = assistant
    first = client.get(path).json()
    assert first['messages'] == []
    assert first['draft'] == ''
    first_id = first['conversationId']
    again = client.post(path + '/conversations', json={'id': str(uuid4())})
    assert again.status_code == 200, again.text
    assert again.json()['conversationId'] == first_id
    assert again.json()['messages'] == []
    third = client.post(path + '/conversations', json={'id': str(uuid4())})
    assert third.status_code == 200, third.text
    assert third.json()['conversationId'] == first_id
    listing = client.get(path + '/conversations').json()
    assert listing['activeId'] == first_id
    assert listing['items'] == [
        {'id': first_id, 'title': None, 'messageCount': 0, 'hasDraft': False},
    ]
    # Whitespace-only draft is still an empty session and must be reused.
    assert client.put(path + '/draft', json={'conversationId': first_id,
        'draft': '   \n\t'}).status_code == 200
    reused = client.post(path + '/conversations', json={'id': str(uuid4())})
    assert reused.status_code == 200
    assert reused.json()['conversationId'] == first_id
    # A real draft is kept and archived when starting a new session.
    assert client.put(path + '/draft', json={'conversationId': first_id,
        'draft': '要保留的草稿'}).status_code == 200
    created = client.post(path + '/conversations', json={'id': str(uuid4())}).json()
    assert created['conversationId'] != first_id
    items = client.get(path + '/conversations').json()['items']
    assert [item['id'] for item in items] == [created['conversationId'], first_id]
    assert items[1]['hasDraft'] is True
    # After a turn, New must still open a distinct session.
    assert frames(send(client, path, created['conversationId'], '正式提问'))[-1]['error'] is None
    next_id = str(uuid4())
    started = client.post(path + '/conversations', json={'id': next_id}).json()
    assert started['conversationId'] == next_id
    assert len(client.get(path + '/conversations').json()['items']) == 3





def test_reused_create_id_stays_bound_after_draft_and_restart(tmp_path, monkeypatch):
    """A create id that resolved to an empty session must replay to that session."""
    from opendirector.infrastructure.model_configs import ModelConfigs
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', lambda self, run: iter(()))
    monkeypatch.setattr(agent, 'runtime_available', lambda _: True)
    monkeypatch.setattr(agent, 'skills', empty_skills)
    monkeypatch.setattr(ModelConfigs, 'resolve', lambda *args: {'id': str(uuid4()), 'modelId': 'test-model'})
    pid = str(uuid4())
    path = f'/api/creation/projects/{pid}/assistant'
    reuse_id = str(uuid4())
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': str(uuid4())}

    def open_client():
        return TestClient(create_app(LocalProjects(tmp_path)), headers=headers)

    with open_client() as client:
        assert client.post(f'/api/creation/projects/{pid}/commands', json={
            'type': 'project.create', 'projectId': pid, 'commandId': str(uuid4()),
            'payload': {'name': '复用幂等'}}).status_code == 200
        assert client.post(f'/api/creation/projects/{pid}/open').status_code == 200
        first_id = client.get(path).json()['conversationId']
        reused = client.post(path + '/conversations', json={'id': reuse_id})
        assert reused.status_code == 200, reused.text
        assert reused.json()['conversationId'] == first_id
        assert 'reusedCreateIds' not in reused.json()
        assert client.put(path + '/draft', json={'conversationId': first_id,
            'draft': '干预后的草稿'}).status_code == 200
        replayed = client.post(path + '/conversations', json={'id': reuse_id})
        assert replayed.status_code == 200, replayed.text
        assert replayed.json()['conversationId'] == first_id
        assert replayed.json()['draft'] == '干预后的草稿'
        listing = client.get(path + '/conversations').json()
        assert listing['activeId'] == first_id
        assert [item['id'] for item in listing['items']] == [first_id]

    # A new process / app reads the persisted alias after restart.
    with open_client() as client:
        restarted = client.post(path + '/conversations', json={'id': reuse_id})
        assert restarted.status_code == 200, restarted.text
        assert restarted.json()['conversationId'] == first_id
        assert restarted.json()['draft'] == '干预后的草稿'
        assert len(client.get(path + '/conversations').json()['items']) == 1
        other = client.post(path + '/conversations', json={'id': str(uuid4())}).json()
        assert other['conversationId'] != first_id
        # Replaying the bound id still activates the original session, not a third one.
        back = client.post(path + '/conversations', json={'id': reuse_id}).json()
        assert back['conversationId'] == first_id
        assert back['draft'] == '干预后的草稿'
        assert [item['id'] for item in client.get(path + '/conversations').json()['items']] == [
            first_id, other['conversationId']]


def test_whitespace_only_structured_draft_is_reused(assistant):
    """HTTP clients that persist blank text-only draftContent must not accumulate sessions."""
    client, path, _ = assistant
    first_id = client.get(path).json()['conversationId']
    payload = {'conversationId': first_id, 'draft': '  \n',
               'draftContent': [{'type': 'text', 'text': '  \n'}]}
    assert client.put(path + '/draft', json=payload).status_code == 200
    created = client.post(path + '/conversations', json={'id': str(uuid4())})
    assert created.status_code == 200, created.text
    assert created.json()['conversationId'] == first_id
    assert len(client.get(path + '/conversations').json()['items']) == 1
    # A reference or skill part is real unsent content and must be archived.
    assert client.put(path + '/draft', json={'conversationId': first_id, 'draft': '  ',
        'draftContent': [{'type': 'text', 'text': '  '},
                         {'type': 'reference', 'assetId': 'a', 'name': 'clip'}]}).status_code == 200
    started = client.post(path + '/conversations', json={'id': str(uuid4())}).json()
    assert started['conversationId'] != first_id
    items = client.get(path + '/conversations').json()['items']
    assert [item['id'] for item in items] == [started['conversationId'], first_id]


def test_non_string_draft_content_text_does_not_500_on_new(assistant):
    """Accepted non-string text parts must not crash New or be treated as blank."""
    client, path, _ = assistant
    for value in (123, True, {'x': 1}):
        current_id = client.get(path).json()['conversationId']
        saved = client.put(path + '/draft', json={
            'conversationId': current_id, 'draft': '',
            'draftContent': [{'type': 'text', 'text': value}],
        })
        assert saved.status_code == 200, saved.text
        new_id = str(uuid4())
        created = client.post(path + '/conversations', json={'id': new_id})
        assert created.status_code == 200, created.text
        assert created.json()['conversationId'] == new_id
        listing = client.get(path + '/conversations').json()
        assert listing['activeId'] == new_id
        assert current_id in {item['id'] for item in listing['items']}


def test_empty_current_session_can_be_reused_when_history_is_full(assistant):

    """New should not 409 when the active session is empty even at the 100-session cap."""
    client, path, _ = assistant
    current_id = client.get(path).json()['conversationId']
    for index in range(99):
        assert client.put(path + '/draft', json={'conversationId': current_id,
            'draft': f'归档草稿{index}'}).status_code == 200
        created = client.post(path + '/conversations', json={'id': str(uuid4())})
        assert created.status_code == 200, created.text
        current_id = created.json()['conversationId']
    listing = client.get(path + '/conversations').json()
    assert len(listing['items']) == 100
    assert listing['activeId'] == current_id
    reused = client.post(path + '/conversations', json={'id': str(uuid4())})
    assert reused.status_code == 200, reused.text
    assert reused.json()['conversationId'] == current_id
    assert len(client.get(path + '/conversations').json()['items']) == 100
    assert client.put(path + '/draft', json={'conversationId': current_id,
        'draft': '不能再开'}).status_code == 200
    blocked = client.post(path + '/conversations', json={'id': str(uuid4())})
    assert blocked.status_code == 409, blocked.text


def test_conversation_is_empty_ignores_runtime_settings():
    base = {'messages': [], 'draft': '  ', 'assets': [], 'skills': [],
            'thinking': 'high', 'runtime': 'default', 'modelSelections': {'agent': 'x'}}
    assert agent.conversation_is_empty(base)
    assert not agent.conversation_is_empty({**base, 'messages': [{'role': 'user', 'text': 'hi'}]})
    assert not agent.conversation_is_empty({**base, 'draft': '还没发送'})
    assert not agent.conversation_is_empty({**base, 'assets': [{'id': 'a'}]})
    assert not agent.conversation_is_empty({**base, 'skills': ['s']})
    assert not agent.conversation_is_empty({**base, 'draftContent': [{'type': 'text', 'text': '引用'}]})
    assert agent.conversation_is_empty({**base, 'draftContent': [{'type': 'text', 'text': '  \n'}]})
    assert agent.conversation_is_empty({**base, 'draftContent': []})
    assert not agent.conversation_is_empty({**base, 'draftContent': [
        {'type': 'text', 'text': '  '}, {'type': 'skill', 'name': 'lookup'}]})
    assert not agent.draft_content_is_empty([{'type': 'text', 'text': 123}])
    assert not agent.draft_content_is_empty([{'type': 'text', 'text': True}])
    assert not agent.draft_content_is_empty([{'type': 'text', 'text': {'x': 1}}])
    assert not agent.conversation_is_empty({**base, 'draftContent': [{'type': 'text', 'text': 123}]})
    assert not agent.conversation_is_empty({**base, 'draftContent': [{'type': 'text', 'text': True}]})
    assert not agent.conversation_is_empty({**base, 'draftContent': [{'type': 'text', 'text': {'x': 1}}]})
def test_saved_citations_load_trace_sources_on_read_without_rewriting_conversation(assistant, tmp_path):
    client, path, _ = assistant
    cid = client.get(path).json()['conversationId']
    frames(send(client, path, cid, 'Search'))
    disk = next(tmp_path.glob('**/agent-runs/conversation.json'))
    value = json.loads(disk.read_text(encoding='utf-8'))
    turn = value['messages'][0]['id']
    reply = value['messages'][-1]
    reply.pop('sources')
    reply.update(runtime='codex', text='Result\ue200cite\ue202turn1search0\ue201')
    disk.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    source = {'id': 'turn1search0', 'url': 'https://example.test/source', 'title': 'Source'}
    trace = {'native': {'type': 'item.completed', 'item': {'type': 'mcp_tool_call',
        'tool': 'search_service.web_run', 'status': 'completed', 'result': {
            '_meta': {'raw_messages': [{'content': {'ref_id': source['id'], 'url': source['url'], 'title': source['title']}}]}}}}}
    (disk.parent / f'{turn}.codex.jsonl').write_text(json.dumps(trace), encoding='utf-8')
    original = disk.read_bytes()
    loaded = client.get(path).json()['messages'][-1]
    assert loaded['sources'] == [source] and loaded['text'] == reply['text']
    assert disk.read_bytes() == original
    # Activating the already active conversation uses the same projection.
    assert client.post(path + f'/conversations/{cid}/activate').json()['messages'][-1] == loaded
    assert disk.read_bytes() == original


def test_stale_draft_and_stale_turn_cannot_modify_active_thread(assistant):
    client, path, contexts = assistant
    old_id = client.get(path).json()['conversationId']
    # The first session must have content; an empty current session is reused, not archived.
    assert client.put(path + '/draft', json={'conversationId': old_id, 'draft': '先留着'}).status_code == 200
    new_id = str(uuid4())
    created = client.post(path + '/conversations', json={'id': new_id})
    assert created.status_code == 200, created.text
    assert created.json()['conversationId'] == new_id
    for old in ({'conversationId': old_id}, {}):
        assert client.put(path + '/draft', json={**old, 'draft': '旧草稿'}).status_code == 409
    result = frames(send(client, path, old_id, '迟到的消息'))[-1]
    assert result['error'] and result['conversation'] is None
    assert not contexts
    current = client.get(path).json()
    assert current['conversationId'] == new_id and current['messages'] == []
    assert client.post(path + f'/conversations/{uuid4()}/activate').status_code == 404
    assert client.post(path + '/conversations', json={'id': str(uuid4())},
        headers={'X-OpenDirector-Session': str(uuid4())}).status_code == 409


def test_concurrent_and_archived_replays_cannot_share_a_turn_between_conversations(assistant):
    client, path, contexts = assistant
    first = client.get(path).json()['conversationId']
    turn = {'id': str(uuid4()), 'conversationId': first, 'runtime': 'default', 'text': 'One output'}
    ready = threading.Barrier(2)
    def submit():
        ready.wait(timeout=10)
        return client.post(path + '/turns', json=turn)
    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(submit) for _ in range(2)]
        replies = [request.result(timeout=20) for request in requests]
    assert sum(reply.status_code == 200 and frames(reply)[-1]['error'] is None for reply in replies) == 1
    assert len(contexts) == 1
    original = client.get(path).json()['messages']
    assert len(original) == 2 and original[0]['id'] == turn['id']

    second = client.post(path + '/conversations', json={'id': str(uuid4())}).json()['conversationId']
    replay = frames(client.post(path + '/turns', json={**turn, 'conversationId': second}))[-1]
    assert replay['error'] and replay['conversation'] is None
    assert client.post(path + '/messages', json={**turn, 'conversationId': second}).status_code == 409
    assert len(contexts) == 1 and client.get(path).json()['messages'] == []
    assert client.post(path + f'/conversations/{first}/activate').json()['messages'] == original


def test_history_identifies_unsent_drafts_and_replays_creation_without_duplicates(assistant):
    client, path, _ = assistant
    first = client.get(path).json()['conversationId']
    assert client.put(path + '/draft', json={'conversationId': first,
        'draft': '海边短片草稿\n第二行', 'thinking': 'high'}).status_code == 200
    second = str(uuid4())
    created = client.post(path + '/conversations', json={'id': second}).json()
    assert created['draft'] == '' and created['thinking'] == 'high'
    assert client.post(path + '/conversations', json={'id': second}).json() == created
    items = client.get(path + '/conversations').json()['items']
    assert items == [
        {'id': second, 'title': None, 'messageCount': 0, 'hasDraft': False},
        {'id': first, 'title': '海边短片草稿', 'messageCount': 0, 'hasDraft': True},
    ]
    restored = client.post(path + f'/conversations/{first}/activate').json()
    assert restored['draft'] == '海边短片草稿\n第二行'


def test_running_turn_blocks_switch_and_new_thread(assistant, monkeypatch):
    client, path, _ = assistant
    started, release = threading.Event(), threading.Event()
    async def stream(self, run):
        started.set()
        await asyncio.to_thread(release.wait, 10)
        yield {'type': 'delta', 'text': '完成'}
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    old_id = client.get(path).json()['conversationId']
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(send, client, path, old_id, '等待')
        try:
            assert started.wait(5)
            assert client.post(path + '/conversations', json={'id': str(uuid4())}).status_code == 409
            assert client.post(path + f'/conversations/{old_id}/activate').status_code == 409
        finally:
            release.set()
        assert frames(pending.result())[-1]['error'] is None


def test_inline_skill_position_survives_conversation_switch(assistant):
    client, path, _ = assistant
    original = client.get(path).json()
    content = [{'type': 'text', 'text': '先保留这段 '}, {'type': 'skill', 'name': 'character-replacement'}, {'type': 'text', 'text': ' 再补充说明'}]
    response = client.put(path + '/draft', json={'conversationId': original['conversationId'],
        'draft': '先保留这段 /character-replacement 再补充说明', 'draftContent': content,
        'skills': ['character-replacement']})
    assert response.status_code == 200
    assert client.post(path + '/conversations', json={'id': str(uuid4())}).status_code == 200
    restored = client.post(path + f"/conversations/{original['conversationId']}/activate").json()
    assert restored['draftContent'] == content
    assert restored['skills'] == ['character-replacement']


def test_image_reference_reaches_runtime_with_media_metadata(assistant):
    from io import BytesIO
    from PIL import Image

    client, path, contexts = assistant
    base = path.removesuffix('/assistant')
    handle = str(uuid4())
    image = BytesIO()
    Image.new('RGB', (13, 7), 'purple').save(image, format='PNG')
    uploaded = client.put(base + '/uploads/' + handle, content=image.getvalue(),
        headers={'X-Asset-Name': 'portrait.png'})
    assert uploaded.status_code == 200, uploaded.text
    imported = client.post(base + '/commands', json={'type': 'asset.import',
        'commandId': str(uuid4()), 'projectId': base.rsplit('/', 1)[-1],
        'payload': {'uploadHandle': handle, 'name': 'portrait.png', 'expectedKind': 'image'}})
    assert imported.status_code == 200, imported.text
    asset_id = imported.json()['changed'][0]['id']
    response = client.post(path + '/turns', json={'id': str(uuid4()), 'runtime': 'default',
        'text': '使用这张人物参考', 'assets': [asset_id]})
    assert response.status_code == 200, response.text
    assert frames(response)[-1]['error'] is None
    message = client.get(path).json()['messages'][0]
    assert message['assets'][0]['type'] == 'image/png'
    prompt = contexts[-1][-1]['content']
    assert asset_id in prompt and 'portrait.png' in prompt
    assert '"width": 13' in prompt and '"height": 7' in prompt
    assert 'not visual observations' in prompt
    references = json.loads(prompt.split('Referenced project assets: ', 1)[1].split('\n', 1)[0])
    from pathlib import Path
    assert Path(references[0]['path']).is_absolute()
    assert Path(references[0]['path']).read_bytes() == image.getvalue()
    conversation_id = client.get(path).json()['conversationId']
    assert frames(send(client, path, conversation_id, '继续使用刚才的参考'))[-1]['error'] is None
    assert contexts[-1][0]['content'].split('\nReferenced project assets: ', 1)[1].split('\n', 1)[0] == json.dumps(references, ensure_ascii=False)


def test_stop_releases_project_after_saving_partial_reply(assistant, monkeypatch, tmp_path):
    client, path, _ = assistant
    started = threading.Event()
    sessions = []
    async def stream(self, run):
        sessions.append(run.session)
        yield {'type': 'delta', 'text': '保留部分回复'}
        started.set()
        await asyncio.Event().wait()
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    turn_id = str(uuid4())
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(client.post, path + '/turns', json={
            'id': turn_id, 'runtime': 'default', 'text': '等待'})
        assert started.wait(5)
        assert client.post(path + f'/turns/{turn_id}/stop').status_code == 200
        assert pending.result(timeout=5).status_code == 200
    saved = client.get(path).json()['messages'][-1]
    assert saved['status'] == 'stopped'
    assert saved['text'] == '保留部分回复'
    store = LocalProjects(tmp_path)
    with store.transaction() as db:
        assert db.execute('SELECT 1 FROM sessions WHERE id=?',
                          (store.agent_session_key(sessions[0]),)).fetchone() is None
    assert client.post(path + '/conversations', json={'id': str(uuid4())}).status_code == 200
    async def finished(self, run):
        yield {'type': 'delta', 'text': '新回复'}
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', finished)
    reply = send(client, path, client.get(path).json()['conversationId'], '继续')
    assert frames(reply)[-1]['conversation']['messages'][-1]['text'] == '新回复'


def test_sse_disconnect_keeps_the_run_and_a_new_stream_resumes_it(assistant, monkeypatch):
    """#81: leaving the project closes the stream but must not stop the Agent."""
    client, path, _ = assistant
    release, attached = threading.Event(), threading.Event()
    source = {'id': 'turn1search0', 'url': 'https://example.test/source', 'title': 'Source'}
    async def stream(self, run):
        yield {'type': 'sources', 'sources': [source]}
        yield {'type': 'delta', 'text': '断线前的回复'}
        await asyncio.to_thread(release.wait, 10)
        yield {'type': 'delta', 'text': '，返回后完成'}
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    follow, calls = agent.RunEvents.follow, []
    async def counted(self, after=0):
        calls.append(self)
        if len(calls) > 1:
            attached.set()
        async for item in follow(self, after):
            yield item
    monkeypatch.setattr(agent.RunEvents, 'follow', counted)
    turn_id = str(uuid4())
    disconnect_turn(client, path, turn_id)

    current = client.get(path).json()
    assert current['activeTurnId'] == turn_id
    assert current['messages'][-1]['status'] == 'streaming'
    assert client.post(path + '/conversations', json={'id': str(uuid4())}).status_code == 409
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(client.get, path + f'/turns/{turn_id}/events')
        try:
            assert attached.wait(5)
        finally:
            release.set()
        events = frames(pending.result(timeout=10))
    assert events[0]['type'] == 'start'
    assert next(event for event in events if event['type'] == 'sources')['sources'] == [source]
    assert [item['text'] for item in events if item['type'] == 'delta'] == ['断线前的回复', '，返回后完成']
    saved = events[-1]['conversation']['messages'][-1]
    assert saved['sources'] == [source]
    assert events[-1]['type'] == 'end' and events[-1]['error'] is None
    assert saved['status'] == 'complete' and saved['text'] == '断线前的回复，返回后完成'
    assert 'activeTurnId' not in client.get(path).json()
    assert client.get(path + f'/turns/{turn_id}/events').status_code == 404
    assert client.post(path + '/conversations', json={'id': str(uuid4())}).status_code == 200


def test_explicit_stop_after_disconnect_still_stops_the_run(assistant, monkeypatch):
    client, path, _ = assistant
    async def stream(self, run):
        yield {'type': 'delta', 'text': '断线前的回复'}
        await asyncio.Event().wait()
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    turn_id = str(uuid4())
    disconnect_turn(client, path, turn_id)
    assert client.get(path).json()['activeTurnId'] == turn_id
    assert client.post(path + f'/turns/{turn_id}/stop').status_code == 200
    current = client.get(path).json()
    assert 'activeTurnId' not in current
    assert current['messages'][-1]['status'] == 'stopped'
    assert current['messages'][-1]['text'] == '断线前的回复'
    assert client.post(path + '/conversations', json={'id': str(uuid4())}).status_code == 200


def disconnect_turn(client, path, turn_id, *, conversation_id=None):
    """Start a turn over raw ASGI and close the stream after its first delta."""
    async def disconnect():
        disconnected = asyncio.Event()
        body = json.dumps({'id': turn_id, 'runtime': 'default', 'text': '断线测试',
                           'conversationId': conversation_id}).encode()
        requested = False
        async def receive():
            nonlocal requested
            if not requested:
                requested = True
                return {'type': 'http.request', 'body': body, 'more_body': False}
            await disconnected.wait()
            return {'type': 'http.disconnect'}
        async def send_event(message):
            if message['type'] == 'http.response.body' and b'"type": "delta"' in message.get('body', b''):
                disconnected.set()
        url = path + '/turns'
        scope = {'type': 'http', 'asgi': {'version': '3.0', 'spec_version': '2.3'},
            'http_version': '1.1', 'scheme': 'http', 'method': 'POST', 'root_path': '',
            'path': url, 'raw_path': url.encode(), 'query_string': b'',
            'headers': [(key.lower().encode(), value.encode()) for key, value in client.headers.items()]
                + [(b'content-type', b'application/json'), (b'content-length', str(len(body)).encode())],
            'server': ('testserver', 80), 'client': ('testclient', 50000)}
        await asyncio.wait_for(client.app(scope, receive, send_event), 5)
        assert disconnected.is_set()
    client.portal.call(disconnect)


@pytest.mark.parametrize('runtime', ['default', 'opencode', 'codex', 'claude', 'jiuwenswarm', 'deepseek'])
@pytest.mark.parametrize('language, text', [('zh-CN', '你好'), ('en-US', 'hello')])
def test_plain_request_reaches_each_runtime_without_delivery_instructions(assistant, runtime, language, text):
    client, path, contexts = assistant
    conversation_id = client.get(path).json()['conversationId']
    response = client.post(path + '/turns', headers={'Accept-Language': language}, json={
        'id': str(uuid4()), 'runtime': runtime, 'conversationId': conversation_id, 'text': text,
    })
    assert frames(response)[-1]['error'] is None
    # Shared behavioral guidance belongs in the system instructions, not in the
    # user's request. A greeting must not acquire an invented delivery task.
    assert contexts[-1] == [{'role': 'user', 'content': text}]
    saved = client.get(path).json()['messages']
    assert saved[0]['text'] == text
    assert saved[-1]['status'] == 'complete'


def test_a_turn_writes_its_timing_beside_its_runtime_state(assistant, monkeypatch, tmp_path):
    client, path, _ = assistant
    async def stream(self, run):
        yield {'type': 'tool', 'id': 'cli:1', 'name': 'opendirector', 'status': 'running',
               'timing': {'spawn': 1.1}}
        yield {'type': 'tool', 'id': 'cli:1', 'name': 'opendirector', 'status': 'complete',
               'timing': {'spawn': 1.1, 'work': 0.2}}
        yield {'type': 'delta', 'text': '已导出。'}
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    conversation = client.get(path).json()['conversationId']
    turn = str(uuid4())
    response = client.post(path + '/turns', json={'id': turn, 'runtime': 'default',
        'conversationId': conversation, 'text': '导出视频'})
    assert response.status_code == 200, response.text
    assert frames(response)[-1]['error'] is None

    ledger = json.loads(next(tmp_path.glob(f'**/agent-runs/timing/{turn}.json')).read_text(encoding='utf-8'))
    assert ledger['summary']['calls'] == 1
    assert ledger['summary']['decomposed'] == 1
    assert ledger['summary']['spawnSeconds'] == 1.1
    assert ledger['calls'][0]['work'] == 0.2

    # Measurement stays out of the turn the user and the next run read back.
    saved = client.get(path).json()['messages'][-1]
    assert 'timing' not in json.dumps(saved['tools'])
    assert json.loads(next(tmp_path.glob('**/agent-runs/conversation.json')).read_text(encoding='utf-8'))['messages'][-1] == saved


@pytest.mark.parametrize('browser_state', ['closed', 'expired', 'edited'])
def test_background_turn_keeps_write_session_and_checks_revisions(assistant, monkeypatch, browser_state):
    client, path, _ = assistant
    root = path.removesuffix('/assistant')
    project_id = root.rsplit('/', 1)[1]
    browser_session = client.headers['X-OpenDirector-Session']
    spec_id = str(uuid4())
    created = client.post(root + '/commands', json={
        'type': 'generationSpec.create', 'projectId': project_id, 'commandId': str(uuid4()),
        'payload': {'spec': {'id': spec_id, 'projectId': project_id, 'kind': 'text', 'purpose': 'draft'}},
    }).json()
    assert created['status'] == 'applied', created
    monkeypatch.setattr(LocalProjects, 'LEASE_SECONDS', 1.5)
    assert client.post(root + '/open').status_code == 200
    release = threading.Event()
    results = {}

    def update_prompt(prompt):
        return {'type': 'generationSpec.setPrompt', 'payload': {'specId': spec_id, 'prompt': prompt},
                'expectedVersions': [{'objectType': 'generation_spec', 'id': spec_id, 'revision': 1}]}

    async def stream(self, run, gateway):
        results['session'] = run.session
        results['store'] = gateway.business.projects.local
        yield {'type': 'delta', 'text': 'Waiting for generation'}
        assert await asyncio.to_thread(release.wait, 10)
        results['prompt'] = (await gateway.call('save', 'execute_command', update_prompt('Agent draft'))).value
        results['asset'] = (await gateway.call('publish', 'execute_command', {
            'type': 'asset.writeText', 'payload': {'name': 'Result.md', 'text': 'Agent result'},
        })).value
        yield {'type': 'delta', 'text': 'Finished'}

    # The fixture normally doubles AgentRuntimes.stream. Restore the shared
    # gateway and double only the adapter's model output for this regression.
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', runtime_stream)
    monkeypatch.setattr(NativeRuntime, 'stream', stream)
    turn_id = str(uuid4())
    disconnect_turn(client, path, turn_id)
    try:
        store = results['store']
        run_session = results['session']
        session_path = '/api/creation/sessions/'
        if browser_state != 'expired':
            assert client.delete(session_path + browser_session).status_code == 200
        # Wait past the original lease, so the test needs server renewal.
        time.sleep(store.LEASE_SECONDS + 0.05)
        assert client.post(path + f'/turns/{turn_id}/stop').status_code == 409
        if browser_state == 'closed':
            rename = {'type': 'project.rename', 'projectId': project_id, 'commandId': str(uuid4()),
                      'payload': {'name': 'Moved project'},
                      'expectedVersions': [{'objectType': 'project', 'id': project_id, 'revision': 1}]}
            assert client.post(root + '/commands', json=rename).status_code == 409
        if browser_state == 'edited':
            other_window = {'X-OpenDirector-Session': str(uuid4())}
            assert client.post(root + '/open', headers=other_window).status_code == 200
            receipt = client.post(root + '/commands', headers=other_window, json={
                **update_prompt('User draft'), 'projectId': project_id, 'commandId': str(uuid4()),
            }).json()
            assert receipt['status'] == 'applied', receipt
    finally:
        release.set()

    response = client.get(path + f'/turns/{turn_id}/events')
    if response.status_code == 200:
        assert frames(response)[-1]['error'] is None
    else:
        assert response.status_code == 404, response.text
    assert client.get(path).json()['messages'][-1]['status'] == 'complete'
    snapshot = client.get(root).json()
    spec = next(spec for spec in snapshot['generationSpecs'] if spec['id'] == spec_id)
    assert results['asset'].get('status') == 'applied', results['asset']
    assert any(asset['name'] == 'Result.md' for asset in snapshot['assets'])
    assert run_session != browser_session
    if browser_state == 'edited':
        assert results['prompt']['status'] == 'rejected'
        assert results['prompt']['issues'][0]['code'] == 'revision_conflict'
        assert spec['prompt'] == 'User draft'
    else:
        assert results['prompt']['status'] == 'applied'
        assert spec['prompt'] == 'Agent draft'
    with store.transaction() as db:
        assert db.execute('SELECT 1 FROM sessions WHERE id=?',
                          (store.agent_session_key(run_session),)).fetchone() is None


# --- #502: a failed final write must still end the stream with an accurate result -------------------------------

class FinishProbe:
    """Records what the producer queued and which writes the turn attempted."""

    def __init__(self):
        self.ends = []        # `end` frames the producer put into the event queue (not what a client received)
        self.begins = 0
        self.finishes = 0
        self.runs = 0
        self.sessions = []    # agent sessions opened for a turn, in order


@pytest.fixture
def finish_probe(assistant, monkeypatch):
    probe = FinishProbe()
    put = agent.RunEvents.put
    def recording_put(self, event):
        if event['type'] == 'end':
            probe.ends.append(event)
        return put(self, event)
    monkeypatch.setattr(agent.RunEvents, 'put', recording_put)
    update = agent.Conversations.update
    def counting_update(self, *args, **kwargs):
        probe.begins += kwargs.get('begin') is not None
        if kwargs.get('finish') is not None:
            probe.finishes += 1
            if probe.finish_failure is not None:
                raise probe.finish_failure
        return update(self, *args, **kwargs)
    probe.finish_failure = None
    monkeypatch.setattr(agent.Conversations, 'update', counting_update)
    start = LocalProjects.start_agent_session
    def recording_start(self, db, project_id, path, session):
        probe.sessions.append(session)
        return start(self, db, project_id, path, session)
    monkeypatch.setattr(LocalProjects, 'start_agent_session', recording_start)
    return probe


def fail_finish_write(monkeypatch):
    """OSError from the real durable write of the final reply; the begin write goes through."""
    durable = agent.durable_json
    def fail(file, value, *args, **kwargs):
        if value['messages'][-1]['status'] != 'streaming':
            raise OSError(28, 'No space left on device')
        return durable(file, value, *args, **kwargs)
    monkeypatch.setattr(agent, 'durable_json', fail)


def run_turn(client, path, text='写入', timeout=10):
    """POST a turn; a stream that never ends fails the test instead of hanging it."""
    with ThreadPoolExecutor() as pool:
        return pool.submit(send, client, path, client.get(path).json()['conversationId'], text).result(timeout)


def streaming_stream(probe):
    async def stream(self, run):
        probe.runs += 1
        yield {'type': 'delta', 'text': '已输出的部分回复'}
    return stream


def assert_one_failed_end(events, probe, *needles):
    ends = [event for event in events if event['type'] == 'end']
    assert len(ends) == 1 and events[-1] is ends[0], [event['type'] for event in events]
    assert len(probe.ends) == 1
    assert ends[0]['error'], ends[0]
    for needle in needles:
        assert needle in ends[0]['error'], ends[0]['error']
    saved = (ends[0]['conversation'] or {'messages': []})['messages']
    assert not saved or saved[-1]['status'] != 'complete', 'an unsaved reply must not be reported as complete'
    assert probe.finishes == 1, 'the final write is not retried'
    return ends[0]


def assert_project_released(client, path, tmp_path, probe):
    """The turn's own write lease is gone and the project accepts no stale active turn."""
    assert 'activeTurnId' not in client.get(path).json()
    store = LocalProjects(tmp_path)
    with store.transaction() as db:
        row = db.execute('SELECT 1 FROM sessions WHERE id=?', (store.agent_session_key(probe.sessions[0]),)).fetchone()
    assert row is None, 'the turn left its project write lease behind'


def test_finish_success_ends_once_with_the_saved_reply(finish_probe, assistant, monkeypatch, tmp_path):
    client, path, _ = assistant
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', streaming_stream(finish_probe))
    events = frames(run_turn(client, path))
    assert [event['type'] for event in events] == ['start', 'delta', 'end']
    assert events[-1]['error'] is None and events[-1]['conversation']['messages'][-1]['status'] == 'complete'
    assert (finish_probe.begins, finish_probe.finishes, finish_probe.runs, len(finish_probe.ends)) == (1, 1, 1, 1)
    assert_project_released(client, path, tmp_path, finish_probe)


def test_finish_oserror_ends_with_an_error_and_keeps_the_partial_text(finish_probe, assistant, monkeypatch, tmp_path):
    client, path, _ = assistant
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', streaming_stream(finish_probe))
    fail_finish_write(monkeypatch)
    events = frames(run_turn(client, path))
    assert_one_failed_end(events, finish_probe)
    assert [event['text'] for event in events if event['type'] == 'delta'] == ['已输出的部分回复']
    assert finish_probe.runs == 1
    assert_project_released(client, path, tmp_path, finish_probe)
    # The unsaved reply stays 'streaming' on disk; it was never reported as complete.
    assert client.get(path).json()['messages'][-1]['status'] == 'streaming'


@pytest.mark.parametrize('failure', [
    agent.ProjectError('该项目正在其他窗口中打开，请先关闭后再试。', 409, code='project_open_elsewhere'),
    __import__('sqlite3').OperationalError('database is locked'),
    __import__('filelock').Timeout('catalog.lock'),
], ids=['project-authorization', 'sqlite-lock', 'catalog-lock'])
def test_finish_lock_or_authorization_failure_ends_with_an_error(finish_probe, assistant, monkeypatch, tmp_path, failure):
    client, path, _ = assistant
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', streaming_stream(finish_probe))
    finish_probe.finish_failure = failure
    events = frames(run_turn(client, path))
    assert_one_failed_end(events, finish_probe)
    assert_project_released(client, path, tmp_path, finish_probe)


def test_runtime_error_followed_by_finish_failure_reports_both(finish_probe, assistant, monkeypatch, tmp_path, caplog):
    client, path, _ = assistant
    async def broken(self, run):
        finish_probe.runs += 1
        yield {'type': 'delta', 'text': '部分'}
        raise agent.ProjectError('模型额度已用尽', 429)
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', broken)
    finish_probe.finish_failure = OSError(28, 'No space left on device')
    events = frames(run_turn(client, path))
    assert_one_failed_end(events, finish_probe, '模型额度已用尽')
    assert events[-1]['error'].count('\n') or len(events[-1]['error']) > len('模型额度已用尽'), 'the save failure is reported too'
    logged = caplog.text
    assert 'agent.turn.failed' in logged and 'agent.turn.unfinished' in logged and 'No space left' in logged
    assert_project_released(client, path, tmp_path, finish_probe)


@pytest.mark.parametrize('broken', ['write', 'release'])
def test_ledger_or_lease_release_failure_does_not_block_the_end(finish_probe, assistant, monkeypatch, tmp_path, broken):
    client, path, _ = assistant
    async def stream(self, run):
        finish_probe.runs += 1
        yield {'type': 'tool', 'id': 'a', 'name': 'x', 'status': 'complete', 'timing': {'spawn': 1.0}}
        yield {'type': 'delta', 'text': '完成'}
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    released = []
    real_release = LocalProjects.release_agent_session
    if broken == 'write':
        def explode(*args, **kwargs):
            raise RuntimeError('ledger exploded')   # not an OSError, so timing.write does not absorb it
        monkeypatch.setattr(agent.agent_timing, 'write', explode)
    else:
        def explode(self, session):
            released.append(session)
            raise RuntimeError('release exploded')
        monkeypatch.setattr(LocalProjects, 'release_agent_session', explode)
    events = frames(run_turn(client, path))
    assert events[-1]['type'] == 'end' and events[-1]['error'] is None
    assert events[-1]['conversation']['messages'][-1]['status'] == 'complete'
    assert len(finish_probe.ends) == 1 and finish_probe.finishes == 1
    assert 'activeTurnId' not in client.get(path).json()
    if broken == 'write':
        # The ledger failure must not cost the project its write lease.
        monkeypatch.setattr(agent.agent_timing, 'write', lambda *a: None)
        assert_project_released(client, path, tmp_path, finish_probe)


def test_disconnected_client_does_not_stop_the_run_and_a_later_stream_sees_the_failure(
        finish_probe, assistant, monkeypatch, tmp_path):
    client, path, _ = assistant
    release = threading.Event()
    async def stream(self, run):
        finish_probe.runs += 1
        yield {'type': 'delta', 'text': '断线前'}
        await asyncio.to_thread(release.wait, 10)
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    finish_probe.finish_failure = OSError(28, 'No space left on device')
    turn_id = str(uuid4())
    disconnect_turn(client, path, turn_id)
    assert client.get(path).json()['activeTurnId'] == turn_id
    assert finish_probe.ends == [] and finish_probe.finishes == 0   # nothing was delivered to the closed stream
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(client.get, path + f'/turns/{turn_id}/events')
        time.sleep(0.2)
        release.set()
        events = frames(pending.result(timeout=10))
    # The producer queued exactly one end and a re-attached viewer received it; a viewer that
    # never re-attaches would receive nothing (the queue is not a delivery guarantee).
    assert_one_failed_end(events, finish_probe)
    assert finish_probe.runs == 1
    assert_project_released(client, path, tmp_path, finish_probe)


def test_stop_during_the_run_then_a_failed_final_write_ends_once(finish_probe, assistant, monkeypatch, tmp_path):
    client, path, _ = assistant
    started = threading.Event()
    async def stream(self, run):
        finish_probe.runs += 1
        yield {'type': 'delta', 'text': '被停止前'}
        started.set()
        await asyncio.Event().wait()
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    finish_probe.finish_failure = OSError(28, 'No space left on device')
    turn_id = str(uuid4())
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(client.post, path + '/turns', json={'id': turn_id, 'runtime': 'default', 'text': '停止'})
        assert started.wait(5)
        assert client.post(path + f'/turns/{turn_id}/stop').status_code == 200
        events = frames(pending.result(timeout=10))
    assert_one_failed_end(events, finish_probe)
    assert_project_released(client, path, tmp_path, finish_probe)


@pytest.fixture
def cancel_landed(monkeypatch):
    """Wait until a chain task is cancelling, so a test never stops 'late' by guessing."""
    chains = []
    class RecordedChain(agent.Chain):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            chains.append(self)
    monkeypatch.setattr(agent, 'Chain', RecordedChain)
    def wait(timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if any(chain.task is not None and chain.task.cancelling() for chain in chains):
                return True
            time.sleep(0.005)
        return False
    return wait


@pytest.mark.parametrize('write_fails', [True, False], ids=['write-fails', 'write-succeeds'])
def test_stop_during_the_final_write_waits_for_its_outcome(
        finish_probe, assistant, cancel_landed, monkeypatch, tmp_path, write_fails):
    client, path, _ = assistant
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', streaming_stream(finish_probe))
    writing, proceed = threading.Event(), threading.Event()
    update = agent.Conversations.update
    def blocking_update(self, *args, **kwargs):
        if kwargs.get('finish') is not None:
            writing.set()
            assert proceed.wait(10)
            if write_fails:
                finish_probe.finishes += 1
                raise OSError(28, 'No space left on device')
        return update(self, *args, **kwargs)
    monkeypatch.setattr(agent.Conversations, 'update', blocking_update)
    turn_id = str(uuid4())
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(client.post, path + '/turns', json={'id': turn_id, 'runtime': 'default', 'text': '停止'})
        assert writing.wait(5)
        stopping = pool.submit(client.post, path + f'/turns/{turn_id}/stop')
        assert cancel_landed()   # the cancel lands while the write is still in flight
        proceed.set()
        assert stopping.result(timeout=10).status_code == 200
        events = frames(pending.result(timeout=10))
    ends = [event for event in events if event['type'] == 'end']
    assert len(ends) == 1 and events[-1] is ends[0] and len(finish_probe.ends) == 1
    if write_fails:
        assert '回复未能保存' in ends[0]['error'] and ends[0]['conversation'] is None, ends[0]
        assert client.get(path).json()['messages'][-1]['status'] == 'streaming'
    else:
        assert ends[0]['error'] is None and ends[0]['conversation']['messages'][-1]['status'] != 'streaming', ends[0]
        assert client.get(path).json()['messages'][-1]['status'] != 'streaming'
    assert finish_probe.finishes == 1, "the final write is not retried"
    assert_project_released(client, path, tmp_path, finish_probe)


def test_stop_during_a_successful_final_write_keeps_the_runtime_error(
        finish_probe, assistant, cancel_landed, monkeypatch, tmp_path):
    client, path, _ = assistant
    async def stream(self, run):
        finish_probe.runs += 1
        yield {'type': 'delta', 'text': '已输出的部分回复'}
        raise agent.ProjectError('模型额度已用尽', 429)
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    writing, proceed = threading.Event(), threading.Event()
    update = agent.Conversations.update
    def blocking_update(self, *args, **kwargs):
        if kwargs.get('finish') is not None:
            writing.set()
            assert proceed.wait(10)
        return update(self, *args, **kwargs)
    monkeypatch.setattr(agent.Conversations, 'update', blocking_update)
    turn_id = str(uuid4())
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(client.post, path + '/turns', json={'id': turn_id, 'runtime': 'default', 'text': '停止'})
        assert writing.wait(5)
        stopping = pool.submit(client.post, path + f'/turns/{turn_id}/stop')
        assert cancel_landed()
        proceed.set()
        assert stopping.result(timeout=10).status_code == 200
        events = frames(pending.result(timeout=10))
    ends = [event for event in events if event['type'] == 'end']
    assert len(ends) == 1 and events[-1] is ends[0] and len(finish_probe.ends) == 1
    assert '模型额度已用尽' in ends[0]['error'], ends[0]
    assert ends[0]['conversation']['messages'][-1]['status'] != 'streaming'
    assert_project_released(client, path, tmp_path, finish_probe)


def test_stop_during_the_timing_write_still_releases_the_lease(
        finish_probe, assistant, cancel_landed, monkeypatch, tmp_path):
    client, path, _ = assistant
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', streaming_stream(finish_probe))
    timing, proceed = threading.Event(), threading.Event()
    def blocking_write(*args):
        timing.set()
        proceed.wait(10)
    monkeypatch.setattr(agent.agent_timing, 'write', blocking_write)
    turn_id = str(uuid4())
    try:
        with ThreadPoolExecutor() as pool:
            pending = pool.submit(client.post, path + '/turns', json={'id': turn_id, 'runtime': 'default', 'text': '停止'})
            assert timing.wait(5)
            stopping = pool.submit(client.post, path + f'/turns/{turn_id}/stop')
            assert cancel_landed()
            assert stopping.result(timeout=10).status_code == 200
            events = frames(pending.result(timeout=10))
            # The ledger is still blocked: the lease must not wait for it.
            assert_project_released(client, path, tmp_path, finish_probe)
    finally:
        proceed.set()
    ends = [event for event in events if event['type'] == 'end']
    assert len(ends) == 1 and events[-1] is ends[0] and len(finish_probe.ends) == 1


def test_failed_final_write_does_not_start_a_queued_message(finish_probe, assistant, monkeypatch, tmp_path):
    client, path, _ = assistant
    started, release = threading.Event(), threading.Event()
    async def stream(self, run):
        finish_probe.runs += 1
        yield {'type': 'delta', 'text': '第一轮'}
        started.set()
        await asyncio.to_thread(release.wait, 10)
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    finish_probe.finish_failure = OSError(28, 'No space left on device')
    conversation = client.get(path).json()['conversationId']
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(send, client, path, conversation, '第一条')
        assert started.wait(5)
        queued = client.post(path + '/messages', json={'id': str(uuid4()), 'runtime': 'default',
                                                       'conversationId': conversation, 'text': '第二条'})
        assert queued.status_code == 202, queued.text
        release.set()
        events = frames(pending.result(timeout=10))
    assert finish_probe.runs == 1, 'the queued message must not run behind a reply that was not saved'
    assert events[-1]['type'] == 'end' and events[-1]['error']
    assert_project_released(client, path, tmp_path, finish_probe)


def test_english_client_gets_both_the_run_error_and_the_unsaved_notice(finish_probe, assistant, monkeypatch, tmp_path):
    client, path, _ = assistant
    async def broken(self, run):
        yield {'type': 'delta', 'text': 'partial'}
        raise agent.ProjectError('Model quota exhausted', 429)
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', broken)
    finish_probe.finish_failure = OSError(28, 'No space left on device')
    response = client.post(path + '/turns', headers={'Accept-Language': 'en-US'}, json={
        'id': str(uuid4()), 'runtime': 'default', 'text': 'go', 'conversationId': client.get(path).json()['conversationId']})
    end = assert_one_failed_end(frames(response), finish_probe)
    run_error, unsaved = end['error'].split('\n')
    assert unsaved == 'The reply could not be saved. Check the backend log.' and run_error != unsaved


def previous_fold(events):
    """How a turn folded tool events before they were indexed by call ID."""
    activities, text = [], ''
    for event in events:
        if event['type'] == 'delta':
            text += event['text']
        if event['type'] != 'tool':
            continue
        previous = next((item for item in activities if item['id'] == event['id']), None)
        activity = {**{key: value for key, value in event.items() if key not in {'type', 'timing'}},
                    'textOffset': previous['textOffset'] if previous else len(text)}
        if previous is None:
            activities.append(activity)
        else:
            activities[activities.index(previous)] = activity
    return activities


@pytest.mark.parametrize('calls', [3, 2500])
def test_tool_records_keep_order_status_and_first_offset_across_many_events(assistant, monkeypatch, calls):
    client, path, _ = assistant
    events = [{'type': 'delta', 'text': 'Start. '}]
    for index in range(calls):
        identity = f'cli:{index}'
        events.append({'type': 'tool', 'id': identity, 'name': 'opendirector job wait', 'status': 'running',
                       'timing': {'spawn': 0.1}})
        if index % 2:
            events.append({'type': 'delta', 'text': f'{index} '})
        if index >= 1:
            events.append({'type': 'tool', 'id': f'cli:{index - 1}', 'name': 'opendirector job wait',
                           'status': 'failed' if index % 7 == 0 else 'complete', 'result': str(index)})
    events.append({'type': 'tool', 'id': f'cli:{calls - 1}', 'name': 'opendirector job wait', 'status': 'complete'})
    events.append({'type': 'tool', 'id': 'cli:0', 'name': 'opendirector job wait', 'status': 'complete', 'result': 'again'})

    async def stream(self, run):
        for event in events:
            yield event
    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    cid = client.get(path).json()['conversationId']
    saved = frames(send(client, path, cid, 'Wait'))[-1]['conversation']['messages'][-1]
    assert saved['tools'] == previous_fold(events)
    assert [item['id'] for item in saved['tools']] == [f'cli:{index}' for index in range(calls)]
    assert all('timing' not in item for item in saved['tools'])


def test_wait_outcome_streams_over_sse_and_persists_across_conversation_reload(assistant, monkeypatch):
    client, path, _ = assistant
    unsettled = {'kind': 'job.status', 'settled': False, 'statuses': {'running': 2}}
    settled = {'kind': 'job.status', 'settled': True, 'statuses': {'succeeded': 2}}
    events = [
        {'type': 'tool', 'id': 'cli:1', 'name': 'opendirector job wait', 'status': 'running',
         'arguments': {'type': 'job.status', 'waitSeconds': 60}},
        {'type': 'tool', 'id': 'cli:1', 'name': 'opendirector job wait', 'status': 'complete',
         'arguments': {'type': 'job.status', 'waitSeconds': 60}, 'waitOutcome': unsettled},
        {'type': 'tool', 'id': 'cli:2', 'name': 'opendirector job wait', 'status': 'complete',
         'arguments': {'type': 'job.status', 'waitSeconds': 60}, 'waitOutcome': settled},
        {'type': 'delta', 'text': 'Done.'},
    ]

    async def stream(self, run):
        for event in events:
            yield event

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    cid = client.get(path).json()['conversationId']
    streamed = frames(send(client, path, cid, 'Check jobs'))
    tool_frames = [frame for frame in streamed if frame.get('type') == 'tool' and frame.get('waitOutcome')]
    assert [frame['waitOutcome'] for frame in tool_frames] == [unsettled, settled]

    reloaded = client.get(path).json()['messages'][-1]
    assert [tool['status'] for tool in reloaded['tools']] == ['complete', 'complete']
    assert [tool.get('waitOutcome') for tool in reloaded['tools']] == [unsettled, settled]
