"""Approved dialogue stays separate from ordinary references across commands and execution."""
from contextlib import nullcontext
import importlib.util
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest

from opendirector.application.media_tools.creation_tool_assets import CreationToolAssets
from opendirector.application.creation.creation_generation import CreationGeneration
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.integrations.providers import GenerationProviders
from generation_helpers import command
from test_creation_canvas_service import make_project_case, send, ver
from test_creation_parameters import form, done
from test_creation_generation_service import anyio_backend


pytestmark = pytest.mark.cpu


def module(name):
    path = Path(__file__).resolve().parents[3] / 'tools' / 'pika-performance' / (name + '.py')
    spec = importlib.util.spec_from_file_location('performance_' + name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


@pytest.fixture
def inputs(tmp_path, request):
    frames, audio_seconds = getattr(request, 'param', (124, 124 / 24))
    video = subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
        'color=green:s=832x480:r=24', '-frames:v', str(frames), '-threads', '1', '-c:v', 'libx264',
        '-pix_fmt', 'yuv420p', '-movflags', 'frag_keyframe+empty_moov', '-f', 'mp4', 'pipe:1'],
        capture_output=True, check=True).stdout
    audio = subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
        'anullsrc=r=16000:cl=mono', '-t', str(audio_seconds), '-f', 'wav', 'pipe:1'],
        capture_output=True, check=True).stdout
    return video, audio


@pytest.mark.anyio
@pytest.mark.parametrize('supported', [True, False])
@pytest.mark.parametrize('inputs, problem', [
    ((124, 124 / 24), None), ((141, 141 / 24), None),
    ((120, 5), 'grid'), ((124, 4), 'duration'), ((124, 124 / 24), 'selection'),
], indirect=['inputs'])
async def test_locked_dialogue_request_and_cold_reopen(tmp_path, inputs, supported, problem, monkeypatch):
    monkeypatch.setenv('OPENDIRECTOR_ROOT', str(tmp_path))
    project = make_project_case(tmp_path)
    store, pid, session = project
    calls = []
    def handler(request):
        if request.method == 'POST':
            calls.append(form(request))
            return httpx.Response(200, json={'id': 'mock-performance'})
        if request.url.path.endswith('/content'):
            return httpx.Response(200, content=inputs[0])
        return httpx.Response(200, json={'status': 'completed'})
    assets = CreationToolAssets(store)
    ids = [assets.import_file(pid, uuid4(), name, data, session)['id']
           for name, data in zip(('source.mp4', 'approved.wav'), inputs)]
    configs = ModelConfigs(store.local.repository)
    caps = dict(outputs=[dict(resolution='480P', width=832, height=480, durations=[5])],
                defaultResolution='480P', defaultDuration=5, dimensionStep=32, lockedAudio=supported)
    config = configs.save('video', 'http://fixture.invalid/v1', 'pika8-frozen-audio', '',
        connection_type='self_hosted', protocol='vllm_omni', video_adapter='fasth3', video_capabilities=caps)
    runner = CreationGeneration(store, configs)
    runner.provider = GenerationProviders(runner.store, transport=httpx.MockTransport(handler), poll_interval=0)
    performance = dict(sourceAssetId=ids[0], dialogueAssetId=ids[1], speaker='前方绿衣人物',
                       listeners='后方与右侧人物保持安静，先惊讶再微笑', directions='先愉快，回忆时愤怒，最后释然')
    if problem == 'selection':
        performance['sourceAssetId'] = str(uuid4())
    try:
        request = command(project, config, kind='video', prompt='A restrained performance', references=ids,
            parameters=dict(videoMode='reference', resolution='480P', durationSeconds=5,
                            generateAudio=True, autoDuration=False, audioPerformance=performance))
        saved = store.snapshot(pid)
        assert CreationProjects(LocalProjects(store.local.repository)).snapshot(pid) == saved
        receipt = await runner.execute(request, session=session)
        if not supported or problem is not None:
            assert receipt.status == 'rejected'
            assert not calls and not store.snapshot(pid).jobs
            return
        assert receipt.status == 'accepted', receipt
        await done(runner)
        snapshot = store.snapshot(pid)
        job = snapshot.jobs[-1]
        assert job.status == 'succeeded', job.errorDetails
        assert job.execution.audioPerformance.model_dump(mode='json') == performance
        fields, files = calls[0]
        assert files == [('input_references', inputs[0]), ('frozen_audio', inputs[1])]
        assert fields['num_inference_steps'] == str(job.execution.numInferenceSteps) == '8'
        assert fields['size'] == job.execution.size == '832x480'
        assert int(fields['num_frames']) == job.execution.numFrames
        assert job.execution.fps == 24
        assert performance['speaker'] in fields['prompt'] and performance['listeners'] in fields['prompt']
        spec = snapshot.generationSpecs[-1]
        changed = spec.model_copy(update={'parameters': spec.parameters.model_copy(update={
            'audioPerformance': spec.parameters.audioPerformance.model_copy(update={'directions': '新演绎'})})})
        assert send(store, pid, 'generationSpec.update', session=session,
                    versions=[ver('generation_spec', spec)], spec=changed).status == 'applied'
        reopened = CreationProjects(LocalProjects(store.local.repository)).snapshot(pid)
        assert reopened.generationSpecs[-1].parameters.audioPerformance.directions == '新演绎'
        assert reopened.jobs[-1].execution.audioPerformance.directions == performance['directions']
        assert (await runner.execute(request, session=session)) == receipt
        assert len(calls) == 1
        assert [ref.asset.assetId for ref in job.inputSnapshot.references] == list(map(UUID, ids))
    finally:
        await runner.close()


