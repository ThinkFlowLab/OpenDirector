import asyncio
import hashlib
import json
import sys
import threading
import time
import types
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest

from opendirector import installation, local_download_sources, local_hardware
from opendirector.application.providers.local_engines import CANCEL_TIMEOUT, H3LiteEngine, LocalAction, LocalEngines, MossEngine, QwenImageEngine
from opendirector.domain.projects import ProjectError
from opendirector.domain.providers.local_catalog import model_library
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.local_comfyui import catalog
from opendirector.local_comfyui.models import h3_lite, moss, qwen_image
from opendirector.local_comfyui.errors import ComfyUICancelled, ComfyUIError
from opendirector.local_comfyui.models.h3_lite import H3LiteManager
from opendirector.local_comfyui.image_runtime import MossManager, QwenImageManager
from opendirector.local_comfyui.models.moss import MossInstaller
from opendirector.local_comfyui.supervisor import Running


pytestmark = pytest.mark.cpu


def gpu(mb, uuid='GPU-A', driver='580.0'):
    return local_hardware.NvidiaGpu(uuid=uuid, name='NVIDIA', driver=driver, vram_mb=mb)


@pytest.fixture(autouse=True)
def mock_gpu(monkeypatch, tmp_path, isolate_host_runtime_env):
    isolate_host_runtime_env(tmp_path, models_root=tmp_path, hub_cache=False)
    monkeypatch.delenv('HF_ENDPOINT', raising=False)
    (tmp_path / 'download-sources.toml').write_text('[policy]\nmode="official-only"', encoding='utf-8')
    monkeypatch.delenv('CUDA_VISIBLE_DEVICES', raising=False)
    monkeypatch.setattr(local_hardware, 'nvidia_gpus', lambda: (gpu(24576),))


def engine_for(tmp_path):
    host = SimpleNamespace(device={'platform': 'Windows', 'arch': 'AMD64'},
                           configs=ModelConfigs(tmp_path), busy=lambda _: False)
    engine = MossEngine(MossManager(tmp_path / 'moss'), host)
    assert tmp_path.resolve() in engine.manager.layout.models.resolve().parents
    return engine


@pytest.mark.parametrize('active', ['image', 'video'])
def test_only_active_comfy_runtime_is_busy(tmp_path, active):
    configs = SimpleNamespace(list=lambda: [
        {'id': kind, 'kind': kind, 'protocol': 'comfyui'} for kind in ('video', 'image')
    ])
    host = SimpleNamespace(device={}, configs=configs, busy=lambda key: key == active)
    video = H3LiteEngine(H3LiteManager(), host)
    image = MossEngine(MossManager(tmp_path / 'moss'), host)
    busy, idle = (image, video) if active == 'image' else (video, image)
    idle.check_idle()
    with pytest.raises(ProjectError) as blocked:
        busy.check_idle()
    assert blocked.value.code == 'local_model_busy'


def test_windows_nvidia_gate_precedes_install(tmp_path, monkeypatch):
    engine = engine_for(tmp_path)
    for system, arch in [('Linux', 'x86_64'), ('Darwin', 'arm64'), ('Windows', 'x86')]:
        engine.device.update(platform=system, arch=arch)
        assert engine.recipes() == []
    for arch in ('AMD64', 'ARM64'):
        engine.device.update(platform='Windows', arch=arch)
        recipe, = engine.recipes()
        assert recipe.acceleration == 'available'
        assert recipe.platform_supported is True
    monkeypatch.setattr(MossInstaller, 'platform_ok', False)
    with pytest.raises(ProjectError) as stale:
        engine.manager.client()
    assert stale.value.code == 'local_moss_cuda'
    monkeypatch.setattr(MossInstaller, 'platform_ok', True)
    monkeypatch.setattr(local_hardware, 'nvidia_gpus', lambda: ())
    with pytest.raises(ProjectError) as rejected:
        asyncio.run(engine.execute(recipe, LocalAction(action='deploy')))
    assert rejected.value.code == 'local_moss_cuda'
    assert not engine.manager.root.exists()


@pytest.mark.parametrize(('mb', 'profile'), [
    (6144, 'int8-lowvram'), (8192, 'int8-lowvram'), (10236, 'int8'),
    (12288, 'int8'), (16376, 'bf16'), (24576, 'bf16'),
])
def test_moss_recipe_probes_once_and_accounts_for_variant(tmp_path, monkeypatch, mb, profile):
    probes = []
    monkeypatch.setattr(local_hardware, 'nvidia_gpus', lambda: probes.append(1) or (gpu(mb),))
    engine = engine_for(tmp_path)
    for _ in range(3):
        recipe = model_library(engine.recipes())[0]['recipes'][0]
        assert recipe['memoryProfile'] == profile
        assert recipe['downloadBytes'] == (18_352_401_916 if profile == 'bf16' else 13_601_445_066)
        assert recipe['adapterBytes'] == moss.LORA.size
    assert len(probes) == 1


def test_moss_device_visibility_and_driver_filter(tmp_path, monkeypatch):
    installer = MossInstaller(tmp_path)
    monkeypatch.setattr(MossInstaller, 'platform_ok', True)
    monkeypatch.setattr(local_hardware, 'nvidia_gpus', lambda: (
        gpu(6144), gpu(24576, 'GPU-B', '570.2'), gpu(12288, 'GPU-C'),
    ))
    assert installer.check_device().uuid == 'GPU-C'
    monkeypatch.setenv('CUDA_VISIBLE_DEVICES', 'GPU-A')
    assert installer.check_device().uuid == 'GPU-A'
    monkeypatch.setenv('CUDA_VISIBLE_DEVICES', '-1')
    with pytest.raises(ProjectError):
        installer.check_device()


@pytest.mark.parametrize(('mb', 'profile', 'mirror_available'), [
    (6144, 'int8-lowvram', False), (12288, 'int8', True), (24576, 'bf16', True),
])
def test_moss_lifecycle_with_range_download_and_persisted_modes(tmp_path, monkeypatch, mb, profile, mirror_available):
    (tmp_path / 'download-sources.toml').unlink()
    monkeypatch.delenv('HF_HUB_OFFLINE', raising=False)

    async def probe(client, url, size, timeout):
        if url.startswith('https://hf-mirror.com/'):
            return 500 if mirror_available else None
        if url.startswith('https://modelscope.cn/'):
            return 100 if mirror_available else 300
        if url.startswith('https://huggingface.co/'):
            return 200
        return None

    monkeypatch.setattr(local_download_sources, 'artifact_probe', probe)
    engine = engine_for(tmp_path)
    engines = LocalEngines(engine)
    manager = engine.manager
    installer = manager.installer
    supervisor = manager.supervisor
    content = b'weight'
    digest = hashlib.sha256(content).hexdigest()
    files = tuple(catalog.Artifact(item.path, len(content), digest) for item in moss.ARTIFACTS)
    monkeypatch.setattr(moss, 'LORA', files[-1])
    monkeypatch.setattr(moss, 'ARTIFACTS', files)
    monkeypatch.setattr(moss, 'INT8', catalog.Artifact(moss.INT8.path, len(content), digest))
    files = moss.MemoryProfile(profile).artifacts
    monkeypatch.setattr(MossInstaller, 'platform_ok', True)
    monkeypatch.setattr(local_hardware, 'nvidia_gpus', lambda: (gpu(4096), gpu(mb, 'GPU-B')))
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: 100 * 1024 ** 3)

    def source():
        installer.layout.source.mkdir(parents=True, exist_ok=True)
        (installer.layout.source / 'main.py').touch()
        (installer.layout.source / 'comfyui_version.py').write_text(f'__version__ = "{catalog.COMFYUI_VERSION}"')
        return catalog.COMFYUI_VERSION

    monkeypatch.setattr(installer, 'ensure_source', source)
    monkeypatch.setattr(installer, 'ensure_env', lambda: None)
    monkeypatch.setattr(installer, 'env_ready', lambda: True)
    monkeypatch.setattr(installer, '_run', lambda _: None)
    process = []

    def launch(*, cuda_uuid, vram_args, timeout):
        assert timeout == 240
        assert cuda_uuid == 'GPU-B'
        assert vram_args == (('--disable-dynamic-vram', '--lowvram', '--disable-smart-memory')
                             if profile == 'int8-lowvram' else ())
        process.append(Running(11, 18288, 0))
        return process[0]

    monkeypatch.setattr(supervisor, 'running', lambda: next(iter(process), None))
    monkeypatch.setattr(supervisor, 'start', launch)
    monkeypatch.setattr(supervisor, 'stop', lambda: bool(process and process.pop()))
    monkeypatch.setattr(supervisor, 'require_stopped', lambda: None)
    requests = []
    chosen_host = 'hf-mirror.com' if mirror_available else 'modelscope.cn'

    def fetch(request):
        assert request.url.host == chosen_host
        if request.headers['range'] == 'bytes=0-0':
            return httpx.Response(206, headers={'content-range': 'bytes 0-0/6'}, content=content[:1])
        progress = engine.progress()
        assert progress['phase'] == 'downloading_weights'
        if any(request.url.path.endswith(path.rsplit('/', 1)[-1])
               for path in moss.source_paths(moss.LORA).values()):
            assert (progress['completedBytes'], progress['totalBytes']) == (0, 6)
        else:
            assert progress['totalBytes'] == 6 * (len(files) - 1)
            assert progress['completedBytes'] == 6 * len(requests)
        requests.append(request.url.path)
        assert request.headers['range'] == 'bytes=0-5'
        return httpx.Response(206, content=content)

    def command(action, **kwargs):
        return asyncio.run(engines.execute(moss.RECIPE_ID, LocalAction(
            action=action, deployment_id=None if action == 'deploy' else moss.RECIPE_ID, **kwargs
        )))['deployment']

    with httpx.Client(transport=httpx.MockTransport(fetch)) as client:
        installer._client = client
        command('deploy', accelerated=False)
        engine.worker.join(5)
        assert not engine.installing
        record = asyncio.run(engines.deployment(moss.RECIPE_ID))
        assert record['state'] == 'ready'
        logs = asyncio.run(engines.logs(moss.RECIPE_ID, '', (), ''))
        assert [part['phase'] for part in logs['parts']] == ['environment', 'download', 'start', 'service']
        assert any(files[0].path in text for _, text in logs['parts'][1]['rows'])
        assert engine.cached_weight().inUse
        with pytest.raises(ProjectError) as busy:
            asyncio.run(engine.remove_cached_weight())
        assert busy.value.code == 'local_weights_busy'
        assert record['accelerated'] is False
        assert len(requests) == len(files) - 1
        config, = engine.connections()
        extra = [] if profile == 'bf16' else [profile]
        assert config['localCapabilities'] == ['t2i', *extra]
        assert any(path.endswith(files[0].path) for path in requests)
        assert manager.memory_profile == profile
        with monkeypatch.context() as patch:
            patch.setattr(local_hardware, 'nvidia_gpus', lambda: ())
            assert MossManager(manager.root).memory_profile == profile
        assert engines.job_metadata(config) == {'localEngine': 'comfyui', 'localRecipeId': moss.RECIPE_ID}
        with pytest.raises(ProjectError) as busy:
            command('start', accelerated=True)
        assert busy.value.code == 'local_model_busy'
        assert asyncio.run(engines.deployment(moss.RECIPE_ID))['state'] == 'ready'
        assert command('stop')['state'] == 'stopped'
        assert not MossManager(manager.root).accelerated
        assert command('start', accelerated=True)['state'] == 'ready'
        assert 'moss_sft_4step_rank_64_lora' in requests[-1]
        assert MossManager(manager.root).accelerated
        updated, = engine.connections()
        assert updated['id'] == config['id']
        assert updated['localCapabilities'] == ['t2i', 'accelerated', *extra]
        assert command('remove') is None
        assert not engine.connections()
        assert all((manager.layout.models / item.path).exists() for item in files)
        monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: 1024 ** 3)
        command('deploy')
        engine.worker.join(5)
        assert asyncio.run(engines.deployment(moss.RECIPE_ID))['state'] == 'ready'
        assert len(requests) == len(files)
        assert command('remove') is None
        assert not engine.cached_weight().inUse
        asyncio.run(engine.remove_cached_weight())
        assert engine.cached_weight() is None
        assert not any((manager.layout.models / item.path).exists() for item in files)


