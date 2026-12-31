import json
from uuid import UUID, uuid4, uuid5

import pytest

import test_agent_job_lineage as h
from opendirector.agent.conversations import ConversationIndex
from opendirector.agent.decisions import DecisionStore, UpdatePlanInput, step_operation_id
from opendirector.application.creation.creation_generation import CreationGeneration
from opendirector.domain.creation.commands import command_fingerprint, parse_command
from opendirector.infrastructure.creation_projects import CreationProjects

pytestmark = [pytest.mark.cpu, pytest.mark.anyio]


@pytest.fixture
def anyio_backend():
    return 'asyncio'


def files(root):
    return {p.relative_to(root): (p.stat().st_mtime_ns, p.read_bytes())
            for p in root.rglob('*') if p.is_file()}


def observe(project, turn, monkeypatch, status=200, client=None):
    store, pid, _ = project
    client = client or h.lineage_client(store)
    url = h.jobs_url(pid, turn).removesuffix('jobs') + 'evidence'
    before = files(store.local.repository)

    def forbidden(*args, **kwargs):
        pytest.fail('Evidence query entered a recovery or write path')

    with monkeypatch.context() as guard:
        for cls, names in (
            (CreationProjects, ('_recover_project', '_published_manifest', 'commit', '_rebuild_history_index')),
            (DecisionStore, ('public_state', '_write_raw', '_reconcile_tasks')),
            (ConversationIndex, ('_recover_publication', '_migrate_v1', '_migrate_v2')),
            (CreationGeneration, ('recover', '_launch', 'start', '_produce')),
        ):
            for name in names:
                guard.setattr(cls, name, forbidden)
        first = client.get(url)
        assert first.status_code == status, first.text
        second = client.get(url)
        assert (second.status_code, second.json()) == (status, first.json())
    assert files(store.local.repository) == before
    if status == 200:
        assert first.headers['cache-control'] == 'no-store'
    return first.json()


async def test_interrupted_publication_does_not_roll_forward(tmp_path, monkeypatch):
    project = h.make_project_case(tmp_path)
    store, pid, _ = project
    runner, tools, config = h.stack(project, h.Provider())
    turn = uuid4()

    client = h.lineage_client(store)

    def crash(stage):
        if stage == 'journaled':
            raise RuntimeError('paused publication')

    with pytest.raises(RuntimeError, match='paused publication'):
        await h.submit(tools, project, config, turn, 'one', before=lambda: monkeypatch.setattr(store, '_checkpoint', crash))
    await runner.close()
    assert store._journal(pid).exists()
    observe(project, turn, monkeypatch, 409, client)
    assert store._journal(pid).exists()


@pytest.mark.parametrize('planned', [True, False])
async def test_committed_text_after_lost_agent_receipt(tmp_path, monkeypatch, planned):
    project = h.make_project_case(tmp_path)
    store, pid, session = project
    provider = h.Provider()
    runner, tools, _ = h.stack(project, provider)
    turn, cid = uuid4(), uuid5(pid, 'assistant')
    d = tools.decisions
    d.begin_task(pid, cid, turn, mode='auto', runtime='codex', referenced_asset_ids=[])
    op = uuid4()
    if planned:
        plan = d.save_plan(pid, turn, UpdatePlanInput(summary='Write', steps=['Write']))['task']
        op = step_operation_id(plan, plan['plan']['steps'][0])

    def lose(*args):
        raise OSError('lost receipt')

    monkeypatch.setattr(d, 'record_accepted_receipt', lose)
    with pytest.raises(OSError, match='lost receipt'):
        await tools.execute(pid, turn, session, 'cli:' + str(op), 'execute_command', {
            'type': 'asset.writeText', 'payload': {'name': 'private.md', 'text': 'private content'},
        }, [], None, 'codex')
    await runner.close()
    path = store._find(None, pid)[0]
    if planned:
        assert d._read_raw(path)['tasks'][str(turn)]['pendingWrites']
    result = observe(project, turn, monkeypatch)
    row, = result['operations']
    assert row['receiptStatus'] == 'applied' and row['commandId'] == str(op)
    assert row['sources'] == (['asset', 'plan'] if planned else ['asset'])
    assert row['assetIds'] == [str(store.snapshot(pid).assets[0].id)] and row['jobs'] == []
    assert 'private' not in json.dumps(result) and provider.calls == []
    assert observe(project, uuid4(), monkeypatch)['operations'] == []


