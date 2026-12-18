"""ImagineArt capabilities, exact requests and recovery through mocked HTTP.

No real provider calls: every response below is a local double shaped
like the public catalog and generation envelope.
"""
import hashlib
from io import BytesIO
import json
import os
import shutil
import socket
import subprocess
import tempfile
from uuid import uuid4

import httpx
from PIL import Image
import pytest

from typing import get_args

from opendirector.domain.creation.commands import IssueCode
from opendirector.domain.generation import GenerationError
from opendirector.domain.providers.imagineart import (
    BASE, IMAGE_MODEL, VIDEO_MODEL, image_parameters, parameters,
)
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.integrations.imagineart import ImagineArtGeneration
from opendirector.integrations.model_capabilities import read_service_models


pytestmark = pytest.mark.cpu


@pytest.fixture
def anyio_backend():
    return 'asyncio'


@pytest.fixture(autouse=True)
def public_cdn(monkeypatch):
    lookup = socket.getaddrinfo

    def resolve(host, port, *args, **kwargs):
        if host in {'upload.example.test', 'cdn.example.test'}:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', port))]
        return lookup(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, 'getaddrinfo', resolve)


def config(kind='video'):
    return dict(kind=kind, modelId=VIDEO_MODEL if kind == 'video' else IMAGE_MODEL,
                protocol='imagineart', url=BASE, apiKey='synthetic-key',
                connectionType='api', authMode='bearer')


def task(kind='video', **changes):
    value = {**dict(kind=kind, id=str(uuid4()), projectId=str(uuid4()),
                    prompt='A lighthouse at dawn', referenceIds=[],
                    videoMode='first_frame'), **changes}
    if 'parameters' not in value:
        value['parameters'] = (parameters(config(), {}, value['videoMode'], bool(value['referenceIds']))
                               if kind == 'video'
                               else image_parameters(config('image'), {}, bool(value['referenceIds'])))
    return value


class Media:
    def __init__(self):
        self.items = {}

    def add(self, kind='image', *, mime=None, data=None):
        if kind == 'image' and data is None:
            stream = BytesIO()
            Image.new('RGB', (64, 64), 'red').save(stream, 'PNG')
            data = stream.getvalue()
        data = data if data is not None else b'fixture-media'
        identity = str(uuid4())
        self.items[identity] = (data, dict(
            id=identity, kind=kind, name=kind,
            fingerprint='sha256:' + hashlib.sha256(data).hexdigest(),
            durationMs=3000,
            type=mime or {'image': 'image/png', 'audio': 'audio/wav',
                          'text': 'text/plain'}[kind]))
        return identity

    def asset(self, project, identity):
        return self.items[identity]


def image_bytes(format='PNG'):
    stream = BytesIO()
    Image.new('RGB', (64, 64), 'red').save(stream, format)
    return stream.getvalue()


def video_bytes():
    if not shutil.which('ffmpeg'):
        return b'fixture-video'
    # Faststart needs a seekable output; an MP4 pipe cannot be rewound.
    handle, path = tempfile.mkstemp(suffix='.mp4')
    os.close(handle)
    try:
        subprocess.run(
            ['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=64x64:d=0.2',
             '-pix_fmt', 'yuv420p', '-movflags', '+faststart', path],
            capture_output=True, check=True)
        with open(path, 'rb') as fixture:
            return fixture.read()
    finally:
        os.unlink(path)


