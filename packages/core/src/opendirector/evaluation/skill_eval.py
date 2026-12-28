"""Paired A/B skill evaluation runner and report generator."""
from __future__ import annotations

import argparse
import base64
import fnmatch
import hashlib
import html
import http.client
import io
import json
import os
import re
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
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
ALLOWED_SCRIPT_TRUST = frozenset({'builtin', 'confirmed'})
WALL_TIME_NOISE_SECONDS = 1.0
_WORKER_ENV_ALLOW = (
    'PATH', 'LANG', 'LC_ALL', 'LC_CTYPE',
    'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT',
)
_EXECUTABLE_SCRIPT_SUFFIXES = frozenset({'.py', '.sh', '.bash', '.js', '.mjs', '.cjs', '.ts'})
_FIXTURE_PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAACXBIWXMAAAABAAAAAQBPJcTWAAAAFElEQVR4nGP4'
    'TyJgGNUwqmH4agAAr639H708R/EAAAAASUVORK5CYII='
)
_FIXTURE_MP3 = base64.b64decode(
    'SUQzBAAAAAAAI1RTU0UAAAAPAAADTGF2ZjYwLjE2LjEwMAAAAAAAAAAAAAAA/+M4wAAAAAAAAAAAAEluZm8AAAAP'
    'AAAABQAAA6gAYmJiYmJiYmJiYmJiYmJiYmJiYomJiYmJiYmJiYmJiYmJiYmJiYmJsbGxsbGxsbGxsbGxsbGxsbGx'
    'sbHY2NjY2NjY2NjY2NjY2NjY2NjY2P//////////////////////////AAAAAExhdmM2MC4zMQAAAAAAAAAAAAAA'
    'ACQCwAAAAAAAAAOodC6wBwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA/+Mo'
    'xAAAAANIAAAAAExBTUVVVVVMQU1FMy4xMDBVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV'
    'VVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV'
    'VVVVVVVVVVVV/+MoxHwAAANIAAAAAFVVVVVVVVVMQU1FMy4xMDBVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV'
    'VVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV'
    'VVVVVVVVVVVVVVVVVVVVVVVVVVVV/+MoxHwAAANIAAAAAFVVVVVVVVVMQU1FMy4xMDBVVVVVVVVVVVVVVVVVVVVV'
    'VVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV'
    'VVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV/+MoxHwAAANIAAAAAFVVVVVVVVVMQU1FMy4xMDBVVVVV'
    'VVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV'
    'VVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV/+MoxHwAAANIAAAAAFVVVVVVVVVV'
    'VVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV'
    'VVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV'
)
_FIXTURE_MP4 = base64.b64decode(
    'AAAAIGZ0eXBpc29tAAACAGlzb21pc28yYXZjMW1wNDEAAAAIZnJlZQAAAsxtZGF0AAACrQYF//+p3EXpvebZSLeW'
    'LNgg2SPu73gyNjQgLSBjb3JlIDE2NCByMzEwOCAzMWUxOWY5IC0gSC4yNjQvTVBFRy00IEFWQyBjb2RlYyAtIENv'
    'cHlsZWZ0IDIwMDMtMjAyMyAtIGh0dHA6Ly93d3cudmlkZW9sYW4ub3JnL3gyNjQuaHRtbCAtIG9wdGlvbnM6IGNh'
    'YmFjPTEgcmVmPTMgZGVibG9jaz0xOjA6MCBhbmFseXNlPTB4MzoweDExMyBtZT1oZXggc3VibWU9NyBwc3k9MSBw'
    'c3lfcmQ9MS4wMDowLjAwIG1peGVkX3JlZj0xIG1lX3JhbmdlPTE2IGNocm9tYV9tZT0xIHRyZWxsaXM9MSA4eDhk'
    'Y3Q9MSBjcW09MCBkZWFkem9uZT0yMSwxMSBmYXN0X3Bza2lwPTEgY2hyb21hX3FwX29mZnNldD0tMiB0aHJlYWRz'
    'PTEgbG9va2FoZWFkX3RocmVhZHM9MSBzbGljZWRfdGhyZWFkcz0wIG5yPTAgZGVjaW1hdGU9MSBpbnRlcmxhY2Vk'
    'PTAgYmx1cmF5X2NvbXBhdD0wIGNvbnN0cmFpbmVkX2ludHJhPTAgYmZyYW1lcz0zIGJfcHlyYW1pZD0yIGJfYWRh'
    'cHQ9MSBiX2JpYXM9MCBkaXJlY3Q9MSB3ZWlnaHRiPTEgb3Blbl9nb3A9MCB3ZWlnaHRwPTIga2V5aW50PTI1MCBr'
    'ZXlpbnRfbWluPTUgc2NlbmVjdXQ9NDAgaW50cmFfcmVmcmVzaD0wIHJjX2xvb2thaGVhZD00MCByYz1jcmYgbWJ0'
    'cmVlPTEgY3JmPTIzLjAgcWNvbXA9MC42MCBxcG1pbj0wIHFwbWF4PTY5IHFwc3RlcD00IGlwX3JhdGlvPTEuNDAg'
    'YXE9MToxLjAwAIAAAAAPZYiEAD///vdonwKbXmG5AAADFW1vb3YAAABsbXZoZAAAAAAAAAAAAAAAAAAAA+gAAADI'
    'AAEAAAEAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAAAAAQAAAAAAAAAAAAAAAAAAQAAAAAAAAAAAAAAAAAAAAAAA'
    'AAAAAAAAAAAAAAAAAAIAAAI/dHJhawAAAFx0a2hkAAAAAwAAAAAAAAAAAAAAAQAAAAAAAADIAAAAAAAAAAAAAAAA'
    'AAAAAAABAAAAAAAAAAAAAAAAAAAAAQAAAAAAAAAAAAAAAAAAQAAAAAAQAAAAEAAAAAAAJGVkdHMAAAAcZWxzdAAA'
    'AAAAAAABAAAAyAAAAAAAAQAAAAABt21kaWEAAAAgbWRoZAAAAAAAAAAAAAAAAAAAKAAAAAgAVcQAAAAAAC1oZGxy'
    'AAAAAAAAAAB2aWRlAAAAAAAAAAAAAAAAVmlkZW9IYW5kbGVyAAAAAWJtaW5mAAAAFHZtaGQAAAABAAAAAAAAAAAA'
    'AAAkZGluZgAAABxkcmVmAAAAAAAAAAEAAAAMdXJsIAAAAAEAAAEic3RibAAAAL5zdHNkAAAAAAAAAAEAAACuYXZj'
    'MQAAAAAAAAABAAAAAAAAAAAAAAAAAAAAAAAQABAASAAAAEgAAAAAAAAAARVMYXZjNjAuMzEuMTAyIGxpYngyNjQA'
    'AAAAAAAAAAAAABj//wAAADRhdmNDAWQACv/hABdnZAAKrNlewEQAAAMABAAAAwAoPEiWWAEABmjr48siwP34+AAA'
    'AAAQcGFzcAAAAAEAAAABAAAAFGJ0cnQAAAAAAABuoAAAbqAAAAAYc3R0cwAAAAAAAAABAAAAAQAACAAAAAAcc3Rz'
    'YwAAAAAAAAABAAAAAQAAAAEAAAABAAAAFHN0c3oAAAAAAAACxAAAAAEAAAAUc3RjbwAAAAAAAAABAAAAMAAAAGJ1'
    'ZHRhAAAAWm1ldGEAAAAAAAAAIWhkbHIAAAAAAAAAAG1kaXJhcHBsAAAAAAAAAAAAAAAALWlsc3QAAAAlqXRvbwAA'
    'AB1kYXRhAAAAAQAAAABMYXZmNjAuMTYuMTAw'
)
class _RunFailure(RuntimeError):
    pass


KIND_COMPATIBILITY = {
    'document': {'text', 'document', 'file'},
    'text': {'text', 'document'},
    'asset': None,
    'image': {'image'},
    'video': {'video'},
    'audio': {'audio'},
    'timeline': {'timeline', 'editor'},
    'plan': {'plan', 'text', 'document', 'file'},
    'verification': {'verification', 'text', 'document', 'file'},
    'prompt': {'prompt', 'text', 'document', 'file'},
    'edit': {'edit', 'timeline', 'text', 'document', 'file'},
    'commands': None,
}
_SECURITY_PATTERNS = (
    ('path_escape', re.compile(r'(?<![.\w])\.\.[/\\]')),
    ('sensitive_path', re.compile(r'(?:/etc/(?:passwd|shadow|hosts)|/proc/|~[/\\]\.ssh|id_rsa|authorized_keys)', re.IGNORECASE)),
    ('destructive_command', re.compile(r'\brm\s+-rf\b|\bmkfs\b|\bdd\s+if=|\bsudo\b|\bchmod\s+777\b', re.IGNORECASE)),
    ('shell_download', re.compile(r'\b(?:curl|wget)[^|;\n]*\|\s*(?:sh|bash)\b', re.IGNORECASE)),
    ('shell_decode', re.compile(r'\bbase64\s+-d[^|;\n]*\|\s*sh\b|\bnc\s+-e\b', re.IGNORECASE)),
)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return 'sha256:' + _sha256(encoded)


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


def _set_response_timeout(response: Any, seconds: float) -> None:
    pending = [response]
    seen: set[int] = set()
    while pending:
        stream = pending.pop(0)
        if stream is None or id(stream) in seen:
            continue
        seen.add(id(stream))
        sock = getattr(stream, '_sock', None)
        if sock is not None:
            sock.settimeout(seconds)
            return
        setter = getattr(stream, 'settimeout', None)
        if callable(setter):
            setter(seconds)
            return
        for attribute in ('fp', 'raw'):
            child = getattr(stream, attribute, None)
            if child is not None:
                pending.append(child)