async def test_mixed_jobs_and_later_completion(tmp_path, monkeypatch):
    project = h.make_project_case(tmp_path)
    provider = h.Provider()
    runner, tools, config = h.stack(project, provider)
    turn = uuid4()
    original = provider.generate

    async def generate(*args):
        if provider.mode == 'lost':
            provider.calls.append(args[1]['id'])
            raise TimeoutError()
        return await original(*args)

    def broken(*args, **kwargs):
        raise OSError('catalog unavailable')

    monkeypatch.setattr(provider, 'generate', generate)
    for mode in ['ok', 'lost', 'submit-not-sent', 'cached']:
        provider.mode = mode
        if mode == 'cached':
            monkeypatch.setattr(runner, '_commit_output', broken)
        await h.submit(tools, project, config, turn, mode)
        await h.settled(runner)
    await runner.close()
    before = observe(project, turn, monkeypatch)
    calls = {str(h.agent_command_id(turn, key)): key for key in ('ok', 'lost', 'submit-not-sent', 'cached')}
    rows = {calls[o['commandId']]: o['jobs'][0] for o in before['operations']}
    assert all(not o['callIds'] for o in before['operations'])
    assert rows['ok']['results'][0]['selected']
    assert rows['lost']['evidence'] == 'unknown'
    assert rows['submit-not-sent']['evidence'] == 'unsent'
    assert rows['cached']['evidence'] == 'local'
    assert len(provider.calls) == 4
    provider.mode = 'ok'
    restarted = CreationGeneration(project[0], runner.configs, provider)
    await restarted.start()
    await h.settled(restarted)
    await restarted.close()
    after = observe(project, turn, monkeypatch)
    assert after['head'] != before['head']
    assert sum(len(row['jobs'][0]['results']) for row in after['operations']) == 3
    assert len(provider.calls) == 5


async def test_replayed_cli_receipt_and_batch_preserve_origin(tmp_path, monkeypatch):
    project = h.make_project_case(tmp_path)
    store, pid, session = project
    provider = h.Provider()
    runner, tools, config = h.stack(project, provider)
    args = h.stable_submission(project, config)
    args['payload'].update(batchId=str(uuid4()), batchCount=2, adoptionPolicy='candidate_only')
    origin, replay, op = uuid4(), uuid4(), uuid4()
    call = 'cli:' + str(op)
    receipt = await tools.execute(pid, origin, session, call, 'execute_command', args, [], None)
    await h.settled(runner)
    assert len(receipt['jobIds']) == 2
    conv = h.Conversations(store)
    cid = conv.update(pid, session, begin={'id': str(replay), 'role': 'user', 'text': 'again'})['conversationId']
    repeated = await tools.execute(pid, replay, session, call, 'execute_command', args, [], None)
    await runner.close()
    conv.update(pid, session, finish={
        'id': str(uuid5(replay, 'assistant')), 'role': 'assistant', 'text': 'done', 'status': 'complete',
        'tools': [dict(id=call, name='opendirector generation submit', arguments=args,
                       status='complete', result=json.dumps(repeated))]},
        conversation_id=UUID(cid), finish_turn_id=replay)
    assert h.turn_jobs(h.lineage_client(store), pid, replay) == []
    for turn in (origin, replay):
        row, = observe(project, turn, monkeypatch)['operations']
        assert row['sources'] == (['job'] if turn == origin else ['tool'])
        assert [j['jobId'] for j in row['jobs']] == receipt['jobIds']
        assert all(j['originTurnId'] == str(origin) and not j['results'][0]['selected'] for j in row['jobs'])
    assert len(provider.calls) == 2


async def test_dirty_conversation_and_malformed_plan_keep_project_facts(tmp_path, monkeypatch):
    project = h.make_project_case(tmp_path)
    store, pid, _ = project
    turn = uuid4()
    runner, tools, config = h.stack(project, h.Provider())
    await h.submit(tools, project, config, turn, 'original')
    await h.settled(runner)
    await runner.close()
    root = store._find(None, pid)[0] / 'agent-runs'
    folder = root / 'conversations'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'publication.json').write_text('{"uncommitted":true}')
    (root / 'decisions.json').write_text('{"tasks":')
    result = observe(project, turn, monkeypatch)
    assert result['gaps'] == ['conversation', 'plan']
    assert result['operations'][0]['jobs'][0]['status'] == 'succeeded'


