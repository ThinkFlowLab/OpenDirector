#!/usr/bin/env python3
"""Hardware-aware, local vLLM-Omni deployment. JSON codes are localized by the calling Agent.

Run with Python 3.12. doctor/plan/status do not create directories or call a model.
Installation uses uv; downloads reuse huggingface_hub or the existing pinned range
downloader. Project changes belong to OpenDirector's existing API/CLI.
"""
import argparse
from contextlib import contextmanager
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import socket
import subprocess
import sys
import time
from typing import NamedTuple
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4


HERE = Path(__file__).resolve().parent
GIB = 1024 ** 3
PROC = Path('/proc')
SHUTDOWN_TIMEOUT = 30
SESSION_ENV = 'OPENDIRECTOR_OMNI_SESSION'
LINUX_X86_64_PIDFD_OPEN = 434
LINUX_X86_64_PIDFD_SEND_SIGNAL = 424
CUDA_COMPILER_PACKAGES = ['nvidia-cuda-nvcc==13.0.88', 'nvidia-cuda-crt==13.0.88', 'nvidia-nvvm==13.0.88']


class DeploymentError(Exception):
    def __init__(self, code, **facts):
        self.code, self.facts = code, facts
        super().__init__(code)


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + str(uuid4()) + '.tmp')
    try:
        with temporary.open('x', encoding='utf-8') as out:
            json.dump(value, out, ensure_ascii=False, indent=2)
            out.flush()
            os.fsync(out.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def capture(command, *, env=None, timeout=20):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, env=env)
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def version(value):
    return tuple(int(part) for part in value.split('.'))


def gpu_facts():
    fields = 'index,name,uuid,memory.total,memory.free,driver_version,compute_cap'
    output = capture(['nvidia-smi', '--query-gpu=' + fields, '--format=csv,noheader,nounits'])
    if output is None:
        raise DeploymentError('gpu_probe_failed')
    result = []
    try:
        for row in csv.reader(io.StringIO(output), skipinitialspace=True):
            index, name, identity, total, free, driver, capability = (field.strip() for field in row)
            result.append(dict(index=int(index), name=name, uuid=identity, totalMiB=int(total),
                               freeMiB=int(free), driver=driver, computeCapability=capability))
    except (ValueError, TypeError):
        raise DeploymentError('gpu_probe_incomplete') from None
    if not result:
        raise DeploymentError('gpu_probe_failed')
    return result


def visible_gpus(gpus, mask):
    if mask is None:
        return gpus
    tokens = mask.split(',') if mask.strip() and mask != '-1' else []
    selected = []
    for token in tokens:
        identity = token.strip()
        matches = [gpu for gpu in gpus if identity.startswith('GPU-') and gpu['uuid'].startswith(identity)]
        if len(matches) != 1:
            raise DeploymentError('gpu_visibility_unresolved')
        if matches[0] not in selected:
            selected.append(matches[0])
    return selected


def disk_free(path):
    path = Path(path).resolve()
    while not path.exists():
        path = path.parent
    return shutil.disk_usage(path).free


def memory_facts():
    values = {}
    try:
        for line in Path('/proc/meminfo').read_text().splitlines():
            key, value = line.split(':', 1)
            if key in {'MemTotal', 'MemAvailable'}:
                values[key] = int(value.split()[0]) * 1024
        limit = Path('/sys/fs/cgroup/memory.max')
        current = Path('/sys/fs/cgroup/memory.current')
        if limit.is_file() and limit.read_text().strip() != 'max':
            values['cgroupAvailable'] = max(0, int(limit.read_text()) - int(current.read_text()))
    except (OSError, ValueError):
        pass
    return values


def inspect(root, python):
    gpus = gpu_facts()
    return dict(schemaVersion=1, root=str(Path(root).resolve()), system=platform.system(), architecture=platform.machine(),
                python=capture([python, '-c', 'import platform; print(platform.python_version())']),
                gpus=gpus, visibleGpuUuids=[gpu['uuid'] for gpu in visible_gpus(gpus, os.environ.get('CUDA_VISIBLE_DEVICES'))],
                memory=memory_facts(), diskFreeBytes=disk_free(root),
                sharedMemoryFreeBytes=disk_free('/dev/shm'),
                tools={name: shutil.which(name) for name in ('ffmpeg', 'ffprobe', 'nvcc')})


