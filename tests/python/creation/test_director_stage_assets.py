"""The Director Stage contract keeps imported model identity in project assets."""
import json
import struct
from uuid import uuid4

from pydantic import ValidationError
import pytest

from opendirector.application.creation.creation_canvas import asset_ref
from opendirector.domain.creation.commands import parse_command
from opendirector.domain.creation.editors import DirectorData, StageObject
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.creation_uploads import CreationUploads
from opendirector.infrastructure.local_projects import LocalProjects


def glb_bytes(document, binary=b''):
    payload = json.dumps(document).encode('utf-8')
    payload += b' ' * (-len(payload) % 4)
    body = struct.pack('<I4s', len(payload), b'JSON') + payload
    if binary:
        padded = binary + b'\x00' * (-len(binary) % 4)
        body += struct.pack('<I4s', len(padded), b'BIN\x00') + padded
    return struct.pack('<4sII', b'glTF', 2, 12 + len(body)) + body


def asset(kind='file'):
    from opendirector.domain.creation.assets import AssetRef

    return AssetRef(
        assetId=uuid4(),
        revision=1,
        fingerprint='sha256:' + 'a' * 64,
        kind=kind,
    )


def object_data(**changes):
    value = dict(
        id='actor',
        kind='gltf',
        name='Imported actor',
        color='#b8c5ff',
        position=dict(x=0.0, y=0.0, z=0.0),
        rotation=dict(x=0.0, y=0.0, z=0.0),
        scale=dict(x=1.0, y=1.0, z=1.0),
        keyframes=(),
        motionClips=(),
        asset=asset(),
        role='character',
        format='glb',
        animationNames=('Walk',),
        hasAnimation=True,
    )
    value.update(changes)
    return value


def test_imported_stage_object_requires_and_round_trips_file_identity():
    parsed = StageObject(**object_data())
    assert parsed.asset is not None
    assert parsed.asset.kind == 'file'
    assert parsed.animationNames == ('Walk',)
    assert parsed.model_dump(mode='json')['asset']['fingerprint'].startswith('sha256:')


def test_stage_object_thumbnail_must_be_an_image_asset():
    thumbnail = asset('image')
    parsed = StageObject(**object_data(thumbnailAsset=thumbnail))
    assert parsed.thumbnailAsset == thumbnail
    with pytest.raises(ValueError, match='Stage thumbnails must be image assets'):
        StageObject(**object_data(thumbnailAsset=asset('file')))


@pytest.mark.parametrize(
    'changes',
    [
        {'asset': None},
        {'asset': asset('image')},
        {'kind': 'person', 'asset': asset(), 'role': 'character', 'format': 'glb'},
        {'kind': 'sphere', 'animationNames': ('Walk',), 'hasAnimation': True},
        {'role': None},
        {'format': None},
        {'hasAnimation': False},
        {'animationNames': ('Walk', '')},
        {'animationNames': (' ',)},
        {'role': 'scene', 'motionClips': ({
            'id': 'scene-motion',
            'start': 0.0,
            'duration': 1.0,
            'motion': {'preset': 'idle', 'speed': 1.0, 'amount': 1.0},
        },)},
        {'animationNames': (), 'hasAnimation': False, 'motionClips': ({
            'id': 'missing-animation',
            'start': 0.0,
            'duration': 1.0,
            'motion': {'preset': 'walk', 'speed': 1.0, 'amount': 1.0},
        },)},
    ],
)
def test_imported_stage_object_rejects_incomplete_or_incompatible_metadata(changes):
    with pytest.raises(ValueError):
        StageObject(**object_data(**changes))


CAMERA = dict(position=dict(x=5, y=3.5, z=7), target=dict(x=0, y=1, z=0), fov=50)
TRANSFORM = dict(position=dict(x=0, y=0, z=0), rotation=dict(x=0, y=0, z=0), scale=dict(x=1, y=1, z=1))


