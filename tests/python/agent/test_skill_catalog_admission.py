"""Turn admission scales to large project skill catalogs with bounded root scans."""
import json
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from opendirector import installation
from opendirector.application.library import skill_library
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.wiring import configure_runtime
from opendirector_api import agent
from opendirector_api.main import create_app
from project_paths import project_dir


pytestmark = pytest.mark.cpu


def test_hundred_skill_turn_admission_scans_each_root_bounded(tmp_path, monkeypatch):
    configure_runtime()
    builtin = tmp_path / 'builtin'
    builtin.mkdir()
    monkeypatch.setattr(installation, 'builtin_skills', lambda: builtin)
    config = {'id': str(uuid4()), 'modelId': 'test-model', 'kind': 'agent',
              'url': 'http://models.test/v1', 'connectionType': 'api',
              'protocol': 'openai', 'authMode': 'none', 'apiKey': ''}
    monkeypatch.setattr(ModelConfigs, 'resolve', lambda *args, **kwargs: dict(config))
    monkeypatch.setattr(ModelConfigs, 'list', lambda self: [dict(config)])
    monkeypatch.setattr(agent, 'runtime_available', lambda _: True)
    local = LocalProjects(tmp_path)
    client = TestClient(create_app(local), headers={
        'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': str(uuid4())})
    try:
        project_id = str(uuid4())
        root = f'/api/creation/projects/{project_id}'
        assert client.post(root + '/commands', json={
            'type': 'project.create', 'projectId': project_id, 'commandId': str(uuid4()),
            'payload': {'name': 'Skill scaling'}}).status_code == 200
        assert client.post(root + '/open').status_code == 200
        directory = project_dir(tmp_path, project_id)
        skills = directory / '.opendirector' / 'skills'
        for index in range(100):
            folder = skills / f'skill-{index:03d}'
            (folder / 'references').mkdir(parents=True)
            (folder / 'SKILL.md').write_text(
                f'---\nname: skill-{index:03d}\ndescription: Skill {index}\n---\n\n'
                f'Body {index}\n', encoding='utf-8')
            (folder / 'references/guide.md').write_text('x' * 1024, encoding='utf-8')
        scans = []
        original = skill_library._collect_readonly_root

        def count(root_path):
            scans.append(str(root_path))
            return original(root_path)

        monkeypatch.setattr(skill_library, '_collect_readonly_root', count)
        seen_counts = []

        async def stream(self, run):
            seen_counts.append(len(run.skills))
            yield {'type': 'delta', 'text': 'ok'}

        monkeypatch.setattr(agent.AgentRuntimes, 'stream', stream)
        path = root + '/assistant'
        runs = []
        for index in range(3):
            scans.clear()
            started = time.perf_counter()
            with client.stream('POST', path + '/turns', json={
                    'id': str(uuid4()), 'runtime': 'default',
                    'text': f'hello {index}'}) as response:
                assert response.status_code == 200, response.read()
                accepted_ms = (time.perf_counter() - started) * 1000
                first_reply_ms = None
                end = None
                for line in response.iter_lines():
                    if isinstance(line, bytes):
                        line = line.decode('utf-8')
                    if not line.startswith('data: '):
                        continue
                    event = json.loads(line[6:])
                    if first_reply_ms is None and event.get('type') in ('delta', 'end'):
                        first_reply_ms = (time.perf_counter() - started) * 1000
                    if event.get('type') == 'end':
                        end = event
                total_ms = (time.perf_counter() - started) * 1000
            assert end is not None and end['error'] is None, end
            assert first_reply_ms is not None
            per_root = {}
            for scanned in scans:
                per_root[scanned] = per_root.get(scanned, 0) + 1
            assert len(scans) <= 6, per_root
            assert all(count <= 2 for count in per_root.values()), per_root
            runs.append({
                'acceptedMs': round(accepted_ms, 2),
                'firstReplyMs': round(first_reply_ms, 2),
                'totalMs': round(total_ms, 2),
                'scans': len(scans),
                'scansPerRoot': per_root,
            })
        assert seen_counts == [100, 100, 100]
        print('SKILL_ADMISSION_SCALING ' + json.dumps(runs, sort_keys=True))
    finally:
        client.close()
