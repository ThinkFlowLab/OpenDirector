import asyncio
import base64
import json
from decimal import Decimal
from threading import Event
from uuid import UUID, uuid4

import httpx
import pytest

from generation_helpers import command, policy, review, settled
from opendirector.application.creation import creation_groups, pipeline_spend
from opendirector.application.creation.creation_generation import CreationGeneration
from opendirector.application.creation.creation_pipeline import PipelineExecutor
from opendirector.application.creation.creation_spend import review_status
from opendirector.agent.tools import AgentTools
from opendirector.domain.creation.commands import parse_command
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.integrations.providers import GeneratedArtifact, GenerationProviders
from opendirector.integrations.volcengine import VolcengineGeneration
from opendirector_api.main import create_app
from test_creation_canvas_service import media, project, send, ver
from test_creation_generation_service import HARNESS_PROOF
from test_creation_parameters import png
from test_generation_recovery import video
from test_pipeline import anyio_backend, _wait_pipeline, _link

pytestmark = [pytest.mark.cpu, pytest.mark.ready]


def image_pipeline(project, *, prompts=('first', 'second')):
    store, pid, session = project
    configs = ModelConfigs(store.local.repository)
    model = configs.save('image', 'http://fixture.invalid/v1', 'image', 'fixture-key', connection_type='api', protocol='openai')
    configs.set_price(model['id'], dict(unit='request', rate='0.60', currency='USD'))
    group = uuid4()
    send(store, pid, 'canvas.show', session=session, item=dict(id=group, projectId=pid, kind='group', title='Budget'))
    for prompt in prompts:
        item, spec = media(project, 'image', purpose='generation')
        send(store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', item)], itemId=item.id, parentId=group)
        edited = spec.model_copy(update={'modelConfigId': UUID(model['id']), 'prompt': prompt})
        send(store, pid, 'generationSpec.update', session=session, versions=[ver('generation_spec', spec)], spec=edited)
    runner = CreationGeneration(store, configs)
    pipelines = PipelineExecutor(store, runner, configs)
    runner.pipelines = pipelines
    calls = []
    async def provider(request):
        calls.append(request)
        return httpx.Response(200, json={'data': [dict(b64_json=base64.b64encode(png((1024, 1024))).decode())]})
    runner.provider = GenerationProviders(runner.store, transport=httpx.MockTransport(provider))
    start = parse_command(dict(type='pipeline.start', projectId=pid, commandId=uuid4(),
                              payload=dict(scope=dict(kind='group', groupId=group))))
    return runner, pipelines, calls, start, model


def recover_job(pid, job):
    return parse_command(dict(commandId=uuid4(), projectId=pid, type='job.recover',
        expectedVersions=[ver('job', job)], payload=dict(jobId=job.id)))


async def stage_pipeline(project, runner, pipelines, start, monkeypatch, *, linked):
    store, pid, session = project
    with monkeypatch.context() as setup:
        setup.setattr(pipelines, '_launch', lambda record: None)
        await runner.execute(start, session=session)
    record = pipelines._read(pipelines._path(pid, start.commandId))
    ready = [step for step in record['steps'] if step['status'] == 'pending' and not step['upstreamItemIds']]
    if linked:
        assert await pipelines._admit_ready(record, ready)
    else:
        command = pipeline_spend.command_for(store.snapshot(pid), start.commandId, record['steps'], ready)
        record['spendCommand'] = command.model_dump(mode='json')
        await pipelines._persist(record)
        assert pipelines._prepare_spend(command).status == 'accepted'
    await pipelines.close()
    await runner.close()
    return store.snapshot(pid)


@pytest.mark.anyio
@pytest.mark.parametrize('maximum', [1, 2])
@pytest.mark.parametrize('linked', [False, True])
async def test_api_restart_keeps_admitted_pipeline_requests_under_its_limit(project, monkeypatch, maximum, linked):
    store, pid, session = project
    runner, pipelines, _, start, _ = image_pipeline(project, prompts=('first', 'second', 'third'))
    start = start.model_copy(update={'payload': start.payload.model_copy(update={'maxConcurrency': maximum})})
    before = await stage_pipeline(project, runner, pipelines, start, monkeypatch, linked=linked)
    assert len(before.jobs) == 3 and all(job.status == 'queued' for job in before.jobs)
    requests = []
    entered = [asyncio.Event() for _ in before.jobs]
    released = [asyncio.Event() for _ in before.jobs]
    active = peak = 0
    response = dict(data=[dict(b64_json=base64.b64encode(png((1024, 1024))).decode())])

    async def provider(request):
        nonlocal active, peak
        index = len(requests)
        requests.append(json.loads(request.content))
        active += 1
        peak = max(peak, active)
        entered[index].set()
        try:
            await released[index].wait()
            return httpx.Response(200, json=response)
        finally:
            active -= 1

    startup = PipelineExecutor.start

    async def check_owner(executor):
        assert not executor.generation.jobs, 'Pipeline jobs started before their executor recovered them.'
        await startup(executor)

    monkeypatch.setattr(PipelineExecutor, 'start', check_owner)
    api = create_app(store.local, generation_provider=GenerationProviders(runner.store, transport=httpx.MockTransport(provider)))
    async with api.router.lifespan_context(api):
        try:
            await asyncio.wait_for(entered[maximum - 1].wait(), 10)
            assert len(requests) == maximum
            queued = next(j for j in store.snapshot(pid).jobs if j.status == 'queued')
            headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session,
                       'Accept-Language': 'en-US' if linked else 'zh-CN'}
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url='http://testserver') as client:
                recovery = await client.post(f'/api/creation/projects/{pid}/commands', headers=headers,
                    json=recover_job(pid, queued).model_dump(mode='json'))
            assert recovery.status_code == 200, recovery.text
            result = recovery.json()
            assert result['status'] == 'rejected', result
            assert result['issues'][0]['code'] == 'role_restricted'
            assert ('pipeline' if linked else '流水线') in result['issues'][0]['message']
            assert len(requests) == maximum
            released[0].set()
            await asyncio.wait_for(entered[maximum].wait(), 10)
            for gate in released:
                gate.set()
            assert (await _wait_pipeline(pipelines, pid, start.commandId))['status'] == 'succeeded'
            final = store.snapshot(pid)
            assert peak == maximum
            assert sorted(r['prompt'] for r in requests) == ['first', 'second', 'third']
            assert {job.id: job.inputSnapshot for job in final.jobs} == {job.id: job.inputSnapshot for job in before.jobs}
            assert {call.id: call.line for call in final.spendCalls} == {call.id: call.line for call in before.spendCalls}
            assert all(job.status == 'succeeded' for job in final.jobs)
            assert len(final.assets) == len(final.results) == len(final.spendCalls) == 3
            assert sum(call.calculated for call in final.spendCalls) == Decimal('1.80')
        finally:
            for gate in released:
                gate.set()
    api = create_app(store.local, generation_provider=GenerationProviders(runner.store, transport=httpx.MockTransport(provider)))
    async with api.router.lifespan_context(api):
        assert store.snapshot(pid).jobs == final.jobs
        assert store.snapshot(pid).spendCalls == final.spendCalls
        assert len(requests) == 3