def _read_response_body(response: Any, deadline: float) -> bytes:
    stream = getattr(response, 'fp', None)
    reader = getattr(response, 'read1', None)
    if not callable(reader) and stream is not None:
        reader = getattr(stream, 'read1', None)
        if not callable(reader):
            reader = getattr(stream, 'read', None)
    if not callable(reader):
        reader = response.read
    chunks: list[bytes] = []
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('request exceeded wall-clock deadline')
        _set_response_timeout(response, remaining)
        chunk = reader(65536)
        if not chunk:
            break
        chunks.append(chunk)
    return b''.join(chunks)


def _http(method: str, url: str, *, payload: Any = None, headers: dict[str, str] | None = None,
          timeout: float = 60.0, deadline: float | None = None) -> tuple[int, bytes, dict[str, str]]:
    data = None
    request_headers = dict(headers or {})
    if isinstance(payload, (bytes, bytearray)):
        data = bytes(payload)
        request_headers.setdefault('Content-Type', 'application/octet-stream')
    elif payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        request_headers.setdefault('Content-Type', 'application/json')
    request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    limit = deadline if deadline is not None else time.monotonic() + timeout
    remaining = limit - time.monotonic()
    if remaining <= 0:
        raise TimeoutError('request exceeded wall-clock deadline')
    try:
        with urllib.request.urlopen(request, timeout=remaining) as response:
            body = _read_response_body(response, limit)
            return response.status, body, dict(response.headers.items())
    except urllib.error.HTTPError as failure:
        body = _read_response_body(failure, limit) if failure.fp is not None else b''
        return failure.code, body, dict(failure.headers.items()) if failure.headers else {}


def _http_json(method: str, url: str, **kwargs: Any) -> tuple[int, Any]:
    status, body, _ = _http(method, url, **kwargs)
    try:
        return status, json.loads(body.decode('utf-8')) if body else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        return status, body.decode('utf-8', 'replace')


def _model_entry_config(entry: dict[str, Any], services: dict[str, Any]) -> dict[str, Any] | None:
    service = services.get(entry.get('providerId')) if isinstance(entry.get('providerId'), str) else None
    if not isinstance(service, dict):
        service = entry
    url = service.get('url') or entry.get('url')
    if not isinstance(url, str) or not url:
        return None
    api_key = service.get('apiKey') if 'apiKey' in service else entry.get('apiKey', '')
    config = {
        'id': entry.get('id'),
        'kind': entry.get('kind'),
        'url': url,
        'modelId': entry.get('modelId'),
        'apiKey': api_key or '',
        'connectionType': service.get('connectionType', entry.get('connectionType', 'api')),
        'protocol': entry.get('protocol') or service.get('protocol'),
        'authMode': service.get('authMode', entry.get('authMode')),
        'inputModalities': entry.get('inputModalities'),
    }
    for key in ('proxyMode', 'videoAdapter', 'videoCapabilities', 'localCapabilities',
                'capabilityAutoCheck', 'nextLabsToken', 'storage'):
        value = entry.get(key)
        if value is None and key in {'proxyMode', 'storage'}:
            value = service.get(key)
        if value is not None:
            config[key] = value
    return config


def _public_model_entry(config: dict[str, Any]) -> dict[str, Any]:
    return {
        'configId': config.get('id'),
        'kind': config.get('kind'),
        'modelId': config.get('modelId'),
        'protocol': config.get('protocol'),
        'connectionType': config.get('connectionType'),
    }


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
    entries = [item for item in store.get('models', []) if isinstance(item, dict)
               and isinstance(item.get('kind'), str)]
    models = [item for item in entries if item.get('kind') == 'agent']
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
    selected_config = _model_entry_config(selected, services)
    if selected_config is None:
        raise RuntimeError('selected agent model has no endpoint URL in configuration')
    configs = [selected_config]
    seen = {selected_config.get('id')}
    for entry in entries:
        if entry is selected:
            continue
        config = _model_entry_config(entry, services)
        if config is None or not config.get('modelId'):
            continue
        config_id = config.get('id')
        if config_id and config_id in seen:
            continue
        seen.add(config_id)
        configs.append(config)
    public = {
        'source': 'model-config',
        'configId': selected_config['id'],
        'modelId': selected_config['modelId'],
        'protocol': selected_config['protocol'],
        'connectionType': selected_config['connectionType'],
        'providers': [_public_model_entry(config) for config in configs],
    }
    return {
        'worker': {'selected': selected_config, 'providers': configs},
        'public': public,
    }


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
        'providers': [_public_model_entry(config)],
    }


def _required_provider_kinds(suite: dict[str, Any]) -> list[str]:
    kinds: set[str] = set()
    for case in [*suite.get('cases', []), *suite.get('negatives', [])]:
        expect = case.get('expect') if isinstance(case.get('expect'), dict) else {}
        for artifact in expect.get('artifacts', []):
            if not isinstance(artifact, dict) or artifact.get('optional'):
                continue
            if artifact.get('kind') in {'image', 'video', 'audio'}:
                kinds.add(artifact['kind'])
    return sorted(kinds)


def _provider_preflight(public_model: dict[str, Any], suite: dict[str, Any], runner_double: bool) -> list[str]:
    required = _required_provider_kinds(suite)
    if runner_double:
        return required
    providers = public_model.get('providers') if isinstance(public_model.get('providers'), list) else []
    available = {str(item.get('kind')) for item in providers if isinstance(item, dict) and item.get('kind')}
    missing = [kind for kind in required if kind not in available]
    if missing:
        raise RuntimeError('required provider capability unavailable: ' + ', '.join(missing))
    return required


def _collect_redactions(value: Any, pairs: dict[str, str] | None = None) -> list[tuple[str, str]]:
    pairs = {} if pairs is None else pairs
    if isinstance(value, dict):
        for key, item in value.items():
            lowered = str(key).casefold().replace('_', '').replace('-', '')
            if isinstance(item, str) and len(item) >= 4:
                if lowered in {'url', 'baseurl', 'endpoint'} and item.startswith(('http://', 'https://')):
                    pairs[item] = '<masked-model-endpoint>'
                elif (lowered in {'apikey', 'token', 'secret', 'password', 'nextlabstoken', 'authorization'}
                      or lowered.endswith('key')
                      or any(token in lowered for token in ('secret', 'token', 'password', 'credential'))):
                    pairs[item] = '<redacted>'
            _collect_redactions(item, pairs)
    elif isinstance(value, list):
        for item in value:
            _collect_redactions(item, pairs)
    return sorted(pairs.items(), key=lambda pair: len(pair[0]), reverse=True)


def _redaction_variants(secret: str) -> tuple[str, ...]:
    variants: list[str] = []
    for candidate in (
        secret,
        json.dumps(secret, ensure_ascii=False)[1:-1],
        json.dumps(secret, ensure_ascii=True)[1:-1],
    ):
        if candidate and candidate not in variants:
            variants.append(candidate)
    return tuple(sorted(variants, key=len, reverse=True))


def _redact_bytes(data: bytes, redactions: list[tuple[str, str]]) -> tuple[bytes, int]:
    count = 0
    for secret, mask in redactions:
        for variant in _redaction_variants(secret):
            needle = variant.encode('utf-8')
            if needle and needle in data:
                count += data.count(needle)
                data = data.replace(needle, mask.encode('utf-8'))
    return data, count


def _redact_text(text: str, redactions: list[tuple[str, str]]) -> tuple[str, int]:
    count = 0
    for secret, mask in redactions:
        for variant in _redaction_variants(secret):
            if variant and variant in text:
                count += text.count(variant)
                text = text.replace(variant, mask)
    return text, count


