import asyncio
import json
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import pytest

from generation_helpers import policy, review
from opendirector.agent.tools import AgentTools
from opendirector.application.creation.creation_generation import CreationGeneration
from opendirector.application.creation.creation_spend import review_status
from opendirector.application.media_tools.creation_tool_assets import CreationToolAssets
from opendirector.application.media_tools.tool_tasks import ToolTasks
from opendirector.domain.creation.spend import SpendQuote, price_line, spend_decision, spend_summary
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.model_configs import ModelConfigs
from test_creation_generation_service import anyio_backend
from test_tool_tasks import (
    CHAT, H3, configure, configure_structure_reference, edit_server, mask_part, mask_part_raw, output_frames, png,
    mp4, project, sound_mp4, structure_reference_server, upload, video_frame, video_server,
)
from test_video_blockout import BODIES, configure_blockout, services

pytestmark = [pytest.mark.cpu, pytest.mark.ready]


@pytest.mark.anyio
@pytest.mark.parametrize('rate,cap,expected,with_audio', [
    ('5.99', '30.95', '30.95033', True),
    ('5.99', '30.95033', '30.95033', True),
    ('0.02', '0.10', '0.10334', False),
])
async def test_poster_output_seconds_fit_the_approved_cap(project, tmp_path, rate, cap, expected, with_audio):
    store, pid, session = project
    expected = Decimal(expected)
    needs_approval = Decimal(cap) < expected
    configs = configure(store, H3)
    configs.set_price(configs.list()[0]['id'], dict(unit='output_second', rate=rate, currency='USD'))
    source = upload(store, pid, session, 'poster.png', png((64, 36)))
    value = dict(id=str(uuid4()), tool='dynamic-poster', sourceAssetIds=[source], parameters={})
    calls = []
    clip = sound_mp4(124 / 24) if with_audio else mp4(124 / 24)
    service = ToolTasks(store.local, configs, CreationToolAssets(store), projects=store,
                        transport=httpx.MockTransport(video_server(calls, clip=clip)), poll_interval=0)
    runner = CreationGeneration(store, configs)
    runner.tool_tasks = service
    try:
        await runner.execute(policy(store, UUID(pid), cap=cap), session=session)
        estimate = service.quote(pid, value, session)
        task = await service.submit(pid, value, session)
        if needs_approval:
            assert task['status'] == 'awaiting_confirmation'
            saved = store.snapshot(pid)
            assert not calls and not service.list(pid) and not saved.spendCalls
            pending, = review_status(saved)['pending']
            assert pending['reason'] == 'over_cap' and pending['suggestedCap'] == expected
            await runner.execute(review(UUID(pid), pending['request'], project_record=saved.project,
                                        newCap=pending['suggestedCap']), session=session)
        else:
            assert task['status'] == 'queued'
        await asyncio.gather(*list(service.jobs.values()))
        result = service.get(pid, value['id'])
        assert result['status'] == 'succeeded'
        playback_ms = result['outputs'][0]['durationMs']
        if with_audio:
            assert playback_ms > 5167
        else:
            assert playback_ms == 5167
        assert calls.count(('POST', '/v1/videos')) == 1
        saved = CreationProjects(LocalProjects(tmp_path)).snapshot(UUID(pid))
        request, = saved.spendRequests
        assert request.status == 'accepted'
        assert (request.decisionId is not None) == needs_approval
        call, = saved.spendCalls
        assert call.line.quantity == call.usage == Decimal('5.167') and call.usageSource == 'media'
        assert estimate['amount'] == call.calculated == expected
        summary = spend_summary(saved)
        assert summary['settled'] == summary['policy'].cap == expected
        assert summary['available'] == summary['held'] == 0
    finally:
        await service.close()
        await runner.close()


