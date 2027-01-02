import asyncio
from uuid import uuid4

from pydantic import ValidationError
import pytest

from opendirector.agent.command_help import COMMANDS as AGENT_COMMANDS
from opendirector.agent.tools import QUERY_TYPES
from opendirector.application.creation.creation_canvas import CreationCanvas, asset_ref
from opendirector.application.creation.creation_history import CreationHistory
from opendirector.domain.creation.commands import ResultFeedbackQuery, ResultSelect, command_fingerprint, parse_command
from opendirector.domain.creation.contract_messages import contract_message, contract_text
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector_api.localization import localized_error_for_language
from test_creation_canvas_service import project, send, ver
from test_creation_generation_service import Provider, anyio_backend, configure, runtime

pytestmark = pytest.mark.cpu


class NumberedProvider(Provider):
    async def generate(self, config, task, submitted):
        self.calls.append(task)
        self.started.set()
        await self.finish.wait()
        return 'md', f'Generated text {len(self.calls)}'.encode()


def execute(store, pid, kind, session, versions=(), **payload):
    command = parse_command(dict(commandId=uuid4(), projectId=pid, type=kind,
                                 expectedVersions=versions, payload=payload))
    return command, store.execute(command, session=session)


async def feedback(store, pid, spec_id=None):
    query = ResultFeedbackQuery(type='result.feedback', queryId=uuid4(), projectId=pid, specId=spec_id)
    return await CreationCanvas(store).query(query)


def spec_of(snapshot, spec_id):
    return next(spec for spec in snapshot.generationSpecs if spec.id == spec_id)


async def generate_candidates(project, count, *, turn_id=None, adoption_policy='candidate_only'):
    store, pid, session = project
    provider = NumberedProvider()
    provider.finish.set()
    runner, config = runtime(project, provider)
    target, spec = configure(project, config)
    try:
        for _ in range(count):
            current = store.snapshot(pid)
            spec = next(s for s in current.generationSpecs if s.id == spec.id)
            item = next(i for i in current.canvasItems if i.id == target.id)
            command = parse_command(dict(commandId=uuid4(), projectId=pid, type='generation.submit',
                expectedVersions=[ver('generation_spec', spec), ver('canvas_item', item)],
                payload=dict(specId=spec.id, expectedSpecRevision=spec.revision,
                             originItemId=item.id, adoptionPolicy=adoption_policy)))
            options = dict(session=session) if turn_id is None else dict(
                session=session, source='agent', agent_origin=(turn_id, f'call-{uuid4()}'))
            receipt = await runner.execute(command, **options)
            assert receipt.status == 'accepted', receipt
            await asyncio.wait_for(runner.wait_for_job(pid, receipt.jobIds[0]), 5)
    finally:
        await runner.close()
    snapshot = store.snapshot(pid)
    produced = tuple(result for result in snapshot.results if result.specId == spec.id)
    assert len(produced) == count and all(result.role == 'primary' for result in produced)
    current = spec_of(snapshot, spec.id)
    if adoption_policy == 'candidate_only':
        assert all(job.status == 'succeeded' and not job.adopted for job in snapshot.jobs)
        assert current.currentResultId is None
    else:
        assert all(job.status == 'succeeded' for job in snapshot.jobs)
    return spec.id, produced


def materialize_override(store, pid, session, spec_id):
    assert send(store, pid, 'asset.writeText', session=session, name='override.md', text='override').status == 'applied'
    asset = store.snapshot(pid).assets[-1]
    snapshot = store.snapshot(pid)
    item = next(entry for entry in snapshot.canvasItems if entry.binding.role == 'generation'
                and entry.binding.objectRef.id == spec_id)
    assert send(store, pid, 'canvas.materialize', session=session, versions=[ver('canvas_item', item)],
        itemId=item.id, asset=asset_ref(asset), discardGenerationDraft=True).status == 'applied'
    current = store.snapshot(pid)
    return asset, next(entry for entry in current.canvasItems if entry.id == item.id)


