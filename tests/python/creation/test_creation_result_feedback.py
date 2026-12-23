import asyncio
from uuid import uuid4

from pydantic import ValidationError
import pytest

from opendirector.application.creation.creation_canvas import CreationCanvas, asset_ref
from opendirector.domain.creation.commands import ResultFeedbackQuery, ResultSelect, parse_command
from opendirector.domain.creation.validation import ContractError
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects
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


async def generate_candidates(project, count):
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
                             originItemId=item.id, adoptionPolicy='candidate_only')))
            receipt = await runner.execute(command, session=session)
            assert receipt.status == 'accepted', receipt
            await asyncio.wait_for(runner.wait_for_job(pid, receipt.jobIds[0]), 5)
    finally:
        await runner.close()
    snapshot = store.snapshot(pid)
    assert len(snapshot.results) == count and all(result.role == 'primary' for result in snapshot.results)
    assert all(job.status == 'succeeded' and not job.adopted for job in snapshot.jobs)
    assert snapshot.generationSpecs[-1].currentResultId is None
    return spec.id, snapshot.results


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
    assert rejected.rejected and rejected.rejectionReason.code == 'ignored_instruction'
    assert rejected.rejectionReason.detail == 'Ignored the crop request'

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
    assert unreasoned.rejected and unreasoned.rejectionReason is None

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
    assert adopted.adoptionReason.code == 'other' and adopted.adoptionReason.detail == 'Best match'
    assert not adopted.rejected and adopted.rejectionReason is None
    assert next(result for result in snapshot.results if result.id == results[0].id).rejected

    feedback = CreationCanvas(store).query_snapshot(ResultFeedbackQuery(
        type='result.feedback', queryId=uuid4(), projectId=pid, specId=spec_id))
    assert (feedback['total'], feedback['adopted'], feedback['rejected'], feedback['undecided']) == (4, 1, 3, 0)
    assert {entry['reason']: (entry['adopted'], entry['rejected']) for entry in feedback['byReason']} == {
        None: (0, 1), 'ignored_instruction': (0, 1), 'poor_quality': (0, 1), 'other': (1, 0),
    }
    rows = {row['resultId']: row for row in feedback['results']}
    assert list(rows) == [str(result.id) for result in snapshot.results]
    for result in snapshot.results:
        row = rows[str(result.id)]
        assert row['specId'] == str(spec_id) and row['jobId'] == str(result.jobId)
        assert row['assetId'] == str(result.asset.assetId) and row['assetRevision'] == result.asset.revision
        job = next(job for job in snapshot.jobs if job.id == result.jobId)
        assert job.status == 'succeeded' and str(job.id) == row['jobId']
    assert rows[str(results[3].id)]['adoptionReason'] == {'code': 'other', 'detail': 'Best match'}
    assert rows[str(results[0].id)]['rejectionReason'] == {'code': 'ignored_instruction', 'detail': 'Ignored the crop request'}
    assert rows[str(results[2].id)]['rejectionReason'] is None

    _, receipt = execute(store, pid, 'history.undo', session,
        [ver('generation_spec', spec), ver('result', adopted)], targetCommandId=adopt.commandId)
    assert receipt.status == 'applied', receipt
    undone = store.snapshot(pid)
    assert undone.generationSpecs[-1].currentResultId is None
    restored = next(result for result in undone.results if result.id == results[3].id)
    assert restored.adoptionReason is None and not restored.rejected
    feedback = CreationCanvas(store).query_snapshot(ResultFeedbackQuery(
        type='result.feedback', queryId=uuid4(), projectId=pid, specId=spec_id))
    assert (feedback['adopted'], feedback['rejected'], feedback['undecided']) == (0, 3, 1)

    spec = undone.generationSpecs[-1]
    _, receipt = execute(store, pid, 'history.redo', session,
        [ver('generation_spec', spec), ver('result', restored)], targetCommandId=adopt.commandId)
    assert receipt.status == 'applied', receipt
    redone = store.snapshot(pid)
    assert redone.generationSpecs[-1].currentResultId == results[3].id
    adopted = next(result for result in redone.results if result.id == results[3].id)
    assert adopted.adoptionReason.code == 'other'

    spec = redone.generationSpecs[-1]
    items = [ver('canvas_item', item) for item in redone.canvasItems
             if item.binding.objectRef is not None and item.binding.objectRef.id == spec_id]
    _, reject_receipt = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', adopted), *items],
        specId=spec_id, resultId=results[3].id, reason={'code': 'blurry_image'})
    assert reject_receipt.status == 'applied', reject_receipt
    final = store.snapshot(pid)
    assert final.generationSpecs[-1].currentResultId is None
    rejected_adopted = next(result for result in final.results if result.id == results[3].id)
    assert rejected_adopted.rejected and rejected_adopted.rejectionReason.code == 'blurry_image'
    assert rejected_adopted.adoptionReason is None
    feedback = CreationCanvas(store).query_snapshot(ResultFeedbackQuery(
        type='result.feedback', queryId=uuid4(), projectId=pid, specId=spec_id))
    assert (feedback['adopted'], feedback['rejected'], feedback['undecided']) == (0, 4, 0)

    final_spec = final.generationSpecs[-1]
    _, receipt = execute(store, pid, 'history.undo', session,
        [ver('generation_spec', final_spec), ver('result', rejected_adopted), *items],
        targetCommandId=reject_receipt.commandId)
    assert receipt.status == 'applied', receipt
    undone_reject = store.snapshot(pid)
    assert undone_reject.generationSpecs[-1].currentResultId == results[3].id
    restored_adopted = next(result for result in undone_reject.results if result.id == results[3].id)
    assert not restored_adopted.rejected and restored_adopted.rejectionReason is None
    assert restored_adopted.adoptionReason.code == 'other'
    feedback = CreationCanvas(store).query_snapshot(ResultFeedbackQuery(
        type='result.feedback', queryId=uuid4(), projectId=pid, specId=spec_id))
    assert (feedback['adopted'], feedback['rejected'], feedback['undecided']) == (1, 3, 0)

    _, receipt = execute(store, pid, 'history.redo', session,
        [ver('generation_spec', undone_reject.generationSpecs[-1]), ver('result', restored_adopted), *items],
        targetCommandId=reject_receipt.commandId)
    assert receipt.status == 'applied', receipt
    redone_reject = store.snapshot(pid)
    assert redone_reject.generationSpecs[-1].currentResultId is None
    redone_result = next(result for result in redone_reject.results if result.id == results[3].id)
    assert redone_result.rejected and redone_result.rejectionReason.code == 'blurry_image'
    assert CreationProjects(LocalProjects(store.local.repository)).snapshot(pid) == redone_reject


