"""Result adoption/rejection reasons, aggregation and compatibility."""
from io import BytesIO
from uuid import UUID, uuid4

import asyncio
import pytest
from PIL import Image
from pydantic import ValidationError

from opendirector.agent.command_help import COMMANDS as AGENT_COMMANDS
from opendirector.agent.tools import QUERY_TYPES
from opendirector.application.creation.creation_canvas import CreationCanvas
from opendirector.application.creation.creation_generation import CreationGeneration
from opendirector.domain.creation.base import digest
from opendirector.domain.creation.commands import ResultFeedbackQuery, command_fingerprint, parse_command
from opendirector.domain.creation.contract_messages import contract_message, contract_text
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.integrations.providers import GeneratedArtifact
from opendirector_api.localization import localized_error_for_language
from test_creation_canvas_service import make_project_case, media, send, ver
from test_creation_generation_service import Provider, anyio_backend  # noqa: F401


pytestmark = pytest.mark.cpu


class ImageProvider(Provider):
    async def generate_all(self, config, task, submitted, *, result_ready=None, recovery_cache=None):
        self.calls.append(task)
        output = BytesIO()
        Image.new('RGB', (32, 24), 'red').save(output, 'PNG')
        return (GeneratedArtifact('png', output.getvalue()),)


async def generated(project):
    store, pid, session = project
    configs = ModelConfigs(store.local.repository)
    config = configs.save('image', 'http://127.0.0.1:12345/v1', 'test-image', '',
        connection_type='self_hosted', protocol='openai', auth_mode='none')
    target, spec = media(project, 'image')
    changed = spec.model_copy(update={'prompt': 'A red square', 'modelConfigId': UUID(config['id'])})
    assert send(store, pid, 'generationSpec.update', session=session,
        versions=[ver('generation_spec', spec)], spec=changed).status == 'applied'
    provider = ImageProvider()
    runner = CreationGeneration(store, configs, provider)
    return runner, provider


async def submit_result(project, runner, adoption_policy='if_current'):
    store, pid, session = project
    snapshot = store.snapshot(pid)
    spec = snapshot.generationSpecs[-1]
    target = next(item for item in snapshot.canvasItems if (
        item.binding.role == 'generation' and item.binding.objectRef.id == spec.id) or (
        item.binding.role == 'empty' and item.binding.draftSpec is not None and item.binding.draftSpec.id == spec.id))
    command = parse_command(dict(commandId=uuid4(), projectId=pid, type='generation.submit',
        expectedVersions=[ver('generation_spec', spec), ver('canvas_item', target)],
        payload=dict(specId=spec.id, expectedSpecRevision=spec.revision, originItemId=target.id,
                         adoptionPolicy=adoption_policy)))
    receipt = await runner.execute(command, session=session)
    assert receipt.status == 'accepted', receipt
    await asyncio.wait_for(asyncio.gather(*(job.future for job in list(runner.jobs.values()))), 15)
    snapshot = store.snapshot(pid)
    job = snapshot.jobs[-1]
    assert job.status == 'succeeded' and job.asset is not None
    result = next(result for result in snapshot.results if result.jobId == job.id and result.role == 'primary')
    return result, job


async def feedback(store, pid, spec_id=None):
    query = ResultFeedbackQuery(type='result.feedback', queryId=uuid4(), projectId=pid, specId=spec_id)
    return await CreationCanvas(store).query(query)


def assert_version_required_issue(issue, kind, identity):
    assert issue.code == 'version_required'
    expected = contract_text('version_required',
        entries=f'{{"objectType":"{kind}","id":"{identity}","revision":REVISION}}',
        options=f'--expected-version {kind}:{identity}:REVISION')
    assert issue.message == expected
    assert len(issue.message) <= 500
    assert f'--expected-version {kind}:{identity}:REVISION' in issue.message
    zh = contract_message('version_required', 'zh-CN', issue.message)
    assert zh is not None
    assert '缺少本命令修改对象的当前版本' in zh
    assert f'--expected-version {kind}:{identity}:REVISION' in zh
    assert localized_error_for_language('zh-CN', chinese=issue.message, status=422, code='version_required') == zh


