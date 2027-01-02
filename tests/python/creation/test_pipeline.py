"""Tests for Pipeline DAG compilation, caching, concurrent execution, and control lifecycle."""

from test_creation_canvas_service import make_project_case
import asyncio
import subprocess
from io import BytesIO
from uuid import UUID, uuid4, uuid5

import pytest
from PIL import Image

from opendirector.application.creation.creation_generation import CreationGeneration
from opendirector.application.creation.creation_pipeline import PipelineExecutor
from opendirector.domain.creation.commands import parse_command
from opendirector.domain.creation.pipeline import (
    FromNodePipelineScope,
    GroupPipelineScope,
    SelectionPipelineScope,
    compile_pipeline,
)
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.integrations.providers import GeneratedArtifact
from opendirector_api.localization import localized_error_for_language
from capabilities import requires_ffmpeg
from test_creation_canvas_service import media, project, send, ver
from test_linked_generation import generation_input


pytestmark = [pytest.mark.cpu, pytest.mark.ready]


@pytest.fixture
def anyio_backend():
    return 'asyncio'


class StubProvider:
    def __init__(self, *, barrier_prompts=None, fail_prompts=None, gate=None):
        self.calls = []
        self.barrier_prompts = set(barrier_prompts or ())
        self.arrived = set()
        self.barrier_ready = asyncio.Event()
        self.fail_prompts = set(fail_prompts or ())
        self.gate = gate

    def validate(self, kind, config):
        pass

    async def generate(self, config, task, submitted):
        prompt = task.inputSnapshot.spec.prompt if hasattr(task, 'inputSnapshot') else task['prompt']
        self.calls.append(prompt)
        if prompt in self.barrier_prompts:
            self.arrived.add(prompt)
            if self.barrier_prompts <= self.arrived:
                self.barrier_ready.set()
            await asyncio.wait_for(self.barrier_ready.wait(), timeout=5)
        if self.gate is not None:
            await self.gate.wait()
        if prompt in self.fail_prompts:
            raise RuntimeError(f'forced failure for {prompt}')
        return 'md', f'output:{prompt}:{len(self.calls)}'.encode()


def _make_runtime(project_fixture, provider):
    store, _, _ = project_fixture
    configs = ModelConfigs(store.local.repository)
    config = configs.save(
        'agent', 'http://127.0.0.1:12345/v1', 'test-agent', '',
        connection_type='self_hosted', protocol='openai', auth_mode='none',
    )
    generation = CreationGeneration(store, configs, provider)
    pipelines = PipelineExecutor(store, generation, configs)
    generation.pipelines = pipelines
    return generation, pipelines, config


def _make_text_node(project_fixture, config, prompt, *, parent_id=None, title=None):
    store, pid, session = project_fixture
    item, spec = media(project_fixture, 'text', title=title or prompt, purpose='generation')
    if parent_id is not None:
        assert send(store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', item)],
                    itemId=item.id, parentId=parent_id).status == 'applied'
    updated_spec = spec.model_copy(update={'prompt': prompt, 'modelConfigId': UUID(config['id'])})
    assert send(store, pid, 'generationSpec.update', session=session, versions=[ver('generation_spec', spec)],
                spec=updated_spec).status == 'applied'
    snapshot = store.snapshot(pid)
    return (
        next(c for c in snapshot.canvasItems if c.id == item.id),
        next(s for s in snapshot.generationSpecs if s.id == spec.id),
    )


def _link(project_fixture, source_item, target_item, target_spec, order=0):
    store, pid, session = project_fixture
    snapshot = store.snapshot(pid)
    fresh_spec = next(s for s in snapshot.generationSpecs if s.id == target_spec.id)
    fresh_source = next(c for c in snapshot.canvasItems if c.id == source_item.id)
    fresh_target = next(c for c in snapshot.canvasItems if c.id == target_item.id)
    ref = {
        'id': str(uuid4()),
        'projectId': str(pid),
        'targetSpecId': str(fresh_spec.id),
        'role': 'reference',
        'order': order,
        'binding': 'follow_current',
        'source': {'objectType': 'canvas_item', 'id': str(fresh_source.id)},
    }
    receipt = send(
        store, pid, 'reference.add', session=session,
        versions=[ver('generation_spec', fresh_spec), ver('canvas_item', fresh_target)],
        reference=ref,
    )
    assert receipt.status == 'applied', receipt


async def _wait_pipeline(pipelines, project_id, execution_id, *, targets=('succeeded', 'failed', 'paused', 'cancelled')):
    for _ in range(200):
        status = await pipelines.status(project_id, execution_id)
        if status['status'] in targets:
            return status
        await asyncio.sleep(0.02)
    raise AssertionError(f'Pipeline {execution_id} did not reach {targets}: {status}')


