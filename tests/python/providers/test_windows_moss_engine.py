import asyncio
import hashlib
import json
import logging
from pathlib import Path
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest

from opendirector import installation, local_download_sources, local_hardware
from opendirector.application.providers.local_engines import H3ImageEngine, H3LiteEngine, LocalAction, LocalEngines, MossEngine, QwenImageEngine
from opendirector.domain.projects import ProjectError
from opendirector.domain.providers.local_catalog import model_library
from opendirector.domain.providers.local_models import ERRORS, local_error
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.local_comfyui import catalog
from opendirector.local_comfyui.models import moss, qwen_image
from opendirector.local_comfyui.errors import ComfyUIError
from opendirector.local_comfyui.installer import ComfyUIInstaller
from opendirector.local_comfyui.models.h3_lite import H3LiteManager
from opendirector.local_comfyui.image_runtime import H3ImageManager, MossManager, QwenImageManager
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
    runtime = (engine.manager.layout.logs / 'runtime.log').read_text(encoding='utf-8')
    assert runtime.count('ERROR [local_h3_python]') == 1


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


def test_moss_weight_target_http_failure_maps_to_download(tmp_path, monkeypatch):
    engine = engine_for(tmp_path)
    installer = engine.manager.installer
    item = catalog.Artifact('diffusion_models/target-http-failure.safetensors', 4,
                            hashlib.sha256(b'data').hexdigest())
    monkeypatch.setattr(moss, 'hub_offline', lambda: True)
    monkeypatch.setattr(MossInstaller, 'platform_ok', True)
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: 100 * 1024 ** 3)
    monkeypatch.setattr(installer, 'runtime_ready', lambda: True)
    monkeypatch.setattr(installer, '_version', lambda: catalog.COMFYUI_VERSION)
    monkeypatch.setattr(installer, 'env_ready', lambda: True)
    installer.layout.source.mkdir(parents=True, exist_ok=True)
    (installer.layout.source / 'main.py').touch()
    monkeypatch.setattr(installer, 'model_files', lambda *args, **kwargs: [item])

    async def probe(*args, **kwargs):
        return 0.1

    monkeypatch.setattr(local_download_sources, 'artifact_probe', probe)
    attempts = []

    def handler(request):
        attempts.append((request.url.host, request.headers.get('range')))
        raise httpx.ConnectError('cannot resolve download target', request=request)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        installer._client = client
        engine.install(False)
    assert attempts
    assert engine.failure == 'local_model_download'
    state = json.loads(installer.layout.state.read_text(encoding='utf-8'))
    assert state['failureCode'] == 'local_model_download'
    record = asyncio.run(engine.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_download')
    logs = asyncio.run(LocalEngines(engine).logs(moss.RECIPE_ID, '', (), ''))
    assert any(row == ['error', 'ERROR [local_h3_download]']
               for part in logs['parts'] for row in part['rows'])


def test_moss_installer_classifies_raw_http_transfer_failure_as_download(tmp_path, monkeypatch):
    from opendirector.local_comfyui import modelscope

    installer = MossInstaller(tmp_path / 'moss')
    item = catalog.Artifact('model.bin', 4, hashlib.sha256(b'data').hexdigest())
    monkeypatch.setattr(installer, 'model_files', lambda *args, **kwargs: [item])
    monkeypatch.setattr(installer, 'artifact_route', lambda artifact: None)
    monkeypatch.setattr(installer, 'artifact_url', lambda artifact: 'https://modelscope.cn/model.bin')
    monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: 100 * 1024 ** 3)

    def fail_download(*args, **kwargs):
        raise httpx.ConnectError('connect failed')

    monkeypatch.setattr(modelscope, 'download', fail_download)
    with pytest.raises(ComfyUIError) as error:
        installer.ensure_models(capabilities=['accelerated'])
    assert error.value.code == 'local_h3_download'
    assert error.value.params['path'] == item.path


