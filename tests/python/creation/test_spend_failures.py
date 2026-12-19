import asyncio
from decimal import Decimal

import httpx
import pytest

from generation_helpers import command, policy
from opendirector.application.creation.creation_generation import CreationGeneration
from opendirector.application.creation.creation_spend import observe, review_status
from opendirector.application.media_tools.creation_tool_assets import CreationToolAssets
from opendirector.application.media_tools.tool_tasks import ToolTasks
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.integrations.providers import GenerationProviders
from opendirector.integrations.generation_errors import provider_failure, transport_failure
from test_creation_canvas_service import project
from test_creation_generation_service import anyio_backend
from test_creation_parameters import done, png
from test_tool_tasks import ZIMAGE, configure, upload
from uuid import uuid4

pytestmark = pytest.mark.cpu


@pytest.mark.parametrize('error_type,expected', [(httpx.ConnectError, 'not_sent'), (httpx.ConnectTimeout, 'not_sent'),
    (httpx.PoolTimeout, 'not_sent'), (httpx.ReadTimeout, None), (httpx.WriteError, None), (httpx.RemoteProtocolError, None)])
def test_transport_evidence_is_limited_to_pre_send_failures(error_type, expected):
    assert transport_failure('submit', kind=error_type.__name__).details.submissionOutcome == expected
    assert transport_failure('download', kind=error_type.__name__).details.submissionOutcome is None
    assert transport_failure('poll', kind=error_type.__name__).details.submissionOutcome is None


@pytest.mark.parametrize('code,expected', [('1026', 'rejected'), ('1027', None), ('1004', 'rejected'), ('1001', None)])
def test_minimax_input_refusal_does_not_release_generated_output(code, expected):
    failure = provider_failure({'error': {'code': code}}, stage='submit', http_status=200, provider='minimax')
    assert failure.details.submissionOutcome == expected


def failed_response(kind, request):
    if kind == 'connect':
        raise httpx.ConnectError('fixture connection refused', request=request)
    if kind == 'read':
        raise httpx.ReadTimeout('fixture response lost', request=request)
    if kind == 'download':
        if request.method == 'POST':
            return httpx.Response(200, json={'data': [{'url': 'http://fixture.invalid/result.png'}]})
        return httpx.Response(403, json={'error': {'code': 'access_denied'}})
    status, code = {'rejected': (400, 'invalid_request_error'), 'quota': (429, 'insufficient_quota'),
                    'server': (500, 'internal_error'), 'output': (400, 'OutputImageSensitiveContentDetected')}[kind]
    return httpx.Response(status, json={'error': {'code': code}})


@pytest.mark.anyio
@pytest.mark.parametrize('kind,reason', [('connect', 'not_sent'), ('rejected', 'rejected'), ('quota', 'rejected'),
                                      ('read', None), ('server', None), ('output', None), ('download', None)])
async def test_failed_generation_releases_only_proven_unaccepted_calls(project, kind, reason):
    store, pid, session = project
    configs = ModelConfigs(store.local.repository)
    model = configs.save('image', 'http://fixture.invalid/v1', 'image', '', connection_type='self_hosted', auth_mode='none')
    configs.set_price(model['id'], dict(rate='.40', unit='request', currency='USD'))
    runner = CreationGeneration(store, configs)
    requests = []
    def provider(request):
        requests.append(request.method)
        return failed_response(kind, request)
    runner.provider = GenerationProviders(runner.store, transport=httpx.MockTransport(provider))
    try:
        await runner.execute(policy(store, pid, cap='.40'), session=session)
        submit = command(project, model, parameters=dict(size='1024x1024'))
        receipt = await runner.execute(submit, session=session)
        assert receipt.status == 'accepted', receipt
        await done(runner)
        snapshot = store.snapshot(pid)
        job, call = snapshot.jobs[0], snapshot.spendCalls[0]
        assert job.status in {'failed', 'interrupted'}
        assert call.state == ('released' if reason else 'completed' if kind == 'download' else 'submitted')
        assert call.releaseReason == reason
        assert job.errorDetails.submissionOutcome == reason
        status = review_status(snapshot)
        assert status['available'] == (Decimal('.40') if reason else 0)
        previous = list(requests)
        assert await runner.execute(submit, session=session) == receipt
        await done(runner)
        saved = runner.get_job(pid, job.id)
        runner.checkpoint(pid, runner.task(saved), str(runner.directory(pid)))
        await runner.start()
        await done(runner)
        if kind == 'download':
            assert previous == ['POST', 'GET']
            assert requests == [*previous, 'GET', 'GET']
            assert review_status(store.snapshot(pid))['settled'] == Decimal('.40')
        else:
            assert requests == previous
        assert store.snapshot(pid).spendCalls == snapshot.spendCalls
        if reason:
            observe(store, pid, call.id, 'submitted')
            observe(store, pid, call.id, 'released', releaseReason=reason)
            assert store.snapshot(pid).spendCalls == snapshot.spendCalls
        second = await runner.execute(command(project, model, prompt='second'), session=session)
        assert len(second.jobIds) == (1 if reason else 0)
        await done(runner)
    finally:
        await runner.close()


@pytest.mark.anyio
@pytest.mark.parametrize('kind,reason', [('connect', 'not_sent'), ('rejected', 'rejected'), ('read', None), ('output', None)])
async def test_failed_tool_call_releases_uncalled_recipe_steps_and_only_proven_failure(project, kind, reason):
    store, pid, session = project
    configs = configure(store, ZIMAGE)
    configs.set_price(configs.list()[0]['id'], dict(rate='.40', unit='request', currency='USD'))
    source = upload(store, str(pid), session, 'source.png', png((1024, 1024)))
    requests = []
    def provider(request):
        requests.append(request)
        return failed_response(kind, request)
    service = ToolTasks(store.local, configs, CreationToolAssets(store), projects=store,
                        transport=httpx.MockTransport(provider))
    value = dict(id=str(uuid4()), tool='image-presets', sourceAssetIds=[source], parameters={'preset': 'storyboard'})
    try:
        await service.submit(str(pid), value, session)
        await asyncio.gather(*tuple(service.jobs.values()))
        task = service.get(str(pid), value['id'])
        assert task['status'] == 'failed' and not task['outputs']
        calls = store.snapshot(pid).spendCalls
        assert len(calls) == 4 and len(requests) == 1
        assert calls[0].state == ('released' if reason else 'submitted')
        assert calls[0].releaseReason == reason
        assert all(c.state == 'released' for c in calls[1:])
        assert review_status(store.snapshot(pid))['held'] == (0 if reason else Decimal('.40'))
        await service.submit(str(pid), value, session)
        assert store.snapshot(pid).spendCalls == calls and len(requests) == 1
    finally:
        await service.close()