@pytest.mark.anyio
async def test_result_select_without_reason_keeps_legacy_contract_and_replay(tmp_path):
    project = make_project_case(tmp_path)
    store, pid, session = project
    runner, provider = await generated(project)
    try:
        first, _ = await submit_result(project, runner)
        second, _ = await submit_result(project, runner, 'candidate_only')
        snapshot = store.snapshot(pid)
        spec = snapshot.generationSpecs[-1]
        assert spec.currentResultId == first.id
        assert second.feedback is None and first.feedback is None

        legacy = dict(commandId=uuid4(), projectId=pid, type='result.select',
            expectedVersions=[ver('generation_spec', spec)],
            payload=dict(specId=spec.id, resultId=second.id))
        command = parse_command(legacy)
        rendered = command.model_dump(mode='json')
        assert rendered['payload'] == {'specId': str(spec.id), 'resultId': str(second.id)}
        assert 'reason' not in rendered['payload']
        with_none = parse_command({**legacy, 'payload': {**legacy['payload'], 'reason': None}})
        assert with_none.model_dump(mode='json') == rendered
        assert command_fingerprint(with_none) == command_fingerprint(command) == digest(command)
        assert command.required_versions() == [('generation_spec', spec.id)]

        receipt = store.execute(command, session=session)
        assert receipt.status == 'applied', receipt
        assert store.execute(command, session=session) == receipt
        selected = store.snapshot(pid)
        assert selected.generationSpecs[-1].currentResultId == second.id
        assert selected.results == snapshot.results
        assert selected.results[-1].revision == 1
        payload = await feedback(store, pid)
        assert payload['counts'] == [{'decision': 'adopted', 'reasonCode': None, 'count': 1}]
        detail, = payload['results']
        assert detail['resultId'] == str(second.id) and detail['decision'] == 'adopted'
        assert 'reason' not in detail
        assert len(provider.calls) == 2
    finally:
        await runner.close()


@pytest.mark.anyio
async def test_result_select_reason_requires_result_version_and_persists_feedback(tmp_path):
    project = make_project_case(tmp_path)
    store, pid, session = project
    runner, _ = await generated(project)
    try:
        result, job = await submit_result(project, runner)
        snapshot = store.snapshot(pid)
        spec = snapshot.generationSpecs[-1]
        with pytest.raises(ValidationError, match='expectedVersions'):
            parse_command(dict(commandId=uuid4(), projectId=pid, type='result.select',
                expectedVersions=[ver('generation_spec', spec)],
                payload=dict(specId=spec.id, resultId=result.id, reason=dict(code='poor_quality'))))
        command = parse_command(dict(commandId=uuid4(), projectId=pid, type='result.select',
            expectedVersions=[ver('generation_spec', spec), ver('result', result)],
            payload=dict(specId=spec.id, resultId=result.id,
                         reason=dict(code='poor_quality', detail='Composition drifted from the reference'))))
        receipt = store.execute(command, session=session)
        assert receipt.status == 'applied', receipt
        updated = store.snapshot(pid)
        stored = next(r for r in updated.results if r.id == result.id)
        assert stored.jobId == job.id and stored.asset == result.asset
        assert stored.feedback is not None
        assert stored.feedback.decision == 'adopted'
        assert stored.feedback.reason.code == 'poor_quality'
        assert stored.feedback.reason.detail == 'Composition drifted from the reference'
        payload = await feedback(store, pid, spec.id)
        assert payload['counts'] == [{'decision': 'adopted', 'reasonCode': 'poor_quality', 'count': 1}]
        detail, = payload['results']
        assert (detail['jobId'], detail['resultId'], detail['assetId']) == (
            str(job.id), str(result.id), str(result.asset.assetId))
        assert detail['reason'] == {'code': 'poor_quality', 'detail': 'Composition drifted from the reference'}
    finally:
        await runner.close()