@pytest.mark.parametrize('corrupt', [False, True])
def test_eight_step_sampler_checks_every_frozen_audio_result(corrupt):
    import numpy as np
    class Tensor(np.ndarray):
        def __getitem__(self, key): return np.asarray(super().__getitem__(key)).view(Tensor)
        def to(self, *_): return self
        def cpu(self): return self
        def float(self): return self.astype(float).view(Tensor)
        def clone(self): return self.copy().view(Tensor)
        def contiguous(self): return self
        def expand(self, *shape): return np.broadcast_to(self, shape).view(Tensor)
    class Generator:
        def __init__(self, *_): pass
        def manual_seed(self, seed):
            self.random = np.random.default_rng(seed)
            return self
    torch = SimpleNamespace(Generator=Generator, inference_mode=nullcontext,
        randn=lambda shape, generator, device: generator.random.standard_normal(shape).view(Tensor),
        equal=np.array_equal, lerp=lambda start, end, weight: start + (end - start) * weight,
        zeros_like=lambda value: np.zeros_like(value).view(Tensor),
        ones=lambda *shape: np.ones(shape).view(Tensor),
        linspace=lambda start, end, count: np.linspace(start, end, count).view(Tensor))
    worker = module('worker')
    calls = []
    class Model:
        def to(self, *_): return self
        def requires_grad_(self, *_): return self
        def eval(self): return self
    class Wrapper(Model):
        def __init__(self, model): pass
        def __call__(self, **kwargs):
            calls.append(kwargs['frozen_audio_latents'].clone())
            audio = kwargs['frozen_audio_latents']
            return torch.zeros_like(kwargs['noisy_image_or_video']), audio + (1 if corrupt else 0)
    runtime = dict(build_transformer=lambda *args, **kwargs: Model(), BASE='unused',
        merge_turbo=lambda model: None, H3DiffusionWrapper=Wrapper,
        prepare_conditioning=lambda value, *args, **kwargs: value,
        evaluation_noise_scope=lambda *args: nullcontext(),
        inference_sigmas=lambda *args: torch.linspace(1, 0, 9), G=SimpleNamespace(VIDEO_LATENT_CHANNELS=1))
    geometry = SimpleNamespace(num_latent_frames=2, latent_height=2, latent_width=2)
    locked = torch.ones(1, 2, 1)
    if corrupt:
        with pytest.raises(ValueError, match='Frozen dialogue changed'):
            worker.sample_video(runtime, torch, {}, locked, geometry, seed=1, device='cpu')
    else:
        output = worker.sample_video(runtime, torch, {}, locked, geometry, seed=1, device='cpu')
        assert len(calls) == 8 and output.shape == (2, 1, 2, 2)
        assert all(torch.equal(value, locked) for value in calls)


