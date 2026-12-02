"""Exercise OpenDev MAGI-2 through the shared storyboard and Agent commands."""
import json
import socket
import subprocess
from uuid import uuid4

import httpx
import pytest

from generation_helpers import command, new_project, settled
from opendirector.agent.tools import AgentTools
from opendirector.application.creation_generation import CreationGeneration
from opendirector.domain.opendev_magi import BASE, MODEL, PROTOCOL
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.integrations.providers import GenerationProviders


pytestmark = pytest.mark.cpu
API_KEY = 'fixture-opendev-key'
LINKS = [
    {'kind': 'image', 'url': 'https://assets.example.org/image.webp'},
    {'kind': 'video', 'url': 'https://assets.example.org/clip.mp4'},
    {'kind': 'audio', 'url': 'https://assets.example.org/voice.mp3'},
]


@pytest.fixture
def anyio_backend():
    return 'asyncio'


@pytest.fixture(scope='module')
def mp4(tmp_path_factory):
    path = tmp_path_factory.mktemp('opendev-magi') / 'output.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=blue:s=64x64:r=24',
                    '-t', '4', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(path)], check=True)
    return path.read_bytes()


def configured(tmp_path):
    project = new_project(tmp_path)
    configs = ModelConfigs(tmp_path)
    model = configs.save('video', BASE, MODEL, API_KEY, protocol=PROTOCOL)
    return project, model, CreationGeneration(project[0], configs)


