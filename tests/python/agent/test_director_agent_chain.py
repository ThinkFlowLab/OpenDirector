"""The agent tool path walks the whole Director Stage chain with the user's rules."""
import asyncio
import os
import shutil
import subprocess
from dataclasses import replace
from uuid import UUID, uuid4

import pytest

from opendirector.agent.context import RunContext
from opendirector.agent.gateway import ToolGateway
from opendirector.agent.tools import AgentTools, COMMANDS, tools
from opendirector.domain.creation.commands import parse_command
from opendirector.domain.creation.models import ModelSnapshot
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.model_configs import ModelConfigs

CAMERA = dict(position=dict(x=5, y=3.5, z=7), target=dict(x=0, y=1, z=0), fov=45)
TRANSFORM = dict(position=dict(x=0, y=0, z=0), rotation=dict(x=0, y=0, z=0), scale=dict(x=1, y=1, z=1))


@pytest.fixture
def chain(tmp_path):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('requires ffmpeg and ffprobe')
    projects = CreationProjects(LocalProjects(tmp_path))
    pid, turn, session = uuid4(), uuid4(), str(uuid4())
    assert projects.execute(parse_command(dict(projectId=pid, commandId=uuid4(), type='project.create',
                                               payload=dict(name='Agent chain')))).status == 'applied'
    projects.open(pid, session)
    with projects.local.transaction() as db:
        directory, _, _ = projects._load(db, pid)
    work = directory / 'agent-runs' / str(turn) / 'work'
    work.mkdir(parents=True)
    business = AgentTools(projects, None, ModelConfigs(tmp_path))
    run = RunContext(runtime='codex', project_id=pid, turn_id=turn, session=session,
                     directory=directory, config=None, messages=[], selected_skills=[])
    return business, run, work, projects


def mp4(path, seconds=1):
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-f', 'lavfi',
                    '-i', 'color=c=red:s=1280x720:r=24', '-t', str(seconds),
                    '-pix_fmt', 'yuv420p', str(path)], check=True)
    return path


def director_document(pid, document_id, *, camera_keyframes=()):
    return dict(id=str(document_id), projectId=str(pid), revision=1, kind='director', inputConnections=[], data=dict(
        background='#151923', grid=True, duration=1, aspectRatio='16:9',
        activeCameraId='camera-1', cameraSource='camera', shots=[],
        cameras=[dict(id='camera-1', name='Camera', pose=dict(CAMERA),
                      keyframes=[dict(id=f'key-{index}', time=time, value=dict(CAMERA))
                                 for index, time in enumerate(camera_keyframes)])],
        objects=[dict(id='actor', kind='person', name='Actor', color='#a09af9',
                      keyframes=[], motionClips=[], **TRANSFORM)]))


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


def agent_evidence(asset):
    """What the agent run that wrote an asset recorded about itself."""
    provenance = asset.provenance
    return provenance.agentRunId, provenance.agentRuntime, provenance.modelSnapshot


def asset_reference(asset):
    return dict(assetId=str(asset.id), revision=asset.revision, fingerprint=asset.fingerprint, kind=asset.kind)


def register_video(business, run, projects, work, name):
    """Publish a real one-second clip from the run's execution directory as an agent-written asset."""
    mp4(work / name)
    registered = call(business, run, f'register-{name}', 'artifact.publish',
                      {'path': name, 'name': name, 'expectedKind': 'video'})
    assert registered.error is None, registered
    asset_id = next(entry['id'] for entry in registered.value['changed'] if entry['objectType'] == 'asset')
    return next(a for a in projects.snapshot(run.project_id).assets if str(a.id) == asset_id)


# The model driving a turn, as the host hands it to the run, and the snapshot recorded for it.
MODEL = dict(id=str(uuid4()), modelId='director-model', url='http://localhost:1/v1', protocol='openai',
             connectionType='self_hosted')
MODEL_SNAPSHOT = ModelSnapshot(modelConfigId=UUID(MODEL['id']), kind='agent', modelId=MODEL['modelId'],
                               url=MODEL['url'], protocol=MODEL['protocol'], connectionType=MODEL['connectionType'])