@pytest.mark.anyio
async def test_pipeline_waits_for_unadopted_harness_result_before_running_followers(project, monkeypatch):
    from opendirector.agent import harness_generation

    store, pid, session = project
    provider = StubProvider()
    generation, pipelines, api_model = _make_runtime(project, provider)
    configs = generation.configs
    configs.save_harness_capabilities('codex', ['agent'])
    _, revision = configs.harness_for_verification('codex', 'agent')
    fingerprint = 'a' * 64
    configs.mark_harness_verified('codex', 'agent', revision, fingerprint)
    harness_model, = configs.harness_sources()
    upstream, upstream_spec = _make_text_node(project, harness_model, 'Write upstream')
    downstream, downstream_spec = _make_text_node(project, api_model, 'Use upstream')
    harness_calls = []

    async def environment(runtime, *, model_id=None):
        if len(harness_calls) == 2:
            raise ProjectError('Catalogue timed out', 503) from TimeoutError()
        return dict(harnessModelId='fixture-default', verificationFingerprint=fingerprint, inputModalities=['text'])

    async def generate(config, prompt, *, before_dispatch, **kwargs):
        await before_dispatch()
        harness_calls.append(prompt)
        return GeneratedArtifact('md', f'Upstream result {len(harness_calls)}'.encode())

    monkeypatch.setattr(harness_generation, 'generation_environment', environment)
    monkeypatch.setattr(harness_generation, 'generate', generate)
    submit = parse_command(dict(type='generation.submit', projectId=pid, commandId=uuid4(),
        expectedVersions=[ver('generation_spec', upstream_spec), ver('canvas_item', upstream)],
        payload=dict(specId=upstream_spec.id, expectedSpecRevision=upstream_spec.revision, originItemId=upstream.id)))
    start = parse_command(dict(type='pipeline.start', projectId=pid, commandId=uuid4(),
        payload=dict(scope=dict(kind='selection', itemIds=[upstream.id, downstream.id]), cachePolicy='force_all')))
    try:
        receipt = await generation.execute(submit, session=session, active_harness='codex')
        previous = await generation.wait_for_job(pid, receipt.jobIds[0])
        assert previous.adopted
        _link(project, upstream, downstream, downstream_spec)
        await generation.execute(start, session=session, active_harness='codex')
        result = await _wait_pipeline(pipelines, pid, start.commandId)
        assert result['status'] == 'failed'
        first, follower = result['steps']
        assert first['issue']['code'] == 'harness_pipeline_result_unadopted'
        assert follower['status'] == 'skipped' and not provider.calls
        snapshot = store.snapshot(pid)
        saved = next(job for job in snapshot.jobs if str(job.id) == first['jobId'])
        assert saved.status == 'succeeded' and not saved.adopted
        assert first['assetId'] == str(saved.asset.assetId)
        candidate = next(result for result in snapshot.results if result.jobId == saved.id)
        current_spec = next(spec for spec in snapshot.generationSpecs if spec.id == upstream_spec.id)
        assert send(store, pid, 'result.select', session=session, versions=[ver('generation_spec', current_spec)],
                    specId=current_spec.id, resultId=candidate.id).status == 'applied'
        retry = parse_command(dict(type='pipeline.retry', projectId=pid, commandId=uuid4(),
            payload=dict(executionId=start.commandId)))
        await generation.execute(retry, session=session, active_harness='codex')
        assert (await _wait_pipeline(pipelines, pid, start.commandId))['status'] == 'succeeded'
        assert len(harness_calls) == 2 and provider.calls == ['Use upstream']
        downstream_job = next(job for job in store.snapshot(pid).jobs if job.originItemId == downstream.id)
        assert [ref.asset.assetId for ref in downstream_job.inputSnapshot.references] == [saved.asset.assetId]
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
async def test_pipeline_compile_cycle_rejected_before_execution(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp('case')
    project = make_project_case(tmp_path)
    await check_pipeline_compile_cycle_rejected_before_execution(project)
    tmp_path = tmp_path_factory.mktemp('case')
    project = make_project_case(tmp_path)
    await check_pipeline_concurrent_branches_and_default_cache_reuse(project)
    tmp_path = tmp_path_factory.mktemp('case')
    project = make_project_case(tmp_path)
    await check_pipeline_partial_failure_skips_downstream_and_retry_reuses_succeeded(project)


async def check_pipeline_compile_cycle_rejected_before_execution(project):
    store, pid, session = project
    provider = StubProvider()
    generation, pipelines, config = _make_runtime(project, provider)
    group_id = uuid4()
    assert send(store, pid, 'canvas.show', session=session, item={
        'id': str(group_id), 'projectId': str(pid), 'kind': 'group', 'title': 'Cyclic',
    }).status == 'applied'
    node_a, spec_a = _make_text_node(project, config, 'step-a', parent_id=group_id)
    node_b, spec_b = _make_text_node(project, config, 'step-b', parent_id=group_id)
    _link(project, node_a, node_b, spec_b)
    _link(project, node_b, node_a, spec_a)

    plan = await pipelines.plan(pid, GroupPipelineScope(kind='group', groupId=group_id))
    assert plan['issues']
    assert plan['issues'][0]['code'] == 'pipeline_cycle'

    start_cmd = parse_command({
        'type': 'pipeline.start',
        'projectId': str(pid),
        'commandId': str(uuid4()),
        'payload': {'scope': {'kind': 'group', 'groupId': str(group_id)}},
    })
    with pytest.raises(ProjectError) as exc:
        await generation.execute(start_cmd, session=session)
    assert exc.value.code == 'pipeline_cycle'
    assert store.snapshot(pid).jobs == ()


async def check_pipeline_concurrent_branches_and_default_cache_reuse(project):
    store, pid, session = project
    provider = StubProvider(barrier_prompts={'branch-left', 'branch-right'})
    generation, pipelines, config = _make_runtime(project, provider)
    await generation.start()
    await pipelines.start()
    try:
        group_id = uuid4()
        assert send(store, pid, 'canvas.show', session=session, item={
            'id': str(group_id), 'projectId': str(pid), 'kind': 'group', 'title': 'Diamond',
        }).status == 'applied'
        left, _ = _make_text_node(project, config, 'branch-left', parent_id=group_id)
        right, _ = _make_text_node(project, config, 'branch-right', parent_id=group_id)
        merge, spec_merge = _make_text_node(project, config, 'merge-v1', parent_id=group_id)
        _link(project, left, merge, spec_merge, order=0)
        _link(project, right, merge, spec_merge, order=1)

        cmd1 = parse_command({
            'type': 'pipeline.start',
            'projectId': str(pid),
            'commandId': str(uuid4()),
            'payload': {'scope': {'kind': 'group', 'groupId': str(group_id)}},
        })
        receipt1 = await generation.execute(cmd1, session=session)
        assert receipt1.pipelineExecutionId == cmd1.commandId
        done1 = await _wait_pipeline(pipelines, pid, cmd1.commandId)
        assert done1['status'] == 'succeeded'
        # Both branches hit the concurrency barrier simultaneously.
        assert provider.barrier_ready.is_set()
        assert provider.calls.count('branch-left') == 1
        assert provider.calls.count('branch-right') == 1
        assert provider.calls.count('merge-v1') == 1

        # Edit only the merge node prompt; left and right are untouched.
        fresh_merge_spec = next(s for s in store.snapshot(pid).generationSpecs if s.id == spec_merge.id)
        assert send(store, pid, 'generationSpec.update', session=session,
                    versions=[ver('generation_spec', fresh_merge_spec)],
                    spec=fresh_merge_spec.model_copy(update={'prompt': 'merge-v2'})).status == 'applied'

        plan2 = await pipelines.plan(pid, GroupPipelineScope(kind='group', groupId=group_id))
        assert plan2['plannedNewJobs'] == 1
        cached_ids = {step['itemId'] for step in plan2['steps'] if step['cached']}
        assert cached_ids == {str(left.id), str(right.id)}

        cmd2 = parse_command({
            'type': 'pipeline.start',
            'projectId': str(pid),
            'commandId': str(uuid4()),
            'payload': {'scope': {'kind': 'group', 'groupId': str(group_id)}, 'cachePolicy': 'reuse'},
        })
        await generation.execute(cmd2, session=session)
        done2 = await _wait_pipeline(pipelines, pid, cmd2.commandId)
        assert done2['status'] == 'succeeded'
        statuses2 = {step['itemId']: step['status'] for step in done2['steps']}
        assert statuses2[str(left.id)] == 'cached'
        assert statuses2[str(right.id)] == 'cached'
        assert statuses2[str(merge.id)] == 'succeeded'
        # Left and right were NOT re-run.
        assert provider.calls.count('branch-left') == 1
        assert provider.calls.count('branch-right') == 1
        assert provider.calls.count('merge-v2') == 1

        # Force all re-runs everything.
        provider.arrived.clear()
        provider.barrier_ready.clear()
        cmd3 = parse_command({
            'type': 'pipeline.start',
            'projectId': str(pid),
            'commandId': str(uuid4()),
            'payload': {'scope': {'kind': 'group', 'groupId': str(group_id)}, 'cachePolicy': 'force_all'},
        })
        await generation.execute(cmd3, session=session)
        done3 = await _wait_pipeline(pipelines, pid, cmd3.commandId)
        assert done3['status'] == 'succeeded'
        assert provider.calls.count('branch-left') == 2
        assert provider.calls.count('branch-right') == 2
        assert provider.calls.count('merge-v2') == 2
    finally:
        await pipelines.close()
        await generation.close()


async def check_pipeline_partial_failure_skips_downstream_and_retry_reuses_succeeded(project):
    store, pid, session = project
    provider = StubProvider(fail_prompts={'step-a'})
    generation, pipelines, config = _make_runtime(project, provider)
    await generation.start()
    await pipelines.start()
    try:
        node_a, _ = _make_text_node(project, config, 'step-a')
        node_b, spec_b = _make_text_node(project, config, 'step-b')
        node_c, _ = _make_text_node(project, config, 'step-c')
        _link(project, node_a, node_b, spec_b)

        scope = {'kind': 'selection', 'itemIds': [str(node_a.id), str(node_b.id), str(node_c.id)]}
        start_cmd = parse_command({
            'type': 'pipeline.start',
            'projectId': str(pid),
            'commandId': str(uuid4()),
            'payload': {'scope': scope},
        })
        await generation.execute(start_cmd, session=session)
        failed = await _wait_pipeline(pipelines, pid, start_cmd.commandId)
        assert failed['status'] == 'failed'
        statuses = {step['itemId']: step['status'] for step in failed['steps']}
        assert statuses == {str(node_a.id): 'failed', str(node_b.id): 'skipped', str(node_c.id): 'succeeded'}

        # Clear failure and retry: step-c must be reused, only step-a and step-b execute.
        provider.fail_prompts.clear()
        retry_cmd = parse_command({
            'type': 'pipeline.retry',
            'projectId': str(pid),
            'commandId': str(uuid4()),
            'payload': {'executionId': str(start_cmd.commandId)},
        })
        await generation.execute(retry_cmd, session=session)
        recovered = await _wait_pipeline(pipelines, pid, start_cmd.commandId)
        assert recovered['status'] == 'succeeded'
        assert provider.calls.count('step-c') == 1
        assert provider.calls.count('step-a') == 2
        assert provider.calls.count('step-b') == 1
    finally:
        await pipelines.close()
        await generation.close()


class HoldingProvider(StubProvider):
    def __init__(self):
        super().__init__()
        self.hold, self.held, self.release = None, asyncio.Event(), asyncio.Event()

    async def generate(self, config, task, submitted):
        if task['prompt'] == self.hold:
            self.held.set()
            await self.release.wait()
        return await super().generate(config, task, submitted)


def _two_steps(project_fixture, provider):
    generation, pipelines, config = _make_runtime(project_fixture, provider)
    upstream, upstream_spec = _make_text_node(project_fixture, config, 'upstream-v1')
    downstream, downstream_spec = _make_text_node(project_fixture, config, 'downstream')
    _link(project_fixture, upstream, downstream, downstream_spec)
    return generation, pipelines, (upstream, upstream_spec), (downstream, downstream_spec)


async def _pipeline_command(generation, project_fixture, kind, payload):
    _, pid, session = project_fixture
    command = parse_command({'type': kind, 'projectId': str(pid), 'commandId': str(uuid4()), 'payload': payload})
    await generation.execute(command, session=session)
    return command.commandId


def _edit_prompt(project_fixture, spec_id, prompt):
    store, pid, session = project_fixture
    spec = next(s for s in store.snapshot(pid).generationSpecs if s.id == spec_id)
    assert send(store, pid, 'generationSpec.update', session=session, versions=[ver('generation_spec', spec)],
                spec=spec.model_copy(update={'prompt': prompt})).status == 'applied'


def _step_jobs(project_fixture, state, items):
    store, pid, _ = project_fixture
    snapshot = store.snapshot(pid)
    steps = {step['itemId']: step for step in state['steps']}
    return [next(job for job in snapshot.jobs if str(job.id) == steps[str(item.id)]['jobId']) for item in items]


def _reference_assets(job):
    return [ref.asset.assetId for ref in job.inputSnapshot.references]


def _submission(project_fixture, spec_id, **payload):
    store, pid, _ = project_fixture
    snapshot = store.snapshot(pid)
    spec = next(s for s in snapshot.generationSpecs if s.id == spec_id)
    origin = next(item for item in snapshot.canvasItems if getattr(item.binding, 'objectRef', None)
                  and item.binding.objectRef.id == spec_id)
    return parse_command({
        'type': 'generation.submit', 'projectId': str(pid), 'commandId': str(uuid4()),
        'expectedVersions': [ver('generation_spec', spec), ver('canvas_item', origin)],
        'payload': {'specId': str(spec_id), 'expectedSpecRevision': spec.revision, 'originItemId': str(origin.id),
                    **payload},
    })


@pytest.mark.anyio
@pytest.mark.parametrize('change', ['edit', 'adopt'])
async def test_a_downstream_step_uses_the_upstream_job_of_the_same_execution(project, change):
    store, pid, session = project
    provider = HoldingProvider()
    generation, pipelines, (upstream, upstream_spec), (downstream, _) = _two_steps(project, provider)
    scope = {'scope': {'kind': 'from_node', 'itemId': str(upstream.id)}}
    await generation.start()
    await pipelines.start()
    try:
        started = await _pipeline_command(generation, project, 'pipeline.start', scope)
        first = await _wait_pipeline(pipelines, pid, started)
        first_upstream, first_downstream = _step_jobs(project, first, (upstream, downstream))
        assert first['status'] == 'succeeded' and first_upstream.adopted and first_downstream.adopted
        assert _reference_assets(first_downstream) == [first_upstream.asset.assetId]
        receipt = await generation.execute(_submission(project, upstream_spec.id, adoptionPolicy='candidate_only'),
                                           session=session)
        candidate = await generation.wait_for_job(pid, receipt.jobIds[0])
        assert candidate.status == 'succeeded' and not candidate.adopted

        provider.hold = 'upstream-v1'
        execution = await _pipeline_command(generation, project, 'pipeline.start', scope)
        await asyncio.wait_for(provider.held.wait(), timeout=5)
        if change == 'edit':
            _edit_prompt(project, upstream_spec.id, 'upstream-v2')
        else:
            snapshot = store.snapshot(pid)
            spec = next(s for s in snapshot.generationSpecs if s.id == upstream_spec.id)
            result = next(r for r in snapshot.results if r.jobId == candidate.id)
            assert send(store, pid, 'result.select', session=session, versions=[ver('generation_spec', spec)],
                        specId=spec.id, resultId=result.id).status == 'applied'
        provider.release.set()
        second = await _wait_pipeline(pipelines, pid, execution)
        second_upstream, second_downstream = _step_jobs(project, second, (upstream, downstream))
        assert second['status'] == 'succeeded' and not second_upstream.adopted
        assert _reference_assets(second_downstream) == [second_upstream.asset.assetId]
        assert not second_downstream.adopted
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
async def test_a_cached_upstream_follows_a_new_selection_before_the_downstream_submits(project):
    store, pid, session = project
    provider = HoldingProvider()
    generation, pipelines, config = _make_runtime(project, provider)
    cached, spec = _make_text_node(project, config, 'cached')
    fresh, _ = _make_text_node(project, config, 'fresh')
    target, target_spec = _make_text_node(project, config, 'target')
    _link(project, cached, target, target_spec)
    _link(project, fresh, target, target_spec, order=1)
    await generation.start()
    await pipelines.start()
    try:
        first = await generation.execute(_submission(project, spec.id), session=session)
        original = await generation.wait_for_job(pid, first.jobIds[0])
        second = await generation.execute(_submission(project, spec.id, adoptionPolicy='candidate_only'), session=session)
        candidate = await generation.wait_for_job(pid, second.jobIds[0])
        assert original.adopted and not candidate.adopted and original.asset.assetId != candidate.asset.assetId
        provider.hold = 'fresh'
        scope = {'kind': 'selection', 'itemIds': [str(item.id) for item in (cached, fresh, target)]}
        execution = await _pipeline_command(generation, project, 'pipeline.start', {'scope': scope, 'cachePolicy': 'reuse'})
        await asyncio.wait_for(provider.held.wait(), timeout=5)
        snapshot = store.snapshot(pid)
        current = next(s for s in snapshot.generationSpecs if s.id == spec.id)
        result = next(r for r in snapshot.results if r.jobId == candidate.id)
        assert send(store, pid, 'result.select', session=session, versions=[ver('generation_spec', current)],
                    specId=current.id, resultId=result.id).status == 'applied'
        provider.release.set()
        state = await _wait_pipeline(pipelines, pid, execution)
        assert state['status'] == 'succeeded'
        step = next(s for s in state['steps'] if s['itemId'] == str(cached.id))
        assert (step['status'], step['jobId']) == ('cached', str(original.id))
        produced, downstream = _step_jobs(project, state, (fresh, target))
        assert _reference_assets(downstream) == [candidate.asset.assetId, produced.asset.assetId]
        assert downstream.adopted
    finally:
        provider.release.set()
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
async def test_a_first_run_continues_from_an_upstream_job_edited_while_it_ran(project):
    pid = project[1]
    provider = HoldingProvider()
    provider.hold = 'upstream-v1'
    generation, pipelines, (upstream, upstream_spec), (downstream, _) = _two_steps(project, provider)
    scope = {'scope': {'kind': 'from_node', 'itemId': str(upstream.id)}}
    await generation.start()
    await pipelines.start()
    try:
        execution = await _pipeline_command(generation, project, 'pipeline.start', scope)
        await asyncio.wait_for(provider.held.wait(), timeout=5)
        _edit_prompt(project, upstream_spec.id, 'upstream-v2')
        provider.release.set()
        state = await _wait_pipeline(pipelines, pid, execution)
        assert state['status'] == 'succeeded', [step['issue'] for step in state['steps']]
        upstream_job, downstream_job = _step_jobs(project, state, (upstream, downstream))
        assert _reference_assets(downstream_job) == [upstream_job.asset.assetId]
        assert not upstream_job.adopted and not downstream_job.adopted
    finally:
        await pipelines.close()
        await generation.close()


class SpeechProvider(HoldingProvider):
    def __init__(self):
        super().__init__()
        self.audio = subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                                     'sine=frequency=440:sample_rate=24000', '-t', '0.3', '-threads', '1',
                                     '-f', 'mp3', 'pipe:1'], capture_output=True, check=True).stdout

    async def generate(self, config, task, submitted):
        await super().generate(config, task, submitted)
        return 'mp3', self.audio


def _speech_node(project_fixture, config, prompt):
    store, pid, session = project_fixture
    item, spec = media(project_fixture, 'audio', title=prompt, purpose='generation')
    parameters = type(spec.parameters).model_validate({'voice': 'voice_test-1', 'mode': 'tts', 'creationType': 'audio'})
    assert send(store, pid, 'generationSpec.update', session=session, versions=[ver('generation_spec', spec)],
                spec=spec.model_copy(update={'prompt': prompt, 'modelConfigId': UUID(config['id']),
                                             'parameters': parameters})).status == 'applied'
    return item, next(s for s in store.snapshot(pid).generationSpecs if s.id == spec.id)


@pytest.mark.anyio
@requires_ffmpeg()
async def test_a_first_run_speech_step_follows_an_upstream_job_edited_while_it_ran(project):
    store, pid, _ = project
    provider = SpeechProvider()
    provider.hold = 'upstream-v1'
    generation, pipelines, _ = _make_runtime(project, provider)
    config = ModelConfigs(store.local.repository).save(
        'audio', 'http://127.0.0.1:12345/v1', 'test-tts', '', connection_type='self_hosted', protocol='openai',
        auth_mode='none')
    upstream, upstream_spec = _speech_node(project, config, 'upstream-v1')
    downstream, downstream_spec = _speech_node(project, config, 'downstream')
    _link(project, upstream, downstream, downstream_spec)
    await generation.start()
    await pipelines.start()
    try:
        execution = await _pipeline_command(
            generation, project, 'pipeline.start', {'scope': {'kind': 'from_node', 'itemId': str(upstream.id)}})
        await asyncio.wait_for(provider.held.wait(), timeout=5)
        _edit_prompt(project, upstream_spec.id, 'upstream-v2')
        provider.release.set()
        state = await _wait_pipeline(pipelines, pid, execution)
        assert state['status'] == 'succeeded', [step['issue'] for step in state['steps']]
        upstream_job, downstream_job = _step_jobs(project, state, (upstream, downstream))
        assert _reference_assets(downstream_job) == [upstream_job.asset.assetId]
    finally:
        await pipelines.close()
        await generation.close()


class ImageProvider(HoldingProvider):
    async def generate(self, config, task, submitted):
        await super().generate(config, task, submitted)
        image = BytesIO()
        Image.new('RGB', (64, 64), (40 * len(self.calls) % 255, 10, 10)).save(image, format='PNG')
        return 'png', image.getvalue()


