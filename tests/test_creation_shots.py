"""Reference-video breakdowns use the same project and command for UI and Agent."""
import asyncio
from copy import deepcopy
from functools import partial
from hashlib import sha256
from io import BytesIO
import json
import subprocess
from threading import Event
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
from PIL import Image
import pytest

from capabilities import requires_ffmpeg
from opendirector.agent.tools import AgentTools
from opendirector.application import creation_shots
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector_api.main import create_app


@requires_ffmpeg()
@pytest.mark.parametrize('model_failure', [None, 'rate-limit', 'malformed-content'],
                         ids=['model-ok', 'provider-429', 'bad-provider-content'])
def test_shot_evidence_and_interleaved_user_agent_edits(tmp_path, monkeypatch, model_failure):
    media = tmp_path / 'input.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=red:s=32x32:r=24:d=1',
                    '-threads', '1', '-c:v', 'mpeg4', str(media)], check=True)
    jpg = BytesIO()
    Image.new('RGB', (32, 32), 'red').save(jpg, 'JPEG')
    calls = []

    def scan(video, output):
        assert video.read_bytes() == media.read_bytes()
        calls.append(video)
        shots = []
        for index in range(3):
            shot_id = f'shot-{index + 1:04d}'
            frame = output / f'{shot_id}.jpg'
            frame.write_bytes(jpg.getvalue())
            start = index * 8
            shots.append(dict(id=shot_id, startPts=start, endPts=start + 8, timeBase='1/24',
                              representative=dict(path=frame.name, pts=start + 4, timeBase='1/24')))
        return dict(source=dict(timeBase='1/24', originPts=900, sha256=sha256(video.read_bytes()).hexdigest()), shots=shots)

    requests = []

    def model_response(request):
        payload = json.loads(request.content)
        assert payload['model'] == 'vision-fixture'
        requests.append(payload)
        if len(requests) == 2 and model_failure == 'rate-limit':
            return httpx.Response(429, json={'error': {'code': 'rate_limit'}})
        description = json.dumps(dict(subject='Red square', scene='Plain frame', framing='Full frame'))
        content = [{'text': description}] if len(requests) == 2 and model_failure == 'malformed-content' else description
        return httpx.Response(200, json={'choices': [{'message': {'content': content}}]})

    monkeypatch.setattr(creation_shots, 'inspect_video_shots', scan)
    monkeypatch.setattr(creation_shots, 'describe_shot_frame',
                        partial(creation_shots.describe_shot_frame, transport=httpx.MockTransport(model_response)))

    project_id, session = uuid4(), str(uuid4())
    local = LocalProjects(tmp_path / 'projects')
    configs = ModelConfigs(local.repository)
    model = configs.save('agent', 'https://model.test/v1', 'vision-fixture', 'test-key',
                         protocol='openai', input_modalities=['text', 'image'])
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session, 'Accept-Language': 'en-US'}
    path = f'/api/creation/projects/{project_id}'
    with TestClient(create_app(local), headers=headers) as client:
        def command(kind, payload, versions=(), *, status=200):
            result = client.post(path + '/commands', json=dict(type=kind, payload=payload,
                projectId=str(project_id), commandId=str(uuid4()), expectedVersions=versions))
            assert result.status_code == status, result.text
            return result.json()

        def version(document):
            return [dict(objectType='editor_document', id=document['id'], revision=document['revision'])]

        assert command('project.create', dict(name='Reference shot proof'))['status'] == 'applied'
        client.post(path + '/open').raise_for_status()
        handle = str(uuid4())
        uploaded = client.put(path + '/uploads/' + handle, content=media.read_bytes(), headers={
            'Content-Type': 'application/octet-stream', 'X-Asset-Name': 'input.mp4',
        })
        assert uploaded.status_code == 200, uploaded.text
        asset = command('asset.import', dict(uploadHandle=handle, name='input.mp4', expectedKind='video'))['changed'][0]['id']
        route = f'{path}/assets/{asset}/shot-breakdown'
        assert client.get(route).json() is None
        denied = client.post(route, json={}, headers={'X-OpenDirector-Session': str(uuid4())})
        assert denied.status_code == 409 and not calls
        created = client.post(route, json=dict(modelConfigId=model['id']))
        assert created.status_code == 200, created.text
        original = created.json()
        assert original['data']['originPts'] == 900
        assert original['data']['source']['assetId'] == asset
        shot, *other_shots = original['data']['shots']
        assert len(other_shots) == 2
        assert all('joinPrevious' not in row['edit'] for row in original['data']['shots'])
        assert shot['frameSuggestion']['modelId'] == 'vision-fixture'
        assert all((row['frameSuggestion'] is None) == bool(model_failure) for row in other_shots)
        assert len(requests) == (2 if model_failure else 3)
        representative = shot['measured']['representative']['assetId']
        assert client.get(path + '/assets/' + representative + '/content').content == jpg.getvalue()
        deletion = client.post(path + '/asset-delete-preview', json=dict(assetIds=[asset, representative],
                                                                          clearHistory=True))
        deletion.raise_for_status()
        assert deletion.json()['canDelete'] is False
        assert [entry['used'] for entry in deletion.json()['usage']] == [True, True]

        user_edit = deepcopy(original)
        user_edit['data']['shots'][0]['edit'].update(startPts=1, endPts=7, description='User correction')
        for index in (0, 1):
            invalid = deepcopy(user_edit)
            invalid['data']['shots'][index]['edit']['joinPrevious'] = True
            command('editor.save', dict(document=invalid), version(original), status=422)
        assert command('editor.save', dict(document=user_edit), version(original))['status'] == 'applied'
        agent = AgentTools(CreationProjects(local), generation=None, configs=configs)
        turn = uuid4()
        discovered = asyncio.run(agent.execute(project_id, turn, session, 'discover-shot', 'read_project', {}, [], None))
        current, = discovered['project']['editorDocuments']
        assert current['data']['shots'][0]['edit']['description'] == 'User correction'
        assert 'editor.save' in discovered['commands']
        help_result = asyncio.run(agent.execute(project_id, turn, session, 'help-shot', 'command_schema',
            dict(type='editor.save'), [], None))
        assert help_result['command'] == 'editor.save'
        agent_edit = deepcopy(current)
        agent_edit['data']['shots'][0]['edit']['description'] += ' and Agent review'
        agent_edit['data']['shots'][2]['edit']['joinPrevious'] = True
        response = asyncio.run(agent.execute(project_id, turn, session, 'save-shot', 'execute_command',
            dict(type='editor.save', payload=dict(document=agent_edit), expectedVersions=version(current)), [], None))
        assert response['status'] == 'applied', response
        stale = command('editor.save', dict(document=user_edit), version(original))
        assert stale['issues'][0]['code'] == 'revision_conflict'
        client.delete('/api/creation/sessions/' + session).raise_for_status()
        reopened = client.post(path + '/open').json()['editorDocuments'][0]
        updated, *remaining = reopened['data']['shots']
        expected_remaining = deepcopy(other_shots)
        expected_remaining[1]['edit']['joinPrevious'] = True
        assert remaining == expected_remaining
        assert updated['measured'] == shot['measured']
        assert updated['frameSuggestion'] == shot['frameSuggestion']
        assert updated['edit'] == dict(startPts=1, endPts=7, description='User correction and Agent review')
        tampered = deepcopy(reopened)
        tampered['data']['shots'][0]['frameSuggestion']['subject'] = 'Overwritten'
        rejected = command('editor.save', dict(document=tampered), version(reopened))
        assert rejected['issues'][0]['code'] == 'shot_evidence_immutable'
        assert client.post(route, json=dict(modelConfigId=model['id'])).json() == reopened
        assert len(calls) == 1
        assert len(requests) == (2 if model_failure else 3)


def test_cancellation_keeps_scan_files_and_slot_until_worker_stops(monkeypatch):
    async def run():
        service = creation_shots.CreationShots(None, None)
        monkeypatch.setattr(service, 'get', lambda *_: None)
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        finish = Event()
        directories = []

        def scan(_project, _asset, _session, directory):
            directories.append(directory)
            loop.call_soon_threadsafe(started.set)
            assert finish.wait(timeout=5)
            (directory / 'last-frame.jpg').write_bytes(b'test')

        monkeypatch.setattr(service, '_inspect', scan)
        task = asyncio.create_task(service.create(uuid4(), uuid4(), str(uuid4())))
        try:
            await asyncio.wait_for(started.wait(), timeout=5)
            task.cancel()
            await asyncio.sleep(0)
            assert directories[0].is_dir()
            with pytest.raises(ProjectError, match='正在分析') as rejection:
                await service.create(uuid4(), uuid4(), str(uuid4()))
            assert rejection.value.code == 'shot_analysis_busy'
        finally:
            finish.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert not directories[0].exists()
        assert not service.analysis_slot.locked()

    asyncio.run(run())