@pytest.mark.anyio
async def test_result_feedback_records_rejections_then_adoption_and_undoes(project):
    store, pid, session = project
    spec_id, results = await generate_candidates(project, 4)
    snapshot = store.snapshot(pid)
    spec = next(s for s in snapshot.generationSpecs if s.id == spec_id)

    _, receipt = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', results[0])],
        specId=spec_id, resultId=results[0].id,
        reason={'code': 'ignored_instruction', 'detail': 'Ignored the crop request'})
    assert receipt.status == 'applied', receipt
    snapshot = store.snapshot(pid)
    rejected = next(result for result in snapshot.results if result.id == results[0].id)
    assert rejected.feedback.decision == 'rejected'
    assert rejected.feedback.reason.code == 'ignored_instruction'
    assert rejected.feedback.reason.detail == 'Ignored the crop request'

    spec = next(s for s in snapshot.generationSpecs if s.id == spec_id)
    _, receipt = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', results[1])],
        specId=spec_id, resultId=results[1].id, reason={'code': 'poor_quality'})
    assert receipt.status == 'applied', receipt

    snapshot = store.snapshot(pid)
    spec = next(s for s in snapshot.generationSpecs if s.id == spec_id)
    _, receipt = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', results[2])],
        specId=spec_id, resultId=results[2].id)
    assert receipt.status == 'applied', receipt
    snapshot = store.snapshot(pid)
    unreasoned = next(result for result in snapshot.results if result.id == results[2].id)
    assert unreasoned.feedback.decision == 'rejected' and unreasoned.feedback.reason is None

    spec = next(s for s in snapshot.generationSpecs if s.id == spec_id)
    adopt, receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('result', results[3])],
        specId=spec_id, resultId=results[3].id,
        reason={'code': 'other', 'detail': 'Best match'})
    assert receipt.status == 'applied', receipt
    snapshot = store.snapshot(pid)
    spec = next(s for s in snapshot.generationSpecs if s.id == spec_id)
    adopted = next(result for result in snapshot.results if result.id == results[3].id)
    assert spec.currentResultId == results[3].id
    assert adopted.feedback.decision == 'adopted'
    assert adopted.feedback.reason.code == 'other' and adopted.feedback.reason.detail == 'Best match'
    for original in results:
        stored = next(result for result in snapshot.results if result.id == original.id)
        assert stored.jobId == original.jobId and stored.asset == original.asset

    payload = await feedback(store, pid, spec_id)
    assert payload['specId'] == str(spec_id)
    assert payload['counts'] == [
        {'decision': 'adopted', 'reasonCode': 'other', 'count': 1},
        {'decision': 'rejected', 'reasonCode': None, 'count': 1},
        {'decision': 'rejected', 'reasonCode': 'ignored_instruction', 'count': 1},
        {'decision': 'rejected', 'reasonCode': 'poor_quality', 'count': 1},
    ]
    rows = {row['resultId']: row for row in payload['results']}
    assert list(rows) == [str(result.id) for result in snapshot.results]
    for result in snapshot.results:
        row = rows[str(result.id)]
        assert row['specId'] == str(spec_id) and row['jobId'] == str(result.jobId)
        assert row['assetId'] == str(result.asset.assetId) and row['role'] == 'primary'
        job = next(job for job in snapshot.jobs if job.id == result.jobId)
        assert job.status == 'succeeded' and str(job.id) == row['jobId']
    assert rows[str(results[3].id)]['decision'] == 'adopted'
    assert rows[str(results[3].id)]['reason'] == {'code': 'other', 'detail': 'Best match'}
    assert rows[str(results[0].id)]['reason'] == {'code': 'ignored_instruction', 'detail': 'Ignored the crop request'}
    assert 'reason' not in rows[str(results[2].id)]
    assert 'result.reject' in AGENT_COMMANDS and 'result.feedback' in QUERY_TYPES

    other_spec = uuid4()
    assert send(store, pid, 'generationSpec.create', session=session, spec=dict(id=other_spec, projectId=pid, kind='text')).status == 'applied'
    assert await feedback(store, pid, other_spec) == {'specId': str(other_spec), 'counts': [], 'results': []}

    _, receipt = execute(store, pid, 'history.undo', session,
        [ver('generation_spec', spec), ver('result', adopted)], targetCommandId=adopt.commandId)
    assert receipt.status == 'applied', receipt
    undone = store.snapshot(pid)
    assert spec_of(undone, spec_id).currentResultId is None
    restored = next(result for result in undone.results if result.id == results[3].id)
    assert restored.feedback is None
    payload = await feedback(store, pid, spec_id)
    assert payload['counts'] == [
        {'decision': 'rejected', 'reasonCode': None, 'count': 1},
        {'decision': 'rejected', 'reasonCode': 'ignored_instruction', 'count': 1},
        {'decision': 'rejected', 'reasonCode': 'poor_quality', 'count': 1},
    ]

    spec = spec_of(undone, spec_id)
    _, receipt = execute(store, pid, 'history.redo', session,
        [ver('generation_spec', spec), ver('result', restored)], targetCommandId=adopt.commandId)
    assert receipt.status == 'applied', receipt
    redone = store.snapshot(pid)
    assert spec_of(redone, spec_id).currentResultId == results[3].id
    adopted = next(result for result in redone.results if result.id == results[3].id)
    assert adopted.feedback.decision == 'adopted' and adopted.feedback.reason.code == 'other'

    spec = spec_of(redone, spec_id)
    items = [ver('canvas_item', item) for item in redone.canvasItems
             if item.binding.objectRef is not None and item.binding.objectRef.id == spec_id]
    _, reject_receipt = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', adopted), *items],
        specId=spec_id, resultId=results[3].id, reason={'code': 'blurry'})
    assert reject_receipt.status == 'applied', reject_receipt
    final = store.snapshot(pid)
    assert spec_of(final, spec_id).currentResultId is None
    rejected_adopted = next(result for result in final.results if result.id == results[3].id)
    assert rejected_adopted.feedback.decision == 'rejected' and rejected_adopted.feedback.reason.code == 'blurry'
    payload = await feedback(store, pid, spec_id)
    assert payload['counts'] == [
        {'decision': 'rejected', 'reasonCode': None, 'count': 1},
        {'decision': 'rejected', 'reasonCode': 'blurry', 'count': 1},
        {'decision': 'rejected', 'reasonCode': 'ignored_instruction', 'count': 1},
        {'decision': 'rejected', 'reasonCode': 'poor_quality', 'count': 1},
    ]

    final_spec = spec_of(final, spec_id)
    _, receipt = execute(store, pid, 'history.undo', session,
        [ver('generation_spec', final_spec), ver('result', rejected_adopted), *items],
        targetCommandId=reject_receipt.commandId)
    assert receipt.status == 'applied', receipt
    undone_reject = store.snapshot(pid)
    assert spec_of(undone_reject, spec_id).currentResultId == results[3].id
    restored_adopted = next(result for result in undone_reject.results if result.id == results[3].id)
    assert restored_adopted.feedback.decision == 'adopted' and restored_adopted.feedback.reason.code == 'other'

    _, receipt = execute(store, pid, 'history.redo', session,
        [ver('generation_spec', spec_of(undone_reject, spec_id)), ver('result', restored_adopted), *items],
        targetCommandId=reject_receipt.commandId)
    assert receipt.status == 'applied', receipt
    redone_reject = store.snapshot(pid)
    assert spec_of(redone_reject, spec_id).currentResultId is None
    redone_result = next(result for result in redone_reject.results if result.id == results[3].id)
    assert redone_result.feedback.decision == 'rejected' and redone_result.feedback.reason.code == 'blurry'
    assert CreationProjects(LocalProjects(store.local.repository)).snapshot(pid) == redone_reject


@pytest.mark.anyio
async def test_result_select_without_reason_keeps_legacy_contract_and_replay(project):
    store, pid, session = project
    spec_id, results = await generate_candidates(project, 2)
    snapshot = store.snapshot(pid)
    spec = next(s for s in snapshot.generationSpecs if s.id == spec_id)
    legacy = dict(commandId=uuid4(), projectId=pid, type='result.select',
        expectedVersions=[ver('generation_spec', spec)],
        payload=dict(specId=spec_id, resultId=results[1].id))
    command = parse_command(legacy)
    rendered = command.model_dump(mode='json')
    assert rendered['payload'] == {'specId': str(spec_id), 'resultId': str(results[1].id)}
    assert 'reason' not in rendered['payload']
    with_none = parse_command({**legacy, 'payload': {**legacy['payload'], 'reason': None}})
    assert with_none.model_dump(mode='json') == rendered
    assert command_fingerprint(with_none) == command_fingerprint(command)
    assert command.required_versions() == [('generation_spec', spec_id)]

    receipt = store.execute(command, session=session)
    assert receipt.status == 'applied', receipt
    assert store.execute(command, session=session) == receipt
    selected = store.snapshot(pid)
    assert selected.generationSpecs[-1].currentResultId == results[1].id
    assert selected.results == snapshot.results
    assert await feedback(store, pid) == {
        'counts': [{'decision': 'adopted', 'reasonCode': None, 'count': 1}],
        'results': [{
            'specId': str(spec_id), 'jobId': str(results[1].jobId), 'resultId': str(results[1].id),
            'assetId': str(results[1].asset.assetId), 'role': 'primary', 'decision': 'adopted',
        }],
    }


@pytest.mark.anyio
async def test_reasonless_select_after_reject_and_after_reason_uses_spec_only(project):
    store, pid, session = project
    spec_id, results = await generate_candidates(project, 1)
    result = results[0]
    snapshot = store.snapshot(pid)
    spec = next(s for s in snapshot.generationSpecs if s.id == spec_id)
    _, receipt = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', result)],
        specId=spec_id, resultId=result.id, reason={'code': 'poor_quality'})
    assert receipt.status == 'applied', receipt
    rejected = store.snapshot(pid)
    assert rejected.generationSpecs[-1].currentResultId is None
    rejected_result = next(item for item in rejected.results if item.id == result.id)
    assert rejected_result.feedback.decision == 'rejected'

    spec = rejected.generationSpecs[-1]
    legacy = parse_command(dict(commandId=uuid4(), projectId=pid, type='result.select',
        expectedVersions=[ver('generation_spec', spec)],
        payload=dict(specId=spec_id, resultId=result.id)))
    assert legacy.required_versions() == [('generation_spec', spec_id)]
    receipt = store.execute(legacy, session=session)
    assert receipt.status == 'applied', receipt
    selected = store.snapshot(pid)
    assert spec_of(selected, spec_id).currentResultId == result.id
    selected_result = next(item for item in selected.results if item.id == result.id)
    assert selected_result.revision == rejected_result.revision
    assert selected_result.feedback.decision == 'rejected'
    payload = await feedback(store, pid, spec_id)
    assert payload['counts'] == [{'decision': 'adopted', 'reasonCode': None, 'count': 1}]
    assert payload['results'][0]['decision'] == 'adopted' and 'reason' not in payload['results'][0]

    spec = spec_of(selected, spec_id)
    _, receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('result', selected_result)],
        specId=spec_id, resultId=result.id, reason={'code': 'other'})
    assert receipt.status == 'applied', receipt
    reasoned = store.snapshot(pid)
    reasoned_result = next(item for item in reasoned.results if item.id == result.id)
    assert reasoned_result.feedback.decision == 'adopted' and reasoned_result.feedback.reason.code == 'other'
    receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec_of(reasoned, spec_id))],
        specId=spec_id, resultId=result.id)[1]
    assert receipt.status == 'noop', receipt
    reselected = store.snapshot(pid)
    reselected_result = next(item for item in reselected.results if item.id == result.id)
    assert spec_of(reselected, spec_id).currentResultId == result.id
    assert reselected_result.revision == reasoned_result.revision
    assert reselected_result.feedback.decision == 'adopted' and reselected_result.feedback.reason.code == 'other'
    payload = await feedback(store, pid, spec_id)
    assert payload['counts'] == [{'decision': 'adopted', 'reasonCode': 'other', 'count': 1}]


