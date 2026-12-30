import asyncio
from copy import deepcopy
import json
from pathlib import Path
from uuid import uuid4

import pytest
from project_paths import project_dir
from pydantic import TypeAdapter, ValidationError

from opendirector.agent.tools import AgentTools
from opendirector.application.creation.creation_canvas import CreationCanvas
from opendirector.domain.creation.camera_moves import (
    CAMERA_MOVE_PRESETS, animation_impact, controlled_channels, effective_pose, effective_roll,
    endpoint, replace_animation, sample_channel, seam_details,
)
from opendirector.domain.creation.commands import Query, parse_command
from opendirector.domain.creation.project import ProjectSnapshot
from opendirector.domain.creation.validation import ContractError
from opendirector.domain.projects import ProjectError
from opendirector.domain.creation.editors import DirectorData, DirectorDocument, DirectorDocumentWrite
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects


@pytest.fixture
def project(tmp_path):
    store = CreationProjects(LocalProjects(tmp_path))
    pid, session = open_project(store, 'Unified')
    return store, pid, session


def open_project(store, name):
    pid = uuid4()
    assert send(store, pid, 'project.create', name=name).status == 'applied'
    session = str(uuid4())
    store.open(pid, session)
    return pid, session


def reopen_store(store):
    return CreationProjects(LocalProjects(store.local.repository))


def send(store, project_id, kind, *, session=None, versions=(), **payload):
    command = parse_command(dict(commandId=uuid4(), projectId=project_id, type=kind,
                                expectedVersions=versions, payload=payload))
    return store.execute(command, session=session)


def ver(kind, obj):
    return dict(objectType=kind, id=obj.id, revision=obj.revision)


def create_document(project, document):
    store, pid, session = project
    assert send(store, pid, 'editor.create', session=session, document=document).status == 'applied'


def document_command(pid, kind, current, *, command_id=None, **payload):
    return parse_command(dict(commandId=command_id or uuid4(), projectId=pid, type=kind,
                              expectedVersions=[ver('editor_document', current)], payload=payload))


def move_command(pid, current, document_id, clip, **options):
    return document_command(pid, 'director.cameraMove.put', current, documentId=document_id,
                            cameraId='camera-1', clip=clip, **options)


def edit_document(project, kind, current, **payload):
    store, pid, session = project
    return store.execute(document_command(pid, kind, current, **payload), session=session)


def put_move(project, current, document_id, clip, **options):
    return edit_document(project, 'director.cameraMove.put', current,
                         documentId=document_id, cameraId='camera-1', clip=clip, **options)


def stage_query(pid, kind, **values):
    return TypeAdapter(Query).validate_python(dict(queryId=uuid4(), projectId=pid, type=kind, **values))


def preview_move(store, pid, document_id, clip, **options):
    query = stage_query(pid, 'director.cameraMove.preview', objectId=document_id,
                        cameraId='camera-1', clip=clip, **options)
    return CreationCanvas(store).query_snapshot(query)


def http_client(local, session, language=None):
    from fastapi.testclient import TestClient
    from opendirector_api.main import create_app

    headers = {'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': session}
    if language is not None:
        headers['Accept-Language'] = language
    return TestClient(create_app(local), headers=headers)


CAMERA = dict(position=dict(x=5, y=3.5, z=7), target=dict(x=0, y=1, z=0), fov=45)
TRANSFORM = dict(position=dict(x=0, y=0, z=0), rotation=dict(x=0, y=0, z=0), scale=dict(x=1, y=1, z=1))


def director_document(project_id, document_id, *, camera_name='Camera 1',
                      camera_keyframes=(), object_keyframes=()):
    return dict(id=document_id, projectId=project_id, revision=1, kind='director', inputConnections=[], data=dict(
        background='#151923', grid=True, duration=6, aspectRatio='16:9',
        activeCameraId='camera-1', cameraSource='camera', shots=[],
        cameras=[dict(id='camera-1', name=camera_name, pose=deepcopy(CAMERA), keyframes=list(camera_keyframes))],
        objects=[dict(id='actor', kind='person', name='Actor', color='#a09af9', motionClips=[],
                      keyframes=list(object_keyframes), **TRANSFORM)]))


def front_pose(*, fov=45, **options):
    return dict(position=dict(x=0, y=0, z=10), target=dict(x=0, y=0, z=0), fov=fov, **options)


def new_director_document(pid):
    identity = uuid4()
    return identity, director_document(pid, identity)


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
        'roll': [dict(id='u', time=2, value=0.4)],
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
    document_id, item_id = create_director_stage(store, pid, session)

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
    saved = edit_document(project, 'director.apply', document, document=saved_document)
    assert saved.status == 'applied', saved
    saved_item, edited = stage()
    assert saved_item.id == item.id and edited.id == document.id
    assert edited.revision == 2 and edited.data.cameras[0].name == '验收机位'
    assert edited.data.fps == 60
    assert [f.time for f in edited.data.cameras[0].keyframes] == [6]
    assert [f.time for f in edited.data.objects[0].keyframes] == [6]
    assert edited.data.objects[0].id == document.data.objects[0].id

    assert edit_document(project, 'history.undo', edited, targetCommandId=saved.commandId).status == 'applied'
    undo_item, undo_document = stage()
    assert (undo_item.id, undo_document.id) == (item.id, document.id)
    assert undo_document.revision == 3 and undo_document.data == document.data
    assert undo_item.binding == item.binding

    assert edit_document(project, 'history.redo', undo_document, targetCommandId=saved.commandId).status == 'applied'
    redo_item, redo_document = stage()
    assert (redo_item.id, redo_document.id) == (item.id, document.id)
    assert redo_document.revision == 4 and redo_document.data == edited.data
    assert redo_item.binding == item.binding

    reloaded = reopen_store(store)
    reopen_item, reopen_document = stage(reloaded)
    assert reopen_item == redo_item and reopen_document == redo_document


def test_director_apply_is_director_only_atomic_and_idempotent(project):
    store, pid, session = project
    document_id, item_id = create_director_stage(store, pid, session)
    document = stored_stage(store, pid, document_id)
    changed = director_document(pid, document_id, camera_name='Shared apply')
    command_id = uuid4()
    command = document_command(pid, 'director.apply', document, command_id=command_id, document=changed)
    first = store.execute(command, session=session)
    second = store.execute(command, session=session)
    assert first == second and first.status == 'applied'
    current = stored_stage(store, pid, document_id)
    assert current.data.cameras[0].name == 'Shared apply'
    conflicting_document = director_document(pid, document_id, camera_name='Different')
    conflicting_document['revision'] = current.revision
    conflict = document_command(pid, 'director.apply', current, command_id=command_id,
                                document=conflicting_document)
    with pytest.raises(ProjectError):
        store.execute(conflict, session=session)
    with pytest.raises(ValidationError):
        parse_command(dict(commandId=uuid4(), projectId=pid, type='director.apply', payload=dict(
            document={**changed, 'kind': 'timeline'})))

    lock_only = director_document(pid, document_id)
    lock_only['revision'] = current.revision
    lock_only['data']['objects'][0]['locked'] = True
    locked_receipt = edit_document(project, 'director.apply', current, document=lock_only)
    assert locked_receipt.status == 'applied'
    current = stored_stage(store, pid, document_id)
    locked = director_document(pid, document_id)
    locked['revision'] = current.revision
    locked['data']['objects'][0]['locked'] = True
    locked['data']['objects'][0]['position'] = {'x': 3, 'y': 0, 'z': 0}
    rejected = edit_document(project, 'director.apply', current, document=locked)
    assert rejected.status == 'rejected' and rejected.issues[0].code == 'role_restricted'
    unchanged = stored_stage(store, pid, document_id)
    assert unchanged == current

    editor_save_bypass = director_document(pid, document_id)
    editor_save_bypass['revision'] = current.revision
    editor_save_bypass['data']['objects'][0]['locked'] = True
    editor_save_bypass['data']['objects'][0]['position'] = {'x': 4, 'y': 0, 'z': 0}
    bypass = edit_document(project, 'editor.save', current, document=editor_save_bypass)
    assert bypass.status == 'rejected' and bypass.issues[0].code == 'role_restricted'
    assert stored_stage(store, pid, document_id) == current

    unlock = director_document(pid, document_id)
    unlock['revision'] = current.revision
    unlock['data']['objects'][0]['locked'] = False
    unlock['data']['objects'][0]['position'] = current.data.objects[0].position.model_dump(mode='json')
    unlocked = edit_document(project, 'director.apply', current, document=unlock)
    assert unlocked.status == 'applied'
    current = stored_stage(store, pid, document_id)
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



def test_storyboard_time_normalizes_to_milliseconds_with_javascript_rounding():
    from opendirector.domain.creation.director_storyboard import normalize_storyboard_time
    values = (2, 1.2346, 1.2344, 0.0004, 0.0005, 1.0005, 3.0005, 1.2345, 7.0005, 4.0005, 0.1 + 0.2)
    assert [normalize_storyboard_time(value) for value in values] == [
        2.0, 1.235, 1.234, 0.0, 0.001, 1.001, 3.001, 1.235, 7.001, 4.0, 0.3]


def shot(identity, camera, start, duration):
    return dict(id=identity, cameraId=camera, start=start, duration=duration)


def storyboard_code(duration, shots, cameras=('camera-1',)):
    from opendirector.domain.creation.director_storyboard import storyboard_issue
    issue = storyboard_issue(shots, duration, cameras)
    return None if issue is None else issue.issue.code


@pytest.mark.parametrize('duration, shots, code', [
    (6, [], None),
    (6, [shot('a', 'camera-1', 0, 2)], None),
    (6, [shot('a', 'camera-1', 0, 2), shot('b', 'camera-1', 2, 1.5)], None),
    (6, [shot('a', 'camera-1', 0, 2), shot('b', 'camera-1', 2, 2), shot('c', 'camera-1', 4, 2)], None),
    (6.0004, [shot('a', 'camera-1', 0, 2), shot('b', 'camera-1', 2, 2), shot('c', 'camera-1', 4, 2.0004)], None),
    (6, [shot('a', 'camera-1', 0.0004, 1.2346), shot('b', 'camera-1', 1.235, 1)], None),
    (0.3, [shot('a', 'camera-1', 0, 0.1), shot('b', 'camera-1', 0.1, 0.2)], None),
    (6, [shot('a', 'camera-1', 0, 0.1), shot('b', 'camera-1', 0.1004, 0.2)], None),
    (6, [shot('a', 'camera-1', 0, 0.1004), shot('b', 'camera-1', 0.1, 0.2)], None),
    (6, [shot('a', 'camera-1', 0, 0.1), shot('b', 'camera-1', 0.1, 0.2), shot('c', 'camera-1', 0.3, 0.2)], None),
    (6, [shot('a', 'camera-1', 0.5, 2)], 'storyboard_leading_gap'),
    (6, [shot('a', 'camera-1', 0.0006, 2)], 'storyboard_leading_gap'),
    (6, [shot('b', 'camera-1', 2, 1), shot('a', 'camera-1', 0, 2)], 'storyboard_leading_gap'),
    (6, [shot('a', 'camera-1', 0, 1), shot('b', 'camera-1', 2, 1)], 'storyboard_internal_gap'),
    (6, [shot('a', 'camera-1', 0, 1), shot('b', 'camera-1', 1.0006, 1)], 'storyboard_internal_gap'),
    (6, [shot('a', 'camera-1', 0, 2), shot('b', 'camera-1', 1, 1)], 'storyboard_overlap'),
    (6, [shot('a', 'camera-1', 0, 2.0006), shot('b', 'camera-1', 2, 1)], 'storyboard_overlap'),
    (6, [shot('a', 'camera-1', 0, 0.0004)], 'storyboard_duration_invalid'),
    (6, [shot('a', 'camera-1', 0, 2), shot('b', 'camera-1', 2, 0.0004)], 'storyboard_duration_invalid'),
    (5, [shot('a', 'camera-1', 0, 3), shot('b', 'camera-1', 3, 3)], 'storyboard_exceeds_duration'),
    (6, [shot('a', 'camera-1', 0, 3), shot('b', 'camera-1', 3, 3.0006)], 'storyboard_exceeds_duration'),
    (6.0004, [shot('a', 'camera-1', 0, 3), shot('b', 'camera-1', 3, 3.0006)], 'storyboard_exceeds_duration'),
    (6, [shot('a', 'camera-1', 0, 1), shot('b', 'camera-2', 1, 1)], 'storyboard_camera_unknown'),
    (6, [shot('a', 'camera-1', 0, 1), shot('a', 'camera-1', 1, 1)], 'storyboard_block_exists'),
])
def test_storyboard_invariant_reports_each_violation_with_its_stable_code(duration, shots, code):
    assert storyboard_code(duration, shots) == code


def test_storyboard_issue_names_the_document_and_the_offending_block():
    from opendirector.domain.storyboard_errors import STORYBOARD_MESSAGES
    from opendirector.domain.creation.director_storyboard import storyboard_issue
    document_id = uuid4()
    issue = storyboard_issue([shot('a', 'camera-1', 0, 1), shot('b', 'camera-1', 2, 1)], 6, {'camera-1'},
                             object_id=document_id)
    assert (issue.issue.code, issue.issue.objectId, issue.issue.field) == (
        'storyboard_internal_gap', document_id, 'data.shots.1')
    assert issue.issue.message == STORYBOARD_MESSAGES['storyboard_internal_gap'][0]


def create_director_stage(store, pid, session, *, shots=(), duration=6):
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


def create_stored_stage(project, document):
    store, pid, _ = project
    create_document(project, document)
    return stored_stage(store, pid, document['id'])


def applied_document(pid, current, shots, **data):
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
    for kind in ('director.apply', 'editor.save'):
        receipt = edit_document(project, kind, current, document=applied_document(pid, current, shots))
        assert receipt.status == 'rejected', receipt
        assert [(issue.code, issue.objectId, issue.field) for issue in receipt.issues] == [(code, document_id, field)]
        assert stored_stage(store, pid, document_id) == current
    fresh = director_document(pid, uuid4())
    fresh['data']['shots'] = list(shots)
    created = send(store, pid, 'editor.create', session=session, document=fresh)
    assert created.status == 'rejected' and created.issues[0].code == code
    assert all(document.id != fresh['id'] for document in store.snapshot(pid).editorDocuments)


def test_director_writes_normalize_block_times_to_milliseconds_once(project):
    store, pid, session = project
    document_id, _ = create_director_stage(store, pid, session)
    current = stored_stage(store, pid, document_id)
    receipt = send(store, pid, 'director.apply', session=session, versions=[ver('editor_document', current)],
                   document=applied_document(pid, current, [
                       shot('a', 'camera-1', 0.0004, 1.2346), shot('b', 'camera-1', 1.235, 1.2345),
                       shot('c', 'camera-1', 2.47, 0.3)]))
    assert receipt.status == 'applied', receipt
    assert [(s.id, s.start, s.duration) for s in stored_stage(store, pid, document_id).data.shots] == [
        ('a', 0.0, 1.235), ('b', 1.235, 1.235), ('c', 2.47, 0.3)]