@pytest.mark.parametrize(('failure', 'expected'), [
    ('integrity', 'local_model_integrity'),
    ('disk', 'local_model_disk'),
])
def test_moss_accelerated_weight_failures_keep_their_cause(tmp_path, monkeypatch, failure, expected):
    engine = engine_for(tmp_path)
    manager = engine.manager
    installer = manager.installer
    content = b'good'
    item = catalog.Artifact('loras/accelerated.safetensors', len(content),
                            hashlib.sha256(content).hexdigest())
    monkeypatch.setattr(moss, 'LORA', item)
    monkeypatch.setattr(MossInstaller, 'platform_ok', True)
    monkeypatch.setattr(installer, 'check_device', lambda: gpu(24576))

    def status(**kwargs):
        return SimpleNamespace(installed=True, as_dict=lambda: {
            'installed': True, 'capabilities': {}, 'env_ready': True, 'weights_bytes': 1,
            'running': False, 'missing': [], 'root': str(installer.layout.root), 'platform_ok': True,
            'source_version': catalog.COMFYUI_VERSION, 'weights_ready': True, 'port': None, 'pid': None,
        })

    monkeypatch.setattr(installer, 'status', status)
    monkeypatch.setattr(manager, 'check_cuda', lambda: None)
    monkeypatch.setattr(manager.supervisor, 'running', lambda: None)
    monkeypatch.setattr(manager.supervisor, 'start',
                        lambda **kwargs: pytest.fail('started after accelerated weight failure'))
    if failure == 'integrity':
        async def probe(*args, **kwargs):
            return 0.1
        monkeypatch.setattr(local_download_sources, 'artifact_probe', probe)
        monkeypatch.setattr(moss, 'hub_offline', lambda: True)
        monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: 100 * 1024 ** 3)

        def handler(request):
            if request.headers['range'] == 'bytes=0-0':
                return httpx.Response(206, headers={'content-range': f'bytes 0-0/{len(content)}'},
                                      content=content[:1])
            return httpx.Response(206, content=b'bad!')

        client = httpx.Client(transport=httpx.MockTransport(handler))
    else:
        monkeypatch.setattr(local_hardware, 'disk_free_bytes', lambda _: 0)
        client = httpx.Client(transport=httpx.MockTransport(
            lambda request: pytest.fail('contacted a download source before the disk check')))
    with client:
        installer._client = client
        with pytest.raises(ProjectError) as caught:
            asyncio.run(engine.execute(
                engine.recipes()[0],
                LocalAction(action='start', deployment_id=moss.RECIPE_ID, accelerated=True)))
    assert caught.value.code == expected
    assert engine.failure == expected
    state = json.loads(installer.layout.state.read_text(encoding='utf-8'))
    assert state['failureCode'] == expected
    record = asyncio.run(engine.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', expected)
    assert not (installer.layout.models / item.path).exists()


PHASE_FAILURES = [
    ('local_h3_space', 'local_model_disk'),
    ('local_h3_python', 'local_model_runtime'),
    ('local_model_python', 'local_model_runtime'),
    ('local_h3_source', 'local_model_runtime'),
    ('local_h3_download', 'local_model_download'),
    ('local_h3_integrity', 'local_model_integrity'),
]


def h3_engine_for(tmp_path):
    host = SimpleNamespace(device={'platform': 'Windows', 'arch': 'AMD64'},
                           configs=ModelConfigs(tmp_path), busy=lambda _: False)
    return H3LiteEngine(H3LiteManager(tmp_path / 'h3'), host)


def local_h3_failure(code):
    params = {
        'local_h3_space': {'needed': '12'},
        'local_h3_python': {'detail': 'exit 1'},
        'local_model_python': {'detail': 'exit 1'},
        'local_h3_source': {'detail': 'archive'},
        'local_h3_download': {'path': 'weights.bin'},
        'local_h3_integrity': {'path': 'weights.bin'},
    }[code]
    return ComfyUIError(code, **params)


def assert_start_failure_logs(engine, recipe, raw):
    logs = asyncio.run(LocalEngines(engine).logs(recipe, '', (), ''))
    assert [part['phase'] for part in logs['parts']] == ['start']
    assert logs['parts'][0]['file'] == 'comfyui.log'
    assert ['error', f'ERROR [{raw}]'] in logs['parts'][0]['rows']
    runtime = (engine.manager.layout.logs / 'runtime.log').read_text(encoding='utf-8')
    assert runtime.count(f'ERROR [{raw}]') == 1


def assert_failure_logs(engine, recipe, expected, raw):
    logs = asyncio.run(LocalEngines(engine).logs(recipe, '', (), ''))
    assert logs['options'][0]['error'] == expected
    assert any(row == ['error', f'ERROR [{raw}]']
               for part in logs['parts'] for row in part['rows'])
    runtime = (engine.manager.layout.logs / 'runtime.log').read_text(encoding='utf-8')
    assert f'ERROR [{raw}]' in runtime


@pytest.mark.parametrize(('raw', 'expected'), PHASE_FAILURES)
def test_h3_install_failures_map_persist_and_survive_reopen(tmp_path, monkeypatch, raw, expected):
    engine = h3_engine_for(tmp_path)

    def fail(self, **kwargs):
        raise local_h3_failure(raw)

    monkeypatch.setattr(ComfyUIInstaller, 'install', fail)
    engine.begin_install(True, [])
    engine.worker.join(5)
    assert not engine.installing
    assert engine.failure == expected
    state = json.loads(engine.manager.layout.state.read_text(encoding='utf-8'))
    assert state['failureCode'] == expected
    assert_failure_logs(engine, 'comfyui-h3-lite', expected, raw)
    record = asyncio.run(engine.deployment('comfyui-h3-lite'))
    assert (record['state'], record['errorCode']) == ('failed', expected)
    inventory = asyncio.run(LocalEngines(engine).inventory())
    listed = next(item for item in inventory['deployments'] if item['recipeId'] == 'comfyui-h3-lite')
    assert (listed['state'], listed['errorCode']) == ('failed', expected)

    reopened = h3_engine_for(tmp_path)
    record = asyncio.run(reopened.deployment('comfyui-h3-lite'))
    assert (record['state'], record['errorCode']) == ('failed', expected)
    assert_failure_logs(reopened, 'comfyui-h3-lite', expected, raw)


@pytest.mark.parametrize(('error', 'raw'), [
    (OSError('cannot save model config'), 'OSError'),
    (ProjectError('本地 H3 运行时尚未安装。', 409, code='local_h3_not_installed'),
     'local_h3_not_installed'),
])
def test_h3_register_failure_marks_register_stage_and_persists(tmp_path, monkeypatch, error, raw):
    engine = h3_engine_for(tmp_path)
    monkeypatch.setattr(ComfyUIInstaller, 'install', lambda self, **kwargs: None)

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(engine, 'register_connection', fail)
    engine.begin_install(True, [])
    engine.worker.join(5)
    assert engine.failure == 'local_model_register'
    logs = asyncio.run(LocalEngines(engine).logs('comfyui-h3-lite', '', (), ''))
    assert [part['phase'] for part in logs['parts']] == ['environment', 'register']
    assert ['error', f'ERROR [{raw}]'] in logs['parts'][1]['rows']
    assert logs['options'][0]['error'] == 'local_model_register'
    assert_failure_logs(engine, 'comfyui-h3-lite', 'local_model_register', raw)
    record = asyncio.run(engine.deployment('comfyui-h3-lite'))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_register')

    reopened = h3_engine_for(tmp_path)
    record = asyncio.run(reopened.deployment('comfyui-h3-lite'))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_register')


@pytest.mark.parametrize(('raw', 'expected'), PHASE_FAILURES)
def test_moss_install_failures_map_persist_and_survive_reopen(tmp_path, monkeypatch, raw, expected):
    engine = engine_for(tmp_path)

    def fail(self, **kwargs):
        raise local_h3_failure(raw)

    monkeypatch.setattr(ComfyUIInstaller, 'install', fail)
    engine.install(False)
    assert engine.failure == expected
    state = json.loads(engine.manager.layout.state.read_text(encoding='utf-8'))
    assert state['failureCode'] == expected
    assert_failure_logs(engine, moss.RECIPE_ID, expected, raw)
    record = asyncio.run(engine.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', expected)
    inventory = asyncio.run(LocalEngines(engine).inventory())
    listed = next(item for item in inventory['deployments'] if item['recipeId'] == moss.RECIPE_ID)
    assert (listed['state'], listed['errorCode']) == ('failed', expected)

    reopened = engine_for(tmp_path)
    record = asyncio.run(reopened.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', expected)
    assert_failure_logs(reopened, moss.RECIPE_ID, expected, raw)


def image_engine_for(tmp_path):
    host = SimpleNamespace(device={'platform': 'Windows', 'arch': 'AMD64'},
                           configs=ModelConfigs(tmp_path), busy=lambda _: False)
    return H3ImageEngine(H3ImageManager(tmp_path / 'image'), host)


@pytest.mark.parametrize(('raw', 'expected'), PHASE_FAILURES)
def test_h3_image_install_failures_map_persist_and_survive_reopen(tmp_path, monkeypatch, raw, expected):
    engine = image_engine_for(tmp_path)
    recipe = engine.recipes()[0].id

    def fail(self, **kwargs):
        raise local_h3_failure(raw)

    monkeypatch.setattr(ComfyUIInstaller, 'install', fail)
    engine.install(False)
    assert engine.failure == expected
    state = json.loads(engine.manager.layout.state.read_text(encoding='utf-8'))
    assert state['failureCode'] == expected
    assert_failure_logs(engine, recipe, expected, raw)
    record = asyncio.run(engine.deployment(recipe))
    assert (record['state'], record['errorCode']) == ('failed', expected)

    reopened = image_engine_for(tmp_path)
    record = asyncio.run(reopened.deployment(recipe))
    assert (record['state'], record['errorCode']) == ('failed', expected)
    assert_failure_logs(reopened, recipe, expected, raw)


@pytest.mark.parametrize(('error', 'raw'), [
    (OSError('cannot save model config'), 'OSError'),
    (ProjectError('本地模型尚未运行。', 409, code='local_model_stopped'), 'local_model_stopped'),
])
def test_moss_register_failure_marks_register_stage_and_persists(tmp_path, monkeypatch, error, raw):
    engine = engine_for(tmp_path)
    monkeypatch.setattr(ComfyUIInstaller, 'install', lambda self, **kwargs: None)
    monkeypatch.setattr(MossManager, 'start', lambda self, accelerated=None: Running(1, 18288, 0))
    monkeypatch.setattr(MossManager, 'stop', lambda self: False)

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(engine, 'register_connection', fail)
    engine.install(False)
    assert engine.failure == 'local_model_register'
    logs = asyncio.run(LocalEngines(engine).logs(moss.RECIPE_ID, '', (), ''))
    assert [part['phase'] for part in logs['parts']] == ['environment', 'start', 'service', 'register']
    assert ['error', f'ERROR [{raw}]'] in logs['parts'][-1]['rows']
    assert logs['options'][0]['error'] == 'local_model_register'
    assert_failure_logs(engine, moss.RECIPE_ID, 'local_model_register', raw)
    record = asyncio.run(engine.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_register')

    reopened = engine_for(tmp_path)
    record = asyncio.run(reopened.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_register')


@pytest.mark.parametrize('kind', ['h3', 'moss'])
def test_unknown_install_failure_falls_back_to_runtime(tmp_path, monkeypatch, kind):
    engine = h3_engine_for(tmp_path) if kind == 'h3' else engine_for(tmp_path)
    recipe = 'comfyui-h3-lite' if kind == 'h3' else moss.RECIPE_ID

    def fail(self, **kwargs):
        raise RuntimeError('unexpected installer failure')

    monkeypatch.setattr(ComfyUIInstaller, 'install', fail)
    if kind == 'h3':
        engine.begin_install(True, [])
        engine.worker.join(5)
    else:
        engine.install(False)
    assert engine.failure == 'local_model_runtime'
    assert_failure_logs(engine, recipe, 'local_model_runtime', 'RuntimeError')


def test_h3_new_deployment_clears_failure_at_start_and_after_success(tmp_path, monkeypatch):
    engine = h3_engine_for(tmp_path)
    engine.manager.layout.ensure()
    engine.manager.layout.state.write_text(json.dumps({'enabledCapabilities': ['t2v'], 'memoryProfile': 'bf16'}),
                                          encoding='utf-8')
    monkeypatch.setattr(ComfyUIInstaller, 'install', lambda self, **kwargs: (_ for _ in ()).throw(
        local_h3_failure('local_h3_space')))
    engine.begin_install(True, [])
    engine.worker.join(5)
    assert engine._stored_failure() == 'local_model_disk'
    state = json.loads(engine.manager.layout.state.read_text(encoding='utf-8'))
    assert state['enabledCapabilities'] == ['t2v'] and state['memoryProfile'] == 'bf16'
    started, release = threading.Event(), threading.Event()

    def install(self, **kwargs):
        started.set()
        assert release.wait(5)

    monkeypatch.setattr(ComfyUIInstaller, 'install', install)
    monkeypatch.setattr(engine, 'register_connection', lambda *args: {})
    engine.begin_install(True, [])
    assert started.wait(1)
    assert engine.failure is None and engine._stored_failure() is None
    engine._set_failure('local_model_disk')
    release.set()
    engine.worker.join(5)
    assert engine.failure is None and engine._stored_failure() is None


def test_moss_new_deployment_clears_failure_at_start_and_after_success(tmp_path, monkeypatch):
    engine = engine_for(tmp_path)
    monkeypatch.setattr(ComfyUIInstaller, 'install', lambda self, **kwargs: (_ for _ in ()).throw(
        local_h3_failure('local_h3_space')))
    engine.install(False)
    assert engine._stored_failure() == 'local_model_disk'
    started, release = threading.Event(), threading.Event()

    def install(self, **kwargs):
        started.set()
        assert release.wait(5)

    monkeypatch.setattr(ComfyUIInstaller, 'install', install)
    monkeypatch.setattr(engine.manager.supervisor, 'running', lambda: None)
    monkeypatch.setattr(engine.manager.installer, 'select_profile', lambda: None)
    monkeypatch.setattr(MossManager, 'start', lambda self, accelerated=None: Running(1, 18288, 0))
    monkeypatch.setattr(MossManager, 'stop', lambda self: False)
    monkeypatch.setattr(engine, 'register_connection', lambda *args: {})
    asyncio.run(engine.execute(engine.recipes()[0], LocalAction(action='deploy')))
    assert started.wait(1)
    assert engine.failure is None and engine._stored_failure() is None
    engine._set_failure('local_model_disk')
    release.set()
    engine.worker.join(5)
    assert engine.failure is None and engine._stored_failure() is None


def test_local_model_failure_copy_is_specific_and_does_not_suggest_resume():
    for code in ('local_model_integrity', 'local_model_register'):
        chinese, english = ERRORS[code]
        assert chinese and english
    zh_integrity, en_integrity = ERRORS['local_model_integrity']
    assert '续传' not in zh_integrity and '继续已有下载' not in zh_integrity
    assert 'resume' not in en_integrity.lower()
    assert '校验失败' in zh_integrity and 'verification' in en_integrity.lower()
    zh_register, en_register = ERRORS['local_model_register']
    assert '配置' in zh_register and 'configuration' in en_register.lower()


@pytest.mark.parametrize('action', ['start', 'restart'])
def test_h3_start_register_failure_persists_and_success_clears(tmp_path, monkeypatch, action):
    engine = h3_engine_for(tmp_path)
    stops = []
    monkeypatch.setattr(engine.manager, 'start', lambda: Running(1, 18188, 0))
    monkeypatch.setattr(engine.manager, 'stop', lambda: stops.append(True) or True)

    def fail(*args, **kwargs):
        raise OSError('cannot save model config')

    monkeypatch.setattr(engine, 'register_connection', fail)
    with pytest.raises(ProjectError) as caught:
        asyncio.run(engine.execute(engine.recipes()[0], LocalAction(action=action, deployment_id='comfyui-h3-lite')))
    assert caught.value.code == 'local_model_register'
    assert stops
    assert engine.failure == 'local_model_register'
    logs = asyncio.run(LocalEngines(engine).logs('comfyui-h3-lite', '', (), ''))
    assert [part['phase'] for part in logs['parts']][-1] == 'register'
    assert ['error', 'ERROR [OSError]'] in logs['parts'][-1]['rows']
    assert logs['options'][0]['error'] == 'local_model_register'
    record = asyncio.run(engine.deployment('comfyui-h3-lite'))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_register')

    reopened = h3_engine_for(tmp_path)
    record = asyncio.run(reopened.deployment('comfyui-h3-lite'))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_register')
    assert reopened._stored_failure() == 'local_model_register'
    monkeypatch.setattr(reopened.manager, 'start', lambda: Running(1, 18188, 0))
    monkeypatch.setattr(reopened.manager, 'stop', lambda: True)
    monkeypatch.setattr(reopened, 'register_connection', lambda *args: {})
    asyncio.run(reopened.execute(reopened.recipes()[0], LocalAction(action=action, deployment_id='comfyui-h3-lite')))
    assert reopened.failure is None and reopened._stored_failure() is None


@pytest.mark.parametrize('action', ['start', 'restart'])
def test_moss_start_register_failure_persists_and_success_clears(tmp_path, monkeypatch, action):
    engine = engine_for(tmp_path)
    stops = []
    monkeypatch.setattr(MossManager, 'start', lambda self, accelerated=None: Running(1, 18288, 0))
    monkeypatch.setattr(MossManager, 'stop', lambda self: stops.append(True) or False)

    def fail(*args, **kwargs):
        raise OSError('cannot save model config')

    monkeypatch.setattr(engine, 'register_connection', fail)
    command = LocalAction(action=action, deployment_id=moss.RECIPE_ID)
    with pytest.raises(ProjectError) as caught:
        asyncio.run(engine.execute(engine.recipes()[0], command))
    assert caught.value.code == 'local_model_register'
    assert stops
    assert engine.failure == 'local_model_register'
    logs = asyncio.run(LocalEngines(engine).logs(moss.RECIPE_ID, '', (), ''))
    assert [part['phase'] for part in logs['parts']][-1] == 'register'
    assert ['error', 'ERROR [OSError]'] in logs['parts'][-1]['rows']
    assert logs['options'][0]['error'] == 'local_model_register'
    record = asyncio.run(engine.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_register')

    reopened = engine_for(tmp_path)
    record = asyncio.run(reopened.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_register')
    assert reopened._stored_failure() == 'local_model_register'
    monkeypatch.setattr(MossManager, 'start', lambda self, accelerated=None: Running(1, 18288, 0))
    monkeypatch.setattr(MossManager, 'stop', lambda self: False)
    monkeypatch.setattr(reopened, 'register_connection', lambda *args: {})
    asyncio.run(reopened.execute(reopened.recipes()[0],
                                LocalAction(action=action, deployment_id=moss.RECIPE_ID)))
    assert reopened.failure is None and reopened._stored_failure() is None


def test_h3_busy_after_start_is_not_misclassified_as_register_failure(tmp_path, monkeypatch):
    engine = h3_engine_for(tmp_path)
    checks = []

    def check_idle():
        checks.append(True)
        if len(checks) >= 2:
            raise local_error('local_model_busy')

    monkeypatch.setattr(engine, 'check_idle', check_idle)
    monkeypatch.setattr(engine.manager, 'start', lambda: Running(1, 18188, 0))
    monkeypatch.setattr(engine.manager, 'stop', lambda: True)
    with pytest.raises(ProjectError) as caught:
        asyncio.run(engine.execute(engine.recipes()[0], LocalAction(action='start', deployment_id='comfyui-h3-lite')))
    assert caught.value.code == 'local_model_busy'
    assert len(checks) == 2
    assert engine.failure is None and engine._stored_failure() is None
    logs = asyncio.run(LocalEngines(engine).logs('comfyui-h3-lite', '', (), ''))
    assert 'register' not in [part['phase'] for part in logs['parts']]
    assert logs['options'][0]['error'] == 'local_model_busy'


@pytest.mark.parametrize('action', ['start', 'restart'])
def test_h3_start_failure_persists_and_success_clears(tmp_path, monkeypatch, action):
    engine = h3_engine_for(tmp_path)
    monkeypatch.setattr(engine.manager, 'stop', lambda: True)

    def fail_start():
        raise ComfyUIError('local_h3_start', detail='launch failed')

    monkeypatch.setattr(engine.manager, 'start', fail_start)
    with pytest.raises(ProjectError) as caught:
        asyncio.run(engine.execute(engine.recipes()[0], LocalAction(action=action, deployment_id='comfyui-h3-lite')))
    assert caught.value.code == 'local_model_start'
    assert engine.failure == 'local_model_start'
    logs = asyncio.run(LocalEngines(engine).logs('comfyui-h3-lite', '', (), ''))
    assert logs['options'][0]['error'] == 'local_model_start'
    assert_start_failure_logs(engine, 'comfyui-h3-lite', 'local_h3_start')
    record = asyncio.run(engine.deployment('comfyui-h3-lite'))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_start')

    reopened = h3_engine_for(tmp_path)
    record = asyncio.run(reopened.deployment('comfyui-h3-lite'))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_start')
    assert reopened._stored_failure() == 'local_model_start'
    assert_start_failure_logs(reopened, 'comfyui-h3-lite', 'local_h3_start')
    monkeypatch.setattr(reopened.manager, 'start', lambda: Running(1, 18188, 0))
    monkeypatch.setattr(reopened.manager, 'stop', lambda: True)
    monkeypatch.setattr(reopened, 'register_connection', lambda *args: {})
    asyncio.run(reopened.execute(reopened.recipes()[0], LocalAction(action=action, deployment_id='comfyui-h3-lite')))
    assert reopened.failure is None and reopened._stored_failure() is None


@pytest.mark.parametrize('action', ['start', 'restart'])
def test_moss_start_failure_persists_and_success_clears(tmp_path, monkeypatch, action):
    engine = engine_for(tmp_path)
    monkeypatch.setattr(MossManager, 'stop', lambda self: False)

    def fail_start(self, accelerated=None):
        raise ComfyUIError('local_h3_start', detail='launch failed')

    monkeypatch.setattr(MossManager, 'start', fail_start)
    command = LocalAction(action=action, deployment_id=moss.RECIPE_ID)
    with pytest.raises(ProjectError) as caught:
        asyncio.run(engine.execute(engine.recipes()[0], command))
    assert caught.value.code == 'local_model_start'
    assert engine.failure == 'local_model_start'
    logs = asyncio.run(LocalEngines(engine).logs(moss.RECIPE_ID, '', (), ''))
    assert logs['options'][0]['error'] == 'local_model_start'
    assert_start_failure_logs(engine, moss.RECIPE_ID, 'local_h3_start')
    record = asyncio.run(engine.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_start')

    reopened = engine_for(tmp_path)
    record = asyncio.run(reopened.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_start')
    assert reopened._stored_failure() == 'local_model_start'
    assert_start_failure_logs(reopened, moss.RECIPE_ID, 'local_h3_start')
    monkeypatch.setattr(MossManager, 'start', lambda self, accelerated=None: Running(1, 18288, 0))
    monkeypatch.setattr(MossManager, 'stop', lambda self: False)
    monkeypatch.setattr(reopened, 'register_connection', lambda *args: {})
    asyncio.run(reopened.execute(reopened.recipes()[0],
                                LocalAction(action=action, deployment_id=moss.RECIPE_ID)))
    assert reopened.failure is None and reopened._stored_failure() is None


@pytest.mark.parametrize('error', [
    ComfyUIError('local_model_busy'),
    ProjectError('此本地模型正在执行任务，请等待任务完成后再停止。', 409, code='local_model_busy'),
], ids=['local-h3-busy', 'project-busy'])
def test_h3_start_busy_does_not_persist_failure(tmp_path, monkeypatch, error):
    engine = h3_engine_for(tmp_path)
    monkeypatch.setattr(engine.manager, 'stop', lambda: True)

    def fail_start():
        raise error

    monkeypatch.setattr(engine.manager, 'start', fail_start)
    with pytest.raises(ProjectError) as caught:
        asyncio.run(engine.execute(engine.recipes()[0], LocalAction(action='start', deployment_id='comfyui-h3-lite')))
    assert caught.value.code == 'local_model_busy'
    assert engine.failure is None and engine._stored_failure() is None
    logs = asyncio.run(LocalEngines(engine).logs('comfyui-h3-lite', '', (), ''))
    assert logs['options'][0]['error'] == 'local_model_busy'


def test_h3_stop_clears_persisted_failure_and_busy_stop_preserves_it(tmp_path, monkeypatch):
    engine = h3_engine_for(tmp_path)
    engine._set_failure('local_model_disk')
    reopened = h3_engine_for(tmp_path)
    assert (reopened.failure, reopened._stored_failure()) == ('local_model_disk', 'local_model_disk')
    monkeypatch.setattr(reopened.manager, 'stop', lambda: True)
    monkeypatch.setattr(reopened, 'check_idle', lambda: (_ for _ in ()).throw(local_error('local_model_busy')))
    command = LocalAction(action='stop', deployment_id='comfyui-h3-lite')
    with pytest.raises(ProjectError) as caught:
        asyncio.run(reopened.execute(reopened.recipes()[0], command))
    assert caught.value.code == 'local_model_busy'
    assert (reopened.failure, reopened._stored_failure()) == ('local_model_disk', 'local_model_disk')
    state = json.loads(reopened.manager.layout.state.read_text(encoding='utf-8'))
    assert state['failureCode'] == 'local_model_disk'

    monkeypatch.setattr(reopened, 'check_idle', lambda: None)
    asyncio.run(reopened.execute(reopened.recipes()[0], command))
    assert reopened.failure is None and reopened._stored_failure() is None
    state = json.loads(reopened.manager.layout.state.read_text(encoding='utf-8'))
    assert 'failureCode' not in state


@pytest.mark.parametrize('action', ['start', 'restart'])
def test_h3_start_restart_clears_prior_persisted_failure_before_attempt(tmp_path, monkeypatch, action):
    engine = h3_engine_for(tmp_path)
    engine._set_failure('local_model_disk')
    reopened = h3_engine_for(tmp_path)
    assert (reopened.failure, reopened._stored_failure()) == ('local_model_disk', 'local_model_disk')
    observed = []

    def start():
        observed.append((reopened.failure, reopened._stored_failure()))
        return Running(1, 18188, 0)

    monkeypatch.setattr(reopened.manager, 'start', start)
    monkeypatch.setattr(reopened.manager, 'stop', lambda: True)
    monkeypatch.setattr(reopened, 'register_connection', lambda *args: {})
    asyncio.run(reopened.execute(reopened.recipes()[0],
                                 LocalAction(action=action, deployment_id='comfyui-h3-lite')))
    assert observed == [(None, None)]
    assert reopened.failure is None and reopened._stored_failure() is None


@pytest.mark.parametrize('action', ['start', 'restart'])
def test_h3_start_failure_replaces_prior_persisted_failure(tmp_path, monkeypatch, action):
    engine = h3_engine_for(tmp_path)
    engine._set_failure('local_model_disk')
    reopened = h3_engine_for(tmp_path)
    observed = []

    def fail_start():
        observed.append((reopened.failure, reopened._stored_failure()))
        raise ComfyUIError('local_h3_start', detail='launch failed')

    monkeypatch.setattr(reopened.manager, 'stop', lambda: True)
    monkeypatch.setattr(reopened.manager, 'start', fail_start)
    with pytest.raises(ProjectError) as caught:
        asyncio.run(reopened.execute(reopened.recipes()[0],
                                     LocalAction(action=action, deployment_id='comfyui-h3-lite')))
    assert caught.value.code == 'local_model_start'
    assert observed == [(None, None)]
    assert reopened.failure == 'local_model_start'
    assert reopened._stored_failure() == 'local_model_start'


@pytest.mark.parametrize('action', ['start', 'restart'])
@pytest.mark.parametrize('error', [
    ComfyUIError('local_model_busy'),
    ProjectError('此本地模型正在执行任务，请等待任务完成后再停止。', 409, code='local_model_busy'),
], ids=['local-h3-busy', 'project-busy'])
def test_h3_start_busy_after_prior_failure_clears_stale_error(tmp_path, monkeypatch, action, error):
    engine = h3_engine_for(tmp_path)
    engine._set_failure('local_model_disk')
    reopened = h3_engine_for(tmp_path)
    assert (reopened.failure, reopened._stored_failure()) == ('local_model_disk', 'local_model_disk')

    def fail_start():
        raise error

    monkeypatch.setattr(reopened.manager, 'stop', lambda: True)
    monkeypatch.setattr(reopened.manager, 'start', fail_start)
    with pytest.raises(ProjectError) as caught:
        asyncio.run(reopened.execute(reopened.recipes()[0],
                                     LocalAction(action=action, deployment_id='comfyui-h3-lite')))
    assert caught.value.code == 'local_model_busy'
    assert reopened.failure is None and reopened._stored_failure() is None
    state = json.loads(reopened.manager.layout.state.read_text(encoding='utf-8'))
    assert state.get('failureCode') is None
    logs = asyncio.run(LocalEngines(reopened).logs('comfyui-h3-lite', '', (), ''))
    assert logs['options'][0]['error'] == 'local_model_busy'


@pytest.mark.parametrize('error', [
    ComfyUIError('local_model_busy'),
    ProjectError('此本地模型正在执行任务，请等待任务完成后再停止。', 409, code='local_model_busy'),
], ids=['local-h3-busy', 'project-busy'])
def test_moss_start_busy_does_not_persist_failure(tmp_path, monkeypatch, error):
    engine = engine_for(tmp_path)
    monkeypatch.setattr(MossManager, 'stop', lambda self: False)

    def fail_start(self, accelerated=None):
        raise error

    monkeypatch.setattr(MossManager, 'start', fail_start)
    with pytest.raises(ProjectError) as caught:
        asyncio.run(engine.execute(engine.recipes()[0],
                                   LocalAction(action='start', deployment_id=moss.RECIPE_ID)))
    assert caught.value.code == 'local_model_busy'
    assert engine.failure is None and engine._stored_failure() is None
    logs = asyncio.run(LocalEngines(engine).logs(moss.RECIPE_ID, '', (), ''))
    assert logs['options'][0]['error'] == 'local_model_busy'


@pytest.mark.parametrize('action', ['start', 'restart'])
@pytest.mark.parametrize('code', ['local_model_download', 'local_moss_cuda'])
def test_moss_start_preserves_actionable_failure(tmp_path, monkeypatch, action, code):
    engine = engine_for(tmp_path)
    monkeypatch.setattr(MossManager, 'stop', lambda self: False)

    def fail_start(self, accelerated=None):
        raise local_error(code)

    monkeypatch.setattr(MossManager, 'start', fail_start)
    command = LocalAction(action=action, deployment_id=moss.RECIPE_ID)
    with pytest.raises(ProjectError) as caught:
        asyncio.run(engine.execute(engine.recipes()[0], command))
    assert caught.value.code == code
    assert engine.failure == code
    logs = asyncio.run(LocalEngines(engine).logs(moss.RECIPE_ID, '', (), ''))
    assert logs['options'][0]['error'] == code
    assert_start_failure_logs(engine, moss.RECIPE_ID, code)
    record = asyncio.run(engine.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', code)
    inventory = asyncio.run(LocalEngines(engine).inventory())
    listed = next(item for item in inventory['deployments'] if item['recipeId'] == moss.RECIPE_ID)
    assert listed['errorCode'] == code

    reopened = engine_for(tmp_path)
    record = asyncio.run(reopened.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', code)
    assert reopened._stored_failure() == code
    assert_start_failure_logs(reopened, moss.RECIPE_ID, code)


@pytest.mark.parametrize('action', ['start', 'restart'])
def test_moss_start_state_failure_persists_and_success_clears(tmp_path, monkeypatch, action):
    engine = engine_for(tmp_path)
    monkeypatch.setattr(MossManager, 'stop', lambda self: False)

    def fail_start(self, accelerated=None):
        raise local_error('local_model_state')

    monkeypatch.setattr(MossManager, 'start', fail_start)
    command = LocalAction(action=action, deployment_id=moss.RECIPE_ID)
    with pytest.raises(ProjectError) as caught:
        asyncio.run(engine.execute(engine.recipes()[0], command))
    assert caught.value.code == 'local_model_state'
    assert engine.failure == 'local_model_state'
    logs = asyncio.run(LocalEngines(engine).logs(moss.RECIPE_ID, '', (), ''))
    assert logs['options'][0]['error'] == 'local_model_state'
    assert_start_failure_logs(engine, moss.RECIPE_ID, 'local_model_state')
    record = asyncio.run(engine.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_state')
    inventory = asyncio.run(LocalEngines(engine).inventory())
    listed = next(item for item in inventory['deployments'] if item['recipeId'] == moss.RECIPE_ID)
    assert listed['errorCode'] == 'local_model_state'

    reopened = engine_for(tmp_path)
    record = asyncio.run(reopened.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_state')
    assert reopened._stored_failure() == 'local_model_state'
    assert_start_failure_logs(reopened, moss.RECIPE_ID, 'local_model_state')
    monkeypatch.setattr(MossManager, 'start', lambda self, accelerated=None: Running(1, 18288, 0))
    monkeypatch.setattr(MossManager, 'stop', lambda self: False)
    monkeypatch.setattr(reopened, 'register_connection', lambda *args: {})
    asyncio.run(reopened.execute(reopened.recipes()[0],
                                LocalAction(action=action, deployment_id=moss.RECIPE_ID)))
    assert reopened.failure is None and reopened._stored_failure() is None


def test_moss_start_state_failure_keeps_logs_when_failure_state_cannot_persist(tmp_path, monkeypatch, caplog):
    engine = engine_for(tmp_path)
    engine.manager.layout.ensure()
    engine.manager.layout.state.mkdir()
    monkeypatch.setattr(MossManager, 'stop', lambda self: False)

    def fail_start(self, accelerated=None):
        raise local_error('local_model_state')

    monkeypatch.setattr(MossManager, 'start', fail_start)
    with caplog.at_level(logging.WARNING, logger='opendirector.application.providers.local_engines'):
        with pytest.raises(ProjectError) as caught:
            asyncio.run(engine.execute(engine.recipes()[0],
                                       LocalAction(action='start', deployment_id=moss.RECIPE_ID)))
    assert caught.value.code == 'local_model_state'
    assert engine.failure == 'local_model_state'
    assert 'Unable to update local model failure state' in caplog.text
    logs = asyncio.run(LocalEngines(engine).logs(moss.RECIPE_ID, '', (), ''))
    assert logs['options'][0]['error'] == 'local_model_state'
    assert_start_failure_logs(engine, moss.RECIPE_ID, 'local_model_state')
    record = asyncio.run(engine.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_state')

    reopened = engine_for(tmp_path)
    assert reopened.failure is None and reopened._stored_failure() is None
    assert asyncio.run(reopened.deployment(moss.RECIPE_ID)) is None
    logs = asyncio.run(LocalEngines(reopened).logs(moss.RECIPE_ID, '', (), ''))
    assert logs['options'][0]['error'] == 'local_model_state'
    assert_start_failure_logs(reopened, moss.RECIPE_ID, 'local_model_state')


@pytest.mark.parametrize('payload', [
    b'{not json',
    b'["enabledCapabilities"]',
    b'"local-models"',
    b'\xff\xfe\x00',
])
def test_moss_failure_state_write_preserves_unreadable_metadata(tmp_path, monkeypatch, caplog, payload):
    engine = engine_for(tmp_path)
    layout = engine.manager.layout
    layout.ensure()
    layout.state.write_bytes(payload)
    monkeypatch.setattr(MossManager, 'stop', lambda self: False)

    def fail_start(self, accelerated=None):
        raise local_error('local_model_state')

    monkeypatch.setattr(MossManager, 'start', fail_start)
    with caplog.at_level(logging.WARNING, logger='opendirector.application.providers.local_engines'):
        with pytest.raises(ProjectError) as caught:
            asyncio.run(engine.execute(engine.recipes()[0],
                                       LocalAction(action='start', deployment_id=moss.RECIPE_ID)))
    assert caught.value.code == 'local_model_state'
    assert engine.failure == 'local_model_state'
    assert layout.state.read_bytes() == payload
    assert 'Unable to update local model failure state; original file kept' in caplog.text
    logs = asyncio.run(LocalEngines(engine).logs(moss.RECIPE_ID, '', (), ''))
    assert logs['options'][0]['error'] == 'local_model_state'
    assert_start_failure_logs(engine, moss.RECIPE_ID, 'local_model_state')
    record = asyncio.run(engine.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_state')

    reopened = engine_for(tmp_path)
    assert reopened.failure is None and reopened._stored_failure() is None
    assert asyncio.run(reopened.deployment(moss.RECIPE_ID)) is None
    assert layout.state.read_bytes() == payload

    with caplog.at_level(logging.WARNING, logger='opendirector.application.providers.local_engines'):
        engine._clear_failure()
    assert engine.failure is None
    assert layout.state.read_bytes() == payload
    assert 'Unable to update local model failure state; original file kept' in caplog.text


@pytest.mark.parametrize('payload', [
    b'{"enabledCapabilities": "t2v"}',
    b'{"enabledCapabilities": ["t2v", 1]}',
])
@pytest.mark.parametrize('action', ['start', 'deploy'])
def test_moss_failure_preserves_invalid_capability_state(tmp_path, monkeypatch, caplog, action, payload):
    engine = engine_for(tmp_path)
    layout = engine.manager.layout
    layout.ensure()
    layout.state.write_bytes(payload)
    recipe = engine.recipes()[0]
    if action == 'start':
        monkeypatch.setattr(MossManager, 'stop', lambda self: False)

        def fail_start(self, accelerated=None):
            raise local_error('local_model_state')

        monkeypatch.setattr(MossManager, 'start', fail_start)
        expected = 'local_model_state'
    else:
        monkeypatch.setattr(MossInstaller, 'platform_ok', True)

        def fail_install(self, **kwargs):
            raise local_h3_failure('local_h3_download')

        monkeypatch.setattr(ComfyUIInstaller, 'install', fail_install)
        expected = 'local_model_download'
    with caplog.at_level(logging.WARNING, logger='opendirector.application.providers.local_engines'):
        if action == 'start':
            with pytest.raises(ProjectError) as caught:
                asyncio.run(engine.execute(recipe,
                                           LocalAction(action='start', deployment_id=moss.RECIPE_ID)))
            assert caught.value.code == 'local_model_state'
        else:
            asyncio.run(engine.execute(recipe, LocalAction(action='deploy')))
            engine.worker.join(5)
    assert engine.failure == expected
    assert layout.state.read_bytes() == payload
    assert 'Unable to update local model failure state; original file kept (invalid enabledCapabilities)' in caplog.text
    logs = asyncio.run(LocalEngines(engine).logs(moss.RECIPE_ID, '', (), ''))
    assert logs['options'][0]['error'] == expected
    record = asyncio.run(engine.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', expected)
    reopened = engine_for(tmp_path)
    assert reopened.failure is None and reopened._stored_failure() is None
    assert layout.state.read_bytes() == payload


def test_moss_failure_state_write_skips_after_transient_read_failure(tmp_path, monkeypatch, caplog):
    engine = engine_for(tmp_path)
    layout = engine.manager.layout
    layout.ensure()
    payload = json.dumps({'enabledCapabilities': ['t2v'], 'memoryProfile': 'bf16'},
                         ensure_ascii=False).encode()
    layout.state.write_bytes(payload)
    recipe = engine.recipes()[0]
    monkeypatch.setattr(MossManager, 'stop', lambda self: False)

    def fail_start(self, accelerated=None):
        raise local_error('local_model_state')

    monkeypatch.setattr(MossManager, 'start', fail_start)
    original_read_text = Path.read_text
    state_reads = {'count': 0}

    def flaky_read_text(self, *args, **kwargs):
        if self == layout.state:
            if state_reads['count'] == 1:
                state_reads['count'] += 1
                raise OSError('transient read failure')
            state_reads['count'] += 1
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', flaky_read_text)
    with caplog.at_level(logging.WARNING, logger='opendirector.application.providers.local_engines'):
        with pytest.raises(ProjectError) as caught:
            asyncio.run(engine.execute(recipe,
                                       LocalAction(action='start', deployment_id=moss.RECIPE_ID)))
    assert caught.value.code == 'local_model_state'
    assert engine.failure == 'local_model_state'
    assert layout.state.read_bytes() == payload
    assert 'Unable to update local model failure state; original file kept (unreadable (OSError))' in caplog.text
    logs = asyncio.run(LocalEngines(engine).logs(moss.RECIPE_ID, '', (), ''))
    assert logs['options'][0]['error'] == 'local_model_state'
    assert_start_failure_logs(engine, moss.RECIPE_ID, 'local_model_state')
    record = asyncio.run(engine.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_state')

    reopened = engine_for(tmp_path)
    assert reopened.failure is None and reopened._stored_failure() is None
    assert layout.state.read_bytes() == payload

    monkeypatch.setattr(Path, 'read_text', original_read_text)
    engine._set_failure('local_model_disk')
    state = json.loads(layout.state.read_text(encoding='utf-8'))
    assert state == {'enabledCapabilities': ['t2v'], 'memoryProfile': 'bf16',
                     'failureCode': 'local_model_disk'}


def test_moss_failure_state_create_merge_and_clear(tmp_path):
    engine = engine_for(tmp_path)
    layout = engine.manager.layout
    assert not layout.state.exists()
    engine._write_failure(None)
    assert not layout.state.exists()
    engine._set_failure('local_model_disk')
    assert json.loads(layout.state.read_text(encoding='utf-8')) == {'failureCode': 'local_model_disk'}
    layout.state.write_text(json.dumps({'enabledCapabilities': ['t2v'], 'memoryProfile': 'bf16'}),
                            encoding='utf-8')
    engine._set_failure('local_model_start')
    assert json.loads(layout.state.read_text(encoding='utf-8')) == {
        'enabledCapabilities': ['t2v'], 'memoryProfile': 'bf16', 'failureCode': 'local_model_start'}
    engine._clear_failure()
    assert json.loads(layout.state.read_text(encoding='utf-8')) == {
        'enabledCapabilities': ['t2v'], 'memoryProfile': 'bf16'}
    reopened = engine_for(tmp_path)
    assert reopened.failure is None and reopened._stored_failure() is None


@pytest.mark.parametrize('payload', [b'{not json', b'["t2i"]', b'"state"', b'\xff\xfe\x00',
                                      b'{"enabledCapabilities": "t2i"}',
                                      b'{"enabledCapabilities": ["t2i", 1]}'])
def test_comfy_state_writers_preserve_invalid_state(tmp_path, monkeypatch, caplog, payload):
    engine = engine_for(tmp_path)
    installer = engine.manager.installer
    layout = installer.layout
    layout.ensure()
    layout.state.write_bytes(payload)
    monkeypatch.setattr(MossInstaller, 'platform_ok', True)
    with caplog.at_level(logging.WARNING, logger='opendirector.local_comfyui.installer'):
        with pytest.raises(ProjectError) as enabled:
            installer._write_enabled({'t2i'})
        assert enabled.value.code == 'local_model_state'
        with pytest.raises(ProjectError) as installed:
            installer.install(accept_license=True, capabilities=['t2i'])
        assert installed.value.code == 'local_model_state'
    assert layout.state.read_bytes() == payload
    assert 'Unable to update local model installation state; original file kept' in caplog.text


def test_comfy_state_write_uses_atomic_replacement(tmp_path, monkeypatch):
    from opendirector.local_comfyui import installer as module

    engine = engine_for(tmp_path)
    installer = engine.manager.installer
    layout = installer.layout
    layout.ensure()
    payload = json.dumps({'enabledCapabilities': ['t2i'], 'memoryProfile': 'bf16'}).encode()
    layout.state.write_bytes(payload)
    monkeypatch.setattr(module.os, 'replace',
                        lambda *args, **kwargs: (_ for _ in ()).throw(OSError('replace failed')))
    with pytest.raises(ProjectError) as error:
        installer._write_enabled({'t2i', 'accelerated'})
    assert error.value.code == 'local_model_state'
    assert layout.state.read_bytes() == payload
    assert not list(layout.root.glob('.state.json.*.tmp'))


@pytest.mark.parametrize('payload', [b'{not json', b'["t2i"]', b'\xff\xfe\x00'])
def test_comfy_start_preserves_invalid_state_and_stops(tmp_path, monkeypatch, caplog, payload):
    engine = image_engine_for(tmp_path)
    manager = engine.manager
    layout = manager.layout
    layout.ensure()
    layout.state.write_bytes(payload)
    stopped = []
    monkeypatch.setattr(manager.installer, 'check_device', lambda: gpu(24576))
    monkeypatch.setattr(manager.installer, 'launch_args', lambda gpu: ())
    monkeypatch.setattr(manager.installer, 'status',
                        lambda **kwargs: SimpleNamespace(installed=True))
    monkeypatch.setattr(manager.supervisor, 'running', lambda: None)
    monkeypatch.setattr(manager, 'check_cuda', lambda: None)
    monkeypatch.setattr(manager.supervisor, 'start', lambda **kwargs: Running(1, 18388, 0))
    monkeypatch.setattr(manager.supervisor, 'stop',
                        lambda *args, **kwargs: stopped.append(True) or True)
    with caplog.at_level(logging.WARNING, logger='opendirector.local_comfyui.installer'):
        with pytest.raises(ProjectError) as caught:
            manager.start(False)
    assert caught.value.code == 'local_model_state'
    assert stopped and layout.state.read_bytes() == payload
    assert 'Unable to update local model installation state; original file kept' in caplog.text


def test_moss_install_start_failure_logs_raw_error_and_survives_reopen(tmp_path, monkeypatch):
    engine = engine_for(tmp_path)
    monkeypatch.setattr(ComfyUIInstaller, 'install', lambda self, **kwargs: None)

    def fail_start(self, accelerated=None):
        raise ComfyUIError('local_h3_start', detail='launch failed')

    monkeypatch.setattr(MossManager, 'start', fail_start)
    engine.install(False)
    assert engine.failure == 'local_model_start'
    logs = asyncio.run(LocalEngines(engine).logs(moss.RECIPE_ID, '', (), ''))
    assert logs['options'][0]['error'] == 'local_model_start'
    assert [part['phase'] for part in logs['parts']] == ['environment', 'start']
    assert logs['parts'][-1]['file'] == 'comfyui.log'
    assert ['error', 'ERROR [local_h3_start]'] in logs['parts'][-1]['rows']
    runtime = (engine.manager.layout.logs / 'runtime.log').read_text(encoding='utf-8')
    assert runtime.count('ERROR [local_h3_start]') == 1
    record = asyncio.run(engine.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_start')

    reopened = engine_for(tmp_path)
    record = asyncio.run(reopened.deployment(moss.RECIPE_ID))
    assert (record['state'], record['errorCode']) == ('failed', 'local_model_start')
    logs = asyncio.run(LocalEngines(reopened).logs(moss.RECIPE_ID, '', (), ''))
    assert logs['options'][0]['error'] == 'local_model_start'
    assert [part['phase'] for part in logs['parts']] == ['environment', 'start']
    assert ['error', 'ERROR [local_h3_start]'] in logs['parts'][-1]['rows']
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