@pytest.mark.anyio
async def test_a_first_run_step_with_linked_inputs_follows_an_upstream_job_edited_while_it_ran(
        project, generation_input):
    store, pid, session = project
    runner, submit, _, linked = generation_input
    provider = ImageProvider()
    provider.hold = 'upstream-v1'
    generation = CreationGeneration(store, runner.configs, provider)
    pipelines = generation.pipelines = PipelineExecutor(store, generation, runner.configs)
    snapshot = store.snapshot(pid)
    downstream = next(item for item in snapshot.canvasItems if item.id == submit.payload.originItemId)
    downstream_spec = next(spec for spec in snapshot.generationSpecs if spec.id == submit.payload.specId)
    upstream, upstream_spec = media(project, 'image', title='upstream', purpose='generation')
    upstream_spec = upstream_spec.model_copy(update={'prompt': 'upstream-v1',
                                                     'modelConfigId': downstream_spec.modelConfigId})
    assert send(store, pid, 'generationSpec.update', session=session, versions=[ver('generation_spec', upstream_spec)],
                spec=upstream_spec).status == 'applied'
    _link(project, upstream, downstream, downstream_spec, order=1)
    start = parse_command({'type': 'pipeline.start', 'projectId': str(pid), 'commandId': str(uuid4()),
                           'payload': {'scope': {'kind': 'from_node', 'itemId': str(upstream.id)}}})
    await generation.start()
    await pipelines.start()
    try:
        generation.media_inputs.confirm(session, start, generation.disclosure(start))
        await generation.execute(start, session=session)
        await asyncio.wait_for(provider.held.wait(), timeout=5)
        _edit_prompt(project, upstream_spec.id, 'upstream-v2')
        provider.release.set()
        state = await _wait_pipeline(pipelines, pid, start.commandId)
        assert state['status'] == 'succeeded', [step['issue'] for step in state['steps']]
        upstream_job, downstream_job = _step_jobs(project, state, (upstream, downstream))
        assert _reference_assets(downstream_job) == [linked.id, upstream_job.asset.assetId]
        assert not upstream_job.adopted and not downstream_job.adopted
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
@pytest.mark.parametrize('missing', ['absent', 'origin', 'empty'])
async def test_an_unresolved_produced_dependency_never_falls_back_to_current(project, missing, monkeypatch):
    _, pid, _ = project
    provider = HoldingProvider()
    generation, pipelines, (upstream, _), (downstream, _) = _two_steps(project, provider)
    scope = {'scope': {'kind': 'from_node', 'itemId': str(upstream.id)}}
    await generation.start()
    await pipelines.start()
    try:
        first = await _pipeline_command(generation, project, 'pipeline.start', scope)
        prior = await _wait_pipeline(pipelines, pid, first)
        assert prior['status'] == 'succeeded'
        _, previous = _step_jobs(project, prior, (upstream, downstream))
        execute = pipelines._execute_step

        async def conflict(record, step, semaphore):
            if step['itemId'] == str(downstream.id):
                dep = next(s for s in record['steps'] if s['itemId'] == str(upstream.id))
                assert dep['status'] == 'succeeded'
                dep['jobId'] = {'absent': str(uuid4()), 'origin': str(previous.id), 'empty': None}[missing]
            await execute(record, step, semaphore)

        monkeypatch.setattr(pipelines, '_execute_step', conflict)
        execution = await _pipeline_command(generation, project, 'pipeline.start', scope)
        state = await _wait_pipeline(pipelines, pid, execution)
        assert state['status'] == 'failed'
        step = next(s for s in state['steps'] if s['itemId'] == str(downstream.id))
        assert step['issue']['code'] == 'reference_invalid'
        assert provider.calls.count('downstream') == 1
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
@pytest.mark.parametrize('interruption', ['restart', 'admitted', 'pause', 'legacy', 'legacy_admitted', 'legacy_cancelled'])
async def test_a_continued_execution_submits_a_downstream_step_with_its_recorded_upstream_jobs(project, interruption):
    store, pid, _ = project
    provider = HoldingProvider()
    generation, pipelines, (upstream, upstream_spec), (downstream, downstream_spec) = _two_steps(project, provider)
    scope = {'scope': {'kind': 'from_node', 'itemId': str(upstream.id)}}
    admitted = []
    recovery_inputs = []
    await generation.start()
    await pipelines.start()
    try:
        first = await _pipeline_command(generation, project, 'pipeline.start', scope)
        original = await _wait_pipeline(pipelines, pid, first)
        assert original['status'] == 'succeeded'
        first_upstream, = _step_jobs(project, original, (upstream,))

        provider.hold = 'upstream-v1'
        execution = await _pipeline_command(generation, project, 'pipeline.start', scope)
        await asyncio.wait_for(provider.held.wait(), timeout=5)
        _edit_prompt(project, upstream_spec.id, 'upstream-v2')
        if interruption == 'pause':
            await _pipeline_command(generation, project, 'pipeline.pause', {'executionId': str(execution)})
            provider.release.set()
            assert (await _wait_pipeline(pipelines, pid, execution, targets=('paused',)))['status'] == 'paused'
            await _pipeline_command(generation, project, 'pipeline.resume', {'executionId': str(execution)})
        else:
            stopped, submit = asyncio.Event(), generation.execute

            async def stop_before_dispatching(command, **options):
                if command.type == 'generation.submit' and command.payload.specId == downstream_spec.id:
                    if interruption == 'legacy_admitted':
                        options.pop('upstream_jobs')
                    if interruption in {'admitted', 'legacy_admitted'}:
                        admitted.append((command, options, generation.prepare(command, **options)))
                    stopped.set()
                    raise asyncio.CancelledError
                return await submit(command, **options)

            generation.execute = stop_before_dispatching
            provider.release.set()
            await asyncio.wait_for(stopped.wait(), timeout=5)
            await pipelines.close()
            del generation.execute
            if interruption.startswith('legacy'):
                saved = pipelines._read(pipelines._path(pid, execution))
                pending = next(s for s in saved['steps'] if s['itemId'] == str(downstream.id))
                assert pending['command'] and pending['jobId'] is None
                pending.pop('upstreamJobIds')
                pipelines._save(saved)
            if admitted:
                await generation.close()
                generation = CreationGeneration(store, generation.configs, provider)
                command, options, receipt = admitted[0]
                assert receipt.status == 'accepted' and provider.calls.count('downstream') == 1
                assert await asyncio.gather(*(generation.execute(command, **options) for _ in range(2))) == [receipt] * 2
            pipelines = generation.pipelines = PipelineExecutor(store, generation, generation.configs)
            if interruption == 'legacy':
                async def check_persisted(command, **options):
                    if command.type == 'generation.submit' and command.payload.specId == downstream_spec.id:
                        persisted = pipelines._read(pipelines._path(pid, execution))
                        saved_step = next(s for s in persisted['steps'] if s['itemId'] == str(downstream.id))
                        recovery_inputs.append((saved_step.get('upstreamJobIds'), options.get('upstream_jobs')))
                    return await submit(command, **options)

                generation.execute = check_persisted
            if interruption == 'legacy_cancelled':
                repairing, proceed = asyncio.Event(), asyncio.Event()
                persist = pipelines._persist

                async def hold_repair(record):
                    repaired = next(s for s in record['steps'] if s['itemId'] == str(downstream.id))
                    if repaired.get('upstreamJobIds') and not repairing.is_set():
                        repairing.set()
                        await proceed.wait()
                    await persist(record)

                pipelines._persist = hold_repair
            await pipelines.start()
            if interruption == 'legacy_cancelled':
                try:
                    await asyncio.wait_for(repairing.wait(), timeout=5)
                    await _pipeline_command(generation, project, 'pipeline.cancel', {'executionId': str(execution)})
                    assert pipelines.cancellation_requested(pid, execution)
                finally:
                    proceed.set()
                state = await _wait_pipeline(pipelines, pid, execution)
                assert state['status'] == 'cancelled'
                assert store.replay(parse_command(pending['command'])) is None
                assert provider.calls.count('downstream') == 1
                return
        state = await _wait_pipeline(pipelines, pid, execution)
        assert state['status'] == 'succeeded', [step['issue'] for step in state['steps']]
        upstream_job, downstream_job = _step_jobs(project, state, (upstream, downstream))
        source_job = first_upstream if interruption == 'legacy_admitted' else upstream_job
        assert _reference_assets(downstream_job) == [source_job.asset.assetId]
        assert not upstream_job.adopted
        if interruption != 'legacy_admitted':
            assert not downstream_job.adopted
        assert not admitted or admitted[0][2].jobIds == (downstream_job.id,)
        record = pipelines._read(pipelines._path(pid, execution))
        step = next(step for step in record['steps'] if step['itemId'] == str(downstream.id))
        if interruption == 'legacy':
            assert recovery_inputs == [([str(upstream_job.id)], (upstream_job.id,))]
            del generation.execute
        if interruption == 'legacy_admitted':
            assert 'upstreamJobIds' not in step
        else:
            assert step['upstreamJobIds'] == [str(upstream_job.id)]
        replays = await asyncio.gather(*(generation.execute(
            parse_command(step['command']), source='background', upstream_jobs=(upstream_job.id,)) for _ in range(2)))
        assert [receipt.jobIds for receipt in replays] == [(downstream_job.id,)] * 2
        assert provider.calls.count('downstream') == 2
        assert sum(job.originItemId == downstream.id for job in store.snapshot(pid).jobs) == 2
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
async def test_a_pipeline_submission_uses_only_succeeded_upstream_jobs_of_followed_nodes(project):
    store, pid, session = project
    generation, pipelines, config = _make_runtime(project, StubProvider(fail_prompts={'followed-broken'}))
    followed, followed_spec = _make_text_node(project, config, 'followed')
    other, other_spec = _make_text_node(project, config, 'other')
    target, spec = _make_text_node(project, config, 'target')
    _link(project, followed, target, spec)

    async def finished(spec_id, prompt=None):
        if prompt:
            fresh = next(s for s in store.snapshot(pid).generationSpecs if s.id == spec_id)
            assert send(store, pid, 'generationSpec.update', session=session, versions=[ver('generation_spec', fresh)],
                        spec=fresh.model_copy(update={'prompt': prompt})).status == 'applied'
        receipt = await generation.execute(_submission(project, spec_id), session=session)
        for _ in range(200):
            job = next(job for job in store.snapshot(pid).jobs if job.id == receipt.jobIds[0])
            if job.status in {'succeeded', 'failed'}:
                return job
            await asyncio.sleep(0.02)
        raise AssertionError('job did not finish')

    await generation.start()
    try:
        earlier = await finished(followed_spec.id)
        later = await finished(followed_spec.id, 'followed-again')
        broken = await finished(followed_spec.id, 'followed-broken')
        unrelated = await finished(other_spec.id)
        assert broken.status == 'failed'
        current = next(r for r in store.snapshot(pid).results
                       if r.id == next(s for s in store.snapshot(pid).generationSpecs if s.id == followed_spec.id).currentResultId)
        assert current.asset.assetId == later.asset.assetId != earlier.asset.assetId
        for upstream in ([unrelated.id], [broken.id], [earlier.id, later.id], [earlier.id, earlier.id], [uuid4()]):
            rejected = await generation.execute(_submission(project, spec.id), session=session,
                                                upstream_jobs=tuple(upstream))
            assert rejected.status == 'rejected' and rejected.issues[0].code == 'reference_invalid', upstream
            message = rejected.issues[0].message
            assert localized_error_for_language('zh-CN', chinese=message, status=422, code='reference_invalid') == message
            assert localized_error_for_language('en-US', chinese=message, status=422, code='reference_invalid') == (
                'Each upstream job must have succeeded and come from a different node this generation follows.')
        accepted = await generation.execute(_submission(project, spec.id), session=session, upstream_jobs=(earlier.id,))
        assert accepted.status == 'accepted'
        job = next(job for job in store.snapshot(pid).jobs if job.id == accepted.jobIds[0])
        assert [ref.asset.assetId for ref in job.inputSnapshot.references] == [earlier.asset.assetId]
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
async def test_pipeline_pause_resume_and_idempotent_replay(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp('case')
    project = make_project_case(tmp_path)
    await check_pipeline_pause_resume_and_idempotent_replay(project)
    tmp_path = tmp_path_factory.mktemp('case')
    project = make_project_case(tmp_path)
    await check_pipeline_cancel_marks_pending_steps_cancelled(project)


async def check_pipeline_pause_resume_and_idempotent_replay(project):
    store, pid, session = project
    gate = asyncio.Event()
    provider = StubProvider(gate=gate)
    generation, pipelines, config = _make_runtime(project, provider)
    await generation.start()
    await pipelines.start()
    try:
        node_a, _ = _make_text_node(project, config, 'first-step')
        node_b, spec_b = _make_text_node(project, config, 'second-step')
        _link(project, node_a, node_b, spec_b)

        scope = {'kind': 'from_node', 'itemId': str(node_a.id)}
        cmd_id = uuid4()
        start_cmd = parse_command({
            'type': 'pipeline.start',
            'projectId': str(pid),
            'commandId': str(cmd_id),
            'payload': {'scope': scope},
        })
        receipt1 = await generation.execute(start_cmd, session=session)
        # Idempotent replay with same commandId and payload returns same execution.
        receipt2 = await generation.execute(start_cmd, session=session)
        assert receipt1.pipelineExecutionId == receipt2.pipelineExecutionId

        # Conflicting payload with same commandId is rejected.
        conflict_cmd = parse_command({
            'type': 'pipeline.start',
            'projectId': str(pid),
            'commandId': str(cmd_id),
            'payload': {'scope': scope, 'cachePolicy': 'force_all'},
        })
        with pytest.raises(ProjectError) as exc:
            await generation.execute(conflict_cmd, session=session)
        assert exc.value.code == 'command_conflict'

        # Request pause while step A is in-flight; release gate so step A finishes and pipeline pauses before B.
        pause_cmd = parse_command({
            'type': 'pipeline.pause',
            'projectId': str(pid),
            'commandId': str(uuid4()),
            'payload': {'executionId': str(cmd_id)},
        })
        await generation.execute(pause_cmd, session=session)
        gate.set()
        paused = await _wait_pipeline(pipelines, pid, cmd_id, targets=('paused',))
        assert paused['status'] == 'paused'
        assert provider.calls == ['first-step']

        resume_cmd = parse_command({
            'type': 'pipeline.resume',
            'projectId': str(pid),
            'commandId': str(uuid4()),
            'payload': {'executionId': str(cmd_id)},
        })
        await generation.execute(resume_cmd, session=session)
        done = await _wait_pipeline(pipelines, pid, cmd_id, targets=('succeeded',))
        assert done['status'] == 'succeeded'
        assert provider.calls == ['first-step', 'second-step']
    finally:
        await pipelines.close()
        await generation.close()


async def check_pipeline_cancel_marks_pending_steps_cancelled(project):
    store, pid, session = project
    gate = asyncio.Event()
    provider = StubProvider(gate=gate)
    generation, pipelines, config = _make_runtime(project, provider)
    await generation.start()
    await pipelines.start()
    try:
        node_a, _ = _make_text_node(project, config, 'cancel-a')
        node_b, spec_b = _make_text_node(project, config, 'cancel-b')
        _link(project, node_a, node_b, spec_b)

        cmd_id = uuid4()
        start_cmd = parse_command({
            'type': 'pipeline.start',
            'projectId': str(pid),
            'commandId': str(cmd_id),
            'payload': {'scope': {'kind': 'from_node', 'itemId': str(node_a.id)}},
        })
        await generation.execute(start_cmd, session=session)
        cancel_cmd = parse_command({
            'type': 'pipeline.cancel',
            'projectId': str(pid),
            'commandId': str(uuid4()),
            'payload': {'executionId': str(cmd_id)},
        })
        await generation.execute(cancel_cmd, session=session)
        gate.set()
        cancelled = await _wait_pipeline(pipelines, pid, cmd_id, targets=('cancelled',))
        assert cancelled['status'] == 'cancelled'
        statuses = {step['itemId']: step['status'] for step in cancelled['steps']}
        assert statuses[str(node_b.id)] == 'cancelled'
        assert 'cancel-b' not in provider.calls
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
@pytest.mark.parametrize('after_admission', [False, True])
async def test_pipeline_stop_before_harness_step_dispatch_prevents_submission(project, monkeypatch, after_admission):
    from threading import Event
    from opendirector.agent import harness_generation

    store, pid, session = project
    provider = StubProvider()
    generation, pipelines, _ = _make_runtime(project, provider)
    configs = generation.configs
    configs.save_harness_capabilities('codex', ['agent'])
    _, revision = configs.harness_for_verification('codex', 'agent')
    fingerprint = 'a' * 64
    configs.mark_harness_verified('codex', 'agent', revision, fingerprint)
    config, = configs.harness_sources()
    node, _ = _make_text_node(project, config, 'Never send this after Stop')
    dispatches = []

    async def environment(runtime, **kwargs):
        return dict(harnessModelId='fixture', verificationFingerprint=fingerprint, inputModalities=['text'])

    async def generate(config, prompt, *, before_dispatch, **kwargs):
        await before_dispatch()
        dispatches.append(prompt)
        return GeneratedArtifact('md', b'Text generated by the fixture')

    monkeypatch.setattr(harness_generation, 'generation_environment', environment)
    monkeypatch.setattr(harness_generation, 'generate', generate)
    pause_entered, release_admission = Event(), Event()
    release_dispatch, release_step_receipt = asyncio.Event(), asyncio.Event()
    prepare, produce, persist = generation.prepare, generation._produce, pipelines._persist

    def prepare_step(*args, **kwargs):
        pause_entered.set()
        assert release_admission.wait(5)
        return prepare(*args, **kwargs)

    async def produce_step(*args, **kwargs):
        pause_entered.set()
        await release_dispatch.wait()
        return await produce(*args, **kwargs)

    async def persist_step(record):
        if any(step['status'] == 'running' and step.get('jobId') for step in record['steps']):
            await release_step_receipt.wait()
        await persist(record)

    if after_admission:
        monkeypatch.setattr(generation, '_produce', produce_step)
        monkeypatch.setattr(pipelines, '_persist', persist_step)
    else:
        monkeypatch.setattr(generation, 'prepare', prepare_step)
    start = parse_command(dict(type='pipeline.start', projectId=pid, commandId=uuid4(),
        payload=dict(scope=dict(kind='selection', itemIds=[node.id]))))
    stop = parse_command(dict(type='pipeline.cancel', projectId=pid, commandId=uuid4(),
                              payload=dict(executionId=start.commandId)))
    try:
        await generation.execute(start, session=session, active_harness='codex')
        assert await asyncio.to_thread(pause_entered.wait, 5)
        assert not (await pipelines.status(pid, start.commandId))['steps'][0]['jobId']
        assert (await generation.execute(stop, session=session)).status == 'applied'
        release_admission.set()
        release_dispatch.set()
        if after_admission:
            async with asyncio.timeout(5):
                while store.snapshot(pid).jobs[0].status in {'queued', 'running'}:
                    await asyncio.sleep(0.005)
            job, = store.snapshot(pid).jobs
            assert job.status == 'cancelled' and not job.submission_unconfirmed
            assert job.cancelRequested and not job.resumeAllowed
        release_step_receipt.set()
        state = await _wait_pipeline(pipelines, pid, start.commandId, targets=('cancelled',))
        assert state['steps'][0]['status'] == 'cancelled'
        assert not store.snapshot(pid).results and not dispatches and not provider.calls
        if not after_admission:
            assert not store.snapshot(pid).jobs
        else:
            retry = parse_command(dict(type='pipeline.retry', projectId=pid, commandId=uuid4(),
                                       payload=dict(executionId=start.commandId)))
            await generation.execute(retry, session=session, active_harness='codex')
            assert (await _wait_pipeline(pipelines, pid, start.commandId))['status'] == 'succeeded'
            recover = parse_command(dict(type='job.recover', projectId=pid, commandId=uuid4(),
                expectedVersions=[ver('job', job)], payload=dict(jobId=job.id)))
            await generation.execute(recover, session=session)
            assert await generation.wait_for_job(pid, job.id) == job
            assert dispatches == ['Never send this after Stop']
    finally:
        release_admission.set()
        release_dispatch.set()
        release_step_receipt.set()
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
@pytest.mark.requires_ffmpeg
async def test_pipeline_assembles_and_reuses_other_video_segments(tmp_path_factory):
    for hybrid in [False, True]:
        tmp_path = tmp_path_factory.mktemp('case')
        project = make_project_case(tmp_path)
        await check_pipeline_assembles_and_reuses_other_video_segments(project, tmp_path, hybrid)


async def check_pipeline_assembles_and_reuses_other_video_segments(project, tmp_path, hybrid):
    from pathlib import Path
    import subprocess

    from opendirector.application.creation.creation_canvas import asset_ref, current_asset

    store, pid, session = project
    raw = tmp_path / 'generation-fixture.mp4'
    soundtrack = tmp_path / 'original.m4a'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=32x32:r=24',
                    '-frames:v', '120', '-pix_fmt', 'yuv420p', str(raw)], check=True)
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=523:sample_rate=48000',
                    '-t', '2', '-c:a', 'aac', str(soundtrack)], check=True)

    revise_started = asyncio.Event()
    finish_revision = asyncio.Event()

    class VideoProvider(StubProvider):
        async def generate(self, config, task, submitted):
            self.calls.append(task['prompt'])
            if task['prompt'] == 'S1 held for recipe change':
                revise_started.set()
                await finish_revision.wait()
            return 'mp4', raw.read_bytes()

    provider = VideoProvider()
    generation, pipelines, _ = _make_runtime(project, provider)
    config = generation.configs.save('video', 'http://127.0.0.1:8000/v1', 'MiniMaxAI/MiniMax-H3', '',
                                     connection_type='self_hosted', protocol='vllm_omni', auth_mode='none')
    handle = uuid4()
    upload = generation.assets.uploads.begin(pid, handle, session, soundtrack.name, expected_kind='audio')
    upload.write(soundtrack.read_bytes())
    upload.finish()
    assert send(store, pid, 'asset.import', session=session, uploadHandle=handle,
                name=soundtrack.name, expectedKind='audio').status == 'applied'
    audio = store.snapshot(pid).assets[-1]

    group, timeline, document, output = uuid4(), uuid4(), uuid4(), uuid4()
    assert send(store, pid, 'canvas.show', session=session,
                item=dict(id=group, projectId=pid, kind='group', title='Two segments')).status == 'applied'
    segments = []
    for title in ('S1', 'S2'):
        item, spec = media(project, 'video', title=title, purpose='generation')
        assert send(store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', item)],
                    itemId=item.id, parentId=group).status == 'applied'
        configured = spec.model_copy(update={'prompt': title, 'modelConfigId': UUID(config['id'])})
        assert send(store, pid, 'generationSpec.update', session=session,
                    versions=[ver('generation_spec', spec)], spec=configured).status == 'applied'
        segments.append((item.id, spec.id))
    assert send(store, pid, 'creation.batch', session=session, operations=[
        dict(type='editor.create', payload=dict(document=dict(id=document, projectId=pid, kind='timeline',
            data=dict(fps=24, width=32, height=32, tracks=[
                dict(id='visual', kind='visual', title='Visual'),
                dict(id='audio', kind='audio', title='Audio', clips=[
                    dict(id='soundtrack', resource=dict(asset=asset_ref(audio), title=audio.name, durationSeconds=2),
                         start=0, inPoint=0, outPoint=2),
                ]),
            ])))),
        dict(type='canvas.show', payload=dict(item=dict(id=timeline, projectId=pid, kind='timeline', title='Delivery', parentId=group,
            binding=dict(role='editor', objectRef=dict(id=document, kind='timeline'))), positionSpace='parent')),
    ]).status == 'applied'
    group_item = next(i for i in store.snapshot(pid).canvasItems if i.id == group)
    length = 12 if hybrid else 24
    assembly = dict(timelineItemId=timeline, outputItemId=output, clips=[
        dict(itemId=item, inFrame=0, outFrame=length) for item, _ in segments])
    if hybrid:
        master = tmp_path / 'source.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=blue:s=64x64:r=24',
                        '-vf', "drawbox=color=lime:t=fill:enable='between(n,12,35)'",
                        '-frames:v', '48', '-pix_fmt', 'yuv420p', str(master)], check=True)
        handle = uuid4()
        upload = generation.assets.uploads.begin(pid, handle, session, master.name, expected_kind='video')
        upload.write(master.read_bytes())
        upload.finish()
        assert send(store, pid, 'asset.import', session=session, uploadHandle=handle,
                    name=master.name, expectedKind='video').status == 'applied'
        original = store.snapshot(pid).assets[-1]
        plan = dict(source=asset_ref(original), frameCount=48, fps=24, entries=[
            dict(kind='generated', itemId=segments[0][0], shot='opening', step=dict(kind='anchor'), sourceStart=0, sourceEnd=12),
            dict(kind='source', sourceStart=12, sourceEnd=36),
            dict(kind='generated', itemId=segments[1][0], shot='closing', step=dict(kind='anchor'), sourceStart=36, sourceEnd=48)])
        assert send(store, pid, 'group.saveRunPlan', session=session, versions=[ver('canvas_item', group_item)],
                    groupId=group, plan=plan, assembly=assembly).status == 'applied'
        draft = await pipelines.plan(pid, GroupPipelineScope(kind='group', groupId=group))
        assert any(issue['code'] == 'pipeline_assembly_invalid' for issue in draft['issues'])
        group_item = next(i for i in store.snapshot(pid).canvasItems if i.id == group)
        assert send(store, pid, 'group.publishRun', session=session, versions=[ver('canvas_item', group_item)],
                    groupId=group, plan=plan, assembly=assembly).status == 'applied'
    else:
        assert send(store, pid, 'group.configureAssembly', session=session, versions=[ver('canvas_item', group_item)],
                    groupId=group, assembly=assembly).status == 'applied'

    async def run():
        command = parse_command(dict(type='pipeline.start', projectId=pid, commandId=uuid4(),
                                     payload=dict(scope=dict(kind='group', groupId=group))))
        receipt = await generation.execute(command, session=session)
        assert receipt.pipelineExecutionId == command.commandId
        state = await _wait_pipeline(pipelines, pid, command.commandId)
        assert state['status'] == 'succeeded', state
        assert state['steps'][-1]['kind'] == 'assembly'
        return command.commandId, state

    await generation.start()
    await pipelines.start()
    try:
        baseline = store.snapshot(pid)
        first_id, first = await run()
        assert sorted(provider.calls) == ['S1', 'S2']
        reopened = PipelineExecutor(store, generation, generation.configs)
        assert await reopened.status(pid, first_id) == first
        for flag, has_receipt, expected_status in [
            ('pauseRequested', True, 'succeeded'),
            ('cancelRequested', True, 'cancelled'),
            ('cancelRequested', False, 'cancelled'),
        ]:
            reopened = PipelineExecutor(store, generation, generation.configs)
            disk = reopened._read(reopened._path(pid, first_id))
            execution_id = first_id
            assembly = disk['steps'][-1]
            if not has_receipt:
                execution_id = uuid4()
                disk['executionId'] = str(execution_id)
                assembly['command']['commandId'] = str(uuid5(execution_id, f"pipeline-assemble:{assembly['attempt']}"))
            disk['status'] = 'running'
            disk['pauseRequested'] = disk['cancelRequested'] = False
            disk[flag] = True
            assembly['status'] = 'running'
            render_attempts = []
            render = reopened.assembly.execute

            def record_render(*args, **kwargs):
                render_attempts.append(True)
                return render(*args, **kwargs)

            reopened.assembly.execute = record_render
            saved_before_recovery = store.snapshot(pid)
            await reopened._persist(disk)
            await reopened.start()
            try:
                restored = await _wait_pipeline(reopened, pid, execution_id)
                assert restored['status'] == expected_status
                assert restored['steps'][-1]['status'] == ('succeeded' if has_receipt else 'cancelled')
                assert render_attempts == []
                assert store.snapshot(pid) == saved_before_recovery
            finally:
                await reopened.close()
        spec = next(s for s in store.snapshot(pid).generationSpecs if s.id == segments[0][1])
        assert send(store, pid, 'generationSpec.update', session=session, versions=[ver('generation_spec', spec)],
                    spec=spec.model_copy(update={'prompt': 'S1 revised'})).status == 'applied'
        _, second = await run()
        assert provider.calls.count('S2') == 1 and provider.calls.count('S1 revised') == 1
        first_peer = next(step for step in first['steps'] if step['itemId'] == str(segments[1][0]))
        second_peer = next(step for step in second['steps'] if step['itemId'] == str(segments[1][0]))
        assert second_peer['status'] == 'cached' and second_peer['jobId'] == first_peer['jobId']
        snapshot = store.snapshot(pid)
        published = next(i for i in snapshot.canvasItems if i.id == output)
        result = current_asset(snapshot, published)
        stream, _ = generation.assets.open_media(pid, result.id)
        evidence = tmp_path / 'assembled.mp4'
        with stream:
            evidence.write_bytes(stream.read())
        probe = subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                                         '-show_entries', 'stream=nb_frames', '-of', 'csv=p=0', str(evidence)])
        assert probe.strip() == b'48'
        def decoded_audio(path: Path):
            return subprocess.check_output(['ffmpeg', '-v', 'error', '-i', str(path), '-map', '0:a:0',
                                            '-f', 's16le', 'pipe:1'])
        assert decoded_audio(evidence) == decoded_audio(soundtrack)
        if hybrid:
            visual = next(doc for doc in snapshot.editorDocuments if doc.id == document).data.tracks[0]
            assert [clip.outPoint for clip in visual.clips] == [.5, 1, .5]
            middle = next(a for a in snapshot.assets if a.id == visual.clips[1].resource.asset.assetId)
            assert middle.provenance.sources == (asset_ref(original),)
            pixels = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', str(evidence), '-vf', 'scale=1:1',
                                              '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1'])
            assert [i for i, green in enumerate(pixels[1::3]) if green > 220] == list(range(12, 36))
            check_delivery_files(tmp_path, baseline, snapshot, group, soundtrack, evidence, raw)
            return
        spec = next(s for s in snapshot.generationSpecs if s.id == segments[0][1])
        assert send(store, pid, 'generationSpec.update', session=session, versions=[ver('generation_spec', spec)],
                    spec=spec.model_copy(update={'prompt': 'S1 held for recipe change'})).status == 'applied'
        command = parse_command(dict(type='pipeline.start', projectId=pid, commandId=uuid4(),
                                     payload=dict(scope=dict(kind='group', groupId=group))))
        await generation.execute(command, session=session)
        try:
            await asyncio.wait_for(revise_started.wait(), timeout=5)
            group_item = next(i for i in store.snapshot(pid).canvasItems if i.id == group)
            assert send(store, pid, 'group.configureAssembly', session=session, versions=[ver('canvas_item', group_item)],
                        groupId=group, assembly=dict(timelineItemId=timeline, outputItemId=output, clips=[
                            dict(itemId=item, inFrame=1, outFrame=25) for item, _ in segments
                        ])).status == 'applied'
        finally:
            finish_revision.set()
        rejected = await _wait_pipeline(pipelines, pid, command.commandId)
        assert rejected['status'] == 'failed'
        assert rejected['steps'][-1]['issue']['code'] == 'pipeline_assembly_changed'
        assert next(i for i in store.snapshot(pid).canvasItems if i.id == output) == published
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
async def test_cancelled_pipeline_does_not_submit_saved_generation_without_receipt(project):
    from unittest.mock import patch

    store, pid, session = project
    provider = StubProvider()
    generation, pipelines, config = _make_runtime(project, provider)
    node, _ = _make_text_node(project, config, 'cancel before admission')
    start = parse_command({
        'type': 'pipeline.start', 'projectId': str(pid), 'commandId': str(uuid4()),
        'payload': {'scope': {'kind': 'selection', 'itemIds': [str(node.id)]}},
    })
    record = pipelines._accept_start(pid, start.payload, start.commandId, session, 'start')
    record['status'] = 'running'
    with patch.object(generation, 'execute', side_effect=asyncio.CancelledError), pytest.raises(asyncio.CancelledError):
        await pipelines._execute_step(record, record['steps'][0], asyncio.Semaphore(1))
    saved = pipelines._mutate_control(pid, start.commandId, session, uuid4(), 'cancel', 'cancel')
    step, = saved['steps']
    assert step['jobId'] is None and store.replay(parse_command(step['command'])) is None
    reopened = PipelineExecutor(store, generation, generation.configs)
    try:
        await generation.start()
        await reopened.start()
        restored = await _wait_pipeline(reopened, pid, start.commandId)
        assert restored['status'] == 'cancelled'
        assert not store.snapshot(pid).jobs and not provider.calls
        assert restored['steps'][0]['status'] == 'cancelled'
    finally:
        await reopened.close()
        await generation.close()


