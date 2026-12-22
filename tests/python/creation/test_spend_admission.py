import asyncio
import base64
import json
import shutil
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
from PIL import Image

from generation_helpers import cancel, command, policy, review
from opendirector.application.creation.creation_generation import CreationGeneration
from opendirector.application.creation.creation_spend import observe, review_status
from opendirector.domain.creation.commands import parse_command
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.execution_scheduler import ExecutionScheduler
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.integrations.providers import GenerationProviders
from test_creation_canvas_service import project, send, ver
from test_creation_generation_service import anyio_backend
from test_creation_parameters import done, png

pytestmark = pytest.mark.cpu


def test_speech_quote_uses_prepared_inputs_without_querying_voice_service(project, monkeypatch):
    store, pid, session = project
    configs = ModelConfigs(store.local.repository)
    model = configs.save('audio', 'http://fixture.invalid/v1', 'tts-1', '', auth_mode='none', protocol='openai')
    configs.set_price(model['id'], dict(rate='0.01', unit='input_character', currency='USD'))
    runner = CreationGeneration(store, configs)
    request = command(project, model, prompt='Hello', parameters={'voice': 'alloy'})
    def unexpected(*args, **kwargs):
        pytest.fail('A price preview must not query a remote voice registry')
    monkeypatch.setattr(runner.voices, 'validate_selection', unexpected)
    quote = runner.quote(pid, request.payload.specId, origin=request.payload.originItemId)
    assert quote.total('USD') == Decimal('0.05')
    assert not store.snapshot(pid).jobs


def test_late_submission_observation_preserves_concurrent_provider_charge(project, monkeypatch):
    store, pid, session = project
    configs = ModelConfigs(store.local.repository)
    model = configs.save('image', 'http://fixture.invalid/v1', 'image', '', protocol='openai', auth_mode='none')
    configs.set_price(model['id'], dict(rate='0.40', unit='request', currency='USD'))
    runner = CreationGeneration(store, configs)
    assert runner.prepare(command(project, model), session=session).status == 'accepted'
    call_id = store.snapshot(pid).spendCalls[0].id
    commit, raced = store.commit, False
    def concurrent(command, *args, **kwargs):
        nonlocal raced
        if command.type == 'spend.observe' and not raced:
            raced = True
            observe(store, pid, call_id, 'completed', unit='request', usage='1', evidence='provider', reported='0.35')
        return commit(command, *args, **kwargs)
    monkeypatch.setattr(store, 'commit', concurrent)
    observe(store, pid, call_id, 'submitted')
    saved = store.snapshot(pid).spendCalls[0]
    assert raced and saved.state == 'completed'
    assert saved.reported == Decimal('0.35')
    assert saved.calculated == Decimal('0.40')


@pytest.mark.anyio
@pytest.mark.parametrize('cancel_queued', [False, True])
async def test_restart_retains_queued_budget_until_execution_or_cancellation(project, cancel_queued):
    store, pid, session = project
    configs = ModelConfigs(store.local.repository)
    store.execution = ExecutionScheduler(store.state_dir, cloud=2)
    model = configs.save('image', 'http://fixture.invalid/v1', 'fixture', 'fixture-key', connection_type='api', protocol='openai')
    configs.set_price(model['id'], dict(rate='0.40', unit='request', currency='USD'))
    runner = CreationGeneration(store, configs)
    entered, hold = asyncio.Event(), asyncio.Event()
    calls = []
    async def provider(request):
        calls.append(request.url.path)
        if len(calls) == 2:
            entered.set()
        await hold.wait()
        return httpx.Response(200, json={'data': [dict(b64_json=base64.b64encode(png((1024,1024))).decode())]})
    runner.provider = GenerationProviders(runner.store, transport=httpx.MockTransport(provider))
    restarted = None
    try:
        await runner.execute(policy(store, pid, cap='1.20'), session=session)
        draft = command(project, model, parameters=dict(size='1024x1024'))
        batch = draft.model_copy(update={'payload': draft.payload.model_copy(update={'batchCount': 3, 'batchId': uuid4()})})
        receipt = await runner.execute(batch, session=session)
        assert receipt.status == 'accepted', receipt.issues
        async with asyncio.timeout(10):
            await entered.wait()
        queued = next(j for j in store.snapshot(pid).jobs if j.phase == 'queued')
        await runner.close()
        reopened = CreationProjects(LocalProjects(store.local.repository))
        snapshot = reopened.snapshot(pid)
        assert [c.state for c in snapshot.spendCalls].count('reserved') == 1
        assert review_status(snapshot)['held'] == Decimal('1.20')
        assert review_status(snapshot)['available'] == 0
        restarted = CreationGeneration(reopened, configs)
        restarted.provider = GenerationProviders(restarted.store, transport=httpx.MockTransport(provider))
        if cancel_queued:
            await cancel(restarted, pid, str(queued.id), session)
            await restarted.recover(str(pid), str(queued.id), explicit=True)
        hold.set()
        await restarted.start()
        await done(restarted)
        final = reopened.snapshot(pid)
        status = review_status(final)
        assert len(calls) == (2 if cancel_queued else 3)
        assert len(final.jobs) == len(final.spendCalls) == 3
        assert status['held'] == Decimal('0.80')
        assert status['settled'] == (0 if cancel_queued else Decimal('0.40'))
        assert status['available'] == (Decimal('0.40') if cancel_queued else 0)
        call = next(c for c in final.spendCalls if c.ownerId == queued.id)
        assert call.state == ('released' if cancel_queued else 'completed')
        if not cancel_queued:
            extra = command((reopened, pid, session), model)
            assert (await restarted.execute(extra, session=session)).status == 'awaiting_confirmation'
            assert len(calls) == 3
    finally:
        hold.set()
        await runner.close()
        if restarted:
            await restarted.close()