@pytest.mark.anyio
async def test_superseded_adoption_feedback_and_rejection_rows(project):
    store, pid, session = project
    spec_id, results = await generate_candidates(project, 2)
    snapshot = store.snapshot(pid)
    spec = next(s for s in snapshot.generationSpecs if s.id == spec_id)
    _, receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('result', results[0])],
        specId=spec_id, resultId=results[0].id, reason={'code': 'poor_quality'})
    assert receipt.status == 'applied', receipt
    snapshot = store.snapshot(pid)
    spec = snapshot.generationSpecs[-1]
    second = next(item for item in snapshot.results if item.id == results[1].id)
    _, receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('result', second)],
        specId=spec_id, resultId=second.id, reason={'code': 'other'})
    assert receipt.status == 'applied', receipt
    snapshot = store.snapshot(pid)
    assert snapshot.generationSpecs[-1].currentResultId == second.id
    payload = await feedback(store, pid, spec_id)
    assert payload['counts'] == [
        {'decision': 'adopted', 'reasonCode': 'other', 'count': 1},
        {'decision': 'adopted', 'reasonCode': 'poor_quality', 'count': 1},
    ]
    assert [row['resultId'] for row in payload['results']] == [str(result.id) for result in snapshot.results]

    spec = snapshot.generationSpecs[-1]
    first = next(item for item in snapshot.results if item.id == results[0].id)
    _, receipt = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', first)],
        specId=spec_id, resultId=first.id, reason={'code': 'blurry'})
    assert receipt.status == 'applied', receipt
    payload = await feedback(store, pid, spec_id)
    assert payload['counts'] == [
        {'decision': 'adopted', 'reasonCode': 'other', 'count': 1},
        {'decision': 'rejected', 'reasonCode': 'blurry', 'count': 1},
    ]


@pytest.mark.anyio
async def test_result_reject_unbinding_requires_bound_item_version_and_undoes(project):
    store, pid, session = project
    spec_id, results = await generate_candidates(project, 1)
    result = results[0]
    snapshot = store.snapshot(pid)
    spec = next(s for s in snapshot.generationSpecs if s.id == spec_id)
    _, receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec)], specId=spec_id, resultId=result.id)
    assert receipt.status == 'applied', receipt
    asset, item = materialize_override(store, pid, session, spec_id)
    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    result = next(entry for entry in snapshot.results if entry.id == result.id)
    assert item.binding.materialOverride == asset_ref(asset)

    receipt = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', result)],
        specId=spec_id, resultId=result.id, reason={'code': 'poor_quality'})[1]
    assert receipt.status == 'rejected' and receipt.issues[0].code == 'revision_conflict'
    assert receipt.issues[0].message == 'Every changed object requires its current version'
    unchanged = store.snapshot(pid)
    assert unchanged.generationSpecs[-1].currentResultId == result.id
    assert next(entry for entry in unchanged.results if entry.id == result.id).feedback is None
    assert next(entry for entry in unchanged.canvasItems if entry.id == item.id).binding.materialOverride is not None

    _, reject_receipt = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', result), ver('canvas_item', item)],
        specId=spec_id, resultId=result.id, reason={'code': 'poor_quality'})
    assert reject_receipt.status == 'applied', reject_receipt
    rejected = store.snapshot(pid)
    assert rejected.generationSpecs[-1].currentResultId is None
    rejected_result = next(entry for entry in rejected.results if entry.id == result.id)
    rejected_item = next(entry for entry in rejected.canvasItems if entry.id == item.id)
    assert rejected_result.feedback.decision == 'rejected' and rejected_result.feedback.reason.code == 'poor_quality'
    assert rejected_item.binding.materialOverride is None

    _, receipt = execute(store, pid, 'history.undo', session,
        [ver('generation_spec', rejected.generationSpecs[-1]), ver('result', rejected_result),
         ver('canvas_item', rejected_item)], targetCommandId=reject_receipt.commandId)
    assert receipt.status == 'applied', receipt
    undone = store.snapshot(pid)
    assert undone.generationSpecs[-1].currentResultId == result.id
    undone_result = next(entry for entry in undone.results if entry.id == result.id)
    undone_item = next(entry for entry in undone.canvasItems if entry.id == item.id)
    assert undone_result.feedback is None
    assert undone_item.binding.materialOverride == asset_ref(asset)

    _, receipt = execute(store, pid, 'history.redo', session,
        [ver('generation_spec', undone.generationSpecs[-1]), ver('result', undone_result),
         ver('canvas_item', undone_item)], targetCommandId=reject_receipt.commandId)
    assert receipt.status == 'applied', receipt
    redone = store.snapshot(pid)
    assert redone.generationSpecs[-1].currentResultId is None
    assert next(entry for entry in redone.results if entry.id == result.id).feedback.decision == 'rejected'
    assert next(entry for entry in redone.canvasItems if entry.id == item.id).binding.materialOverride is None


@pytest.mark.anyio
async def test_legacy_result_select_with_bound_override_keeps_immutable_commit_versions(project):
    store, pid, session = project
    spec_id, results = await generate_candidates(project, 2)
    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    _, receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec)], specId=spec_id, resultId=results[0].id)
    assert receipt.status == 'applied', receipt
    asset, item = materialize_override(store, pid, session, spec_id)
    assert item.binding.materialOverride == asset_ref(asset)
    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    before = store.snapshot(pid)

    receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec)], specId=spec_id, resultId=results[1].id)[1]
    assert receipt.status == 'rejected' and receipt.issues[0].code == 'revision_conflict'
    assert receipt.issues[0].message == 'Every changed object requires its current version'
    assert store.snapshot(pid) == before

    _, receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('canvas_item', item)], specId=spec_id, resultId=results[1].id)
    assert receipt.status == 'applied', receipt
    selected = store.snapshot(pid)
    assert spec_of(selected, spec_id).currentResultId == results[1].id
    selected_item = next(entry for entry in selected.canvasItems if entry.id == item.id)
    assert selected_item.binding.materialOverride is None
    assert all(entry.feedback is None for entry in selected.results)