def load_profile(name):
    if name not in {path.stem for path in (HERE / 'profiles').glob('*.json')}:
        raise DeploymentError('unknown_profile', profile=name)
    return read_json(HERE / 'profiles' / (name + '.json'))


def profile_digest(profile):
    return hashlib.sha256(json.dumps(profile, sort_keys=True).encode()).hexdigest()


def remaining_disk(profile, root=None):
    remaining = profile['downloadBytes']
    environment_budget = profile['environmentBudgetGiB'] * GIB
    if root is not None:
        root = Path(root)
        snapshot = root / 'cache/huggingface/hub' / ('models--' + profile['modelId'].replace('/', '--')) / 'snapshots' / profile['revision']
        model = root / 'models' / (profile['id'] + '.json')
        if model.is_file():
            record = read_json(model)
            if record.get('profileSha256') == profile_digest(profile):
                snapshot = Path(record['path'])
        for item in profile['files']:
            path = snapshot / item['path']
            if path.is_file() and path.stat().st_size == item['size']:
                remaining -= item['size']
        record = root / 'environment.json'
        if record.is_file() and (root / 'omni-env/bin/python').is_file():
            installed = read_json(record)
            if installed.get('packages') == profile['packages']:
                environment_budget = 5 * GIB
    return remaining + environment_budget


def plan(profile, facts, selector):
    checks = []
    def require(ok, code):
        if not ok:
            checks.append(code)
    require(facts['system'] == 'Linux' and facts['architecture'] == 'x86_64', 'unsupported_platform')
    require(bool(facts['python']) and facts['python'].startswith('3.12.'), 'python_312_required')
    candidates = [gpu for gpu in facts['gpus'] if gpu['uuid'] in facts['visibleGpuUuids'] and
                  selector in {str(gpu['index']), gpu['uuid']}]
    gpu = candidates[0] if len(candidates) == 1 else None
    require(gpu is not None, 'gpu_selection_required')
    if gpu:
        try:
            require(version(gpu['computeCapability']) >= version(profile['minComputeCapability']), 'unsupported_gpu_architecture')
            require(version(gpu['driver']) >= version(profile['minDriver']), 'driver_too_old')
        except (ValueError, TypeError):
            checks.append('gpu_probe_incomplete')
        if profile.get('computeCapabilities'):
            require(gpu['computeCapability'] in profile['computeCapabilities'], 'unsupported_gpu_architecture')
        require(gpu['freeMiB'] >= profile['gpuBudgetMiB'], 'insufficient_free_vram')
    required_disk = remaining_disk(profile, facts.get('root'))
    require(facts['diskFreeBytes'] >= required_disk, 'insufficient_disk_space')
    available_memory = facts['memory'].get('MemAvailable')
    if 'cgroupAvailable' in facts['memory']:
        available_memory = min(available_memory, facts['memory']['cgroupAvailable']) if available_memory is not None else facts['memory']['cgroupAvailable']
    require(available_memory is not None and available_memory >= profile['hostMemoryBudgetGiB'] * GIB, 'insufficient_host_memory')
    return dict(schemaVersion=1, status='blocked' if checks else 'eligible', blockers=checks,
                profile=profile['id'], profileSha256=profile_digest(profile), gpu=gpu,
                requiredDiskBytes=required_disk, qualification=profile['qualification'], facts=facts)


