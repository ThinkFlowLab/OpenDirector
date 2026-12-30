import asyncio
from hashlib import sha256
import io
import json
from pathlib import Path
import shutil
import subprocess
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import httpx
from PIL import Image
from pydantic import ValidationError
import pytest

from opendirector.application.creation.creation_generation import CreationGeneration
from opendirector.application.media_tools.creation_tool_assets import CreationToolAssets
from opendirector.application.media_tools.tool_tasks import ToolTasks
from opendirector.application.media_tools.tool_video_inputs import video_execution
from opendirector.domain.creation.commands import command_fingerprint, parse_command
from opendirector.domain.creation.generation import InputSnapshot, Job
from opendirector.domain.providers.capabilities import VideoEditRequest, VideoRequest
from opendirector.domain.generation import GenerationError
from opendirector.domain.projects import ProjectError
from opendirector.domain.rule_facts import H3_LORA_NAME_MAX, H3_LORA_PATH_MAX
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.integrations.model_adapters import FastH3VideoEdit, VllmOmniVideo
from opendirector.integrations.providers import GenerationProviders
from opendirector.integrations.vllm_omni import capability_parameters
from opendirector_api.localization import localized_error_for_language
from opendirector_api.main import create_app
from capabilities import requires_ffmpeg
from generation_helpers import command as generation_command, new_project, prepared, settled
from fake_omni_h3 import FakeOmni
from test_vllm_omni_h3 import H3


pytestmark = pytest.mark.cpu

SELF_HOSTED = {'connection_type': 'self_hosted', 'protocol': 'vllm_omni', 'auth_mode': 'bearer'}
PIKA = '/models/pika/pika_h3_flex_turbo_4step_ref2va.safetensors'
PIKA_WEIGHTS = {'partition': 'ref2va', 'lora': [{'name': 'pika-4step', 'path': PIKA, 'scale': 1.0}],
                'numInferenceSteps': 4, 'flowShift': 12.0, 'audioFlowShift': 3.0}
TURBO = '/models/lightx2v/minimax_h3_fl2v_turbo_4step_v1.0_768p.safetensors'
TURBO_WEIGHTS = {'partition': 'fl2va', 'lora': [{'name': 'turbo-4step', 'path': TURBO, 'scale': 1.0}],
                 'numInferenceSteps': 4, 'flowShift': 6.0, 'audioFlowShift': 3.0}


@pytest.fixture
def project(tmp_path):
    store, pid, session = new_project(tmp_path, 'H3 weights')
    return store, pid, session, ModelConfigs(store.local.repository)


def picture(project):
    store, pid, session, _ = project
    image = io.BytesIO()
    Image.new('RGB', (320, 320)).save(image, 'PNG')
    return CreationToolAssets(store).import_file(str(pid), str(uuid4()), 'subject.png', image.getvalue(), session)['id']


def submit(project, config, **kwargs):
    store, pid, session, configs = project
    manager = CreationGeneration(store, configs)
    task, _, _ = prepared(manager, (store, pid, session), config, **kwargs)
    return manager, task


def sent(project, config, task):
    store, _, _, configs = project
    server = FakeOmni(b'mp4')
    providers = GenerationProviders(CreationGeneration(store, configs).store, httpx.MockTransport(server), poll_interval=0)

    async def submitted(_):
        pass

    assert asyncio.run(providers.generate(configs.resolve(config['id'], 'video'), task, submitted)) == ('mp4', b'mp4')
    [(fields, files)] = server.posts
    return fields, files


def test_unset_weights_keep_every_native_and_fasth3_request_field(project):
    configs = project[3]
    native = configs.save('video', H3['url'], H3['modelId'], 'token', **SELF_HOSTED)
    _, task = submit(project, native, prompt='A lighthouse at dusk')
    assert 'h3Weights' not in task['parameters'] and 'seed' not in task['parameters']
    assert sent(project, native, task) == ({
        'model': 'MiniMaxAI/MiniMax-H3', 'prompt': 'A lighthouse at dusk', 'fps': '24', 'num_frames': '120',
        'extra_params': '{"task": "t2va", "aspect_ratio": "16:9"}'}, [])

    fast = configs.save('video', H3['url'], 'FastH3-Omni', 'token', **SELF_HOSTED)
    _, task = submit(project, fast, prompt='Waves on the shore', parameters={'videoMode': 'reference', 'seed': 7})
    assert 'h3Weights' not in task['parameters']
    assert sent(project, fast, task) == ({
        'model': 'FastH3-Omni', 'prompt': 'Waves on the shore', 'size': '832x480', 'fps': '24', 'num_frames': '120',
        'num_inference_steps': '8', 'guidance_scale': '1', 'seed': '7',
        'extra_params': '{"task": "ref2va", "audio_flow_shift": 3}', '_multipart': '1'}, [])


@pytest.mark.parametrize('model', [H3['modelId'], 'FastH3-Omni'])
def test_reopened_weights_apply_lora_defaults_without_rewriting_the_file(project, model):
    configs = project[3]
    config = configs.save('video', H3['url'], model, 'token', **SELF_HOSTED)
    stored = json.loads(configs.path.read_text())
    entry = next(item for item in stored['models'] if item['id'] == config['id'])
    adapter = {'name': 'style', 'path': 'style.safetensors'}
    entry['videoWeights'] = {'lora': [adapter], 'numInferenceSteps': None, 'delivery': 'request'}
    configs.path.write_text(json.dumps(stored))
    original = configs.path.read_bytes()
    reopened = next(item for item in configs.list() if item['id'] == config['id'])
    _, task = submit(project, reopened, parameters={'videoMode': 'reference'}, references=[picture(project)])
    expected = {'lora': [{**adapter, 'scale': 1.0}]}
    assert reopened['videoWeights'] == configs.resolve(config['id'], 'video')['videoWeights'] == expected
    assert task['parameters']['h3Weights'] == {'id': task['parameters']['h3Weights']['id'], **expected}
    fields, _ = sent(project, reopened, task)
    assert json.loads(fields['lora']) == expected['lora'][0]
    assert configs.path.read_bytes() == original


def test_accepted_job_freezes_declared_weights_and_sends_only_them(project):
    configs = project[3]
    config = configs.save('video', H3['url'], H3['modelId'], 'token', video_weights=PIKA_WEIGHTS, **SELF_HOSTED)
    assert config['videoWeights'] == PIKA_WEIGHTS
    manager, task = submit(project, config, parameters={'videoMode': 'reference'}, references=[picture(project)])
    frozen = task['parameters']['h3Weights']
    assert frozen == {'id': frozen['id'], **PIKA_WEIGHTS} and frozen['id'].startswith('sha256:')
    job = manager.get_job(project[1], task['id'])
    assert job.execution.numInferenceSteps == 4

    configs.save('video', H3['url'], H3['modelId'], 'token', config['id'], video_weights=None, weights_supplied=True, **SELF_HOSTED)
    fields, _ = sent(project, config, task)
    assert json.loads(fields['lora']) == {'name': 'pika-4step', 'path': PIKA, 'scale': 1.0}
    assert (fields['num_inference_steps'], fields['flow_shift']) == ('4', '12.0')
    assert json.loads(fields['extra_params']) == {'task': 'ref2va', 'audio_flow_shift': 3.0}


@pytest.mark.parametrize('partition,task', [('fl2va', 't2va'), ('ref2va', 'ref2va')])
def test_fixed_pika_flex_declarations_leave_the_adapter_and_sampler_to_the_server(project, partition, task):
    weights = {'partition': partition, 'tasks': [task], 'numInferenceSteps': 6, 'flowShift': 12, 'audioFlowShift': 3}
    config = project[3].save('video', H3['url'], H3['modelId'], 'token', video_weights=weights, **SELF_HOSTED)
    options = {'parameters': {'videoMode': 'reference'}, 'references': [picture(project)]} if task == 'ref2va' else {}
    manager, accepted = submit(project, config, **options)
    assert manager.get_job(project[1], accepted['id']).execution.numInferenceSteps == 6
    fields, _ = sent(project, config, accepted)
    assert 'lora' not in fields and 'sampler' not in fields
    assert (fields['num_inference_steps'], fields['flow_shift']) == ('6', '12.0')
    assert json.loads(fields['extra_params']) == {'task': task, 'audio_flow_shift': 3.0,
                                                 **({'aspect_ratio': '16:9'} if task == 't2va' else {})}


def test_one_adapter_per_connection_and_server_merged_weights_send_no_lora(project):
    from opendirector.integrations.vllm_omni import generation_fields
    style = {'name': 'style', 'path': '/models/style.safetensors', 'scale': 0.8}
    character = {'name': 'character', 'path': '/models/character.safetensors', 'scale': 0.6}
    with pytest.raises(ProjectError) as failure:
        project[3].save('video', H3['url'], H3['modelId'], 'token', video_weights={'lora': [style, character]}, **SELF_HOSTED)
    assert failure.value.code == 'h3_weights_invalid'
    fields, extra = generation_fields({'duration': 5, 'h3Weights': {'id': 'x', 'lora': [style], 'sampler': 'euler'}}, 'reference', has_images=True)
    assert json.loads(fields['lora']) == style and extra == {'task': 'ref2va', 'sampler': 'euler'}
    fields, _ = generation_fields({'duration': 5, 'h3Weights': {
        'id': 'x', 'delivery': 'server_merged', 'lora': [style], 'numInferenceSteps': 8}}, 'first_frame')
    assert 'lora' not in fields and fields['num_inference_steps'] == 8


def test_recovery_refuses_a_job_whose_weights_changed(project):
    store, pid, _, configs = project
    config = configs.save('video', H3['url'], H3['modelId'], 'token', video_weights=PIKA_WEIGHTS, **SELF_HOSTED)
    manager, task = submit(project, config, parameters={'videoMode': 'reference'}, references=[picture(project)])
    configs.save('video', H3['url'], H3['modelId'], 'token', config['id'],
                 video_weights={**PIKA_WEIGHTS, 'numInferenceSteps': 6}, **SELF_HOSTED)
    asyncio.run(manager.recover(pid, task['id']))
    assert not manager.jobs
    job = store.snapshot(pid).jobs[-1]
    assert (job.status, job.recovery, job.resumeAllowed) == ('interrupted', 'review', False)