@pytest.mark.anyio
async def test_result_select_clears_stale_adoption_reason_and_requires_changed_versions(project):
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
    first = next(result for result in snapshot.results if result.id == results[0].id)
    second = next(result for result in snapshot.results if result.id == results[1].id)
    assert first.adoptionReason.code == 'poor_quality'
    receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('result', second)],
        specId=spec_id, resultId=second.id)[1]
    assert receipt.status == 'rejected' and receipt.issues[0].code == 'version_required'
    unchanged = store.snapshot(pid)
    assert unchanged.generationSpecs[-1].currentResultId == results[0].id
    assert next(result for result in unchanged.results if result.id == results[0].id).adoptionReason.code == 'poor_quality'

    _, receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('result', second), ver('result', first)],
        specId=spec_id, resultId=second.id)
    assert receipt.status == 'applied', receipt
    snapshot = store.snapshot(pid)
    assert snapshot.generationSpecs[-1].currentResultId == results[1].id
    first = next(result for result in snapshot.results if result.id == results[0].id)
    second = next(result for result in snapshot.results if result.id == results[1].id)
    assert first.adoptionReason is None and not first.rejected
    assert second.adoptionReason is None and not second.rejected
    feedback = CreationCanvas(store).query_snapshot(ResultFeedbackQuery(
        type='result.feedback', queryId=uuid4(), projectId=pid, specId=spec_id))
    assert (feedback['total'], feedback['adopted'], feedback['rejected'], feedback['undecided']) == (2, 1, 0, 1)
    assert feedback['byReason'] == [{'reason': None, 'adopted': 1, 'rejected': 0}]
    assert all(row['adoptionReason'] is None for row in feedback['results'])

    spec = snapshot.generationSpecs[-1]
    _, receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('result', second)],
        specId=spec_id, resultId=second.id, reason={'code': 'other'})
    assert receipt.status == 'applied', receipt
    snapshot = store.snapshot(pid)
    spec = snapshot.generationSpecs[-1]
    second = next(result for result in snapshot.results if result.id == second.id)
    assert second.adoptionReason.code == 'other'
    _, receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('result', second)],
        specId=spec_id, resultId=second.id)
    assert receipt.status == 'applied', receipt
    reselected = store.snapshot(pid)
    assert reselected.generationSpecs[-1].currentResultId == results[1].id
    assert next(result for result in reselected.results if result.id == results[1].id).adoptionReason is None


