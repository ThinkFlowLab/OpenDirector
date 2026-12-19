import asyncio
import json
from decimal import Decimal
from io import BytesIO
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from generation_helpers import policy, review
from opendirector.application.creation.creation_canvas import CreationCanvas
from opendirector.application.creation.creation_generation import CreationGeneration
from opendirector.application.media_tools.creation_tool_assets import CreationToolAssets
from opendirector.application.media_tools.tool_tasks import ToolTasks
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.domain.projects import ProjectError
from opendirector.domain.providers.opendev_magi import BASE, MODEL, PROTOCOL
from opendirector_api.main import create_app
from test_creation_generation_service import anyio_backend
from test_tool_lifecycle import until
from test_tool_tasks import H3, SAM3, ZIMAGE, images_server, png, project, segmentation_server, upload

pytestmark = pytest.mark.cpu
STORAGE = dict(accessKey='fixture-access', secretKey='fixture-secret', bucket='fixture-bucket', region='cn-beijing')


def configured(store, model, key='fixture-api-key'):
    configs = ModelConfigs(store.local.repository)
    kind, url, name = model
    saved = configs.save(kind, url, name, key, connection_type='self_hosted', auth_mode='bearer',
        protocol='vllm_omni' if kind in {'video', 'vision'} else 'openai', capability_auto_check=False)
    configs.set_price(saved['id'], dict(unit='request', rate='0.40', currency='USD'))
    configs.save_storage(saved['id'], STORAGE)
    return configs, saved


def assert_private_records(store, pid, runner, service, secrets):
    snapshot = store.snapshot(pid)
    values = [snapshot.model_dump_json(), json.dumps(CreationCanvas(store, runner).project_view(snapshot), default=str),
              json.dumps(service.list(pid))]
    directory = service._directory(pid)
    values.extend(path.read_text(encoding='utf-8') for path in directory.rglob('*.json'))
    assert all(secret not in value for value in values for secret in secrets)
    for request in snapshot.spendRequests:
        for model in (request.toolTask or {}).get('modelSnapshots', {}).values():
            assert not {'apiKey', 'nextLabsToken', 'capabilityAutoCheck', 'availability'} & model.keys()
            assert model['storage'] == {'bucket': STORAGE['bucket'], 'region': STORAGE['region']}


@pytest.mark.anyio
@pytest.mark.parametrize('preview', [False, True])
@pytest.mark.parametrize('decision', ['approve', 'cancel'])
async def test_tool_review_keeps_credentials_private_and_uses_current_key(project, preview, decision):
    store, pid, session = project
    configs, model = configured(store, SAM3 if preview else ZIMAGE)
    source = upload(store, pid, session, 'source.png', png())
    calls, headers = [], []
    provider = segmentation_server(calls, {'person': [(0.9, (0, 0, 12, 16))]}) if preview else images_server(calls)

    def handle(request):
        headers.append(request.headers.get('authorization'))
        return provider(request)

    service = ToolTasks(store.local, configs, CreationToolAssets(store), projects=store, transport=httpx.MockTransport(handle))
    runner = CreationGeneration(store, configs)
    runner.tool_tasks = service
    value = (dict(id=str(uuid4()), sourceAssetId=source, modelConfigId=model['id'], prompt='person') if preview else
        dict(id=str(uuid4()), tool='image-presets', sourceAssetIds=[source], parameters={'preset': 'storyboard'}))
    submit = service.selection_preview if preview else service.submit
    secrets = ['fixture-api-key', STORAGE['accessKey'], STORAGE['secretKey'], 'rotated-api-key']
    try:
        await runner.execute(policy(store, UUID(pid), threshold='0.01'), session=session)
        result = await submit(pid, value, session)
        assert result['status'] == 'awaiting_confirmation' and not calls
        assert_private_records(store, pid, runner, service, secrets)
        config = configs.resolve(model['id'], model['kind'])
        configs.save(config['kind'], config['url'], config['modelId'], 'rotated-api-key', config_id=config['id'],
            connection_type=config['connectionType'], protocol=config['protocol'], auth_mode='bearer')
        waiting = store.snapshot(pid).spendRequests[-1]
        receipt = await runner.execute(review(UUID(pid), waiting, decision=decision), session=session)
        assert receipt.status == 'applied'
        await asyncio.gather(*list(service.jobs.values()))
        if decision == 'cancel':
            assert not calls and not store.snapshot(pid).spendCalls
        else:
            result = await submit(pid, value, session)
            assert result['instances'] if preview else result['status'] == 'succeeded'
            count = 1 if preview else 4
            assert len(calls) == count and headers == ['Bearer rotated-api-key'] * count
            assert sum(call.calculated for call in store.snapshot(pid).spendCalls) == Decimal('0.40') * count
            assert (await submit(pid, value, session)) == result
            assert len(calls) == count
        assert_private_records(store, pid, runner, service, secrets)
    finally:
        await service.close()
        await runner.close()