def test_agent_walks_the_director_chain_with_user_rules(chain):
    business, run, work, projects = chain
    pid = run.project_id

    document_id, item_id = uuid4(), uuid4()
    created = call(business, run, 'create', 'creation.batch', {'operations': [
        {'type': 'editor.create', 'payload': {'document': director_document(pid, document_id)}},
        {'type': 'canvas.show', 'payload': {'item': dict(id=str(item_id), projectId=str(pid), kind='external',
            title='Agent stage', binding=dict(role='editor', objectRef=dict(id=str(document_id), kind='director')))}},
    ]})
    assert created.error is None, created
    snapshot = projects.snapshot(pid)
    item = next(i for i in snapshot.canvasItems if i.id == item_id)
    document = next(d for d in snapshot.editorDocuments if d.id == document_id)
    assert item.binding.role == 'editor' and document.kind == 'director'

    edited = call(business, run, 'edit', 'editor.save', {'document': director_document(
        pid, document_id, camera_keyframes=(0, 1))}, versions=versions(('editor_document', document)))
    assert edited.error is None, edited
    snapshot = projects.snapshot(pid)
    saved = next(d for d in snapshot.editorDocuments if d.id == document_id)
    assert [frame.time for frame in saved.data.cameras[0].keyframes] == [0.0, 1.0]

    render = mp4(work / 'preview.mp4')
    registered = call(business, run, 'register', 'artifact.publish',
                      {'path': 'preview.mp4', 'name': 'preview.mp4', 'expectedKind': 'video'})
    assert registered.error is None, registered
    asset_id = next(entry['id'] for entry in registered.value['changed'] if entry['objectType'] == 'asset')
    asset = next(a for a in projects.snapshot(pid).assets if str(a.id) == asset_id)
    assert asset.provenance.source == 'agent_written' and asset.kind == 'video'
    assert agent_evidence(asset) == (run.turn_id, 'codex', None)
    reference = dict(assetId=str(asset.id), revision=asset.revision,
                     fingerprint=asset.fingerprint, kind=asset.kind)
    output_id = uuid4()
    execution = {**director_document(pid, uuid4(), camera_keyframes=(0, 1))}
    director_plan = dict(
        cameraSource="camera",
        cameraId="camera-1",
        width=1280,
        height=720,
        durationSeconds=1,
        frameRate=24,
    )
    published = call(business, run, 'publish', 'canvas.publishMedia', {
        'itemId': str(item_id), 'source': None, 'sourceEditorId': str(document_id),
        'document': execution,
        'directorPlan': director_plan,
        'outputs': [dict(itemId=str(output_id), asset=reference, title='Agent preview',
                         position=dict(x=360, y=0), width=320, height=180)],
    }, versions=versions(('canvas_item', item), ('editor_document', saved), ('asset', asset)))
    assert published.error is None, published
    snapshot = projects.snapshot(pid)
    output = next(i for i in snapshot.canvasItems if i.id == output_id)
    assert output.kind == 'video' and output.binding.role == 'material'
    assert output.binding.objectRef.assetId == asset.id
    assert any(d.id == UUID(execution['id']) for d in snapshot.editorDocuments)
    published_asset = next(a for a in snapshot.assets if a.id == asset.id)
    assert published_asset.provenance.source == 'rendered'
    assert agent_evidence(published_asset) == agent_evidence(asset)

    replay = call(business, run, 'publish', 'canvas.publishMedia', {
        'itemId': str(item_id), 'source': None, 'sourceEditorId': str(document_id),
        'document': execution,
        'directorPlan': director_plan,
        'outputs': [dict(itemId=str(output_id), asset=reference, title='Agent preview',
                         position=dict(x=360, y=0), width=320, height=180)],
    }, versions=versions(('canvas_item', item), ('editor_document', saved), ('asset', asset)))
    assert replay.error is None and replay.value['commandId'] == published.value['commandId']
    conflicting = call(business, run, 'publish', 'canvas.publishMedia', {
        'itemId': str(item_id), 'source': None, 'sourceEditorId': str(document_id),
        'document': execution,
        'directorPlan': director_plan,
        'outputs': [dict(itemId=str(uuid4()), asset=reference, title='Other',
                         position=dict(x=0, y=0), width=320, height=180)],
    }, versions=versions(('canvas_item', item), ('editor_document', saved), ('asset', asset)))
    assert conflicting.error or conflicting.value['status'] == 'rejected'

    reused = call(business, run, 'publish-used', 'canvas.publishMedia', {
        'itemId': str(item_id), 'source': None, 'sourceEditorId': str(document_id),
        'document': {**director_document(pid, uuid4(), camera_keyframes=(0, 1))},
        'directorPlan': director_plan,
        'outputs': [dict(itemId=str(uuid4()), asset=reference, title='Again',
                         position=dict(x=0, y=0), width=320, height=180)],
    }, versions=versions(('canvas_item', item), ('editor_document', saved), ('asset', asset)))
    assert reused.error or reused.value['status'] == 'rejected'
    user_rejection = projects.execute(parse_command(dict(
        projectId=pid, commandId=uuid4(), type='canvas.publishMedia',
        expectedVersions=[dict(objectType=v[0], id=str(v[1]), revision=v[2]) for v in versions(('canvas_item', item), ('editor_document', saved), ('asset', asset))],
        payload=dict(itemId=str(item_id), source=None, sourceEditorId=str(document_id),
                     document={**director_document(pid, uuid4(), camera_keyframes=(0, 1))},
                     directorPlan=director_plan,
                     outputs=[dict(itemId=str(uuid4()), asset=reference, title='User',
                                   position=dict(x=0, y=0), width=320, height=180)]))), session=run.session)
    assert user_rejection.status == 'rejected'

    timeline_id, timeline_item = uuid4(), uuid4()
    resource = dict(asset=reference, title='Agent shot', durationSeconds=1)
    timeline = call(business, run, 'timeline', 'creation.batch', {'operations': [
        {'type': 'editor.create', 'payload': {'document': dict(
            id=str(timeline_id), projectId=str(pid), revision=1, kind='timeline', inputConnections=[],
            data=dict(fps=30, width=1280, height=720, importedAssets=[resource],
                      tracks=[dict(id='visual', kind='visual', title='Visual',
                                   clips=[dict(id='shot', resource=resource, inPoint=0, outPoint=1)])]))}},
        {'type': 'canvas.show', 'payload': {'item': dict(id=str(timeline_item), projectId=str(pid), kind='timeline',
            title='Agent timeline', binding=dict(role='editor', objectRef=dict(id=str(timeline_id), kind='timeline')))}},
    ]})
    assert timeline.error is None, timeline

    mp4(work / 'render.mp4')
    render_asset = call(business, run, 'register-render', 'artifact.publish',
                        {'path': 'render.mp4', 'name': 'render.mp4', 'expectedKind': 'video'})
    render_id = next(entry['id'] for entry in render_asset.value['changed'] if entry['objectType'] == 'asset')
    render = next(a for a in projects.snapshot(pid).assets if str(a.id) == render_id)
    assert agent_evidence(render) == (run.turn_id, 'codex', None)
    render_reference = dict(assetId=str(render.id), revision=render.revision,
                            fingerprint=render.fingerprint, kind=render.kind)
    timeline_doc = next(d for d in projects.snapshot(pid).editorDocuments if d.id == timeline_id)
    render_output_id = uuid4()
    rendered = call(business, run, 'publish-render', 'timeline.publishRender', {
        'itemId': str(timeline_item), 'editorId': str(timeline_id), 'asset': render_reference,
        'outputId': str(render_output_id), 'title': 'Timeline render', 'position': dict(x=0, y=360),
    }, versions=versions(('canvas_item', next(i for i in projects.snapshot(pid).canvasItems if i.id == timeline_item)), ('editor_document', timeline_doc), ('asset', render)))
    assert rendered.error is None, rendered
    snapshot = projects.snapshot(pid)
    timeline_item_now = next(i for i in snapshot.canvasItems if i.id == timeline_item)
    assert timeline_item_now.binding.role == 'editor'
    render_output = next(i for i in snapshot.canvasItems if i.id == render_output_id)
    assert render_output.kind == 'video' and render_output.binding.role == 'material'
    assert render_output.binding.objectRef.assetId == render.id
    render_now = next(a for a in snapshot.assets if a.id == render.id)
    assert render_now.provenance.source == 'rendered'
    assert render_now.provenance.editorDocumentId == timeline_id
    assert agent_evidence(render_now) == agent_evidence(render)
    reopened = CreationProjects(LocalProjects(projects.local.repository)).snapshot(pid)
    assert any(i.id == output_id and i.binding.objectRef.assetId == asset.id for i in reopened.canvasItems)
    assert any(d.id == timeline_id for d in reopened.editorDocuments)
    reopened_assets = {a.id: a for a in reopened.assets}
    assert agent_evidence(reopened_assets[asset.id]) == agent_evidence(asset)
    assert agent_evidence(reopened_assets[render.id]) == agent_evidence(render)