@pytest.mark.anyio
@pytest.mark.parametrize('source', ['ui', 'agent'])
async def test_generate_adopt_and_reopen(tmp_path, monkeypatch, mp4, source):
    (projects, pid, session), model, runner = configured(tmp_path)
    assert model['inputRules']['outputResolutions'] == ['1080P']
    assert model['inputRules']['generateAudioOptions'] == [True, False]
    remote_links = LINKS if source == 'agent' else []
    request = command((projects, pid, session), model, prompt='Animate the storyboard',
        parameters={'videoMode': 'reference', 'durationSeconds': 4, 'aspectRatio': '9:16',
                    'generateAudio': False, 'referenceMediaUrls': remote_links})
    dns = socket.getaddrinfo
    monkeypatch.setattr(socket, 'getaddrinfo', lambda host, port, *args, **kwargs:
        [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', port))]
        if host == 'assets.example.org' else dns(host, port, *args, **kwargs))
    events = []

    def wire(call):
        events.append((call.method, call.url.path))
        if call.method == 'POST':
            assert call.url.path == '/miga/v2/generations'
            assert call.headers['authorization'] == f'Bearer {API_KEY}'
            media = [{'type': 'reference_' + link['kind'], link['kind']: {'url': link['url']}}
                     for link in remote_links]
            assert json.loads(call.content) == {
                'model': 'magi-2', 'parts': [{'type': 'text', 'text': 'Animate the storyboard'}, *media],
                'duration': 4, 'aspectRatio': '9:16', 'resolution': '1080p', 'generateAudio': False,
            }
            return httpx.Response(200, json={'id': 'fixture-task'})
        if call.url.path.startswith('/miga/v2/'):
            assert call.url.path == '/miga/v2/generations/fixture-task'
            assert call.headers['authorization'] == f'Bearer {API_KEY}'
            attempts = events.count(('GET', call.url.path))
            if attempts == 1:
                return httpx.Response(200, json={'id': 'fixture-task', 'status': 'processing'})
            if attempts == 2:
                raise httpx.ReadTimeout('simulated status timeout', request=call)
            return httpx.Response(200, json={'id': 'fixture-task', 'status': 'succeeded',
                'output': {'videoUrl': 'https://assets.example.org/result.mp4?fixture=output'}})
        assert call.url.path == '/result.mp4'
        assert call.headers['host'] == 'assets.example.org'
        assert 'authorization' not in call.headers
        return httpx.Response(200, content=mp4)

    runner.provider = GenerationProviders(runner.store, httpx.MockTransport(wire))
    runner.provider.opendev_magi.poll_interval = 0
    runner.provider.opendev_magi.retry_delays = (0,)
    try:
        if source == 'agent':
            tools = AgentTools(projects, runner, runner.configs)
            turn, call_id = uuid4(), 'opendev-magi'
            args = request.model_dump(mode='json', exclude={'commandId', 'projectId'})
            receipt = await tools.execute(pid, turn, session, call_id, 'execute_command', args, [], None)
            assert receipt['status'] == 'accepted', receipt
            assert await tools.execute(pid, turn, session, call_id, 'execute_command', args, [], None) == receipt
        else:
            receipt = await runner.execute(request, session=session)
            assert receipt.status == 'accepted', receipt
        await settled(runner)
        current = projects.snapshot(pid)
        job = current.jobs[-1]
        assert job.status == 'succeeded', job
        assert job.externalTaskId == 'fixture-task' and job.adopted
        assert job.execution.generateAudio is False
        assert [link.model_dump() for link in job.inputSnapshot.spec.parameters.referenceMediaUrls] == remote_links
        assert current.results[-1].jobId == job.id
        assert current.assets[-1].metadata.durationSeconds == 4
        reopened = type(projects)(type(projects.local)(tmp_path)).snapshot(pid)
        assert reopened.jobs == current.jobs and reopened.results == current.results
        assert events == [
            ('POST', '/miga/v2/generations'),
            *[('GET', '/miga/v2/generations/fixture-task')] * 3,
            ('GET', '/result.mp4'),
        ]
    finally:
        await runner.close()


@pytest.mark.parametrize(('parameters', 'prompt', 'code'), [
    ({'referenceMediaUrls': [{'kind': 'image', 'url': 'https://127.0.0.1/image.png'}]}, 'Animate', 'opendev_magi_url'),
    ({'referenceMediaUrls': [LINKS[1]] * 6}, 'Animate', 'opendev_magi_reference_count'),
    ({'durationSeconds': 4.5}, 'Animate', 'invalid_input'),
    ({}, 'x' * 15001, 'opendev_magi_prompt'),
])
def test_reject_invalid_inputs_before_acceptance(tmp_path, parameters, prompt, code):
    project, model, runner = configured(tmp_path)
    receipt = runner.prepare(command(project, model, prompt=prompt, parameters=parameters), session=project[2])
    assert receipt.status == 'rejected'
    assert receipt.issues[0].code == code
    assert not project[0].snapshot(project[1]).jobs


@pytest.mark.anyio
async def test_unknown_submission_preserves_job_without_retry(tmp_path):
    project, model, runner = configured(tmp_path)
    methods = []

    def timeout(call):
        methods.append(call.method)
        raise httpx.ReadTimeout('simulated submission timeout', request=call)

    runner.provider = GenerationProviders(runner.store, httpx.MockTransport(timeout))
    try:
        receipt = await runner.execute(command(project, model), session=project[2])
        assert receipt.status == 'accepted', receipt
        await settled(runner)
        job = project[0].snapshot(project[1]).jobs[-1]
        assert job.externalTaskId is None and job.errorDetails.category == 'submission_unknown'
        assert job.recovery == 'review' and job.resumeAllowed is False
        assert methods == ['POST']
    finally:
        await runner.close()


@pytest.mark.anyio
async def test_opendev_seedance_preset_reuses_ark_wire(tmp_path, mp4):
    project = new_project(tmp_path)
    configs = ModelConfigs(tmp_path)
    model = configs.save('video', BASE + '/seedance/api/v3', 'doubao-seedance-2-0-260128',
                         API_KEY, protocol='volcengine')
    runner = CreationGeneration(project[0], configs)
    endpoint = '/seedance/api/v3/contents/generations/tasks'
    requests = []

    def wire(call):
        requests.append((call.method, call.url.path))
        if call.method == 'POST':
            assert call.url.path == endpoint
            assert call.headers['authorization'] == f'Bearer {API_KEY}'
            body = json.loads(call.content)
            assert body['content'] == [{'type': 'text', 'text': 'Animate'}]
            assert body['model'] == model['modelId']
            assert type(body['duration']) is int and body['duration'] == 4
            return httpx.Response(200, json={'id': 'seedance-task'})
        if call.url.path == endpoint + '/seedance-task':
            return httpx.Response(200, json={'status': 'succeeded',
                'content': {'video_url': 'https://assets.example.org/result.mp4'}})
        assert call.url.path == '/result.mp4'
        assert 'authorization' not in call.headers
        return httpx.Response(200, content=mp4)

    runner.provider = GenerationProviders(runner.store, httpx.MockTransport(wire), poll_interval=0)
    try:
        request = command(project, model, prompt='Animate',
                          parameters={'durationSeconds': 4, 'aspectRatio': '16:9'})
        receipt = await runner.execute(request, session=project[2])
        assert receipt.status == 'accepted', receipt
        await settled(runner)
        job = project[0].snapshot(project[1]).jobs[-1]
        assert job.status == 'succeeded' and job.adopted
        assert requests == [('POST', endpoint), ('GET', endpoint + '/seedance-task'), ('GET', '/result.mp4')]
    finally:
        await runner.close()
