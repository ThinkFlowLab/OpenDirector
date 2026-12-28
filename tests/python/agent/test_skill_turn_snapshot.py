"""Selected skills are frozen per accepted turn and survive source mutations."""
import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
from io import BytesIO
import json
from pathlib import Path
import shutil
import sys
import threading
import time
import tracemalloc
from uuid import uuid4
import zipfile

from fastapi.testclient import TestClient
from process_helpers import python_cli
import pytest

from opendirector import installation
from opendirector.agent import native, skill_snapshot, skills as skills_module
from opendirector.agent.skill_resources import present
from opendirector.agent.skill_snapshot import (
    _fingerprint,
    load_skill_snapshot,
    prepare_skills,
    write_skill_snapshot,
)
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.wiring import configure_runtime
from opendirector_api import agent
from opendirector_api.main import create_app
from opendirector_api.localization import localized_error_for_language
from project_paths import project_dir

pytestmark = pytest.mark.cpu


def frames(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]


def skill_doc(name, description, body):
    return f'---\nname: {name}\ndescription: {description}\n---\n\n{body}'


def skill_zip(name, description, body, resource='v1 resource\n'):
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('SKILL.md', skill_doc(name, description, body))
        archive.writestr('references/guide.md', resource)
    return buffer.getvalue()