def stage_document(project_id, document_id, objects):
    return dict(id=document_id, projectId=project_id, revision=1, kind='director', inputConnections=[], data=dict(
        background='#151923', grid=True, duration=6, aspectRatio='16:9',
        activeCameraId='camera-1', cameraSource='camera', shots=[],
        cameras=[dict(id='camera-1', name='Camera', pose=dict(CAMERA), keyframes=[])],
        objects=objects))


def imported_stage_object(asset_value, **changes):
    value = dict(id='actor', kind='gltf', name='Imported actor', color='#b8c5ff',
                 keyframes=(), motionClips=(), asset=asset_value, role='character',
                 format='glb', animationNames=('Walk',), hasAnimation=True, **TRANSFORM)
    value.update(changes)
    return value


def test_editor_commands_resolve_every_imported_stage_asset_against_project_assets(tmp_path):
    projects = CreationProjects(LocalProjects(tmp_path))
    pid, session = uuid4(), str(uuid4())
    assert projects.execute(parse_command(dict(projectId=pid, commandId=uuid4(), type='project.create',
                                               payload=dict(name='Assets')))).status == 'applied'
    projects.open(pid, session)

    def send(kind, command_id=None, versions=(), **payload):
        return projects.execute(parse_command(dict(projectId=pid, commandId=command_id or uuid4(),
                                                   type=kind, expectedVersions=versions, payload=payload)),
                                session=session)

    handle = uuid4()
    writer = CreationUploads(projects).begin(pid, handle, session, 'prop.glb')
    try:
        writer.write(glb_bytes(dict(asset=dict(version='2.0'), animations=[dict(name='Walk')])))
        info = writer.finish()
    finally:
        writer.abort()
    assert send('asset.import', uploadHandle=info.id, name=info.name, expectedKind=info.kind).status == 'applied'
    asset = projects.snapshot(pid).assets[-1]
    assert asset.metadata.animationNames == ('Walk',)

    document_id = uuid4()
    document = stage_document(pid, document_id, [imported_stage_object(asset_ref(asset).model_dump(mode='json'))])
    assert send('editor.create', document=document).status == 'applied'

    forged = dict(assetId=str(uuid4()), revision=1, fingerprint='sha256:' + 'b' * 64, kind='file')
    changed = dict(document, data=dict(document['data'], objects=[imported_stage_object(forged)]))
    saved = send('editor.save', versions=[dict(objectType='editor_document', id=document_id, revision=1)],
                 document=changed)
    assert saved.status == 'rejected'
    current = projects.snapshot(pid).editorDocuments[0]
    assert current.id == document_id and current.data.objects[0].asset.assetId == asset.id

    replay = send('editor.save', command_id=saved.commandId,
                  versions=[dict(objectType='editor_document', id=document_id, revision=1)],
                  document=changed)
    assert replay.status == 'rejected' and replay.commandId == saved.commandId


def stage_project(tmp_path):
    projects = CreationProjects(LocalProjects(tmp_path))
    pid, session = uuid4(), str(uuid4())
    assert projects.execute(parse_command(dict(projectId=pid, commandId=uuid4(), type='project.create',
                                               payload=dict(name='Assets')))).status == 'applied'
    projects.open(pid, session)

    def send(kind, command_id=None, versions=(), **payload):
        return projects.execute(parse_command(dict(projectId=pid, commandId=command_id or uuid4(),
                                                   type=kind, expectedVersions=versions, payload=payload)),
                                session=session)

    def upload(name, content):
        writer = CreationUploads(projects).begin(pid, uuid4(), session, name)
        try:
            writer.write(content)
            return writer.finish()
        finally:
            writer.abort()

    return projects, pid, send, upload


def test_editor_commands_reject_stage_objects_pinning_non_model_files(tmp_path):
    projects, pid, send, upload = stage_project(tmp_path)
    info = upload('prop.fbx', b'Kaydara FBX Binary\x20\x20\x00\x1a\x00')
    assert send('asset.import', uploadHandle=info.id, name=info.name, expectedKind=info.kind).status == 'applied'
    asset = projects.snapshot(pid).assets[-1]
    assert asset.metadata.mimeType == 'application/octet-stream' and asset.metadata.selfContained is None
    document = stage_document(pid, uuid4(), [imported_stage_object(asset_ref(asset).model_dump(mode='json'))])
    assert send('editor.create', document=document).status == 'rejected'
    assert projects.snapshot(pid).editorDocuments == ()