@pytest.mark.anyio
async def test_batch_bound_item_reject_uses_immutable_commit_versions(project):
    store, pid, session = project
    spec_id, results = await generate_candidates(project, 1)
    result = results[0]
    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    _, receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec)], specId=spec_id, resultId=result.id)
    assert receipt.status == 'applied', receipt
    asset, item = materialize_override(store, pid, session, spec_id)
    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    stored = next(entry for entry in snapshot.results if entry.id == result.id)
    before = store.snapshot(pid)

    def reject(versions):
        return parse_command(dict(commandId=uuid4(), projectId=pid, type='creation.batch',
            expectedVersions=versions, payload=dict(operations=[dict(type='result.reject',
                payload=dict(specId=spec_id, resultId=result.id, reason={'code': 'blurry'}))])))

    rejected = store.execute(reject([ver('generation_spec', spec), ver('result', stored)]), session=session)
    assert rejected.status == 'rejected' and rejected.issues[0].code == 'revision_conflict'
    assert rejected.issues[0].message == 'Every changed object requires its current version'
    assert store.snapshot(pid) == before

    receipt = store.execute(reject(
        [ver('generation_spec', spec), ver('result', stored), ver('canvas_item', item)]), session=session)
    assert receipt.status == 'applied', receipt
    final = store.snapshot(pid)
    assert spec_of(final, spec_id).currentResultId is None
    final_item = next(entry for entry in final.canvasItems if entry.id == item.id)
    assert final_item.binding.materialOverride is None
    final_result = next(entry for entry in final.results if entry.id == result.id)
    assert final_result.feedback.decision == 'rejected' and final_result.feedback.reason.code == 'blurry'


@pytest.mark.anyio
async def test_result_reject_validates_versions_reasons_and_spec_ownership(project):
    store, pid, session = project
    spec_id, results = await generate_candidates(project, 1)
    result = results[0]
    with pytest.raises(ValidationError, match='version_required'):
        parse_command(dict(commandId=uuid4(), projectId=pid, type='result.reject',
            expectedVersions=[], payload=dict(specId=spec_id, resultId=result.id)))
    for reason in [{}, {'detail': 'missing code'}, {'code': 'unknown'}, {'code': 'poor_quality', 'detail': ''}]:
        snapshot = store.snapshot(pid)
        spec = next(s for s in snapshot.generationSpecs if s.id == spec_id)
        with pytest.raises(ValidationError):
            execute(store, pid, 'result.reject', session,
                [ver('generation_spec', spec), ver('result', result)], specId=spec_id, resultId=result.id, reason=reason)
    assert ResultSelect(specId=spec_id, resultId=result.id).model_dump(mode='json') == {
        'specId': str(spec_id), 'resultId': str(result.id),
    }
    other_spec = uuid4()
    receipt = send(store, pid, 'generationSpec.create', session=session,
        spec=dict(id=other_spec, projectId=pid, kind='text'))
    assert receipt.status == 'applied'
    snapshot = store.snapshot(pid)
    other = next(s for s in snapshot.generationSpecs if s.id == other_spec)
    _, receipt = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', other), ver('result', result)],
        specId=other_spec, resultId=result.id, reason={'code': 'other'})
    assert receipt.status == 'rejected'
    assert receipt.issues[0].code == 'invalid_input'
    assert store.snapshot(pid).results[0].feedback is None


@pytest.mark.anyio
async def test_locked_bound_item_blocks_result_select_and_reject(project):
    store, pid, session = project
    spec_id, results = await generate_candidates(project, 2)
    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    _, receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec)], specId=spec_id, resultId=results[0].id)
    assert receipt.status == 'applied', receipt
    snapshot = store.snapshot(pid)
    item = next(entry for entry in snapshot.canvasItems if entry.binding.role == 'generation'
                and entry.binding.objectRef.id == spec_id)
    assert send(store, pid, 'canvas.update', session=session,
        versions=[ver('canvas_item', item)], itemId=item.id, locked=True).status == 'applied'
    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    first = next(entry for entry in snapshot.results if entry.id == results[0].id)
    second = next(entry for entry in snapshot.results if entry.id == results[1].id)

    selected = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('result', second)],
        specId=spec_id, resultId=second.id, reason={'code': 'other'})[1]
    assert selected.status == 'rejected' and selected.issues[0].code == 'role_restricted'
    rejected = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', first)],
        specId=spec_id, resultId=first.id, reason={'code': 'poor_quality'})[1]
    assert rejected.status == 'rejected' and rejected.issues[0].code == 'role_restricted'
    unchanged = store.snapshot(pid)
    assert spec_of(unchanged, spec_id).currentResultId == results[0].id
    assert all(entry.feedback is None for entry in unchanged.results)
    assert await feedback(store, pid, spec_id) == {
        'specId': str(spec_id),
        'counts': [{'decision': 'adopted', 'reasonCode': None, 'count': 1}],
        'results': [{
            'specId': str(spec_id), 'jobId': str(first.jobId), 'resultId': str(first.id),
            'assetId': str(first.asset.assetId), 'role': 'primary', 'decision': 'adopted',
        }],
    }


def assert_version_required_issue(issue, kind, identity):
    assert issue.code == 'version_required'
    expected = contract_text('version_required',
        entries=f'{{"objectType":"{kind}","id":"{identity}","revision":REVISION}}',
        options=f'--expected-version {kind}:{identity}:REVISION')
    assert issue.message == expected
    assert len(issue.message) <= 500
    zh = contract_message('version_required', 'zh-CN', issue.message)
    assert zh is not None and '缺少本命令修改对象的当前版本' in zh
    assert f'--expected-version {kind}:{identity}:REVISION' in zh
    assert localized_error_for_language('zh-CN', chinese=issue.message, status=422, code='version_required') == zh


def test_batch_result_feedback_missing_versions_report_version_required(project):
    store, pid, session = project
    before = store.snapshot(pid)
    spec_id, result_id = uuid4(), uuid4()
    spec_version = {'objectType': 'generation_spec', 'id': spec_id, 'revision': 1}
    result_version = {'objectType': 'result', 'id': result_id, 'revision': 1}
    cases = [
        ('result.select', {'code': 'poor_quality'}, [spec_version], 'result', result_id),
        ('result.reject', {'code': 'blurry'}, [spec_version], 'result', result_id),
        ('result.select', {'code': 'poor_quality'}, [result_version], 'generation_spec', spec_id),
        ('result.select', {'code': 'poor_quality'}, [], 'generation_spec', spec_id),
        ('result.reject', None, [], 'generation_spec', spec_id),
    ]
    for kind, reason, versions, missing_kind, missing_id in cases:
        payload = dict(specId=spec_id, resultId=result_id)
        if reason is not None:
            payload['reason'] = reason
        command = parse_command(dict(commandId=uuid4(), projectId=pid, type='creation.batch',
            expectedVersions=versions, payload=dict(operations=[dict(type=kind, payload=payload)])))
        receipt = store.execute(command, session=session)
        assert receipt.status == 'rejected', receipt
        assert [issue.code for issue in receipt.issues] == ['version_required']
        issue = receipt.issues[0]
        assert issue.objectId == missing_id
        assert_version_required_issue(issue, missing_kind, missing_id)
        if not versions:
            assert str(result_id) not in issue.message
        assert store.snapshot(pid) == before