@requires_ffmpeg()
def test_a_result_is_not_adopted_after_the_connection_changed_weights(project, tmp_path):
    store, pid, session, configs = project
    clip = tmp_path / 'clip.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=64x48:d=0.5', '-pix_fmt', 'yuv420p', str(clip)], check=True)
    config = configs.save('video', H3['url'], H3['modelId'], 'token', video_weights=PIKA_WEIGHTS, **SELF_HOSTED)

    async def run(weights):
        manager = CreationGeneration(store, configs)
        manager.provider = GenerationProviders(manager.store, httpx.MockTransport(FakeOmni(clip.read_bytes())), poll_interval=0)
        task, pinned, private = prepared(manager, (store, pid, session), config, parameters={'videoMode': 'reference'}, references=[picture(project)])
        configs.save('video', H3['url'], H3['modelId'], 'token', config['id'], video_weights=weights, weights_supplied=True, **SELF_HOSTED)
        manager._launch(task, pinned, private)
        await settled(manager)
        await manager.close()
        return manager.get_job(pid, task['id'])

    for weights, adopted in ((PIKA_WEIGHTS, True), ({**PIKA_WEIGHTS, 'numInferenceSteps': 6}, False)):
        job = asyncio.run(run(weights))
        spec = next(spec for spec in store.snapshot(pid).generationSpecs if spec.id == job.inputSnapshot.spec.id)
        result = next(result for result in store.snapshot(pid).results if result.jobId == job.id)
        assert job.status == 'succeeded' and (spec.currentResultId == result.id) is adopted


@requires_ffmpeg()
@pytest.mark.parametrize('accepted,changed,kept', [
    (None, {'partition': 'fl2va'}, True),
    (None, {'partition': 'ref2va'}, True),
    (TURBO_WEIGHTS, {**TURBO_WEIGHTS, 'tasks': ['t2va']}, True),
    (TURBO_WEIGHTS, {**TURBO_WEIGHTS, 'partition': 'ref2va'}, True),
    (TURBO_WEIGHTS, {**TURBO_WEIGHTS, 'numInferenceSteps': 6}, False),
], ids=['partition', 'partition-drops-task', 'tasks-drop-task', 'partition-moves', 'weights'])
def test_an_accepted_h3_job_keeps_the_declaration_it_was_accepted_with(project, tmp_path, accepted, changed, kept):
    store, pid, session, configs = project
    clip = tmp_path / 'clip.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=64x48:d=1', '-pix_fmt', 'yuv420p', str(clip)], check=True)
    config = configs.save('video', H3['url'], H3['modelId'], 'token', video_weights=accepted, **SELF_HOSTED)
    server = FakeOmni(clip.read_bytes())

    async def run():
        manager = CreationGeneration(store, configs)
        manager.provider = GenerationProviders(manager.store, httpx.MockTransport(server), poll_interval=0)
        task, _, _ = prepared(manager, (store, pid, session), config, parameters={'videoMode': 'first_frame'},
                              references=[picture(project)], roles=['first_frame'])
        configs.save('video', H3['url'], H3['modelId'], 'token', config['id'], video_weights=changed, **SELF_HOSTED)
        await manager.recover(pid, task['id'], wait=True)
        await manager.close()
        return manager.get_job(pid, task['id'])

    job = asyncio.run(run())
    if kept:
        assert job.status == 'succeeded', job.errorDetails
        [(fields, _)] = server.posts
        assert json.loads(fields['extra_params'])['task'] == 'fl2va'
        assert ('lora' in fields, fields.get('num_inference_steps')) == ((True, '4') if accepted else (False, None))
    else:
        assert (job.status, job.recovery, server.posts) == ('interrupted', 'review', [])


def test_h3_video_tools_send_the_declared_weights(monkeypatch):
    calls = []

    async def job(self, config, fields, files, submitted):
        calls.append(fields)

    monkeypatch.setattr(VllmOmniVideo, '_job', job)
    monkeypatch.setattr(VllmOmniVideo, '_conformed', classmethod(lambda cls, source, *_: source))
    monkeypatch.setattr(FastH3VideoEdit, '_source_still', classmethod(lambda cls, source, mask: b'still'))
    monkeypatch.setattr(FastH3VideoEdit, '_last_edited_frame', classmethod(lambda cls, clip, end: b'last'))
    native = {'modelId': H3['modelId'], 'videoWeights': TURBO_WEIGHTS}
    asyncio.run(VllmOmniVideo().video(native, VideoRequest(prompt='test', seconds=5, first_frame=b'image')))
    asyncio.run(VllmOmniVideo().edit_video(native, VideoEditRequest(prompt='test', source=b'video', seconds=5, width=1344, height=768)))
    for fields in calls:
        assert json.loads(fields['lora']) == TURBO_WEIGHTS['lora'][0]
        assert (fields['num_inference_steps'], fields['flow_shift']) == ('4', '6.0')
        assert json.loads(fields['extra_params'])['audio_flow_shift'] == 3.0
    assert capability_parameters(*VllmOmniVideo.edit_parameters(5, 1344, 768, TURBO_WEIGHTS))['lora'] == calls[1]['lora']
    calls.clear()
    style = {'name': 'style', 'path': '/models/style.safetensors', 'scale': 0.7}
    asyncio.run(FastH3VideoEdit().edit_video({'modelId': 'FastH3-Omni', 'videoWeights': {'lora': [style]}},
                                             VideoEditRequest(prompt='test', source=b'video', seconds=5, width=1344, height=768)))
    assert json.loads(calls[0]['lora']) == style and calls[0]['num_inference_steps'] == '8'


@requires_ffmpeg()
@pytest.mark.parametrize('accepted,changed,kept', [
    (TURBO_WEIGHTS, None, True),
    (TURBO_WEIGHTS, {**TURBO_WEIGHTS, 'numInferenceSteps': 6}, False),
    (None, {'partition': 'fl2va'}, True),
    (TURBO_WEIGHTS, {**TURBO_WEIGHTS, 'tasks': ['t2va', 'fl2va']}, True),
    (None, {'partition': 'ref2va'}, True),
    (TURBO_WEIGHTS, {**TURBO_WEIGHTS, 'tasks': ['t2va']}, True),
], ids=['unchanged', 'weights', 'partition', 'tasks', 'partition-drops-task', 'tasks-drop-task'])
def test_an_accepted_h3_tool_task_keeps_the_weights_it_was_accepted_with(project, tmp_path, accepted, changed, kept):
    store, pid, session, configs = project
    clip = tmp_path / 'clip.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=64x48:d=1', '-pix_fmt', 'yuv420p', str(clip)], check=True)
    config = configs.save('video', H3['url'], H3['modelId'], 'token', video_weights=accepted, **SELF_HOSTED)
    server = FakeOmni(clip.read_bytes())
    source = picture(project)

    async def run():
        tools = ToolTasks(store.local, configs, CreationToolAssets(store), transport=httpx.MockTransport(server),
                          poll_interval=0, projects=store)
        tools.limit = asyncio.Semaphore(0)
        try:
            task = await tools.submit(str(pid), {'id': str(uuid4()), 'tool': 'dynamic-poster', 'sourceAssetIds': [source],
                                                 'parameters': {'prompt': 'neon'}}, session)
            assert task['modelSnapshots']['video.first_frame'].get('videoWeights') == accepted
            if changed:
                configs.save('video', H3['url'], H3['modelId'], 'token', config['id'], video_weights=changed, **SELF_HOSTED)
            tools.limit.release()
            await asyncio.gather(*tools.jobs.values())
            return tools.get(str(pid), task['id'])
        finally:
            await tools.close()

    task = asyncio.run(run())
    assert task['status'] == ('succeeded' if kept else 'failed'), task['error']
    if kept:
        [(fields, _)] = server.posts
        sent = {key: json.loads(fields[key]) if key == 'lora' else fields[key] for key in ('lora', 'num_inference_steps') if key in fields}
        assert sent == ({'lora': TURBO_WEIGHTS['lora'][0], 'num_inference_steps': '4'} if accepted else {})
    else:
        assert '模型配置已变化' in task['error'] and server.posts == []


def test_an_accepted_tool_task_finds_its_connection_by_id_for_every_capability(project):
    from opendirector.domain.providers.capability_messages import MissingToolModelError
    store, _, _, configs = project
    image = configs.save('image', 'http://fixture.invalid/v1', 'Qwen/Qwen-Image-2.1', '', connection_type='self_hosted', protocol='openai')
    tools = ToolTasks(store.local, configs, CreationToolAssets(store), projects=store)
    assert tools._model('image.edit', image['id'], accepted=True)[0] == tools._model('image.edit', image['id'])[0]
    configs.delete(image['id'])
    for accepted in (False, True):
        with pytest.raises(MissingToolModelError):
            tools._model('image.edit', image['id'], accepted=accepted)


def test_fasth3_weights_carry_ordinary_lora_on_its_fixed_schedule(project):
    configs = project[3]
    adapter = {'name': 'style', 'path': '/models/style.safetensors', 'scale': 0.7}
    with pytest.raises(ProjectError) as failure:
        configs.save('video', H3['url'], 'FastH3-Omni', 'token', video_weights={'lora': [adapter], 'numInferenceSteps': 4}, **SELF_HOSTED)
    assert failure.value.code == 'h3_weights_fasth3_sampling'
    fast = configs.save('video', H3['url'], 'FastH3-Omni', 'token', video_weights={'lora': [adapter]}, **SELF_HOSTED)
    stored = json.loads(configs.path.read_text())
    entry = next(item for item in stored['models'] if item['id'] == fast['id'])
    entry['videoWeights'] = {'lora': [adapter], 'numInferenceSteps': 4}
    configs.path.write_text(json.dumps(stored))
    assert configs.resolve(fast['id'], 'video')['videoWeights'] == entry['videoWeights']
    store, _, session, _ = project
    refused = CreationGeneration(store, configs).prepare(
        generation_command(project[:3], fast, parameters={'videoMode': 'reference', 'seed': 7}), session=session)
    assert refused.status == 'rejected' and refused.issues[0].code == 'h3_weights_fasth3_sampling'
    entry['videoWeights'] = {'lora': [adapter]}
    configs.path.write_text(json.dumps(stored))
    _, task = submit(project, fast, parameters={'videoMode': 'reference', 'seed': 7})
    fields, _ = sent(project, fast, task)
    assert json.loads(fields['lora']) == adapter
    assert (fields['num_inference_steps'], fields['guidance_scale']) == ('8', '1')
    assert json.loads(fields['extra_params']) == {'task': 'ref2va', 'audio_flow_shift': 3}


