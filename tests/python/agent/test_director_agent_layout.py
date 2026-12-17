"""The agent lays out a Director Stage through the command gateway.

Layout writes never publish media, so these tests run without ffmpeg or ffprobe.
They cover the stage document contract itself and its write boundary.
"""
import asyncio
from uuid import uuid4

import pytest

from opendirector.agent.context import RunContext
from opendirector.agent.gateway import ToolGateway
from opendirector.agent.tools import AgentTools
from opendirector.domain.creation.commands import parse_command
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.model_configs import ModelConfigs

CAMERA = dict(position=dict(x=5, y=3.5, z=7), target=dict(x=0, y=1, z=0), fov=45)
CLOSE_CAMERA = dict(position=dict(x=1, y=1.6, z=3), target=dict(x=0, y=1.2, z=0), fov=60)
TRANSFORM = dict(position=dict(x=0, y=0, z=0), rotation=dict(x=0, y=0, z=0), scale=dict(x=1, y=1, z=1))


def call(business, run, call_id, kind, payload, versions=()):
    gateway = ToolGateway(business, run)

    async def run_call():
        response = await gateway.call(call_id, 'execute_command', {
            'type': kind, 'payload': payload,
            **({'expectedVersions': [dict(objectType=entry[0], id=str(entry[1]), revision=entry[2])
                                     for entry in versions]} if versions else {})})
        await gateway.close()
        return response

    return asyncio.run(run_call())


def versions(*pairs):
    return [(kind, value.id, value.revision) for kind, value in pairs]


def rejected(response):
    """A refused write reaches the agent as an error or as a rejected command."""
    if response.error is not None:
        return True
    return (response.value or {}).get('status') == 'rejected'


def place(object_id, kind, name, color, position=(0.0, 0.0, 0.0), **extra):
    return {**TRANSFORM, 'id': object_id, 'kind': kind, 'name': name, 'color': color,
            'position': dict(x=position[0], y=position[1], z=position[2]), **extra}


def stage_document(pid, document_id, *, duration=10, fps=30, cameras=None, objects=None,
                   environment=None, lights=None, shots=(), camera_source='camera',
                   active_camera='camera-1'):
    data = dict(background='#151923', grid=True, duration=duration, fps=fps, aspectRatio='16:9',
                activeCameraId=active_camera, cameraSource=camera_source, shots=list(shots),
                cameras=cameras if cameras is not None else [dict(id='camera-1', name='Camera', pose=dict(CAMERA))],
                objects=objects if objects is not None else [])
    if environment is not None:
        data['environment'] = environment
    if lights is not None:
        data['lights'] = lights
    return dict(id=str(document_id), revision=1, projectId=str(pid), kind='director',
                inputConnections=[], data=data)


def stage_payload(document):
    """A stored stage in the shape the editing agent sends back."""
    return document.model_dump(mode='json')


def stored(projects, pid, document_id):
    return next(document for document in projects.snapshot(pid).editorDocuments if document.id == document_id)


LIGHTS = [
    dict(id='hemisphere', color='#cfe3ff', intensity=1.2, position=dict(x=0, y=1, z=0)),
    dict(id='key', color='#fff1d6', intensity=4.5, position=dict(x=4, y=9, z=5), castShadow=True),
    dict(id='fill', color='#dfe8ff', intensity=0.8, position=dict(x=-5, y=4, z=-4)),
]
ENVIRONMENT = dict(preset='warm-sunset', groundColor='#2a1c12', groundVisible=False, exposure=2.25)
SHOTS = [dict(id='shot-wide', cameraId='camera-1', start=0, duration=4),
         dict(id='shot-close', cameraId='camera-2', start=4, duration=6)]
LAYOUT_OBJECTS = [
    place('host', 'person', 'Host', '#a09af9',
          keyframes=[dict(id='host-0', time=0, value=dict(TRANSFORM)),
                     dict(id='host-2', time=2, value={**TRANSFORM, 'position': dict(x=2, y=0, z=1)})],
          motionClips=[dict(id='host-wave', start=0.5, duration=1.5,
                            motion=dict(preset='wave', speed=1.5, amount=0.4))]),
    place('crate', 'box', 'Crate', '#e0b080', (-3, 0.5, -2), locked=True),
    place('ball', 'sphere', 'Ball', '#80c0e0', (1.5, 1, -3), visible=False, opacity=0.35),
]


