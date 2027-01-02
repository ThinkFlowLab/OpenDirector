"""Per-turn skill copies and immutable accepted-turn skill snapshots."""
import base64
import binascii
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
from uuid import UUID

from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.local_projects import read_json, write_json

SKILL_MAX_DOCUMENT_BYTES = 64 * 1024
SKILL_MAX_SNAPSHOT_RESOURCE_BYTES = 16 * 1024 * 1024
_SNAPSHOT_MAX_BYTES = 64 * 1024 * 1024
_ENTRY_MAX_BYTES = 32 * 1024 * 1024
_SNAPSHOT_SCHEMA_VERSION = 2
_DIGEST = re.compile(r'^sha256:([0-9a-f]{64})$')
_COMPACT_FIELDS = ('name', 'description', 'source', 'layer', 'skillId', 'version', 'documentFingerprint')
_MANIFEST_FIELDS = (*_COMPACT_FIELDS, 'contentDigest')
_LAYERS = {'builtin', 'user', 'project', 'workspace'}


def _copy_path(path: Path) -> str:
    # Python's copy functions still hit MAX_PATH on machines where long-path
    # awareness is disabled. Keep public paths ordinary; use extended paths
    # only for the private snapshot's filesystem operations.
    value = str(path.absolute())
    if os.name != 'nt' or value.startswith('\\\\?\\'):
        return value
    return '\\\\?\\UNC\\' + value[2:] if value.startswith('\\\\') else '\\\\?\\' + value


def _is_link(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & 0x400)


def _exists_or_link(path: Path) -> bool:
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False


def _unavailable() -> ProjectError:
    return ProjectError('本轮消息保存的技能快照不可用，请重新发送消息并选择技能。', 409,
                        code='skill_snapshot_unavailable')


def _invalid_path() -> ProjectError:
    return ProjectError('技能名称不能包含路径。')


def _resource_path(path: str) -> str:
    if not isinstance(path, str) or not path or '\0' in path or '\\' in path or path.startswith('/'):
        raise ValueError('invalid resource path')
    if re.match(r'^[A-Za-z]:', path):
        raise ValueError('absolute resource path')
    parts = path.split('/')
    if any(part in {'', '.', '..'} or part.startswith('.') or ':' in part
           or part in {'__pycache__', 'node_modules'}
           or any(ord(ch) < 32 or ord(ch) == 127 for ch in part) for part in parts):
        raise ValueError('unsafe resource path')
    return '/'.join(parts)


def _skill_name(name) -> str:
    if (not isinstance(name, str) or not name or name in {'.', '..'} or Path(name).name != name
            or '\\' in name or '/' in name or '\0' in name):
        raise ValueError('invalid skill name')
    return name


def _fingerprint(document: bytes, resources: list[tuple[str, bytes]]) -> str:
    files = {'SKILL.md': document}
    for path, data in resources:
        files[path] = data
    digest = hashlib.sha256()
    for path in sorted(files):
        digest.update(path.encode('utf-8') + b'\0' + hashlib.sha256(files[path]).digest())
    return 'sha256:' + digest.hexdigest()


def copy_skill_tree(source: Path, destination: Path) -> None:
    """Copy a selected skill's resources without following filesystem aliases."""
    if _is_link(source):
        raise ProjectError('技能入口不能是符号链接。')
    shutil.copytree(_copy_path(source), _copy_path(destination),
        ignore=lambda parent, names: [name for name in names if _is_link(Path(parent, name))])


