"""Expose skill documents without disclosing installation or project paths."""
import atexit
from hashlib import sha256
import os
from pathlib import Path
import shutil
import stat
import tempfile
import threading

from opendirector import installation
from opendirector.agent.skill_snapshot import _is_link, _resource_path, read_on_demand_resource
from opendirector.domain.creation.library_skills import is_script_path
from opendirector.domain.creation.skill_contract import (
    SkillContractInvalidError,
    SkillContractTooLargeError,
    contract_scripts,
    parse_contract_files,
    parse_contract_schema,
)
from opendirector.domain.projects import ProjectError


SKILL_ENGLISH = {
    'skill_server_outdated': 'Update the OpenDirector server to read skill content.',
    'skill_not_found': 'No skill with that name is available.',
    'skill_ambiguous': 'Multiple skills have this name. Resolve the conflict before continuing.',
    'skill_resource_unavailable': 'The requested skill resource is unavailable or is not UTF-8 text.',
    'skill_resource_too_large': 'The skill exceeds the resource size or file count limit.',
    'skill_script_forbidden': 'Only built-in or confirmed skill Python helpers under scripts/ can run.',
    'skill_script_untrusted': 'This skill contains scripts that require your confirmation before running.',
    'skill_contract_invalid': 'The skill package contract is invalid. Check skill.json, resources and checksums.',
    'skill_trust_not_required': 'This skill has no scripts that require confirmation.',
    'skill_version_mismatch': 'The selected skill does not match the installed built-in version.',
}

_TEXT = {'.md', '.txt', '.csv', '.json', '.yaml', '.yml', '.jinja', '.jinja2', '.py'}
_DIRECTORIES = {'references', 'scripts', 'examples', 'assets', 'templates', 'agents'}
_MAX_FILE = 1024 * 1024
_MAX_PACKAGE = 8 * _MAX_FILE


def _unavailable() -> ProjectError:
    return ProjectError('技能资源不可用或不是 UTF-8 文本。', 404, code='skill_resource_unavailable')


def _too_large() -> ProjectError:
    return ProjectError('技能资源大小或文件数量超出限制。', 413, code='skill_resource_too_large')


def _untrusted() -> ProjectError:
    return ProjectError('该技能包含需要确认的脚本，请先确认后再执行。', 403, code='skill_script_untrusted')


def _forbidden() -> ProjectError:
    return ProjectError('只能运行内置或已确认技能的 Python 辅助脚本。', 403, code='skill_script_forbidden')


def _invalid_contract() -> ProjectError:
    return ProjectError('技能包契约无效，请检查 skill.json、资源清单与校验和。', 422,
                        code='skill_contract_invalid')


def _contract_too_large() -> ProjectError:
    return ProjectError('skill.json 超过大小上限。', 413, code='skill_too_large')


def _select(catalog: list[dict], name: str) -> dict:
    matches = [item for item in catalog if item['name'] == name]
    if not matches:
        raise ProjectError('找不到此技能。', 404, code='skill_not_found')
    if len(matches) != 1:
        raise ProjectError('存在同名技能，请先解决名称冲突。', 409, code='skill_ambiguous')
    return matches[0]


def _files(root: Path) -> dict[str, Path]:
    files = {}
    pending = [root]
    remaining = 2048
    try:
        while pending:
            folder = pending.pop()
            if _is_link(folder) or folder.resolve() != folder.absolute():
                continue
            for child in folder.iterdir():
                remaining -= 1
                if remaining < 0:
                    raise _too_large()
                if (child.name.startswith('.') or child.name in {'__pycache__', 'node_modules'}
                        or any(c in child.name for c in '\\:') or _is_link(child)):
                    continue
                info = child.lstat()
                key = child.relative_to(root).as_posix()
                if stat.S_ISDIR(info.st_mode):
                    if folder != root or child.name in _DIRECTORIES:
                        pending.append(child)
                elif (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and child.suffix.lower() in _TEXT
                      and (folder != root or child.suffix.lower() in {'.md', '.txt'})):
                    files[key] = child
    except OSError:
        raise _unavailable() from None
    if 'SKILL.md' not in files:
        raise _unavailable()
    return files