def test_weights_are_stored_per_model_and_refused_outside_h3(tmp_path):
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': 'session'}
    connection = {'kind': 'video', 'url': H3['url'], 'apiKey': 'token', 'connectionType': 'self_hosted', 'protocol': 'vllm_omni'}
    with TestClient(create_app(LocalProjects(tmp_path)), headers=headers) as client:
        created = client.post('/api/model-configs', json={**connection, 'modelId': H3['modelId'], 'videoWeights': PIKA_WEIGHTS})
        assert created.status_code == 200, created.text
        assert created.json()['videoWeights'] == PIKA_WEIGHTS
        edited = client.patch(f"/api/model-configs/{created.json()['id']}", json={**connection, 'modelId': H3['modelId'], 'apiKey': ''})
        assert edited.json()['videoWeights'] == PIKA_WEIGHTS
        base = client.post('/api/model-configs/batch', json={**connection, 'url': 'http://other-gpu:8000/v1', 'modelIds': [H3['modelId'], 'FastH3-Omni']})
        assert [set(item) & {'videoWeights'} for item in base.json()] == [set(), set()]
        shared = client.post('/api/model-configs/batch', json={**connection, 'modelIds': [H3['modelId'], 'FastH3-Omni'], 'videoWeights': PIKA_WEIGHTS})
        assert shared.status_code == 422 and shared.json()['code'] == 'h3_weights_single_model'
        for model, weights, code in (('demo-video', PIKA_WEIGHTS, 'h3_weights_connection'),
                                     (H3['modelId'], {**PIKA_WEIGHTS, 'lora': [{'name': 'x', 'path': ' ', 'scale': 1}]}, None)):
            refused = client.post('/api/model-configs', json={**connection, 'modelId': model, 'videoWeights': weights})
            assert refused.status_code in {400, 422}
            if code:
                assert refused.json()['code'] == code
        cleared = client.patch(f"/api/model-configs/{created.json()['id']}", json={**connection, 'modelId': H3['modelId'], 'apiKey': '', 'videoWeights': None})
        assert 'videoWeights' not in cleared.json()
    for code in ('h3_weights_invalid', 'h3_weights_connection', 'h3_weights_fasth3_sampling', 'h3_weights_single_model'):
        english = localized_error_for_language('en-US', chinese='中文', status=422, code=code)
        assert 'H3' in english or 'FastH3' in english
        assert localized_error_for_language('zh-CN', chinese='中文', status=422, code=code) == '中文'


def test_saved_native_h3_jobs_and_submissions_keep_their_fingerprints(project, tmp_path):
    def digest(data):
        return sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

    store, pid, _, configs = project
    native = configs.save('video', H3['url'], H3['modelId'], 'token', **SELF_HOSTED)
    weighted = configs.save('video', 'http://other-gpu:8000/v1', H3['modelId'], 'token', video_weights=TURBO_WEIGHTS, **SELF_HOSTED)
    for config in (native, weighted):
        submit(project, config, prompt='A lighthouse at dusk')
    reopened = CreationProjects(LocalProjects(tmp_path))
    jobs = reopened.snapshot(pid).jobs
    assert [('h3Weights' in job.adapterParameters) for job in jobs] == [False, True]
    for job in jobs:
        saved = job.model_dump(mode='json')
        assert 'seed' not in saved['inputSnapshot']['spec']['parameters'] and 'h3Weights' not in json.dumps(saved['inputSnapshot'])
        canonical = json.loads(json.dumps(saved['inputSnapshot']))
        del canonical['spec']['revision'], canonical['spec']['currentResultId']
        for reference in canonical['references']:
            for key in ('name', 'sourceTitle'):
                reference.pop(key, None)
            reference['asset'].pop('revision')
        assert job.inputFingerprint == digest(canonical) == InputSnapshot.model_validate(saved['inputSnapshot']).fingerprint()
        saved['inputSnapshot']['spec']['parameters']['seed'] = 7
        with pytest.raises(ValidationError, match='fingerprint'):
            Job.model_validate(saved)
    submissions = [record for record in reopened.records(pid) if record.command.type == 'generation.submit']
    assert len(submissions) == 2
    for record in submissions:
        recorded = record.command.model_dump(mode='json')
        assert set(recorded['payload']) == {'specId', 'expectedSpecRevision', 'originItemId', 'previousJobId',
                                            'adoptionPolicy', 'batchId', 'showAdditionalResult'}
        assert record.receipt.inputFingerprint == command_fingerprint(parse_command(recorded)) == digest(recorded)


def test_only_the_fields_a_request_carries_change_the_weights_identity():
    from opendirector.domain.providers.h3_weights import frozen_video_weights, video_weights_id
    assert video_weights_id(None) is None
    assert video_weights_id({'partition': 'ref2va'}) is None and video_weights_id({'partition': 'fl2va', 'tasks': ['t2va']}) is None
    assert frozen_video_weights({'videoWeights': {'partition': 'ref2va'}}) == {'partition': 'ref2va'}
    undeclared = {key: value for key, value in PIKA_WEIGHTS.items() if key != 'partition'}
    assert video_weights_id(PIKA_WEIGHTS) == video_weights_id(undeclared) == video_weights_id({**PIKA_WEIGHTS, 'tasks': ['ref2va']})
    for change in ({'numInferenceSteps': 6}, {'flowShift': 6.0}, {'audioFlowShift': 2.0}, {'sampler': 'euler'},
                   {'delivery': 'server_merged'}, {'lora': [{**PIKA_WEIGHTS['lora'][0], 'scale': 0.5}]}):
        assert video_weights_id({**PIKA_WEIGHTS, **change}) != video_weights_id(PIKA_WEIGHTS)


@pytest.mark.parametrize('tool,capability,task', [
    ('dynamic-poster', 'video.first_frame', 'fl2va'),
    ('video-edit', 'video.edit', 't2va'),
])
def test_native_tools_check_the_entire_weight_declaration_before_planning(tool, capability, task):
    source = {'durationMs': 5000, 'width': 1344, 'height': 768}
    invalid = {'partition': 'fl2va', 'tasks': [task, 'ref2va']}
    with pytest.raises(ProjectError) as failure:
        video_execution(tool, {}, source, adapter=VllmOmniVideo(), capability=capability, weights=invalid)
    assert failure.value.code == 'h3_weights_task_partition'
    with pytest.raises(ProjectError) as failure:
        video_execution(tool, {}, source, adapter=VllmOmniVideo(), capability=capability, weights={'partition': 'ref2va'})
    assert failure.value.code == 'h3_weights_task_unsupported'


def test_fasth3_video_tools_refuse_a_hand_edited_sampling_declaration():
    style = {'name': 'style', 'path': '/models/style.safetensors', 'scale': 0.7}
    source = {'durationMs': 5000, 'width': 1344, 'height': 768}
    [checked] = video_execution('video-edit', {}, source, adapter=FastH3VideoEdit(), capability='video.edit',
                                weights={'lora': [style]})['requests']
    assert json.loads(checked['lora']) == style and checked['num_inference_steps'] == 8
    for extra in ({'numInferenceSteps': 4}, {'delivery': 'server_merged'}):
        with pytest.raises(ProjectError) as failure:
            video_execution('video-edit', {}, source, adapter=FastH3VideoEdit(), capability='video.edit',
                            weights={'lora': [style], **extra})
        assert failure.value.code == 'h3_weights_fasth3_sampling'


@pytest.mark.parametrize('accepted,changed,kept', [
    (TURBO_WEIGHTS, {**TURBO_WEIGHTS, 'numInferenceSteps': 8}, False),
    (None, {'partition': 'fl2va'}, True),
    (TURBO_WEIGHTS, {**TURBO_WEIGHTS, 'tasks': ['t2va', 'fl2va']}, True),
    (None, {'partition': 'ref2va'}, True),
    (TURBO_WEIGHTS, {**TURBO_WEIGHTS, 'tasks': ['t2va']}, True),
], ids=['weights', 'partition', 'tasks', 'partition-drops-task', 'tasks-drop-task'])
def test_a_tool_task_remote_call_is_not_checked_through_changed_weights(project, accepted, changed, kept):
    store, _, _, configs = project
    config = configs.save('video', H3['url'], H3['modelId'], 'token', video_weights=accepted, **SELF_HOSTED)
    tools = ToolTasks(store.local, configs, CreationToolAssets(store), projects=store)
    frozen = {key: value for key, value in configs.resolve(config['id'], 'video').items() if key != 'apiKey'}
    task, call = {'modelSnapshots': {'video.first_frame': frozen}}, {'capability': 'video.first_frame'}
    assert tools._remote_config(task, call)['apiKey'] == 'token'
    configs.save('video', H3['url'], H3['modelId'], 'token', config['id'], video_weights=changed, **SELF_HOSTED)
    if kept:
        assert tools._remote_config(task, call) == {**frozen, 'apiKey': 'token'}
    else:
        with pytest.raises(ProjectError, match='模型连接已变化'):
            tools._remote_config(task, call)


def test_jobs_and_submissions_saved_before_weights_reopen_and_replay_unchanged(tmp_path):
    store = CreationProjects(LocalProjects(tmp_path))
    target = store.root / 'H3 weights baseline'
    shutil.copytree(Path(__file__).parents[2] / 'fixtures' / 'h3-weights' / 'main-project', target)
    pid = UUID(json.loads((target / 'project.json').read_text())['id'])
    before = {path.name: path.read_bytes() for path in (target / 'commits').glob('*.json')}
    [job] = store.snapshot(pid).jobs
    assert 'h3Weights' not in job.adapterParameters and job.inputFingerprint == job.inputSnapshot.fingerprint()
    bundles = [json.loads(path.read_text()) for path in sorted((target / 'commits').glob('*.json'))]
    assert sorted(bundle['command']['type'] for bundle in bundles) == [
        'creation.batch', 'generation.submit', 'generationSpec.update', 'project.create']
    for bundle in bundles:
        command = parse_command(bundle['command'])
        assert command_fingerprint(command) == bundle['receipt']['inputFingerprint']
        assert store.replay(command).model_dump(mode='json') == bundle['receipt']
    assert before == {path.name: path.read_bytes() for path in (target / 'commits').glob('*.json')}