@pytest.mark.anyio
async def test_result_reject_current_clears_adoption_and_unbinds_canvas(tmp_path):
    project = make_project_case(tmp_path)
    store, pid, session = project
    runner, _ = await generated(project)
    try:
        adopted, _ = await submit_result(project, runner)
        candidate, _ = await submit_result(project, runner, 'candidate_only')
        before = store.snapshot(pid)
        spec = before.generationSpecs[-1]
        item = next(item for item in before.canvasItems if item.binding.role == 'generation')
        assert spec.currentResultId == adopted.id
        crop_id = uuid4()
        crop = dict(id=crop_id, projectId=pid, kind='image_crop',
            data=dict(source=adopted.asset.model_dump(mode='json'), width=32, height=24, options={}))
        attached = send(store, pid, 'creation.batch', session=session,
            versions=[ver('canvas_item', item)],
            operations=[dict(type='editor.create', payload=dict(document=crop)),
                        dict(type='canvas.attachEditor', payload=dict(itemId=item.id, editorId=crop_id))])
        assert attached.status == 'applied', attached
        before = store.snapshot(pid)
        spec = before.generationSpecs[-1]
        item = next(i for i in before.canvasItems if i.id == item.id)
        assert [editor.kind for editor in item.editors] == ['image_crop']

        # Rejecting a non-current candidate records its reason without clearing adoption.
        candidate_command = parse_command(dict(commandId=uuid4(), projectId=pid, type='result.reject',
            expectedVersions=[ver('generation_spec', spec), ver('result', candidate)],
            payload=dict(specId=spec.id, resultId=candidate.id, reason=dict(code='blurry', detail='Soft edges'))))
        assert store.execute(candidate_command, session=session).status == 'applied'
        after_candidate = store.snapshot(pid)
        assert after_candidate.generationSpecs[-1].currentResultId == adopted.id
        assert [editor.kind for editor in next(i for i in after_candidate.canvasItems if i.id == item.id).editors] == ['image_crop']
        candidate_now = next(r for r in after_candidate.results if r.id == candidate.id)
        assert candidate_now.feedback.decision == 'rejected' and candidate_now.feedback.reason.code == 'blurry'

        # Rejecting the currently adopted result also clears adoption and unbinds editors.
        spec = after_candidate.generationSpecs[-1]
        item = next(i for i in after_candidate.canvasItems if i.id == item.id)
        current_command = parse_command(dict(commandId=uuid4(), projectId=pid, type='result.reject',
            expectedVersions=[ver('generation_spec', spec), ver('result', adopted), ver('canvas_item', item)],
            payload=dict(specId=spec.id, resultId=adopted.id,
                         reason=dict(code='ignored_reference', detail='Did not match the supplied image'))))
        receipt = store.execute(current_command, session=session)
        assert receipt.status == 'applied', receipt
        rejected = store.snapshot(pid)
        assert rejected.generationSpecs[-1].currentResultId is None
        assert next(i for i in rejected.canvasItems if i.id == item.id).editors == ()
        adopted_now = next(r for r in rejected.results if r.id == adopted.id)
        assert adopted_now.feedback.decision == 'rejected'
        assert adopted_now.feedback.reason.code == 'ignored_reference'
        assert adopted_now.jobId == adopted.jobId and adopted_now.asset == adopted.asset

        # Explicit rejection without a reason is still recorded.
        spec = rejected.generationSpecs[-1]
        adopted_now = next(r for r in rejected.results if r.id == adopted.id)
        plain = parse_command(dict(commandId=uuid4(), projectId=pid, type='result.reject',
            expectedVersions=[ver('generation_spec', spec), ver('result', adopted_now)],
            payload=dict(specId=spec.id, resultId=adopted.id)))
        assert store.execute(plain, session=session).status == 'applied'
        plain_result = next(r for r in store.snapshot(pid).results if r.id == adopted.id)
        assert plain_result.feedback.decision == 'rejected' and plain_result.feedback.reason is None
    finally:
        await runner.close()


