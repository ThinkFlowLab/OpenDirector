"""Managed deployments use fake inference, real configuration storage and HTTP controls."""
import asyncio
from contextlib import contextmanager
import json
from pathlib import Path
import threading
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from opendirector.domain.providers.local_models import load_catalog
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.local_inference import LocalInferenceBackend
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector_api.main import create_app


pytestmark = pytest.mark.cpu


class FakeProcess:
    def __init__(self):
        self.alive = True
        self.url = 'http://127.0.0.1:19231'
        self.token = 'private-inference-key'

    async def stop(self):
        self.alive = False


class FakeBackend(LocalInferenceBackend):
    def __init__(self, repository):
        super().__init__(repository)
        self.installs = 0
        self.downloads = []
        self.launched = []
        self.hold_download = threading.Event()
        self.hold_download.set()
        self.download_holds = {}
        self.hold_prepare = threading.Event()
        self.hold_prepare.set()
        self.prepare_calls = 0
        self.preparing = 0
        self.max_preparing = 0
        self.fail_ready = False
        self.hold_ready = threading.Event()
        self.hold_ready.set()

    def device(self):
        return {'supported': True, 'platform': 'Darwin', 'arch': 'arm64', 'memoryBytes': 16 * 1024 ** 3, 'freeBytes': 80 * 1024 ** 3}

    async def prepare(self, spec, *, on_progress=lambda value: None):
        self.prepare_calls += 1
        self.preparing += 1
        self.max_preparing = max(self.max_preparing, self.preparing)
        on_progress({'phase': 'checking_environment'})
        while not self.hold_prepare.is_set():
            await asyncio.sleep(.01)
        marker = self.root / 'fake-runtime.json'
        if not marker.exists():
            self.installs += 1
            marker.write_text(json.dumps(spec))
        assert json.loads(marker.read_text()) == spec
        self.preparing -= 1

    async def download(self, recipe, revision, progress):
        self.downloads.append((recipe['id'], revision))
        progress({'phase': 'downloading_weights', 'revision': recipe['revision'], 'artifact': recipe['modelId'],
                  'totalBytes': recipe['downloadBytes'], 'completedBytes': (recipe['downloadBytes'] + 3) // 4,
                  'bytesPerSecond': 2 * 1024 ** 2, 'sampledAt': round(time.time() * 1000)})
        held = self.download_holds.get(recipe['id'], self.hold_download)
        while not held.is_set():
            await asyncio.sleep(.01)
        return str(self.root / 'models' / recipe['id']), recipe['revision']

    async def launch(self, recipe, snapshot):
        process = FakeProcess()
        self.launched.append((recipe['id'], process))
        return process

    async def ready(self, process, recipe, *, on_progress=lambda value: None):
        on_progress({'phase': 'waiting_service'})
        while not self.hold_ready.is_set():
            await asyncio.sleep(.01)
        if self.fail_ready:
            raise RuntimeError('Fixture startup failure')

    async def start_gateway(self, acquire):
        if not self.gateway_url:
            self.gateway_url = f'http://127.0.0.1:{21000 + len(self.launched)}'
        return self.gateway_url


@contextmanager
def application(path, backend=None):
    backend = backend or FakeBackend(path)
    app = create_app(LocalProjects(path), local_inference_backend=backend)
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': str(uuid4())}
    with TestClient(app, headers=headers) as client:
        yield client, app.state.local_models, backend


def wait_state(client, deployment_id, state):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        values = client.get('/api/local-models').json()['deployments']
        value = next(item for item in values if item['id'] == deployment_id)
        if value['state'] == state:
            return value
        time.sleep(.01)
    pytest.fail(f'Deployment did not reach {state}: {value}')


def deploy(client, recipe='moss-image-base'):
    response = client.post('/api/local-models', json={'recipeId': recipe})
    assert response.status_code == 202, response.text
    value = response.json()
    return wait_state(client, value['id'], 'ready')


def test_models_share_one_environment_and_register_only_after_readiness(tmp_path):
    with application(tmp_path) as (client, service, backend):
        first = deploy(client)
        models = client.get('/api/model-configs').json()
        assert len(models) == 1 and models[0]['localDeployment']['state'] == 'ready'
        assert models[0]['inputRules']['imageOutputs'][0]['size'] == '512x512'
        assert models[0]['inputRules']['maxImages'] == 0
        assert 'apiKey' not in models[0]
        second = deploy(client, 'moss-tts-nano')
        assert backend.installs == 1
        assert backend.launched[0][1].alive
        assert service.record(first['id'])['state'] == 'ready'
        assert service.record(second['id'])['state'] == 'ready'
        assert service.configs.resolve(first['configId'], 'image', require_running=True)['id'] == first['configId']
        assert backend.prepare_calls == 1
        assert len(service.configs.list()) == 2
    assert all(not process.alive for _, process in backend.launched)


