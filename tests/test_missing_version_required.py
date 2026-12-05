"""Missing versions must be reported as version_required, not revision_conflict (#646)."""
import re
from io import BytesIO
from uuid import uuid4

import pytest
from PIL import Image

from opendirector.application.creation_assets import CreationAssets
from opendirector.application.creation_canvas import asset_ref
from opendirector.domain.creation.project import ProjectSnapshot
from opendirector.domain.creation.validation import ContractError, validate_command
from opendirector_api.localization import localized_error_for_language
from test_creation_canvas_service import media, project, send, ver
from test_creation_contracts import PROJECT, asset_ref as example_asset_ref, command, project_example, uid
from test_creation_timeline_render import prepared


pytestmark = pytest.mark.cpu


def assert_version_required(error, *objects):
    issue = error.issue if isinstance(error, ContractError) else error.issues[0]
    assert issue.code == 'version_required', issue
    message = issue.message
    assert 'expectedVersions missing current versions' in message
    for kind, identity in objects:
        assert f'"objectType":"{kind}"' in message
        assert f'"id":"{identity}"' in message
        assert f'--expected-version {kind}:{identity}:' in message
    english = localized_error_for_language('en-US', chinese=message, status=409, code='version_required')
    chinese = localized_error_for_language('zh-CN', chinese=message, status=409, code='version_required')
    assert english == message
    assert 'expectedVersions 缺少' in chinese
    assert all(str(identity) in chinese for _, identity in objects)


def receipt_error(receipt):
    assert receipt.status == 'rejected', receipt
    return receipt


def test_reference_add_missing_empty_node_version_is_version_required():
    project = project_example()
    payload = dict(
        reference=dict(
            id=uid(80), projectId=PROJECT, binding='follow_current',
            source=dict(id=uid(40)), targetSpecId=uid(61),
        ),
    )
    with pytest.raises(ContractError) as error:
        validate_command(command('reference.add', payload, [('generation_spec', 61, 1)]), project)
    assert_version_required(error.value, ('canvas_item', uid(52)))
    validate_command(
        command('reference.add', payload, [('generation_spec', 61, 1), ('canvas_item', 52, 1)]),
        project,
    )


def test_reference_add_lists_every_missing_empty_node_in_one_version_required():
    project = project_example()
    extra = project.canvasItems[0].model_dump(mode='json')
    extra.update(id=str(uid(54)), kind='text', binding=dict(role='empty', draftSpec=dict(id=str(uid(61)))))
    project = ProjectSnapshot.model_validate({
        **project.model_dump(mode='json'),
        'canvasItems': [item.model_dump(mode='json') for item in project.canvasItems] + [extra],
    })
    payload = dict(
        reference=dict(
            id=uid(80), projectId=PROJECT, binding='follow_current',
            source=dict(id=uid(40)), targetSpecId=uid(61),
        ),
    )
    with pytest.raises(ContractError) as error:
        validate_command(command('reference.add', payload, [('generation_spec', 61, 1)]), project)
    assert_version_required(error.value, ('canvas_item', uid(52)), ('canvas_item', uid(54)))


def test_reference_add_stale_empty_node_version_stays_revision_conflict():
    project = project_example()
    payload = dict(
        reference=dict(
            id=uid(80), projectId=PROJECT, binding='follow_current',
            source=dict(id=uid(40)), targetSpecId=uid(61),
        ),
    )
    with pytest.raises(ContractError) as error:
        validate_command(
            command('reference.add', payload, [('generation_spec', 61, 1), ('canvas_item', 52, 2)]),
            project,
        )
    assert error.value.issue.code == 'revision_conflict'


def test_materialize_missing_configured_draft_version_is_version_required():
    project = project_example()
    payload = dict(itemId=uid(52), asset=example_asset_ref(project.assets[0]), discardGenerationDraft=True)
    with pytest.raises(ContractError) as error:
        validate_command(command('canvas.materialize', payload, [('canvas_item', 52, 1)]), project)
    assert_version_required(error.value, ('generation_spec', uid(61)))
    validate_command(
        command('canvas.materialize', payload, [('canvas_item', 52, 1), ('generation_spec', 61, 1)]),
        project,
    )