def import_zip(client, name, version, *, skill_id=None, expected_version=None,
               description=None, body=None):
    payload = {
        'content': base64.b64encode(skill_zip(
            name,
            description or f'Version {version}',
            body or f'Body {version}\n',
        )).decode('ascii'),
        'encoding': 'base64', 'format': 'zip', 'operationId': str(uuid4()),
    }
    if skill_id is not None:
        payload['skillId'] = skill_id
        payload['expectedVersion'] = expected_version
    response = client.post('/api/library/skills/import', json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def snapshot_entry(name='frozen', source='user'):
    document = skill_doc(name, 'Frozen skill', 'Frozen body\n')
    data = b'reference data\n'
    document_bytes = document.encode('utf-8')
    fingerprint = _fingerprint(document_bytes, [('references/guide.md', data)])
    return {
        'name': name, 'description': 'Frozen skill', 'source': source, 'layer': source,
        'skillId': str(uuid4()), 'version': 1, 'documentFingerprint': fingerprint,
        'document': document,
        'resources': [{'path': 'references/guide.md', 'digest': hashlib.sha256(data).hexdigest(),
                       'size': len(data), 'data': data}],
    }


def make_environment(tmp_path, monkeypatch):
    configure_runtime()
    builtin = tmp_path / 'builtin'
    builtin.mkdir()
    monkeypatch.setattr(installation, 'builtin_skills', lambda: builtin)
    config = {'id': str(uuid4()), 'modelId': 'test-model', 'kind': 'agent', 'url': 'http://models.test/v1',
              'connectionType': 'api', 'protocol': 'openai', 'authMode': 'none', 'apiKey': ''}
    monkeypatch.setattr(ModelConfigs, 'resolve', lambda *args, **kwargs: dict(config))
    monkeypatch.setattr(ModelConfigs, 'list', lambda self: [dict(config)])
    monkeypatch.setattr(agent, 'runtime_available', lambda _: True)
    local = LocalProjects(tmp_path)
    client = TestClient(create_app(local), headers={
        'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': str(uuid4())})
    project_id = str(uuid4())
    root = f'/api/creation/projects/{project_id}'
    assert client.post(root + '/commands', json={
        'type': 'project.create', 'projectId': project_id, 'commandId': str(uuid4()),
        'payload': {'name': 'Snapshot'}}).status_code == 200
    assert client.post(root + '/open').status_code == 200
    return client, root + '/assistant', local, project_id


def wait_until(condition, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


def test_snapshot_roundtrip_materializes_inline_skills_and_rejects_tampering(tmp_path):
    entry = snapshot_entry()
    ref = write_skill_snapshot(tmp_path, [entry])
    assert ref['skills'][0]['name'] == 'frozen'
    assert set(ref['skills'][0]) == {
        'name', 'description', 'source', 'layer', 'skillId', 'version', 'documentFingerprint',
        'contractDigest', 'scriptTrust', 'scriptApproval', 'scriptProjectId', 'scripts'}
    loaded = load_skill_snapshot(tmp_path, ref)
    assert len(loaded) == 1
    assert loaded[0]['document'] == entry['document']
    assert loaded[0]['resources'][0]['data'] == b'reference data\n'

    work = tmp_path / 'work'
    roots = prepare_skills(work, loaded)
    assert [root.name for root in roots] == ['frozen']
    assert (work / '.agents/skills/frozen/SKILL.md').read_text(encoding='utf-8') == entry['document']
    assert (work / '.agents/skills/frozen/references/guide.md').read_bytes() == b'reference data\n'

    assert present(loaded) == {
        'skills': [{'name': 'frozen', 'description': 'Frozen skill', 'source': 'user'}]}
    manifest = present(loaded, 'frozen')
    assert manifest['instructions'] == entry['document']
    assert manifest['resources'] == ['references/guide.md']
    assert present(loaded, 'frozen', 'references/guide.md')['content'] == 'reference data\n'
    assert present(loaded, 'frozen', 'references/guide.md')['digest'] == (
        'sha256:0ac48301ebc6f66adcbeb6c1d6acb843842c11580175c330d3693395cb23d53a')

    snapshot_path = next((tmp_path / 'agent-runs/skill-snapshots').glob('*.json'))
    stored = json.loads(snapshot_path.read_text(encoding='utf-8'))
    stored['skills'][0]['description'] = 'tampered'
    snapshot_path.write_text(json.dumps(stored), encoding='utf-8')
    with pytest.raises(ProjectError) as caught:
        load_skill_snapshot(tmp_path, ref)
    assert (caught.value.status, caught.value.code) == (409, 'skill_snapshot_unavailable')


def test_turn_uses_frozen_v1_snapshot_when_skill_is_updated_during_run(tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    created = import_zip(client, 'evolving', 1)
    skill_id = created['skillId']
    started, release = threading.Event(), threading.Event()
    runs, reads = [], []
    discovery_calls = []
    discover = agent.skills

    async def counted_discovery(*args, **kwargs):
        discovery_calls.append(1)
        return await discover(*args, **kwargs)

    monkeypatch.setattr(agent, 'skills', counted_discovery)

    async def stream(self, run):
        runs.append({
            'skills': [{**item, 'resources': [
                {**resource, 'data': bytes(resource['data'])} for resource in item.get('resources', [])]}
                for item in run.skills],
            'selected': list(run.selected_skills), 'messages': list(run.messages),
        })
        from opendirector.agent.gateway import ToolGateway
        gateway = ToolGateway(self.business, run)
        try:
            manifest = await gateway.call('manifest-read', 'skill_content', {'name': 'evolving'})
            resource = await gateway.call('resource-read', 'skill_content', {
                'name': 'evolving', 'path': 'references/guide.md'})
        finally:
            await gateway.close()
        reads.append((manifest.value, resource.value, list(run.skill_reads)))
        started.set()
        yield {'type': 'delta', 'text': 'running'}
        await asyncio.to_thread(release.wait, 10)
        yield {'type': 'delta', 'text': ' done'}

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    turn_id = str(uuid4())
    with ThreadPoolExecutor() as pool:
        running = pool.submit(client.post, path + '/turns', json={
            'id': turn_id, 'runtime': 'default', 'text': 'Use the skill', 'skills': ['evolving']})
        assert started.wait(5), 'turn did not reach the harness'
        assert len(discovery_calls) == 1
        updated = import_zip(client, 'evolving', 2, skill_id=skill_id, expected_version=1)
        assert updated['version'] == 2
        assert client.get(path + '/skills', params={'name': 'evolving'}).json()['instructions'].endswith('Body 2\n')
        release.set()
        response = running.result(timeout=10)
    assert response.status_code == 200, response.text
    ending = [event for event in frames(response) if event['type'] == 'end']
    assert ending and ending[-1]['error'] is None, ending

    frozen = runs[0]['skills'][0]
    assert runs[0]['selected'] == ['evolving']
    assert frozen['version'] == 1 and frozen['description'] == 'Version 1'
    assert frozen['document'].endswith('Body 1\n')
    assert bytes(frozen['resources'][0]['data']) == b'v1 resource\n'
    manifest, resource, recorded = reads[0]
    assert manifest['instructions'].endswith('Body 1\n')
    assert manifest['resources'] == ['references/guide.md']
    assert resource['content'] == 'v1 resource\n'
    assert resource['digest'] == 'sha256:406b43d4ba2212b403214f57084323c076360b37beaf74b089d15550235f1120'
    assert [item['kind'] for item in recorded] == ['manifest', 'resource']
    assert recorded[0]['digest'] == manifest['digest']
    assert recorded[1]['digest'] == resource['digest']
    assert all(item['documentFingerprint'] == frozen['documentFingerprint'] for item in recorded)

    audit = client.get(path + f'/turns/{turn_id}/audit').json()
    assert audit['skills']['selected'] == ['evolving']
    assert audit['skills']['snapshotDigest'].startswith('sha256:')
    assert audit['skills']['resolved'][0]['version'] == 1
    assert audit['skills']['resolved'][0]['documentFingerprint'] == frozen['documentFingerprint']
    assert [item['kind'] for item in audit['skills']['reads']] == ['manifest', 'resource']
    assert audit['skills']['reads'][0]['digest'] == manifest['digest']
    assert audit['skills']['reads'][1]['digest'] == resource['digest']
    assert 'Frozen body' not in json.dumps(audit) and 'v1 resource' not in json.dumps(audit)

    second_started, second_release = threading.Event(), threading.Event()
    second_runs = []

    async def second_stream(self, run):
        second_runs.append([
            {**item, 'resources': [{**resource, 'data': bytes(resource['data'])}
                                   for resource in item.get('resources', [])]}
            for item in run.skills])
        second_started.set()
        yield {'type': 'delta', 'text': 'second'}
        await asyncio.to_thread(second_release.wait, 10)

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', second_stream)
    before_second = len(discovery_calls)
    with ThreadPoolExecutor() as pool:
        second = pool.submit(client.post, path + '/turns', json={
            'id': str(uuid4()), 'runtime': 'default', 'text': 'Use it again', 'skills': ['evolving']})
        assert second_started.wait(5)
        second_release.set()
        assert second.result(timeout=10).status_code == 200
    assert len(discovery_calls) == before_second + 1
    assert second_runs[0][0]['version'] == 2
    assert second_runs[0][0]['document'].endswith('Body 2\n')
    assert bytes(second_runs[0][0]['resources'][0]['data']) == b'v1 resource\n'

    latest = client.get(path + '/skills', params={'name': 'evolving'}).json()
    assert latest['instructions'].endswith('Body 2\n')
    fetched = client.get(path + '/skills', params={'name': 'evolving', 'path': 'references/guide.md'})
    assert fetched.status_code == 200
    client.close()



def test_turn_audit_exposes_skill_downgrade_and_read_telemetry(tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    import_zip(client, 'plain', 1)
    reads = []

    async def stream(self, run):
        run.skill_reads.append({
            'kind': 'manifest', 'name': 'plain', 'digest': 'sha256:' + 'e' * 64,
            'documentFingerprint': run.skills[0]['documentFingerprint'],
        })
        run.skill_downgrades.append({
            'skill': 'plain', 'stage': 'stage-a', 'reason': 'stage_not_materialized',
        })
        run.skill_read_telemetry = 'unavailable'
        reads.append(list(run.skill_reads))
        yield {'type': 'delta', 'text': 'ok'}

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    turn_id = str(uuid4())
    response = client.post(path + '/turns', json={
        'id': turn_id, 'runtime': 'default', 'text': 'Use the skill', 'skills': ['plain']})
    assert response.status_code == 200, response.text
    audit = client.get(path + f'/turns/{turn_id}/audit').json()
    assert audit['skills']['readTelemetry'] == 'unavailable'
    assert audit['skills']['downgrade'] == [{
        'stage': 'stage-a', 'skill': 'plain', 'reason': 'stage_not_materialized',
    }]
    assert audit['skills']['reads'][0]['kind'] == 'manifest'
    assert audit['skills']['reads'][0]['digest'] == 'sha256:' + 'e' * 64
    client.close()

def test_deleted_skill_does_not_affect_running_turn_and_rejects_next_selection(tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    created = import_zip(client, 'vanishing', 1)
    skill_id = created['skillId']
    started, release = threading.Event(), threading.Event()
    runs = []

    async def stream(self, run):
        runs.append([{
            'version': item['version'], 'document': item['document'],
            'fingerprint': item['documentFingerprint'],
            'resources': [{**resource, 'data': bytes(resource['data'])} for resource in item.get('resources', [])],
        } for item in run.skills])
        started.set()
        yield {'type': 'delta', 'text': 'frozen'}
        await asyncio.to_thread(release.wait, 10)

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    with ThreadPoolExecutor() as pool:
        running = pool.submit(client.post, path + '/turns', json={
            'id': str(uuid4()), 'runtime': 'default', 'text': 'Use before delete', 'skills': ['vanishing']})
        assert started.wait(5)
        deleted = client.request('DELETE', f'/api/library/skills/{skill_id}', json={
            'operationId': str(uuid4()), 'expectedVersion': 1})
        assert deleted.status_code == 200, deleted.text
        assert deleted.json()['state'] == 'deleted'
        release.set()
        response = running.result(timeout=10)
    assert response.status_code == 200, response.text
    assert [event['error'] for event in frames(response) if event['type'] == 'end'][0] is None
    assert runs[0][0]['version'] == 1
    assert runs[0][0]['document'].endswith('Body 1\n')
    assert bytes(runs[0][0]['resources'][0]['data']) == b'v1 resource\n'

    rejected = client.post(path + '/turns', json={
        'id': str(uuid4()), 'runtime': 'default', 'text': 'Use after delete', 'skills': ['vanishing']},
        headers={'Accept-Language': 'en-US'})
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()['code'] == 'skill_stale'
    assert rejected.json()['detail'] == (
        'The selected skill is no longer available. Choose it again and resend.')
    assert localized_error_for_language('en-US', chinese='技能已失效，请重新选择。', status=409,
                                        code='skill_stale') == rejected.json()['detail']
    assert localized_error_for_language('zh-CN', chinese='技能已失效，请重新选择。', status=409,
                                        code='skill_stale') == '技能已失效，请重新选择。'
    client.close()


def test_queued_turn_binds_current_version_while_active_turn_keeps_v1(tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    created = import_zip(client, 'queued-skill', 1)
    skill_id = created['skillId']
    first_started, first_release = threading.Event(), threading.Event()
    seen = []

    async def stream(self, run):
        item = run.skills[0]
        seen.append((item['version'], item['document']))
        if len(seen) == 1:
            first_started.set()
            yield {'type': 'delta', 'text': 'first'}
            await asyncio.to_thread(first_release.wait, 10)
        else:
            yield {'type': 'delta', 'text': 'second'}

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    first = str(uuid4())
    second = str(uuid4())
    with ThreadPoolExecutor() as pool:
        running = pool.submit(client.post, path + '/turns', json={
            'id': first, 'runtime': 'default', 'text': 'first', 'skills': ['queued-skill']})
        assert first_started.wait(5)
        updated = import_zip(client, 'queued-skill', 2, skill_id=skill_id, expected_version=1)
        assert updated['version'] == 2
        queued = client.post(path + '/messages', json={
            'id': second, 'runtime': 'default', 'text': 'second', 'skills': ['queued-skill']})
        assert queued.status_code == 202, queued.text
        assert queued.json()['queued']['status'] == 'queued'
        first_release.set()
        events = frames(running.result(timeout=10))
    assert [event['turnId'] for event in events if event['type'] == 'end'] == [first, second]
    assert all(event['error'] is None for event in events if event['type'] == 'end')
    assert seen[0][0] == 1 and seen[0][1].endswith('Body 1\n')
    assert seen[1][0] == 2 and seen[1][1].endswith('Body 2\n')
    messages = client.get(path).json()['messages']
    user = next(item for item in messages if item['role'] == 'user' and item['id'] == second)
    assert user['skillSnapshot']['skills'][0]['version'] == 2
    client.close()


def test_queued_turn_missing_snapshot_surfaces_error_and_keeps_later_queue(tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    import_zip(client, 'skill-a', 1)
    first_started, first_release = threading.Event(), threading.Event()
    calls = []

    async def stream(self, run):
        content = str(run.messages[-1].get('content', ''))
        calls.append(content)
        if content == 'first':
            first_started.set()
            yield {'type': 'delta', 'text': 'first'}
            await asyncio.to_thread(first_release.wait, 10)
            yield {'type': 'delta', 'text': ' done'}
        else:
            yield {'type': 'delta', 'text': f'reply {content}'}

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    first, second, third, trigger = (str(uuid4()) for _ in range(4))
    with ThreadPoolExecutor() as pool:
        running = pool.submit(client.post, path + '/turns', json={
            'id': first, 'runtime': 'default', 'text': 'first', 'skills': ['skill-a']})
        assert first_started.wait(5)
        queued_second = client.post(path + '/messages', json={
            'id': second, 'runtime': 'default', 'text': 'second', 'skills': ['skill-a']})
        assert queued_second.status_code == 202, queued_second.text
        import_zip(client, 'skill-b', 1)
        queued_third = client.post(path + '/messages', json={
            'id': third, 'runtime': 'default', 'text': 'third', 'skills': ['skill-b']})
        assert queued_third.status_code == 202, queued_third.text
        digest = queued_second.json()['queued']['skillSnapshot']['digest']
        assert digest != queued_third.json()['queued']['skillSnapshot']['digest']
        snapshot_file = next(tmp_path.rglob(digest.split(':', 1)[1] + '.json'))
        snapshot_file.unlink()
        first_release.set()
        events = frames(running.result(timeout=10))

    ending = [event for event in events if event['type'] == 'end']
    assert [(event['turnId'], event['nextTurnId']) for event in ending] == [
        (first, second), (second, None)]
    assert ending[0]['error'] is None
    expected = localized_error_for_language(
        None,
        chinese='本轮消息保存的技能快照不可用，请重新发送消息并选择技能。',
        status=409,
        code='skill_snapshot_unavailable',
    )
    assert ending[-1]['error'] == expected
    messages = client.get(path).json()['messages']
    failed_reply = next(item for item in messages if item['role'] == 'assistant'
                        and item.get('turnId') == second)
    assert failed_reply['status'] == 'interrupted'
    assert failed_reply['errorCode'] == 'skill_snapshot_unavailable'
    assert failed_reply['error'] == expected
    pending = next(item for item in messages if item['role'] == 'user' and item['id'] == third)
    assert pending['status'] == 'queued'

    resumed = client.post(path + '/messages', json={
        'id': trigger, 'runtime': 'default', 'text': 'trigger'})
    assert resumed.status_code == 200, resumed.text
    resumed_ends = [event for event in frames(resumed) if event['type'] == 'end']
    assert [(event['turnId'], event['nextTurnId'], event['error']) for event in resumed_ends] == [
        (third, trigger, None), (trigger, None, None)]
    assert [item['id'] for item in client.get(path).json()['messages']
            if item['role'] == 'user' and item.get('status') == 'complete'] == [first, second, third, trigger]
    assert calls == ['first', 'third', 'trigger']
    client.close()


def test_snapshot_write_rejects_tampered_resource_fingerprint(tmp_path):
    entry = snapshot_entry()
    entry['documentFingerprint'] = 'sha256:' + '0' * 64
    with pytest.raises(ProjectError) as caught:
        write_skill_snapshot(tmp_path, [entry])
    assert (caught.value.status, caught.value.code) == (409, 'skill_snapshot_unavailable')


def test_snapshot_write_and_load_enforce_same_size_limit(tmp_path, monkeypatch):
    entry = snapshot_entry()
    ref = write_skill_snapshot(tmp_path, [entry])
    snapshot_path = next((tmp_path / 'agent-runs/skill-snapshots').glob('*.json'))
    file_size = snapshot_path.stat().st_size
    assert load_skill_snapshot(tmp_path, ref)[0]['name'] == 'frozen'

    other = tmp_path / 'other'
    monkeypatch.setattr(skill_snapshot, '_SNAPSHOT_MAX_BYTES', file_size - 1)
    with pytest.raises(ProjectError) as caught:
        write_skill_snapshot(other, [entry])
    assert (caught.value.status, caught.value.code) == (413, 'skill_too_large')
    assert not list(other.rglob('*.json'))
    with pytest.raises(ProjectError) as loaded:
        load_skill_snapshot(tmp_path, ref)
    assert (loaded.value.status, loaded.value.code) == (409, 'skill_snapshot_unavailable')

    monkeypatch.setattr(skill_snapshot, '_SNAPSHOT_MAX_BYTES', file_size)
    assert load_skill_snapshot(tmp_path, ref)[0]['name'] == 'frozen'
    assert write_skill_snapshot(other, [entry])['digest'] == ref['digest']


def test_snapshot_write_skips_invalid_unselected_skill_and_rejects_required(tmp_path):
    good = snapshot_entry('good', source='project')
    bad = snapshot_entry('bad', source='project')
    bad_path = 'bad\x01.md'
    data = bad['resources'][0]['data']
    bad['resources'][0]['path'] = bad_path
    bad['documentFingerprint'] = _fingerprint(bad['document'].encode('utf-8'), [(bad_path, data)])
    ref = write_skill_snapshot(tmp_path, [bad, good], required_names={'good'})
    assert [item['name'] for item in ref['skills']] == ['good']
    assert [item['name'] for item in load_skill_snapshot(tmp_path, ref)] == ['good']

    other = tmp_path / 'other'
    with pytest.raises(ProjectError) as caught:
        write_skill_snapshot(other, [bad, good], required_names={'good', 'bad'})
    assert (caught.value.status, caught.value.code) == (409, 'skill_snapshot_unavailable')
    assert not list(other.rglob('*.json'))


def test_snapshot_resolution_skips_broken_unselected_skill_and_rejects_selected(tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    import_zip(client, 'good-skill', 1)
    import_zip(client, 'broken-skill', 1)
    original = skills_module._content_entry

    def content_entry(row, content):
        if row['name'] == 'broken-skill':
            raise ProjectError('技能内容校验失败，请重新导入。', 409, code='skill_blob_corrupt')
        return original(row, content)

    monkeypatch.setattr(skills_module, '_content_entry', content_entry)
    runs = []

    async def stream(self, run):
        runs.append([item['name'] for item in run.skills])
        yield {'type': 'end', 'error': None}

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    response = client.post(path + '/turns', json={
        'id': str(uuid4()), 'runtime': 'default', 'text': 'Use the good skill', 'skills': ['good-skill']})
    assert response.status_code == 200, response.text
    assert runs == [['good-skill']]
    messages = client.get(path).json()['messages']
    accepted = next(item for item in messages if item['role'] == 'user')
    assert [item['name'] for item in accepted['skillSnapshot']['skills']] == ['good-skill']

    rejected = client.post(path + '/turns', json={
        'id': str(uuid4()), 'runtime': 'default', 'text': 'Use the broken skill', 'skills': ['broken-skill']})
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()['code'] == 'skill_blob_corrupt'
    assert len(client.get(path).json()['messages']) == len(messages)
    client.close()


def test_oversized_snapshot_fails_before_turn_is_accepted(tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    import_zip(client, 'sized-skill', 1)
    monkeypatch.setattr(skill_snapshot, '_SNAPSHOT_MAX_BYTES', 128)
    rejected = client.post(path + '/messages', json={
        'id': str(uuid4()), 'runtime': 'default', 'text': 'Use the skill', 'skills': ['sized-skill']})
    assert rejected.status_code == 413, rejected.text
    assert rejected.json()['code'] == 'skill_too_large'
    assert client.get(path).json()['messages'] == []
    assert not list((tmp_path).rglob('agent-runs/skill-snapshots/*.json'))
    client.close()


def test_inline_prepare_skills_rejects_resource_path_escape(tmp_path):
    entry = snapshot_entry()
    entry['resources'][0]['path'] = '../escape.md'
    entry['documentFingerprint'] = _fingerprint(
        entry['document'].encode('utf-8'), [('../escape.md', b'reference data\n')])
    with pytest.raises(ProjectError) as caught:
        write_skill_snapshot(tmp_path, [entry])
    assert (caught.value.status, caught.value.code) == (409, 'skill_snapshot_unavailable')

    work = tmp_path / 'work'
    with pytest.raises(ProjectError) as materialize:
        prepare_skills(work, [entry])
    assert (materialize.value.status, materialize.value.code) == (409, 'skill_snapshot_unavailable')
    assert not (work / '.agents/skills/frozen/SKILL.md').exists()
    assert not (tmp_path / 'escape.md').exists()


def test_legacy_skill_materialization_isolated_from_source_links_and_mutation(tmp_path):
    source = tmp_path / 'source' / 'legacy-skill'
    source.mkdir(parents=True)
    document = skill_doc('legacy-skill', 'Legacy skill', 'Legacy body\n')
    entry_file = source / 'SKILL.md'
    entry_file.write_text(document, encoding='utf-8')
    deep = source
    for index in range(6):
        deep = deep / (f'directory-{index}-' + 'x' * 45)
    deep.mkdir(parents=True)
    deep_file = deep / 'guide.md'
    deep_file.write_text('deep v1\n', encoding='utf-8')
    assert len(str(deep_file)) > 260
    outside = tmp_path / 'outside-secret.txt'
    outside.write_text('secret', encoding='utf-8')
    (source / 'link.md').symlink_to(outside)
    nested = source / 'nested'
    nested.mkdir()
    (nested / 'linked').symlink_to(tmp_path, target_is_directory=True)

    work = tmp_path / 'work'
    roots = prepare_skills(work, [{
        'name': 'legacy-skill', 'description': 'Legacy skill', 'source': 'project',
        'filePath': str(entry_file),
    }])
    destination = work / '.agents/skills/legacy-skill'
    assert [root.name for root in roots] == ['legacy-skill']
    assert (destination / 'SKILL.md').read_text(encoding='utf-8') == document
    assert not (destination / 'link.md').exists()
    assert not (destination / 'nested' / 'linked').exists()
    assert not any(path.is_symlink() for path in (work / '.agents/skills').rglob('*'))
    relative = deep_file.relative_to(source)
    assert (destination / relative).read_text(encoding='utf-8') == 'deep v1\n'

    entry_file.write_text('mutated', encoding='utf-8')
    deep_file.unlink()
    shutil.rmtree(source)
    assert (destination / 'SKILL.md').read_text(encoding='utf-8') == document
    assert (destination / relative).read_text(encoding='utf-8') == 'deep v1\n'

    alias = tmp_path / 'alias-skill'
    alias.symlink_to(tmp_path / 'missing-target', target_is_directory=True)
    with pytest.raises(ProjectError):
        prepare_skills(tmp_path / 'work-alias', [{
            'name': 'legacy-skill', 'description': 'Legacy skill', 'source': 'project',
            'filePath': str(alias / 'SKILL.md'),
        }])


def test_controlled_harness_turn_freezes_skill_and_ignores_running_update_delete(tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    created = import_zip(client, 'harness-skill', 1)
    skill_id = created['skillId']
    capture = tmp_path / 'capture'
    capture.mkdir()
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    source = f"""import json, os, sys, time
from pathlib import Path
prompt = sys.stdin.read()
capture = Path({str(capture)!r})
(capture / 'started').write_text('1', encoding='utf-8')
(capture / 'argv.json').write_text(json.dumps(sys.argv[1:]), encoding='utf-8')
(capture / 'prompt.txt').write_text(prompt, encoding='utf-8')
work = Path(prompt.split('Execution directory: ', 1)[1].split('\\n', 1)[0])
skill = work / '.agents' / 'skills' / 'harness-skill'
(capture / 'v1.SKILL.md').write_bytes((skill / 'SKILL.md').read_bytes())
(capture / 'v1.guide.md').write_bytes((skill / 'references' / 'guide.md').read_bytes())
while not (capture / 'release').exists():
    time.sleep(0.02)
(capture / 'after.SKILL.md').write_bytes((skill / 'SKILL.md').read_bytes())
(capture / 'after.guide.md').write_bytes((skill / 'references' / 'guide.md').read_bytes())
print(json.dumps({{'type': 'assistant', 'session_id': 'harness-session',
    'message': {{'content': [{{'type': 'text', 'text': 'frozen complete'}}]}}}}), flush=True)
print(json.dumps({{'type': 'result', 'subtype': 'success', 'session_id': 'harness-session',
    'is_error': False, 'result': 'frozen complete'}}), flush=True)
"""
    python_cli(bin_dir / 'claude', source)
    monkeypatch.setenv('PATH', str(bin_dir))
    monkeypatch.setenv('CAPTURE_DIR', str(capture))
    assert shutil.which('opencode') is None and shutil.which('pi') is None
    assert shutil.which('claude') == str(bin_dir / 'claude')

    with ThreadPoolExecutor() as pool:
        running = pool.submit(client.post, path + '/turns', json={
            'id': str(uuid4()), 'runtime': 'claude', 'text': 'Run the selected skill',
            'skills': ['harness-skill'],
        })
        assert wait_until((capture / 'started').exists)
        updated = import_zip(client, 'harness-skill', 2, skill_id=skill_id, expected_version=1)
        assert updated['version'] == 2
        (capture / 'release').write_text('1', encoding='utf-8')
        response = running.result(timeout=20)
    assert response.status_code == 200, response.text
    ending = [event for event in frames(response) if event['type'] == 'end']
    assert ending and ending[-1]['error'] is None, ending
    assert ending[-1]['conversation']['messages'][-1]['text'] == 'frozen complete'

    argv = json.loads((capture / 'argv.json').read_text(encoding='utf-8'))
    assert 'debug' not in argv and 'skill' not in argv
    prompt = (capture / 'prompt.txt').read_text(encoding='utf-8')
    assert prompt.startswith('/opendirector:harness-skill\n')
    expected_document = skill_doc('harness-skill', 'Version 1', 'Body 1\n').encode('utf-8')
    assert (capture / 'v1.SKILL.md').read_bytes() == expected_document
    assert (capture / 'v1.guide.md').read_bytes() == b'v1 resource\n'
    assert (capture / 'after.SKILL.md').read_bytes() == expected_document
    assert (capture / 'after.guide.md').read_bytes() == b'v1 resource\n'

    deleted = client.request('DELETE', f'/api/library/skills/{skill_id}', json={
        'operationId': str(uuid4()), 'expectedVersion': 2})
    assert deleted.status_code == 200, deleted.text
    rejected = client.post(path + '/turns', json={
        'id': str(uuid4()), 'runtime': 'claude', 'text': 'Run deleted skill',
        'skills': ['harness-skill'],
    }, headers={'Accept-Language': 'en-US'})
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()['code'] == 'skill_stale'
    assert rejected.json()['detail'] == (
        'The selected skill is no longer available. Choose it again and resend.')
    client.close()


def test_turn_without_selection_freezes_visible_catalog_for_auto_selection(tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    created = import_zip(client, 'auto-skill', 1)
    started, release = threading.Event(), threading.Event()
    runs = []

    async def stream(self, run):
        runs.append({
            'selected': list(run.selected_skills),
            'skills': {item['name']: (item['skillId'], item['version'], item['document'])
                       for item in run.skills},
        })
        started.set()
        yield {'type': 'delta', 'text': 'running'}
        await asyncio.to_thread(release.wait, 10)

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    with ThreadPoolExecutor() as pool:
        running = pool.submit(client.post, path + '/turns', json={
            'id': str(uuid4()), 'runtime': 'default', 'text': 'Auto choose a skill'})
        assert started.wait(5)
        updated = import_zip(client, 'auto-skill', 2, skill_id=created['skillId'], expected_version=1)
        assert updated['version'] == 2
        deleted = client.request('DELETE', f"/api/library/skills/{created['skillId']}", json={
            'operationId': str(uuid4()), 'expectedVersion': 2})
        assert deleted.status_code == 200, deleted.text
        release.set()
        response = running.result(timeout=10)
    assert response.status_code == 200, response.text
    assert runs[0]['selected'] == []
    skill_id, version, document = runs[0]['skills']['auto-skill']
    assert skill_id == created['skillId'] and version == 1
    assert document.endswith('Body 1\n')
    client.close()


def test_recovered_queue_executes_frozen_old_skill_not_recreated_same_name(tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    created = import_zip(client, 'recover-skill', 1)
    old_id = created['skillId']
    headers = {
        'X-OpenDirector-Request': client.headers['X-OpenDirector-Request'],
        'X-OpenDirector-Session': client.headers['X-OpenDirector-Session'],
    }
    started, release = threading.Event(), threading.Event()
    seen = []

    async def stream(self, run):
        text = str(run.messages[-1].get('content', ''))
        if 'first crashes' in text:
            started.set()
            await asyncio.to_thread(release.wait, 10)
            raise RuntimeError('controlled harness failure')
        seen.append({
            'text': text,
            'skills': {
                item['name']: {
                    'skillId': item['skillId'], 'version': item['version'],
                    'document': item['document'],
                }
                for item in run.skills
            },
        })
        yield {'type': 'delta', 'text': 'recovered'}

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    first = str(uuid4())
    queued_id = str(uuid4())
    with ThreadPoolExecutor() as pool:
        running = pool.submit(client.post, path + '/turns', json={
            'id': first, 'runtime': 'default', 'text': 'first crashes',
            'skills': ['recover-skill']})
        assert started.wait(5)
        queued = client.post(path + '/messages', json={
            'id': queued_id, 'runtime': 'default', 'text': 'recover queued',
            'skills': ['recover-skill']})
        assert queued.status_code == 202, queued.text
        deleted = client.request('DELETE', f'/api/library/skills/{old_id}', json={
            'operationId': str(uuid4()), 'expectedVersion': 1})
        assert deleted.status_code == 200, deleted.text
        recreated = import_zip(
            client, 'recover-skill', 1, description='Recreated', body='Recreated body\n')
        new_id = recreated['skillId']
        assert new_id != old_id
        release.set()
        response = running.result(timeout=10)
    assert response.status_code == 200, response.text
    client.close()

    recovered = TestClient(create_app(local), headers=headers)
    trigger = str(uuid4())
    resumed = recovered.post(path + '/messages', json={
        'id': trigger, 'runtime': 'default', 'text': 'trigger recovery'})
    assert resumed.status_code == 200, resumed.text
    ending = [event for event in frames(resumed) if event['type'] == 'end']
    assert [event['turnId'] for event in ending] == [queued_id, trigger]
    assert all(event['error'] is None for event in ending)
    assert len(seen) == 2
    assert seen[0]['skills']['recover-skill']['skillId'] == old_id
    assert seen[0]['skills']['recover-skill']['version'] == 1
    assert seen[0]['skills']['recover-skill']['document'].endswith('Body 1\n')
    assert seen[1]['skills']['recover-skill']['skillId'] == new_id
    assert seen[1]['skills']['recover-skill']['document'].endswith('Recreated body\n')
    fresh = recovered.post(path + '/turns', json={
        'id': str(uuid4()), 'runtime': 'default', 'text': 'new selection',
        'skills': ['recover-skill']})
    assert fresh.status_code == 200, fresh.text
    assert seen[2]['skills']['recover-skill']['skillId'] == new_id
    assert seen[2]['skills']['recover-skill']['document'].endswith('Recreated body\n')
    recovered.close()


def large_snapshot_entry(index, size):
    document = skill_doc(f'big-{index}', f'Big skill {index}', f'Big body {index}\n')
    data = bytes([65 + index]) * size
    document_bytes = document.encode('utf-8')
    return {
        'name': f'big-{index}', 'description': f'Big skill {index}',
        'source': 'project', 'layer': 'project',
        'skillId': str(uuid4()), 'version': 1,
        'documentFingerprint': _fingerprint(document_bytes, [('references/guide.md', data)]),
        'document': document,
        'resources': [{'path': 'references/guide.md', 'digest': hashlib.sha256(data).hexdigest(),
                       'size': len(data), 'data': data}],
    }


def test_snapshot_compact_manifest_accepts_large_catalog_for_empty_and_small_selection(tmp_path):
    def big_entries():
        for index in range(4):
            yield large_snapshot_entry(index, 13 * 1024 * 1024)

    empty_ref = write_skill_snapshot(tmp_path, big_entries())
    assert [item['name'] for item in empty_ref['skills']] == [f'big-{index}' for index in range(4)]
    manifest_dir = tmp_path / 'agent-runs/skill-snapshots'
    manifest_path = manifest_dir / (empty_ref['digest'].split(':', 1)[1] + '.json')
    assert manifest_path.stat().st_size < 4096
    assert len(list((manifest_dir / 'blobs').glob('*.json'))) == 4
    loaded = load_skill_snapshot(tmp_path, empty_ref)
    assert [item['name'] for item in loaded] == [f'big-{index}' for index in range(4)]
    assert all(len(item['resources'][0]['data']) == 13 * 1024 * 1024 for item in loaded)

    small = snapshot_entry('small', source='project')
    selected_ref = write_skill_snapshot(
        tmp_path, [*big_entries(), small], required_names={'small'})
    assert [item['name'] for item in selected_ref['skills']] == [
        'big-0', 'big-1', 'big-2', 'big-3', 'small']
    assert len(list((manifest_dir / 'blobs').glob('*.json'))) == 5
    selected_loaded = load_skill_snapshot(tmp_path, selected_ref)
    small_loaded = next(item for item in selected_loaded if item['name'] == 'small')
    assert small_loaded['document'] == small['document']
    assert small_loaded['resources'][0]['data'] == b'reference data\n'
    assert len(next(item for item in selected_loaded if item['name'] == 'big-0')['resources'][0]['data']) == 13 * 1024 * 1024


def test_large_description_catalog_preview_is_linear(tmp_path, monkeypatch):
    description_size = 20_000
    count = 120

    def entries():
        for index in range(count):
            entry = snapshot_entry(f'large-{index}', source='project')
            entry['description'] = f'{index:04d}' + 'x' * (description_size - 4)
            yield entry

    original_dumps = json.dumps
    measured_work = [0]

    def measured_dumps(value, *args, **kwargs):
        text = original_dumps(value, *args, **kwargs)
        if isinstance(value, dict) and isinstance(value.get('skills'), list):
            measured_work[0] += sum(len(item.get('description', '')) for item in value['skills'])
        return text

    monkeypatch.setattr(skill_snapshot.json, 'dumps', measured_dumps)
    ref = write_skill_snapshot(tmp_path, entries())
    assert len(ref['skills']) == count
    assert measured_work[0] <= description_size * count * 2


def test_snapshot_write_peak_memory_stays_bounded_per_entry(tmp_path):
    def entries():
        for index in range(4):
            yield large_snapshot_entry(index, 12 * 1024 * 1024)

    tracemalloc.start()
    try:
        ref = write_skill_snapshot(tmp_path, entries())
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(ref['skills']) == 4
    assert peak < 80 * 1024 * 1024, f'snapshot write peak {peak} bytes'


def test_failed_snapshot_write_keeps_blob_shared_with_accepted_snapshot(tmp_path, monkeypatch):
    shared = snapshot_entry('shared', source='project')
    failing = snapshot_entry('failing', source='project')
    original_entry_content = skill_snapshot._entry_content
    holding = threading.Event()
    release = threading.Event()

    def controlled_entry_content(entry, *args):
        if entry.get('name') == 'failing':
            holding.set()
            if not release.wait(5):
                raise RuntimeError('barrier timeout')
            raise ValueError('controlled failure')
        return original_entry_content(entry, *args)

    monkeypatch.setattr(skill_snapshot, '_entry_content', controlled_entry_content)
    with ThreadPoolExecutor() as pool:
        failed = pool.submit(write_skill_snapshot, tmp_path, [shared, failing],
                             required_names={'shared', 'failing'})
        try:
            assert holding.wait(5)
            accepted = write_skill_snapshot(tmp_path, [shared])
        finally:
            release.set()
        with pytest.raises(ProjectError) as caught:
            failed.result(timeout=5)
    assert caught.value.code == 'skill_snapshot_unavailable'
    loaded = load_skill_snapshot(tmp_path, accepted)
    assert [item['name'] for item in loaded] == ['shared']
    assert loaded[0]['resources'][0]['data'] == b'reference data\n'


def test_snapshot_blob_tamper_and_missing_are_rejected(tmp_path):
    ref = write_skill_snapshot(tmp_path, [snapshot_entry()])
    blobs = list((tmp_path / 'agent-runs/skill-snapshots/blobs').glob('*.json'))
    assert len(blobs) == 1
    blob_path = blobs[0]
    blob = json.loads(blob_path.read_text(encoding='utf-8'))
    blob['document'] += 'tampered'
    blob_path.write_text(json.dumps(blob, ensure_ascii=False, indent=2), encoding='utf-8')
    with pytest.raises(ProjectError) as tampered:
        load_skill_snapshot(tmp_path, ref)
    assert (tampered.value.status, tampered.value.code) == (409, 'skill_snapshot_unavailable')
    blob_path.unlink()
    with pytest.raises(ProjectError) as missing:
        load_skill_snapshot(tmp_path, ref)
    assert (missing.value.status, missing.value.code) == (409, 'skill_snapshot_unavailable')


def test_turn_admission_accepts_catalog_over_manifest_limit_without_or_small_selection(
        tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    monkeypatch.setattr(skill_snapshot, '_SNAPSHOT_MAX_BYTES', 8192)
    directory = project_dir(tmp_path, project_id)
    skills_root = directory / '.opendirector' / 'skills'
    for index in range(4):
        folder = skills_root / f'big-{index}'
        (folder / 'references').mkdir(parents=True)
        (folder / 'SKILL.md').write_text(
            skill_doc(f'big-{index}', f'Big skill {index}', f'Big body {index}\n'),
            encoding='utf-8')
        (folder / 'references/guide.md').write_bytes(b'x' * 4096)
    small_folder = skills_root / 'small'
    (small_folder / 'references').mkdir(parents=True)
    (small_folder / 'SKILL.md').write_text(
        skill_doc('small', 'Small skill', 'Small body\n'), encoding='utf-8')
    (small_folder / 'references/guide.md').write_bytes(b'small\n')
    runs = []

    async def stream(self, run):
        runs.append(sorted(item['name'] for item in run.skills))
        yield {'type': 'delta', 'text': 'ok'}

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    plain = client.post(path + '/turns', json={
        'id': str(uuid4()), 'runtime': 'default', 'text': 'plain chat'})
    assert plain.status_code == 200, plain.text
    assert runs[-1] == ['big-0', 'big-1', 'big-2', 'big-3', 'small']
    selected = client.post(path + '/turns', json={
        'id': str(uuid4()), 'runtime': 'default', 'text': 'small skill', 'skills': ['small']})
    assert selected.status_code == 200, selected.text
    assert runs[-1] == ['big-0', 'big-1', 'big-2', 'big-3', 'small']
    messages = client.get(path).json()['messages']
    users = [item for item in messages if item['role'] == 'user']
    assert len(users) == 2
    assert all(len(item['skillSnapshot']['skills']) == 5 for item in users)
    client.close()


def test_queued_snapshot_recovers_project_skill_after_source_deleted(tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    directory = project_dir(tmp_path, project_id)
    source = directory / '.opendirector' / 'skills' / 'frozen-project'
    (source / 'references').mkdir(parents=True)
    document = skill_doc('frozen-project', 'Frozen project skill', 'Project body 1\n')
    (source / 'SKILL.md').write_text(document, encoding='utf-8')
    (source / 'references/guide.md').write_text('project resource v1\n', encoding='utf-8')
    headers = {
        'X-OpenDirector-Request': client.headers['X-OpenDirector-Request'],
        'X-OpenDirector-Session': client.headers['X-OpenDirector-Session'],
    }
    started, release = threading.Event(), threading.Event()
    seen = []

    async def stream(self, run):
        text = str(run.messages[-1].get('content', ''))
        if 'first crashes' in text:
            started.set()
            await asyncio.to_thread(release.wait, 10)
            raise RuntimeError('controlled harness failure')
        if text == 'trigger recovery':
            yield {'type': 'delta', 'text': 'triggered'}
            return
        item = next(item for item in run.skills if item['name'] == 'frozen-project')
        seen.append((text, item['document'], bytes(item['resources'][0]['data'])))
        yield {'type': 'delta', 'text': 'recovered'}

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    first, queued_id = str(uuid4()), str(uuid4())
    with ThreadPoolExecutor() as pool:
        running = pool.submit(client.post, path + '/turns', json={
            'id': first, 'runtime': 'default', 'text': 'first crashes',
            'skills': ['frozen-project']})
        assert started.wait(5)
        queued = client.post(path + '/messages', json={
            'id': queued_id, 'runtime': 'default', 'text': 'recover project skill',
            'skills': ['frozen-project']})
        assert queued.status_code == 202, queued.text
        assert [item['name'] for item in queued.json()['queued']['skillSnapshot']['skills']] == ['frozen-project'], queued.json()
        shutil.rmtree(source)
        assert not source.exists()
        release.set()
        running.result(timeout=10)
    client.close()

    recovered = TestClient(create_app(local), headers=headers)
    trigger = str(uuid4())
    resumed = recovered.post(path + '/messages', json={
        'id': trigger, 'runtime': 'default', 'text': 'trigger recovery'})
    assert resumed.status_code == 200, resumed.text
    ending = [event for event in frames(resumed) if event['type'] == 'end']
    assert [event['turnId'] for event in ending] == [queued_id, trigger]
    assert all(event['error'] is None for event in ending), ending
    assert seen == [('recover project skill', document, b'project resource v1\n')], seen
    recovered.close()


def test_pre_upgrade_queued_message_without_snapshot_fails_without_using_new_version(
        tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    created = import_zip(client, 'legacy-queue', 1)
    first_started, first_release = threading.Event(), threading.Event()
    calls = []

    async def stream(self, run):
        text = str(run.messages[-1].get('content', ''))
        calls.append(text)
        if text == 'first':
            first_started.set()
            yield {'type': 'delta', 'text': 'first'}
            await asyncio.to_thread(first_release.wait, 10)
            yield {'type': 'delta', 'text': ' done'}
        else:
            yield {'type': 'delta', 'text': 'second ran'}

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    first, second = str(uuid4()), str(uuid4())
    with ThreadPoolExecutor() as pool:
        running = pool.submit(client.post, path + '/turns', json={
            'id': first, 'runtime': 'default', 'text': 'first',
            'skills': ['legacy-queue']})
        assert first_started.wait(5)
        original_queue = agent.Conversations.queue

        def legacy_queue(self, project_id, session, message, *args, **kwargs):
            legacy = {key: value for key, value in message.items() if key != 'skillSnapshot'}
            return original_queue(self, project_id, session, legacy, *args, **kwargs)

        monkeypatch.setattr(agent.Conversations, 'queue', legacy_queue)
        queued = client.post(path + '/messages', json={
            'id': second, 'runtime': 'default', 'text': 'second',
            'skills': ['legacy-queue']})
        assert queued.status_code == 202, queued.text
        assert 'skillSnapshot' not in queued.json()['queued']
        import_zip(client, 'legacy-queue', 2, skill_id=created['skillId'], expected_version=1)
        first_release.set()
        events = frames(running.result(timeout=10))
    ending = [event for event in events if event['type'] == 'end']
    assert [event['turnId'] for event in ending] == [first, second]
    assert ending[0]['error'] is None
    expected = localized_error_for_language(
        None,
        chinese='本轮消息保存的技能快照不可用，请重新发送消息并选择技能。',
        status=409,
        code='skill_snapshot_unavailable',
    )
    assert ending[1]['error'] == expected
    assert calls == ['first']
    messages = client.get(path).json()['messages']
    failed = next(item for item in messages if item['role'] == 'assistant'
                  and item.get('turnId') == second)
    assert failed['status'] == 'interrupted'
    assert failed['errorCode'] == 'skill_snapshot_unavailable'
    client.close()


def test_pre_upgrade_task_continuation_without_snapshot_is_rejected(tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    created = import_zip(client, 'legacy-task', 1)
    calls = []

    async def stream(self, run):
        calls.append([item['name'] for item in run.skills])
        from opendirector.agent.gateway import ToolGateway
        gateway = ToolGateway(self.business, run)
        try:
            saved = await gateway.call('plan', 'update_plan', {
                'summary': 'Plan the video',
                'steps': [{'content': 'Inspect the brief', 'kind': 'inspection'}],
            })
            assert saved.error is None, saved.error
            yield {'type': 'task', 'task': saved.value['task']}
            yield {'type': 'delta', 'text': 'plan ready'}
        finally:
            await gateway.close()

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    task_id = str(uuid4())
    original_update = agent.Conversations.update

    def legacy_update(self, project_id, session=None, **kwargs):
        begin = kwargs.get('begin')
        if isinstance(begin, dict) and begin.get('id') == task_id:
            kwargs['begin'] = {key: value for key, value in begin.items() if key != 'skillSnapshot'}
        return original_update(self, project_id, session, **kwargs)

    monkeypatch.setattr(agent.Conversations, 'update', legacy_update)
    asked = client.post(path + '/turns', json={
        'id': task_id, 'runtime': 'default', 'mode': 'ask', 'text': 'Plan the video',
        'skills': ['legacy-task']})
    assert asked.status_code == 200, asked.text
    ending = [event for event in frames(asked) if event['type'] == 'end']
    assert ending[0]['error'] is None
    conversation = ending[0]['conversation']
    initial = next(item for item in conversation['messages'] if item.get('id') == task_id)
    assert 'skillSnapshot' not in initial
    task = conversation['tasks'][0]
    assert task['planRevision'] == 1
    assert calls[0] == ['legacy-task']
    import_zip(client, 'legacy-task', 2, skill_id=created['skillId'], expected_version=1)
    confirm = client.post(path + f"/tasks/{task['taskId']}/confirm-plan", json={
        'planRevision': task['planRevision']}, headers={
            'Accept-Language': 'en-US',
            'X-OpenDirector-Request': client.headers['X-OpenDirector-Request'],
            'X-OpenDirector-Session': client.headers['X-OpenDirector-Session'],
        })
    assert confirm.status_code == 409, confirm.text
    assert confirm.json()['code'] == 'skill_snapshot_unavailable'
    assert len(calls) == 1
    client.close()


def test_admission_preflights_compact_catalog_before_resolving_bodies(tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    skills_dir = project_dir(tmp_path, project_id) / '.opendirector' / 'skills'
    for name, description in (('a-small', 'Small skill'), ('b-large', 'x' * 20000)):
        folder = skills_dir / name
        folder.mkdir(parents=True)
        (folder / 'SKILL.md').write_text(
            skill_doc(name, description, 'Body\n'), encoding='utf-8')
    monkeypatch.setattr(skill_snapshot, '_SNAPSHOT_MAX_BYTES', 4096)

    def unexpected_resolve(*args, **kwargs):
        raise AssertionError('resolve_skill_entries called before metadata preflight')

    monkeypatch.setattr(agent, 'resolve_skill_entries', unexpected_resolve)
    rejected = client.post(path + '/messages', json={
        'id': str(uuid4()), 'runtime': 'default', 'text': 'Use the small skill',
        'skills': ['a-small']})
    assert rejected.status_code == 413, rejected.text
    assert rejected.json()['code'] == 'skill_too_large'
    assert client.get(path).json()['messages'] == []
    assert not list(project_dir(tmp_path, project_id).rglob('agent-runs/skill-snapshots/*.json'))
    client.close()


def test_dependency_stage_skills_are_not_directly_selectable(tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    builtin = tmp_path / 'builtin'

    def package(name, surface, dependencies=()):
        folder = builtin / name
        folder.mkdir(parents=True)
        document = skill_doc(name, f'{name} skill', f'{name} body\n')
        (folder / 'SKILL.md').write_text(document, encoding='utf-8')
        digest = hashlib.sha256(document.encode('utf-8')).hexdigest()
        contract = {
            'schemaVersion': 1, 'name': name,
            'displayName': {'zh-CN': name, 'en-US': name},
            'description': {'zh-CN': name, 'en-US': name},
            'version': '1.0.0', 'license': 'MIT', 'compatibleRuntime': ['*'],
            'dependencies': list(dependencies), 'resources': [], 'entry': 'SKILL.md',
            'checksums': {'SKILL.md': digest}, 'surface': surface, 'promptOptimization': None,
        }
        (folder / 'skill.json').write_text(json.dumps(contract), encoding='utf-8')

    package('parent', 'selectable', ['stage'])
    package('stage', 'dependency')
    listed = client.get(path + '/skills')
    assert listed.status_code == 200, listed.text
    assert {row['name'] for row in listed.json()} == {'parent'}
    detail = client.get(path + '/skills', params={'name': 'stage'})
    assert detail.status_code == 200, detail.text
    assert detail.json()['name'] == 'stage'

    rejected = client.post(path + '/turns', json={
        'id': str(uuid4()), 'runtime': 'default', 'text': 'Use stage', 'skills': ['stage']})
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()['code'] == 'skill_stale'

    runs = []

    async def stream(self, run):
        runs.append({item['name']: item['document'] for item in run.skills})
        yield {'type': 'delta', 'text': 'ok'}

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    accepted = client.post(path + '/turns', json={
        'id': str(uuid4()), 'runtime': 'default', 'text': 'Use parent', 'skills': ['parent']})
    assert accepted.status_code == 200, accepted.text
    assert runs and {'parent', 'stage'} <= set(runs[0])
    assert runs[0]['parent'].endswith('parent body\n')
    assert runs[0]['stage'].endswith('stage body\n')
    client.close()


def write_dependency_package(root, name, *, surface='selectable', dependencies=(), body=None, malformed=False):
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    document = skill_doc(name, f'{name} skill', body or f'{name} body\n')
    (folder / 'SKILL.md').write_text(document, encoding='utf-8')
    digest = hashlib.sha256(document.encode('utf-8')).hexdigest()
    contract = {
        'schemaVersion': 1, 'name': name,
        'displayName': {'zh-CN': name, 'en-US': name},
        'description': {'zh-CN': name, 'en-US': name},
        'version': '1.0.0', 'license': 'MIT', 'compatibleRuntime': ['*'],
        'dependencies': list(dependencies), 'resources': [], 'entry': 'SKILL.md',
        'checksums': {'SKILL.md': digest}, 'surface': surface, 'promptOptimization': None,
    }
    if malformed:
        (folder / 'skill.json').write_text('{"surface": "dependency"}', encoding='utf-8')
    else:
        (folder / 'skill.json').write_text(json.dumps(contract), encoding='utf-8')
    return folder


def test_dependency_closure_accepts_missing_dependencies_and_uses_effective_shadow(
        tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    builtin = tmp_path / 'builtin'
    write_dependency_package(builtin, 'parent', dependencies=('stage-a',))
    write_dependency_package(builtin, 'stage-a', surface='dependency', dependencies=('stage-b',))
    write_dependency_package(builtin, 'stage-b', surface='dependency')
    write_dependency_package(builtin, 'missing-parent', dependencies=('ghost',))
    write_dependency_package(builtin, 'invalid-stage', surface='dependency', malformed=True)
    write_dependency_package(builtin, 'broken-parent', dependencies=('invalid-stage',))
    write_dependency_package(builtin, 'shadow-ok', surface='dependency', body='builtin shadow body\n')
    write_dependency_package(builtin, 'shadow-parent', dependencies=('shadow-ok',))
    write_dependency_package(builtin, 'shadow-extra', surface='dependency')
    project_skills = project_dir(tmp_path, project_id) / '.opendirector' / 'skills'
    write_dependency_package(builtin, 'shadow-broken', surface='dependency')
    write_dependency_package(builtin, 'shadow-broken-parent', dependencies=('shadow-broken',))
    write_dependency_package(
        project_skills, 'shadow-ok', dependencies=('shadow-extra',), body='project shadow body\n')
    write_dependency_package(
        project_skills, 'shadow-broken', dependencies=('missing-extra',), body='project broken body\n')

    runs = []

    async def stream(self, run):
        runs.append({item['name']: item['document'] for item in run.skills})
        yield {'type': 'delta', 'text': 'ok'}

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    for selected, present, absent in (
        ('missing-parent', {'missing-parent'}, {'ghost'}),
        ('broken-parent', {'broken-parent'}, {'invalid-stage'}),
        ('shadow-broken-parent', {'shadow-broken-parent', 'shadow-broken'}, {'missing-extra'}),
    ):
        accepted = client.post(path + '/turns', json={
            'id': str(uuid4()), 'runtime': 'default', 'text': 'Use it', 'skills': [selected]})
        assert accepted.status_code == 200, (selected, accepted.text)
        assert present <= set(runs[-1])
        assert not (absent & set(runs[-1]))
        if selected == 'shadow-broken-parent':
            assert runs[-1]['shadow-broken'].endswith('project broken body\n')

    catalog = asyncio.run(skills_module.skills(
        local.repository, project_dir(tmp_path, project_id), project_id))
    assert skills_module.skill_dependency_closure(catalog, ['shadow-parent']) == [
        'shadow-parent', 'shadow-ok', 'shadow-extra']
    accepted = client.post(path + '/turns', json={
        'id': str(uuid4()), 'runtime': 'default', 'text': 'Use parent', 'skills': ['parent']})
    assert accepted.status_code == 200, accepted.text
    assert {'parent', 'stage-a', 'stage-b'} <= set(runs[-1])
    assert runs[-1]['stage-b'].endswith('stage-b body\n')
    client.close()


def test_missing_dependency_downgrade_is_recorded_through_http_native_turn(tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    builtin = tmp_path / 'builtin'
    write_dependency_package(
        builtin, 'play-fallback', dependencies=('missing-stage',),
        body='Inline fallback when stage unavailable\n')
    source = tmp_path / 'fake_opencode.py'
    source.write_text(
        "import json, sys\n"
        "from pathlib import Path\n"
        "sys.stdin.read()\n"
        "manifest = Path('.agents/skills/play-fallback/SKILL.md').read_text(encoding='utf-8')\n"
        "assert 'Inline fallback when stage unavailable' in manifest\n"
        "assert not Path('.agents/skills/missing-stage').exists()\n"
        "print(json.dumps({'type': 'tool_use', 'part': {'tool': 'read', 'state': {"
        "'status': 'completed', 'input': {"
        "'filePath': '.agents/skills/play-fallback/SKILL.md'}}}}), flush=True)\n"
        "print(json.dumps({'type': 'text', 'part': {'text': 'fallback ok'}}), flush=True)\n",
        encoding='utf-8')
    monkeypatch.setattr(native, 'command', lambda *args, **kwargs: (
        [sys.executable, str(source)], {'OPENDIRECTOR_AGENT_SOCKET': 'unused'}))
    monkeypatch.setattr(native, 'executable', lambda _: sys.executable)
    turn_id = str(uuid4())
    response = client.post(path + '/turns', headers={'Accept-Language': 'en-US'}, json={
        'id': turn_id, 'runtime': 'opencode', 'runtimeModel': 'test-model',
        'text': 'Use the fallback playbook', 'skills': ['play-fallback']})
    assert response.status_code == 200, response.text
    events = frames(response)
    assert events and events[-1].get('error') is None
    audit = client.get(path + f'/turns/{turn_id}/audit').json()
    assert audit['skills']['downgrade'] == [{
        'skill': 'play-fallback', 'stage': 'missing-stage', 'reason': 'dependency_unavailable'}]
    assert audit['skills']['readTelemetry'] == 'available'
    assert any(row['name'] == 'play-fallback' and row['kind'] == 'manifest'
               for row in audit['skills']['reads'])
    client.close()


def test_migrated_parent_turns_read_stage_closure_and_lazy_templates(tmp_path, monkeypatch):
    client, path, local, project_id = make_environment(tmp_path, monkeypatch)
    repo = Path(__file__).resolve().parents[3]
    skills_root = repo / 'packages' / 'agent' / 'skills'
    monkeypatch.setattr(installation, 'builtin_skills', lambda: skills_root)
    monkeypatch.setattr(skills_module, 'builtin_skills', lambda: skills_root)
    stages = {
        'character-replacement': (
            'character-replacement-segment', 'character-replacement-prompt',
            'character-replacement-workflow', 'character-replacement-resume',
            'character-replacement-delivery',
        ),
        'science-explainer': (
            'science-explainer-script', 'science-explainer-voice',
            'science-explainer-video', 'science-explainer-post',
        ),
    }
    templates = (
        'assets/character-replacement.json',
        'assets/character-replacement-continuation.json',
    )
    runs = {}

    async def stream(self, run):
        from opendirector.agent.gateway import ToolGateway
        parent = run.selected_skills[0]
        entries = {item['name']: item for item in run.skills}
        work = run.work_directory()
        prepare_skills(work, run.skills)
        for stage in stages[parent]:
            assert entries[stage]['document'] == (
                skills_root / stage / 'SKILL.md').read_text(encoding='utf-8')
            assert entries[stage]['source'] == 'builtin'
            assert entries[stage]['contractDigest'].startswith('sha256:')
        read_values = {}
        gateway = ToolGateway(self.business, run)
        try:
            for name in (parent, *stages[parent]):
                manifest = await gateway.call(f'manifest:{name}', 'skill_content', {'name': name})
                read_values[(name, None)] = manifest.value
            if parent == 'character-replacement':
                for template in templates:
                    assert not (work / '.agents/skills' / parent / template).exists()
                    resource = await gateway.call(f'resource:{template}', 'skill_content', {
                        'name': parent, 'path': template})
                    expected = (skills_root / parent / template).read_bytes()
                    assert resource.value['content'].encode('utf-8') == expected
                    assert resource.value['digest'] == 'sha256:' + hashlib.sha256(expected).hexdigest()
                    read_values[(parent, template)] = resource.value
        finally:
            await gateway.close()
        runs[parent] = {
            'entries': entries, 'reads': list(run.skill_reads), 'values': read_values,
            'work': work,
        }
        yield {'type': 'delta', 'text': 'ok'}

    monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
    for parent in ('character-replacement', 'science-explainer'):
        turn_id = str(uuid4())
        response = client.post(path + '/turns', json={
            'id': turn_id, 'runtime': 'default', 'text': f'Use {parent}', 'skills': [parent]})
        assert response.status_code == 200, response.text
        audit = client.get(path + f'/turns/{turn_id}/audit').json()
        resolved = {row['name']: row for row in audit['skills']['resolved']}
        for name in (parent, *stages[parent]):
            entry = runs[parent]['entries'][name]
            assert resolved[name]['source'] == 'builtin'
            assert resolved[name]['documentFingerprint'] == entry['documentFingerprint']
        reads = audit['skills']['reads']
        for name in (parent, *stages[parent]):
            record = next(item for item in reads
                          if item['kind'] == 'manifest' and item['name'] == name)
            assert record['documentFingerprint'] == runs[parent]['entries'][name]['documentFingerprint']
            assert record['digest'] == runs[parent]['values'][(name, None)]['digest']
        if parent == 'character-replacement':
            for template in templates:
                record = next(item for item in reads
                              if item['kind'] == 'resource' and item['path'] == template)
                assert record['name'] == parent
                assert record['digest'] == runs[parent]['values'][(parent, template)]['digest']
    client.close()