def _package_files(root: Path) -> dict[str, Path]:
    files = {}
    pending = [root]
    remaining = 2048
    try:
        while pending:
            folder = pending.pop()
            if _is_link(folder) or folder.resolve() != folder.absolute():
                continue
            for child in folder.iterdir():
                remaining -= 1
                if remaining < 0:
                    raise _too_large()
                if (child.name.startswith('.') or child.name in {'__pycache__', 'node_modules'}
                        or any(c in child.name for c in '\\:') or _is_link(child)):
                    continue
                info = child.lstat()
                key = child.relative_to(root).as_posix()
                if stat.S_ISDIR(info.st_mode):
                    pending.append(child)
                elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                    try:
                        _resource_path(key)
                    except ValueError:
                        continue
                    files[key] = child
    except OSError:
        raise _unavailable() from None
    if 'SKILL.md' not in files:
        raise _unavailable()
    return files


def _read(file: Path) -> bytes:
    try:
        flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
        with os.fdopen(os.open(file, flags), 'rb') as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or file.resolve() != file.absolute() or not os.path.samestat(info, file.lstat())):
                raise _unavailable()
            data = stream.read(_MAX_FILE + 1)
    except OSError:
        raise _unavailable() from None
    if len(data) > _MAX_FILE:
        raise _too_large()
    return data


def _text(data: bytes) -> str:
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        raise _unavailable() from None


def _contract_dict(value):
    if value is None:
        return None
    if isinstance(value, dict):
        return value
    if hasattr(value, 'model_dump'):
        return value.model_dump(mode='json')
    return None


def _localized(contract: dict, field: str, language: str | None) -> str | None:
    mapping = contract.get(field)
    if not isinstance(mapping, dict):
        return None
    code = 'zh-CN' if str(language or '').lower().startswith('zh') else 'en-US'
    value = mapping.get(code) or mapping.get('en-US') or mapping.get('zh-CN')
    return value if isinstance(value, str) and value else None


def _metadata(item: dict, language: str | None = None, contract=None) -> dict:
    result = {key: item[key] for key in ('name', 'description', 'source')}
    contract_data = _contract_dict(contract if contract is not None else item.get('contract'))
    if contract_data is not None:
        display = _localized(contract_data, 'displayName', language)
        description = _localized(contract_data, 'description', language)
        if display is not None:
            result['displayName'] = display
        if description is not None:
            result['description'] = description
    return result


def _inline(item: dict) -> bool:
    return 'document' in item and 'resources' in item


def _inline_files(item: dict) -> dict[str, bytes]:
    document = item.get('document')
    resources = item.get('resources')
    if not isinstance(document, str) or not isinstance(resources, list):
        raise _unavailable()
    try:
        files = {'SKILL.md': document.encode('utf-8')}
    except UnicodeError:
        raise _unavailable() from None
    for resource in resources:
        if not isinstance(resource, dict) or not isinstance(resource.get('data'), (bytes, bytearray)):
            raise _unavailable()
        key = resource.get('path')
        if not isinstance(key, str) or not key:
            raise _unavailable()
        parts = key.split('/')
        if (any(part in {'', '.', '..'} or part.startswith('.') or part in {'__pycache__', 'node_modules'}
                or any(ch in part for ch in '\\:') or any(ord(ch) < 32 or ord(ch) == 127 for ch in part)
                for part in parts) or key.startswith('/') or key == 'SKILL.md'):
            raise _unavailable()
        if key in files:
            raise _unavailable()
        files[key] = bytes(resource['data'])
    return files


def _presentable(key: str) -> bool:
    parts = key.split('/')
    suffix = Path(key).suffix.lower()
    if len(parts) == 1:
        return suffix in {'.md', '.txt'}
    return parts[0] in _DIRECTORIES and suffix in _TEXT


def _validated_file_contract(item: dict, files: dict[str, bytes]) -> dict | None:
    sidecar = files.get('skill.json')
    if sidecar is None:
        return None
    try:
        contract, _ = parse_contract_files(sidecar, item.get('name', ''), files)
    except SkillContractTooLargeError:
        raise _contract_too_large() from None
    except SkillContractInvalidError:
        raise _invalid_contract() from None
    return contract.model_dump(mode='json')


def _normalized_contract_bytes(data: bytes) -> bytes:
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return data
    return text.replace('\r\n', '\n').replace('\r', '\n').encode('utf-8')


def _contract_from_files(item: dict, files: dict[str, bytes]) -> dict | None:
    existing = _contract_dict(item.get('contract'))
    if existing is not None:
        return existing
    sidecar = files.get('skill.json')
    if sidecar is None:
        return None
    try:
        contract = parse_contract_schema(sidecar, item.get('name', ''))
    except (SkillContractInvalidError, SkillContractTooLargeError):
        return None
    return contract.model_dump(mode='json')