def stored_commit_document(store, pid, document_id):
    head = json.loads((project_dir(store, pid) / 'commits' / f'{store.head(pid)}.json').read_text(encoding='utf-8'))
    return json.dumps(next(d for d in head['snapshot']['editorDocuments'] if d['id'] == str(document_id)),
                      ensure_ascii=False)


def store_legacy_stage(store, pid, session, shots, *, duration=6):
    document_id, document = new_director_document(pid)
    document['data'].update(duration=duration, shots=list(shots))

    def written_by_an_older_service(before):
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

    reopened = reopen_store(store)
    legacy = next(d for d in reopened.snapshot(pid).editorDocuments if d.id == document_id)
    assert [(s.id, s.start, s.duration) for s in legacy.data.shots] == [('a', 1, 1), ('b', 4, 0.000412)]
    stored = stored_commit_document(reopened, pid, document_id)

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

    other = uuid4()
    assert send(reopened, pid, 'canvas.show', session=session, item=dict(
        id=other, projectId=pid, kind='image', title='Other',
        binding=dict(role='empty', draftSpec=None, manualText=None))).status == 'applied'
    assert stored_stage(reopened, pid, document_id) == legacy
    assert stored_commit_document(reopened, pid, document_id) == stored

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
    with pytest.raises(ValidationError):
        DirectorData.model_validate({**data, 'shots': shots})
    stored = DirectorData.model_validate({**data, 'shots': [shot('a', 'camera-1', 1, 1), shot('b', 'camera-1', 4, 1)]})
    assert [(s.id, s.start) for s in stored.shots] == [('a', 1), ('b', 4)]


def test_an_incoming_director_document_dumps_exactly_like_the_stored_one():
    value = director_document(uuid4(), uuid4())
    value['data']['shots'] = [shot('a', 'camera-1', 0, 1.5)]
    assert DirectorDocumentWrite.model_validate(value).model_dump(mode='json') == (
        DirectorDocument.model_validate(value).model_dump(mode='json'))


def test_the_stored_model_is_the_last_line_of_defence_for_a_director_write(project):
    store, pid, session = project
    document = director_document(pid, uuid4())
    document['data']['cameraSource'] = 'storyboard'
    receipt = send(store, pid, 'editor.create', session=session, document=document)
    assert receipt.status == 'rejected' and receipt.issues[0].code == 'invalid_input'
    assert not store.snapshot(pid).editorDocuments


def append(store, pid, session, document, block_id, *, camera_id='camera-1', command_id=None):
    command = document_command(pid, 'director.storyboard.append', document, command_id=command_id,
                               documentId=document.id, cameraId=camera_id, blockId=block_id)
    return store.execute(command, session=session)


def test_appending_an_existing_camera_adds_a_two_second_block_at_the_end_of_the_storyboard(project):
    store, pid, session = project
    document_id, _ = create_director_stage(store, pid, session)
    current = stored_stage(store, pid, document_id)
    receipt = append(store, pid, session, current, 'block-a')
    assert receipt.status == 'applied', receipt
    assert [(v.objectType, v.id, v.revision) for v in receipt.changed] == [('editor_document', document_id, 2)]
    second = append(store, pid, session, stored_stage(store, pid, document_id), 'block-b')
    assert second.status == 'applied', second
    saved = stored_stage(store, pid, document_id)
    assert [(s.id, s.cameraId, s.start, s.duration) for s in saved.data.shots] == [
        ('block-a', 'camera-1', 0.0, 2.0), ('block-b', 'camera-1', 2.0, 2.0)]
    event = store.changes(pid, after=second.eventCursor - 1)['events'][0]
    assert (event.commandId, event.cursor, event.source) == (second.commandId, second.eventCursor, 'ui')
    assert [(c.version.objectType, c.version.id, c.version.revision, c.change) for c in event.changed] == [
        ('editor_document', document_id, 3, 'updated')]
    assert receipt.eventCursor == second.eventCursor - 1
    assert stored_stage(reopen_store(store), pid, document_id) == saved


@pytest.mark.parametrize('duration, blocks, expected', [
    (6, ['a', 'b'], [('a', 0.0, 2.0), ('b', 2.0, 2.0)]),
    (5, ['a', 'b', 'c'], [('a', 0.0, 2.0), ('b', 2.0, 2.0), ('c', 4.0, 1.0)]),
    (3.5, ['a', 'b'], [('a', 0.0, 2.0), ('b', 2.0, 1.5)]),
    (0.5, ['a'], [('a', 0.0, 0.5)]),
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
    (4, ['a', 'b', 'c']),
    (2, ['a', 'b']),
    (0.0004, ['a']),
    (2.0004, ['a', 'b']),
    (2.0006, ['a', 'b']),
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
    command_id = uuid4()
    first = append(store, pid, session, current, 'block-a', command_id=command_id)
    assert append(store, pid, session, current, 'block-a', command_id=command_id) == first
    applied = stored_stage(store, pid, document_id)
    assert [s.id for s in applied.data.shots] == ['block-a'] and applied.revision == current.revision + 1
    with pytest.raises(ProjectError) as conflict:
        append(store, pid, session, current, 'block-b', command_id=command_id)
    assert conflict.value.code == 'command_conflict'
    stale = append(store, pid, session, current, 'block-b')
    assert (stale.status, stale.issues[0].code) == ('rejected', 'revision_conflict')
    with pytest.raises(ValidationError, match='expectedVersions missing current versions'):
        parse_command(dict(commandId=uuid4(), projectId=pid, type='director.storyboard.append',
                          payload=dict(documentId=document_id, cameraId='camera-1', blockId='block-c')))
    item = next(i for i in store.snapshot(pid).canvasItems if i.id == item_id)
    assert send(store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', item)],
                itemId=item_id, locked=True).status == 'applied'
    locked = append(store, pid, session, stored_stage(store, pid, document_id), 'block-b')
    assert (locked.status, locked.issues[0].code) == ('rejected', 'role_restricted')
    assert stored_stage(store, pid, document_id) == applied
    stack = dict(id=uuid4(), projectId=pid, revision=1, kind='stack', inputConnections=[], data=dict(nodeIds=[]))
    create_document(project, stack)
    other = stored_stage(store, pid, stack['id'])
    receipt = append(store, pid, session, other, 'block-a')
    assert (receipt.status, receipt.issues[0].code) == ('rejected', 'role_restricted')
    assert other.data == stored_stage(store, pid, stack['id']).data


def test_the_service_itself_refuses_an_unnamed_block(project):
    store, pid, session = project
    document_id, _ = create_director_stage(store, pid, session)
    current = stored_stage(store, pid, document_id)
    command = document_command(pid, 'director.storyboard.append', current, documentId=document_id,
                               cameraId='camera-1', blockId='placeholder')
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

    undone = edit_document(project, 'history.undo', after, targetCommandId=second.commandId)
    assert undone.status == 'applied', undone
    one = stored_stage(store, pid, document_id)
    assert [(s.id, s.start, s.duration) for s in one.data.shots] == [('block-a', 0.0, 2.0)]
    assert one.data.model_dump(mode='json', exclude={'shots'}) == after.data.model_dump(mode='json', exclude={'shots'})
    assert one.revision == after.revision + 1

    redone = edit_document(project, 'history.redo', one, targetCommandId=second.commandId)
    assert redone.status == 'applied', redone
    again = stored_stage(store, pid, document_id)
    assert again.data == after.data and again.revision == one.revision + 1


def read_storyboard(store, pid, document_id):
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
    assert read_storyboard(store, pid, document_id) == dict(
        documentId=str(document_id), version=1, storyboardEnd=end, canAppend=False,
        cannotAppendReason=reason, blocks=blocks)


def test_the_storyboard_query_names_a_missing_or_foreign_document(project):
    store, pid, session = project
    with pytest.raises(ContractError) as missing:
        read_storyboard(store, pid, uuid4())
    assert missing.value.issue.code == 'missing_object'
    stack = dict(id=uuid4(), projectId=pid, revision=1, kind='stack', inputConnections=[], data=dict(nodeIds=[]))
    create_document(project, stack)
    with pytest.raises(ContractError) as foreign:
        read_storyboard(store, pid, stack['id'])
    assert foreign.value.issue.code == 'role_restricted'


def test_storyboard_rejections_reach_the_canvas_in_the_callers_language(project):
    from opendirector.domain.storyboard_errors import STORYBOARD_MESSAGES
    store, pid, session = project
    document_id, _ = create_director_stage(store, pid, session)
    current = stored_stage(store, pid, document_id)
    http = http_client(store.local, session)
    path = f'/api/creation/projects/{pid}/commands'
    for kind, payload, code in (
            ('director.apply', dict(document=applied_document(pid, current, [shot('a', 'camera-1', 1, 1)])),
             'storyboard_leading_gap'),
            ('director.storyboard.append', dict(documentId=str(document_id), cameraId='camera-9', blockId='block-a'),
             'storyboard_camera_unknown')):
        command = document_command(pid, kind, current, **payload)
        zh = http.post(path, json=command.model_dump(mode='json'), headers={'Accept-Language': 'zh-CN'})
        en = http.post(path, json=command.model_dump(mode='json'), headers={'Accept-Language': 'en-US'})
        assert zh.status_code == en.status_code == 200
        assert zh.json()['issues'][0]['code'] == en.json()['issues'][0]['code'] == code
        assert zh.json()['issues'][0]['message'] == STORYBOARD_MESSAGES[code][0]
        assert en.json()['issues'][0]['message'] == STORYBOARD_MESSAGES[code][1]
    assert stored_stage(store, pid, document_id) == current


def test_the_canvas_and_the_agent_reach_the_same_storyboard_state_and_rejection_codes(tmp_path):
    local = LocalProjects(tmp_path)
    document_id = uuid4()

    def summary(receipt):
        return (receipt['status'], tuple(issue['code'] for issue in receipt['issues']),
                tuple((change['objectType'], change['id'], change['revision']) for change in receipt['changed']))

    async def journey(source):
        store = CreationProjects(local)
        pid, session = open_project(store, f'Stage {source}')
        document = director_document(pid, document_id)
        document['data']['duration'] = 5
        assert send(store, pid, 'editor.create', session=session, document=document).status == 'applied'
        http = http_client(local, session)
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
            version = [dict(objectType='editor_document', id=str(document_id), revision=(await read())['version'])]
            if source == 'ui':
                command = parse_command(dict(commandId=uuid4(), projectId=pid, type=kind,
                                             expectedVersions=version, payload=payload))
                response = http.post(commands, headers={'Accept-Language': 'en-US'}, json=command.model_dump(mode='json'))
                assert response.status_code == 200, response.text
                return response.json()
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
        [('applied', (), ((document[0], document[1], 2),)),
         ('rejected', ('storyboard_block_exists',), ()),
         ('rejected', ('storyboard_camera_unknown',), ()),
         ('applied', (), ((*document, 3),)),
         ('applied', (), ((*document, 4),)),
         ('rejected', ('storyboard_exhausted',), ()),
         ('rejected', ('storyboard_leading_gap',), ()),
         ('applied', (), ((*document, 5),)),
         ('applied', (), ((*document, 6),))],
        dict(storyboard, version=4), dict(storyboard, version=6))
    assert canvas == agent
    assert canvas == expected


def test_storyboard_times_and_verdicts_match_the_typescript_domain_case_for_case():
    from opendirector.domain.creation.director_storyboard import (
        appended_block, normalize_storyboard_time, storyboard_issue, storyboard_state)
    fixture = json.loads((Path(__file__).parents[2] / 'fixtures' / 'director-storyboard.json').read_text(encoding='utf-8'))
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
        if track['issue'] is None:
            assert appended_block(shots, track['duration']) == (
                None if track['next'] is None else tuple(track['next'])), track['name']


def test_storyboard_reorders_match_the_typescript_domain_case_for_case():
    from opendirector.domain.creation.director_storyboard import pack_storyboard, storyboard_end, storyboard_issue
    fixture = json.loads((Path(__file__).parents[2] / 'fixtures' / 'director-storyboard.json').read_text(encoding='utf-8'))
    for case in fixture['reorders']:
        by_id = {i: shot(i, c, s, d) for i, c, s, d in case['shots']}
        packed = pack_storyboard([by_id[i] for i in case['order']])
        assert [(s['id'], s['cameraId'], s['start'], s['duration']) for s in packed] == [
            tuple(x) for x in case['laid']], case['name']
        assert storyboard_issue(packed, case['duration'], {c for _, c, _, _ in case['shots']}) is None, case['name']
        assert storyboard_end(packed) == case['end'], case['name']


def test_a_reorder_stores_each_case_of_the_shared_fixture(project):
    store, pid, session = project
    fixture = json.loads((Path(__file__).parents[2] / 'fixtures' / 'director-storyboard.json').read_text(encoding='utf-8'))
    for case in fixture['reorders']:
        identity = store_legacy_stage(store, pid, session, [
            shot(i, c, s, d) for i, c, s, d in case['shots']], duration=case['duration'])
        before = stored_stage(store, pid, identity)
        receipt = edit_document(project, 'director.storyboard.reorder', before, documentId=identity,
            blockIds=case['order'])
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
    receipt = edit_document(project, 'director.storyboard.reorder', current, documentId=document_id,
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
    resized = edit_document(project, 'director.storyboard.resize', before, documentId=document_id, blockId='b',
        duration=2.25)
    assert resized.status == 'applied'
    after = stored_stage(store, pid, document_id)
    assert after.data.shots[-1].start == 4.25
    assert after.data.shots[-1].duration == 1
    assert before.data.model_dump(exclude={'shots'}) == after.data.model_dump(exclude={'shots'})
    undone = edit_document(project, 'history.undo', after, targetCommandId=resized.commandId)
    assert undone.status == 'applied', undone
    assert stored_stage(store, pid, document_id).data == before.data
    restored = stored_stage(store, pid, document_id)
    redone = edit_document(project, 'history.redo', restored, targetCommandId=resized.commandId)
    assert redone.status == 'applied'
    assert stored_stage(store, pid, document_id).data == after.data
    for duration, reason in ((0, 'storyboard_duration_invalid'), (8, 'storyboard_exceeds_duration')):
        current = stored_stage(store, pid, document_id)
        rejected = edit_document(project, 'director.storyboard.resize', current, documentId=document_id,
            blockId='c', duration=duration)
        assert rejected.status == 'rejected' and rejected.issues[0].code == reason
        assert stored_stage(store, pid, document_id) == current
    current = stored_stage(store, pid, document_id)
    assert edit_document(project, 'director.storyboard.resize', current, documentId=document_id, blockId='c',
        duration=2).status == 'applied'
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
        command = document_command(pid, f'director.storyboard.{kind}', document, command_id=command_id,
                                   documentId=document_id, **payload)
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

    local = LocalProjects(tmp_path)
    store = CreationProjects(local)
    results = []
    for source in ('ui', 'agent'):
        pid, session = open_project(store, f'Storyboard {source}')
        document_id, document = new_director_document(pid)
        data = document['data']
        data['cameras'].append({**data['cameras'][0], 'id': 'camera-2'})
        data['shots'] = [shot('a', 'camera-1', 0, 2), shot('b', 'camera-2', 2, 1),
                         shot('c', 'camera-2', 3, 1)]
        assert send(store, pid, 'editor.create', session=session, document=document).status == 'applied'
        http = http_client(local, session)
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
        receipt = edit_document(project, 'director.storyboard.delete', before, documentId=document_id,
            blockId=deleted)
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
    before = create_stored_stage(project, document)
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
    assert edit_document(project, 'history.undo', after, targetCommandId=deleted.commandId).status == 'applied'
    assert stored_stage(store, pid, document_id).data == before.data


@pytest.mark.parametrize('delete_kind', ['director.storyboard.delete', 'director.camera.delete'])
def test_deleting_last_storyboard_block_replaces_the_stored_preview_source(project, delete_kind):
    store, pid, session = project
    document = director_document(pid, uuid4())
    document['data']['cameras'].append({**document['data']['cameras'][0], 'id': 'camera-2'})
    document['data'].update(activeCameraId='camera-2', cameraSource='storyboard',
                            shots=[shot('a', 'camera-2', 0, 1)])
    create_document(project, document)
    before = stored_stage(store, pid, document['id'])
    target = {'blockId': 'a'} if delete_kind == 'director.storyboard.delete' else {'cameraId': 'camera-2'}
    assert send(store, pid, delete_kind, session=session, versions=[ver('editor_document', before)],
                documentId=before.id, **target).status == 'applied'
    after = stored_stage(store, pid, before.id)
    assert not after.data.shots
    assert (after.data.cameraSource, after.data.activeCameraId) == ('camera', 'camera-1')


@pytest.mark.parametrize('source', ['ui', 'agent'])
def test_stage_duration_clamps_with_the_same_receipt_and_preserves_animation(project, source):

    store, pid, session = project
    identity = uuid4()
    document = director_document(
        pid, identity,
        camera_keyframes=[dict(id='camera-tail', time=5, value=CAMERA)],
        object_keyframes=[dict(id='object-tail', time=5, value=TRANSFORM)],
    )
    document['data']['shots'] = [shot('a', 'camera-1', 0, 3.201)]
    before = create_stored_stage(project, document)
    http = http_client(store.local, session)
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
    reopened = reopen_store(store)
    assert append(reopened, pid, session, before, 'a', command_id=accepted.commandId) == accepted


def test_storyboard_batch_receipt_preserves_each_applied_operation_in_order(project):
    store, pid, session = project
    identity, document = new_director_document(pid)
    document['data']['shots'] = [shot('a', 'camera-1', 0, 1), shot('b', 'camera-1', 1, 2)]
    before = create_stored_stage(project, document)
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
    noop = edit_document(project, 'director.storyboard.reorder', updated, documentId=identity,
        blockIds=['b', 'a'])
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
    result = edit_document(project, 'director.duration.set', before, documentId=identity, duration=0.5)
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
        start=1, duration=2, startingPose=CAMERA, parameters=dict(distance=1))]
    receipt = send(store, project_id, 'editor.create', session=session, document=raw)
    assert receipt.status == 'applied'
    reopened = reopen_store(store).snapshot(project_id)
    clip = reopened.editorDocuments[0].data.cameras[0].moveClips[0]
    assert clip.id == 'push-1' and clip.parameters.distance == 1