@pytest.mark.anyio
@pytest.mark.parametrize('changed', ['credentials', 'url', 'bucket'])
async def test_restart_resolves_private_credentials_without_repricing_or_retargeting(project, monkeypatch, changed):
    store, pid, session = project
    configs, model = configured(store, ZIMAGE)
    source = upload(store, pid, session, 'source.png', png())
    calls, headers = [], []
    provider = images_server(calls)
    def handle(request):
        headers.append(request.headers.get('authorization'))
        return provider(request)
    make = lambda: ToolTasks(store.local, configs, CreationToolAssets(store), projects=store,
                             transport=httpx.MockTransport(handle))
    old, runner = make(), CreationGeneration(store, configs)
    value = dict(id=str(uuid4()), tool='image-presets', sourceAssetIds=[source], parameters={'preset': 'storyboard'})
    def interrupted(*args):
        raise OSError('interruption before tool file publication')
    monkeypatch.setattr(old, '_write', interrupted)
    try:
        with pytest.raises(OSError, match='before tool file publication'):
            await old.submit(pid, value, session)
        accepted = store.snapshot(pid).spendRequests[-1]
        assert accepted.status == 'accepted' and not calls
        assert_private_records(store, pid, runner, old, ['fixture-api-key', STORAGE['accessKey'], STORAGE['secretKey']])
    finally:
        await old.close()
    config = configs.resolve(model['id'], model['kind'])
    configs.save(config['kind'], 'http://other-model/v1' if changed == 'url' else config['url'],
        config['modelId'], 'rotated-api-key', config_id=config['id'], connection_type=config['connectionType'],
        protocol=config['protocol'], auth_mode='bearer')
    configs.save_storage(model['id'], {**STORAGE, 'accessKey': 'rotated-access', 'secretKey': 'rotated-secret',
        'bucket': 'another-bucket' if changed == 'bucket' else STORAGE['bucket']})
    configs.set_price(model['id'], dict(unit='request', rate='9', currency='USD'))
    restored = make()
    try:
        await restored.start()
        await asyncio.gather(*list(restored.jobs.values()))
        task = restored.get(pid, value['id'])
        assert task['modelSnapshots'] == accepted.toolTask['modelSnapshots']
        if changed == 'credentials':
            assert task['status'] == 'succeeded', task['error']
            assert len(task['outputs']) == len(calls) == 4
            assert headers == ['Bearer rotated-api-key'] * 4
            assert sum(call.calculated for call in store.snapshot(pid).spendCalls) == Decimal('1.60')
            for output in task['outputs']:
                with Image.open(BytesIO(restored.assets.read_bytes(pid, output['id']))) as image:
                    image.verify()
        else:
            assert task['status'] == 'failed' and '模型配置已变化' in task['error']
            assert not calls and not task['outputs']
            assert all(call.state == 'released' for call in store.snapshot(pid).spendCalls)
        before = store.snapshot(pid)
        assert (await restored.submit(pid, value, session))['id'] == value['id']
        await restored.recover()
        assert store.snapshot(pid) == before
        assert_private_records(store, pid, runner, restored,
            ['fixture-api-key', STORAGE['accessKey'], STORAGE['secretKey'], 'rotated-api-key', 'rotated-access', 'rotated-secret'])
    finally:
        await restored.close()
        await runner.close()


def test_execution_and_remote_control_resolve_current_upload_credentials(project):
    store, pid, _ = project
    configs = ModelConfigs(store.local.repository)
    model = configs.save('video', BASE, MODEL, 'fixture-api-key', protocol=PROTOCOL, next_labs_token='fixture-upload-token')
    configs.save_storage(model['id'], STORAGE)
    configs.set_price(model['id'], dict(unit='request', rate='0.40', currency='USD'))
    original = configs.resolve(model['id'], model['kind'])
    snapshot = configs.execution_snapshot({**original, 'futureCredential': 'future-secret'})
    encoded = json.dumps(snapshot)
    assert all(secret not in encoded for secret in ['fixture-api-key', 'fixture-upload-token', 'future-secret',
                                                    STORAGE['accessKey'], STORAGE['secretKey']])
    configs.save('video', BASE, MODEL, 'rotated-api-key', config_id=model['id'], protocol=PROTOCOL,
                 next_labs_token='rotated-upload-token')
    configs.save_storage(model['id'], {**STORAGE, 'accessKey': 'rotated-access', 'secretKey': 'rotated-secret'})
    configs.set_price(model['id'], dict(unit='request', rate='9', currency='USD'))
    service = ToolTasks(store.local, configs, CreationToolAssets(store), projects=store)
    task = {'modelSnapshots': {'video.first_frame': snapshot}}
    runtime = service._remote_config(task, {'capability': 'video.first_frame'})
    assert runtime['apiKey'] == 'rotated-api-key' and runtime['nextLabsToken'] == 'rotated-upload-token'
    assert runtime['storage'] == {**STORAGE, 'accessKey': 'rotated-access', 'secretKey': 'rotated-secret'}
    assert runtime['price']['rate'] == '0.40' and json.dumps(snapshot) == encoded
    assert service._execution_config(snapshot) == runtime
    configs.save('video', BASE, MODEL, '', config_id=model['id'], protocol=PROTOCOL, next_labs_token='')
    assert service._execution_config(snapshot)['nextLabsToken'] == ''
    configs.save_storage(model['id'], {'region': 'cn-shanghai'})
    with pytest.raises(ProjectError, match='模型配置已变化'):
        service._execution_config(snapshot)