@pytest.mark.parametrize(('step', 'state'), [('source', 'preparing'), ('weights', 'downloading'), ('installed', 'starting')])
def test_moss_deployment_progress(tmp_path, step, state):
    engine = engine_for(tmp_path)
    engine.worker = SimpleNamespace(is_alive=lambda: True)
    engine.progress = lambda: {'step': step, 'downloaded': 12, 'total': 24}
    record = asyncio.run(engine.deployment(moss.RECIPE_ID))
    assert record['state'] == state
    if step == 'weights':
        assert record['progress']['completedBytes'] == 12
        assert record['progress']['totalBytes'] == 24


def test_portable_transfer_reports_current_file_and_resets_on_retry(tmp_path, monkeypatch):
    from opendirector.local_comfyui import installer as module

    engine = engine_for(tmp_path)
    engine.worker = SimpleNamespace(is_alive=lambda: True)
    installer = engine.manager.installer
    portable = catalog.portable_artifact(local_hardware.host().arch)
    attempts = []

    def transfer(client, url, target, *, size, sha256, progress, cancel=None):
        progress(0, size)
        progress(100, size)
        current = asyncio.run(engine.deployment(moss.RECIPE_ID))['progress']
        assert current['artifact'] == portable.filename
        assert current['completedBytes'] == 100 and current['totalBytes'] == size
        assert current['phase'] == 'downloading_package' and 'secret' not in str(current)
        attempts.append(current['sourceHost'])
        if len(attempts) == 1:
            raise ComfyUIError('local_h3_download', path=target.name)

    monkeypatch.setattr(module.modelscope, 'download', transfer)
    with pytest.raises(ComfyUIError):
        installer._package(None, 'https://secret@mirror.test/', portable, tmp_path)
    assert installer.transfer is None
    installer._package(None, 'https://official.test/', portable, tmp_path)
    assert attempts == ['mirror.test', 'official.test']
    assert installer.transfer is None


def test_moss_space_error_identifies_weight_volume_and_missing_bytes(tmp_path, monkeypatch):
    engine = engine_for(tmp_path)
    installer = engine.manager.installer
    models = installer.layout.models
    monkeypatch.setattr(MossInstaller, 'platform_ok', True)
    monkeypatch.setattr(local_hardware, 'existing_parent', lambda path: SimpleNamespace(
        stat=lambda: SimpleNamespace(st_dev=2 if path == models else 1)))
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda path: 100 if path == models else 50 << 30)
    cached = catalog.Artifact('cached', 4, hashlib.sha256(b'data').hexdigest())
    monkeypatch.setattr(installer, 'model_files', lambda *args: [cached, moss.VAE])
    models.mkdir(parents=True)
    (models / cached.path).write_bytes(b'data')
    plan = installer.space_plan([cached, moss.VAE])
    runtime_download = sum(item.size for item in catalog.runtime_artifacts(local_hardware.host().arch))
    assert plan['runtime']['state'] == 'missing'
    assert plan['runtime']['remainingDownloadBytes'] == runtime_download
    runtime_volume, weight_volume = plan['volumes']
    assert runtime_volume['newDownloadBytes'] == runtime_download
    assert runtime_volume['installPeakBytes'] == catalog.EXTRA_BYTES
    assert runtime_volume['deficitBytes'] == 0
    assert weight_volume['newDownloadBytes'] == moss.VAE.size
    assert weight_volume['cachedBytes'] == cached.size
    assert weight_volume['installPeakBytes'] == moss.VAE.size
    assert weight_volume['deficitBytes'] == moss.VAE.size - 100
    assert plan['totals']['newDownloadBytes'] == moss.VAE.size + runtime_download
    assert plan['totals']['longTermBytes'] == cached.size + moss.VAE.size + catalog.EXTRA_BYTES
    assert plan['ok'] is False
    with pytest.raises(ComfyUIError) as raised:
        installer.install(accept_license=True)
    assert raised.value.code == 'local_h3_space'
    assert raised.value.params['volume'] == models.resolve().anchor
    assert raised.value.params['freeBytes'] == 100
    assert raised.value.params['requiredBytes'] == moss.VAE.size


def test_moss_space_plan_deducts_partial_runtime_cache(tmp_path, monkeypatch):
    import json

    from opendirector.local_comfyui import modelscope

    monkeypatch.setattr(modelscope, 'CHUNK_BYTES', 1024 * 1024)
    installer = MossInstaller(tmp_path)
    item = catalog.Artifact('weight', 4, hashlib.sha256(b'data').hexdigest())
    monkeypatch.setattr(installer, 'model_files', lambda *args: [item])
    runtime_dir = installer.layout.runtime
    portable = catalog.portable_artifact(local_hardware.host().arch)
    part = runtime_dir / (portable.filename + '.part')
    runtime_dir.mkdir(parents=True)
    with part.open('wb') as handle:
        handle.truncate(portable.size)
    part.with_name(part.name + '.json').write_text(json.dumps({
        'size': portable.size, 'sha256': portable.sha256,
        'done': [[0, 0, modelscope.CHUNK_BYTES - 1]]}), encoding='utf-8')
    free = 40 << 30
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: free)
    expected_required = 4 + catalog.EXTRA_BYTES - modelscope.CHUNK_BYTES
    remaining_runtime = sum(artifact.size for artifact in catalog.runtime_artifacts(local_hardware.host().arch)) - modelscope.CHUNK_BYTES
    plan = installer.space_plan([item])
    assert plan['runtime']['state'] == 'partial'
    assert plan['runtime']['cachedBytes'] == modelscope.CHUNK_BYTES
    assert plan['runtime']['remainingDownloadBytes'] == remaining_runtime
    assert plan['runtime']['reserveBytes'] == catalog.EXTRA_BYTES - modelscope.CHUNK_BYTES
    assert plan['runtime']['longTermBytes'] == catalog.EXTRA_BYTES
    assert plan['volumes'][0]['installPeakBytes'] == expected_required
    assert plan['volumes'][0]['newDownloadBytes'] == 4 + remaining_runtime
    assert plan['volumes'][0]['deficitBytes'] == 0
    assert plan['totals']['longTermBytes'] == 4 + catalog.EXTRA_BYTES
    assert plan['ok'] is True
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: expected_required - 1)
    plan = installer.space_plan([item])
    assert plan['volumes'][0]['deficitBytes'] == 1
    assert plan['ok'] is False


def test_moss_install_does_not_deduct_stale_runtime_tree(tmp_path, monkeypatch):
    installer = MossInstaller(tmp_path)
    old_tree = installer.layout.portable
    old_tree.mkdir(parents=True)
    with (old_tree / 'old.bin').open('wb') as handle:
        handle.truncate(6 << 30)
    monkeypatch.setattr(MossInstaller, 'platform_ok', True)
    monkeypatch.setattr(local_hardware, 'existing_parent', lambda path: SimpleNamespace(
        stat=lambda: SimpleNamespace(st_dev=1)))
    free = 7 << 30
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: free)
    item = catalog.Artifact('weight', 4, hashlib.sha256(b'data').hexdigest())
    monkeypatch.setattr(installer, 'model_files', lambda *args, **kwargs: [item])
    monkeypatch.setattr(installer, 'ensure_source',
                        lambda: (_ for _ in ()).throw(AssertionError('source should not start')))
    plan = installer.space_plan([item])
    assert plan['runtime']['state'] == 'missing'
    assert plan['runtime']['cachedBytes'] == 0
    assert plan['runtime']['reserveBytes'] == catalog.EXTRA_BYTES
    assert plan['volumes'][0]['installPeakBytes'] == catalog.EXTRA_BYTES + item.size
    assert plan['volumes'][0]['deficitBytes'] == catalog.EXTRA_BYTES + item.size - free
    assert plan['totals']['newDownloadBytes'] == (
        item.size + sum(artifact.size for artifact in catalog.runtime_artifacts(local_hardware.host().arch)))
    with pytest.raises(ComfyUIError) as error:
        installer.install(accept_license=True)
    assert error.value.code == 'local_h3_space'
    assert error.value.params['requiredBytes'] == catalog.EXTRA_BYTES + item.size


def test_moss_shared_volume_counts_corrupt_cache_before_setup(tmp_path, monkeypatch):
    installer = MossInstaller(tmp_path)
    item = catalog.Artifact('weight', 4, hashlib.sha256(b'data').hexdigest())
    models = installer.layout.models
    models.mkdir(parents=True)
    (models / item.path).write_bytes(b'xxxx')
    monkeypatch.setattr(MossInstaller, 'platform_ok', True)
    monkeypatch.setattr(installer, 'model_files', lambda *args: [item])
    free = (12 << 30) + 4
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: free)
    plan = installer.space_plan([item])
    assert plan['volumes'][0]['installPeakBytes'] == free
    assert plan['volumes'][0]['deficitBytes'] == 0
    assert plan['volumes'][0]['cachedBytes'] == 0
    free -= 1
    assert installer.space_plan([item])['volumes'][0]['deficitBytes'] == 1
    with pytest.raises(ComfyUIError) as error:
        installer.install(accept_license=True)
    assert error.value.code == 'local_h3_space'
    assert not installer.layout.source.exists()
    assert (models / item.path).read_bytes() == b'xxxx'
    (models / item.path).write_bytes(b'data')
    monkeypatch.setattr(installer, 'runtime_ready', lambda: True)
    ready = installer.space_plan([item])
    assert ready['volumes'][0]['installPeakBytes'] == 0
    assert ready['totals']['newDownloadBytes'] == 0
    assert item.path in ready['verifiedArtifacts']


def test_moss_install_failure_keeps_child_output(tmp_path, monkeypatch):
    engine = engine_for(tmp_path)
    installer = engine.manager.installer

    def fail(**kwargs):
        installer._run([sys.executable, '-c', 'import sys; sys.exit("ERROR: missing wheel")'])

    monkeypatch.setattr(installer, 'install', fail)
    engine.install(False)
    logs = asyncio.run(LocalEngines(engine).logs(moss.RECIPE_ID, '', (), ''))
    assert logs['options'][0]['error'] == 'local_model_runtime'
    assert logs['parts'][0]['rows'] == [
        ['error', 'ERROR: missing wheel'], ['error', 'ERROR [local_h3_python]']]