def test_publication_keeps_the_model_the_agent_wrote_with(chain):
    """A turn driven by a model records that model instead of a runtime; both publications keep it."""
    business, native, work, projects = chain
    run = replace(native, config=MODEL)
    pid = run.project_id
    written = (run.turn_id, None, MODEL_SNAPSHOT)

    stage_id, stage_item = uuid4(), uuid4()
    created = call(business, run, 'create-stage', 'creation.batch', {'operations': [
        {'type': 'editor.create', 'payload': {'document': director_document(pid, stage_id)}},
        {'type': 'canvas.show', 'payload': {'item': dict(id=str(stage_item), projectId=str(pid), kind='external',
            title='Agent stage', binding=dict(role='editor', objectRef=dict(id=str(stage_id), kind='director')))}}]})
    assert created.error is None, created
    snapshot = projects.snapshot(pid)
    preview = register_video(business, run, projects, work, 'preview.mp4')
    assert agent_evidence(preview) == written
    published = call(business, run, 'publish', 'canvas.publishMedia', {
        'itemId': str(stage_item), 'source': None, 'sourceEditorId': str(stage_id),
        'document': director_document(pid, uuid4()),
        'directorPlan': dict(cameraSource='camera', cameraId='camera-1', width=1280, height=720,
                             durationSeconds=1, frameRate=24),
        'outputs': [dict(itemId=str(uuid4()), asset=asset_reference(preview), title='Agent preview',
                         position=dict(x=360, y=0), width=320, height=180)],
    }, versions=versions(('canvas_item', next(i for i in snapshot.canvasItems if i.id == stage_item)),
                         ('editor_document', next(d for d in snapshot.editorDocuments if d.id == stage_id)),
                         ('asset', preview)))
    assert published.error is None, published
    published_preview = next(a for a in projects.snapshot(pid).assets if a.id == preview.id)
    assert published_preview.provenance.source == 'rendered'
    assert agent_evidence(published_preview) == written

    timeline_id, timeline_item = uuid4(), uuid4()
    resource = dict(asset=asset_reference(preview), title='Agent shot', durationSeconds=1)
    timeline = call(business, run, 'timeline', 'creation.batch', {'operations': [
        {'type': 'editor.create', 'payload': {'document': dict(
            id=str(timeline_id), projectId=str(pid), revision=1, kind='timeline', inputConnections=[],
            data=dict(fps=30, width=1280, height=720, importedAssets=[resource],
                      tracks=[dict(id='visual', kind='visual', title='Visual',
                                   clips=[dict(id='shot', resource=resource, inPoint=0, outPoint=1)])]))}},
        {'type': 'canvas.show', 'payload': {'item': dict(id=str(timeline_item), projectId=str(pid), kind='timeline',
            title='Agent timeline', binding=dict(role='editor', objectRef=dict(id=str(timeline_id), kind='timeline')))}}]})
    assert timeline.error is None, timeline
    render = register_video(business, run, projects, work, 'render.mp4')
    assert agent_evidence(render) == written
    snapshot = projects.snapshot(pid)
    rendered = call(business, run, 'publish-render', 'timeline.publishRender', {
        'itemId': str(timeline_item), 'editorId': str(timeline_id), 'asset': asset_reference(render),
        'outputId': str(uuid4()), 'title': 'Timeline render', 'position': dict(x=0, y=360),
    }, versions=versions(('canvas_item', next(i for i in snapshot.canvasItems if i.id == timeline_item)),
                         ('editor_document', next(d for d in snapshot.editorDocuments if d.id == timeline_id)),
                         ('asset', render)))
    assert rendered.error is None, rendered
    published_render = next(a for a in projects.snapshot(pid).assets if a.id == render.id)
    assert published_render.provenance.source == 'rendered'
    assert agent_evidence(published_render) == written
    reopened = {a.id: a for a in CreationProjects(LocalProjects(projects.local.repository)).snapshot(pid).assets}
    assert agent_evidence(reopened[preview.id]) == agent_evidence(reopened[render.id]) == written