@pytest.mark.anyio
async def test_batch_result_feedback_retries_with_versions_then_applies(project):
    store, pid, session = project
    spec_id, results = await generate_candidates(project, 1)
    result = results[0]
    snapshot = store.snapshot(pid)
    spec = next(item for item in snapshot.generationSpecs if item.id == spec_id)
    before = store.snapshot(pid)

    def batch(kind, reason, versions):
        return parse_command(dict(
            commandId=uuid4(), projectId=pid, type='creation.batch', expectedVersions=versions,
            payload=dict(operations=[dict(type=kind, payload=dict(
                specId=spec_id, resultId=result.id, reason=reason))])))

    rejected = store.execute(batch('result.select', {'code': 'other', 'detail': 'Batch adoption'},
        [ver('generation_spec', spec)]), session=session)
    assert rejected.status == 'rejected'
    assert rejected.issues[0].code == 'version_required' and rejected.issues[0].objectId == result.id
    assert_version_required_issue(rejected.issues[0], 'result', result.id)
    assert store.snapshot(pid) == before

    receipt = store.execute(batch('result.select', {'code': 'other', 'detail': 'Batch adoption'},
        [ver('generation_spec', spec), ver('result', result)]), session=session)
    assert receipt.status == 'applied', receipt
    selected = store.snapshot(pid)
    assert spec_of(selected, spec_id).currentResultId == result.id
    payload = await feedback(store, pid, spec_id)
    assert payload['counts'] == [{'decision': 'adopted', 'reasonCode': 'other', 'count': 1}]
    detail, = payload['results']
    assert detail['reason'] == {'code': 'other', 'detail': 'Batch adoption'}
    assert (detail['resultId'], detail['jobId'], detail['assetId']) == (
        str(result.id), str(result.jobId), str(result.asset.assetId))

    spec = spec_of(selected, spec_id)
    stored = next(item for item in selected.results if item.id == result.id)
    rejected = store.execute(batch('result.reject', {'code': 'blurry', 'detail': 'Batch rejection'},
        [ver('generation_spec', spec)]), session=session)
    assert rejected.status == 'rejected'
    assert rejected.issues[0].code == 'version_required' and rejected.issues[0].objectId == result.id
    assert_version_required_issue(rejected.issues[0], 'result', result.id)
    assert store.snapshot(pid) == selected

    receipt = store.execute(batch('result.reject', {'code': 'blurry', 'detail': 'Batch rejection'},
        [ver('generation_spec', spec), ver('result', stored)]), session=session)
    assert receipt.status == 'applied', receipt
    rejected_state = store.snapshot(pid)
    assert spec_of(rejected_state, spec_id).currentResultId is None
    payload = await feedback(store, pid, spec_id)
    assert payload['counts'] == [{'decision': 'rejected', 'reasonCode': 'blurry', 'count': 1}]
    assert payload['results'][0]['reason'] == {'code': 'blurry', 'detail': 'Batch rejection'}


def turn_feedback(store, pid, turn_id):
    return CreationHistory(store).turn_result_feedback(pid, turn_id).model_dump(mode='json')


def assert_index_and_records(store, pid, turn_id, expected):
    from opendirector.infrastructure.creation_commit_log import HistoryBasis
    basis = store.history_basis(pid)
    assert basis.index is not None
    assert turn_feedback(store, pid, turn_id) == expected
    original_basis, original_records = store.history_basis, store.records
    def records_only(project_id):
        basis = original_basis(project_id)
        return HistoryBasis(basis.head, basis.path, None, original_records(project_id), basis.version)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(store, 'history_basis', records_only)
        assert turn_feedback(store, pid, turn_id) == expected


@pytest.mark.anyio
async def test_turn_result_feedback_tracks_latest_effective_reason_and_undo(project):
    store, pid, session = project
    turn = uuid4()
    spec_id, results = await generate_candidates(project, 4, turn_id=turn)
    other_spec, other_results = await generate_candidates(project, 1)
    assert turn_feedback(store, pid, turn) == {'turnId': str(turn), 'results': []}

    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r0 = next(item for item in snapshot.results if item.id == results[0].id)
    _, receipt = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', r0)],
        specId=spec_id, resultId=r0.id, reason={'code': 'poor_quality', 'detail': 'Too soft'})
    assert receipt.status == 'applied', receipt
    payload = turn_feedback(store, pid, turn)
    assert payload['summary'] == {
        'decision': 'rejected', 'reason': {'code': 'poor_quality', 'detail': 'Too soft'},
        'specId': str(spec_id), 'jobId': str(r0.jobId), 'resultId': str(r0.id),
    }
    assert [row['resultId'] for row in payload['results']] == [str(r0.id)]

    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r1 = next(item for item in snapshot.results if item.id == results[1].id)
    execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', r1)],
        specId=spec_id, resultId=r1.id, reason={'code': 'ignored_instruction'})
    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r2 = next(item for item in snapshot.results if item.id == results[2].id)
    _, receipt = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', r2)],
        specId=spec_id, resultId=r2.id)
    assert receipt.status == 'applied', receipt
    payload = turn_feedback(store, pid, turn)
    assert payload['summary']['decision'] == 'rejected'
    assert payload['summary']['resultId'] == str(r2.id)
    assert 'reason' not in payload['summary']
    assert [row['resultId'] for row in payload['results']] == [str(r.id) for r in (r0, r1, r2)]
    assert 'reason' not in payload['results'][-1]

    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r3 = next(item for item in snapshot.results if item.id == results[3].id)
    _, reject_r3 = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', r3)],
        specId=spec_id, resultId=r3.id, reason={'code': 'blurry'})
    assert reject_r3.status == 'applied', reject_r3
    assert turn_feedback(store, pid, turn)['summary']['reason'] == {'code': 'blurry'}

    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r3 = next(item for item in snapshot.results if item.id == results[3].id)
    _, undo = execute(store, pid, 'history.undo', session,
        [ver('generation_spec', spec), ver('result', r3)], targetCommandId=reject_r3.commandId)
    assert undo.status == 'applied', undo
    undone = turn_feedback(store, pid, turn)
    assert undone['summary']['resultId'] == str(r2.id) and 'reason' not in undone['summary']
    assert len(undone['results']) == 3

    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    restored = next(item for item in snapshot.results if item.id == results[3].id)
    _, redo = execute(store, pid, 'history.redo', session,
        [ver('generation_spec', spec), ver('result', restored)], targetCommandId=reject_r3.commandId)
    assert redo.status == 'applied', redo
    assert turn_feedback(store, pid, turn)['summary']['reason'] == {'code': 'blurry'}

    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r1 = next(item for item in snapshot.results if item.id == results[1].id)
    _, select_r1 = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('result', r1)],
        specId=spec_id, resultId=r1.id, reason={'code': 'other', 'detail': 'Best match'})
    assert select_r1.status == 'applied', select_r1
    adopted = turn_feedback(store, pid, turn)
    assert adopted['summary'] == {
        'decision': 'adopted', 'reason': {'code': 'other', 'detail': 'Best match'},
        'specId': str(spec_id), 'jobId': str(r1.jobId), 'resultId': str(r1.id),
    }
    rows = {row['resultId']: row for row in adopted['results']}
    assert rows[str(r1.id)]['decision'] == 'adopted'
    assert rows[str(r1.id)]['reason'] == {'code': 'other', 'detail': 'Best match'}
    assert rows[str(r3.id)]['decision'] == 'rejected' and rows[str(r3.id)]['reason'] == {'code': 'blurry'}
    assert str(other_results[0].id) not in rows

    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r1 = next(item for item in snapshot.results if item.id == results[1].id)
    _, reject_r1 = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', r1)],
        specId=spec_id, resultId=r1.id, reason={'code': 'unable_to_generate'})
    assert reject_r1.status == 'applied', reject_r1
    rejected_adopted = turn_feedback(store, pid, turn)
    assert rejected_adopted['summary'] == {
        'decision': 'rejected', 'reason': {'code': 'unable_to_generate'},
        'specId': str(spec_id), 'jobId': str(r1.jobId), 'resultId': str(r1.id),
    }

    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r0 = next(item for item in snapshot.results if item.id == results[0].id)
    _, legacy_select = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec)], specId=spec_id, resultId=r0.id)
    assert legacy_select.status == 'applied', legacy_select
    unreasoned = turn_feedback(store, pid, turn)
    assert unreasoned['summary'] == {
        'decision': 'adopted', 'specId': str(spec_id), 'jobId': str(r0.jobId), 'resultId': str(r0.id),
    }
    rows = {row['resultId']: row for row in unreasoned['results']}
    assert rows[str(r0.id)]['decision'] == 'adopted' and 'reason' not in rows[str(r0.id)]
    assert rows[str(r1.id)]['decision'] == 'rejected'

    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r1 = next(item for item in snapshot.results if item.id == results[1].id)
    _, reasoned_select = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('result', r1)],
        specId=spec_id, resultId=r1.id, reason={'code': 'poor_quality', 'detail': 'Earlier pick'})
    assert reasoned_select.status == 'applied', reasoned_select
    reasoned = turn_feedback(store, pid, turn)
    assert reasoned['summary']['resultId'] == str(r1.id)
    assert reasoned['summary']['reason'] == {'code': 'poor_quality', 'detail': 'Earlier pick'}

    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r0 = next(item for item in snapshot.results if item.id == results[0].id)
    _, legacy_select = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec)], specId=spec_id, resultId=r0.id)
    assert legacy_select.status == 'applied', legacy_select
    unreasoned = turn_feedback(store, pid, turn)
    assert unreasoned['summary'] == {
        'decision': 'adopted', 'specId': str(spec_id), 'jobId': str(r0.jobId), 'resultId': str(r0.id),
    }
    rows = {row['resultId']: row for row in unreasoned['results']}
    assert rows[str(r0.id)]['decision'] == 'adopted' and 'reason' not in rows[str(r0.id)]
    assert rows[str(r1.id)]['decision'] == 'adopted'
    assert rows[str(r1.id)]['reason'] == {'code': 'poor_quality', 'detail': 'Earlier pick'}

    snapshot = store.snapshot(pid)
    other_spec = spec_of(snapshot, other_spec)
    other_result = next(item for item in snapshot.results if item.id == other_results[0].id)
    _, other_reject = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', other_spec), ver('result', other_result)],
        specId=other_spec.id, resultId=other_result.id, reason={'code': 'too_slow'})
    assert other_reject.status == 'applied', other_reject
    assert turn_feedback(store, pid, turn) == unreasoned