def _script_state(item: dict, contract: dict | None, files=None):
    source = item.get('source')
    trust = item.get('scriptTrust', 'builtin' if source == 'builtin' else 'untrusted')
    declared = {path for path in (item.get('scripts') or ()) if is_script_path(path)}
    if contract is not None:
        declared |= {entry.get('path') for entry in contract.get('resources', ())
                     if isinstance(entry, dict) and entry.get('executable') is True
                     and isinstance(entry.get('path'), str) and is_script_path(entry.get('path'))}
    script_files = {key for key in files if is_script_path(key)} if files else set()
    if source == 'builtin':
        trusted = declared | (script_files if contract is None else set())
    elif trust == 'confirmed':
        trusted = declared
    else:
        trusted = set()
    untrusted = script_files - trusted
    return declared | script_files, untrusted, trusted, trust


def _on_demand_paths(item: dict, files: dict[str, bytes]) -> tuple[dict[str, dict], set[str]]:
    refs = {}
    raw_refs = item.get('onDemandResources')
    if isinstance(raw_refs, list):
        for ref in raw_refs:
            if isinstance(ref, dict) and isinstance(ref.get('path'), str):
                refs[ref['path']] = ref
    paths = set(refs)
    for path in item.get('onDemandPaths') or ():
        if isinstance(path, str):
            paths.add(path)
    for path in paths:
        if path not in refs and path not in files:
            raise _unavailable()
    return refs, paths


def _present_inline(item: dict, name: str, path: str | None, language: str | None) -> dict:
    files = _inline_files(item)
    if 'SKILL.md' not in files:
        raise _unavailable()
    contract = _contract_from_files(item, files)
    declared, untrusted, trusted, trust = _script_state(item, contract, files)
    refs, on_demand = _on_demand_paths(item, files)
    metadata = _metadata(item, language, contract)
    trust_row = {'scriptTrust': trust} if declared else {}
    if path is not None:
        if path in untrusted:
            raise _untrusted()
        if not _presentable(path):
            raise _unavailable()
        if path in on_demand and path not in files:
            snapshot_dir = item.get('_snapshotDirectory')
            if not isinstance(snapshot_dir, str) or not snapshot_dir:
                raise _unavailable()
            data = read_on_demand_resource(Path(snapshot_dir), item, path)
        elif path in files:
            data = files[path]
        else:
            raise _unavailable()
        if len(data) > _MAX_FILE:
            raise _too_large()
        return {'name': name, 'path': path, 'content': _text(data),
                'digest': 'sha256:' + sha256(data).hexdigest()}
    digest = sha256()
    instructions = ''
    total = 0
    resources, scripts = [], []
    candidates: dict[str, tuple[str, int] | bytes] = {}
    for key, data in files.items():
        if key in untrusted or key in on_demand:
            continue
        candidates[key] = data
    on_demand_digests = {}
    for key in on_demand:
        if key in files:
            data = files[key]
            on_demand_digests[key] = (sha256(data).hexdigest(), len(data))
        else:
            ref = refs[key]
            digest_hex, size = ref.get('digest'), ref.get('size')
            if (not isinstance(digest_hex, str) or not isinstance(size, int)
                    or len(digest_hex) != 64 or size < 0):
                raise _unavailable()
            on_demand_digests[key] = (digest_hex, size)
    for key in sorted(set(candidates) | set(on_demand_digests)):
        if not _presentable(key):
            continue
        if key in on_demand_digests:
            digest_hex, size = on_demand_digests[key]
            if size > _MAX_FILE:
                raise _too_large()
            total += size
            if total > _MAX_PACKAGE:
                raise _too_large()
            try:
                raw_digest = bytes.fromhex(digest_hex)
            except ValueError:
                raise _unavailable() from None
            if len(raw_digest) != 32:
                raise _unavailable()
            digest.update(key.encode() + b'\0' + raw_digest)
            if key in trusted and is_script_path(key):
                scripts.append(key)
            else:
                resources.append(key)
            continue
        data = candidates[key]
        if len(data) > _MAX_FILE:
            raise _too_large()
        total += len(data)
        if total > _MAX_PACKAGE:
            raise _too_large()
        digest.update(key.encode() + b'\0' + sha256(data).digest())
        if key == 'SKILL.md':
            instructions = _text(data)
        elif key in trusted and is_script_path(key):
            scripts.append(key)
        else:
            resources.append(key)
    return {**metadata, **trust_row, 'instructions': instructions, 'resources': resources,
            'scripts': scripts, 'digest': 'sha256:' + digest.hexdigest()}