@pytest.mark.anyio
async def test_structure_reference_reserves_only_the_translation_it_sends(project, tmp_path):
    store, pid, session = project
    configs = configure_structure_reference(store)
    configs.save(*CHAT, '', connection_type='self_hosted', protocol='openai', auth_mode='none', capability_auto_check=False)
    for model in configs.list():
        rate = '0.40' if model['kind'] == 'agent' else '0'
        configs.set_price(model['id'], dict(unit='request', rate=rate, currency='USD'))
    source = upload(store, pid, session, 'clip.mp4', sound_mp4(1))
    posts, prompts, depths = [], [], []
    video = structure_reference_server(prompts, depths, tmp_path)

    def handle(request):
        posts.append(request.url.path)
        if request.url.path == '/v1/chat/completions':
            assert json.loads(request.content)['messages'][-1]['content'] == '白色帆船 /no_think'
            return httpx.Response(200, json={'choices': [{'message': {'content': 'white sailboat'}}]})
        return video(request)

    service = ToolTasks(store.local, configs, CreationToolAssets(store), projects=store,
                        transport=httpx.MockTransport(handle), poll_interval=0)
    runner = CreationGeneration(store, configs)
    runner.tool_tasks = service
    turn, task_id = uuid4(), str(uuid4())
    try:
        await runner.execute(policy(store, UUID(pid), threshold='0.30', currency='USD'), session=session)
        for prompt in ('person', '人物', ''):
            estimate = service.quote(pid, dict(id=str(uuid4()), tool='video-structure-reference',
                sourceAssetIds=[source], parameters=dict(prompt=prompt)), session)
            assert estimate['amount'] == 0
            assert all(line.operation != 'text.chat' for line in estimate['quote'].lines)
        result = await AgentTools(store, runner, configs).execute(UUID(pid), turn, session, 'reference',
            'video_structure_reference', dict(taskId=task_id, sourceAssetId=source, resolution='480P',
            subjects='白色帆船，白色帆船', output='subject-depth'), [], None)
        assert result['status'] == 'awaiting_confirmation'
        assert not posts and not service.list(pid) and not store.snapshot(pid).spendCalls
        pending = store.snapshot(pid).spendRequests[-1]
        assert pending.quote.total('USD') == Decimal('0.40')
        steps = ['text.chat', 'video.matting', 'video.motion_capture']
        assert [line.operation for line in pending.quote.lines] == steps
        await runner.execute(review(UUID(pid), pending), session=session)
        await asyncio.gather(*list(service.jobs.values()))
        task = service.get(pid, task_id)
        assert task['status'] == 'succeeded', task['error']
        assert posts == ['/v1/chat/completions', '/v1/videos/segmentations', '/v1/videos/depth']
        assert prompts == ['white sailboat'] and depths[0]['frames'] == 24
        frames, stream = output_frames(store, pid, task, tmp_path)
        assert len(frames) == 24 and stream['codec_name'] == 'h264'
        saved = CreationProjects(LocalProjects(tmp_path)).snapshot(UUID(pid))
        assert [c.line.operation for c in saved.spendCalls] == steps
        assert all(c.state == 'completed' for c in saved.spendCalls)
        assert [c.calculated for c in saved.spendCalls if c.line.operation == 'text.chat'] == [Decimal('0.40')]
        assert review_status(saved, turn)['turn']['settled'] == Decimal('0.40')
    finally:
        await service.close()
        await runner.close()


def fasth3_editor(store):
    configs = ModelConfigs(store.local.repository)
    model = configs.save('video', 'http://gpu:8010/v1', 'FastH3-Omni', '', connection_type='self_hosted',
                         protocol='vllm_omni', video_adapter='fasth3', auth_mode='none', capability_auto_check=False)
    return configs, model['id']


@pytest.mark.anyio
async def test_fasth3_prices_both_passes_of_each_piece_and_cancels_before_dispatch(project):
    store, pid, session = project
    configs, editor = fasth3_editor(store)
    source = upload(store, pid, session, 'long.mp4', sound_mp4(20))
    value = dict(id=str(uuid4()), tool='video-subtitle-erasure', sourceAssetIds=[source], parameters={})
    posts = []
    service = ToolTasks(store.local, configs, CreationToolAssets(store), projects=store,
                        transport=httpx.MockTransport(edit_server(posts)), poll_interval=0)
    runner = CreationGeneration(store, configs)
    runner.tool_tasks = service
    try:
        await runner.execute(policy(store, UUID(pid), cap='3', currency='USD'), session=session)
        assert service.quote(pid, value, session)['amount'] is None
        configs.set_price(editor, dict(unit='input_second', rate='0', currency='USD'))
        assert service.quote(pid, value, session)['amount'] == 0
        configs.set_price(editor, dict(unit='input_second', rate='0.10', currency='USD'))
        quote = service.quote(pid, value, session)
        duration_ms = CreationToolAssets.record(store.snapshot(pid).assets[0])['durationMs']
        assert [line.quantity for line in quote['quote'].lines] == [Decimal(duration_ms) / 2000] * 4
        assert quote['amount'] == Decimal(duration_ms) / 1000 * Decimal('0.10') * 2
        assert (await service.submit(pid, value, session))['status'] == 'awaiting_confirmation'
        pending = store.snapshot(pid).spendRequests[-1]
        await runner.execute(review(UUID(pid), pending, decision='cancel'), session=session)
        assert store.snapshot(pid).spendRequests[-1].status == 'cancelled'
        assert not posts and not service.list(pid) and not store.snapshot(pid).spendCalls
    finally:
        await service.close()
        await runner.close()