@pytest.mark.anyio
@pytest.mark.parametrize('count, grouped', [(1, False), (2, False), (2, True)], ids=['single', 'batch', 'group'])
async def test_startup_recovers_ordinary_jobs_and_batches(project, count, grouped):
    store, pid, session = project
    runner, pipelines, calls, _, model = image_pipeline(project)
    if grouped:
        requests = [command(project, model) for _ in range(count)]
        group = parse_command(dict(type='generation.group', projectId=pid, commandId=uuid4(),
            expectedVersions=[v for request in requests for v in request.expectedVersions],
            payload=dict(members=[dict(itemId=r.payload.originItemId, specId=r.payload.specId) for r in requests])))
        receipt = creation_groups._prepare(runner, group, group, session, 'ui', None, None)
    else:
        request = command(project, model)
        request = request.model_copy(update={'payload': request.payload.model_copy(update={'batchId': uuid4(), 'batchCount': count if count > 1 else None})})
        receipt = runner.prepare(request, session=session)
    assert receipt.status == 'accepted', receipt
    before = store.snapshot(pid)
    assert len(before.jobs) == count and all(job.status == 'queued' for job in before.jobs)
    if count > 1:
        assert all(job.batchId is not None for job in before.jobs)
    await pipelines.close()
    await runner.close()
    restarted = CreationGeneration(store, runner.configs, runner.provider)
    recovered = PipelineExecutor(store, restarted, runner.configs)
    restarted.pipelines = recovered
    try:
        await restarted.start()
        await recovered.start()
        await settled(restarted)
        final = store.snapshot(pid)
        assert {j.id for j in final.jobs} == {j.id for j in before.jobs}
        assert all(j.status == 'succeeded' for j in final.jobs)
        assert len(calls) == len(final.results) == count
        assert sum(c.calculated for c in final.spendCalls) == Decimal('0.60') * count
    finally:
        await recovered.close()
        await restarted.close()


@pytest.mark.anyio
async def test_unreadable_pipeline_does_not_release_its_jobs_to_generic_startup(project, monkeypatch, caplog):
    store, pid, _ = project
    runner, pipelines, calls, start, _ = image_pipeline(project)
    before = await stage_pipeline(project, runner, pipelines, start, monkeypatch, linked=True)
    restarted = CreationGeneration(store, runner.configs, runner.provider)
    recovered = PipelineExecutor(store, restarted, runner.configs)
    restarted.pipelines = recovered

    def unreadable(path):
        raise PermissionError(path)

    try:
        with monkeypatch.context() as reading:
            reading.setattr(recovered, '_read', unreadable)
            await restarted.start()
            await recovered.start()
            assert not restarted.jobs and not recovered.workers and not calls
            assert 'Could not recover pipeline execution' in caplog.text
            assert store.snapshot(pid).jobs == before.jobs
            assert store.snapshot(pid).spendCalls == before.spendCalls
        await recovered.start()
        assert (await _wait_pipeline(recovered, pid, start.commandId))['status'] == 'succeeded'
        assert len(calls) == len(before.jobs)
    finally:
        await recovered.close()
        await restarted.close()