def test_cancel_comfy_download_resumes_only_completed_ranges(tmp_path):
    from opendirector.local_comfyui import modelscope

    chunk = 512 * 1024
    data = b'a' * chunk + b'b' * chunk + b'c'
    digest = hashlib.sha256(data).hexdigest()
    target = tmp_path / 'model.bin'
    cancel = threading.Event()
    requested = []

    class Interrupted(httpx.SyncByteStream):
        def __iter__(self):
            yield data[chunk:chunk + chunk // 2]
            cancel.set()
            yield data[chunk + chunk // 2:2 * chunk]

    def serve(request):
        requested.append(request.headers['Range'])
        start, end = map(int, requested[-1].removeprefix('bytes=').split('-'))
        if start == chunk and not cancel.is_set():
            return httpx.Response(206, stream=Interrupted())
        return httpx.Response(206, content=data[start:end + 1])

    options = dict(size=len(data), sha256=digest, chunk_bytes=chunk, workers=1)
    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        url = 'https://huggingface.co/model.bin'
        with pytest.raises(ComfyUIError) as failed:
            modelscope.download(client, url, target, **options, cancel=cancel)
        assert failed.value.code == 'local_h3_download'
        assert not target.exists()
        assert requested == [f'bytes=0-{chunk - 1}', f'bytes={chunk}-{2 * chunk - 1}']
        requested.clear()
        assert modelscope.download(client, url, target, **options) == 'downloaded'
    assert requested == [f'bytes={chunk}-{2 * chunk - 1}', f'bytes={2 * chunk}-{2 * chunk}']
    assert target.read_bytes() == data
    assert not list(tmp_path.glob('*.part*'))


def test_cancel_comfy_weight_request_stops_retry_and_fallback(tmp_path, monkeypatch):
    item = catalog.Artifact('weights.bin', 4, hashlib.sha256(b'data').hexdigest())
    monkeypatch.setattr(moss, 'LORA', item)
    requests = []

    async def probe(client, url, size, timeout):
        return 1

    def serve(request):
        requests.append(request.url.host)
        if request.headers['Range'] == 'bytes=0-0':
            return httpx.Response(206, headers={'content-range': 'bytes 0-0/4'}, content=b'd')
        installer.cancel.set()
        raise httpx.ReadTimeout('interrupted', request=request)

    monkeypatch.setattr(local_download_sources, 'artifact_probe', probe)
    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        installer = MossInstaller(tmp_path, client=client)
        with pytest.raises(ComfyUIError) as failed:
            installer.ensure_models(capabilities=['accelerated'])
    assert failed.value.code == 'local_h3_download'
    assert requests == ['modelscope.cn', 'modelscope.cn']
    assert not (tmp_path / 'source-health.json').exists()
    assert not (installer.layout.models / item.path).exists()


@pytest.mark.parametrize('stall', ['handshake', 'probe', 'body'])
def test_shutdown_interrupts_stalled_comfy_download(tmp_path, monkeypatch, stall):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from opendirector.local_comfyui import modelscope

    manager = MossManager(tmp_path)
    monkeypatch.setattr(manager.supervisor, 'running', lambda: None)
    waiting, release = threading.Event(), threading.Event()

    def progress(done, total):
        if done == 1:
            waiting.set()

    class Handler(BaseHTTPRequestHandler):
        def handle(self):
            if stall != 'handshake':
                return super().handle()
            if self.connection.recv(1) == b'\x16':
                waiting.set()
                release.wait(10)

        def do_GET(self):
            probe = self.headers['Range'] == 'bytes=0-0'
            if not probe or stall == 'body':
                self.send_response(206)
                self.send_header('Content-Range', 'bytes 0-0/4' if probe else 'bytes 0-3/4')
                self.send_header('Content-Length', '1' if probe else '4')
                self.end_headers()
                self.wfile.write(b'd')
                if probe:
                    return
            else:
                waiting.set()
            release.wait(10)

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server, ThreadPoolExecutor() as pool:
        serving = pool.submit(server.serve_forever)
        client, _ = manager.installer._client_or_new()
        try:
            with client:
                scheme = 'https' if stall == 'handshake' else 'http'
                url = f'{scheme}://127.0.0.1:{server.server_port}/model'
                transfer = pool.submit(modelscope.download, client, url,
                                       tmp_path / 'model', size=4, sha256=hashlib.sha256(b'data').hexdigest(),
                                       cancel=manager.installer.cancel, progress=progress)
                assert waiting.wait(5)
                manager.shutdown()
                with pytest.raises(ComfyUIError) as interrupted:
                    transfer.result(timeout=3)
                assert interrupted.value.code == 'local_h3_download'
        finally:
            release.set()
            server.shutdown()
            serving.result(timeout=3)
    assert not (tmp_path / 'model').exists()
    if stall == 'body':
        (tmp_path / 'model.part').rename(tmp_path / 'released.part')


@pytest.mark.parametrize('cancel', [True, False])
def test_cancel_comfy_environment_reaps_silent_child(tmp_path, monkeypatch, cancel):
    import subprocess
    import time
    from opendirector.infrastructure.process import pid_alive

    installer = MossInstaller(tmp_path)
    installer.layout.portable.mkdir(parents=True)
    marker = installer.layout.portable / 'ready'
    stage = tmp_path / 'stage'
    finish = tmp_path / 'finish'
    release = tmp_path / 'release'
    started = threading.Event()
    pids = []

    def record(line):
        pids.extend(map(int, line.split()))
        started.set()

    parent = """
import os, subprocess, sys, time
subprocess.Popen(sys.argv[2:])
while not os.path.exists(sys.argv[1]):
    time.sleep(.02)
"""
    grandchild = """
import os, sys, time
with open(sys.argv[1], 'wb'):
    print(os.getppid(), os.getpid(), flush=True)
    while not os.path.exists(sys.argv[2]):
        time.sleep(.02)
"""
    installer.on_output = record
    run = installer._run
    monkeypatch.setattr(installer, '_run', lambda args: run(
        [sys.executable, '-c', parent, finish, sys.executable, '-c', grandchild, stage, release]))
    sentinel = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
    with ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(installer.ensure_env)
        try:
            assert started.wait(5)
            assert len(pids) == 2 and all(map(pid_alive, pids))
            if cancel:
                installer.cancel.set()
                with pytest.raises(ComfyUIError) as failed:
                    job.result(timeout=3)
                assert failed.value.code == 'local_h3_python'
                assert not marker.exists()
            else:
                finish.touch()
                job.result(timeout=3)
                assert marker.exists()
            deadline = time.monotonic() + 1
            while any(map(pid_alive, pids)) and time.monotonic() < deadline:
                time.sleep(.02)
            assert not any(map(pid_alive, pids))
            stage.rename(tmp_path / 'released').unlink()
            retry = MossInstaller(tmp_path)
            probe = retry._run
            monkeypatch.setattr(retry, '_run', lambda args: probe([sys.executable, '-c', 'pass']))
            retry.ensure_env()
            assert marker.exists()
            assert sentinel.poll() is None
        finally:
            finish.touch()
            release.touch()
            sentinel.kill()
            sentinel.wait(timeout=3)


def test_cancel_comfy_install_while_another_recipe_holds_the_lock(tmp_path, monkeypatch):
    from filelock import FileLock
    from opendirector.local_comfyui.installer import runtime_lock_path

    installer = MossInstaller(tmp_path)
    waiting = threading.Event()
    acquire = FileLock.acquire

    def wait_for_lock(lock, *args, **kwargs):
        waiting.set()
        return acquire(lock, *args, **kwargs)

    monkeypatch.setattr(installer, 'ensure_source', lambda: pytest.fail('started installation after cancellation'))
    with ThreadPoolExecutor(max_workers=1) as pool, FileLock(str(runtime_lock_path(installer.layout))):
        monkeypatch.setattr(FileLock, 'acquire', wait_for_lock)
        job = pool.submit(installer.ensure_runtime, lock_timeout=-1)
        assert waiting.wait(5)
        installer.cancel.set()
        with pytest.raises(ComfyUIError):
            job.result(timeout=3)
    assert not installer.layout.portable.exists()


def test_moss_corrupt_cached_weight_requires_replacement_space(tmp_path, monkeypatch):
    installer = MossInstaller(tmp_path)
    item = catalog.Artifact('cached', 4, hashlib.sha256(b'data').hexdigest())
    monkeypatch.setattr(moss, 'LORA', item)
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: 3)
    installer.layout.models.mkdir(parents=True)
    destination = installer.layout.models / item.path
    destination.write_bytes(b'xxxx')
    with pytest.raises(ComfyUIError) as error:
        installer.ensure_models(capabilities=['accelerated'])
    assert error.value.code == 'local_h3_space'
    assert error.value.params['requiredBytes'] == 4
    assert destination.read_bytes() == b'xxxx'


def test_moss_bad_hash_does_not_publish_weights(tmp_path, monkeypatch):
    installer = MossInstaller(tmp_path)
    bad = catalog.Artifact(moss.LORA.path, 3, '0' * 64)
    monkeypatch.setattr(moss, 'LORA', bad)

    async def probe(client, url, size, timeout):
        return 0.01

    def serve(request):
        if request.headers['range'] == 'bytes=0-0':
            return httpx.Response(206, headers={'content-range': 'bytes 0-0/3'}, content=b'0')
        return httpx.Response(206, content=b'bad')

    monkeypatch.setattr(local_download_sources, 'artifact_probe', probe)
    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        installer._client = client
        with pytest.raises(ComfyUIError) as error:
            installer.ensure_models(capabilities=['accelerated'])
    assert error.value.code == 'local_h3_integrity'
    assert not (installer.layout.models / bad.path).exists()


def _small_runtime(monkeypatch, extra_bytes=8 * 1024 * 1024):
    chunk = 1024 * 1024
    portable_payload = b'p' * (3 * chunk)
    portable = catalog.Artifact(catalog.portable_artifact(local_hardware.host().arch).filename, len(portable_payload),
                                hashlib.sha256(portable_payload).hexdigest())
    extractor = catalog.Artifact('7zr.exe', chunk, hashlib.sha256(b'e' * chunk).hexdigest())
    msvc = catalog.Artifact('msvc.whl', chunk, hashlib.sha256(b'm' * chunk).hexdigest())
    monkeypatch.setattr(catalog, 'runtime_artifacts', lambda arch=None: (portable, extractor, msvc))
    monkeypatch.setattr(catalog, 'EXTRA_BYTES', extra_bytes)
    return portable, extractor, msvc


def test_moss_space_plan_cold_install_separates_traffic_long_term_and_peak(tmp_path, monkeypatch):
    from opendirector.local_comfyui import hardware
    from opendirector.local_comfyui.hardware import installation_space

    portable, extractor, msvc = _small_runtime(monkeypatch)
    installer = MossInstaller(tmp_path)
    weight = catalog.Artifact('weight', 100, hashlib.sha256(b'w' * 100).hexdigest())
    monkeypatch.setattr(local_hardware, 'existing_parent', lambda path: SimpleNamespace(
        stat=lambda: SimpleNamespace(st_dev=1)))
    free = 100 * 1024 * 1024
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: free)
    runtime_download = portable.size + extractor.size + msvc.size
    plan = installer.space_plan([weight], capabilities=['t2i'])
    assert plan['runtime'] == {
        'ready': False, 'state': 'missing', 'cachedBytes': 0,
        'remainingDownloadBytes': runtime_download,
        'reserveBytes': catalog.EXTRA_BYTES,
        'longTermBytes': catalog.EXTRA_BYTES,
    }
    assert plan['totals']['newDownloadBytes'] == weight.size + runtime_download
    assert plan['totals']['newDownloadBytes'] != weight.size
    assert plan['totals']['newDownloadBytes'] != plan['totals']['installPeakBytes']
    assert plan['totals']['longTermBytes'] == weight.size + catalog.EXTRA_BYTES
    assert plan['totals']['installPeakBytes'] == weight.size + catalog.EXTRA_BYTES
    volume = plan['volumes'][0]
    assert volume['newDownloadBytes'] == weight.size + runtime_download
    assert volume['longTermBytes'] == weight.size + catalog.EXTRA_BYTES
    assert volume['installPeakBytes'] == weight.size + catalog.EXTRA_BYTES
    assert volume['freeBytes'] == free and volume['deficitBytes'] == 0
    assert plan['capabilities'] == ['t2i'] and plan['ok'] is True
    _path, _free, peak = installation_space(
        installer.layout.root, installer.layout.models, [weight], False, runtime_cached=0)
    assert peak == plan['totals']['installPeakBytes']


