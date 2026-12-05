"""Director stage service boundary: identity survives create, save, undo, redo and reload."""
import asyncio
import json
from uuid import uuid4

import pytest
from pydantic import ValidationError

from opendirector.domain.creation.commands import parse_command
from opendirector.domain.creation.project import ProjectSnapshot
from opendirector.domain.creation.validation import ContractError
from opendirector.domain.projects import ProjectError
from opendirector.domain.creation.editors import DirectorData, DirectorDocument, DirectorDocumentWrite
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects


@pytest.fixture
def project(tmp_path):
    store = CreationProjects(LocalProjects(tmp_path))
    project_id = uuid4()
    assert send(store, project_id, 'project.create', name='Unified').status == 'applied'
    session = str(uuid4())
    store.open(project_id, session)
    return store, project_id, session


def send(store, project_id, kind, *, session=None, versions=(), **payload):
    command = parse_command(dict(commandId=uuid4(), projectId=project_id, type=kind,
                                expectedVersions=versions, payload=payload))
    return store.execute(command, session=session)


def ver(kind, obj):
    return dict(objectType=kind, id=obj.id, revision=obj.revision)


CAMERA = dict(position=dict(x=5, y=3.5, z=7), target=dict(x=0, y=1, z=0), fov=45)
TRANSFORM = dict(position=dict(x=0, y=0, z=0), rotation=dict(x=0, y=0, z=0), scale=dict(x=1, y=1, z=1))


def director_document(project_id, document_id, *, camera_name='Camera 1',
                      camera_keyframes=(), object_keyframes=()):
    """The committed shape the canvas projection sends for a fresh local stage."""
    return dict(id=document_id, projectId=project_id, revision=1, kind='director', inputConnections=[], data=dict(
        background='#151923', grid=True, duration=6, aspectRatio='16:9',
        activeCameraId='camera-1', cameraSource='camera', shots=[],
        cameras=[dict(id='camera-1', name=camera_name, pose=dict(CAMERA), keyframes=list(camera_keyframes))],
        objects=[dict(id='actor', kind='person', name='Actor', color='#a09af9', motionClips=[],
                      keyframes=list(object_keyframes), **TRANSFORM)]))


def test_director_stage_fps_defaults_and_round_trips_through_the_contract():
    document = director_document(uuid4(), uuid4())
    data = DirectorData.model_validate(document['data'])
    assert data.fps == 30
    explicit = DirectorData.model_validate({**document['data'], 'fps': 60})
    assert explicit.fps == 60
    assert explicit.model_dump(mode='json')['fps'] == 60


@pytest.mark.parametrize('fps', [0, 23, 24.0, 29, 61, True])
def test_director_stage_rejects_fps_outside_the_server_contract(fps):
    with pytest.raises(ValidationError):
        DirectorData.model_validate({
            **director_document(uuid4(), uuid4())['data'],
            'fps': fps,
        })


def test_director_stage_object_state_defaults_round_trips_and_rejects_invalid_values():
    data = director_document(uuid4(), uuid4())['data']
    object_data = data['objects'][0]
    validated = DirectorData.model_validate(data)
    assert validated.objects[0].visible is True
    assert validated.objects[0].locked is False
    assert validated.objects[0].opacity == 1
    explicit = DirectorData.model_validate({**data, 'objects': [{**object_data, 'visible': False, 'locked': True, 'opacity': 0.35}]})
    assert explicit.objects[0].visible is False
    assert explicit.objects[0].locked is True
    assert explicit.objects[0].opacity == 0.35
    dumped = explicit.model_dump(mode='json')['objects'][0]
    assert dumped['visible'] is False and dumped['locked'] is True and dumped['opacity'] == 0.35
    for key, value in (('visible', 1), ('locked', 0), ('opacity', -0.1), ('opacity', 1.1), ('opacity', True)):
        with pytest.raises(ValidationError):
            DirectorData.model_validate({**data, 'objects': [{**object_data, key: value}]})

def test_director_stage_environment_and_lights_default_round_trip_and_reject_invalid_values():
    data = director_document(uuid4(), uuid4())['data']
    validated = DirectorData.model_validate(data)
    assert validated.environment.preset == 'studio'
    assert validated.environment.groundColor == '#181818'
    assert validated.environment.groundVisible is True
    assert validated.environment.exposure == 1.0
    assert validated.environment.backgroundAsset is None
    assert [(light.id, light.intensity, light.position.x, light.position.y, light.position.z)
            for light in validated.lights] == [
                ('hemisphere', 2.4, 0, 1, 0),
                ('key', 3.5, 5, 10, 6),
                ('fill', 1.6, -6, 5, -5),
            ]
    explicit = DirectorData.model_validate({
        **data,
        'environment': dict(preset='studio', groundColor='#202020', groundVisible=False, exposure=2.25,
                            backgroundAsset=dict(assetId=str(uuid4()), revision=1,
                                                 fingerprint='sha256:' + 'a' * 64, kind='image')),
        'lights': [dict(light.model_dump(mode='json'), **({'intensity': 4.2} if light.id == 'key' else {}))
                   for light in validated.lights],
    })
    dumped = explicit.model_dump(mode='json')
    assert dumped['environment']['groundColor'] == '#202020'
    assert dumped['environment']['exposure'] == 2.25
    assert dumped['environment']['backgroundAsset']['kind'] == 'image'
    assert dumped['lights'][1]['intensity'] == 4.2
    for preset in ('studio', 'warm-sunset', 'moonlit'):
        accepted = DirectorData.model_validate({
            **data,
            'environment': {'preset': preset, 'groundColor': '#181818', 'groundVisible': True},
        })
        assert accepted.environment.preset == preset
    for invalid in (
        {'environment': {'preset': 'sunset', 'groundColor': '#181818', 'groundVisible': True}},
        {'environment': {'preset': 'studio', 'groundColor': '#fff', 'groundVisible': True}},
        {'environment': {'preset': 'studio', 'groundColor': '#181818', 'groundVisible': True, 'exposure': -0.1}},
        {'environment': {'preset': 'studio', 'groundColor': '#181818', 'groundVisible': True, 'exposure': 4.1}},
        {'environment': {'preset': 'studio', 'groundColor': '#181818', 'groundVisible': True, 'exposure': True}},
        {'environment': {'preset': 'studio', 'groundColor': '#181818', 'groundVisible': True,
                         'backgroundAsset': dict(assetId=str(uuid4()), revision=1,
                                                 fingerprint='sha256:' + 'a' * 64, kind='file')}},
        {'lights': [light.model_dump(mode='json') for light in validated.lights[:2]]},
        {'lights': [dict(light.model_dump(mode='json'), **({'id': 'sun'} if light.id == 'key' else {}))
                    for light in validated.lights]},
        {'lights': [dict(light.model_dump(mode='json'), **({'intensity': 11} if light.id == 'key' else {}))
                    for light in validated.lights]},
        {'lights': [dict(light.model_dump(mode='json'), **({'color': '#fff'} if light.id == 'key' else {}))
                    for light in validated.lights]},
        {'lights': [dict(light.model_dump(mode='json'), **({'position': {'x': 0, 'y': 0}} if light.id == 'key' else {}))
                    for light in validated.lights]},
    ):
        with pytest.raises(ValidationError):
            DirectorData.model_validate({**data, **invalid})
    with pytest.raises(ValidationError, match='Environment exposure must be between 0 and 4.*场景曝光必须在 0 到 4 之间'):
        DirectorData.model_validate({**data, 'environment': {**validated.environment.model_dump(mode='json'), 'exposure': 4.1}})

def test_director_stage_camera_channels_round_trip_and_reject_invalid_values():
    data = director_document(uuid4(), uuid4())['data']
    data['cameras'][0]['channels'] = {
        'position': [dict(id='p', time=2, value=dict(x=8, y=4, z=6))],
        'target': [dict(id='t', time=2, value=dict(x=1, y=2, z=0))],
        'up': [dict(id='u', time=2, value=dict(x=0, y=1, z=0))],
        'focalLength': [dict(id='f', time=2, value=55)],
    }
    validated = DirectorData.model_validate(data)
    assert validated.cameras[0].channels.position[0].value.x == 8
    assert validated.model_dump(mode='json')['cameras'][0]['channels']['focalLength'][0]['value'] == 55
    for channels in (
        {**data['cameras'][0]['channels'], 'focalLength': [dict(id='f', time=2, value=0)]},
        {**data['cameras'][0]['channels'], 'position': [dict(id='p', time=-1, value=dict(x=8, y=4, z=6))]},
        {**data['cameras'][0]['channels'], 'target': [dict(id='t', time=2, value=dict(x=1, y=2))]},
    ):
        with pytest.raises(ValidationError):
            DirectorData.model_validate({**data, 'cameras': [{**data['cameras'][0], 'channels': channels}]})

def test_director_stage_identity_survives_save_undo_redo_and_reload(project):
    store, pid, session = project
    document_id, item_id = uuid4(), uuid4()
    receipt = send(store, pid, 'creation.batch', session=session, operations=[
        dict(type='editor.create', payload=dict(document=director_document(pid, document_id))),
        dict(type='canvas.show', payload=dict(item=dict(id=item_id, projectId=pid, kind='external',
            title='Director Stage', binding=dict(role='editor', objectRef=dict(id=document_id, kind='director')))))])
    assert receipt.status == 'applied', receipt

    def stage(from_store=None):
        snapshot = (from_store or store).snapshot(pid)
        return (next(i for i in snapshot.canvasItems if i.id == item_id),
                next(d for d in snapshot.editorDocuments if d.id == document_id))

    item, document = stage()
    assert (item.kind, item.binding.role, item.binding.objectRef.kind) == ('external', 'editor', 'director')
    assert item.binding.objectRef.id == document.id
    assert document.kind == 'director' and document.revision == 1
    assert not document.data.cameras[0].keyframes and not document.data.objects[0].keyframes

    reread_item, reread_document = stage()
    assert reread_item == item and reread_document == document

    saved_document = director_document(pid, document_id, camera_name='验收机位',
        camera_keyframes=[dict(id='cam-6', time=6, value=dict(CAMERA, position=dict(x=2, y=3.5, z=7)))],
        object_keyframes=[dict(id='obj-6', time=6, value=dict(TRANSFORM, position=dict(x=2, y=0, z=0)))])
    saved_document['data']['fps'] = 60
    saved = send(store, pid, 'director.apply', session=session,
        versions=[ver('editor_document', document)], document=saved_document)
    assert saved.status == 'applied', saved
    saved_item, edited = stage()
    assert saved_item.id == item.id and edited.id == document.id
    assert edited.revision == 2 and edited.data.cameras[0].name == '验收机位'
    assert edited.data.fps == 60
    assert [f.time for f in edited.data.cameras[0].keyframes] == [6]
    assert [f.time for f in edited.data.objects[0].keyframes] == [6]
    assert edited.data.objects[0].id == document.data.objects[0].id

    assert send(store, pid, 'history.undo', session=session,
        versions=[ver('editor_document', edited)], targetCommandId=saved.commandId).status == 'applied'
    undo_item, undo_document = stage()
    assert (undo_item.id, undo_document.id) == (item.id, document.id)
    assert undo_document.revision == 3 and undo_document.data == document.data
    assert undo_item.binding == item.binding

    assert send(store, pid, 'history.redo', session=session,
        versions=[ver('editor_document', undo_document)], targetCommandId=saved.commandId).status == 'applied'
    redo_item, redo_document = stage()
    assert (redo_item.id, redo_document.id) == (item.id, document.id)
    assert redo_document.revision == 4 and redo_document.data == edited.data
    assert redo_item.binding == item.binding

    reloaded = CreationProjects(LocalProjects(store.local.repository))
    reopen_item, reopen_document = stage(reloaded)
    assert reopen_item == redo_item and reopen_document == redo_document


def test_director_apply_is_director_only_atomic_and_idempotent(project):
    store, pid, session = project
    document_id, item_id = uuid4(), uuid4()
    created = send(store, pid, 'creation.batch', session=session, operations=[
        dict(type='editor.create', payload=dict(document=director_document(pid, document_id))),
        dict(type='canvas.show', payload=dict(item=dict(id=item_id, projectId=pid, kind='external',
            title='Director Stage', binding=dict(role='editor', objectRef=dict(id=document_id, kind='director')))))])
    assert created.status == 'applied'
    document = next(d for d in store.snapshot(pid).editorDocuments if d.id == document_id)
    changed = director_document(pid, document_id, camera_name='Shared apply')
    command_id = uuid4()
    command = parse_command(dict(commandId=command_id, projectId=pid, type='director.apply',
        expectedVersions=[ver('editor_document', document)], payload=dict(document=changed)))
    first = store.execute(command, session=session)
    second = store.execute(command, session=session)
    assert first == second and first.status == 'applied'
    current = next(d for d in store.snapshot(pid).editorDocuments if d.id == document_id)
    assert current.data.cameras[0].name == 'Shared apply'
    conflicting_document = director_document(pid, document_id, camera_name='Different')
    conflicting_document['revision'] = current.revision
    conflict = parse_command(dict(commandId=command_id, projectId=pid, type='director.apply',
        expectedVersions=[ver('editor_document', current)], payload=dict(document=conflicting_document)))
    with pytest.raises(ProjectError):
        store.execute(conflict, session=session)
    with pytest.raises(ValidationError):
        parse_command(dict(commandId=uuid4(), projectId=pid, type='director.apply', payload=dict(
            document={**changed, 'kind': 'timeline'})))

    lock_only = director_document(pid, document_id)
    lock_only['revision'] = current.revision
    lock_only['data']['objects'][0]['locked'] = True
    locked_receipt = send(store, pid, 'director.apply', session=session,
        versions=[ver('editor_document', current)], document=lock_only)
    assert locked_receipt.status == 'applied'
    current = next(d for d in store.snapshot(pid).editorDocuments if d.id == document_id)
    locked = director_document(pid, document_id)
    locked['revision'] = current.revision
    locked['data']['objects'][0]['locked'] = True
    locked['data']['objects'][0]['position'] = {'x': 3, 'y': 0, 'z': 0}
    rejected = send(store, pid, 'director.apply', session=session,
        versions=[ver('editor_document', current)], document=locked)
    assert rejected.status == 'rejected' and rejected.issues[0].code == 'role_restricted'
    unchanged = next(d for d in store.snapshot(pid).editorDocuments if d.id == document_id)
    assert unchanged == current

    editor_save_bypass = director_document(pid, document_id)
    editor_save_bypass['revision'] = current.revision
    editor_save_bypass['data']['objects'][0]['locked'] = True
    editor_save_bypass['data']['objects'][0]['position'] = {'x': 4, 'y': 0, 'z': 0}
    bypass = send(store, pid, 'editor.save', session=session,
        versions=[ver('editor_document', current)], document=editor_save_bypass)
    assert bypass.status == 'rejected' and bypass.issues[0].code == 'role_restricted'
    assert next(d for d in store.snapshot(pid).editorDocuments if d.id == document_id) == current

    unlock = director_document(pid, document_id)
    unlock['revision'] = current.revision
    unlock['data']['objects'][0]['locked'] = False
    unlock['data']['objects'][0]['position'] = current.data.objects[0].position.model_dump(mode='json')
    unlocked = send(store, pid, 'director.apply', session=session,
        versions=[ver('editor_document', current)], document=unlock)
    assert unlocked.status == 'applied'
    current = next(d for d in store.snapshot(pid).editorDocuments if d.id == document_id)
    item = next(i for i in store.snapshot(pid).canvasItems if i.id == item_id)
    batched = director_document(pid, document_id, camera_name='Batch apply')
    batched['revision'] = current.revision
    batch = send(store, pid, 'creation.batch', session=session,
        versions=[ver('editor_document', current), ver('canvas_item', item)], operations=[
            dict(type='director.apply', payload=dict(document=batched)),
            dict(type='canvas.update', payload=dict(itemId=item_id, title='Batch Stage'))])
    assert batch.status == 'applied'
    snapshot = store.snapshot(pid)
    assert next(d for d in snapshot.editorDocuments if d.id == document_id).data.cameras[0].name == 'Batch apply'
    assert next(i for i in snapshot.canvasItems if i.id == item_id).title == 'Batch Stage'


# --- Continuous Storyboard: one edit list, validated where data enters the project ---

def test_storyboard_time_normalizes_to_milliseconds_with_javascript_rounding():
    from opendirector.domain.creation.storyboard import normalize_storyboard_time
    # Halfway products round toward positive infinity, exactly as JavaScript's
    # Math.round does. Python's round() would send the even ones down instead
    # (0.0, 1.0, 3.0, 1.234, 7.0), which is why both sides pin one explicit rule.
    values = (2, 1.2346, 1.2344, 0.0004, 0.0005, 1.0005, 3.0005, 1.2345, 7.0005, 4.0005, 0.1 + 0.2)
    assert [normalize_storyboard_time(value) for value in values] == [
        2.0, 1.235, 1.234, 0.0, 0.001, 1.001, 3.001, 1.235, 7.001, 4.0, 0.3]


def shot(identity, camera, start, duration):
    return dict(id=identity, cameraId=camera, start=start, duration=duration)


def storyboard_code(duration, shots, cameras=('camera-1',)):
    from opendirector.domain.creation.storyboard import storyboard_issue
    issue = storyboard_issue(shots, duration, cameras)
    return None if issue is None else issue.issue.code


@pytest.mark.parametrize('duration, shots, code', [
    # A continuous edit list: the first block starts at zero and each later block starts where
    # the previous one ends. The same camera may be reused and the end may fall short of or
    # exactly on the main duration.
    (6, [], None),
    (6, [shot('a', 'camera-1', 0, 2)], None),
    (6, [shot('a', 'camera-1', 0, 2), shot('b', 'camera-1', 2, 1.5)], None),
    (6, [shot('a', 'camera-1', 0, 2), shot('b', 'camera-1', 2, 2), shot('c', 'camera-1', 4, 2)], None),
    # Sub-millisecond input is normalized before it is judged, so float noise and a
    # sub-millisecond gap or overlap are neither; the same camera may be reused and the end
    # may fall short of or exactly on the main duration.
    (6.0004, [shot('a', 'camera-1', 0, 2), shot('b', 'camera-1', 2, 2), shot('c', 'camera-1', 4, 2.0004)], None),
    (6, [shot('a', 'camera-1', 0.0004, 1.2346), shot('b', 'camera-1', 1.235, 1)], None),
    (0.3, [shot('a', 'camera-1', 0, 0.1), shot('b', 'camera-1', 0.1, 0.2)], None),
    (6, [shot('a', 'camera-1', 0, 0.1), shot('b', 'camera-1', 0.1004, 0.2)], None),
    (6, [shot('a', 'camera-1', 0, 0.1004), shot('b', 'camera-1', 0.1, 0.2)], None),
    (6, [shot('a', 'camera-1', 0, 0.1), shot('b', 'camera-1', 0.1, 0.2), shot('c', 'camera-1', 0.3, 0.2)], None),
    # Zero start. Stored order is the edit order, so an unsorted list is not silently sorted.
    (6, [shot('a', 'camera-1', 0.5, 2)], 'storyboard_leading_gap'),
    (6, [shot('a', 'camera-1', 0.0006, 2)], 'storyboard_leading_gap'),
    (6, [shot('b', 'camera-1', 2, 1), shot('a', 'camera-1', 0, 2)], 'storyboard_leading_gap'),
    # No gaps, including one that only appears after normalization.
    (6, [shot('a', 'camera-1', 0, 1), shot('b', 'camera-1', 2, 1)], 'storyboard_internal_gap'),
    (6, [shot('a', 'camera-1', 0, 1), shot('b', 'camera-1', 1.0006, 1)], 'storyboard_internal_gap'),
    # No overlap.
    (6, [shot('a', 'camera-1', 0, 2), shot('b', 'camera-1', 1, 1)], 'storyboard_overlap'),
    (6, [shot('a', 'camera-1', 0, 2.0006), shot('b', 'camera-1', 2, 1)], 'storyboard_overlap'),
    # Positive duration, judged after normalization: 0.0004 s rounds down to nothing.
    (6, [shot('a', 'camera-1', 0, 0.0004)], 'storyboard_duration_invalid'),
    (6, [shot('a', 'camera-1', 0, 2), shot('b', 'camera-1', 2, 0.0004)], 'storyboard_duration_invalid'),
    # The end never passes the main duration, even one with sub-millisecond precision.
    (5, [shot('a', 'camera-1', 0, 3), shot('b', 'camera-1', 3, 3)], 'storyboard_exceeds_duration'),
    (6, [shot('a', 'camera-1', 0, 3), shot('b', 'camera-1', 3, 3.0006)], 'storyboard_exceeds_duration'),
    (6.0004, [shot('a', 'camera-1', 0, 3), shot('b', 'camera-1', 3, 3.0006)], 'storyboard_exceeds_duration'),
    # Every block references an existing camera and has an identity of its own.
    (6, [shot('a', 'camera-1', 0, 1), shot('b', 'camera-2', 1, 1)], 'storyboard_camera_unknown'),
    (6, [shot('a', 'camera-1', 0, 1), shot('a', 'camera-1', 1, 1)], 'storyboard_block_exists'),
])
def test_storyboard_invariant_reports_each_violation_with_its_stable_code(duration, shots, code):
    assert storyboard_code(duration, shots) == code


def test_storyboard_issue_names_the_document_and_the_offending_block():
    from opendirector.domain.storyboard_errors import STORYBOARD_MESSAGES
    from opendirector.domain.creation.storyboard import storyboard_issue
    document_id = uuid4()
    issue = storyboard_issue([shot('a', 'camera-1', 0, 1), shot('b', 'camera-1', 2, 1)], 6, {'camera-1'},
                             object_id=document_id)
    assert (issue.issue.code, issue.issue.objectId, issue.issue.field) == (
        'storyboard_internal_gap', document_id, 'data.shots.1')
    # The domain raises the Chinese catalog copy; the HTTP boundary selects the language by code.
    assert issue.issue.message == STORYBOARD_MESSAGES['storyboard_internal_gap'][0]


def create_director_stage(store, pid, session, *, shots=(), duration=6):
    """A Director Stage document and its canvas item, created through the shared commands."""
    document_id, item_id = uuid4(), uuid4()
    document = director_document(pid, document_id)
    document['data'].update(duration=duration, shots=list(shots))
    receipt = send(store, pid, 'creation.batch', session=session, operations=[
        dict(type='editor.create', payload=dict(document=document)),
        dict(type='canvas.show', payload=dict(item=dict(id=item_id, projectId=pid, kind='external',
            title='Director Stage', binding=dict(role='editor', objectRef=dict(id=document_id, kind='director')))))])
    assert receipt.status == 'applied', receipt
    return document_id, item_id


def stored_stage(store, pid, document_id):
    return next(d for d in store.snapshot(pid).editorDocuments if d.id == document_id)


def applied_document(pid, current, shots, **data):
    """The whole-document payload the canvas projection sends to save a Director Stage."""
    document = director_document(pid, current.id)
    document['revision'] = current.revision
    document['data'].update(shots=list(shots), **data)
    return document


@pytest.mark.parametrize('shots, code, field', [
    ([shot('a', 'camera-1', 1, 2)], 'storyboard_leading_gap', 'data.shots.0'),
    ([shot('a', 'camera-1', 0, 1), shot('b', 'camera-1', 2, 1)], 'storyboard_internal_gap', 'data.shots.1'),
    ([shot('a', 'camera-1', 0, 2), shot('b', 'camera-1', 1, 1)], 'storyboard_overlap', 'data.shots.1'),
    ([shot('a', 'camera-1', 0, 7)], 'storyboard_exceeds_duration', 'data.shots.0'),
    ([shot('a', 'camera-1', 0, 1), shot('b', 'camera-2', 1, 1)], 'storyboard_camera_unknown', 'data.shots.1'),
    ([shot('a', 'camera-1', 0, 1), shot('a', 'camera-1', 1, 1)], 'storyboard_block_exists', 'data.shots.1'),
])
def test_director_writes_reject_a_discontinuous_storyboard_and_change_nothing(project, shots, code, field):
    store, pid, session = project
    document_id, _ = create_director_stage(store, pid, session)
    current = stored_stage(store, pid, document_id)
    # Applying and saving replace the whole document; both are the same write boundary.
    for kind in ('director.apply', 'editor.save'):
        receipt = send(store, pid, kind, session=session, versions=[ver('editor_document', current)],
                       document=applied_document(pid, current, shots))
        assert receipt.status == 'rejected', receipt
        assert [(issue.code, issue.objectId, issue.field) for issue in receipt.issues] == [(code, document_id, field)]
        assert stored_stage(store, pid, document_id) == current
    # Creating a document enters the same project state.
    fresh = director_document(pid, uuid4())
    fresh['data']['shots'] = list(shots)
    created = send(store, pid, 'editor.create', session=session, document=fresh)
    assert created.status == 'rejected' and created.issues[0].code == code
    assert all(document.id != fresh['id'] for document in store.snapshot(pid).editorDocuments)


def test_director_writes_normalize_block_times_to_milliseconds_once(project):
    store, pid, session = project
    document_id, _ = create_director_stage(store, pid, session)
    current = stored_stage(store, pid, document_id)
    # 1.2345 lands exactly between two milliseconds and rounds up; Python's round() would round it down.
    receipt = send(store, pid, 'director.apply', session=session, versions=[ver('editor_document', current)],
                   document=applied_document(pid, current, [
                       shot('a', 'camera-1', 0.0004, 1.2346), shot('b', 'camera-1', 1.235, 1.2345),
                       shot('c', 'camera-1', 2.47, 0.3)]))
    assert receipt.status == 'applied', receipt
    assert [(s.id, s.start, s.duration) for s in stored_stage(store, pid, document_id).data.shots] == [
        ('a', 0.0, 1.235), ('b', 1.235, 1.235), ('c', 2.47, 0.3)]