@pytest.mark.parametrize('weights,modes', [
    (None, ['first_frame', 'reference', 'continuation']),
    ({'partition': 'combined'}, ['first_frame', 'reference', 'continuation']),
    ({'partition': 'fl2va'}, ['first_frame', 'continuation']),
    ({'partition': 'ref2va'}, ['reference', 'continuation']),
    ({'partition': 'fl2va', 'tasks': ['t2va']}, ['first_frame', 'continuation']),
    ({'partition': 'combined', 'tasks': ['t2va', 'fl2va']}, ['first_frame', 'continuation']),
    ({'partition': 'combined', 'tasks': ['ref2va']}, ['reference', 'continuation']),
    ({'partition': 'fl2va', 'tasks': ['ref2va']}, []),
    ({'tasks': ['fl2va']}, ['first_frame']),
])
def test_declared_partition_and_tasks_narrow_the_offered_modes(weights, modes):
    from opendirector.domain.input_rules import input_rules
    config = {**H3, **({'videoWeights': weights} if weights else {})}
    assert input_rules(config)['videoModes'] == modes
    assert input_rules({**H3, 'modelId': 'FastH3-Omni', **({'videoWeights': {'lora': []}} if weights else {})})['videoModes'] == [
        'reference', 'control', 'continuation']


@pytest.mark.parametrize('weights,mode,image,refused', [
    ({'partition': 'fl2va', 'tasks': ['t2va']}, 'first_frame', False, None),
    ({'partition': 'fl2va', 'tasks': ['t2va']}, 'first_frame', True, 'fl2va'),
    ({'partition': 'fl2va'}, 'first_frame', True, None),
    ({'partition': 'ref2va'}, 'first_frame', False, 't2va'),
    ({'partition': 'ref2va'}, 'reference', True, None),
])
def test_submission_refuses_a_task_the_declared_weights_cannot_serve(project, weights, mode, image, refused):
    store, pid, session, configs = project
    config = configs.save('video', H3['url'], H3['modelId'], 'token', video_weights=weights, **SELF_HOSTED)
    manager = CreationGeneration(store, configs)
    request = generation_command((store, pid, session), config, parameters={'videoMode': mode}, references=[picture(project)] if image else [],
                      roles=['first_frame' if mode == 'first_frame' else 'reference'])
    receipt = manager.prepare(request, session=session)
    assert receipt.status == ('rejected' if refused else 'accepted'), receipt
    if refused:
        assert receipt.issues[0].code == 'h3_weights_task_unsupported'
        assert f' {refused} 任务' in receipt.issues[0].message
        english = localized_error_for_language('en-US', chinese=receipt.issues[0].message, status=422, code=receipt.issues[0].code)
        assert english == (f"This connection's declared H3 partition or weights cannot serve the {refused} task. "
                           'Use the matching connection or change the references.')


@requires_ffmpeg()
@pytest.mark.parametrize('weights', [PIKA_WEIGHTS, TURBO_WEIGHTS], ids=['ref2va', 'fl2va'])
def test_a_continuation_with_two_source_videos_is_refused_by_the_continuation_check(project, tmp_path, weights):
    store, pid, session, configs = project
    videos = []
    for color in ('blue', 'red'):
        clip = tmp_path / f'{color}.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'color=c={color}:s=64x48:d=1', '-pix_fmt', 'yuv420p', str(clip)], check=True)
        videos.append(CreationToolAssets(store).import_file(str(pid), str(uuid4()), clip.name, clip.read_bytes(), session)['id'])
    config = configs.save('video', H3['url'], H3['modelId'], 'token', video_weights=weights, **SELF_HOSTED)
    request = generation_command((store, pid, session), config, parameters={'videoMode': 'continuation'}, references=videos)
    receipt = CreationGeneration(store, configs).prepare(request, session=session)
    assert receipt.status == 'rejected'
    assert [(issue.code, issue.message) for issue in receipt.issues] == [('invalid_input', '视频续写需要且只能连接一个原视频。')]


@pytest.mark.parametrize('task,expected', [
    ('fl2va', 'h3_weights_task_unsupported'), ('ref2va', 'invalid_input'), ('t2va', 'invalid_input'),
])
def test_task_only_declarations_check_continuation_mode_before_the_missing_source(project, task, expected):
    store, pid, session, configs = project
    config = configs.save('video', H3['url'], H3['modelId'], 'token', video_weights={'tasks': [task]}, **SELF_HOSTED)
    assert ('continuation' in config['inputRules']['videoModes']) == (task != 'fl2va')
    request = generation_command((store, pid, session), config, parameters={'videoMode': 'continuation'})
    receipt = CreationGeneration(store, configs).prepare(request, session=session)
    assert receipt.status == 'rejected'
    assert receipt.issues[0].code == expected
    if expected == 'invalid_input':
        assert receipt.issues[0].message == '视频续写需要且只能连接一个原视频。'


def test_a_step_count_the_server_refuses_fails_the_job_as_input_without_a_retry(project):
    store, pid, session, configs = project
    config = configs.save('video', H3['url'], H3['modelId'], 'token', video_weights={**PIKA_WEIGHTS, 'numInferenceSteps': 6}, **SELF_HOSTED)
    server = FakeOmni(b'mp4')

    def refuse(request):
        if request.method == 'POST':
            server(request)
            return httpx.Response(400, json={'detail': 'pika_h3_flex_turbo_4step_ref2va.safetensors is a 4-step artifact '
                                                       'and requires num_inference_steps=4; got 6.'})
        return server(request)

    async def run():
        manager = CreationGeneration(store, configs)
        manager.provider = GenerationProviders(manager.store, httpx.MockTransport(refuse), poll_interval=0)
        manager._launch(*prepared(manager, (store, pid, session), config, parameters={'videoMode': 'reference'}, references=[picture(project)]))
        await settled(manager)
        await manager.close()
        return store.snapshot(pid).jobs[-1]

    job = asyncio.run(run())
    assert (job.status, job.errorDetails.category, job.errorDetails.stage) == ('failed', 'input', 'submit')
    [(fields, _)] = server.posts
    assert (fields['num_inference_steps'], json.loads(fields['lora'])['path']) == ('6', PIKA)


@pytest.mark.parametrize('tasks', [['ref2va'], ['t2va', 'ref2va']])
def test_tasks_outside_the_declared_partition_are_refused_at_save(project, tasks):
    configs = project[3]
    with pytest.raises(ProjectError) as failure:
        configs.save('video', H3['url'], H3['modelId'], 'token', video_weights={'partition': 'fl2va', 'tasks': tasks}, **SELF_HOSTED)
    assert failure.value.code == 'h3_weights_task_partition' and configs.list() == []
    assert localized_error_for_language('zh-CN', chinese=str(failure.value), status=422, code=failure.value.code) == str(failure.value)
    assert localized_error_for_language('en-US', chinese=str(failure.value), status=422, code=failure.value.code) == (
        'The declared H3 tasks are outside the selected partition. Change the partition or the tasks.')


@pytest.mark.parametrize('tasks', [['ref2va'], ['fl2va', 'ref2va']])
def test_declarations_saved_before_the_gates_stay_readable_and_are_refused_at_submission(project, tasks):
    store, pid, session, configs = project
    fast = configs.save('video', H3['url'], 'FastH3-Omni', 'token', **SELF_HOSTED)
    native = configs.save('video', 'http://other-gpu:8000/v1', H3['modelId'], 'token', **SELF_HOSTED)
    stored = json.loads(configs.path.read_text())
    declared = {fast['id']: {'lora': [{'name': 'pika-4step', 'path': PIKA, 'scale': 1.0}]},
                native['id']: {'partition': 'fl2va', 'tasks': tasks}}
    for entry in stored['models']:
        entry['videoWeights'] = declared[entry['id']]
    configs.path.write_text(json.dumps(stored))
    assert {item['id']: item['videoWeights'] for item in configs.list()} == declared
    assert next(item for item in configs.list() if item['id'] == native['id'])['inputRules']['videoModes'] == []
    assert ToolTasks(store.local, configs, CreationToolAssets(store), projects=store).providers() == {}
    for config, mode, code in ((fast, 'reference', 'h3_weights_fasth3_family'), (native, 'first_frame', 'h3_weights_task_partition')):
        receipt = CreationGeneration(store, configs).prepare(
            generation_command((store, pid, session), config, parameters={'videoMode': mode}), session=session)
        assert receipt.status == 'rejected' and receipt.issues[0].code == code


@pytest.mark.parametrize('weights,capabilities', [
    (None, {'video.generate', 'video.first_frame', 'video.edit'}),
    ({'partition': 'fl2va'}, {'video.generate', 'video.first_frame', 'video.edit'}),
    ({'partition': 'fl2va', 'tasks': ['fl2va']}, {'video.first_frame'}),
    ({'partition': 'fl2va', 'tasks': ['fl2va', 'ref2va']}, set()),
    ({'partition': 'fl2va', 'tasks': ['t2va', 'ref2va']}, set()),
    ({'partition': 'ref2va'}, set()),
])
def test_h3_video_tools_are_offered_only_for_tasks_the_weights_serve(weights, capabilities):
    from opendirector.integrations.model_adapters import capabilities_of
    config = {**H3, 'kind': 'video', **({'videoWeights': weights} if weights else {})}
    assert capabilities_of(config) == capabilities
    assert capabilities_of({**config, 'modelId': 'FastH3-Omni', 'videoWeights': {'lora': []}}) == {'video.edit'}


@pytest.mark.parametrize('mode,images,audio', [
    ('first_frame', False, False), ('first_frame', True, False), ('reference', True, False),
    ('continuation', False, False), ('continuation', True, False), ('continuation', False, True),
])
def test_the_gate_and_the_request_share_one_task_rule(mode, images, audio):
    from opendirector.domain.providers.video_capabilities import h3_task
    from opendirector.integrations.vllm_omni import generation_fields
    _, extra = generation_fields({'duration': 5}, mode, has_images=images, has_audio=audio)
    assert extra['task'] == h3_task(mode, has_images=images, has_audio=audio)


