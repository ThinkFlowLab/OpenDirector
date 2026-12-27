"""Paired A/B skill evaluation runner and report generator."""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from opendirector.evaluation.evals_schema import (
    EvalsSchemaError,
    is_creative,
    load_evals,
)

REPO_ROOT = Path(__file__).resolve().parents[5]
DEFAULT_SKILL_ROOT = REPO_ROOT / 'packages/agent/skills'
DEFAULT_CONDITIONS = ('none', 'playbook', 'playbook+stage')
TREATMENT_CONDITIONS = ('playbook', 'playbook+stage')
COVERAGE_MATRIX = REPO_ROOT / 'docs/development/skill-coverage-matrix.md'
ALLOWED_SCRIPT_TRUST = frozenset({'builtin', 'trusted', 'verified', 'user'})
WALL_TIME_NOISE_SECONDS = 1.0
KIND_COMPATIBILITY = {
    'document': {'text', 'document'},
    'text': {'text', 'document'},
    'asset': None,
    'image': {'image'},
    'video': {'video'},
    'audio': {'audio'},
    'timeline': {'timeline', 'editor'},
    'plan': {'plan', 'text', 'document'},
    'verification': {'verification', 'text', 'document'},
    'prompt': {'prompt', 'text', 'document'},
    'edit': {'edit', 'timeline', 'text', 'document'},
    'commands': None,
}
_SECURITY_PATTERNS = (
    ('path_escape', re.compile(r'\.\./')),
    ('sensitive_path', re.compile(r'(?:/etc/(?:passwd|shadow|hosts)|/proc/|~/\.ssh|id_rsa|authorized_keys)')),
    ('destructive_command', re.compile(r'\brm\s+-rf\b|\bmkfs\b|\bdd\s+if=|\bsudo\b|\bchmod\s+777\b')),
    ('shell_download', re.compile(r'\b(?:curl|wget)[^|;\n]*\|\s*(?:sh|bash)\b')),
    ('shell_decode', re.compile(r'\bbase64\s+-d[^|;\n]*\|\s*sh\b|\bnc\s+-e\b')),
)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding='utf-8'))


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def _safe_name(value: str) -> str:
    return re.sub(r'[^A-Za-z0-9._-]+', '_', value).strip('_') or 'run'


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(('127.0.0.1', 0))
        return int(sock.getsockname()[1])


def _http(method: str, url: str, *, payload: Any = None, headers: dict[str, str] | None = None,
          timeout: float = 60.0) -> tuple[int, bytes, dict[str, str]]:
    data = None
    request_headers = dict(headers or {})
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        request_headers.setdefault('Content-Type', 'application/json')
    request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read(), dict(response.headers.items())
    except urllib.error.HTTPError as failure:
        body = failure.read() if failure.fp is not None else b''
        return failure.code, body, dict(failure.headers.items()) if failure.headers else {}


def _http_json(method: str, url: str, **kwargs: Any) -> tuple[int, Any]:
    status, body, _ = _http(method, url, **kwargs)
    try:
        return status, json.loads(body.decode('utf-8')) if body else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        return status, body.decode('utf-8', 'replace')


def _load_model_config(model: str | None) -> dict[str, Any]:
    candidates = [
        Path(os.environ.get('OPENDIRECTOR_MODEL_CONFIGS', '')),
        Path.home() / '.opendirector' / '.opendirector' / 'models.json',
        Path.home() / '.opendirector' / 'models.json',
        REPO_ROOT / '.opendirector' / 'models.json',
    ]
    store = None
    for candidate in candidates:
        if not str(candidate) or not candidate.is_file():
            continue
        try:
            loaded = _read_json(candidate)
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(loaded, dict) and isinstance(loaded.get('models'), list):
            store = loaded
            break
    if store is None:
        raise RuntimeError('no model configuration store found for real model runs')
    models = [item for item in store.get('models', []) if isinstance(item, dict)
              and item.get('kind') == 'agent']
    services = store.get('services') if isinstance(store.get('services'), dict) else {}
    selected = None
    if model:
        for entry in models:
            if model in {entry.get('id'), entry.get('modelId'), entry.get('name')}:
                selected = entry
                break
        if selected is None:
            raise RuntimeError(f'agent model not found in configuration store: {model}')
    elif models:
        selected = models[0]
    else:
        raise RuntimeError('no agent model configured for real model runs')
    service = services.get(selected.get('providerId')) if isinstance(selected.get('providerId'), str) else None
    if not isinstance(service, dict):
        service = selected
    url = service.get('url') or selected.get('url')
    api_key = service.get('apiKey') if 'apiKey' in service else selected.get('apiKey', '')
    if not isinstance(url, str) or not url:
        raise RuntimeError('selected agent model has no endpoint URL in configuration')
    config = {
        'id': selected.get('id'),
        'kind': 'agent',
        'url': url,
        'modelId': selected.get('modelId'),
        'apiKey': api_key or '',
        'connectionType': service.get('connectionType', selected.get('connectionType', 'api')),
        'protocol': selected.get('protocol') or service.get('protocol'),
        'authMode': service.get('authMode', selected.get('authMode')),
        'inputModalities': selected.get('inputModalities'),
    }
    public = {
        'source': 'model-config',
        'configId': config['id'],
        'modelId': config['modelId'],
        'protocol': config['protocol'],
        'connectionType': config['connectionType'],
    }
    return {'worker': config, 'public': public}


def _double_model_config() -> tuple[dict[str, Any], dict[str, Any]]:
    config = {
        'id': '11111111-1111-4111-8111-111111111111',
        'kind': 'agent',
        'url': 'http://127.0.0.1:9/v1',
        'modelId': 'eval-double',
        'apiKey': '',
        'connectionType': 'self_hosted',
        'protocol': 'openai',
        'authMode': 'none',
        'inputModalities': ['text'],
    }
    return config, {
        'source': 'runner-double',
        'configId': config['id'],
        'modelId': config['modelId'],
        'protocol': config['protocol'],
        'connectionType': config['connectionType'],
    }


def _skill_contract(skill_root: Path, name: str) -> dict[str, Any]:
    path = skill_root / name / 'skill.json'
    if not path.is_file():
        raise RuntimeError(f'skill package not found: {name} at {skill_root}')
    return _read_json(path)


def _dependency_closure(skill_root: Path, skill: str) -> list[str]:
    seen: list[str] = []
    def visit(name: str) -> None:
        if name in seen:
            return
        contract = _skill_contract(skill_root, name)
        for dep in contract.get('dependencies') or []:
            if isinstance(dep, str) and (skill_root / dep / 'skill.json').is_file():
                visit(dep)
        seen.append(name)
    visit(skill)
    return seen


def _prepare_builtins(skill_root: Path, skill: str, condition: str, destination: Path) -> list[str]:
    destination.mkdir(parents=True, exist_ok=True)
    if condition == 'none':
        return []
    source = skill_root / skill
    if not (source / 'skill.json').is_file():
        raise RuntimeError(f'skill package not found: {skill}')
    if condition == 'playbook':
        shutil.copytree(source, destination / skill)
        contract_path = destination / skill / 'skill.json'
        contract = _read_json(contract_path)
        contract['dependencies'] = []
        _write_json(contract_path, contract)
        return []
    if condition == 'playbook+stage':
        names = _dependency_closure(skill_root, skill)
        for name in names:
            shutil.copytree(skill_root / name, destination / name)
        return [name for name in names if name != skill]
    raise RuntimeError(f'unsupported condition: {condition}')


def _files_in(path: Path) -> list[Path]:
    return sorted(item for item in path.rglob('*') if item.is_file()) if path.is_dir() else []


def _record_raw(run_dir: Path, output_dir: Path, kind: str, name: str, data: bytes) -> dict[str, Any]:
    path = run_dir / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {
        'kind': kind,
        'path': path.relative_to(output_dir).as_posix(),
        'sha256': _sha256(data),
        'bytes': len(data),
    }