def test_materialize_stale_configured_draft_version_stays_revision_conflict():
    project = project_example()
    payload = dict(itemId=uid(52), asset=example_asset_ref(project.assets[0]), discardGenerationDraft=True)
    with pytest.raises(ContractError) as error:
        validate_command(
            command('canvas.materialize', payload, [('canvas_item', 52, 1), ('generation_spec', 61, 2)]),
            project,
        )
    assert error.value.issue.code == 'revision_conflict'


def test_materialize_missing_discard_with_current_version_is_not_version_required():
    project = project_example()
    payload = dict(itemId=uid(52), asset=example_asset_ref(project.assets[0]))
    with pytest.raises(ContractError) as error:
        validate_command(
            command('canvas.materialize', payload, [('canvas_item', 52, 1), ('generation_spec', 61, 1)]),
            project,
        )
    assert error.value.issue.code != 'version_required'
    assert error.value.issue.code != 'revision_conflict'
    assert 'discard' in error.value.issue.message.lower()
    english = localized_error_for_language(
        'en-US', chinese=error.value.issue.message, status=422, code=error.value.issue.code)
    chinese = localized_error_for_language(
        'zh-CN', chinese=error.value.issue.message, status=422, code=error.value.issue.code)
    assert 'discard' in english.lower()
    assert 'discard' in chinese.lower() or '确认' in chinese or '丢弃' in chinese


def test_materialize_unconfigured_draft_does_not_require_spec_version():
    project = project_example()
    draft = project.generationSpecs[1].model_dump(mode='json')
    draft.update(prompt='', modelConfigId=None, promptContent=None)
    project = ProjectSnapshot.model_validate({
        **project.model_dump(mode='json'),
        'generationSpecs': [project.generationSpecs[0].model_dump(mode='json'), draft],
    })
    payload = dict(itemId=uid(52), asset=example_asset_ref(project.assets[0]))
    validate_command(command('canvas.materialize', payload, [('canvas_item', 52, 1)]), project)


def png(color='red'):
    out = BytesIO()
    Image.new('RGB', (64, 64), color).save(out, 'PNG')
    return out.getvalue()


def imported_image(store, pid, session, name, color):
    assets = CreationAssets(store)
    handle = uuid4()
    writer = assets.uploads.begin(pid, handle, session, name)
    writer.write(png(color))
    writer.finish()
    assert send(store, pid, 'asset.import', session=session, uploadHandle=handle, name=name, expectedKind='image').status == 'applied'
    return store.snapshot(pid).assets[-1]


def prepared_image_edit(project):
    store, pid, session = project
    source = imported_image(store, pid, session, 'source.png', 'blue')
    output = imported_image(store, pid, session, 'edited.png', 'red')
    item_id, doc_id = uuid4(), uuid4()
    document = dict(id=doc_id, projectId=pid, kind='layers', data=dict(width=64, height=64, layers=[
        dict(id='original', name='Original', width=64, height=64,
             content=dict(kind='image', width=64, height=64, asset=asset_ref(source)))]))
    assert send(store, pid, 'creation.batch', session=session, operations=[
        dict(type='canvas.show', payload=dict(item=dict(
            id=item_id, projectId=pid, kind='image', title='Photo',
            binding=dict(role='material', objectRef=asset_ref(source).model_dump(mode='json'))))),
        dict(type='editor.create', payload=dict(document=document)),
        dict(type='canvas.attachEditor', payload=dict(itemId=item_id, editorId=doc_id)),
    ]).status == 'applied'
    before = store.snapshot(pid)
    item = next(i for i in before.canvasItems if i.id == item_id)
    doc = next(d for d in before.editorDocuments if d.id == doc_id)
    payload = dict(itemId=item.id, editorId=doc.id, source=asset_ref(source), asset=asset_ref(output))
    return before, item, doc, output, payload