@pytest.mark.anyio
@pytest.mark.parametrize('connection_type', ['api', 'self_hosted'])
async def test_threshold_equality_unknown_cancellation_and_price_changes(project, connection_type):
    store, pid, session = project
    configs = ModelConfigs(store.local.repository)
    model = configs.save('image', 'https://example.invalid/v1', 'fixture', 'key', protocol='openai',
                         connection_type=connection_type)
    runner = CreationGeneration(store, configs)
    async def no_dispatch(*args, **kwargs):
        pass
    runner.recover = no_dispatch
    try:
        await runner.execute(policy(store, pid, threshold='0.40'), session=session)
        draft = command(project, model)
        assert (await runner.execute(draft, session=session)).status == 'awaiting_confirmation'
        request = store.snapshot(pid).spendRequests[-1]
        assert (await runner.execute(review(pid, request), session=session)).status == 'rejected'
        assert (await runner.execute(review(pid, request, decision='cancel'), session=session)).status == 'applied'
        with pytest.raises(ProjectError) as repeated_review:
            await runner.execute(review(pid, request), session=session)
        assert repeated_review.value.code == 'spend_reviewed'
        assert not store.snapshot(pid).jobs and not store.snapshot(pid).spendCalls
        fresh = draft.model_copy(update={'commandId': uuid4()})
        await runner.execute(fresh, session=session)
        unknown = store.snapshot(pid).spendRequests[-1]
        await runner.execute(policy(store, pid, cap='1'), session=session)
        assert (await runner.execute(review(pid, unknown, acceptUnknown=True), session=session)).status == 'rejected'
        configs.set_price(model['id'], dict(unit='request', currency='USD', rate='0.40'))
        stale = await runner.execute(review(pid, unknown), session=session)
        assert stale.issues[0].code == 'spend_quote_changed'
        await runner.execute(policy(store, pid, threshold='0.40'), session=session)
        assert (await runner.execute(draft.model_copy(update={'commandId': uuid4()}), session=session)).status == 'accepted'
    finally:
        await runner.close()


@pytest.mark.anyio
@pytest.mark.parametrize('connection_type', ['api', 'self_hosted'])
@pytest.mark.parametrize('free', [False, True])
async def test_unknown_approval_and_explicit_free_save_the_original_price(project, connection_type, free):
    store, pid, session = project
    configs = ModelConfigs(store.local.repository)
    model = configs.save('image', 'http://fixture.invalid/v1', 'fixture', 'key', connection_type=connection_type,
                         protocol='openai')
    if free:
        configs.set_price(model['id'], dict(rate='0', unit='request', currency='USD'))
    runner = CreationGeneration(store, configs)
    calls = []
    async def provider(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={'data': [dict(b64_json=base64.b64encode(png((1024,1024))).decode())]})
    runner.provider = GenerationProviders(runner.store, transport=httpx.MockTransport(provider))
    try:
        await runner.execute(policy(store, pid, **({'cap': '0'} if free else {'threshold': '1'})), session=session)
        draft = command(project, model, parameters=dict(size='1024x1024'))
        accepted = await runner.execute(draft, session=session)
        if not free:
            assert accepted.status == 'awaiting_confirmation'
            assert not calls and not store.snapshot(pid).jobs and not store.snapshot(pid).spendCalls
            pending = store.snapshot(pid).spendRequests[-1]
            approval = review(pid, pending, acceptUnknown=True)
            accepted = await runner.execute(approval, session=session)
            assert (await runner.execute(approval, session=session)).jobIds == accepted.jobIds
        assert accepted.status == 'accepted'
        await done(runner)
        before = store.snapshot(pid)
        assert len(calls) == len(before.jobs) == len(before.spendCalls) == 1
        assert calls == ['/v1/images/generations']
        call = before.spendCalls[0]
        assert call.state == 'completed'
        assert call.line.source == ('connection' if free else 'unknown')
        assert call.line.amount == call.calculated == (Decimal(0) if free else None)
        configs.set_price(model['id'], dict(rate='0.75', unit='request', currency='USD'))
        reopened = CreationProjects(LocalProjects(store.local.repository)).snapshot(pid)
        assert reopened.spendCalls == before.spendCalls
        assert (await runner.execute(draft, session=session)).commandId == draft.commandId
        assert len(calls) == 1
    finally:
        await runner.close()