class Cloud:
    def __init__(self, *, status='completed', image_format='PNG', image_url=None):
        self.requests, self.uploads, self.status = [], 0, status
        self.polls = 0
        self.image_result = image_bytes(image_format)
        self.video_result = video_bytes()
        self.image_url = image_url or 'https://cdn.example.test/result.png?signature=private'

    def __call__(self, request):
        self.requests.append(request)
        host = request.headers['host']
        if host in {'upload.example.test', 'cdn.example.test'}:
            assert 'authorization' not in request.headers
            if request.method == 'PUT':
                return httpx.Response(200)
            return httpx.Response(200, content=self.video_result if request.url.path.endswith('.mp4') else self.image_result)
        assert host == 'api.imagine.art'
        assert request.headers['authorization'] == 'Bearer synthetic-key'
        path = request.url.path
        if path == '/v1/assets/files/uploads':
            self.uploads += 1
            return httpx.Response(200, json={'status': 'success', 'data': {
                'id': f'asset-{self.uploads}',
                'upload_url': f'https://upload.example.test/{self.uploads}?signature=private'}})
        if path.startswith('/v1/assets/files/') and path.endswith('/status'):
            return httpx.Response(200, json={'status': 'success', 'data': {
                'id': path.split('/')[4], 'status': 'finished'}})
        if request.method == 'POST' and path in {'/v1/image/generate', '/v1/video/generate'}:
            return httpx.Response(202, json={'status': 'success', 'data': {
                'id': 'gen-1', 'status': 'pending'}})
        assert path == '/v1/generations/gen-1/status'
        self.polls += 1
        if self.status == 'failed':
            return httpx.Response(200, json={'status': 'success', 'data': {
                'id': 'gen-1', 'status': 'failed', 'error': {'code': 'generation_failed'}}})
        if self.polls == 1:
            return httpx.Response(200, json={'status': 'success', 'data': {
                'id': 'gen-1', 'status': 'processing'}})
        return httpx.Response(200, json={'status': 'success', 'data': {
            'id': 'gen-1', 'status': 'completed',
            'images': [{'url': self.image_url}],
            'videos': [{'url': 'https://cdn.example.test/result.mp4?signature=private'}]}})

    def submitted(self):
        return [json.loads(request.content) for request in self.requests
                if request.method == 'POST' and request.url.path.endswith('/generate')]


async def submitted(identity):
    assert identity == 'gen-1'


def adapter(media, cloud):
    return ImagineArtGeneration(media, httpx.MockTransport(cloud), poll_interval=0, retry_delays=())


def test_one_connection_serves_image_and_video(tmp_path):
    configs = ModelConfigs(tmp_path)
    image = configs.save('image', BASE, IMAGE_MODEL, 'synthetic-key', protocol='imagineart')
    video = configs.save('video', BASE, VIDEO_MODEL, 'synthetic-key', protocol='imagineart')
    assert 'apiKey' not in image and 'apiKey' not in video
    assert image['inputRules']['profile'] == 'imagineart-image'
    assert image['inputRules']['maxImages'] == 3
    assert [item['aspectRatio'] for item in image['inputRules']['imageOutputs']] == [
        '1:1', '16:9', '9:16', '4:3', '3:4', '3:2', '2:3', '21:9', '4:5', '5:4']
    rules = video['inputRules']
    assert rules['profile'] == 'imagineart-seedance-2.5'
    assert rules['videoModes'] == ['first_frame', 'reference']
    assert rules['allowedKinds'] == ['text', 'image', 'audio']
    assert (rules['maxImages'], rules['maxVideos'], rules['maxAudios']) == (10, 0, 10)
    # Ten minimum-length audio clips must fit the total duration cap.
    assert (rules['referenceMediaMinSeconds'], rules['referenceMediaSeconds']) == (2, 20)
    assert rules['maxAudios'] * rules['referenceMediaMinSeconds'] <= rules['referenceMediaSeconds']
    assert rules['generateAudioOptions'] == [True, False]
    assert 'imagineart_duration' in get_args(IssueCode)
    assert rules['videoCapabilities']['outputs'] == [
        {'resolution': label, 'durations': list(range(4, 31))}
        for label in ('480P', '720P', '1080P')]
    # Reusing the image connection on the video page adds the video model
    # under the same service instead of storing the key a second time.
    shared = ModelConfigs(tmp_path / 'shared')
    saved_image = shared.save_many('image', BASE, [IMAGE_MODEL], 'synthetic-key',
                                   protocol='imagineart')[0]
    saved_video = shared.save_many('video', BASE, [VIDEO_MODEL], '',
                                   saved_image['id'], protocol='imagineart')[0]
    listed = shared.list()
    assert [item['kind'] for item in listed] == ['image', 'video']
    assert saved_image['providerId'] == saved_video['providerId']
    assert {item['providerId'] for item in listed} == {saved_image['providerId']}
    # The relaxation is only for that pair: an unrelated same-protocol
    # kind change still rejects and leaves the original row untouched.
    unrelated = ModelConfigs(tmp_path / 'unrelated')
    agent = unrelated.save_many('agent', 'https://api.example.com/v1',
                                ['agent-model'], 'agent-key', protocol='openai')[0]
    with pytest.raises(ProjectError):
        unrelated.save_many('image', 'https://api.example.com/v2',
                            ['image-model'], 'image-key', agent['id'],
                            protocol='openai')
    assert [(item['kind'], item['url']) for item in unrelated.list()] == [
        ('agent', 'https://api.example.com/v1')]