@pytest.mark.anyio
async def test_result_feedback_aggregates_rejections_then_adoption(tmp_path):
    project = make_project_case(tmp_path)
    store, pid, session = project
    runner, _ = await generated(project)
    try:
        results, jobs = [], []
        for index in range(4):
            result, job = await submit_result(project, runner, 'if_current' if index == 0 else 'candidate_only')
            results.append(result)
            jobs.append(job)
        snapshot = store.snapshot(pid)
        spec = snapshot.generationSpecs[-1]
        current = next(r for r in snapshot.results if r.id == spec.currentResultId)
        assert current.id == results[0].id
        reasons = [
            dict(code='poor_quality', detail='Wrong lighting'),
            dict(code='blurry', detail='Out of focus'),
            dict(code='duplicate_content', detail='Same as the previous shot'),
        ]
        for result, reason in zip(results[:3], reasons):
            target = next(r for r in store.snapshot(pid).results if r.id == result.id)
            spec = store.snapshot(pid).generationSpecs[-1]
            command = parse_command(dict(commandId=uuid4(), projectId=pid, type='result.reject',
                expectedVersions=[ver('generation_spec', spec), ver('result', target)],
                payload=dict(specId=spec.id, resultId=result.id, reason=reason)))
            receipt = store.execute(command, session=session)
            assert receipt.status == 'applied', receipt
        spec = store.snapshot(pid).generationSpecs[-1]
        chosen = next(r for r in store.snapshot(pid).results if r.id == results[3].id)
        select = parse_command(dict(commandId=uuid4(), projectId=pid, type='result.select',
            expectedVersions=[ver('generation_spec', spec), ver('result', chosen)],
            payload=dict(specId=spec.id, resultId=results[3].id,
                         reason=dict(code='other', detail='Best match for the brief'))))
        assert store.execute(select, session=session).status == 'applied'

        payload = await feedback(store, pid, spec.id)
        assert payload['counts'] == [
            {'decision': 'adopted', 'reasonCode': 'other', 'count': 1},
            {'decision': 'rejected', 'reasonCode': 'blurry', 'count': 1},
            {'decision': 'rejected', 'reasonCode': 'duplicate_content', 'count': 1},
            {'decision': 'rejected', 'reasonCode': 'poor_quality', 'count': 1},
        ]
        by_result = {entry['resultId']: entry for entry in payload['results']}
        assert set(by_result) == {str(result.id) for result in results}
        for result, job in zip(results, jobs):
            entry = by_result[str(result.id)]
            assert entry['specId'] == str(spec.id)
            assert entry['jobId'] == str(job.id)
            assert entry['assetId'] == str(result.asset.assetId)
            assert entry['role'] == 'primary'
        assert by_result[str(results[0].id)]['decision'] == 'rejected'
        assert by_result[str(results[0].id)]['reason'] == reasons[0]
        assert by_result[str(results[3].id)]['decision'] == 'adopted'
        assert by_result[str(results[3].id)]['reason'] == {'code': 'other', 'detail': 'Best match for the brief'}

        other_spec, _ = media(project, 'image')
        filtered = await feedback(store, pid, other_spec.id)
        assert filtered == {'specId': str(other_spec.id), 'counts': [], 'results': []}
        assert 'result.feedback' in QUERY_TYPES
        assert 'result.reject' in AGENT_COMMANDS
    finally:
        await runner.close()


