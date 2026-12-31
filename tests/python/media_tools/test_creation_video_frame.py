import json
import shutil
import subprocess
from uuid import uuid4

import pytest

from opendirector.application.creation.creation_canvas import asset_ref
from opendirector.application.media_tools.creation_tool_assets import CreationToolAssets
from opendirector.domain.creation.assets import AssetProvenance
from opendirector.domain.creation.commands import parse_command
from opendirector.media.processing import _frame_sync_option
from test_creation_canvas_service import project, send, ver


pytestmark = pytest.mark.cpu


def test_capture_frame_publishes_exact_source_and_replays(project, tmp_path, monkeypatch):
    from opendirector.application.media_tools import creation_video_frame

    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('Frame capture requires FFmpeg and ffprobe')
    store, pid, session = project
    source_file = tmp_path / 'source.mp4'
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error',
        '-f', 'lavfi', '-i', 'color=red:size=64x48:rate=24:d=1',
        '-f', 'lavfi', '-i', 'color=blue:size=64x48:rate=24:d=1',
        '-filter_complex', '[0:v][1:v]concat=n=2:v=1:a=0[v]', '-map', '[v]',
        '-c:v', 'libx264', str(source_file)], check=True)
    assets = CreationToolAssets(store)
    record = assets.import_file(pid, uuid4(), source_file.name, source_file.read_bytes(), session,
        provenance=AssetProvenance(source='upload'))
    asset = assets.assets.get(pid, record['id'])
    source = asset_ref(asset)
    node_id = uuid4()
    assert send(store, pid, 'canvas.show', session=session, item=dict(id=node_id, projectId=pid, kind='video',
        binding=dict(role='material', objectRef=source))).status == 'applied'
    node = next(item for item in store.snapshot(pid).canvasItems if item.id == node_id)
    payload = dict(sourceItemId=node_id, source=source, positionSeconds=1.5, name='Blue.png')
    versions = [ver('canvas_item', node), ver('asset', asset)]
    command = parse_command(dict(commandId=uuid4(), projectId=pid, type='video.captureFrame',
        payload=payload, expectedVersions=versions))
    receipt = store.execute(command, session=session, source='agent')
    assert receipt.status == 'applied', receipt
    saved = store.snapshot(pid)
    output = next(a for a in saved.assets if a.id != asset.id)
    result = next(item for item in saved.canvasItems if item.id != node_id)
    assert result.kind == 'image' and result.binding.objectRef == asset_ref(output)
    assert output.provenance.sources == (source,) and output.provenance.sourceItemId == node_id
    document = next(d for d in saved.editorDocuments if d.id == output.provenance.editorDocumentId)
    assert document.data.tool == 'video-frame-capture'
    assert document.data.parameters == {'positionSeconds': 1.5}
    with assets.assets.open_media(pid, output.id)[0] as stream:
        image = stream.read()
    pixel = subprocess.check_output(['ffmpeg', '-nostdin', '-v', 'error', '-i', 'pipe:0', '-vf', 'scale=1:1',
        '-frames:v', '1', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'], input=image)
    assert pixel[2] > 200 and pixel[0] < 30

    def unexpected(*args):
        pytest.fail('Replay or invalid request must not decode')
    monkeypatch.setattr(creation_video_frame, 'displayed_frame_at', unexpected)
    assert store.execute(command, session=session, source='agent') == receipt
    invalid = command.model_copy(update={'commandId': uuid4(), 'payload': command.payload.model_copy(
        update={'positionSeconds': 2.0})})
    rejected = store.execute(invalid, session=session, source='agent')
    assert rejected.status == 'rejected' and rejected.issues[0].code == 'invalid_input'
    assert store.snapshot(pid) == saved

    undo = send(store, pid, 'history.undo', session=session, targetCommandId=command.commandId,
        versions=[*[ver('canvas_item', i) for i in saved.canvasItems],
                  *[ver('editor_document', d) for d in saved.editorDocuments]])
    assert undo.status == 'applied', undo
    assert sum(i.visible for i in store.snapshot(pid).canvasItems) == 1


def test_capture_rejects_changed_source_before_decoding(project, tmp_path, monkeypatch):
    store, pid, session = project
    assets = CreationToolAssets(store)
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('Frame capture requires FFmpeg and ffprobe')
    source_file = tmp_path / 'source.mp4'
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
        'color=red:size=64x48:rate=24:d=1', '-c:v', 'libx264', str(source_file)], check=True)
    record = assets.import_file(pid, uuid4(), source_file.name, source_file.read_bytes(), session,
        provenance=AssetProvenance(source='upload'))
    asset = assets.assets.get(pid, record['id'])
    node_id = uuid4()
    assert send(store, pid, 'canvas.show', session=session, item=dict(id=node_id, projectId=pid, kind='video',
        binding=dict(role='material', objectRef=asset_ref(asset)))).status == 'applied'
    node = next(item for item in store.snapshot(pid).canvasItems if item.id == node_id)
    command = parse_command(dict(commandId=uuid4(), projectId=pid, type='video.captureFrame',
        payload=dict(sourceItemId=node_id, source=asset_ref(asset), positionSeconds=0, name='Red.png'),
        expectedVersions=[ver('canvas_item', node), ver('asset', asset)]))
    assert send(store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', node)],
        itemId=node_id, title='Changed').status == 'applied'
    def unexpected(*args):
        pytest.fail('Stale source must not decode')
    monkeypatch.setattr('opendirector.application.media_tools.creation_video_frame.displayed_frame_at', unexpected)
    rejected = store.execute(command, session=session, source='agent')
    assert rejected.status == 'rejected' and rejected.issues[0].code == 'revision_conflict'
    assert len(store.snapshot(pid).assets) == 1


