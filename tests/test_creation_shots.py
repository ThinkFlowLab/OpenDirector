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
from opendirector.domain.creation.commands import parse_command
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector_api.main import create_app


@requires_ffmpeg()
@pytest.mark.parametrize('model_failure', [None, 'rate-limit', 'malformed-content', 'invalid-json', 'unavailable', 'detect-only'],
                         ids=['model-ok', 'provider-429', 'bad-provider-content', 'bad-description', 'provider-503', 'detect-only'])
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
    during_inference = None
    rate_limited = False

    def model_response(request):
        payload = json.loads(request.content)
        assert payload['model'] == 'vision-fixture'
        requests.append(payload)
        if during_inference is not None:
            during_inference()
        if rate_limited or (len(requests) == 2 and model_failure == 'rate-limit'):
            return httpx.Response(429, json={'error': {'code': 'rate_limit'}})
        description = json.dumps(dict(subject='Red square', scene='Plain frame', framing='Full frame'))
        content = [{'text': description}] if len(requests) == 2 and model_failure == 'malformed-content' else description
        if len(requests) == 2 and model_failure == 'unavailable':
            return httpx.Response(503)
        if len(requests) == 2 and model_failure == 'invalid-json':
            content = 'one unstructured sentence'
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
        resume = route + '/suggestions'
        selected_model = dict(modelConfigId=model['id'])
        assert client.post(resume, json=selected_model).status_code == 404
        denied = client.post(route, json={}, headers={'X-OpenDirector-Session': str(uuid4())})
        assert denied.status_code == 409 and not calls
        detect_only = model_failure == 'detect-only'
        if detect_only:
            image_handle = str(uuid4())
            client.put(path + '/uploads/' + image_handle, content=jpg.getvalue(), headers={
                'Content-Type': 'application/octet-stream', 'X-Asset-Name': 'other.jpg',
            }).raise_for_status()
            other_image = command('asset.import', dict(uploadHandle=image_handle, name='other.jpg',
                                                       expectedKind='image'))['changed'][0]['id']

            def reference(asset_id):
                saved_asset = client.get(f'{path}/assets/{asset_id}').raise_for_status().json()
                return dict(assetId=asset_id, revision=saved_asset['revision'],
                            fingerprint=saved_asset['fingerprint'], kind=saved_asset['kind'])

            synthetic = dict(id=str(uuid4()), projectId=str(project_id), kind='shot_breakdown', data=dict(
                source=reference(asset), timeBase='1/24', originPts=0, durationPts=24, shots=[
                    dict(id='shot-0001', measured=dict(startPts=0, endPts=24, representativePts=12,
                                                      representative=reference(other_image)),
                         edit=dict(startPts=0, endPts=24)),
                ]))
            operation = dict(type='editor.create', payload=dict(document=synthetic))
            for kind, payload in (('editor.create', operation['payload']),
                                  ('creation.batch', dict(operations=[operation]))):
                rejected = command(kind, payload)
                assert rejected['status'] == 'rejected'
                assert rejected['issues'][0]['code'] == 'role_restricted'
            assert client.get(route).json() is None
        created = client.post(route, json={} if detect_only else selected_model)
        assert created.status_code == 200, created.text
        stop_header = 'X-OpenDirector-Shot-Stop'
        expected_stop = {'rate-limit': 'rate_limited', 'malformed-content': 'invalid_response',
                         'invalid-json': 'invalid_response', 'unavailable': 'model_error'}
        assert created.headers.get(stop_header) == expected_stop.get(model_failure)
        original = created.json()
        assert original['data']['originPts'] == 900
        assert original['data']['source']['assetId'] == asset
        shot, *other_shots = original['data']['shots']
        assert len(other_shots) == 2
        assert all(not {'joinPrevious', 'cuts'}.intersection(row['edit']) for row in original['data']['shots'])
        if detect_only:
            assert shot['frameSuggestion'] is None
        else:
            assert shot['frameSuggestion']['modelId'] == 'vision-fixture'
        assert all((row['frameSuggestion'] is None) == bool(model_failure) for row in other_shots)
        initial_calls = 0 if detect_only else 2 if model_failure else 3
        assert len(requests) == initial_calls
        representative = shot['measured']['representative']['assetId']
        assert client.get(path + '/assets/' + representative + '/content').content == jpg.getvalue()
        deletion = client.post(path + '/asset-delete-preview', json=dict(assetIds=[asset, representative],
                                                                          clearHistory=True))
        deletion.raise_for_status()
        assert deletion.json()['canDelete'] is False
        assert [entry['used'] for entry in deletion.json()['usage']] == [True, True]

        user_edit = deepcopy(original)
        cuts = [dict(startPts=4, description='Right of the missed cut')]
        user_edit['data']['shots'][0]['edit'].update(startPts=1, endPts=7, description='User correction', cuts=cuts)
        if detect_only:
            for invalid_ticks in ([1], [7], [5, 4], [4, 4], [4.25]):
                invalid = deepcopy(user_edit)
                invalid['data']['shots'][0]['edit']['cuts'] = [dict(startPts=pts) for pts in invalid_ticks]
                command('editor.save', dict(document=invalid), version(original), status=422)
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
        assert updated['edit'] == dict(startPts=1, endPts=7, description='User correction and Agent review', cuts=cuts)
        tampered = deepcopy(reopened)
        tampered['data']['shots'][0]['frameSuggestion'] = dict(modelId='fake', subject='Overwritten',
                                                                scene='Fake', framing='Fake')
        rejected = command('editor.save', dict(document=tampered), version(reopened))
        assert rejected['issues'][0]['code'] == 'shot_evidence_immutable'
        assert client.post(route, json=dict(modelConfigId=model['id'])).json() == reopened
        assert len(calls) == 1
        assert len(requests) == initial_calls
        assert client.post(resume, json={}).status_code == 422
        denied = client.post(resume, json=selected_model, headers={'X-OpenDirector-Session': str(uuid4())})
        assert denied.status_code == 409 and denied.json()['code'] == 'session_expired'
        assert len(requests) == initial_calls
        if model_failure == 'rate-limit':
            rate_limited = True
            stopped = client.post(resume, json=selected_model)
            assert stopped.json() == reopened
            assert stopped.headers[stop_header] == 'rate_limited'
            assert len(requests) == initial_calls + 1
            rate_limited = False
        if detect_only:
            def expire_after_dispatch():
                nonlocal during_inference
                during_inference = None
                with local.transaction() as db:
                    db.execute('UPDATE sessions SET expires=0 WHERE id=?', (session,))

            during_inference = expire_after_dispatch
            interrupted = client.post(resume, json=selected_model)
            assert interrupted.status_code == 409 and interrupted.json()['code'] == 'shot_suggestions_interrupted'
            assert len(requests) == 1
            assert client.post(path + '/open').json()['editorDocuments'][0] == reopened
        calls_before_recovery = len(requests)

        def save_during_inference():
            nonlocal during_inference
            during_inference = None
            concurrent = deepcopy(reopened)
            concurrent['data']['shots'][0]['edit']['description'] = 'Edited during inference'
            edit = parse_command(dict(commandId=uuid4(), projectId=project_id, type='editor.save',
                                      payload=dict(document=concurrent), expectedVersions=version(reopened)))
            assert CreationProjects(local).execute(edit, session=session).status == 'applied'

        during_inference = save_during_inference
        if detect_only:
            monkeypatch.setattr(creation_shots, 'MAX_DESCRIBED_SHOTS', 2)
        resumed = client.post(resume, json=selected_model)
        assert resumed.status_code == 200, resumed.text
        assert stop_header not in resumed.headers
        if detect_only:
            assert [bool(s['frameSuggestion']) for s in resumed.json()['data']['shots']] == [True, True, False]
            resumed = client.post(resume, json=selected_model)
            resumed.raise_for_status()
        completed = resumed.json()
        after = completed['data']['shots']
        assert [s['measured'] for s in after] == [s['measured'] for s in reopened['data']['shots']]
        expected_edits = [deepcopy(s['edit']) for s in reopened['data']['shots']]
        if model_failure:
            expected_edits[0]['description'] = 'Edited during inference'
        assert [s['edit'] for s in after] == expected_edits
        assert all(s['frameSuggestion']['modelId'] == 'vision-fixture' for s in after)
        missing_ids = [s['id'] for s in reopened['data']['shots'] if s['frameSuggestion'] is None]
        sent_ids = [r['messages'][1]['content'][0]['text'].split(':')[0].split()[-1] for r in requests[calls_before_recovery:]]
        assert sent_ids == missing_ids
        for old, new in zip(reopened['data']['shots'], after, strict=True):
            if old['frameSuggestion']:
                assert old['frameSuggestion'] == new['frameSuggestion']
        assert client.post(resume, json=selected_model).json() == completed
        assert client.get(route).json() == completed
        assert len(requests) == calls_before_recovery + len(missing_ids)
        assert len(calls) == 1