def stored_commit_document(store, pid, document_id):
    """One director document exactly as it is serialized in the project's head commit."""
    head = json.loads((store.root / 'Unified' / 'commits' / f'{store.head(pid)}.json').read_text(encoding='utf-8'))
    return json.dumps(next(d for d in head['snapshot']['editorDocuments'] if d['id'] == str(document_id)),
                      ensure_ascii=False)


def store_legacy_stage(store, pid, session, shots, *, duration=6):
    """A Director Stage written by a service that predates the continuity rule."""
    document_id = uuid4()
    document = director_document(pid, document_id)
    document['data'].update(duration=duration, shots=list(shots))

    def written_by_an_older_service(before):
        # No Storyboard rule runs when a snapshot is validated, so the store still accepts
        # what a service without the continuity rule wrote.
        data = before.model_dump(mode='json')
        data['editorDocuments'].append(document)
        return ProjectSnapshot.model_validate(data)

    older_create = parse_command(dict(commandId=uuid4(), projectId=pid, type='editor.create',
                                      payload=dict(document=document)))
    assert store.commit(older_create, written_by_an_older_service, session=session).status == 'applied'
    return document_id


def test_a_project_stored_with_sparse_shots_loads_and_keeps_its_stage_until_a_valid_write(project):
    store, pid, session = project
    sparse = [shot('a', 'camera-1', 1, 1), shot('b', 'camera-1', 4, 0.000412)]
    document_id = store_legacy_stage(store, pid, session, sparse)

    # It still loads, from disk, with the sparse blocks exactly as they were stored.
    reopened = CreationProjects(LocalProjects(store.local.repository))
    legacy = next(d for d in reopened.snapshot(pid).editorDocuments if d.id == document_id)
    assert [(s.id, s.start, s.duration) for s in legacy.data.shots] == [('a', 1, 1), ('b', 4, 0.000412)]
    stored = stored_commit_document(reopened, pid, document_id)

    # Every Director Stage write on it is rejected with the stable code and changes nothing:
    # re-saving the sparse content, saving it through the editor path, or editing around it.
    for kind, shots, code in (('director.apply', sparse, 'storyboard_leading_gap'),
                              ('editor.save', sparse, 'storyboard_leading_gap'),
                              ('director.apply', [shot('b', 'camera-1', 4, 1)], 'storyboard_leading_gap'),
                              ('editor.save', [shot('a', 'camera-1', 0, 1), shot('b', 'camera-1', 2, 1)],
                               'storyboard_internal_gap')):
        receipt = send(reopened, pid, kind, session=session, versions=[ver('editor_document', legacy)],
                       document=applied_document(pid, legacy, shots))
        assert receipt.status == 'rejected', receipt
        assert [(issue.code, issue.objectId) for issue in receipt.issues] == [(code, document_id)]
    assert stored_commit_document(reopened, pid, document_id) == stored

    # A read and an unrelated command leave the stored blocks alone; they are not
    # compacted, filled or rewritten to millisecond precision.
    other = uuid4()
    assert send(reopened, pid, 'canvas.show', session=session, item=dict(
        id=other, projectId=pid, kind='image', title='Other',
        binding=dict(role='empty', draftSpec=None, manualText=None))).status == 'applied'
    assert stored_stage(reopened, pid, document_id) == legacy
    assert stored_commit_document(reopened, pid, document_id) == stored

    # The project is not bricked: a continuous Storyboard is still accepted and normalized.
    fixed = send(reopened, pid, 'director.apply', session=session, versions=[ver('editor_document', legacy)],
                 document=applied_document(pid, legacy, [shot('a', 'camera-1', 0, 2), shot('b', 'camera-1', 2.0004, 1)]))
    assert fixed.status == 'applied', fixed
    assert [(s.id, s.start, s.duration) for s in stored_stage(reopened, pid, document_id).data.shots] == [
        ('a', 0.0, 2.0), ('b', 2.0, 1.0)]


@pytest.mark.parametrize('shots', [
    [shot('a', 'camera-2', 0, 1)],
    [shot('a', 'camera-1', 0, 2), shot('b', 'camera-1', 1, 1)],
    [shot('a', 'camera-1', 0, 7)],
    [shot('a', 'camera-1', 0, 1), shot('a', 'camera-1', 1, 1)],
])
def test_the_stored_director_model_still_rejects_broken_shots_but_never_gaps(shots):
    data = director_document(uuid4(), uuid4())['data']
    # Stored snapshots are still validated by the model: these never load.
    with pytest.raises(ValidationError):
        DirectorData.model_validate({**data, 'shots': shots})
    # A gap is not a model rule, so a project stored before the continuity rule keeps loading.
    stored = DirectorData.model_validate({**data, 'shots': [shot('a', 'camera-1', 1, 1), shot('b', 'camera-1', 4, 1)]})
    assert [(s.id, s.start) for s in stored.shots] == [('a', 1), ('b', 4)]


def test_an_incoming_director_document_dumps_exactly_like_the_stored_one():
    # Commit records store commands and idempotent replay compares their fingerprints, so
    # the type a command is parsed with must serialize exactly like the stored document.
    value = director_document(uuid4(), uuid4())
    value['data']['shots'] = [shot('a', 'camera-1', 0, 1.5)]
    assert DirectorDocumentWrite.model_validate(value).model_dump(mode='json') == (
        DirectorDocument.model_validate(value).model_dump(mode='json'))


def test_the_stored_model_is_the_last_line_of_defence_for_a_director_write(project):
    store, pid, session = project
    # Storyboard playback without any block is not a continuity violation, so the write
    # boundary lets it through; the stored model still refuses to keep it.
    document = director_document(pid, uuid4())
    document['data']['cameraSource'] = 'storyboard'
    receipt = send(store, pid, 'editor.create', session=session, document=document)
    assert receipt.status == 'rejected' and receipt.issues[0].code == 'invalid_input'
    assert not store.snapshot(pid).editorDocuments


def append(store, pid, session, document, block_id, *, camera_id='camera-1', command_id=None):
    command = parse_command(dict(commandId=command_id or uuid4(), projectId=pid, type='director.storyboard.append',
        expectedVersions=[ver('editor_document', document)],
        payload=dict(documentId=document.id, cameraId=camera_id, blockId=block_id)))
    return store.execute(command, session=session)


def test_appending_an_existing_camera_adds_a_two_second_block_at_the_end_of_the_storyboard(project):
    store, pid, session = project
    document_id, _ = create_director_stage(store, pid, session)
    current = stored_stage(store, pid, document_id)
    receipt = append(store, pid, session, current, 'block-a')
    assert receipt.status == 'applied', receipt
    assert [(v.objectType, v.id, v.revision) for v in receipt.changed] == [('editor_document', document_id, 2)]
    # The same camera can be used again; every use is a block of its own.
    second = append(store, pid, session, stored_stage(store, pid, document_id), 'block-b')
    assert second.status == 'applied', second
    saved = stored_stage(store, pid, document_id)
    assert [(s.id, s.cameraId, s.start, s.duration) for s in saved.data.shots] == [
        ('block-a', 'camera-1', 0.0, 2.0), ('block-b', 'camera-1', 2.0, 2.0)]
    # The receipt and the change event that carries it name the same change.
    event = store.changes(pid, after=second.eventCursor - 1)['events'][0]
    assert (event.commandId, event.cursor, event.source) == (second.commandId, second.eventCursor, 'ui')
    assert [(c.version.objectType, c.version.id, c.version.revision, c.change) for c in event.changed] == [
        ('editor_document', document_id, 3, 'updated')]
    assert receipt.eventCursor == second.eventCursor - 1
    # Reopened from disk, the blocks keep their identity, order, cameras and times.
    assert stored_stage(CreationProjects(LocalProjects(store.local.repository)), pid, document_id) == saved


@pytest.mark.parametrize('duration, blocks, expected', [
    # Two seconds by default.
    (6, ['a', 'b'], [('a', 0.0, 2.0), ('b', 2.0, 2.0)]),
    # Less than two seconds left: the block takes all of the remaining time.
    (5, ['a', 'b', 'c'], [('a', 0.0, 2.0), ('b', 2.0, 2.0), ('c', 4.0, 1.0)]),
    (3.5, ['a', 'b'], [('a', 0.0, 2.0), ('b', 2.0, 1.5)]),
    (0.5, ['a'], [('a', 0.0, 0.5)]),
    # A remainder with sub-millisecond precision is normalized, but the block never runs
    # past the main duration: rounding up gives a millisecond back instead.
    (4.3456, ['a', 'b', 'c'], [('a', 0.0, 2.0), ('b', 2.0, 2.0), ('c', 4.0, 0.345)]),
    (3.9996, ['a', 'b'], [('a', 0.0, 2.0), ('b', 2.0, 1.999)]),
    (3.0006, ['a', 'b'], [('a', 0.0, 2.0), ('b', 2.0, 1.0)]),
    (4.0006, ['a', 'b'], [('a', 0.0, 2.0), ('b', 2.0, 2.0)]),
    (0.0015, ['a'], [('a', 0.0, 0.001)]),
])
def test_an_appended_block_takes_two_seconds_or_whatever_time_is_left(project, duration, blocks, expected):
    store, pid, session = project
    document_id, _ = create_director_stage(store, pid, session, duration=duration)
    for block in blocks:
        receipt = append(store, pid, session, stored_stage(store, pid, document_id), block)
        assert receipt.status == 'applied', receipt
    assert [(s.id, s.start, s.duration) for s in stored_stage(store, pid, document_id).data.shots] == expected


@pytest.mark.parametrize('duration, blocks', [
    (4, ['a', 'b', 'c']),      # the Storyboard already reaches the main duration
    (2, ['a', 'b']),
    (0.0004, ['a']),           # less than half a millisecond: nothing usable
    (2.0004, ['a', 'b']),
    (2.0006, ['a', 'b']),      # one millisecond would run past a sub-millisecond main duration
])
def test_appending_is_rejected_when_no_positive_time_remains(project, duration, blocks):
    store, pid, session = project
    document_id, _ = create_director_stage(store, pid, session, duration=duration)
    for block in blocks[:-1]:
        assert append(store, pid, session, stored_stage(store, pid, document_id), block).status == 'applied'
    current = stored_stage(store, pid, document_id)
    receipt = append(store, pid, session, current, blocks[-1])
    assert receipt.status == 'rejected' and receipt.issues[0].code == 'storyboard_exhausted'
    assert stored_stage(store, pid, document_id) == current


def test_appending_reports_an_unknown_camera_or_a_used_block_identity(project):
    store, pid, session = project
    document_id, _ = create_director_stage(store, pid, session)
    current = stored_stage(store, pid, document_id)
    unknown = append(store, pid, session, current, 'block-a', camera_id='camera-9')
    assert (unknown.status, unknown.issues[0].code, unknown.issues[0].objectId) == (
        'rejected', 'storyboard_camera_unknown', document_id)
    assert stored_stage(store, pid, document_id) == current
    assert append(store, pid, session, current, 'block-a').status == 'applied'
    used = append(store, pid, session, stored_stage(store, pid, document_id), 'block-a')
    assert (used.status, used.issues[0].code) == ('rejected', 'storyboard_block_exists')
    assert [s.id for s in stored_stage(store, pid, document_id).data.shots] == ['block-a']


def test_appending_to_a_stored_discontinuous_storyboard_is_rejected_with_its_reason(project):
    store, pid, session = project
    document_id = store_legacy_stage(store, pid, session, [shot('a', 'camera-1', 1, 1), shot('b', 'camera-1', 4, 1)])
    legacy = stored_stage(store, pid, document_id)
    receipt = append(store, pid, session, legacy, 'block-c')
    assert (receipt.status, receipt.issues[0].code) == ('rejected', 'storyboard_leading_gap')
    assert stored_stage(store, pid, document_id) == legacy


def test_appending_shares_command_identity_versions_and_locks_with_other_writes(project):
    store, pid, session = project
    document_id, item_id = create_director_stage(store, pid, session)
    current = stored_stage(store, pid, document_id)
    # Replaying the same command ID returns the original receipt and adds nothing.
    command_id = uuid4()
    first = append(store, pid, session, current, 'block-a', command_id=command_id)
    assert append(store, pid, session, current, 'block-a', command_id=command_id) == first
    applied = stored_stage(store, pid, document_id)
    assert [s.id for s in applied.data.shots] == ['block-a'] and applied.revision == current.revision + 1
    # The same command ID with different input is a conflict, never a second append.
    with pytest.raises(ProjectError) as conflict:
        append(store, pid, session, current, 'block-b', command_id=command_id)
    assert conflict.value.code == 'command_conflict'
    # A stale document version is rejected and nothing is appended.
    stale = append(store, pid, session, current, 'block-b')
    assert (stale.status, stale.issues[0].code) == ('rejected', 'revision_conflict')
    # The document's current version is mandatory.
    with pytest.raises(ValidationError, match='expectedVersions missing current versions'):
        parse_command(dict(commandId=uuid4(), projectId=pid, type='director.storyboard.append',
                          payload=dict(documentId=document_id, cameraId='camera-1', blockId='block-c')))
    # A locked canvas item blocks the write like every other Director Stage edit.
    item = next(i for i in store.snapshot(pid).canvasItems if i.id == item_id)
    assert send(store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', item)],
                itemId=item_id, locked=True).status == 'applied'
    locked = append(store, pid, session, stored_stage(store, pid, document_id), 'block-b')
    assert (locked.status, locked.issues[0].code) == ('rejected', 'role_restricted')
    assert stored_stage(store, pid, document_id) == applied
    # Only a Director Stage document carries a Storyboard.
    stack = dict(id=uuid4(), projectId=pid, revision=1, kind='stack', inputConnections=[], data=dict(nodeIds=[]))
    assert send(store, pid, 'editor.create', session=session, document=stack).status == 'applied'
    other = next(d for d in store.snapshot(pid).editorDocuments if d.id == stack['id'])
    receipt = append(store, pid, session, other, 'block-a')
    assert (receipt.status, receipt.issues[0].code) == ('rejected', 'role_restricted')
    assert other.data == next(d for d in store.snapshot(pid).editorDocuments if d.id == stack['id']).data


def test_the_service_itself_refuses_an_unnamed_block(project):
    # The payload contract rejects a blank identity before the service runs. An internal
    # caller that assembles a command without that validation still cannot append one.
    store, pid, session = project
    document_id, _ = create_director_stage(store, pid, session)
    current = stored_stage(store, pid, document_id)
    command = parse_command(dict(commandId=uuid4(), projectId=pid, type='director.storyboard.append',
        expectedVersions=[ver('editor_document', current)],
        payload=dict(documentId=document_id, cameraId='camera-1', blockId='placeholder')))
    unnamed = command.model_copy(update={'payload': command.payload.model_copy(update={'blockId': ' '})})
    receipt = store.execute(unnamed, session=session)
    assert (receipt.status, receipt.issues[0].code) == ('rejected', 'storyboard_block_invalid')
    assert stored_stage(store, pid, document_id) == current


def test_an_appended_block_is_one_undo_step_and_redo_restores_it(project):
    store, pid, session = project
    document_id, _ = create_director_stage(store, pid, session)
    current = stored_stage(store, pid, document_id)
    append(store, pid, session, current, 'block-a')
    second = append(store, pid, session, stored_stage(store, pid, document_id), 'block-b')
    after = stored_stage(store, pid, document_id)
    assert [(s.id, s.start, s.duration) for s in after.data.shots] == [('block-a', 0.0, 2.0), ('block-b', 2.0, 2.0)]

    undone = send(store, pid, 'history.undo', session=session, versions=[ver('editor_document', after)],
                  targetCommandId=second.commandId)
    assert undone.status == 'applied', undone
    one = stored_stage(store, pid, document_id)
    # Exactly the appended block is gone; nothing else in the document moved.
    assert [(s.id, s.start, s.duration) for s in one.data.shots] == [('block-a', 0.0, 2.0)]
    assert one.data.model_dump(mode='json', exclude={'shots'}) == after.data.model_dump(mode='json', exclude={'shots'})
    assert one.revision == after.revision + 1

    redone = send(store, pid, 'history.redo', session=session, versions=[ver('editor_document', one)],
                  targetCommandId=second.commandId)
    assert redone.status == 'applied', redone
    again = stored_stage(store, pid, document_id)
    # The same block comes back with the same identity, order and times.
    assert again.data == after.data and again.revision == one.revision + 1


def read_storyboard(store, pid, document_id):
    from pydantic import TypeAdapter
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    query = TypeAdapter(Query).validate_python(dict(
        type='director.storyboard.get', queryId=uuid4(), projectId=pid, objectId=document_id))
    result = CreationCanvas(store).query_snapshot(query)
    return result.model_dump(mode='json') if hasattr(result, 'model_dump') else result


def test_the_storyboard_query_reports_stored_blocks_and_the_document_version(project):
    store, pid, session = project
    document_id, _ = create_director_stage(store, pid, session, duration=5)
    assert read_storyboard(store, pid, document_id) == dict(
        documentId=str(document_id), version=1, storyboardEnd=0.0, canAppend=True, cannotAppendReason=None, blocks=[])
    current = stored_stage(store, pid, document_id)
    for block in ('block-a', 'block-b', 'block-c'):
        assert append(store, pid, session, current, block).status == 'applied'
        current = stored_stage(store, pid, document_id)
    # Stored order, the applied durations, the document version, and why no block can follow.
    assert read_storyboard(store, pid, document_id) == dict(
        documentId=str(document_id), version=4, storyboardEnd=5.0, canAppend=False, cannotAppendReason='storyboard_exhausted',
        blocks=[dict(id='block-a', cameraId='camera-1', order=0, start=0.0, duration=2.0),
                dict(id='block-b', cameraId='camera-1', order=1, start=2.0, duration=2.0),
                dict(id='block-c', cameraId='camera-1', order=2, start=4.0, duration=1.0)])


@pytest.mark.parametrize('shots, end, reason, blocks', [
    ([shot('a', 'camera-1', 1, 1), shot('b', 'camera-1', 4, 0.000412)], 4.0, 'storyboard_leading_gap',
     [dict(id='a', cameraId='camera-1', order=0, start=1.0, duration=1.0),
      dict(id='b', cameraId='camera-1', order=1, start=4.0, duration=0.000412)]),
    ([shot('a', 'camera-1', 0, 1), shot('b', 'camera-1', 2, 1)], 3.0, 'storyboard_internal_gap',
     [dict(id='a', cameraId='camera-1', order=0, start=0.0, duration=1.0),
      dict(id='b', cameraId='camera-1', order=1, start=2.0, duration=1.0)]),
])
def test_the_storyboard_query_reports_a_stored_discontinuous_track_as_it_is(project, shots, end, reason, blocks):
    store, pid, session = project
    document_id = store_legacy_stage(store, pid, session, shots)
    # Nothing is sorted, compacted or repaired: the blocks keep their stored times and the
    # stable reason explains why no block can be appended.
    assert read_storyboard(store, pid, document_id) == dict(
        documentId=str(document_id), version=1, storyboardEnd=end, canAppend=False,
        cannotAppendReason=reason, blocks=blocks)


def test_the_storyboard_query_names_a_missing_or_foreign_document(project):
    store, pid, session = project
    with pytest.raises(ContractError) as missing:
        read_storyboard(store, pid, uuid4())
    assert missing.value.issue.code == 'missing_object'
    stack = dict(id=uuid4(), projectId=pid, revision=1, kind='stack', inputConnections=[], data=dict(nodeIds=[]))
    assert send(store, pid, 'editor.create', session=session, document=stack).status == 'applied'
    with pytest.raises(ContractError) as foreign:
        read_storyboard(store, pid, stack['id'])
    assert foreign.value.issue.code == 'role_restricted'


