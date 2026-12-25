"""Benchmark project skill discovery through the assistant skills endpoint."""
import argparse
import asyncio
import inspect
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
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


class SpawnCounter:
    def __init__(self):
        self.count = 0

    def __enter__(self):
        self._popen = subprocess.Popen
        counter = self

        def popen(*args, **kwargs):
            counter.count += 1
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
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()

    source = Path(args.source).resolve()
    for path in (source / 'apps/api/src', source / 'packages/core/src'):
        sys.path.insert(0, str(path))

    from fastapi.testclient import TestClient

    from opendirector.agent.native import bundled_engine
    from opendirector.agent.skills import skills as skills_fn
    from opendirector.infrastructure.local_projects import LocalProjects
    from opendirector.wiring import configure_runtime
    from opendirector_api.main import create_app

    configure_runtime()
    temp_root = Path(tempfile.mkdtemp(prefix='opendirector-skill-bench-'))
    local = LocalProjects(temp_root)
    client = TestClient(create_app(local), headers={
        'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': str(uuid4())})
    try:
        project_id, skill_root = create_fixture(temp_root, client, args.skills, args.padded)
        project_directory = skill_root.parents[1]
        url = f'/api/creation/projects/{project_id}/assistant/skills'
        api_ms, api_spawned = timed_api(client, url, args.warmup, args.runs)
        direct_ms, direct_spawned, catalog_size = timed_discovery(
            skills_fn, local.repository, project_directory, project_id, args.warmup, args.runs)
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
        }
        print(json.dumps(result, indent=2) if args.json else result)
        if args.require_no_subprocess and (api_spawned or direct_spawned):
            raise SystemExit('skill discovery spawned a subprocess')
        if args.max_median_ms is not None and result['skillsApi']['medianMs'] > args.max_median_ms:
            raise SystemExit(
                f"skills API median {result['skillsApi']['medianMs']}ms exceeds {args.max_median_ms}ms")
    finally:
        client.close()


if __name__ == '__main__':
    main()
