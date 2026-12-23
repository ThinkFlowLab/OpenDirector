import asyncio
from uuid import uuid4

from pydantic import ValidationError
import pytest

from opendirector.application.creation.creation_canvas import CreationCanvas
from opendirector.domain.creation.commands import ResultFeedbackQuery, ResultSelect, parse_command
from opendirector.domain.creation.validation import ContractError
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
    _, receipt = execute(store, pid, 'result.reject', session,
        [ver('generation_spec', spec), ver('result', adopted), *items],
        specId=spec_id, resultId=results[3].id, reason={'code': 'blurry_image'})
    assert receipt.status == 'applied', receipt
    final = store.snapshot(pid)
    assert final.generationSpecs[-1].currentResultId is None
    rejected_adopted = next(result for result in final.results if result.id == results[3].id)
    assert rejected_adopted.rejected and rejected_adopted.rejectionReason.code == 'blurry_image'
    assert rejected_adopted.adoptionReason is None
    feedback = CreationCanvas(store).query_snapshot(ResultFeedbackQuery(
        type='result.feedback', queryId=uuid4(), projectId=pid, specId=spec_id))
    assert (feedback['adopted'], feedback['rejected'], feedback['undecided']) == (0, 4, 0)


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