@pytest.mark.anyio
async def test_result_select_rejected_result_without_reason_requires_result_version(project):
    store, pid, session = project
    spec_id, results = await generate_candidates(project, 1)
    snapshot = store.snapshot(pid)
    spec = next(s for s in snapshot.generationSpecs if s.id == spec_id)
    result = results[0]
    _, receipt = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', result)],
        specId=spec_id, resultId=result.id, reason={'code': 'poor_quality'})
    assert receipt.status == 'applied', receipt
    snapshot = store.snapshot(pid)
    spec = snapshot.generationSpecs[-1]
    result = next(item for item in snapshot.results if item.id == result.id)
    receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec)], specId=spec_id, resultId=result.id)[1]
    assert receipt.status == 'rejected' and receipt.issues[0].code == 'version_required'
    still = store.snapshot(pid)
    assert still.generationSpecs[-1].currentResultId is None
    assert next(item for item in still.results if item.id == result.id).rejected

    _, receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec), ver('result', result)],
        specId=spec_id, resultId=result.id)
    assert receipt.status == 'applied', receipt
    selected = store.snapshot(pid)
    assert selected.generationSpecs[-1].currentResultId == result.id
    chosen = next(item for item in selected.results if item.id == result.id)
    assert not chosen.rejected and chosen.rejectionReason is None and chosen.adoptionReason is None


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
    assert send(store, pid, 'asset.writeText', session=session, name='override.md', text='override').status == 'applied'
    asset = store.snapshot(pid).assets[-1]
    snapshot = store.snapshot(pid)
    item = next(item for item in snapshot.canvasItems if item.binding.role == 'generation'
                and item.binding.objectRef.id == spec_id)
    assert send(store, pid, 'canvas.materialize', session=session, versions=[ver('canvas_item', item)],
        itemId=item.id, asset=asset_ref(asset), discardGenerationDraft=True).status == 'applied'
    snapshot = store.snapshot(pid)
    spec = next(s for s in snapshot.generationSpecs if s.id == spec_id)
    result = next(entry for entry in snapshot.results if entry.id == result.id)
    item = next(entry for entry in snapshot.canvasItems if entry.id == item.id)
    assert item.binding.materialOverride == asset_ref(asset)

    receipt = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', result)],
        specId=spec_id, resultId=result.id, reason={'code': 'poor_quality'})[1]
    assert receipt.status == 'rejected' and receipt.issues[0].code == 'version_required'
    unchanged = store.snapshot(pid)
    assert unchanged.generationSpecs[-1].currentResultId == result.id
    assert not next(entry for entry in unchanged.results if entry.id == result.id).rejected
    assert next(entry for entry in unchanged.canvasItems if entry.id == item.id).binding.materialOverride is not None

    _, reject_receipt = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', result), ver('canvas_item', item)],
        specId=spec_id, resultId=result.id, reason={'code': 'poor_quality'})
    assert reject_receipt.status == 'applied', reject_receipt
    rejected = store.snapshot(pid)
    assert rejected.generationSpecs[-1].currentResultId is None
    rejected_result = next(entry for entry in rejected.results if entry.id == result.id)
    rejected_item = next(entry for entry in rejected.canvasItems if entry.id == item.id)
    assert rejected_result.rejected and rejected_result.rejectionReason.code == 'poor_quality'
    assert rejected_item.binding.materialOverride is None

    _, receipt = execute(store, pid, 'history.undo', session,
        [ver('generation_spec', rejected.generationSpecs[-1]), ver('result', rejected_result),
         ver('canvas_item', rejected_item)], targetCommandId=reject_receipt.commandId)
    assert receipt.status == 'applied', receipt
    undone = store.snapshot(pid)
    assert undone.generationSpecs[-1].currentResultId == result.id
    undone_result = next(entry for entry in undone.results if entry.id == result.id)
    undone_item = next(entry for entry in undone.canvasItems if entry.id == item.id)
    assert not undone_result.rejected and undone_result.rejectionReason is None
    assert undone_item.binding.materialOverride == asset_ref(asset)

    _, receipt = execute(store, pid, 'history.redo', session,
        [ver('generation_spec', undone.generationSpecs[-1]), ver('result', undone_result),
         ver('canvas_item', undone_item)], targetCommandId=reject_receipt.commandId)
    assert receipt.status == 'applied', receipt
    redone = store.snapshot(pid)
    assert redone.generationSpecs[-1].currentResultId is None
    assert next(entry for entry in redone.results if entry.id == result.id).rejected
    assert next(entry for entry in redone.canvasItems if entry.id == item.id).binding.materialOverride is None