@pytest.mark.parametrize('modes,tasks,offered', [
    (['text', 'first', 'image', 'continuation'], ['fl2va'], ['first_frame']),
    (['text', 'image', 'first', 'continuation'], ['ref2va'], ['reference', 'continuation']),
    (['image', 'first'], ['t2va'], []),
    (['text', 'image', 'continuation'], ['t2va'], ['reference', 'continuation']),
    (['continuation'], ['ref2va'], []),
    (['text', 'continuation'], ['ref2va'], []),
    (['first', 'continuation'], ['ref2va'], []),
    (['continuation'], ['t2va'], ['continuation']),
    (['text', 'continuation'], ['t2va'], ['reference', 'continuation']),
    (['image', 'continuation'], ['ref2va'], ['reference', 'continuation']),
    (['audio', 'continuation'], ['ref2va'], ['continuation']),
    (['first', 'continuation'], ['fl2va'], ['first_frame']),
])
def test_native_saved_inputs_and_task_limits_both_narrow_the_modes(project, modes, tasks, offered):
    store, pid, session, configs = project
    plan = dict(source='manual', interface='h3', modes=modes)
    saved = configs.save('video', H3['url'], H3['modelId'], 'token', video_adapter='minimax_h3',
                         video_weights={'tasks': tasks}, video_inputs=plan, inputs_supplied=True, **SELF_HOSTED)
    restored = ModelConfigs(store.local.repository).resolve(saved['id'], 'video')
    assert restored['videoWeights']['tasks'] == tasks
    assert restored['videoInputs']['modes'] == modes
    assert saved['inputRules']['videoModes'] == offered


@pytest.mark.parametrize('kwargs', [
    {'plan': {'sampling': 'default', 'modes': ['image']}},
    {'plan': {'sampling': 'default', 'modes': ['image']}, 'unified': True},
    {'plan': {'sampling': 'default', 'modes': ['first']}, 'unified': True, 'first_frame': True},
])
def test_fasth3_weights_leave_service_default_sampling_unset(kwargs):
    from opendirector.integrations.fasth3 import generation_fields
    style = {'name': 'style', 'path': '/models/style.safetensors', 'scale': 0.8}
    fields, extra = generation_fields({'duration': 5, 'h3Weights': {'lora': [style]}}, **kwargs)
    assert json.loads(fields['lora']) == style
    assert not {'num_inference_steps', 'guidance_scale', 'flow_shift'}.intersection(fields)
    assert not {'sampler', 'audio_flow_shift'}.intersection(extra)


def test_native_text_only_reference_plan_keeps_frozen_task_and_sampling(project):
    configs = project[3]
    saved = configs.save('video', H3['url'], H3['modelId'], 'token', video_adapter='minimax_h3',
                         video_weights={'tasks': ['t2va'], 'numInferenceSteps': 6},
                         video_inputs=dict(source='manual', interface='h3', modes=['text', 'image']),
                         inputs_supplied=True, **SELF_HOSTED)
    _, task = submit(project, saved, prompt='Sunrise', parameters={'videoMode': 'reference'})
    fields, files = sent(project, saved, task)
    assert not files and fields['num_inference_steps'] == '6'
    assert json.loads(fields['extra_params']) == {'task': 't2va', 'aspect_ratio': '16:9'}


@requires_ffmpeg()
def test_native_continuation_does_not_turn_a_first_frame_slot_into_a_reference(project, tmp_path):
    from generation_helpers import tasks
    from opendirector.integrations.reference_inputs import generation_references

    store, pid, session, configs = project
    clip = tmp_path / 'clip.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=64x48:d=1',
                    '-pix_fmt', 'yuv420p', str(clip)], check=True)

    def save(modes, config_id=None):
        return configs.save('video', H3['url'], H3['modelId'], 'token', config_id, video_adapter='minimax_h3',
                            video_weights={'tasks': ['t2va', 'ref2va'], 'numInferenceSteps': 6}, weights_supplied=True,
                            video_inputs=dict(source='manual', interface='h3', modes=modes), inputs_supplied=True, **SELF_HOSTED)

    server = FakeOmni(clip.read_bytes())
    manager = CreationGeneration(store, configs)
    manager.provider = GenerationProviders(manager.store, httpx.MockTransport(server), poll_interval=0)

    async def generate(config, mode, references=()):
        task, pinned, private = prepared(manager, (store, pid, session), config, parameters={'videoMode': mode}, references=references)
        manager._launch(task, pinned, private)
        await settled(manager)
        result = tasks(manager, pid)[-1]
        assert result['status'] == 'succeeded'
        return result

    async def run():
        initial = save(['text'])
        config_id = initial['id']
        source = (await generate(initial, 'reference'))['assetId']
        image = picture(project)
        config = save(['first', 'continuation'], config_id)
        task = await generate(config, 'continuation', [source])
        fields, files = server.posts[-1]
        assert not files and json.loads(fields['extra_params']) == {'task': 't2va', 'continue_from': 'video_gen_1'}
        saved = store.snapshot(pid).jobs
        for modes in (['first', 'continuation'], ['text', 'first', 'audio', 'continuation']):
            config = save(modes, config_id)
            command = generation_command((store, pid, session), config, parameters={'videoMode': 'continuation'}, references=[source, image])
            receipt = manager.prepare(command, session=session)
            assert receipt.status == 'rejected' and receipt.issues[0].code == 'video_input_media', receipt.issues
            issue = receipt.issues[0]
            assert localized_error_for_language('zh-CN', chinese=issue.message, status=422, code=issue.code) == '该模型未启用所选参考素材类型。'
            assert localized_error_for_language('en-US', chinese=issue.message, status=422, code=issue.code) == (
                'This reference type is disabled for this model.')
            assert store.snapshot(pid).jobs == saved
            with pytest.raises(ProjectError) as refused:
                generation_references(manager.store, {**task, 'referenceIds': [source, image]}, configs.resolve(config_id, 'video'))
            assert refused.value.code == 'video_input_media'
        config = save(['first', 'image', 'continuation'], config_id)
        await generate(config, 'continuation', [source, image])
        fields, files = server.posts[-1]
        assert len(files) == 1 and json.loads(fields['extra_params']) == {'task': 'ref2va', 'continue_from': 'video_gen_1'}
        await manager.close()

    asyncio.run(run())


def test_continuation_is_refused_across_weight_sets():
    from opendirector.integrations.reference_inputs import continuation_source
    from opendirector.domain.providers.h3_weights import frozen_video_weights

    pika = {**H3, 'videoWeights': PIKA_WEIGHTS}

    class Store:
        def __init__(self, parameters):
            self.parameters = parameters

        def generation_task(self, project_id, job_id):
            return {'kind': 'video', 'status': 'succeeded', 'externalTaskId': 'video_gen_1', 'baseURL': H3['url'],
                    'model': H3['modelId'], 'parameters': self.parameters}

    meta = {'name': 'Hop 1', 'generationTaskId': 'job'}
    assert continuation_source(Store({'duration': 5}), 'project', meta, H3) == 'video_gen_1'
    assert continuation_source(Store({'h3Weights': frozen_video_weights(pika)}), 'project', meta, pika) == 'video_gen_1'
    for parameters, config in (({'duration': 5}, pika), ({'h3Weights': frozen_video_weights(pika)}, H3),
                               ({'h3Weights': frozen_video_weights(pika)}, {**H3, 'videoWeights': {**PIKA_WEIGHTS, 'numInferenceSteps': 6}})):
        with pytest.raises(ProjectError) as failure:
            continuation_source(Store(parameters), 'project', meta, config)
        assert (failure.value.code, failure.value.status) == ('h3_weights_continuation_mismatch', 409)
    assert localized_error_for_language('en-US', chinese=str(failure.value), status=409, code=failure.value.code) == (
        '“Hop 1” cannot be continued: it was generated with other H3 weights. '
        'Continue it on the connection that generated it, or regenerate the previous clip.')


@pytest.mark.parametrize('path,refused', [
    ('/models/minimax_h3_fl2v_turbo_4step_v1.0_768p_bf16.safetensors', True),
    ('/models/minimax_h3_ref2v_turbo_8step_v1.0_768p_bf16.safetensors', True),
    ('/models/pika/pika_h3_flex_turbo_8step_hd_ref2va.safetensors', True),
    ('/models/minimax_h3_t2va_flashgen_4step_v1.0_768p_bf16.safetensors', True),
    ('/models/MiniMax-H3-Ref2VA-Acc-8Step.safetensors', True),
    ('/models/ink_style.safetensors', False),
])
def test_fasth3_refuses_distilled_adapter_families(project, path, refused):
    configs = project[3]
    weights = {'lora': [{'name': 'adapter', 'path': path, 'scale': 1.0}]}
    if not refused:
        assert configs.save('video', H3['url'], 'FastH3-Omni', 'token', video_weights=weights, **SELF_HOSTED)['videoWeights'] == weights
        return
    with pytest.raises(ProjectError) as failure:
        configs.save('video', H3['url'], 'FastH3-Omni', 'token', video_weights=weights, **SELF_HOSTED)
    assert failure.value.code == 'h3_weights_fasth3_family'
    assert configs.list() == []