@pytest.mark.anyio
async def test_pipeline_restart_reuses_completed_image_and_known_remote_video(project, monkeypatch, video, public_cdn):
    store, pid, session = project
    runner, pipelines, _, start, _ = image_pipeline(project, prompts=('first',))
    model = runner.configs.save('video', 'https://ark.test', 'video', 'private')
    runner.configs.set_price(model['id'], dict(unit='request', rate='1.20', currency='USD'))
    item, spec = media(project, 'video', purpose='generation')
    edited = spec.model_copy(update={'modelConfigId': UUID(model['id']), 'prompt': 'video'})
    send(store, pid, 'generationSpec.update', session=session, versions=[ver('generation_spec', spec)], spec=edited)
    send(store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', item)], itemId=item.id,
         parentId=start.payload.scope.groupId)
    before = await stage_pipeline(project, runner, pipelines, start, monkeypatch, linked=True)
    calls, healthy = [], False

    def provider(request):
        calls.append(request)
        if request.method == 'POST':
            if request.url.path.endswith('/images/generations'):
                return httpx.Response(200, json={'data': [dict(b64_json=base64.b64encode(png((1024, 1024))).decode())]})
            return httpx.Response(200, json={'id': 'known-pipeline-video'})
        if request.url.host == 'cdn.test':
            return httpx.Response(200, content=video)
        assert request.url.path.endswith('/known-pipeline-video')
        if not healthy:
            return httpx.Response(503, json={'error': {'code': 'InternalError'}})
        return httpx.Response(200, json={'status': 'succeeded', 'content': {'video_url': 'https://cdn.test/result'}})

    transport = VolcengineGeneration(store, httpx.MockTransport(provider), poll_interval=0, retry_delays=(0, 0))
    interrupted = CreationGeneration(store, runner.configs, transport)
    try:
        for job in before.jobs:
            await interrupted.recover(pid, str(job.id))
        await settled(interrupted)
        saved = store.snapshot(pid)
        assert next(j for j in saved.jobs if j.execution.kind == 'image').status == 'succeeded'
        remote = next(j for j in saved.jobs if j.execution.kind == 'video')
        assert remote.externalTaskId == 'known-pipeline-video' and remote.recovery == 'remote'
    finally:
        await interrupted.close()
    healthy = True
    api = create_app(store.local, generation_provider=transport)
    async with api.router.lifespan_context(api):
        assert (await _wait_pipeline(pipelines, pid, start.commandId))['status'] == 'succeeded'
        final = store.snapshot(pid)
        assert {j.id: j.inputSnapshot for j in final.jobs} == {j.id: j.inputSnapshot for j in before.jobs}
        assert {c.id for c in final.spendCalls} == {c.id for c in before.spendCalls}
        assert len(final.results) == len(final.assets) == 2
        assert sum(c.calculated for c in final.spendCalls) == Decimal('1.80')
        assert sum(r.method == 'POST' for r in calls) == 2
        assert len(calls) == 7
    api = create_app(store.local, generation_provider=transport)
    async with api.router.lifespan_context(api):
        assert store.snapshot(pid).results == final.results
        assert len(calls) == 7


@pytest.mark.anyio
@pytest.mark.parametrize('action', ['pause', 'cancel'])
async def test_restart_reconciles_accepted_jobs_before_pipeline_control(project, monkeypatch, action):
    store, pid, session = project
    runner, pipelines, calls, start, model = image_pipeline(project)
    parent = next(i for i in store.snapshot(pid).canvasItems if i.kind == 'image')
    child, spec = media(project, 'image', purpose='generation')
    edited = spec.model_copy(update={'modelConfigId': UUID(model['id']), 'prompt': 'downstream'})
    send(store, pid, 'generationSpec.update', session=session, versions=[ver('generation_spec', spec)], spec=edited)
    send(store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', child)], itemId=child.id,
         parentId=start.payload.scope.groupId)
    _link(project, parent, child, edited)
    before = await stage_pipeline(project, runner, pipelines, start, monkeypatch, linked=False)
    record = pipelines._read(pipelines._path(pid, start.commandId))
    assert len(before.jobs) == 2 and all(step['jobId'] is None for step in record['steps'])
    record[action + 'Requested'] = True
    pipelines._save(record)
    restarted = CreationGeneration(store, runner.configs, runner.provider)
    recovered = PipelineExecutor(store, restarted, runner.configs)
    restarted.pipelines = recovered
    try:
        await restarted.start()
        await recovered.start()
        state = await _wait_pipeline(recovered, pid, start.commandId, targets=('paused', 'cancelled', 'succeeded', 'failed'))
        assert state['status'] == ('paused' if action == 'pause' else 'cancelled'), state
        snapshot = store.snapshot(pid)
        assert {j.id for j in snapshot.jobs} == {j.id for j in before.jobs}
        assert {c.id for c in snapshot.spendCalls} == {c.id for c in before.spendCalls}
        if action == 'cancel':
            assert not calls
            assert all(j.status == 'cancelled' for j in snapshot.jobs)
            assert all(c.state == 'released' for c in snapshot.spendCalls)
        else:
            assert len(calls) == 2 and all(j.status == 'succeeded' for j in snapshot.jobs)
            assert next(s for s in state['steps'] if s['itemId'] == str(child.id))['status'] == 'pending'
            assert sum(c.calculated for c in snapshot.spendCalls) == Decimal('1.20')
            command = parse_command(dict(type='pipeline.resume', projectId=pid, commandId=uuid4(),
                payload=dict(executionId=start.commandId)))
            await restarted.execute(command, session=session)
            assert (await _wait_pipeline(recovered, pid, start.commandId))['status'] == 'succeeded'
            assert len(calls) == len(store.snapshot(pid).jobs) == 3
    finally:
        await recovered.close()
        await restarted.close()


async def approve_paused_pipeline(project, runner, pipelines, start):
    store, pid, session = project
    await runner.execute(policy(store, pid, threshold='1'), session=session)
    await runner.execute(start, session=session)
    assert (await _wait_pipeline(pipelines, pid, start.commandId,
        targets=('awaiting_confirmation',)))['status'] == 'awaiting_confirmation'
    request = store.snapshot(pid).spendRequests[-1]
    pause = parse_command(dict(type='pipeline.pause', projectId=pid, commandId=uuid4(),
        payload=dict(executionId=start.commandId)))
    await runner.execute(pause, session=session)
    assert (await _wait_pipeline(pipelines, pid, start.commandId))['status'] == 'paused'
    approval = review(pid, request)
    receipt = await runner.execute(approval, session=session)
    assert receipt.status == 'accepted'
    assert await runner.execute(approval, session=session) == receipt
    assert not runner.jobs
    accepted = store.snapshot(pid)
    assert len(accepted.jobs) == 2 and all(job.status == 'queued' for job in accepted.jobs)
    return accepted