def test_worker_uses_existing_reference_audio_interface_and_preserves_output_wave(tmp_path, monkeypatch):
    import json
    import sys
    import numpy as np
    worker = module('worker')
    source, audio, output = [tmp_path / name for name in ('source.mp4', 'approved.wav', 'result.mp4')]
    source.write_bytes(b'source')
    audio.write_bytes(b'approved')
    wave = np.arange(2 * 165334, dtype=np.float32).reshape(2, 165334)
    calls = []
    class Latents:
        shape = (1, 207, 64)
        def __getitem__(self, key): return self
        def contiguous(self): return self
    class Reference:
        @staticmethod
        def from_spec(value):
            calls.append(value)
            return SimpleNamespace(audio=wave.copy() if value.startswith('audio:') else None)
    class Encoder:
        def __init__(self, *args, **kwargs): pass
        def encode(self, request): return dict(geometry=SimpleNamespace(num_audio_latents=207))
        def encode_audio_latent(self, value):
            assert value.shape == (2, 165333)
            value[:] = -1
            return Latents()
        def free(self): pass
    class Decoder:
        def __init__(self, *args, **kwargs): pass
        def decode_video(self, latents): return SimpleNamespace(shape=(124, 480, 832, 3))
    def write(path, pixels, audio):
        np.testing.assert_array_equal(audio, wave)
        Path(path).write_bytes(b'mocked video')
    runtime = dict(configure_numerics_backend=lambda *args, **kwargs: None,
        G=SimpleNamespace(FPS=24, AUDIO_SAMPLE_RATE=32000, align_num_frames=lambda count: count + (5-count) % 17),
        Reference=Reference, Request=lambda **kwargs: SimpleNamespace(**kwargs), BASE='unused',
        H3ConditionEncoder=Encoder, evaluation_noise_scope=lambda *args: nullcontext(),
        clear=lambda: None, H3Decoders=Decoder, write_mp4=write)
    torch = SimpleNamespace(inference_mode=nullcontext, cuda=SimpleNamespace(
        reset_peak_memory_stats=lambda: None, max_memory_allocated=lambda: 0, max_memory_reserved=lambda: 0))
    monkeypatch.setitem(sys.modules, 'torch', torch)
    monkeypatch.setattr(worker.runpy, 'run_path', lambda path: runtime)
    monkeypatch.setattr(worker, 'sample_video', lambda *args, **kwargs: 'mock latents')
    monkeypatch.setattr(subprocess, 'check_output', lambda *args, **kwargs: json.dumps(
        dict(streams=[dict(duration=str(124 / 24))], format=dict(duration=str(124 / 24)))))
    before_path = list(sys.path)
    worker.run(tmp_path / 'entry.py', source, audio, output, 'acting', 1, 124)
    assert sys.path == before_path
    assert calls == ['audio:' + str(audio), 'video:' + str(source)]
    report = json.loads(output.with_suffix('.json').read_text())
    assert report['frames'] == 124 and report['audioGridAdjustmentSamples'] == -1
    assert report['audioOutput'] == 'original_waveform'


@pytest.mark.skipif(os.name != 'posix', reason='Pika gateway runs in the existing Linux runtime')
def test_gateway_replay_conflict_failure_and_restart_do_not_resubmit(tmp_path):
    from fastapi.testclient import TestClient
    import time
    gateway = module('server')
    calls = []
    def execute(directory, prompt, seed):
        calls.append((prompt, seed))
        if prompt == 'fail':
            raise RuntimeError('fixture failure')
        (directory / 'result.mp4').write_bytes(b'mock-video')
    app = gateway.create_app(Path('not-executed'), tmp_path, execute=execute)
    with TestClient(app) as client:
        identity = str(uuid4())
        def submit(prompt='happy', key=identity):
            return client.post('/v1/videos', data=dict(request_id=key, model='pika8-frozen-audio', prompt=prompt, num_frames=124),
                files=dict(input_references=('source.mp4', b'video'), frozen_audio=('approved.wav', b'audio')))
        def completed(key):
            for _ in range(100):
                value = client.get('/v1/videos/' + key).json()
                if value['status'] not in {'queued', 'in_progress'}:
                    return value
                time.sleep(.01)
            raise AssertionError('Mock job did not settle')
        assert submit().status_code == 200
        assert completed(identity)['status'] == 'completed'
        assert submit().json()['status'] == 'completed'
        assert submit('angry').status_code == 409
        assert client.get('/v1/videos/' + identity + '/content').content == b'mock-video'
        failed = str(uuid4())
        assert submit('fail', failed).status_code == 200
        assert completed(failed)['status'] == 'failed'
        assert submit('fail', failed).json()['status'] == 'failed'
        assert len(calls) == 2
    interrupted = tmp_path / str(uuid4())
    interrupted.mkdir()
    gateway.save_json(interrupted / 'job.json', dict(id=interrupted.name, status='in_progress', fingerprint='fixed'))
    with TestClient(app) as client:
        assert client.get('/v1/videos/' + interrupted.name).json()['status'] == 'failed'
    assert len(calls) == 2