@pytest.mark.anyio
@pytest.mark.parametrize('tool,passes', [
    ('video-edit', 2), ('video-subtitle-erasure', 2), ('video-partial-reshoot', 1),
])
async def test_fasth3_charges_each_redraw_before_publishing_one_result(project, tmp_path, tool, passes):
    store, pid, session = project
    configs, editor = fasth3_editor(store)
    configs.set_price(editor, dict(unit='request', rate='0.40', currency='USD'))
    source = upload(store, pid, session, 'clip.mp4', sound_mp4(5))
    value = dict(id=str(uuid4()), tool=tool, sourceAssetIds=[source], parameters={})
    if tool == 'video-edit':
        value.update(boxes=[dict(x=32, y=0, width=32, height=36)], parameters=dict(prompt='Replace with a tree'))
    elif tool == 'video-partial-reshoot':
        value['parameters'] = dict(prompt='Rain', startMs=2000, endMs=3000)
    posts = []
    service = ToolTasks(store.local, configs, CreationToolAssets(store), projects=store,
                        transport=httpx.MockTransport(edit_server(posts)), poll_interval=0)
    runner = CreationGeneration(store, configs)
    runner.tool_tasks = service
    try:
        await runner.execute(policy(store, UUID(pid), threshold='0.60', currency='USD'), session=session)
        estimate = service.quote(pid, value, session)
        assert estimate['amount'] == Decimal('0.40') * passes
        task = await service.submit(pid, value, session)
        if passes == 2:
            assert task['status'] == 'awaiting_confirmation'
            assert not posts and not service.list(pid) and not store.snapshot(pid).spendCalls
            pending = store.snapshot(pid).spendRequests[-1]
            assert pending.quote.lines == estimate['quote'].lines
            await runner.execute(review(UUID(pid), pending), session=session)
        await asyncio.gather(*list(service.jobs.values()))
        task = service.get(pid, value['id'])
        assert task['status'] == 'succeeded', task['error']
        assert len(task['outputs']) == 1 and abs(task['outputs'][0]['durationMs'] - 5000) < 300
        assert video_frame(store, pid, task, tmp_path).size == (64, 36)
        assert len(posts) == passes
        checked = task['videoExecution']['requests'][0]
        for body in posts:
            assert mask_part(body, 'extra_params')['task'] == checked['task'] == 'ref2va'
            assert mask_part(body, 'num_frames') == checked['num_frames']
            assert mask_part_raw(body, 'input_references').startswith(b'\x89PNG')
        assert (await service.submit(pid, value, session))['id'] == value['id']
        saved = CreationProjects(LocalProjects(tmp_path)).snapshot(UUID(pid))
        assert len(posts) == len({call.id for call in saved.spendCalls}) == passes
        assert [call['spendCallId'] for call in task['modelCalls']] == [str(call.id) for call in saved.spendCalls]
        assert tuple(call.line for call in saved.spendCalls) == estimate['quote'].lines
        assert all(call.state == 'completed' and call.calculated == Decimal('0.40') for call in saved.spendCalls)
        assert review_status(saved)['settled'] == estimate['amount']
    finally:
        await service.close()
        await runner.close()