def test_editor_commands_reject_stage_objects_pinning_external_gltf(tmp_path):
    projects, pid, send, upload = stage_project(tmp_path)
    scene = json.dumps(dict(asset=dict(version='2.0'), buffers=[dict(uri='scene.bin', byteLength=4)])).encode('utf-8')
    info = upload('scene.gltf', scene)
    assert send('asset.import', uploadHandle=info.id, name=info.name, expectedKind=info.kind).status == 'applied'
    asset = projects.snapshot(pid).assets[-1]
    assert asset.metadata.mimeType == 'model/gltf+json' and asset.metadata.selfContained is False
    objects = [dict(imported_stage_object(asset_ref(asset).model_dump(mode='json')),
                    format='gltf', animationNames=(), hasAnimation=False)]
    assert send('editor.create', document=stage_document(pid, uuid4(), objects)).status == 'rejected'
    assert projects.snapshot(pid).editorDocuments == ()


def test_editor_commands_accept_and_round_trip_self_contained_gltf(tmp_path):
    projects, pid, send, upload = stage_project(tmp_path)
    scene = json.dumps(dict(asset=dict(version='2.0'), animations=[dict(name='Idle')])).encode('utf-8')
    info = upload('scene.gltf', scene)
    assert send('asset.import', uploadHandle=info.id, name=info.name, expectedKind=info.kind).status == 'applied'
    asset = projects.snapshot(pid).assets[-1]
    assert asset.metadata.mimeType == 'model/gltf+json' and asset.metadata.selfContained is True
    objects = [dict(imported_stage_object(asset_ref(asset).model_dump(mode='json')),
                    format='gltf', animationNames=('Idle',))]
    document_id = uuid4()
    assert send('editor.create', document=stage_document(pid, document_id, objects)).status == 'applied'
    reopened = CreationProjects(LocalProjects(projects.local.repository))
    stored = reopened.snapshot(pid).editorDocuments[0]
    assert stored.id == document_id and stored.data.objects[0].asset == asset_ref(asset)
    assert stored.data.objects[0].format == 'gltf' and stored.data.objects[0].animationNames == ('Idle',)


def test_editor_commands_reject_stage_objects_mixing_gltf_format_with_glb_bytes(tmp_path):
    projects, pid, send, upload = stage_project(tmp_path)
    scene = json.dumps(dict(asset=dict(version='2.0'), animations=[dict(name='Idle')])).encode('utf-8')
    info = upload('scene.gltf', scene)
    assert send('asset.import', uploadHandle=info.id, name=info.name, expectedKind=info.kind).status == 'applied'
    asset = projects.snapshot(pid).assets[-1]
    assert asset.metadata.mimeType == 'model/gltf+json'
    # The declared container format must match the pinned bytes' media type.
    objects = [dict(imported_stage_object(asset_ref(asset).model_dump(mode='json')), format='glb')]
    assert send('editor.create', document=stage_document(pid, uuid4(), objects)).status == 'rejected'
    assert projects.snapshot(pid).editorDocuments == ()


def test_editor_commands_reject_stage_objects_pinning_malformed_glb(tmp_path):
    projects, pid, send, upload = stage_project(tmp_path)
    info = upload('prop.glb', b'glTF' + b'\x00' * 9)
    assert send('asset.import', uploadHandle=info.id, name=info.name, expectedKind=info.kind).status == 'applied'
    asset = projects.snapshot(pid).assets[-1]
    assert asset.metadata.mimeType == 'application/octet-stream' and asset.metadata.selfContained is None
    document = stage_document(pid, uuid4(), [imported_stage_object(asset_ref(asset).model_dump(mode='json'))])
    assert send('editor.create', document=document).status == 'rejected'
    assert projects.snapshot(pid).editorDocuments == ()