@pytest.mark.anyio
async def test_missing_execution_file_keeps_approved_jobs_paused_on_restart(project, monkeypatch, tmp_path):
    store, pid, session = project
    runner, pipelines, calls, start, _ = image_pipeline(project)
    try:
        accepted = await approve_paused_pipeline(project, runner, pipelines, start)
    finally:
        await pipelines.close()
        await runner.close()
    restarted = CreationGeneration(store, runner.configs, runner.provider)
    recovered = PipelineExecutor(store, restarted, runner.configs)
    restarted.pipelines = recovered
    try:
        with monkeypatch.context() as missing:
            missing.setattr(recovered, 'directory', tmp_path)
            assert not recovered._path(pid, start.commandId).exists()
            await restarted.start()
            await recovered.start()
            await settled(restarted)
            assert not calls
            attempt = await restarted.execute(recover_job(pid, accepted.jobs[0]), session=session)
            assert attempt.status == 'rejected' and attempt.issues[0].code == 'role_restricted'
            assert not restarted.jobs and not calls
            saved = store.snapshot(pid)
            assert saved.jobs == accepted.jobs and saved.spendCalls == accepted.spendCalls
        await recovered.start()
        assert (await recovered.status(pid, start.commandId))['status'] == 'paused'
        resume = parse_command(dict(type='pipeline.resume', projectId=pid, commandId=uuid4(),
            payload=dict(executionId=start.commandId)))
        await restarted.execute(resume, session=session)
        assert (await _wait_pipeline(recovered, pid, start.commandId))['status'] == 'succeeded'
        final = store.snapshot(pid)
        assert len(calls) == len(final.results) == len(final.spendCalls) == 2
        assert {job.id for job in final.jobs} == {job.id for job in accepted.jobs}
        assert sum(call.calculated for call in final.spendCalls) == Decimal('1.20')
    finally:
        await recovered.close()
        await restarted.close()


@pytest.mark.anyio
@pytest.mark.parametrize('action, interrupted', [('cancel', False), ('resume', False), ('cancel', True)],
                         ids=['cancel', 'resume', 'interrupted-cancel'])
async def test_approval_while_paused_keeps_jobs_controllable_before_and_after_restart(project, monkeypatch, action, interrupted):
    store, pid, session = project
    runner, pipelines, calls, start, _ = image_pipeline(project)
    try:
        accepted = await approve_paused_pipeline(project, runner, pipelines, start)
        attempt = recover_job(pid, accepted.jobs[0])
        rejected = await runner.execute(attempt, session=session, source='agent')
        assert rejected.status == 'rejected' and rejected.issues[0].code == 'role_restricted'
        assert not runner.jobs and not calls
        assert store.snapshot(pid).spendCalls == accepted.spendCalls
        assert (await pipelines.status(pid, start.commandId))['status'] == 'paused'
        control = parse_command(dict(type='pipeline.' + action, projectId=pid, commandId=uuid4(),
            payload=dict(executionId=start.commandId)))
        if interrupted:
            async def interrupted_cancel(record):
                raise asyncio.CancelledError
            with monkeypatch.context() as stopping:
                stopping.setattr(pipelines, '_cancel_jobs', interrupted_cancel)
                with pytest.raises(asyncio.CancelledError):
                    await runner.execute(control, session=session)
        else:
            receipt = await runner.execute(control, session=session)
            assert receipt.status == 'applied'
        state = await _wait_pipeline(pipelines, pid, start.commandId)
        expected = 'cancelled' if action == 'cancel' else 'succeeded'
        assert state['status'] == expected
        final = store.snapshot(pid)
        assert {job.id: job.inputSnapshot for job in final.jobs} == {job.id: job.inputSnapshot for job in accepted.jobs}
        assert {call.id: call.line for call in final.spendCalls} == {call.id: call.line for call in accepted.spendCalls}
        assert all(job.status == ('queued' if interrupted else expected) for job in final.jobs)
        assert len(calls) == (0 if action == 'cancel' else 2)
        if action == 'cancel':
            assert all(call.state == ('reserved' if interrupted else 'released') for call in final.spendCalls)
        else:
            assert sum(call.calculated for call in final.spendCalls) == Decimal('1.20')
        if not interrupted:
            assert await runner.execute(control, session=session) == receipt
    finally:
        await pipelines.close()
        await runner.close()
    restarted = CreationGeneration(store, runner.configs, runner.provider)
    recovered = PipelineExecutor(store, restarted, runner.configs)
    restarted.pipelines = recovered
    try:
        await restarted.start()
        await recovered.start()
        assert not restarted.jobs and not recovered.workers
        restored = store.snapshot(pid)
        assert {job.id: job.inputSnapshot for job in restored.jobs} == {job.id: job.inputSnapshot for job in accepted.jobs}
        assert {call.id: call.line for call in restored.spendCalls} == {call.id: call.line for call in accepted.spendCalls}
        assert all(job.status == expected for job in restored.jobs)
        if action == 'cancel':
            assert all(call.state == 'released' for call in restored.spendCalls)
        else:
            assert restored.jobs == final.jobs and restored.spendCalls == final.spendCalls
        assert (await restarted.execute(control, session=session)).status == 'applied'
        assert store.snapshot(pid).jobs == restored.jobs
        assert store.snapshot(pid).spendCalls == restored.spendCalls
        assert len(calls) == (0 if action == 'cancel' else 2)
    finally:
        await recovered.close()
        await restarted.close()