@pytest.mark.anyio
async def test_result_reject_and_select_undo_restores_feedback_and_adoption(tmp_path):
    project = make_project_case(tmp_path)
    store, pid, session = project
    runner, _ = await generated(project)
    try:
        first, _ = await submit_result(project, runner)
        second, _ = await submit_result(project, runner, 'candidate_only')
        before_select = store.snapshot(pid)
        spec = before_select.generationSpecs[-1]
        assert spec.currentResultId == first.id
        select = parse_command(dict(commandId=uuid4(), projectId=pid, type='result.select',
            expectedVersions=[ver('generation_spec', spec), ver('result', second)],
            payload=dict(specId=spec.id, resultId=second.id, reason=dict(code='other', detail='Preferred'))))
        assert store.execute(select, session=session).status == 'applied'
        selected = store.snapshot(pid)
        assert selected.generationSpecs[-1].currentResultId == second.id
        assert next(r for r in selected.results if r.id == second.id).feedback.reason.detail == 'Preferred'
        undo_select = send(store, pid, 'history.undo', session=session,
            versions=[ver('generation_spec', selected.generationSpecs[-1]),
                      ver('result', next(r for r in selected.results if r.id == second.id))],
            targetCommandId=select.commandId)
        assert undo_select.status == 'applied', undo_select
        undone = store.snapshot(pid)
        assert undone.generationSpecs[-1].currentResultId == first.id
        assert next(r for r in undone.results if r.id == second.id).feedback is None

        # Undo/redo of rejecting the current result restores both the result feedback and canvas binding.
        item = next(item for item in undone.canvasItems if item.binding.role == 'generation')
        crop_id = uuid4()
        crop = dict(id=crop_id, projectId=pid, kind='image_crop',
            data=dict(source=first.asset.model_dump(mode='json'), width=32, height=24, options={}))
        assert send(store, pid, 'creation.batch', session=session, versions=[ver('canvas_item', item)],
            operations=[dict(type='editor.create', payload=dict(document=crop)),
                        dict(type='canvas.attachEditor', payload=dict(itemId=item.id, editorId=crop_id))]).status == 'applied'
        before_reject = store.snapshot(pid)
        spec = before_reject.generationSpecs[-1]
        item = next(i for i in before_reject.canvasItems if i.id == item.id)
        result = next(r for r in before_reject.results if r.id == first.id)
        reject = parse_command(dict(commandId=uuid4(), projectId=pid, type='result.reject',
            expectedVersions=[ver('generation_spec', spec), ver('result', result), ver('canvas_item', item)],
            payload=dict(specId=spec.id, resultId=first.id, reason=dict(code='text_error', detail='Misspelled title'))))
        assert store.execute(reject, session=session).status == 'applied'
        rejected = store.snapshot(pid)
        assert rejected.generationSpecs[-1].currentResultId is None
        assert next(i for i in rejected.canvasItems if i.id == item.id).editors == ()
        assert next(r for r in rejected.results if r.id == first.id).feedback.reason.code == 'text_error'
        undo_reject = send(store, pid, 'history.undo', session=session,
            versions=[ver('generation_spec', rejected.generationSpecs[-1]),
                      ver('result', next(r for r in rejected.results if r.id == first.id)),
                      ver('canvas_item', next(i for i in rejected.canvasItems if i.id == item.id))],
            targetCommandId=reject.commandId)
        assert undo_reject.status == 'applied', undo_reject
        restored = store.snapshot(pid)
        assert restored.generationSpecs[-1].currentResultId == first.id
        assert next(r for r in restored.results if r.id == first.id).feedback is None
        assert [editor.kind for editor in next(i for i in restored.canvasItems if i.id == item.id).editors] == ['image_crop']
        redo_reject = send(store, pid, 'history.redo', session=session,
            versions=[ver('generation_spec', restored.generationSpecs[-1]),
                      ver('result', next(r for r in restored.results if r.id == first.id)),
                      ver('canvas_item', next(i for i in restored.canvasItems if i.id == item.id))],
            targetCommandId=reject.commandId)
        assert redo_reject.status == 'applied', redo_reject
        redone = store.snapshot(pid)
        assert redone.generationSpecs[-1].currentResultId is None
        assert next(r for r in redone.results if r.id == first.id).feedback.decision == 'rejected'
        assert next(i for i in redone.canvasItems if i.id == item.id).editors == ()
    finally:
        await runner.close()