def test_connections_to_one_server_declare_one_partition(project):
    configs = project[3]
    pika = configs.save('video', H3['url'], H3['modelId'], 'token', video_weights=PIKA_WEIGHTS, **SELF_HOSTED)
    peer = configs.save('video', H3['url'] + '/', H3['modelId'], 'token', video_weights={'partition': 'ref2va'}, **SELF_HOSTED)
    configs.save('video', H3['url'], 'FastH3-Omni', 'token', **SELF_HOSTED)
    configs.save('video', 'http://other-gpu:8000/v1', H3['modelId'], 'token', video_weights={'partition': 'fl2va'}, **SELF_HOSTED)
    before = configs.list()
    for call in (lambda: configs.save('video', H3['url'], H3['modelId'], 'token', video_weights={'partition': 'fl2va'}, **SELF_HOSTED),
                 lambda: configs.save_many('video', H3['url'], [H3['modelId']], 'token', video_weights={'partition': 'combined'}, **SELF_HOSTED)):
        with pytest.raises(ProjectError) as failure:
            call()
        assert (failure.value.code, failure.value.status) == ('h3_partition_conflict', 409)
    assert configs.list() == before
    with pytest.raises(ProjectError) as rejected:
        configs.save_connection(H3['url'], 'token', [{'kind': 'video', 'protocol': 'vllm_omni', 'modelIds': [H3['modelId']],
                                'modelOptions': {H3['modelId']: {'videoWeights': {'partition': 'fl2va'}}}}], connection_type='self_hosted', auth_mode='bearer')
    assert (rejected.value.code, rejected.value.details) == ('connection_entries_rejected', {'rejected': [
        {'kind': 'video', 'code': 'h3_partition_conflict', 'message': str(failure.value)}]})
    assert configs.list() == before
    assert str(failure.value) == ('一个服务地址只能声明一个 H3 分区，连到这个地址并声明了分区的原版 H3 连接必须声明相同的分区。'
                                  '经视频转发层接入的连接（一个地址对应多个后端）请不要声明分区，或为每个后端使用单独的地址。')
    assert localized_error_for_language('en-US', chinese=str(failure.value), status=409, code=failure.value.code) == (
        'One server address can declare one H3 partition, so native H3 connections to it that declare a partition must '
        'declare the same one. Connections through the video gateway (one address, several backends) should leave the '
        'partition undeclared or use a separate address for each backend.')
    undeclared = configs.save('video', H3['url'], H3['modelId'], 'token', **SELF_HOSTED)
    assert 'videoWeights' not in undeclared
    configs.delete(peer['id'])
    moved = configs.save('video', H3['url'], H3['modelId'], 'token', pika['id'], video_weights={'partition': 'fl2va'}, **SELF_HOSTED)
    assert moved['videoWeights'] == {'partition': 'fl2va'}


def test_append_only_checks_new_h3_partitions_without_changing_existing_models(tmp_path):
    store = LocalProjects(tmp_path)
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': 'session'}
    path = '/api/model-configs/batch'
    video = {'kind': 'video', 'url': H3['url'], 'connectionType': 'self_hosted', 'protocol': 'vllm_omni',
             'authMode': 'bearer', 'apiKey': 'token', 'videoAdapter': 'minimax_h3'}
    with TestClient(create_app(store), headers=headers) as client:
        first = client.post(path, json={**video, 'modelIds': ['one'], 'videoWeights': {'partition': 'ref2va'}})
        assert first.status_code == 200, first.text
        original, = first.json()
        file = store.state_dir / 'models.json'
        before = file.read_bytes()
        conflict = {**video, 'appendOnly': True, 'modelIds': ['two'], 'videoWeights': {'partition': 'fl2va'}}
        for change in ({'url': H3['url'] + '/'}, {'configId': original['id'], 'apiKey': ''}):
            response = client.post(path, json={**conflict, **change})
            assert response.status_code == 409, response.text
            assert response.json()['code'] == 'h3_partition_conflict'
            assert file.read_bytes() == before
        allowed = {**conflict, 'configId': original['id'], 'modelIds': ['one', 'two'],
                   'videoWeights': None, 'modelOptions': {'two': {'videoWeights': {'partition': 'ref2va'}}}}
        added = client.post(path, json=allowed)
        assert added.status_code == 200, added.text
        kept, second = added.json()
        assert kept == original and second['videoWeights'] == {'partition': 'ref2va'}
        after = file.read_bytes()
        assert client.post(path, json=allowed).json() == [kept, second]
        assert file.read_bytes() == after


def test_append_only_rejects_conflicting_partitions_within_one_new_batch(project):
    configs = project[3]
    options = {name: {'videoAdapter': 'minimax_h3', 'videoWeights': {'partition': name}} for name in ('ref2va', 'fl2va')}
    with pytest.raises(ProjectError) as failure:
        configs.save_many('video', H3['url'], list(options), 'token', append_only=True, model_options=options, **SELF_HOSTED)
    assert (failure.value.code, failure.value.status, configs.list()) == ('h3_partition_conflict', 409, [])


def test_changing_a_shared_address_in_a_batch_checks_its_h3_peer(project):
    configs = project[3]
    other = 'http://other-gpu:8000/v1'
    configs.save('video', other, H3['modelId'], 'token', video_weights={'partition': 'fl2va'}, **SELF_HOSTED)
    configs.save_connection(H3['url'], 'token', [
        {'kind': 'agent', 'modelIds': ['chat']},
        {'kind': 'video', 'protocol': 'vllm_omni', 'modelIds': [H3['modelId']],
         'modelOptions': {H3['modelId']: {'videoWeights': {'partition': 'ref2va'}}}},
    ], connection_type='self_hosted', auth_mode='bearer')
    before = configs.list()
    agent = next(item for item in before if item['kind'] == 'agent')
    with pytest.raises(ProjectError) as failure:
        configs.save_many('agent', other, ['chat'], 'token', agent['id'], connection_type='self_hosted', auth_mode='bearer')
    assert (failure.value.code, failure.value.status, configs.list()) == ('h3_partition_conflict', 409, before)


def test_undeclared_connections_to_one_address_each_declare_the_partition_one_by_one(project):
    configs = project[3]
    base = configs.save('video', H3['url'], H3['modelId'], 'token', **SELF_HOSTED)
    turbo = configs.save('video', H3['url'] + '/', H3['modelId'], 'token', video_weights={
        key: value for key, value in TURBO_WEIGHTS.items() if key != 'partition'}, **SELF_HOSTED)
    assert configs.save('video', H3['url'], H3['modelId'], 'token', base['id'], video_weights={'partition': 'fl2va'},
                        **SELF_HOSTED)['videoWeights'] == {'partition': 'fl2va'}
    assert configs.save('video', H3['url'], H3['modelId'], 'token', turbo['id'], video_weights=TURBO_WEIGHTS,
                        **SELF_HOSTED)['videoWeights'] == TURBO_WEIGHTS
    before = configs.list()
    with pytest.raises(ProjectError) as failure:
        configs.save('video', H3['url'], H3['modelId'], 'token', turbo['id'], video_weights={**TURBO_WEIGHTS, 'partition': 'ref2va'}, **SELF_HOSTED)
    assert (failure.value.code, configs.list()) == ('h3_partition_conflict', before)
    for config, weights in ((turbo, {**TURBO_WEIGHTS, 'partition': None}), (base, {'partition': 'ref2va'}),
                            (turbo, {**TURBO_WEIGHTS, 'partition': 'ref2va'})):
        configs.save('video', H3['url'], H3['modelId'], 'token', config['id'], video_weights=weights, **SELF_HOSTED)
    assert {item['id']: item.get('videoWeights') for item in configs.list()} == {
        base['id']: {'partition': 'ref2va'}, turbo['id']: {**TURBO_WEIGHTS, 'partition': 'ref2va'}}


def test_connection_rejections_read_in_the_request_language(tmp_path):
    english = ('One server address can declare one H3 partition, so native H3 connections to it that declare a partition must '
               'declare the same one. Connections through the video gateway (one address, several backends) should leave the '
               'partition undeclared or use a separate address for each backend.')
    chinese = ('一个服务地址只能声明一个 H3 分区，连到这个地址并声明了分区的原版 H3 连接必须声明相同的分区。'
               '经视频转发层接入的连接（一个地址对应多个后端）请不要声明分区，或为每个后端使用单独的地址。')
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': 'session'}
    video = {'kind': 'video', 'protocol': 'vllm_omni', 'modelIds': [H3['modelId']],
             'modelOptions': {H3['modelId']: {'videoWeights': {'partition': 'fl2va'}}}}
    connection = {'url': H3['url'], 'apiKey': 'token', 'connectionType': 'self_hosted', 'authMode': 'bearer'}
    with TestClient(create_app(LocalProjects(tmp_path)), headers=headers) as client:
        pika = client.post('/api/model-configs', json={'kind': 'video', 'protocol': 'vllm_omni', 'modelId': H3['modelId'],
                                                       'videoWeights': PIKA_WEIGHTS, **connection})
        assert pika.status_code == 200, pika.text
        for language, message in (('en-US', english), ('zh-CN', chinese)):
            refused = client.post('/api/model-configs/connections', json={**connection, 'entries': [video]},
                                  headers={'Accept-Language': language})
            assert refused.status_code == 400 and refused.json()['code'] == 'connection_entries_rejected', refused.text
            assert refused.json()['details'] == {'rejected': [{'kind': 'video', 'code': 'h3_partition_conflict', 'message': message}]}
            partial = client.post('/api/model-configs/connections', json={**connection, 'entries': [
                {'kind': 'agent', 'modelIds': ['chat-a']}, video]}, headers={'Accept-Language': language})
            assert partial.status_code == 200, partial.text
            assert partial.json()['rejected'] == [{'kind': 'video', 'code': 'h3_partition_conflict', 'message': message}]


@pytest.mark.parametrize('code', ['h3_weights_fasth3_family', 'h3_weights_task_partition', 'h3_partition_conflict', 'h3_weights_task_unsupported',
                                  'h3_weights_continuation_mismatch'])
def test_weight_gate_codes_read_in_both_languages(code):
    english = localized_error_for_language('en-US', chinese='中文', status=409, code=code)
    assert english.isascii() and ('H3' in english or 'clip' in english)
    assert localized_error_for_language('zh-CN', chinese='中文', status=409, code=code) == '中文'


def test_declaring_only_a_partition_later_keeps_continuation_reuse_and_recovery(project):
    from opendirector.domain.providers.model_connection import accepted_identity, configured_identity
    from opendirector.integrations.reference_inputs import continuation_source
    store, pid, _, configs = project
    base = configs.save('video', H3['url'], H3['modelId'], 'token', **SELF_HOSTED)
    submit(project, base, prompt='Hop 1')
    job = store.snapshot(pid).jobs[-1]
    assert 'h3Weights' not in job.adapterParameters
    configs.save('video', H3['url'], H3['modelId'], 'token', base['id'], video_weights={'partition': 'ref2va'}, **SELF_HOSTED)
    declared = configs.resolve(base['id'], 'video')
    assert declared['videoWeights'] == {'partition': 'ref2va'}
    assert configured_identity(declared) == accepted_identity(job)

    class Store:
        def generation_task(self, project_id, job_id):
            return {'kind': 'video', 'status': 'succeeded', 'externalTaskId': 'video_gen_1', 'baseURL': H3['url'],
                    'model': H3['modelId'], 'parameters': job.adapterParameters}

    assert continuation_source(Store(), 'project', {'name': 'Hop 1', 'generationTaskId': str(job.id)}, declared) == 'video_gen_1'