@pytest.fixture
def stage(tmp_path):
    projects = CreationProjects(LocalProjects(tmp_path))
    pid, turn, session = uuid4(), uuid4(), str(uuid4())
    assert projects.execute(parse_command(dict(projectId=pid, commandId=uuid4(), type='project.create',
                                               payload=dict(name='Agent layout')))).status == 'applied'
    projects.open(pid, session)
    with projects.local.transaction() as db:
        directory, _, _ = projects._load(db, pid)
    business = AgentTools(projects, None, ModelConfigs(tmp_path))
    run = RunContext(runtime='codex', project_id=pid, turn_id=turn, session=session,
                     directory=directory, config=None, messages=[], selected_skills=[])
    return business, run, projects, pid, tmp_path


def test_agent_lays_out_a_whole_stage_and_it_survives_reopen(stage):
    business, run, projects, pid, root = stage
    stage_id = uuid4()
    document = stage_document(
        pid, stage_id, duration=10, fps=50, active_camera='camera-2', camera_source='storyboard',
        cameras=[dict(id='camera-1', name='Wide', aspectRatio='16:9', pose=dict(CAMERA)),
                 dict(id='camera-2', name='Close', aspectRatio='2.39:1', pose=dict(CLOSE_CAMERA))],
        objects=LAYOUT_OBJECTS, environment=ENVIRONMENT, lights=LIGHTS, shots=SHOTS)

    applied = call(business, run, 'layout', 'editor.create', dict(document=document))
    assert applied.error is None
    assert applied.value['status'] == 'applied'

    written = stored(projects, pid, stage_id)
    assert written.kind == 'director'
    assert (written.data.duration, written.data.fps) == (10, 50)
    assert [camera.id for camera in written.data.cameras] == ['camera-1', 'camera-2']
    assert written.data.activeCameraId == 'camera-2'
    assert written.data.cameraSource == 'storyboard'
    assert [(shot.start, shot.duration) for shot in written.data.shots] == [(0.0, 4.0), (4.0, 6.0)]

    host, crate, ball = written.data.objects
    assert (host.id, host.kind, host.visible, host.opacity) == ('host', 'person', True, 1)
    assert [(frame.time, frame.value.position.x) for frame in host.keyframes] == [(0.0, 0.0), (2.0, 2.0)]
    assert host.motionClips[0].motion.preset == 'wave'
    assert crate.locked is True
    assert (ball.visible, ball.opacity) == (False, 0.35)

    assert written.data.environment.preset == 'warm-sunset'
    assert written.data.environment.groundColor == '#2a1c12'
    assert written.data.environment.groundVisible is False
    assert written.data.environment.exposure == 2.25
    assert {light.id: light.intensity for light in written.data.lights} == {
        'hemisphere': 1.2, 'key': 4.5, 'fill': 0.8}
    assert next(light for light in written.data.lights if light.id == 'key').castShadow is True

    projects.local.release(run.session)  # hand the edit lease back before a fresh client opens it
    reopened = CreationProjects(LocalProjects(root))
    reopened.open(pid, str(uuid4()))
    reloaded = stored(reopened, pid, stage_id)
    assert reloaded.revision == written.revision
    assert [camera.id for camera in reloaded.data.cameras] == ['camera-1', 'camera-2']
    assert reloaded.data.environment.preset == 'warm-sunset'
    assert reloaded.data.objects[2].opacity == 0.35
    assert [shot.duration for shot in reloaded.data.shots] == [4.0, 6.0]


def test_stage_defaults_supply_the_environment_and_the_three_lights(stage):
    business, run, projects, pid, _ = stage
    stage_id = uuid4()

    applied = call(business, run, 'defaults', 'editor.create',
                   dict(document=stage_document(pid, stage_id)))
    assert applied.error is None
    assert applied.value['status'] == 'applied'

    written = stored(projects, pid, stage_id)
    assert written.data.environment.preset == 'studio'
    assert written.data.environment.groundColor == '#181818'
    assert written.data.environment.exposure == 1.0
    assert [(light.id, light.intensity, light.castShadow) for light in written.data.lights] == [
        ('hemisphere', 2.4, False), ('key', 3.5, True), ('fill', 1.6, False)]