@pytest.mark.anyio
@pytest.mark.parametrize('boundary', ['before_acceptance', 'after_acceptance'])
async def test_cancel_during_pipeline_admission_releases_only_uncalled_jobs(project, monkeypatch, boundary):
    store, pid, session = project
    runner, pipelines, calls, start, model = image_pipeline(project)
    entered, resume = Event(), Event()
    prepare = pipelines._prepare_spend

    def held_prepare(command, **kwargs):
        if boundary == 'before_acceptance':
            entered.set()
            assert resume.wait(10)
        receipt = prepare(command, **kwargs)
        if boundary == 'after_acceptance':
            entered.set()
            assert resume.wait(10)
        return receipt

    monkeypatch.setattr(pipelines, '_prepare_spend', held_prepare)
    control = parse_command(dict(type='pipeline.cancel', projectId=pid, commandId=uuid4(),
        payload=dict(executionId=start.commandId)))
    try:
        await runner.execute(start, session=session)
        assert await asyncio.to_thread(entered.wait, 10)
        cancelled = await runner.execute(control, session=session)
        resume.set()
        state = await _wait_pipeline(pipelines, pid, start.commandId)
        assert state['status'] == 'cancelled', state
        assert {step['status'] for step in state['steps']} == {'cancelled'}, state['steps']
        assert all(step['issue'] is None for step in state['steps']), state['steps']
        final = store.snapshot(pid)
        assert not calls
        assert len(final.jobs) == (2 if boundary == 'after_acceptance' else 0)
        assert all(job.status == 'cancelled' for job in final.jobs)
        assert all(call.state == 'released' for call in final.spendCalls)
        assert await runner.execute(control, session=session) == cancelled
        await pipelines.close()
        await runner.start()
        await pipelines.start()
        assert store.snapshot(pid).spendCalls == final.spendCalls
        assert not calls
    finally:
        resume.set()
        await pipelines.close()
        await runner.close()


@pytest.mark.anyio
async def test_cancelling_downstream_admission_keeps_completed_output_and_cost(project, monkeypatch):
    store, pid, session = project
    runner, pipelines, calls, start, model = image_pipeline(project)
    snapshot = store.snapshot(pid)
    parent, child = [i for i in snapshot.canvasItems if i.kind == 'image']
    spec = next(s for s in snapshot.generationSpecs if s.id == child.binding.objectRef.id)
    _link(project, parent, child, spec)
    entered, resume = Event(), Event()
    prepare = pipelines._prepare_spend

    def held_prepare(command, **kwargs):
        if command.payload.fromUpstream:
            entered.set()
            assert resume.wait(10)
        return prepare(command, **kwargs)

    monkeypatch.setattr(pipelines, '_prepare_spend', held_prepare)
    try:
        await runner.execute(start, session=session)
        assert await asyncio.to_thread(entered.wait, 10)
        before = store.snapshot(pid)
        await runner.execute(parse_command(dict(type='pipeline.cancel', projectId=pid,
            commandId=uuid4(), payload=dict(executionId=start.commandId))), session=session)
        resume.set()
        state = await _wait_pipeline(pipelines, pid, start.commandId)
        assert state['status'] == 'cancelled'
        assert {s['itemId']: s['status'] for s in state['steps']} == {str(parent.id): 'succeeded', str(child.id): 'cancelled'}
        final = store.snapshot(pid)
        assert len(calls) == len(final.jobs) == 1
        assert final.jobs == before.jobs and final.assets == before.assets
        assert final.spendCalls == before.spendCalls
        assert final.spendCalls[0].calculated == Decimal('0.60')
    finally:
        resume.set()
        await pipelines.close()
        await runner.close()


@pytest.mark.anyio
@pytest.mark.parametrize('confirm', [False, True])
async def test_agent_pipeline_costs_keep_the_original_turn_after_approval_and_replay(project, confirm):
    store, pid, session = project
    runner, pipelines, calls, start, model = image_pipeline(project)
    turn = uuid4()
    agent = AgentTools(store, runner, runner.configs)
    arguments = dict(type='pipeline.start', payload=start.payload.model_dump(mode='json'))
    try:
        if confirm:
            await runner.execute(policy(store, pid, threshold='1'), session=session)
        receipt = await agent.execute(pid, turn, session, 'pipeline', 'execute_command', arguments, [], None)
        state = await _wait_pipeline(pipelines, pid, receipt['pipelineExecutionId'],
            targets=('awaiting_confirmation', 'succeeded', 'failed'))
        request = store.snapshot(pid).spendRequests[-1]
        assert request.agentRunId == turn and request.agentCallId == 'pipeline'
        if confirm:
            assert state['status'] == 'awaiting_confirmation' and not calls
            await runner.execute(review(pid, request), session=session)
        assert (await _wait_pipeline(pipelines, pid, receipt['pipelineExecutionId']))['status'] == 'succeeded'
        final = store.snapshot(pid)
        assert all(job.agentRunId == turn and job.agentCallId == 'pipeline' for job in final.jobs)
        assert review_status(final, turn)['turn']['settled'] == Decimal('1.20')
        assert review_status(final, uuid4())['turn']['callCount'] == 0
        await agent.execute(pid, turn, session, 'pipeline', 'execute_command', arguments, [], None)
        assert store.snapshot(pid).spendCalls == final.spendCalls and len(calls) == 2
    finally:
        await pipelines.close()
        await runner.close()


@pytest.mark.anyio
async def test_pipeline_cannot_run_one_member_of_a_pending_canvas_batch(project):
    store, pid, session = project
    runner, pipelines, calls, start, _ = image_pipeline(project, prompts=('batch',))
    try:
        await runner.execute(policy(store, pid, threshold='1'), session=session)
        snapshot = store.snapshot(pid)
        spec = snapshot.generationSpecs[0]
        item = next(i for i in snapshot.canvasItems if i.kind == 'image')
        batch = parse_command(dict(type='generation.submit', projectId=pid, commandId=uuid4(),
            expectedVersions=[ver('generation_spec', spec), ver('canvas_item', item)],
            payload=dict(specId=spec.id, expectedSpecRevision=spec.revision, originItemId=item.id,
                         batchId=uuid4(), batchCount=2)))
        assert (await runner.execute(batch, session=session)).status == 'awaiting_confirmation'
        pending = store.snapshot(pid).spendRequests[0]
        assert pending.quote.total('USD') == Decimal('1.20')
        await runner.execute(start, session=session)
        state = await _wait_pipeline(pipelines, pid, start.commandId)
        saved = store.snapshot(pid)
        assert not calls and not saved.jobs and not saved.spendCalls
        assert state['status'] == 'failed' and state['issue']['code'] == 'spend_quote_changed'
        assert saved.spendRequests == (pending,)
        await runner.execute(review(pid, pending, decision='cancel'), session=session)
        retry = start.model_copy(update={'commandId': uuid4()})
        await runner.execute(retry, session=session)
        assert (await _wait_pipeline(pipelines, pid, retry.commandId))['status'] == 'succeeded'
        assert len(calls) == 1 and review_status(store.snapshot(pid))['settled'] == Decimal('0.60')
    finally:
        await pipelines.close()
        await runner.close()