def test_batch_result_feedback_missing_versions_report_version_required(tmp_path):
    project = make_project_case(tmp_path)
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
async def test_batch_result_feedback_missing_result_version_rejected_then_applied(tmp_path):
    project = make_project_case(tmp_path)
    store, pid, session = project
    runner, _ = await generated(project)
    try:
        result, job = await submit_result(project, runner)
        before = store.snapshot(pid)
        spec = before.generationSpecs[-1]

        missing_select = parse_command(dict(commandId=uuid4(), projectId=pid, type='creation.batch',
            expectedVersions=[ver('generation_spec', spec)],
            payload=dict(operations=[dict(type='result.select',
                payload=dict(specId=spec.id, resultId=result.id,
                             reason=dict(code='other', detail='Batch adoption')))])))
        rejected = store.execute(missing_select, session=session)
        assert rejected.status == 'rejected', rejected
        assert [issue.code for issue in rejected.issues] == ['version_required']
        assert rejected.issues[0].objectId == result.id
        assert_version_required_issue(rejected.issues[0], 'result', result.id)
        assert store.snapshot(pid) == before

        select = parse_command(dict(commandId=uuid4(), projectId=pid, type='creation.batch',
            expectedVersions=[ver('generation_spec', spec), ver('result', result)],
            payload=dict(operations=[dict(type='result.select',
                payload=dict(specId=spec.id, resultId=result.id,
                             reason=dict(code='other', detail='Batch adoption')))])))
        receipt = store.execute(select, session=session)
        assert receipt.status == 'applied', receipt
        selected = store.snapshot(pid)
        assert selected.generationSpecs[-1].currentResultId == result.id
        stored = next(r for r in selected.results if r.id == result.id)
        assert stored.feedback.decision == 'adopted'
        assert stored.feedback.reason.model_dump(mode='json') == {'code': 'other', 'detail': 'Batch adoption'}
        payload = await feedback(store, pid, spec.id)
        assert payload['counts'] == [{'decision': 'adopted', 'reasonCode': 'other', 'count': 1}]
        detail, = payload['results']
        assert detail['decision'] == 'adopted'
        assert detail['reason'] == {'code': 'other', 'detail': 'Batch adoption'}
        assert (detail['resultId'], detail['jobId'], detail['assetId']) == (
            str(result.id), str(job.id), str(result.asset.assetId))

        spec = selected.generationSpecs[-1]
        stored = next(r for r in selected.results if r.id == result.id)
        missing_reject = parse_command(dict(commandId=uuid4(), projectId=pid, type='creation.batch',
            expectedVersions=[ver('generation_spec', spec)],
            payload=dict(operations=[dict(type='result.reject',
                payload=dict(specId=spec.id, resultId=result.id,
                             reason=dict(code='blurry', detail='Batch rejection')))])))
        rejected = store.execute(missing_reject, session=session)
        assert rejected.status == 'rejected', rejected
        assert [issue.code for issue in rejected.issues] == ['version_required']
        assert rejected.issues[0].objectId == result.id
        assert_version_required_issue(rejected.issues[0], 'result', result.id)
        assert store.snapshot(pid) == selected

        reject = parse_command(dict(commandId=uuid4(), projectId=pid, type='creation.batch',
            expectedVersions=[ver('generation_spec', spec), ver('result', stored)],
            payload=dict(operations=[dict(type='result.reject',
                payload=dict(specId=spec.id, resultId=result.id,
                             reason=dict(code='blurry', detail='Batch rejection')))])))
        receipt = store.execute(reject, session=session)
        assert receipt.status == 'applied', receipt
        rejected_state = store.snapshot(pid)
        assert rejected_state.generationSpecs[-1].currentResultId is None
        stored = next(r for r in rejected_state.results if r.id == result.id)
        assert stored.feedback.decision == 'rejected'
        assert stored.feedback.reason.model_dump(mode='json') == {'code': 'blurry', 'detail': 'Batch rejection'}
        payload = await feedback(store, pid, spec.id)
        assert payload['counts'] == [{'decision': 'rejected', 'reasonCode': 'blurry', 'count': 1}]
        detail, = payload['results']
        assert detail['decision'] == 'rejected'
        assert detail['reason'] == {'code': 'blurry', 'detail': 'Batch rejection'}
        assert (detail['resultId'], detail['jobId'], detail['assetId']) == (
            str(result.id), str(job.id), str(result.asset.assetId))
    finally:
        await runner.close()