def check_delivery_files(tmp_path, baseline, snapshot, group, soundtrack, evidence, raw):
    import json
    import runpy
    import subprocess
    import sys

    from opendirector.installation import builtin_skills

    script = builtin_skills() / 'character-replacement/scripts/verify_delivery.py'
    before, after, inspection = [tmp_path / name for name in ('published.json', 'delivered.json', 'inspection.json')]
    before.write_text(baseline.model_dump_json(), encoding='utf-8')
    after.write_text(json.dumps({**snapshot.model_dump(mode='json'), 'turnReferences': []}), encoding='utf-8')
    shots = dict(shots=[dict(source=[0, 12], selectedTracks=['a']), dict(source=[12, 36], selectedTracks=[]),
                        dict(source=[36, 48], selectedTracks=['a'])])
    inspection.write_text(json.dumps(shots), encoding='utf-8')
    result = subprocess.run([sys.executable, script, before, after, '--group-id', str(group), '--output', evidence,
                             '--soundtrack', soundtrack, '--inspection', inspection], check=True,
                            capture_output=True, text=True)
    receipt = json.loads(result.stdout)
    assert receipt['frames'] == 48 and receipt['cuts'] == [12, 36] and receipt['fps'] == 24
    verify = runpy.run_path(str(script))['verify']
    with pytest.raises(ValueError, match='soundtrack'):
        verify(baseline, snapshot, group, evidence, raw, shots)
    with pytest.raises(ValueError, match='output'):
        verify(baseline, snapshot, group, raw, soundtrack, shots)
    shots['shots'][0]['source'][1] = shots['shots'][1]['source'][0] = 13
    with pytest.raises(ValueError, match='13'):
        verify(baseline, snapshot, group, evidence, soundtrack, shots)
    edited = snapshot.model_dump(mode='json')
    timeline = next(doc for doc in edited['editorDocuments'] if doc['kind'] == 'timeline')
    first = timeline['data']['tracks'][0]['clips'][0]
    first['outPoint'] = .25
    with pytest.raises(ValueError, match='clip 1'):
        verify(baseline, type(snapshot).model_validate(edited), group, evidence, soundtrack)
    first['outPoint'] = .5
    timeline['revision'] += 1
    with pytest.raises(ValueError, match='clip 1'):
        verify(baseline, type(snapshot).model_validate(edited), group, evidence, soundtrack)
    with pytest.raises(ValueError, match='published'):
        verify(baseline, snapshot, uuid4(), evidence, soundtrack)