@pytest.mark.anyio
@pytest.mark.parametrize('decision', ['approve', 'cancel'])
async def test_pipeline_checks_whole_ready_group_before_any_call(project, decision):
    store, pid, session = project
    runner, pipelines, calls, start, model = image_pipeline(project)
    try:
        await runner.execute(policy(store, pid, threshold='1'), session=session)
        await runner.execute(start, session=session)
        state = await _wait_pipeline(pipelines, pid, start.commandId, targets=('awaiting_confirmation', 'succeeded', 'failed'))
        assert state['status'] == 'awaiting_confirmation'
        snapshot = store.snapshot(pid)
        assert not snapshot.jobs and not snapshot.spendCalls and not calls
        pending = snapshot.spendRequests[-1]
        assert pending.quote.total('USD') == Decimal('1.20')
        assert len(pending.groupItems) == 2
        answer = review(pid, pending, decision=decision)
        receipt = await runner.execute(answer, session=session)
        assert receipt.status == ('accepted' if decision == 'approve' else 'applied')
        state = await _wait_pipeline(pipelines, pid, start.commandId)
        assert state['status'] == ('succeeded' if decision == 'approve' else 'cancelled')
        final = store.snapshot(pid)
        assert len(calls) == len(final.jobs) == len(final.spendCalls) == (2 if decision == 'approve' else 0)
        assert (await runner.execute(answer, session=session)) == receipt
        if decision == 'approve':
            assert sum(call.calculated for call in final.spendCalls) == Decimal('1.20')
            repeated = start.model_copy(update={'commandId': uuid4()})
            await runner.execute(repeated, session=session)
            state = await _wait_pipeline(pipelines, pid, repeated.commandId)
            assert all(step['status'] == 'cached' for step in state['steps'])
            assert len(calls) == 2
    finally:
        await pipelines.close()
        await runner.close()


@pytest.mark.anyio
@pytest.mark.parametrize('price,expected', [(None, 'awaiting_confirmation'), ('0', 'succeeded')])
async def test_pipeline_unknown_and_explicit_free_follow_the_same_budget_rules(project, price, expected):
    store, pid, session = project
    runner, pipelines, calls, start, model = image_pipeline(project)
    try:
        runner.configs.set_price(model['id'], None if price is None else dict(unit='request', rate=price, currency='USD'))
        await runner.execute(policy(store, pid, cap='1'), session=session)
        preview = await pipelines.plan(pid, start.payload.scope)
        assert preview['spend']['amount'] == (None if price is None else '0')
        await runner.execute(start, session=session)
        state = await _wait_pipeline(pipelines, pid, start.commandId, targets=(expected, 'failed'))
        assert state['status'] == expected, state
        snapshot = store.snapshot(pid)
        assert len(calls) == len(snapshot.jobs) == len(snapshot.spendCalls) == (0 if price is None else 2)
        if price is None:
            request = snapshot.spendRequests[-1]
            rejected = await runner.execute(review(pid, request), session=session)
            assert rejected.status == 'rejected' and not calls
            control = parse_command(dict(type='pipeline.cancel', projectId=pid, commandId=uuid4(),
                payload=dict(executionId=start.commandId)))
            await runner.execute(control, session=session)
            assert (await _wait_pipeline(pipelines, pid, start.commandId))['status'] == 'cancelled'
            assert store.snapshot(pid).spendRequests[-1].status == 'cancelled'
    finally:
        await pipelines.close()
        await runner.close()


@pytest.fixture
def harness_images(project, monkeypatch):
    from opendirector.agent import harness_generation

    store, _, _ = project
    configs = ModelConfigs(store.local.repository)
    configs.save_harness_capabilities('codex', ['image'])
    _, revision = configs.harness_for_verification('codex', 'image')
    configs.mark_harness_verified('codex', 'image', revision, HARNESS_PROOF)
    submitted = []
    probes = []

    async def environment(runtime, *, model_id=None):
        probes.append((runtime, model_id))
        return dict(harnessModelId=model_id or 'default-model', verificationFingerprint=HARNESS_PROOF,
                    inputModalities=['text'])

    async def generate(config, prompt, *, before_dispatch, **kwargs):
        await before_dispatch(reported_model='image-backend')
        submitted.append(config['harnessModelId'])
        return GeneratedArtifact('png', png((1024, 1024)))

    monkeypatch.setattr(harness_generation, 'generation_environment', environment)
    monkeypatch.setattr(harness_generation, 'generate', generate)
    return configs, probes, submitted