def test_storyboard_rejections_reach_the_canvas_in_the_callers_language(project):
    from fastapi.testclient import TestClient
    from opendirector.domain.storyboard_errors import STORYBOARD_MESSAGES
    from opendirector_api.main import create_app
    store, pid, session = project
    document_id, _ = create_director_stage(store, pid, session)
    current = stored_stage(store, pid, document_id)
    http = TestClient(create_app(store.local), headers={'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session})
    path = f'/api/creation/projects/{pid}/commands'
    for kind, payload, code in (
            ('director.apply', dict(document=applied_document(pid, current, [shot('a', 'camera-1', 1, 1)])),
             'storyboard_leading_gap'),
            ('director.storyboard.append', dict(documentId=str(document_id), cameraId='camera-9', blockId='block-a'),
             'storyboard_camera_unknown')):
        command = parse_command(dict(commandId=uuid4(), projectId=pid, type=kind,
                                     expectedVersions=[ver('editor_document', current)], payload=payload))
        zh = http.post(path, json=command.model_dump(mode='json'), headers={'Accept-Language': 'zh-CN'})
        # The second post is the idempotent replay of the same command, shown again in English.
        en = http.post(path, json=command.model_dump(mode='json'), headers={'Accept-Language': 'en-US'})
        assert zh.status_code == en.status_code == 200
        assert zh.json()['issues'][0]['code'] == en.json()['issues'][0]['code'] == code
        assert zh.json()['issues'][0]['message'] == STORYBOARD_MESSAGES[code][0]
        assert en.json()['issues'][0]['message'] == STORYBOARD_MESSAGES[code][1]
    assert stored_stage(store, pid, document_id) == current


def test_the_canvas_and_the_agent_reach_the_same_storyboard_state_and_rejection_codes(tmp_path):
    from fastapi.testclient import TestClient
    from opendirector.agent.tools import AgentTools
    from opendirector_api.main import create_app
    local = LocalProjects(tmp_path)
    document_id = uuid4()

    def summary(receipt):
        return (receipt['status'], tuple(issue['code'] for issue in receipt['issues']),
                tuple((change['objectType'], change['id'], change['revision']) for change in receipt['changed']))

    async def journey(source):
        """The same Storyboard edits and reads, sent through one entry point."""
        store = CreationProjects(local)
        pid = uuid4()
        assert send(store, pid, 'project.create', name=f'Stage {source}').status == 'applied'
        session = str(uuid4())
        store.open(pid, session)
        document = director_document(pid, document_id)
        document['data']['duration'] = 5
        assert send(store, pid, 'editor.create', session=session, document=document).status == 'applied'
        http = TestClient(create_app(local), headers={'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session})
        tools = AgentTools(store, None, None)
        commands, queries = f'/api/creation/projects/{pid}/commands', f'/api/creation/projects/{pid}/queries'

        async def read():
            if source == 'ui':
                response = http.post(queries, json=dict(queryId=str(uuid4()), projectId=str(pid),
                                                        type='director.storyboard.get', objectId=str(document_id)))
                assert response.status_code == 200, response.text
                return response.json()
            return await tools.execute(pid, uuid4(), session, 'read', 'query',
                                       dict(type='director.storyboard.get', objectId=str(document_id)), [], None)

        async def run(kind, payload):
            # The canvas sends the command over HTTP; the Agent calls its execute_command tool.
            version = [dict(objectType='editor_document', id=str(document_id), revision=(await read())['version'])]
            if source == 'ui':
                command = parse_command(dict(commandId=uuid4(), projectId=pid, type=kind,
                                             expectedVersions=version, payload=payload))
                response = http.post(commands, headers={'Accept-Language': 'en-US'}, json=command.model_dump(mode='json'))
                assert response.status_code == 200, response.text
                return response.json()
            # Each Agent call is its own turn, so every command gets its own identity.
            return await tools.execute(pid, uuid4(), session, 'write', 'execute_command',
                                       dict(type=kind, expectedVersions=version, payload=payload), [], None)

        outcomes = []

        def record(receipt):
            outcomes.append(summary(receipt))
            return receipt

        def block(identity, camera='camera-1'):
            return dict(documentId=str(document_id), cameraId=camera, blockId=identity)

        record(await run('director.storyboard.append', block('block-a')))
        record(await run('director.storyboard.append', block('block-a')))
        record(await run('director.storyboard.append', block('block-z', 'camera-9')))
        record(await run('director.storyboard.append', block('block-b')))
        last = record(await run('director.storyboard.append', block('block-c')))
        record(await run('director.storyboard.append', block('block-d')))
        sparse = applied_document(pid, stored_stage(store, pid, document_id), [shot('a', 'camera-1', 1, 1)])
        record(await run('director.apply', dict(document=sparse)))
        state = await read()
        record(await run('history.undo', dict(targetCommandId=last['commandId'])))
        record(await run('history.redo', dict(targetCommandId=last['commandId'])))
        return outcomes, state, await read()

    canvas, agent = asyncio.run(journey('ui')), asyncio.run(journey('agent'))
    document = ('editor_document', str(document_id))
    storyboard = dict(documentId=str(document_id), storyboardEnd=5.0, canAppend=False,
                      cannotAppendReason='storyboard_exhausted',
                      blocks=[dict(id='block-a', cameraId='camera-1', order=0, start=0.0, duration=2.0),
                              dict(id='block-b', cameraId='camera-1', order=1, start=2.0, duration=2.0),
                              dict(id='block-c', cameraId='camera-1', order=2, start=4.0, duration=1.0)])
    expected = (
        # Two appends land, three are refused with their codes, a sparse save is refused,
        # and undo and redo each move the document revision once.
        [('applied', (), ((document[0], document[1], 2),)),
         ('rejected', ('storyboard_block_exists',), ()),
         ('rejected', ('storyboard_camera_unknown',), ()),
         ('applied', (), ((*document, 3),)),
         ('applied', (), ((*document, 4),)),
         ('rejected', ('storyboard_exhausted',), ()),
         ('rejected', ('storyboard_leading_gap',), ()),
         ('applied', (), ((*document, 5),)),
         ('applied', (), ((*document, 6),))],
        # Read before undo, then after undo and redo: the same blocks come back.
        dict(storyboard, version=4), dict(storyboard, version=6))
    # The canvas over HTTP and the Agent through execute_command and query agree with each
    # other, and with the specification: same codes, same changed versions, same blocks.
    assert canvas == agent
    assert canvas == expected


def test_storyboard_times_and_verdicts_match_the_typescript_domain_case_for_case():
    """tests/fixtures/director-storyboard.json drives tests/canvasStage.test.ts with the same cases."""
    from pathlib import Path
    from opendirector.domain.creation.storyboard import (
        appended_block, normalize_storyboard_time, storyboard_issue, storyboard_state)
    fixture = json.loads((Path(__file__).parent / 'fixtures' / 'director-storyboard.json').read_text(encoding='utf-8'))
    for case in fixture['times']:
        assert normalize_storyboard_time(case['value']) == case['normalized'], case
    for track in fixture['tracks']:
        shots = [dict(id=i, cameraId=c, start=s, duration=d) for i, c, s, d in track['shots']]
        issue = storyboard_issue(shots, track['duration'], {'camera-1'})
        assert (None if issue is None else issue.issue.code) == track['issue'], track['name']
        assert (None if issue is None else issue.issue.field) == (
            None if track['issueIndex'] is None else f"data.shots.{track['issueIndex']}"), track['name']
        state = storyboard_state(uuid4(), 3, shots, track['duration'], {'camera-1'}).model_dump(mode='json')
        assert (state['storyboardEnd'], state['canAppend'], state['cannotAppendReason']) == (
            track['end'], track['canAppend'], track['cannotAppendReason']), track['name']
        assert [(b['id'], b['cameraId'], b['order'], b['start'], b['duration']) for b in state['blocks']] == [
            (i, c, order, s, d) for order, (i, c, s, d) in enumerate(track['shots'])], track['name']
        # The service refuses to append to a track that is not continuous before it places a block.
        if track['issue'] is None:
            assert appended_block(shots, track['duration']) == (
                None if track['next'] is None else tuple(track['next'])), track['name']


def test_storyboard_reorders_match_the_typescript_domain_case_for_case():
    """tests/fixtures/director-storyboard.json drives tests/canvasStage.test.ts with the same cases."""
    from pathlib import Path
    from opendirector.domain.creation.storyboard import pack_storyboard, storyboard_end, storyboard_issue
    fixture = json.loads((Path(__file__).parent / 'fixtures' / 'director-storyboard.json').read_text(encoding='utf-8'))
    for case in fixture['reorders']:
        by_id = {i: shot(i, c, s, d) for i, c, s, d in case['shots']}
        packed = pack_storyboard([by_id[i] for i in case['order']])
        # Every block keeps its identity, its camera and its length, and starts where the one before it ends.
        assert [(s['id'], s['cameraId'], s['start'], s['duration']) for s in packed] == [
            tuple(x) for x in case['laid']], case['name']
        assert storyboard_issue(packed, case['duration'], {c for _, c, _, _ in case['shots']}) is None, case['name']
        assert storyboard_end(packed) == case['end'], case['name']


def test_a_reorder_stores_each_case_of_the_shared_fixture(project):
    """What the canvas predicts for a drag is what the shared command stores, case for case.

    Each track is stored the way an older service wrote it, so lengths that were never
    rounded to milliseconds are kept and are laid out from the values as stored.
    """
    store, pid, session = project
    from pathlib import Path
    fixture = json.loads((Path(__file__).parent / 'fixtures' / 'director-storyboard.json').read_text(encoding='utf-8'))
    for case in fixture['reorders']:
        identity = store_legacy_stage(store, pid, session, [
            shot(i, c, s, d) for i, c, s, d in case['shots']], duration=case['duration'])
        before = stored_stage(store, pid, identity)
        receipt = send(store, pid, 'director.storyboard.reorder', session=session,
                       versions=[ver('editor_document', before)], documentId=identity, blockIds=case['order'])
        assert receipt.status in ('applied', 'noop'), (case['name'], receipt)
        stored = stored_stage(store, pid, identity).data.shots
        assert [(s.id, s.cameraId, s.start, s.duration) for s in stored] == [
            tuple(x) for x in case['laid']], case['name']
        assert read_storyboard(store, pid, identity)['storyboardEnd'] == case['end'], case['name']


def test_storyboard_reorder_preserves_repeated_cameras_and_durations(project):
    store, pid, session = project
    document_id, _ = create_director_stage(
        store, pid, session, duration=10,
        shots=[shot('a', 'camera-1', 0, 2), shot('b', 'camera-1', 2, 1.25),
               shot('c', 'camera-1', 3.25, 2), shot('d', 'camera-1', 5.25, 0.75)])
    current = stored_stage(store, pid, document_id)
    receipt = send(store, pid, 'director.storyboard.reorder', session=session,
                   versions=[ver('editor_document', current)], documentId=document_id,
                   blockIds=['d', 'a', 'b', 'c'])
    assert receipt.status == 'applied'
    state = read_storyboard(store, pid, document_id)
    assert [(b['id'], b['cameraId'], b['start'], b['duration']) for b in state['blocks']] == [
        ('d', 'camera-1', 0, 0.75), ('a', 'camera-1', 0.75, 2),
        ('b', 'camera-1', 2.75, 1.25), ('c', 'camera-1', 4, 2)]


def test_storyboard_resize_shifts_later_blocks_and_is_one_history_step(project):
    store, pid, session = project
    document_id, _ = create_director_stage(
        store, pid, session, duration=10,
        shots=[shot('a', 'camera-1', 0, 2), shot('b', 'camera-1', 2, 1), shot('c', 'camera-1', 3, 1)])
    before = stored_stage(store, pid, document_id)
    resized = send(store, pid, 'director.storyboard.resize', session=session,
                   versions=[ver('editor_document', before)], documentId=document_id, blockId='b', duration=2.25)
    assert resized.status == 'applied'
    after = stored_stage(store, pid, document_id)
    assert after.data.shots[-1].start == 4.25
    assert after.data.shots[-1].duration == 1
    assert before.data.model_dump(exclude={'shots'}) == after.data.model_dump(exclude={'shots'})
    undone = send(store, pid, 'history.undo', session=session,
                  versions=[ver('editor_document', after)], targetCommandId=resized.commandId)
    assert undone.status == 'applied', undone
    assert stored_stage(store, pid, document_id).data == before.data
    restored = stored_stage(store, pid, document_id)
    redone = send(store, pid, 'history.redo', session=session,
                  versions=[ver('editor_document', restored)], targetCommandId=resized.commandId)
    assert redone.status == 'applied'
    assert stored_stage(store, pid, document_id).data == after.data
    for duration, reason in ((0, 'storyboard_duration_invalid'), (8, 'storyboard_exceeds_duration')):
        current = stored_stage(store, pid, document_id)
        rejected = send(store, pid, 'director.storyboard.resize', session=session,
                        versions=[ver('editor_document', current)], documentId=document_id, blockId='c', duration=duration)
        assert rejected.status == 'rejected' and rejected.issues[0].code == reason
        assert stored_stage(store, pid, document_id) == current
    current = stored_stage(store, pid, document_id)
    assert send(store, pid, 'director.storyboard.resize', session=session,
                versions=[ver('editor_document', current)], documentId=document_id, blockId='c', duration=2).status == 'applied'
    assert read_storyboard(store, pid, document_id)['storyboardEnd'] == 6.25


@pytest.mark.parametrize('kind, first, different, invalid, code', [
    ('reorder', {'blockIds': ['b', 'a']}, {'blockIds': ['a', 'b']},
     {'blockIds': ['a', 'a']}, 'storyboard_order_invalid'),
    ('delete', {'blockId': 'a'}, {'blockId': 'b'}, {'blockId': 'missing'}, 'storyboard_block_unknown'),
    ('resize', {'blockId': 'a', 'duration': 1}, {'blockId': 'a', 'duration': 3},
     {'blockId': 'missing', 'duration': 1}, 'storyboard_block_unknown'),
])
def test_storyboard_edits_share_identity_version_and_lock_rules(project, kind, first, different, invalid, code):
    store, pid, session = project
    document_id, item_id = create_director_stage(
        store, pid, session, shots=[shot('a', 'camera-1', 0, 2), shot('b', 'camera-1', 2, 2)])
    before = stored_stage(store, pid, document_id)

    def run(payload, document=before, command_id=None):
        command = parse_command(dict(commandId=command_id or uuid4(), projectId=pid,
            type=f'director.storyboard.{kind}', expectedVersions=[ver('editor_document', document)],
            payload=dict(documentId=document_id, **payload)))
        return store.execute(command, session=session)

    identity = uuid4()
    applied = run(first, command_id=identity)
    assert applied.status == 'applied'
    assert run(first, command_id=identity) == applied
    with pytest.raises(ProjectError) as conflict:
        run(different, command_id=identity)
    assert conflict.value.code == 'command_conflict'
    stale = run(different)
    assert stale.status == 'rejected' and stale.issues[0].code == 'revision_conflict'
    current = stored_stage(store, pid, document_id)
    rejected = run(invalid, document=current)
    assert rejected.status == 'rejected' and rejected.issues[0].code == code
    item = next(i for i in store.snapshot(pid).canvasItems if i.id == item_id)
    assert send(store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', item)],
                itemId=item_id, locked=True).status == 'applied'
    locked = run(different, document=current)
    assert locked.status == 'rejected' and locked.issues[0].code == 'role_restricted'
    assert stored_stage(store, pid, document_id) == current


def test_storyboard_batch_rolls_back_a_reorder_when_resize_fails(project):
    store, pid, session = project
    document_id, _ = create_director_stage(
        store, pid, session, shots=[shot('a', 'camera-1', 0, 1), shot('b', 'camera-1', 1, 2)])
    before = stored_stage(store, pid, document_id)
    result = send(store, pid, 'creation.batch', session=session, versions=[ver('editor_document', before)],
                  operations=[
                      dict(type='director.storyboard.reorder', payload=dict(documentId=document_id, blockIds=['b', 'a'])),
                      dict(type='director.storyboard.resize', payload=dict(documentId=document_id, blockId='b', duration=6)),
                  ])
    assert result.status == 'rejected' and result.issues[0].code == 'storyboard_exceeds_duration'
    assert not result.directorStoryboard
    assert stored_stage(store, pid, document_id) == before


def test_storyboard_edits_use_the_same_canvas_and_agent_contract(tmp_path):
    from fastapi.testclient import TestClient
    from opendirector.agent.tools import AgentTools
    from opendirector_api.main import create_app

    local = LocalProjects(tmp_path)
    store = CreationProjects(local)
    results = []
    for source in ('ui', 'agent'):
        pid = uuid4()
        assert send(store, pid, 'project.create', name=f'Storyboard {source}').status == 'applied'
        session = str(uuid4())
        store.open(pid, session)
        document_id = uuid4()
        document = director_document(pid, document_id)
        data = document['data']
        data['cameras'].append({**data['cameras'][0], 'id': 'camera-2'})
        data['shots'] = [shot('a', 'camera-1', 0, 2), shot('b', 'camera-2', 2, 1),
                         shot('c', 'camera-2', 3, 1)]
        assert send(store, pid, 'editor.create', session=session, document=document).status == 'applied'
        http = TestClient(create_app(local), headers={'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session})
        tools = AgentTools(store, None, None)

        receipts = []
        for kind, payload in (
            ('director.storyboard.reorder', {'blockIds': ['b', 'a', 'c']}),
            ('director.storyboard.resize', {'blockId': 'b', 'duration': 2.25}),
            ('director.storyboard.resize', {'blockId': 'b', 'duration': 6}),
            ('director.storyboard.delete', {'blockId': 'b'}),
            ('director.camera.delete', {'cameraId': 'camera-2'}),
            ('director.camera.delete', {'cameraId': 'camera-1'}),
        ):
            current = stored_stage(store, pid, document_id)
            command = dict(type=kind,
                           expectedVersions=[dict(objectType='editor_document', id=str(document_id), revision=current.revision)],
                           payload=dict(documentId=str(document_id), **payload))
            if source == 'ui':
                response = http.post(f'/api/creation/projects/{pid}/commands',
                                     json=dict(command, commandId=str(uuid4()), projectId=str(pid)))
                assert response.status_code == 200, response.text
                receipt = response.json()
            else:
                receipt = asyncio.run(tools.execute(
                    pid, uuid4(), session, 'write', 'execute_command', command, [], None))
            evidence = receipt.get('directorStoryboard', [])
            if receipt['status'] == 'rejected':
                assert not evidence
            else:
                assert len(evidence) == 1
                assert evidence[0]['operation'] == kind
                assert evidence[0]['documentId'] == str(document_id)
                assert evidence[0]['version'] == current.revision + 1
                assert evidence[0]['blocks'] == read_storyboard(store, pid, document_id)['blocks']
            receipts.append((receipt['status'], [issue['code'] for issue in receipt['issues']],
                             [change['revision'] for change in receipt['changed']],
                             [entry['removedBlockIds'] for entry in evidence]))
        camera_ids = [camera.id for camera in stored_stage(store, pid, document_id).data.cameras]
        results.append((receipts, read_storyboard(store, pid, document_id)['blocks'], camera_ids))

    expected = (
        [('applied', [], [2], [[]]), ('applied', [], [3], [[]]),
         ('rejected', ['storyboard_exceeds_duration'], [], []),
         ('applied', [], [4], [['b']]), ('applied', [], [5], [['c']]),
         ('rejected', ['director_camera_required'], [], [])],
        [dict(id='a', cameraId='camera-1', order=0, start=0, duration=2)], ['camera-1'])
    assert results == [expected, expected]


def test_storyboard_delete_ripples_middle_first_and_last_blocks(project):
    store, pid, session = project
    document_id, _ = create_director_stage(
        store, pid, session, shots=[shot('a', 'camera-1', 0, 1.25),
                                   shot('b', 'camera-1', 1.25, 2),
                                   shot('c', 'camera-1', 3.25, 0.75)])
    for deleted, expected in [('b', [('a', 0, 1.25), ('c', 1.25, 0.75)]),
                              ('a', [('c', 0, 0.75)]), ('c', [])]:
        before = stored_stage(store, pid, document_id)
        receipt = send(store, pid, 'director.storyboard.delete', session=session,
                       versions=[ver('editor_document', before)], documentId=document_id, blockId=deleted)
        assert receipt.status == 'applied'
        assert [(b['id'], b['start'], b['duration']) for b in read_storyboard(store, pid, document_id)['blocks']] == expected


def test_director_camera_delete_cascades_once_and_rolls_back_a_failed_batch(project):
    store, pid, session = project
    document = director_document(pid, uuid4())
    document_id = document['id']
    data = document['data']
    data['cameras'].append({**data['cameras'][0], 'id': 'camera-2'})
    data['activeCameraId'] = 'camera-2'
    data['cameraSource'] = 'storyboard'
    data['shots'] = [shot('a', 'camera-2', 0, 1), shot('b', 'camera-1', 1, 1.25),
                     shot('c', 'camera-2', 2.25, 2), shot('d', 'camera-1', 4.25, 0.75)]
    assert send(store, pid, 'editor.create', session=session, document=document).status == 'applied'
    before = stored_stage(store, pid, document_id)
    versions = [ver('editor_document', before)]
    operation = dict(type='director.camera.delete', payload=dict(documentId=document_id, cameraId='camera-2'))
    failed = send(store, pid, 'creation.batch', session=session, versions=versions, operations=[
        operation, dict(type='director.camera.delete', payload=dict(documentId=document_id, cameraId='camera-1')),
    ])
    assert failed.status == 'rejected' and failed.issues[0].code == 'director_camera_required'
    assert stored_stage(store, pid, document_id) == before
    deleted = send(store, pid, operation['type'], session=session, versions=versions, **operation['payload'])
    assert deleted.status == 'applied'
    after = stored_stage(CreationProjects(store.local), pid, document_id)
    assert after.revision == before.revision + 1
    assert [camera.id for camera in after.data.cameras] == ['camera-1']
    assert after.data.activeCameraId == 'camera-1'
    assert after.data.cameraSource == 'storyboard'
    assert [(b.id, b.start, b.duration) for b in after.data.shots] == [('b', 0, 1.25), ('d', 1.25, 0.75)]
    assert send(store, pid, 'history.undo', session=session, versions=[ver('editor_document', after)],
                targetCommandId=deleted.commandId).status == 'applied'
    assert stored_stage(store, pid, document_id).data == before.data


@pytest.mark.parametrize('delete_kind', ['director.storyboard.delete', 'director.camera.delete'])
def test_deleting_last_storyboard_block_replaces_the_stored_preview_source(project, delete_kind):
    store, pid, session = project
    document = director_document(pid, uuid4())
    document['data']['cameras'].append({**document['data']['cameras'][0], 'id': 'camera-2'})
    document['data'].update(activeCameraId='camera-2', cameraSource='storyboard',
                            shots=[shot('a', 'camera-2', 0, 1)])
    assert send(store, pid, 'editor.create', session=session, document=document).status == 'applied'
    before = stored_stage(store, pid, document['id'])
    target = {'blockId': 'a'} if delete_kind == 'director.storyboard.delete' else {'cameraId': 'camera-2'}
    assert send(store, pid, delete_kind, session=session, versions=[ver('editor_document', before)],
                documentId=before.id, **target).status == 'applied'
    after = stored_stage(store, pid, before.id)
    assert not after.data.shots
    assert (after.data.cameraSource, after.data.activeCameraId) == ('camera', 'camera-1')


@pytest.mark.parametrize('source', ['ui', 'agent'])
def test_stage_duration_clamps_with_the_same_receipt_and_preserves_animation(project, source):
    from fastapi.testclient import TestClient
    from opendirector.agent.tools import AgentTools
    from opendirector_api.main import create_app

    store, pid, session = project
    identity = uuid4()
    document = director_document(
        pid, identity,
        camera_keyframes=[dict(id='camera-tail', time=5, value=CAMERA)],
        object_keyframes=[dict(id='object-tail', time=5, value=TRANSFORM)],
    )
    document['data']['shots'] = [shot('a', 'camera-1', 0, 3.201)]
    assert send(store, pid, 'editor.create', session=session, document=document).status == 'applied'
    before = stored_stage(store, pid, identity)
    http = TestClient(create_app(store.local), headers={'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session})
    tools = AgentTools(store, None, None)

    def set_duration(seconds, revision):
        command = dict(type='director.duration.set',
                       expectedVersions=[dict(objectType='editor_document', id=str(identity), revision=revision)],
                       payload=dict(documentId=str(identity), duration=seconds))
        if source == 'agent':
            return asyncio.run(tools.execute(pid, uuid4(), session, 'duration', 'execute_command', command, [], None))
        response = http.post(f'/api/creation/projects/{pid}/commands',
                             json=dict(command, commandId=str(uuid4()), projectId=str(pid)))
        assert response.status_code == 200, response.text
        return response.json()

    clamped = set_duration(2, before.revision)
    assert (clamped['status'], clamped['issues'], clamped['directorDurations']) == (
        'applied', [], [dict(documentId=str(identity), requestedDuration=2,
                             appliedDuration=3.201, clampReason='storyboard_end')])
    after = stored_stage(store, pid, identity)
    assert after.data.duration == 3.201
    assert after.data.shots == before.data.shots
    assert after.data.cameras == before.data.cameras
    assert after.data.objects == before.data.objects

    stale = set_duration(4, before.revision)
    assert stale['status'] == 'rejected' and stale['issues'][0]['code'] == 'revision_conflict'
    assert not stale.get('directorDurations')

    already_at_end = set_duration(1, after.revision)
    assert (already_at_end['status'], already_at_end['directorDurations']) == (
        'noop', [dict(documentId=str(identity), requestedDuration=1,
                      appliedDuration=3.201, clampReason='storyboard_end')])

    extended = set_duration(4, after.revision)
    assert (extended['status'], extended['directorDurations']) == (
        'applied', [dict(documentId=str(identity), requestedDuration=4,
                         appliedDuration=4, clampReason=None)])


def test_storyboard_receipt_keeps_the_applied_track_when_replayed_after_an_edit(project):
    store, pid, session = project
    identity, _ = create_director_stage(store, pid, session, duration=1.5)
    before = stored_stage(store, pid, identity)

    accepted = append(store, pid, session, before, 'a')
    evidence, = accepted.directorStoryboard
    assert evidence.model_dump(mode='json') == dict(
        operationIndex=0, operation='director.storyboard.append', documentId=str(identity),
        version=2, blocks=[dict(id='a', cameraId='camera-1', order=0, start=0, duration=1.5)],
        affectedBlockIds=['a'], removedBlockIds=[], appendLimitReason='storyboard_tail',
        blockId='a', cameraId='camera-1')

    delete = send(store, pid, 'director.storyboard.delete', session=session,
                  versions=[ver('editor_document', stored_stage(store, pid, identity))],
                  documentId=identity, blockId='a')
    assert delete.status == 'applied'
    assert delete.directorStoryboard[0].removedBlockIds == ('a',)
    assert delete.directorStoryboard[0].blocks == ()
    reopened = CreationProjects(LocalProjects(store.local.repository))
    assert append(reopened, pid, session, before, 'a', command_id=accepted.commandId) == accepted


def test_storyboard_batch_receipt_preserves_each_applied_operation_in_order(project):
    store, pid, session = project
    identity = uuid4()
    document = director_document(pid, identity)
    document['data']['shots'] = [shot('a', 'camera-1', 0, 1), shot('b', 'camera-1', 1, 2)]
    assert send(store, pid, 'editor.create', session=session, document=document).status == 'applied'
    before = stored_stage(store, pid, identity)
    result = send(store, pid, 'creation.batch', session=session,
                  versions=[ver('editor_document', before)], operations=[
                      dict(type='director.storyboard.reorder', payload=dict(documentId=identity, blockIds=['b', 'a'])),
                      dict(type='director.storyboard.resize', payload=dict(documentId=identity, blockId='b', duration=3)),
                  ])
    assert result.status == 'applied'
    assert [(value.operationIndex, value.version, value.affectedBlockIds,
             [(block.id, block.order, block.start, block.duration) for block in value.blocks])
            for value in result.directorStoryboard] == [
        (0, 2, ('b', 'a'), [('b', 0, 0, 2), ('a', 1, 2, 1)]),
        (1, 2, ('b', 'a'), [('b', 0, 0, 3), ('a', 1, 3, 1)]),
    ]
    updated = stored_stage(store, pid, identity)
    noop = send(store, pid, 'director.storyboard.reorder', session=session,
                versions=[ver('editor_document', updated)], documentId=identity, blockIds=['b', 'a'])
    assert (noop.status, noop.directorStoryboard[0].version,
            noop.directorStoryboard[0].affectedBlockIds) == ('noop', 2, ())


def test_storyboard_append_uses_the_effective_legacy_tail_without_rewriting_existing_shots(project):
    store, pid, session = project
    shots = [shot('a', 'camera-1', 0, 1.0004), shot('b', 'camera-1', 1.0004, 1.0004)]
    identity = store_legacy_stage(store, pid, session, shots)
    before = stored_stage(store, pid, identity)
    result = append(store, pid, session, before, 'c')
    assert result.status == 'applied', result
    stored = stored_stage(store, pid, identity)
    assert stored.data.shots[:2] == before.data.shots
    assert stored.data.shots[-1].start == 2
    assert read_storyboard(store, pid, identity)['canAppend'] is True


def test_duration_clamp_keeps_the_raw_tail_of_legacy_storyboard(project):
    store, pid, session = project
    identity = store_legacy_stage(store, pid, session, [shot('a', 'camera-1', 0, 1.0004)])
    before = stored_stage(store, pid, identity)
    result = send(store, pid, 'director.duration.set', session=session,
                  versions=[ver('editor_document', before)], documentId=identity, duration=0.5)
    assert result.status == 'applied'
    assert result.directorDurations[0].appliedDuration == 1.0004
    assert stored_stage(store, pid, identity).data.shots == before.data.shots


def test_storyboard_reports_a_stable_issue_for_out_of_range_finite_block_times(project):
    store, pid, session = project
    document = director_document(pid, uuid4())
    document['data']['shots'] = [shot('a', 'camera-1', 0, 1e308)]
    result = send(store, pid, 'editor.create', session=session, document=document)
    assert (result.status, result.issues[0].code) == ('rejected', 'storyboard_exceeds_duration')


def test_camera_move_recipe_is_durable_and_undoable(project):
    store, project_id, session = project
    raw = director_document(project_id, uuid4())
    raw['data']['cameras'][0]['moveClips'] = [dict(id='push-1', name='', presetId='push-in', algorithmVersion=1,
        start=1, duration=2, startingPose=CAMERA, parameters=dict(distance=1), easing=dict(kind='linear'))]
    receipt = send(store, project_id, 'editor.create', session=session, document=raw)
    assert receipt.status == 'applied'
    reopened = CreationProjects(LocalProjects(store.local.repository)).snapshot(project_id)
    clip = reopened.editorDocuments[0].data.cameras[0].moveClips[0]
    assert clip.id == 'push-1' and clip.parameters.distance == 1


def camera_move(identity='push-1', **changes):
    return dict(dict(id=identity, name='', presetId='push-in', algorithmVersion=1,
        start=1, duration=2, startingPose=CAMERA, parameters=dict(distance=1), easing=dict(kind='linear')), **changes)


def test_camera_move_commands_preview_replay_delete_and_history(project):
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    from pydantic import TypeAdapter
    store, pid, session = project
    document_id = uuid4()
    assert send(store,pid,'editor.create',session=session,document=director_document(pid,document_id)).status == 'applied'
    service = CreationCanvas(store)
    def query(kind, **values):
        return service.query_snapshot(TypeAdapter(Query).validate_python(dict(queryId=uuid4(),projectId=pid,type=kind,**values)))
    before = store.snapshot(pid)
    catalog = query('director.cameraMove.presets')
    assert [(p['id'],p['algorithmVersion'],p['parameters'].get('distance',p['parameters'].get('sweep',p['parameters'].get('angle')))['unit']) for p in catalog] == [('push-in',1,'m'),('pull-out',1,'m'),('lateral',1,'m'),('rise',1,'m'),('descend',1,'m'),('orbit',1,'deg'),('half-arc',1,'deg'),('spiral-rise',1,'deg'),('pan-left',1,'deg'),('pan-right',1,'deg'),('tilt',1,'deg'),('roll',1,'deg'),('dolly-zoom',1,'m')]
    preview = query('director.cameraMove.preview',objectId=document_id,cameraId='camera-1',clip=camera_move())
    assert preview['canApply'] and preview['controlledChannels'] == ['position','target'] and preview['affectedRange'] == dict(start=1,end=6)
    assert store.snapshot(pid) == before
    current = stored_stage(store,pid,document_id)
    command = parse_command(dict(commandId=uuid4(),projectId=pid,type='director.cameraMove.put',expectedVersions=[ver('editor_document',current)],payload=dict(documentId=document_id,cameraId='camera-1',clip=camera_move())))
    receipt = store.execute(command,session=session)
    assert receipt.status == 'applied'
    assert store.execute(command,session=session) == receipt
    assert query('director.cameraMove.get',objectId=document_id)['cameras'][0]['clips'][0]['id'] == 'push-1'
    # A dedicated edit is also a no-op when the recipe is unchanged.
    current = stored_stage(store,pid,document_id)
    unchanged = send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=document_id,cameraId='camera-1',clip=camera_move())
    assert unchanged.status == 'noop'
    deleted = send(store,pid,'director.cameraMove.delete',session=session,versions=[ver('editor_document',current)],documentId=document_id,cameraId='camera-1',clipId='push-1')
    assert deleted.status == 'applied' and not stored_stage(store,pid,document_id).data.cameras[0].moveClips
    current = stored_stage(store,pid,document_id)
    assert send(store,pid,'history.undo',session=session,versions=[ver('editor_document',current)],targetCommandId=deleted.commandId).status == 'applied'
    assert stored_stage(store,pid,document_id).data.cameras[0].moveClips[0].id == 'push-1'
    current = stored_stage(store,pid,document_id)
    assert send(store,pid,'history.redo',session=session,versions=[ver('editor_document',current)],targetCommandId=deleted.commandId).status == 'applied'
    assert not stored_stage(store,pid,document_id).data.cameras[0].moveClips


@pytest.mark.parametrize('kind',['editor.save','director.apply'])
@pytest.mark.parametrize('change,reason',[
    ({'start':-1},'camera_move_timing'), ({'start':-0.000000000001},'camera_move_timing'), ({'duration':.01},'camera_move_timing'),
    ({'start':5},'camera_move_timing'), ({'algorithmVersion':2},'camera_move_unsupported'),
    ({'presetId':'future-preset'},'camera_move_unsupported'), ({'parameters':dict(distance=50)},'camera_move_geometry'),
    ({'startingPose':{**CAMERA,'position':dict(x=6,y=3.5,z=7)}},'camera_move_seam'),
])
def test_generic_saves_cannot_bypass_camera_move_admission(project,kind,change,reason):
    store,pid,session=project
    document_id=uuid4()
    assert send(store,pid,'editor.create',session=session,document=director_document(pid,document_id)).status == 'applied'
    current=stored_stage(store,pid,document_id)
    proposed=current.model_dump(mode='json')
    proposed['data']['cameras'][0]['moveClips']=[camera_move(**change)]
    rejected=send(store,pid,kind,session=session,versions=[ver('editor_document',current)],document=proposed)
    assert rejected.status == 'rejected' and rejected.issues[0].code == reason
    assert stored_stage(store,pid,document_id) == current


def test_camera_move_preserves_static_keys_and_independent_lens_but_rejects_spanning_animation(project):
    store,pid,session=project
    document_id=uuid4()
    raw=director_document(pid,document_id)
    raw['data']['cameras'][0]['channels']=dict(position=[dict(id='static',time=0,value=CAMERA['position'])],target=[],up=[],focalLength=[dict(id='wide',time=0,value=45),dict(id='tight',time=6,value=30)])
    raw['data']['cameras'][0]['moveClips']=[camera_move()]
    assert send(store,pid,'editor.create',session=session,document=raw).status == 'applied'
    current=stored_stage(store,pid,document_id)
    proposed=current.model_dump(mode='json')
    proposed['data']['cameras'][0]['channels']['position'].append(dict(id='outside',time=6,value=dict(x=10,y=3.5,z=7)))
    rejected=send(store,pid,'director.apply',session=session,versions=[ver('editor_document',current)],document=proposed)
    assert rejected.status == 'rejected' and rejected.issues[0].code == 'camera_move_animation'
    rejected=send(store,pid,'director.duration.set',session=session,versions=[ver('editor_document',current)],documentId=document_id,duration=2)
    assert rejected.status == 'rejected' and rejected.issues[0].code == 'camera_move_timing'
    proposed=current.model_dump(mode='json');proposed['data']['fps']=60
    assert send(store,pid,'director.apply',session=session,versions=[ver('editor_document',current)],document=proposed).status == 'applied'
    clip=stored_stage(store,pid,document_id).data.cameras[0].moveClips[0]
    assert (clip.start,clip.duration)==(1,2)


@pytest.mark.parametrize("preset,policy", [("push-in",None),("lateral","fixed-target"),("lateral","parallel-sightline"),("rise","fixed-target"),("descend","parallel-sightline")])
def test_camera_move_ui_and_agent_share_discovery_preflight_receipts_and_persisted_recipes(tmp_path,preset,policy):
    from fastapi.testclient import TestClient
    from opendirector.agent.tools import AgentTools
    from opendirector_api.main import create_app
    local=LocalProjects(tmp_path)
    def recipe(*args,**kwargs):
        return camera_move(*args,presetId=preset,parameters=dict(distance=1,**(dict(viewingPolicy=policy,**(dict(direction='right') if preset=='lateral' else {})) if policy else {})),**kwargs)
    async def journey(source):
        store=CreationProjects(local);pid=uuid4();document_id=uuid4();session=str(uuid4())
        send(store,pid,'project.create',name=source);store.open(pid,session)
        send(store,pid,'editor.create',session=session,document=director_document(pid,document_id))
        http=TestClient(create_app(local),headers={'X-OpenDirector-Request':'1','X-OpenDirector-Session':session,'Accept-Language':'en-US'})
        tools=AgentTools(store,None,None)
        async def read(kind,**values):
            query=dict(type=kind,**values)
            if source=='agent':return await tools.execute(pid,uuid4(),session,'read','query',query,[],None)
            response=http.post(f'/api/creation/projects/{pid}/queries',json=dict(queryId=str(uuid4()),projectId=str(pid),**query))
            assert response.status_code==200,response.text
            return response.json()
        async def write(clip, **options):
            current=stored_stage(store,pid,document_id)
            command=dict(type='director.cameraMove.put',expectedVersions=[dict(objectType='editor_document',id=str(document_id),revision=current.revision)],payload=dict(documentId=str(document_id),cameraId='camera-1',clip=clip,**options))
            if source=='agent':return await tools.execute(pid,uuid4(),session,'write','execute_command',command,[],None)
            response=http.post(f'/api/creation/projects/{pid}/commands',json=dict(commandId=str(uuid4()),projectId=str(pid),**command))
            assert response.status_code==200,response.text
            return response.json()
        catalog=await read('director.cameraMove.presets')
        assert catalog[0]['parameters']['distance']['min']==.001 and catalog[0]['names']['en-US']=='Push in'
        before=store.snapshot(pid)
        preview=await read('director.cameraMove.preview',objectId=str(document_id),cameraId='camera-1',clip=recipe())
        assert preview['canApply'] and store.snapshot(pid)==before
        applied=await write(recipe());rejected=await write(recipe('overlap',start=2))
        adjusted=recipe(startingPose=dict(position=dict(x=0,y=2,z=12),target=dict(x=0,y=2,z=0),fov=60))
        checked=await read('director.cameraMove.preview',objectId=str(document_id),cameraId='camera-1',clip=adjusted,applyStartingComposition=True)
        assert checked['canApply'] and checked['affectedRange']['start']==0
        assert (await write(adjusted,applyStartingComposition=True))['status']=='applied'
        clips=await read('director.cameraMove.get',objectId=str(document_id))
        reopened=CreationProjects(LocalProjects(local.repository)).snapshot(pid)
        assert reopened.editorDocuments[0].data.cameras[0].moveClips[0].id=='push-1'
        return (applied['status'],rejected['status'],rejected['issues'][0]['code'],clips['cameras'][0]['clips'])
    assert asyncio.run(journey('ui')) == asyncio.run(journey('agent'))


def test_camera_move_constant_keys_use_effective_baseline_and_different_cameras_can_overlap(project):
    store,pid,session=project;document_id=uuid4();raw=director_document(pid,document_id)
    camera=raw['data']['cameras'][0]
    baseline={**CAMERA,'position':dict(x=0,y=0,z=10),'target':dict(x=0,y=0,z=0)}
    camera['channels']=dict(position=[dict(id='constant',time=0,value=baseline['position']),dict(id='same',time=6,value=baseline['position'])],target=[dict(id='target',time=0,value=baseline['target'])],up=[],focalLength=[])
    camera['moveClips']=[camera_move(startingPose=baseline)]
    import copy
    other=copy.deepcopy(camera);other['id']='camera-2';other['moveClips'][0]['id']='move-2'
    raw['data']['cameras'].append(other)
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    current=stored_stage(store,pid,document_id)
    assert len(current.data.cameras)==2 and all(camera.moveClips for camera in current.data.cameras)


def test_camera_move_honors_command_identity_versions_canvas_locks_and_leases(project):
    store,pid,session=project;document_id=uuid4();item_id=uuid4()
    assert send(store,pid,'creation.batch',session=session,operations=[
        dict(type='editor.create',payload=dict(document=director_document(pid,document_id))),
        dict(type='canvas.show',payload=dict(item=dict(id=item_id,projectId=pid,kind='external',title='Stage',binding=dict(role='editor',objectRef=dict(id=document_id,kind='director')))))
    ]).status=='applied'
    current=stored_stage(store,pid,document_id)
    command=parse_command(dict(commandId=uuid4(),projectId=pid,type='director.cameraMove.put',expectedVersions=[ver('editor_document',current)],payload=dict(documentId=document_id,cameraId='camera-1',clip=camera_move())))
    with pytest.raises(ProjectError):store.execute(command,session=str(uuid4()))
    assert stored_stage(store,pid,document_id)==current
    applied=store.execute(command,session=session);assert applied.status=='applied'
    changed=command.model_dump(mode='json');changed['payload']['clip']['parameters']['distance']=2
    with pytest.raises(ProjectError):store.execute(parse_command(changed),session=session)
    # A new operation with the old expected revision cannot overwrite the recipe.
    stale=command.model_copy(update={'commandId':uuid4()})
    rejected=store.execute(stale,session=session)
    assert rejected.status=='rejected' and rejected.issues[0].code=='revision_conflict'
    item=next(item for item in store.snapshot(pid).canvasItems if item.id==item_id)
    assert send(store,pid,'canvas.update',session=session,versions=[ver('canvas_item',item)],itemId=item.id,locked=True).status=='applied'
    current=stored_stage(store,pid,document_id)
    rejected=send(store,pid,'director.cameraMove.delete',session=session,versions=[ver('editor_document',current)],documentId=document_id,cameraId='camera-1',clipId='push-1')
    assert rejected.status=='rejected' and rejected.issues[0].code=='role_restricted'
    assert stored_stage(store,pid,document_id)==current


def test_camera_deletion_removes_owned_moves_atomically_and_invalid_batch_has_no_partial_commit(project):
    store,pid,session=project;document_id=uuid4();raw=director_document(pid,document_id)
    import copy
    other=copy.deepcopy(raw['data']['cameras'][0]);other['id']='camera-2';other['moveClips']=[camera_move()]
    raw['data']['cameras'].append(other)
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    current=stored_stage(store,pid,document_id)
    rejected=send(store,pid,'creation.batch',session=session,versions=[ver('editor_document',current)],operations=[
        dict(type='director.cameraMove.delete',payload=dict(documentId=document_id,cameraId='camera-2',clipId='push-1')),
        dict(type='director.cameraMove.put',payload=dict(documentId=document_id,cameraId='camera-1',clip=camera_move('bad',duration=.001)))])
    assert rejected.status=='rejected' and stored_stage(store,pid,document_id)==current
    receipt=send(store,pid,'director.camera.delete',session=session,versions=[ver('editor_document',current)],documentId=document_id,cameraId='camera-2')
    assert receipt.status=='applied'
    remaining=stored_stage(store,pid,document_id).data.cameras
    assert len(remaining)==1 and not remaining[0].moveClips


@pytest.mark.parametrize('language,fragment',[('en-US','frame'),('zh-CN','一帧')])
def test_camera_move_rejections_are_localized_at_http_boundary(project,language,fragment):
    from fastapi.testclient import TestClient
    from opendirector_api.main import create_app
    store,pid,session=project;document_id=uuid4()
    send(store,pid,'editor.create',session=session,document=director_document(pid,document_id))
    current=stored_stage(store,pid,document_id)
    command=parse_command(dict(commandId=uuid4(),projectId=pid,type='director.cameraMove.put',expectedVersions=[ver('editor_document',current)],payload=dict(documentId=document_id,cameraId='camera-1',clip=camera_move(duration=.001))))
    http=TestClient(create_app(store.local),headers={'X-OpenDirector-Request':'1','X-OpenDirector-Session':session,'Accept-Language':language})
    response=http.post(f'/api/creation/projects/{pid}/commands',json=command.model_dump(mode='json'))
    assert response.status_code==200 and response.json()['status']=='rejected'
    assert fragment in response.json()['issues'][0]['message']
    assert stored_stage(store,pid,document_id)==current


def test_camera_move_explicit_starting_composition_is_atomic_and_preserves_animated_channels(project):
    store, pid, session = project
    raw = director_document(pid, uuid4())
    identity = raw['id']
    assert send(store, pid, 'editor.create', session=session, document=raw).status == 'applied'
    before = stored_stage(store, pid, identity)
    pose = dict(position=dict(x=0, y=2, z=12), target=dict(x=0, y=2, z=0), fov=60)
    recipe = camera_move(startingPose=pose)
    from pydantic import TypeAdapter
    from opendirector.domain.creation.commands import Query
    from opendirector.application.creation_canvas import CreationCanvas
    preview = CreationCanvas(store).query_snapshot(TypeAdapter(Query).validate_python(dict(
        queryId=uuid4(), projectId=pid, type='director.cameraMove.preview', objectId=identity,
        cameraId='camera-1', clip=recipe, applyStartingComposition=True)))
    assert preview['canApply'] is True
    assert preview['affectedRange']['start'] == 0
    assert preview['startingComposition']['after']['fov'] == 60
    assert stored_stage(store, pid, identity) == before
    applied = send(store, pid, 'director.cameraMove.put', session=session,
                   versions=[ver('editor_document', before)], documentId=identity, cameraId='camera-1',
                   clip=recipe, applyStartingComposition=True)
    assert applied.status == 'applied', applied
    saved = stored_stage(store, pid, identity)
    assert saved.data.cameras[0].pose.model_dump(mode='json') == {**pose, 'roll': 0}
    assert saved.data.cameras[0].moveClips[0].startingPose.model_dump(mode='json') == {**pose, 'roll': 0}


def test_camera_move_composition_update_preserves_independently_edited_lens(project):
    store, pid, session = project
    raw = director_document(pid, uuid4())
    identity = raw['id']
    raw['data']['cameras'][0]['moveClips'] = [camera_move()]
    assert send(store, pid, 'editor.create', session=session, document=raw).status == 'applied'
    before = stored_stage(store, pid, identity)
    edited = before.model_dump(mode='json')
    edited['data']['cameras'][0]['pose']['fov'] = 70
    assert send(store, pid, 'editor.save', session=session,
                versions=[ver('editor_document', before)], document=edited).status == 'applied'
    before = stored_stage(store, pid, identity)
    recipe = camera_move()
    recipe['startingPose']['position']['z'] += 1
    applied = send(store, pid, 'director.cameraMove.put', session=session,
                   versions=[ver('editor_document', before)], documentId=identity,
                   cameraId='camera-1', clip=recipe, applyStartingComposition=True)
    assert applied.status == 'applied', applied
    assert stored_stage(store, pid, identity).data.cameras[0].pose.fov == 70


def test_agent_camera_move_cannot_overwrite_animated_lens_with_starting_composition(project):
    from opendirector.agent.tools import AgentTools
    store, pid, session = project
    raw = director_document(pid, uuid4())
    camera = raw['data']['cameras'][0]
    camera['channels'] = dict(position=[], target=[], up=[], focalLength=[
        dict(id='wide', time=0, value=40), dict(id='tight', time=4, value=60)])
    identity = raw['id']
    assert send(store, pid, 'editor.create', session=session, document=raw).status == 'applied'
    before = stored_stage(store, pid, identity)
    recipe = camera_move(startingPose=dict(position=dict(x=0,y=2,z=12),target=dict(x=0,y=2,z=0),fov=70))
    tools = AgentTools(store, None, None)
    def write(clip):
        return asyncio.run(tools.execute(pid, uuid4(), session, 'compose', 'execute_command', dict(
            type='director.cameraMove.put', expectedVersions=[dict(objectType='editor_document',id=str(identity),revision=before.revision)],
            payload=dict(documentId=str(identity),cameraId='camera-1',clip=clip,applyStartingComposition=True)), [], None))
    rejected = write(recipe)
    assert rejected['status'] == 'rejected'
    assert rejected['issues'][0]['code'] == 'camera_move_lens_animation'
    assert stored_stage(store, pid, identity) == before
    recipe['startingPose']['fov'] = 45  # sampled at start=1, without changing the animated lens
    assert write(recipe)['status'] == 'applied'
    saved = stored_stage(store, pid, identity)
    assert saved.data.cameras[0].channels.focalLength == before.data.cameras[0].channels.focalLength


@pytest.mark.parametrize('language,fragment', [('en-US', 'field-of-view'), ('zh-CN', '视场角')])
def test_camera_move_composition_lens_rejection_is_readable_through_http(project, language, fragment):
    from fastapi.testclient import TestClient
    from opendirector_api.main import create_app
    store, pid, session = project
    raw = director_document(pid, uuid4())
    raw['data']['cameras'][0]['channels'] = dict(position=[],target=[],up=[],focalLength=[
        dict(id='wide',time=0,value=40),dict(id='tight',time=4,value=60)])
    assert send(store,pid,'editor.create',session=session,document=raw).status == 'applied'
    before = stored_stage(store,pid,raw['id'])
    recipe = camera_move(startingPose={**CAMERA,'fov':70})
    command = parse_command(dict(commandId=uuid4(),projectId=pid,type='director.cameraMove.put',
        expectedVersions=[ver('editor_document',before)],payload=dict(documentId=raw['id'],cameraId='camera-1',clip=recipe,applyStartingComposition=True)))
    http = TestClient(create_app(store.local),headers={'X-OpenDirector-Request':'1','X-OpenDirector-Session':session,'Accept-Language':language})
    response = http.post(f'/api/creation/projects/{pid}/commands',json=command.model_dump(mode='json'))
    assert response.status_code == 200
    result = response.json()
    assert result['status'] == 'rejected' and result['issues'][0]['code'] == 'camera_move_lens_animation'
    assert fragment in result['issues'][0]['message']
    assert stored_stage(store,pid,raw['id']) == before


@pytest.mark.parametrize('animated', [True, False])
def test_camera_move_composition_cannot_overwrite_animation_or_break_later_join(project, animated):
    store, pid, session = project
    raw = director_document(pid, uuid4())
    camera = raw['data']['cameras'][0]
    if animated:
        camera['channels'] = dict(position=[dict(id='a',time=0,value=CAMERA['position']),
            dict(id='b',time=4,value=dict(x=8,y=3.5,z=7))],target=[],up=[],focalLength=[])
    else:
        camera['moveClips'] = [camera_move()]
    assert send(store,pid,'editor.create',session=session,document=raw).status == 'applied'
    before = stored_stage(store,pid,raw['id'])
    proposed = camera_move('later' if not animated else 'new',start=4, duration=1,
        startingPose=dict(position=dict(x=0,y=2,z=12),target=dict(x=0,y=2,z=0),fov=50))
    result = send(store,pid,'director.cameraMove.put',session=session,
        versions=[ver('editor_document',before)],documentId=raw['id'],cameraId='camera-1',clip=proposed,applyStartingComposition=True)
    assert result.status == 'rejected'
    assert result.issues[0].code == ('camera_move_animation' if animated else 'camera_move_seam')
    assert stored_stage(store,pid,raw['id']) == before


def test_camera_move_retime_maps_the_full_path_and_preserves_other_content(project):
    store, pid, session = project
    identity = uuid4()
    raw = director_document(pid, identity)
    raw['data']['cameras'][0]['moveClips'] = [camera_move(start=1.1, duration=2)]
    assert send(store, pid, 'editor.create', session=session, document=raw).status == 'applied'
    before = stored_stage(store, pid, identity)
    result = send(store, pid, 'director.cameraMove.retime', session=session,
        versions=[ver('editor_document', before)], documentId=identity, cameraId='camera-1',
        clipId='push-1', edge='move', time=2.22, snapToFrame=True)
    assert result.status == 'applied', result
    moved = stored_stage(store, pid, identity)
    clip = moved.data.cameras[0].moveClips[0]
    assert (clip.start, clip.duration) == (2.233333333, 2)
    assert clip.startingPose == before.data.cameras[0].moveClips[0].startingPose
    assert moved.data.shots == before.data.shots
    result = send(store, pid, 'director.cameraMove.retime', session=session,
        versions=[ver('editor_document', moved)], documentId=identity, cameraId='camera-1',
        clipId='push-1', edge='left', time=1.25, snapToFrame=False)
    assert result.status == 'applied', result
    stretched = stored_stage(store, pid, identity).data.cameras[0].moveClips[0]
    assert (stretched.start, stretched.duration) == (1.25, 2.983333333)
    assert stretched.parameters == clip.parameters and stretched.easing == clip.easing


@pytest.mark.parametrize('edge,time,code', [('move', -1, 'camera_move_timing'),
    ('right', 9, 'camera_move_timing'), ('right', 1e308, 'camera_move_timing'), ('left', 2.99, 'camera_move_timing'),
    ('right', 1.01, 'camera_move_timing'), ('move', 3.5, 'camera_move_overlap'),
    ('move', 5, 'camera_move_seam')])
def test_camera_move_retime_rejects_atomically_without_ripple(project, edge, time, code):
    store, pid, session = project
    identity = uuid4()
    raw = director_document(pid, identity)
    baseline = dict(position=dict(x=0, y=0, z=10), target=dict(x=0, y=0, z=0), fov=45)
    raw['data']['duration'] = 8
    raw['data']['cameras'][0]['pose'] = baseline
    later_pose = {**baseline, 'position': dict(x=0, y=0, z=9)}
    raw['data']['cameras'][0]['moveClips'] = [camera_move(startingPose=baseline), camera_move('later', start=4, duration=1, startingPose=later_pose)]
    assert send(store, pid, 'editor.create', session=session, document=raw).status == 'applied'
    before = store.snapshot(pid)
    current = stored_stage(store, pid, identity)
    result = send(store, pid, 'director.cameraMove.retime', session=session,
        versions=[ver('editor_document', current)], documentId=identity, cameraId='camera-1',
        clipId='push-1', edge=edge, time=time, snapToFrame=False)
    assert (result.status, result.issues[0].code) == ('rejected', code)
    assert store.snapshot(pid) == before


def test_agent_camera_move_retime_uses_receipts_identity_versions_and_noop(project):
    from opendirector.agent.tools import AgentTools
    store, pid, session = project
    identity = uuid4()
    raw = director_document(pid, identity)
    raw['data']['cameras'][0]['moveClips'] = [camera_move()]
    assert send(store, pid, 'editor.create', session=session, document=raw).status == 'applied'
    current = stored_stage(store, pid, identity)
    tools = AgentTools(store, None, None)
    cmd = dict(type='director.cameraMove.retime', expectedVersions=[dict(objectType='editor_document',id=str(identity),revision=current.revision)],
        payload=dict(documentId=str(identity),cameraId='camera-1',clipId='push-1',edge='right',time=4, snapToFrame=True))
    async def journey():
        operation_id = uuid4()
        applied = await tools.execute(pid, operation_id, session, 'retime', 'execute_command', cmd, [], None)
        assert applied['status'] == 'applied', applied
        assert (await tools.execute(pid, operation_id, session, 'retime', 'execute_command', cmd, [], None)) == applied
        stale = await tools.execute(pid, uuid4(), session, 'stale', 'execute_command', cmd, [], None)
        assert stale['status'] == 'rejected' and stale['issues'][0]['code'] == 'revision_conflict'
        updated = stored_stage(store, pid, identity)
        assert updated.data.cameras[0].moveClips[0].duration == 3
        cmd['expectedVersions'][0]['revision'] = updated.revision
        noop = await tools.execute(pid, uuid4(), session, 'noop', 'execute_command', cmd, [], None)
        assert noop['status'] == 'noop', noop
        assert stored_stage(store, pid, identity) == updated
    asyncio.run(journey())

@pytest.mark.parametrize('preset,policy', [('lateral','fixed-target'),('lateral','parallel-sightline'),('rise','fixed-target'),('descend','parallel-sightline')])
def test_translation_moves_share_discovery_preview_and_durable_commands(project,preset,policy):
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    from pydantic import TypeAdapter
    store,pid,session = project
    identity = uuid4()
    assert send(store,pid,'editor.create',session=session,document=director_document(pid,identity)).status == 'applied'
    service=CreationCanvas(store)
    def query(kind,**values):
        return service.query_snapshot(TypeAdapter(Query).validate_python(dict(queryId=uuid4(),projectId=pid,type=kind,**values)))
    catalog=query('director.cameraMove.presets')
    preset_contract=next(p for p in catalog if p['id']==preset)
    assert preset_contract['parameters']['viewingPolicy']['enum'] == ['fixed-target','parallel-sightline']
    assert preset_contract['parameters']['distance']['unit'] == 'm'
    clip=camera_move(presetId=preset,parameters=dict(distance=2,direction='left',viewingPolicy=policy))
    preview=query('director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=clip)
    assert preview['canApply'] and preview['controlledChannels'] == ['position','target']
    current=stored_stage(store,pid,identity)
    receipt=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip)
    assert receipt.status=='applied'
    saved=query('director.cameraMove.get',objectId=identity)['cameras'][0]['clips'][0]
    assert saved['parameters']==clip['parameters'] and saved['presetId']==preset
    # Re-open authoritative project state; independent lens/up edits remain valid.
    raw=stored_stage(store,pid,identity).model_dump(mode='json')
    raw['data']['cameras'][0]['channels']['focalLength']=[dict(id='wide',time=0,value=45),dict(id='tight',time=6,value=30)]
    raw['data']['cameras'][0]['channels']['up']=[dict(id='up',time=0,value=dict(x=0,y=1,z=0)),dict(id='bank',time=6,value=dict(x=.2,y=1,z=0))]
    current=stored_stage(store,pid,identity)
    assert send(store,pid,'editor.save',session=session,versions=[ver('editor_document',current)],document=raw).status=='applied'
    assert query('director.cameraMove.get',objectId=identity)['cameras'][0]['clips'][0]==saved

def test_translation_policy_joins_holds_and_rejections_are_atomic(project):
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    from pydantic import TypeAdapter
    store,pid,session=project
    identity=uuid4();raw=director_document(pid,identity)
    pose=dict(position=dict(x=0,y=2,z=10),target=dict(x=0,y=2,z=0),fov=45)
    raw['data']['cameras'][0]['pose']=pose
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    first=camera_move('truck',presetId='lateral',start=1,duration=1,startingPose=pose,parameters=dict(distance=4,direction='right',viewingPolicy='parallel-sightline'))
    current=stored_stage(store,pid,identity)
    assert send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=first).status=='applied'
    joined=dict(position=dict(x=4,y=2,z=10),target=dict(x=4,y=2,z=0),fov=45)
    second=camera_move('rise',presetId='rise',start=3,duration=1,startingPose=joined,parameters=dict(distance=2,viewingPolicy='fixed-target'))
    current=stored_stage(store,pid,identity)
    assert send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=second).status=='applied'
    before=store.snapshot(pid)
    for change,code in [({'start':1.5},'camera_move_overlap'),({'startingPose':pose},'camera_move_seam'),({'parameters':dict(distance=2)},'camera_move_geometry')]:
        current=stored_stage(store,pid,identity)
        rejected=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip={**second,**change})
        assert rejected.status=='rejected' and rejected.issues[0].code==code
        assert store.snapshot(pid)==before
    changed=stored_stage(store,pid,identity).model_dump(mode='json')
    changed['data']['cameras'][0]['channels']['target']=[dict(id='before',time=0,value=pose['target']),dict(id='after',time=6,value=dict(x=1,y=2,z=0))]
    current=stored_stage(store,pid,identity)
    rejected=send(store,pid,'editor.save',session=session,versions=[ver('editor_document',current)],document=changed)
    assert rejected.status=='rejected' and rejected.issues[0].code=='camera_move_animation'
    assert store.snapshot(pid)==before
    # A target crossing is rejected even when the start and end are both separated.
    vertical=dict(position=dict(x=0,y=0,z=0),target=dict(x=0,y=1,z=0),fov=45)
    crossing=camera_move('truck',presetId='rise',startingPose=vertical,parameters=dict(distance=2,viewingPolicy='fixed-target'))
    preview=CreationCanvas(store).query_snapshot(TypeAdapter(Query).validate_python(dict(queryId=uuid4(),projectId=pid,type='director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=crossing)))
    assert not preview['canApply'] and preview['reason']=='camera_move_geometry'
    assert store.snapshot(pid)==before

def test_camera_move_rejects_unrepresentable_displacement_without_partial_writes(project):
    store,pid,session=project;identity=uuid4();raw=director_document(pid,identity)
    pose=dict(position=dict(x=1e18,y=2,z=0),target=dict(x=0,y=2,z=0),fov=45)
    raw['data']['cameras'][0]['pose']=pose
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    before=store.snapshot(pid);current=stored_stage(store,pid,identity)
    clip=camera_move(startingPose=pose,parameters=dict(distance=.001))
    result=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip)
    assert result.status=='rejected' and result.issues[0].code=='camera_move_geometry'
    assert store.snapshot(pid)==before

@pytest.mark.parametrize('preset,sweep', [('orbit',90),('half-arc',180),('spiral-rise',180)])
def test_orbit_moves_share_typed_discovery_preview_and_durable_edit(project,preset,sweep):
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    from pydantic import TypeAdapter
    store,pid,session=project; identity=uuid4()
    assert send(store,pid,'editor.create',session=session,document=director_document(pid,identity)).status=='applied'
    def query(kind,**values):
        return CreationCanvas(store).query_snapshot(TypeAdapter(Query).validate_python(dict(queryId=uuid4(),projectId=pid,type=kind,**values)))
    contract=next(p for p in query('director.cameraMove.presets') if p['id']==preset)
    assert contract['parameters']['sweep']['unit']=='deg'
    assert contract['parameters']['orbitDirection']['enum']==['clockwise','counterclockwise']
    pose=stored_stage(store,pid,identity).data.cameras[0].pose.model_dump(mode='json')
    clip=camera_move(presetId=preset,parameters=dict(distance=1,center=pose['target'],orbitDirection='clockwise',sweep=sweep,**(dict(height=4) if preset=='spiral-rise' else {})))
    assert query('director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=clip)['canApply']
    for direction in ['clockwise','counterclockwise']:
        clip['parameters']['orbitDirection']=direction
        current=stored_stage(store,pid,identity)
        receipt=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip)
        assert receipt.status=='applied',receipt
        assert query('director.cameraMove.get',objectId=identity)['cameras'][0]['clips'][0]['parameters']==clip['parameters']

def test_orbit_rejects_derived_overflow_and_zero_radius_atomically(project):
    store,pid,session=project;identity=uuid4();document=director_document(pid,identity)
    assert send(store,pid,'editor.create',session=session,document=document).status=='applied'
    current=stored_stage(store,pid,identity);before=store.snapshot(pid)
    for center in [dict(x=-1e308,y=0,z=-1e308),document['data']['cameras'][0]['pose']['position']]:
        clip=camera_move(presetId='orbit',parameters=dict(center=center,orbitDirection='clockwise',sweep=360))
        receipt=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip)
        assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_geometry',receipt
        assert store.snapshot(pid)==before

def test_orbit_endpoint_joins_share_seam_overlap_and_hold_ownership(project):
    store,pid,session=project;identity=uuid4();document=director_document(pid,identity)
    pose=dict(position=dict(x=0,y=2,z=10),target=dict(x=0,y=1,z=0),fov=45)
    document['data']['cameras'][0]['pose']=pose
    assert send(store,pid,'editor.create',session=session,document=document).status=='applied'
    first=camera_move('arc',presetId='half-arc',start=1,duration=1,startingPose=pose,parameters=dict(center=dict(x=0,y=1,z=0),orbitDirection='clockwise',sweep=180))
    current=stored_stage(store,pid,identity)
    assert send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=first).status=='applied'
    joined=dict(position=dict(x=0,y=2,z=-10),target=dict(x=0,y=1,z=0),fov=45)
    second=camera_move('return',presetId='orbit',start=3,duration=1,startingPose=joined,parameters=dict(center=dict(x=0,y=1,z=0),orbitDirection='counterclockwise',sweep=90))
    current=stored_stage(store,pid,identity)
    assert send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=second).status=='applied'
    before=store.snapshot(pid)
    for change,code in [({'start':1.5},'camera_move_overlap'),({'startingPose':pose},'camera_move_seam'),({'parameters':dict(center=joined['position'],orbitDirection='clockwise',sweep=90)},'camera_move_geometry')]:
        current=stored_stage(store,pid,identity)
        receipt=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip={**second,**change})
        assert receipt.status=='rejected' and receipt.issues[0].code==code,receipt
        assert store.snapshot(pid)==before

def test_orbit_rejects_finite_midpath_viewing_vector_collapse(project):
    store,pid,session=project;identity=uuid4();document=director_document(pid,identity)
    pose=dict(position=dict(x=0,y=0,z=10),target=dict(x=0,y=0,z=0),fov=45)
    document['data']['cameras'][0]['pose']=pose
    assert send(store,pid,'editor.create',session=session,document=document).status=='applied'
    current=stored_stage(store,pid,identity);before=store.snapshot(pid)
    clip=camera_move(presetId='orbit',startingPose=pose,parameters=dict(center=dict(x=1e18,y=0,z=0),orbitDirection='clockwise',sweep=180))
    receipt=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip)
    assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_geometry'
    assert store.snapshot(pid)==before

@pytest.mark.parametrize('up', [dict(x=0,y=1,z=0),dict(x=1,y=0,z=0),dict(x=0,y=0,z=0),dict(x=0,y=-1,z=0)])
def test_spiral_orientation_height_and_generic_save_share_atomic_admission(project,up):
    store,pid,session=project;identity=uuid4();raw=director_document(pid,identity)
    pose=dict(position=dict(x=0,y=2,z=10),target=dict(x=0,y=1,z=0),fov=45)
    raw['data']['cameras'][0]['pose']=pose
    raw['data']['cameras'][0]['channels']=dict(position=[],target=[],focalLength=[],up=[dict(id='first',time=0,value=dict(x=0,y=1,z=0)),dict(id='last',time=6,value=up)])
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    current=stored_stage(store,pid,identity);before=store.snapshot(pid)
    clip=camera_move(presetId='spiral-rise',startingPose=pose,parameters=dict(center=dict(x=1,y=0,z=0),orbitDirection='clockwise',sweep=180,height=4))
    result=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip)
    if up['y'] == 1:
        assert result.status=='applied',result
        # A following move must join the translated target as well as camera.
        current=stored_stage(store,pid,identity)
        joined=dict(position=dict(x=2,y=6,z=-10),target=dict(x=2,y=5,z=0),fov=45)
        following=camera_move('after',presetId='spiral-rise',start=3,duration=1,startingPose=joined,parameters=dict(center=dict(x=1,y=0,z=0),orbitDirection='counterclockwise',sweep=90,height=2))
        assert send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=following).status=='applied'
    else:
        assert result.status=='rejected' and result.issues[0].code=='camera_move_geometry'
        assert store.snapshot(pid)==before
        changed=current.model_dump(mode='json');changed['data']['cameras'][0]['moveClips']=[clip]
        rejected=send(store,pid,'editor.save',session=session,versions=[ver('editor_document',current)],document=changed)
        assert rejected.status=='rejected' and rejected.issues[0].code=='camera_move_geometry'
        assert store.snapshot(pid)==before