def test_moss_space_plan_full_runtime_cache_deducts_archive_download(tmp_path, monkeypatch):
    portable, extractor, msvc = _small_runtime(monkeypatch)
    installer = MossInstaller(tmp_path)
    runtime_dir = installer.layout.runtime
    runtime_dir.mkdir(parents=True)
    for item in (portable, extractor, msvc):
        target = runtime_dir / item.filename
        if item is portable:
            target.write_bytes(b'p' * portable.size)
        elif item is extractor:
            target.write_bytes(b'e' * extractor.size)
        else:
            target.write_bytes(b'm' * msvc.size)
    weight = catalog.Artifact('weight', 100, hashlib.sha256(b'w' * 100).hexdigest())
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: 100 * 1024 * 1024)
    plan = installer.space_plan([weight], capabilities=['t2i'])
    cached = portable.size + extractor.size + msvc.size
    assert plan['runtime']['state'] == 'partial'
    assert plan['runtime']['cachedBytes'] == cached
    assert plan['runtime']['remainingDownloadBytes'] == 0
    assert plan['runtime']['reserveBytes'] == catalog.EXTRA_BYTES - cached
    assert plan['runtime']['longTermBytes'] == catalog.EXTRA_BYTES
    assert plan['totals']['newDownloadBytes'] == weight.size
    assert plan['totals']['longTermBytes'] == weight.size + catalog.EXTRA_BYTES
    assert plan['totals']['installPeakBytes'] == weight.size + catalog.EXTRA_BYTES - cached
    assert plan['totals']['cachedBytes'] == cached


def test_moss_space_plan_partial_runtime_cache_counts_remaining_archives(tmp_path, monkeypatch):
    import json

    from opendirector.local_comfyui import modelscope

    portable, extractor, msvc = _small_runtime(monkeypatch)
    chunk = 1024 * 1024
    monkeypatch.setattr(modelscope, 'CHUNK_BYTES', chunk)
    installer = MossInstaller(tmp_path)
    runtime_dir = installer.layout.runtime
    part = runtime_dir / (portable.filename + '.part')
    runtime_dir.mkdir(parents=True)
    with part.open('wb') as handle:
        handle.truncate(portable.size)
    part.with_name(part.name + '.json').write_text(json.dumps({
        'size': portable.size, 'sha256': portable.sha256,
        'done': [[0, 0, chunk - 1]]}), encoding='utf-8')
    weight = catalog.Artifact('weight', 100, hashlib.sha256(b'w' * 100).hexdigest())
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: 100 * 1024 * 1024)
    plan = installer.space_plan([weight], capabilities=['t2i'])
    remaining_runtime = portable.size - chunk + extractor.size + msvc.size
    assert plan['runtime']['state'] == 'partial'
    assert plan['runtime']['cachedBytes'] == chunk
    assert plan['runtime']['remainingDownloadBytes'] == remaining_runtime
    assert plan['runtime']['reserveBytes'] == catalog.EXTRA_BYTES - chunk
    assert plan['totals']['newDownloadBytes'] == weight.size + remaining_runtime
    assert plan['totals']['installPeakBytes'] == weight.size + catalog.EXTRA_BYTES - chunk
    assert plan['totals']['longTermBytes'] == weight.size + catalog.EXTRA_BYTES


def test_moss_space_plan_runtime_ready_uses_actual_environment_occupancy(tmp_path, monkeypatch):
    installer = MossInstaller(tmp_path)
    ready_dir = installer.layout.portable
    ready_dir.mkdir(parents=True)
    (ready_dir / 'marker.bin').write_bytes(b'x' * 128)
    monkeypatch.setattr(installer, 'runtime_ready', lambda: True)
    weight = catalog.Artifact('weight', 100, hashlib.sha256(b'w' * 100).hexdigest())
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: 100 * 1024 * 1024)
    plan = installer.space_plan([weight], capabilities=['t2i'])
    assert plan['runtime'] == {
        'ready': True, 'state': 'ready', 'cachedBytes': 128,
        'remainingDownloadBytes': 0, 'reserveBytes': 0, 'longTermBytes': 128,
    }
    assert plan['totals']['newDownloadBytes'] == weight.size
    assert plan['totals']['installPeakBytes'] == weight.size
    assert plan['totals']['longTermBytes'] == weight.size + 128


def test_moss_space_plan_deducts_verified_weight_cache(tmp_path, monkeypatch):
    portable, extractor, msvc = _small_runtime(monkeypatch)
    installer = MossInstaller(tmp_path)
    weight = catalog.Artifact('cached', 100, hashlib.sha256(b'w' * 100).hexdigest())
    models = installer.layout.models
    (models / 'cached').parent.mkdir(parents=True, exist_ok=True)
    (models / weight.path).write_bytes(b'w' * 100)
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: 100 * 1024 * 1024)
    plan = installer.space_plan([weight], capabilities=['t2i'])
    runtime_download = portable.size + extractor.size + msvc.size
    assert weight.path in plan['verifiedArtifacts']
    assert plan['totals']['cachedBytes'] == weight.size
    assert plan['totals']['newDownloadBytes'] == runtime_download
    assert plan['totals']['longTermBytes'] == weight.size + catalog.EXTRA_BYTES
    assert plan['volumes'][0]['newDownloadBytes'] == runtime_download
    assert plan['volumes'][0]['longTermBytes'] == weight.size + catalog.EXTRA_BYTES


def test_moss_space_plan_low_space_split_volumes_reports_deficit(tmp_path, monkeypatch):
    from opendirector.local_comfyui import hardware

    portable, extractor, msvc = _small_runtime(monkeypatch)
    installer = MossInstaller(tmp_path)
    models = installer.layout.models
    monkeypatch.setattr(MossInstaller, 'platform_ok', True)
    monkeypatch.setattr(local_hardware, 'existing_parent', lambda path: SimpleNamespace(
        stat=lambda: SimpleNamespace(st_dev=2 if path == models else 1)))
    free_root = 100 * 1024 * 1024
    free_models = 50
    monkeypatch.setattr(local_hardware, 'disk_free_bytes',
                        lambda path: free_models if path == models else free_root)
    monkeypatch.setattr(hardware, 'volume_label',
                        lambda path: 'D:' if path == models else 'C:')
    weight = catalog.Artifact('weight', 100, hashlib.sha256(b'w' * 100).hexdigest())
    monkeypatch.setattr(installer, 'model_files', lambda *args, **kwargs: [weight])
    runtime_download = portable.size + extractor.size + msvc.size
    plan = installer.space_plan([weight], capabilities=['t2i'])
    root_volume, models_volume = plan['volumes']
    assert root_volume['volume'] == 'C:' and models_volume['volume'] == 'D:'
    assert root_volume['newDownloadBytes'] == runtime_download
    assert root_volume['installPeakBytes'] == catalog.EXTRA_BYTES
    assert root_volume['deficitBytes'] == 0
    assert models_volume['newDownloadBytes'] == weight.size
    assert models_volume['installPeakBytes'] == weight.size
    assert models_volume['deficitBytes'] == weight.size - free_models
    assert plan['totals']['deficitBytes'] == weight.size - free_models
    assert plan['ok'] is False
    with pytest.raises(ComfyUIError) as raised:
        installer.install(accept_license=True)
    assert raised.value.code == 'local_h3_space'
    assert raised.value.params['volume'] == 'D:'
    assert raised.value.params['requiredBytes'] == weight.size
    assert raised.value.params['freeBytes'] == free_models


def test_moss_space_plan_accelerated_toggle_and_api_shape(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from opendirector_api.local_models import local_model_routes

    portable, extractor, msvc = _small_runtime(monkeypatch)
    installer = MossInstaller(tmp_path)
    base = catalog.Artifact('base', 100, hashlib.sha256(b'b' * 100).hexdigest())
    lora = catalog.Artifact('lora', 25, hashlib.sha256(b'l' * 25).hexdigest())

    def model_files(capabilities=None, reference=False):
        return [base, lora] if capabilities and 'accelerated' in capabilities else [base]

    monkeypatch.setattr(installer, 'model_files', model_files)
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: 100 * 1024 * 1024)
    windows = SimpleNamespace(manager=SimpleNamespace(installer=installer))

    class Engines:
        @staticmethod
        def resolve(recipe_id):
            return windows, SimpleNamespace(capabilities=('t2i',), acceleration='available')

    app = FastAPI()
    app.include_router(local_model_routes(None, Engines(), windows))
    runtime_download = portable.size + extractor.size + msvc.size
    with TestClient(app) as client:
        plain = client.get('/api/local-models/recipes/moss-image-sft-comfyui/space',
                           params={'accelerated': 'false'})
        accelerated = client.get('/api/local-models/recipes/moss-image-sft-comfyui/space',
                                 params={'accelerated': 'true'})
    assert plain.status_code == accelerated.status_code == 200
    plain_plan = plain.json()
    accelerated_plan = accelerated.json()
    for plan in (plain_plan, accelerated_plan):
        assert set(plan) >= {
            'capabilities', 'installedCapabilities', 'verifiedArtifacts', 'runtime',
            'volumes', 'totals', 'ok',
        }
        assert set(plan['runtime']) == {
            'ready', 'state', 'cachedBytes', 'remainingDownloadBytes',
            'reserveBytes', 'longTermBytes',
        }
        assert set(plan['volumes'][0]) == {
            'volume', 'freeBytes', 'newDownloadBytes', 'longTermBytes',
            'installPeakBytes', 'cachedBytes', 'deficitBytes',
        }
        assert set(plan['totals']) == {
            'newDownloadBytes', 'longTermBytes', 'installPeakBytes',
            'cachedBytes', 'deficitBytes',
        }
        assert plan['ok'] is True
    assert plain_plan['capabilities'] == ['t2i']
    assert accelerated_plan['capabilities'] == ['t2i', 'accelerated']
    assert plain_plan['totals']['newDownloadBytes'] == base.size + runtime_download
    assert accelerated_plan['totals']['newDownloadBytes'] == base.size + lora.size + runtime_download
    assert accelerated_plan['totals']['longTermBytes'] == base.size + lora.size + catalog.EXTRA_BYTES
    assert plain_plan['totals']['longTermBytes'] == base.size + catalog.EXTRA_BYTES


def test_moss_space_plan_keeps_installed_lora_weights_in_long_term_usage(tmp_path, monkeypatch):
    import json

    portable, extractor, msvc = _small_runtime(monkeypatch)
    installer = MossInstaller(tmp_path)
    weight = catalog.Artifact('base', 100, hashlib.sha256(b'b' * 100).hexdigest())
    lora = catalog.Artifact('lora', 25, hashlib.sha256(b'l' * 25).hexdigest())
    monkeypatch.setattr(moss, 'LORA', lora)
    monkeypatch.setattr(installer, 'model_files', lambda capabilities=None, reference=False: (
        [weight, lora] if capabilities and 'accelerated' in capabilities else [weight]))
    models = installer.layout.models
    models.mkdir(parents=True)
    (models / weight.path).write_bytes(b'b' * weight.size)
    (models / lora.path).write_bytes(b'l' * lora.size)
    installer.layout.state.write_text(json.dumps({
        'enabledCapabilities': ['accelerated', 't2i'],
        'memoryProfile': 'int8',
    }), encoding='utf-8')
    monkeypatch.setattr(installer, 'runtime_ready', lambda: True)
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: 100 * 1024 * 1024)
    plan = installer.space_plan([weight], capabilities=['t2i'])
    assert plan['installedCapabilities'] == ['t2i', 'accelerated']
    assert plan['totals']['newDownloadBytes'] == 0
    assert plan['totals']['longTermBytes'] == weight.size + lora.size
    assert plan['volumes'][0]['cachedBytes'] == weight.size