def _write_inline_skill(destination: Path, item: dict) -> None:
    _skill_name(item['name'])
    Path(_copy_path(destination)).mkdir(parents=True)
    document = item.get('document')
    if not isinstance(document, str):
        raise ProjectError('技能快照内容无效，请重新选择技能。', 409, code='skill_snapshot_unavailable')
    document_bytes = document.encode('utf-8')
    if len(document_bytes) > SKILL_MAX_DOCUMENT_BYTES:
        raise ProjectError('技能快照内容无效，请重新选择技能。', 409, code='skill_snapshot_unavailable')
    resources = item.get('resources')
    if not isinstance(resources, list):
        raise ProjectError('技能快照内容无效，请重新选择技能。', 409, code='skill_snapshot_unavailable')
    seen: set[str] = set()
    files: list[tuple[str, bytes]] = []
    for resource in resources:
        if not isinstance(resource, dict) or not isinstance(resource.get('data'), (bytes, bytearray)):
            raise ProjectError('技能快照内容无效，请重新选择技能。', 409, code='skill_snapshot_unavailable')
        try:
            path = _resource_path(resource.get('path'))
        except ValueError:
            raise ProjectError('技能快照内容无效，请重新选择技能。', 409, code='skill_snapshot_unavailable') from None
        if path == 'SKILL.md' or path in seen:
            raise ProjectError('技能快照内容无效，请重新选择技能。', 409, code='skill_snapshot_unavailable')
        seen.add(path)
        data = bytes(resource['data'])
        files.append((path, data))
    if item.get('documentFingerprint') and _fingerprint(document_bytes, files) != item['documentFingerprint']:
        raise ProjectError('技能快照内容无效，请重新选择技能。', 409, code='skill_snapshot_unavailable')
    target = Path(_copy_path(destination / 'SKILL.md'))
    target.write_bytes(document_bytes)
    for path, data in files:
        target_path = destination.joinpath(*path.split('/'))
        parent = target_path.parent
        Path(_copy_path(parent)).mkdir(parents=True, exist_ok=True)
        if _is_link(parent) or parent.resolve() != parent.absolute():
            raise ProjectError('技能快照目录不能是符号链接。')
        Path(_copy_path(target_path)).write_bytes(data)


def prepare_skills(directory: Path, catalog: list[dict]) -> list[Path]:
    root = directory / '.agents/skills'
    if any(_exists_or_link(path) and _is_link(path) for path in (root.parent, root)):
        raise ProjectError('技能快照目录不能是符号链接。')
    if root.is_dir():
        shutil.rmtree(_copy_path(root))
    Path(_copy_path(root)).mkdir(parents=True)
    for item in catalog:
        try:
            name = _skill_name(item.get('name'))
        except ValueError:
            raise _invalid_path() from None
        destination = root / name
        content = None
        if 'document' in item and 'resources' in item:
            content = item
        elif isinstance(item.get('_snapshotDirectory'), str) and item.get('contentDigest'):
            content = materialize_skill_entry(item)
        if content is not None:
            try:
                _write_inline_skill(destination, content)
            except ValueError:
                raise _invalid_path() from None
            continue
        entry = Path(item['filePath'])
        try:
            if _is_link(entry) or _is_link(entry.parent):
                raise ProjectError('技能入口不能是符号链接。')
        except OSError:
            raise ProjectError('技能入口不可用。') from None
        copy_skill_tree(entry.parent, destination)
    return [path for path in root.iterdir() if path.is_dir()]


def compact_skill(entry: dict) -> dict:
    return {key: entry[key] for key in _COMPACT_FIELDS}


def _canonical_digest(payload: dict) -> str:
    digest = hashlib.sha256()
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    for chunk in encoder.iterencode(payload):
        digest.update(chunk.encode('utf-8'))
    return 'sha256:' + digest.hexdigest()


def _entry_metadata(entry: dict) -> dict:
    if not isinstance(entry, dict):
        raise ValueError('entry')
    name = _skill_name(entry.get('name'))
    description = entry.get('description')
    source, layer = entry.get('source'), entry.get('layer')
    if (not isinstance(description, str) or not description or source not in _LAYERS or layer not in _LAYERS
            or source != layer):
        raise ValueError('metadata')
    skill_id = entry.get('skillId')
    UUID(str(skill_id))
    version = entry.get('version')
    if type(version) is not int or version < 1:
        raise ValueError('version')
    fingerprint = entry.get('documentFingerprint')
    if not isinstance(fingerprint, str) or _DIGEST.fullmatch(fingerprint) is None:
        raise ValueError('fingerprint')
    return {
        'name': name, 'description': description, 'source': source, 'layer': layer,
        'skillId': str(skill_id), 'version': version, 'documentFingerprint': fingerprint,
    }