@pytest.mark.anyio
async def test_result_reject_then_no_reason_select_reconciles_feedback_and_history(tmp_path):
    project = make_project_case(tmp_path)
    store, pid, session = project
    runner, _ = await generated(project)
    try:
        result, job = await submit_result(project, runner)
        rejected_before = store.snapshot(pid)
        spec = rejected_before.generationSpecs[-1]
        reject = parse_command(dict(commandId=uuid4(), projectId=pid, type='result.reject',
            expectedVersions=[ver('generation_spec', spec), ver('result', result)],
            payload=dict(specId=spec.id, resultId=result.id,
                         reason=dict(code='poor_quality', detail='Wrong tone'))))
        assert store.execute(reject, session=session).status == 'applied'
        rejected = store.snapshot(pid)
        assert rejected.generationSpecs[-1].currentResultId is None
        stored = next(r for r in rejected.results if r.id == result.id)
        assert stored.feedback.decision == 'rejected'
        payload = await feedback(store, pid, spec.id)
        assert payload['counts'] == [{'decision': 'rejected', 'reasonCode': 'poor_quality', 'count': 1}]
        assert payload['results'][0]['decision'] == 'rejected'

        spec = rejected.generationSpecs[-1]
        select = parse_command(dict(commandId=uuid4(), projectId=pid, type='result.select',
            expectedVersions=[ver('generation_spec', spec)],
            payload=dict(specId=spec.id, resultId=result.id)))
        assert 'reason' not in select.model_dump(mode='json')['payload']
        assert select.required_versions() == [('generation_spec', spec.id)]
        assert store.execute(select, session=session).status == 'applied'
        selected = store.snapshot(pid)
        assert selected.generationSpecs[-1].currentResultId == result.id
        stored = next(r for r in selected.results if r.id == result.id)
        assert stored.feedback.decision == 'rejected'  # Legacy select still writes no ResultVersion.
        payload = await feedback(store, pid)
        assert payload['counts'] == [{'decision': 'adopted', 'reasonCode': None, 'count': 1}]
        detail, = payload['results']
        assert (detail['resultId'], detail['jobId'], detail['assetId']) == (
            str(result.id), str(job.id), str(result.asset.assetId))
        assert detail['decision'] == 'adopted' and 'reason' not in detail

        undo = send(store, pid, 'history.undo', session=session,
            versions=[ver('generation_spec', selected.generationSpecs[-1])],
            targetCommandId=select.commandId)
        assert undo.status == 'applied', undo
        undone = store.snapshot(pid)
        assert undone.generationSpecs[-1].currentResultId is None
        payload = await feedback(store, pid, spec.id)
        assert payload['counts'] == [{'decision': 'rejected', 'reasonCode': 'poor_quality', 'count': 1}]
        assert payload['results'][0]['reason'] == {'code': 'poor_quality', 'detail': 'Wrong tone'}

        redo = send(store, pid, 'history.redo', session=session,
            versions=[ver('generation_spec', undone.generationSpecs[-1])],
            targetCommandId=select.commandId)
        assert redo.status == 'applied', redo
        redone = store.snapshot(pid)
        assert redone.generationSpecs[-1].currentResultId == result.id
        payload = await feedback(store, pid, spec.id)
        assert payload['counts'] == [{'decision': 'adopted', 'reasonCode': None, 'count': 1}]
        assert payload['results'][0]['decision'] == 'adopted'

        spec = redone.generationSpecs[-1]
        selected_result = next(r for r in redone.results if r.id == result.id)
        select_reason = parse_command(dict(commandId=uuid4(), projectId=pid, type='result.select',
            expectedVersions=[ver('generation_spec', spec), ver('result', selected_result)],
            payload=dict(specId=spec.id, resultId=result.id,
                         reason=dict(code='other', detail='Actually fits'))))
        assert store.execute(select_reason, session=session).status == 'applied'
        payload = await feedback(store, pid, spec.id)
        assert payload['counts'] == [{'decision': 'adopted', 'reasonCode': 'other', 'count': 1}]
        assert payload['results'][0]['reason'] == {'code': 'other', 'detail': 'Actually fits'}

        current = store.snapshot(pid)
        spec = current.generationSpecs[-1]
        selected_result = next(r for r in current.results if r.id == result.id)
        reject_again = parse_command(dict(commandId=uuid4(), projectId=pid, type='result.reject',
            expectedVersions=[ver('generation_spec', spec), ver('result', selected_result)],
            payload=dict(specId=spec.id, resultId=result.id, reason=dict(code='blurry'))))
        assert store.execute(reject_again, session=session).status == 'applied'
        rejected_again = store.snapshot(pid)
        assert rejected_again.generationSpecs[-1].currentResultId is None
        payload = await feedback(store, pid, spec.id)
        assert payload['counts'] == [{'decision': 'rejected', 'reasonCode': 'blurry', 'count': 1}]
        assert payload['results'][0]['reason'] == {'code': 'blurry'}

        spec = rejected_again.generationSpecs[-1]
        rejected_result = next(r for r in rejected_again.results if r.id == result.id)
        reject_third = parse_command(dict(commandId=uuid4(), projectId=pid, type='result.reject',
            expectedVersions=[ver('generation_spec', spec), ver('result', rejected_result)],
            payload=dict(specId=spec.id, resultId=result.id,
                         reason=dict(code='too_slow', detail='Took too long'))))
        assert store.execute(reject_third, session=session).status == 'applied'
        payload = await feedback(store, pid, spec.id)
        assert payload['counts'] == [{'decision': 'rejected', 'reasonCode': 'too_slow', 'count': 1}]
        assert payload['results'][0]['reason'] == {'code': 'too_slow', 'detail': 'Took too long'}

        other_spec, _ = media(project, 'image')
        assert await feedback(store, pid, other_spec.id) == {
            'specId': str(other_spec.id), 'counts': [], 'results': []}
        assert (await feedback(store, pid, spec.id))['counts'] == [
            {'decision': 'rejected', 'reasonCode': 'too_slow', 'count': 1}]
    finally:
        await runner.close()