def test_moss_download_falls_back_to_other_source_after_transfer_failure(tmp_path, monkeypatch):
    from opendirector.local_comfyui import modelscope

    monkeypatch.setenv('OPENDIRECTOR_LOCAL_MODELS_ROOT', str(tmp_path))
    (tmp_path / 'download-sources.toml').write_text('[policy]\nmode="official-only"', encoding='utf-8')
    artifact = catalog.Artifact('vae/source-race.bin', 6, hashlib.sha256(b'weight').hexdigest())
    installer = MossInstaller(tmp_path / 'moss')
    monkeypatch.setattr(installer, 'model_files', lambda *args: [artifact])
    monkeypatch.setattr(installer, 'artifact_url', lambda item: moss.url(item))

    async def probe(client, url, size, timeout):
        return 300 if 'modelscope.cn' in url else 100

    attempts = []

    def transfer(client, url, destination, **kwargs):
        attempts.append(url)
        if 'modelscope.cn' in url:
            raise ComfyUIError('local_h3_download', path=artifact.path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b'weight')
        return 'downloaded'

    monkeypatch.setattr(local_download_sources, 'artifact_probe', probe)
    monkeypatch.setattr(modelscope, 'download', transfer)
    result = installer.ensure_models()
    assert result[artifact.path] == 'downloaded'
    assert len(attempts) == 2
    assert 'modelscope.cn' in attempts[0]
    assert attempts[1].startswith('https://huggingface.co/')
    assert attempts[0] in local_download_sources.read_health(tmp_path / 'source-health.json')[0]


def test_comfy_framework_install_and_remove_are_independent_of_model_weights(tmp_path, monkeypatch):
    import time
    engine = engine_for(tmp_path)
    engines = LocalEngines(engine)
    installer = engine.manager.installer
    runtime = installer.layout.runtime
    runtime.mkdir(parents=True, exist_ok=True)
    ready = runtime / 'portable-ready'
    calls = []

    def ensure_runtime(progress=None):
        calls.append('install')
        ready.write_text('ready', encoding='utf-8')
        if progress:
            progress('installed')
        return catalog.COMFYUI_VERSION

    monkeypatch.setattr(installer, 'runtime_ready', lambda: ready.exists())
    monkeypatch.setattr(installer, 'ensure_runtime', ensure_runtime)
    installer.layout.models.mkdir(parents=True, exist_ok=True)
    sentinel = installer.layout.models / 'keep-weights.bin'
    sentinel.write_bytes(b'weights')
    readonly = runtime / 'readonly.bin'
    readonly.write_bytes(b'runtime')
    readonly.chmod(0o444)

    before = engines.frameworks()[0]
    assert before['id'] == 'comfyui-cuda' and before['supported']
    assert not before['installed']
    asyncio.run(engines.install_framework('comfyui-cuda'))
    deadline = time.monotonic() + 5
    while (engine.runtime_installing or not engines.frameworks()[0]['installed']) and time.monotonic() < deadline:
        time.sleep(0.01)
    installed = engines.frameworks()[0]
    assert installed['installed'] and not installed['installing']
    assert calls == ['install']
    asyncio.run(engines.install_framework('comfyui-cuda'))
    assert calls == ['install']

    after_remove = asyncio.run(engines.remove_framework('comfyui-cuda'))
    assert not after_remove['installed']
    assert not runtime.exists()
    assert sentinel.read_bytes() == b'weights'


def test_comfy_framework_remove_is_blocked_while_model_is_deploying(tmp_path, monkeypatch):
    engine = engine_for(tmp_path)
    installer = engine.manager.installer
    runtime = installer.layout.runtime
    runtime.mkdir(parents=True, exist_ok=True)
    marker = runtime / 'marker'
    marker.write_bytes(b'in use')
    monkeypatch.setattr(installer, 'runtime_ready', lambda: True)
    engine.worker = SimpleNamespace(is_alive=lambda: True)
    with pytest.raises(ProjectError) as blocked:
        asyncio.run(LocalEngines(engine).remove_framework('comfyui-cuda'))
    assert blocked.value.code == 'local_framework_busy'
    assert marker.read_bytes() == b'in use'


@pytest.mark.parametrize('pids', ([4242], None))
def test_comfy_framework_remove_rejects_undetected_or_orphaned_processes(tmp_path, monkeypatch, pids):
    engine = engine_for(tmp_path)
    installer = engine.manager.installer
    runtime = installer.layout.runtime
    runtime.mkdir(parents=True, exist_ok=True)
    marker = runtime / 'marker'
    marker.write_bytes(b'in use')
    monkeypatch.setattr(installer, 'runtime_ready', lambda: True)
    monkeypatch.setattr(engine.manager.supervisor, 'running', lambda: None)
    monkeypatch.setattr(engine.manager.supervisor, 'pids_in', lambda path: pids)
    with pytest.raises(ProjectError) as blocked:
        asyncio.run(LocalEngines(engine).remove_framework('comfyui-cuda'))
    assert blocked.value.code == 'local_framework_busy'
    assert marker.read_bytes() == b'in use'


def test_comfy_framework_remove_clears_mixed_legacy_and_shared_runtimes(tmp_path, monkeypatch):
    from opendirector.application.providers.local_engines import H3ImageEngine
    from opendirector.local_comfyui.installer import shared_runtime
    from opendirector.local_comfyui.models.h3_lite import H3LiteManager
    from opendirector.local_comfyui.image_runtime import H3ImageManager

    monkeypatch.setattr(local_hardware, 'host', lambda: local_hardware.Host(
        system='Windows', arch='AMD64', memory_bytes=64 << 30))
    monkeypatch.delenv('OPENDIRECTOR_LOCAL_H3_ROOT', raising=False)
    legacy = tmp_path / 'local-h3' / 'runtime'
    (legacy / f'portable-{catalog.COMFYUI_VERSION}').mkdir(parents=True)
    managers = [H3LiteManager(), MossManager(), H3ImageManager()]
    h3, moss, image = managers
    assert h3.layout.runtime == legacy
    assert moss.layout.runtime == image.layout.runtime == shared_runtime()
    for manager, runtime in ((h3, legacy), (moss, shared_runtime()), (image, shared_runtime())):
        runtime.mkdir(parents=True, exist_ok=True)
        (runtime / 'marker').write_text('runtime', encoding='utf-8')
        monkeypatch.setattr(manager.installer, 'runtime_ready',
                            lambda runtime=runtime: (runtime / 'marker').exists())
    host = SimpleNamespace(device={'platform': 'Windows', 'arch': 'AMD64'},
                           configs=ModelConfigs(tmp_path), busy=lambda _: False)
    engines = LocalEngines(H3LiteEngine(h3, host), MossEngine(moss, host), H3ImageEngine(image, host))
    assert engines.frameworks()[0]['installed'] is True
    result = asyncio.run(engines.remove_framework('comfyui-cuda'))
    assert result['installed'] is False
    assert not legacy.exists() and not shared_runtime().exists()


@pytest.fixture
def deployed_qwen(tmp_path, monkeypatch):
    host = SimpleNamespace(device={'platform': 'Windows', 'arch': 'AMD64'},
                           configs=ModelConfigs(tmp_path), busy=lambda _: False)
    manager = QwenImageManager()
    assert tmp_path.resolve() in manager.layout.models.resolve().parents
    engine = QwenImageEngine(manager, host)
    engines = LocalEngines(engine)
    key = qwen_image.RECIPE_ID
    installer = manager.installer
    monkeypatch.setattr(type(installer), 'platform_ok', True)
    with pytest.raises(ProjectError) as missing:
        asyncio.run(engines.execute(key, LocalAction(action='deploy')))
    assert missing.value.code == 'local_qwen_image_license'
    assert not engine.worker and not engine.connections()

    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: 100 * 1024 ** 3)
    monkeypatch.setattr(installer, 'runtime_ready', lambda: True)
    monkeypatch.setattr(installer, '_version', lambda: catalog.COMFYUI_VERSION)
    monkeypatch.setattr(installer, 'env_ready', lambda: True)
    monkeypatch.setattr(manager, 'check_cuda', lambda: None)
    manager.layout.source.mkdir(parents=True)
    (manager.layout.source / 'main.py').touch()
    content = b'qwen'
    files = tuple(catalog.Artifact(a.path, len(content), hashlib.sha256(content).hexdigest())
                  for a in qwen_image.ARTIFACTS)
    monkeypatch.setattr(qwen_image, 'ARTIFACTS', files)
    requested = []

    def download(client, url, destination, **kwargs):
        requested.append(url)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        return 'downloaded'

    monkeypatch.setattr('opendirector.local_comfyui.modelscope.download', download)
    running = []

    def launch(*, cuda_uuid, vram_args, timeout):
        assert timeout == 480
        running.append(Running(99, manager.supervisor.port, 0))
        return running[0]

    monkeypatch.setattr(manager.supervisor, 'running', lambda: next(iter(running), None))
    monkeypatch.setattr(manager.supervisor, 'start', launch)
    monkeypatch.setattr(manager.supervisor, 'stop', lambda: running.pop() if running else None)
    monkeypatch.setattr(manager.supervisor, 'require_stopped', lambda: None)
    asyncio.run(engines.execute(key, LocalAction(action='deploy', accept_license=True)))
    engine.worker.join(5)
    assert asyncio.run(engines.deployment(key))['state'] == 'ready'
    assert requested == [qwen_image.url(a) for a in files]
    config, = engine.connections()
    assert config['modelId'] == qwen_image.MODEL_ID
    assert config['localCapabilities'] == ['t2i', 'i2i']
    assert engine.cached_weight().complete
    return engine


def test_qwen_deploy_consent_and_independent_removal(deployed_qwen):
    engine = deployed_qwen
    manager = engine.manager
    engines = LocalEngines(engine)
    key = qwen_image.RECIPE_ID
    asyncio.run(engines.execute(key, LocalAction(action='stop', deployment_id=key)))
    asyncio.run(engines.execute(key, LocalAction(action='remove', deployment_id=key, models=True)))
    assert not engine.connections() and engine.cached_weight() is None
    assert (manager.layout.source / 'main.py').exists()