@pytest.mark.anyio
async def test_assistant_pipeline_uses_saved_image_source_after_restore(project):
    from io import BytesIO

    from PIL import Image

    from opendirector.agent.tools import AgentTools
    from opendirector.domain.creation.harness_sources import harness_config_id

    store, pid, session = project
    output = BytesIO()
    Image.new('RGB', (32, 32)).save(output, 'PNG')

    class ImageProvider(StubProvider):
        async def generate(self, config, task, submitted):
            self.calls.append(config['id'])
            return 'png', output.getvalue()

    provider = ImageProvider()
    generation, pipelines, _ = _make_runtime(project, provider)
    configs = generation.configs
    api = configs.save('image', 'http://127.0.0.1:9/v1', 'fixture-api', '',
                       connection_type='self_hosted', protocol='openai', auth_mode='none', capability_auto_check=False)
    codex = harness_config_id('codex', 'image')
    item, spec = media(project, 'image', purpose='generation')
    tools = AgentTools(store, generation, configs)
    try:
        for model in (api['id'], codex):
            changed = spec.model_copy(update={'modelConfigId': UUID(model), 'prompt': 'A red toy'})
            saved = send(store, pid, 'generationSpec.update', session=session,
                         versions=[ver('generation_spec', spec)], spec=changed)
            assert saved.status == 'applied'
            if model == api['id']:
                previous = saved.commandId
            spec, = store.snapshot(pid).generationSpecs
        restored = send(store, pid, 'generationSpec.restore', session=session,
                        versions=[ver('generation_spec', spec)], specId=spec.id, commandId=previous)
        assert restored.status == 'applied'
        assert str(store.snapshot(pid).generationSpecs[0].modelConfigId) == api['id']
        command = dict(type='pipeline.start', payload=dict(scope=dict(kind='selection', itemIds=[str(item.id)])))
        receipt = await tools.execute(pid, uuid4(), session, 'run', 'execute_command', command, [], None, 'codex',
                                      preferred_image_model=codex)
        status = await _wait_pipeline(pipelines, pid, receipt['pipelineExecutionId'])
        assert status['status'] == 'succeeded', status
        job, = store.snapshot(pid).jobs
        assert job.adopted and provider.calls == [api['id']]
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
@pytest.mark.parametrize('restore_model', [None, False, True])
@pytest.mark.parametrize(('historical_source', 'current_source'), [
    ('api', 'codex'), ('codex', 'api'), ('api', None), ('codex', None), (None, 'api'), (None, 'codex'),
])
async def test_assistant_text_restore_preserves_source_unless_requested(
    project, monkeypatch, restore_model, historical_source, current_source,
):
    from opendirector.agent import harness_generation
    from opendirector.agent.tools import AgentTools
    from opendirector.integrations.providers import GeneratedArtifact

    store, pid, session = project
    provider = StubProvider()
    generation, pipelines, api = _make_runtime(project, provider)
    configs = generation.configs
    configs.save_harness_capabilities('codex', ['agent'])
    _, revision = configs.harness_for_verification('codex', 'agent')
    configs.mark_harness_verified('codex', 'agent', revision, 'a' * 64)
    harness = configs.harness_sources()[0]
    source_ids = {'api': UUID(api['id']), 'codex': UUID(harness['id']), None: None}
    historical = source_ids[historical_source]
    selected = source_ids[current_source]
    node, spec = _make_text_node(project, api, 'Initial')
    saved = send(store, pid, 'generationSpec.update', session=session,
                 versions=[ver('generation_spec', spec)],
                 spec=spec.model_copy(update={'modelConfigId': historical, 'prompt': 'Earlier wording'}))
    prior, = store.snapshot(pid).generationSpecs
    assert send(store, pid, 'generationSpec.update', session=session, versions=[ver('generation_spec', prior)],
                spec=prior.model_copy(update={'modelConfigId': selected, 'prompt': 'New wording'})).status == 'applied'
    current, = store.snapshot(pid).generationSpecs

    async def environment(runtime, *, model_id=None):
        return dict(harnessModelId='fixture-text', inputModalities=['text'], verificationFingerprint='a' * 64)

    async def generate(config, prompt, **kwargs):
        return GeneratedArtifact('md', b'The historical wording, generated with Codex.')

    monkeypatch.setattr(harness_generation, 'generation_environment', environment)
    monkeypatch.setattr(harness_generation, 'generate', generate)
    tools = AgentTools(store, generation, configs)
    try:
        response = await tools.execute(pid, uuid4(), session, 'restore', 'execute_command', {
            'type': 'generationSpec.restore', 'expectedVersions': [ver('generation_spec', current)],
            'payload': {'specId': current.id, 'commandId': saved.commandId,
                        **({'restoreModel': restore_model} if restore_model is not None else {})},
        }, [], None, 'codex')
        assert response['status'] == 'applied'
        restored, = store.snapshot(pid).generationSpecs
        chosen = historical if restore_model else selected
        assert restored.modelConfigId == chosen
        assert restored.prompt == 'Earlier wording'

        submit = await tools.execute(pid, uuid4(), session, 'submit', 'execute_command', {
            'type': 'generation.submit', 'expectedVersions': [ver('generation_spec', restored), ver('canvas_item', node)],
            'payload': {'specId': restored.id, 'originItemId': node.id, 'expectedSpecRevision': restored.revision},
        }, [], None, 'codex')
        if chosen is None:
            assert submit['status'] == 'rejected' and not store.snapshot(pid).jobs and not provider.calls
            return
        assert submit['status'] == 'accepted'
        job = await generation.wait_for_job(pid, UUID(submit['jobIds'][0]))
        assert job.status == 'succeeded' and job.adopted
        assert job.inputSnapshot.model.modelConfigId == chosen
        assert provider.calls == (['Earlier wording'] if str(chosen) == api['id'] else [])
        if current_source is None and restore_model:
            from opendirector.application.creation.creation_canvas import asset_ref

            snapshot = store.snapshot(pid)
            spec, = snapshot.generationSpecs
            assert send(store, pid, 'generationSpec.update', session=session, versions=[ver('generation_spec', spec)],
                        spec=spec.model_copy(update={'modelConfigId': None})).status == 'applied'
            before = store.snapshot(pid)
            spec, = before.generationSpecs
            item = next(item for item in before.canvasItems if item.id == node.id)
            asset = next(asset for asset in before.assets if asset.id == job.asset.assetId)
            applied = await tools.execute(pid, uuid4(), session, 'apply', 'execute_command', {
                'type': 'canvas.applyVersion', 'expectedVersions': [ver('canvas_item', item), ver('generation_spec', spec)],
                'payload': {'itemId': item.id, 'asset': asset_ref(asset), 'restoreModel': False},
            }, [], None, 'codex')
            assert applied['status'] == 'rejected' and applied['issues'][0]['code'] == 'history_model_restore_required'
            assert store.snapshot(pid) == before
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
@pytest.mark.parametrize('entry', ['single', 'batch'])
@pytest.mark.parametrize('source', ['api', 'codex'])
async def test_assistant_text_edit_requires_user_selection_to_switch_source(project, entry, source):
    from opendirector.agent.tools import AgentTools
    from opendirector.domain.creation.harness_sources import harness_config

    store, pid, session = project
    generation, pipelines, api = _make_runtime(project, StubProvider())
    codex = harness_config('codex', 'agent')
    original, replacement = (api, codex) if source == 'api' else (codex, api)
    _, spec = _make_text_node(project, original, 'Original prompt')
    tools = AgentTools(store, generation, generation.configs)
    versions = [ver('generation_spec', spec)]
    updated = spec.model_copy(update={'prompt': 'Reworded prompt', 'modelConfigId': UUID(replacement['id'])})
    edit = dict(type='generationSpec.update', payload=dict(spec=updated))
    command = edit if entry == 'single' else dict(type='creation.batch', payload=dict(operations=[edit]))
    try:
        receipt = await tools.execute(pid, uuid4(), session, 'edit', 'execute_command',
                                      {**command, 'expectedVersions': versions}, [], None, 'codex')
        assert receipt['status'] == 'rejected'
        assert receipt['issues'][0]['code'] == 'harness_text_selection_changed'
        assert store.snapshot(pid).generationSpecs == (spec,)
        assert not store.snapshot(pid).jobs

        same_model = updated.model_copy(update={'modelConfigId': spec.modelConfigId})
        kept = await tools.execute(pid, uuid4(), session, 'edit', 'execute_command', {
            'type': 'generationSpec.update', 'expectedVersions': versions, 'payload': {'spec': same_model},
        }, [], None, 'codex')
        assert kept['status'] == 'applied'
        saved, = store.snapshot(pid).generationSpecs
        assert (saved.prompt, saved.modelConfigId) == ('Reworded prompt', spec.modelConfigId)

        switched = send(store, pid, 'generationSpec.update', session=session, versions=[ver('generation_spec', saved)],
                        spec=saved.model_copy(update={'modelConfigId': UUID(replacement['id'])}))
        assert switched.status == 'applied'
        assert store.snapshot(pid).generationSpecs[0].modelConfigId == UUID(replacement['id'])
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
@pytest.mark.parametrize('initial_source', ['api', 'codex'])
@pytest.mark.parametrize('operation', ['history.undo', 'history.redo'])
async def test_assistant_history_cannot_change_harness_text_source(project, monkeypatch, initial_source, operation):
    from opendirector.agent import harness_generation
    from opendirector.agent.tools import AgentTools
    from opendirector.integrations.providers import GeneratedArtifact

    store, pid, session = project
    provider = StubProvider()
    generation, pipelines, api = _make_runtime(project, provider)
    configs = generation.configs
    configs.save_harness_capabilities('codex', ['agent'])
    _, revision = configs.harness_for_verification('codex', 'agent')
    configs.mark_harness_verified('codex', 'agent', revision, 'a' * 64)
    codex = configs.harness_sources()[0]
    original, replacement = (api, codex) if initial_source == 'api' else (codex, api)
    item, spec = _make_text_node(project, original, 'Write the next scene.')
    source_edit = send(store, pid, 'generationSpec.update', session=session,
        versions=[ver('generation_spec', spec)], spec=spec.model_copy(update={'modelConfigId': UUID(replacement['id'])}))
    assert source_edit.status == 'applied'
    if operation == 'history.redo':
        selected, = store.snapshot(pid).generationSpecs
        user_undo = send(store, pid, 'history.undo', session=session, versions=[ver('generation_spec', selected)],
                         targetCommandId=source_edit.commandId)
        assert user_undo.status == 'applied'
    before, = store.snapshot(pid).generationSpecs

    async def environment(runtime, *, model_id=None):
        return dict(harnessModelId='fixture-text', inputModalities=['text'], verificationFingerprint='a' * 64)

    harness_calls = []

    async def generate(config, prompt, **kwargs):
        harness_calls.append(prompt)
        return GeneratedArtifact('md', b'The next scene opens on the platform.')

    monkeypatch.setattr(harness_generation, 'generation_environment', environment)
    monkeypatch.setattr(harness_generation, 'generate', generate)
    tools = AgentTools(store, generation, configs)
    try:
        replay = await tools.execute(pid, uuid4(), session, 'replay', 'execute_command', {
            'type': operation, 'expectedVersions': [ver('generation_spec', before)],
            'payload': {'targetCommandId': source_edit.commandId},
        }, [], None, 'codex')
        assert replay['status'] == 'rejected'
        assert replay['issues'][0]['code'] == 'harness_text_selection_changed'
        assert store.snapshot(pid).generationSpecs == (before,)
        assert not store.snapshot(pid).jobs

        submit = await tools.execute(pid, uuid4(), session, 'submit', 'execute_command', {
            'type': 'generation.submit', 'expectedVersions': [ver('generation_spec', before), ver('canvas_item', item)],
            'payload': {'specId': before.id, 'expectedSpecRevision': before.revision, 'originItemId': item.id},
        }, [], None, 'codex')
        assert submit['status'] == 'accepted'
        job = await generation.wait_for_job(pid, UUID(submit['jobIds'][0]))
        assert job.status == 'succeeded' and job.adopted
        assert job.inputSnapshot.model.modelConfigId == before.modelConfigId
        uses_api = str(before.modelConfigId) == api['id']
        assert len(provider.calls) == int(uses_api)
        assert len(harness_calls) == int(not uses_api)
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
@pytest.mark.parametrize('runtime', ['codex', 'claude'])
async def test_pipeline_can_retry_after_terminal_harness_failure(project, monkeypatch, tmp_path, runtime):
    import json
    import sys

    from opendirector.agent import harness_generation

    store, pid, session = project
    generation, pipelines, _ = _make_runtime(project, StubProvider())
    configs = generation.configs
    configs.save_harness_capabilities(runtime, ['agent'])
    _, revision = configs.harness_for_verification(runtime, 'agent')
    configs.mark_harness_verified(runtime, 'agent', revision, 'a' * 64)
    source, = configs.harness_sources()
    node, _ = _make_text_node(project, source, 'Write the last line')

    async def environment(runtime, *, model_id=None):
        return dict(harnessModelId=model_id or 'model-a', inputModalities=['text'], verificationFingerprint='a' * 64)

    failure = ({'type': 'turn.failed', 'error': {'message': 'Request rejected'}}
               if runtime == 'codex' else {'type': 'result', 'subtype': 'error_during_execution', 'is_error': True})
    text = 'The station lights went out.'
    success = ([{'type': 'item.completed', 'item': {'type': 'agent_message', 'text': text}}, {'type': 'turn.completed'}]
               if runtime == 'codex' else [{'type': 'result', 'subtype': 'success', 'result': text}])
    trace = tmp_path / 'submissions'
    cli = tmp_path / 'cli.py'
    cli.write_text(f"""import sys
import time
from pathlib import Path

if '--help' in sys.argv:
    sys.exit(0)
assert 'Write the last line' in sys.stdin.read()
model = sys.argv[sys.argv.index('--model') + 1]
with Path({str(trace)!r}).open('a') as stream:
    stream.write(model + '\\n')
if model == 'model-a':
    print({json.dumps(failure)!r}, flush=True)
    time.sleep(10)
else:
    for line in {[json.dumps(event) for event in success]!r}:
        print(line, flush=True)
""")
    monkeypatch.setattr(harness_generation, 'generation_environment', environment)
    monkeypatch.setattr(harness_generation, 'HARNESS_TURN_TIMEOUT_SECONDS', 2)
    monkeypatch.setattr(harness_generation.prompt_rewrite, 'cli_args', lambda _: [sys.executable, str(cli)])
    start = parse_command(dict(type='pipeline.start', projectId=pid, commandId=uuid4(),
        payload=dict(scope=dict(kind='selection', itemIds=[node.id]), harnessModelId='model-a')))
    try:
        await generation.execute(start, session=session, active_harness=runtime)
        previous = await _wait_pipeline(pipelines, pid, start.commandId)
        assert previous['status'] == 'failed'
        original, = store.snapshot(pid).jobs
        assert original.errorDetails.category == 'provider'
        assert original.errorDetails.providerCode == 'harness_request_failed'
        assert original.errorDetails.providerStatus == 'failed'
        assert trace.read_text().splitlines() == ['model-a']

        retry = parse_command(dict(type='pipeline.retry', projectId=pid, commandId=uuid4(),
                                   payload=dict(executionId=start.commandId, harnessModelId='model-b')))
        await generation.execute(retry, session=session, active_harness=runtime)
        finished = await _wait_pipeline(pipelines, pid, start.commandId)
        first, second = store.snapshot(pid).jobs
        assert first == original and second.id != original.id
        assert finished['status'] == 'succeeded' and finished['steps'][0]['jobId'] == str(second.id)
        assert second.adopted
        assert trace.read_text().splitlines() == ['model-a', 'model-b']
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
@pytest.mark.parametrize(('failure', 'runtime'), [
    ('save', 'codex'), ('save', 'claude'),
    ('unknown', 'codex'), ('unknown', 'claude'),
])
async def test_pipeline_retry_respects_existing_harness_job_recovery(project, monkeypatch, tmp_path, failure, runtime):
    import sys
    from opendirector.agent import harness_generation
    from opendirector.integrations.providers import GeneratedArtifact

    store, pid, session = project
    provider = StubProvider()
    generation, pipelines, _ = _make_runtime(project, provider)
    trace_path = tmp_path / 'submissions'
    configs = generation.configs
    configs.save_harness_capabilities(runtime, ['agent'])
    _, revision = configs.harness_for_verification(runtime, 'agent')
    configs.mark_harness_verified(runtime, 'agent', revision, 'a' * 64)
    config, = configs.harness_sources()

    async def environment(runtime, *, model_id=None):
        return dict(harnessModelId=model_id or 'model-a', inputModalities=['text'], verificationFingerprint='a' * 64)

    async def generate(config, prompt, **kwargs):
        provider.calls.append(config['harnessModelId'])
        return GeneratedArtifact('md', b'Complete result')

    monkeypatch.setattr(harness_generation, 'generation_environment', environment)
    if failure == 'unknown':
        cli = tmp_path / 'cli.py'
        cli.write_text(f"""import sys
from pathlib import Path

if '--help' in sys.argv:
    sys.exit(0)
assert 'One provider request' in sys.stdin.read()
with Path({str(trace_path)!r}).open('a') as trace:
    trace.write('submitted\\n')
sys.exit(1)
""")
        monkeypatch.setattr(harness_generation.prompt_rewrite, 'cli_args', lambda _: [sys.executable, str(cli)])
    else:
        monkeypatch.setattr(harness_generation, 'generate', generate)
    node, _ = _make_text_node(project, config, 'One provider request')

    def fail_registration(*args, **kwargs):
        raise OSError('Local result registration interrupted')

    try:
        with monkeypatch.context() as pause:
            if failure == 'save':
                pause.setattr(generation, '_register_output', fail_registration)
            start = parse_command(dict(type='pipeline.start', projectId=pid, commandId=uuid4(),
                payload={'scope': {'kind': 'selection', 'itemIds': [node.id]}}))
            await generation.execute(start, session=session, active_harness=runtime)
            previous = await _wait_pipeline(pipelines, pid, start.commandId)
        assert previous['status'] == 'failed'
        original, = store.snapshot(pid).jobs

        retry = parse_command(dict(type='pipeline.retry', projectId=pid, commandId=uuid4(),
                                   payload=dict(executionId=start.commandId, harnessModelId='model-b')))
        if failure == 'unknown':
            assert original.recovery == 'review' and not original.resumeAllowed
            assert original.errorDetails.category == 'submission_unknown'
            snapshot = store.snapshot(pid)
            spec, = snapshot.generationSpecs
            item = next(item for item in snapshot.canvasItems if item.id == node.id)
            for extra in ({}, {'previousJobId': original.id}):
                submit = parse_command(dict(type='generation.submit', projectId=pid, commandId=uuid4(),
                    expectedVersions=[ver('canvas_item', item), ver('generation_spec', spec)],
                    payload=dict(specId=spec.id, originItemId=item.id, expectedSpecRevision=spec.revision, **extra)))
                blocked = await generation.execute(submit, session=session, active_harness=runtime)
                assert blocked.status == 'rejected' and blocked.issues[0].code == 'generation_submission_unknown'
                assert blocked.issues[0].objectId == original.id
            with pytest.raises(ProjectError) as error:
                await generation.execute(retry, session=session, active_harness=runtime)
            assert error.value.code == 'pipeline_submission_unknown'
            assert await pipelines.status(pid, start.commandId) == previous
            assert store.snapshot(pid).jobs == (original,)
        else:
            assert original.recovery == 'local' and original.resumeAllowed
            receipt = await generation.execute(retry, session=session, active_harness=runtime)
            assert receipt == await generation.execute(retry, session=session, active_harness=runtime)
            recovered = await _wait_pipeline(pipelines, pid, start.commandId)
            job, = store.snapshot(pid).jobs
            assert recovered['status'] == 'succeeded' and recovered['steps'][0]['jobId'] == str(original.id)
            assert job.id == original.id and job.adopted and job.inputSnapshot == original.inputSnapshot
        calls = trace_path.read_text().splitlines() if failure == 'unknown' else provider.calls
        assert len(calls) == 1
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
@pytest.mark.parametrize('linked', [False, True])
async def test_api_manual_submission_is_allowed_after_an_unknown_result(project, linked):
    from opendirector.integrations.generation_errors import transport_failure

    class TimeoutProvider(StubProvider):
        async def generate(self, config, task, submitted):
            self.calls.append(task['prompt'])
            if len(self.calls) == 1:
                raise transport_failure('submit', timeout=True, kind='ReadTimeout')
            return 'md', b'Completed on the new attempt.'

    store, pid, session = project
    provider = TimeoutProvider()
    generation, pipelines, config = _make_runtime(project, provider)
    item, spec = _make_text_node(project, config, 'Keep this API prompt')

    def submit(previous_job_id=None):
        state = store.snapshot(pid)
        node = next(row for row in state.canvasItems if row.id == item.id)
        current = next(row for row in state.generationSpecs if row.id == spec.id)
        return parse_command(dict(type='generation.submit', projectId=pid, commandId=uuid4(),
            expectedVersions=[ver('canvas_item', node), ver('generation_spec', current)],
            payload=dict(specId=current.id, expectedSpecRevision=current.revision, originItemId=node.id,
                         previousJobId=previous_job_id)))

    try:
        original_submit = submit()
        first = await generation.execute(original_submit, session=session)
        original = await generation.wait_for_job(pid, first.jobIds[0])
        assert original.errorDetails.category == 'submission_unknown' and original.recovery == 'review'

        recover = parse_command(dict(type='job.recover', projectId=pid, commandId=uuid4(),
            expectedVersions=[ver('job', original)], payload=dict(jobId=original.id)))
        await generation.execute(recover, session=session)
        assert await generation.execute(original_submit, session=session) == first
        assert provider.calls == ['Keep this API prompt']

        receipt = await generation.execute(submit(original.id if linked else None), session=session)
        assert receipt.status == 'accepted', receipt.issues
        result = await generation.wait_for_job(pid, receipt.jobIds[0])
        assert result.status == 'succeeded' and result.adopted and result.id != original.id
        assert result.previousJobId == (original.id if linked else None)
        assert generation.get_job(pid, original.id).recovery == 'review'
        assert provider.calls == ['Keep this API prompt', 'Keep this API prompt']
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
@pytest.mark.parametrize('switch_to_harness', [False, True], ids=['api-to-api', 'api-to-harness'])
async def test_pending_api_step_uses_edit_unless_it_switches_to_harness(project, monkeypatch, switch_to_harness):
    from unittest.mock import AsyncMock

    from opendirector.agent import harness_generation

    store, pid, session = project
    gate = asyncio.Event()
    provider = StubProvider(gate=gate, barrier_prompts=['first'])
    generation, pipelines, api = _make_runtime(project, provider)
    configs = generation.configs
    alternative = configs.save('agent', 'http://127.0.0.1:12346/v1', 'alternate-api', '',
                               connection_type='self_hosted', protocol='openai', auth_mode='none')
    observe_harness = AsyncMock(return_value={'harnessModelId': 'fixture', 'inputModalities': ['text'],
                                              'verificationFingerprint': 'a' * 64})
    generate_with_harness = AsyncMock(side_effect=AssertionError('Unexpected Harness request.'))
    monkeypatch.setattr(harness_generation, 'generation_environment', observe_harness)
    monkeypatch.setattr(harness_generation, 'generate', generate_with_harness)
    if switch_to_harness:
        configs.save_harness_capabilities('codex', ['agent'])
        _, revision = configs.harness_for_verification('codex', 'agent')
        configs.mark_harness_verified('codex', 'agent', revision, 'a' * 64)
        alternative = configs.harness_sources()[0]
    first, _ = _make_text_node(project, api, 'first')
    second, spec = _make_text_node(project, api, 'second')
    _link(project, first, second, spec)
    start = parse_command(dict(type='pipeline.start', projectId=pid, commandId=uuid4(),
                              payload=dict(scope=dict(kind='from_node', itemId=first.id))))
    try:
        await generation.execute(start, session=session, active_harness='codex')
        await asyncio.wait_for(provider.barrier_ready.wait(), 5)
        state = store.snapshot(pid)
        saved = next(row for row in state.generationSpecs if row.id == spec.id)
        assert send(store, pid, 'generationSpec.update', session=session, versions=[ver('generation_spec', saved)],
                    spec=saved.model_copy(update={'modelConfigId': UUID(alternative['id'])})).status == 'applied'
        gate.set()
        final = await _wait_pipeline(pipelines, pid, start.commandId)
        if switch_to_harness:
            assert final['status'] == 'failed' and final['steps'][1]['issue']['code'] == 'revision_conflict'
            assert provider.calls == ['first'] and len(store.snapshot(pid).jobs) == 1
        else:
            assert final['status'] == 'succeeded', final['steps']
            assert provider.calls == ['first', 'second']
            completed = generation.get_job(pid, final['steps'][1]['jobId'])
            assert completed.inputSnapshot.model.modelConfigId == UUID(alternative['id']) and completed.asset
        observe_harness.assert_not_awaited()
        generate_with_harness.assert_not_awaited()
    finally:
        gate.set()
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
@pytest.mark.parametrize('change', ['none', 'selected_model', 'verify_again', 'switch_source'])
async def test_pending_generation_keeps_its_original_source(project, monkeypatch, change):
    from opendirector.agent import harness_generation
    from opendirector.integrations.providers import GeneratedArtifact

    store, pid, session = project
    gate = asyncio.Event()
    provider = StubProvider(gate=gate, barrier_prompts=['first'])
    generation, pipelines, api = _make_runtime(project, provider)
    configs = generation.configs

    def verify():
        configs.save_harness_capabilities('codex', ['agent'])
        _, revision = configs.harness_for_verification('codex', 'agent')
        configs.mark_harness_verified('codex', 'agent', revision, 'a' * 64)

    verify()
    first, _ = _make_text_node(project, api, 'first')
    second, spec = _make_text_node(project, configs.harness_sources()[0], 'second')
    _link(project, first, second, spec)
    sent = []

    async def environment(runtime, *, model_id=None):
        if change == 'selected_model':
            assert model_id == 'pinned' and gate.is_set()
        return dict(harnessModelId=model_id or 'same', inputModalities=['text'], verificationFingerprint='a' * 64)

    async def generate(source, prompt, *, before_dispatch, **kwargs):
        await before_dispatch()
        sent.append((source['id'], source['harnessModelId']))
        return GeneratedArtifact('md', b'Final')

    monkeypatch.setattr(harness_generation, 'generation_environment', environment)
    monkeypatch.setattr(harness_generation, 'generate', generate)
    start = parse_command(dict(type='pipeline.start', projectId=pid, commandId=uuid4(),
                               payload=dict(scope=dict(kind='from_node', itemId=first.id),
                                            **({'harnessModelId': 'pinned'} if change == 'selected_model' else {}))))
    try:
        await generation.execute(start, session=session, active_harness='codex')
        await asyncio.wait_for(provider.barrier_ready.wait(), 5)
        if change == 'verify_again':
            configs.save_harness_capabilities('codex', [])
            verify()
        elif change == 'switch_source':
            saved = next(s for s in store.snapshot(pid).generationSpecs if s.id == spec.id)
            assert send(store, pid, 'generationSpec.update', session=session, versions=[ver('generation_spec', saved)],
                        spec=saved.model_copy(update={'modelConfigId': UUID(api['id'])})).status == 'applied'
        gate.set()
        status = await _wait_pipeline(pipelines, pid, start.commandId)
        assert provider.calls == ['first']
        if change not in {'none', 'selected_model'}:
            assert status['status'] == 'failed' and not sent
            retry = parse_command(dict(type='pipeline.retry', projectId=pid, commandId=uuid4(),
                                       payload=dict(executionId=start.commandId)))
            if change == 'switch_source':
                with pytest.raises(ProjectError) as error:
                    await generation.execute(retry, session=session, active_harness='codex')
                assert error.value.code == 'pipeline_source_changed'
                assert await pipelines.status(pid, start.commandId) == status
                assert provider.calls == ['first'] and not sent
                fresh = parse_command(dict(type='pipeline.start', projectId=pid, commandId=uuid4(),
                    payload=dict(scope=dict(kind='selection', itemIds=[second.id]))))
                await generation.execute(fresh, session=session, active_harness='codex')
                status = await _wait_pipeline(pipelines, pid, fresh.commandId)
            else:
                await generation.execute(retry, session=session, active_harness='codex')
                status = await _wait_pipeline(pipelines, pid, start.commandId)
        assert status['status'] == 'succeeded'
        model = 'pinned' if change == 'selected_model' else 'same'
        assert sent == ([] if change == 'switch_source' else [(str(spec.modelConfigId), model)])
        assert provider.calls == (['first', 'second'] if change == 'switch_source' else ['first'])
    finally:
        gate.set()
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
async def test_pending_assistant_selection_defers_harness_pipeline_admission(project):
    store, pid, session = project
    provider = StubProvider()
    generation, pipelines, api = _make_runtime(project, provider)
    api_node, _ = _make_text_node(project, api, 'API step')
    configs = generation.configs
    configs.save_harness_capabilities('codex', ['agent'])
    _, revision = configs.harness_for_verification('codex', 'agent')
    configs.mark_harness_verified('codex', 'agent', revision, 'a' * 64)
    harness_node, _ = _make_text_node(project, configs.harness_sources()[0], 'Harness step')

    def start(*nodes):
        return parse_command(dict(type='pipeline.start', projectId=pid, commandId=uuid4(),
                                  payload=dict(scope=dict(kind='selection', itemIds=[node.id for node in nodes]))))

    try:
        with pytest.raises(ProjectError) as error:
            await generation.execute(start(api_node, harness_node), session=session, active_harness='pending')
        assert error.value.code == 'harness_selection_pending'
        assert not provider.calls and not store.snapshot(pid).jobs
        assert await pipelines.history(pid) == []

        api_run = await generation.execute(start(api_node), session=session, active_harness='pending')
        assert (await _wait_pipeline(pipelines, pid, api_run.pipelineExecutionId))['status'] == 'succeeded'
        assert provider.calls == ['API step']
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
async def test_retry_keeps_the_harness_bound_to_a_pending_step(project, monkeypatch):
    from opendirector.agent import harness_generation

    store, pid, session = project
    gate = asyncio.Event()
    provider = StubProvider(gate=gate)
    generation, pipelines, api = _make_runtime(project, provider)
    configs = generation.configs
    configs.save_harness_capabilities('codex', ['agent'])
    _, revision = configs.harness_for_verification('codex', 'agent')
    configs.mark_harness_verified('codex', 'agent', revision, 'a' * 64)
    codex, = configs.harness_sources(runtime='codex')
    first, _ = _make_text_node(project, api, 'Write the setup')
    second, second_spec = _make_text_node(project, codex, 'Write the ending')
    _link(project, first, second, second_spec)
    sent = []

    async def environment(runtime, *, model_id=None):
        assert runtime == 'codex'
        return dict(harnessModelId=model_id or 'default-model', inputModalities=['text'],
                    verificationFingerprint='a' * 64)

    async def generate(config, prompt, *, before_dispatch, **kwargs):
        await before_dispatch()
        sent.append(config['harnessModelId'])
        return GeneratedArtifact('md', b'A letter changes hands.')

    monkeypatch.setattr(harness_generation, 'generation_environment', environment)
    monkeypatch.setattr(harness_generation, 'generate', generate)

    def command(kind, **payload):
        return parse_command(dict(type=kind, commandId=uuid4(), projectId=pid, payload=payload))

    try:
        start = await generation.execute(command('pipeline.start',
            scope=dict(kind='from_node', itemId=first.id), harnessModelId='first-model'),
            session=session, active_harness='codex')
        execution_id = start.pipelineExecutionId
        async with asyncio.timeout(5):
            while not provider.calls:
                await asyncio.sleep(.01)
        await generation.execute(command('pipeline.pause', executionId=execution_id), session=session)
        gate.set()
        paused = await _wait_pipeline(pipelines, pid, execution_id)
        assert paused['status'] == 'paused' and not sent
        await generation.execute(command('pipeline.retry', executionId=execution_id), session=session,
                                 active_harness='default')
        completed = await _wait_pipeline(pipelines, pid, execution_id)
        assert completed['status'] == 'succeeded', completed
        assert provider.calls == ['Write the setup']
        assert sent == ['first-model']
        assert len(store.snapshot(pid).jobs) == 2
    finally:
        gate.set()
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
@pytest.mark.parametrize(('assistant_model', 'retry_model'), [('selected-b', 'selected-b'), (None, 'cli-default')])
async def test_pipeline_retry_uses_current_assistant_model(project, monkeypatch, assistant_model, retry_model):
    from opendirector.agent import harness_generation
    from opendirector.agent.tools import AgentTools
    from opendirector.integrations.providers import GeneratedArtifact

    store, pid, session = project
    generation, pipelines, _ = _make_runtime(project, StubProvider())
    configs = generation.configs
    configs.save_harness_capabilities('codex', ['agent'])
    _, revision = configs.harness_for_verification('codex', 'agent')
    configs.mark_harness_verified('codex', 'agent', revision, 'a' * 64)
    node, _ = _make_text_node(project, configs.harness_sources()[0], 'Retry a short screenplay')
    sent = []

    async def environment(runtime, *, model_id=None):
        assert runtime == 'codex'
        return dict(harnessModelId=model_id or 'cli-default', inputModalities=['text'],
                    verificationFingerprint='a' * 64)

    async def generate(config, prompt, *, before_dispatch, **kwargs):
        await before_dispatch()
        sent.append(config['harnessModelId'])
        if len(sent) == 1:
            raise harness_generation._generation_error('harness_text_invalid', terminal=True)
        return GeneratedArtifact('md', b'Completed screenplay')

    monkeypatch.setattr(harness_generation, 'generation_environment', environment)
    monkeypatch.setattr(harness_generation, 'generate', generate)
    tools = AgentTools(store, generation, configs)

    async def execute(command, model):
        return await tools.execute(pid, uuid4(), session, 'run', 'execute_command', command, [], None, 'codex',
                                   runtime_model=model)

    try:
        first = await execute({'type': 'pipeline.start', 'payload': {
            'scope': {'kind': 'selection', 'itemIds': [str(node.id)]},
        }}, 'selected-a')
        execution_id = first['pipelineExecutionId']
        failed = await _wait_pipeline(pipelines, pid, execution_id)
        assert failed['status'] == 'failed'
        assert sent == ['selected-a']
        failed_job_id = UUID(failed['steps'][0]['jobId'])
        pending_retry = parse_command(dict(type='pipeline.retry', projectId=pid, commandId=uuid4(),
                                           payload=dict(executionId=execution_id)))
        with pytest.raises(ProjectError) as error:
            await generation.execute(pending_retry, session=session, active_harness='pending')
        assert error.value.code == 'harness_selection_pending'
        assert await pipelines.status(pid, execution_id) == failed

        await execute({'type': 'pipeline.retry', 'payload': {
            'executionId': execution_id, 'harnessModelId': 'selected-a',
        }}, assistant_model)
        retried = await _wait_pipeline(pipelines, pid, execution_id)
        assert retried['status'] == 'succeeded'
        assert sent == ['selected-a', retry_model]
        failed_job = generation.get_job(pid, failed_job_id)
        retry_job = generation.get_job(pid, UUID(retried['steps'][0]['jobId']))
        assert failed_job.status == 'failed' and failed_job.inputSnapshot.model.harnessModelId == 'selected-a'
        assert retry_job.adopted and retry_job.inputSnapshot.model.harnessModelId == retry_model
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
async def test_assistant_follow_default_resolves_at_generation_submission(project, monkeypatch):
    from opendirector.agent import harness_generation, runtime
    from opendirector.agent.context import RunContext
    from opendirector.integrations.providers import GeneratedArtifact

    store, pid, session = project
    generation, pipelines, _ = _make_runtime(project, StubProvider())
    configs = generation.configs
    configs.save_harness_capabilities('codex', ['agent'])
    _, revision = configs.harness_for_verification('codex', 'agent')
    configs.mark_harness_verified('codex', 'agent', revision, 'a' * 64)
    node, _ = _make_text_node(project, configs.harness_sources()[0], 'Write a short closing scene')
    agents = runtime.AgentRuntimes(store, generation, configs)
    launches = []
    selection = 'default-a'
    executions = []

    async def resolve_model(runtime_id, model):
        assert runtime_id == 'codex' and model is None
        return selection

    async def environment(runtime_id, *, model_id=None):
        assert runtime_id == 'codex'
        return dict(harnessModelId=model_id or selection, inputModalities=['text'],
                    verificationFingerprint='a' * 64)

    async def generate(config, prompt, *, before_dispatch, **kwargs):
        await before_dispatch()
        launches.append(config['harnessModelId'])
        return GeneratedArtifact('md', b'A quiet closing scene')

    async def stream(run, gateway):
        nonlocal selection
        assert run.runtime_model == 'default-a'
        selection = 'default-b'
        result = await gateway.call('start', 'execute_command', {
            'type': 'pipeline.start',
            'payload': {'scope': {'kind': 'selection', 'itemIds': [str(node.id)]}},
        })
        assert not result.error, result.value
        executions.append(result.value['pipelineExecutionId'])
        yield {'type': 'delta', 'text': 'Submitted'}

    monkeypatch.setattr(runtime, 'resolve_runtime_model', resolve_model)
    monkeypatch.setattr(harness_generation, 'generation_environment', environment)
    monkeypatch.setattr(harness_generation, 'generate', generate)
    monkeypatch.setattr(agents.adapter, 'stream', stream)
    run = RunContext(runtime='codex', project_id=pid, turn_id=uuid4(), session=session,
                     directory=store.local.root, config=None, messages=[], selected_skills=[])
    try:
        assert [event['type'] async for event in agents.stream(run)] == ['model', 'delta']
        result = await _wait_pipeline(pipelines, pid, executions[0])
        assert result['status'] == 'succeeded'
        job = generation.get_job(pid, UUID(result['steps'][0]['jobId']))
        assert launches == ['default-b']
        assert job.inputSnapshot.model.harnessModelId == 'default-b'
        assert not job.inputSnapshot.model.harnessModelExplicit
        assert job.harnessExecutionModelId is None
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
async def test_pipeline_cache_respects_selected_harness_model(project, monkeypatch):
    from opendirector.agent import harness_generation
    from opendirector.integrations.providers import GeneratedArtifact

    store, pid, session = project
    generation, pipelines, _ = _make_runtime(project, StubProvider())
    configs = generation.configs
    configs.save_harness_capabilities('codex', ['agent'])
    _, revision = configs.harness_for_verification('codex', 'agent')
    configs.mark_harness_verified('codex', 'agent', revision, 'a' * 64)
    node, _ = _make_text_node(project, configs.harness_sources()[0], 'Selected model screenplay')
    sent = []

    async def environment(runtime, *, model_id=None):
        assert runtime == 'codex' and model_id in {'first', 'second', None}
        return dict(harnessModelId=model_id or 'cli-default', inputModalities=['text'],
                    verificationFingerprint='a' * 64)

    async def generate(config, prompt, *, before_dispatch, **kwargs):
        await before_dispatch()
        sent.append(config['harnessModelId'])
        return GeneratedArtifact('md', b'Completed screenplay')

    monkeypatch.setattr(harness_generation, 'generation_environment', environment)
    monkeypatch.setattr(harness_generation, 'generate', generate)
    try:
        for model in ('first', 'second', 'second', None, None):
            command = parse_command(dict(type='pipeline.start', projectId=pid, commandId=uuid4(),
                payload=dict(scope=dict(kind='selection', itemIds=[node.id]), harnessModelId=model)))
            receipt = await generation.execute(command, session=session, active_harness='codex')
            status = await _wait_pipeline(pipelines, pid, receipt.pipelineExecutionId)
            assert status['status'] == 'succeeded', (model, status['issue'], [step['issue'] for step in status['steps']], sent)
        assert sent == ['first', 'second', 'cli-default']
        assert status['steps'][0]['status'] == 'cached'
    finally:
        await pipelines.close()
        await generation.close()