@pytest.mark.anyio
async def test_catalog_is_built_in_and_does_not_validate_the_key():
    def forbidden(request):
        raise AssertionError('catalog must not call the network')

    transport = httpx.MockTransport(forbidden)
    assert await read_service_models(config('image'), transport) == [{'id': IMAGE_MODEL}]
    video = await read_service_models(config(), transport)
    assert video[0]['id'] == VIDEO_MODEL
    assert video[0]['videoCapabilities']['defaultResolution'] == '720P'


def test_wire_model_follows_the_mode():
    assert parameters(config(), {}, 'first_frame', False)['model'] == 'seedance-2.5'
    assert parameters(config(), {}, 'first_frame', True)['model'] == 'seedance-2.5-frames'
    reference = parameters(config(), {'generateAudio': False}, 'reference', True)
    assert reference == {'model': 'seedance-2.5-references', 'duration': 5,
                         'resolution': '720P', 'ratio': '16:9', 'generate_audio': False}
    assert image_parameters(config('image'), {}, False) == {'model': 'imagineart-2.0', 'size': '2K'}
    assert image_parameters(config('image'), {}, True) == {
        'model': 'imagineart-2.0-edit', 'size': '2K', 'aspect_ratio': 'auto'}


@pytest.mark.parametrize('intent,mode,has_media,code', [
    ({'durationSeconds': 3}, 'first_frame', False, 'imagineart_output'),
    ({'durationSeconds': 31}, 'first_frame', False, 'imagineart_output'),
    ({'resolution': '4K'}, 'first_frame', False, 'imagineart_output'),
    ({'aspectRatio': '2:3'}, 'first_frame', False, 'imagineart_parameters'),
    ({'generateAudio': False}, 'first_frame', False, 'imagineart_parameters'),
    ({'generateAudio': False}, 'first_frame', True, 'imagineart_parameters'),
])
def test_video_parameters_reject_unsupported_values(intent, mode, has_media, code):
    with pytest.raises(ProjectError) as failure:
        parameters(config(), intent, mode, has_media)
    assert failure.value.code == code


def test_wrong_model_or_address_is_rejected():
    for change in ({'modelId': 'seedance-2.0'}, {'url': 'https://example.test/v1'}):
        with pytest.raises(ProjectError) as failure:
            parameters({**config(), **change}, {}, 'first_frame', False)
        assert failure.value.code == 'imagineart_model'


@pytest.mark.anyio
async def test_image_edit_uploads_references_and_sends_only_catalog_fields():
    media, cloud = Media(), Cloud()
    first, second = media.add(), media.add()
    job = task('image', referenceIds=[first, second])
    suffix, data = await adapter(media, cloud).generate(config('image'), job, submitted)
    assert (suffix, data) == ('png', cloud.image_result)
    assert cloud.uploads == 2
    assert cloud.submitted() == [{'model': 'imagineart-2.0-edit', 'input': {
        'prompt': 'A lighthouse at dawn', 'aspect_ratio': 'auto',
        'image_urls': ['https://asset.imagine.art/processed/asset-1',
                       'https://asset.imagine.art/processed/asset-2']}}]