@pytest.mark.parametrize('action', ['start', 'restart'])
def test_qwen_cached_launch_progress_failure_and_recovery(deployed_qwen, monkeypatch, action):
    engines = LocalEngines(deployed_qwen)
    key = qwen_image.RECIPE_ID
    supervisor = deployed_qwen.manager.supervisor
    entered, release = threading.Event(), threading.Event()

    def timeout(**kwargs):
        entered.set()
        assert release.wait(5)
        raise ComfyUIError('local_h3_timeout', seconds=kwargs['timeout'])

    async def execute(name):
        return (await engines.execute(key, LocalAction(action=name, deployment_id=key)))['deployment']

    async def run():
        if action == 'start':
            assert (await execute('stop'))['state'] == 'stopped'
        with monkeypatch.context() as patch:
            patch.setattr(supervisor, 'start', timeout)
            request = asyncio.create_task(execute(action))
            try:
                assert await asyncio.to_thread(entered.wait, 5)
                progress = await engines.deployment(key)
                assert not request.done()
                assert progress['installed'] and progress['state'] == 'starting'
                assert progress['progress'] == {'phase': 'launching_process'}
                assert not progress.get('errorCode')
            finally:
                release.set()
            with pytest.raises(ProjectError) as failure:
                await request
            failed = await engines.deployment(key)
            assert failed['installed'] and failed['state'] == 'failed'
            assert failed['errorCode'] == failure.value.code == 'local_model_start'
            assert not failed.get('progress')
        if action == 'restart':
            stopped = await execute('stop')
            assert stopped['state'] == 'stopped' and not stopped.get('errorCode')
        ready = await execute('start')
        assert ready['state'] == 'ready' and not ready.get('errorCode')
        assert not ready.get('progress')

    asyncio.run(run())


def _runtime_engine(tmp_path, monkeypatch, kind, *, busy=None, cancel_timeout=CANCEL_TIMEOUT):
    from opendirector.application.providers import local_engines
    monkeypatch.setattr(local_engines, 'CANCEL_TIMEOUT', cancel_timeout)
    runtime = {'running': False, 'starts': 0, 'stops': 0}
    configs = ModelConfigs(tmp_path / 'configs')
    host = SimpleNamespace(device={'platform': 'Windows', 'arch': 'AMD64'},
                           configs=configs, busy=busy or (lambda _: False))
    if kind == 'moss':
        engine = MossEngine(MossManager(tmp_path / 'moss'), host)
        monkeypatch.setattr(engine.manager.installer, 'select_profile', lambda: None)
        monkeypatch.setattr(engine.manager.supervisor, 'running', lambda: None)
        monkeypatch.setattr(engine.manager, 'start',
                            lambda accelerated=None: runtime.update(running=True, starts=runtime['starts'] + 1) or SimpleNamespace(pid=1, port=18288))
        monkeypatch.setattr(engine.manager, 'stop',
                            lambda: runtime.update(running=False, stops=runtime['stops'] + 1) or True)
        monkeypatch.setattr(engine.manager, 'connection',
                            lambda capabilities=None, require_running=True: {
                                'kind': 'image', 'url': 'http://127.0.0.1:18288', 'modelId': moss.MODEL_ID,
                                'localCapabilities': ['t2i']})
        monkeypatch.setattr(engine.manager, 'status', lambda capabilities=None: {
            'installed': True, 'capabilities': {'t2i': True}, 'running': runtime['running'],
            'env_ready': True, 'weights_bytes': 1})
    else:
        engine = H3LiteEngine(H3LiteManager(tmp_path / 'h3'), host)
        monkeypatch.setattr(engine.manager, 'connection',
                            lambda capabilities=None, require_running=True: {
                                'kind': 'video', 'url': 'http://127.0.0.1:18188', 'modelId': h3_lite.MODEL_ID,
                                'localCapabilities': ['t2v']})
        monkeypatch.setattr(engine.manager, 'status', lambda capabilities=None: {
            'installed': True, 'capabilities': {'t2v': True}, 'running': runtime['running'],
            'env_ready': True, 'weights_bytes': 1})
        monkeypatch.setattr(engine.manager, 'stop',
                            lambda: runtime.update(running=False, stops=runtime['stops'] + 1) or False)
    return engine, runtime, configs


def _wire_install(engine, monkeypatch, state):
    def install(self, *, accept_license=False, capabilities=None, reference=False, progress=None, cancel=None):
        state['started'].set()
        part = self.layout.models / (state['name'] + '.part')
        part.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(b'partial-' + state['name'].encode())
        if progress:
            progress({'step': 'weights', 'artifact': state['name'], 'downloaded': 3,
                      'total': 12, 'percent': 25})
        if state.get('wait_for_cancel'):
            while not (cancel is not None and cancel.is_set()):
                time.sleep(.01)
            if state.get('error_on_cancel'):
                raise ComfyUIError('local_h3_integrity')
            raise ComfyUICancelled()
        while not state['release'].is_set():
            if cancel is not None and cancel.is_set() and not state.get('ignore_cancel'):
                raise ComfyUICancelled()
            time.sleep(.01)
        return None
    installer = engine.manager.installer
    monkeypatch.setattr(installer, 'install', types.MethodType(install, installer))


def _state(name, **options):
    return {'name': name, 'started': threading.Event(), 'release': threading.Event(), **options}


def _deploy(engine, recipe, **kwargs):
    return asyncio.run(engine.execute(recipe, LocalAction(action='deploy', **kwargs)))


def _stop(engine, recipe):
    return asyncio.run(engine.perform(LocalAction(action='stop', deployment_id=recipe.id)))


def test_parallel_moss_and_h3_cancellation_is_isolated_and_retryable(tmp_path, monkeypatch):
    moss_engine, _, _ = _runtime_engine(tmp_path, monkeypatch, 'moss')
    h3_engine, _, _ = _runtime_engine(tmp_path, monkeypatch, 'h3')
    moss_state = _state('moss-partial')
    h3_state = _state('h3-partial')
    _wire_install(moss_engine, monkeypatch, moss_state)
    _wire_install(h3_engine, monkeypatch, h3_state)
    moss_recipe = moss_engine.recipes()[0]
    h3_recipe = h3_engine.recipes()[0]
    _deploy(moss_engine, moss_recipe)
    _deploy(h3_engine, h3_recipe, accept_license=True)
    assert moss_state['started'].wait(2) and h3_state['started'].wait(2)
    assert asyncio.run(moss_engine.deployment(moss_recipe.id))['state'] == 'downloading'
    assert asyncio.run(h3_engine.deployment(h3_recipe.id))['state'] == 'downloading'

    cancelled = _stop(h3_engine, h3_recipe)
    assert cancelled['cancelled'] is True
    assert h3_engine.cancelled and not h3_engine.installing
    assert moss_engine.installing and not moss_engine.cancel_event.is_set()
    assert asyncio.run(h3_engine.deployment(h3_recipe.id))['state'] == 'cancelled'
    assert asyncio.run(moss_engine.deployment(moss_recipe.id))['state'] == 'downloading'
    partial = h3_engine.manager.layout.models / 'h3-partial.part'
    assert partial.read_bytes() == b'partial-h3-partial'

    moss_state['release'].set()
    moss_engine.worker.join(5)
    assert not moss_engine.installing and not moss_engine.cancelled and moss_engine.failure is None
    assert asyncio.run(moss_engine.deployment(moss_recipe.id))['state'] == 'ready'

    h3_state['release'].set()
    _deploy(h3_engine, h3_recipe, accept_license=True)
    h3_engine.worker.join(5)
    assert not h3_engine.installing and not h3_engine.cancelled and h3_engine.failure is None
    assert asyncio.run(h3_engine.deployment(h3_recipe.id))['state'] == 'stopped'
    assert partial.exists()


def test_cancel_and_completion_race_does_not_leave_service_or_cancel_flag(tmp_path, monkeypatch):
    engine, runtime, _ = _runtime_engine(tmp_path, monkeypatch, 'moss')
    recipe = engine.recipes()[0]
    state = _state('race')
    state['release'].set()
    _wire_install(engine, monkeypatch, state)
    _deploy(engine, recipe)
    engine.worker.join(5)
    assert not engine.installing and runtime['running']
    assert asyncio.run(engine.deployment(recipe.id))['state'] == 'ready'

    stopped = _stop(engine, recipe)
    assert stopped == {'stopped': True}
    assert not runtime['running'] and runtime['stops'] == 1
    assert not engine.cancelled and engine.failure is None
    assert asyncio.run(engine.deployment(recipe.id))['state'] == 'stopped'

    cancelled_state = _state('cancel-wins', wait_for_cancel=True)
    engine2, runtime2, _ = _runtime_engine(tmp_path / 'second', monkeypatch, 'moss')
    recipe2 = engine2.recipes()[0]
    _wire_install(engine2, monkeypatch, cancelled_state)
    _deploy(engine2, recipe2)
    assert cancelled_state['started'].wait(2)
    assert _stop(engine2, recipe2)['cancelled'] is True
    assert engine2.worker is not None and not engine2.worker.is_alive()
    assert engine2.cancelled and not runtime2['running'] and runtime2['starts'] == 0
    assert asyncio.run(engine2.deployment(recipe2.id))['state'] == 'cancelled'


@pytest.mark.parametrize('kind', ['moss', 'h3'])
def test_stop_during_install_keeps_active_generation_busy_protection(tmp_path, monkeypatch, kind):
    busy = {'value': False, 'config': None}
    engine, runtime, configs = _runtime_engine(
        tmp_path, monkeypatch, kind, busy=lambda key: busy['value'] and key == busy['config'])
    if kind == 'moss':
        saved = configs.save('image', 'http://127.0.0.1:18288', moss.MODEL_ID, '', connection_type='self_hosted',
                             protocol='comfyui', auth_mode='none', local_capabilities=['t2i'])
    else:
        saved = configs.save('video', 'http://127.0.0.1:18188', h3_lite.MODEL_ID, '', connection_type='self_hosted',
                             protocol='comfyui', auth_mode='none', local_capabilities=['t2v'])
    busy['config'] = saved['id']
    state = _state('busy')
    _wire_install(engine, monkeypatch, state)
    recipe = engine.recipes()[0]
    _deploy(engine, recipe, **({'accept_license': True} if kind == 'h3' else {}))
    assert state['started'].wait(2)
    busy['value'] = True
    with pytest.raises(ProjectError) as blocked:
        _stop(engine, recipe)
    assert blocked.value.code == 'local_model_busy'
    assert engine.installing and not engine.cancel_event.is_set()
    assert runtime['starts'] == 0
    busy['value'] = False
    assert _stop(engine, recipe)['cancelled'] is True
    engine.worker.join(5)
    assert not engine.installing and engine.cancelled


def test_cancel_failure_reports_error_and_does_not_falsely_mark_cancelled(tmp_path, monkeypatch):
    engine, runtime, _ = _runtime_engine(tmp_path, monkeypatch, 'moss', cancel_timeout=0.05)
    state = _state('stubborn', ignore_cancel=True)
    _wire_install(engine, monkeypatch, state)
    recipe = engine.recipes()[0]
    _deploy(engine, recipe)
    assert state['started'].wait(2)
    with pytest.raises(ProjectError) as failed:
        _stop(engine, recipe)
    assert failed.value.code == 'local_model_cancel'
    assert engine.installing and not engine.cancelled and runtime['starts'] == 0
    assert asyncio.run(engine.deployment(recipe.id))['state'] == 'downloading'
    state['release'].set()
    engine.worker.join(5)
    assert not engine.installing
    assert engine.cancelled and not engine.failure
    assert asyncio.run(engine.deployment(recipe.id))['state'] == 'cancelled'


def test_real_install_error_during_cancel_shows_failed_state(tmp_path, monkeypatch):
    engine, _, _ = _runtime_engine(tmp_path, monkeypatch, 'moss')
    state = _state('broken', wait_for_cancel=True, error_on_cancel=True)
    _wire_install(engine, monkeypatch, state)
    recipe = engine.recipes()[0]
    _deploy(engine, recipe)
    assert state['started'].wait(2)
    result = _stop(engine, recipe)
    assert result == {'stopped': False, 'failed': True}
    record = asyncio.run(engine.deployment(recipe.id))
    assert record['state'] == 'failed' and record['errorCode'] == 'local_model_download'
    assert not engine.cancelled