def test_slow_model_leaves_detector_available_to_another_project(monkeypatch):
    async def run():
        service = creation_shots.CreationShots(None, None)
        first, second, asset, session = uuid4(), uuid4(), uuid4(), str(uuid4())
        model_started, release_model = asyncio.Event(), asyncio.Event()
        monkeypatch.setattr(service, 'get', lambda *_: None)
        monkeypatch.setattr(service, '_model', lambda _: object())
        monkeypatch.setattr(service, '_inspect', lambda *_: (None, {'shots': []}))
        monkeypatch.setattr(service, '_save_detection', lambda project_id, *_: project_id)

        async def slow_description(document, *_):
            model_started.set()
            await release_model.wait()
            return document, None

        monkeypatch.setattr(service, '_describe_missing', slow_description)
        pending = asyncio.create_task(service.create(first, asset, session, model_config_id=uuid4()))
        try:
            await asyncio.wait_for(model_started.wait(), timeout=5)
            assert await asyncio.wait_for(service.create(second, asset, session), timeout=5) == (second, None)
            with pytest.raises(ProjectError) as busy:
                await service.fill_missing(first, asset, session, model_config_id=uuid4(), language='en-US')
            assert busy.value.code == 'shot_analysis_busy'
        finally:
            release_model.set()
            assert await pending == (first, None)

    asyncio.run(run())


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