def environment(root, gpu=None, hf_endpoint=None):
    result = dict(os.environ)
    result.pop('PYTHONPATH', None)
    result.update(HF_HOME=str(root / 'cache/huggingface'),
                  PIP_CACHE_DIR=str(root / 'cache/pip'),
                  UV_CACHE_DIR=str(root / 'cache/uv'), TMPDIR=str(root / 'cache/tmp'),
                  VLLM_CACHE_ROOT=str(root / 'cache/vllm'),
                  TRITON_CACHE_DIR=str(root / 'cache/triton'),
                  TORCHINDUCTOR_CACHE_DIR=str(root / 'cache/torchinductor'),
                  FLASHINFER_WORKSPACE_BASE=str(root / 'cache/flashinfer'),
                  PYTHONNOUSERSITE='1', VLLM_WORKER_MULTIPROC_METHOD='spawn',
                  VIRTUAL_ENV=str(root / 'omni-env'),
                  PATH=str(root / 'omni-env/bin') + os.pathsep + result.get('PATH', ''))
    toolkit = root / 'omni-env/lib/python3.12/site-packages/nvidia/cu13'
    if not result.get('CUDA_HOME') and not result.get('CUDA_PATH') and (toolkit / 'bin/nvcc').is_file():
        result['CUDA_HOME'] = str(toolkit)
        result['PATH'] = str(toolkit / 'bin') + os.pathsep + result['PATH']
        result['LIBRARY_PATH'] = str(root / 'cache/cuda-linker') + os.pathsep + result.get('LIBRARY_PATH', '')
    if hf_endpoint:
        result['HF_ENDPOINT'] = hf_endpoint
    if gpu:
        result['CUDA_VISIBLE_DEVICES'] = gpu['uuid']
    return result


def checked(command, *, env):
    result = subprocess.run(command, env=env, stdout=sys.stderr, stderr=sys.stderr)
    if result.returncode:
        raise DeploymentError('command_failed', executable=Path(command[0]).name, exitCode=result.returncode)


@contextmanager
def exclusive(path):
    import fcntl
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise DeploymentError('deployment_busy') from None
        yield


def prepare(root):
    (root / 'cache/tmp').mkdir(parents=True, exist_ok=True)
    runtime = root / 'omni-env/lib/python3.12/site-packages/nvidia/cu13/lib/libcudart.so.13'
    if runtime.is_file():
        alias = root / 'cache/cuda-linker/libcudart.so'
        alias.parent.mkdir(parents=True, exist_ok=True)
        if alias.exists() or alias.is_symlink():
            if alias.resolve() != runtime.resolve():
                raise DeploymentError('cuda_linker_conflict', path=str(alias))
        else:
            alias.symlink_to(runtime)


def require_plan(args, profile):
    value = plan(profile, inspect(args.root, args.python), args.gpu)
    if value['blockers']:
        raise DeploymentError('preflight_failed', plan=value)
    return value


def install(args, profile):
    require_plan(args, profile)
    prepare(args.root)
    env = environment(args.root, hf_endpoint=args.hf_endpoint)
    python = str(args.root / 'omni-env/bin/python')
    with exclusive(args.root / 'environment.lock'):
        if not Path(python).exists():
            checked([args.python, '-m', 'venv', str(args.root / 'omni-env')], env=env)
        else:
            existing_version = capture([python, '-c', 'import sys; print(sys.version.split()[0])'])
            if not existing_version or not existing_version.startswith('3.12.'):
                raise DeploymentError('existing_environment_invalid')
        checked([python, '-m', 'pip', 'install', 'uv==0.13.7'], env=env)
        uv = str(args.root / 'omni-env/bin/uv')
        checked([uv, 'pip', 'install', '--python', python, '--torch-backend', 'cu130',
                 *profile['packages'], *CUDA_COMPILER_PACKAGES], env=env)
        prepare(args.root)
        checked([uv, 'pip', 'check', '--python', python], env=env)
        cuda_env = environment(args.root, require_plan(args, profile)['gpu'], args.hf_endpoint)
        checked([python, '-c', 'import torch; assert torch.cuda.is_available(); '
                 'assert torch.cuda.device_count() == 1; '
                 'assert (torch.ones(1, device="cuda") + 1).item() == 2; '
                 'import flashinfer; x=torch.arange(1024,device="cuda",dtype=torch.float32).repeat(2,1); '
                 'assert torch.isfinite(flashinfer.top_k_mask_logits(x,50)).sum().item()==100'], env=cuda_env)
        frozen = capture([uv, 'pip', 'freeze', '--python', python], env=env)
        if frozen is None:
            raise DeploymentError('environment_inspection_failed')
        frozen += '\n'
        (args.root / 'installed-requirements.txt').write_text(frozen, encoding='utf-8')
        write_json(args.root / 'environment.json', dict(packages=profile['packages'],
                   requirementsSha256=hashlib.sha256(frozen.encode()).hexdigest()))
    return dict(status='installed', environment=str(args.root / 'omni-env'))