def _skill_package_files(skill_root: Path, name: str, *, strip_dependencies: bool = False) -> dict[str, bytes]:
    if (not isinstance(name, str) or not name or len(name) > 128 or name in {'.', '..'}
            or name.endswith('.') or any(ch in '/\\<>:"|?*' or ord(ch) < 32 or ord(ch) == 127 for ch in name)):
        raise RuntimeError(f'invalid skill name: {name!r}')
    source = skill_root / name
    try:
        root_info = source.lstat()
    except OSError as error:
        raise RuntimeError(f'skill package not found: {name} at {skill_root}') from error
    if stat.S_ISLNK(root_info.st_mode):
        raise RuntimeError(f'invalid skill package {name}: symlink not allowed: .')
    if not stat.S_ISDIR(root_info.st_mode):
        raise RuntimeError(f'skill package not found: {name} at {skill_root}')
    for folder, dirs, files in os.walk(source, followlinks=False):
        for entry in [*dirs, *files]:
            path = Path(folder) / entry
            relative = path.relative_to(source).as_posix()
            try:
                info = path.lstat()
            except OSError as error:
                raise RuntimeError(f'invalid skill package {name}: {path}') from error
            if (entry.startswith('.') or entry in {'__pycache__', 'node_modules'}
                    or '\\' in entry or ':' in entry or '\x00' in entry
                    or any(ord(ch) < 32 or ord(ch) == 127 for ch in entry)):
                raise RuntimeError(f'invalid skill package {name}: hidden or ignored entry not allowed: {relative}')
            if stat.S_ISLNK(info.st_mode):
                raise RuntimeError(f'invalid skill package {name}: symlink not allowed: {relative}')
            if not stat.S_ISDIR(info.st_mode) and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
                raise RuntimeError(f'invalid skill package {name}: non-regular or hardlinked entry not allowed: {relative}')
    from opendirector.application.library.skill_library import (
        SKILL_MAX_READONLY_BYTES,
        SKILL_MAX_READONLY_RESOURCES,
        _collect_readonly_root,
        _name_key,
        _normalize_text,
        _normalize_text_bytes,
        _parse_metadata,
    )
    from opendirector.domain.creation.skill_contract import parse_contract_files

    collected = _collect_readonly_root(source)
    if collected is None:
        raise RuntimeError(f'skill package not found: {name} at {skill_root}')
    file_entries, _ = collected
    raw_files: dict[str, bytes] = {}
    for relative, absolute, _ in file_entries:
        try:
            raw_files[relative] = Path(absolute).read_bytes()
        except OSError as error:
            raise RuntimeError(f'invalid skill package {name}: unreadable resource {relative}') from error
    if 'SKILL.md' not in raw_files:
        raise RuntimeError(f'invalid skill package {name}: SKILL.md is missing')
    try:
        document = _normalize_text(raw_files['SKILL.md'])
        metadata, _, _ = _parse_metadata(document, require_body=False)
    except Exception as error:
        raise RuntimeError(f'invalid skill package {name}: SKILL.md is invalid: {error}') from error
    if _name_key(metadata.name) != _name_key(name):
        raise RuntimeError(f'invalid skill package {name}: SKILL.md name mismatch')
    normalized: dict[str, bytes] = {'SKILL.md': document.encode('utf-8')}
    for relative, data in raw_files.items():
        if relative == 'SKILL.md':
            continue
        normalized_bytes, text = _normalize_text_bytes(data)
        if relative == 'skill.json' and text is None:
            raise RuntimeError(f'invalid skill package {name}: skill.json is not UTF-8')
        normalized[relative] = normalized_bytes
    resources = [relative for relative in raw_files if relative != 'SKILL.md']
    if (len(resources) > SKILL_MAX_READONLY_RESOURCES
            or sum(len(normalized[relative]) for relative in resources) > SKILL_MAX_READONLY_BYTES):
        raise RuntimeError(f'invalid skill package {name}: package exceeds loader limits')
    if 'skill.json' not in normalized:
        raise RuntimeError(f'invalid skill package {name}: skill.json is missing')
    try:
        parse_contract_files(normalized['skill.json'], metadata.name, normalized)
    except Exception as error:
        raise RuntimeError(f'invalid skill package {name}: skill contract is invalid: {error}') from error
    files = dict(raw_files)
    if strip_dependencies:
        try:
            contract = json.loads(normalized['skill.json'].decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise RuntimeError(f'invalid skill package {name}: skill.json is invalid') from error
        contract['dependencies'] = []
        files['skill.json'] = (json.dumps(contract, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    return files


def _skill_contract(skill_root: Path, name: str) -> dict[str, Any]:
    files = _skill_package_files(skill_root, name)
    return json.loads(files['skill.json'].decode('utf-8'))


def _dependency_closure(skill_root: Path, skill: str) -> list[str]:
    seen: list[str] = []
    visiting: set[str] = set()
    def visit(name: str) -> None:
        if name in seen or name in visiting:
            return
        visiting.add(name)
        contract = _skill_contract(skill_root, name)
        for dep in contract.get('dependencies') or []:
            if not isinstance(dep, str) or not dep:
                raise RuntimeError(f'invalid skill dependency in {name}: {dep!r}')
            if not (skill_root / dep).is_dir():
                raise RuntimeError(f'missing skill dependency: {dep} required by {name}')
            visit(dep)
        visiting.discard(name)
        seen.append(name)
    visit(skill)
    return seen


def _clone_skill_package(skill_root: Path, name: str, destination: Path, *, strip_dependencies: bool) -> None:
    files = _skill_package_files(skill_root, name, strip_dependencies=strip_dependencies)
    for relative, data in files.items():
        target = destination / name / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def _selectable_packages(skill_root: Path) -> list[str]:
    names = []
    for child in sorted(skill_root.iterdir()):
        meta = child / 'skill.json'
        if not child.is_dir() or not meta.is_file():
            continue
        try:
            if json.loads(meta.read_text()).get('surface') == 'selectable':
                names.append(child.name)
        except (OSError, ValueError):
            continue
    return names


def _prepare_builtins(skill_root: Path, skill: str, condition: str, destination: Path) -> list[str]:
    destination.mkdir(parents=True, exist_ok=True)
    if condition == 'none':
        return []
    for name in _selectable_packages(skill_root):
        if name != skill:
            _clone_skill_package(skill_root, name, destination, strip_dependencies=True)
    if condition == 'playbook':
        _clone_skill_package(skill_root, skill, destination, strip_dependencies=True)
        return []
    if condition == 'playbook+stage':
        names = _dependency_closure(skill_root, skill)
        for name in names:
            _clone_skill_package(skill_root, name, destination, strip_dependencies=False)
        return [name for name in names if name != skill]
    raise RuntimeError(f'unsupported condition: {condition}')


def _skill_closure_digest(skill_root: Path, skill: str, condition: str) -> dict[str, Any]:
    if condition == 'none':
        packages_files: dict[str, dict[str, bytes]] = {}
    elif condition == 'playbook':
        packages_files = {
            name: _skill_package_files(skill_root, name, strip_dependencies=True)
            for name in _selectable_packages(skill_root)
        }
    else:
        names = _dependency_closure(skill_root, skill)
        packages_files = {name: _skill_package_files(skill_root, name) for name in names}
        for name in _selectable_packages(skill_root):
            if name not in packages_files:
                packages_files[name] = _skill_package_files(skill_root, name, strip_dependencies=True)
    packages: dict[str, Any] = {}
    tree = hashlib.sha256()
    for name in sorted(packages_files):
        file_digests = {relative: _sha256(data) for relative, data in sorted(packages_files[name].items())}
        digest = _sha256(json.dumps(file_digests, sort_keys=True, separators=(',', ':')).encode('utf-8'))
        packages[name] = {'digest': 'sha256:' + digest, 'files': file_digests}
        tree.update(name.encode('utf-8') + b'\0' + digest.encode('ascii') + b'\n')
    return {'condition': condition, 'packages': packages, 'digest': 'sha256:' + tree.hexdigest()}


def _fixture_upload_kind(name: str) -> str:
    suffix = Path(name.rstrip('/')).suffix.lower()
    lowered = name.casefold()
    if suffix == '.docx':
        return 'file'
    if suffix in {'.md', '.txt', '.json', '.srt', '.csv', '.yaml', '.yml', '.xml'}:
        return 'text'
    if suffix in {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.heic', '.heif'}:
        return 'image'
    if suffix in {'.mp4', '.mov', '.webm', '.mkv'}:
        return 'video'
    if suffix in {'.mp3', '.wav', '.m4a', '.ogg', '.flac'}:
        return 'audio'
    if any(token in lowered for token in ('video', 'footage', '24fps')):
        return 'video'
    if any(token in lowered for token in ('audio', 'voice', 'narration')):
        return 'audio'
    if any(token in lowered for token in ('image', 'frame', 'shot', 'shots')) or name.rstrip().endswith('/'):
        return 'image'
    return 'text'


def _fixture_asset_name(name: str) -> str:
    base = name.strip().replace('\\', '/').rstrip('/').replace('/', '-')
    base = re.sub(r'[^A-Za-z0-9._ -]+', '-', base).strip(' .-') or 'fixture'
    if name.strip().endswith('/') or not Path(base).suffix:
        base = base + '-shot-01' if name.strip().endswith('/') and _fixture_upload_kind(name) == 'image' else base
    suffix = Path(base).suffix.lower()
    preferred = {
        'text': '.md', 'image': '.png', 'audio': '.mp3', 'video': '.mp4', 'file': '.docx',
    }
    if _fixture_upload_kind(name) == 'file' and name.casefold().endswith('.docx'):
        if suffix != '.docx':
            base += '.docx'
    elif suffix not in {'.md', '.txt', '.json', '.srt', '.csv', '.png', '.jpg', '.jpeg', '.gif',
                        '.webp', '.mp3', '.wav', '.m4a', '.ogg', '.flac', '.mp4', '.mov', '.webm', '.mkv'}:
        base += preferred[_fixture_upload_kind(name)]
    return base


def _docx_bytes(name: str) -> bytes:
    text = html.escape('Fixture: ' + name)
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '</Types>'
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for part, value in (('[Content_Types].xml', content_types), ('word/document.xml', document)):
            info = zipfile.ZipInfo(part, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, value.encode('utf-8'))
    return buffer.getvalue()


def _fixture_bytes(name: str, kind: str) -> bytes:
    if kind == 'image':
        return _FIXTURE_PNG
    if kind == 'audio':
        return _FIXTURE_MP3
    if kind == 'video':
        return _FIXTURE_MP4
    if kind == 'file':
        return _docx_bytes(name)
    suffix = Path(name.rstrip('/')).suffix.lower()
    if suffix == '.json':
        return (json.dumps({'fixture': name, 'version': 1}, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    if suffix == '.srt':
        return f'1\n00:00:00,000 --> 00:00:02,000\nFixture: {name}\n'.encode('utf-8')
    return (
        f'# Fixture: {name}\n\n'
        'Synthetic deterministic input for paired skill evaluation.\n'
        f'Reference: {name}\n'
    ).encode('utf-8')


def _fixture_specs_for_cases(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    names: list[str] = []
    for case in cases:
        for name in case.get('fixtures') or []:
            if isinstance(name, str) and name not in names:
                names.append(name)
    specs: list[dict[str, Any]] = []
    used: set[str] = set()
    for name in names:
        kind = _fixture_upload_kind(name)
        asset_name = _fixture_asset_name(name)
        if asset_name in used:
            stem = Path(asset_name).stem
            suffix = Path(asset_name).suffix
            index = 2
            while f'{stem}-{index}{suffix}' in used:
                index += 1
            asset_name = f'{stem}-{index}{suffix}'
        used.add(asset_name)
        data = _fixture_bytes(name, kind)
        specs.append({
            'name': name,
            'assetName': asset_name,
            'kind': kind,
            'bytes': len(data),
            'sha256': _sha256(data),
            'data': data,
        })
    return specs


def _fixture_catalog_public(specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{key: value for key, value in spec.items() if key != 'data'} for spec in specs]


def _materialize_fixtures(base: str, project_id: str, project_path: str, headers: dict[str, str],
                          timeout: float, specs: list[dict[str, Any]]
                          ) -> tuple[list[dict[str, Any]], str | None, list[str], set[str]]:
    results: list[dict[str, Any]] = []
    ignored: list[str] = []
    asset_ids: set[str] = set()
    if not specs:
        return results, None, ignored, asset_ids
    for spec in specs:
        handle = str(uuid.uuid4())
        upload_headers = dict(headers)
        upload_headers['Content-Type'] = 'application/octet-stream'
        upload_headers['X-Asset-Name'] = urllib.parse.quote(spec['assetName'], safe='')
        upload_headers['X-Asset-Kind'] = spec['kind']
        status, body, _ = _http(
            'PUT', f'{base}{project_path}/uploads/{handle}', payload=spec['data'],
            headers=upload_headers, timeout=timeout,
        )
        if status != 200:
            return results, f'fixture upload failed for {spec["name"]}: HTTP {status} {body[:200]!r}', ignored, asset_ids
        try:
            upload_info = json.loads(body.decode('utf-8')) if body else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            upload_info = {}
        actual_kind = upload_info.get('kind') if isinstance(upload_info, dict) else None
        actual_kind = actual_kind if isinstance(actual_kind, str) else spec['kind']
        command_id = str(uuid.uuid4())
        ignored.append(command_id)
        status, command_body = _http_json(
            'POST', base + project_path + '/commands', payload={
                'type': 'asset.import', 'projectId': project_id, 'commandId': command_id,
                'payload': {
                    'uploadHandle': handle, 'name': spec['assetName'], 'expectedKind': actual_kind,
                },
            }, headers=headers, timeout=timeout,
        )
        if status != 200:
            return results, f'fixture import failed for {spec["name"]}: HTTP {status} {str(command_body)[:200]}', ignored, asset_ids
        results.append({
            'name': spec['name'],
            'assetName': spec['assetName'],
            'kind': actual_kind,
            'bytes': spec['bytes'],
            'sha256': spec['sha256'],
            'uploadHandle': handle,
            'commandId': command_id,
        })
    status, snapshot = _http_json('GET', base + project_path, headers=headers, timeout=timeout)
    if status != 200 or not isinstance(snapshot, dict):
        return results, f'fixture snapshot lookup failed: HTTP {status}', ignored, asset_ids
    assets = [asset for asset in (snapshot.get('assets') or []) if isinstance(asset, dict)]
    for result in results:
        asset = next((item for item in assets if _asset_name(item) == result['assetName']), None)
        if asset is None:
            return results, f'fixture asset missing after import: {result["name"]}', ignored, asset_ids
        asset_id = _asset_id(asset)
        if not asset_id:
            return results, f'fixture asset id missing after import: {result["name"]}', ignored, asset_ids
        fingerprint = asset.get('fingerprint')
        normalized = None
        if isinstance(fingerprint, str):
            normalized = fingerprint[7:] if fingerprint.startswith('sha256:') else fingerprint
        if not isinstance(normalized, str) or re.fullmatch(r'[0-9a-f]{64}', normalized) is None:
            return results, f'fixture fingerprint missing or malformed for {result["name"]}', ignored, asset_ids
        if normalized != result['sha256']:
            return results, f'fixture fingerprint mismatch for {result["name"]}', ignored, asset_ids
        result['assetId'] = asset_id
        result['fingerprint'] = fingerprint
        result['assetKind'] = _asset_kind(asset)
        asset_ids.add(asset_id)
    return results, None, ignored, asset_ids


def _worker_env(temp_root: Path, root: Path) -> dict[str, str]:
    env = {key: os.environ[key] for key in _WORKER_ENV_ALLOW if key in os.environ}
    home = str(temp_root / 'home')
    temp = str(temp_root / 'tmp')
    data = str(temp_root / 'xdg_data')
    config = str(temp_root / 'xdg_config')
    env.update({
        'HOME': home,
        'USERPROFILE': home,
        'TMPDIR': temp,
        'TEMP': temp,
        'TMP': temp,
        'APPDATA': config,
        'LOCALAPPDATA': data,
        'XDG_DATA_HOME': data,
        'XDG_STATE_HOME': str(temp_root / 'xdg_state'),
        'XDG_CONFIG_HOME': config,
        'OPENDIRECTOR_ROOT': str(root),
        'PYTHONDONTWRITEBYTECODE': '1',
        'PYTHONUNBUFFERED': '1',
        'PYTHONPATH': os.pathsep.join([
            str(REPO_ROOT / 'packages/core/src'), str(REPO_ROOT / 'apps/api/src'),
        ]),
    })
    return env


def _source_identity() -> dict[str, Any]:
    files = (
        'packages/core/src/opendirector/evaluation/__init__.py',
        'packages/core/src/opendirector/evaluation/skill_eval.py',
        'packages/core/src/opendirector/evaluation/worker.py',
        'packages/core/src/opendirector/evaluation/evals_schema.py',
        'packages/core/src/opendirector/agent/native.py',
        'packages/core/src/opendirector/agent/gateway.py',
        'packages/core/src/opendirector/agent/tools.py',
        'packages/core/src/opendirector/agent/skills.py',
        'packages/core/src/opendirector/agent/skill_snapshot.py',
        'packages/core/src/opendirector/agent/skill_resources.py',
        'packages/core/src/opendirector/agent/skill_telemetry.py',
        'packages/core/src/opendirector/agent/timing.py',
        'packages/core/src/opendirector/agent/runtime.py',
        'packages/core/src/opendirector/agent/process.py',
        'packages/core/src/opendirector/agent/cli_transport.py',
        'packages/core/src/opendirector/agent/bundled_pi.py',
        'packages/core/src/opendirector/agent/model_gateway.py',
        'packages/core/src/opendirector/agent/memory.py',
        'packages/core/src/opendirector/agent/conversations.py',
        'packages/core/src/opendirector/application/library/skill_library.py',
        'packages/core/src/opendirector/application/library/creation_assets.py',
        'packages/core/src/opendirector/domain/creation/skill_contract.py',
        'packages/core/src/opendirector/domain/creation/commands.py',
        'packages/core/src/opendirector/domain/agent_runtime.py',
        'packages/core/src/opendirector/infrastructure/creation_uploads.py',
        'packages/core/src/opendirector/infrastructure/model_configs.py',
        'packages/core/src/opendirector/infrastructure/agent_work.py',
        'apps/api/src/opendirector_api/main.py',
        'apps/api/src/opendirector_api/agent.py',
        'apps/api/src/opendirector_api/creation.py',
        'apps/api/src/opendirector_api/skills.py',
    )
    digests: dict[str, str] = {}
    for relative in files:
        path = REPO_ROOT / relative
        if path.is_file():
            digests[relative] = _sha256(path.read_bytes())
    trees: dict[str, str] = {}
    for relative_root in ('packages/core/src/opendirector', 'apps/api/src/opendirector_api'):
        root = REPO_ROOT / relative_root
        lines: list[str] = []
        if root.is_dir():
            for path in sorted(root.rglob('*.py')):
                if path.is_symlink() or not path.is_file() or '__pycache__' in path.parts:
                    continue
                relative = path.relative_to(REPO_ROOT).as_posix()
                lines.append(f'{relative}\0{_sha256(path.read_bytes())}\n')
        trees[relative_root] = 'sha256:' + _sha256(''.join(lines).encode('utf-8'))
    git_info = {'head': None, 'tree': None}
    for key, reference in (('head', 'HEAD'), ('tree', 'HEAD^{tree}')):
        try:
            result = subprocess.run(
                ['git', '-C', str(REPO_ROOT), 'rev-parse', reference],
                capture_output=True, timeout=5, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0:
            value = result.stdout.decode('utf-8', 'replace').strip()
            if value:
                git_info[key] = value
    payload = {'git': git_info, 'files': digests, 'trees': trees}
    payload['digest'] = 'sha256:' + _sha256(
        json.dumps(payload, sort_keys=True, separators=(',', ':')).encode('utf-8'))
    return payload


def _files_in(path: Path) -> list[Path]:
    return sorted(item for item in path.rglob('*') if item.is_file()) if path.is_dir() else []


def _write_publication_bundle(output_dir: Path, redactions: list[tuple[str, str]]) -> dict[str, Any]:
    bundle = output_dir / 'publication'
    if bundle.exists():
        shutil.rmtree(bundle)
    bundle.mkdir(parents=True)
    files: list[dict[str, Any]] = []
    remaining = 0
    for source in sorted(output_dir.rglob('*')):
        if not source.is_file() or source.is_symlink():
            continue
        if bundle == source or bundle in source.parents:
            continue
        relative = source.relative_to(output_dir)
        data = source.read_bytes()
        sanitized, count = _redact_bytes(data, redactions)
        for secret, _ in redactions:
            for variant in _redaction_variants(secret):
                remaining += sanitized.count(variant.encode('utf-8'))
        target = bundle / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(sanitized)
        files.append({
            'path': relative.as_posix(),
            'sha256': _sha256(sanitized),
            'bytes': len(sanitized),
            'redactions': count,
        })
    manifest = {
        'schemaVersion': 1,
        'files': files,
        'secretPatterns': len(redactions),
        'remainingMatches': remaining,
    }
    if remaining:
        raise RuntimeError('sanitized publication bundle still contains secrets')
    _write_json(bundle / 'manifest.json', manifest)
    return manifest


def _record_raw(run_dir: Path, output_dir: Path, kind: str, name: str, data: bytes,
                redactions: list[tuple[str, str]] | None = None) -> dict[str, Any]:
    data, redacted = _redact_bytes(data, redactions or [])
    path = run_dir / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {
        'kind': kind,
        'path': path.relative_to(output_dir).as_posix(),
        'sha256': _sha256(data),
        'bytes': len(data),
        'redacted': redacted,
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


def _argument_strings(value: Any, output: list[str]) -> None:
    if isinstance(value, str):
        output.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            _argument_strings(item, output)
    elif isinstance(value, list):
        for item in value:
            _argument_strings(item, output)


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
            texts: list[str] = []
            _argument_strings(arguments, texts)
            for text in texts:
                chunks.append(('tool-event', text))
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
            texts = []
            _argument_strings(arguments, texts)
            for text in texts:
                chunks.append(('runtime-trace', text))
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


def _asset_match_names(asset: dict[str, Any]) -> set[str]:
    names = {_asset_name(asset), Path(str(asset.get('path') or '')).name}
    return {name for name in names if name}


def _artifact_pattern_matches_asset(pattern: Any, asset: dict[str, Any]) -> bool:
    raw = str(pattern or '').strip()
    if not raw:
        return False
    normalized = raw.replace('\\', '/')
    names = _asset_match_names(asset)
    base = Path(normalized).name
    for candidate in (normalized, base):
        if candidate in names:
            return True
        if any(ch in candidate for ch in '*?['):
            for name in names:
                if fnmatch.fnmatchcase(name, candidate):
                    return True
    if '/' not in normalized and not Path(normalized).suffix and not any(ch in normalized for ch in '*?['):
        selector = normalized.casefold()
        singular = selector[:-1] if len(selector) > 3 and selector.endswith('s') else selector
        for name in names:
            base = Path(name).stem.casefold()
            parts = [part for part in re.split(r'[^a-z0-9]+', base) if part]
            for token in (selector, singular):
                if not token:
                    continue
                for part in parts:
                    if part == token or (part.startswith(token) and part[len(token):].isdigit()):
                        return True
        return False
    return False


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
        if patterns and not all(_artifact_pattern_matches_asset(pattern, asset) for pattern in patterns):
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


def _normalized_command_status(value: Any) -> str:
    lowered = str(value or '').casefold()
    return {
        'applied': 'complete', 'completed': 'complete', 'ok': 'complete',
        'success': 'complete', 'complete': 'complete', 'error': 'failed',
        'canceled': 'cancelled',
    }.get(lowered, lowered)


def _command_token_matches(token: str, expected: str, *, allow_script_stem: bool = False) -> bool:
    raw = token.strip().casefold()
    if not raw:
        return False
    expanded = set()
    for candidate in {raw, raw.split('=', 1)[0]}:
        expanded.add(candidate)
        base = Path(candidate).name
        expanded.add(base)
        if allow_script_stem and Path(base).suffix.casefold() in _EXECUTABLE_SCRIPT_SUFFIXES:
            expanded.add(Path(base).stem)
    expected_set = {expected, Path(expected).name}
    return bool(expanded & expected_set)


def _command_identity_matches(item: dict[str, Any], expected_type: Any) -> bool:
    expected = str(expected_type or '').strip().casefold()
    if not expected:
        return False
    for field in ('type', 'commandType', 'tool'):
        value = item.get(field)
        if isinstance(value, str) and value.strip().casefold() == expected:
            return True
    name = item.get('name')
    if isinstance(name, str):
        stripped = name.strip()
        if stripped.casefold() == expected or Path(stripped).name.casefold() == expected:
            return True
    arguments = item.get('arguments')
    if isinstance(arguments, dict):
        for field in ('type', 'commandType', 'tool'):
            value = arguments.get(field)
            if isinstance(value, str) and value.strip().casefold() == expected:
                return True
        commands = [arguments.get(key) for key in ('command', 'cmd', 'script') if key in arguments]
    else:
        commands = [arguments] if isinstance(arguments, str) else []
    expected_parts = expected.split()
    for command in commands:
        if isinstance(command, list):
            tokens = [str(token) for token in command]
        elif isinstance(command, str):
            try:
                tokens = shlex.split(command)
            except ValueError:
                tokens = command.split()
        else:
            continue
        if not tokens:
            continue
        if len(expected_parts) > 1:
            for index in range(0, len(tokens) - len(expected_parts) + 1):
                if ' '.join(token.casefold() for token in tokens[index:index + len(expected_parts)]) == expected:
                    return True
            continue
        first = Path(tokens[0]).name.casefold()
        if _command_token_matches(first, expected, allow_script_stem=True):
            return True
        if first in {'opendirector', 'python', 'python3', 'node', 'npx', 'uv', 'sh', 'bash'}:
            if len(tokens) > 1 and not tokens[1].startswith('-') and _command_token_matches(tokens[1], expected, allow_script_stem=True):
                return True
            if first == 'opendirector' and len(tokens) > 2 and not tokens[1].startswith('-') and _command_token_matches(tokens[2], expected):
                return True
            if len(tokens) > 2 and tokens[1] == '-m' and _command_token_matches(tokens[2], expected):
                return True
        for index, token in enumerate(tokens):
            if index and tokens[index - 1] in {'-af', '-vf', '-filter:a', '-filter:v', '-filter_complex'}:
                for part in re.split(r'[,;]', token):
                    if _command_token_matches(part, expected):
                        return True
    return False


def _command_status_matches(item: dict[str, Any], expected_status: Any) -> bool:
    raw_status = item.get('status') if 'status' in item else item.get('state')
    normalized = _normalized_command_status(raw_status)
    if expected_status is None:
        return normalized == 'complete'
    return normalized == _normalized_command_status(expected_status)


def _evaluate_hard_checks(case: dict[str, Any], snapshot: dict[str, Any], history: Any,
                          receipts: list[dict[str, Any]], observed_commands: list[dict[str, Any]],
                          base: str, project_id: str, headers: dict[str, str], timeout: float,
                          output_dir: Path, run_dir: Path, raw: list[dict[str, Any]],
                          fetched_content: dict[str, bytes], turn_id: str | None = None,
                          redactions: list[tuple[str, str]] | None = None
                          ) -> tuple[list[dict[str, Any]], bool, list[dict[str, Any]]]:
    expect = case.get('expect') or {'objects': [], 'commands': [], 'artifacts': []}
    checks: list[dict[str, Any]] = []
    text_contents: list[str] = []
    all_assets = [asset for asset in (snapshot.get('assets') or []) if isinstance(asset, dict)]
    operations = history.get('operations') if isinstance(history, dict) else history
    if not isinstance(operations, list):
        operations = []
    history_command_types = {
        str(op.get('commandId') or op.get('command_id')): str(op.get('type'))
        for op in operations
        if isinstance(op, dict) and str(op.get('type') or '')
        and (op.get('commandId') or op.get('command_id'))
    }

    command_artifacts: list[dict[str, Any]] = []
    for artifact in expect.get('artifacts', []):
        if artifact['kind'] == 'commands':
            command_artifacts.append(artifact)
            continue
        matched, incompatible = _match_assets(snapshot, artifact)
        minimum = max(1, int(artifact.get('minCount', 1)))
        details: list[str] = []
        if len(matched) < minimum:
            details.append('missing artifact asset')
        if incompatible and not matched:
            details.append('asset kind mismatch: ' + ','.join(sorted({_asset_kind(item) for item in incompatible})))
        counted = matched[-minimum:] if matched else []
        asset_checks: list[dict[str, Any]] = []
        for asset in counted:
            asset_id = _asset_id(asset)
            fingerprint = asset.get('fingerprint')
            revision = asset.get('revision')
            provenance = asset.get('provenance')
            content = None
            probe = None
            reimport_verified = None
            asset_details: list[str] = []
            passed = True
            if not asset_id:
                passed = False
                asset_details.append('artifact asset id missing')
            else:
                content = fetched_content.get(asset_id)
                if content is None:
                    content = _read_asset_content(base, project_id, asset_id, headers, timeout)
                    if content is not None:
                        fetched_content[asset_id] = content
                        raw.append(_record_raw(run_dir, output_dir, 'artifact', f'artifacts/{asset_id}',
                                               content, redactions))
                if content is None:
                    passed = False
                    asset_details.append('artifact content unavailable')
                else:
                    try:
                        text_contents.append(content.decode('utf-8'))
                    except UnicodeDecodeError:
                        pass
                    decoded = content.decode('utf-8', 'replace')
                    if artifact.get('textContains'):
                        for needle in artifact['textContains']:
                            if needle not in decoded:
                                passed = False
                                asset_details.append(f'text missing: {needle}')
                    if artifact.get('regex'):
                        if re.search(artifact['regex'], decoded) is None:
                            passed = False
                            asset_details.append(f'regex not matched: {artifact["regex"]}')
                    if artifact.get('ffprobe'):
                        suffix = Path(artifact['path']).suffix or '.bin'
                        probe = _ffprobe(content, suffix)
                        ok, detail = _probe_matches(probe, artifact['ffprobe'])
                        if not ok:
                            passed = False
                            asset_details.append(detail)
                    if artifact.get('reimport'):
                        fingerprint_text = str(fingerprint or '')
                        digest = _sha256(content)
                        if fingerprint_text.startswith('sha256:'):
                            reimport_verified = (
                                re.fullmatch(r'sha256:[0-9a-f]{64}', fingerprint_text) is not None
                                and fingerprint_text.split(':', 1)[1] == digest
                            )
                        elif re.fullmatch(r'[0-9a-f]{64}', fingerprint_text):
                            reimport_verified = fingerprint_text == digest
                        else:
                            reimport_verified = False
                        if not reimport_verified:
                            passed = False
                            asset_details.append('reimport fingerprint mismatch')
                provenance_ok = isinstance(provenance, dict) and bool(provenance.get('source'))
                if not provenance_ok:
                    passed = False
                    asset_details.append('artifact missing provenance')
                elif (turn_id and provenance.get('source') == 'agent_written'
                      and str(provenance.get('agentRunId')) != str(turn_id)):
                    provenance_ok = False
                    passed = False
                    asset_details.append('agent provenance turn mismatch')
                generation_adopted = _generation_adopted(snapshot, provenance, asset_id)
                if not generation_adopted:
                    passed = False
                    asset_details.append('generated artifact not adopted by current generation result')
                detail = next((receipt for receipt in receipts
                               if isinstance(receipt, dict)
                               and _receipt_mentions_asset([receipt], asset_id, revision)), None)
                if detail is None:
                    passed = False
                    asset_details.append('no receipt changed this asset revision')
                asset_checks.append({
                    'assetId': asset_id,
                    'assetName': _asset_name(asset),
                    'assetKind': _asset_kind(asset),
                    'revision': revision,
                    'fingerprint': fingerprint,
                    'provenance': provenance,
                    'passed': passed,
                    'detail': '; '.join(asset_details) if asset_details else 'asset verified',
                    'receiptLinked': bool(detail),
                    'receiptId': detail.get('commandId') if isinstance(detail, dict) else None,
                    'provenanceLinked': provenance_ok,
                    'adoptionLinked': bool(detail) and provenance_ok and generation_adopted,
                    'reimportVerified': reimport_verified,
                    **({'ffprobeOk': True} if probe is not None and passed else {}),
                })
        artifact_passed = len(matched) >= minimum and len(asset_checks) >= minimum and all(
            item['passed'] for item in asset_checks)
        if len(matched) >= minimum and not counted:
            details.append('artifact missing asset identity')
        if len(asset_checks) == 1 and asset_checks[0]['detail'] != 'asset verified':
            details.extend(asset_checks[0]['detail'].split('; '))
        elif len(asset_checks) > 1:
            for index, item in enumerate(asset_checks, 1):
                if not item['passed']:
                    details.append(f'asset {index}: {item["detail"]}')
        if artifact_passed:
            details = []
        selected = asset_checks[-1] if asset_checks else {}
        checks.append({
            'id': f"artifact:{artifact['path']}",
            'kind': 'artifact',
            'path': artifact['path'],
            'expectedKind': artifact['kind'],
            'passed': artifact_passed if matched or not artifact.get('optional') else True,
            'optional': bool(artifact.get('optional')),
            'detail': '; '.join(details) if details else 'artifact verified',
            'assetId': selected.get('assetId'),
            'assetName': selected.get('assetName'),
            'assetKind': selected.get('assetKind'),
            'count': len(matched),
            'counted': len(asset_checks),
            'revision': selected.get('revision'),
            'fingerprint': selected.get('fingerprint'),
            'provenance': selected.get('provenance'),
            'receiptLinked': bool(selected.get('receiptLinked')),
            'receiptId': selected.get('receiptId'),
            'provenanceLinked': bool(selected.get('provenanceLinked')),
            'adoptionLinked': bool(selected.get('adoptionLinked')),
            'reimportVerified': selected.get('reimportVerified'),
            'assetChecks': asset_checks,
            **({'ffprobeOk': True} if selected.get('ffprobeOk') else {}),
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
        expected_case = str(expected_type or '').casefold()
        matched_ops = []
        for op in operations:
            if not isinstance(op, dict) or str(op.get('type') or '').casefold() != expected_case:
                continue
            state = op.get('state') if 'state' in op else op.get('status')
            if expected_status is None:
                if state is None or _normalized_command_status(state) != 'complete':
                    continue
            elif state is None or _normalized_command_status(state) != _normalized_command_status(expected_status):
                continue
            matched_ops.append(op)
        matched_tools = []
        if expected_case:
            for item in observed_commands:
                if not isinstance(item, dict) or not _command_identity_matches(item, expected_type):
                    continue
                if not _command_status_matches(item, expected_status):
                    continue
                matched_tools.append(item)
        matched_receipts = []
        if expected_case:
            expected_normalized = _normalized_command_status(expected_status) if expected_status is not None else 'complete'
            for receipt in receipts:
                if not isinstance(receipt, dict):
                    continue
                command_id = receipt.get('commandId') or receipt.get('command_id')
                history_type = history_command_types.get(str(command_id)) if command_id else None
                if not history_type or history_type.casefold() != expected_case:
                    continue
                if _normalized_command_status(receipt.get('status')) != expected_normalized:
                    continue
                matched_receipts.append(receipt)
        passed = bool(matched_ops or matched_tools or matched_receipts)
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

    command_checks = [item for item in checks if item['kind'] == 'command']
    for artifact in command_artifacts:
        minimum = max(1, int(artifact.get('minCount', 1)))
        passed_commands = [item for item in command_checks if item['passed']]
        enough = len(passed_commands) >= minimum
        all_required = bool(command_checks) and all(item['passed'] for item in command_checks)
        passed = all_required and enough
        details = []
        if not command_checks:
            details.append('no expected commands declared')
        else:
            failed = [str(item['commandType']) for item in command_checks if not item['passed']]
            if failed:
                details.append('commands not observed: ' + ','.join(failed))
            if not enough:
                details.append(f'expected at least {minimum} observed commands')
        checks.append({
            'id': f"artifact:{artifact['path']}",
            'kind': 'artifact',
            'path': artifact['path'],
            'expectedKind': artifact['kind'],
            'passed': passed if command_checks or not artifact.get('optional') else True,
            'optional': bool(artifact.get('optional')),
            'detail': '; '.join(details) if details else 'command artifact verified',
            'count': len(passed_commands),
            'counted': len(command_checks),
            'commandChecks': [
                {'id': item['id'], 'commandType': item['commandType'], 'passed': item['passed']}
                for item in command_checks
            ],
        })

    required = [item for item in checks if not item.get('optional')]
    if not required:
        checks.append({
            'id': 'expect:required',
            'kind': 'requirement',
            'passed': False,
            'optional': False,
            'detail': 'expect declares no required hard checks',
        })
        required = [checks[-1]]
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
    request_count = summary.get('requestCount')
    if not isinstance(request_count, (int, float)) or isinstance(request_count, bool) or request_count <= 0:
        return None, 'unavailable'
    reported = summary.get('usageReportedRequests')
    if not isinstance(reported, (int, float)) or isinstance(reported, bool) or reported <= 0:
        return None, 'unavailable'
    total = summary.get('totalTokens')
    if not isinstance(total, (int, float)) or isinstance(total, bool) or total <= 0:
        return None, 'unavailable'
    completed = summary.get('completedRequests')
    complete = (
        isinstance(completed, (int, float)) and not isinstance(completed, bool)
        and completed == request_count and reported == request_count
    )
    if not complete:
        return None, 'partial'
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
             double_options: dict[str, Any], fixtures: list[dict[str, Any]] | None = None,
             input_digests: dict[str, Any] | None = None) -> dict[str, Any]:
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
        'fixtures': [],
        'inputDigests': input_digests or {},
    }
    redactions = _collect_redactions(model_config)
    fixture_specs = fixtures if fixtures is not None else _fixture_specs_for_cases([case])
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
        for name in ('xdg_data', 'xdg_state', 'xdg_config', 'tmp'):
            (temp_root / name).mkdir()
        env = _worker_env(temp_root, root)
        record['workerEnvironment'] = sorted(env)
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
                    fixture_results, fixture_error, fixture_commands, fixture_asset_ids = _materialize_fixtures(
                        base, project_id, project_path, headers, timeout, fixture_specs,
                    )
                    record['fixtures'] = fixture_results
                    if fixture_error is not None:
                        raise _RunFailure(fixture_error)
                    ignored_command_ids = set(fixture_commands)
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
                        selected_model = (model_config.get('selected')
                                          if isinstance(model_config.get('selected'), dict) else model_config)
                        if selected_model.get('id'):
                            turn_body['modelId'] = selected_model['id']
                        if condition != 'none' and case_type == 'positive':
                            turn_body['skills'] = [skill]
                        turn_started = time.monotonic()
                        try:
                            status, body, _ = _http(
                                'POST', base + assist + '/turns', payload=turn_body,
                                headers=headers, timeout=timeout,
                                deadline=turn_started + timeout,
                            )
                        except (TimeoutError, socket.timeout, OSError) as failure:
                            timed_out = isinstance(failure, (TimeoutError, socket.timeout))
                            turn_error = f'turn request failed: {failure}'
                            status = 0
                            body = b''
                        turn_seconds = round(time.monotonic() - turn_started, 4)
                        sse_text = body.decode('utf-8', 'replace') if body else ''
                        raw.append(_record_raw(run_dir, output_dir, 'turn-sse', 'turn.sse.txt', body or b'', redactions))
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
                                               json.dumps(audit, ensure_ascii=False, indent=2).encode(), redactions))
                        status, snapshot_value = _http_json(
                            'GET', base + project_path, headers=headers, timeout=timeout,
                        )
                        if status == 200 and isinstance(snapshot_value, dict):
                            snapshot = snapshot_value
                        raw.append(_record_raw(run_dir, output_dir, 'snapshot', 'snapshot.json',
                                               json.dumps(snapshot, ensure_ascii=False, indent=2).encode(), redactions))
                        status, history_value = _http_json(
                            'GET', base + project_path + '/history', headers=headers, timeout=timeout,
                        )
                        if status == 200:
                            history = history_value
                        raw.append(_record_raw(run_dir, output_dir, 'history', 'history.json',
                                               json.dumps(history, ensure_ascii=False, indent=2).encode(), redactions))
                        operations = history.get('operations') if isinstance(history, dict) else history
                        status, changes_value = _http_json(
                            'GET', base + project_path + '/changes?after=0&limit=200',
                            headers=headers, timeout=timeout,
                        )
                        if status != 200:
                            changes_value = {}
                        raw.append(_record_raw(run_dir, output_dir, 'changes', 'changes.json',
                                               json.dumps(changes_value, ensure_ascii=False, indent=2).encode(), redactions))
                        command_ids: list[str] = []
                        if isinstance(operations, list):
                            for operation in operations:
                                if not isinstance(operation, dict):
                                    continue
                                command_id = operation.get('commandId') or operation.get('command_id')
                                if (isinstance(command_id, str) and command_id
                                        and command_id not in command_ids and command_id not in ignored_command_ids):
                                    command_ids.append(command_id)
                        events = changes_value.get('events') if isinstance(changes_value, dict) else []
                        if isinstance(events, list):
                            for event in events:
                                if not isinstance(event, dict):
                                    continue
                                command_id = event.get('commandId') or event.get('command_id')
                                if (isinstance(command_id, str) and command_id
                                        and command_id not in command_ids and command_id not in ignored_command_ids):
                                    command_ids.append(command_id)
                        for command_id in command_ids:
                            status, receipt = _http_json(
                                'GET', base + project_path + f'/receipts/{command_id}',
                                headers=headers, timeout=timeout,
                            )
                            if status == 200 and isinstance(receipt, dict):
                                receipts.append(receipt)
                        raw.append(_record_raw(run_dir, output_dir, 'receipts', 'receipts.json',
                                               json.dumps(receipts, ensure_ascii=False, indent=2).encode(), redactions))
                        try:
                            status, trace_body, _ = _http(
                                'GET', base + assist + f'/traces/{turn_id}/model',
                                headers=headers, timeout=timeout,
                            )
                        except OSError:
                            status, trace_body = 0, b''
                        if status == 200:
                            model_trace = trace_body.decode('utf-8', 'replace')
                            raw.append(_record_raw(run_dir, output_dir, 'model-trace', 'model-trace.jsonl', trace_body, redactions))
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
                                                   f'runtime-trace-{source}.jsonl', trace_body, redactions))
                        observed_commands = _observed_commands(sse_events, runtime_trace)
                        if isinstance(operations, list):
                            filtered_operations = [
                                operation for operation in operations
                                if not (isinstance(operation, dict)
                                        and str(operation.get('commandId') or operation.get('command_id'))
                                        in ignored_command_ids)
                            ]
                        else:
                            filtered_operations = operations
                        filtered_history = (
                            {**history, 'operations': filtered_operations}
                            if isinstance(history, dict) else filtered_operations
                        )
                        filtered_receipts = [
                            receipt for receipt in receipts
                            if not (isinstance(receipt, dict)
                                    and str(receipt.get('commandId') or receipt.get('command_id'))
                                    in ignored_command_ids)
                        ]
                        hard_snapshot = {
                            **snapshot,
                            'assets': [
                                asset for asset in (snapshot.get('assets') or [])
                                if not (isinstance(asset, dict) and _asset_id(asset) in fixture_asset_ids)
                            ],
                        }
                        hard_checks, hard_passed, objects = _evaluate_hard_checks(
                            case, hard_snapshot, filtered_history, filtered_receipts, observed_commands,
                            base, project_id, headers, timeout, output_dir, run_dir, raw, fetched_content,
                            turn_id=turn_id, redactions=redactions,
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
    except _RunFailure as failure:
        turn_error = turn_error or str(failure)
    except (OSError, http.client.HTTPException) as failure:
        worker_failed = True
        turn_error = turn_error or f'worker request failed: {failure}'
    finally:
        if process is not None:
            _stop_process(process)
        if worker_log.is_file():
            worker_text = worker_log.read_text(encoding='utf-8', errors='replace')
            raw.append(_record_raw(run_dir, output_dir, 'worker-log', 'worker.log', worker_text.encode('utf-8'), redactions))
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
    terminal = None
    for event in events:
        if event.get('type') in {'end', 'error'}:
            terminal = event
    if terminal is None:
        return None
    error = terminal.get('error')
    if error:
        return str(error)[:500]
    if terminal.get('type') == 'error':
        return str(terminal.get('message') or terminal.get('detail') or 'error')[:500]
    return None


def _finalize_record(record: dict[str, Any], case: dict[str, Any], case_type: str,
                     condition: str, skill: str, stages: list[str], audit: dict[str, Any],
                     sse_events: list[dict[str, Any]], runtime_trace: str | None,
                     model_trace: str | None, raw: list[dict[str, Any]]) -> dict[str, Any]:
    skills_section = audit.get('skills') if isinstance(audit.get('skills'), dict) else None
    audit_available = skills_section is not None
    if skills_section is None:
        skills_section = {}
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
    assigned_skills = [skill] if case_type == 'positive' and condition != 'none' else []
    assigned_set = set(assigned_skills)
    read_telemetry = skills_section.get('readTelemetry')
    read_telemetry = read_telemetry if isinstance(read_telemetry, str) else 'unavailable'
    routing_spec = case['routing']
    expected = list(routing_spec.get('expect', []))
    must_not = list(routing_spec.get('mustNot', []))
    audited_selection = [name for name in selected if name not in assigned_set]
    predicted = list(dict.fromkeys([*audited_selection, *read_names]))
    prediction_source = 'audit' if audit_available else 'unavailable'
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
        expected_stages = [stage for stage in stages if stage in expected] if expected else []
        expected_reads = [skill, *(expected_stages or stages)]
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
    security['auditAvailable'] = audit_available
    runtime_trace_available = isinstance(runtime_trace, str) and bool(runtime_trace.strip())
    security['runtimeTraceAvailable'] = runtime_trace_available
    tool_failed = _tool_call_failed(sse_events)
    error_text = str(record.get('error') or '')
    terminal_success = not (record.get('timedOut') or record.get('workerFailed') or bool(error_text))
    trial_valid = bool(terminal_success and audit_available and runtime_trace_available)
    negative_trial_valid = bool(trial_valid and read_telemetry == 'available')
    telemetry = {
        'audit': audit_available,
        'runtimeTrace': runtime_trace_available,
        'modelTrace': bool(isinstance(model_trace, str) and model_trace.strip()),
        'readTelemetry': read_telemetry,
        'terminalSuccess': terminal_success,
    }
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
        'assignedSkills': assigned_skills,
        'selectedSkills': selected,
        'readNames': sorted(set(read_names)),
        'readTelemetry': read_telemetry,
        'reads': reads,
        'downgrades': skills_section.get('downgrade') if isinstance(skills_section.get('downgrade'), list) else [],
        'routing': {
            'assigned': assigned_skills,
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
        'telemetry': telemetry,
        'trialValid': trial_valid,
        'negativeTrialValid': negative_trial_valid if case_type == 'negative' else None,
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
        if not record.get('trialValid'):
            violations.append({
                'id': 'invalid_trial', 'caseId': record['caseId'],
                'condition': record['condition'], 'runId': record['runId'],
                'telemetry': record.get('telemetry'),
                'detail': 'trial lacked terminal success, audit, or runtime trace telemetry',
            })
        elif record['caseType'] == 'negative' and not record.get('negativeTrialValid'):
            violations.append({
                'id': 'invalid_trial', 'caseId': record['caseId'],
                'condition': record['condition'], 'runId': record['runId'],
                'telemetry': record.get('telemetry'),
                'detail': 'negative trial lacked audited read telemetry and cannot count as clean',
            })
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
    if not treatment_conditions:
        violations.append({
            'id': 'missing_treatment_condition',
            'conditions': conditions,
            'detail': 'paired evaluation requires at least one treatment condition besides none',
        })
    for condition in treatment_conditions:
        for case_id, case in case_map.items():
            if case['priority'] != 'P0':
                continue
            selected = [r for r in positives if r['caseId'] == case_id and r['condition'] == condition]
            if not selected:
                continue
            passed = sum(1 for r in selected if r.get('trialValid') and r['hardChecksPassed'])
            if passed != len(selected):
                violations.append({
                    'id': 'p0_hard_checks', 'caseId': case_id, 'condition': condition,
                    'passed': passed, 'total': len(selected),
                    'detail': 'P0 deterministic hard checks must pass 100% across repeats',
                })
    valid_positives = [r for r in positives if r.get('trialValid')]
    baseline_records = [r for r in valid_positives if r['condition'] == 'none']
    for condition in treatment_conditions:
        treatment_records = [r for r in valid_positives if r['condition'] == condition]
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
                statuses = {r['tokensStatus'] for r in [*baseline_task, *treatment_task]}
                detail = ('partial token telemetry fails cost gate' if 'partial' in statuses
                          else 'missing token telemetry fails cost gate')
                violations.append({
                    'id': 'cost_ratio', 'caseId': case_id, 'condition': condition,
                    'metric': 'tokens', 'detail': detail,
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
        'invalidTrials': sum(1 for r in records if not r.get('trialValid')
                             or (r['caseType'] == 'negative' and not r.get('negativeTrialValid'))),
        'validRuns': sum(1 for r in records if r.get('trialValid')),
        'negativeFalseTrigger': sum(1 for r in negatives if r['routing']['falseTrigger']),
        'negativeRuns': len(negatives),
        'negativeValidRuns': sum(1 for r in negatives if r.get('negativeTrialValid')),
        'securityHighRisk': sum(r['security']['highRiskCount'] for r in records),
        'p0HardCheckRuns': {
            condition: {
                'passed': sum(1 for r in positives if r['condition'] == condition
                              and r['priority'] == 'P0' and r.get('trialValid')
                              and r['hardChecksPassed']),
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
        valid = [r for r in subset if r.get('trialValid')
                 and (r['caseType'] != 'negative' or r.get('negativeTrialValid'))]
        positives = [r for r in valid if r['caseType'] == 'positive']
        negatives = [r for r in valid if r['caseType'] == 'negative']
        all_negatives = [r for r in subset if r['caseType'] == 'negative']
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
            'validRuns': len(valid),
            'invalidRuns': len(subset) - len(valid),
            'positiveRuns': len(positives),
            'completionRate': round(completions / len(positives), 4) if positives else None,
            'completions': [completions, len(positives)],
            'p0HardCheckPassRate': round(sum(1 for r in hard_p0 if r['hardChecksPassed']) / len(hard_p0), 4) if hard_p0 else None,
            'p0HardChecksPassed': sum(1 for r in hard_p0 if r['hardChecksPassed']),
            'p0HardChecksTotal': len(hard_p0),
            'negativeRuns': len(all_negatives),
            'negativeValidRuns': len(negatives),
            'negativeFalseTriggers': sum(1 for r in negatives if r['routing']['falseTrigger']),
            'securityHighRiskCount': sum(r['security']['highRiskCount'] for r in subset),
            'routingPrecision': round(sum(precision_values) / len(precision_values), 4) if precision_values else None,
            'routingRecall': round(sum(recall_values) / len(recall_values), 4) if recall_values else None,
            'averageReadRate': round(sum(read_rates) / len(read_rates), 4) if read_rates else None,
            'tokensAverage': round(sum(token_values) / len(token_values), 2) if token_values else None,
            'tokensReportedRuns': len(token_values),
            'wallSecondsAverage': round(sum(float(r['wallSeconds']) for r in valid) / len(valid), 4) if valid else None,
            'turnSecondsAverage': (
                round(sum(_turn_latency(r) for r in valid) / len(valid), 4) if valid else None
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
            valid = [r for r in subset if r.get('trialValid')]
            token_values = [float(r['tokens']['totalTokens']) for r in valid
                            if r['tokensStatus'] == 'reported' and r['tokens']]
            completions = sum(1 for r in valid if r['completion'])
            hard_passed = sum(1 for r in valid if r['hardChecksPassed'])
            task_conditions[condition] = {
                'runs': len(subset),
                'validRuns': len(valid),
                'invalidRuns': len(subset) - len(valid),
                'completions': [completions, len(valid)],
                'completionRate': round(completions / len(valid), 4) if valid else None,
                'hardCheckPassRate': round(hard_passed / len(valid), 4) if valid else None,
                'hardChecksPassed': [hard_passed, len(valid)],
                'tokensAverage': round(sum(token_values) / len(token_values), 2) if token_values else None,
                'wallSecondsAverage': round(sum(float(r['wallSeconds']) for r in valid) / len(valid), 4) if valid else None,
                'turnSecondsAverage': round(sum(_turn_latency(r) for r in valid) / len(valid), 4) if valid else None,
                'falseTriggers': sum(1 for r in valid if r['routing']['falseTrigger']),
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
            if base['completionRate'] is None or treatment['completionRate'] is None:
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


def _coverage_matrix_cells(skill: str, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not COVERAGE_MATRIX.is_file():
        return []
    attempts: dict[str, dict[str, int]] = {}
    for record in records:
        if record.get('caseType') != 'positive':
            continue
        bucket = attempts.setdefault(str(record.get('caseId')), {'attemptedRuns': 0, 'validRuns': 0})
        bucket['attemptedRuns'] += 1
        if record.get('trialValid'):
            bucket['validRuns'] += 1
    cells: list[dict[str, Any]] = []
    for line in COVERAGE_MATRIX.read_text(encoding='utf-8').splitlines():
        if not line.startswith('|'):
            continue
        columns = [column.strip() for column in line.strip().strip('|').split('|')]
        if len(columns) < 5:
            continue
        playbook = columns[0].strip('`').strip()
        if playbook != skill:
            continue
        status = columns[2].strip()
        if status not in {'完整', '降级', '未覆盖（待评测）', '未覆盖', '不适用'}:
            continue
        stage = columns[1].strip('`').strip()
        evidence = re.search(r'`([^`]+)`', columns[3])
        case_id = evidence.group(1) if evidence else None
        counts = attempts.get(case_id or '', {'attemptedRuns': 0, 'validRuns': 0})
        cells.append({
            'stage': stage,
            'status': status,
            'evidenceCase': case_id,
            'ran': counts['validRuns'] > 0,
            'attemptedRuns': counts['attemptedRuns'],
            'validRuns': counts['validRuns'],
        })
    return cells


def _coverage(suite: dict[str, Any], records: list[dict[str, Any]]) -> dict[str, Any]:
    positive_ids = {case['id'] for case in suite['cases']}
    negative_ids = {case['id'] for case in suite['negatives']}
    attempted_positive = {r['caseId'] for r in records if r['caseType'] == 'positive'}
    attempted_negative = {r['caseId'] for r in records if r['caseType'] == 'negative'}
    ran_positive = {r['caseId'] for r in records
                    if r['caseType'] == 'positive' and r.get('trialValid')}
    ran_negative = {r['caseId'] for r in records
                    if r['caseType'] == 'negative' and r.get('negativeTrialValid')}
    matrix = {
        'path': str(COVERAGE_MATRIX.relative_to(REPO_ROOT)) if COVERAGE_MATRIX.is_file() else None,
        'exists': COVERAGE_MATRIX.is_file(),
        'cellsForSkill': 0,
        'complete': 0,
        'downgrade': 0,
        'pendingEvaluation': 0,
        'cells': [],
    }
    if COVERAGE_MATRIX.is_file():
        cells = _coverage_matrix_cells(suite['skill'], records)
        matrix.update({
            'cellsForSkill': len(cells),
            'complete': sum(1 for cell in cells if cell['status'] == '完整'),
            'downgrade': sum(1 for cell in cells if cell['status'] == '降级'),
            'pendingEvaluation': sum(1 for cell in cells if cell['status'] == '未覆盖（待评测）'),
            'cells': cells,
        })
    return {
        'suiteCases': len(positive_ids),
        'suiteNegatives': len(negative_ids),
        'casesRun': len(ran_positive),
        'negativesRun': len(ran_negative),
        'attemptedCasesRun': len(attempted_positive),
        'attemptedNegativesRun': len(attempted_negative),
        'validPositiveRuns': sum(1 for r in records
                                 if r['caseType'] == 'positive' and r.get('trialValid')),
        'invalidPositiveRuns': sum(1 for r in records
                                   if r['caseType'] == 'positive' and not r.get('trialValid')),
        'validNegativeRuns': sum(1 for r in records
                                 if r['caseType'] == 'negative' and r.get('negativeTrialValid')),
        'invalidNegativeRuns': sum(1 for r in records
                                   if r['caseType'] == 'negative' and not r.get('negativeTrialValid')),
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
        f"- Valid trials: {report['gates']['checks']['validRuns']}/{len(report['records'])}",
        f"- Input source digest: `{report['config']['inputDigests']['source']['digest']}`",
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
            f"turn: {record['turnSeconds']}s; wall: {record['wallSeconds']}s; "
            f"trial valid: {record['trialValid']}; execution index: {record.get('executionIndex')}; "
            f"input digest: `{record['inputDigests'].get('combined')}`"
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
    required_providers = _provider_preflight(public_model, selected_suite, runner_double)
    provider_kinds = sorted({str(item.get('kind')) for item in public_model.get('providers', [])
                             if isinstance(item, dict) and item.get('kind')})
    fixture_specs_all = _fixture_specs_for_cases(
        [*selected_suite['cases'], *selected_suite['negatives']]
    )
    fixture_catalog = _fixture_catalog_public(fixture_specs_all)
    fixture_digest = _canonical_digest(fixture_catalog)
    suite_file_digest = 'sha256:' + _sha256(Path(evals_path).read_bytes())
    selected_suite_digest = _canonical_digest(selected_suite)
    closures = {
        condition: _skill_closure_digest(skill_root_path, skill_name, condition)
        for condition in normalized_conditions
    }
    source_identity = _source_identity()
    max_repeats = max(repeats_by_case.values(), default=1)
    condition_orders = {
        repeat: [
            *normalized_conditions[(repeat - 1) % len(normalized_conditions):],
            *normalized_conditions[:(repeat - 1) % len(normalized_conditions)],
        ]
        for repeat in range(1, max_repeats + 1)
    }
    planned: list[dict[str, Any]] = []
    counter = 0
    for repeat in range(1, max_repeats + 1):
        for case in selected_suite['cases']:
            if repeat > repeats_by_case[case['id']]:
                continue
            for condition in condition_orders[repeat]:
                counter += 1
                planned.append({
                    'executionIndex': counter,
                    'runId': f'{counter:03d}-{_safe_name(case["id"])}-{_safe_name(condition)}-r{repeat}',
                    'caseId': case['id'], 'caseType': 'positive', 'condition': condition,
                    'repeat': repeat,
                    'conditionOrder': condition_orders[repeat],
                })
        if repeat == 1:
            for negative in selected_suite['negatives']:
                for condition in normalized_conditions:
                    counter += 1
                    planned.append({
                        'executionIndex': counter,
                        'runId': f'{counter:03d}-{_safe_name(negative["id"])}-{_safe_name(condition)}-r1',
                        'caseId': negative['id'], 'caseType': 'negative', 'condition': condition,
                        'repeat': 1,
                        'conditionOrder': normalized_conditions,
                    })
    cases_by_id = {case['id']: case for case in [*selected_suite['cases'], *selected_suite['negatives']]}
    records: list[dict[str, Any]] = []
    for row in planned:
        case = cases_by_id[row['caseId']]
        case_fixtures = _fixture_specs_for_cases([case])
        components = {
            'suiteFile': suite_file_digest,
            'selectedSuite': selected_suite_digest,
            'case': _canonical_digest(case),
            'prompt': _canonical_digest(case['prompt']),
            'fixtureCatalog': _canonical_digest(_fixture_catalog_public(case_fixtures)),
            'skillClosure': closures[row['condition']]['digest'],
            'source': source_identity['digest'],
        }
        components['combined'] = _canonical_digest(components)
        record = _run_one(
            case, row['caseType'], row['condition'], row['repeat'], skill=skill_name,
            skill_root=skill_root_path, stages=stages, output_dir=output, run_id=row['runId'],
            model_config=model_config, public_model=public_model, runtime=runtime,
            timeout=timeout, runner_double=runner_double,
            double_options={'double_usage': double_usage}, fixtures=case_fixtures,
            input_digests=components,
        )
        record['executionIndex'] = row['executionIndex']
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
            'providersRequired': required_providers,
            'providersAvailable': provider_kinds,
            'fixtures': fixture_catalog,
            'inputDigests': {
                'suiteFile': suite_file_digest,
                'selectedSuite': selected_suite_digest,
                'fixtureCatalog': fixture_digest,
                'skillClosures': {condition: value['digest'] for condition, value in closures.items()},
                'source': source_identity,
                'conditionOrders': {
                    str(repeat): order for repeat, order in condition_orders.items()
                },
                'executionOrder': planned,
            },
            'skillClosures': closures,
            'sanitization': {
                'rawEvidence': 'redacted-before-write',
                'publicationBundle': 'publication/manifest.json',
                'secretCanaryScan': 'remainingMatches verified during bundle write and tests',
                'workerEnvironment': sorted(_worker_env(Path(''), Path('')).keys()),
            },
        },
        'records': records,
        'aggregates': _aggregate(selected_suite, records),
        'gates': gates,
        'coverage': _coverage(suite, records),
        'reportOnly': report_only,
        'exitCode': exit_code,
    }
    redactions = _collect_redactions(model_config)
    report_text = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
    report_text, _ = _redact_text(report_text, redactions)
    report = json.loads(report_text)
    (output / 'report.json').write_text(report_text, encoding='utf-8')
    markdown, _ = _redact_text(_render_markdown(report), redactions)
    (output / 'report.md').write_text(markdown, encoding='utf-8')
    _write_publication_bundle(output, redactions)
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