def camera_move(identity='push-1', **changes):
    return dict(dict(id=identity, name='', presetId='push-in', algorithmVersion=1,
        start=1, duration=2, startingPose=deepcopy(CAMERA), parameters=dict(distance=1)), **changes)


def test_camera_move_commands_preview_replay_delete_and_history(project):
    store, pid, session = project
    document_id = uuid4()
    assert send(store,pid,'editor.create',session=session,document=director_document(pid,document_id)).status == 'applied'
    service = CreationCanvas(store)
    def query(kind, **values):
        return service.query_snapshot(stage_query(pid, kind, **values))
    before = store.snapshot(pid)
    catalog = query('director.cameraMove.presets')
    assert [(p['id'],p['algorithmVersion'],p['parameters'].get('distance',p['parameters'].get('sweep',p['parameters'].get('angle')))['unit']) for p in catalog] == [('push-in',1,'m'),('pull-out',1,'m'),('lateral',1,'m'),('rise',1,'m'),('descend',1,'m'),('orbit',1,'deg'),('half-arc',1,'deg'),('pan-left',1,'deg'),('pan-right',1,'deg'),('tilt',1,'deg'),('roll',1,'deg'),('dolly-zoom',1,'m')]
    preview = query('director.cameraMove.preview',objectId=document_id,cameraId='camera-1',clip=camera_move())
    assert preview['canApply'] and preview['controlledChannels'] == ['position','target'] and preview['affectedRange'] == dict(start=1,end=6)
    assert store.snapshot(pid) == before
    current = stored_stage(store,pid,document_id)
    command = move_command(pid, current, document_id, camera_move())
    receipt = store.execute(command,session=session)
    assert receipt.status == 'applied'
    assert store.execute(command,session=session) == receipt
    assert query('director.cameraMove.get',objectId=document_id)['cameras'][0]['clips'][0]['id'] == 'push-1'
    current = stored_stage(store,pid,document_id)
    unchanged = put_move(project, current, document_id, camera_move())
    assert unchanged.status == 'noop'
    deleted = edit_document(project, 'director.cameraMove.delete', current, documentId=document_id,
        cameraId='camera-1', clipId='push-1')
    assert deleted.status == 'applied' and not stored_stage(store,pid,document_id).data.cameras[0].moveClips
    current = stored_stage(store,pid,document_id)
    assert edit_document(project, 'history.undo', current, targetCommandId=deleted.commandId).status == 'applied'
    assert stored_stage(store,pid,document_id).data.cameras[0].moveClips[0].id == 'push-1'
    current = stored_stage(store,pid,document_id)
    assert edit_document(project, 'history.redo', current, targetCommandId=deleted.commandId).status == 'applied'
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
    rejected=edit_document(project, kind, current, document=proposed)
    assert rejected.status == 'rejected' and rejected.issues[0].code == reason
    assert stored_stage(store,pid,document_id) == current


def test_camera_move_preserves_static_keys_and_independent_lens_but_rejects_spanning_animation(project):
    store,pid,session=project
    document_id, raw = new_director_document(pid)
    raw['data']['cameras'][0]['channels']=dict(position=[dict(id='static',time=0,value=CAMERA['position'])],target=[],roll=[],focalLength=[dict(id='wide',time=0,value=45),dict(id='tight',time=6,value=30)])
    raw['data']['cameras'][0]['moveClips']=[camera_move()]
    current = create_stored_stage(project, raw)
    proposed=current.model_dump(mode='json')
    proposed['data']['cameras'][0]['channels']['position'].append(dict(id='outside',time=6,value=dict(x=10,y=3.5,z=7)))
    rejected=edit_document(project, 'director.apply', current, document=proposed)
    assert rejected.status == 'rejected' and rejected.issues[0].code == 'camera_move_animation'
    rejected=edit_document(project, 'director.duration.set', current, documentId=document_id, duration=2)
    assert rejected.status == 'rejected' and rejected.issues[0].code == 'camera_move_timing'
    proposed=current.model_dump(mode='json');proposed['data']['fps']=60
    assert edit_document(project, 'director.apply', current, document=proposed).status == 'applied'
    clip=stored_stage(store,pid,document_id).data.cameras[0].moveClips[0]
    assert (clip.start,clip.duration)==(1,2)


@pytest.mark.parametrize("preset,policy", [("push-in",None),("lateral","fixed-target"),("lateral","parallel-sightline"),("rise","fixed-target"),("descend","parallel-sightline")])
def test_camera_move_ui_and_agent_share_discovery_preflight_receipts_and_persisted_recipes(tmp_path,preset,policy):
    local=LocalProjects(tmp_path)
    def recipe(*args,**kwargs):
        return camera_move(*args,presetId=preset,parameters=dict(distance=1,**(dict(viewingPolicy=policy,**(dict(direction='right') if preset=='lateral' else {})) if policy else {})),**kwargs)
    async def journey(source):
        store=CreationProjects(local);pid=uuid4();document_id=uuid4();session=str(uuid4())
        send(store,pid,'project.create',name=source);store.open(pid,session)
        send(store,pid,'editor.create',session=session,document=director_document(pid,document_id))
        http=http_client(local, session, 'en-US')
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
    store,pid,session=project;document_id, raw = new_director_document(pid)
    camera=raw['data']['cameras'][0]
    baseline={**CAMERA,'position':dict(x=0,y=0,z=10),'target':dict(x=0,y=0,z=0)}
    camera['channels']=dict(position=[dict(id='constant',time=0,value=baseline['position']),dict(id='same',time=6,value=baseline['position'])],target=[dict(id='target',time=0,value=baseline['target'])],roll=[],focalLength=[])
    camera['moveClips']=[camera_move(startingPose=baseline)]
    import copy
    other=copy.deepcopy(camera);other['id']='camera-2';other['moveClips'][0]['id']='move-2'
    raw['data']['cameras'].append(other)
    current = create_stored_stage(project, raw)
    assert len(current.data.cameras)==2 and all(camera.moveClips for camera in current.data.cameras)


def test_camera_move_honors_command_identity_versions_canvas_locks_and_leases(project):
    store,pid,session=project;document_id=uuid4();item_id=uuid4()
    assert send(store,pid,'creation.batch',session=session,operations=[
        dict(type='editor.create',payload=dict(document=director_document(pid,document_id))),
        dict(type='canvas.show',payload=dict(item=dict(id=item_id,projectId=pid,kind='external',title='Stage',binding=dict(role='editor',objectRef=dict(id=document_id,kind='director')))))
    ]).status=='applied'
    current=stored_stage(store,pid,document_id)
    command = move_command(pid, current, document_id, camera_move())
    with pytest.raises(ProjectError):store.execute(command,session=str(uuid4()))
    assert stored_stage(store,pid,document_id)==current
    applied=store.execute(command,session=session);assert applied.status=='applied'
    changed=command.model_dump(mode='json');changed['payload']['clip']['parameters']['distance']=2
    with pytest.raises(ProjectError):store.execute(parse_command(changed),session=session)
    stale=command.model_copy(update={'commandId':uuid4()})
    rejected=store.execute(stale,session=session)
    assert rejected.status=='rejected' and rejected.issues[0].code=='revision_conflict'
    item=next(item for item in store.snapshot(pid).canvasItems if item.id==item_id)
    assert send(store,pid,'canvas.update',session=session,versions=[ver('canvas_item',item)],itemId=item.id,locked=True).status=='applied'
    current=stored_stage(store,pid,document_id)
    rejected=edit_document(project, 'director.cameraMove.delete', current, documentId=document_id,
        cameraId='camera-1', clipId='push-1')
    assert rejected.status=='rejected' and rejected.issues[0].code=='role_restricted'
    assert stored_stage(store,pid,document_id)==current


def test_camera_deletion_removes_owned_moves_atomically_and_invalid_batch_has_no_partial_commit(project):
    store,pid,session=project;document_id, raw = new_director_document(pid)
    import copy
    other=copy.deepcopy(raw['data']['cameras'][0]);other['id']='camera-2';other['moveClips']=[camera_move()]
    raw['data']['cameras'].append(other)
    current = create_stored_stage(project, raw)
    rejected=send(store,pid,'creation.batch',session=session,versions=[ver('editor_document',current)],operations=[
        dict(type='director.cameraMove.delete',payload=dict(documentId=document_id,cameraId='camera-2',clipId='push-1')),
        dict(type='director.cameraMove.put',payload=dict(documentId=document_id,cameraId='camera-1',clip=camera_move('bad',duration=.001)))])
    assert rejected.status=='rejected' and stored_stage(store,pid,document_id)==current
    receipt=edit_document(project, 'director.camera.delete', current, documentId=document_id,
        cameraId='camera-2')
    assert receipt.status=='applied'
    remaining=stored_stage(store,pid,document_id).data.cameras
    assert len(remaining)==1 and not remaining[0].moveClips


@pytest.mark.parametrize('language,fragment',[('en-US','frame'),('zh-CN','一帧')])
def test_camera_move_rejections_are_localized_at_http_boundary(project,language,fragment):
    store,pid,session=project;document_id=uuid4()
    send(store,pid,'editor.create',session=session,document=director_document(pid,document_id))
    current=stored_stage(store,pid,document_id)
    command = move_command(pid, current, document_id, camera_move(duration=0.001))
    http=http_client(store.local, session, language)
    response=http.post(f'/api/creation/projects/{pid}/commands',json=command.model_dump(mode='json'))
    assert response.status_code==200 and response.json()['status']=='rejected'
    assert fragment in response.json()['issues'][0]['message']
    assert stored_stage(store,pid,document_id)==current


def test_camera_move_explicit_starting_composition_is_atomic_and_preserves_animated_channels(project):
    store, pid, session = project
    raw = director_document(pid, uuid4())
    identity = raw['id']
    before = create_stored_stage(project, raw)
    pose = dict(position=dict(x=0, y=2, z=12), target=dict(x=0, y=2, z=0), fov=60)
    recipe = camera_move(startingPose=pose)
    preview = preview_move(store, pid, identity, recipe, applyStartingComposition=True)
    assert preview['canApply'] is True
    assert preview['affectedRange']['start'] == 0
    assert preview['startingComposition']['after']['fov'] == 60
    assert stored_stage(store, pid, identity) == before
    applied = put_move(project, before, identity, recipe, applyStartingComposition=True)
    assert applied.status == 'applied', applied
    saved = stored_stage(store, pid, identity)
    assert saved.data.cameras[0].pose.model_dump(mode='json') == {**pose, 'roll': 0}
    assert saved.data.cameras[0].moveClips[0].startingPose.model_dump(mode='json') == {**pose, 'roll': 0}


def test_camera_move_composition_update_preserves_independently_edited_lens(project):
    store, pid, session = project
    raw = director_document(pid, uuid4())
    identity = raw['id']
    raw['data']['cameras'][0]['moveClips'] = [camera_move()]
    before = create_stored_stage(project, raw)
    edited = before.model_dump(mode='json')
    edited['data']['cameras'][0]['pose']['fov'] = 70
    assert edit_document(project, 'editor.save', before, document=edited).status == 'applied'
    before = stored_stage(store, pid, identity)
    recipe = camera_move()
    recipe['startingPose']['position']['z'] += 1
    applied = put_move(project, before, identity, recipe, applyStartingComposition=True)
    assert applied.status == 'applied', applied
    assert stored_stage(store, pid, identity).data.cameras[0].pose.fov == 70


def test_agent_camera_move_cannot_overwrite_animated_lens_with_starting_composition(project):
    store, pid, session = project
    raw = director_document(pid, uuid4())
    camera = raw['data']['cameras'][0]
    camera['channels'] = dict(position=[], target=[], roll=[], focalLength=[
        dict(id='wide', time=0, value=40), dict(id='tight', time=4, value=60)])
    identity = raw['id']
    before = create_stored_stage(project, raw)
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
    from math import atan, degrees, radians, tan
    focal = .75 * 12 / tan(radians(20)) + .25 * 12 / tan(radians(30))
    recipe['startingPose']['fov'] = 2 * degrees(atan(12 / focal))
    assert write(recipe)['status'] == 'applied'
    saved = stored_stage(store, pid, identity)
    assert saved.data.cameras[0].channels.focalLength == before.data.cameras[0].channels.focalLength