@pytest.mark.anyio
async def test_remote_recovery_and_cancel_do_not_require_the_old_upload_location(project):
    store, pid, session = project
    configs, model = configured(store, H3)
    source = upload(store, pid, session, 'poster.png', png())
    requests = []
    def handle(request):
        requests.append((request.method, request.url.path, request.headers.get('authorization')))
        status = 'cancelled' if request.method == 'DELETE' else 'in_progress'
        return httpx.Response(200, json={'id': 'original', 'status': status})
    make = lambda: ToolTasks(store.local, configs, CreationToolAssets(store), projects=store,
        transport=httpx.MockTransport(handle), poll_interval=.01)
    value = dict(id=str(uuid4()), tool='dynamic-poster', sourceAssetIds=[source], parameters={})
    service = make()
    try:
        await service.submit(pid, value, session)
        await until(lambda: any(call.get('externalTaskId') for call in service.get(pid, value['id'])['modelCalls']))
    finally:
        await service.close()
    config = configs.resolve(model['id'], model['kind'])
    configs.save(config['kind'], config['url'], config['modelId'], 'rotated-api-key', config_id=config['id'],
        connection_type=config['connectionType'], protocol=config['protocol'], auth_mode='bearer')
    configs.save_storage(model['id'], {'bucket': 'new-upload-bucket'})
    restored = make()
    try:
        await restored.start()
        assert ('GET', '/v1/videos/original', 'Bearer rotated-api-key') in requests
        task = await restored.cancel(pid, value['id'], session)
        assert task['remoteCancellation'] == 'confirmed'
        assert ('DELETE', '/v1/videos/original', 'Bearer rotated-api-key') in requests
        await restored.recover()
        assert sum(method == 'POST' for method, _, _ in requests) == 1
        assert sum(method == 'DELETE' for method, _, _ in requests) == 1
        assert task['modelCalls'][0]['externalTaskId'] == 'original'
        assert all(secret not in json.dumps(task) for secret in ['fixture-api-key', 'rotated-api-key', STORAGE['secretKey']])
    finally:
        await restored.close()


@pytest.mark.parametrize('preview', [False, True])
def test_http_full_project_and_confirmation_history_never_expose_storage_keys(project, preview):
    store, pid, session = project
    _, model = configured(store, SAM3 if preview else ZIMAGE)
    source = upload(store, pid, session, 'source.png', png())
    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session, 'Sec-Fetch-Site': 'same-origin'}
    path = f'/api/creation/projects/{pid}'
    value = (dict(id=str(uuid4()), sourceAssetId=source, modelConfigId=model['id'], prompt='person') if preview else
        dict(id=str(uuid4()), tool='image-presets', sourceAssetIds=[source], parameters={'preset': 'storyboard'}))
    with TestClient(create_app(store.local), headers=headers) as client:
        response = client.post(path + '/commands', json=policy(store, UUID(pid), threshold='0.01').model_dump(mode='json'))
        assert response.status_code == 200
        response = client.post(path + ('/image-selections' if preview else '/tool-tasks'), json=value)
        assert response.status_code == (200 if preview else 202), response.text
        assert response.json()['status'] == 'awaiting_confirmation'
        query = dict(type='project.get', queryId=str(uuid4()), projectId=pid)
        response = client.post(path + '/queries', json=query)
        assert response.status_code == 200
        pending = store.snapshot(pid).spendRequests[-1]
        cancelled = client.post(path + '/commands', json=review(UUID(pid), pending, decision='cancel').model_dump(mode='json'))
        assert cancelled.status_code == 200 and cancelled.json()['status'] == 'applied'
        after = client.post(path + '/queries', json={**query, 'queryId': str(uuid4())})
        assert after.status_code == 200
        for result in (response, after, client.get(path + '/tool-tasks')):
            assert all(secret not in result.text for secret in ['fixture-api-key', STORAGE['accessKey'], STORAGE['secretKey']])
        assert not store.snapshot(pid).spendCalls