def _entry_content(entry: dict) -> dict:
    document = entry.get('document')
    if not isinstance(document, str) or len(document.encode('utf-8')) > SKILL_MAX_DOCUMENT_BYTES:
        raise ValueError('document')
    document_bytes = document.encode('utf-8')
    resources = entry.get('resources')
    if not isinstance(resources, list):
        raise ValueError('resources')
    serialized_resources = []
    files: list[tuple[str, bytes]] = []
    seen: set[str] = set()
    total = 0
    for resource in resources:
        if not isinstance(resource, dict) or not isinstance(resource.get('data'), (bytes, bytearray)):
            raise ValueError('resource')
        path = _resource_path(resource.get('path'))
        if path == 'SKILL.md' or path in seen:
            raise ValueError('duplicate resource')
        seen.add(path)
        data = bytes(resource['data'])
        total += len(data)
        if total > SKILL_MAX_SNAPSHOT_RESOURCE_BYTES:
            raise ValueError('resource size')
        digest = hashlib.sha256(data).hexdigest()
        if resource.get('digest') != digest or resource.get('size') != len(data):
            raise ValueError('resource digest')
        files.append((path, data))
        serialized_resources.append({
            'path': path, 'digest': digest, 'size': len(data),
            'data': base64.b64encode(data).decode('ascii'),
        })
    fingerprint = entry.get('documentFingerprint')
    if fingerprint != _fingerprint(document_bytes, files):
        raise ValueError('fingerprint')
    return {'document': document, 'resources': serialized_resources}


def _comparable_compact(value) -> dict:
    if not isinstance(value, dict) or set(value) != set(_COMPACT_FIELDS):
        raise ValueError('compact ref')
    UUID(str(value['skillId']))
    _skill_name(value['name'])
    if (not isinstance(value['description'], str) or not value['description']
            or value['source'] not in _LAYERS or value['layer'] not in _LAYERS
            or value['source'] != value['layer']
            or type(value['version']) is not int or value['version'] < 1
            or not isinstance(value['documentFingerprint'], str)
            or _DIGEST.fullmatch(value['documentFingerprint']) is None):
        raise ValueError('compact metadata')
    return {key: value[key] for key in _COMPACT_FIELDS}


def _manifest_skill(value) -> dict:
    if not isinstance(value, dict) or set(value) != set(_MANIFEST_FIELDS):
        raise ValueError('manifest entry')
    compact = _comparable_compact({key: value[key] for key in _COMPACT_FIELDS})
    content_digest = value['contentDigest']
    if not isinstance(content_digest, str) or _DIGEST.fullmatch(content_digest) is None:
        raise ValueError('content digest')
    return {**compact, 'contentDigest': content_digest}


def _placeholder_digest() -> str:
    return 'sha256:' + '0' * 64


def _manifest_payload(skills: list[dict]) -> dict:
    return {'schemaVersion': _SNAPSHOT_SCHEMA_VERSION,
            'skills': sorted(skills, key=lambda item: item['name'])}


def _stored_manifest(payload: dict, digest: str) -> dict:
    return {**payload, 'digest': digest}


def _stored_manifest_size(stored: dict) -> int:
    return len(json.dumps(stored, ensure_ascii=False, indent=2).encode('utf-8'))


def _manifest_entry_size(metadata: dict) -> int:
    preview = {**metadata, 'contentDigest': _placeholder_digest()}
    encoded = json.dumps(preview, ensure_ascii=False, indent=2)
    return len(('    ' + encoded.replace('\n', '\n    ')).encode('utf-8'))


def _empty_manifest_size() -> int:
    return _stored_manifest_size(_stored_manifest(_manifest_payload([]), _placeholder_digest()))


