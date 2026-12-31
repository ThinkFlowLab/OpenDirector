"""Crop is a shared project operation, not a browser-supplied PNG."""
from io import BytesIO
from uuid import uuid4

import pytest
from PIL import Image

from opendirector.application.creation.creation_canvas import asset_ref, current_asset
from opendirector.application.media_tools.creation_image_crop import crop_pixels
from opendirector.domain.creation.commands import parse_command
from opendirector.domain.creation.editors import ImageCropOptions
from test_creation_canvas_service import image_material, project, make_project_case, ver

pytestmark = pytest.mark.cpu


def test_crop_rotation_flip_and_transparency():
    image = Image.new('RGBA', (3, 2))
    image.putdata([(255, 0, 0, 255), (0, 255, 0, 128), (0, 0, 255, 0),
                   (1, 2, 3, 255), (4, 5, 6, 128), (7, 8, 9, 0)])
    result = crop_pixels(image, ImageCropOptions(rotation=90, flipX=True))
    expected = image.transpose(Image.Transpose.ROTATE_270).transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    assert result.size == (2, 3)
    assert list(result.getdata()) == list(expected.getdata())


def test_crop_free_geometry_and_color():
    image = Image.new('RGBA', (100, 60), (100, 100, 100, 128))
    result = crop_pixels(image, ImageCropOptions(aspect='free', freeWidth=50, freeHeight=50,
                                                  brightness=150, x=0, y=100))
    assert result.size == (50, 30)
    assert result.getpixel((10, 10)) == (149, 149, 149, 128) or result.getpixel((10, 10)) == (150, 150, 150, 128)


def test_crop_commit_replay_reopen_and_stale_source(project):
    store, pid, session = project
    item, original = image_material(project, 'crop')
    def command(snapshot, reuse=False):
        current = next(i for i in snapshot.canvasItems if i.id == item.id)
        source = current_asset(snapshot, current)
        versions = [ver('canvas_item', current), ver('asset', source)]
        if reuse:
            ref = next(r for r in current.editors if r.kind == 'image_crop')
            versions.append(ver('editor_document', next(d for d in snapshot.editorDocuments if d.id == ref.id)))
        return parse_command(dict(commandId=uuid4(), projectId=pid, type='image.crop', expectedVersions=versions,
            payload=dict(sourceItemId=item.id, source=asset_ref(source), reuseCrop=reuse,
                         options=ImageCropOptions(rotation=90, brightness=120).model_dump())))
    first = command(store.snapshot(pid))
    receipt = store.execute(first, session=session, source='agent')
    assert receipt.status == 'applied', receipt.issues
    assert store.execute(first, session=session, source='agent') == receipt
    snapshot = store.snapshot(pid)
    current = next(i for i in snapshot.canvasItems if i.id == item.id)
    doc = next(d for d in snapshot.editorDocuments if d.kind == 'image_crop')
    output = current_asset(snapshot, current)
    assert output.id != original.id and output.provenance.source == 'edited'
    assert doc.data.source == asset_ref(original)
    assert output.provenance.editorDocumentId == doc.id
    second = command(snapshot, reuse=True)
    assert store.execute(second, session=session).status == 'applied'
    after = store.snapshot(pid)
    assert next(d for d in after.editorDocuments if d.id == doc.id).data.source == asset_ref(original)
    stale = command(after)
    third = command(after, reuse=True)
    assert store.execute(third, session=session).status == 'applied'
    rejected = store.execute(stale, session=session)
    assert rejected.status == 'rejected'
    assert any(i.code == 'revision_conflict' for i in rejected.issues)


def test_crop_rejects_locked_and_missing_versions_without_publishing(project):
    from test_creation_canvas_service import send

    store, pid, session = project
    item, original = image_material(project, 'locked')
    assert send(store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', item)],
                itemId=item.id, locked=True).status == 'applied'
    before = store.snapshot(pid)
    locked = next(i for i in before.canvasItems if i.id == item.id)
    payload = dict(sourceItemId=item.id, source=asset_ref(original), options=ImageCropOptions().model_dump())
    receipt = send(store, pid, 'image.crop', session=session,
                   versions=[ver('canvas_item', locked), ver('asset', original)], **payload)
    assert receipt.status == 'rejected'
    assert store.snapshot(pid).assets == before.assets
    assert not store.snapshot(pid).editorDocuments
    from pydantic import ValidationError
    with pytest.raises(ValidationError, match='version_required'):
        send(store, pid, 'image.crop', session=session, versions=[], **payload)