def test_apply_edit_missing_editor_document_version_is_version_required(project):
    store, pid, session = project
    before, item, doc, output, payload = prepared_image_edit(project)
    versions = [ver('canvas_item', item), ver('asset', output)]
    receipt = receipt_error(send(store, pid, 'creation.batch', session=session, versions=versions, operations=[
        dict(type='canvas.applyEdit', payload=payload),
    ]))
    assert_version_required(receipt, ('editor_document', doc.id))
    assert store.snapshot(pid) == before
    applied = send(
        store, pid, 'creation.batch', session=session,
        versions=[*versions, ver('editor_document', doc)],
        operations=[dict(type='canvas.applyEdit', payload=payload)],
    )
    assert applied.status == 'applied', applied


def test_apply_edit_stale_editor_document_version_stays_revision_conflict(project):
    store, pid, session = project
    before, item, doc, output, payload = prepared_image_edit(project)
    stale = dict(ver('editor_document', doc), revision=doc.revision + 1)
    receipt = receipt_error(send(
        store, pid, 'creation.batch', session=session,
        versions=[ver('canvas_item', item), ver('asset', output), stale],
        operations=[dict(type='canvas.applyEdit', payload=payload)],
    ))
    assert receipt.issues[0].code == 'revision_conflict'
    assert store.snapshot(pid) == before


def test_apply_edit_without_existing_document_does_not_require_a_prior_version(project):
    store, pid, session = project
    source = imported_image(store, pid, session, 'source.png', 'blue')
    output = imported_image(store, pid, session, 'edited.png', 'red')
    item_id, doc_id = uuid4(), uuid4()
    document = dict(id=doc_id, projectId=pid, kind='layers', data=dict(width=64, height=64, layers=[
        dict(id='original', name='Original', width=64, height=64,
             content=dict(kind='image', width=64, height=64, asset=asset_ref(source)))]))
    receipt = send(store, pid, 'creation.batch', session=session, versions=[ver('asset', output)], operations=[
        dict(type='canvas.show', payload=dict(item=dict(
            id=item_id, projectId=pid, kind='image', title='Photo',
            binding=dict(role='material', objectRef=asset_ref(source).model_dump(mode='json'))))),
        dict(type='editor.create', payload=dict(document=document)),
        dict(type='canvas.attachEditor', payload=dict(itemId=item_id, editorId=doc_id)),
        dict(type='canvas.applyEdit', payload=dict(
            itemId=item_id, editorId=doc_id, source=asset_ref(source), asset=asset_ref(output))),
    ])
    assert receipt.status == 'applied', receipt


def test_publish_render_missing_output_revision_is_version_required(project):
    store, pid, session = project
    _, first, versions, payload = prepared(project)
    assert send(store, pid, 'timeline.publishRender', session=session, versions=versions, **payload).status == 'applied'
    target_id = payload['outputId']
    second = imported_video(store, pid, session)
    before = store.snapshot(pid)
    target = next(item for item in before.canvasItems if item.id == target_id)
    latest = [
        ver('canvas_item', before.canvasItems[0]),
        ver('editor_document', before.editorDocuments[0]),
        ver('asset', second),
    ]
    retry = {**payload, 'asset': asset_ref(second)}
    receipt = receipt_error(send(store, pid, 'timeline.publishRender', session=session, versions=latest, **retry))
    assert receipt.issues[0].code == 'version_required', receipt.issues[0]
    assert store.snapshot(pid) == before
    applied = send(
        store, pid, 'timeline.publishRender', session=session,
        versions=[*latest, ver('canvas_item', target)],
        expectedOutputRevision=target.revision,
        **retry,
    )
    assert applied.status == 'applied', applied


