"""Benchmark project skill discovery through the assistant skills endpoint."""
import argparse
import asyncio
import inspect
import json
import math
from pathlib import Path
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from uuid import uuid4


PADDED_BODY = 'b' * (60 * 1024)
NORMAL_BODY = 'Use this skill.\n'


def write_skill(root: Path, name: str, description: str, body: str) -> None:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    document = f'---\nname: {name}\ndescription: {description}\n---\n\n{body}'
    (folder / 'SKILL.md').write_text(document, encoding='utf-8')


def create_fixture(root: Path, client, skills: int, padded: int) -> tuple[str, Path]:
    project_id = str(uuid4())
    response = client.post(f'/api/creation/projects/{project_id}/commands', json={
        'type': 'project.create', 'projectId': project_id, 'commandId': str(uuid4()),
        'payload': {'name': 'Skill benchmark'}})
    if response.status_code != 200:
        raise RuntimeError(f'project.create failed: {response.status_code} {response.text}')
    directory = next(
        entry for entry in (root / 'projects').iterdir()
        if entry.is_dir() and not entry.name.startswith('.') and entry.name != '.opendirector'
        and _project_id(entry) == project_id)
    skill_root = directory / '.opendirector' / 'skills'
    skill_root.mkdir(parents=True, exist_ok=True)
    description_pad = 'description-' + 'x' * 800
    for index in range(skills):
        body = PADDED_BODY if index < padded else NORMAL_BODY
        write_skill(skill_root, f'fixture-{index:03d}',
                    f'{description_pad}-{index}', body)
    return project_id, skill_root