@pytest.mark.anyio
async def test_result_select_without_reason_keeps_existing_semantics(project):
    store, pid, session = project
    spec_id, results = await generate_candidates(project, 2)
    spec_id, result_id = spec_id, results[0].id
    assert ResultSelect(specId=spec_id, resultId=result_id).model_dump(mode='json') == {
        'specId': str(spec_id), 'resultId': str(result_id),
    }
    snapshot = store.snapshot(pid)
    spec = next(s for s in snapshot.generationSpecs if s.id == spec_id)
    _, receipt = execute(store, pid, 'result.select', session,
        [ver('generation_spec', spec)], specId=spec_id, resultId=result_id)
    assert receipt.status == 'applied', receipt
    snapshot = store.snapshot(pid)
    assert snapshot.generationSpecs[-1].currentResultId == result_id
    selected = next(result for result in snapshot.results if result.id == result_id)
    assert selected.model_dump(mode='json').keys() == {
        'id', 'projectId', 'revision', 'specId', 'jobId', 'asset', 'inputFingerprint', 'role',
    }
    feedback = CreationCanvas(store).query_snapshot(ResultFeedbackQuery(
        type='result.feedback', queryId=uuid4(), projectId=pid))
    assert (feedback['total'], feedback['adopted'], feedback['rejected'], feedback['undecided']) == (2, 1, 0, 1)
    assert feedback['byReason'] == [{'reason': None, 'adopted': 1, 'rejected': 0}]
    assert feedback['results'][0]['adoptionReason'] is None


@pytest.mark.anyio
async def test_result_reject_validates_versions_reasons_and_spec_ownership(project):
    store, pid, session = project
    spec_id, results = await generate_candidates(project, 1)
    result = results[0]
    with pytest.raises(ValidationError, match='version_required'):
        parse_command(dict(commandId=uuid4(), projectId=pid, type='result.reject',
            expectedVersions=[], payload=dict(specId=spec_id, resultId=result.id)))
    for reason in [{}, {'detail': '   '}, {'code': 'unknown'}]:
        snapshot = store.snapshot(pid)
        spec = next(s for s in snapshot.generationSpecs if s.id == spec_id)
        with pytest.raises(ValidationError):
            execute(store, pid, 'result.reject', session,
                [ver('generation_spec', spec), ver('result', result)], specId=spec_id, resultId=result.id, reason=reason)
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
    assert not store.snapshot(pid).results[0].rejected

    with pytest.raises(ContractError) as failure:
        CreationCanvas(store).query_snapshot(ResultFeedbackQuery(
            type='result.feedback', queryId=uuid4(), projectId=pid, specId=uuid4()))
    assert failure.value.issue.code == 'missing_object'