@pytest.mark.skipif(os.name != 'posix', reason='Pika gateway runs in the existing Linux runtime')
def test_gateway_cancel_stops_worker_without_replay(tmp_path, monkeypatch):
    import asyncio
    import threading
    from fastapi.testclient import TestClient
    started = threading.Event()
    processes = []
    class Process:
        returncode = None
        def __init__(self):
            self.finished = asyncio.Event()
            self.stdin = SimpleNamespace(close=self.terminate)
        async def wait(self):
            await self.finished.wait()
            return self.returncode
        def terminate(self):
            self.returncode = -15
            self.finished.set()
        def kill(self): self.terminate()
    async def spawn(*args, **kwargs):
        assert args[3] == 'serve' and args[4] == '/qualified/pika/python'
        assert Path(args[2]).name == 'local_model_worker.py'
        assert len(kwargs['pass_fds']) == 1
        assert '--prompt' not in args
        assert Path(args[args.index('--prompt-file') + 1]).read_text(encoding='utf-8') == '演' * 52000
        assert kwargs['stdin'] == asyncio.subprocess.PIPE
        assert kwargs['env']['PYTHONPATH'].split(os.pathsep)[0].endswith('/runtime/src')
        assert kwargs['env']['OMP_NUM_THREADS'] == '4'
        assert kwargs['env']['HF_HUB_OFFLINE'] == '1'
        process = Process()
        processes.append(process)
        started.set()
        return process
    monkeypatch.setattr(asyncio, 'create_subprocess_exec', spawn)
    gateway = module('server')
    identity = str(uuid4())
    app = gateway.create_app(Path('never-executed'), tmp_path, worker_python=Path('/qualified/pika/python'))
    with TestClient(app) as client:
        def submit():
            return client.post('/v1/videos', data=dict(request_id=identity, model='pika8-frozen-audio', prompt='演' * 52000, num_frames=124),
                files=dict(input_references=('source.mp4', b'video'), frozen_audio=('approved.wav', b'audio')))
        assert submit().status_code == 200
        assert started.wait(2)
        assert client.delete('/v1/videos/' + identity).json()['status'] == 'cancelled'
        assert processes[0].returncode == -15
        assert submit().json()['status'] == 'cancelled'
        assert len(processes) == 1


def gateway_submission(client, identity, prompt='acting'):
    return client.post('/v1/videos', data=dict(request_id=identity, model='pika8-frozen-audio',
        prompt=prompt, num_frames=124), files=dict(input_references=('source.mp4', b'video'),
        frozen_audio=('approved.wav', b'audio')))


@pytest.mark.skipif(os.name != 'posix', reason='Pika gateway uses POSIX process ownership')
@pytest.mark.parametrize('boundary', ['receipt', 'source'])
def test_interrupted_gateway_admission_restarts_without_generation(tmp_path, monkeypatch, boundary):
    from fastapi.testclient import TestClient
    gateway = module('server')
    identity, calls = str(uuid4()), []
    app = gateway.create_app(Path('unused'), tmp_path, execute=lambda *args: calls.append(args))
    with TestClient(app, raise_server_exceptions=False) as client:
        with monkeypatch.context() as failure:
            if boundary == 'receipt':
                failure.setattr(gateway, 'save_json', lambda *args: (_ for _ in ()).throw(OSError('Interrupted admission')))
            else:
                original = Path.write_bytes
                def write(path, data):
                    if path.name == 'source.mp4':
                        raise OSError('Interrupted input write')
                    return original(path, data)
                failure.setattr(Path, 'write_bytes', write)
            assert gateway_submission(client, identity).status_code == 500
        assert (tmp_path / identity).is_dir()
    with TestClient(app) as client:
        assert client.get('/v1/videos/' + identity).json()['status'] == 'failed'
        replay = gateway_submission(client, identity)
        assert replay.status_code == (409 if boundary == 'receipt' else 200)
        if boundary == 'source':
            assert replay.json()['status'] == 'failed'
        assert gateway_submission(client, identity, 'different inputs').status_code == 409
    assert calls == []


@pytest.mark.skipif(os.name != 'posix', reason='Pika gateway uses POSIX process ownership')
def test_gateway_accepts_maximum_shared_video_and_performance_prompt(tmp_path):
    from fastapi.testclient import TestClient
    from opendirector.domain.creation.audio_performance import AudioPerformance, performance_prompt
    from opendirector.domain.rule_facts import VIDEO_PROMPT_MAX_LENGTH
    gateway = module('server')
    prompt = performance_prompt(AudioPerformance(speaker='s' * 500, listeners='l' * 2000,
        directions='d' * 4000), 'p' * VIDEO_PROMPT_MAX_LENGTH)
    assert 12000 < len(prompt) <= 60000
    def execute(directory, text, seed):
        assert text == prompt
        (directory / 'result.mp4').write_bytes(b'fixture')
    with TestClient(gateway.create_app(Path('unused'), tmp_path, execute=execute)) as client:
        assert gateway_submission(client, str(uuid4()), prompt).status_code == 200
        assert gateway_submission(client, str(uuid4()), 'p' * 60001).status_code == 422