def test_capture_rechecks_source_after_decoding(project, tmp_path, monkeypatch):
    from opendirector.application.media_tools import creation_video_frame

    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('Frame capture requires FFmpeg and ffprobe')
    store, pid, session = project
    source_file = tmp_path / 'source.mp4'
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
        'color=red:size=64x48:rate=24:d=1', '-c:v', 'libx264', str(source_file)], check=True)
    assets = CreationToolAssets(store)
    record = assets.import_file(pid, uuid4(), source_file.name, source_file.read_bytes(), session,
        provenance=AssetProvenance(source='upload'))
    asset = assets.assets.get(pid, record['id'])
    node_id = uuid4()
    assert send(store, pid, 'canvas.show', session=session, item=dict(id=node_id, projectId=pid, kind='video',
        binding=dict(role='material', objectRef=asset_ref(asset)))).status == 'applied'
    node = next(item for item in store.snapshot(pid).canvasItems if item.id == node_id)
    command = parse_command(dict(commandId=uuid4(), projectId=pid, type='video.captureFrame',
        payload=dict(sourceItemId=node_id, source=asset_ref(asset), positionSeconds=.5, name='Red.png'),
        expectedVersions=[ver('canvas_item', node), ver('asset', asset)]))
    decode = creation_video_frame.displayed_frame_at

    def change_after_decode(*args):
        result = decode(*args)
        assert send(store, pid, 'canvas.update', session=session, versions=[ver('canvas_item', node)],
            itemId=node_id, title='Changed during decode').status == 'applied'
        return result

    monkeypatch.setattr(creation_video_frame, 'displayed_frame_at', change_after_decode)
    receipt = store.execute(command, session=session, source='agent')
    assert receipt.status == 'rejected' and receipt.issues[0].code == 'revision_conflict'
    snapshot = store.snapshot(pid)
    assert len(snapshot.assets) == 1 and len(snapshot.canvasItems) == 1 and not snapshot.editorDocuments