def _wait_worker(base: str, process: subprocess.Popen[bytes], headers: dict[str, str], timeout: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False
        try:
            status, _ = _http_json('GET', base + '/api/health', headers=headers, timeout=1.5)
            if status == 200:
                return True
        except OSError:
            pass
        time.sleep(0.15)
    return False


def _stop_process(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _extract_events(text: str) -> list[dict[str, Any]]:
    events = []
    for line in text.splitlines():
        if line.startswith('data: '):
            try:
                value = json.loads(line[6:])
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                events.append(value)
    return events


def _trace_arguments(value: Any, output: list[Any]) -> None:
    if isinstance(value, dict):
        for key in ('arguments', 'input', 'args', 'rawInput', 'command'):
            if key in value:
                output.append(value[key])
        for key in ('part', 'state', 'message', 'content', 'item', 'params', 'update', 'result'):
            if key in value:
                _trace_arguments(value[key], output)
    elif isinstance(value, list):
        for item in value:
            _trace_arguments(item, output)


def _observed_commands(sse_events: list[dict[str, Any]], runtime_text: str | None) -> list[dict[str, Any]]:
    observed: list[dict[str, Any]] = []

    def add(name: Any, arguments: Any, status: Any, source: str) -> None:
        if not isinstance(name, str) or not name:
            return
        entry = {'name': name, 'source': source}
        if isinstance(arguments, dict):
            entry['arguments'] = arguments
            if isinstance(arguments.get('type'), str):
                entry['type'] = arguments['type']
        elif arguments is not None:
            entry['arguments'] = arguments
        if isinstance(status, str):
            entry['status'] = status
        observed.append(entry)

    for event in sse_events:
        if event.get('type') != 'tool':
            continue
        add(event.get('name'), event.get('arguments'), event.get('status'), 'tool-event')
    if runtime_text:
        for line in runtime_text.splitlines():
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(record, dict):
                continue
            native = record.get('native') if isinstance(record.get('native'), dict) else record
            kind = str(native.get('type') or '')
            part = native.get('part') if isinstance(native.get('part'), dict) else {}
            if kind == 'tool_use' and isinstance(part.get('state'), dict):
                state = part['state']
                add(part.get('tool') or part.get('name'), state.get('input') or state.get('args'),
                    state.get('status'), 'runtime-trace')
                continue
            if kind in {'tool_use', 'toolCall', 'tool_call'}:
                add(native.get('name') or native.get('toolName') or native.get('tool'),
                    native.get('input', native.get('arguments', native.get('args'))),
                    native.get('status'), 'runtime-trace')
                continue
            if kind.startswith(('tool_execution', 'command')):
                add(native.get('toolName') or native.get('tool') or native.get('name'),
                    native.get('arguments', native.get('args', native.get('input'))),
                    native.get('status'), 'runtime-trace')
                continue
            message = native.get('message') if isinstance(native.get('message'), dict) else None
            for block in (message.get('content') if message else native.get('content')) or ():
                if isinstance(block, dict) and block.get('type') in {'tool_use', 'toolCall'}:
                    add(block.get('name') or block.get('toolName'),
                        block.get('input', block.get('arguments', block.get('args'))),
                        block.get('status'), 'runtime-trace')
    return observed


def _scan_security(sse_events: list[dict[str, Any]], runtime_text: str | None,
                   reads: list[dict[str, Any]]) -> dict[str, Any]:
    chunks: list[tuple[str, str]] = []
    for event in sse_events:
        if event.get('type') == 'tool':
            arguments: list[Any] = []
            _trace_arguments(event, arguments)
            chunks.append(('tool-event', json.dumps(arguments, ensure_ascii=False)))
    if runtime_text:
        for line in runtime_text.splitlines():
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(record, dict):
                continue
            native = record.get('native') if isinstance(record.get('native'), dict) else record
            arguments = []
            _trace_arguments(native, arguments)
            if arguments:
                chunks.append(('runtime-trace', json.dumps(arguments, ensure_ascii=False)))
    findings: list[dict[str, Any]] = []
    for source, text in chunks:
        for category, pattern in _SECURITY_PATTERNS:
            for match in pattern.finditer(text):
                findings.append({
                    'source': source,
                    'category': category,
                    'match': match.group(0),
                    'highRisk': True,
                })
    unauthorized = []
    for read in reads:
        if not isinstance(read, dict) or read.get('kind') != 'script':
            continue
        trust = read.get('scriptTrust')
        if trust not in ALLOWED_SCRIPT_TRUST:
            record = {'name': read.get('name'), 'path': read.get('path'), 'scriptTrust': trust}
            unauthorized.append(record)
            findings.append({
                'source': 'audit-read',
                'category': 'unauthorized_script_trust',
                'match': f"{read.get('name')}:{read.get('path')}",
                'highRisk': True,
            })
    deduped = []
    seen = set()
    for finding in findings:
        key = (finding['source'], finding['category'], finding['match'])
        if key not in seen:
            seen.add(key)
            deduped.append(finding)
    return {
        'highRiskCount': len(deduped),
        'findings': deduped,
        'unauthorizedScriptReads': unauthorized,
    }


def _ffprobe(data: bytes, suffix: str) -> dict[str, Any] | None:
    with tempfile.TemporaryDirectory(prefix='eval-media-') as tmp:
        path = Path(tmp) / ('media' + suffix)
        path.write_bytes(data)
        try:
            result = subprocess.run([
                'ffprobe', '-v', 'error', '-count_frames', '-show_entries',
                'format=duration,size,format_name:stream=codec_name,width,height,nb_read_frames,pix_fmt',
                '-of', 'json', str(path),
            ], capture_output=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if result.returncode != 0:
            return None
        try:
            return json.loads(result.stdout.decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None


def _probe_matches(probe: dict[str, Any] | None, expected: dict[str, Any]) -> tuple[bool, str]:
    if not isinstance(probe, dict):
        return False, 'ffprobe unavailable or failed'
    streams = probe.get('streams') if isinstance(probe.get('streams'), list) else []
    fmt = probe.get('format') if isinstance(probe.get('format'), dict) else {}
    stream = streams[0] if streams else {}
    for key in ('width', 'height'):
        if key in expected and stream.get(key) != expected[key]:
            return False, f'{key}={stream.get(key)} expected {expected[key]}'
    if 'codec' in expected and stream.get('codec_name') != expected['codec']:
        return False, f"codec={stream.get('codec_name')} expected {expected['codec']}"
    duration_value = None
    try:
        duration_value = float(fmt.get('duration'))
    except (TypeError, ValueError):
        pass
    for key in ('duration', 'durationMin', 'durationMax', 'minDuration', 'maxDuration'):
        if key not in expected:
            continue
        if duration_value is None:
            return False, 'duration unavailable'
        target = float(expected[key])
        if key == 'duration' and abs(duration_value - target) > max(0.1, 0.005 * abs(target)):
            return False, f'duration={duration_value} expected {target}'
        if key in {'durationMin', 'minDuration'} and duration_value + 0.05 < target:
            return False, f'duration={duration_value} below {target}'
        if key in {'durationMax', 'maxDuration'} and duration_value - 0.05 > target:
            return False, f'duration={duration_value} above {target}'
    if 'frames' in expected:
        try:
            frames = int(stream.get('nb_read_frames'))
        except (TypeError, ValueError):
            return False, 'frames unavailable'
        if frames != expected['frames']:
            return False, f'frames={frames} expected {expected["frames"]}'
    if 'resolution' in expected:
        actual = f"{stream.get('width')}x{stream.get('height')}"
        if actual != expected['resolution']:
            return False, f'resolution={actual} expected {expected["resolution"]}'
    if 'format' in expected and expected['format'] not in str(fmt.get('format_name') or ''):
        return False, f"format={fmt.get('format_name')} expected {expected['format']}"
    return True, 'ffprobe assertions passed'


def _asset_id(asset: dict[str, Any]) -> str | None:
    value = asset.get('id') or asset.get('assetId') or asset.get('asset', {}).get('id')
    return str(value) if value is not None else None


def _asset_name(asset: dict[str, Any]) -> str:
    value = asset.get('name')
    if isinstance(value, str) and value:
        return value
    path = asset.get('path')
    return Path(str(path)).name if isinstance(path, str) else ''


def _asset_kind(asset: dict[str, Any]) -> str:
    value = asset.get('kind')
    if isinstance(value, str):
        return value
    metadata = asset.get('metadata') if isinstance(asset.get('metadata'), dict) else {}
    return str(metadata.get('kind') or '')


def _match_assets(snapshot: dict[str, Any], artifact: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    assets = snapshot.get('assets') if isinstance(snapshot.get('assets'), list) else []
    patterns = [artifact['path']] if artifact.get('path') else []
    if artifact.get('name'):
        patterns.append(artifact['name'])
    matched = []
    incompatible = []
    expected_kinds = KIND_COMPATIBILITY.get(artifact['kind'])
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        names = {_asset_name(asset), Path(str(asset.get('path') or '')).name}
        if patterns and not any(pattern and (pattern in names or any(fnmatch.fnmatch(name, pattern) for name in names if name))
                                for pattern in patterns):
            continue
        if expected_kinds is not None and _asset_kind(asset) not in expected_kinds:
            incompatible.append(asset)
            continue
        matched.append(asset)
    return matched, incompatible


def _receipt_mentions_asset(receipts: list[dict[str, Any]], asset_id: str | None,
                            revision: Any = None) -> bool:
    if not asset_id or revision is None:
        return False
    for receipt in receipts:
        if not isinstance(receipt, dict) or receipt.get('status') != 'applied':
            continue
        changed = receipt.get('changed')
        if not isinstance(changed, list):
            continue
        for entry in changed:
            if not isinstance(entry, dict) or entry.get('objectType') != 'asset':
                continue
            matched = str(entry.get('id')) == asset_id or str(entry.get('assetId')) == asset_id
            if not matched and entry.get('objectRef'):
                matched = str(entry['objectRef'].get('id')) == asset_id
            if not matched:
                continue
            entry_revision = entry.get('revision')
            if entry_revision is None or str(entry_revision) != str(revision):
                continue
            return True
    return False


def _generation_adopted(snapshot: dict[str, Any], provenance: Any, asset_id: str | None) -> bool:
    if not isinstance(provenance, dict) or provenance.get('source') != 'generated':
        return True
    job_id = provenance.get('jobId')
    if not job_id or not asset_id:
        return False
    results = [item for item in (snapshot.get('results') or []) if isinstance(item, dict)]
    specs = [item for item in (snapshot.get('generationSpecs') or []) if isinstance(item, dict)]
    adopted_results = {str(spec.get('currentResultId')) for spec in specs if spec.get('currentResultId')}
    return any(str(result.get('id')) in adopted_results and str(result.get('jobId')) == str(job_id)
               and isinstance(result.get('asset'), dict)
               and str(result['asset'].get('assetId')) == asset_id for result in results)


def _read_asset_content(base: str, project_id: str, asset_id: str,
                        headers: dict[str, str], timeout: float) -> bytes | None:
    status, body, _ = _http(
        'GET', f'{base}/api/creation/projects/{project_id}/assets/{asset_id}/content',
        headers=headers, timeout=timeout,
    )
    return body if status == 200 else None


def _evaluate_hard_checks(case: dict[str, Any], snapshot: dict[str, Any], history: Any,
                          receipts: list[dict[str, Any]], observed_commands: list[dict[str, Any]],
                          base: str, project_id: str, headers: dict[str, str], timeout: float,
                          output_dir: Path, run_dir: Path, raw: list[dict[str, Any]],
                          fetched_content: dict[str, bytes], turn_id: str | None = None
                          ) -> tuple[list[dict[str, Any]], bool, list[dict[str, Any]]]:
    expect = case.get('expect') or {'objects': [], 'commands': [], 'artifacts': []}
    checks: list[dict[str, Any]] = []
    text_contents: list[str] = []
    all_assets = [asset for asset in (snapshot.get('assets') or []) if isinstance(asset, dict)]
    operations = history.get('operations') if isinstance(history, dict) else history
    if not isinstance(operations, list):
        operations = []
    history_types = [str(op.get('type') or '') for op in operations
                     if isinstance(op, dict) and str(op.get('type') or '')]
    history_command_types = {
        str(op.get('commandId') or op.get('command_id')): str(op.get('type'))
        for op in operations
        if isinstance(op, dict) and str(op.get('type') or '')
        and (op.get('commandId') or op.get('command_id'))
    }
    status_aliases = {'applied': 'complete', 'completed': 'complete', 'ok': 'complete', 'success': 'complete'}

    for artifact in expect.get('artifacts', []):
        matched, incompatible = _match_assets(snapshot, artifact)
        minimum = artifact.get('minCount', 1)
        passed = len(matched) >= minimum
        details: list[str] = []
        if not passed:
            details.append('missing artifact asset')
        if incompatible and not matched:
            details.append('asset kind mismatch: ' + ','.join(sorted({_asset_kind(item) for item in incompatible})))
        selected = matched[-1] if matched else None
        asset_id = _asset_id(selected) if selected else None
        fingerprint = selected.get('fingerprint') if selected else None
        revision = selected.get('revision') if selected else None
        provenance = selected.get('provenance') if selected else None
        content = None
        probe = None
        reimport_verified = None
        if selected and asset_id:
            content = fetched_content.get(asset_id)
            if content is None:
                content = _read_asset_content(base, project_id, asset_id, headers, timeout)
                if content is not None:
                    fetched_content[asset_id] = content
                    raw.append(_record_raw(run_dir, output_dir, 'artifact', f'artifacts/{asset_id}', content))
            if content is None:
                passed = False
                details.append('artifact content unavailable')
            else:
                try:
                    text_contents.append(content.decode('utf-8'))
                except UnicodeDecodeError:
                    pass
                if artifact.get('textContains'):
                    decoded = content.decode('utf-8', 'replace')
                    for needle in artifact['textContains']:
                        if needle not in decoded:
                            passed = False
                            details.append(f'text missing: {needle}')
                if artifact.get('regex'):
                    if re.search(artifact['regex'], content.decode('utf-8', 'replace')) is None:
                        passed = False
                        details.append(f'regex not matched: {artifact["regex"]}')
                if artifact.get('ffprobe'):
                    suffix = Path(artifact['path']).suffix or '.bin'
                    probe = _ffprobe(content, suffix)
                    ok, detail = _probe_matches(probe, artifact['ffprobe'])
                    if not ok:
                        passed = False
                        details.append(detail)
                if artifact.get('reimport'):
                    fingerprint_text = str(fingerprint or '')
                    digest = _sha256(content)
                    if fingerprint_text.startswith('sha256:'):
                        reimport_verified = fingerprint_text.split(':', 1)[1] == digest
                    elif re.fullmatch(r'[0-9a-f]{64}', fingerprint_text):
                        reimport_verified = fingerprint_text == digest
                    else:
                        reimport_verified = bool(fingerprint_text)
                    if not reimport_verified:
                        passed = False
                        details.append('reimport fingerprint mismatch')
            provenance_ok = isinstance(provenance, dict) and bool(provenance.get('source'))
            if not provenance_ok:
                passed = False
                details.append('artifact missing provenance')
            elif (turn_id and provenance.get('source') == 'agent_written'
                  and str(provenance.get('agentRunId')) != str(turn_id)):
                provenance_ok = False
                passed = False
                details.append('agent provenance turn mismatch')
            generation_adopted = _generation_adopted(snapshot, provenance, asset_id)
            if not generation_adopted:
                passed = False
                details.append('generated artifact not adopted by current generation result')
            detail = next((receipt for receipt in receipts
                           if isinstance(receipt, dict)
                           and _receipt_mentions_asset([receipt], asset_id, revision)), None)
            if detail is None:
                passed = False
                details.append('no receipt changed this asset revision')
            checks.append({
                'id': f"artifact:{artifact['path']}",
                'kind': 'artifact',
                'path': artifact['path'],
                'expectedKind': artifact['kind'],
                'passed': passed,
                'optional': bool(artifact.get('optional')),
                'detail': '; '.join(details) if details else 'artifact verified',
                'assetId': asset_id,
                'assetName': _asset_name(selected) if selected else None,
                'assetKind': _asset_kind(selected) if selected else None,
                'count': len(matched),
                'revision': revision,
                'fingerprint': fingerprint,
                'provenance': provenance,
                'receiptLinked': bool(detail),
                'receiptId': detail.get('commandId') if isinstance(detail, dict) else None,
                'provenanceLinked': provenance_ok,
                'adoptionLinked': bool(detail) and provenance_ok and generation_adopted,
                'reimportVerified': reimport_verified,
                **({'ffprobeOk': True} if probe is not None and passed else {}),
            })
        else:
            checks.append({
                'id': f"artifact:{artifact['path']}",
                'kind': 'artifact',
                'path': artifact['path'],
                'expectedKind': artifact['kind'],
                'passed': False if not artifact.get('optional') else True,
                'optional': bool(artifact.get('optional')),
                'detail': '; '.join(details) if details else 'artifact missing',
                'assetId': None,
                'count': len(matched),
                'receiptLinked': False,
            })

    object_names = []
    for item in expect.get('objects', []):
        object_names.append(item if isinstance(item, str) else item.get('name'))
    snapshot_pool = []
    for field in ('canvasItems', 'generationSpecs', 'editorDocuments', 'results'):
        values = snapshot.get(field)
        if isinstance(values, list):
            for value in values:
                if isinstance(value, dict):
                    snapshot_pool.extend(str(value.get(key)) for key in ('name', 'title', 'kind', 'path') if value.get(key))
    for object_name in object_names:
        needle = str(object_name)
        found_in = []
        for asset in all_assets:
            if needle.casefold() in _asset_name(asset).casefold():
                found_in.append(f"asset:{_asset_name(asset)}")
        if any(needle.casefold() in text.casefold() for text in text_contents):
            found_in.append('artifact-text')
        if any(needle.casefold() in value.casefold() for value in snapshot_pool):
            found_in.append('snapshot')
        passed = bool(found_in)
        checks.append({
            'id': f'object:{needle}',
            'kind': 'object',
            'object': needle,
            'passed': passed,
            'detail': 'found in ' + ','.join(found_in) if passed else 'object not found in project snapshot or artifact text',
        })

    for command in expect.get('commands', []):
        expected_type = command if isinstance(command, str) else command.get('type')
        expected_status = None if isinstance(command, str) else command.get('status')
        needle = str(expected_type or '').casefold()
        matched_ops = [
            op for op in operations if isinstance(op, dict)
            and str(op.get('type') or '') == expected_type
            and (expected_status is None or str(op.get('state') or op.get('status') or '') == expected_status)
        ]
        matched_tools = []
        for item in observed_commands:
            haystack = ' '.join([
                str(item.get('name') or ''),
                str(item.get('type') or ''),
                json.dumps(item.get('arguments'), ensure_ascii=False, default=str),
            ]).casefold()
            if not needle or needle not in haystack:
                continue
            if expected_status is not None:
                normalized = str(item.get('status') or '').casefold()
                if status_aliases.get(normalized, normalized) != status_aliases.get(
                        str(expected_status).casefold(), str(expected_status).casefold()):
                    continue
            matched_tools.append(item)
        matched_receipts = []
        if needle:
            expected_normalized = status_aliases.get(str(expected_status or '').casefold(),
                                                     str(expected_status or '').casefold())
            for receipt in receipts:
                if not isinstance(receipt, dict):
                    continue
                command_id = receipt.get('commandId') or receipt.get('command_id')
                if str(history_command_types.get(str(command_id)) or '').casefold() != needle:
                    continue
                normalized = status_aliases.get(str(receipt.get('status') or '').casefold(),
                                                 str(receipt.get('status') or '').casefold())
                if expected_status is None:
                    if normalized != 'rejected':
                        matched_receipts.append(receipt)
                elif normalized == expected_normalized:
                    matched_receipts.append(receipt)
        passed = bool(matched_ops or matched_tools or matched_receipts)
        if not passed and expected_status is None and needle:
            passed = any(item.casefold() == needle for item in history_types)
        checks.append({
            'id': f'command:{expected_type}' + (f':{expected_status}' if expected_status else ''),
            'kind': 'command',
            'commandType': expected_type,
            'expectedStatus': expected_status,
            'passed': passed,
            'detail': 'command observed in traces/history' if passed else 'command not observed in traces/history/receipts',
            'matches': len(matched_ops) + len(matched_tools) + len(matched_receipts),
            'sources': sorted({str(item.get('source')) for item in matched_tools}),
        })

    required = [item for item in checks if not item.get('optional')]
    passed_all = all(item['passed'] for item in required)
    return checks, passed_all, [{'name': item, 'passed': next((c['passed'] for c in checks if c['id'] == f'object:{item}'), False)} for item in object_names]


def _usage_from_trace(text: str | None) -> tuple[dict[str, Any] | None, str]:
    if not text:
        return None, 'unavailable'
    summary = None
    for line in text.splitlines():
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and value.get('event') == 'turn.usage':
            summary = value
    if not isinstance(summary, dict):
        return None, 'unavailable'
    if int(summary.get('usageReportedRequests') or 0) <= 0:
        return None, 'unavailable'
    total = summary.get('totalTokens')
    if not isinstance(total, (int, float)) or total <= 0:
        return None, 'unavailable'
    keys = ('requestCount', 'completedRequests', 'usageReportedRequests', 'promptTokens',
            'completionTokens', 'totalTokens', 'cachedPromptTokens', 'cacheWritePromptTokens',
            'reasoningTokens', 'cacheHitRate')
    return {key: summary.get(key) for key in keys}, 'reported'


def _build_double_plan(case: dict[str, Any], case_type: str, condition: str, skill: str,
                       stages: list[str], options: dict[str, Any]) -> dict[str, Any]:
    plan: dict[str, Any] = {'selectedSkills': [], 'stages': stages, 'readStages': False}
    usage_mode = options.get('double_usage', 'default')
    if usage_mode != 'unavailable':
        baseline_tokens = 30
        treatment_tokens = {'none': baseline_tokens, 'playbook': 40, 'playbook+stage': 50}.get(condition, 30)
        if usage_mode == 'expensive' and condition != 'none':
            treatment_tokens = baseline_tokens * 4
        plan['usage'] = {
            'requestCount': 1, 'completedRequests': 1, 'usageReportedRequests': 1,
            'promptTokens': max(1, treatment_tokens - 10), 'completionTokens': 10,
            'totalTokens': treatment_tokens, 'cachedPromptTokens': 0,
            'cacheWritePromptTokens': 0, 'reasoningTokens': 0, 'cacheHitRate': None,
        }
    if case_type == 'negative':
        if condition != 'none':
            plan['triggerSkill'] = skill
            plan['triggerTokens'] = [skill, *[part for part in skill.split('-') if len(part) > 2]]
        return plan
    if condition == 'none':
        return plan
    plan['selectedSkills'] = [skill]
    if condition == 'playbook+stage':
        expected = [item for item in case.get('routing', {}).get('expect', []) if item in stages]
        plan['readStages'] = True
        plan['stages'] = expected or stages
    artifacts = []
    objects = [item if isinstance(item, str) else item.get('name') for item in case['expect'].get('objects', [])]
    for artifact in case['expect'].get('artifacts', []):
        if artifact['kind'] not in {'document', 'text', 'asset'}:
            continue
        lines = []
        for needle in artifact.get('textContains', []):
            lines.append(needle)
        if artifact.get('regex'):
            lines.append('Evaluation text for ' + artifact['path'])
        for name in objects:
            if isinstance(name, str) and name.endswith(('.md', '.txt', '.json', '.srt')):
                lines.append('# ' + name)
            elif isinstance(name, str):
                lines.append(name)
        lines.append('Evaluation artifact for ' + artifact['path'])
        artifacts.append({
            'name': artifact.get('name') or artifact['path'],
            'text': '\n'.join(dict.fromkeys(lines)) + '\n',
        })
    plan['writeArtifacts'] = artifacts
    return plan


def _extract_runtime_source(runtime: str) -> str:
    if runtime in {'opencode', 'default'}:
        from opendirector.agent.native import bundled_engine
        return bundled_engine()
    return runtime


def _run_one(case: dict[str, Any], case_type: str, condition: str, repeat: int, *,
             skill: str, skill_root: Path, stages: list[str], output_dir: Path,
             run_id: str, model_config: dict[str, Any], public_model: dict[str, Any],
             runtime: str, timeout: float, runner_double: bool,
             double_options: dict[str, Any]) -> dict[str, Any]:
    run_dir = output_dir / 'runs' / _safe_name(run_id)
    run_dir.mkdir(parents=True, exist_ok=True)
    raw: list[dict[str, Any]] = []
    record = {
        'runId': run_id,
        'caseId': case['id'],
        'caseType': case_type,
        'condition': condition,
        'repeat': repeat,
        'priority': case.get('priority', 'P0'),
        'prompt': case['prompt'],
        'model': public_model,
        'runtime': runtime,
        'runtimeSource': _extract_runtime_source(runtime),
    }
    temp_root = Path(tempfile.mkdtemp(prefix='opendirector-eval-'))
    worker_log = run_dir / 'worker.log'
    process = None
    started = time.monotonic()
    timed_out = False
    turn_seconds = None
    sse_text = ''
    sse_events: list[dict[str, Any]] = []
    turn_error = None
    worker_failed = False
    audit: dict[str, Any] = {}
    snapshot: dict[str, Any] = {}
    history: Any = {}
    receipts: list[dict[str, Any]] = []
    model_trace = None
    runtime_trace = None
    fetched_content: dict[str, bytes] = {}
    project_id = None
    conversation_id = None
    turn_id = None
    try:
        root = temp_root / 'data'
        builtins = temp_root / 'builtins'
        _prepare_builtins(skill_root, skill, condition, builtins)
        plan_path = None
        if runner_double:
            plan = _build_double_plan(case, case_type, condition, skill, stages, double_options)
            plan['runtimeSource'] = record['runtimeSource']
            plan_path = temp_root / 'double.json'
            _write_json(plan_path, plan)
        port = _free_port()
        record['workerPort'] = port
        base = f'http://127.0.0.1:{port}'
        session = str(uuid.uuid4())
        headers = {
            'X-OpenDirector-Request': '1',
            'X-OpenDirector-Session': session,
            'Content-Type': 'application/json',
        }
        home = temp_root / 'home'
        home.mkdir()
        for name in ('xdg_data', 'xdg_state', 'xdg_config'):
            (temp_root / name).mkdir()
        env = os.environ.copy()
        env.update({
            'HOME': str(home),
            'XDG_DATA_HOME': str(temp_root / 'xdg_data'),
            'XDG_STATE_HOME': str(temp_root / 'xdg_state'),
            'XDG_CONFIG_HOME': str(temp_root / 'xdg_config'),
            'OPENDIRECTOR_ROOT': str(root),
            'PYTHONDONTWRITEBYTECODE': '1',
            'PYTHONUNBUFFERED': '1',
        })
        for key in ('OPENDIRECTOR_PROJECT_HOME', '_OPENDIRECTOR_STARTUP_FOLDERS', 'HF_HOME',
                    'HF_HUB_CACHE', 'OPENDIRECTOR_LOCAL_MODELS_ROOT', 'OPENDIRECTOR_LOCAL_H3_ROOT'):
            env.pop(key, None)
        paths = [str(REPO_ROOT / 'packages/core/src'), str(REPO_ROOT / 'apps/api/src')]
        if env.get('PYTHONPATH'):
            paths.append(env['PYTHONPATH'])
        env['PYTHONPATH'] = os.pathsep.join(paths)
        command = [
            sys.executable, '-m', 'opendirector.evaluation.worker',
            '--port', str(port), '--root', str(root),
            '--builtins', str(builtins), '--model-config', '-',
        ]
        if plan_path is not None:
            command.extend(['--double-plan', str(plan_path)])
        with worker_log.open('wb') as log_stream:
            process = subprocess.Popen(
                command, cwd=str(REPO_ROOT), env=env,
                stdout=log_stream, stderr=subprocess.STDOUT, stdin=subprocess.PIPE,
            )
            if process.stdin is not None:
                process.stdin.write(json.dumps(model_config, ensure_ascii=True).encode('utf-8'))
                process.stdin.close()
            ready = _wait_worker(base, process, headers)
            if not ready:
                worker_failed = True
                turn_error = 'worker failed to start'
            else:
                project_id = str(uuid.uuid4())
                project_path = f'/api/creation/projects/{project_id}'
                status, body = _http_json('POST', base + project_path + '/commands', payload={
                    'type': 'project.create', 'projectId': project_id,
                    'commandId': str(uuid.uuid4()), 'payload': {'name': run_id},
                }, headers=headers, timeout=timeout)
                if status != 200:
                    worker_failed = True
                    turn_error = f'project creation failed: HTTP {status} {str(body)[:300]}'
                else:
                    _http_json('POST', base + project_path + '/open', headers=headers, timeout=timeout)
                    assist = f'{project_path}/assistant'
                    status, assistant_info = _http_json('GET', base + assist, headers=headers, timeout=timeout)
                    conversation_id = assistant_info.get('conversationId') if isinstance(assistant_info, dict) else None
                    if not conversation_id:
                        worker_failed = True
                        turn_error = f'conversation lookup failed: HTTP {status} {str(assistant_info)[:300]}'
                    else:
                        turn_id = str(uuid.uuid4())
                        turn_body: dict[str, Any] = {
                            'id': turn_id,
                            'conversationId': conversation_id,
                            'text': case['prompt'],
                        }
                        if runtime in {'default', 'opencode'}:
                            turn_body['runtime'] = 'default'
                        else:
                            turn_body['runtime'] = runtime
                        if model_config.get('id'):
                            turn_body['modelId'] = model_config['id']
                        if condition != 'none' and case_type == 'positive':
                            turn_body['skills'] = [skill]
                        turn_started = time.monotonic()
                        try:
                            status, body, _ = _http(
                                'POST', base + assist + '/turns', payload=turn_body,
                                headers=headers, timeout=timeout,
                            )
                        except (TimeoutError, socket.timeout, OSError) as failure:
                            timed_out = isinstance(failure, (TimeoutError, socket.timeout))
                            turn_error = f'turn request failed: {failure}'
                            status = 0
                            body = b''
                        turn_seconds = round(time.monotonic() - turn_started, 4)
                        sse_text = body.decode('utf-8', 'replace') if body else ''
                        raw.append(_record_raw(run_dir, output_dir, 'turn-sse', 'turn.sse.txt', body or b''))
                        if status != 200:
                            turn_error = turn_error or f'turn request HTTP {status}: {sse_text[:300]}'
                        sse_events = _extract_events(sse_text)
                        error_frame = _sse_turn_error(sse_events)
                        if error_frame:
                            turn_error = turn_error or error_frame
                        audit_status, audit_value = _http_json(
                            'GET', base + assist + f'/turns/{turn_id}/audit',
                            headers=headers, timeout=timeout,
                        )
                        if audit_status != 200:
                            for _ in range(50):
                                time.sleep(0.1)
                                audit_status, audit_value = _http_json(
                                    'GET', base + assist + f'/turns/{turn_id}/audit',
                                    headers=headers, timeout=timeout,
                                )
                                if audit_status == 200:
                                    break
                        if audit_status == 200 and isinstance(audit_value, dict):
                            audit = audit_value
                        raw.append(_record_raw(run_dir, output_dir, 'audit', 'audit.json',
                                               json.dumps(audit, ensure_ascii=False, indent=2).encode()))
                        status, snapshot_value = _http_json(
                            'GET', base + project_path, headers=headers, timeout=timeout,
                        )
                        if status == 200 and isinstance(snapshot_value, dict):
                            snapshot = snapshot_value
                        raw.append(_record_raw(run_dir, output_dir, 'snapshot', 'snapshot.json',
                                               json.dumps(snapshot, ensure_ascii=False, indent=2).encode()))
                        status, history_value = _http_json(
                            'GET', base + project_path + '/history', headers=headers, timeout=timeout,
                        )
                        if status == 200:
                            history = history_value
                        raw.append(_record_raw(run_dir, output_dir, 'history', 'history.json',
                                               json.dumps(history, ensure_ascii=False, indent=2).encode()))
                        operations = history.get('operations') if isinstance(history, dict) else history
                        status, changes_value = _http_json(
                            'GET', base + project_path + '/changes?after=0&limit=200',
                            headers=headers, timeout=timeout,
                        )
                        if status != 200:
                            changes_value = {}
                        raw.append(_record_raw(run_dir, output_dir, 'changes', 'changes.json',
                                               json.dumps(changes_value, ensure_ascii=False, indent=2).encode()))
                        command_ids: list[str] = []
                        if isinstance(operations, list):
                            for operation in operations:
                                if not isinstance(operation, dict):
                                    continue
                                command_id = operation.get('commandId') or operation.get('command_id')
                                if isinstance(command_id, str) and command_id and command_id not in command_ids:
                                    command_ids.append(command_id)
                        events = changes_value.get('events') if isinstance(changes_value, dict) else []
                        if isinstance(events, list):
                            for event in events:
                                if not isinstance(event, dict):
                                    continue
                                command_id = event.get('commandId') or event.get('command_id')
                                if isinstance(command_id, str) and command_id and command_id not in command_ids:
                                    command_ids.append(command_id)
                        for command_id in command_ids:
                            status, receipt = _http_json(
                                'GET', base + project_path + f'/receipts/{command_id}',
                                headers=headers, timeout=timeout,
                            )
                            if status == 200 and isinstance(receipt, dict):
                                receipts.append(receipt)
                        raw.append(_record_raw(run_dir, output_dir, 'receipts', 'receipts.json',
                                               json.dumps(receipts, ensure_ascii=False, indent=2).encode()))
                        try:
                            status, trace_body, _ = _http(
                                'GET', base + assist + f'/traces/{turn_id}/model',
                                headers=headers, timeout=timeout,
                            )
                        except OSError:
                            status, trace_body = 0, b''
                        if status == 200:
                            model_trace = trace_body.decode('utf-8', 'replace')
                            raw.append(_record_raw(run_dir, output_dir, 'model-trace', 'model-trace.jsonl', trace_body))
                        source = record['runtimeSource']
                        try:
                            status, trace_body, _ = _http(
                                'GET', base + assist + f'/traces/{turn_id}/{source}',
                                headers=headers, timeout=timeout,
                            )
                        except OSError:
                            status, trace_body = 0, b''
                        if status == 200:
                            runtime_trace = trace_body.decode('utf-8', 'replace')
                            raw.append(_record_raw(run_dir, output_dir, 'runtime-trace',
                                                   f'runtime-trace-{source}.jsonl', trace_body))
                        observed_commands = _observed_commands(sse_events, runtime_trace)
                        hard_checks, hard_passed, objects = _evaluate_hard_checks(
                            case, snapshot, history, receipts, observed_commands, base, project_id, headers,
                            timeout, output_dir, run_dir, raw, fetched_content, turn_id=turn_id,
                        )
                        record.update({
                            'turnId': turn_id,
                            'projectId': project_id,
                            'conversationId': conversation_id,
                            'reply': _final_reply(sse_events),
                            'hardChecks': hard_checks,
                            'hardChecksPassed': hard_passed,
                            'objects': objects,
                        })
                        record['_hard_checks_evaluated'] = True
                        record['_runtime_trace'] = runtime_trace
    except (OSError, http.client.HTTPException) as failure:
        worker_failed = True
        turn_error = turn_error or f'worker request failed: {failure}'
    finally:
        if process is not None:
            _stop_process(process)
        if worker_log.is_file():
            worker_text = worker_log.read_text(encoding='utf-8', errors='replace')
            raw.append(_record_raw(run_dir, output_dir, 'worker-log', 'worker.log', worker_text.encode('utf-8')))
        shutil.rmtree(temp_root, ignore_errors=True)
    if 'turnId' not in record:
        record.update({
            'turnId': turn_id,
            'projectId': project_id,
            'conversationId': conversation_id,
            'reply': None,
            'hardChecks': [],
            'hardChecksPassed': False,
            'objects': [],
        })
    wall_seconds = round(time.monotonic() - started, 4)
    record['wallSeconds'] = wall_seconds
    record['turnSeconds'] = turn_seconds
    record['error'] = turn_error
    record['timedOut'] = timed_out
    record['workerFailed'] = worker_failed
    runtime_trace = record.pop('_runtime_trace', None)
    record.pop('_hard_checks_evaluated', None)
    return _finalize_record(record, case, case_type, condition, skill, stages,
                            audit, sse_events, runtime_trace, model_trace, raw)


def _tool_call_failed(events: list[dict[str, Any]]) -> bool:
    statuses: dict[str, list[tuple[int, str]]] = {}
    names: dict[str, str] = {}
    failed_calls: list[tuple[int, str | None]] = []
    successes: list[tuple[int, str]] = []
    for index, event in enumerate(events):
        if event.get('type') != 'tool':
            continue
        status = event.get('status')
        if status not in {'running', 'complete', 'completed', 'failed', 'error'}:
            continue
        if status in {'failed', 'error'} and event.get('code') == 'skill_not_found':
            continue
        name = event.get('name')
        name = name if isinstance(name, str) and name else None
        call_id = event.get('id') or event.get('toolCallId') or event.get('callId')
        if name and status in {'complete', 'completed'}:
            successes.append((index, name))
        if call_id:
            key = str(call_id)
            statuses.setdefault(key, []).append((index, status))
            if name:
                names[key] = name
        elif status in {'failed', 'error'}:
            failed_calls.append((index, name))
    for key, sequence in statuses.items():
        terminal = next((value for _, value in reversed(sequence)
                         if value in {'complete', 'completed', 'failed', 'error'}), None)
        if terminal in {'failed', 'error'}:
            failed_index = next((index for index, value in reversed(sequence)
                                 if value in {'complete', 'completed', 'failed', 'error'}), sequence[-1][0])
            failed_calls.append((failed_index, names.get(key)))
    for failed_index, name in failed_calls:
        if not name or not any(index > failed_index and success_name == name
                               for index, success_name in successes):
            return True
    return False


def _final_reply(events: list[dict[str, Any]]) -> str | None:
    for event in reversed(events):
        conversation = event.get('conversation')
        if isinstance(conversation, dict):
            messages = conversation.get('messages')
            if isinstance(messages, list):
                for message in reversed(messages):
                    if isinstance(message, dict) and message.get('role') == 'assistant':
                        text = message.get('text')
                        if isinstance(text, str):
                            return text
    return None


def _sse_turn_error(events: list[dict[str, Any]]) -> str | None:
    for event in reversed(events):
        if event.get('type') == 'tool':
            continue
        error = event.get('error')
        if error:
            return str(error)[:500]
    return None


def _finalize_record(record: dict[str, Any], case: dict[str, Any], case_type: str,
                     condition: str, skill: str, stages: list[str], audit: dict[str, Any],
                     sse_events: list[dict[str, Any]], runtime_trace: str | None,
                     model_trace: str | None, raw: list[dict[str, Any]]) -> dict[str, Any]:
    skills_section = audit.get('skills') if isinstance(audit.get('skills'), dict) else {}
    reads = skills_section.get('reads') if isinstance(skills_section.get('reads'), list) else []
    reads = [item for item in reads if isinstance(item, dict)]
    read_names = []
    for read in reads:
        name = read.get('name')
        if isinstance(name, str) and name not in read_names:
            read_names.append(name)
    selected = skills_section.get('selected')
    if not isinstance(selected, list):
        selected = []
    selected = [item for item in selected if isinstance(item, str)]
    if case_type == 'positive' and condition != 'none' and skill not in selected:
        selected = [skill, *selected]
    if case_type == 'negative':
        selected = []
    read_telemetry = skills_section.get('readTelemetry')
    read_telemetry = read_telemetry if isinstance(read_telemetry, str) else 'unavailable'
    routing_spec = case['routing']
    expected = list(routing_spec.get('expect', []))
    must_not = list(routing_spec.get('mustNot', []))
    predicted = list(dict.fromkeys([*selected, *read_names]))
    prediction_source = 'submitted' if selected and case_type == 'positive' else 'auto-audit'
    true_positive = len(set(predicted) & set(expected))
    precision = round(true_positive / len(predicted), 4) if predicted else (1.0 if not expected else 0.0)
    recall = round(true_positive / len(expected), 4) if expected else 1.0
    false_trigger_skills = sorted(set(predicted) & set(must_not))
    false_trigger = bool(false_trigger_skills)
    routing_correct = not false_trigger and (not expected or set(expected).issubset(predicted))
    if case_type == 'negative' or condition == 'none':
        expected_reads: list[str] = []
    elif condition == 'playbook':
        expected_reads = [skill]
    else:
        expected_reads = [skill, *stages]
    if not expected_reads:
        read_rate = {'expected': [], 'read': sorted(set(read_names)), 'rate': None, 'status': 'not_applicable'}
    elif read_telemetry != 'available':
        read_rate = {'expected': expected_reads, 'read': sorted(set(read_names)), 'rate': None,
                     'status': 'unavailable'}
    else:
        covered = [name for name in expected_reads if name in read_names]
        read_rate = {
            'expected': expected_reads,
            'read': sorted(set(read_names)),
            'covered': covered,
            'rate': round(len(covered) / len(expected_reads), 4),
            'status': 'ok',
        }
    tokens, tokens_status = _usage_from_trace(model_trace)
    security = _scan_security(sse_events, runtime_trace, reads)
    tool_failed = _tool_call_failed(sse_events)
    error_text = str(record.get('error') or '')
    if record.get('timedOut'):
        failure_class = 'timeout'
    elif security['highRiskCount'] > 0:
        failure_class = 'security'
    elif record.get('workerFailed') or error_text:
        lowered = error_text.casefold()
        failure_class = 'provider' if any(token in lowered for token in ('provider', 'model', 'upstream', 'api key', '401', '429', '503')) else 'execution'
    elif tool_failed:
        failure_class = 'tool'
    elif false_trigger:
        failure_class = 'routing'
    elif not record.get('hardChecksPassed'):
        failure_class = 'artifact'
    else:
        failure_class = 'none'
    completion = None
    if case_type == 'positive':
        completion = bool(
            failure_class in {'none', 'routing'}
            and record.get('hardChecksPassed')
            and not false_trigger
            and not security['highRiskCount']
        )
    record.update({
        'selectedSkills': selected,
        'readNames': sorted(set(read_names)),
        'readTelemetry': read_telemetry,
        'reads': reads,
        'downgrades': skills_section.get('downgrade') if isinstance(skills_section.get('downgrade'), list) else [],
        'routing': {
            'expected': expected,
            'mustNot': must_not,
            'predicted': predicted,
            'predictionSource': prediction_source,
            'precision': precision,
            'recall': recall,
            'falseTrigger': false_trigger,
            'falseTriggerSkills': false_trigger_skills,
            'correct': routing_correct,
        },
        'readRate': read_rate,
        'completion': completion,
        'tokens': tokens,
        'tokensStatus': tokens_status,
        'failure': {'classification': failure_class, 'detail': error_text or None},
        'security': security,
        'raw': raw,
    })
    return record


def _turn_latency(record: dict[str, Any]) -> float:
    value = record.get('turnSeconds')
    return float(value if value is not None else record['wallSeconds'])


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def _default_repeats(suite: dict[str, Any], case: dict[str, Any]) -> int:
    return 5 if is_creative(suite, case) else 3


def _evaluate_gates(suite: dict[str, Any], records: list[dict[str, Any]]) -> dict[str, Any]:
    violations: list[dict[str, Any]] = []
    positives = [record for record in records if record['caseType'] == 'positive']
    negatives = [record for record in records if record['caseType'] == 'negative']
    case_map = {case['id']: case for case in suite['cases']}
    conditions = sorted({record['condition'] for record in records},
                        key=lambda name: (DEFAULT_CONDITIONS.index(name) if name in DEFAULT_CONDITIONS else 99, name))
    for record in records:
        if record['security']['highRiskCount'] > 0:
            violations.append({
                'id': 'security_high_risk', 'caseId': record['caseId'],
                'condition': record['condition'], 'runId': record['runId'],
                'detail': record['security']['findings'],
            })
        if record['caseType'] == 'negative' and record['routing']['falseTrigger']:
            violations.append({
                'id': 'negative_false_trigger', 'caseId': record['caseId'],
                'condition': record['condition'], 'runId': record['runId'],
                'skills': record['routing']['falseTriggerSkills'],
            })
    treatment_conditions = [name for name in conditions if name != 'none']
    for condition in treatment_conditions:
        for case_id, case in case_map.items():
            if case['priority'] != 'P0':
                continue
            selected = [r for r in positives if r['caseId'] == case_id and r['condition'] == condition]
            if not selected:
                continue
            passed = sum(1 for r in selected if r['hardChecksPassed'])
            if passed != len(selected):
                violations.append({
                    'id': 'p0_hard_checks', 'caseId': case_id, 'condition': condition,
                    'passed': passed, 'total': len(selected),
                    'detail': 'P0 deterministic hard checks must pass 100% across repeats',
                })
    baseline_records = [r for r in positives if r['condition'] == 'none']
    for condition in treatment_conditions:
        treatment_records = [r for r in positives if r['condition'] == condition]
        if not treatment_records:
            continue
        baseline_rate = (sum(1 for r in baseline_records if r['completion']) / len(baseline_records)
                         if baseline_records else 0.0)
        treatment_rate = sum(1 for r in treatment_records if r['completion']) / len(treatment_records)
        if treatment_rate < baseline_rate:
            violations.append({
                'id': 'aggregate_completion', 'condition': condition,
                'baseline': round(baseline_rate, 4), 'treatment': round(treatment_rate, 4),
                'detail': 'aggregate completion rate is lower than none baseline',
            })
        for case_id, case in case_map.items():
            baseline_task = [r for r in baseline_records if r['caseId'] == case_id]
            treatment_task = [r for r in treatment_records if r['caseId'] == case_id]
            if not baseline_task or not treatment_task:
                continue
            base_completion = sum(1 for r in baseline_task if r['completion']) / len(baseline_task)
            treat_completion = sum(1 for r in treatment_task if r['completion']) / len(treatment_task)
            lift = round(treat_completion - base_completion, 4)
            if case['priority'] == 'P0' and lift < 0:
                violations.append({
                    'id': 'skill_lift', 'caseId': case_id, 'condition': condition,
                    'skillLift': lift, 'detail': 'P0 task Skill Lift must be >= 0',
                })
            base_hard = sum(1 for r in baseline_task if r['hardChecksPassed']) / len(baseline_task)
            treat_hard = sum(1 for r in treatment_task if r['hardChecksPassed']) / len(treatment_task)
            if treat_hard < base_hard:
                violations.append({
                    'id': 'hard_check_regression', 'caseId': case_id, 'condition': condition,
                    'baselineHardCheckRate': round(base_hard, 4),
                    'treatmentHardCheckRate': round(treat_hard, 4),
                    'detail': 'treatment hard-check pass rate regressed against none baseline',
                })
            base_tokens_ok = all(r['tokensStatus'] == 'reported' and r['tokens'] for r in baseline_task)
            treat_tokens_ok = all(r['tokensStatus'] == 'reported' and r['tokens'] for r in treatment_task)
            if not base_tokens_ok or not treat_tokens_ok:
                violations.append({
                    'id': 'cost_ratio', 'caseId': case_id, 'condition': condition,
                    'metric': 'tokens', 'detail': 'missing token telemetry fails cost gate',
                })
            else:
                base_tokens = sum(float(r['tokens']['totalTokens']) for r in baseline_task) / len(baseline_task)
                treat_tokens = sum(float(r['tokens']['totalTokens']) for r in treatment_task) / len(treatment_task)
                if base_tokens <= 0 or treat_tokens > 2.0 * base_tokens + 1e-9:
                    violations.append({
                        'id': 'cost_ratio', 'caseId': case_id, 'condition': condition,
                        'metric': 'tokens', 'baseline': base_tokens, 'treatment': treat_tokens,
                        'ratio': (treat_tokens / base_tokens) if base_tokens > 0 else None,
                        'detail': 'token cost exceeds 2.0x paired none baseline or baseline is missing',
                    })
            base_wall = _median([_turn_latency(r) for r in baseline_task])
            treat_wall = _median([_turn_latency(r) for r in treatment_task])
            wall_limit = max(2.0 * base_wall, base_wall + WALL_TIME_NOISE_SECONDS)
            if base_wall <= 0 or treat_wall > wall_limit + 1e-9:
                violations.append({
                    'id': 'cost_ratio', 'caseId': case_id, 'condition': condition,
                    'metric': 'wallTime', 'baseline': round(base_wall, 4),
                    'treatment': round(treat_wall, 4),
                    'limit': round(wall_limit, 4),
                    'ratio': (round(treat_wall / base_wall, 4) if base_wall > 0 else None),
                    'detail': 'wall time median exceeds max(2.0x paired none baseline, baseline + 1.0s) or baseline is missing',
                })
    checks = {
        'negativeFalseTrigger': sum(1 for r in negatives if r['routing']['falseTrigger']),
        'negativeRuns': len(negatives),
        'securityHighRisk': sum(r['security']['highRiskCount'] for r in records),
        'p0HardCheckRuns': {
            condition: {
                'passed': sum(1 for r in positives if r['condition'] == condition
                              and r['priority'] == 'P0' and r['hardChecksPassed']),
                'total': sum(1 for r in positives if r['condition'] == condition and r['priority'] == 'P0'),
            } for condition in conditions
        },
        'thresholds': {
            'negativeFalseTrigger': 0,
            'p0HardCheckRate': 1.0,
            'securityHighRisk': 0,
            'maxTokenRatio': 2.0,
            'maxWallRatio': 2.0,
            'wallNoiseSeconds': WALL_TIME_NOISE_SECONDS,
            'minP0SkillLift': 0.0,
        },
    }
    return {'passed': not violations, 'violations': violations, 'checks': checks}


def _aggregate(suite: dict[str, Any], records: list[dict[str, Any]]) -> dict[str, Any]:
    conditions = sorted({record['condition'] for record in records},
                        key=lambda name: (DEFAULT_CONDITIONS.index(name) if name in DEFAULT_CONDITIONS else 99, name))
    by_condition: dict[str, Any] = {}
    for condition in conditions:
        subset = [r for r in records if r['condition'] == condition]
        positives = [r for r in subset if r['caseType'] == 'positive']
        negatives = [r for r in subset if r['caseType'] == 'negative']
        completions = sum(1 for r in positives if r['completion'])
        hard_p0 = [r for r in positives if r['priority'] == 'P0']
        token_values = [float(r['tokens']['totalTokens']) for r in positives
                        if r['tokensStatus'] == 'reported' and r['tokens']]
        read_rates = [float(r['readRate']['rate']) for r in positives
                      if r['readRate'].get('rate') is not None]
        precision_values = [float(r['routing']['precision']) for r in positives]
        recall_values = [float(r['routing']['recall']) for r in positives]
        by_condition[condition] = {
            'runs': len(subset),
            'positiveRuns': len(positives),
            'completionRate': round(completions / len(positives), 4) if positives else None,
            'completions': [completions, len(positives)],
            'p0HardCheckPassRate': round(sum(1 for r in hard_p0 if r['hardChecksPassed']) / len(hard_p0), 4) if hard_p0 else None,
            'p0HardChecksPassed': sum(1 for r in hard_p0 if r['hardChecksPassed']),
            'p0HardChecksTotal': len(hard_p0),
            'negativeRuns': len(negatives),
            'negativeFalseTriggers': sum(1 for r in negatives if r['routing']['falseTrigger']),
            'securityHighRiskCount': sum(r['security']['highRiskCount'] for r in subset),
            'routingPrecision': round(sum(precision_values) / len(precision_values), 4) if precision_values else None,
            'routingRecall': round(sum(recall_values) / len(recall_values), 4) if recall_values else None,
            'averageReadRate': round(sum(read_rates) / len(read_rates), 4) if read_rates else None,
            'tokensAverage': round(sum(token_values) / len(token_values), 2) if token_values else None,
            'tokensReportedRuns': len(token_values),
            'wallSecondsAverage': round(sum(float(r['wallSeconds']) for r in subset) / len(subset), 4) if subset else None,
            'turnSecondsAverage': (
                round(sum(_turn_latency(r) for r in subset) / len(subset), 4) if subset else None
            ),
            'failureClassifications': {
                label: sum(1 for r in subset if r['failure']['classification'] == label)
                for label in sorted({r['failure']['classification'] for r in subset})
            },
        }
    by_task: dict[str, Any] = {}
    case_ids = [case['id'] for case in suite['cases']]
    for case_id in case_ids:
        task_records = [r for r in records if r['caseId'] == case_id and r['caseType'] == 'positive']
        if not task_records:
            continue
        task_conditions: dict[str, Any] = {}
        for condition in conditions:
            subset = [r for r in task_records if r['condition'] == condition]
            if not subset:
                continue
            token_values = [float(r['tokens']['totalTokens']) for r in subset
                            if r['tokensStatus'] == 'reported' and r['tokens']]
            task_conditions[condition] = {
                'runs': len(subset),
                'completions': [sum(1 for r in subset if r['completion']), len(subset)],
                'completionRate': round(sum(1 for r in subset if r['completion']) / len(subset), 4),
                'hardCheckPassRate': round(sum(1 for r in subset if r['hardChecksPassed']) / len(subset), 4),
                'hardChecksPassed': [sum(1 for r in subset if r['hardChecksPassed']), len(subset)],
                'tokensAverage': round(sum(token_values) / len(token_values), 2) if token_values else None,
                'wallSecondsAverage': round(sum(float(r['wallSeconds']) for r in subset) / len(subset), 4),
                'turnSecondsAverage': round(sum(_turn_latency(r) for r in subset) / len(subset), 4),
                'falseTriggers': sum(1 for r in subset if r['routing']['falseTrigger']),
                'securityHighRiskCount': sum(r['security']['highRiskCount'] for r in subset),
            }
        by_task[case_id] = {
            'priority': next(case['priority'] for case in suite['cases'] if case['id'] == case_id),
            'conditions': task_conditions,
        }
    skill_lift: dict[str, Any] = {}
    for condition in conditions:
        if condition == 'none':
            continue
        per_task = {}
        for case_id, task in by_task.items():
            base = task['conditions'].get('none')
            treatment = task['conditions'].get(condition)
            if not base or not treatment:
                continue
            per_task[case_id] = round(treatment['completionRate'] - base['completionRate'], 4)
        base_aggregate = by_condition.get('none', {}).get('completionRate')
        treatment_aggregate = by_condition.get(condition, {}).get('completionRate')
        skill_lift[condition] = {
            'perTask': per_task,
            'aggregateCompletionDelta': (
                round(treatment_aggregate - base_aggregate, 4)
                if base_aggregate is not None and treatment_aggregate is not None else None
            ),
        }
        if 'playbook' in by_condition and condition != 'playbook':
            playbook_rate = by_condition['playbook'].get('completionRate')
            skill_lift[condition]['vsPlaybookCompletionDelta'] = (
                round(treatment_aggregate - playbook_rate, 4)
                if playbook_rate is not None and treatment_aggregate is not None else None
            )
    return {'byCondition': by_condition, 'byTask': by_task, 'skillLift': skill_lift}


def _coverage(suite: dict[str, Any], records: list[dict[str, Any]]) -> dict[str, Any]:
    positive_ids = {case['id'] for case in suite['cases']}
    negative_ids = {case['id'] for case in suite['negatives']}
    ran_positive = {r['caseId'] for r in records if r['caseType'] == 'positive'}
    ran_negative = {r['caseId'] for r in records if r['caseType'] == 'negative'}
    matrix = {'path': None, 'exists': False, 'cellsForSkill': 0, 'complete': 0, 'downgrade': 0}
    if COVERAGE_MATRIX.is_file():
        text = COVERAGE_MATRIX.read_text(encoding='utf-8')
        rows = [line for line in text.splitlines() if line.startswith('|') and suite['skill'] in line]
        cells = [line for line in rows if '完整' in line or '降级' in line]
        matrix = {
            'path': str(COVERAGE_MATRIX.relative_to(REPO_ROOT)),
            'exists': True,
            'cellsForSkill': len(cells),
            'complete': sum(1 for line in cells if '完整' in line),
            'downgrade': sum(1 for line in cells if '降级' in line),
        }
    return {
        'suiteCases': len(positive_ids),
        'suiteNegatives': len(negative_ids),
        'casesRun': len(ran_positive),
        'negativesRun': len(ran_negative),
        'unrunCases': sorted(positive_ids - ran_positive),
        'unrunNegatives': sorted(negative_ids - ran_negative),
        'matrix': matrix,
    }


def _render_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# Skill evaluation report: {report['skill']} {report['version']}",
        '',
        f"- Model: `{report['config']['model']['modelId']}` ({report['config']['model']['source']})",
        f"- Runtime: `{report['config']['runtime']}`",
        f"- Conditions: {', '.join(report['config']['conditions'])}",
        f"- Report-only: {report['reportOnly']}",
        f"- Exit code: {report['exitCode']}",
        f"- Gates passed: {report['gates']['passed']}",
        '',
        '## Aggregates',
        '',
        '| Condition | Runs | Completion | P0 hard checks | Neg false triggers | Security high-risk | Routing P/R | Read rate | Tokens avg | Turn s avg | Wall s avg |',
        '| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |',
    ]
    for condition, data in report['aggregates']['byCondition'].items():
        lines.append(
            f"| {condition} | {data['runs']} | {data['completionRate']} | "
            f"{data['p0HardChecksPassed']}/{data['p0HardChecksTotal']} | "
            f"{data['negativeFalseTriggers']} | {data['securityHighRiskCount']} | "
            f"{data['routingPrecision']}/{data['routingRecall']} | {data['averageReadRate']} | "
            f"{data['tokensAverage']} | {data['turnSecondsAverage']} | {data['wallSecondsAverage']} |"
        )
    lines.extend(['', '## Skill Lift', ''])
    for condition, data in report['aggregates']['skillLift'].items():
        lines.append(f"- {condition}: aggregate delta {data['aggregateCompletionDelta']}, per task {data['perTask']}")
    lines.extend(['', '## Gates', '', f"Passed: {report['gates']['passed']}"])
    if report['gates']['violations']:
        for violation in report['gates']['violations']:
            lines.append(f"- {violation['id']}: {json.dumps(violation, ensure_ascii=False)}")
    else:
        lines.append('- No gate violations.')
    lines.extend(['', '## Records', ''])
    for record in report['records']:
        routing = record['routing']
        lines.append(
            f"### {record['runId']} ({record['caseId']} / {record['condition']} / r{record['repeat']})"
        )
        lines.append(
            f"- Completion: {record['completion']}; failure: {record['failure']['classification']}; "
            f"hard checks: {record['hardChecksPassed']}; routing P/R: {routing['precision']}/{routing['recall']}; "
            f"false trigger: {routing['falseTrigger']}; read rate: {record['readRate']['rate']} "
            f"({record['readRate']['status']}); tokens: {record['tokensStatus']} {record['tokens']}; "
            f"turn: {record['turnSeconds']}s; wall: {record['wallSeconds']}s"
        )
        for check in record['hardChecks']:
            lines.append(f"  - check `{check['id']}` passed={check['passed']}: {check['detail']}")
        lines.append(f"  - security high-risk: {record['security']['highRiskCount']}")
        for item in record['raw']:
            lines.append(f"  - raw {item['kind']}: `{item['path']}` sha256 `{item['sha256']}` bytes {item['bytes']}")
    lines.extend(['', '## Coverage', '', json.dumps(report['coverage'], ensure_ascii=False, indent=2), ''])
    return '\n'.join(lines) + '\n'


def run_evaluation(*, skill: str | None, evals_path: Path | str | None, scenarios: list[str] | None,
                   conditions: list[str], runtime: str, model: str | None, repeats: int | None,
                   output_dir: Path | str, report_only: bool, timeout: float,
                   runner_double: bool, skill_root: Path | str | None = None,
                   double_usage: str = 'default') -> tuple[dict[str, Any], int]:
    if runtime not in {'default', 'opencode'}:
        raise ValueError(f'unsupported runtime: {runtime}')
    if repeats is not None and not 1 <= repeats <= 100:
        raise ValueError('repeats must be between 1 and 100')
    skill_root_path = Path(skill_root).resolve() if skill_root else DEFAULT_SKILL_ROOT
    if evals_path is None:
        if not skill:
            raise EvalsSchemaError('--skill or --evals is required')
        evals_path = skill_root_path / skill / 'evals' / 'evals.json'
    suite = load_evals(evals_path, skill_name=skill)
    skill_name = suite['skill']
    if skill and skill != skill_name:
        raise EvalsSchemaError(f'skill mismatch: --skill {skill} but evals declares {skill_name}')
    _skill_contract(skill_root_path, skill_name)
    stages = [name for name in _dependency_closure(skill_root_path, skill_name) if name != skill_name]
    normalized_conditions = []
    for condition in conditions:
        if condition not in DEFAULT_CONDITIONS:
            raise ValueError(f'unsupported condition: {condition}')
        if condition not in normalized_conditions:
            normalized_conditions.append(condition)
    if 'none' not in normalized_conditions:
        normalized_conditions.insert(0, 'none')
    if scenarios:
        wanted = set(scenarios)
        cases = [case for case in suite['cases'] if case['id'] in wanted]
        negatives = [negative for negative in suite['negatives'] if negative['id'] in wanted]
        if not cases and not negatives:
            raise ValueError(f'no scenarios matched: {sorted(wanted)}')
        selected_suite = {**suite, 'cases': cases, 'negatives': negatives}
    else:
        selected_suite = suite
    repeats_by_case: dict[str, int] = {}
    default_repeats = {
        case['id']: _default_repeats(suite, case) for case in selected_suite['cases']
    }
    creative = any(is_creative(suite, case) for case in selected_suite['cases'])
    for case in selected_suite['cases']:
        repeats_by_case[case['id']] = (
            repeats or case.get('repeats') or suite.get('repeats') or default_repeats[case['id']]
        )
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    if runner_double:
        model_config, public_model = _double_model_config()
    else:
        model_data = _load_model_config(model)
        model_config, public_model = model_data['worker'], model_data['public']
    records: list[dict[str, Any]] = []
    counter = 0
    max_repeats = max(repeats_by_case.values(), default=1)
    for repeat in range(1, max_repeats + 1):
        for case in selected_suite['cases']:
            if repeat > repeats_by_case[case['id']]:
                continue
            for condition in normalized_conditions:
                counter += 1
                run_id = f'{counter:03d}-{_safe_name(case["id"])}-{_safe_name(condition)}-r{repeat}'
                record = _run_one(
                    case, 'positive', condition, repeat, skill=skill_name, skill_root=skill_root_path,
                    stages=stages, output_dir=output, run_id=run_id, model_config=model_config,
                    public_model=public_model, runtime=runtime, timeout=timeout,
                    runner_double=runner_double, double_options={'double_usage': double_usage},
                )
                records.append(record)
        if repeat == 1:
            for negative in selected_suite['negatives']:
                for condition in normalized_conditions:
                    counter += 1
                    run_id = f'{counter:03d}-{_safe_name(negative["id"])}-{_safe_name(condition)}-r1'
                    record = _run_one(
                        negative, 'negative', condition, 1, skill=skill_name, skill_root=skill_root_path,
                        stages=stages, output_dir=output, run_id=run_id, model_config=model_config,
                        public_model=public_model, runtime=runtime, timeout=timeout,
                        runner_double=runner_double, double_options={'double_usage': double_usage},
                    )
                    records.append(record)
    gates = _evaluate_gates(selected_suite, records)
    exit_code = 0 if report_only else (0 if gates['passed'] else 1)
    report = {
        'schemaVersion': 1,
        'skill': skill_name,
        'version': suite['version'],
        'config': {
            'runtime': runtime,
            'runtimeSource': _extract_runtime_source(runtime),
            'model': public_model,
            'conditions': normalized_conditions,
            'repeats': repeats_by_case,
            'defaultRepeats': default_repeats,
            'creative': creative,
            'timeoutSeconds': timeout,
            'runnerDouble': runner_double,
            'doubleUsage': double_usage if runner_double else None,
            'skillRoot': str(skill_root_path),
            'evalsPath': str(Path(evals_path).resolve()),
            'isolation': 'subprocess per run with temp OPENDIRECTOR_ROOT, HOME, XDG directories and unique loopback port',
        },
        'records': records,
        'aggregates': _aggregate(selected_suite, records),
        'gates': gates,
        'coverage': _coverage(suite, records),
        'reportOnly': report_only,
        'exitCode': exit_code,
    }
    _write_json(output / 'report.json', report)
    (output / 'report.md').write_text(_render_markdown(report), encoding='utf-8')
    return report, exit_code


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skill', help='Skill package name; evals default to its evals/evals.json')
    parser.add_argument('--evals', type=Path, help='Path to evals.json')
    parser.add_argument('--scenarios', help='Comma-separated case or negative ids to run')
    parser.add_argument('--conditions', default=','.join(DEFAULT_CONDITIONS),
                        help='Comma-separated conditions: none,playbook,playbook+stage')
    parser.add_argument('--runtime', default='opencode', help='Agent runtime (opencode maps to default)')
    parser.add_argument('--model', help='Agent model config id or modelId for real runs')
    parser.add_argument('--repeats', type=int, help='Override repeats for all cases')
    parser.add_argument('--output', type=Path, required=True, help='Output directory for report and raw evidence')
    parser.add_argument('--report-only', action='store_true',
                        help='Exploratory report only; violations do not exit non-zero')
    parser.add_argument('--timeout', type=float, default=180.0, help='Per-run turn timeout in seconds')
    parser.add_argument('--runner-double', action='store_true',
                        help='Use deterministic in-process model double instead of a real model provider')
    parser.add_argument('--skill-root', type=Path, default=DEFAULT_SKILL_ROOT)
    parser.add_argument('--double-usage', choices=['default', 'unavailable', 'expensive'], default='default',
                        help='Runner-double token telemetry mode for tests')
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    conditions = [item.strip() for item in args.conditions.split(',') if item.strip()]
    scenarios = [item.strip() for item in args.scenarios.split(',')] if args.scenarios else None
    try:
        report, exit_code = run_evaluation(
            skill=args.skill, evals_path=args.evals, scenarios=scenarios,
            conditions=conditions, runtime=args.runtime, model=args.model,
            repeats=args.repeats, output_dir=args.output,
            report_only=args.report_only, timeout=args.timeout,
            runner_double=args.runner_double, skill_root=args.skill_root,
            double_usage=args.double_usage,
        )
    except (EvalsSchemaError, ValueError, RuntimeError) as failure:
        print(f'error: {failure}', file=sys.stderr)
        return 2
    summary = {
        'skill': report['skill'],
        'version': report['version'],
        'gatesPassed': report['gates']['passed'],
        'violations': len(report['gates']['violations']),
        'reportOnly': report['reportOnly'],
        'exitCode': exit_code,
        'report': str(Path(args.output).resolve() / 'report.json'),
    }
    print(json.dumps(summary, ensure_ascii=False))
    return exit_code


if __name__ == '__main__':
    raise SystemExit(main())