@pytest.mark.parametrize('height', [None,0,-1,10001])
def test_spiral_requires_positive_independent_height(project,height):
    store,pid,session=project;identity=uuid4()
    assert send(store,pid,'editor.create',session=session,document=director_document(pid,identity)).status=='applied'
    current=stored_stage(store,pid,identity);before=store.snapshot(pid)
    parameters=dict(center=dict(x=0,y=0,z=0),orbitDirection='clockwise',sweep=90)
    if height is not None: parameters['height']=height
    if height is None:
        result=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=camera_move(presetId='spiral-rise',parameters=parameters))
        assert result.status=='rejected' and result.issues[0].code=='camera_move_geometry'
    else:
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=camera_move(presetId='spiral-rise',parameters=parameters))
    assert store.snapshot(pid)==before

@pytest.mark.parametrize('y', [-1e308,1e308])
def test_spiral_rejects_unrepresentable_height_with_finite_inputs_atomically(project,y):
    store,pid,session=project;identity=uuid4();raw=director_document(pid,identity)
    pose=dict(position=dict(x=0,y=y,z=10),target=dict(x=0,y=y,z=0),fov=45)
    raw['data']['cameras'][0]['pose']=pose
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    current=stored_stage(store,pid,identity);before=store.snapshot(pid)
    clip=camera_move(presetId='spiral-rise',startingPose=pose,parameters=dict(center=dict(x=0,y=0,z=0),orbitDirection='clockwise',sweep=180,height=4))
    result=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip)
    assert result.status=='rejected' and result.issues[0].code=='camera_move_geometry'
    assert store.snapshot(pid)==before