@pytest.mark.anyio
async def test_shared_connection_cannot_carry_a_free_image_rate_to_another_service(project):
    store, pid, session = project
    configs = ModelConfigs(store.local.repository)
    chat = dict(kind='agent', modelIds=['chat'])
    image = dict(kind='image', protocol='openai', modelIds=['fixture'])
    original = 'https://first.invalid/v1'
    saved = configs.save_connection(original, 'key', [chat, image])
    model = next(item for item in saved['saved'] if item['kind'] == 'image')
    configs.set_price(model['id'], dict(rate='0', unit='request', currency='USD'))
    configs.save_connection(original, 'rotated', [chat], provider_id=saved['providerId'])
    assert configs.resolve(model['id'], 'image')['price']['rate'] == '0'

    # Editing only the chat entry also changes the image model's service.
    configs.save_connection('https://second.invalid/v1', 'other', [chat], provider_id=saved['providerId'])
    runner = CreationGeneration(store, ModelConfigs(store.local.repository))
    calls = []

    def provider(request):
        calls.append(str(request.url))
        return httpx.Response(200, json={'data': [dict(b64_json=base64.b64encode(png((1024, 1024))).decode())]})

    runner.provider = GenerationProviders(runner.store, transport=httpx.MockTransport(provider))
    try:
        await runner.execute(policy(store, pid, threshold='1'), session=session)
        draft = command(project, model, parameters=dict(size='1024x1024'))
        assert (await runner.execute(draft, session=session)).status == 'awaiting_confirmation'
        pending = store.snapshot(pid)
        assert not pending.jobs and not pending.spendCalls and not calls
        request = pending.spendRequests[-1]
        assert request.quote.total('USD') is None
        approval = review(pid, request, acceptUnknown=True)
        accepted = await runner.execute(approval, session=session)
        assert accepted.status == 'accepted'
        await done(runner)
        assert (await runner.execute(approval, session=session)).jobIds == accepted.jobIds
        assert calls == ['https://second.invalid/v1/images/generations']
        call, = store.snapshot(pid).spendCalls
        assert call.state == 'completed' and call.line.price is None and call.calculated is None
    finally:
        await runner.close()


@pytest.mark.anyio
async def test_changed_review_inputs_require_a_new_quote_but_still_allow_cancellation(project):
    store, pid, session = project
    configs = ModelConfigs(store.local.repository)
    model = configs.save('image', 'http://fixture.invalid/v1', 'fixture', '', connection_type='self_hosted', auth_mode='none')
    configs.set_price(model['id'], dict(rate='0.40', unit='request', currency='USD'))
    runner = CreationGeneration(store, configs)
    try:
        await runner.execute(policy(store, pid, cap='0'), session=session)
        first, second = command(project, model), command(project, model)
        for draft in (first, second):
            assert (await runner.execute(draft, session=session)).status == 'awaiting_confirmation'
        before = store.snapshot(pid)
        item = next(i for i in before.canvasItems if i.id == first.payload.originItemId)
        missing = before.model_copy(update={'canvasItems': tuple(i for i in before.canvasItems if i.id != item.id)})
        assert [p['reason'] for p in review_status(missing)['pending']] == ['stale_inputs', 'over_cap']
        edit = send(store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', item)],
                    itemId=item.id, title='Revised shot')
        assert edit.status == 'applied'
        entries = review_status(store.snapshot(pid))['pending']
        assert [p['reason'] for p in entries] == ['stale_inputs', 'over_cap']
        assert entries[0]['suggestedCap'] is None and entries[1]['suggestedCap'] == Decimal('0.40')
        await runner.execute(policy(store, pid, currency='CNY', cap='0'), session=session)
        assert [p['reason'] for p in review_status(store.snapshot(pid))['pending']] == ['stale', 'stale']
        await runner.execute(policy(store, pid, currency='USD', cap='0'), session=session)
        request = entries[0]['request']
        cancel = parse_command(dict(type='spend.review', commandId=uuid4(), projectId=pid,
            expectedVersions=[ver('spend_request', request)],
            payload=dict(requestId=request.id, fingerprint=entries[0]['fingerprint'], decision='cancel')))
        assert (await runner.execute(cancel, session=session)).status == 'applied'
        final = store.snapshot(pid)
        assert [r.status for r in final.spendRequests] == ['cancelled', 'pending']
        assert not final.jobs and not final.spendCalls
    finally:
        await runner.close()