@pytest.mark.parametrize('language,fragment', [('en-US', 'field-of-view'), ('zh-CN', '视场角')])
def test_camera_move_composition_lens_rejection_is_readable_through_http(project, language, fragment):
    store, pid, session = project
    raw = director_document(pid, uuid4())
    raw['data']['cameras'][0]['channels'] = dict(position=[],target=[],roll=[],focalLength=[
        dict(id='wide',time=0,value=40),dict(id='tight',time=4,value=60)])
    create_document(project, raw)
    before = stored_stage(store,pid,raw['id'])
    recipe = camera_move(startingPose={**CAMERA,'fov':70})
    command = move_command(pid, before, raw['id'], recipe, applyStartingComposition=True)
    http = http_client(store.local, session, language)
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
            dict(id='b',time=4,value=dict(x=8,y=3.5,z=7))],target=[],roll=[],focalLength=[])
    else:
        camera['moveClips'] = [camera_move()]
    create_document(project, raw)
    before = stored_stage(store,pid,raw['id'])
    proposed = camera_move('later' if not animated else 'new',start=4, duration=1,
        startingPose=dict(position=dict(x=0,y=2,z=12),target=dict(x=0,y=2,z=0),fov=50))
    result = put_move(project, before, raw['id'], proposed, applyStartingComposition=True)
    assert result.status == 'rejected'
    assert result.issues[0].code == ('camera_move_animation' if animated else 'camera_move_seam')
    assert stored_stage(store,pid,raw['id']) == before


def test_camera_move_retime_preserves_uniform_speed_and_other_content(project):
    store, pid, session = project
    identity, raw = new_director_document(pid)
    raw['data']['cameras'][0]['moveClips'] = [camera_move(start=1.1, duration=2)]
    before = create_stored_stage(project, raw)
    result = edit_document(project, 'director.cameraMove.retime', before, documentId=identity,
        cameraId='camera-1', clipId='push-1', edge='move', time=2.22, snapToFrame=True)
    assert result.status == 'applied', result
    moved = stored_stage(store, pid, identity)
    clip = moved.data.cameras[0].moveClips[0]
    assert (clip.start, clip.duration) == (2.233333333, 2)
    assert clip.startingPose == before.data.cameras[0].moveClips[0].startingPose
    assert moved.data.shots == before.data.shots
    result = edit_document(project, 'director.cameraMove.retime', moved, documentId=identity,
        cameraId='camera-1', clipId='push-1', edge='left', time=1.25, snapToFrame=False)
    assert result.status == 'applied', result
    stretched = stored_stage(store, pid, identity).data.cameras[0].moveClips[0]
    assert (stretched.start, stretched.duration) == (1.25, 2.983333333)
    assert stretched.parameters.distance / stretched.duration == pytest.approx(clip.parameters.distance / clip.duration)


@pytest.mark.parametrize('edge,time,code', [('right', 9, 'camera_move_overlap'), ('right', 1e308, 'camera_move_overlap'), ('left', 2.99, 'camera_move_seam'),
    ('right', 1.01, 'camera_move_seam'), ('move', 3.5, 'camera_move_overlap'),
    ('move', 5, 'camera_move_seam')])
def test_camera_move_retime_rejects_atomically_without_ripple(project, edge, time, code):
    store, pid, session = project
    identity, raw = new_director_document(pid)
    baseline = front_pose()
    raw['data']['duration'] = 8
    raw['data']['cameras'][0]['pose'] = baseline
    later_pose = {**baseline, 'position': dict(x=0, y=0, z=9)}
    raw['data']['cameras'][0]['moveClips'] = [camera_move(startingPose=baseline), camera_move('later', start=4, duration=1, startingPose=later_pose)]
    create_document(project, raw)
    before = store.snapshot(pid)
    current = stored_stage(store, pid, identity)
    result = edit_document(project, 'director.cameraMove.retime', current, documentId=identity,
        cameraId='camera-1', clipId='push-1', edge=edge, time=time, snapToFrame=False)
    assert (result.status, result.issues[0].code) == ('rejected', code)
    assert store.snapshot(pid) == before