@pytest.mark.anyio
async def test_turn_result_feedback_batches_multiple_specs_and_read_only_route(project, monkeypatch):
    from fastapi.testclient import TestClient
    from opendirector_api.main import create_app

    store, pid, session = project
    turn = uuid4()
    spec1, results1 = await generate_candidates(project, 1, turn_id=turn)
    spec2, results2 = await generate_candidates(project, 1, turn_id=turn)
    snapshot = store.snapshot(pid)
    s1, s2 = spec_of(snapshot, spec1), spec_of(snapshot, spec2)
    r1 = next(item for item in snapshot.results if item.id == results1[0].id)
    r2 = next(item for item in snapshot.results if item.id == results2[0].id)
    batch = parse_command(dict(
        commandId=uuid4(), projectId=pid, type='creation.batch',
        expectedVersions=[ver('generation_spec', s1), ver('result', r1),
                          ver('generation_spec', s2), ver('result', r2)],
        payload=dict(operations=[
            dict(type='result.reject', payload=dict(specId=spec1, resultId=r1.id, reason={'code': 'poor_quality'})),
            dict(type='result.reject', payload=dict(specId=spec2, resultId=r2.id,
                reason={'code': 'too_slow', 'detail': 'Slow render'})),
        ])))
    receipt = store.execute(batch, session=session)
    assert receipt.status == 'applied', receipt
    expected = {
        'turnId': str(turn),
        'summary': {'decision': 'rejected', 'reason': {'code': 'too_slow', 'detail': 'Slow render'},
                    'specId': str(spec2), 'jobId': str(r2.jobId), 'resultId': str(r2.id)},
        'results': [
            {'specId': str(spec1), 'jobId': str(r1.jobId), 'resultId': str(r1.id),
             'assetId': str(r1.asset.assetId), 'role': 'primary', 'decision': 'rejected',
             'reason': {'code': 'poor_quality'}},
            {'specId': str(spec2), 'jobId': str(r2.jobId), 'resultId': str(r2.id),
             'assetId': str(r2.asset.assetId), 'role': 'primary', 'decision': 'rejected',
             'reason': {'code': 'too_slow', 'detail': 'Slow render'}},
        ],
    }
    assert turn_feedback(store, pid, turn) == expected

    client = TestClient(create_app(store.local), headers={'X-OpenDirector-Request': '1'})
    url = f'/api/creation/projects/{pid}/assistant/turns/{turn}/result-feedback'
    before = sorted((f.name, f.stat().st_mtime_ns) for f in store.local.root.rglob('commits/*.json'))
    cursor = store.snapshot(pid).eventCursor
    response = client.get(url)
    assert response.status_code == 200, response.text
    assert response.json() == expected
    unknown_turn = uuid4()
    assert client.get(url.replace(str(turn), str(unknown_turn))).json() == {
        'turnId': str(unknown_turn), 'results': [],
    }
    missing = client.get(f'/api/creation/projects/{uuid4()}/assistant/turns/{turn}/result-feedback')
    assert missing.status_code == 404 and missing.json()['code']
    assert sorted((f.name, f.stat().st_mtime_ns) for f in store.local.root.rglob('commits/*.json')) == before
    assert store.snapshot(pid).eventCursor == cursor

    original_basis = store.history_basis
    original_records = store.records

    def indexed(project_id):
        basis = original_basis(project_id)
        assert basis.index is not None
        return basis

    monkeypatch.setattr(store, 'history_basis', indexed)
    monkeypatch.setattr(store, 'records', lambda *_: (_ for _ in ()).throw(AssertionError('full scan')))
    assert turn_feedback(store, pid, turn) == expected

    monkeypatch.setattr(store, 'records', original_records)
    from opendirector.infrastructure.creation_commit_log import HistoryBasis

    def records_only(project_id):
        basis = original_basis(project_id)
        return HistoryBasis(basis.head, basis.path, None, original_records(project_id), basis.version)

    monkeypatch.setattr(store, 'history_basis', records_only)
    assert turn_feedback(store, pid, turn) == expected


@pytest.mark.anyio
async def test_turn_result_feedback_handles_auto_adoption_without_reason(project):
    store, pid, session = project
    turn = uuid4()
    spec_id, results = await generate_candidates(project, 1, turn_id=turn, adoption_policy='if_current')
    snapshot = store.snapshot(pid)
    result = results[0]
    assert spec_of(snapshot, spec_id).currentResultId == result.id
    assert next(job for job in snapshot.jobs if job.id == result.jobId).adopted
    assert result.feedback is None
    expected = {
        'turnId': str(turn),
        'summary': {'decision': 'adopted', 'specId': str(spec_id),
                    'jobId': str(result.jobId), 'resultId': str(result.id)},
        'results': [{'specId': str(spec_id), 'jobId': str(result.jobId), 'resultId': str(result.id),
                     'assetId': str(result.asset.assetId), 'role': 'primary', 'decision': 'adopted'}],
    }
    assert turn_feedback(store, pid, turn) == expected

    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    current = next(item for item in snapshot.results if item.id == result.id)
    _, reject = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', current)],
        specId=spec_id, resultId=result.id, reason={'code': 'too_slow'})
    assert reject.status == 'applied', reject
    rejected = turn_feedback(store, pid, turn)
    assert rejected['summary'] == {
        'decision': 'rejected', 'reason': {'code': 'too_slow'},
        'specId': str(spec_id), 'jobId': str(result.jobId), 'resultId': str(result.id),
    }