def test_publish_commands_are_agent_catalog_entries():
    assert {'canvas.publishMedia', 'timeline.publishRender'} <= set(COMMANDS)
    command_schema_tool = next(t for t in tools() if t['function']['name'] == 'command_schema')
    enum = command_schema_tool['function']['parameters']['properties']['type']['enum']
    assert {'canvas.publishMedia', 'timeline.publishRender'} <= set(enum)
    batchable = COMMANDS['creation.batch'].model_json_schema()['$defs']['BatchPayload']
    kinds = set(batchable['properties']['operations']['items']['discriminator']['mapping'])
    # Publishing commands commit standalone, like the browser client sends them.
    assert 'canvas.publishMedia' not in kinds and 'timeline.publishRender' not in kinds
    assert 'asset.import' not in set(COMMANDS) and 'canvas.applyEdit' not in set(COMMANDS)


def test_agent_converts_camera_movement_with_shared_receipts_and_same_identity_undo(chain):
    business,run,work,projects=chain
    did=uuid4();raw=director_document(run.project_id,did)
    raw['data']['duration']=6
    recipe=dict(id='agent-bake',name='Agent move',presetId='orbit',algorithmVersion=1,start=1,duration=2,startingPose=CAMERA,parameters=dict(center=CAMERA['target'],sweep=90,orbitDirection='clockwise'))
    raw['data']['cameras'][0]['moveClips']=[recipe]
    created=call(business,run,'convert-create','editor.create',dict(document=raw))
    assert created.error is None,created
    before=projects.snapshot(run.project_id).editorDocuments[0]
    payload=dict(documentId=str(did),cameraId='camera-1',clipId='agent-bake')
    receipt=call(business,run,'convert-motion','director.cameraMove.convert',payload,versions(('editor_document',before)))
    assert receipt.error is None,receipt
    assert call(business,run,'convert-motion','director.cameraMove.convert',payload,versions(('editor_document',before)))==receipt
    after=projects.snapshot(run.project_id).editorDocuments[0]
    assert not after.data.cameras[0].moveClips and len(after.data.cameras[0].channels.position)>2
    undone=call(business,run,'convert-undo','history.undo',dict(targetCommandId=receipt.value['commandId']),versions(('editor_document',after)))
    assert undone.error is None,undone
    assert projects.snapshot(run.project_id).editorDocuments[0].data.cameras==before.data.cameras