@pytest.mark.anyio
@pytest.mark.parametrize('rate,mode', [
    ('0.40', 'cap'), ('0', 'cap'), ('0.40', 'change'), ('0.40', 'cancel'),
    ('0.40', 'no_people'), (None, 'unknown'), ('0.40', 'agent'),
])
async def test_dynamic_body_calls_keep_unknown_coverage_until_the_tool_finishes(project, rate, mode):
    store, pid, session = project
    configs = configure_blockout(store)
    for model in configs.list():
        value = rate if model['modelId'] == BODIES[2] else '0'
        configs.set_price(model['id'], None if value is None else dict(unit='request', rate=value, currency='USD'))
    body = next(model for model in configs.list() if model['modelId'] == BODIES[2])
    source = upload(store, pid, session, 'source.mp4', sound_mp4(1, size='96x64'))
    value = dict(id=str(uuid4()), tool='video-blockout', sourceAssetIds=[source], parameters={})
    posts, body_requests = [], []
    second, release = asyncio.Event(), asyncio.Event()
    fixture = services(posts, people=mode != 'no_people')
    async def handle(request):
        if request.url.path.endswith('/bodies'):
            body_requests.append(request)
            if len(body_requests) == 2 and mode in {'change', 'cancel'}:
                second.set()
                await release.wait()
        return fixture(request)
    service = ToolTasks(store.local, configs, CreationToolAssets(store), projects=store,
                        transport=httpx.MockTransport(handle), poll_interval=0.01)
    runner = CreationGeneration(store, configs)
    runner.tool_tasks = service
    turn = uuid4()
    try:
        await runner.execute(policy(store, UUID(pid), **({'cap': '1'} if mode == 'cap' else {'threshold': '0.01'})), session=session)
        quoted = await asyncio.to_thread(service.quote, pid, value, session)
        assert quoted['amount'] == (Decimal(0) if rate == '0' else None)
        line = next(line for line in quoted['quote'].lines if line.operation == 'video.body_capture')
        assert line.quantity is None
        if rate is not None:
            assert line.price.rate == Decimal(rate)
        pending = (await AgentTools(store, runner, configs).execute(UUID(pid), turn, session, 'blockout',
            'video_blockout', dict(taskId=value['id'], sourceAssetId=source), [], None)
            if mode == 'agent' else await service.submit(pid, value, session))
        request = store.snapshot(pid).spendRequests[-1]
        assert request.agentRunId == (turn if mode == 'agent' else None)
        assert request.agentCallId == ('blockout' if mode == 'agent' else None)
        if rate != '0':
            assert pending['status'] == 'awaiting_confirmation'
            assert not posts and not body_requests and not service.list(pid)
            request = store.snapshot(pid).spendRequests[-1]
            if mode == 'cap':
                with pytest.raises(ProjectError) as error:
                    await runner.execute(review(UUID(pid), request, acceptUnknown=True), session=session)
                assert error.value.code == 'spend_unknown'
                assert not posts and not body_requests and not service.list(pid)
                return
            await runner.execute(review(UUID(pid), request, acceptUnknown=True), session=session)
        if mode in {'change', 'cancel'}:
            await asyncio.wait_for(second.wait(), 10)
            snapshot = store.snapshot(pid)
            assert any(call.state == 'completed' and call.calculated == Decimal('0.40') for call in snapshot.spendCalls)
            assert any(call.state == 'reserved' and call.line.amount is None for call in snapshot.spendCalls)
            if mode == 'change':
                configs.set_price(body['id'], dict(unit='request', rate='9', currency='USD'))
                await runner.execute(policy(store, UUID(pid), cap='100'), session=session)
                other = price_line({**body, 'price': dict(unit='request', rate='1', currency='USD')}, 'image', {})
                quote = SpendQuote(count=1, inputFingerprint='0' * 64, lines=[other])
                assert spend_decision(spend_summary(store.snapshot(pid)), quote) == 'prior_unknown'
            else:
                await service.cancel(pid, value['id'], session)
            release.set()
        await asyncio.gather(*list(service.jobs.values()))
        task = service.get(pid, value['id'])
        assert task['status'] == ('cancelled' if mode == 'cancel' else 'succeeded'), task['error']
        calls = [c for c in store.snapshot(pid).spendCalls if c.line.operation == 'video.body_capture']
        expected = 0 if mode == 'no_people' else 2
        assert len(body_requests) == expected
        assert sum(c.state != 'released' for c in calls) == expected
        assert all(c.state != 'reserved' for c in calls)
        assert calls[-1].state == 'released'
        if rate is not None:
            assert all(c.line.price.rate == Decimal(rate) for c in calls)
            assert sum(c.calculated or Decimal(0) for c in calls) == Decimal(rate) * (1 if mode == 'cancel' else expected)
        if mode not in {'cancel', 'unknown'}:
            assert review_status(store.snapshot(pid))['unknown'] == 0
        else:
            assert review_status(store.snapshot(pid))['unknown'] > 0
        count = len(posts)
        if mode == 'agent':
            snapshot = store.snapshot(pid)
            assert not snapshot.jobs
            assert review_status(snapshot, turn)['turn']['settled'] == Decimal('0.80')
            assert review_status(snapshot, uuid4())['turn']['callCount'] == 0
        assert (await service.submit(pid, value, session))['id'] == value['id']
        assert len(posts) == count
        assert store.snapshot(pid).spendRequests[-1].agentRunId == request.agentRunId
    finally:
        release.set()
        await service.close()
        await runner.close()