def _snapshot_directory(directory: Path) -> Path:
    base = Path(directory)
    for path in (base, base / 'agent-runs', base / 'agent-runs' / 'skill-snapshots'):
        if _exists_or_link(path) and (_is_link(path) or not path.is_dir()):
            raise ProjectError('技能快照目录不能是符号链接。', 409, code='storage_unavailable')
    target = base / 'agent-runs' / 'skill-snapshots'
    target.mkdir(parents=True, exist_ok=True)
    if _is_link(target) or target.resolve() != target.absolute():
        raise ProjectError('技能快照目录不能是符号链接。', 409, code='storage_unavailable')
    return target


def _blob_directory(directory: Path) -> Path:
    snapshot = _snapshot_directory(directory)
    target = snapshot / 'blobs'
    if _exists_or_link(target) and (_is_link(target) or not target.is_dir()):
        raise ProjectError('技能快照目录不能是符号链接。', 409, code='storage_unavailable')
    target.mkdir(exist_ok=True)
    if _is_link(target) or target.resolve() != target.absolute():
        raise ProjectError('技能快照目录不能是符号链接。', 409, code='storage_unavailable')
    return target


def _snapshot_path(directory: Path, digest: str) -> Path:
    match = _DIGEST.fullmatch(digest) if isinstance(digest, str) else None
    if match is None:
        raise _unavailable()
    return Path(directory) / 'agent-runs' / 'skill-snapshots' / f'{match.group(1)}.json'


def _blob_path(directory: Path, digest: str) -> Path:
    match = _DIGEST.fullmatch(digest) if isinstance(digest, str) else None
    if match is None:
        raise _unavailable()
    return Path(directory) / 'agent-runs' / 'skill-snapshots' / 'blobs' / f'{match.group(1)}.json'


def _blob_ready(path: Path) -> bool:
    try:
        info = path.lstat()
        return stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode) and info.st_nlink == 1
    except OSError:
        return False


def write_skill_snapshot(directory: Path, entries, *,
                         required_names: set[str] | None = None) -> dict:
    """Persist full normalized content for selected skills and return its compact ref."""
    required = None if required_names is None else set(required_names)
    manifest_skills: list[dict] = []
    manifest_size = _empty_manifest_size()
    seen: set[str] = set()
    blob_root = None
    for entry in entries:
        name = entry.get('name') if isinstance(entry, dict) else None
        try:
            metadata = _entry_metadata(entry)
        except (ValueError, KeyError, TypeError, UnicodeError):
            if required is not None and (not isinstance(name, str) or name not in required):
                continue
            raise ProjectError('技能快照内容无效，请重新选择技能。', 409,
                               code='skill_snapshot_unavailable') from None
        key = metadata['name'].casefold()
        if key in seen:
            raise ProjectError('技能快照内容无效，请重新选择技能。', 409,
                               code='skill_snapshot_unavailable')
        projected_size = manifest_size + _manifest_entry_size(metadata) + (
            2 if manifest_skills else 4)
        if projected_size > _SNAPSHOT_MAX_BYTES:
            raise ProjectError('技能目录超过快照大小上限，请移除过大的技能后重试。', 413,
                               code='skill_too_large')
        try:
            content = _entry_content(entry)
        except (ValueError, KeyError, TypeError, UnicodeError):
            if required is not None and metadata['name'] not in required:
                continue
            raise ProjectError('技能快照内容无效，请重新选择技能。', 409,
                               code='skill_snapshot_unavailable') from None
        content_digest = _canonical_digest(content)
        blob_path = _blob_path(directory, content_digest)
        existed = _exists_or_link(blob_path)
        if blob_root is None:
            try:
                blob_root = _blob_directory(directory)
            except ProjectError:
                raise
            except OSError:
                raise ProjectError('技能快照存储不可用。', 503,
                                   code='skill_snapshot_unavailable') from None
        reusable = existed and _blob_ready(blob_path)
        if reusable:
            try:
                _load_blob(directory, content_digest)
            except ProjectError:
                reusable = False
        if not reusable:
            try:
                write_json(blob_path, content)
            except ProjectError:
                raise
            except OSError:
                raise ProjectError('技能快照存储不可用。', 503,
                                   code='skill_snapshot_unavailable') from None
        seen.add(key)
        manifest_skills.append({**metadata, 'contentDigest': content_digest})
        manifest_size = projected_size
    if required is not None and required - {item['name'] for item in manifest_skills}:
        raise ProjectError('技能快照内容无效，请重新选择技能。', 409,
                           code='skill_snapshot_unavailable')
    payload = _manifest_payload(manifest_skills)
    digest = _canonical_digest(payload)
    stored = _stored_manifest(payload, digest)
    if _stored_manifest_size(stored) > _SNAPSHOT_MAX_BYTES:
        raise ProjectError('技能目录超过快照大小上限，请移除过大的技能后重试。', 413,
                           code='skill_too_large')
    target = _snapshot_path(directory, digest)
    try:
        _snapshot_directory(directory)
    except OSError:
        raise ProjectError('技能快照目录不可用。', 503, code='skill_snapshot_unavailable') from None
    try:
        write_json(target, stored)
    except ProjectError:
        raise
    except OSError:
        raise ProjectError('技能快照存储不可用。', 503,
                           code='skill_snapshot_unavailable') from None
    return {'digest': digest, 'skills': [{key: item[key] for key in _COMPACT_FIELDS}
                                         for item in payload['skills']]}