@pytest.mark.anyio
async def test_turn_result_feedback_uses_current_adoption_before_superseded_feedback(project):
    store, pid, session = project
    turn = uuid4()
    spec_id, results = await generate_candidates(project, 2, turn_id=turn)
    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r0 = next(item for item in snapshot.results if item.id == results[0].id)
    _, select_r0 = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('result', r0)],
        specId=spec_id, resultId=r0.id, reason={'code': 'ignored_instruction', 'detail': 'First pick'})
    assert select_r0.status == 'applied', select_r0
    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r1 = next(item for item in snapshot.results if item.id == results[1].id)
    _, select_r1 = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('result', r1)],
        specId=spec_id, resultId=r1.id, reason={'code': 'poor_quality', 'detail': 'Second pick'})
    assert select_r1.status == 'applied', select_r1
    superseded = turn_feedback(store, pid, turn)
    assert superseded['summary']['resultId'] == str(r1.id)
    assert superseded['summary']['reason'] == {'code': 'poor_quality', 'detail': 'Second pick'}
    rows = {row['resultId']: row for row in superseded['results']}
    assert rows[str(r0.id)]['decision'] == 'adopted'
    assert rows[str(r0.id)]['reason'] == {'code': 'ignored_instruction', 'detail': 'First pick'}

    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r1 = next(item for item in snapshot.results if item.id == results[1].id)
    _, reject_r1 = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', r1)],
        specId=spec_id, resultId=r1.id, reason={'code': 'blurry', 'detail': 'Too blurred'})
    assert reject_r1.status == 'applied', reject_r1
    rejected = turn_feedback(store, pid, turn)
    assert rejected['summary'] == {
        'decision': 'rejected', 'reason': {'code': 'blurry', 'detail': 'Too blurred'},
        'specId': str(spec_id), 'jobId': str(r1.jobId), 'resultId': str(r1.id),
    }
    rows = {row['resultId']: row for row in rejected['results']}
    assert rows[str(r0.id)]['decision'] == 'adopted'
    assert rows[str(r1.id)]['decision'] == 'rejected'


@pytest.mark.anyio
async def test_turn_result_feedback_unreasoned_reselection_drops_stale_adoption_reason(project):
    store, pid, session = project
    turn = uuid4()
    spec_id, results = await generate_candidates(project, 2, turn_id=turn)
    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r0 = next(item for item in snapshot.results if item.id == results[0].id)
    _, first = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('result', r0)],
        specId=spec_id, resultId=r0.id, reason={'code': 'other', 'detail': 'Initial pick'})
    assert first.status == 'applied', first
    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r1 = next(item for item in snapshot.results if item.id == results[1].id)
    _, middle = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec)], specId=spec_id, resultId=r1.id)
    assert middle.status == 'applied', middle
    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    _, reselect = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec)], specId=spec_id, resultId=r0.id)
    assert reselect.status == 'applied', reselect
    stored = store.snapshot(pid)
    stored_feedback = next(item for item in stored.results if item.id == r0.id).feedback
    assert stored_feedback.decision == 'adopted'
    assert stored_feedback.reason.code == 'other' and stored_feedback.reason.detail == 'Initial pick'
    derived = turn_feedback(store, pid, turn)
    assert derived == {
        'turnId': str(turn),
        'summary': {'decision': 'adopted', 'specId': str(spec_id),
                    'jobId': str(r0.jobId), 'resultId': str(r0.id)},
        'results': [{'specId': str(spec_id), 'jobId': str(r0.jobId), 'resultId': str(r0.id),
                     'assetId': str(r0.asset.assetId), 'role': 'primary', 'decision': 'adopted'}],
    }
    stored_query = await feedback(store, pid, spec_id)
    assert stored_query['results'][0]['reason'] == {'code': 'other', 'detail': 'Initial pick'}

    spec = spec_of(stored, spec_id)
    receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec)], specId=spec_id, resultId=r0.id)[1]
    assert receipt.status == 'noop', receipt
    assert turn_feedback(store, pid, turn) == derived

    _, reasoned = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('result', next(item for item in stored.results if item.id == r0.id))],
        specId=spec_id, resultId=r0.id, reason={'code': 'other', 'detail': 'Second pick'})
    assert reasoned.status == 'applied', reasoned
    chosen = turn_feedback(store, pid, turn)
    assert chosen['summary']['reason'] == {'code': 'other', 'detail': 'Second pick'}
    assert chosen['results'][0]['reason'] == {'code': 'other', 'detail': 'Second pick'}
    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec)], specId=spec_id, resultId=r0.id)[1]
    assert receipt.status == 'noop', receipt
    assert turn_feedback(store, pid, turn) == chosen

    r1 = next(item for item in snapshot.results if item.id == results[1].id)
    _, select_r1 = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('result', r1)],
        specId=spec_id, resultId=r1.id, reason={'code': 'too_slow'})
    assert select_r1.status == 'applied', select_r1
    selected_r1 = turn_feedback(store, pid, turn)
    assert selected_r1['summary']['resultId'] == str(r1.id)
    assert selected_r1['summary']['reason'] == {'code': 'too_slow'}

    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r1 = next(item for item in snapshot.results if item.id == r1.id)
    _, undo_r1 = execute(store, pid, 'history.undo', session,
        [ver('generation_spec', spec), ver('result', r1)],
        targetCommandId=select_r1.commandId)
    assert undo_r1.status == 'applied', undo_r1
    assert spec_of(store.snapshot(pid), spec_id).currentResultId == r0.id
    assert turn_feedback(store, pid, turn) == chosen

    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r1 = next(item for item in snapshot.results if item.id == r1.id)
    _, redo_r1 = execute(store, pid, 'history.redo', session,
        [ver('generation_spec', spec), ver('result', r1)],
        targetCommandId=select_r1.commandId)
    assert redo_r1.status == 'applied', redo_r1
    assert turn_feedback(store, pid, turn) == selected_r1

    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    _, final_reselect = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec)], specId=spec_id, resultId=r0.id)
    assert final_reselect.status == 'applied', final_reselect
    cleared_expected = {
        'turnId': str(turn),
        'summary': {'decision': 'adopted', 'specId': str(spec_id),
                    'jobId': str(r0.jobId), 'resultId': str(r0.id)},
        'results': [
            {'specId': str(spec_id), 'jobId': str(r0.jobId), 'resultId': str(r0.id),
             'assetId': str(r0.asset.assetId), 'role': 'primary', 'decision': 'adopted'},
            {'specId': str(spec_id), 'jobId': str(r1.jobId), 'resultId': str(r1.id),
             'assetId': str(r1.asset.assetId), 'role': 'primary', 'decision': 'adopted',
             'reason': {'code': 'too_slow'}},
        ],
    }
    assert_index_and_records(store, pid, turn, cleared_expected)

    assert send(store, pid, 'asset.writeText', session=session, name='unused.md', text='unused').status == 'applied'
    asset = store.snapshot(pid).assets[-1]
    preview = CreationHistory(store).delete_preview(pid, [asset.id], True)
    assert preview['canDelete'], preview
    before_delete = store.snapshot(pid)
    delete_receipt = store.execute(parse_command(dict(
        commandId=uuid4(), projectId=pid, type='asset.delete',
        expectedVersions=[ver('asset', asset)], expectedPreview=preview['fingerprint'],
        payload=dict(assetIds=[asset.id], clearHistory=preview['clearsAllUndoRedo']),
    )), session=session)
    assert delete_receipt.status == 'applied', delete_receipt
    assert store.snapshot(pid).undoClearedThrough == before_delete.eventCursor
    assert_index_and_records(store, pid, turn, cleared_expected)
    reopened = CreationProjects(LocalProjects(store.local.repository))
    assert CreationHistory(reopened).turn_result_feedback(pid, turn).model_dump(mode='json') == cleared_expected