@pytest.mark.anyio
@pytest.mark.parametrize('entry,runtime,failure', [
    ('agent', 'claude', None), ('agent', 'codex', None),
    ('canvas', 'claude', None), ('canvas', 'codex', None),
    ('canvas', 'codex', 'harness_authentication'), ('canvas', 'codex', 'harness_timeout'),
    ('canvas', 'codex', 'harness_settings_changed'), ('canvas', 'codex', 'reference_invalid'),
])
async def test_pipeline_uses_the_initiating_harness(project, monkeypatch, entry, runtime, failure):
    import httpx
    from fastapi import FastAPI
    from opendirector_api.creation import creation_routes
    from opendirector.agent import harness_generation
    from opendirector.agent.tools import AgentTools
    from opendirector.integrations.providers import GeneratedArtifact

    store, pid, session = project
    generation, pipelines, _ = _make_runtime(project, StubProvider())
    configs = generation.configs
    configs.save_harness_capabilities('codex', ['agent'])
    _, revision = configs.harness_for_verification('codex', 'agent')
    configs.mark_harness_verified('codex', 'agent', revision, 'a' * 64)
    group = uuid4()
    assert send(store, pid, 'canvas.show', session=session, item={
        'id': str(group), 'projectId': str(pid), 'kind': 'group', 'title': 'Group'}).status == 'applied'
    item, spec = _make_text_node(project, configs.harness_sources()[0], 'A letter', parent_id=group)
    if failure == 'reference_invalid':
        from opendirector.application.creation.creation_canvas import asset_ref
        from opendirector.domain.rule_facts import TEXT_REFERENCE_BYTES
        from test_creation_canvas_service import text_material

        _, asset = text_material(project, text='x' * (TEXT_REFERENCE_BYTES + 1))
        assert send(store, pid, 'reference.add', session=session,
            versions=[ver('canvas_item', item), ver('generation_spec', spec)],
            reference=dict(id=uuid4(), projectId=pid, binding='pinned', source=asset_ref(asset),
                           targetSpecId=spec.id)).status == 'applied'
    sent = []
    fingerprint = 'a' * 64

    async def environment(name):
        return {'harnessModelId': 'fixture', 'inputModalities': ['text'], 'verificationFingerprint': fingerprint}

    async def generate(source, prompt, *, before_dispatch, **kwargs):
        nonlocal fingerprint
        if failure == 'harness_settings_changed':
            fingerprint = 'b' * 64
        await before_dispatch()
        sent.append(prompt)
        if failure:
            raise harness_generation._generation_error(failure, terminal=failure != 'harness_timeout')
        return GeneratedArtifact('md', b'Dear friend')

    monkeypatch.setattr(harness_generation, 'generation_environment', environment)
    monkeypatch.setattr(harness_generation, 'generate', generate)
    tools = AgentTools(store, generation, configs)
    app = FastAPI()
    app.include_router(creation_routes(store, generation))

    async def run(active, execution_id=None):
        command = ({'type': 'pipeline.retry', 'payload': {'executionId': execution_id}} if execution_id else
                   {'type': 'pipeline.start', 'payload': {'scope': {'kind': 'group', 'groupId': str(group)},
                                                         'cachePolicy': 'force_all'}})
        if entry == 'agent':
            receipt = await tools.execute(pid, uuid4(), session, 'run', 'execute_command', command, [], None, active)
        else:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
                response = await client.post(f'/api/creation/projects/{pid}/commands',
                    headers={'X-OpenDirector-Session': session, 'X-OpenDirector-Harness': active},
                    json={**command, 'commandId': str(uuid4()), 'projectId': str(pid)})
                receipt = response.raise_for_status().json()
        status = await _wait_pipeline(pipelines, pid, receipt['pipelineExecutionId'])
        if entry == 'canvas' and status['status'] == 'failed':
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
                english, chinese = {
                    None: ('The selected model', '所选模型'),
                    'reference_invalid': ('Text references must be', '文本参考文件'),
                    'harness_authentication': ('Sign in to', 'Harness 登录已失效'),
                    'harness_settings_changed': ('The Harness settings', 'Harness 环境已变化'),
                    'harness_timeout': ('The Harness request timed out', '生成请求的提交结果不明'),
                }[failure]
                for language, expected in (('en-US', english), ('zh-CN', chinese)):
                    for query in ({'type': 'pipeline.execution.get', 'objectId': str(status['executionId'])},
                                  {'type': 'pipeline.executions.list'}):
                        response = await client.post(f'/api/creation/projects/{pid}/queries',
                            headers={'Accept-Language': language},
                            json={**query, 'queryId': str(uuid4()), 'projectId': str(pid)})
                        result = response.raise_for_status().json()
                        execution = result['executions'][0] if 'executions' in result else result
                        assert execution['issue']['message'].startswith(expected)
                        assert execution['steps'][0]['issue'] == execution['issue']
        return status

    try:
        status = await run(runtime)
        if failure:
            assert status['status'] == 'failed' and status['issue']['code'] == failure
            assert sent == (['A letter'] if failure in {'harness_authentication', 'harness_timeout'} else [])
            return
        if runtime == 'claude':
            assert status['status'] == 'failed' and not sent and not store.snapshot(pid).jobs
            status = await run('claude', str(status['executionId']))
            assert status['status'] == 'failed' and not sent and not store.snapshot(pid).jobs
            status = await run('codex', str(status['executionId']))
        assert status['status'] == 'succeeded' and sent == ['A letter']
    finally:
        await pipelines.close()
        await generation.close()