def download(args, profile):
    require_plan(args, profile)
    prepare(args.root)
    env = environment(args.root, hf_endpoint=args.hf_endpoint)
    if args.download_backend == 'ranges':
        if __package__ and __package__.startswith('opendirector.'):
            from opendirector._fasth3 import download_models
            downloader = Path(download_models.__file__).resolve()
        else:
            downloader = HERE.parent / 'fasth3/download_models.py'
        if not downloader.is_file():
            raise DeploymentError('ranged_downloader_unavailable')
        directory = args.root / 'range-models' / profile['id']
        manifest = [dict(repo=profile['modelId'], sha=profile['revision'], files=[
            dict(path=item['path'], size=item['size'],
                 **({'lfs': {'oid': item['sha256']}} if item.get('sha256') else {}))
            for item in profile['files']])]
        manifest_path = args.root / 'manifests' / (profile['id'] + '.json')
        write_json(manifest_path, manifest)
        env.update(DOWNLOAD_ENDPOINT=args.hf_endpoint or env.get('HF_ENDPOINT', 'https://huggingface.co'),
                   DOWNLOAD_USE_PROXY='1')
        checked([str(args.root / 'omni-env/bin/python'), str(downloader), '--all-files',
                 '--manifest', str(manifest_path), '--root', str(directory)], env=env)
        snapshot = directory / profile['modelId'].split('/')[-1]
        return register_snapshot(args.root, profile, snapshot)
    script = '''import json,sys
from huggingface_hub import snapshot_download
p=json.loads(sys.argv[1])
try:
    path=snapshot_download(p['modelId'],revision=p['revision'],allow_patterns=p['allowPatterns'],max_workers=4)
    print(json.dumps({'path':path}))
except Exception as error:
    print(json.dumps({'errorType':type(error).__name__,'httpStatus':getattr(getattr(error,'response',None),'status_code',None)}))
    sys.exit(1)
'''
    output = subprocess.run([str(args.root / 'omni-env/bin/python'), '-c', script, json.dumps(profile)],
                            env=env, capture_output=True, text=True)
    if output.returncode:
        try:
            facts = json.loads(output.stdout)
        except ValueError:
            facts = {}
        raise DeploymentError('model_download_failed', **facts)
    snapshot = Path(json.loads(output.stdout)['path'])
    return register_snapshot(args.root, profile, snapshot)


def register_snapshot(root, profile, snapshot):
    for item in profile['files']:
        path = snapshot / item['path']
        if not path.is_file() or path.stat().st_size != item['size']:
            raise DeploymentError('model_file_invalid', file=item['path'])
        if item.get('sha256'):
            with path.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            if digest != item['sha256']:
                raise DeploymentError('model_file_invalid', file=item['path'])
    record = dict(profileSha256=profile_digest(profile), revision=profile['revision'], path=str(snapshot))
    write_json(root / 'models' / (profile['id'] + '.json'), record)
    return dict(status='download_verified', **record)


class Process(NamedTuple):
    session: int
    started: str
    live: bool


def process_stat(pid):
    try:
        path = PROC / str(pid)
        fields = (path / 'stat').read_text().rsplit(') ', 1)[1].split()
        return Process(int(fields[3]), fields[19], fields[0] not in {'Z', 'X'})
    except (FileNotFoundError, ProcessLookupError):
        return None
    except PermissionError:
        raise DeploymentError('process_inspection_failed', pid=pid) from None