@pytest.mark.anyio
async def test_video_frames_and_references_send_exact_inputs():
    media, cloud = Media(), Cloud()
    first, last = media.add(), media.add()
    job = task(referenceIds=[first, last],
               referenceRoles=[{'assetId': first, 'role': 'first_frame'},
                               {'assetId': last, 'role': 'last_frame'}])
    suffix, data = await adapter(media, cloud).generate(config(), job, submitted)
    assert (suffix, data) == ('mp4', cloud.video_result)
    assert cloud.submitted() == [{'model': 'seedance-2.5-frames', 'input': {
        'prompt': 'A lighthouse at dawn', 'resolution': '720P', 'duration': 5,
        'image_url': 'https://asset.imagine.art/processed/asset-1',
        'end_image_url': 'https://asset.imagine.art/processed/asset-2'}}]

    media, cloud = Media(), Cloud()
    picture, voice = media.add(), media.add('audio')
    job = task(videoMode='reference', referenceIds=[picture, voice],
               parameters=parameters(config(), {'generateAudio': False, 'durationSeconds': 8,
                                                'resolution': '1080P', 'aspectRatio': '9:16'},
                                     'reference', True))
    await adapter(media, cloud).generate(config(), job, submitted)
    assert cloud.submitted() == [{'model': 'seedance-2.5-references', 'input': {
        'prompt': 'A lighthouse at dawn', 'resolution': '1080P', 'duration': 8,
        'aspect_ratio': '9:16', 'generate_audio': False,
        'reference_image_urls': ['https://asset.imagine.art/processed/asset-1'],
        'reference_audio_urls': ['https://asset.imagine.art/processed/asset-2']}}]


@pytest.mark.anyio
async def test_text_to_video_and_image_need_no_upload():
    for kind in ('video', 'image'):
        media, cloud = Media(), Cloud()
        await adapter(media, cloud).generate(config(kind), task(kind), submitted)
        assert cloud.uploads == 0
        assert cloud.submitted()[0]['model'] == (VIDEO_MODEL if kind == 'video' else IMAGE_MODEL)


@pytest.mark.anyio
@pytest.mark.parametrize('prompt,code', [('', 'imagineart_prompt'),
                                         ('x' * 2001, 'imagineart_prompt')])
async def test_prompt_limits_reject_before_any_request(prompt, code):
    media, cloud = Media(), Cloud()
    with pytest.raises(ProjectError) as failure:
        await adapter(media, cloud).generate(config(), task(prompt=prompt), submitted)
    assert failure.value.code == code
    assert cloud.requests == []


@pytest.mark.anyio
async def test_known_generation_recovers_by_polling_without_resubmitting():
    media, cloud = Media(), Cloud()
    job = task(externalTaskId='gen-1')
    suffix, data = await adapter(media, cloud).generate(config(), job, submitted)
    assert (suffix, data) == ('mp4', cloud.video_result)
    assert cloud.submitted() == []


@pytest.mark.anyio
async def test_failed_generation_is_a_provider_failure():
    media, cloud = Media(), Cloud(status='failed')
    with pytest.raises(GenerationError) as failure:
        await adapter(media, cloud).generate(config(), task(), submitted)
    assert failure.value.details.providerStatus == 'failed'


@pytest.mark.anyio
async def test_cancel_is_honest_about_the_missing_endpoint():
    with pytest.raises(ProjectError) as failure:
        await adapter(Media(), Cloud()).cancel(config(), 'gen-1')
    assert failure.value.code == 'imagineart_cancel'


@pytest.mark.anyio
async def test_extensionless_signed_url_takes_format_from_result_bytes():
    url = 'https://cdn.example.test/result?signature=private'
    media, cloud = Media(), Cloud(image_format='JPEG', image_url=url)
    locators = []

    async def result_ready(suffix, locator):
        locators.append((suffix, locator))

    suffix, data = await adapter(media, cloud).generate(
        config('image'), task('image'), submitted, result_ready=result_ready)
    assert (suffix, data) == ('jpg', cloud.image_result)
    assert locators == [('png', url), ('jpg', url)]


@pytest.mark.anyio
async def test_saved_result_recovers_without_the_old_connection_key():
    url = 'https://cdn.example.test/result?signature=private'
    cloud = Cloud(image_format='WEBP', image_url=url)
    suffix, data = await adapter(Media(), cloud).resume_result(
        {**config('image'), 'apiKey': ''}, 'png', url)
    assert (suffix, data) == ('webp', cloud.image_result)


@pytest.mark.anyio
async def test_unrecognized_image_bytes_are_not_recorded_as_png():
    cloud = Cloud()
    cloud.image_result = b'not-an-image'
    with pytest.raises(GenerationError):
        await adapter(Media(), cloud).resume_result(
            config('image'), 'png', 'https://cdn.example.test/result?signature=private')