def saved_stage(chain):
    business, run, _, projects = chain
    document_id, item_id = uuid4(), uuid4()
    created = call(business, run, 'stage', 'creation.batch', {'operations': [
        {'type': 'editor.create', 'payload': {'document': director_document(run.project_id, document_id)}},
        {'type': 'canvas.show', 'payload': {'item': dict(id=str(item_id), projectId=str(run.project_id),
            kind='external', title='Preview', binding=dict(role='editor', objectRef=dict(id=str(document_id), kind='director')))}},
    ]})
    assert created.error is None, created
    state = projects.snapshot(run.project_id)
    return dict(itemId=str(item_id), documentId=str(document_id)), versions(
        ('canvas_item', state.canvasItems[0]), ('editor_document', state.editorDocuments[0]))


requires_stage_browser = pytest.mark.skipif(not os.getenv('OPENDIRECTOR_CHROME_BIN'),
    reason='requires a production web build and OPENDIRECTOR_CHROME_BIN')


def first_video_frame(chain, asset):
    from PIL import Image

    business, run, work, _ = chain
    stream, _ = business.assets.open_media(run.project_id, asset.id)
    with stream:
        (work / 'actual.mp4').write_bytes(stream.read())
    pixels = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', str(work / 'actual.mp4'),
        '-frames:v', '1', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'])
    return Image.frombytes('RGB', (asset.metadata.width, asset.metadata.height), pixels)


@requires_stage_browser
def test_agent_renders_saved_stage_and_replays_publication(chain):
    business, run, _, projects = chain
    payload, expected = saved_stage(chain)
    result = call(business, run, 'render', 'director.render', payload, expected)
    assert result.error is None and result.value['status'] == 'applied', result
    assert call(business, run, 'render', 'director.render', payload, expected) == result
    state = projects.snapshot(run.project_id)
    assert len(state.assets) == 1 and len(state.canvasItems) == len(state.editorDocuments) == 2
    asset = state.assets[0]
    assert asset.provenance.source == 'rendered' and agent_evidence(asset) == (run.turn_id, 'codex', None)
    evidence = asset.provenance.directorRender
    assert str(evidence.sourceEditorId) == payload['documentId'] and evidence.sourceEditorRevision == 1
    assert evidence.plan.cameraId == 'camera-1' and evidence.plan.frameRate == 30
    assert (asset.metadata.width, asset.metadata.height) == (1280, 720)
    low, high = first_video_frame(chain, asset).convert('L').getextrema()
    assert high - low > 60