def test_publish_render_retry_follows_version_required_hint(project):
    """Recovery must name expectedOutputRevision; retrying from the hint alone succeeds."""
    store, pid, session = project
    _, first, versions, payload = prepared(project)
    assert send(store, pid, 'timeline.publishRender', session=session, versions=versions, **payload).status == 'applied'
    second = imported_video(store, pid, session)
    before = store.snapshot(pid)
    target = next(item for item in before.canvasItems if item.id == payload['outputId'])
    latest = [
        ver('canvas_item', before.canvasItems[0]),
        ver('editor_document', before.editorDocuments[0]),
        ver('asset', second),
    ]
    retry = {**payload, 'asset': asset_ref(second)}
    receipt = receipt_error(send(store, pid, 'timeline.publishRender', session=session, versions=latest, **retry))
    issue = receipt.issues[0]
    assert issue.code == 'version_required', issue
    english = localized_error_for_language('en-US', chinese=issue.message, status=409, code='version_required')
    chinese = localized_error_for_language('zh-CN', chinese=issue.message, status=409, code='version_required')
    assert english == issue.message
    assert 'expectedOutputRevision' in english
    assert f'--expected-output-revision {target.revision}' in english
    assert f'--expected-version canvas_item:{target.id}:{target.revision}' in english
    assert 'expectedOutputRevision' in chinese
    assert f'--expected-output-revision {target.revision}' in chinese
    assert f'--expected-version canvas_item:{target.id}:{target.revision}' in chinese
    revision = re.search(r'--expected-output-revision\s+(\d+)', english)
    version = re.search(r'--expected-version\s+(canvas_item:[0-9a-f-]+:\d+)', english)
    assert revision and version, english
    kind, identity, rev = version.group(1).split(':')
    # The previous generic hint named only expectedVersions; that still fails.
    still_missing = receipt_error(send(
        store, pid, 'timeline.publishRender', session=session,
        versions=[*latest, dict(objectType=kind, id=identity, revision=int(rev))],
        **retry,
    ))
    assert still_missing.issues[0].code == 'version_required'
    applied = send(
        store, pid, 'timeline.publishRender', session=session,
        versions=[*latest, dict(objectType=kind, id=identity, revision=int(rev))],
        expectedOutputRevision=int(revision.group(1)),
        **retry,
    )
    assert applied.status == 'applied', applied


def test_publish_render_new_output_node_does_not_require_a_revision(project):
    store, pid, session = project
    _, output, versions, payload = prepared(project)
    receipt = send(store, pid, 'timeline.publishRender', session=session, versions=versions, **payload)
    assert receipt.status == 'applied', receipt


def test_publish_render_stale_output_version_stays_revision_conflict(project):
    store, pid, session = project
    _, first, versions, payload = prepared(project)
    assert send(store, pid, 'timeline.publishRender', session=session, versions=versions, **payload).status == 'applied'
    target_id = payload['outputId']
    second = imported_video(store, pid, session)
    before = store.snapshot(pid)
    target = next(item for item in before.canvasItems if item.id == target_id)
    latest = [
        ver('canvas_item', before.canvasItems[0]),
        ver('editor_document', before.editorDocuments[0]),
        ver('asset', second),
        dict(ver('canvas_item', target), revision=target.revision + 1),
    ]
    receipt = receipt_error(send(
        store, pid, 'timeline.publishRender', session=session,
        versions=latest, expectedOutputRevision=target.revision + 1,
        **{**payload, 'asset': asset_ref(second)},
    ))
    assert receipt.issues[0].code == 'revision_conflict'
    assert store.snapshot(pid) == before


def imported_video(store, pid, session):
    from opendirector.application.creation_tool_assets import CreationToolAssets
    from opendirector.domain.creation.assets import AssetProvenance
    from test_creation_timeline_render import clip
    assets = CreationToolAssets(store)
    record = assets.import_file(
        pid, uuid4(), 'render-2.mp4', clip(), session, provenance=AssetProvenance(source='upload'))
    return assets.assets.get(pid, record['id'])


def test_reference_add_on_live_empty_node_matches_validate_command(project):
    store, pid, session = project
    source, _ = _text_source(project)
    target, spec = media(project)
    ref = dict(id=uuid4(), projectId=pid, binding='follow_current', source=dict(id=source.id), targetSpecId=spec.id)
    receipt = receipt_error(send(store, pid, 'reference.add', session=session,
                                 versions=[ver('generation_spec', spec)], reference=ref))
    assert_version_required(receipt, ('canvas_item', target.id))
    applied = send(store, pid, 'reference.add', session=session,
                   versions=[ver('generation_spec', spec), ver('canvas_item', target)], reference=ref)
    assert applied.status == 'applied', applied


def _text_source(project):
    from test_creation_canvas_service import text_material
    return text_material(project)