def present(catalog: list[dict], name: str | None = None, path: str | None = None,
            language: str | None = None) -> dict:
    if name is None:
        if path is not None:
            raise _unavailable()
        return {'skills': [_metadata(item, language) for item in catalog]}
    item = _select(catalog, name)
    if _inline(item):
        return _present_inline(item, name, path, language)
    root = Path(item['filePath']).parent
    files = _files(root)
    package = _package_files(root)
    file_map = {key: _normalized_contract_bytes(_read(file)) for key, file in package.items()}
    contract = _validated_file_contract(item, file_map)
    declared, untrusted, trusted, trust = _script_state(item, contract, files)
    metadata = _metadata(item, language, contract)
    trust_row = {'scriptTrust': trust} if declared else {}
    if path is not None:
        if path in untrusted:
            raise _untrusted()
        if path not in files:
            raise _unavailable()
        data = _read(files[path])
        return {'name': name, 'path': path, 'content': _text(data),
                'digest': 'sha256:' + sha256(data).hexdigest()}

    digest = sha256()
    total = 0
    resources, scripts = [], []
    instructions = ''
    for key, file in sorted(files.items()):
        if key in untrusted or key == 'skill.json':
            continue
        if not _presentable(key):
            continue
        data = _read(file)
        if len(data) > _MAX_FILE:
            raise _too_large()
        total += len(data)
        if total > _MAX_PACKAGE:
            raise _too_large()
        digest.update(key.encode() + b'\0' + sha256(data).digest())
        if key == 'SKILL.md':
            instructions = _text(data)
        elif key in trusted and is_script_path(key):
            scripts.append(key)
        else:
            resources.append(key)
    return {**metadata, **trust_row, 'instructions': instructions, 'resources': resources,
            'scripts': scripts, 'digest': 'sha256:' + digest.hexdigest()}


def _digest_value(value) -> str:
    if not isinstance(value, str):
        raise _forbidden()
    if value.startswith('sha256:'):
        value = value[7:]
    if len(value) != 64 or any(ch not in '0123456789abcdef' for ch in value):
        raise _forbidden()
    return value


def _expected_script_digest(item: dict, path: str) -> str:
    mapping = item.get('_fileDigests')
    if not isinstance(mapping, dict):
        mapping = item.get('_scriptDigests')
    value = mapping.get(path) if isinstance(mapping, dict) else None
    if value is None:
        for resource in item.get('resources') or ():
            if isinstance(resource, dict) and resource.get('path') == path:
                value = resource.get('digest')
                break
    return _digest_value(value)


def _snapshot_file(root: Path, path: str, expected_digest: str) -> bytes:
    try:
        target = root.joinpath(*path.split('/'))
        info = target.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or target.resolve() != target.absolute() or root not in target.resolve().parents):
            raise _forbidden()
        flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
        with os.fdopen(os.open(target, flags), 'rb') as stream:
            opened = os.fstat(stream.fileno())
            if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1
                    or not os.path.samestat(info, opened)):
                raise _forbidden()
            data = stream.read(_MAX_FILE + 1)
    except OSError:
        raise _forbidden() from None
    if len(data) > _MAX_FILE or sha256(data).hexdigest() != expected_digest:
        raise _forbidden()
    return data


def _safe_snapshot_tree(root_text: str, digests: dict[str, str]) -> dict[str, bytes]:
    if not isinstance(root_text, str) or not root_text or not digests:
        raise _forbidden()
    root = Path(root_text)
    try:
        if _is_link(root) or root.resolve() != root.absolute():
            raise _forbidden()
    except OSError:
        raise _forbidden() from None
    files = {}
    total = 0
    for path in sorted(digests):
        if not isinstance(path, str):
            raise _forbidden()
        try:
            clean = _resource_path(path)
        except ValueError:
            raise _forbidden() from None
        if clean != path:
            raise _forbidden()
        data = _snapshot_file(root, path, _digest_value(digests[path]))
        total += len(data)
        if total > _MAX_PACKAGE:
            raise _too_large()
        files[path] = data
    return files


def _inline_expected_digests(item: dict) -> dict[str, str]:
    files = _inline_files(item)
    contract = _contract_from_files(item, files)
    _declared, untrusted, trusted, _trust = _script_state(item, contract, files)
    _refs, on_demand = _on_demand_paths(item, files)
    digests = {path: sha256(data).hexdigest() for path, data in files.items()}
    for resource in item.get('resources') or ():
        if not isinstance(resource, dict):
            raise _forbidden()
        path = resource.get('path')
        if not isinstance(path, str) or path not in digests:
            raise _forbidden()
        declared = resource.get('digest')
        if declared is not None and _digest_value(declared) != digests[path]:
            raise _forbidden()
    materialized = {}
    for path, digest in digests.items():
        if path in on_demand or path in untrusted:
            continue
        if is_script_path(path) and path not in trusted:
            continue
        materialized[path] = digest
    return materialized