def boot_id():
    return (PROC / 'sys/kernel/random/boot_id').read_text().strip()


def service_state(path):
    try:
        state = read_json(path)
    except FileNotFoundError:
        return None
    except (ValueError, OSError):
        raise DeploymentError('invalid_service_state', path=str(path)) from None
    fields = ('processStart', 'url', 'modelId', 'log', 'profileSha256', 'gpuUuid')
    if (not isinstance(state, dict) or type(state.get('pid')) is not int or state['pid'] <= 1
            or not all(isinstance(state.get(key), str) and state[key] for key in fields)
            or not state['processStart'].isdigit()):
        raise DeploymentError('invalid_service_state', path=str(path))
    return state


def session_members(record):
    if record is None or ('bootId' in record and record['bootId'] != boot_id()):
        return {}
    session = record['pid']
    leader = process_stat(session)
    if leader and not is_original_leader(record, leader):
        return {}
    members = {}
    for entry in PROC.iterdir():
        if entry.name.isdecimal():
            pid = int(entry.name)
            process = process_stat(pid)
            if process and process.live and process.session == session:
                members[pid] = process
    leader = process_stat(session)
    if leader and not is_original_leader(record, leader):
        return {}
    return members


def is_original_leader(record, process):
    return process.session == record['pid'] and process.started == record['processStart']


def pidfd_syscall(number, *arguments):
    import ctypes

    if platform.system() != 'Linux' or platform.machine() != 'x86_64':
        raise DeploymentError('pidfd_unavailable')
    result = ctypes.CDLL(None, use_errno=True).syscall(number, *arguments)
    if result < 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    return result


def pidfd_open(pid):
    if hasattr(os, 'pidfd_open'):
        return os.pidfd_open(pid)
    return pidfd_syscall(LINUX_X86_64_PIDFD_OPEN, pid, 0)


def pidfd_signal(fd, sig):
    if hasattr(signal, 'pidfd_send_signal'):
        signal.pidfd_send_signal(fd, sig)
    else:
        pidfd_syscall(LINUX_X86_64_PIDFD_SEND_SIGNAL, fd, sig, 0, 0)


def signal_session(record, members):
    leader = process_stat(record['pid'])
    original = leader and is_original_leader(record, leader)
    for pid, process in members.items():
        try:
            fd = pidfd_open(pid)
            try:
                if process_stat(pid) != process or (PROC / str(pid)).stat().st_uid != os.getuid():
                    continue
                if not original:
                    token = record.get('sessionToken')
                    if not token or f'{SESSION_ENV}={token}'.encode() not in (PROC / str(pid) / 'environ').read_bytes().split(b'\0'):
                        continue
                pidfd_signal(fd, signal.SIGTERM)
            finally:
                os.close(fd)
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
        except OSError as error:
            raise DeploymentError('process_signal_failed', pid=pid, errno=error.errno) from None


def shutdown_result(record, members):
    return dict(pid=record['pid'], remainingPids=sorted(members))


def request_json(url, payload=None, timeout=10):
    return request_bytes(url, json.dumps(payload).encode() if payload is not None else None,
                         'application/json', timeout)


def request_bytes(url, data=None, content_type='application/json', timeout=10):
    request = Request(url, data=data, headers={'Content-Type': content_type})
    try:
        with build_opener(ProxyHandler({})).open(request, timeout=timeout) as response:
            data = response.read(128 * 1024 ** 2 + 1)
            if len(data) > 128 * 1024 ** 2:
                raise DeploymentError('response_too_large')
            return data
    except HTTPError as error:
        raise DeploymentError('service_http_error', httpStatus=error.code) from None
    except (URLError, TimeoutError, OSError):
        raise DeploymentError('service_unreachable') from None


def readiness(url, model):
    request_json(url.removesuffix('/v1') + '/health')
    try:
        data = json.loads(request_json(url + '/models'))
        models = data['data']
        if not isinstance(models, list) or any(not isinstance(item, dict) for item in models):
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        raise DeploymentError('service_invalid_response') from None
    if model not in [item.get('id') for item in models]:
        raise DeploymentError('served_model_mismatch', modelId=model)