@pytest.mark.parametrize('orientation', [6, 8])
def test_crop_accepts_exif_oriented_source(project, orientation):
    from opendirector.application.library.creation_assets import CreationAssets
    from test_creation_canvas_service import send

    store, pid, session = project
    image = Image.new('RGB', (24, 12), 'blue')
    exif = image.getexif()
    exif[274] = orientation
    data = BytesIO()
    image.save(data, 'JPEG', exif=exif)
    handle = uuid4()
    writer = CreationAssets(store).uploads.begin(pid, handle, session, 'phone.jpg', expected_kind='image')
    writer.write(data.getvalue())
    writer.finish()
    assert send(store, pid, 'asset.import', session=session, uploadHandle=handle,
                name='phone.jpg', expectedKind='image').status == 'applied'
    asset = store.snapshot(pid).assets[-1]
    assert send(store, pid, 'canvas.show', session=session, item=dict(id=uuid4(), projectId=pid,
        kind='image', title='Phone', binding=dict(role='material', objectRef=asset_ref(asset)))).status == 'applied'
    item = store.snapshot(pid).canvasItems[-1]
    receipt = send(store, pid, 'image.crop', session=session, versions=[ver('canvas_item', item), ver('asset', asset)],
        sourceItemId=item.id, source=asset_ref(asset), options=ImageCropOptions().model_dump())
    assert receipt.status == 'applied', receipt.issues
    snapshot = store.snapshot(pid)
    doc = next(d for d in snapshot.editorDocuments if d.kind == 'image_crop')
    assert (doc.data.width, doc.data.height) == (12, 24)
    updated = next(i for i in snapshot.canvasItems if i.id == item.id)
    assert updated.height > updated.width


def test_crop_is_undoable_and_redoable(project):
    from test_creation_canvas_service import send

    store, pid, session = project
    item, original = image_material(project, 'history')
    receipt = send(store, pid, 'image.crop', session=session, versions=[ver('canvas_item', item), ver('asset', original)],
        sourceItemId=item.id, source=asset_ref(original), options=ImageCropOptions(aspect='free', freeWidth=50).model_dump())
    assert receipt.status == 'applied', receipt.issues
    cropped = store.snapshot(pid)
    current = next(i for i in cropped.canvasItems if i.id == item.id)
    doc = next(d for d in cropped.editorDocuments if d.kind == 'image_crop')
    undo = send(store, pid, 'history.undo', session=session,
        versions=[ver('canvas_item', current), ver('editor_document', doc)], targetCommandId=receipt.commandId)
    assert undo.status == 'applied', undo.issues
    undone = store.snapshot(pid)
    restored = next(i for i in undone.canvasItems if i.id == item.id)
    assert current_asset(undone, restored).id == original.id
    redo = send(store, pid, 'history.redo', session=session, versions=[ver('canvas_item', restored)],
                targetCommandId=receipt.commandId)
    assert redo.status == 'applied', redo.issues
    redone = store.snapshot(pid)
    assert current_asset(redone, next(i for i in redone.canvasItems if i.id == item.id)).id != original.id


def test_reopened_crop_undo_restores_prior_crop(project):
    from test_creation_canvas_service import send

    store, pid, session = project
    item, original = image_material(project, 'reopened')
    first = send(store, pid, 'image.crop', session=session, versions=[ver('canvas_item', item), ver('asset', original)],
        sourceItemId=item.id, source=asset_ref(original), options=ImageCropOptions(brightness=120).model_dump())
    assert first.status == 'applied', first.issues
    before = store.snapshot(pid)
    current = next(i for i in before.canvasItems if i.id == item.id)
    output = current_asset(before, current)
    doc = next(d for d in before.editorDocuments if d.kind == 'image_crop')
    second = send(store, pid, 'image.crop', session=session,
        versions=[ver('canvas_item', current), ver('asset', output), ver('editor_document', doc)],
        sourceItemId=item.id, source=asset_ref(output), reuseCrop=True, options=ImageCropOptions(rotation=90).model_dump())
    assert second.status == 'applied', second.issues
    after = store.snapshot(pid)
    current = next(i for i in after.canvasItems if i.id == item.id)
    changed_doc = next(d for d in after.editorDocuments if d.id == doc.id)
    undo = send(store, pid, 'history.undo', session=session,
        versions=[ver('canvas_item', current), ver('editor_document', changed_doc)], targetCommandId=second.commandId)
    assert undo.status == 'applied', undo.issues
    restored = store.snapshot(pid)
    assert current_asset(restored, next(i for i in restored.canvasItems if i.id == item.id)).id == output.id
    assert next(d for d in restored.editorDocuments if d.id == doc.id).data == doc.data