@pytest.mark.skipif(os.name != 'posix', reason='Pika gateway uses POSIX process ownership')
def test_abrupt_gateway_death_retains_lease_until_live_worker_stops(tmp_path):
    import fcntl
    import signal
    import socket
    import sys
    import time
    from fastapi.testclient import TestClient
    gateway = module('server')
    installation = tmp_path / 'installation'
    (installation / 'runtime/src').mkdir(parents=True)
    entry = installation / 'road-a68-turbo.py'
    entry.write_text('')
    pidfile = tmp_path / 'worker.pid'
    worker = tmp_path / 'fixture-worker'
    worker.write_text(f'#!{sys.executable}\nimport os, signal, time\nfrom pathlib import Path\n'
        f'signal.signal(signal.SIGTERM, signal.SIG_IGN)\nPath({str(pidfile)!r}).write_text(str(os.getpid()))\n'
        'while True: time.sleep(.1)\n')
    worker.chmod(0o700)
    with socket.socket() as port_socket:
        port_socket.bind(('127.0.0.1', 0))
        port = port_socket.getsockname()[1]
    jobs, identity, calls = tmp_path / 'jobs', str(uuid4()), []
    with (tmp_path / 'gateway.log').open('wb') as log:
        process = subprocess.Popen([sys.executable, '-u', gateway.__file__, '--entry', str(entry),
            '--jobs', str(jobs), '--worker-python', str(worker), '--port', str(port)], stdout=log, stderr=log)
        child = None
        try:
            with httpx.Client(base_url=f'http://127.0.0.1:{port}', trust_env=False, timeout=1) as client:
                deadline = time.monotonic() + 15
                while True:
                    try:
                        if client.get('/v1/models').status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    assert process.poll() is None and time.monotonic() < deadline
                    time.sleep(.05)
                assert gateway_submission(client, identity).status_code == 200
            while not pidfile.exists():
                assert time.monotonic() < deadline
                time.sleep(.05)
            child = int(pidfile.read_text())
            process.kill()
            process.wait(timeout=5)
            with pytest.raises(RuntimeError, match='already owns'):
                with TestClient(gateway.create_app(entry, jobs, execute=lambda *args: calls.append(args))):
                    pass
            deadline = time.monotonic() + 15
            while True:
                with (jobs / '.gateway.lock').open('a') as lease:
                    try:
                        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        assert time.monotonic() < deadline
                time.sleep(.05)
            with pytest.raises(ProcessLookupError):
                os.kill(child, 0)
            child = None
            with TestClient(gateway.create_app(entry, jobs, execute=lambda *args: calls.append(args))) as client:
                assert gateway_submission(client, identity).json()['status'] == 'failed'
                assert client.get('/v1/videos/' + identity).json()['status'] == 'failed'
            assert calls == []
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            if child is not None:
                try:
                    os.kill(child, signal.SIGKILL)
                except ProcessLookupError:
                    pass


def test_performance_form_and_receipt_use_resolved_task_values(monkeypatch):
    from opendirector.integrations import vllm_omni
    monkeypatch.setattr(vllm_omni, 'references', lambda *args: [(b'fixture', {'type': 'fixture'})])
    parameters = dict(audio_performance=dict(sourceAssetId=uuid4(), dialogueAssetId=uuid4(),
        speaker='foreground', directions='delighted'), size='640x360', resolution='360P',
        num_inference_steps=6, num_frames=124, fps=24, duration=124 / 24, seed=12, generate_audio=True)
    task = dict(id=str(uuid4()), projectId=str(uuid4()), parameters=parameters, prompt='test')
    config = dict(modelId='fixture', protocol='vllm_omni')
    fields, _ = vllm_omni.VllmOmniGeneration(None).form(config, task, {})
    execution = CreationGeneration._execution('video', parameters, config)
    assert fields['size'] == execution['size'] == parameters['size']
    assert int(fields['num_inference_steps']) == execution['numInferenceSteps'] == parameters['num_inference_steps']
    assert execution['resolution'] == parameters['resolution']