def test_agent_director_render_failures_are_replayable_without_partial_output(chain, monkeypatch, tmp_path):
    business, run, _, projects = chain
    payload, expected = saved_stage(chain)
    stale = call(business, run, 'old', 'director.render', payload, [expected[0], (*expected[1][:2], 99)])
    assert stale.error and stale.value['issues'][0]['code'] == 'revision_conflict'
    browser = tmp_path / 'broken-chrome'
    browser.write_bytes(b'')
    monkeypatch.setenv('OPENDIRECTOR_CHROME_BIN', str(browser))
    failed = call(business, run, 'broken', 'director.render', payload, expected)
    assert failed.error and failed.value['issues'][0]['code'] == 'director_render_failed'
    assert call(business, run, 'broken', 'director.render', payload, expected) == failed
    locked = call(business, run, 'lock', 'canvas.update', dict(itemId=payload['itemId'], locked=True), expected[:1])
    assert not locked.error, locked
    state = projects.snapshot(run.project_id)
    denied = call(business, run, 'locked', 'director.render', payload,
                  versions(('canvas_item', state.canvasItems[0]), ('editor_document', state.editorDocuments[0])))
    assert denied.error and denied.value['issues'][0]['code'] == 'role_restricted'
    state = projects.snapshot(run.project_id)
    assert not state.assets and len(state.canvasItems) == len(state.editorDocuments) == 1


@requires_stage_browser
def test_agent_renders_storyboard_with_pinned_model_and_background(chain):
    import base64
    import json
    import struct
    from PIL import Image

    business, run, work, projects = chain
    payload, expected = saved_stage(chain)
    geometry = base64.b64encode(struct.pack('<9f', -2, 0, 0, 2, 0, 0, 0, 3, 0)).decode()
    model = dict(asset=dict(version='2.0'), scene=0, scenes=[dict(nodes=[0])], nodes=[dict(mesh=0)],
        buffers=[dict(byteLength=36, uri='data:application/octet-stream;base64,' + geometry)],
        bufferViews=[dict(buffer=0, byteLength=36)],
        accessors=[dict(bufferView=0, componentType=5126, count=3, type='VEC3', min=[-2, 0, 0], max=[2, 3, 0])],
        materials=[dict(emissiveFactor=[1, 0, 0], pbrMetallicRoughness=dict(baseColorFactor=[1, 0, 0, 1]))],
        meshes=[dict(primitives=[dict(attributes=dict(POSITION=0), material=0)])])
    (work / 'triangle.gltf').write_text(json.dumps(model))
    Image.new('RGB', (64, 64), '#0000ff').save(work / 'blue.png')
    for filename, kind in [('triangle.gltf', 'file'), ('blue.png', 'image')]:
        response = call(business, run, filename, 'artifact.publish',
                        dict(path=filename, name=filename, expectedKind=kind))
        assert not response.error, response
    refs = {a.kind: asset_reference(a) for a in projects.snapshot(run.project_id).assets}
    document = director_document(run.project_id, payload['documentId'])
    document['data'].update(cameraSource='storyboard', shots=[dict(id='one', start=0, duration=.5, cameraId='camera-1')],
        objects=[dict(id='triangle', kind='gltf', role='scene', format='gltf', asset=refs['file'],
                      name='Triangle', color='#ff0000', **TRANSFORM)],
        environment=dict(groundVisible=False, backgroundAsset=refs['image']))
    saved = call(business, run, 'save-scene', 'editor.save', dict(document=document), expected[1:])
    assert not saved.error, saved
    state = projects.snapshot(run.project_id)
    result = call(business, run, 'render-scene', 'director.render', payload,
                  versions(('canvas_item', state.canvasItems[0]), ('editor_document', state.editorDocuments[0])))
    assert not result.error, result
    asset = next(a for a in projects.snapshot(run.project_id).assets if a.kind == 'video')
    assert asset.provenance.directorRender.plan.cameraSource == 'storyboard'
    assert asset.metadata.durationSeconds == pytest.approx(.5, abs=.001)
    frame = first_video_frame(chain, asset)
    assert frame.getpixel((0, 0))[2] > 200 and frame.getpixel((640, 360))[0] > 200