@pytest.mark.parametrize('target_y,accepted', [(1,True),(2,False)])
def test_spiral_static_horizontal_up_checks_interior_sweep(project,target_y,accepted):
    store,pid,session=project;identity=uuid4();raw=director_document(pid,identity)
    pose=dict(position=dict(x=0,y=2,z=10),target=dict(x=0,y=target_y,z=0),fov=45)
    raw['data']['cameras'][0]['pose']=pose
    raw['data']['cameras'][0]['channels']=dict(position=[],target=[],focalLength=[],up=[dict(id='horizontal',time=0,value=dict(x=1,y=0,z=0))])
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    current=stored_stage(store,pid,identity);before=store.snapshot(pid)
    clip=camera_move(presetId='spiral-rise',startingPose=pose,parameters=dict(center=dict(x=0,y=0,z=0),orbitDirection='clockwise',sweep=180,height=4))
    result=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip)
    assert result.status == ('applied' if accepted else 'rejected')
    if not accepted:
        assert result.issues[0].code=='camera_move_geometry'
        assert store.snapshot(pid)==before

@pytest.mark.parametrize('preset,params',[('pan-left',dict(angle=90)),('pan-right',dict(angle=90)),('tilt',dict(angle=60,tiltDirection='up'))])
def test_angular_moves_discover_target_ownership_and_preserve_independent_position(project,preset,params):
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    from pydantic import TypeAdapter
    store,pid,session=project;identity=uuid4()
    document=director_document(pid,identity)
    pose=dict(position=dict(x=0,y=0,z=10),target=dict(x=0,y=0,z=0),fov=45)
    document['data']['cameras'][0]['pose']=pose
    assert send(store,pid,'editor.create',session=session,document=document).status=='applied'
    def query(kind,**values):
        return CreationCanvas(store).query_snapshot(TypeAdapter(Query).validate_python(dict(queryId=uuid4(),projectId=pid,type=kind,**values)))
    contract=next(p for p in query('director.cameraMove.presets') if p['id']==preset)
    assert contract['controlledChannels']==['target']
    assert contract['parameters']['angle']['unit']=='deg'
    clip=camera_move(presetId=preset,startingPose=pose,parameters=params)
    assert query('director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=clip)['canApply']
    current=stored_stage(store,pid,identity)
    receipt=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip)
    assert receipt.status=='applied',receipt
    current=stored_stage(store,pid,identity)
    data=current.data.model_dump(mode='json')
    data['cameras'][0]['channels']['position']=[dict(id='p0',time=0,value=dict(x=0,y=0,z=10)),dict(id='start',time=1,value=dict(x=0,y=0,z=10)),dict(id='p1',time=4,value=dict(x=3,y=2,z=12))]
    data['cameras'][0]['channels']['focalLength']=[dict(id='f0',time=0,value=45),dict(id='f1',time=4,value=30)]
    result=send(store,pid,'editor.save',session=session,versions=[ver('editor_document',current)],document={**current.model_dump(mode='json'),'data':data})
    assert result.status=='applied',result
    queried=query('director.cameraMove.get',objectId=identity)['cameras'][0]['clips'][0]
    assert queried['id']==clip['id'] and queried['parameters']['angle']==params['angle']
    changed={**clip,'parameters':{**params,'angle':45}}
    preview=query('director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=changed,applyStartingComposition=True)
    assert preview['canApply'] and preview['preservedChannels']==['position','up','focalLength']
    current=stored_stage(store,pid,identity)
    receipt=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=changed,applyStartingComposition=True)
    assert receipt.status=='applied',receipt
    saved=stored_stage(store,pid,identity)
    assert saved.data.cameras[0].channels.position==current.data.cameras[0].channels.position
    assert saved.data.cameras[0].channels.focalLength==current.data.cameras[0].channels.focalLength
    reopened=CreationProjects(LocalProjects(store.local.repository))
    assert stored_stage(reopened,pid,identity)==saved
    deleted=send(store,pid,'director.cameraMove.delete',session=session,versions=[ver('editor_document',saved)],documentId=identity,cameraId='camera-1',clipId=clip['id'])
    assert deleted.status=='applied'
    current=stored_stage(store,pid,identity)
    assert send(store,pid,'history.undo',session=session,versions=[ver('editor_document',current)],targetCommandId=deleted.commandId).status=='applied'
    assert stored_stage(store,pid,identity).data.cameras[0].moveClips==saved.data.cameras[0].moveClips


def test_angular_effective_position_join_and_malformed_other_recipe_reject_atomically(project):
    store,pid,session=project;identity=uuid4();document=director_document(pid,identity)
    pose=dict(position=dict(x=0,y=0,z=10),target=dict(x=0,y=0,z=0),fov=45)
    camera=document['data']['cameras'][0];camera['pose']=pose
    camera['channels']=dict(position=[dict(id='a',time=0,value=pose['position']),dict(id='start',time=1,value=pose['position']),dict(id='b',time=6,value=dict(x=6,y=0,z=10))])
    first=camera_move('left',presetId='pan-left',startingPose=pose,parameters=dict(angle=90))
    camera['moveClips']=[first]
    assert send(store,pid,'editor.create',session=session,document=document).status=='applied'
    second=camera_move('right',presetId='pan-right',start=3,startingPose=dict(position=dict(x=2.4,y=0,z=10),target=dict(x=-7.6,y=0,z=10),fov=45),parameters=dict(angle=90))
    current=stored_stage(store,pid,identity)
    assert send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=second).status=='applied'
    current=stored_stage(store,pid,identity);raw=current.model_dump(mode='json')
    raw['data']['cameras'][0]['channels']['position'][2]['value']['x']=12
    assert send(store,pid,'editor.save',session=session,versions=[ver('editor_document',current)],document=raw).status=='applied'
    current=stored_stage(store,pid,identity);raw=current.model_dump(mode='json');before=store.snapshot(pid)
    raw['data']['cameras'][0]['moveClips'].append(camera_move('invalid',presetId='orbit',start=5,duration=1,parameters=dict(distance=1)))
    receipt=send(store,pid,'editor.save',session=session,versions=[ver('editor_document',current)],document=raw)
    assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_geometry',receipt
    assert store.snapshot(pid)==before

@pytest.mark.parametrize('case',['zero','vertical','interior','animated-zero','huge-position','tilt-crossing','missing-angle','missing-direction'])
def test_angular_invalid_geometry_rejects_put_and_generic_save_atomically(project,case):
    store,pid,session=project;identity=uuid4();document=director_document(pid,identity)
    pose=dict(position=dict(x=0,y=0,z=10),target=dict(x=0,y=0,z=0),fov=45)
    camera=document['data']['cameras'][0];camera['pose']=pose
    assert send(store,pid,'editor.create',session=session,document=document).status=='applied'
    current=stored_stage(store,pid,identity);raw=current.model_dump(mode='json');camera=raw['data']['cameras'][0]
    if case=='interior':camera['channels']['up']=[dict(id='up',time=0,value=dict(x=-1,y=0,z=0))]
    if case=='animated-zero':camera['channels']['up']=[dict(id='a',time=0,value=dict(x=0,y=1,z=0)),dict(id='b',time=6,value=dict(x=0,y=-1,z=0))]
    if case=='huge-position':camera['channels']['position']=[dict(id='huge',time=0,value=dict(x=1e308,y=0,z=10))]
    if case=='zero':pose={**pose,'target':pose['position']}
    if case=='vertical':pose={**pose,'target':dict(x=0,y=10,z=10)}
    if case=='tilt-crossing':pose={**pose,'target':dict(x=0,y=10,z=0)}
    clip=camera_move(presetId='tilt' if case in {'tilt-crossing','missing-direction'} else 'pan-left',startingPose=pose,parameters=dict(angle=80 if case=='tilt-crossing' else 180,tiltDirection='up'))
    if case=='missing-angle':del clip['parameters']['angle']
    if case=='missing-direction':clip['parameters']=dict(angle=30)
    camera['moveClips']=[clip]
    before=store.snapshot(pid)
    if case=='zero':
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            send(store,pid,'editor.save',session=session,versions=[ver('editor_document',current)],document=raw)
        assert store.snapshot(pid)==before
        return
    receipt=send(store,pid,'editor.save',session=session,versions=[ver('editor_document',current)],document=raw)
    assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_geometry',receipt
    assert store.snapshot(pid)==before
    # Cases whose invalid geometry is entirely in the recipe also use the dedicated command.
    if case not in {'interior','animated-zero','huge-position'}:
        receipt=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip)
        assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_geometry',receipt
        assert store.snapshot(pid)==before


def test_angular_join_to_position_move_uses_effective_static_key_baseline(project):
    store,pid,session=project;identity=uuid4();document=director_document(pid,identity)
    pose=dict(position=dict(x=0,y=0,z=10),target=dict(x=0,y=0,z=0),fov=45)
    camera=document['data']['cameras'][0];camera['pose']=pose
    camera['channels']=dict(position=[dict(id='static',time=0,value=dict(x=5,y=0,z=10))])
    camera['moveClips']=[camera_move('pan',presetId='pan-left',startingPose={**pose,'position':dict(x=5,y=0,z=10)},parameters=dict(angle=90))]
    assert send(store,pid,'editor.create',session=session,document=document).status=='applied'
    current=stored_stage(store,pid,identity)
    next_clip=camera_move('push',start=3,duration=1,startingPose=dict(position=dict(x=5,y=0,z=10),target=dict(x=-5,y=0,z=15),fov=45))
    receipt=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=next_clip)
    assert receipt.status=='applied',receipt


def test_angular_positive_start_checks_actual_manual_target_before_accepting_unowned_position_changes(project):
    store,pid,session=project;identity=uuid4();document=director_document(pid,identity)
    pose=dict(position=dict(x=0,y=0,z=10),target=dict(x=0,y=0,z=0),fov=45)
    document['data']['cameras'][0]['pose']=pose
    assert send(store,pid,'editor.create',session=session,document=document).status=='applied'
    current=stored_stage(store,pid,identity);before=store.snapshot(pid)
    stale=camera_move(presetId='pan-left',startingPose={**pose,'position':dict(x=1,y=0,z=10)},parameters=dict(angle=30))
    receipt=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=stale)
    assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_seam'
    assert store.snapshot(pid)==before
    correct={**stale,'startingPose':pose}
    assert send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=correct).status=='applied'
    current=stored_stage(store,pid,identity);raw=current.model_dump(mode='json');before=store.snapshot(pid)
    raw['data']['cameras'][0]['channels']['position']=[dict(id='a',time=0,value=pose['position']),dict(id='b',time=4,value=dict(x=4,y=0,z=10))]
    receipt=send(store,pid,'editor.save',session=session,versions=[ver('editor_document',current)],document=raw)
    assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_seam'
    assert store.snapshot(pid)==before
    raw['data']['cameras'][0]['channels']['position'].insert(1,dict(id='start',time=1,value=pose['position']))
    assert send(store,pid,'editor.save',session=session,versions=[ver('editor_document',current)],document=raw).status=='applied'
    # At time zero the recipe defines the opening target; there is no preceding frame.
    current=stored_stage(store,pid,identity);raw=current.model_dump(mode='json')
    raw['data']['cameras'][0]['moveClips'][0]['start']=0
    raw['data']['cameras'][0]['channels']['position'].pop(1)
    assert send(store,pid,'editor.save',session=session,versions=[ver('editor_document',current)],document=raw).status=='applied'