def test_truncated_glb_with_valid_header_stays_a_generic_file(tmp_path):
    projects, pid, send, upload = stage_project(tmp_path)
    # Version 2 and a plausible magic, but the declared total exceeds the file.
    info = upload('prop.glb', b'glTF' + struct.pack('<II', 2, 4096))
    assert send('asset.import', uploadHandle=info.id, name=info.name, expectedKind=info.kind).status == 'applied'
    asset = projects.snapshot(pid).assets[-1]
    assert asset.metadata.mimeType == 'application/octet-stream' and asset.metadata.selfContained is None
    document = stage_document(pid, uuid4(), [imported_stage_object(asset_ref(asset).model_dump(mode='json'))])
    assert send('editor.create', document=document).status == 'rejected'
    assert projects.snapshot(pid).editorDocuments == ()


def test_editor_commands_reject_animation_metadata_not_backed_by_asset_bytes(tmp_path):
    projects, pid, send, upload = stage_project(tmp_path)
    info = upload('actor.glb', glb_bytes(dict(asset=dict(version='2.0'), animations=[dict(name='Walk')])))
    assert send('asset.import', uploadHandle=info.id, name=info.name, expectedKind=info.kind).status == 'applied'
    asset = projects.snapshot(pid).assets[-1]

    def document_with(names):
        return stage_document(pid, uuid4(), [imported_stage_object(asset_ref(asset).model_dump(mode='json'),
                                              animationNames=names, hasAnimation=bool(names))])

    forged = send('editor.create', document=document_with(('Run',)))
    assert forged.status == 'rejected' and projects.snapshot(pid).editorDocuments == ()

    claimed = send('editor.create', document=document_with(('Walk',)))
    assert claimed.status == 'applied', claimed
    assert projects.snapshot(pid).editorDocuments[0].data.objects[0].animationNames == ('Walk',)


def test_animation_names_fall_back_to_the_loader_convention_for_unnamed_clips(tmp_path):
    projects, pid, send, upload = stage_project(tmp_path)
    info = upload('actor.glb', glb_bytes(dict(asset=dict(version='2.0'), animations=[dict(channels=[])])))
    assert send('asset.import', uploadHandle=info.id, name=info.name, expectedKind=info.kind).status == 'applied'
    asset = projects.snapshot(pid).assets[-1]
    assert asset.metadata.animationNames == ('animation_0',)

    def document_with(names):
        return stage_document(pid, uuid4(), [imported_stage_object(asset_ref(asset).model_dump(mode='json'),
                                              animationNames=names, hasAnimation=bool(names))])

    assert send('editor.create', document=document_with(('clip-1',))).status == 'rejected'
    assert send('editor.create', document=document_with(('animation_0',))).status == 'applied'


def test_oversized_stage_models_are_rejected_before_parsing(tmp_path):
    from opendirector.domain.projects import ProjectError

    projects, pid, send, upload = stage_project(tmp_path)
    oversized = 100 * 1024 * 1024 + 1
    with pytest.raises(ProjectError) as glb_error:
        upload('prop.glb', b'glTF' + struct.pack('<II', 2, 12) + b'x' * oversized)
    assert glb_error.value.status == 413
    with pytest.raises(ProjectError) as gltf_error:
        upload('scene.gltf', b'{"asset":' + b' ' * oversized)
    assert gltf_error.value.status == 413
    from opendirector_api.localization import localized_error_for_language
    for error in (glb_error.value, gltf_error.value):
        assert error.code == "stage_model_too_large"
        fields = dict(status=error.status, code=error.code, chinese=str(error))
        assert localized_error_for_language("en-US", **fields) == "Stage model files must not exceed 100 MiB."
        assert localized_error_for_language("zh-CN", **fields) == "舞台模型文件不能超过 104,857,600 字节。"
    # Oversized JSON without a model suffix stays a generic file, not a stage error.
    info = upload('data.json', b'{"payload":' + b' ' * oversized)
    assert info.kind == 'file' and info.metadata.mimeType == 'application/octet-stream'


def test_director_stage_environment_and_lights_default_round_trip_and_reject_invalid_values():
    data = stage_document(uuid4(), uuid4(), [])['data']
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