INVALID_LAYOUTS = [
    ('unknown-camera', dict(active_camera='camera-9')),
    ('unsupported-fps', dict(fps=29)),
    ('duplicate-object-ids', dict(objects=[place('dup', 'box', 'A', '#ffffff'),
                                          place('dup', 'sphere', 'B', '#000000')])),
    ('missing-fill-light', dict(lights=LIGHTS[:2])),
    ('duplicate-light-role', dict(lights=[LIGHTS[0], LIGHTS[1], {**LIGHTS[1], 'id': 'key'}])),
    ('hemisphere-casts-shadow', dict(lights=[{**LIGHTS[0], 'castShadow': True}, LIGHTS[1], LIGHTS[2]])),
    ('zero-scale', dict(objects=[{**place('flat', 'box', 'Flat', '#ffffff'), 'scale': dict(x=1, y=0, z=1)}])),
    ('imported-object-without-asset', dict(objects=[place('glb', 'gltf', 'Glb', '#ffffff')])),
    ('camera-sees-itself', dict(cameras=[dict(id='camera-1', name='Flat', pose=dict(
        position=dict(x=0, y=1, z=0), target=dict(x=0, y=1, z=0), fov=45))])),
    ('duplicate-keyframe-times', dict(objects=[place(
        'dup-time', 'box', 'Dup', '#ffffff',
        keyframes=[dict(id='k1', time=1, value=dict(TRANSFORM)),
                   dict(id='k2', time=1, value=dict(TRANSFORM))])])),
    ('overlapping-shots', dict(camera_source='storyboard', shots=[
        dict(id='a', cameraId='camera-1', start=0, duration=6),
        dict(id='b', cameraId='camera-1', start=4, duration=6)])),
    ('shot-past-duration', dict(camera_source='storyboard', shots=[
        dict(id='a', cameraId='camera-1', start=0, duration=12)])),
    ('storyboard-for-another-camera', dict(camera_source='storyboard', shots=[
        dict(id='a', cameraId='camera-9', start=0, duration=4)])),
]


@pytest.mark.parametrize('case,overrides', INVALID_LAYOUTS, ids=[case for case, _ in INVALID_LAYOUTS])
def test_invalid_stage_layout_is_refused_without_writing(stage, case, overrides):
    business, run, projects, pid, _ = stage
    stage_id = uuid4()

    refused = call(business, run, f'layout-{case}', 'editor.create',
                   dict(document=stage_document(pid, stage_id, **overrides)))

    assert rejected(refused), case
    assert all(document.id != stage_id for document in projects.snapshot(pid).editorDocuments)


def test_locked_stage_objects_survive_agent_edits(stage):
    business, run, projects, pid, _ = stage
    stage_id = uuid4()
    objects = [place('crate', 'box', 'Crate', '#e0b080', (-3, 0.5, -2), locked=True),
               place('ball', 'sphere', 'Ball', '#80c0e0', (1.5, 1, -3))]
    applied = call(business, run, 'create', 'editor.create',
                   dict(document=stage_document(pid, stage_id, objects=objects)))
    assert applied.error is None
    assert applied.value['status'] == 'applied'
    written = stored(projects, pid, stage_id)

    removed = stage_payload(written)
    removed['data']['objects'] = removed['data']['objects'][1:]
    refused = call(business, run, 'drop-locked', 'editor.save', dict(document=removed),
                   versions=versions(('editor_document', written)))
    assert rejected(refused)
    assert stored(projects, pid, stage_id).revision == written.revision
    assert [item.id for item in stored(projects, pid, stage_id).data.objects] == ['crate', 'ball']

    moved = stage_payload(written)
    moved['data']['objects'][0]['position'] = dict(x=0, y=0, z=0)
    refused_move = call(business, run, 'move-locked', 'editor.save', dict(document=moved),
                        versions=versions(('editor_document', written)))
    assert rejected(refused_move)
    assert stored(projects, pid, stage_id).revision == written.revision

    edited = stage_payload(written)
    edited['data']['objects'][1]['position'] = dict(x=2, y=1, z=-4)
    applied_edit = call(business, run, 'move-free', 'director.apply', dict(document=edited),
                        versions=versions(('editor_document', written)))
    assert applied_edit.error is None
    assert applied_edit.value['status'] == 'applied'
    after = stored(projects, pid, stage_id)
    assert after.revision == written.revision + 1
    assert after.data.objects[0].locked is True
    assert after.data.objects[1].position.x == 2


def test_stage_save_refuses_a_stale_expected_version(stage):
    business, run, projects, pid, _ = stage
    stage_id = uuid4()
    applied = call(business, run, 'create', 'editor.create',
                   dict(document=stage_document(pid, stage_id)))
    assert applied.value['status'] == 'applied'
    written = stored(projects, pid, stage_id)
    stale = versions(('editor_document', written))

    first = stage_payload(written)
    first['data']['duration'] = 20
    assert call(business, run, 'extend', 'editor.save', dict(document=first), versions=stale).value['status'] == 'applied'
    after_first = stored(projects, pid, stage_id)
    assert after_first.revision == written.revision + 1
    assert after_first.data.duration == 20

    again = stage_payload(after_first)
    again['data']['duration'] = 30
    refused = call(business, run, 'extend-again', 'editor.save', dict(document=again), versions=stale)
    assert rejected(refused)
    assert stored(projects, pid, stage_id).revision == after_first.revision
    assert stored(projects, pid, stage_id).data.duration == 20