@pytest.mark.parametrize('fault', ['fingerprint', 'changed_input', 'foreign_project', 'wrong_turn', 'failed', 'truncated'])
async def test_tool_identity_alone_cannot_claim_a_receipt(tmp_path, monkeypatch, fault):
    project = h.make_project_case(tmp_path)
    store, pid, session = project
    turn, original, op = uuid4(), uuid4(), uuid4()
    runner, tools, config = h.stack(project, h.Provider())
    call = 'cli:' + str(op)
    args = h.stable_submission(project, config)
    receipt = await tools.execute(pid, original, session, call, 'execute_command', args, [], None)
    await h.settled(runner)
    await runner.close()
    if fault == 'fingerprint':
        receipt['inputFingerprint'] = '0' * 64
    if fault == 'changed_input':
        args['payload']['adoptionPolicy'] = 'candidate_only'
    if fault == 'foreign_project':
        args['projectId'] = str(uuid4())
    if fault == 'wrong_turn':
        call = 'non-cli'
    conv = h.Conversations(store)
    cid = conv.update(pid, session, begin={'id': str(turn), 'role': 'user', 'text': 'retry'})['conversationId']
    conv.update(pid, session, finish={
        'id': str(uuid5(turn, 'assistant')), 'role': 'assistant', 'text': 'done', 'status': 'complete',
        'tools': [dict(id=call, name='opendirector generation submit', arguments=args,
                       status='failed' if fault == 'failed' else 'complete',
                       resultTruncated=fault == 'truncated', result=json.dumps(receipt))]},
        conversation_id=UUID(cid), finish_turn_id=turn)
    result = observe(project, turn, monkeypatch)
    assert result['gaps'] == (['conflict'] if fault in ('fingerprint', 'changed_input', 'foreign_project', 'wrong_turn') else ['unverified'])
    assert not any(row['jobs'] or row['receiptStatus'] == 'accepted' for row in result['operations'])


async def test_head_change_during_read_does_not_mix_revisions(tmp_path, monkeypatch):
    project = h.make_project_case(tmp_path)
    store, pid, _ = project
    turn = uuid4()
    client = h.lineage_client(store)
    find = CreationProjects._find
    reads = 0

    def moved(self, db, key):
        nonlocal reads
        path, manifest = find(self, db, key)
        reads += 1
        if reads % 2 == 0:
            manifest = manifest.model_copy(update={'head': uuid4()})
        return path, manifest

    monkeypatch.setattr(CreationProjects, '_find', moved)
    observe(project, turn, monkeypatch, 409, client)


async def test_reserved_plan_write_is_not_proof_of_submission_or_safe_retry(tmp_path, monkeypatch):
    project = h.make_project_case(tmp_path)
    store, pid, session = project
    turn = uuid4()
    decisions = DecisionStore(store)
    decisions.begin_task(pid, uuid5(pid, 'assistant'), turn, mode='auto', runtime='codex', referenced_asset_ids=[])
    plan = decisions.save_plan(pid, turn, UpdatePlanInput(summary='Write', steps=['Write']))['task']
    op = step_operation_id(plan, plan['plan']['steps'][0])
    command = parse_command(dict(projectId=pid, commandId=op, type='asset.writeText',
                                 payload={'name': 'draft.md', 'text': 'unpublished text'}))
    decisions.record_pending_write(pid, turn, f'cli:{op}', command.model_dump(mode='json'),
                                   command_fingerprint(command), session=session)
    result = observe(project, turn, monkeypatch)
    assert 'unverified' in result['gaps']
    assert result['operations'] == []
    assert 'unpublished text' not in json.dumps(result)
    assert not store.snapshot(pid).assets