def _load_json_bounded(path: Path, limit: int, ancestors: tuple[Path, ...]) -> dict:
    try:
        info = path.lstat()
        if (stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_size > limit):
            raise _unavailable()
    except OSError:
        raise _unavailable() from None
    for folder in ancestors:
        try:
            if _is_link(folder) or not folder.is_dir():
                raise _unavailable()
        except OSError:
            raise _unavailable() from None
    try:
        return read_json(path)
    except (ProjectError, OSError, ValueError, TypeError, UnicodeDecodeError):
        raise _unavailable() from None


def _load_payload(path: Path) -> dict:
    parent = path.parent
    data = _load_json_bounded(path, _SNAPSHOT_MAX_BYTES, (parent.parent, parent))
    if (not isinstance(data, dict)
            or set(data) != {'schemaVersion', 'skills', 'digest'}
            or data.get('schemaVersion') != _SNAPSHOT_SCHEMA_VERSION
            or not isinstance(data.get('skills'), list)):
        raise _unavailable()
    digest = data.get('digest')
    if not isinstance(digest, str) or _DIGEST.fullmatch(digest) is None:
        raise _unavailable()
    payload = {'schemaVersion': _SNAPSHOT_SCHEMA_VERSION, 'skills': data['skills']}
    if _canonical_digest(payload) != digest:
        raise _unavailable()
    return data


def _load_blob(directory: Path, digest: str) -> dict:
    path = _blob_path(directory, digest)
    parent = path.parent
    data = _load_json_bounded(path, _ENTRY_MAX_BYTES,
                              (parent.parent.parent, parent.parent, parent))
    if not isinstance(data, dict) or set(data) != {'document', 'resources'}:
        raise _unavailable()
    if _canonical_digest(data) != digest:
        raise _unavailable()
    return data