def _pause_after_two_staged_frames(repository, project_id, source_id, analysis, directory, session, ready):
    from opendirector.wiring import configure_runtime

    configure_runtime()
    service = creation_shots.CreationShots(CreationProjects(LocalProjects(repository)), None)
    stage = service.assets.stage_output
    count = 0

    def pause(*args, **kwargs):
        nonlocal count
        upload = stage(*args, **kwargs)
        count += 1
        if count == 2:
            ready.set()
            Event().wait(60)
        return upload

    service.assets.stage_output = pause
    source = service.assets.get(project_id, source_id)
    service._save_detection(project_id, source, analysis, directory, session)


@requires_ffmpeg()
@pytest.mark.parametrize('failure', ['staging', 'publication', 'process-exit'])
def test_detection_publishes_all_frames_with_the_document(tmp_path, monkeypatch, failure):
    import multiprocessing
    from uuid import uuid5

    from opendirector.application.creation_tool_assets import CreationToolAssets
    from test_creation_assets import command, import_asset, ref

    project_id, session = uuid4(), str(uuid4())
    local = LocalProjects(tmp_path / 'projects')
    projects = CreationProjects(local)
    projects.execute(command(project_id, name='Shots'))
    projects.open(project_id, session)
    video = tmp_path / 'clip.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=red:s=32x32:r=24:d=1',
                    '-threads', '1', '-c:v', 'mpeg4', str(video)], check=True)
    source, _, _ = import_asset((projects, project_id, session), video.name, video.read_bytes())
    frames = []
    for color in ('red', 'green', 'blue'):
        buffer = BytesIO()
        Image.new('RGB', (16, 16), color).save(buffer, 'JPEG')
        frames.append(buffer.getvalue())

    def scan(_video, directory):
        shots = []
        for index, data in enumerate(frames):
            name = f'{index}.jpg'
            (directory / name).write_bytes(data)
            shots.append(dict(id=f'shot-{index}', startPts=index * 8, endPts=index * 8 + 8,
                              representative=dict(path=name, pts=index * 8 + 4)))
        return dict(source=dict(sha256=source.fingerprint[7:], timeBase='1/24', originPts=0), shots=shots)

    monkeypatch.setattr(creation_shots, 'inspect_video_shots', scan)
    service = creation_shots.CreationShots(projects, None)
    if failure == 'staging':
        frame_id = uuid5(uuid5(source.id, 'reference-shot-breakdown'), 'shot-0:4')
        old_frame = CreationToolAssets(projects).import_file(project_id, frame_id, 'old-name.jpg', frames[0],
                                                             session, sources=(ref(source),))
        changed_id = uuid5(uuid5(source.id, 'reference-shot-breakdown'), 'shot-1:12')
        old_encoding = CreationToolAssets(projects).import_file(project_id, changed_id, 'old-encoding.jpg', frames[0],
                                                                session, sources=(ref(source),))
    before = projects.snapshot(project_id)
    manifest = projects.root / 'Shots' / 'project.json'
    old_manifest = manifest.read_bytes()
    failure_count = 0
    upload_dir = projects.state_dir / 'creation-uploads' / str(project_id)
    retained_uploads = set()

    def fail_second():
        nonlocal failure_count
        failure_count += 1
        if failure_count == 2:
            raise OSError('second frame interrupted')

    if failure == 'process-exit':
        ctx = multiprocessing.get_context('spawn')
        ready = ctx.Event()
        analysis = scan(video, tmp_path)
        worker = ctx.Process(target=_pause_after_two_staged_frames,
            args=(local.repository, project_id, source.id, analysis, tmp_path, session, ready))
        worker.start()
        try:
            assert ready.wait(30)
            assert len(list(upload_dir.glob('*/content'))) == 2
            with pytest.raises(ProjectError) as busy:
                service._save_detection(project_id, source, analysis, tmp_path, session)
            assert busy.value.code == 'shot_analysis_busy'
            assert len(list(upload_dir.glob('*/content'))) == 2
            handle = uuid4()
            other_data = frames[-1]
            writer = service.assets.uploads.begin(project_id, handle, session, 'unrelated.jpg')
            try:
                writer.write(other_data)
                writer.finish()
            finally:
                writer.abort()
            other_content = upload_dir / str(handle) / 'content'
            retained_uploads.add(other_content)
        finally:
            worker.kill()
            worker.join(10)
        assert not worker.is_alive()
        assert worker.exitcode != 0
        assert manifest.read_bytes() == old_manifest
        del frames[1:]
    else:
        with monkeypatch.context() as fault:
            if failure == 'staging':
                stage = service.assets.stage_output

                def interrupt_stage(*args, **kwargs):
                    fail_second()
                    return stage(*args, **kwargs)

                fault.setattr(service.assets, 'stage_output', interrupt_stage)
            else:
                fault.setattr(projects, '_checkpoint', lambda stage: fail_second() if stage == 'asset_installed' else None)
            with pytest.raises(OSError, match='second frame interrupted'):
                asyncio.run(service.create(project_id, source.id, session))
            assert failure_count == 2
            assert manifest.read_bytes() == old_manifest
    if failure == 'staging':
        assert projects.snapshot(project_id) == before
        assert not list(upload_dir.glob('*/content'))
    restarted = creation_shots.CreationShots(CreationProjects(local), None)
    if failure == 'staging':
        discard = restarted.assets.uploads.discard_outputs

        def reject_cleanup_after_publication(*args):
            if restarted.get(project_id, source.id) is not None:
                raise PermissionError('staging locked after successful publication')
            return discard(*args)

        monkeypatch.setattr(restarted.assets.uploads, 'discard_outputs', reject_cleanup_after_publication)
    document, stop_reason = asyncio.run(restarted.create(project_id, source.id, session))
    assert stop_reason is None
    current = restarted.projects.snapshot(project_id)
    assert current.editorDocuments == (document,)
    assert len(current.assets) == len(frames) + 1 + (failure == 'staging')
    assert current.eventCursor == before.eventCursor + 1
    if failure == 'staging':
        assert str(document.data.shots[0].measured.representative.assetId) == old_frame['id']
        assert restarted.assets.get(project_id, old_frame['id']).name == 'old-name.jpg'
        assert str(document.data.shots[1].measured.representative.assetId) != old_encoding['id']
        assert CreationToolAssets(restarted.projects).read_bytes(project_id, old_encoding['id']) == frames[0]
    for shot, expected in zip(document.data.shots, frames, strict=True):
        stream, _ = restarted.assets.open_media(project_id, shot.measured.representative.assetId)
        with stream:
            assert stream.read() == expected
    assert set(upload_dir.glob('*/content')) == retained_uploads
    if failure == 'process-exit':
        assert other_content.read_bytes() == other_data