def test_angular_rejects_finite_manual_position_keys_with_overflowing_interpolation_delta(project):
    store,pid,session=project;identity=uuid4();document=director_document(pid,identity)
    pose=dict(position=dict(x=0,y=0,z=0),target=dict(x=0,y=0,z=-1e307),fov=45)
    camera=document['data']['cameras'][0];camera['pose']=pose
    camera['channels']=dict(position=[dict(id='a',time=0,value=dict(x=-1e308,y=0,z=0)),dict(id='b',time=4,value=dict(x=1e308,y=0,z=0))])
    assert send(store,pid,'editor.create',session=session,document=document).status=='applied'
    current=stored_stage(store,pid,identity);before=store.snapshot(pid)
    clip=camera_move(presetId='pan-left',start=0,startingPose=pose,parameters=dict(angle=30))
    receipt=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip)
    assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_geometry',receipt
    assert store.snapshot(pid)==before


def test_roll_discovery_commands_preserve_independent_channels_and_captured_up(project):
    from opendirector.domain.creation.camera_moves import CAMERA_MOVE_PRESETS
    contract=next(p for p in CAMERA_MOVE_PRESETS if p['id']=='roll')
    assert contract['controlledChannels']==['up']
    assert contract['parameters']['angle']['min']==-180
    store,pid,session=project;identity=uuid4();document=director_document(pid,identity)
    pose=dict(position=dict(x=0,y=0,z=10),target=dict(x=0,y=0,z=0),fov=45,roll=.5)
    document['data']['cameras'][0]['pose']=pose
    assert send(store,pid,'editor.create',session=session,document=document).status=='applied'
    current=stored_stage(store,pid,identity)
    clip=camera_move(presetId='roll',startingPose=pose,parameters=dict(angle=-90,baselineUp=dict(x=0,y=1,z=0)))
    result=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip)
    assert result.status=='applied',result
    current=stored_stage(store,pid,identity);raw=current.model_dump(mode='json')
    raw['data']['cameras'][0]['pose']['position']['x']=2
    raw['data']['cameras'][0]['pose']['fov']=60
    result=send(store,pid,'editor.save',session=session,versions=[ver('editor_document',current)],document=raw)
    assert result.status=='applied',result
    reopened=stored_stage(store,pid,identity)
    assert reopened.data.cameras[0].pose.position.x==2
    assert reopened.data.cameras[0].pose.fov==60
    assert reopened.data.cameras[0].moveClips[0].parameters.baselineUp.y==1
    clip['name']='renamed after independent edits'
    result=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',reopened)],documentId=identity,cameraId='camera-1',clip=clip)
    assert result.status=='applied',result
    updated=stored_stage(store,pid,identity)
    assert updated.data.cameras[0].pose.position.x==2 and updated.data.cameras[0].pose.fov==60


@pytest.mark.parametrize('case',['missing-up','zero-up','collinear-up','view-crossing','animated-up','stale-up'])
def test_roll_rejects_unrenderable_paths_and_up_conflicts_atomically(project,case):
    store,pid,session=project;identity=uuid4();raw=director_document(pid,identity)
    pose=dict(position=dict(x=0,y=0,z=10),target=dict(x=0,y=0,z=0),fov=45)
    raw['data']['cameras'][0]['pose']=pose
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    current=stored_stage(store,pid,identity);raw=current.model_dump(mode='json');camera=raw['data']['cameras'][0]
    parameters=dict(angle=90,baselineUp=dict(x=0,y=1,z=0))
    if case=='missing-up':parameters.pop('baselineUp')
    if case=='zero-up':parameters['baselineUp']=dict(x=0,y=0,z=0)
    if case=='collinear-up':parameters['baselineUp']=dict(x=0,y=0,z=1)
    if case=='stale-up':parameters['baselineUp']=dict(x=1,y=1,z=0)
    if case=='view-crossing':camera['channels']['target']=[dict(id='a',time=0,value=dict(x=0,y=0,z=0)),dict(id='b',time=6,value=dict(x=0,y=0,z=20))]
    if case=='animated-up':camera['channels']['up']=[dict(id='a',time=0,value=dict(x=0,y=1,z=0)),dict(id='b',time=6,value=dict(x=1,y=1,z=0))]
    camera['moveClips']=[camera_move(presetId='roll',startingPose=pose,parameters=parameters)]
    before=store.snapshot(pid)
    receipt=send(store,pid,'editor.save',session=session,versions=[ver('editor_document',current)],document=raw)
    assert receipt.status=='rejected',receipt
    assert receipt.issues[0].code==('camera_move_animation' if case=='animated-up' else 'camera_move_seam' if case=='stale-up' else 'camera_move_geometry')
    assert store.snapshot(pid)==before


def test_roll_validation_rejects_malformed_later_curves_without_partial_write(project):
    store,pid,session=project;identity=uuid4();raw=director_document(pid,identity)
    pose=dict(position=dict(x=0,y=0,z=10),target=dict(x=0,y=0,z=0),fov=45)
    raw['data']['cameras'][0]['pose']=pose
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    current=stored_stage(store,pid,identity);raw=current.model_dump(mode='json')
    raw['data']['cameras'][0]['moveClips']=[camera_move('r',presetId='roll',startingPose=pose,parameters=dict(angle=90,baselineUp=dict(x=0,y=1,z=0))),camera_move('bad',presetId='orbit',start=3,duration=1,startingPose=pose,parameters={})]
    before=store.snapshot(pid)
    result=send(store,pid,'editor.save',session=session,versions=[ver('editor_document',current)],document=raw)
    assert result.status=='rejected' and result.issues[0].code=='camera_move_geometry'
    assert store.snapshot(pid)==before


@pytest.mark.parametrize('language,fragment',[('en-US','Roll requires'),('zh-CN','滚转需要')])
def test_roll_geometry_rejections_are_readable_in_both_languages(project,language,fragment):
    from fastapi.testclient import TestClient
    from opendirector_api.main import create_app
    store,pid,session=project;identity=uuid4()
    send(store,pid,'editor.create',session=session,document=director_document(pid,identity))
    current=stored_stage(store,pid,identity)
    clip=camera_move(presetId='roll',parameters=dict(angle=90,baselineUp=dict(x=0,y=0,z=0)))
    command=parse_command(dict(commandId=uuid4(),projectId=pid,type='director.cameraMove.put',expectedVersions=[ver('editor_document',current)],payload=dict(documentId=identity,cameraId='camera-1',clip=clip)))
    http=TestClient(create_app(store.local),headers={'X-OpenDirector-Request':'1','X-OpenDirector-Session':session,'Accept-Language':language})
    response=http.post(f'/api/creation/projects/{pid}/commands',json=command.model_dump(mode='json'))
    assert response.status_code==200 and response.json()['status']=='rejected'
    assert response.json()['issues'][0]['code']=='camera_move_geometry'
    assert fragment in response.json()['issues'][0]['message']
    assert stored_stage(store,pid,identity)==current


def test_dolly_zoom_commands_expose_coupled_fov_and_preserve_anchor_recipe_after_reopen(project):
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    from pydantic import TypeAdapter
    store,pid,session=project
    did=uuid4();raw=director_document(pid,did)
    pose=dict(position=dict(x=0,y=0,z=10),target=dict(x=0,y=0,z=0),fov=90)
    raw['data']['cameras'][0]['pose']=pose
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    service=CreationCanvas(store)
    def query(kind,**values):return service.query_snapshot(TypeAdapter(Query).validate_python(dict(queryId=uuid4(),projectId=pid,type=kind,**values)))
    contract=next(p for p in query('director.cameraMove.presets') if p['id']=='dolly-zoom')
    assert contract['controlledChannels']==['position','target','focalLength']
    clip=camera_move(presetId='dolly-zoom',startingPose=pose,parameters=dict(anchor=dict(x=0,y=0,z=0),distance=5))
    before=store.snapshot(pid)
    preview=query('director.cameraMove.preview',objectId=did,cameraId='camera-1',clip=clip)
    assert preview['canApply'] and preview['preservedChannels']==['up']
    assert preview['coupledLens']['unit']=='deg' and preview['coupledLens']['startFov']==90
    assert preview['coupledLens']['endFov']==pytest.approx(126.86989764584402)
    assert store.snapshot(pid)==before
    current=stored_stage(store,pid,did)
    receipt=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=did,cameraId='camera-1',clip=clip)
    assert receipt.status=='applied'
    reopened=CreationProjects(LocalProjects(store.local.repository)).snapshot(pid)
    saved=next(d for d in reopened.editorDocuments if d.id==did)
    assert saved.data.cameras[0].moveClips[0].parameters.anchor.model_dump()==dict(x=0,y=0,z=0)
    assert saved.data.cameras[0].moveClips[0].parameters.distance==5


@pytest.mark.parametrize('case', ['missing-anchor','off-axis','cross-anchor','tiny-separation','wide-limit','narrow-limit','zero-distance','lens-keys','up-crossing','up-overflow','overflow','precision','unrepresentable','near-collinear-up'])
def test_dolly_zoom_rejects_unprovable_projection_and_channel_conflicts_atomically(project,case):
    store,pid,session=project;did=uuid4();raw=director_document(pid,did)
    pose=dict(position=dict(x=0,y=0,z=10),target=dict(x=0,y=0,z=0),fov=90)
    raw['data']['cameras'][0]['pose']=pose
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    clip=camera_move(presetId='dolly-zoom',startingPose=pose,parameters=dict(anchor=dict(x=0,y=0,z=0),distance=5))
    if case=='missing-anchor':del clip['parameters']['anchor']
    if case=='off-axis':clip['parameters']['anchor']['x']=1
    if case=='cross-anchor':clip['parameters']['distance']=20
    if case=='tiny-separation':clip['parameters']['distance']=9.999999999
    if case=='wide-limit':clip['parameters']['distance']=9.99
    if case=='narrow-limit':clip['parameters']['distance']=-10000;clip['startingPose']={**pose,'fov':1}
    if case=='zero-distance':clip['parameters']['distance']=0
    if case=='overflow':clip['startingPose']={**pose,'position':dict(x=1.5e308,y=1.5e308,z=1.5e308)}
    if case=='unrepresentable':clip['startingPose']={**pose,'position':dict(x=0,y=0,z=1e200)}
    if case=='precision':clip['startingPose']={**pose,'position':dict(x=1e18,y=0,z=10),'target':dict(x=1e18,y=0,z=0)};clip['parameters']['anchor']=dict(x=1e18,y=0,z=0)
    current=stored_stage(store,pid,did)
    if case in {'lens-keys','up-crossing','up-overflow','near-collinear-up'}:
        updated=current.model_dump(mode='json');channel='focalLength' if case=='lens-keys' else 'up'
        updated['data']['cameras'][0]['channels'][channel]=[dict(id='a',time=0,value=90 if case=='lens-keys' else dict(x=0,y=1,z=0)),dict(id='b',time=6,value=60 if case=='lens-keys' else dict(x=0,y=-1,z=0))]
        if case=='near-collinear-up':updated['data']['cameras'][0]['channels']['up']=[dict(id='a',time=0,value=dict(x=0,y=1,z=1e308))]
        if case=='up-overflow':updated['data']['cameras'][0]['channels']['up']=[dict(id='a',time=0,value=dict(x=1e308,y=1,z=0)),dict(id='b',time=6,value=dict(x=-1e308,y=1,z=0))]
        assert send(store,pid,'editor.save',session=session,versions=[ver('editor_document',current)],document=updated).status=='applied'
        current=stored_stage(store,pid,did)
    before=store.snapshot(pid)
    receipt=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=did,cameraId='camera-1',clip=clip)
    assert receipt.status=='rejected'
    assert receipt.issues[0].code in {'camera_move_geometry','camera_move_animation'}
    assert store.snapshot(pid)==before


def test_camera_move_review_discloses_spanning_curve_and_binds_replacement(project):
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    from pydantic import TypeAdapter
    from opendirector.domain.creation.camera_moves import sample_channel
    store, pid, session = project
    identity = uuid4()
    raw = director_document(pid, identity)
    raw['data']['cameras'][0]['channels'] = dict(position=[
        dict(id='a',time=0,value=dict(x=9,y=3.5,z=7)),
        dict(id='b',time=.5,value=CAMERA['position'],transition=dict(kind='bezier',controlPoints=[.2,.7,.6,.9])),
        dict(id='c',time=5,value=dict(x=3,y=3.5,z=7))],target=[],up=[],focalLength=[])
    assert send(store,pid,'editor.create',session=session,document=raw).status == 'applied'
    current=stored_stage(store,pid,identity)
    camera=current.data.cameras[0].model_dump(mode='json')
    pose={**CAMERA,'position':sample_channel(camera,'position',1)}
    clip=camera_move('m'*100,startingPose=pose)
    query=lambda: CreationCanvas(store).query_snapshot(TypeAdapter(Query).validate_python(dict(queryId=uuid4(),projectId=pid,type='director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=clip)))
    before=store.snapshot(pid)
    review=query()
    assert not review['canApply'] and review['reason']=='camera_move_animation'
    assert review['impact']['cameraId']=='camera-1'
    assert review['impact']['channels']==['position']
    assert review['impact']['affectedRange']==dict(start=.5,end=6)
    assert set(review['impact']['reasons'])=={'interpolation','boundary_anchor','endpoint_hold'}
    assert review['replacement']['canApply']
    assert store.snapshot(pid)==before
    rejected=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip)
    assert rejected.status=='rejected'
    approved=review['replacement']['review']
    receipt=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip,replacementReview=approved)
    assert receipt.status=='applied'
    replay=parse_command(dict(commandId=receipt.commandId,projectId=pid,type='director.cameraMove.put',expectedVersions=[ver('editor_document',current)],payload=dict(documentId=identity,cameraId='camera-1',clip=clip,replacementReview=approved)))
    assert store.execute(replay,session=session)==receipt
    saved=stored_stage(store,pid,identity)
    saved_camera=saved.data.cameras[0].model_dump(mode='json')
    for t in [i/200 for i in range(100)]:
        assert sample_channel(saved_camera,'position',t)==sample_channel(camera,'position',t)
    from opendirector.domain.creation.camera_moves import effective_pose
    from math import hypot
    end=effective_pose(saved_camera,3)
    assert hypot(*(end['position'][axis]-pose['position'][axis] for axis in ('x','y','z')))==pytest.approx(1)
    assert effective_pose(saved_camera,6)==end
    assert len(saved_camera['channels']['position'])==3
    assert saved_camera['channels']['position'][-1]['time']==1
    deleted=send(store,pid,'director.cameraMove.delete',session=session,versions=[ver('editor_document',saved)],documentId=identity,cameraId='camera-1',clipId=clip['id'])
    assert deleted.status=='applied'
    assert stored_stage(store,pid,identity).data.cameras[0].channels.position==saved.data.cameras[0].channels.position
    current=stored_stage(store,pid,identity)
    assert send(store,pid,'history.undo',session=session,versions=[ver('editor_document',current)],targetCommandId=deleted.commandId).status=='applied'
    current=stored_stage(store,pid,identity)
    assert send(store,pid,'history.undo',session=session,versions=[ver('editor_document',current)],targetCommandId=receipt.commandId).status=='applied'
    restored=stored_stage(store,pid,identity)
    assert restored.data==before.editorDocuments[0].data
    stale=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',restored)],documentId=identity,cameraId='camera-1',clip=clip,replacementReview=approved)
    assert stale.status=='rejected' and stale.issues[0].code=='camera_move_review_stale'


@pytest.mark.parametrize('kind',['director.apply','editor.save','creation.batch'])
def test_whole_document_save_cannot_erase_curve_to_evade_replacement_review(project,kind):
    store,pid,session=project
    identity=uuid4()
    raw=director_document(pid,identity,camera_keyframes=[dict(id='a',time=0,value=CAMERA),dict(id='b',time=5,value={**CAMERA,'position':dict(x=3,y=3.5,z=7)})])
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    current=stored_stage(store,pid,identity)
    proposed=current.model_dump(mode='json')
    proposed['data']['cameras'][0]['channels']['position']=[]
    proposed['data']['cameras'][0]['keyframes']=[]
    proposed['data']['cameras'][0]['moveClips']=[camera_move()]
    before=store.snapshot(pid)
    if kind=='creation.batch':
        erased=__import__('copy').deepcopy(proposed);erased['data']['cameras'][0].pop('moveClips')
        receipt=send(store,pid,kind,session=session,versions=[ver('editor_document',current)],operations=[dict(type='editor.save',payload=dict(document=erased)),dict(type='director.cameraMove.put',payload=dict(documentId=identity,cameraId='camera-1',clip=camera_move()))])
    else:
        receipt=send(store,pid,kind,session=session,versions=[ver('editor_document',current)],document=proposed)
    assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_review_required'
    assert store.snapshot(pid)==before


@pytest.mark.parametrize('preset,channel',[
    ('push-in','position'),('pull-out','position'),('lateral','position'),('rise','position'),('descend','position'),
    ('orbit','position'),('half-arc','position'),('spiral-rise','position'),('pan-left','target'),('pan-right','target'),('tilt','target'),('roll','up'),('dolly-zoom','focalLength')])
def test_all_presets_share_reviewed_channel_replacement_and_failed_apply_rolls_back(project,preset,channel):
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    from opendirector.domain.creation.camera_moves import sample_channel,effective_pose
    from pydantic import TypeAdapter
    store,pid,session=project;identity=uuid4();raw=director_document(pid,identity)
    pose=dict(position=dict(x=0,y=2,z=10),target=dict(x=0,y=2,z=0),fov=45)
    camera=raw['data']['cameras'][0];camera['pose']=pose
    first=45 if channel=='focalLength' else dict(x=0,y=1,z=0) if channel=='up' else pose[channel]
    last=55 if channel=='focalLength' else {**first,'x':.2}
    camera['channels']=dict(position=[],target=[],up=[],focalLength=[])
    camera['channels'][channel]=[dict(id='first',time=0,value=first),dict(id='last',time=5,value=last)]
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    current=stored_stage(store,pid,identity);base=current.data.cameras[0].model_dump(mode='json')
    opening=effective_pose(base,1)
    params=dict(distance=1,viewingPolicy='fixed-target',direction='right',center=opening['target'],orbitDirection='clockwise',sweep=180 if preset=='half-arc' else 90,height=1,angle=30,tiltDirection='up',baselineUp=sample_channel(base,'up',1),anchor=opening['target'])
    clip=camera_move(presetId=preset,startingPose=opening,parameters=params)
    def review(recipe):
        return CreationCanvas(store).query_snapshot(TypeAdapter(Query).validate_python(dict(queryId=uuid4(),projectId=pid,type='director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=recipe)))
    checked=review(clip)
    assert checked['impact']['channels']==[channel]
    assert not checked['canApply'] and checked['replacement']['canApply'],checked
    before=store.snapshot(pid)
    changed={**clip,'name':'edited after review'}
    rejected=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=changed,replacementReview=checked['replacement']['review'])
    assert rejected.status=='rejected' and rejected.issues[0].code=='camera_move_review_stale'
    assert store.snapshot(pid)==before
    if preset=='push-in':
        invalid={**clip,'parameters':dict(distance=50)}
        invalid_review=review(invalid)
        assert not invalid_review['replacement']['canApply']
        rejected=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=invalid,replacementReview=invalid_review['replacement']['review'])
        assert rejected.status=='rejected' and rejected.issues[0].code=='camera_move_geometry'
        assert store.snapshot(pid)==before
    receipt=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip,replacementReview=checked['replacement']['review'])
    assert receipt.status=='applied',receipt
    reopened=CreationProjects(LocalProjects(store.local.repository)).snapshot(pid)
    saved=next(d for d in reopened.editorDocuments if d.id==identity)
    assert saved.data.cameras[0].moveClips[0].presetId==preset
    assert saved.data.shots==current.data.shots and saved.data.duration==6
    for independent in {'position','target','up','focalLength'}-{channel}:
        assert getattr(saved.data.cameras[0].channels,independent)==getattr(current.data.cameras[0].channels,independent)


def test_roll_review_treats_positive_scaled_up_as_static_orientation(project):
    store,pid,session=project;identity=uuid4();raw=director_document(pid,identity)
    raw['data']['cameras'][0]['channels']=dict(position=[],target=[],focalLength=[],up=[dict(id='a',time=0,value=dict(x=0,y=2,z=0)),dict(id='b',time=5,value=dict(x=0,y=8,z=0))])
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    current=stored_stage(store,pid,identity)
    receipt=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=camera_move(presetId='roll',parameters=dict(angle=30,baselineUp=dict(x=0,y=1,z=0))))
    assert receipt.status=='applied',receipt


