import asyncio
import base64
import io
import json
from uuid import uuid4
import wave

import httpx
import pytest

from generation_helpers import new_project
from opendirector.application.media_tools.creation_tool_assets import CreationToolAssets
from opendirector.application.media_tools.tool_tasks import ToolTasks
from opendirector.domain.providers.capabilities import ImageRequest, TranscriptionRequest
from PIL import Image
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.integrations.model_adapters import adapter_for, capabilities_of
from opendirector.integrations.providers import GenerationProviders
from opendirector.integrations.speech_transcription import transcription_result
from opendirector.domain.projects import ProjectError


pytestmark = pytest.mark.cpu
RESULT = {'text': 'Hello there.', 'segments': [
    {'id': 0, 'start': 0.0, 'end': 0.5, 'text': 'Hello', 'speaker': 'speaker_0'},
    {'id': 1, 'start': 0.5, 'end': 1.0, 'text': 'there.', 'speaker': 'speaker_1'}], 'language': 'en'}


def wav():
    output = io.BytesIO()
    with wave.open(output, 'wb') as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(16000)
        file.writeframes(b'\x00\x01' * 16000)
    return output.getvalue()


def test_asr_adapter_sends_audio_and_diarized_format_and_preserves_result(tmp_path):
    configs = ModelConfigs(tmp_path)
    public = configs.save('audio', 'http://asr.test/v1', 'OpenMOSS-Team/MOSS-Transcribe-Diarize', '',
                          connection_type='self_hosted', protocol='vllm_omni_asr')
    config = configs.resolve(public['id'], 'audio')
    calls = []
    def handle(request):
        assert request.url.path == '/v1/audio/transcriptions'
        body = request.read()
        assert b'diarized_json' in body and wav() in body
        calls.append(body)
        return httpx.Response(200, json=RESULT)
    adapter = adapter_for(config, httpx.MockTransport(handle))
    value = asyncio.run(adapter.transcribe(config, TranscriptionRequest(wav(), 'speech.wav')))
    assert value == RESULT and len(calls) == 1
    assert capabilities_of(config) == {'audio.transcribe'}
    with pytest.raises(ProjectError) as caught:
        GenerationProviders(None).validate('audio', config)
    assert caught.value.code == 'transcription_generation'


@pytest.mark.parametrize('changes', [
    {'segments': []}, {'text': ''}, {'segments': [{'text': 'bad', 'start': -1, 'end': 1}]},
    {'segments': [{'text': 'bad', 'start': 2, 'end': 1}]},
    {'segments': [{'text': 'bad', 'start': False, 'end': 1}]},
    {'segments': [{'text': 'bad', 'start': 0, 'end': float('nan')}]},
])
def test_invalid_transcription_cannot_be_registered_as_valid_output(changes):
    with pytest.raises(ValueError):
        transcription_result({**RESULT, **changes})


def test_transcription_tool_saves_text_and_structured_segments_as_project_assets(tmp_path):
    projects, project_id, session = new_project(tmp_path, 'Transcription')
    project_id = str(project_id)
    assets = CreationToolAssets(projects)
    source = assets.import_file(project_id, uuid4(), 'speech.wav', wav(), session)['id']
    configs = ModelConfigs(projects.local.repository)
    model = configs.save('audio', 'http://asr.test/v1', 'OpenMOSS-Team/MOSS-Transcribe-Diarize', '',
                         connection_type='self_hosted', protocol='vllm_omni_asr', capability_auto_check=False)
    calls = []
    def handle(request):
        calls.append(request.url.path)
        return httpx.Response(200, json=RESULT)
    async def run():
        service = ToolTasks(projects.local, configs, assets, projects=projects, transport=httpx.MockTransport(handle))
        try:
            task = await service.submit(project_id, {'id': str(uuid4()), 'tool': 'audio-transcribe',
                'sourceAssetIds': [str(source)], 'boxes': [], 'parameters': {},
                'modelConfigIds': {'audio.transcribe': model['id']}}, session)
            await asyncio.gather(*service.jobs.values())
            return service.get(project_id, task['id'])
        finally:
            await service.close()
    result = asyncio.run(run())
    assert result['status'] == 'succeeded', result
    assert calls == ['/v1/audio/transcriptions']
    outputs = {item['name'].rsplit('.', 1)[-1]: item for item in result['outputs']}
    assert assets.read_bytes(project_id, outputs['txt']['id']).decode() == RESULT['text']
    assert json.loads(assets.read_bytes(project_id, outputs['json']['id'])) == RESULT
    reopened = CreationToolAssets(type(projects)(projects.local))
    assert json.loads(reopened.read_bytes(project_id, outputs['json']['id']))['segments'][1]['speaker'] == 'speaker_1'


def test_local_moss_images_only_advertise_text_to_image_and_start_at_small_size(tmp_path):
    configs = ModelConfigs(tmp_path)
    model = configs.save('image', 'http://local.test/v1', 'OpenMOSS-Team/MOSS-Image-Base', '', connection_type='self_hosted')
    assert capabilities_of(configs.resolve(model['id'], 'image')) == {'image.generate'}
    assert model['inputRules']['maxImages'] == 0
    assert model['inputRules']['imageOutputs'][0] == {'aspectRatio': '1:1', 'size': '512x512'}


@pytest.mark.parametrize('model_id,connection,minimum_read_timeout', [
    ('OpenMOSS-Team/MOSS-Image-Base', 'self_hosted', 900),
    ('gpt-image-1', 'api', 240),
])
def test_image_http_timeout_allows_slow_local_moss_without_changing_api_defaults(model_id, connection, minimum_read_timeout):
    output = io.BytesIO()
    Image.new('RGB', (16, 16), 'red').save(output, 'PNG')
    config = {'kind': 'image', 'url': 'http://image.test/v1', 'modelId': model_id, 'apiKey': '',
              'protocol': 'openai', 'connectionType': connection, 'authMode': 'none'}
    def handle(request):
        assert request.extensions['timeout']['read'] >= minimum_read_timeout
        if connection == 'api':
            assert request.extensions['timeout']['read'] == 240
        assert request.extensions['timeout']['connect'] == 15
        return httpx.Response(200, json={'data': [{'b64_json': base64.b64encode(output.getvalue()).decode()}]})
    result = asyncio.run(adapter_for(config, httpx.MockTransport(handle)).image(config,
        ImageRequest(prompt='A red mug.', width=1024, height=1024)))
    assert result.suffix == 'png' and result.data == output.getvalue()