@pytest.mark.anyio
@pytest.mark.parametrize('restart', [False, True])
async def test_agent_group_preserves_selected_model_for_each_approval(project, harness_images, monkeypatch, restart):
    store, pid, session = project
    configs, probes, submitted = harness_images
    runner = CreationGeneration(store, configs)
    agent = AgentTools(store, runner, configs)
    turn = uuid4()
    selection = dict(native_runtime='codex', runtime_model='selected-model')
    first, second = [command(project, configs.harness_sources()[0], purpose='generation', prompt=p)
                     for p in ('first', 'second')]
    workflow = dict(members=[dict(itemId=str(c.payload.originItemId), specId=str(c.payload.specId),
                                  after=[] if c is first else [str(first.payload.originItemId)]) for c in (first, second)])
    versions = [v.model_dump(mode='json') for c in (first, second) for v in c.expectedVersions]
    watch = creation_groups.watch
    if restart:
        monkeypatch.setattr(creation_groups, 'watch', lambda *args, **kwargs: None)
    try:
        await runner.execute(policy(store, pid, threshold='1'), session=session)
        preview = await agent.execute(pid, turn, session, 'preview', 'query',
            dict(type='generation.groupQuote', workflow=workflow), [], None, **selection)
        assert preview['amount'] is None and not probes
        receipt = await agent.execute(pid, turn, session, 'start', 'execute_command',
            dict(type='generation.group', payload=workflow, expectedVersions=versions), [], None, **selection)
        assert receipt['status'] == 'awaiting_confirmation'
        for index, item in enumerate((first, second)):
            before = store.snapshot(pid)
            pending = before.spendRequests[-1]
            assert pending.status == 'pending' and pending.groupItems == (item.payload.originItemId,)
            if index == 0:
                assert pending.quote.fingerprint() == preview['fingerprint']
            assert len(before.jobs) == len(before.spendCalls) == len(submitted) == index
            approval = review(pid, pending, acceptUnknown=True)
            accepted = await runner.execute(approval, session=session, active_harness='codex')
            assert accepted.status == 'accepted'
            assert await runner.execute(approval, session=session, active_harness='codex') == accepted
            job = await runner.wait_for_job(pid, accepted.jobIds[0])
            assert job.adopted and job.asset and job.inputSnapshot.model.harnessModelId == 'selected-model'
            if restart and index == 0:
                await runner.close()
                assert len(store.snapshot(pid).spendRequests) == 1
                runner = CreationGeneration(store, ModelConfigs(store.local.repository))
                monkeypatch.setattr(creation_groups, 'watch', watch)
                await runner.start()
            await asyncio.wait_for(asyncio.gather(*runner.group_workers.values()), 10)
        assert submitted == ['selected-model'] * 2 and set(probes) == {('codex', 'selected-model')}
        final = store.snapshot(pid)
        assert [request.status for request in final.spendRequests] == ['accepted', 'accepted']
        assert [c.ownerId for c in final.spendCalls] == [j.id for j in final.jobs]
        assert all(c.state == 'completed' and c.calculated is None for c in final.spendCalls)
    finally:
        await runner.close()


@pytest.mark.anyio
@pytest.mark.parametrize('pipeline', [False, True])
async def test_unknown_harness_image_spend_keeps_selected_model_through_approval(project, harness_images, pipeline):
    store, pid, session = project
    configs, probes, submitted = harness_images
    submit = command(project, configs.harness_sources()[0], purpose='generation')
    runner = CreationGeneration(store, configs)
    runner.pipelines = pipelines = PipelineExecutor(store, runner, configs)
    try:
        await runner.execute(policy(store, pid, threshold='1'), session=session)
        item = submit.payload.originItemId
        selection = dict(active_harness='codex', harness_model_id='selected-model')
        if pipeline:
            start = parse_command(dict(type='pipeline.start', commandId=uuid4(), projectId=pid,
                payload=dict(scope=dict(kind='selection', itemIds=[item]), harnessModelId='selected-model')))
            plan = await pipelines.plan(pid, start.payload.scope, **selection)
            assert plan['spend']['amount'] is None and not probes
            await runner.execute(start, session=session, active_harness='codex')
            state = await _wait_pipeline(pipelines, pid, start.commandId, targets=('awaiting_confirmation', 'failed'))
            assert state['status'] == 'awaiting_confirmation'
        else:
            quote = runner.quote(pid, submit.payload.specId, origin=item, **selection)
            assert quote.total('USD') is None and not probes
            submit = submit.model_copy(update={'payload': submit.payload.model_copy(update={'harnessModelId': 'selected-model'})})
            receipt = await runner.execute(submit, session=session, active_harness='codex')
            assert receipt.status == 'awaiting_confirmation'
        before = store.snapshot(pid)
        assert not before.jobs and not before.spendCalls and not submitted
        pending, = before.spendRequests
        approval = review(pid, pending, acceptUnknown=True)
        accepted = await runner.execute(approval, session=session, active_harness='codex')
        assert accepted.status == 'accepted'
        assert await runner.execute(approval, session=session, active_harness='codex') == accepted
        if pipeline:
            assert (await _wait_pipeline(pipelines, pid, start.commandId))['status'] == 'succeeded'
        job = await runner.wait_for_job(pid, accepted.jobIds[0])
        assert job.adopted and job.asset and job.inputSnapshot.model.harnessModelId == 'selected-model'
        assert submitted == ['selected-model'] and set(probes) == {('codex', 'selected-model')}
        call, = store.snapshot(pid).spendCalls
        assert call.ownerId == job.id and call.state == 'completed' and call.calculated is None
    finally:
        await pipelines.close()
        await runner.close()


@pytest.mark.anyio
async def test_pending_pipeline_survives_restart_and_approval_does_not_duplicate_calls(project):
    store, pid, session = project
    runner, pipelines, calls, start, model = image_pipeline(project)
    try:
        await runner.execute(policy(store, pid, threshold='1'), session=session)
        await runner.execute(start, session=session)
        state = await _wait_pipeline(pipelines, pid, start.commandId, targets=('awaiting_confirmation', 'failed'))
        assert state['status'] == 'awaiting_confirmation'
        original = store.snapshot(pid).spendRequests[-1]
        await pipelines.close()
        pipelines = PipelineExecutor(store, runner, runner.configs)
        runner.pipelines = pipelines
        await runner.start()
        assert not runner.group_workers
        await pipelines.start()
        assert (await _wait_pipeline(pipelines, pid, start.commandId, targets=('awaiting_confirmation',)))['status'] == 'awaiting_confirmation'
        assert store.snapshot(pid).spendRequests[-1] == original
        approved = review(pid, original)
        await runner.execute(approved, session=session)
        assert (await _wait_pipeline(pipelines, pid, start.commandId))['status'] == 'succeeded'
        final = store.snapshot(pid)
        await pipelines.close()
        pipelines = PipelineExecutor(store, runner, runner.configs)
        runner.pipelines = pipelines
        await pipelines.start()
        await runner.execute(approved, session=session)
        await runner.execute(start, session=session)
        assert store.snapshot(pid).jobs == final.jobs
        assert store.snapshot(pid).spendCalls == final.spendCalls
        assert len(calls) == 2
    finally:
        await pipelines.close()
        await runner.close()