@pytest.mark.parametrize('address', [
    'https://H3.example/v1', 'https://h3.example:443/v1/', 'https://h3.example/v1/videos/',
])
def test_equivalent_video_endpoints_cannot_declare_different_partitions(project, address):
    configs = project[3]
    configs.save('video', 'https://h3.example/v1', H3['modelId'], 'token', video_weights={'partition': 'fl2va'}, **SELF_HOSTED)
    before = configs.list()
    with pytest.raises(ProjectError) as failure:
        configs.save_many('video', address, [H3['modelId']], 'token', video_weights={'partition': 'ref2va'}, **SELF_HOSTED)
    assert failure.value.code == 'h3_partition_conflict'
    assert configs.list() == before
    for other in ('https://h3.example:8443/v1', 'http://h3.example/v1', 'https://h3.example/V1'):
        configs.save('video', other, H3['modelId'], 'token', video_weights={'partition': 'ref2va'}, **SELF_HOSTED)


@pytest.mark.parametrize('invalid', [
    {'flowShift': True}, {'audioFlowShift': True}, {'lora': [{'name': 'style', 'path': '/style', 'scale': False}]},
])
def test_h3_numeric_fields_reject_boolean_values(project, invalid):
    configs = project[3]
    with pytest.raises(ProjectError) as failure:
        configs.save('video', H3['url'], H3['modelId'], 'token', video_weights=invalid, **SELF_HOSTED)
    assert failure.value.code == 'h3_weights_invalid'
    assert not configs.list()


@pytest.mark.parametrize('weights', [
    {'partition': 'fl2va'}, {'tasks': ['t2va']}, {'partition': 'fl2va', 'tasks': ['t2va']},
], ids=['partition', 'tasks', 'both'])
def test_accepted_admission_rules_survive_reload_without_changing_identity(project, tmp_path, weights):
    from opendirector.domain.providers.h3_weights import with_accepted_weights
    from opendirector.domain.providers.model_connection import accepted_identity, configured_identity
    _, pid, _, configs = project
    config = configs.save('video', H3['url'], H3['modelId'], 'token', video_weights=weights, **SELF_HOSTED)
    _, task = submit(project, config, prompt='A lighthouse at dusk')
    configs.save('video', H3['url'], H3['modelId'], 'token', config['id'], video_weights={'partition': 'ref2va'}, **SELF_HOSTED)
    current = configs.resolve(config['id'], 'video')
    job = CreationProjects(LocalProjects(tmp_path)).snapshot(pid).jobs[-1]
    assert job.adapterParameters['h3Weights'] == weights
    assert accepted_identity(job) == configured_identity(current) == configured_identity({**current, 'videoWeights': None})
    assert with_accepted_weights(current, job.adapterParameters)['videoWeights'] == weights
    assert with_accepted_weights(current, {})['videoWeights'] is None
    assert current['videoWeights'] == {'partition': 'ref2va'}
    assert task['parameters'] == job.adapterParameters


@pytest.mark.parametrize('weights,mode,task_name', [
    ({'partition': 'fl2va'}, 'reference', 'ref2va'),
    ({'tasks': ['t2va']}, 'first_frame', 'fl2va'),
    ({'partition': 'fl2va', 'tasks': ['t2va']}, 'first_frame', 'fl2va'),
], ids=['partition', 'tasks', 'both'])
def test_dispatch_preserves_admission_only_limits_when_inputs_change(project, weights, mode, task_name):
    from opendirector.domain.providers.h3_weights import with_accepted_weights
    from opendirector.integrations.vllm_omni import generation_fields
    _, pid, _, configs = project
    config = configs.save('video', H3['url'], H3['modelId'], 'token', video_weights=weights, **SELF_HOSTED)
    manager, task = submit(project, config, prompt='A lighthouse at dusk')
    job = manager.get_job(pid, task['id'])
    configs.save('video', H3['url'], H3['modelId'], 'token', config['id'], video_weights=None, weights_supplied=True, **SELF_HOSTED)
    accepted = with_accepted_weights(configs.resolve(config['id'], 'video'), job.adapterParameters)
    server = FakeOmni(b'mp4')
    providers = GenerationProviders(manager.store, httpx.MockTransport(server), poll_interval=0)

    async def submitted(_):
        pass

    changed = {**task, 'videoMode': mode, 'referenceIds': [picture(project)]}
    with pytest.raises(ProjectError):
        asyncio.run(providers.generate(accepted, changed, submitted))
    assert server.posts == []
    with pytest.raises(ProjectError) as failure:
        generation_fields(job.adapterParameters, mode, has_images=True)
    assert failure.value.code == 'h3_weights_task_unsupported'
    assert task_name in str(failure.value)
    assert asyncio.run(providers.generate(accepted, task, submitted)) == ('mp4', b'mp4')
    [(fields, files)] = server.posts
    assert not files and set(fields) == {'model', 'prompt', 'fps', 'num_frames', 'extra_params'}
    assert json.loads(fields['extra_params']) == {'task': 't2va', 'aspect_ratio': '16:9'}


def test_h3_dispatch_checks_the_task_after_preparing_references(project):
    configs = project[3]
    config = configs.save('video', H3['url'], H3['modelId'], 'token', video_weights={
        'partition': 'fl2va', 'tasks': ['t2va'], 'numInferenceSteps': 6}, **SELF_HOSTED)
    manager, task = submit(project, config, prompt='A lighthouse at dusk')
    task.update(referenceIds=[picture(project)])
    server = FakeOmni(b'mp4')
    providers = GenerationProviders(manager.store, httpx.MockTransport(server), poll_interval=0)

    async def submitted(_):
        pytest.fail('An unsupported first frame must not be sent')

    with pytest.raises(ProjectError) as failure:
        asyncio.run(providers.generate(configs.resolve(config['id'], 'video'), task, submitted))
    assert failure.value.code == 'h3_weights_task_unsupported'
    assert 'fl2va' in str(failure.value)
    assert server.posts == []


@pytest.mark.parametrize('edit', [True, False])
def test_h3_tool_requests_do_not_send_tasks_excluded_by_the_weights(edit):
    weights = {'partition': 'ref2va', 'numInferenceSteps': 6}
    with pytest.raises(ProjectError) as failure:
        if edit:
            VllmOmniVideo.edit_parameters(5, 1344, 768, weights)
        else:
            VllmOmniVideo.video_parameters(5, first_frame=True, weights=weights)
    assert failure.value.code == 'h3_weights_task_unsupported'


@pytest.mark.parametrize('name,steps,shift,tasks,partition', [
    ('minimax_h3_fl2v_turbo_4step_v0.1.safetensors', 4, 12.0, ['t2va', 'fl2va'], None),
    ('minimax_h3_fl2v_turbo_4step_v1.0_768p_bf16.safetensors', 4, 6.0, ['t2va', 'fl2va'], None),
    ('minimax_h3_fl2v_turbo_4step_v1.1_768p_bf16.safetensors', 4, 6.0, ['t2va', 'fl2va'], None),
    ('minimax_h3_fl2v_turbo_4step_v1.2_768p_bf16.safetensors', 4, 6.0, ['t2va', 'fl2va'], None),
    ('minimax_h3_fl2v_turbo_8step_v1.0_bf16.safetensors', 8, 12.0, ['t2va', 'fl2va'], None),
    ('minimax_h3_fl2v_turbo_8step_v1.0_768p_bf16.safetensors', 8, 6.0, ['t2va', 'fl2va'], None),
    ('minimax_h3_fl2v_turbo_8step_v1.2_768p_bf16.safetensors', 8, 12.0, ['t2va', 'fl2va'], None),
    ('minimax_h3_ref2v_turbo_4step_v0.1_bf16.safetensors', 4, 12.0, ['ref2va'], 'ref2va'),
    ('minimax_h3_ref2v_turbo_8step_v1.0_768p_bf16.safetensors', 8, 6.0, ['ref2va'], 'ref2va'),
])
def test_lightx2v_turbo_files_prefill_their_published_contract(name, steps, shift, tasks, partition):
    from opendirector.domain.providers.h3_weight_presets import weight_preset
    result = weight_preset({'lora': [{'name': 'turbo', 'path': f'/models/{name}', 'scale': 1.0}]})
    assert result['preset'] == 'lightx2v_turbo'
    assert result['prefill'] == {'numInferenceSteps': steps, 'flowShift': shift, 'audioFlowShift': 3.0, 'tasks': tasks,
                                 **({'partition': partition} if partition else {})}
    assert {'turbo_lora_path', 'turbo_scale'} <= set(result['warnings'])
    assert ('turbo_ref2v_partition' in result['warnings']) == (partition == 'ref2va')