def deployment_config(root, profile):
    """Copy the installed upstream pipeline, changing only declared resource budgets."""
    if not profile.get('deployConfig'):
        return []
    target = root / 'services' / profile['id'] / 'deploy.yaml'
    script = '''import importlib.resources,json,pathlib,sys,yaml
p=json.loads(sys.argv[1])
source=importlib.resources.files('vllm_omni')/p['deployConfig']
config=yaml.safe_load(source.read_text())
for stage in config['stages']:
    stage.update(p.get('stageOverrides',{}))
pathlib.Path(sys.argv[2]).write_text(yaml.safe_dump(config,sort_keys=False))
'''
    checked([str(root / 'omni-env/bin/python'), '-c', script, json.dumps(profile), str(target)],
            env=environment(root))
    return ['--deploy-config', str(target)]


def launch_service(command, env, state_path, record):
    gate = '''import os, sys
fd = int(sys.argv[1])
ready = os.read(fd, 1)
os.close(fd)
if ready != b'1':
    sys.exit(1)
os.execv(sys.argv[2], sys.argv[2:])
'''
    reader, writer = os.pipe()
    with os.fdopen(reader, 'rb') as gate_read, os.fdopen(writer, 'wb', buffering=0) as gate_write:
        with Path(record['log']).open('ab') as log:
            child = subprocess.Popen([sys.executable, '-c', gate, str(reader), *command], env=env,
                                     stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                     start_new_session=True, pass_fds=(reader,))
        gate_read.close()
        process = process_stat(child.pid)
        if process is None or not process.live:
            raise DeploymentError('server_exited', exitCode=child.poll(), log=record['log'])
        record.update(pid=child.pid, processStart=process.started)
        write_json(state_path, record)
        try:
            gate_write.write(b'1')
        except BrokenPipeError:
            raise DeploymentError('server_exited', exitCode=child.poll(), log=record['log']) from None
    return child


def start(args, profile):
    service = args.root / 'services' / profile['id']
    with exclusive(service / 'operation.lock'):
        state_path = service / 'state.json'
        record = service_state(state_path)
        members = session_members(record)
        if members:
            if record.get('shutdownRequested') or record['pid'] not in members:
                raise DeploymentError('shutdown_pending', **shutdown_result(record, members))
            if (record['profileSha256'] != profile_digest(profile) or
                    record['url'] != f'http://127.0.0.1:{args.port}/v1'):
                raise DeploymentError('running_configuration_conflict')
            visible = visible_gpus(gpu_facts(), os.environ.get('CUDA_VISIBLE_DEVICES'))
            if not any(gpu['uuid'] == record['gpuUuid'] and args.gpu in {str(gpu['index']), gpu['uuid']}
                       for gpu in visible):
                raise DeploymentError('running_configuration_conflict')
            existing = status(args, profile)
            if existing['status'] != 'ready':
                raise DeploymentError('startup_pending', **service_receipt(record))
            return existing
        preflight = require_plan(args, profile)
        model_path = args.root / 'models' / (profile['id'] + '.json')
        if not model_path.is_file():
            raise DeploymentError('model_download_required')
        model = read_json(model_path)
        if model['profileSha256'] != profile_digest(profile):
            raise DeploymentError('profile_changed_verify_download')
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(('127.0.0.1', args.port))
            except OSError:
                raise DeploymentError('port_in_use', port=args.port) from None
        env = environment(args.root, preflight['gpu'], args.hf_endpoint)
        token = uuid4().hex
        boot = boot_id()
        env.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
        env[SESSION_ENV] = token
        engine_args = [] if profile.get('engine') == 'vllm' else ['--omni']
        command = [str(args.root / 'omni-env/bin/vllm'), 'serve', model['path'], *engine_args,
                   '--served-model-name', profile['modelId'], '--host', '127.0.0.1', '--port', str(args.port),
                   *deployment_config(args.root, profile), *profile.get('serveArgs', [])]
        prepare(args.root)
        record = dict(bootId=boot, sessionToken=token, gpuUuid=preflight['gpu']['uuid'],
                      profileSha256=profile_digest(profile), url=f'http://127.0.0.1:{args.port}/v1',
                      modelId=profile['modelId'], log=str(service / 'server.log'))
        child = launch_service(command, env, state_path, record)
    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        current = service_state(state_path)
        if current and current.get('shutdownRequested') and current.get('sessionToken') == token:
            raise DeploymentError('shutdown_pending', **shutdown_result(current, session_members(current)))
        if child.poll() is not None:
            raise DeploymentError('server_exited', exitCode=child.returncode, log=record['log'])
        try:
            readiness(record['url'], profile['modelId'])
        except DeploymentError:
            pass
        else:
            with exclusive(service / 'operation.lock'):
                current = service_state(state_path)
                if current == record and child.poll() is None:
                    return dict(status='ready', **service_receipt(record))
        time.sleep(1)
    raise DeploymentError('startup_pending', **service_receipt(record))