_EXEC_ROOT: Path | None = None
_EXEC_LOCK = threading.Lock()


def _protected_tree_copy(entries: dict[str, bytes], entry: str) -> Path:
    global _EXEC_ROOT
    if entry not in entries or len(entries) > 2048:
        raise _forbidden()
    total = 0
    for path, data in entries.items():
        try:
            clean = _resource_path(path)
        except ValueError:
            raise _forbidden() from None
        if clean != path or not isinstance(data, (bytes, bytearray)):
            raise _forbidden()
        if len(data) > _MAX_FILE:
            raise _too_large()
        total += len(data)
        if total > _MAX_PACKAGE:
            raise _too_large()
    with _EXEC_LOCK:
        if _EXEC_ROOT is None or not _EXEC_ROOT.is_dir():
            _EXEC_ROOT = Path(tempfile.mkdtemp(prefix='opendirector-skill-exec-'))
            os.chmod(_EXEC_ROOT, 0o700)
            atexit.register(shutil.rmtree, str(_EXEC_ROOT), ignore_errors=True)
        folder = Path(tempfile.mkdtemp(dir=_EXEC_ROOT, prefix='run-'))
        os.chmod(folder, 0o700)
    try:
        for path in sorted(entries):
            parent = folder
            parts = path.split('/')
            for part in parts[:-1]:
                parent = parent / part
                if not parent.exists():
                    parent.mkdir(mode=0o700)
                    os.chmod(parent, 0o700)
                if _is_link(parent) or not parent.is_dir():
                    raise _forbidden()
            target = parent / parts[-1]
            mode = 0o500 if is_script_path(path) else 0o400
            flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL
                     | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0))
            fd = os.open(target, flags, mode)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(bytes(entries[path]))
            os.chmod(target, mode)
    except OSError:
        shutil.rmtree(folder, ignore_errors=True)
        raise _forbidden() from None
    except ProjectError:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return folder.joinpath(*entry.split('/'))


def helper_script(catalog: list[dict], name: str, path: str) -> Path:
    item = _select(catalog, name)
    try:
        clean = _resource_path(path)
    except ValueError:
        raise _forbidden() from None
    if clean != path or not is_script_path(path):
        raise _forbidden()
    source = item.get('source')
    trust = item.get('scriptTrust', 'builtin' if source == 'builtin' else 'untrusted')
    declared = set(item.get('scripts') or ())
    if declared and path not in declared:
        raise _forbidden()
    root_text = item.get('_materializedRoot')
    if source == 'builtin':
        if declared and trust != 'builtin':
            raise _forbidden()
        if 'filePath' in item and not _inline(item):
            root = Path(item['filePath']).parent
            if (root.parent != installation.builtin_skills()
                    or root.name != name):
                raise _forbidden()
            files = _files(root)
            if path not in files:
                raise _unavailable()
            entries = {}
            total = 0
            for key, file in sorted(files.items()):
                data = _read(file)
                total += len(data)
                if total > _MAX_PACKAGE:
                    raise _too_large()
                entries[key] = data
            return _protected_tree_copy(entries, path)
        digests = _inline_expected_digests(item)
        if digests.get(path) != _expected_script_digest(item, path):
            raise _forbidden()
        return _protected_tree_copy(_safe_snapshot_tree(root_text, digests), path)
    if path not in declared:
        raise _forbidden()
    if trust != 'confirmed':
        raise _untrusted()
    if _inline(item):
        digests = _inline_expected_digests(item)
        if digests.get(path) != _expected_script_digest(item, path):
            raise _forbidden()
        return _protected_tree_copy(_safe_snapshot_tree(root_text, digests), path)
    mapping = item.get('_fileDigests')
    if not isinstance(mapping, dict) or path not in mapping:
        raise _forbidden()
    digests = {}
    for key, value in mapping.items():
        try:
            clean = _resource_path(key)
        except ValueError:
            raise _forbidden() from None
        if clean != key:
            raise _forbidden()
        digests[key] = _digest_value(value)
    return _protected_tree_copy(_safe_snapshot_tree(root_text, digests), path)