def test_repeated_deploy_is_idempotent_cancel_preserves_revision_and_retry_resumes(tmp_path):
    backend = FakeBackend(tmp_path)
    backend.hold_download.clear()
    with application(tmp_path, backend) as (client, service, _):
        first = client.post('/api/local-models', json={'recipeId': 'moss-image-base'}).json()
        wait_state(client, first['id'], 'downloading')
        again = client.post('/api/local-models', json={'recipeId': 'moss-image-base'}).json()
        assert first['id'] == again['id']
        assert client.get('/api/model-configs').json() == []
        assert client.post(f"/api/local-models/{first['id']}/stop").status_code == 204
        wait_state(client, first['id'], 'stopped')
        pinned = service.record(first['id'])['revision']
        assert pinned == load_catalog()['models'][1]['revision']
        backend.hold_download.set()
        finished = deploy(client)
        assert finished['id'] == first['id'] and backend.downloads[-1][1] == pinned
        assert backend.installs == 1 and len(client.get('/api/model-configs').json()) == 1


def test_active_request_prevents_stopping_its_model_but_allows_other_models(tmp_path):
    with application(tmp_path) as (client, service, _):
        value = deploy(client)
        _, _, release = service.acquire(value['id'], 'Bearer ' + service.token)
        try:
            for path, method, body in [
                (f"/api/local-models/{value['id']}/stop", 'POST', None),
                (f"/api/local-models/{value['id']}", 'DELETE', None),
            ]:
                response = client.request(method, path, json=body)
                assert response.status_code == 409 and response.json()['code'] == 'local_model_busy'
            other = deploy(client, 'moss-tts-nano')
            assert service.record(value['id'])['state'] == 'ready'
            assert service.record(other['id'])['state'] == 'ready'
        finally:
            release()
            release()
        assert client.post(f"/api/local-models/{value['id']}/stop").status_code == 204
        assert service.requests[value['id']] == 0
        assert service.record(other['id'])['state'] == 'ready'


def test_invalid_credentials_and_a_stopped_model_have_different_errors(tmp_path):
    with application(tmp_path) as (client, service, _):
        value = deploy(client)
        for authorization in ['', 'Bearer invalid']:
            with pytest.raises(ProjectError) as caught:
                service.acquire(value['id'], authorization)
            assert caught.value.status == 403 and caught.value.code == 'local_model_auth'
        assert service.record(value['id'])['state'] == 'ready'
        assert client.post(f"/api/local-models/{value['id']}/stop").status_code == 204
        with pytest.raises(ProjectError) as caught:
            service.acquire(value['id'], 'Bearer ' + service.token)
        assert caught.value.status == 503 and caught.value.code == 'local_model_stopped'


def test_download_does_not_block_another_model_and_stop_is_independent(tmp_path):
    backend = FakeBackend(tmp_path)
    backend.download_holds['moss-image-base'] = threading.Event()
    with application(tmp_path, backend) as (client, service, _):
        downloading = client.post('/api/local-models', json={'recipeId': 'moss-image-base'}).json()
        value = wait_state(client, downloading['id'], 'downloading')
        assert value['progress']['completedBytes'] > 0 and value['progress']['bytesPerSecond'] > 0
        other = deploy(client, 'moss-tts-nano')
        assert service.record(downloading['id'])['state'] == 'downloading'
        assert service.record(other['id'])['state'] == 'ready'
        assert backend.prepare_calls == 1
        assert client.post(f"/api/local-models/{downloading['id']}/stop").status_code == 204
        assert service.record(other['id'])['state'] == 'ready'
        assert backend.launched[0][1].alive


def test_concurrent_deployments_wait_for_one_shared_runtime_install(tmp_path):
    backend = FakeBackend(tmp_path)
    backend.hold_prepare.clear()
    with application(tmp_path, backend) as (client, service, _):
        first = client.post('/api/local-models', json={'recipeId': 'moss-image-base'}).json()
        second = client.post('/api/local-models', json={'recipeId': 'moss-tts-nano'}).json()
        assert first['id'] != second['id']
        deadline = time.monotonic() + 3
        while backend.prepare_calls == 0 and time.monotonic() < deadline:
            time.sleep(.01)
        assert backend.prepare_calls == 1 and backend.max_preparing == 1
        assert service.record(second['id'])['progress']['phase'] == 'waiting_runtime'
        backend.hold_prepare.set()
        wait_state(client, first['id'], 'ready')
        wait_state(client, second['id'], 'ready')
        assert backend.prepare_calls == 1 and backend.installs == 1