def test_real_install_error_during_cancel_via_execute_keeps_failed_state(tmp_path, monkeypatch):
    engine, _, _ = _runtime_engine(tmp_path, monkeypatch, 'moss')
    state = _state('broken-execute', wait_for_cancel=True, error_on_cancel=True)
    _wire_install(engine, monkeypatch, state)
    recipe = engine.recipes()[0]
    _deploy(engine, recipe)
    assert state['started'].wait(2)
    engines = LocalEngines(engine)
    result = asyncio.run(engines.execute(
        recipe.id, LocalAction(action='stop', deployment_id=recipe.id)))
    deployment = result['deployment']
    assert deployment['state'] == 'failed'
    assert deployment['errorCode'] == 'local_model_download'
    assert engine.failure == 'local_model_download' and not engine.cancelled


def test_clean_stop_via_execute_clears_failure_and_cancelled_state(tmp_path, monkeypatch):
    engine, runtime, _ = _runtime_engine(tmp_path / 'clean', monkeypatch, 'moss')
    state = _state('clean')
    state['release'].set()
    _wire_install(engine, monkeypatch, state)
    recipe = engine.recipes()[0]
    _deploy(engine, recipe)
    engine.worker.join(5)
    assert not engine.installing and runtime['running']
    engine.failure = 'local_model_download'
    engine._cancelled = True
    engines = LocalEngines(engine)
    result = asyncio.run(engines.execute(
        recipe.id, LocalAction(action='stop', deployment_id=recipe.id)))
    assert result['deployment']['state'] == 'stopped'
    assert engine.failure is None and not engine.cancelled
    assert not runtime['running'] and runtime['stops'] == 1


def test_moss_deployment_recognizes_partial_download_after_restart(tmp_path, monkeypatch):
    from opendirector.local_comfyui import catalog, modelscope
    engine, _, _ = _runtime_engine(tmp_path, monkeypatch, 'moss')
    installer = engine.manager.installer
    item = catalog.Artifact('weights/partial.bin', 4, hashlib.sha256(b'abcd').hexdigest())
    monkeypatch.setattr(type(installer), 'all_files', property(lambda self: (item,)))
    monkeypatch.setattr(modelscope, 'CHUNK_BYTES', 2)
    destination = installer.layout.models / item.path
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.with_name(destination.name + '.part').write_bytes(b'ab\0\0')
    destination.with_name(destination.name + '.part.json').write_text(
        __import__('json').dumps({'size': 4, 'sha256': item.sha256, 'done': [[0, 0, 1]]}))
    record = asyncio.run(MossEngine(engine.manager, SimpleNamespace(
        device={'platform': 'Windows', 'arch': 'AMD64'},
        configs=ModelConfigs(tmp_path / 'new-configs'), busy=lambda _: False)).deployment(moss.RECIPE_ID))
    assert record['state'] == 'cancelled'
    assert record['progress']['phase'] == 'downloading_weights'
    assert record['progress']['completedBytes'] == 2 and record['progress']['totalBytes'] == 4
    assert record['progress']['artifact'] == item.path
    assert not destination.exists()


def test_moss_cancel_during_cuda_check_and_late_adapter_keeps_cancellation(tmp_path, monkeypatch):
    manager = MossManager(tmp_path / 'moss')
    installer = manager.installer
    monkeypatch.setattr(MossInstaller, 'platform_ok', True)

    def cancelled_run(*args, **kwargs):
        raise ComfyUICancelled()

    monkeypatch.setattr(installer, '_run', cancelled_run)
    with pytest.raises(ComfyUICancelled):
        manager.check_cuda()

    monkeypatch.setattr(installer, '_check_cancel', lambda *args, **kwargs: None)
    monkeypatch.setattr(installer, 'check_device', lambda: gpu(24576))
    installer.__dict__['profile'] = moss.MemoryProfile.BF16
    monkeypatch.setattr(installer, 'status', lambda *args, **kwargs: SimpleNamespace(installed=True))
    monkeypatch.setattr(manager.supervisor, 'running', lambda: None)
    monkeypatch.setattr(manager, 'check_cuda', lambda: None)

    def late_adapter(*args, **kwargs):
        raise ComfyUICancelled()

    monkeypatch.setattr(installer, 'ensure_models', late_adapter)
    with pytest.raises(ComfyUICancelled):
        manager.start(True)


def test_moss_accelerated_choice_survives_cancel_and_stale_lora_partial_is_scoped(tmp_path, monkeypatch):
    from opendirector.local_comfyui import modelscope
    engine, runtime, _ = _runtime_engine(tmp_path, monkeypatch, 'moss')
    recipe = engine.recipes()[0]
    state = _state('moss-cancel-accelerated')
    _wire_install(engine, monkeypatch, state)
    _deploy(engine, recipe, accelerated=False)
    assert state['started'].wait(2)
    assert engine.manager.accelerated is False
    assert asyncio.run(engine.deployment(recipe.id))['accelerated'] is False
    stopped = _stop(engine, recipe)
    assert stopped['cancelled'] is True
    assert engine.manager.accelerated is False

    restarted = MossEngine(MossManager(tmp_path / 'moss'), SimpleNamespace(
        device={'platform': 'Windows', 'arch': 'AMD64'},
        configs=ModelConfigs(tmp_path / 'restarted-configs'), busy=lambda _: False))
    record = asyncio.run(restarted.deployment(moss.RECIPE_ID))
    assert record['state'] == 'cancelled'
    assert record['accelerated'] is False

    installer = MossInstaller(tmp_path / 'scoped')
    installer.layout.ensure()
    lora = installer.layout.models / moss.LORA.path
    lora.parent.mkdir(parents=True, exist_ok=True)
    part = lora.with_name(lora.name + '.part')
    part.write_bytes(b'x')
    part.with_name(part.name + '.json').write_text(
        __import__('json').dumps({'size': moss.LORA.size, 'sha256': moss.LORA.sha256, 'done': []}))
    installer.layout.state.write_text(__import__('json').dumps({
        'memoryProfile': 'bf16', 'accelerated': False, 'capabilities': ['t2i'],
        'enabledCapabilities': ['t2i']}))
    assert installer.interrupted_progress() is None
    installer.uninstall(models=True)
    assert not part.exists() and not part.with_name(part.name + '.json').exists()
    assert installer.interrupted_progress() is None
    monkeypatch.setattr(modelscope, 'CHUNK_BYTES', 2)


def test_cancel_progress_records_settled_partial_instead_of_pre_cancel_snapshot(tmp_path, monkeypatch):
    from opendirector.local_comfyui import catalog as h3_catalog, modelscope
    engine, _, _ = _runtime_engine(tmp_path, monkeypatch, 'h3')
    installer = engine.manager.installer
    item = catalog.Artifact('weights/settled.bin', 4, hashlib.sha256(b'abcd').hexdigest())
    monkeypatch.setattr(modelscope, 'CHUNK_BYTES', 2)
    monkeypatch.setattr(installer, 'scoped_model_files', lambda: [item])
    destination = installer.layout.models / item.path
    destination.parent.mkdir(parents=True, exist_ok=True)
    part = destination.with_name(destination.name + '.part')
    part.write_bytes(b'ab\0\0')
    part.with_name(part.name + '.json').write_text(
        __import__('json').dumps({'size': 4, 'sha256': item.sha256, 'done': [[0, 0, 1]]}))
    started = threading.Event()

    def install(self, *, accept_license=False, capabilities=None, reference=False, progress=None, cancel=None):
        started.set()
        while not (cancel is not None and cancel.is_set()):
            time.sleep(0.01)
        raise ComfyUICancelled()

    monkeypatch.setattr(installer, 'install', types.MethodType(install, installer))
    recipe = engine.recipes()[0]
    _deploy(engine, recipe, accept_license=True)
    assert started.wait(2)
    engine._cancel_progress = {'percent': 5, 'completedBytes': 1, 'totalBytes': 4,
                               'artifact': 'stale.bin'}
    result = _stop(engine, recipe)
    assert result['cancelled'] is True
    record = asyncio.run(engine.deployment(recipe.id))
    assert record['progress']['artifact'] == item.path
    assert record['progress']['completedBytes'] == 2
    assert record['progress']['totalBytes'] == 4
    assert record['progress']['percent'] == 50


def test_cancel_cleanup_failure_returns_cancel_error_instead_of_cancelled(tmp_path, monkeypatch):
    engine, _, _ = _runtime_engine(tmp_path, monkeypatch, 'moss')
    installer = engine.manager.installer
    started = threading.Event()

    def install(self, *, accept_license=False, capabilities=None, reference=False, progress=None, cancel=None):
        started.set()
        while not (cancel is not None and cancel.is_set()):
            time.sleep(0.01)
        raise ComfyUIError('local_model_cancel')

    monkeypatch.setattr(installer, 'install', types.MethodType(install, installer))
    recipe = engine.recipes()[0]
    _deploy(engine, recipe)
    assert started.wait(2)
    with pytest.raises(ProjectError) as failure:
        _stop(engine, recipe)
    assert failure.value.code == 'local_model_cancel'
    record = asyncio.run(engine.deployment(recipe.id))
    assert record['state'] == 'failed' and record['errorCode'] == 'local_model_cancel'
    assert not engine.cancelled


@pytest.mark.parametrize('kind', ['moss', 'h3'])
def test_install_preflight_verification_cancel_returns_cancelled(tmp_path, monkeypatch, kind):
    from opendirector.local_comfyui import modelscope

    engine, _, _ = _runtime_engine(tmp_path, monkeypatch, kind)
    recipe = engine.recipes()[0]
    installer = engine.manager.installer
    monkeypatch.setattr(type(installer), 'platform_ok', True)
    item = catalog.Artifact('weights/preflight-cached.bin', 4, hashlib.sha256(b'abcd').hexdigest())
    monkeypatch.setattr(installer, 'model_files', lambda *args, **kwargs: [item])
    target = installer.layout.models / item.path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b'abcd')
    monkeypatch.setattr(local_hardware, 'existing_parent', lambda path: SimpleNamespace(
        stat=lambda: SimpleNamespace(st_dev=1)))
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: 100 << 30)
    started = threading.Event()
    real_sha = modelscope.sha256_file

    def slow_sha(path, block=8 * 1024 ** 2, cancel=None):
        started.set()
        deadline = time.monotonic() + 5
        while not (cancel is not None and cancel.is_set()):
            if time.monotonic() > deadline:
                raise AssertionError('preflight verification ignored cancellation')
            time.sleep(0.01)
        return real_sha(path, block=block, cancel=cancel)

    monkeypatch.setattr(modelscope, 'sha256_file', slow_sha)
    monkeypatch.setattr(installer, 'ensure_source',
                        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError('source reached')))
    if kind == 'h3':
        _deploy(engine, recipe, accept_license=True)
    else:
        _deploy(engine, recipe)
    assert started.wait(2)
    result = _stop(engine, recipe)
    assert result['cancelled'] is True
    engine.worker.join(2)
    assert not engine.installing and engine.cancelled
    assert asyncio.run(engine.deployment(recipe.id))['state'] == 'cancelled'