def branching_pipeline(project):
    store, pid, session = project
    runner, pipelines, calls, start, model = image_pipeline(project)
    snapshot = store.snapshot(pid)
    parent = next(i for i in snapshot.canvasItems if i.kind == 'image')
    child, spec = media(project, 'image', purpose='generation')
    send(store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', child)],
         itemId=child.id, parentId=start.payload.scope.groupId)
    edited = spec.model_copy(update={'modelConfigId': UUID(model['id']), 'prompt': 'child'})
    send(store, pid, 'generationSpec.update', session=session, versions=[ver('generation_spec', spec)], spec=edited)
    _link(project, parent, child, edited)
    return runner, pipelines, calls, start, parent, child


@pytest.mark.anyio
@pytest.mark.parametrize('approve_child', [False, True])
async def test_stop_on_failure_clears_only_the_unstarted_batch(project, monkeypatch, approve_child):
    store, pid, session = project
    runner, pipelines, calls, start, parent, child = branching_pipeline(project)
    start = start.model_copy(update={'payload': start.payload.model_copy(update={'stopOnFailure': True})})
    child_pending = asyncio.Event()
    persist = pipelines._persist

    async def provider(request):
        calls.append(request)
        if b'"second"' in request.content and len(calls) <= 2:
            await child_pending.wait()
            return httpx.Response(400, json={'error': {'message': 'declined'}})
        return httpx.Response(200, json={'data': [dict(b64_json=base64.b64encode(png((1024, 1024))).decode())]})

    async def observe(record):
        if record.get('spendCommand') and record['status'] == 'awaiting_confirmation':
            request = store.snapshot(pid).spendRequests[-1]
            if request.groupItems == (child.id,) and request.status == 'pending':
                child_pending.set()
                if approve_child and any(s['status'] == 'failed' for s in record['steps']):
                    accepted = await runner.execute(review(pid, request), session=session)
                    assert accepted.status == 'accepted'
        await persist(record)

    runner.provider = GenerationProviders(runner.store, transport=httpx.MockTransport(provider))
    monkeypatch.setattr(pipelines, '_persist', observe)
    try:
        await runner.execute(policy(store, pid, threshold='0.50'), session=session)
        await runner.execute(start, session=session)
        await _wait_pipeline(pipelines, pid, start.commandId, targets=('awaiting_confirmation',))
        await runner.execute(review(pid, store.snapshot(pid).spendRequests[0]), session=session)
        state = await _wait_pipeline(pipelines, pid, start.commandId)
        assert state['status'] == 'failed' and len(calls) == 2
        assert next(s for s in state['steps'] if s['itemId'] == str(child.id))['status'] == 'cancelled'
        stopped = store.snapshot(pid)
        assert stopped.spendRequests[-1].status == ('accepted' if approve_child else 'cancelled')
        assert [j.status for j in stopped.jobs if j.originItemId == child.id] == (['cancelled'] if approve_child else [])
        assert review_status(stopped)['held'] == 0 and review_status(stopped)['settled'] == Decimal('0.60')
        original = next(j for j in stopped.jobs if j.originItemId == parent.id)
        assert original.asset and original.adopted

        retry = parse_command(dict(type='pipeline.retry', projectId=pid, commandId=uuid4(),
                                   payload=dict(executionId=start.commandId)))
        await runner.execute(retry, session=session)
        await _wait_pipeline(pipelines, pid, start.commandId, targets=('awaiting_confirmation',))
        pending = store.snapshot(pid).spendRequests[-1]
        assert pending.quote.total('USD') == Decimal('1.20') and len(calls) == 2
        await runner.execute(review(pid, pending), session=session)
        assert (await _wait_pipeline(pipelines, pid, start.commandId))['status'] == 'succeeded'
        final = store.snapshot(pid)
        assert len(calls) == 4 and [j for j in final.jobs if j.originItemId == parent.id] == [original]
        assert len([j for j in final.jobs if j.adopted and j.asset]) == 3
        assert review_status(final)['held'] == 0 and review_status(final)['settled'] == Decimal('1.80')
    finally:
        child_pending.set()
        await pipelines.close()
        await runner.close()


@pytest.mark.anyio
async def test_ready_downstream_does_not_wait_for_an_unrelated_running_branch(project):
    store, pid, session = project
    runner, pipelines, calls, start, _, _ = branching_pipeline(project)
    hold, child_started = asyncio.Event(), asyncio.Event()

    async def provider(request):
        if request.url.path.endswith('/edits'):
            child_started.set()
        elif b'"second"' in request.content:
            await hold.wait()
        calls.append(request)
        return httpx.Response(200, json={'data': [dict(b64_json=base64.b64encode(png((1024, 1024))).decode())]})
    runner.provider = GenerationProviders(runner.store, transport=httpx.MockTransport(provider))
    try:
        await runner.execute(start, session=session)
        await asyncio.wait_for(child_started.wait(), 10)
        hold.set()
        state = await _wait_pipeline(pipelines, pid, start.commandId)
        assert state['status'] == 'succeeded', state
        assert len(calls) == 3
        assert len(store.snapshot(pid).spendCalls) == 3
    finally:
        hold.set()
        await pipelines.close()
        await runner.close()