def _project_id(directory: Path) -> str | None:
    try:
        data = json.loads((directory / 'project.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return str(data.get('id')) if isinstance(data, dict) and data.get('id') else None


class LoopbackServer:
    def __init__(self, app):
        import uvicorn
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._socket.bind(('127.0.0.1', 0))
        self.port = self._socket.getsockname()[1]
        self._server = uvicorn.Server(uvicorn.Config(
            app, log_level='warning', access_log=False, lifespan='on'))
        self._thread = threading.Thread(
            target=self._server.run, kwargs={'sockets': [self._socket]}, daemon=True)

    def start(self):
        self._thread.start()
        deadline = time.monotonic() + 20
        while not self._server.started and self._thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        if not self._server.started:
            raise RuntimeError('loopback HTTP server did not start')

    def close(self):
        self._server.should_exit = True
        self._thread.join(timeout=15)
        self._socket.close()


class SpawnCounter:
    def __init__(self):
        self.count = 0
        self.calls = []

    def __enter__(self):
        self._popen = subprocess.Popen
        counter = self

        def popen(*args, **kwargs):
            counter.count += 1
            raw = args[0] if args else kwargs.get('args', [])
            if isinstance(raw, (str, bytes)):
                counter.calls.append([str(raw)[:160]])
            elif isinstance(raw, (list, tuple)):
                counter.calls.append([str(part)[:160] for part in raw[:6]])
            else:
                counter.calls.append([str(raw)[:160]])
            return counter._popen(*args, **kwargs)

        subprocess.Popen = popen
        return self

    def __exit__(self, *exc):
        subprocess.Popen = self._popen


def timed_api(client, url: str, warmup: int, runs: int) -> tuple[list[float], int]:
    for _ in range(warmup):
        response = client.get(url)
        if response.status_code != 200:
            raise RuntimeError(f'skills request failed: {response.status_code} {response.text}')
    durations = []
    spawned = 0
    for _ in range(runs):
        with SpawnCounter() as counter:
            started = time.perf_counter()
            response = client.get(url)
            elapsed = (time.perf_counter() - started) * 1000
        if response.status_code != 200:
            raise RuntimeError(f'skills request failed: {response.status_code} {response.text}')
        durations.append(elapsed)
        spawned += counter.count
    return durations, spawned


def timed_discovery(skills_fn, repository: Path, directory: Path, project_id: str,
                    warmup: int, runs: int) -> tuple[list[float], int, int]:
    kwargs = {}
    if 'project_id' in inspect.signature(skills_fn).parameters:
        kwargs['project_id'] = project_id

    def call():
        return asyncio.run(skills_fn(repository, directory, **kwargs))

    for _ in range(warmup):
        call()
    durations = []
    spawned = 0
    catalog_size = 0
    for _ in range(runs):
        with SpawnCounter() as counter:
            started = time.perf_counter()
            catalog = call()
            elapsed = (time.perf_counter() - started) * 1000
        durations.append(elapsed)
        spawned += counter.count
        catalog_size = len(catalog)
    return durations, spawned, catalog_size


def _events(lines):
    for line in lines:
        if isinstance(line, bytes):
            line = line.decode('utf-8')
        if not line.startswith('data: '):
            continue
        yield json.loads(line[6:])


def timed_admission(client, project_base: str, warmup: int, runs: int,
                    scans: list[str] | None) -> tuple[dict, int, list]:
    results = []
    subprocesses = 0
    calls = []
    url = project_base + '/assistant/turns'
    for index in range(warmup + runs):
        turn_id = str(uuid4())
        created = client.post(project_base + '/assistant/conversations',
                              json={'id': str(uuid4())})
        if created.status_code != 200:
            raise RuntimeError(
                f'conversation create failed: {created.status_code} {created.text}')
        conversation_id = created.json()['conversationId']
        scan_start = len(scans) if scans is not None else 0
        with SpawnCounter() as counter:
            started = time.perf_counter()
            with client.stream('POST', url, json={
                    'id': turn_id, 'conversationId': conversation_id,
                    'runtime': 'default', 'text': f'hello {index}'}) as response:
                if response.status_code != 200:
                    raise RuntimeError(
                        f'assistant turn failed: {response.status_code} {response.read()}')
                accepted_ms = (time.perf_counter() - started) * 1000
                first_reply_ms = None
                end = None
                for event in _events(response.iter_lines()):
                    if first_reply_ms is None and event.get('type') in ('delta', 'end', 'error'):
                        first_reply_ms = (time.perf_counter() - started) * 1000
                    if event.get('type') == 'end':
                        end = event
                total_ms = (time.perf_counter() - started) * 1000
        if end is None or end.get('error') is not None:
            raise RuntimeError(f'assistant turn did not complete: {end}')
        if index < warmup:
            continue
        subprocesses += counter.count
        calls.extend(counter.calls)
        run_scans = scans[scan_start:] if scans is not None else []
        per_root = {}
        for scanned in run_scans:
            per_root[scanned] = per_root.get(scanned, 0) + 1
        results.append({
            'acceptedMs': round(accepted_ms, 2),
            'firstReplyMs': round(first_reply_ms if first_reply_ms is not None else total_ms, 2),
            'totalMs': round(total_ms, 2),
            'subprocesses': counter.count,
            'scans': len(run_scans),
            'scansPerRoot': per_root,
        })
    unique_calls = []
    for call in calls:
        if call not in unique_calls:
            unique_calls.append(call)
    admission = {
        'runs': len(results),
        'accepted': summary([item['acceptedMs'] for item in results]),
        'firstReply': summary([item['firstReplyMs'] for item in results]),
        'total': summary([item['totalMs'] for item in results]),
        'subprocesses': subprocesses,
        'subprocessArgv': unique_calls,
        'maxScansPerTurn': max((item['scans'] for item in results), default=0),
        'measuredRuns': results,
    }
    return admission, subprocesses, calls


def snapshot_stats(directory: Path) -> dict:
    root = Path(directory) / 'agent-runs' / 'skill-snapshots'
    manifests = sorted(path for path in root.glob('*.json') if path.is_file()) if root.is_dir() else []
    blob_root = root / 'blobs'
    blobs = sorted(path for path in blob_root.glob('*.json') if path.is_file()) if blob_root.is_dir() else []
    manifest = None
    if manifests:
        try:
            data = json.loads(manifests[0].read_text(encoding='utf-8'))
            manifest = {
                'digest': data.get('digest'),
                'schemaVersion': data.get('schemaVersion'),
                'skillCount': len(data.get('skills') or []),
            }
        except (OSError, ValueError):
            manifest = None
    return {
        'manifests': len(manifests),
        'manifestBytes': sum(path.stat().st_size for path in manifests),
        'blobs': len(blobs),
        'blobBytes': sum(path.stat().st_size for path in blobs),
        'manifest': manifest,
    }


def summary(values: list[float]) -> dict:
    ordered = sorted(values)
    return {
        'minMs': round(ordered[0], 2),
        'medianMs': round(statistics.median(ordered), 2),
        'p95Ms': round(ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)], 2),
        'maxMs': round(ordered[-1], 2),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', default='.', help='repository checkout to import')
    parser.add_argument('--skills', type=int, default=100)
    parser.add_argument('--padded', type=int, default=5)
    parser.add_argument('--warmup', type=int, default=5)
    parser.add_argument('--runs', type=int, default=20)
    parser.add_argument('--require-no-subprocess', action='store_true')
    parser.add_argument('--max-median-ms', type=float)
    parser.add_argument('--baseline-api-median-ms', type=float)
    parser.add_argument('--admission', action='store_true')
    parser.add_argument('--first-reply-delay-ms', type=float, default=0.0,
                        help='delay the first reply event to verify admission timing is independent')
    parser.add_argument('--max-admission-median-ms', type=float)
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()

    source = Path(args.source).resolve()
    for path in (source / 'apps/api/src', source / 'packages/core/src'):
        sys.path.insert(0, str(path))

    import httpx

    from opendirector.agent.native import bundled_engine
    from opendirector.agent.skills import skills as skills_fn
    from opendirector.infrastructure.local_projects import LocalProjects
    from opendirector.wiring import configure_runtime
    from opendirector_api.main import create_app

    configure_runtime()
    temp_root = Path(tempfile.mkdtemp(prefix='opendirector-skill-bench-'))
    local = LocalProjects(temp_root)
    server = LoopbackServer(create_app(local))
    server.start()
    client = httpx.Client(
        base_url=f'http://127.0.0.1:{server.port}',
        headers={'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': str(uuid4())},
        timeout=httpx.Timeout(120.0, read=120.0))
    try:
        project_id, skill_root = create_fixture(temp_root, client, args.skills, args.padded)
        project_directory = skill_root.parents[1]
        url = f'/api/creation/projects/{project_id}/assistant/skills'
        api_ms, api_spawned = timed_api(client, url, args.warmup, args.runs)
        direct_ms, direct_spawned, catalog_size = timed_discovery(
            skills_fn, local.repository, project_directory, project_id, args.warmup, args.runs)
        admission = None
        admission_spawned = 0
        admission_calls = []
        if args.admission:
            from opendirector.application.library import skill_library
            from opendirector.infrastructure.model_configs import ModelConfigs
            import opendirector_api.agent as agent_module
            config = {
                'id': str(uuid4()), 'modelId': 'test-model', 'kind': 'agent',
                'url': 'http://models.test/v1', 'connectionType': 'api',
                'protocol': 'openai', 'authMode': 'none', 'apiKey': '',
            }
            ModelConfigs.resolve = lambda *a, **k: dict(config)
            ModelConfigs.list = lambda self: [dict(config)]
            agent_module.runtime_available = lambda _name: True

            async def stream(self, run):
                if args.first_reply_delay_ms:
                    await asyncio.sleep(args.first_reply_delay_ms / 1000)
                yield {'type': 'delta', 'text': 'ok'}

            agent_module.AgentRuntimes.stream = stream
            scans = []
            original_collect = getattr(skill_library, '_collect_readonly_root', None)
            if original_collect is not None:
                def collect(root_path):
                    scans.append(str(root_path))
                    return original_collect(root_path)
                skill_library._collect_readonly_root = collect
            project_base = f'/api/creation/projects/{project_id}'
            opened = client.post(project_base + '/open')
            if opened.status_code != 200:
                raise RuntimeError(f'project.open failed: {opened.status_code} {opened.text}')
            admission, admission_spawned, admission_calls = timed_admission(
                client, project_base, args.warmup, args.runs,
                scans if original_collect is not None else None)
            admission['snapshot'] = snapshot_stats(project_directory)
        fixture_sizes = [
            (skill_root / f'fixture-{index:03d}' / 'SKILL.md').stat().st_size
            for index in range(args.padded)
        ]
        result = {
            'source': str(source),
            'engine': bundled_engine(),
            'skills': args.skills,
            'catalogSize': catalog_size,
            'paddedDocuments': fixture_sizes,
            'warmup': args.warmup,
            'runs': args.runs,
            'skillsApi': {**summary(api_ms), 'subprocesses': api_spawned},
            'skillsDirect': {**summary(direct_ms), 'subprocesses': direct_spawned},
            'durationsMs': {'api': [round(value, 2) for value in api_ms],
                            'direct': [round(value, 2) for value in direct_ms]},
            **({'admission': admission} if admission is not None else {}),
            'firstReplyDelayMs': args.first_reply_delay_ms,
        }
        print(json.dumps(result, indent=2) if args.json else result)
        if args.require_no_subprocess and (api_spawned or direct_spawned or admission_spawned):
            raise SystemExit('skill benchmark spawned a subprocess')
        if args.max_median_ms is not None and result['skillsApi']['medianMs'] > args.max_median_ms:
            raise SystemExit(
                f"skills API median {result['skillsApi']['medianMs']}ms exceeds {args.max_median_ms}ms")
        if args.baseline_api_median_ms is not None \
                and result['skillsApi']['medianMs'] * 3 > args.baseline_api_median_ms:
            raise SystemExit(
                f"skills API median {result['skillsApi']['medianMs']}ms is not 3x faster than "
                f"baseline {args.baseline_api_median_ms}ms")
        if args.max_admission_median_ms is not None and admission is not None \
                and admission['accepted']['medianMs'] > args.max_admission_median_ms:
            raise SystemExit(
                f"admission median {admission['accepted']['medianMs']}ms exceeds "
                f"{args.max_admission_median_ms}ms")
    finally:
        client.close()
        server.close()


if __name__ == '__main__':
    main()
