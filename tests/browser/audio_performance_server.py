"""Isolated CPU acceptance server; every generation request returns a labelled fixture."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

import httpx
import uvicorn

root = Path(os.environ.get('OPENDIRECTOR_PERFORMANCE_TEST_ROOT') or
            tempfile.mkdtemp(prefix='opendirector-creation-performance-')).resolve()
if root.parent != Path(tempfile.gettempdir()).resolve() or not root.name.startswith('opendirector-creation-performance-'):
    raise ValueError('Use an isolated performance fixture directory directly under system temp')
os.environ['OPENDIRECTOR_ROOT'] = str(root)
sys.argv.extend(['--root', str(root), '--empty-models'])

from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.application.creation import creation_generation
from opendirector.integrations.providers import GenerationProviders
from opendirector.integrations.capability_probe import CapabilityProbe
from opendirector_api import main
from opendirector.application.creation.creation_canvas import asset_ref
from opendirector.application.media_tools.creation_tool_assets import CreationToolAssets
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.domain.creation.commands import parse_command
from uuid import uuid4

configs = ModelConfigs(root)
caps = dict(outputs=[dict(resolution='480P', width=832, height=480, durations=[5])],
    defaultResolution='480P', defaultDuration=5, dimensionStep=32, lockedAudio=True)
if not configs.list():
    configs.save('video', 'http://127.0.0.1:12345/v1', 'pika8-frozen-audio', '',
        protocol='vllm_omni', connection_type='self_hosted', auth_mode='none',
        video_adapter='fasth3', video_capabilities=caps, capability_auto_check=False)
clip = subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
    'color=green:s=832x480:r=24', '-frames:v', '124', '-threads', '1', '-c:v', 'libx264',
    '-pix_fmt', 'yuv420p', '-movflags', 'frag_keyframe+empty_moov', '-f', 'mp4', 'pipe:1'],
    capture_output=True, check=True).stdout
evidence = os.environ.get('OPENDIRECTOR_PERFORMANCE_EVIDENCE')
source_clip = clip
if evidence:
    evidence = Path(evidence)
    source_clip = (evidence / 'source-silent.mp4').read_bytes()
    clip = (evidence / 'gpu-result.mp4').read_bytes()
calls = []


def provider(request):
    from email.parser import BytesParser
    from email.policy import default
    if request.url.host != '127.0.0.1' or request.url.port != 12345:
        raise AssertionError('Unexpected provider endpoint')
    if request.method == 'POST' and request.url.path == '/v1/videos':
        message = BytesParser(policy=default).parsebytes(
            b'Content-Type: ' + request.headers['content-type'].encode() + b'\r\n\r\n' + request.content)
        fields, files = {}, []
        for part in message.iter_parts():
            name = part.get_param('name', header='content-disposition')
            if part.get_filename():
                files.append(name)
            else:
                fields[name] = part.get_payload(decode=True).decode()
        assert files == ['input_references', 'frozen_audio']
        assert int(fields['num_frames']) % 17 == 5
        calls.append(dict(fields=fields, files=files, mock=True))
        return httpx.Response(200, json={'id': fields['request_id']})
    if request.url.path.endswith('/content'):
        return httpx.Response(200, content=clip)
    if request.method == 'GET' and '/videos/' in request.url.path:
        return httpx.Response(200, json={'status': 'completed'})
    return httpx.Response(404)


class MockedProviders(GenerationProviders):
    def __init__(self, store):
        super().__init__(store, transport=httpx.MockTransport(provider), retry_delays=(0, 0), poll_interval=0)


creation_generation.GenerationProviders = MockedProviders
original_probe = CapabilityProbe.__init__


def probe(self, *args, **kwargs):
    kwargs['transport'] = httpx.MockTransport(lambda request: httpx.Response(404))
    original_probe(self, *args, **kwargs)


CapabilityProbe.__init__ = probe
original_app = main.create_app


def create_app(store, **kwargs):
    kwargs['generation_provider'] = None
    app = original_app(store, **kwargs)
    @app.post('/api/audio-performance-test-seed')
    def seed():
        projects = CreationProjects(store)
        pid, session, spec_id, target = uuid4(), str(uuid4()), uuid4(), uuid4()
        def command(kind, payload, versions=()):
            request = parse_command(dict(commandId=uuid4(), projectId=pid, type=kind,
                payload=payload, expectedVersions=versions))
            receipt = projects.execute(request, session=session if kind != 'project.create' else None)
            assert receipt.status == 'applied', receipt
        command('project.create', dict(name=f'配音驱动表演 · 模拟验收 {str(pid)[:8]}'))
        projects.open(pid, session)
        assets = CreationToolAssets(projects)
        audio = (evidence / 'dialogue.wav').read_bytes() if evidence else subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
            'anullsrc=r=16000:cl=mono', '-t', str(124 / 24), '-f', 'wav', 'pipe:1'],
            capture_output=True, check=True).stdout
        ids = []
        for index, (name, data) in enumerate((('Source shot.mp4', source_clip), ('Approved dialogue.wav', audio))):
            record = assets.import_file(pid, uuid4(), name, data, session)
            asset = assets.assets.get(pid, record['id'])
            ids.append(str(asset.id))
            command('canvas.show', dict(item=dict(id=uuid4(), projectId=pid, kind=asset.kind,
                title=name, position=dict(x=40, y=40 + index * 330),
                binding=dict(role='material', objectRef=asset_ref(asset)))))
        command('generationSpec.create', dict(spec=dict(id=spec_id, projectId=pid, kind='video',
            modelConfigId=configs.list()[0]['id'], prompt='Replay existing GPU result; no new model call.' if evidence else 'CPU fixture; not a real model result.',
            parameters=dict(videoMode='reference', durationSeconds=5, resolution='480P'))))
        command('canvas.show', dict(item=dict(id=target, projectId=pid, kind='video',
            title='Performance · existing result replay' if evidence else 'Performance · mock output', position=dict(x=650, y=100),
            binding=dict(role='empty', draftSpec=dict(id=spec_id)))))
        for index, identity in enumerate(ids):
            snapshot = projects.snapshot(pid)
            spec = snapshot.generationSpecs[-1]
            item = next(item for item in snapshot.canvasItems if item.id == target)
            asset = next(asset for asset in snapshot.assets if str(asset.id) == identity)
            command('reference.add', dict(reference=dict(id=uuid4(), projectId=pid,
                targetSpecId=spec_id, order=index, binding='pinned', source=asset_ref(asset))),
                [dict(objectType='generation_spec', id=spec.id, revision=spec.revision),
                 dict(objectType='canvas_item', id=item.id, revision=item.revision)])
        return dict(project=str(pid), session=session, target=str(target), spec=str(spec_id), assets=ids)
    return app


main.create_app = create_app
original_run = uvicorn.run


def run(app, **kwargs):
    @app.get('/api/audio-performance-test-health')
    def health():
        return dict(isolated=True, provider='httpx-mock', replayExistingGpuResult=bool(evidence), calls=calls, root=str(root))
    original_run(app, **kwargs)


uvicorn.run = run
runpy.run_path(str(Path(__file__).with_name('creation_server.py')), run_name='__main__')