@pytest.mark.parametrize('weights,preset,prefill,warnings', [
    ({'lora': [{'name': 'p', 'path': '/m/pika_h3_flex_turbo_4step_ref2va.safetensors', 'scale': 1.0}]}, 'pika_flex_turbo',
     {'partition': 'ref2va', 'numInferenceSteps': 4, 'flowShift': 12.0, 'audioFlowShift': 3.0}, ['pika_partition', 'pika_buffer_rank']),
    ({'lora': [{'name': 'p', 'path': '/m/pika_h3_flex_turbo_6step_hd_fl2va_lite_r32.safetensors', 'scale': 1.0}]}, 'pika_flex_turbo',
     {'partition': 'fl2va', 'numInferenceSteps': 6, 'flowShift': 6.0, 'audioFlowShift': 3.0}, ['pika_partition']),
    ({'partition': 'ref2va', 'lora': [{'name': 'p', 'path': '/m/pika_h3_flex_turbo_8step_draft_fl2va.safetensors', 'scale': 1.0}]},
     'pika_flex_turbo', {'partition': 'fl2va', 'numInferenceSteps': 8, 'flowShift': 6.0, 'audioFlowShift': 3.0},
     ['pika_partition', 'pika_buffer_rank', 'partition_mismatch']),
    ({'partition': 'ref2va', 'lora': [{'name': 't', 'path': '/m/minimax_h3_fl2v_turbo_8step_v1.2_768p_bf16.safetensors', 'scale': 1.3}]},
     'lightx2v_turbo', {'numInferenceSteps': 8, 'flowShift': 12.0, 'audioFlowShift': 3.0, 'tasks': ['ref2va']},
     ['turbo_lora_path', 'turbo_scale']),
    ({'partition': 'ref2va', 'lora': [{'name': 't', 'path': '/m/minimax_h3_fl2v_turbo_4step_v1.0_768p_bf16.safetensors', 'scale': 1.0}]},
     'lightx2v_turbo', {'numInferenceSteps': 4, 'flowShift': 6.0, 'audioFlowShift': 3.0},
     ['turbo_lora_path', 'turbo_scale', 'turbo_fl2v_ref2va', 'partition_mismatch']),
    ({'partition': 'combined', 'lora': [{'name': 't', 'path': '/m/minimax_h3_fl2v_turbo_4step_v1.0_768p_bf16.safetensors', 'scale': 1.0}]},
     'lightx2v_turbo', {'numInferenceSteps': 4, 'flowShift': 6.0, 'audioFlowShift': 3.0, 'tasks': ['t2va', 'fl2va']},
     ['turbo_lora_path', 'turbo_scale']),
    ({'lora': [{'name': 't', 'path': '/m/minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors', 'scale': 1.0}]},
     'lightx2v_turbo', {}, ['turbo_diffusers_file']),
    ({'lora': [{'name': 'f', 'path': '/m/minimax_h3_t2va_flashgen_4step_v1.0_768p_bf16.safetensors', 'scale': 1.0}]}, 'flashgen',
     {'numInferenceSteps': 4, 'tasks': ['t2va'], 'partition': 'fl2va'}, ['flashgen_runtime', 'step_execution_steps']),
    ({'partition': 'ref2va', 'lora': [{'name': 'f', 'path': '/m/minimax_h3_t2va_flashgen_4step_v1.0_768p_bf16.safetensors', 'scale': 1.0}]},
     'flashgen', {'numInferenceSteps': 4}, ['flashgen_runtime', 'step_execution_steps', 'partition_mismatch']),
    ({'partition': 'ref2va', 'lora': [{'name': 'f', 'path': '/m/flashgen_v2_ref2va.safetensors', 'scale': 0.5}]}, 'flashgen',
     {}, ['flashgen_runtime', 'flashgen_v2', 'step_execution_steps']),
    ({'lora': [{'name': 'f', 'path': '/m/minimax_h3_t2va_flashgen_4step_v1.1_768p_bf16.safetensors', 'scale': 0.5}]}, 'flashgen',
     {}, ['flashgen_runtime', 'flashgen_v2', 'step_execution_steps']),
    ({'lora': [{'name': 'a', 'path': '/m/MiniMax-H3-Ref2VA-Acc-8Step.safetensors', 'scale': 0.7}]}, 'pai_acc',
     {'partition': 'ref2va', 'numInferenceSteps': 8, 'flowShift': 12.0, 'audioFlowShift': 3.0, 'sampler': 'euler',
      'lora': [{'name': 'a', 'path': '/m/MiniMax-H3-Ref2VA-Acc-8Step.safetensors', 'scale': 1.0}]}, ['pai_limits']),
    ({'lora': [{'name': 's', 'path': '/m/ink_style.safetensors', 'scale': 0.8}]}, 'custom', {}, ['custom_unchecked']),
    ({'numInferenceSteps': 8}, 'server_fixed', {}, ['server_fixed_lora']),
    (None, 'base', {}, []),
])
def test_presets_prefill_and_warn_without_refusing(project, weights, preset, prefill, warnings):
    from opendirector.domain.providers.h3_weight_presets import weight_preset
    from opendirector.domain.providers.h3_weights import check_weight_rules
    assert weight_preset(weights) == {'preset': preset, 'prefill': prefill, 'warnings': warnings}
    check_weight_rules('vllm-omni-h3', {**(weights or {}), **prefill})
    if weights:
        configs = project[3]
        saved = configs.save('video', f'http://gpu-{len(configs.list())}:8000/v1', H3['modelId'], 'token', video_weights=weights, **SELF_HOSTED)
        assert saved['videoWeights']['lora' if 'lora' in weights else 'numInferenceSteps']


def test_weight_preview_checks_draft_url_before_resolving_the_profile(tmp_path):
    endpoint = '/api/model-configs/h3-weights'
    draft = {'kind': 'video', 'connectionType': 'self_hosted', 'protocol': 'vllm_omni',
             'modelId': H3['modelId'], 'videoWeights': {'numInferenceSteps': 6}}
    with TestClient(create_app(LocalProjects(tmp_path)), headers={'X-OpenDirector-Request': '1'},
                    raise_server_exceptions=False) as client:
        for url in ('', 'http://[::1]:8000/v1'):
            response = client.post(endpoint, json={**draft, 'url': url})
            assert response.status_code == 200 and response.json()['profile'] == 'vllm-omni-h3'
        for url in ('http://[', 'http://host:bad-port', 'http://[::1]:65536/v1', 'http://user:private@[bad'):
            for lang, detail in [('zh-CN', '请检查服务地址中的主机名和端口。'),
                                 ('en-US', 'Check the host name and port in the service URL.')]:
                response = client.post(endpoint, json={**draft, 'url': url}, headers={'Accept-Language': lang})
                assert response.status_code == 422, response.text
                assert response.json() == {'code': 'h3_weights_url', 'detail': detail}


def test_settings_read_presets_for_drafts_only_on_h3_profiles(tmp_path):
    headers = {'X-OpenDirector-Request': '1'}
    draft = {'kind': 'video', 'connectionType': 'self_hosted', 'protocol': 'vllm_omni',
             'videoWeights': {'lora': [{'name': 'p', 'path': '/m/pika_h3_flex_turbo_4step_fl2va.safetensors'}]}}
    with TestClient(create_app(LocalProjects(tmp_path)), headers=headers) as client:
        native = client.post('/api/model-configs/h3-weights', json={**draft, 'modelId': H3['modelId']}).json()
        assert native == {'profile': 'vllm-omni-h3', 'preset': 'pika_flex_turbo', 'warnings': ['pika_partition', 'pika_buffer_rank'],
                          'prefill': {'partition': 'fl2va', 'numInferenceSteps': 4, 'flowShift': 6.0, 'audioFlowShift': 3.0}}
        fast = client.post('/api/model-configs/h3-weights', json={**draft, 'modelId': 'FastH3-Omni'}).json()
        assert fast == {'profile': 'fasth3-omni', 'preset': None, 'prefill': {}, 'warnings': ['fasth3_family']}
        ordinary = {**draft, 'videoWeights': {'lora': [{'name': 'ink', 'path': '/m/ink_style.safetensors'}]}}
        assert client.post('/api/model-configs/h3-weights', json={**ordinary, 'modelId': 'FastH3-Omni'}).json()['warnings'] == []
        other = client.post('/api/model-configs/h3-weights', json={**draft, 'modelId': 'wan', 'videoAdapter': 'standard'}).json()
        assert other['profile'] == 'standard-video' and other['preset'] is None
        secret = client.post('/api/model-configs/h3-weights', json={**draft, 'modelId': H3['modelId'], 'apiKey': 'token'})
        assert secret.status_code == 422
        for name, path, status in (('n' * H3_LORA_NAME_MAX, '/' + 'p' * (H3_LORA_PATH_MAX - 1), 200),
                                   ('n' * (H3_LORA_NAME_MAX + 1), '/m/a.safetensors', 422),
                                   ('n', '/' + 'p' * H3_LORA_PATH_MAX, 422)):
            lora = {**draft, 'modelId': H3['modelId'], 'videoWeights': {'lora': [{'name': name, 'path': path}]}}
            assert client.post('/api/model-configs/h3-weights', json=lora).status_code == status
        assert client.get('/api/model-configs').json() == []


def test_the_fake_server_holds_requests_to_the_loaded_adapter_contract(project):
    store, _, _, configs = project
    adapter = {'path': PIKA, 'steps': 4, 'flowShift': 12.0, 'audioFlowShift': 3.0}
    config = configs.save('video', H3['url'], H3['modelId'], 'token', video_weights=PIKA_WEIGHTS, **SELF_HOSTED)
    _, task = submit(project, config, parameters={'videoMode': 'reference'}, references=[picture(project)])

    async def submitted(_):
        pass

    for weights, accepted in ((PIKA_WEIGHTS, True), ({**PIKA_WEIGHTS, 'numInferenceSteps': 6}, False),
                              ({**PIKA_WEIGHTS, 'flowShift': 6.0}, False)):
        server = FakeOmni(b'mp4', adapter=adapter)
        providers = GenerationProviders(CreationGeneration(store, configs).store, httpx.MockTransport(server), poll_interval=0)
        frozen = {**task, 'parameters': {**task['parameters'], 'h3Weights': {**task['parameters']['h3Weights'], **weights}}}
        if accepted:
            assert asyncio.run(providers.generate(configs.resolve(config['id'], 'video'), frozen, submitted)) == ('mp4', b'mp4')
            continue
        with pytest.raises(GenerationError) as failure:
            asyncio.run(providers.generate(configs.resolve(config['id'], 'video'), frozen, submitted))
        assert failure.value.details.category == 'input' and not server.jobs
        fields, _ = server.posts[-1]
        assert 'does not match the loaded artifact' in server.lora_refusal(fields, json.loads(fields['extra_params']))


@pytest.mark.parametrize('filename', [
    'pika_h3_flex_turbo_0step_ref2va.safetensors',
    'minimax_h3_fl2v_turbo_1001step_v1.0_768p.safetensors',
])
def test_preset_outside_the_supported_step_range_keeps_manual_settings(filename):
    from opendirector.domain.providers.h3_weight_presets import weight_preset
    result = weight_preset({'lora': [{'name': 'adapter', 'path': filename}], 'numInferenceSteps': 6})
    assert result['prefill'] == {}
    assert 'invalid_steps' in result['warnings']