async def test_local_access_and_project_scope(tmp_path, monkeypatch):
    project = h.make_project_case(tmp_path)
    store, pid, _ = project
    turn = uuid4()
    client = h.lineage_client(store)
    url = h.jobs_url(pid, turn).removesuffix('jobs') + 'evidence'
    for headers in ({'Host': 'outside.invalid'}, {'Origin': 'https://outside.invalid'},
                    {'X-OpenDirector-Request': ''}):
        assert client.get(url, headers=headers).status_code == 403
    assert client.get(url.replace(str(pid), str(uuid4()))).status_code == 404
    result = observe(project, turn, monkeypatch, client=client)
    assert result['operations'] == [] and result['coverage'] == 'partial'


async def test_concurrent_plan_replacement_discards_old_references(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    project = h.make_project_case(tmp_path)
    store, pid, session = project
    turn = uuid4()
    d = DecisionStore(store)
    d.begin_task(pid, uuid5(pid, 'assistant'), turn, mode='auto', runtime='codex', referenced_asset_ids=[])
    plan = d.save_plan(pid, turn, UpdatePlanInput(summary='Write', steps=['Write']))['task']
    op = step_operation_id(plan, plan['plan']['steps'][0])
    cmd = parse_command(dict(projectId=pid, commandId=op, type='asset.writeText', payload={'name':'a.md','text':'secret'}))
    d.record_pending_write(pid, turn, f'cli:{op}', cmd.model_dump(mode='json'), command_fingerprint(cmd), session=session)
    d.begin_pending_write(pid, turn, str(op), session)
    client = h.lineage_client(store)
    before = observe(project, turn, monkeypatch, client=client)
    assert before['operations'][0]['receiptStatus'] == 'missing'
    original = DecisionStore._read_raw

    def race(self, path):
        data = original(self, path)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(d._write_raw, path, {'tasks': {}, 'decisions': {}}).result()
        return data

    monkeypatch.setattr(DecisionStore, '_read_raw', race)
    response = client.get(h.jobs_url(pid, turn).removesuffix('jobs') + 'evidence')
    assert response.status_code == 200
    assert 'plan' in response.json()['gaps'] and response.json()['operations'] == []


async def test_read_limits_never_report_a_truncated_history_as_empty(tmp_path, monkeypatch):
    from opendirector.agent import turn_evidence as evidence
    project = h.make_project_case(tmp_path)
    store, pid, _ = project
    turn = uuid4()
    d = DecisionStore(store)
    d.begin_task(pid, uuid5(pid, 'assistant'), turn, mode='auto', runtime='codex', referenced_asset_ids=[])
    monkeypatch.setattr(evidence, '_MAX_SOURCE', 1)
    assert 'plan' in observe(project, turn, monkeypatch)['gaps']
    monkeypatch.setattr(evidence, '_MAX_HISTORY', 1)
    result = observe(project, turn, monkeypatch)
    assert result['gaps'] == ['history'] and result['standaloneJobs'] == []


async def test_migration_marker_and_oversized_directory_fail_closed(tmp_path, monkeypatch):
    project = h.make_project_case(tmp_path)
    store, pid, session = project
    turn = uuid4()
    conv = h.Conversations(store)
    cid = conv.update(pid, session, begin={'id': str(turn), 'role': 'user', 'text': 'sample'})['conversationId']
    conv.update(pid, session, finish={
        'id': str(uuid5(turn, 'assistant')), 'role': 'assistant', 'text': 'done', 'status': 'complete'},
        conversation_id=UUID(cid), finish_turn_id=turn)
    client = h.lineage_client(store)
    assert observe(project, turn, monkeypatch, client=client)['gaps'] == []
    path = store._find(None, pid)[0]
    (path / 'agent-runs' / 'conversations' / 'migration.json').write_text('{}')
    assert observe(project, turn, monkeypatch, client=client)['gaps'] == ['conversation']
    from opendirector.agent import turn_evidence as evidence
    monkeypatch.setattr(evidence, '_MAX_ENTRIES', 1)
    (path / 'commits' / 'unpublished.json').write_text('{}')
    result = observe(project, turn, monkeypatch, client=client)
    assert result['gaps'] == ['history'] and result['operations'] == []


@pytest.mark.parametrize('limit', ['entries', 'bytes', 'unreadable'])
async def test_head_jobs_survive_without_history(tmp_path, monkeypatch, limit):
    from opendirector.agent import turn_evidence as evidence
    project = h.make_project_case(tmp_path)
    store, pid, _ = project
    provider = h.Provider()
    runner, tools, config = h.stack(project, provider)
    turn = uuid4()
    for mode in ('ok', 'fail'):
        provider.mode = mode
        await h.submit(tools, project, config, turn, mode)
        await h.settled(runner)
    await runner.close()
    client = h.lineage_client(store)
    path, manifest = store._find(None, pid)
    entries = list((path / 'commits').iterdir())
    size = sum(f.stat().st_size for f in entries)
    monkeypatch.setattr(evidence, '_MAX_ENTRIES', len(entries))
    monkeypatch.setattr(evidence, '_MAX_HISTORY', size)
    full = observe(project, turn, monkeypatch, client=client)
    assert len(full['operations']) == 2 and not full['standaloneJobs']
    if limit == 'entries':
        monkeypatch.setattr(evidence, '_MAX_ENTRIES', len(entries) - 1)
    elif limit == 'bytes':
        monkeypatch.setattr(evidence, '_MAX_HISTORY', size - 1)
    else:
        def unavailable(*args):
            raise PermissionError('private path')
        monkeypatch.setattr(CreationProjects, '_history_facts', unavailable)
    partial = observe(project, turn, monkeypatch, client=client)
    assert partial['head'] == str(manifest.head) and partial['coverage'] == 'partial'
    assert partial['operations'] == [] and partial['gaps'] == ['history']
    assert partial['standaloneJobs'] == [op['jobs'][0] for op in full['operations']]
    success, failed = partial['standaloneJobs']
    assert success['adopted'] and success['asset']['assetId'] == success['results'][0]['assetId']
    assert failed['failure']['category'] and not failed['asset']
    for secret in ('provider exploded', 'private path', 'commandId', 'receiptStatus', 'requestId', 'suggestion'):
        assert secret not in json.dumps(partial)
    assert not observe(project, uuid4(), monkeypatch, client=client)['standaloneJobs']
    assert len(provider.calls) == 2


async def test_unreadable_head_never_degrades_to_history_gap(tmp_path, monkeypatch):
    project = h.make_project_case(tmp_path)
    store, pid, _ = project
    client = h.lineage_client(store)
    path, manifest = store._find(None, pid)
    (path / 'commits' / f'{manifest.head}.json').write_text('{}')
    assert 'standaloneJobs' not in observe(project, uuid4(), monkeypatch, 409, client)


def test_job_asset_and_cancellation_do_not_depend_on_result_versions():
    from types import SimpleNamespace
    from opendirector.agent.turn_evidence import _job
    job = SimpleNamespace(id=uuid4(), agentRunId=uuid4(), status='cancelled', phase='poll', adopted=True,
                          asset=SimpleNamespace(assetId=uuid4(), revision=2, kind='text'), cancelRequested=True,
                          remoteCancellation='unknown', errorDetails=h.GenerationFailure(
                              category='input', stage='submit', message='供应商判定参考图片可能包含真人，已拒绝生成。',
                              suggestion='private', providerCode='private', requestId='private'))
    row = _job(job, [], {})
    assert row['adopted'] and row['asset']['revision'] == 2 and row['results'] == []
    assert row['cancelRequested'] and row['remoteCancellation'] == 'unknown'
    assert row['failure']['reason'] == 'privacy' and 'private' not in str(row)


def _replace_jobs(monkeypatch, transform):
    original = CreationProjects._current_record

    def patched(self, db, project_id, path, manifest):
        record, validated = original(self, db, project_id, path, manifest)
        jobs = [transform(job) for job in record.snapshot.jobs]
        snapshot = record.snapshot.model_copy(update={'jobs': jobs})
        return record.model_copy(update={'snapshot': snapshot}), validated

    monkeypatch.setattr(CreationProjects, '_current_record', patched)


@pytest.mark.parametrize('status,remote', [
    ('interrupted', 'not_requested'),
    ('cancelled', 'unknown'),
    ('cancelled', 'requested'),
    ('cancelled', 'confirmed'),
])
@pytest.mark.parametrize('history_gap', [False, True])
async def test_unconfirmed_submission_without_error_details_is_unknown(tmp_path, monkeypatch, status, remote, history_gap):
    from opendirector.agent import turn_evidence as evidence
    from opendirector.domain.creation.generation import Job
    project = h.make_project_case(tmp_path)
    store, pid, _ = project
    provider = h.Provider()
    runner, tools, config = h.stack(project, provider)
    turn = uuid4()
    await h.submit(tools, project, config, turn, 'ok')
    await h.settled(runner)
    await runner.close()
    cancel = status == 'cancelled'

    def transform(job):
        changed = job.model_copy(update=dict(
            status=status, recovery='review', phase='submit', externalTaskId=None, errorDetails=None,
            asset=None, cancelRequested=cancel, remoteCancellation=remote, resumeAllowed=False))
        assert isinstance(changed, Job) and changed.submission_unconfirmed
        return changed

    _replace_jobs(monkeypatch, transform)
    if history_gap:
        monkeypatch.setattr(evidence, '_MAX_ENTRIES', 0)
    result = observe(project, turn, monkeypatch)
    rows = result['standaloneJobs'] if history_gap else result['operations'][0]['jobs']
    if history_gap:
        assert result['gaps'] == ['history'] and result['operations'] == []
    row, = rows
    assert row['evidence'] == 'unknown' and row['failure'] is None
    assert row['status'] == status and row['phase'] == 'submit'
    assert row['cancelRequested'] is cancel and row['remoteCancellation'] == remote


async def test_retry_recovery_is_not_reported_as_unknown_submission(tmp_path, monkeypatch):
    from opendirector.domain.creation.generation import Job
    from opendirector.agent.turn_evidence import _job
    project = h.make_project_case(tmp_path)
    store, pid, _ = project
    provider = h.Provider()
    runner, tools, config = h.stack(project, provider)
    turn = uuid4()
    provider.mode = 'fail'
    await h.submit(tools, project, config, turn, 'fail')
    await h.settled(runner)
    await runner.close()
    base = store.snapshot(pid).jobs[0]
    retry = Job.model_validate({**base.model_dump(), 'status': 'interrupted', 'recovery': 'retry', 'phase': 'submit'})
    review = Job.model_validate({**base.model_dump(), 'status': 'interrupted', 'recovery': 'review', 'phase': 'submit',
                                 'externalTaskId': None, 'errorDetails': None, 'asset': None, 'resumeAllowed': False})
    assert not retry.submission_unconfirmed and _job(retry, [], {})['evidence'] != 'unknown'
    assert review.submission_unconfirmed and _job(review, [], {})['evidence'] == 'unknown'
    assert base.recovery == 'review' and not base.submission_unconfirmed
    assert _job(base, [], {})['evidence'] == 'review'


async def test_historical_adoption_stays_distinct_after_selection_changes(tmp_path, monkeypatch):
    project = h.make_project_case(tmp_path)
    store, pid, session = project
    provider = h.Provider()
    runner, tools, config = h.stack(project, provider)
    turn = uuid4()
    args = h.stable_submission(project, config)
    first = await tools.execute(pid, turn, session, 'first', 'execute_command', args, [], None)
    await h.settled(runner)
    snapshot = store.snapshot(pid)
    spec = next(s for s in snapshot.generationSpecs if str(s.id) == args['payload']['specId'])
    item = next(i for i in snapshot.canvasItems if str(i.id) == args['payload']['originItemId'])
    again = dict(type='generation.submit',
                 payload=dict(specId=str(spec.id), expectedSpecRevision=spec.revision, originItemId=str(item.id)),
                 expectedVersions=json.loads(json.dumps([h.ver('generation_spec', spec), h.ver('canvas_item', item)], default=str)))
    second = await tools.execute(pid, turn, session, 'second', 'execute_command', again, [], None)
    await h.settled(runner)
    await runner.close()
    assert first['jobIds'] and second['jobIds']
    rows = {job['jobId']: job for op in observe(project, turn, monkeypatch)['operations'] for job in op['jobs']}
    earlier, later = rows[first['jobIds'][0]], rows[second['jobIds'][0]]
    assert earlier['adopted'] and earlier['results'][0]['selected'] is False
    assert later['adopted'] and later['results'][0]['selected'] is True