def status(args, profile):
    path = args.root / 'services' / profile['id'] / 'state.json'
    record = service_state(path)
    members = session_members(record)
    if not members:
        return dict(status='stopped', scope='model_service')
    if record.get('shutdownRequested') or record['pid'] not in members:
        return dict(status='shutdown_pending', scope='model_service', **shutdown_result(record, members))
    try:
        readiness(record['url'], record['modelId'])
        return dict(status='ready', scope='model_service', **service_receipt(record))
    except DeploymentError as error:
        return dict(status='starting_or_unhealthy', scope='model_service', reason=error.code, **service_receipt(record))


def service_receipt(record):
    return {key: value for key, value in record.items() if key not in {'bootId', 'sessionToken', 'shutdownRequested'}}


def stop(args, profile):
    service = args.root / 'services' / profile['id']
    if not service.exists():
        return dict(status='stopped')
    with exclusive(service / 'operation.lock'):
        path = service / 'state.json'
        record = service_state(path)
        members = session_members(record)
        if not members:
            return dict(status='stopped')
        if not record.get('shutdownRequested'):
            record['shutdownRequested'] = True
            write_json(path, record)
        signal_session(record, members)
    deadline = time.monotonic() + SHUTDOWN_TIMEOUT
    while (members := session_members(record)) and time.monotonic() < deadline:
        time.sleep(0.2)
    if members:
        raise DeploymentError('shutdown_pending', **shutdown_result(record, members))
    return dict(status='stopped')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--profile', default='zimage-bf16')
    parser.add_argument('--gpu', default='', help='Explicit physical index or full GPU UUID within the assigned CUDA visibility.')
    parser.add_argument('--python', default=sys.executable, help='Python 3.12 interpreter for the isolated model environment.')
    parser.add_argument('--hf-endpoint', help='Optional user-selected Hugging Face mirror, scoped to this deployment.')
    parser.add_argument('--download-backend', choices=['sdk', 'ranges'], default='sdk',
                        help='Use the Hugging Face SDK or the existing resumable pinned range downloader.')
    parser.add_argument('--port', type=int, default=8091)
    parser.add_argument('--timeout', type=int, default=600)
    parser.add_argument('command', choices=['doctor', 'plan', 'install', 'download', 'start', 'status', 'stop'])
    args = parser.parse_args(argv)
    args.root = args.root.resolve()
    try:
        if args.command == 'doctor':
            result = inspect(args.root, args.python)
        else:
            profile = load_profile(args.profile)
            if args.command == 'plan':
                result = plan(profile, inspect(args.root, args.python), args.gpu)
            else:
                result = globals()[args.command](args, profile)
        print(json.dumps(result, ensure_ascii=False))
        return 1 if result.get('status') == 'blocked' else 0
    except DeploymentError as error:
        print(json.dumps(dict(status='failed', code=error.code, **error.facts), ensure_ascii=False))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
