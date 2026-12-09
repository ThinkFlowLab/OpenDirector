import asyncio
import base64
from decimal import Decimal
from threading import Event
from uuid import UUID, uuid4

import httpx
import pytest

from generation_helpers import policy, review
from opendirector.application.creation_generation import CreationGeneration
from opendirector.application.creation_pipeline import PipelineExecutor
from opendirector.application.creation_spend import review_status
from opendirector.agent.tools import AgentTools
from opendirector.domain.creation.commands import parse_command
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.integrations.providers import GenerationProviders
from test_creation_canvas_service import media, project, send, ver
from test_creation_parameters import png
from test_pipeline import anyio_backend, _wait_pipeline, _link

pytestmark = [pytest.mark.cpu, pytest.mark.ready]


def image_pipeline(project):
    store, pid, session = project
    configs = ModelConfigs(store.local.repository)
    model = configs.save('image', 'http://fixture.invalid/v1', 'image', '', connection_type='self_hosted', auth_mode='none')
    configs.set_price(model['id'], dict(unit='request', rate='0.60', currency='USD'))
    group = uuid4()
    send(store, pid, 'canvas.show', session=session, item=dict(id=group, projectId=pid, kind='group', title='Budget'))
    for prompt in ('first', 'second'):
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


@pytest.mark.anyio
async def test_ready_downstream_does_not_wait_for_an_unrelated_running_branch(project):
    store, pid, session = project
    runner, pipelines, calls, start, model = image_pipeline(project)
    hold, child_started = asyncio.Event(), asyncio.Event()
    snapshot = store.snapshot(pid)
    parent = next(i for i in snapshot.canvasItems if i.kind == 'image')
    child, spec = media(project, 'image', purpose='generation')
    send(store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', child)],
         itemId=child.id, parentId=start.payload.scope.groupId)
    edited = spec.model_copy(update={'modelConfigId': UUID(model['id']), 'prompt': 'child'})
    send(store, pid, 'generationSpec.update', session=session, versions=[ver('generation_spec', spec)], spec=edited)
    _link(project, parent, child, edited)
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