@pytest.mark.anyio
async def test_turn_result_feedback_ignores_noop_batch_select_and_tracks_effective_ops(project):
    store, pid, session = project
    turn = uuid4()
    spec_id, results = await generate_candidates(project, 2, turn_id=turn)
    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r0 = next(item for item in snapshot.results if item.id == results[0].id)
    _, adopt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('result', r0)],
        specId=spec_id, resultId=r0.id, reason={'code': 'other', 'detail': 'Stable reason'})
    assert adopt.status == 'applied', adopt
    snapshot = store.snapshot(pid)
    spec = spec_of(snapshot, spec_id)
    r0 = next(item for item in snapshot.results if item.id == results[0].id)
    item = next(entry for entry in snapshot.canvasItems
                if entry.binding.role == 'generation' and entry.binding.objectRef.id == spec_id)
    original_position = item.position
    expected_reason = {
        'turnId': str(turn),
        'summary': {'decision': 'adopted', 'reason': {'code': 'other', 'detail': 'Stable reason'},
                    'specId': str(spec_id), 'jobId': str(r0.jobId), 'resultId': str(r0.id)},
        'results': [{'specId': str(spec_id), 'jobId': str(r0.jobId), 'resultId': str(r0.id),
                     'assetId': str(r0.asset.assetId), 'role': 'primary', 'decision': 'adopted',
                     'reason': {'code': 'other', 'detail': 'Stable reason'}}],
    }

    batch1 = parse_command(dict(
        commandId=uuid4(), projectId=pid, type='creation.batch',
        expectedVersions=[ver('generation_spec', spec), ver('result', r0), ver('canvas_item', item)],
        payload=dict(operations=[
            dict(type='result.select', payload=dict(specId=spec_id, resultId=r0.id)),
            dict(type='canvas.move', payload=dict(items=[
                dict(itemId=item.id, position=dict(x=77, y=33))])),
        ])))
    receipt1 = store.execute(batch1, session=session)
    assert receipt1.status == 'applied', receipt1.issues
    moved = store.snapshot(pid)
    assert spec_of(moved, spec_id).currentResultId == r0.id
    moved_item = next(entry for entry in moved.canvasItems if entry.id == item.id)
    assert moved_item.position.x == 77 and moved_item.position.y == 33
    basis = store.history_basis(pid)
    assert basis.index is not None and basis.index.entries[0].feedback == ()
    assert_index_and_records(store, pid, turn, expected_reason)

    spec = spec_of(moved, spec_id)
    r0_now = next(entry for entry in moved.results if entry.id == r0.id)
    _, undo1 = execute(store, pid, 'history.undo', session,
        [ver('generation_spec', spec), ver('result', r0_now), ver('canvas_item', moved_item)],
        targetCommandId=batch1.commandId)
    assert undo1.status == 'applied', undo1
    undone1 = store.snapshot(pid)
    restored_item = next(entry for entry in undone1.canvasItems if entry.id == item.id)
    assert restored_item.position == original_position
    assert spec_of(undone1, spec_id).currentResultId == r0.id
    assert_index_and_records(store, pid, turn, expected_reason)

    spec = spec_of(undone1, spec_id)
    r0_now = next(entry for entry in undone1.results if entry.id == r0.id)
    _, redo1 = execute(store, pid, 'history.redo', session,
        [ver('generation_spec', spec), ver('result', r0_now), ver('canvas_item', restored_item)],
        targetCommandId=batch1.commandId)
    assert redo1.status == 'applied', redo1
    redone1 = store.snapshot(pid)
    redone_item = next(entry for entry in redone1.canvasItems if entry.id == item.id)
    assert redone_item.position.x == 77 and redone_item.position.y == 33
    assert_index_and_records(store, pid, turn, expected_reason)

    spec = spec_of(redone1, spec_id)
    r0_now = next(entry for entry in redone1.results if entry.id == r0.id)
    r1_now = next(entry for entry in redone1.results if entry.id == results[1].id)
    batch2 = parse_command(dict(
        commandId=uuid4(), projectId=pid, type='creation.batch',
        expectedVersions=[ver('generation_spec', spec), ver('result', r0_now), ver('result', r1_now),
                          ver('canvas_item', redone_item)],
        payload=dict(operations=[
            dict(type='result.select', payload=dict(specId=spec_id, resultId=r0.id)),
            dict(type='canvas.move', payload=dict(items=[
                dict(itemId=item.id, position=dict(x=12, y=34))])),
            dict(type='result.select', payload=dict(specId=spec_id, resultId=r1_now.id,
                reason={'code': 'too_slow', 'detail': 'Batch pick'})),
        ])))
    receipt2 = store.execute(batch2, session=session)
    assert receipt2.status == 'applied', receipt2
    mixed = store.snapshot(pid)
    assert spec_of(mixed, spec_id).currentResultId == r1_now.id
    mixed_item = next(entry for entry in mixed.canvasItems if entry.id == item.id)
    assert mixed_item.position.x == 12 and mixed_item.position.y == 34
    basis = store.history_basis(pid)
    assert basis.index is not None
    assert [entry.result_id for entry in basis.index.entries[0].feedback] == [r1_now.id]
    mixed_expected = {
        'turnId': str(turn),
        'summary': {'decision': 'adopted', 'reason': {'code': 'too_slow', 'detail': 'Batch pick'},
                    'specId': str(spec_id), 'jobId': str(r1_now.jobId), 'resultId': str(r1_now.id)},
        'results': [
            {'specId': str(spec_id), 'jobId': str(r0.jobId), 'resultId': str(r0.id),
             'assetId': str(r0.asset.assetId), 'role': 'primary', 'decision': 'adopted',
             'reason': {'code': 'other', 'detail': 'Stable reason'}},
            {'specId': str(spec_id), 'jobId': str(r1_now.jobId), 'resultId': str(r1_now.id),
             'assetId': str(r1_now.asset.assetId), 'role': 'primary', 'decision': 'adopted',
             'reason': {'code': 'too_slow', 'detail': 'Batch pick'}},
        ],
    }
    assert_index_and_records(store, pid, turn, mixed_expected)

    spec = spec_of(mixed, spec_id)
    r0_now = next(entry for entry in mixed.results if entry.id == r0.id)
    r1_now = next(entry for entry in mixed.results if entry.id == r1_now.id)
    _, undo2 = execute(store, pid, 'history.undo', session,
        [ver('generation_spec', spec), ver('result', r0_now), ver('result', r1_now),
         ver('canvas_item', mixed_item)], targetCommandId=batch2.commandId)
    assert undo2.status == 'applied', undo2
    undone2 = store.snapshot(pid)
    assert spec_of(undone2, spec_id).currentResultId == r0.id
    undone_item = next(entry for entry in undone2.canvasItems if entry.id == item.id)
    assert undone_item.position.x == 77 and undone_item.position.y == 33
    assert_index_and_records(store, pid, turn, expected_reason)

    spec = spec_of(undone2, spec_id)
    r0_now = next(entry for entry in undone2.results if entry.id == r0.id)
    r1_now = next(entry for entry in undone2.results if entry.id == r1_now.id)
    _, redo2 = execute(store, pid, 'history.redo', session,
        [ver('generation_spec', spec), ver('result', r0_now), ver('result', r1_now),
         ver('canvas_item', undone_item)], targetCommandId=batch2.commandId)
    assert redo2.status == 'applied', redo2
    assert_index_and_records(store, pid, turn, mixed_expected)