@pytest.mark.anyio
async def test_confirmed_batch_recovers_only_missing_dispatches_and_publishes_their_costs(project, monkeypatch):
    store, pid, session = project
    configs = ModelConfigs(store.local.repository)
    model = configs.save('image', 'http://fixture.invalid/v1', 'fixture', '', connection_type='self_hosted', auth_mode='none')
    configs.set_price(model['id'], dict(rate='0.40', unit='request', currency='USD'))
    runner = CreationGeneration(store, configs)
    await runner.execute(policy(store, pid, threshold='1', cap='1.20'), session=session)
    draft = command(project, model, prompt='Three boats', parameters=dict(size='1024x1024'))
    batch = parse_command({**draft.model_dump(), 'payload': {**draft.payload.model_dump(), 'batchCount': 3, 'batchId': uuid4()}})
    pending = runner.prepare(batch, session=session)
    assert pending.status == 'awaiting_confirmation' and not store.snapshot(pid).jobs
    approval = review(pid, store.snapshot(pid).spendRequests[0])
    receipt = runner.prepare(batch, review=approval, session=session)
    assert receipt.status == 'accepted' and len(receipt.jobIds) == 3
    interrupted = receipt.jobIds[0]
    runner._record_dispatch_failure(str(pid), str(interrupted))
    await runner.close()

    reopened = CreationProjects(LocalProjects(store.local.repository))
    recovered = CreationGeneration(reopened, configs)
    calls, published = [], []
    def provider(request):
        calls.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={'data': [dict(b64_json=base64.b64encode(png((1024, 1024))).decode())]})
    recovered.provider = GenerationProviders(recovered.store, transport=httpx.MockTransport(provider))
    register = recovered.assets.register
    def capture(*args, **kwargs):
        saved = register(*args, **kwargs)
        snapshot = reopened.snapshot(pid)
        owner = kwargs['provenance'].jobId
        published.append(next(c for c in snapshot.spendCalls if c.ownerId == owner))
        return saved
    monkeypatch.setattr(recovered.assets, 'register', capture)
    try:
        assert await recovered.execute(approval, session=session) == receipt
        await done(recovered)
        assert len(calls) == 2
        assert (await recovered.execute(batch, session=session)) == pending
        await recovered.start()
        await done(recovered)
        assert len(calls) == 2
        assert review_status(reopened.snapshot(pid))['held'] == Decimal('0.40')
        await recovered.recover(str(pid), str(interrupted), explicit=True)
        await done(recovered)
        assert await recovered.execute(approval, session=session) == receipt
        await done(recovered)
        final = reopened.snapshot(pid)
        assert len(calls) == len(published) == len(final.results) == len(final.spendCalls) == 3
        for method, path, payload in calls:
            assert (method, path, payload['prompt'], payload['size'], payload.get('n', 1)) == (
                'POST', '/v1/images/generations', 'Three boats', '1024x1024', 1)
        assert {r.jobId for r in final.results} == {c.ownerId for c in published} == set(receipt.jobIds)
        assert all(c.state == 'completed' and c.calculated == Decimal('0.40') for c in published)
        assert review_status(final)['settled'] == Decimal('1.20') and review_status(final)['held'] == 0
        for result in final.results:
            with recovered.assets.open_media(pid, result.asset.assetId)[0] as stream, Image.open(stream) as image:
                image.load()
                assert image.size == (1024, 1024)
    finally:
        await recovered.close()