def test_capture_uses_video_duration_not_longer_audio(project, tmp_path):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('Frame capture requires FFmpeg and ffprobe')
    store, pid, session = project
    source_file = tmp_path / 'long-audio.mp4'
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
        'color=red:size=64x48:rate=24:d=1', '-f', 'lavfi', '-i', 'sine=duration=3',
        '-c:v', 'libx264', '-c:a', 'aac', str(source_file)], check=True)
    assets = CreationToolAssets(store)
    record = assets.import_file(pid, uuid4(), source_file.name, source_file.read_bytes(), session,
        provenance=AssetProvenance(source='upload'))
    asset = assets.assets.get(pid, record['id'])
    node_id = uuid4()
    assert send(store, pid, 'canvas.show', session=session, item=dict(id=node_id, projectId=pid, kind='video',
        binding=dict(role='material', objectRef=asset_ref(asset)))).status == 'applied'
    node = next(item for item in store.snapshot(pid).canvasItems if item.id == node_id)
    def capture(seconds):
        return send(store, pid, 'video.captureFrame', session=session,
            versions=[ver('canvas_item', node), ver('asset', asset)], sourceItemId=node_id,
            source=asset_ref(asset), positionSeconds=seconds, name='Frame.png')
    rejected = capture(2.5)
    assert rejected.status == 'rejected' and rejected.issues[0].code == 'invalid_input'
    assert len(store.snapshot(pid).assets) == 1
    assert capture(.99).status == 'applied'
    assert len(store.snapshot(pid).assets) == 2


def test_capture_selects_the_probed_video_stream(project, tmp_path):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('Frame capture requires FFmpeg and ffprobe')
    store, pid, session = project
    source_file = tmp_path / 'multiple.mp4'
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
        'color=red:size=64x48:rate=24:d=1', '-f', 'lavfi', '-i', 'color=blue:size=128x96:rate=24:d=1',
        '-map', '0:v', '-map', '1:v', '-disposition:v:0', '0', '-disposition:v:1', 'default',
        '-c:v', 'libx264', str(source_file)], check=True)
    assets = CreationToolAssets(store)
    record = assets.import_file(pid, uuid4(), source_file.name, source_file.read_bytes(), session,
        provenance=AssetProvenance(source='upload'))
    asset = assets.assets.get(pid, record['id'])
    node_id = uuid4()
    assert send(store, pid, 'canvas.show', session=session, item=dict(id=node_id, projectId=pid, kind='video',
        binding=dict(role='material', objectRef=asset_ref(asset)))).status == 'applied'
    node = next(item for item in store.snapshot(pid).canvasItems if item.id == node_id)
    receipt = send(store, pid, 'video.captureFrame', session=session,
        versions=[ver('canvas_item', node), ver('asset', asset)], sourceItemId=node_id,
        source=asset_ref(asset), positionSeconds=.5, name='Red.png')
    assert receipt.status == 'applied', receipt
    output = next(a for a in store.snapshot(pid).assets if a.id != asset.id)
    assert (output.metadata.width, output.metadata.height) == (64, 48)
    with assets.assets.open_media(pid, output.id)[0] as stream:
        pixel = subprocess.check_output(['ffmpeg', '-nostdin', '-v', 'error', '-i', 'pipe:0', '-vf', 'scale=1:1',
            '-frames:v', '1', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'], input=stream.read())
    assert pixel[0] > 200 and pixel[2] < 30



def test_capture_vfr_uses_frame_displayed_at_requested_time(project, tmp_path):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('Frame capture requires FFmpeg and ffprobe')
    store, pid, session = project
    source_file = tmp_path / 'vfr.mp4'
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
        'color=blue:size=64x48:rate=1:d=4', '-vf',
        "drawbox=x=0:y=0:w=iw:h=ih:color=red:t=fill:enable='eq(n,0)',drawbox=x=0:y=0:w=iw:h=ih:color=lime:t=fill:enable='eq(n,3)',select='not(eq(n,2))'",
        _frame_sync_option(), 'passthrough', '-c:v', 'libx264', str(source_file)], check=True)
    from opendirector.media.processing import frame_times
    assert frame_times(source_file) == [0., 1., 3.]
    assets = CreationToolAssets(store)
    record = assets.import_file(pid, uuid4(), source_file.name, source_file.read_bytes(), session,
        provenance=AssetProvenance(source='upload'))
    asset = assets.assets.get(pid, record['id'])
    node_id = uuid4()
    assert send(store, pid, 'canvas.show', session=session, item=dict(id=node_id, projectId=pid, kind='video',
        binding=dict(role='material', objectRef=asset_ref(asset)))).status == 'applied'
    node = next(item for item in store.snapshot(pid).canvasItems if item.id == node_id)
    for seconds, channel in ((.5, 0), (1., 2), (2.5, 2), (3., 1), (3.5, 1)):
        before = {a.id for a in store.snapshot(pid).assets}
        receipt = send(store, pid, 'video.captureFrame', session=session,
            versions=[ver('canvas_item', node), ver('asset', asset)], sourceItemId=node_id,
            source=asset_ref(asset), positionSeconds=seconds, name='Frame.png')
        assert receipt.status == 'applied', receipt
        output = next(a for a in store.snapshot(pid).assets if a.id not in before)
        with assets.assets.open_media(pid, output.id)[0] as stream:
            pixel = subprocess.check_output(['ffmpeg', '-nostdin', '-v', 'error', '-i', 'pipe:0', '-vf', 'scale=1:1',
                '-frames:v', '1', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'], input=stream.read())
        assert pixel[channel] > 200 and all(pixel[i] < 30 for i in range(3) if i != channel)


def test_capture_long_video_uses_bounded_timestamp_probe(tmp_path, monkeypatch):
    from opendirector.media import processing

    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('Frame capture requires FFmpeg and ffprobe')
    source = tmp_path / 'long.mp4'
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
        'color=blue:size=64x48:rate=24:d=90', '-c:v', 'libx264', '-g', '48', str(source)], check=True)
    run = processing._run
    probes = []

    def observe(args, **kwargs):
        if args[0] == 'ffprobe':
            probes.append(args[args.index('-read_intervals') + 1] if '-read_intervals' in args else None)
        return run(args, **kwargs)

    monkeypatch.setattr(processing, '_run', observe)
    assert processing.displayed_frame_at(source, 80.5, tmp_path / 'frame.png')
    assert probes == ['78.500000%82.500000']