def test_restart_keeps_model_identity_rotates_credentials_and_never_trusts_old_running_state(tmp_path):
    with application(tmp_path) as (client, service, _):
        original = deploy(client)
        secret = service.configs.resolve(original['configId'], 'image')['apiKey']
    with application(tmp_path) as (client, service, backend):
        row = client.get('/api/model-configs').json()[0]
        assert row['id'] == original['configId'] and row['localDeployment']['state'] == 'stopped'
        assert service.configs.resolve(original['configId'], 'image')['apiKey'] != secret
        response = client.post(f"/api/local-models/{original['id']}/start")
        assert response.status_code == 202
        wait_state(client, original['id'], 'ready')
        assert backend.downloads == []
        assert len(client.get('/api/model-configs').json()) == 1
        assert service.configs.list()[0]['id'] == original['configId']


def test_failure_does_not_publish_model_and_retry_reuses_download(tmp_path):
    backend = FakeBackend(tmp_path)
    backend.fail_ready = True
    with application(tmp_path, backend) as (client, service, _):
        result = client.post('/api/local-models', json={'recipeId': 'moss-image-base'}).json()
        value = wait_state(client, result['id'], 'failed')
        assert value['errorCode'] == 'local_model_start' and value['installed']
        assert client.get('/api/model-configs').json() == []
        assert not backend.launched[0][1].alive
        backend.fail_ready = False
        deploy(client)
        assert len(backend.downloads) == 1
        assert 'private-inference-key' not in client.get('/api/local-models').text


@pytest.mark.parametrize('cancelled', [False, True])
def test_restart_does_not_register_an_unready_deployment(tmp_path, cancelled):
    backend = FakeBackend(tmp_path)
    backend.fail_ready = not cancelled
    if cancelled:
        backend.hold_download.clear()
    with application(tmp_path, backend) as (client, _, _):
        record = client.post('/api/local-models', json={'recipeId': 'moss-image-base'}).json()
        wait_state(client, record['id'], 'downloading' if cancelled else 'failed')
        if cancelled:
            assert client.post(f"/api/local-models/{record['id']}/stop").status_code == 204
        assert client.get('/api/model-configs').json() == []
    with application(tmp_path) as (client, _, _):
        assert client.get('/api/model-configs').json() == []
        assert deploy(client)['configId'] == record['configId']
        assert len(client.get('/api/model-configs').json()) == 1


def test_managed_configs_cannot_be_edited_or_deleted_as_external_services(tmp_path):
    with application(tmp_path) as (client, _, _):
        value = deploy(client)
        response = client.delete('/api/model-configs/' + value['configId'])
        assert response.status_code == 409 and response.json()['code'] == 'local_model_managed'
        response = client.delete('/api/model-services/' + value['configId'])
        assert response.status_code == 409
        assert client.delete('/api/local-models/' + value['id']).status_code == 204
        assert client.get('/api/model-configs').json() == []


def test_controls_keep_local_request_protection_and_reject_untrusted_arguments(tmp_path):
    with application(tmp_path) as (client, _, _):
        assert client.post('/api/local-models', json={'recipeId': 'moss-image-base'},
                           headers={'X-OpenDirector-Request': ''}).status_code == 403
        assert client.get('/api/local-models', headers={'Origin': 'https://untrusted.test'}).status_code == 403
        assert client.post('/api/local-models', json={'recipeId': '../../bad'}).status_code == 409
        assert client.post('/api/local-models', json={'recipeId': 'moss-image-base', 'command': 'arbitrary'}).status_code == 422


def test_asr_is_registered_as_transcription_not_speech_generation(tmp_path):
    with application(tmp_path) as (client, _, _):
        value = deploy(client, 'moss-transcribe-diarize')
        model = next(item for item in client.get('/api/model-configs').json() if item['id'] == value['configId'])
        assert model['protocol'] == 'vllm_omni_asr' and model['inputRules']['profile'] == 'vllm-omni-asr'
        tools = client.get('/api/tools').json()
        assert tools['capabilities']['audio.transcribe'][0]['id'] == model['id']
        assert model['id'] not in [item['id'] for item in tools['capabilities'].get('audio.speech', [])]


def test_runtime_lock_is_released_across_threads_and_exclusive(tmp_path):
    first = LocalInferenceBackend(tmp_path)
    second = LocalInferenceBackend(tmp_path)
    async def run():
        await asyncio.to_thread(first.open)
        with pytest.raises(ProjectError) as caught:
            await asyncio.to_thread(second.open)
        assert caught.value.code == 'local_model_locked'
        await first.close()
        assert await asyncio.to_thread(second.open) == []
        await second.close()
    asyncio.run(run())