def test_agent_camera_move_retime_uses_receipts_identity_versions_and_noop(project):
    store, pid, session = project
    identity, raw = new_director_document(pid)
    raw['data']['cameras'][0]['moveClips'] = [camera_move()]
    current = create_stored_stage(project, raw)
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
    store,pid,session = project
    identity = uuid4()
    assert send(store,pid,'editor.create',session=session,document=director_document(pid,identity)).status == 'applied'
    service=CreationCanvas(store)
    def query(kind,**values):
        return service.query_snapshot(stage_query(pid, kind, **values))
    catalog=query('director.cameraMove.presets')
    preset_contract=next(p for p in catalog if p['id']==preset)
    assert preset_contract['parameters']['viewingPolicy']['enum'] == ['fixed-target','parallel-sightline']
    assert preset_contract['parameters']['distance']['unit'] == 'm'
    clip=camera_move(presetId=preset,parameters=dict(distance=2,direction='left',viewingPolicy=policy))
    preview=query('director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=clip)
    assert preview['canApply'] and preview['controlledChannels'] == ['position','target']
    current=stored_stage(store,pid,identity)
    receipt=put_move(project, current, identity, clip)
    assert receipt.status=='applied'
    saved=query('director.cameraMove.get',objectId=identity)['cameras'][0]['clips'][0]
    assert saved['parameters']==clip['parameters'] and saved['presetId']==preset
    raw=stored_stage(store,pid,identity).model_dump(mode='json')
    raw['data']['cameras'][0]['channels']['focalLength']=[dict(id='wide',time=0,value=45),dict(id='tight',time=6,value=30)]
    raw['data']['cameras'][0]['channels']['roll']=[dict(id='up',time=0,value=0.0),dict(id='bank',time=6,value=0.19739555984988078)]
    current=stored_stage(store,pid,identity)
    assert edit_document(project, 'editor.save', current, document=raw).status=='applied'
    assert query('director.cameraMove.get',objectId=identity)['cameras'][0]['clips'][0]==saved

def test_translation_policy_joins_holds_and_rejections_are_atomic(project):
    store,pid,session=project
    identity, raw = new_director_document(pid)
    pose=dict(position=dict(x=0,y=2,z=10),target=dict(x=0,y=2,z=0),fov=45)
    raw['data']['cameras'][0]['pose']=pose
    create_document(project, raw)
    first=camera_move('truck',presetId='lateral',start=1,duration=1,startingPose=pose,parameters=dict(distance=4,direction='right',viewingPolicy='parallel-sightline'))
    current=stored_stage(store,pid,identity)
    assert put_move(project, current, identity, first).status=='applied'
    joined=dict(position=dict(x=4,y=2,z=10),target=dict(x=4,y=2,z=0),fov=45)
    second=camera_move('rise',presetId='rise',start=3,duration=1,startingPose=joined,parameters=dict(distance=2,viewingPolicy='fixed-target'))
    current=stored_stage(store,pid,identity)
    assert put_move(project, current, identity, second).status=='applied'
    before=store.snapshot(pid)
    for change,code in [({'start':1.5},'camera_move_overlap'),({'startingPose':pose},'camera_move_seam'),({'parameters':dict(distance=2)},'camera_move_geometry')]:
        current=stored_stage(store,pid,identity)
        rejected=put_move(project, current, identity, {**second, **change})
        assert rejected.status=='rejected' and rejected.issues[0].code==code
        assert store.snapshot(pid)==before
    changed=stored_stage(store,pid,identity).model_dump(mode='json')
    changed['data']['cameras'][0]['channels']['target']=[dict(id='before',time=0,value=pose['target']),dict(id='after',time=6,value=dict(x=1,y=2,z=0))]
    current=stored_stage(store,pid,identity)
    rejected=edit_document(project, 'editor.save', current, document=changed)
    assert rejected.status=='rejected' and rejected.issues[0].code=='camera_move_animation'
    assert store.snapshot(pid)==before
    vertical=dict(position=dict(x=0,y=0,z=0),target=dict(x=0,y=1,z=0),fov=45)
    crossing=camera_move('truck',presetId='rise',startingPose=vertical,parameters=dict(distance=2,viewingPolicy='fixed-target'))
    preview=preview_move(store, pid, identity, crossing)
    assert not preview['canApply'] and preview['reason']=='camera_move_geometry'
    assert store.snapshot(pid)==before

def test_camera_move_rejects_unrepresentable_displacement_without_partial_writes(project):
    store,pid,session=project;identity, raw = new_director_document(pid)
    pose=dict(position=dict(x=1e18,y=2,z=0),target=dict(x=0,y=2,z=0),fov=45)
    raw['data']['cameras'][0]['pose']=pose
    create_document(project, raw)
    before=store.snapshot(pid);current=stored_stage(store,pid,identity)
    clip=camera_move(startingPose=pose,parameters=dict(distance=.001))
    result=put_move(project, current, identity, clip)
    assert result.status=='rejected' and result.issues[0].code=='camera_move_geometry'
    assert store.snapshot(pid)==before

@pytest.mark.parametrize('preset,sweep', [('orbit',90),('half-arc',180)])
def test_orbit_moves_share_typed_discovery_preview_and_durable_edit(project,preset,sweep):
    store,pid,session=project; identity=uuid4()
    assert send(store,pid,'editor.create',session=session,document=director_document(pid,identity)).status=='applied'
    def query(kind,**values):
        return CreationCanvas(store).query_snapshot(stage_query(pid, kind, **values))
    contract=next(p for p in query('director.cameraMove.presets') if p['id']==preset)
    assert contract['parameters']['sweep']['unit']=='deg'
    assert contract['parameters']['orbitDirection']['enum']==['clockwise','counterclockwise']
    pose=stored_stage(store,pid,identity).data.cameras[0].pose.model_dump(mode='json')
    clip=camera_move(presetId=preset,parameters=dict(distance=1,center=pose['target'],orbitDirection='clockwise',sweep=sweep))
    assert query('director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=clip)['canApply']
    for direction in ['clockwise','counterclockwise']:
        clip['parameters']['orbitDirection']=direction
        current=stored_stage(store,pid,identity)
        receipt=put_move(project, current, identity, clip)
        assert receipt.status=='applied',receipt
        assert query('director.cameraMove.get',objectId=identity)['cameras'][0]['clips'][0]['parameters']==clip['parameters']

def test_orbit_rejects_derived_overflow_and_zero_radius_atomically(project):
    store,pid,session=project;identity, document = new_director_document(pid)
    current = create_stored_stage(project, document);before=store.snapshot(pid)
    for center in [dict(x=-1e308,y=0,z=-1e308),document['data']['cameras'][0]['pose']['position']]:
        clip=camera_move(presetId='orbit',parameters=dict(center=center,orbitDirection='clockwise',sweep=360))
        receipt=put_move(project, current, identity, clip)
        assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_geometry',receipt
        assert store.snapshot(pid)==before

def test_orbit_endpoint_joins_share_seam_overlap_and_hold_ownership(project):
    store,pid,session=project;identity, document = new_director_document(pid)
    pose=dict(position=dict(x=0,y=2,z=10),target=dict(x=0,y=1,z=0),fov=45)
    document['data']['cameras'][0]['pose']=pose
    create_document(project, document)
    first=camera_move('arc',presetId='half-arc',start=1,duration=1,startingPose=pose,parameters=dict(center=dict(x=0,y=1,z=0),orbitDirection='clockwise',sweep=180))
    current=stored_stage(store,pid,identity)
    assert put_move(project, current, identity, first).status=='applied'
    joined=dict(position=dict(x=0,y=2,z=-10),target=dict(x=0,y=1,z=0),fov=45)
    second=camera_move('return',presetId='orbit',start=3,duration=1,startingPose=joined,parameters=dict(center=dict(x=0,y=1,z=0),orbitDirection='counterclockwise',sweep=90))
    current=stored_stage(store,pid,identity)
    assert put_move(project, current, identity, second).status=='applied'
    before=store.snapshot(pid)
    for change,code in [({'start':1.5},'camera_move_overlap'),({'startingPose':pose},'camera_move_seam'),({'parameters':dict(center=joined['position'],orbitDirection='clockwise',sweep=90)},'camera_move_geometry')]:
        current=stored_stage(store,pid,identity)
        receipt=put_move(project, current, identity, {**second, **change})
        assert receipt.status=='rejected' and receipt.issues[0].code==code,receipt
        assert store.snapshot(pid)==before

def test_orbit_rejects_finite_midpath_viewing_vector_collapse(project):
    store,pid,session=project;identity, document = new_director_document(pid)
    pose=front_pose()
    document['data']['cameras'][0]['pose']=pose
    current = create_stored_stage(project, document);before=store.snapshot(pid)
    clip=camera_move(presetId='orbit',startingPose=pose,parameters=dict(center=dict(x=1e18,y=0,z=0),orbitDirection='clockwise',sweep=180))
    receipt=put_move(project, current, identity, clip)
    assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_geometry'
    assert store.snapshot(pid)==before




@pytest.mark.parametrize('preset,params',[('pan-left',dict(angle=90)),('pan-right',dict(angle=90)),('tilt',dict(angle=60,tiltDirection='up'))])
def test_angular_moves_discover_target_ownership_and_preserve_independent_position(project,preset,params):
    store,pid,session=project;identity, document = new_director_document(pid)
    pose=front_pose()
    document['data']['cameras'][0]['pose']=pose
    create_document(project, document)
    def query(kind,**values):
        return CreationCanvas(store).query_snapshot(stage_query(pid, kind, **values))
    contract=next(p for p in query('director.cameraMove.presets') if p['id']==preset)
    assert contract['controlledChannels']==['target']
    assert contract['parameters']['angle']['unit']=='deg'
    clip=camera_move(presetId=preset,startingPose=pose,parameters=params)
    assert query('director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=clip)['canApply']
    current=stored_stage(store,pid,identity)
    receipt=put_move(project, current, identity, clip)
    assert receipt.status=='applied',receipt
    current=stored_stage(store,pid,identity)
    data=current.data.model_dump(mode='json')
    data['cameras'][0]['channels']['position']=[dict(id='p0',time=0,value=dict(x=0,y=0,z=10)),dict(id='start',time=1,value=dict(x=0,y=0,z=10)),dict(id='p1',time=4,value=dict(x=3,y=2,z=12))]
    data['cameras'][0]['channels']['focalLength']=[dict(id='f0',time=0,value=45),dict(id='f1',time=4,value=30)]
    result=edit_document(project, 'editor.save', current,
        document={**current.model_dump(mode='json'), 'data': data})
    assert result.status=='applied',result
    queried=query('director.cameraMove.get',objectId=identity)['cameras'][0]['clips'][0]
    assert queried['id']==clip['id'] and queried['parameters']['angle']==params['angle']
    changed={**clip,'parameters':{**params,'angle':45}}
    preview=query('director.cameraMove.preview',objectId=identity,cameraId='camera-1',clip=changed,applyStartingComposition=True)
    assert preview['canApply'] and preview['preservedChannels']==['position','roll','focalLength']
    current=stored_stage(store,pid,identity)
    receipt=put_move(project, current, identity, changed, applyStartingComposition=True)
    assert receipt.status=='applied',receipt
    saved=stored_stage(store,pid,identity)
    assert saved.data.cameras[0].channels.position==current.data.cameras[0].channels.position
    assert saved.data.cameras[0].channels.focalLength==current.data.cameras[0].channels.focalLength
    reopened=reopen_store(store)
    assert stored_stage(reopened,pid,identity)==saved
    deleted=edit_document(project, 'director.cameraMove.delete', saved, documentId=identity, cameraId='camera-1',
        clipId=clip['id'])
    assert deleted.status=='applied'
    current=stored_stage(store,pid,identity)
    assert edit_document(project, 'history.undo', current, targetCommandId=deleted.commandId).status=='applied'
    assert stored_stage(store,pid,identity).data.cameras[0].moveClips==saved.data.cameras[0].moveClips


def test_angular_effective_position_join_and_malformed_other_recipe_reject_atomically(project):
    store,pid,session=project;identity, document = new_director_document(pid)
    pose=front_pose()
    camera=document['data']['cameras'][0];camera['pose']=pose
    camera['channels']=dict(position=[dict(id='a',time=0,value=pose['position']),dict(id='start',time=1,value=pose['position']),dict(id='b',time=6,value=dict(x=6,y=0,z=10))])
    first=camera_move('left',presetId='pan-left',startingPose=pose,parameters=dict(angle=90))
    camera['moveClips']=[first]
    create_document(project, document)
    second=camera_move('right',presetId='pan-right',start=3,startingPose=dict(position=dict(x=2.4,y=0,z=10),target=dict(x=-7.6,y=0,z=10),fov=45),parameters=dict(angle=90))
    current=stored_stage(store,pid,identity)
    assert put_move(project, current, identity, second).status=='applied'
    current=stored_stage(store,pid,identity);raw=current.model_dump(mode='json')
    raw['data']['cameras'][0]['channels']['position'][2]['value']['x']=12
    assert edit_document(project, 'editor.save', current, document=raw).status=='applied'
    current=stored_stage(store,pid,identity);raw=current.model_dump(mode='json');before=store.snapshot(pid)
    raw['data']['cameras'][0]['moveClips'].append(camera_move('invalid',presetId='orbit',start=5,duration=1,parameters=dict(distance=1)))
    receipt=edit_document(project, 'editor.save', current, document=raw)
    assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_geometry',receipt
    assert store.snapshot(pid)==before

@pytest.mark.parametrize('case',['zero','vertical','huge-position','tilt-crossing','missing-angle','missing-direction'])
def test_angular_invalid_geometry_rejects_put_and_generic_save_atomically(project,case):
    store,pid,session=project;identity, document = new_director_document(pid)
    pose=front_pose()
    camera=document['data']['cameras'][0];camera['pose']=pose
    current = create_stored_stage(project, document);raw=current.model_dump(mode='json');camera=raw['data']['cameras'][0]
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
        with pytest.raises(ValidationError):
            edit_document(project, 'editor.save', current, document=raw)
        assert store.snapshot(pid)==before
        return
    receipt=edit_document(project, 'editor.save', current, document=raw)
    assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_geometry',receipt
    assert store.snapshot(pid)==before
    if case not in {'interior','animated-zero','huge-position'}:
        receipt=put_move(project, current, identity, clip)
        assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_geometry',receipt
        assert store.snapshot(pid)==before


def test_angular_join_to_position_move_uses_effective_static_key_baseline(project):
    store,pid,session=project;identity, document = new_director_document(pid)
    pose=front_pose()
    camera=document['data']['cameras'][0];camera['pose']=pose
    camera['channels']=dict(position=[dict(id='static',time=0,value=dict(x=5,y=0,z=10))])
    camera['moveClips']=[camera_move('pan',presetId='pan-left',startingPose={**pose,'position':dict(x=5,y=0,z=10)},parameters=dict(angle=90))]
    current = create_stored_stage(project, document)
    next_clip=camera_move('push',start=3,duration=1,startingPose=dict(position=dict(x=5,y=0,z=10),target=dict(x=-5,y=0,z=15),fov=45))
    receipt=put_move(project, current, identity, next_clip)
    assert receipt.status=='applied',receipt


def test_angular_positive_start_checks_actual_manual_target_before_accepting_unowned_position_changes(project):
    store,pid,session=project;identity, document = new_director_document(pid)
    pose=front_pose()
    document['data']['cameras'][0]['pose']=pose
    current = create_stored_stage(project, document);before=store.snapshot(pid)
    stale=camera_move(presetId='pan-left',startingPose={**pose,'position':dict(x=1,y=0,z=10)},parameters=dict(angle=30))
    receipt=put_move(project, current, identity, stale)
    assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_seam'
    assert store.snapshot(pid)==before
    correct={**stale,'startingPose':pose}
    assert put_move(project, current, identity, correct).status=='applied'
    current=stored_stage(store,pid,identity);raw=current.model_dump(mode='json');before=store.snapshot(pid)
    raw['data']['cameras'][0]['channels']['position']=[dict(id='a',time=0,value=pose['position']),dict(id='b',time=4,value=dict(x=4,y=0,z=10))]
    receipt=edit_document(project, 'editor.save', current, document=raw)
    assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_seam'
    assert store.snapshot(pid)==before
    raw['data']['cameras'][0]['channels']['position'].insert(1,dict(id='start',time=1,value=pose['position']))
    assert edit_document(project, 'editor.save', current, document=raw).status=='applied'
    current=stored_stage(store,pid,identity);raw=current.model_dump(mode='json')
    raw['data']['cameras'][0]['moveClips'][0]['start']=0
    raw['data']['cameras'][0]['channels']['position'].pop(1)
    assert edit_document(project, 'editor.save', current, document=raw).status=='applied'


def test_angular_rejects_finite_manual_position_keys_with_overflowing_interpolation_delta(project):
    store,pid,session=project;identity, document = new_director_document(pid)
    pose=dict(position=dict(x=0,y=0,z=0),target=dict(x=0,y=0,z=-1e307),fov=45)
    camera=document['data']['cameras'][0];camera['pose']=pose
    camera['channels']=dict(position=[dict(id='a',time=0,value=dict(x=-1e308,y=0,z=0)),dict(id='b',time=4,value=dict(x=1e308,y=0,z=0))])
    current = create_stored_stage(project, document);before=store.snapshot(pid)
    clip=camera_move(presetId='pan-left',start=0,startingPose=pose,parameters=dict(angle=30))
    receipt=put_move(project, current, identity, clip)
    assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_geometry',receipt
    assert store.snapshot(pid)==before


def test_roll_discovery_commands_preserve_independent_channels_and_bank(project):
    contract=next(p for p in CAMERA_MOVE_PRESETS if p['id']=='roll')
    assert contract['controlledChannels']==['roll']
    assert contract['parameters']['angle']['min']==-180
    store,pid,session=project;identity, document = new_director_document(pid)
    pose=front_pose(roll=.5)
    document['data']['cameras'][0]['pose']=pose
    current = create_stored_stage(project, document)
    clip=camera_move(presetId='roll',startingPose=pose,parameters=dict(angle=-90))
    result=put_move(project, current, identity, clip)
    assert result.status=='applied',result
    current=stored_stage(store,pid,identity);raw=current.model_dump(mode='json')
    raw['data']['cameras'][0]['pose']['position']['x']=2
    raw['data']['cameras'][0]['pose']['fov']=60
    result=edit_document(project, 'editor.save', current, document=raw)
    assert result.status=='applied',result
    reopened=stored_stage(store,pid,identity)
    assert reopened.data.cameras[0].pose.position.x==2
    assert reopened.data.cameras[0].pose.fov==60
    assert reopened.data.cameras[0].moveClips[0].parameters.angle==-90
    clip['name']='renamed after independent edits'
    result=put_move(project, reopened, identity, clip)
    assert result.status=='applied',result
    updated=stored_stage(store,pid,identity)
    assert updated.data.cameras[0].pose.position.x==2 and updated.data.cameras[0].pose.fov==60


@pytest.mark.parametrize('case',['animated-roll','stale-roll'])
def test_roll_rejects_unrenderable_paths_and_bank_conflicts_atomically(project,case):
    store,pid,session=project;identity, raw = new_director_document(pid)
    pose=front_pose()
    raw['data']['cameras'][0]['pose']=pose
    current = create_stored_stage(project, raw);raw=current.model_dump(mode='json');camera=raw['data']['cameras'][0]
    parameters=dict(angle=90)
    if case=='animated-roll':camera['channels']['roll']=[dict(id='a',time=0,value=0.0),dict(id='b',time=6,value=0.4)]
    clip=camera_move(presetId='roll',startingPose=pose,parameters=parameters)
    if case=='stale-roll':clip['startingPose']={**pose,'roll':0.9}
    camera['moveClips']=[clip]
    before=store.snapshot(pid)
    receipt=edit_document(project, 'editor.save', current, document=raw)
    assert receipt.status=='rejected',receipt
    assert receipt.issues[0].code==('camera_move_animation' if case=='animated-roll' else 'camera_move_seam' if case=='stale-roll' else 'camera_move_geometry')
    assert store.snapshot(pid)==before


def test_roll_validation_rejects_malformed_later_curves_without_partial_write(project):
    store,pid,session=project;identity, raw = new_director_document(pid)
    pose=front_pose()
    raw['data']['cameras'][0]['pose']=pose
    current = create_stored_stage(project, raw);raw=current.model_dump(mode='json')
    raw['data']['cameras'][0]['moveClips']=[camera_move('r',presetId='roll',startingPose=pose,parameters=dict(angle=90)),camera_move('bad',presetId='orbit',start=3,duration=1,startingPose=pose,parameters={})]
    before=store.snapshot(pid)
    result=edit_document(project, 'editor.save', current, document=raw)
    assert result.status=='rejected' and result.issues[0].code=='camera_move_geometry'
    assert store.snapshot(pid)==before


@pytest.mark.parametrize('language,fragment',[('en-US','Roll requires'),('zh-CN','滚转需要')])
def test_roll_geometry_rejections_are_readable_in_both_languages(project,language,fragment):
    store,pid,session=project;identity=uuid4()
    send(store,pid,'editor.create',session=session,document=director_document(pid,identity))
    current=stored_stage(store,pid,identity)
    current=stored_stage(store,pid,identity)
    updated=current.model_dump(mode='json')
    updated['data']['cameras'][0]['channels']['position']=[dict(id='a',time=0,value=dict(x=1e308,y=0,z=10)),dict(id='b',time=4,value=dict(x=-1e308,y=0,z=10))]
    assert edit_document(project, 'editor.save', current, document=updated).status=='applied'
    current=stored_stage(store,pid,identity)
    clip=camera_move(presetId='roll',parameters=dict(angle=90))
    command = move_command(pid, current, identity, clip)
    http=http_client(store.local, session, language)
    response=http.post(f'/api/creation/projects/{pid}/commands',json=command.model_dump(mode='json'))
    assert response.status_code==200 and response.json()['status']=='rejected'
    assert response.json()['issues'][0]['code']=='camera_move_geometry'
    assert fragment in response.json()['issues'][0]['message']
    assert stored_stage(store,pid,identity)==current


def test_dolly_zoom_commands_expose_coupled_fov_and_preserve_anchor_recipe_after_reopen(project):
    store,pid,session=project
    did, raw = new_director_document(pid)
    pose=front_pose(fov=90)
    raw['data']['cameras'][0]['pose']=pose
    create_document(project, raw)
    service=CreationCanvas(store)
    def query(kind,**values):return service.query_snapshot(stage_query(pid, kind, **values))
    contract=next(p for p in query('director.cameraMove.presets') if p['id']=='dolly-zoom')
    assert contract['controlledChannels']==['position','target','focalLength']
    clip=camera_move(presetId='dolly-zoom',startingPose=pose,parameters=dict(anchor=dict(x=0,y=0,z=0),distance=5))
    before=store.snapshot(pid)
    preview=query('director.cameraMove.preview',objectId=did,cameraId='camera-1',clip=clip)
    assert preview['canApply'] and preview['preservedChannels']==['roll']
    assert preview['coupledLens']['unit']=='deg' and preview['coupledLens']['startFov']==90
    assert preview['coupledLens']['endFov']==pytest.approx(126.86989764584402)
    assert store.snapshot(pid)==before
    current=stored_stage(store,pid,did)
    receipt=put_move(project, current, did, clip)
    assert receipt.status=='applied'
    reopened=reopen_store(store).snapshot(pid)
    saved=next(d for d in reopened.editorDocuments if d.id==did)
    assert saved.data.cameras[0].moveClips[0].parameters.anchor.model_dump()==dict(x=0,y=0,z=0)
    assert saved.data.cameras[0].moveClips[0].parameters.distance==5


@pytest.mark.parametrize('case', ['missing-anchor','off-axis','cross-anchor','tiny-separation','wide-limit','narrow-limit','zero-distance','lens-keys','overflow','precision','unrepresentable'])
def test_dolly_zoom_rejects_unprovable_projection_and_channel_conflicts_atomically(project,case):
    store,pid,session=project;did, raw = new_director_document(pid)
    pose=front_pose(fov=90)
    raw['data']['cameras'][0]['pose']=pose
    create_document(project, raw)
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
    if case=='lens-keys':
        updated=current.model_dump(mode='json')
        updated['data']['cameras'][0]['channels']['focalLength']=[dict(id='a',time=0,value=90),dict(id='b',time=6,value=60)]
        assert edit_document(project, 'editor.save', current, document=updated).status=='applied'
        current=stored_stage(store,pid,did)
    before=store.snapshot(pid)
    receipt=put_move(project, current, did, clip)
    assert receipt.status=='rejected'
    assert receipt.issues[0].code in {'camera_move_geometry','camera_move_animation'}
    assert store.snapshot(pid)==before


def test_camera_move_review_discloses_spanning_curve_and_binds_replacement(project):
    store, pid, session = project
    identity, raw = new_director_document(pid)
    raw['data']['cameras'][0]['channels'] = dict(position=[
        dict(id='a',time=0,value=dict(x=9,y=3.5,z=7)),
        dict(id='b',time=.5,value=CAMERA['position'],transition=dict(kind='bezier',controlPoints=[.2,.7,.6,.9])),
        dict(id='c',time=5,value=dict(x=3,y=3.5,z=7))],target=[],roll=[],focalLength=[])
    current = create_stored_stage(project, raw)
    camera=current.data.cameras[0].model_dump(mode='json')
    pose={**CAMERA,'position':sample_channel(camera,'position',1)}
    clip=camera_move('m'*100,startingPose=pose)
    query=lambda: preview_move(store, pid, identity, clip)
    before=store.snapshot(pid)
    review=query()
    assert not review['canApply'] and review['reason']=='camera_move_animation'
    assert review['impact']['cameraId']=='camera-1'
    assert review['impact']['channels']==['position']
    assert review['impact']['affectedRange']==dict(start=.5,end=6)
    assert set(review['impact']['reasons'])=={'interpolation','boundary_anchor','endpoint_hold'}
    assert review['replacement']['canApply']
    assert store.snapshot(pid)==before
    rejected=put_move(project, current, identity, clip)
    assert rejected.status=='rejected'
    approved=review['replacement']['review']
    receipt=put_move(project, current, identity, clip, replacementReview=approved)
    assert receipt.status=='applied'
    replay = move_command(pid, current, identity, clip, command_id=receipt.commandId,
                          replacementReview=approved)
    assert store.execute(replay,session=session)==receipt
    saved=stored_stage(store,pid,identity)
    saved_camera=saved.data.cameras[0].model_dump(mode='json')
    for t in [i/200 for i in range(100)]:
        assert sample_channel(saved_camera,'position',t)==sample_channel(camera,'position',t)
    from math import hypot
    end=effective_pose(saved_camera,3)
    assert hypot(*(end['position'][axis]-pose['position'][axis] for axis in ('x','y','z')))==pytest.approx(1)
    assert effective_pose(saved_camera,6)==end
    assert len(saved_camera['channels']['position'])==3
    assert saved_camera['channels']['position'][-1]['time']==1
    deleted=edit_document(project, 'director.cameraMove.delete', saved, documentId=identity, cameraId='camera-1',
        clipId=clip['id'])
    assert deleted.status=='applied'
    assert stored_stage(store,pid,identity).data.cameras[0].channels.position==saved.data.cameras[0].channels.position
    current=stored_stage(store,pid,identity)
    assert edit_document(project, 'history.undo', current, targetCommandId=deleted.commandId).status=='applied'
    current=stored_stage(store,pid,identity)
    assert edit_document(project, 'history.undo', current, targetCommandId=receipt.commandId).status=='applied'
    restored=stored_stage(store,pid,identity)
    assert restored.data==before.editorDocuments[0].data
    stale=put_move(project, restored, identity, clip, replacementReview=approved)
    assert stale.status=='rejected' and stale.issues[0].code=='camera_move_review_stale'


@pytest.mark.parametrize('kind',['director.apply','editor.save','creation.batch'])
def test_whole_document_save_cannot_erase_curve_to_evade_replacement_review(project,kind):
    store,pid,session=project
    identity=uuid4()
    raw=director_document(pid,identity,camera_keyframes=[dict(id='a',time=0,value=CAMERA),dict(id='b',time=5,value={**CAMERA,'position':dict(x=3,y=3.5,z=7)})])
    current = create_stored_stage(project, raw)
    proposed=current.model_dump(mode='json')
    proposed['data']['cameras'][0]['channels']['position']=[]
    proposed['data']['cameras'][0]['keyframes']=[]
    proposed['data']['cameras'][0]['moveClips']=[camera_move()]
    before=store.snapshot(pid)
    if kind=='creation.batch':
        erased=__import__('copy').deepcopy(proposed);erased['data']['cameras'][0].pop('moveClips')
        receipt=send(store,pid,kind,session=session,versions=[ver('editor_document',current)],operations=[dict(type='editor.save',payload=dict(document=erased)),dict(type='director.cameraMove.put',payload=dict(documentId=identity,cameraId='camera-1',clip=camera_move()))])
    else:
        receipt=edit_document(project, kind, current, document=proposed)
    assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_review_required'
    assert store.snapshot(pid)==before


@pytest.mark.parametrize('preset,channel',[
    ('push-in','position'),('pull-out','position'),('lateral','position'),('rise','position'),('descend','position'),
    ('orbit','position'),('half-arc','position'),('pan-left','target'),('pan-right','target'),('tilt','target'),('roll','roll'),('dolly-zoom','focalLength')])
def test_all_presets_share_reviewed_channel_replacement_and_failed_apply_rolls_back(project,preset,channel):
    store,pid,session=project;identity, raw = new_director_document(pid)
    pose=dict(position=dict(x=0,y=2,z=10),target=dict(x=0,y=2,z=0),fov=45)
    camera=raw['data']['cameras'][0];camera['pose']=pose
    first=45 if channel=='focalLength' else 0.0 if channel=='roll' else pose[channel]
    last=55 if channel=='focalLength' else 0.4 if channel=='roll' else {**first,'x':.2}
    camera['channels']=dict(position=[],target=[],roll=[],focalLength=[])
    camera['channels'][channel]=[dict(id='first',time=0,value=first),dict(id='last',time=5,value=last)]
    current = create_stored_stage(project, raw);base=current.data.cameras[0].model_dump(mode='json')
    opening=effective_pose(base,1)
    params=dict(distance=1,viewingPolicy='fixed-target',direction='right',center=opening['target'],orbitDirection='clockwise',sweep=180 if preset=='half-arc' else 90,angle=30,tiltDirection='up',anchor=opening['target'])
    clip=camera_move(presetId=preset,startingPose=opening,parameters=params)
    def review(recipe):
        return preview_move(store, pid, identity, recipe)
    checked=review(clip)
    assert checked['impact']['channels']==[channel]
    assert not checked['canApply'] and checked['replacement']['canApply'],checked
    before=store.snapshot(pid)
    changed={**clip,'name':'edited after review'}
    rejected=put_move(project, current, identity, changed, replacementReview=checked['replacement']['review'])
    assert rejected.status=='rejected' and rejected.issues[0].code=='camera_move_review_stale'
    assert store.snapshot(pid)==before
    if preset=='push-in':
        invalid={**clip,'parameters':dict(distance=50)}
        invalid_review=review(invalid)
        assert not invalid_review['replacement']['canApply']
        rejected=put_move(project, current, identity, invalid,
            replacementReview=invalid_review['replacement']['review'])
        assert rejected.status=='rejected' and rejected.issues[0].code=='camera_move_geometry'
        assert store.snapshot(pid)==before
    receipt=put_move(project, current, identity, clip, replacementReview=checked['replacement']['review'])
    assert receipt.status=='applied',receipt
    reopened=reopen_store(store).snapshot(pid)
    saved=next(d for d in reopened.editorDocuments if d.id==identity)
    assert saved.data.cameras[0].moveClips[0].presetId==preset
    assert saved.data.shots==current.data.shots and saved.data.duration==6
    for independent in {'position','target','roll','focalLength'}-{channel}:
        assert getattr(saved.data.cameras[0].channels,independent)==getattr(current.data.cameras[0].channels,independent)


def test_replacement_preserves_distinct_channel_boundaries_and_earlier_bezier_samples(project):
    store,pid,session=project;identity, raw = new_director_document(pid)
    camera=raw['data']['cameras'][0]
    camera['channels']=dict(position=[
        dict(id='p0',time=0,value=dict(x=9,y=3.5,z=7),transition=dict(kind='bezier',controlPoints=[.1,.9,.6,.2])),
        dict(id='p1',time=1,value=CAMERA['position']),dict(id='p3',time=3,value=CAMERA['position']),dict(id='p5',time=5,value=dict(x=3,y=3.5,z=7))],
        target=[dict(id='t0',time=0,value=CAMERA['target']),dict(id='t1',time=.5,value=CAMERA['target'],transition=dict(kind='bezier',controlPoints=[.2,.8,.7,.9])),dict(id='t4',time=4,value=dict(x=1,y=1,z=0))],roll=[],focalLength=[])
    current = create_stored_stage(project, raw);original=current.data.cameras[0].model_dump(mode='json')
    clip=camera_move(start=2,startingPose=effective_pose(original,2))
    checked=preview_move(store, pid, identity, clip)
    assert checked['impact']['affectedRange']==dict(start=.5,end=6)
    assert checked['impact']['channelRanges']==dict(position=dict(start=2,end=6),target=dict(start=.5,end=6))
    receipt=put_move(project, current, identity, clip, replacementReview=checked['replacement']['review'])
    assert receipt.status=='applied',receipt
    saved=stored_stage(store,pid,identity).data.cameras[0].model_dump(mode='json')
    for i in range(400):
        t=i/200
        assert sample_channel(saved,'position',t)==sample_channel(original,'position',t)
        if t<.5:assert sample_channel(saved,'target',t)==sample_channel(original,'target',t)


def test_reviewed_replacement_http_and_agent_share_atomic_draft_and_stale_basis(tmp_path):
    local=LocalProjects(tmp_path)
    async def journey(source):
        store=CreationProjects(local);pid=uuid4();identity=uuid4();session=str(uuid4())
        send(store,pid,'project.create',name=source);store.open(pid,session)
        raw=director_document(pid,identity,camera_keyframes=[dict(id='a',time=0,value=CAMERA),dict(id='b',time=5,value={**CAMERA,'position':dict(x=3,y=3.5,z=7)})])
        assert send(store,pid,'editor.create',session=session,document=raw).status=='applied'
        current=stored_stage(store,pid,identity)
        clip=camera_move(startingPose=effective_pose(current.data.cameras[0].model_dump(mode='json'),1))
        tools=AgentTools(store,None,None)
        http=http_client(local, session, 'en-US')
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
        assert send(store,pid,'history.undo',session=session,versions=[ver('editor_document',saved)],targetCommandId=accepted['commandId']).status=='applied'
        assert stored_stage(store,pid,identity).data==current.data
        return review['impact'],saved.data.cameras[0].model_dump(mode='json'),rejected['issues'][0]['code']
    assert asyncio.run(journey('ui'))==asyncio.run(journey('agent'))


@pytest.mark.parametrize('later_change',['recipe','curve'])
def test_batch_cannot_change_reviewed_recipe_or_controlled_curves_after_approval(project,later_change):
    store,pid,session=project;identity=uuid4();raw=director_document(pid,identity,camera_keyframes=[dict(id='a',time=0,value=CAMERA),dict(id='b',time=5,value={**CAMERA,'position':dict(x=3,y=3.5,z=7)})])
    current = create_stored_stage(project, raw)
    clip=camera_move(startingPose=effective_pose(current.data.cameras[0].model_dump(mode='json'),1))
    checked=preview_move(store, pid, identity, clip)
    first=dict(type='director.cameraMove.put',payload=dict(documentId=identity,cameraId='camera-1',clip=clip,replacementReview=checked['replacement']['review']))
    if later_change=='recipe':
        last=dict(type='director.cameraMove.put',payload=dict(documentId=identity,cameraId='camera-1',clip={**clip,'name':'Changed after approval'}))
    else:
        changed=current.model_dump(mode='json');camera=changed['data']['cameras'][0]
        camera['channels']['position']=[];camera['keyframes']=[];camera['pose']=clip['startingPose'];camera['moveClips']=[clip]
        last=dict(type='editor.save',payload=dict(document=changed))
    before=store.snapshot(pid)
    rejected=edit_document(project, 'creation.batch', current, operations=[first, last])
    assert rejected.status=='rejected' and rejected.issues[0].code=='camera_move_review_stale',rejected
    assert store.snapshot(pid)==before


def test_camera_move_preview_discloses_channel_seam_and_explicit_scoped_alignment(project):
    store,pid,session=project
    identity, raw = new_director_document(pid)
    raw['data']['cameras'][0]['moveClips']=[camera_move()]
    current = create_stored_stage(project, raw)
    proposed=camera_move('next',start=3,duration=1)
    before=store.snapshot(pid)
    preview=preview_move(store, pid, identity, proposed)
    assert preview['reason']=='camera_move_seam'
    seam=preview['seams'][0]
    assert (seam['clipId'],seam['time'],seam['channel'],seam['tolerance'])==('next',3,'position',1e-6)
    assert seam['actual']==CAMERA['position'] and seam['expected']!=seam['actual']
    assert store.snapshot(pid)==before
    aligned=seam['alignedClip']
    command = move_command(pid, current, identity, aligned)
    receipt=store.execute(command,session=session)
    assert receipt.status=='applied'
    assert store.execute(command,session=session)==receipt
    reopened=reopen_store(store).snapshot(pid)
    assert reopened.editorDocuments[0].data.cameras[0].moveClips[1].startingPose.model_dump()==aligned['startingPose']
    latest=stored_stage(store,pid,identity)
    assert latest.data.cameras[0].moveClips[0]==current.data.cameras[0].moveClips[0]
    assert edit_document(project, 'history.undo', latest, targetCommandId=receipt.commandId).status=='applied'
    assert stored_stage(store,pid,identity).data==current.data


@pytest.mark.parametrize('delta,expected',[(5e-7,'applied'),(.01,'rejected')])
def test_camera_move_admission_tolerates_noise_but_rejects_actual_channel_discontinuity(project,delta,expected):
    import copy
    store,pid,session=project;identity, raw = new_director_document(pid)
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
    import copy
    store,pid,session=project;identity, raw = new_director_document(pid)
    c=raw['data']['cameras'][0]
    c['moveClips']=[camera_move(start=.25,duration=1.25)]
    c['channels']=dict(position=[],target=[dict(id='resume',time=2.25,value=CAMERA['target']),dict(id='later',time=4.25,value={**CAMERA['target'],'x':2})],roll=[],focalLength=[])
    create_document(project, raw)
    reloaded=reopen_store(store).snapshot(pid).editorDocuments[0]
    saved=reloaded.data.cameras[0].model_dump(mode='json')
    assert effective_pose(saved,2)['target']['x']==0
    assert effective_pose(saved,3.25)['target']['x']==1
    assert effective_pose(saved,4.25)['target']['x']==2
    before=stored_stage(store,pid,identity)
    bad=before.model_dump(mode='json');bad['data']['cameras'][0]['channels']['target'][0]['value']['x']=.1
    result=edit_document(project, 'editor.save', before, document=bad)
    assert result.status=='rejected' and result.issues[0].code=='camera_move_animation'
    assert stored_stage(store,pid,identity)==before


def test_editing_earlier_endpoint_requires_explicit_neighbor_alignment_in_one_atomic_save(project):
    import copy
    store,pid,session=project;identity, raw = new_director_document(pid)
    first=camera_move(start=.125,duration=1.375)
    second=camera_move('next',start=1.5,duration=1.125,startingPose=endpoint(first))
    raw['data']['cameras'][0]['moveClips']=[first,second]
    before = create_stored_stage(project, raw)
    changed=copy.deepcopy(first);changed['parameters']['distance']=2
    rejected=put_move(project, before, identity, changed)
    assert rejected.status=='rejected' and '.next.position@1.5s' in rejected.issues[0].field
    assert stored_stage(store,pid,identity)==before
    document=before.model_dump(mode='json');camera=document['data']['cameras'][0];camera['moveClips'][0]=changed
    camera['moveClips'][1]=seam_details(camera)[0]['alignedClip']
    command = document_command(pid, 'editor.save', before, document=document)
    receipt=store.execute(command,session=session)
    assert receipt.status=='applied' and store.execute(command,session=session)==receipt
    after=stored_stage(store,pid,identity)
    assert after.data.cameras[0].channels==before.data.cameras[0].channels
    assert after.data.cameras[0].moveClips[1].start==1.5
    assert after.data.cameras[0].moveClips[1].parameters==before.data.cameras[0].moveClips[1].parameters
    stale=store.execute(command.model_copy(update={'commandId':uuid4()}),session=session)
    assert stale.status=='rejected' and stale.issues[0].code=='revision_conflict'
    assert edit_document(project, 'history.undo', after, targetCommandId=receipt.commandId).status=='applied'
    assert stored_stage(store,pid,identity).data==before.data


def test_preview_preserves_continuous_manual_suffix_and_reviews_discontinuous_suffix_replacement(project):
    store,pid,session=project;identity, raw = new_director_document(pid)
    camera=raw['data']['cameras'][0]
    camera['channels']=dict(position=[],target=[dict(id='resume',time=2.25,value=CAMERA['target']),dict(id='middle',time=3.25,value={**CAMERA['target'],'x':1}),dict(id='last',time=4.25,value={**CAMERA['target'],'x':3})],roll=[],focalLength=[])
    create_document(project, raw)
    def preview(clip):
        return preview_move(store, pid, identity, clip)
    proposed=camera_move(start=.25,duration=1.25)
    good=preview(proposed)
    assert good['canApply'] and good['impact']['channels']==[]
    current=stored_stage(store,pid,identity);bad=current.model_dump(mode='json')
    bad['data']['cameras'][0]['channels']['target'][0]['value']['x']=.1
    assert edit_document(project, 'editor.save', current, document=bad).status=='applied'
    reviewed=preview(proposed)
    assert not reviewed['canApply'] and reviewed['reason']=='camera_move_animation'
    assert reviewed['impact']['channels']==['target']
    assert reviewed['impact']['affectedRange']==dict(start=0,end=6)
    assert reviewed['replacement']['canApply']
    assert any(s['kind']=='manual_anchor' and s['time']==2.25 and s['alignedClip'] is None for s in reviewed['seams'])
    current=stored_stage(store,pid,identity)
    result=put_move(project, current, identity, proposed, replacementReview=reviewed['replacement']['review'])
    assert result.status=='applied'


def test_slow_roll_suffix_resumes_without_pairwise_tolerance_hiding_authored_motion(project):
    store,pid,session=project;identity, raw = new_director_document(pid)
    c=raw['data']['cameras'][0]
    c['moveClips']=[camera_move(presetId='roll',start=.25,duration=1.25,parameters=dict(angle=0))]
    c['channels']=dict(position=[],target=[],focalLength=[],roll=[dict(id=f'roll-{i}',time=2+i*.1,value=i*5e-7) for i in range(21)])
    create_document(project, raw)
    saved=stored_stage(store,pid,identity).data.cameras[0].model_dump(mode='json')
    assert abs(effective_roll(saved,4)-1e-5)<1e-12


@pytest.mark.parametrize('target_x',[0,1])
def test_first_zero_time_angular_preview_matches_absolute_target_admission(project,target_x):
    store,pid,session=project;identity, raw = new_director_document(pid)
    raw['data']['cameras'][0]['pose']=front_pose()
    create_document(project, raw)
    clip=camera_move('opening-pan',presetId='pan-right',start=0,duration=1,startingPose=dict(position=dict(x=1,y=0,z=10),target=dict(x=target_x,y=0,z=0),fov=45),parameters=dict(angle=30))
    preview=preview_move(store, pid, identity, clip)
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
    result=put_move(project, current, identity, chosen)
    assert result.status=='applied'


def test_camera_move_conversion_materializes_owned_motion_and_undo_restores_recipe(project):
    store,pid,session=project
    did, raw = new_director_document(pid)
    raw['data']['cameras'][0]['moveClips']=[camera_move()]
    before = create_stored_stage(project, raw)
    original=before.data.cameras[0].model_dump(mode='json')
    command = document_command(pid, 'director.cameraMove.convert', before, documentId=did, cameraId='camera-1',
                               clipId='push-1')
    receipt=store.execute(command,session=session)
    assert receipt.status=='applied'
    assert store.execute(command,session=session)==receipt
    after=stored_stage(store,pid,did)
    camera=after.data.cameras[0].model_dump(mode='json')
    assert not camera.get('moveClips')
    assert len(camera['channels']['position'])>2
    assert camera['channels']['roll']==original['channels']['roll']
    assert camera['channels']['focalLength']==original['channels']['focalLength']
    for time in [0,.5,1,1.25,2,3,4,6]:
        assert all(abs(effective_pose(camera,time)[ch][a]-effective_pose(original,time)[ch][a])<1e-5 for ch in ('position','target') for a in ('x','y','z'))
    assert edit_document(project, 'history.undo', after, targetCommandId=receipt.commandId).status=='applied'
    restored=stored_stage(store,pid,did)
    assert restored.data.cameras==before.data.cameras


@pytest.mark.parametrize('preset,parameters',[
    ('push-in',dict(distance=2)),('pull-out',dict(distance=2)),
    ('lateral',dict(distance=2,direction='right',viewingPolicy='parallel-sightline')),
    ('rise',dict(distance=2,viewingPolicy='fixed-target')),('descend',dict(distance=2,viewingPolicy='parallel-sightline')),
    ('half-arc',dict(center=dict(x=0,y=0,z=0),sweep=180,orbitDirection='counterclockwise')),
    ('pan-left',dict(angle=90)),('pan-right',dict(angle=90)),('tilt',dict(angle=45,tiltDirection='up')),
    ('roll',dict(angle=150)),
    ('dolly-zoom',dict(distance=5,anchor=dict(x=0,y=0,z=0))),
])
def test_camera_move_conversion_preserves_every_supported_output_timestamp(project,preset,parameters):
    from math import hypot
    store,pid,session=project;did, raw = new_director_document(pid)
    pose=front_pose(roll=.12)
    raw['data']['cameras'][0]['pose']=pose
    move=camera_move('bake',presetId=preset,startingPose=pose,parameters=parameters,start=.375,duration=2.125)
    raw['data']['cameras'][0]['moveClips']=[move]
    before = create_stored_stage(project, raw);original=before.data.cameras[0].model_dump(mode='json')
    receipt=edit_document(project, 'director.cameraMove.convert', before, documentId=did, cameraId='camera-1',
        clipId='bake')
    assert receipt.status=='applied',json.dumps(receipt.model_dump(mode='json'))
    after=stored_stage(store,pid,did);camera=after.data.cameras[0].model_dump(mode='json')
    reopened=reopen_store(store).snapshot(pid).editorDocuments[0]
    assert reopened.data.cameras==after.data.cameras
    assert camera['pose']==original['pose'] and not camera.get('moveClips')
    for channel in set(camera['channels'])-set(controlled_channels(move)):
        assert camera['channels'][channel]==original['channels'][channel]
    maxima=dict(position=0.,target=0.,roll=0.,fov=0.)
    times=sorted({t/fps for fps in (24,25,30,50,60) for t in range(6*fps+1)}|{.375,2.5,.90625})
    for t in times:
        a,b=effective_pose(original,t),effective_pose(camera,t)
        for ch in ('position','target'):
            maxima[ch]=max(maxima[ch],hypot(*(a[ch][axis]-b[ch][axis] for axis in ('x','y','z'))))
        maxima['fov']=max(maxima['fov'],abs(a['fov']-b['fov']))
        maxima['roll']=max(maxima['roll'],abs(a['roll']-b['roll']))
    assert maxima['position']<3e-5 and maxima['target']<3e-5 and maxima['fov']<3e-5 and maxima['roll']<3e-7,maxima
    if preset=='half-arc':
        mid=effective_pose(camera,.375+2.125/2)['position']
        assert mid['x']==pytest.approx(-10,abs=3e-5) and mid['z']==pytest.approx(0,abs=3e-5)
    import os
    if directory:=os.environ.get('CAMERA_CONVERSION_FIXTURES'):
        Path(directory).mkdir(parents=True,exist_ok=True)
        Path(directory,f'{preset}.json').write_text(json.dumps(dict(before=before.data.model_dump(mode='json'),after=after.data.model_dump(mode='json'),maxima=maxima,times=times)))


def test_converted_later_move_releases_prior_hold_preserves_preroll_and_remains_editable(project):
    store,pid,session=project;did, raw = new_director_document(pid)
    first=camera_move('first',start=1,duration=1)
    second=camera_move('second',start=3,duration=1,startingPose=endpoint(first))
    raw['data']['cameras'][0]['moveClips']=[first,second]
    before = create_stored_stage(project, raw);original=before.data.cameras[0].model_dump(mode='json')
    receipt=edit_document(project, 'director.cameraMove.convert', before, documentId=did, cameraId='camera-1',
        clipId='second')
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
    assert edit_document(project, 'editor.save', after, document=edited).status=='applied'
    camera=stored_stage(store,pid,did).data.cameras[0].model_dump(mode='json')
    assert effective_pose(camera,4)['position']['x']==end['value']['x']
    assert camera['moveClips']==original['moveClips'][:1]


@pytest.mark.parametrize('channel',['position','target','roll','focalLength'])
def test_conversion_preserves_authentic_incoming_bezier_segment(project,channel):
    store,pid,session=project;did, raw = new_director_document(pid)
    camera=raw['data']['cameras'][0]
    pose=front_pose()
    if channel=='roll': pose=dict(pose,roll=.3)
    camera['pose']=pose
    camera['channels']=dict(position=[],target=[],roll=[],focalLength=[])
    end=45 if channel=='focalLength' else 0.3 if channel=='roll' else pose[channel]
    start=30 if channel=='focalLength' else 0.0 if channel=='roll' else {**end,'x':end['x']+1}
    camera['channels'][channel]=[dict(id='pre',time=0,value=start,transition=dict(kind='bezier',controlPoints=[.2,.8,.7,.9])),dict(id='join',time=1,value=end)]
    preset='roll' if channel=='roll' else 'dolly-zoom' if channel=='focalLength' else 'push-in'
    parameters=dict(angle=90) if channel=='roll' else dict(distance=2,anchor=pose['target']) if channel=='focalLength' else dict(distance=2)
    camera['moveClips']=[camera_move('bake',start=1,duration=2,startingPose=pose,presetId=preset,parameters=parameters)]
    before = create_stored_stage(project, raw);a=before.data.cameras[0].model_dump(mode='json')
    receipt=edit_document(project, 'director.cameraMove.convert', before, documentId=did, cameraId='camera-1',
        clipId='bake')
    assert receipt.status=='applied',receipt
    b=stored_stage(store,pid,did).data.cameras[0].model_dump(mode='json')
    for i in range(101):
        t=i/100
        x,y=sample_channel(a,channel,t),sample_channel(b,channel,t)
        assert abs(x-y)<1e-8 if channel in {'focalLength','roll'} else all(abs(x[axis]-y[axis])<1e-8 for axis in ('x','y','z'))


@pytest.mark.parametrize('preset',['dolly-zoom'])
def test_conversion_releases_each_owned_channel_after_an_earlier_recipe_and_keeps_manual_suffix(project,preset):
    store,pid,session=project;did, raw = new_director_document(pid)
    pose=front_pose()
    camera=raw['data']['cameras'][0];camera['pose']=pose
    parameters=dict(distance=1,anchor=pose['target'])
    first=camera_move('first',presetId=preset,startingPose=pose,start=.5,duration=1,parameters=parameters)
    second=camera_move('second',presetId=preset,startingPose=dict(endpoint(first)),start=2.5,duration=1,parameters=parameters)
    camera['moveClips']=[first,second];camera['channels']=dict(position=[],target=[],roll=[],focalLength=[])
    held=effective_pose(camera,4)
    for ch in ('position','target','focalLength'):
        value=held['fov' if ch=='focalLength' else ch]
        later=value-5 if ch=='focalLength' else {**value,'x':value['x']+.5}
        camera['channels'][ch]=[dict(id=f'{ch}-resume',time=4,value=value),dict(id=f'{ch}-later',time=6,value=later)]
    for ch in ('position','target','focalLength'):
        camera['channels'][ch][0].update(manualBoundary=True,holdIncoming=True)
        camera['channels'][ch].insert(0,dict(id=f'{ch}-baseline',time=0,value=pose['fov' if ch=='focalLength' else ch]))
    created=send(store,pid,'editor.create',session=session,document=raw)
    assert created.status=='applied',[i.code for i in created.issues]
    before=stored_stage(store,pid,did);a=before.data.cameras[0].model_dump(mode='json')
    receipt=edit_document(project, 'director.cameraMove.convert', before, documentId=did, cameraId='camera-1',
        clipId='second')
    assert receipt.status=='applied',[i.code for i in receipt.issues]
    after=stored_stage(store,pid,did);b=after.data.cameras[0].model_dump(mode='json')
    assert b['moveClips']==a['moveClips'][:1]
    for fps in (24,25,30,50,60):
        for i in range(fps*6+1):
            t=i/fps;pa,pb=effective_pose(a,t),effective_pose(b,t)
            assert all(abs(pa[ch][x]-pb[ch][x])<3e-5 for ch in ('position','target') for x in ('x','y','z'))
            assert abs(pa['fov']-pb['fov'])<3e-5
    assert edit_document(project, 'history.undo', after, targetCommandId=receipt.commandId).status=='applied'
    assert stored_stage(store,pid,did).data.cameras==before.data.cameras


def test_conversion_has_version_lock_replay_and_batch_rollback_guards(project):
    store,pid,session=project;did=uuid4();item_id=uuid4();raw=director_document(pid,did)
    raw['data']['cameras'][0]['moveClips']=[camera_move()]
    assert send(store,pid,'creation.batch',session=session,operations=[dict(type='editor.create',payload=dict(document=raw)),dict(type='canvas.show',payload=dict(item=dict(id=item_id,projectId=pid,kind='external',title='Stage',binding=dict(role='editor',objectRef=dict(id=did,kind='director')))))]).status=='applied'
    before=stored_stage(store,pid,did)
    payload=dict(documentId=did,cameraId='camera-1',clipId='push-1')
    failed=send(store,pid,'creation.batch',session=session,versions=[ver('editor_document',before)],operations=[dict(type='director.cameraMove.convert',payload=payload),dict(type='director.cameraMove.delete',payload={**payload,'clipId':'missing'})])
    assert failed.status=='rejected' and stored_stage(store,pid,did)==before
    command = document_command(pid, 'director.cameraMove.convert', before, **payload)
    with pytest.raises(ProjectError):store.execute(command,session=str(uuid4()))
    item=next(i for i in store.snapshot(pid).canvasItems if i.id==item_id)
    assert send(store,pid,'canvas.update',session=session,versions=[ver('canvas_item',item)],itemId=item_id,locked=True).status=='applied'
    receipt=store.execute(command,session=session)
    assert receipt.status=='rejected' and receipt.issues[0].code=='role_restricted'
    assert stored_stage(store,pid,did)==before
    item=next(i for i in store.snapshot(pid).canvasItems if i.id==item_id)
    assert send(store,pid,'canvas.update',session=session,versions=[ver('canvas_item',item)],itemId=item_id,locked=False).status=='applied'
    assert store.execute(command,session=session)==receipt
    applied=store.execute(command.model_copy(update={'commandId':uuid4()}),session=session)
    assert applied.status=='applied'
    stale=store.execute(command.model_copy(update={'commandId':uuid4()}),session=session)
    assert stale.status=='rejected' and stale.issues[0].code=='revision_conflict'
    changed=command.model_dump(mode='json');changed['payload']['clipId']='different'
    with pytest.raises(ProjectError):store.execute(parse_command(changed),session=session)


def test_conversion_precision_refusal_preserves_authoritative_project(project):
    store,pid,session=project;did, raw = new_director_document(pid)
    pose=dict(position=dict(x=0,y=0,z=1e12),target=dict(x=0,y=0,z=0),fov=45)
    raw['data']['cameras'][0].update(pose=pose,moveClips=[camera_move('huge',presetId='orbit',startingPose=pose,parameters=dict(center=pose['target'],sweep=270,orbitDirection='clockwise'))])
    create_document(project, raw)
    before=store.snapshot(pid);current=stored_stage(store,pid,did)
    receipt=edit_document(project, 'director.cameraMove.convert', current, documentId=did, cameraId='camera-1',
        clipId='huge')
    assert receipt.status=='rejected' and receipt.issues[0].code=='camera_move_conversion_precision'
    assert store.snapshot(pid)==before


def test_conversion_undo_refuses_later_committed_key_changes_without_partial_restoration(project):
    store,pid,session=project;did, raw = new_director_document(pid)
    raw['data']['cameras'][0]['moveClips']=[camera_move()]
    before = create_stored_stage(project, raw)
    receipt=edit_document(project, 'director.cameraMove.convert', before, documentId=did, cameraId='camera-1',
        clipId='push-1')
    assert receipt.status=='applied'
    converted=stored_stage(store,pid,did);changed=converted.model_dump(mode='json')
    changed['data']['cameras'][0]['channels']['position'][-1]['value']['x']+=1
    assert edit_document(project, 'editor.save', converted, document=changed).status=='applied'
    edited=stored_stage(store,pid,did)
    for basis in (converted,edited):
        failed=edit_document(project, 'history.undo', basis, targetCommandId=receipt.commandId)
        assert failed.status=='rejected' and failed.issues[0].code=='revision_conflict'
        assert stored_stage(store,pid,did)==edited


def test_camera_move_lost_response_reconciles_original_receipt_after_later_edit_and_disk_reopen(project):
    store, pid, session = project
    identity = uuid4()
    assert send(store, pid, 'editor.create', session=session,
                document=director_document(pid, identity)).status == 'applied'
    initial = stored_stage(store, pid, identity)
    operation = move_command(pid, initial, identity, camera_move())
    original_receipt = store.execute(operation, session=session)
    accepted = stored_stage(store, pid, identity)
    edited = put_move(project, accepted, identity, camera_move(parameters=dict(distance=2)))
    assert edited.status == 'applied'
    latest = store.snapshot(pid)
    reopened = reopen_store(store)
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
    final = reopen_store(store)
    camera = stored_stage(final, pid, identity).data.cameras[0]
    assert [effective_pose(camera.model_dump(mode='json'), time) for time in (0, 1, 1.5, 2, 3, 5)] == samples
    assert final.receipt(pid, operation.commandId) == original_receipt

@pytest.mark.parametrize('kind', ['director.duration.set', 'editor.save', 'director.apply'])
def test_duration_rejection_identifies_every_out_of_bounds_move_without_partial_write(project, kind):
    store,pid,session=project; identity, raw = new_director_document(pid)
    raw['data']['cameras'][0]['moveClips']=[camera_move('opening', start=1,duration=2)]
    other=deepcopy(raw['data']['cameras'][0]);other['id']='camera-2'
    other['moveClips']=[camera_move('closing',start=4,duration=1)]
    raw['data']['cameras'].append(other)
    before = create_stored_stage(project, raw)
    proposed=before.model_dump(mode='json');proposed['data']['duration']=2
    payload=dict(documentId=identity,duration=2) if kind=='director.duration.set' else dict(document=proposed)
    rejected=send(store,pid,kind,session=session,versions=[ver('editor_document',before)],**payload)
    assert rejected.status=='rejected' and rejected.issues[0].code=='camera_move_timing'
    assert rejected.issues[0].model_dump(mode='json')['cameraMoveConflicts']==[
        dict(cameraId='camera-1',clipId='opening'),dict(cameraId='camera-2',clipId='closing')]
    assert stored_stage(store,pid,identity)==before
    assert stored_stage(reopen_store(store),pid,identity)==before

@pytest.mark.parametrize('source', ['ui', 'agent'])
@pytest.mark.parametrize('language', ['en-US', 'zh-CN'])
def test_related_camera_edits_share_atomic_dependencies_and_explicit_duration_companions(tmp_path, source, language):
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
        http=http_client(local, session, language)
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
        rejected=await write('director.duration.set',documentId=str(identity),duration=2)
        assert rejected['status']=='rejected'
        assert rejected['issues'][0]['cameraMoveConflicts']==[dict(cameraId='camera-2',clipId='closing')]
        if source=='ui':
            assert ('keep the move' if language=='en-US' else '不得超过') in rejected['issues'][0]['message']
            assert 'camera-2/closing' in rejected['issues'][0]['message']
        assert stored_stage(store,pid,identity)==cuts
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
    store,pid,session=project;identity, raw = new_director_document(pid)
    template=raw['data']['cameras'][0];raw['data']['cameras']=[]
    expected=[]
    for index in range(20):
        camera=deepcopy(template);camera['id']=f'camera-{index}-'+('c'*60)
        clip_id=f'move-{index}-'+('m'*60)
        camera['moveClips']=[camera_move(clip_id,start=4,duration=1)]
        raw['data']['cameras'].append(camera);expected.append(dict(cameraId=camera['id'],clipId=clip_id))
    raw['data']['activeCameraId']=raw['data']['cameras'][0]['id']
    before = create_stored_stage(project, raw)
    with http_client(store.local, session, 'en-US') as http:
        response=http.post(f'/api/creation/projects/{pid}/commands',json=dict(commandId=str(uuid4()),projectId=str(pid),type='director.duration.set',expectedVersions=[dict(objectType='editor_document',id=str(identity),revision=before.revision)],payload=dict(documentId=str(identity),duration=2)))
        assert response.status_code==200,response.text
        receipt=response.json();assert receipt['status']=='rejected'
        assert receipt['issues'][0]['code']=='camera_move_timing'
        assert receipt['issues'][0]['cameraMoveConflicts']==expected
        assert len(receipt['issues'][0]['message'])<=500
    assert stored_stage(store,pid,identity)==before


def test_ui_camera_move_contract_matches_public_agent_catalog(project):
    store, pid, _ = project
    query = stage_query(pid, 'director.cameraMove.presets')
    catalog = CreationCanvas(store).query_snapshot(query)
    contract = Path(__file__).resolve().parents[3] / 'apps/web/src/contracts/cameraMovePresets.json'
    assert json.loads(contract.read_text()) == list(catalog)
    dolly = next(p for p in catalog if p['id'] == 'dolly-zoom')
    assert dolly['parameters']['distance']['minMagnitude'] == .001


@pytest.mark.parametrize('changes', [dict(presetId='spiral-rise'), dict(easing=dict(kind='linear'))])
def test_retired_camera_move_contracts_reject_without_writing(project, changes):
    store, pid, session = project
    identity, raw = new_director_document(pid)
    current = create_stored_stage(project, raw)
    before = store.snapshot(pid)
    if 'easing' in changes:
        with pytest.raises(ValidationError):
            put_move(project, current, identity, camera_move(**changes))
    else:
        result = put_move(project, current, identity, camera_move(**changes))
        assert result.status == 'rejected'
    assert store.snapshot(pid) == before


def test_camera_move_retime_clamps_both_left_boundaries_at_zero(project):
    store, pid, session = project
    identity, raw = new_director_document(pid)
    raw['data']['cameras'][0]['moveClips'] = [camera_move(start=1, duration=2)]
    current = create_stored_stage(project, raw)
    result = edit_document(project, 'director.cameraMove.retime', current, documentId=identity,
        cameraId='camera-1', clipId='push-1', edge='left', time=-50, snapToFrame=False)
    assert result.status == 'applied'
    current = stored_stage(store, pid, identity)
    clip = current.data.cameras[0].moveClips[0]
    assert clip.start == 0 and clip.duration == 3
    assert clip.parameters.distance == pytest.approx(1.5)
    result = edit_document(project, 'director.cameraMove.retime', current, documentId=identity,
        cameraId='camera-1', clipId='push-1', edge='move', time=-50, snapToFrame=False)
    assert result.status == 'noop'


def _camera_move_admission_characterizations():
    return json.loads((Path(__file__).parents[2] / 'fixtures' / 'camera_move_admission.json').read_text())['cases']


@pytest.mark.parametrize('case', _camera_move_admission_characterizations(), ids=lambda case: case['id'])
def test_camera_move_admission_preserves_recorded_preview_and_review_basis(project, case):
    from uuid import UUID
    store, pid, session = project
    document_id = UUID(case['expected']['documentId'])
    document = director_document(pid, document_id)
    document['data'] = deepcopy(case['data'])
    create_document(project, document)
    before = store.snapshot(pid)
    query = stage_query(pid, 'director.cameraMove.preview', objectId=document_id, cameraId='camera-1',
        clip=case['clip'], applyStartingComposition=case['composition'])
    assert CreationCanvas(store).query_snapshot(query) == case['expected']
    assert store.snapshot(pid) == before
    current = stored_stage(store, pid, document_id)
    command = move_command(pid, current, document_id, case['clip'],
                           applyStartingComposition=case['composition'],
                           replacementReview=case['expected']['replacement']['review'])
    receipt = store.execute(command, session=session)
    assert dict(status=receipt.status, issues=[issue.code for issue in receipt.issues],
                data=stored_stage(store, pid, document_id).data.model_dump(mode='json')) == case['expectedWrite']
    assert store.execute(command, session=session) == receipt
    if receipt.status == 'rejected':
        assert store.snapshot(pid) == before
    reopened = reopen_store(store).snapshot(pid)
    assert next(doc for doc in reopened.editorDocuments if doc.id == document_id).data == stored_stage(store, pid, document_id).data


def test_geometry_motion_rejected_before_commit_but_existing_data_still_loads(project):
    store, pid, session = project
    did, _ = create_director_stage(store, pid, session)
    before = stored_stage(store, pid, did)
    doc = applied_document(pid, before, [])
    doc['data']['objects'][0].update(kind='box', motionClips=[
        dict(id='clip', start=0, duration=2, motion=dict(preset='walk', speed=1, amount=1))])
    assert DirectorData.model_validate(doc['data']).objects[0].motionClips
    for kind in ('editor.save', 'director.apply', 'editor.create'):
        if kind == 'editor.create':
            doc['id'] = uuid4()
        receipt = send(store, pid, kind, session=session, document=doc,
                       versions=[] if kind == 'editor.create' else [ver('editor_document', before)])
        assert receipt.status == 'rejected'
        assert receipt.issues[0].field == 'data.objects.0.motionClips'
    batch = send(store, pid, 'creation.batch', session=session, operations=[
        dict(type='editor.create', payload=dict(document=director_document(pid, uuid4()))),
        dict(type='editor.create', payload=dict(document=doc)),
    ])
    assert batch.status == 'rejected'
    assert reopen_store(store).snapshot(pid).editorDocuments == (before,)


def test_moving_pan_conversion_matches_canvas_between_keys(project):
    fixture = json.loads(Path(__file__).parents[2].joinpath('fixtures').joinpath('stage-pan.json').read_text())
    store, pid, session = project
    did, _ = create_director_stage(store, pid, session)
    before = stored_stage(store, pid, did)
    doc = applied_document(pid, before, [], duration=2, cameras=[fixture['camera']])
    assert edit_document(project, 'director.apply', before, document=doc).status == 'applied'
    applied = stored_stage(store, pid, did)
    receipt = edit_document(project, 'director.cameraMove.convert', applied, documentId=did, cameraId='camera-1',
        clipId='pan')
    assert receipt.status == 'applied', receipt.issues
    for saved, tolerance in [(applied, 1e-9), (stored_stage(store, pid, did), 3e-5)]:
        camera = saved.data.cameras[0].model_dump(mode='json')
        for expected in fixture['poses']:
            pose = effective_pose(camera, expected['time'])
            for key in ('position', 'target', 'fov'):
                assert pose[key] == pytest.approx(expected[key], abs=tolerance)


def test_curved_replacement_discloses_incoming_tangent_without_deleting_earlier_keys():
    camera = json.loads(Path(__file__).parents[2].joinpath('fixtures').joinpath('stage-pan.json').read_text())['camera']
    camera['moveClips'] = []
    clip = camera_move(start=1.25, duration=.5)
    impact = animation_impact(camera, clip, 2)
    assert impact['channelRanges']['position']['start'] == 1
    assert impact['affectedRange']['start'] == 0
    previous = deepcopy(camera['channels']['position'][:2])
    replace_animation(camera, clip, impact)
    assert camera['channels']['position'][:2] == previous


def test_locked_geometry_with_old_motion_can_be_unlocked_then_repaired():
    from opendirector.domain.creation.contract_messages import contract_message
    doc = director_document(uuid4(), uuid4())
    doc['data']['objects'][0].update(kind='box', locked=True, motionClips=[
        dict(id='clip', start=0, duration=2, motion=dict(preset='walk', speed=1, amount=1))])
    doc['data'] = DirectorData.model_validate(doc['data']).model_dump(mode='json')
    unlocked = deepcopy(doc)
    unlocked['data']['objects'][0]['locked'] = False
    CreationCanvas._validate_director_locks(doc, unlocked)
    CreationCanvas._write_director(unlocked, doc)
    with pytest.raises(ContractError) as exc:
        CreationCanvas._write_director(unlocked, unlocked)
    issue = exc.value.issue
    assert 'Only characters' in contract_message(issue.code, 'en-US', issue.message)
    assert '只有人物' in contract_message(issue.code, 'zh-CN', issue.message)
    repaired = deepcopy(unlocked)
    repaired['data']['objects'][0]['motionClips'] = []
    CreationCanvas._write_director(repaired, unlocked)
    assert doc['data']['objects'][0]['locked'] and doc['data']['objects'][0]['motionClips']


def test_unlocking_one_invalid_object_preserves_siblings_until_their_own_repair():
    doc = director_document(uuid4(), uuid4())
    first = doc['data']['objects'][0]
    first.update(kind='box', locked=True, motionClips=[
        dict(id='clip', start=0, duration=2, motion=dict(preset='walk', speed=1, amount=1))])
    second = deepcopy(first)
    second['id'] = 'box-2'
    second['motionClips'][0]['id'] = 'clip-2'
    doc['data']['objects'].append(second)
    doc['data'] = DirectorData.model_validate(doc['data']).model_dump(mode='json')
    for index in (0, 1):
        unlocked = deepcopy(doc)
        unlocked['data']['objects'][index]['locked'] = False
        CreationCanvas._validate_director_locks(doc, unlocked)
        CreationCanvas._write_director(unlocked, doc)
        changed = deepcopy(unlocked)
        changed['data']['objects'][1 - index]['motionClips'][0]['motion']['speed'] = 2
        with pytest.raises(ContractError):
            CreationCanvas._write_director(changed, doc)
        doc = unlocked
    repaired = deepcopy(doc)
    for item in repaired['data']['objects']:
        item['motionClips'] = []
    CreationCanvas._write_director(repaired, doc)