@pytest.mark.anyio
async def test_atomic_batch_approval_race_replay_and_cap_raise(project, tmp_path):
    store, pid, session = project
    configs = ModelConfigs(store.local.repository)
    model = configs.save('image', 'http://fixture.invalid/v1', 'fixture', '', connection_type='self_hosted', auth_mode='none')
    configs.set_price(model['id'], dict(rate='0.40', unit='request', currency='USD'))
    runner = CreationGeneration(store, configs)
    calls = []
    gate = asyncio.Event()
    async def provider(request):
        calls.append(request.url.path)
        await gate.wait()
        return httpx.Response(200, json={'data': [dict(b64_json=base64.b64encode(png((1024,1024))).decode())]})
    runner.provider = GenerationProviders(runner.store, transport=httpx.MockTransport(provider))
    try:
        await runner.execute(policy(store, pid, cap='2', threshold='1'), session=session)
        for _ in range(2):
            draft = command(project, model, parameters=dict(size='1024x1024'))
            batch = draft.model_copy(update={'payload': draft.payload.model_copy(update={'batchCount': 3, 'batchId': uuid4()})})
            waiting = await runner.execute(batch, session=session)
            assert waiting.status == 'awaiting_confirmation' and not waiting.jobIds
        snap = store.snapshot(pid)
        assert not snap.jobs and not snap.spendCalls and not calls
        member = batch.model_copy(update={'commandId': uuid4(), 'payload': batch.payload.model_copy(update={'batchCount': None, 'batchId': batch.payload.batchId})})
        assert (await runner.execute(member, session=session)).status == 'rejected'
        assert not calls and not store.snapshot(pid).jobs
        first, second = [review(pid, request) for request in snap.spendRequests]
        answers = await asyncio.gather(*(runner.execute(r, session=session) for r in (first, second)))
        assert sorted(r.status for r in answers) == ['accepted', 'rejected'], [r.issues for r in answers]
        winner = next(r for r in answers if r.status == 'accepted')
        repeated = await runner.execute(first if first.commandId == winner.commandId else second, session=session)
        assert repeated.jobIds == winner.jobIds and len(set(repeated.jobIds)) == 3
        status = review_status(store.snapshot(pid))
        assert status['held'] == Decimal('1.20') and status['available'] == Decimal('0.80')
        assert len(status['pending']) == 1 and status['pending'][0]['shortfall'] == Decimal('0.40')
        assert status['pending'][0]['suggestedCap'] == Decimal('2.40')
        assert 'settledBatch' not in status
        request = status['pending'][0]['request']
        too_low = await runner.execute(review(pid, request, project_record=store.snapshot(pid).project, newCap='2.1'), session=session)
        assert too_low.status == 'rejected' and store.snapshot(pid).project.spendPolicy.cap == 2
        raised = review(pid, request, project_record=store.snapshot(pid).project, newCap=status['pending'][0]['suggestedCap'])
        accepted = await runner.execute(raised, session=session)
        assert accepted.status == 'accepted' and len(accepted.jobIds) == 3
        assert (await runner.execute(raised, session=session)).jobIds == accepted.jobIds
        assert (await runner.execute(batch, session=session)) == waiting
        gate.set()
        await done(runner)
        reopened = CreationProjects(LocalProjects(store.local.repository)).snapshot(pid)
        assert len(calls) == len(reopened.jobs) == len(reopened.spendCalls) == 6
        assert reopened.project.spendPolicy.cap == Decimal('2.4')
        assert review_status(reopened)['held'] == 0
        assert review_status(reopened)['settled'] == Decimal('2.40')
        assert 'settledBatch' not in review_status(reopened)
        item = reopened.canvasItems[0]
        changed = send(store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', item)],
                       itemId=item.id, title='Archive check')
        assert changed.status == 'applied'
        item = next(i for i in store.snapshot(pid).canvasItems if i.id == item.id)
        assert send(store, pid, 'history.undo', session=session, versions=[ver('canvas_item', item)],
                    targetCommandId=changed.commandId).status == 'applied'
        assert store.snapshot(pid).spendCalls == reopened.spendCalls
        archive = CreationProjects(LocalProjects(tmp_path / 'restored'))
        original_dir = runner.directory(pid)
        archive.root.mkdir(parents=True, exist_ok=True)
        shutil.copytree(original_dir, archive.root / original_dir.name)
        assert archive.snapshot(pid).spendCalls == reopened.spendCalls
        shutil.copytree(original_dir, archive.root / (original_dir.name + ' copy'))
        assert not archive.list_projects()['projects']
    finally:
        gate.set()
        await runner.close()
