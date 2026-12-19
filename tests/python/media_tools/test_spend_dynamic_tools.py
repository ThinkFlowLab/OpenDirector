import asyncio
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
from test_creation_generation_service import anyio_backend
from test_tool_tasks import project, sound_mp4, upload
from test_video_blockout import BODIES, configure_blockout, services

pytestmark = [pytest.mark.cpu, pytest.mark.ready]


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