def test_replacement_preserves_distinct_channel_boundaries_and_earlier_bezier_samples(project):
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    from opendirector.domain.creation.camera_moves import sample_channel,effective_pose
    from pydantic import TypeAdapter
    store,pid,session=project;identity=uuid4();raw=director_document(pid,identity)
    camera=raw['data']['cameras'][0]
    camera['channels']=dict(position=[
        dict(id='p0',time=0,value=dict(x=9,y=3.5,z=7),transition=dict(kind='bezier',controlPoints=[.1,.9,.6,.2])),
        dict(id='p1',time=1,value=CAMERA['position']),dict(id='p3',time=3,value=CAMERA['position']),dict(id='p5',time=5,value=dict(x=3,y=3.5,z=7))],
        target=[dict(id='t0',time=0,value=CAMERA['target']),dict(id='t1',time=.5,value=CAMERA['target'],transition=dict(kind='bezier',controlPoints=[.2,.8,.7,.9])),dict(id='t4',time=4,value=dict(x=1,y=1,z=0))],up=[],focalLength=[])
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    current=stored_stage(store,pid,identity);original=current.data.cameras[0].model_dump(mode='json')
    clip=camera_move(start=2,startingPose=effective_pose(original,2))
    checked=CreationCanvas(store).query_snapshot(TypeAdapter(Query).validate_python(dict(queryId=uuid4(),projectId=pid,type='director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=clip)))
    assert checked['impact']['affectedRange']==dict(start=.5,end=6)
    assert checked['impact']['channelRanges']==dict(position=dict(start=2,end=6),target=dict(start=.5,end=6))
    receipt=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip,replacementReview=checked['replacement']['review'])
    assert receipt.status=='applied',receipt
    saved=stored_stage(store,pid,identity).data.cameras[0].model_dump(mode='json')
    for i in range(400):
        t=i/200
        assert sample_channel(saved,'position',t)==sample_channel(original,'position',t)
        if t<.5:assert sample_channel(saved,'target',t)==sample_channel(original,'target',t)


def test_reviewed_replacement_http_and_agent_share_atomic_draft_and_stale_basis(tmp_path):
    from fastapi.testclient import TestClient
    from opendirector.agent.tools import AgentTools
    from opendirector_api.main import create_app
    from opendirector.domain.creation.camera_moves import effective_pose
    local=LocalProjects(tmp_path)
    async def journey(source):
        store=CreationProjects(local);pid=uuid4();identity=uuid4();session=str(uuid4())
        send(store,pid,'project.create',name=source);store.open(pid,session)
        raw=director_document(pid,identity,camera_keyframes=[dict(id='a',time=0,value=CAMERA),dict(id='b',time=5,value={**CAMERA,'position':dict(x=3,y=3.5,z=7)})])
        assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
        current=stored_stage(store,pid,identity)
        clip=camera_move(startingPose=effective_pose(current.data.cameras[0].model_dump(mode='json'),1))
        tools=AgentTools(store,None,None)
        http=TestClient(create_app(local),headers={'X-OpenDirector-Request':'1','X-OpenDirector-Session':session,'Accept-Language':'en-US'})
        async def invoke(tool,value):
            if source=='agent': return await tools.execute(pid,uuid4(),session,'review',tool,value,[],None)
            path='queries' if tool=='query' else 'commands'
            response=http.post(f'/api/creation/projects/{pid}/{path}',json={('queryId' if tool=='query' else 'commandId'):str(uuid4()),'projectId':str(pid),**value})
            assert response.status_code==200,response.text
            return response.json()
        before=store.snapshot(pid)
        review=await invoke('query',dict(type='director.cameraMove.preview',objectId=str(identity),cameraId='camera-1',clip=clip))
        assert store.snapshot(pid)==before
        draft=current.model_dump(mode='json');draft['data']['objects'][0]['name']='Unsaved independent edit'
        put=dict(type='director.cameraMove.put',payload=dict(documentId=str(identity),cameraId='camera-1',clip=clip,replacementReview=review['replacement']['review']))
        changed=__import__('copy').deepcopy(draft)
        changed['data']['cameras'][0]['channels']['position'][0]['value']['x']+=1
        rejected=await invoke('execute_command',dict(type='creation.batch',expectedVersions=[ver('editor_document',current)|{'id':str(identity)}],payload=dict(operations=[dict(type='editor.save',payload=dict(document=changed)),put])))
        assert rejected['status']=='rejected' and rejected['issues'][0]['code']=='camera_move_review_stale',rejected
        assert store.snapshot(pid)==before
        accepted=await invoke('execute_command',dict(type='creation.batch',expectedVersions=[ver('editor_document',current)|{'id':str(identity)}],payload=dict(operations=[dict(type='editor.save',payload=dict(document=draft)),put])))
        assert accepted['status']=='applied',accepted
        saved=stored_stage(store,pid,identity)
        assert saved.data.objects[0].name=='Unsaved independent edit'
        # One undo restores both the recipe/manual boundary and companion draft.
        assert send(store,pid,'history.undo',session=session,versions=[ver('editor_document',saved)],targetCommandId=accepted['commandId']).status=='applied'
        assert stored_stage(store,pid,identity).data==current.data
        return review['impact'],saved.data.cameras[0].model_dump(mode='json'),rejected['issues'][0]['code']
    assert asyncio.run(journey('ui'))==asyncio.run(journey('agent'))


@pytest.mark.parametrize('later_change',['recipe','curve'])
def test_batch_cannot_change_reviewed_recipe_or_controlled_curves_after_approval(project,later_change):
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    from opendirector.domain.creation.camera_moves import effective_pose
    from pydantic import TypeAdapter
    store,pid,session=project;identity=uuid4();raw=director_document(pid,identity,camera_keyframes=[dict(id='a',time=0,value=CAMERA),dict(id='b',time=5,value={**CAMERA,'position':dict(x=3,y=3.5,z=7)})])
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    current=stored_stage(store,pid,identity)
    clip=camera_move(startingPose=effective_pose(current.data.cameras[0].model_dump(mode='json'),1))
    checked=CreationCanvas(store).query_snapshot(TypeAdapter(Query).validate_python(dict(queryId=uuid4(),projectId=pid,type='director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=clip)))
    first=dict(type='director.cameraMove.put',payload=dict(documentId=identity,cameraId='camera-1',clip=clip,replacementReview=checked['replacement']['review']))
    if later_change=='recipe':
        last=dict(type='director.cameraMove.put',payload=dict(documentId=identity,cameraId='camera-1',clip={**clip,'name':'Changed after approval'}))
    else:
        changed=current.model_dump(mode='json');camera=changed['data']['cameras'][0]
        camera['channels']['position']=[];camera['keyframes']=[];camera['pose']=clip['startingPose'];camera['moveClips']=[clip]
        last=dict(type='editor.save',payload=dict(document=changed))
    before=store.snapshot(pid)
    rejected=send(store,pid,'creation.batch',session=session,versions=[ver('editor_document',current)],operations=[first,last])
    assert rejected.status=='rejected' and rejected.issues[0].code=='camera_move_review_stale',rejected
    assert store.snapshot(pid)==before


def test_replacement_preview_reports_invalid_roll_before_touching_animated_up(project):
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    from pydantic import TypeAdapter
    store,pid,session=project;identity=uuid4();raw=director_document(pid,identity)
    raw['data']['cameras'][0]['channels']=dict(position=[],target=[],focalLength=[],up=[dict(id='a',time=0,value=dict(x=0,y=1,z=0)),dict(id='b',time=5,value=dict(x=.2,y=1,z=0))])
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    current=stored_stage(store,pid,identity);before=store.snapshot(pid)
    clip=camera_move(presetId='roll',parameters=dict(angle=30))
    checked=CreationCanvas(store).query_snapshot(TypeAdapter(Query).validate_python(dict(queryId=uuid4(),projectId=pid,type='director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=clip)))
    assert not checked['replacement']['canApply'] and checked['replacement']['reason']=='camera_move_geometry'
    rejected=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip,replacementReview=checked['replacement']['review'])
    assert rejected.status=='rejected' and rejected.issues[0].code=='camera_move_geometry'
    assert store.snapshot(pid)==before


@pytest.mark.parametrize('channel',['position','focalLength','up'])
def test_camera_move_review_detects_cumulative_small_manual_key_changes(project,channel):
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    from opendirector.domain.creation.camera_moves import effective_pose,sample_channel
    from pydantic import TypeAdapter
    store,pid,session=project;identity=uuid4();raw=director_document(pid,identity)
    channels=dict(position=[],target=[],up=[],focalLength=[])
    channels[channel]=[dict(id=f'p{i}',time=i,value=45+i*.0000006 if channel=='focalLength' else dict(x=i*.0000006,y=1,z=0) if channel=='up' else {**CAMERA['position'],'x':5+i*.0000006}) for i in range(6)]
    raw['data']['cameras'][0]['channels']=channels
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    current=stored_stage(store,pid,identity)
    camera=current.data.cameras[0].model_dump(mode='json')
    pose=effective_pose(camera,1)
    clip=camera_move(startingPose=pose,presetId='roll' if channel=='up' else 'dolly-zoom' if channel=='focalLength' else 'push-in',parameters=dict(distance=1,angle=30,baselineUp=sample_channel(camera,'up',1),anchor=pose['target']))
    review=CreationCanvas(store).query_snapshot(TypeAdapter(Query).validate_python(dict(queryId=uuid4(),projectId=pid,type='director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=clip)))
    assert not review['canApply'] and review['impact']['channels']==[channel]


def test_camera_move_preview_discloses_channel_seam_and_explicit_scoped_alignment(project):
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    from pydantic import TypeAdapter
    store,pid,session=project
    identity=uuid4()
    raw=director_document(pid,identity)
    raw['data']['cameras'][0]['moveClips']=[camera_move()]
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    current=stored_stage(store,pid,identity)
    proposed=camera_move('next',start=3,duration=1)
    before=store.snapshot(pid)
    preview=CreationCanvas(store).query_snapshot(TypeAdapter(Query).validate_python(dict(queryId=uuid4(),projectId=pid,type='director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=proposed)))
    assert preview['reason']=='camera_move_seam'
    seam=preview['seams'][0]
    assert (seam['clipId'],seam['time'],seam['channel'],seam['tolerance'])==('next',3,'position',1e-6)
    assert seam['actual']==CAMERA['position'] and seam['expected']!=seam['actual']
    assert store.snapshot(pid)==before
    aligned=seam['alignedClip']
    command=parse_command(dict(commandId=uuid4(),projectId=pid,type='director.cameraMove.put',expectedVersions=[ver('editor_document',current)],payload=dict(documentId=identity,cameraId='camera-1',clip=aligned)))
    receipt=store.execute(command,session=session)
    assert receipt.status=='applied'
    assert store.execute(command,session=session)==receipt
    reopened=CreationProjects(LocalProjects(store.local.repository)).snapshot(pid)
    assert reopened.editorDocuments[0].data.cameras[0].moveClips[1].startingPose.model_dump()==aligned['startingPose']
    latest=stored_stage(store,pid,identity)
    assert latest.data.cameras[0].moveClips[0]==current.data.cameras[0].moveClips[0]
    assert send(store,pid,'history.undo',session=session,versions=[ver('editor_document',latest)],targetCommandId=receipt.commandId).status=='applied'
    assert stored_stage(store,pid,identity).data==current.data


@pytest.mark.parametrize('delta,expected',[(5e-7,'applied'),(.01,'rejected')])
def test_camera_move_admission_tolerates_noise_but_rejects_actual_channel_discontinuity(project,delta,expected):
    import copy
    store,pid,session=project;identity=uuid4()
    raw=director_document(pid,identity)
    proposed=camera_move(start=.125,duration=1.375)
    proposed['startingPose']=copy.deepcopy(CAMERA)
    proposed['startingPose']['position']['x']+=delta
    raw['data']['cameras'][0]['moveClips']=[proposed]
    result=send(store,pid,'editor.create',session=session,document=raw)
    assert result.status==expected
    if expected=='rejected':
        assert result.issues[0].code=='camera_move_seam'
        assert '.position@0.125s' in result.issues[0].field


def test_camera_move_manual_resume_matches_anchor_and_survives_reopening(project):
    from opendirector.domain.creation.camera_moves import effective_pose
    import copy
    store,pid,session=project;identity=uuid4()
    raw=director_document(pid,identity)
    c=raw['data']['cameras'][0]
    c['moveClips']=[camera_move(start=.25,duration=1.25)]
    c['channels']=dict(position=[],target=[dict(id='resume',time=2.25,value=CAMERA['target']),dict(id='later',time=4.25,value={**CAMERA['target'],'x':2})],up=[],focalLength=[])
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    reloaded=CreationProjects(LocalProjects(store.local.repository)).snapshot(pid).editorDocuments[0]
    saved=reloaded.data.cameras[0].model_dump(mode='json')
    assert effective_pose(saved,2)['target']['x']==0
    assert effective_pose(saved,3.25)['target']['x']==1
    assert effective_pose(saved,4.25)['target']['x']==2
    before=stored_stage(store,pid,identity)
    bad=before.model_dump(mode='json');bad['data']['cameras'][0]['channels']['target'][0]['value']['x']=.1
    result=send(store,pid,'editor.save',session=session,versions=[ver('editor_document',before)],document=bad)
    assert result.status=='rejected' and result.issues[0].code=='camera_move_animation'
    assert stored_stage(store,pid,identity)==before


def test_editing_earlier_endpoint_requires_explicit_neighbor_alignment_in_one_atomic_save(project):
    from opendirector.domain.creation.camera_moves import endpoint,seam_details
    import copy
    store,pid,session=project;identity=uuid4()
    raw=director_document(pid,identity)
    first=camera_move(start=.125,duration=1.375)
    second=camera_move('next',start=1.5,duration=1.125,startingPose=endpoint(first))
    raw['data']['cameras'][0]['moveClips']=[first,second]
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    before=stored_stage(store,pid,identity)
    changed=copy.deepcopy(first);changed['parameters']['distance']=2
    rejected=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',before)],documentId=identity,cameraId='camera-1',clip=changed)
    assert rejected.status=='rejected' and '.next.position@1.5s' in rejected.issues[0].field
    assert stored_stage(store,pid,identity)==before
    document=before.model_dump(mode='json');camera=document['data']['cameras'][0];camera['moveClips'][0]=changed
    camera['moveClips'][1]=seam_details(camera)[0]['alignedClip']
    command=parse_command(dict(commandId=uuid4(),projectId=pid,type='editor.save',expectedVersions=[ver('editor_document',before)],payload=dict(document=document)))
    receipt=store.execute(command,session=session)
    assert receipt.status=='applied' and store.execute(command,session=session)==receipt
    after=stored_stage(store,pid,identity)
    assert after.data.cameras[0].channels==before.data.cameras[0].channels
    assert after.data.cameras[0].moveClips[1].start==1.5
    assert after.data.cameras[0].moveClips[1].parameters==before.data.cameras[0].moveClips[1].parameters
    stale=store.execute(command.model_copy(update={'commandId':uuid4()}),session=session)
    assert stale.status=='rejected' and stale.issues[0].code=='revision_conflict'
    assert send(store,pid,'history.undo',session=session,versions=[ver('editor_document',after)],targetCommandId=receipt.commandId).status=='applied'
    assert stored_stage(store,pid,identity).data==before.data


def test_preview_preserves_continuous_manual_suffix_and_reviews_discontinuous_suffix_replacement(project):
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    from pydantic import TypeAdapter
    store,pid,session=project;identity=uuid4()
    raw=director_document(pid,identity)
    camera=raw['data']['cameras'][0]
    camera['channels']=dict(position=[],target=[dict(id='resume',time=2.25,value=CAMERA['target']),dict(id='middle',time=3.25,value={**CAMERA['target'],'x':1}),dict(id='last',time=4.25,value={**CAMERA['target'],'x':3})],up=[],focalLength=[])
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    def preview(clip):
        return CreationCanvas(store).query_snapshot(TypeAdapter(Query).validate_python(dict(queryId=uuid4(),projectId=pid,type='director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=clip)))
    proposed=camera_move(start=.25,duration=1.25)
    good=preview(proposed)
    assert good['canApply'] and good['impact']['channels']==[]
    current=stored_stage(store,pid,identity);bad=current.model_dump(mode='json')
    bad['data']['cameras'][0]['channels']['target'][0]['value']['x']=.1
    assert send(store,pid,'editor.save',session=session,versions=[ver('editor_document',current)],document=bad).status=='applied'
    reviewed=preview(proposed)
    assert not reviewed['canApply'] and reviewed['reason']=='camera_move_animation'
    assert reviewed['impact']['channels']==['target']
    assert reviewed['impact']['affectedRange']==dict(start=0,end=6)
    assert reviewed['replacement']['canApply']
    assert any(s['kind']=='manual_anchor' and s['time']==2.25 and s['alignedClip'] is None for s in reviewed['seams'])
    current=stored_stage(store,pid,identity)
    result=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=proposed,replacementReview=reviewed['replacement']['review'])
    assert result.status=='applied'


def test_slow_up_suffix_resumes_without_pairwise_tolerance_hiding_authored_motion(project):
    from opendirector.domain.creation.camera_moves import effective_up
    store,pid,session=project;identity=uuid4()
    raw=director_document(pid,identity)
    c=raw['data']['cameras'][0]
    c['moveClips']=[camera_move(presetId='roll',start=.25,duration=1.25,parameters=dict(angle=0,baselineUp=dict(x=0,y=1,z=0)))]
    c['channels']=dict(position=[],target=[],focalLength=[],up=[dict(id=f'up-{i}',time=2+i*.1,value=dict(x=i*5e-7,y=1,z=0)) for i in range(21)])
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    saved=stored_stage(store,pid,identity).data.cameras[0].model_dump(mode='json')
    assert abs(effective_up(saved,4)['x']-1e-5)<1e-12


@pytest.mark.parametrize('target_x',[0,1])
def test_first_zero_time_angular_preview_matches_absolute_target_admission(project,target_x):
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    from pydantic import TypeAdapter
    store,pid,session=project;identity=uuid4()
    raw=director_document(pid,identity)
    raw['data']['cameras'][0]['pose']=dict(position=dict(x=0,y=0,z=10),target=dict(x=0,y=0,z=0),fov=45)
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    clip=camera_move('opening-pan',presetId='pan-right',start=0,duration=1,startingPose=dict(position=dict(x=1,y=0,z=10),target=dict(x=target_x,y=0,z=0),fov=45),parameters=dict(angle=30))
    preview=CreationCanvas(store).query_snapshot(TypeAdapter(Query).validate_python(dict(queryId=uuid4(),projectId=pid,type='director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=clip)))
    if target_x==0:
        assert preview['canApply'] and preview['seams']==[]
        chosen=clip
    else:
        assert not preview['canApply'] and preview['reason']=='camera_move_seam'
        assert len(preview['seams'])==1
        seam=preview['seams'][0]
        assert seam['channel']=='target' and seam['expected']==dict(x=0,y=0,z=0)
        chosen=seam['alignedClip']
    current=stored_stage(store,pid,identity)
    result=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=chosen)
    assert result.status=='applied'


def test_camera_move_conversion_materializes_owned_motion_and_undo_restores_recipe(project):
    from opendirector.domain.creation.camera_moves import effective_pose
    store,pid,session=project
    did=uuid4()
    raw=director_document(pid,did)
    raw['data']['cameras'][0]['moveClips']=[camera_move()]
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    before=stored_stage(store,pid,did)
    original=before.data.cameras[0].model_dump(mode='json')
    command=parse_command(dict(commandId=uuid4(),projectId=pid,type='director.cameraMove.convert',expectedVersions=[ver('editor_document',before)],payload=dict(documentId=did,cameraId='camera-1',clipId='push-1')))
    receipt=store.execute(command,session=session)
    assert receipt.status=='applied'
    assert store.execute(command,session=session)==receipt
    after=stored_stage(store,pid,did)
    camera=after.data.cameras[0].model_dump(mode='json')
    assert not camera.get('moveClips')
    assert len(camera['channels']['position'])>2
    assert camera['channels']['up']==original['channels']['up']
    assert camera['channels']['focalLength']==original['channels']['focalLength']
    for time in [0,.5,1,1.25,2,3,4,6]:
        assert all(abs(effective_pose(camera,time)[ch][a]-effective_pose(original,time)[ch][a])<1e-5 for ch in ('position','target') for a in ('x','y','z'))
    assert send(store,pid,'history.undo',session=session,versions=[ver('editor_document',after)],targetCommandId=receipt.commandId).status=='applied'
    restored=stored_stage(store,pid,did)
    assert restored.data.cameras==before.data.cameras


@pytest.mark.parametrize('preset,parameters',[
    ('push-in',dict(distance=2)),('pull-out',dict(distance=2)),
    ('lateral',dict(distance=2,direction='right',viewingPolicy='parallel-sightline')),
    ('rise',dict(distance=2,viewingPolicy='fixed-target')),('descend',dict(distance=2,viewingPolicy='parallel-sightline')),
    ('orbit',dict(center=dict(x=0,y=0,z=0),sweep=270,orbitDirection='clockwise')),
    ('half-arc',dict(center=dict(x=0,y=0,z=0),sweep=180,orbitDirection='counterclockwise')),
    ('spiral-rise',dict(center=dict(x=0,y=0,z=0),sweep=270,orbitDirection='clockwise',height=3)),
    ('pan-left',dict(angle=90)),('pan-right',dict(angle=90)),('tilt',dict(angle=45,tiltDirection='up')),
    ('roll',dict(angle=150,baselineUp=dict(x=0,y=1,z=0))),
    ('dolly-zoom',dict(distance=5,anchor=dict(x=0,y=0,z=0))),
])
def test_camera_move_conversion_preserves_every_supported_output_timestamp(project,preset,parameters):
    from math import hypot
    from opendirector.domain.creation.camera_moves import effective_pose,effective_up,controlled_channels
    store,pid,session=project;did=uuid4()
    raw=director_document(pid,did)
    pose=dict(position=dict(x=0,y=0,z=10),target=dict(x=0,y=0,z=0),fov=45,roll=.12)
    raw['data']['cameras'][0]['pose']=pose
    move=camera_move('bake',presetId=preset,startingPose=pose,parameters=parameters,start=.375,duration=2.125,easing=dict(kind='bezier',controlPoints=[.42,0,.58,1]))
    raw['data']['cameras'][0]['moveClips']=[move]
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    before=stored_stage(store,pid,did);original=before.data.cameras[0].model_dump(mode='json')
    receipt=send(store,pid,'director.cameraMove.convert',session=session,versions=[ver('editor_document',before)],documentId=did,cameraId='camera-1',clipId='bake')
    assert receipt.status=='applied',json.dumps(receipt.model_dump(mode='json'))
    after=stored_stage(store,pid,did);camera=after.data.cameras[0].model_dump(mode='json')
    reopened=CreationProjects(LocalProjects(store.local.repository)).snapshot(pid).editorDocuments[0]
    assert reopened.data.cameras==after.data.cameras
    assert camera['pose']==original['pose'] and not camera.get('moveClips')
    for channel in set(camera['channels'])-set(controlled_channels(move)):
        assert camera['channels'][channel]==original['channels'][channel]
    maxima=dict(position=0.,target=0.,up=0.,fov=0.)
    times=sorted({t/fps for fps in (24,25,30,50,60) for t in range(6*fps+1)}|{.375,2.5,.90625})
    for t in times:
        a,b=effective_pose(original,t),effective_pose(camera,t)
        for ch in ('position','target'):
            maxima[ch]=max(maxima[ch],hypot(*(a[ch][axis]-b[ch][axis] for axis in ('x','y','z'))))
        maxima['fov']=max(maxima['fov'],abs(a['fov']-b['fov']))
        ua,ub=effective_up(original,t),effective_up(camera,t);na,nb=hypot(*ua.values()),hypot(*ub.values())
        maxima['up']=max(maxima['up'],hypot(*(ua[x]/na-ub[x]/nb for x in ('x','y','z'))))
    assert maxima['position']<3e-5 and maxima['target']<3e-5 and maxima['fov']<3e-5 and maxima['up']<3e-7,maxima
    # Independent geometry: the orbit's linear halfway point is on the circle,
    # not the chord between endpoints; symmetric easing has halfway progress .5.
    if preset=='half-arc':
        mid=effective_pose(camera,.375+2.125/2)['position']
        assert mid['x']==pytest.approx(-10,abs=3e-5) and mid['z']==pytest.approx(0,abs=3e-5)
    # Save raw fixtures for cross-runtime/renderer validation, outside the repo.
    import os
    if directory:=os.environ.get('CAMERA_CONVERSION_FIXTURES'):
        from pathlib import Path
        Path(directory).mkdir(parents=True,exist_ok=True)
        Path(directory,f'{preset}.json').write_text(json.dumps(dict(before=before.data.model_dump(mode='json'),after=after.data.model_dump(mode='json'),maxima=maxima,times=times)))


def test_converted_later_move_releases_prior_hold_preserves_preroll_and_remains_editable(project):
    from opendirector.domain.creation.camera_moves import effective_pose,endpoint
    store,pid,session=project;did=uuid4()
    raw=director_document(pid,did)
    first=camera_move('first',start=1,duration=1)
    second=camera_move('second',start=3,duration=1,startingPose=endpoint(first))
    raw['data']['cameras'][0]['moveClips']=[first,second]
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    before=stored_stage(store,pid,did);original=before.data.cameras[0].model_dump(mode='json')
    receipt=send(store,pid,'director.cameraMove.convert',session=session,versions=[ver('editor_document',before)],documentId=did,cameraId='camera-1',clipId='second')
    assert receipt.status=='applied'
    after=stored_stage(store,pid,did);converted=after.data.cameras[0].model_dump(mode='json')
    assert converted['moveClips']==original['moveClips'][:1]
    for i in range(601):
        t=i/100
        assert all(abs(effective_pose(original,t)[ch][a]-effective_pose(converted,t)[ch][a])<3e-5 for ch in ('position','target') for a in ('x','y','z'))
    edited=after.model_dump(mode='json')
    keys=edited['data']['cameras'][0]['channels']['position']
    end=next(k for k in keys if k['time']==4)
    end['value']['x']+=.25
    assert send(store,pid,'editor.save',session=session,versions=[ver('editor_document',after)],document=edited).status=='applied'
    camera=stored_stage(store,pid,did).data.cameras[0].model_dump(mode='json')
    assert effective_pose(camera,4)['position']['x']==end['value']['x']
    assert camera['moveClips']==original['moveClips'][:1]


@pytest.mark.parametrize('channel',['position','target','up','focalLength'])
def test_conversion_preserves_authentic_incoming_bezier_segment(project,channel):
    from opendirector.domain.creation.camera_moves import sample_channel
    store,pid,session=project;did=uuid4();raw=director_document(pid,did)
    camera=raw['data']['cameras'][0]
    pose=dict(position=dict(x=0,y=0,z=10),target=dict(x=0,y=0,z=0),fov=45)
    camera['pose']=pose
    camera['channels']=dict(position=[],target=[],up=[],focalLength=[])
    end=45 if channel=='focalLength' else dict(x=0,y=3,z=0) if channel=='up' else pose[channel]
    start=30 if channel=='focalLength' else dict(x=.5,y=2,z=0) if channel=='up' else {**end,'x':end['x']+1}
    camera['channels'][channel]=[dict(id='pre',time=0,value=start,transition=dict(kind='bezier',controlPoints=[.2,.8,.7,.9])),dict(id='join',time=1,value=end)]
    preset='roll' if channel=='up' else 'dolly-zoom' if channel=='focalLength' else 'push-in'
    parameters=dict(angle=90,baselineUp=end) if channel=='up' else dict(distance=2,anchor=pose['target']) if channel=='focalLength' else dict(distance=2)
    camera['moveClips']=[camera_move('bake',start=1,duration=2,startingPose=pose,presetId=preset,parameters=parameters)]
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    before=stored_stage(store,pid,did);a=before.data.cameras[0].model_dump(mode='json')
    receipt=send(store,pid,'director.cameraMove.convert',session=session,versions=[ver('editor_document',before)],documentId=did,cameraId='camera-1',clipId='bake')
    assert receipt.status=='applied',receipt
    b=stored_stage(store,pid,did).data.cameras[0].model_dump(mode='json')
    for i in range(101):
        t=i/100
        x,y=sample_channel(a,channel,t),sample_channel(b,channel,t)
        assert abs(x-y)<1e-8 if channel=='focalLength' else all(abs(x[axis]-y[axis])<1e-8 for axis in ('x','y','z'))


@pytest.mark.parametrize('preset',['roll','dolly-zoom'])
def test_conversion_releases_each_owned_channel_after_an_earlier_recipe_and_keeps_manual_suffix(project,preset):
    from math import hypot
    from opendirector.domain.creation.camera_moves import effective_pose,effective_up,endpoint,roll_up
    store,pid,session=project;did=uuid4();raw=director_document(pid,did)
    pose=dict(position=dict(x=0,y=0,z=10),target=dict(x=0,y=0,z=0),fov=45)
    camera=raw['data']['cameras'][0];camera['pose']=pose
    parameters=dict(angle=30,baselineUp=dict(x=0,y=1,z=0)) if preset=='roll' else dict(distance=1,anchor=pose['target'])
    first=camera_move('first',presetId=preset,startingPose=pose,start=.5,duration=1,parameters=parameters)
    second=camera_move('second',presetId=preset,startingPose=endpoint(first),start=2.5,duration=1,parameters={**parameters,**(dict(baselineUp=roll_up(first,1,pose)) if preset=='roll' else {})})
    camera['moveClips']=[first,second];camera['channels']=dict(position=[],target=[],up=[],focalLength=[])
    held=effective_up(camera,4) if preset=='roll' else effective_pose(camera,4)
    if preset=='roll':
        camera['channels']['up']=[dict(id='resume',time=4,value=held),dict(id='later',time=6,value=dict(x=-.8,y=.5,z=.1))]
        # A varying view axis exercises roll even during its endpoint hold.
        camera['channels']['position']=[dict(id='view0',time=0,value=pose['position']),dict(id='view6',time=6,value=dict(x=1,y=0,z=10))]
        second['parameters']['baselineUp']=effective_up({**camera,'moveClips':[first],'channels':{**camera['channels'],'up':[]}},2.5)
        camera['channels']['up'][0]['value']=effective_up({**camera,'channels':{**camera['channels'],'up':[]}},4)
    else:
        for ch in ('position','target','focalLength'):
            value=held['fov' if ch=='focalLength' else ch]
            later=value-5 if ch=='focalLength' else {**value,'x':value['x']+.5}
            camera['channels'][ch]=[dict(id=f'{ch}-resume',time=4,value=value),dict(id=f'{ch}-later',time=6,value=later)]
    for ch in ('up',) if preset=='roll' else ('position','target','focalLength'):
        camera['channels'][ch][0].update(manualBoundary=True,holdIncoming=True)
        camera['channels'][ch].insert(0,dict(id=f'{ch}-baseline',time=0,value=dict(x=0,y=1,z=0) if ch=='up' else pose['fov' if ch=='focalLength' else ch]))
    created=send(store,pid,'editor.create',session=session,document=raw)
    assert created.status=='applied',created
    before=stored_stage(store,pid,did);a=before.data.cameras[0].model_dump(mode='json')
    receipt=send(store,pid,'director.cameraMove.convert',session=session,versions=[ver('editor_document',before)],documentId=did,cameraId='camera-1',clipId='second')
    assert receipt.status=='applied',receipt
    after=stored_stage(store,pid,did);b=after.data.cameras[0].model_dump(mode='json')
    assert b['moveClips']==a['moveClips'][:1]
    for fps in (24,25,30,50,60):
        for i in range(fps*6+1):
            t=i/fps;pa,pb=effective_pose(a,t),effective_pose(b,t)
            assert all(abs(pa[ch][x]-pb[ch][x])<3e-5 for ch in ('position','target') for x in ('x','y','z'))
            assert abs(pa['fov']-pb['fov'])<3e-5
            ua,ub=effective_up(a,t),effective_up(b,t);na,nb=hypot(*ua.values()),hypot(*ub.values())
            assert hypot(*(ua[x]/na-ub[x]/nb for x in ('x','y','z')))<3e-7
    assert send(store,pid,'history.undo',session=session,versions=[ver('editor_document',after)],targetCommandId=receipt.commandId).status=='applied'
    assert stored_stage(store,pid,did).data.cameras==before.data.cameras


def test_conversion_has_version_lock_replay_and_batch_rollback_guards(project):
    store,pid,session=project;did=uuid4();item_id=uuid4();raw=director_document(pid,did)
    raw['data']['cameras'][0]['moveClips']=[camera_move()]
    assert send(store,pid,'creation.batch',session=session,operations=[dict(type='editor.create',payload=dict(document=raw)),dict(type='canvas.show',payload=dict(item=dict(id=item_id,projectId=pid,kind='external',title='Stage',binding=dict(role='editor',objectRef=dict(id=did,kind='director')))))]).status=='applied'
    before=stored_stage(store,pid,did)
    payload=dict(documentId=did,cameraId='camera-1',clipId='push-1')
    failed=send(store,pid,'creation.batch',session=session,versions=[ver('editor_document',before)],operations=[dict(type='director.cameraMove.convert',payload=payload),dict(type='director.cameraMove.delete',payload={**payload,'clipId':'missing'})])
    assert failed.status=='rejected' and stored_stage(store,pid,did)==before
    command=parse_command(dict(commandId=uuid4(),projectId=pid,type='director.cameraMove.convert',expectedVersions=[ver('editor_document',before)],payload=payload))
    with pytest.raises(ProjectError):store.execute(command,session=str(uuid4()))
    item=next(i for i in store.snapshot(pid).canvasItems if i.id==item_id)
    assert send(store,pid,'canvas.update',session=session,versions=[ver('canvas_item',item)],itemId=item_id,locked=True).status=='applied'
    receipt=store.execute(command,session=session)
    assert receipt.status=='rejected' and receipt.issues[0].code=='role_restricted'
    assert stored_stage(store,pid,did)==before
    item=next(i for i in store.snapshot(pid).canvasItems if i.id==item_id)
    assert send(store,pid,'canvas.update',session=session,versions=[ver('canvas_item',item)],itemId=item_id,locked=False).status=='applied'
    # Replaying a rejected operation retains its original receipt too.
    assert store.execute(command,session=session)==receipt
    applied=store.execute(command.model_copy(update={'commandId':uuid4()}),session=session)
    assert applied.status=='applied'
    stale=store.execute(command.model_copy(update={'commandId':uuid4()}),session=session)
    assert stale.status=='rejected' and stale.issues[0].code=='revision_conflict'
    changed=command.model_dump(mode='json');changed['payload']['clipId']='different'
    with pytest.raises(ProjectError):store.execute(parse_command(changed),session=session)


def test_conversion_precision_refusal_preserves_authoritative_project(project):
    store,pid,session=project;did=uuid4();raw=director_document(pid,did)
    pose=dict(position=dict(x=0,y=0,z=1e12),target=dict(x=0,y=0,z=0),fov=45)
    raw['data']['cameras'][0].update(pose=pose,moveClips=[camera_move('huge',presetId='orbit',startingPose=pose,parameters=dict(center=pose['target'],sweep=270,orbitDirection='clockwise'),easing=dict(kind='bezier',controlPoints=[.42,0,.58,1]))])
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    before=store.snapshot(pid);current=stored_stage(store,pid,did)
    receipt=send(store,pid,'director.cameraMove.convert',session=session,versions=[ver('editor_document',current)],documentId=did,cameraId='camera-1',clipId='huge')
    assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_conversion_precision'
    assert store.snapshot(pid)==before


def test_conversion_undo_refuses_later_committed_key_changes_without_partial_restoration(project):
    store,pid,session=project;did=uuid4();raw=director_document(pid,did)
    raw['data']['cameras'][0]['moveClips']=[camera_move()]
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    before=stored_stage(store,pid,did)
    receipt=send(store,pid,'director.cameraMove.convert',session=session,versions=[ver('editor_document',before)],documentId=did,cameraId='camera-1',clipId='push-1')
    assert receipt.status=='applied'
    converted=stored_stage(store,pid,did);changed=converted.model_dump(mode='json')
    changed['data']['cameras'][0]['channels']['position'][-1]['value']['x']+=1
    assert send(store,pid,'editor.save',session=session,versions=[ver('editor_document',converted)],document=changed).status=='applied'
    edited=stored_stage(store,pid,did)
    for basis in (converted,edited):
        failed=send(store,pid,'history.undo',session=session,versions=[ver('editor_document',basis)],targetCommandId=receipt.commandId)
        assert failed.status=='rejected' and failed.issues[0].code=='revision_conflict'
        assert stored_stage(store,pid,did)==edited


def test_camera_move_lost_response_reconciles_original_receipt_after_later_edit_and_disk_reopen(project):
    """The accepted operation stays historical evidence, not the latest camera state."""
    from opendirector.domain.creation.camera_moves import effective_pose
    store, pid, session = project
    identity = uuid4()
    assert send(store, pid, 'editor.create', session=session,
                document=director_document(pid, identity)).status == 'applied'
    initial = stored_stage(store, pid, identity)
    operation = parse_command(dict(
        commandId=uuid4(), projectId=pid, type='director.cameraMove.put',
        expectedVersions=[ver('editor_document', initial)],
        payload=dict(documentId=identity, cameraId='camera-1', clip=camera_move())))
    original_receipt = store.execute(operation, session=session)
    accepted = stored_stage(store, pid, identity)
    # The response is lost, and an Agent has already changed this same logical clip.
    edited = send(store, pid, 'director.cameraMove.put', session=session,
                  versions=[ver('editor_document', accepted)], documentId=identity,
                  cameraId='camera-1', clip=camera_move(parameters=dict(distance=2)))
    assert edited.status == 'applied'
    latest = store.snapshot(pid)
    reopened = CreationProjects(LocalProjects(store.local.repository))
    assert reopened.receipt(pid, operation.commandId) == original_receipt
    assert reopened.execute(operation, session=session) == original_receipt
    assert reopened.snapshot(pid) == latest
    camera = stored_stage(reopened, pid, identity).data.cameras[0]
    assert [(clip.id, clip.algorithmVersion, clip.parameters.distance) for clip in camera.moveClips] == [('push-1', 1, 2)]
    samples = [effective_pose(camera.model_dump(mode='json'), time) for time in (0, 1, 1.5, 2, 3, 5)]
    changes = reopened.changes(pid, after=original_receipt.eventCursor)
    assert any(event.cursor == edited.eventCursor for event in changes['events'])
    assert send(reopened, pid, 'history.undo', session=session,
                versions=[ver('editor_document', stored_stage(reopened, pid, identity))],
                targetCommandId=edited.commandId).status == 'applied'
    restored = stored_stage(reopened, pid, identity)
    assert restored.data.cameras == accepted.data.cameras
    assert send(reopened, pid, 'history.redo', session=session,
                versions=[ver('editor_document', restored)], targetCommandId=edited.commandId).status == 'applied'
    final = CreationProjects(LocalProjects(store.local.repository))
    camera = stored_stage(final, pid, identity).data.cameras[0]
    assert [effective_pose(camera.model_dump(mode='json'), time) for time in (0, 1, 1.5, 2, 3, 5)] == samples
    assert final.receipt(pid, operation.commandId) == original_receipt

@pytest.mark.parametrize('kind', ['director.duration.set', 'editor.save', 'director.apply'])
def test_duration_rejection_identifies_every_out_of_bounds_move_without_partial_write(project, kind):
    from copy import deepcopy
    store,pid,session=project; identity=uuid4(); raw=director_document(pid,identity)
    raw['data']['cameras'][0]['moveClips']=[camera_move('opening', start=1,duration=2)]
    other=deepcopy(raw['data']['cameras'][0]);other['id']='camera-2'
    other['moveClips']=[camera_move('closing',start=4,duration=1)]
    raw['data']['cameras'].append(other)
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    before=stored_stage(store,pid,identity)
    proposed=before.model_dump(mode='json');proposed['data']['duration']=2
    payload=dict(documentId=identity,duration=2) if kind=='director.duration.set' else dict(document=proposed)
    rejected=send(store,pid,kind,session=session,versions=[ver('editor_document',before)],**payload)
    assert rejected.status=='rejected' and rejected.issues[0].code=='camera_move_timing'
    assert rejected.issues[0].model_dump(mode='json')['cameraMoveConflicts']==[
        dict(cameraId='camera-1',clipId='opening'),dict(cameraId='camera-2',clipId='closing')]
    assert stored_stage(store,pid,identity)==before
    assert stored_stage(CreationProjects(LocalProjects(store.local.repository)),pid,identity)==before

@pytest.mark.parametrize('source', ['ui', 'agent'])
@pytest.mark.parametrize('language', ['en-US', 'zh-CN'])
def test_related_camera_edits_share_atomic_dependencies_and_explicit_duration_companions(tmp_path, source, language):
    from copy import deepcopy
    from fastapi.testclient import TestClient
    from opendirector.agent.tools import AgentTools
    from opendirector_api.main import create_app
    async def journey():
        local=LocalProjects(tmp_path);store=CreationProjects(local);pid=uuid4();identity=uuid4();session=str(uuid4())
        send(store,pid,'project.create',name='Lifecycle');store.open(pid,session)
        raw=director_document(pid,identity)
        raw['data']['cameras'][0]['moveClips']=[camera_move('opening',start=1,duration=2)]
        other=deepcopy(raw['data']['cameras'][0]);other['id']='camera-2';other['name']='B'
        other['moveClips']=[camera_move('closing',start=4,duration=1)]
        raw['data']['cameras'].append(other)
        raw['data']['shots']=[dict(id='a1',cameraId='camera-1',start=0,duration=1),dict(id='b',cameraId='camera-2',start=1,duration=1),dict(id='a2',cameraId='camera-1',start=2,duration=1)]
        assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
        http=TestClient(create_app(local),headers={'X-OpenDirector-Request':'1','X-OpenDirector-Session':session,'Accept-Language':language})
        tools=AgentTools(store,None,None)
        async def write(kind,**payload):
            before=stored_stage(store,pid,identity)
            cmd=dict(type=kind,expectedVersions=[dict(objectType='editor_document',id=str(identity),revision=before.revision)],payload=payload)
            if source=='agent':return await tools.execute(pid,uuid4(),session,'lifecycle','execute_command',cmd,[],None)
            response=http.post(f'/api/creation/projects/{pid}/commands',json=dict(commandId=str(uuid4()),projectId=str(pid),**cmd))
            assert response.status_code==200,response.text
            return response.json()
        original=stored_stage(store,pid,identity)
        renamed=original.model_dump(mode='json');renamed['data']['cameras'][0]['name']='Renamed'
        assert (await write('editor.save',document=renamed))['status']=='applied'
        saved=stored_stage(store,pid,identity)
        assert saved.data.cameras[0].moveClips==original.data.cameras[0].moveClips
        assert (await write('director.storyboard.reorder',documentId=str(identity),blockIds=['a2','b','a1']))['status']=='applied'
        assert (await write('director.storyboard.resize',documentId=str(identity),blockId='b',duration=2))['status']=='applied'
        cuts=stored_stage(store,pid,identity)
        assert [c.moveClips for c in cuts.data.cameras]==[c.moveClips for c in original.data.cameras]
        # Existing Storyboard minimum remains four seconds; the five-second move
        # must reject rather than extending duration to accommodate itself.
        rejected=await write('director.duration.set',documentId=str(identity),duration=2)
        assert rejected['status']=='rejected'
        assert rejected['issues'][0]['cameraMoveConflicts']==[dict(cameraId='camera-2',clipId='closing')]
        if source=='ui':
            assert ('keep the move' if language=='en-US' else '不得超过') in rejected['issues'][0]['message']
            assert 'camera-2/closing' in rejected['issues'][0]['message']
        assert stored_stage(store,pid,identity)==cuts
        # Explicit adjustment first, then shortening, is one undoable transaction.
        companion=await write('creation.batch',operations=[
            dict(type='director.cameraMove.retime',payload=dict(documentId=str(identity),cameraId='camera-2',clipId='closing',edge='move',time=3,snapToFrame=False)),
            dict(type='director.duration.set',payload=dict(documentId=str(identity),duration=2))])
        assert companion['status']=='applied',companion
        adjusted=stored_stage(store,pid,identity)
        assert adjusted.data.duration==4 and adjusted.data.cameras[1].moveClips[0].start==3
        assert (await write('history.undo',targetCommandId=companion['commandId']))['status']=='applied'
        assert stored_stage(store,pid,identity).data==cuts.data
        before_delete=stored_stage(store,pid,identity)
        deletion=await write('director.camera.delete',documentId=str(identity),cameraId='camera-1')
        assert deletion['status']=='applied'
        after=stored_stage(store,pid,identity)
        assert [c.id for c in after.data.cameras]==['camera-2']
        assert [c.moveClips for c in after.data.cameras]==[before_delete.data.cameras[1].moveClips]
        assert [(s.id,s.cameraId,s.start,s.duration) for s in after.data.shots]==[('b','camera-2',0,2)]
        assert (await write('history.undo',targetCommandId=deletion['commandId']))['status']=='applied'
        restored=stored_stage(store,pid,identity)
        assert restored.data==before_delete.data
        assert stored_stage(CreationProjects(LocalProjects(local.repository)),pid,identity)==restored
        assert (await write('history.redo',targetCommandId=deletion['commandId']))['status']=='applied'
        assert stored_stage(store,pid,identity).data==after.data
    asyncio.run(journey())

def test_duration_rejection_retains_many_long_conflict_identities_in_a_bounded_receipt(project):
    from copy import deepcopy
    from fastapi.testclient import TestClient
    from opendirector_api.main import create_app
    store,pid,session=project;identity=uuid4();raw=director_document(pid,identity)
    template=raw['data']['cameras'][0];raw['data']['cameras']=[]
    expected=[]
    for index in range(20):
        camera=deepcopy(template);camera['id']=f'camera-{index}-'+('c'*60)
        clip_id=f'move-{index}-'+('m'*60)
        camera['moveClips']=[camera_move(clip_id,start=4,duration=1)]
        raw['data']['cameras'].append(camera);expected.append(dict(cameraId=camera['id'],clipId=clip_id))
    raw['data']['activeCameraId']=raw['data']['cameras'][0]['id']
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    before=stored_stage(store,pid,identity)
    with TestClient(create_app(store.local),headers={'X-OpenDirector-Request':'1','X-OpenDirector-Session':session,'Accept-Language':'en-US'}) as http:
        response=http.post(f'/api/creation/projects/{pid}/commands',json=dict(commandId=str(uuid4()),projectId=str(pid),type='director.duration.set',expectedVersions=[dict(objectType='editor_document',id=str(identity),revision=before.revision)],payload=dict(documentId=str(identity),duration=2)))
        assert response.status_code==200,response.text
        receipt=response.json();assert receipt['status']=='rejected'
        assert receipt['issues'][0]['code']=='camera_move_timing'
        assert receipt['issues'][0]['cameraMoveConflicts']==expected
        assert len(receipt['issues'][0]['message'])<=500
    assert stored_stage(store,pid,identity)==before


@pytest.mark.parametrize('preset', ['orbit', 'half-arc'])
def test_orbit_orientation_rejects_interior_collinearity_in_preview_put_and_save(project, preset):
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    from pydantic import TypeAdapter
    store, pid, session = project
    identity = uuid4()
    document = director_document(pid, identity)
    pose = dict(position=dict(x=0, y=2, z=10), target=dict(x=0, y=2, z=0), fov=45)
    camera = document['data']['cameras'][0]
    camera['pose'] = pose
    camera['channels'] = dict(position=[], target=[], focalLength=[], up=[dict(id='up', time=0, value=dict(x=1, y=0, z=0))])
    assert send(store, pid, 'editor.create', session=session, document=document).status == 'applied'
    current = stored_stage(store, pid, identity)
    before = store.snapshot(pid)
    clip = camera_move(presetId=preset, startingPose=pose, parameters=dict(center=dict(x=0, y=0, z=0), orbitDirection='clockwise', sweep=180))
    preview = CreationCanvas(store).query_snapshot(TypeAdapter(Query).validate_python(dict(
        queryId=uuid4(), projectId=pid, type='director.cameraMove.preview', objectId=identity, cameraId='camera-1', clip=clip)))
    # Both endpoints look along Z; halfway the sightline and horizontal up coincide.
    assert not preview['canApply'] and preview['reason'] == 'camera_move_geometry'
    rejected = send(store, pid, 'director.cameraMove.put', session=session, versions=[ver('editor_document', current)], documentId=identity, cameraId='camera-1', clip=clip)
    assert rejected.status == 'rejected' and rejected.issues[0].code == 'camera_move_geometry'
    changed = current.model_dump(mode='json')
    changed['data']['cameras'][0]['moveClips'] = [clip]
    rejected = send(store, pid, 'editor.save', session=session, versions=[ver('editor_document', current)], document=changed)
    assert rejected.status == 'rejected' and rejected.issues[0].code == 'camera_move_geometry'
    assert store.snapshot(pid) == before


@pytest.mark.parametrize('preset,position,up,parameters', [
    ('rise', dict(x=0,y=-1,z=1), dict(x=0,y=0,z=1), dict(distance=2,viewingPolicy='fixed-target')),
    ('descend', dict(x=0,y=1,z=1), dict(x=0,y=0,z=1), dict(distance=2,viewingPolicy='fixed-target')),
    ('lateral', dict(x=0,y=0,z=1), dict(x=1,y=0,z=1), dict(distance=2,viewingPolicy='fixed-target',direction='right')),
])
def test_straight_fixed_target_rejects_interior_orientation_without_partial_write(project, preset, position, up, parameters):
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    from pydantic import TypeAdapter
    store,pid,session=project;identity=uuid4();raw=director_document(pid,identity)
    pose=dict(position=position,target=dict(x=0,y=0,z=0),fov=45)
    raw['data']['cameras'][0].update(pose=pose,channels=dict(position=[],target=[],focalLength=[],up=[dict(id='up',time=0,value=up)]))
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    current=stored_stage(store,pid,identity);before=store.snapshot(pid)
    clip=camera_move(presetId=preset,startingPose=pose,parameters=parameters)
    checked=CreationCanvas(store).query_snapshot(TypeAdapter(Query).validate_python(dict(queryId=uuid4(),projectId=pid,type='director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=clip)))
    assert not checked['canApply'] and checked['reason']=='camera_move_geometry'
    rejected=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip)
    assert rejected.status=='rejected' and rejected.issues[0].code=='camera_move_geometry'
    changed=current.model_dump(mode='json');changed['data']['cameras'][0]['moveClips']=[clip]
    rejected=send(store,pid,'editor.save',session=session,versions=[ver('editor_document',current)],document=changed)
    assert rejected.status=='rejected' and rejected.issues[0].code=='camera_move_geometry'
    assert store.snapshot(pid)==before


@pytest.mark.parametrize('preset', ['push-in','pull-out','lateral','rise','descend','orbit','half-arc','spiral-rise'])
def test_agent_orientation_admission_includes_animated_up_endpoint_holds_and_positive_scales(project,preset):
    from opendirector.agent.tools import AgentTools
    store,pid,session=project;identity=uuid4();raw=director_document(pid,identity)
    pose=dict(position=dict(x=0,y=0,z=10),target=dict(x=0,y=0,z=0),fov=45)
    camera=raw['data']['cameras'][0];camera['pose']=pose
    camera['channels']=dict(position=[],target=[],focalLength=[],up=[dict(id='a',time=4,value=dict(x=0,y=1,z=1)),dict(id='b',time=6,value=dict(x=0,y=-1,z=1))])
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    current=stored_stage(store,pid,identity);before=store.snapshot(pid)
    parameters=dict(distance=1,viewingPolicy='parallel-sightline',direction='right',center=dict(x=0,y=0,z=0),orbitDirection='clockwise',sweep=180,height=1)
    clip=camera_move(presetId=preset,startingPose=pose,parameters=parameters)
    tools=AgentTools(store,None,None)
    async def journey():
        checked=await tools.execute(pid,uuid4(),session,'preview','query',dict(type='director.cameraMove.preview',objectId=str(identity),cameraId='camera-1',clip=clip),[],None)
        assert not checked['canApply'] and checked['reason']=='camera_move_geometry'
        rejected=await tools.execute(pid,uuid4(),session,'submit','execute_command',dict(type='director.cameraMove.put',expectedVersions=[ver('editor_document',current)|dict(id=str(identity))],payload=dict(documentId=str(identity),cameraId='camera-1',clip=clip)),[],None)
        assert rejected['status']=='rejected' and rejected['issues'][0]['code']=='camera_move_geometry'
    asyncio.run(journey())
    assert store.snapshot(pid)==before
    changed=current.model_dump(mode='json')
    changed['data']['cameras'][0]['channels']['up']=[dict(id='a',time=0,value=dict(x=0,y=1,z=0)),dict(id='b',time=6,value=dict(x=0,y=1e308,z=0))]
    assert send(store,pid,'editor.save',session=session,versions=[ver('editor_document',current)],document=changed).status=='applied'
    current=stored_stage(store,pid,identity)
    assert send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip).status=='applied'


@pytest.mark.parametrize('preset',['orbit','half-arc','spiral-rise'])
def test_orbit_animated_up_magnitude_cannot_conceal_near_collinearity(project,preset):
    store,pid,session=project;identity=uuid4();raw=director_document(pid,identity)
    pose=dict(position=dict(x=0,y=0,z=10),target=dict(x=0,y=0,z=0),fov=45)
    raw['data']['cameras'][0].update(pose=pose,channels=dict(position=[],target=[],focalLength=[],up=[dict(id='a',time=0,value=dict(x=0,y=1,z=1e308)),dict(id='b',time=6,value=dict(x=0,y=2,z=1e308))]))
    assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
    current=stored_stage(store,pid,identity);before=store.snapshot(pid)
    clip=camera_move(presetId=preset,startingPose=pose,parameters=dict(center=dict(x=0,y=0,z=0),orbitDirection='clockwise',sweep=180,height=1))
    rejected=send(store,pid,'director.cameraMove.put',session=session,versions=[ver('editor_document',current)],documentId=identity,cameraId='camera-1',clip=clip)
    assert rejected.status=='rejected' and rejected.issues[0].code=='camera_move_geometry'
    assert store.snapshot(pid)==before


def test_ui_camera_move_contract_matches_public_agent_catalog(project):
    """Generated UI metadata must expose the same choices as agent queries."""
    from pathlib import Path
    from opendirector.application.creation_canvas import CreationCanvas
    from opendirector.domain.creation.commands import Query
    from pydantic import TypeAdapter
    store, pid, _ = project
    query = TypeAdapter(Query).validate_python(dict(
        queryId=uuid4(), projectId=pid, type='director.cameraMove.presets'))
    catalog = CreationCanvas(store).query_snapshot(query)
    contract = Path(__file__).resolve().parents[1] / 'src/contracts/cameraMovePresets.json'
    assert json.loads(contract.read_text()) == list(catalog)
    dolly = next(p for p in catalog if p['id'] == 'dolly-zoom')
    assert dolly['parameters']['distance']['minMagnitude'] == .001