def _deserialize_entry(raw: dict) -> dict:
    if not isinstance(raw, dict) or set(raw) != {
            *_COMPACT_FIELDS, 'document', 'resources'}:
        raise ValueError('entry fields')
    name = _skill_name(raw.get('name'))
    description = raw.get('description')
    source, layer = raw.get('source'), raw.get('layer')
    if (not isinstance(description, str) or not description or source not in _LAYERS or layer not in _LAYERS
            or source != layer):
        raise ValueError('metadata')
    UUID(str(raw.get('skillId')))
    version = raw.get('version')
    if type(version) is not int or version < 1:
        raise ValueError('version')
    document = raw.get('document')
    if not isinstance(document, str) or len(document.encode('utf-8')) > SKILL_MAX_DOCUMENT_BYTES:
        raise ValueError('document')
    document_bytes = document.encode('utf-8')
    resources = raw.get('resources')
    if not isinstance(resources, list):
        raise ValueError('resources')
    seen: set[str] = set()
    files: list[tuple[str, bytes]] = []
    loaded_resources = []
    total = 0
    for resource in resources:
        if not isinstance(resource, dict) or set(resource) != {'path', 'digest', 'size', 'data'}:
            raise ValueError('resource fields')
        path = _resource_path(resource.get('path'))
        if path == 'SKILL.md' or path in seen:
            raise ValueError('duplicate resource')
        seen.add(path)
        if resource.get('data') is None or not isinstance(resource.get('data'), str):
            raise ValueError('resource data')
        try:
            data = base64.b64decode(resource['data'], validate=True)
        except (binascii.Error, ValueError):
            raise ValueError('resource base64') from None
        total += len(data)
        if total > SKILL_MAX_SNAPSHOT_RESOURCE_BYTES:
            raise ValueError('resource size')
        digest = hashlib.sha256(data).hexdigest()
        if resource.get('digest') != digest or resource.get('size') != len(data):
            raise ValueError('resource digest')
        files.append((path, data))
        loaded_resources.append({'path': path, 'digest': digest, 'size': len(data), 'data': data})
    fingerprint = raw.get('documentFingerprint')
    if fingerprint != _fingerprint(document_bytes, files):
        raise ValueError('fingerprint')
    return {
        'name': name, 'description': description, 'source': source, 'layer': layer,
        'skillId': str(raw['skillId']), 'version': version, 'documentFingerprint': fingerprint,
        'document': document, 'resources': loaded_resources,
    }


def materialize_skill_entry(entry: dict) -> dict:
    if not isinstance(entry, dict):
        raise _unavailable()
    if 'document' in entry and 'resources' in entry:
        return entry
    try:
        metadata = _entry_metadata(entry)
        content_digest = entry.get('contentDigest')
        if not isinstance(content_digest, str) or _DIGEST.fullmatch(content_digest) is None:
            raise ValueError('content digest')
        directory = entry.get('_snapshotDirectory')
        if not isinstance(directory, str) or not directory:
            raise ValueError('snapshot directory')
        blob = _load_blob(Path(directory), content_digest)
        return _deserialize_entry({**metadata, **blob})
    except ProjectError:
        raise
    except (ValueError, KeyError, TypeError, UnicodeError, OSError):
        raise _unavailable() from None


def load_skill_snapshot(directory: Path, ref: dict, *, materialize: bool = True) -> list[dict]:
    """Read one accepted turn's exact skill snapshot without touching current sources."""
    if not isinstance(ref, dict) or not isinstance(ref.get('digest'), str) or not isinstance(ref.get('skills'), list):
        raise _unavailable()
    path = _snapshot_path(directory, ref['digest'])
    data = _load_payload(path)
    if data.get('digest') != ref['digest']:
        raise _unavailable()
    try:
        manifest = [_manifest_skill(raw) for raw in data['skills']]
        names = [item['name'] for item in manifest]
        if names != sorted(names) or len({name.casefold() for name in names}) != len(names):
            raise ValueError('manifest order')
        entries = []
        for item in manifest:
            if materialize:
                blob = _load_blob(directory, item['contentDigest'])
                raw = {**{key: item[key] for key in _COMPACT_FIELDS}, **blob}
                entries.append(_deserialize_entry(raw))
            else:
                entries.append({**{key: item[key] for key in _COMPACT_FIELDS},
                                'contentDigest': item['contentDigest'],
                                '_snapshotDirectory': str(directory)})
        actual = [{key: entry[key] for key in _COMPACT_FIELDS} for entry in entries]
        expected = [_comparable_compact(item) for item in ref['skills']]
    except (ValueError, KeyError, TypeError, UnicodeError):
        raise _unavailable() from None
    if actual != expected:
        raise _unavailable()
    return entries