def test_capture_video_with_delayed_picture_start(project, tmp_path):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('Frame capture requires FFmpeg and ffprobe')
    store, pid, session = project
    source_file = tmp_path / 'delayed.mp4'
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-itsoffset', '1', '-f', 'lavfi', '-i',
        'color=red:size=64x48:rate=24:d=2', '-f', 'lavfi', '-i', 'sine=duration=4',
        _frame_sync_option(), 'passthrough', '-c:v', 'libx264', '-c:a', 'aac', str(source_file)], check=True)
    probe = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
        '-show_entries', 'stream=start_time,duration', '-of', 'json', str(source_file)]))['streams'][0]
    assert float(probe['start_time']) == pytest.approx(1., abs=.001)
    assert float(probe['duration']) == pytest.approx(2., abs=.001)
    assets = CreationToolAssets(store)
    record = assets.import_file(pid, uuid4(), source_file.name, source_file.read_bytes(), session,
        provenance=AssetProvenance(source='upload'))
    asset = assets.assets.get(pid, record['id'])
    node_id = uuid4()
    assert send(store, pid, 'canvas.show', session=session, item=dict(id=node_id, projectId=pid, kind='video',
        binding=dict(role='material', objectRef=asset_ref(asset)))).status == 'applied'
    node = next(item for item in store.snapshot(pid).canvasItems if item.id == node_id)
    def capture(seconds):
        return send(store, pid, 'video.captureFrame', session=session,
            versions=[ver('canvas_item', node), ver('asset', asset)], sourceItemId=node_id,
            source=asset_ref(asset), positionSeconds=seconds, name='Frame.png')
    assert capture(.5).status == 'rejected'
    receipt = capture(2.5)
    assert receipt.status == 'applied', receipt
    assert capture(3.5).status == 'rejected'
    assert len(store.snapshot(pid).assets) == 2