def test_moss_remove_after_cancel_clears_partials_and_keeps_complete_weights(tmp_path, monkeypatch):
    engine, _, _ = _runtime_engine(tmp_path, monkeypatch, 'moss')
    recipe = engine.recipes()[0]
    installer = engine.manager.installer
    layout = installer.layout
    layout.ensure()
    layout.state.write_text(json.dumps({
        'memoryProfile': 'bf16', 'accelerated': True,
        'capabilities': ['t2i', 'accelerated'],
        'enabledCapabilities': ['t2i', 'accelerated'],
    }), encoding='utf-8')
    complete = layout.models / moss.DIFFUSION.path
    complete.parent.mkdir(parents=True, exist_ok=True)
    complete.write_bytes(b'complete')
    part_destination = layout.models / moss.VAE.path
    part = part_destination.with_name(part_destination.name + '.part')
    runtime_part = (layout.runtime
                    / (catalog.runtime_artifacts()[0].filename + '.part'))
    runtime_part.parent.mkdir(parents=True, exist_ok=True)
    runtime_part.write_bytes(b'package-partial')
    runtime_part.with_name(runtime_part.name + '.json').write_text('{}')
    started = threading.Event()

    def install(self, *, accept_license=False, capabilities=None, reference=False, progress=None, cancel=None):
        part.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(b'partial')
        part.with_name(part.name + '.json').write_text('{}')
        started.set()
        while not (cancel is not None and cancel.is_set()):
            time.sleep(0.01)
        raise ComfyUICancelled()

    monkeypatch.setattr(installer, 'install', types.MethodType(install, installer))
    _deploy(engine, recipe)
    assert started.wait(2)
    assert _stop(engine, recipe)['cancelled'] is True
    assert installer.status().partial_bytes == len(b'partial')
    assert asyncio.run(engine.deployment(recipe.id))['state'] == 'cancelled'

    asyncio.run(engine.execute(recipe, LocalAction(action='remove', deployment_id=recipe.id)))
    assert not part.exists() and not part.with_name(part.name + '.json').exists()
    assert not runtime_part.exists() and not runtime_part.with_name(runtime_part.name + '.json').exists()
    assert complete.read_bytes() == b'complete'
    assert installer.status().partial_bytes == 0
    assert installer.interrupted_progress() is None
    assert asyncio.run(engine.deployment(recipe.id)) is None


def test_h3_framework_remove_after_cancel_keeps_model_partial_and_clears_runtime(tmp_path, monkeypatch):
    engine, _, _ = _runtime_engine(tmp_path, monkeypatch, 'h3')
    recipe = engine.recipes()[0]
    installer = engine.manager.installer
    layout = installer.layout
    layout.ensure()
    monkeypatch.setattr(engine.manager.supervisor, 'running', lambda: None)
    monkeypatch.setattr(engine.manager.supervisor, 'stop', lambda **kwargs: False)
    monkeypatch.setattr(engine.manager.supervisor, 'require_stopped', lambda: None)
    layout.state.write_text(json.dumps({
        'capabilities': ['t2v'], 'enabledCapabilities': ['t2v']}), encoding='utf-8')
    complete = layout.models / h3_lite.VIDEO_VAE.path
    complete.parent.mkdir(parents=True, exist_ok=True)
    complete.write_bytes(b'complete')
    part_destination = layout.models / h3_lite.FRAME_MODEL.path
    part = part_destination.with_name(part_destination.name + '.part')
    runtime_part = (layout.runtime
                    / (catalog.runtime_artifacts()[0].filename + '.part'))
    runtime_part.parent.mkdir(parents=True, exist_ok=True)
    runtime_part.write_bytes(b'package-partial')
    started = threading.Event()

    def install(self, *, accept_license=False, capabilities=None, reference=False, progress=None, cancel=None):
        part.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(b'partial')
        part.with_name(part.name + '.json').write_text('{}')
        started.set()
        while not (cancel is not None and cancel.is_set()):
            time.sleep(0.01)
        raise ComfyUICancelled()

    monkeypatch.setattr(installer, 'install', types.MethodType(install, installer))
    _deploy(engine, recipe, accept_license=True)
    assert started.wait(2)
    assert _stop(engine, recipe)['cancelled'] is True
    assert installer.status().partial_bytes == len(b'partial')
    assert asyncio.run(engine.deployment(recipe.id))['state'] == 'cancelled'

    result = asyncio.run(engine.perform(LocalAction(action='remove', framework=True)))
    assert result['partial_bytes'] == len(b'partial')
    assert result['runtime_partial_bytes'] == 0
    assert part.exists() and part.with_name(part.name + '.json').exists()
    assert not runtime_part.exists()
    assert complete.read_bytes() == b'complete'
    assert installer.interrupted_progress()['artifact'] == h3_lite.FRAME_MODEL.path
    record = asyncio.run(engine.deployment(recipe.id))
    assert record['state'] == 'cancelled'
    assert record['progress']['artifact'] == h3_lite.FRAME_MODEL.path


def test_parallel_framework_install_survives_deployment_cancel(tmp_path, monkeypatch):
    from opendirector.local_comfyui.installer import DownloadTransfer
    engine, _, _ = _runtime_engine(tmp_path, monkeypatch, 'h3')
    installer = engine.manager.installer
    monkeypatch.setattr(type(installer), 'platform_ok', True)
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: 100 * 1024 ** 3)
    monkeypatch.setattr('opendirector.local_comfyui.installer.require_space', lambda *args: None)
    ready = installer.layout.runtime / 'portable-ready'
    monkeypatch.setattr(installer, 'runtime_ready', lambda: ready.exists())
    monkeypatch.setattr(installer, 'env_ready', lambda: True)
    monkeypatch.setattr(installer, 'ensure_env', lambda: None)
    started = threading.Event()
    child_ready = tmp_path / 'child-ready'
    child_release = tmp_path / 'child-release'
    child_code = (
        'import pathlib, time\n'
        f'pathlib.Path({str(child_ready)!r}).write_text("ready")\n'
        'while True:\n'
        f'    if pathlib.Path({str(child_release)!r}).exists(): break\n'
        '    time.sleep(0.02)\n'
    )

    def source(self):
        transfer = DownloadTransfer('https://mirror.test/' + catalog.portable_artifact().filename)
        transfer.update(5, 10)
        self.transfer = transfer
        started.set()
        try:
            self._run([sys.executable, '-c', child_code])
            ready.parent.mkdir(parents=True, exist_ok=True)
            ready.write_text('ready', encoding='utf-8')
            return catalog.COMFYUI_VERSION
        finally:
            self.transfer = None

    monkeypatch.setattr(installer, 'ensure_source', types.MethodType(source, installer))
    engine.install_framework('comfyui-cuda')
    try:
        assert started.wait(2)
        deadline = time.monotonic() + 5
        while not child_ready.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert child_ready.exists()
        recipe = engine.recipes()[0]
        engine.begin_install(True, ['t2v'])
        deadline = time.monotonic() + 5
        state = {}
        while time.monotonic() < deadline:
            try:
                state = json.loads(installer.layout.state.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                state = {}
            if state.get('step') == 'source':
                break
            time.sleep(0.01)
        assert state.get('step') == 'source'
        live = asyncio.run(engine.deployment(recipe.id))
        assert live['state'] == 'downloading'
        assert (live.get('progress') or {}).get('artifact') != catalog.portable_artifact().filename
        assert _stop(engine, recipe)['cancelled'] is True
        engine.worker.join(5)
        preparing = engine.frameworks()[0]
        assert preparing['state'] == 'preparing' and preparing['error'] is None
        assert engine.runtime_failure is None
    finally:
        child_release.write_text('release', encoding='utf-8')
        if engine.runtime_worker is not None:
            engine.runtime_worker.join(5)
    assert not engine.runtime_installing
    framework = engine.frameworks()[0]
    assert framework['state'] == 'installed' and framework['error'] is None
    assert engine.runtime_failure is None
    recipe = engine.recipes()[0]
    record = asyncio.run(engine.deployment(recipe.id))
    assert record['state'] == 'cancelled'
    assert (record.get('progress') or {}).get('artifact') != catalog.portable_artifact().filename
    assert (record.get('progress') or {}).get('phase') != 'downloading_package'


def test_framework_install_rejected_while_deployment_active(tmp_path, monkeypatch):
    engine, _, _ = _runtime_engine(tmp_path, monkeypatch, 'moss')
    state = _state('active')
    _wire_install(engine, monkeypatch, state)
    recipe = engine.recipes()[0]
    _deploy(engine, recipe)
    assert state['started'].wait(2)
    assert engine.installing
    with pytest.raises(ProjectError) as blocked:
        engine.install_framework('comfyui-cuda')
    assert blocked.value.code == 'local_framework_busy'
    assert engine.runtime_worker is None and not engine.runtime_installing
    assert _stop(engine, recipe)['cancelled'] is True
    engine.worker.join(5)
def test_moss_isolated_cache_ignores_external_saved_hf_home_and_preserves_sentinel(tmp_path, monkeypatch):
    import json
    import os
    from pathlib import Path

    external_hf = tmp_path / 'external-hf'
    pref = Path(os.environ['APPDATA']) / 'OpenDirector' / '.opendirector-hf-home.json'
    pref.parent.mkdir(parents=True, exist_ok=True)
    pref.write_text(json.dumps(str(external_hf)), encoding='utf-8')
    installation.startup_choice.cache_clear()
    sentinel = external_hf / 'hub' / moss.ARTIFACTS[0].path
    sentinel.parent.mkdir(parents=True)
    sentinel.write_bytes(b'real-user-weight-sentinel')

    engine = engine_for(tmp_path)
    manager = engine.manager
    assert tmp_path.resolve() in manager.layout.models.resolve().parents
    assert manager.layout.models.resolve() != (external_hf / 'hub').resolve()

    async def probe(client, url, size, timeout):
        return 100

    monkeypatch.setattr(local_download_sources, 'artifact_probe', probe)
    installer = manager.installer
    monkeypatch.setattr(type(installer), 'platform_ok', True)
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: 100 * 1024 ** 3)
    monkeypatch.setattr(installer, 'runtime_ready', lambda: True)
    monkeypatch.setattr(installer, '_version', lambda: catalog.COMFYUI_VERSION)
    monkeypatch.setattr(installer, 'env_ready', lambda: True)
    monkeypatch.setattr(manager, 'check_cuda', lambda: None)
    manager.layout.source.mkdir(parents=True)
    (manager.layout.source / 'main.py').touch()
    content = b'moss-fixture'
    files = tuple(catalog.Artifact(a.path, len(content), hashlib.sha256(content).hexdigest())
                  for a in moss.ARTIFACTS)
    monkeypatch.setattr(moss, 'ARTIFACTS', files)
    monkeypatch.setattr(moss, 'LORA', files[-1])
    monkeypatch.setattr(moss.MemoryProfile, 'artifacts', property(lambda self: files))

    def download(client, url, destination, **kwargs):
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        return 'downloaded'

    monkeypatch.setattr('opendirector.local_comfyui.modelscope.download', download)
    monkeypatch.setattr(manager.supervisor, 'running', lambda: None)
    monkeypatch.setattr(manager.supervisor, 'start', lambda **kwargs: Running(77, manager.port, 0))
    monkeypatch.setattr(manager.supervisor, 'stop', lambda: True)
    monkeypatch.setattr(manager.supervisor, 'require_stopped', lambda: None)

    engines = LocalEngines(engine)
    asyncio.run(engines.execute(moss.RECIPE_ID, LocalAction(action='deploy', accept_license=True)))
    engine.worker.join(10)
    assert not engine.worker.is_alive()
    assert (manager.layout.models / files[0].path).read_bytes() == content
    asyncio.run(engines.execute(moss.RECIPE_ID, LocalAction(action='remove', deployment_id=moss.RECIPE_ID, models=True)))
    assert not (manager.layout.models / files[0].path).exists()
    assert sentinel.read_bytes() == b'real-user-weight-sentinel'
