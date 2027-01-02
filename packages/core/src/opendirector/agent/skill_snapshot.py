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
import tempfile
from uuid import UUID

from opendirector.domain.creation.skill_contract import (
    SkillContractInvalidError,
    SkillContractTooLargeError,
    approval_digest,
    contract_fingerprint,
    contract_on_demand_paths,
    contract_scripts,
    is_script_path,
    parse_contract_files,
    parse_contract_schema,
)
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.local_projects import read_json, write_json

SKILL_MAX_DOCUMENT_BYTES = 64 * 1024
SKILL_MAX_SNAPSHOT_RESOURCE_BYTES = 16 * 1024 * 1024
_SNAPSHOT_MAX_BYTES = 64 * 1024 * 1024
_ENTRY_MAX_BYTES = 32 * 1024 * 1024
_SNAPSHOT_SCHEMA_VERSION = 3
_DIGEST = re.compile(r'^sha256:([0-9a-f]{64})$')
_HEX = re.compile(r'^[0-9a-f]{64}$')
_V2_COMPACT_FIELDS = ('name', 'description', 'source', 'layer', 'skillId', 'version', 'documentFingerprint')
_V3_COMPACT_FIELDS = (*_V2_COMPACT_FIELDS, 'contractDigest', 'scriptTrust', 'scriptApproval', 'scriptProjectId', 'scripts')
_COMPACT_FIELDS = _V3_COMPACT_FIELDS
_V2_MANIFEST_FIELDS = (*_V2_COMPACT_FIELDS, 'contentDigest')
_V3_MANIFEST_FIELDS = (*_V3_COMPACT_FIELDS, 'contentDigest', 'onDemandResources')
_LAYERS = {'builtin', 'user', 'project', 'workspace'}
_SCRIPT_TRUST = {'builtin', 'confirmed', 'untrusted'}
_ON_DEMAND_FIELDS = {'path', 'digest', 'size', 'blobDigest'}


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


def _fingerprint_with_digests(document: bytes, resources: list[tuple[str, bytes]],
                              extra: list[tuple[str, str]]) -> str:
    entries = {'SKILL.md': hashlib.sha256(document).digest()}
    for path, data in resources:
        entries[path] = hashlib.sha256(data).digest()
    for path, digest in extra:
        entries[path] = bytes.fromhex(digest)
    digest = hashlib.sha256()
    for path in sorted(entries):
        digest.update(path.encode('utf-8') + b'\0' + entries[path])
    return 'sha256:' + digest.hexdigest()


def copy_skill_tree(source: Path, destination: Path) -> None:
    """Copy a selected skill's resources without following filesystem aliases."""
    if _is_link(source):
        raise ProjectError('技能入口不能是符号链接。')
    shutil.copytree(_copy_path(source), _copy_path(destination),
        ignore=lambda parent, names: [name for name in names if _is_link(Path(parent, name))])


def _set_mode(path: Path, executable: bool) -> None:
    try:
        os.chmod(_copy_path(path), 0o500 if executable else 0o400)
    except OSError:
        pass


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
    scripts = set(item.get('scripts') or ())
    script_trust = item.get('scriptTrust', 'builtin' if item.get('source') == 'builtin' else 'untrusted')
    on_demand = set()
    for raw_path in item.get('onDemandPaths') or ():
        try:
            path = _resource_path(raw_path)
        except ValueError:
            raise ProjectError('技能快照内容无效，请重新选择技能。', 409,
                               code='skill_snapshot_unavailable') from None
        if path in {'SKILL.md', 'skill.json'}:
            raise ProjectError('技能快照内容无效，请重新选择技能。', 409, code='skill_snapshot_unavailable')
        on_demand.add(path)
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
    extra: list[tuple[str, str]] = []
    for ref in item.get('onDemandResources') or ():
        if not isinstance(ref, dict) or not isinstance(ref.get('path'), str):
            raise ProjectError('技能快照内容无效，请重新选择技能。', 409, code='skill_snapshot_unavailable')
        path = _resource_path(ref['path'])
        on_demand.add(path)
        if path not in seen:
            digest = ref.get('digest')
            if not isinstance(digest, str) or not _HEX.fullmatch(digest):
                raise ProjectError('技能快照内容无效，请重新选择技能。', 409, code='skill_snapshot_unavailable')
            extra.append((path, digest))
    known = set(seen) | {path for path, _ in extra}
    if any(path not in known for path in on_demand):
        raise ProjectError('技能快照内容无效，请重新选择技能。', 409, code='skill_snapshot_unavailable')
    if item.get('documentFingerprint') and _fingerprint_with_digests(
            document_bytes, files, extra) != item['documentFingerprint']:
        raise ProjectError('技能快照内容无效，请重新选择技能。', 409, code='skill_snapshot_unavailable')
    target = Path(_copy_path(destination / 'SKILL.md'))
    target.write_bytes(document_bytes)
    _set_mode(target, False)
    script_files = {path for path, _ in files if is_script_path(path)}
    declared = {path for path in scripts if is_script_path(path)}
    if item.get('source') == 'builtin':
        trusted = declared | (script_files if item.get('contractDigest') is None else set())
    elif script_trust == 'confirmed':
        trusted = declared
    else:
        trusted = set()
    for path, data in files:
        if path in on_demand or (is_script_path(path) and path not in trusted):
            continue
        target_path = destination.joinpath(*path.split('/'))
        parent = target_path.parent
        Path(_copy_path(parent)).mkdir(parents=True, exist_ok=True)
        if _is_link(parent) or parent.resolve() != parent.absolute():
            raise ProjectError('技能快照目录不能是符号链接。')
        Path(_copy_path(target_path)).write_bytes(data)
        _set_mode(target_path, path in trusted)


def prepare_skills(directory: Path, catalog: list[dict]) -> list[Path]:
    root = directory / '.agents/skills'
    if any(_exists_or_link(path) and _is_link(path) for path in (root.parent, root)):
        raise ProjectError('技能快照目录不能是符号链接。')
    if root.is_dir():
        shutil.rmtree(_copy_path(root))
    Path(_copy_path(root)).mkdir(parents=True)
    for item in catalog:
        name = _skill_name(item.get('name'))
        destination = root / name
        if 'document' in item and 'resources' in item:
            try:
                _write_inline_skill(destination, item)
            except ValueError:
                raise _invalid_path() from None
            item['_materializedRoot'] = str(destination)
            continue
        entry = Path(item['filePath'])
        try:
            if _is_link(entry) or _is_link(entry.parent):
                raise ProjectError('技能入口不能是符号链接。')
        except OSError:
            raise ProjectError('技能入口不可用。') from None
        copy_skill_tree(entry.parent, destination)
        item['_materializedRoot'] = str(destination)
    return [path for path in root.iterdir() if path.is_dir()]


def compact_skill(entry: dict) -> dict:
    return {key: entry[key] for key in _COMPACT_FIELDS}


def _canonical_digest(payload: dict) -> str:
    digest = hashlib.sha256()
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    for chunk in encoder.iterencode(payload):
        digest.update(chunk.encode('utf-8'))
    return 'sha256:' + digest.hexdigest()


def _validate_scripts(value) -> list[str]:
    if not isinstance(value, list):
        raise ValueError('scripts')
    scripts = []
    seen = set()
    for item in value:
        path = _resource_path(item)
        if path in seen or path == 'SKILL.md':
            raise ValueError('duplicate script')
        seen.add(path)
        scripts.append(path)
    return sorted(scripts)


def _approval_scope(source: str, layer: str, value):
    if value is not None:
        if (not isinstance(value, str) or not value or len(value) > 200
                or value != value.strip() or '\0' in value):
            raise ValueError('script project scope')
        if source == 'user' or layer == 'workspace':
            raise ValueError('script project scope')
    elif layer == 'project':
        raise ValueError('script project scope')
    return value


def _approval_digest(source: str, layer: str, skill_id, project_scope,
                     version: int, fingerprint: str, scripts: list[str]) -> str:
    key = (f'user:{skill_id}' if source == 'user'
           else f'readonly:{layer}:{project_scope or ""}:{skill_id}')
    return approval_digest(
        key=key, skill_id=str(skill_id), layer=layer, project_id=project_scope,
        version=version, fingerprint=fingerprint, scripts=scripts,
    )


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
    contract_digest = entry.get('contractDigest')
    if contract_digest is not None and (not isinstance(contract_digest, str)
                                        or _DIGEST.fullmatch(contract_digest) is None):
        raise ValueError('contract digest')
    script_trust = entry.get('scriptTrust', 'builtin' if source == 'builtin' else 'untrusted')
    if script_trust not in _SCRIPT_TRUST or (script_trust == 'builtin' and source != 'builtin'):
        raise ValueError('script trust')
    scripts = _validate_scripts(entry.get('scripts', []))
    if scripts and contract_digest is None:
        raise ValueError('scripts without contract')
    script_approval = entry.get('scriptApproval')
    if script_approval is not None:
        if (not isinstance(script_approval, str) or _HEX.fullmatch(script_approval) is None
                or script_trust != 'confirmed'):
            raise ValueError('script approval')
    project_scope = entry.get('scriptProjectId')
    if script_trust == 'confirmed':
        if not scripts or script_approval is None:
            raise ValueError('confirmed scripts')
        project_scope = _approval_scope(source, layer, project_scope)
        expected = _approval_digest(source, layer, skill_id, project_scope, version,
                                    fingerprint, scripts)
        if script_approval != expected:
            raise ValueError('script approval')
    elif project_scope is not None:
        raise ValueError('script project scope')
    return {
        'name': name, 'description': description, 'source': source, 'layer': layer,
        'skillId': str(skill_id), 'version': version, 'documentFingerprint': fingerprint,
        'contractDigest': contract_digest, 'scriptTrust': script_trust,
        'scriptApproval': script_approval, 'scriptProjectId': project_scope, 'scripts': scripts,
    }


def _entry_content(entry: dict, metadata: dict) -> tuple[dict, list[dict]]:
    document = entry.get('document')
    if not isinstance(document, str) or len(document.encode('utf-8')) > SKILL_MAX_DOCUMENT_BYTES:
        raise ValueError('document')
    document_bytes = document.encode('utf-8')
    resources = entry.get('resources')
    if not isinstance(resources, list):
        raise ValueError('resources')
    serialized_resources = []
    serialized_on_demand = []
    files: list[tuple[str, bytes]] = []
    file_map = {'SKILL.md': document_bytes}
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
        file_map[path] = data
    raw_on_demand = entry.get('onDemandPaths', [])
    if not isinstance(raw_on_demand, (list, tuple)):
        raise ValueError('on-demand paths')
    on_demand = sorted(set(_resource_path(item) for item in raw_on_demand))
    if len(on_demand) != len(list(raw_on_demand)):
        raise ValueError('duplicate on-demand path')
    if any(path not in seen or path in {'SKILL.md', 'skill.json'} for path in on_demand):
        raise ValueError('unknown on-demand path')
    if any(is_script_path(path) for path in on_demand):
        raise ValueError('on-demand script')
    if metadata['contractDigest'] is None and on_demand:
        raise ValueError('on-demand without contract')
    if metadata['contractDigest'] is not None:
        sidecar = file_map.get('skill.json')
        if sidecar is None:
            raise ValueError('missing skill.json')
        try:
            contract, contract_digest = parse_contract_files(
                sidecar, metadata['name'], file_map,
            )
        except (SkillContractInvalidError, SkillContractTooLargeError):
            raise ValueError('invalid contract') from None
        if contract_digest != metadata['contractDigest']:
            raise ValueError('contract digest')
        if list(contract_scripts(contract)) != metadata['scripts']:
            raise ValueError('contract scripts')
        if list(contract_on_demand_paths(contract)) != on_demand:
            raise ValueError('contract on-demand paths')
    script_set = set(metadata['scripts'])
    if any(path not in seen for path in script_set):
        raise ValueError('missing script')
    on_demand_set = set(on_demand)
    if script_set & on_demand_set:
        raise ValueError('on-demand script')
    fingerprint = entry.get('documentFingerprint')
    if fingerprint != _fingerprint(document_bytes, files):
        raise ValueError('fingerprint')
    for path, data in files:
        digest = hashlib.sha256(data).hexdigest()
        if path in on_demand_set:
            serialized_on_demand.append({
                'path': path, 'digest': digest, 'size': len(data), 'data': data,
            })
        else:
            serialized_resources.append({
                'path': path, 'digest': digest, 'size': len(data),
                'data': base64.b64encode(data).decode('ascii'),
            })
    return {'document': document, 'resources': serialized_resources}, serialized_on_demand


def _comparable_compact_v2(value) -> dict:
    if not isinstance(value, dict) or set(value) != set(_V2_COMPACT_FIELDS):
        raise ValueError('compact ref')
    UUID(str(value['skillId']))
    if (not isinstance(value['name'], str) or not isinstance(value['description'], str)
            or value['source'] not in _LAYERS or value['layer'] not in _LAYERS
            or value['source'] != value['layer']
            or type(value['version']) is not int or value['version'] < 1
            or not isinstance(value['documentFingerprint'], str)
            or _DIGEST.fullmatch(value['documentFingerprint']) is None):
        raise ValueError('compact metadata')
    return {key: value[key] for key in _V2_COMPACT_FIELDS}


def _comparable_compact(value) -> dict:
    if not isinstance(value, dict) or set(value) != set(_V3_COMPACT_FIELDS):
        raise ValueError('compact ref')
    base = _comparable_compact_v2({key: value[key] for key in _V2_COMPACT_FIELDS})
    contract_digest = value['contractDigest']
    if contract_digest is not None and (not isinstance(contract_digest, str)
                                        or _DIGEST.fullmatch(contract_digest) is None):
        raise ValueError('compact contract digest')
    script_trust = value['scriptTrust']
    if script_trust not in _SCRIPT_TRUST or (script_trust == 'builtin' and base['source'] != 'builtin'):
        raise ValueError('compact script trust')
    scripts = _validate_scripts(value['scripts'])
    if scripts and contract_digest is None:
        raise ValueError('compact scripts')
    approval = value['scriptApproval']
    if approval is not None and (not isinstance(approval, str) or _HEX.fullmatch(approval) is None
                                 or script_trust != 'confirmed'):
        raise ValueError('compact approval')
    project_scope = value['scriptProjectId']
    if script_trust == 'confirmed':
        if not scripts or approval is None:
            raise ValueError('compact confirmed scripts')
        project_scope = _approval_scope(base['source'], base['layer'], project_scope)
        expected = _approval_digest(
            base['source'], base['layer'], base['skillId'], project_scope,
            base['version'], base['documentFingerprint'], scripts,
        )
        if approval != expected:
            raise ValueError('compact approval')
    elif project_scope is not None:
        raise ValueError('compact project scope')
    return {
        **base, 'contractDigest': contract_digest, 'scriptTrust': script_trust,
        'scriptApproval': approval, 'scriptProjectId': project_scope, 'scripts': scripts,
    }


def _on_demand_ref(value) -> dict:
    if not isinstance(value, dict) or set(value) != _ON_DEMAND_FIELDS:
        raise ValueError('on-demand ref')
    path = _resource_path(value['path'])
    if path in {'SKILL.md', 'skill.json'}:
        raise ValueError('on-demand identity')
    digest = value['digest']
    size = value['size']
    blob_digest = value['blobDigest']
    if (not isinstance(digest, str) or _HEX.fullmatch(digest) is None
            or type(size) is not int or size < 0 or size > SKILL_MAX_SNAPSHOT_RESOURCE_BYTES
            or not isinstance(blob_digest, str) or _DIGEST.fullmatch(blob_digest) is None):
        raise ValueError('on-demand fields')
    return {'path': path, 'digest': digest, 'size': size, 'blobDigest': blob_digest}


def _manifest_skill_v2(value) -> dict:
    if not isinstance(value, dict) or set(value) != set(_V2_MANIFEST_FIELDS):
        raise ValueError('manifest entry')
    compact = _comparable_compact_v2({key: value[key] for key in _V2_COMPACT_FIELDS})
    content_digest = value['contentDigest']
    if not isinstance(content_digest, str) or _DIGEST.fullmatch(content_digest) is None:
        raise ValueError('content digest')
    return {**compact, 'contentDigest': content_digest}


def _manifest_skill(value) -> dict:
    if not isinstance(value, dict) or set(value) != set(_V3_MANIFEST_FIELDS):
        raise ValueError('manifest entry')
    compact = _comparable_compact({key: value[key] for key in _V3_COMPACT_FIELDS})
    content_digest = value['contentDigest']
    if not isinstance(content_digest, str) or _DIGEST.fullmatch(content_digest) is None:
        raise ValueError('content digest')
    refs_raw = value['onDemandResources']
    if not isinstance(refs_raw, list):
        raise ValueError('on-demand refs')
    refs = [_on_demand_ref(item) for item in refs_raw]
    paths = [item['path'] for item in refs]
    if paths != sorted(paths) or len(set(paths)) != len(paths):
        raise ValueError('on-demand order')
    if len(refs) > 512:
        raise ValueError('resource count')
    if sum(item['size'] for item in refs) > SKILL_MAX_SNAPSHOT_RESOURCE_BYTES:
        raise ValueError('resource size')
    if refs and compact['contractDigest'] is None:
        raise ValueError('on-demand without contract')
    return {**compact, 'contentDigest': content_digest, 'onDemandResources': refs}


def _placeholder_digest() -> str:
    return 'sha256:' + '0' * 64


def _manifest_payload(skills: list[dict]) -> dict:
    return {'schemaVersion': _SNAPSHOT_SCHEMA_VERSION,
            'skills': sorted(skills, key=lambda item: item['name'])}


def _stored_manifest(payload: dict, digest: str) -> dict:
    return {**payload, 'digest': digest}


def _stored_manifest_size(stored: dict) -> int:
    return len(json.dumps(stored, ensure_ascii=False, indent=2).encode('utf-8'))


def _manifest_entry_size(metadata: dict, on_demand_paths=()) -> int:
    refs = [
        {'path': path, 'digest': '0' * 64, 'size': SKILL_MAX_SNAPSHOT_RESOURCE_BYTES,
         'blobDigest': _placeholder_digest()}
        for path in on_demand_paths
    ]
    preview = {**metadata, 'contentDigest': _placeholder_digest(), 'onDemandResources': refs}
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


def _on_demand_payload(item: dict) -> dict:
    return {
        'path': item['path'], 'digest': item['digest'], 'size': item['size'],
        'data': base64.b64encode(item['data']).decode('ascii'),
    }


def _load_on_demand_blob(directory: Path, ref: dict) -> dict:
    path = _blob_path(directory, ref['blobDigest'])
    parent = path.parent
    data = _load_json_bounded(path, _ENTRY_MAX_BYTES,
                              (parent.parent.parent, parent.parent, parent))
    if not isinstance(data, dict) or set(data) != {'path', 'digest', 'size', 'data'}:
        raise _unavailable()
    if _canonical_digest(data) != ref['blobDigest']:
        raise _unavailable()
    if data.get('path') != ref['path'] or data.get('digest') != ref['digest'] or data.get('size') != ref['size']:
        raise _unavailable()
    if not isinstance(data.get('data'), str):
        raise _unavailable()
    try:
        payload = base64.b64decode(data['data'], validate=True)
    except (binascii.Error, ValueError):
        raise _unavailable() from None
    if len(payload) != ref['size'] or hashlib.sha256(payload).hexdigest() != ref['digest']:
        raise _unavailable()
    return {'path': ref['path'], 'digest': ref['digest'], 'size': ref['size'], 'data': payload}


def read_on_demand_resource(directory: Path, entry: dict, path: str) -> bytes:
    refs = entry.get('onDemandResources')
    if not isinstance(refs, list):
        raise _unavailable()
    ref = next((item for item in refs if isinstance(item, dict) and item.get('path') == path), None)
    if ref is None:
        raise _unavailable()
    try:
        ref = _on_demand_ref(ref)
    except (ValueError, KeyError, TypeError):
        raise _unavailable() from None
    return _load_on_demand_blob(directory, ref)['data']


def _projected_on_demand_paths(entry: dict, metadata: dict) -> list[str]:
    raw = entry.get('onDemandPaths', [])
    if not isinstance(raw, (list, tuple)):
        raise ValueError('on-demand paths')
    if not raw:
        return []
    on_demand = sorted(_resource_path(item) for item in raw)
    if len(set(on_demand)) != len(raw):
        raise ValueError('duplicate on-demand path')
    if any(path in {'SKILL.md', 'skill.json'} for path in on_demand):
        raise ValueError('on-demand identity')
    if any(is_script_path(path) for path in on_demand):
        raise ValueError('on-demand script')
    if metadata['contractDigest'] is None and on_demand:
        raise ValueError('on-demand without contract')
    resources = entry.get('resources')
    if not isinstance(resources, list):
        raise ValueError('resources')
    available = set()
    for resource in resources:
        if not isinstance(resource, dict):
            raise ValueError('resource')
        available.add(_resource_path(resource.get('path')))
    if any(path not in available for path in on_demand):
        raise ValueError('unknown on-demand path')
    return on_demand


def _compact_on_demand_paths(entry: dict, metadata: dict) -> list[str]:
    contract = entry.get('contract')
    if not isinstance(contract, dict):
        return []
    if metadata['contractDigest'] is None:
        raise ValueError('on-demand without contract')
    resources = contract.get('resources')
    if not isinstance(resources, list):
        raise ValueError('contract resources')
    paths = []
    for item in resources:
        if isinstance(item, dict) and item.get('load') == 'onDemand':
            paths.append(_resource_path(item.get('path')))
    if any(path in {'SKILL.md', 'skill.json'} for path in paths):
        raise ValueError('on-demand identity')
    if any(is_script_path(path) for path in paths):
        raise ValueError('on-demand script')
    return sorted(paths)


def _preflight_metadata(entry, required: set[str] | None, seen: set[str], manifest_size: int):
    name = entry.get('name') if isinstance(entry, dict) else None
    try:
        metadata = _entry_metadata(entry)
    except (ValueError, KeyError, TypeError, UnicodeError):
        if required is not None and (not isinstance(name, str) or name not in required):
            return None
        raise ProjectError('技能快照内容无效，请重新选择技能。', 409,
                           code='skill_snapshot_unavailable') from None
    key = metadata['name'].casefold()
    if key in seen:
        raise ProjectError('技能快照内容无效，请重新选择技能。', 409,
                           code='skill_snapshot_unavailable')
    try:
        if 'resources' in entry:
            projected_on_demand = _projected_on_demand_paths(entry, metadata)
        else:
            projected_on_demand = _compact_on_demand_paths(entry, metadata)
    except (ValueError, KeyError, TypeError, UnicodeError):
        if required is not None and metadata['name'] not in required:
            return None
        raise ProjectError('技能快照内容无效，请重新选择技能。', 409,
                           code='skill_snapshot_unavailable') from None
    projected_size = manifest_size + _manifest_entry_size(
        metadata, projected_on_demand) + (2 if seen else 4)
    if projected_size > _SNAPSHOT_MAX_BYTES:
        raise ProjectError('技能目录超过快照大小上限，请移除过大的技能后重试。', 413,
                           code='skill_too_large')
    seen.add(key)
    return metadata, projected_on_demand, projected_size


def _preflight_skill_entries(entries, required_names: set[str] | None = None):
    required = None if required_names is None else set(required_names)
    summaries = []
    manifest_size = _empty_manifest_size()
    seen: set[str] = set()
    for entry in entries:
        checked = _preflight_metadata(entry, required, seen, manifest_size)
        if checked is None:
            continue
        metadata, projected_on_demand, manifest_size = checked
        summaries.append((metadata, projected_on_demand))
    if required is not None and required - {item['name'] for item, _ in summaries}:
        raise ProjectError('技能快照内容无效，请重新选择技能。', 409,
                           code='skill_snapshot_unavailable')
    return summaries


def preflight_skill_snapshot(entries, *, required_names: set[str] | None = None) -> None:
    _preflight_skill_entries(entries, required_names)


def write_skill_snapshot(directory: Path, entries, *,
                         required_names: set[str] | None = None) -> dict:
    """Persist full normalized content for selected skills and return its compact ref."""
    required = None if required_names is None else set(required_names)
    manifest_skills: list[dict] = []
    blob_root = None

    def ensure_blobs():
        nonlocal blob_root
        if blob_root is None:
            try:
                blob_root = _blob_directory(directory)
            except ProjectError:
                raise
            except OSError:
                raise ProjectError('技能快照存储不可用。', 503,
                                   code='skill_snapshot_unavailable') from None
        return blob_root

    def store_blob(digest: str, payload: dict) -> None:
        blob_path = _blob_path(directory, digest)
        existed = _exists_or_link(blob_path)
        ensure_blobs()
        reusable = existed and _blob_ready(blob_path)
        if reusable:
            try:
                data = _load_json_bounded(blob_path, _ENTRY_MAX_BYTES,
                                          (blob_path.parent.parent.parent,
                                           blob_path.parent.parent, blob_path.parent))
                if _canonical_digest(data) != digest:
                    reusable = False
            except ProjectError:
                reusable = False
        if not reusable:
            try:
                write_json(blob_path, payload)
            except ProjectError:
                raise
            except OSError:
                raise ProjectError('技能快照存储不可用。', 503,
                                   code='skill_snapshot_unavailable') from None

    def manifest_entry(metadata: dict, content_digest: str, on_demand_refs: list[dict]) -> dict:
        return {
            **metadata, 'contentDigest': content_digest,
            'onDemandResources': on_demand_refs,
        }

    def finish(target: Path, payload: dict, digest: str, stored: dict) -> dict:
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

    if isinstance(entries, (list, tuple)):
        summaries = _preflight_skill_entries(entries, required)
        by_name = {metadata['name'].casefold(): metadata for metadata, _ in summaries}
        for entry in entries:
            name = entry.get('name') if isinstance(entry, dict) else None
            if not isinstance(name, str):
                continue
            metadata = by_name.pop(name.casefold(), None)
            if metadata is None:
                continue
            try:
                content, on_demand = _entry_content(entry, metadata)
            except (ValueError, KeyError, TypeError, UnicodeError):
                if required is not None and metadata['name'] not in required:
                    continue
                raise ProjectError('技能快照内容无效，请重新选择技能。', 409,
                                   code='skill_snapshot_unavailable') from None
            content_digest = _canonical_digest(content)
            store_blob(content_digest, content)
            on_demand_refs = []
            for item in sorted(on_demand, key=lambda value: value['path']):
                payload = _on_demand_payload(item)
                blob_digest = _canonical_digest(payload)
                store_blob(blob_digest, payload)
                on_demand_refs.append({
                    'path': item['path'], 'digest': item['digest'],
                    'size': item['size'], 'blobDigest': blob_digest,
                })
            manifest_skills.append(manifest_entry(metadata, content_digest, on_demand_refs))
        payload = _manifest_payload(manifest_skills)
        digest = _canonical_digest(payload)
        stored = _stored_manifest(payload, digest)
        if _stored_manifest_size(stored) > _SNAPSHOT_MAX_BYTES:
            raise ProjectError('技能目录超过快照大小上限，请移除过大的技能后重试。', 413,
                               code='skill_too_large')
        return finish(_snapshot_path(directory, digest), payload, digest, stored)

    with tempfile.TemporaryDirectory(prefix='opendirector-skill-stage-') as staging:
        seen: set[str] = set()
        manifest_size = _empty_manifest_size()
        staged: list[tuple[str, Path]] = []
        index = 0
        for entry in entries:
            checked = _preflight_metadata(entry, required, seen, manifest_size)
            if checked is None:
                continue
            metadata, _, manifest_size = checked
            try:
                content, on_demand = _entry_content(entry, metadata)
            except (ValueError, KeyError, TypeError, UnicodeError):
                if required is not None and metadata['name'] not in required:
                    continue
                raise ProjectError('技能快照内容无效，请重新选择技能。', 409,
                                   code='skill_snapshot_unavailable') from None
            content_digest = _canonical_digest(content)
            content_file = Path(staging) / f'{index}-content.json'
            index += 1
            try:
                write_json(content_file, content)
            except (ProjectError, OSError):
                raise ProjectError('技能快照存储不可用。', 503,
                                   code='skill_snapshot_unavailable') from None
            staged.append((content_digest, content_file))
            on_demand_refs = []
            for item in sorted(on_demand, key=lambda value: value['path']):
                resource_payload = _on_demand_payload(item)
                blob_digest = _canonical_digest(resource_payload)
                resource_file = Path(staging) / f'{index}-resource.json'
                index += 1
                try:
                    write_json(resource_file, resource_payload)
                except (ProjectError, OSError):
                    raise ProjectError('技能快照存储不可用。', 503,
                                       code='skill_snapshot_unavailable') from None
                staged.append((blob_digest, resource_file))
                on_demand_refs.append({
                    'path': item['path'], 'digest': item['digest'],
                    'size': item['size'], 'blobDigest': blob_digest,
                })
            manifest_skills.append(manifest_entry(metadata, content_digest, on_demand_refs))
        if required is not None and required - {item['name'] for item in manifest_skills}:
            raise ProjectError('技能快照内容无效，请重新选择技能。', 409,
                               code='skill_snapshot_unavailable')
        payload = _manifest_payload(manifest_skills)
        digest = _canonical_digest(payload)
        stored = _stored_manifest(payload, digest)
        if _stored_manifest_size(stored) > _SNAPSHOT_MAX_BYTES:
            raise ProjectError('技能目录超过快照大小上限，请移除过大的技能后重试。', 413,
                               code='skill_too_large')
        for blob_digest, file_path in staged:
            try:
                staged_payload = read_json(file_path)
            except (ProjectError, OSError, ValueError, TypeError, UnicodeDecodeError):
                raise ProjectError('技能快照存储不可用。', 503,
                                   code='skill_snapshot_unavailable') from None
            store_blob(blob_digest, staged_payload)
        return finish(_snapshot_path(directory, digest), payload, digest, stored)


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
            or data.get('schemaVersion') not in {2, 3}
            or not isinstance(data.get('skills'), list)):
        raise _unavailable()
    digest = data.get('digest')
    if not isinstance(digest, str) or _DIGEST.fullmatch(digest) is None:
        raise _unavailable()
    payload = {'schemaVersion': data['schemaVersion'], 'skills': data['skills']}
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



def _validate_snapshot_contract(sidecar: bytes, name: str, files: dict[str, bytes],
                                refs: list[dict], metadata: dict,
                                directory: Path | None) -> None:
    try:
        contract = parse_contract_schema(sidecar, name)
    except (SkillContractInvalidError, SkillContractTooLargeError):
        raise ValueError('contract') from None
    declared = {item.path: item for item in contract.resources}
    on_demand_paths = {item['path'] for item in refs}
    inline_paths = set(files) - {'SKILL.md', 'skill.json'}
    if set(declared) != inline_paths | on_demand_paths:
        raise ValueError('contract')
    if set(contract.checksums) != {'SKILL.md', *declared}:
        raise ValueError('contract')
    document = files.get('SKILL.md')
    if document is None or hashlib.sha256(document).hexdigest() != contract.checksums['SKILL.md']:
        raise ValueError('contract')
    for path in inline_paths:
        item = declared[path]
        content = files[path]
        if (item.load == 'onDemand' or len(content) != item.size
                or hashlib.sha256(content).hexdigest() != item.sha256
                or contract.checksums[path] != item.sha256):
            raise ValueError('contract')
    for ref in refs:
        path = ref['path']
        item = declared.get(path)
        if (item is None or item.load != 'onDemand' or item.size != ref['size']
                or item.sha256 != ref['digest'] or contract.checksums[path] != ref['digest']):
            raise ValueError('contract')
        if directory is None:
            raise ValueError('contract')
        loaded = _load_on_demand_blob(directory, ref)
        del loaded
    if contract_fingerprint(contract) != metadata.get('contractDigest'):
        raise ValueError('contract digest')
    if list(contract_scripts(contract)) != metadata.get('scripts', []):
        raise ValueError('contract scripts')
    if list(contract_on_demand_paths(contract)) != sorted(on_demand_paths):
        raise ValueError('contract on-demand paths')


def _deserialize_entry(raw: dict, metadata: dict, *,
                       on_demand: list[dict] | None = None,
                       directory: Path | None = None,
                       legacy: bool = False) -> dict:
    if not isinstance(raw, dict) or set(raw) != {'document', 'resources'}:
        raise ValueError('entry fields')
    name = _skill_name(metadata.get('name'))
    description = metadata.get('description')
    source, layer = metadata.get('source'), metadata.get('layer')
    if (not isinstance(description, str) or not description or source not in _LAYERS or layer not in _LAYERS
            or source != layer):
        raise ValueError('metadata')
    UUID(str(metadata.get('skillId')))
    version = metadata.get('version')
    if type(version) is not int or version < 1:
        raise ValueError('version')
    document = raw.get('document')
    if not isinstance(document, str) or len(document.encode('utf-8')) > SKILL_MAX_DOCUMENT_BYTES:
        raise ValueError('document')
    document_bytes = document.encode('utf-8')
    resources = raw.get('resources')
    if not isinstance(resources, list):
        raise ValueError('resources')
    refs = [] if on_demand is None else on_demand
    on_demand_paths = {item['path'] for item in refs}
    if on_demand_paths & {'SKILL.md', 'skill.json'}:
        raise ValueError('on-demand identity')
    seen: set[str] = set()
    files: list[tuple[str, bytes]] = []
    loaded_resources = []
    total = sum(item['size'] for item in refs)
    if total > SKILL_MAX_SNAPSHOT_RESOURCE_BYTES:
        raise ValueError('resource size')
    for resource in resources:
        if not isinstance(resource, dict) or set(resource) != {'path', 'digest', 'size', 'data'}:
            raise ValueError('resource fields')
        path = _resource_path(resource.get('path'))
        if path == 'SKILL.md' or path in seen or path in on_demand_paths:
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
    if len(seen) + len(refs) > 512:
        raise ValueError('resource count')
    extra = [(item['path'], item['digest']) for item in refs]
    fingerprint = metadata.get('documentFingerprint')
    if fingerprint != _fingerprint_with_digests(document_bytes, files, extra):
        raise ValueError('fingerprint')
    contract_digest = None if legacy else metadata.get('contractDigest')
    script_trust = ('builtin' if source == 'builtin' else 'untrusted') if legacy else metadata.get('scriptTrust')
    script_approval = None if legacy else metadata.get('scriptApproval')
    script_project_id = None if legacy else metadata.get('scriptProjectId')
    scripts = [] if legacy else list(metadata.get('scripts', []))
    result = {
        'name': name, 'description': description, 'source': source, 'layer': layer,
        'skillId': str(metadata['skillId']), 'version': version,
        'documentFingerprint': fingerprint, 'document': document,
        'resources': loaded_resources, 'contractDigest': contract_digest,
        'scriptTrust': script_trust, 'scriptApproval': script_approval,
        'scriptProjectId': script_project_id, 'scripts': scripts,
    }
    if not legacy:
        contract_digest = metadata.get('contractDigest')
        file_map = {'SKILL.md': document_bytes}
        file_map.update((item['path'], item['data']) for item in loaded_resources)
        sidecar = file_map.get('skill.json')
        if contract_digest is None:
            if refs:
                raise ValueError('on-demand without contract')
        else:
            if sidecar is None:
                raise ValueError('missing contract')
            _validate_snapshot_contract(sidecar, name, file_map, refs, metadata, directory)
        result['onDemandResources'] = [dict(item) for item in refs]
        result['_snapshotDirectory'] = str(directory)
    return result


def load_skill_snapshot(directory: Path, ref: dict) -> list[dict]:
    """Read one accepted turn's exact skill snapshot without touching current sources."""
    if not isinstance(ref, dict) or not isinstance(ref.get('digest'), str) or not isinstance(ref.get('skills'), list):
        raise _unavailable()
    path = _snapshot_path(directory, ref['digest'])
    data = _load_payload(path)
    if data.get('digest') != ref['digest']:
        raise _unavailable()
    schema = data.get('schemaVersion')
    try:
        if schema == 2:
            manifest = [_manifest_skill_v2(raw) for raw in data['skills']]
            names = [item['name'] for item in manifest]
            if names != sorted(names) or len({name.casefold() for name in names}) != len(names):
                raise ValueError('manifest order')
            entries = []
            for item in manifest:
                blob = _load_blob(directory, item['contentDigest'])
                metadata = {key: item[key] for key in _V2_COMPACT_FIELDS}
                entries.append(_deserialize_entry(blob, metadata, legacy=True))
            actual = [{key: entry[key] for key in _V2_COMPACT_FIELDS} for entry in entries]
            expected = [_comparable_compact_v2(item) for item in ref['skills']]
            if actual != expected:
                raise ValueError('ref mismatch')
            return entries
        if schema == 3:
            manifest = [_manifest_skill(raw) for raw in data['skills']]
            names = [item['name'] for item in manifest]
            if names != sorted(names) or len({name.casefold() for name in names}) != len(names):
                raise ValueError('manifest order')
            entries = []
            for item in manifest:
                blob = _load_blob(directory, item['contentDigest'])
                metadata = {key: item[key] for key in _V3_COMPACT_FIELDS}
                entries.append(_deserialize_entry(
                    blob, metadata, on_demand=item['onDemandResources'], directory=directory,
                ))
            actual = [{key: entry[key] for key in _V3_COMPACT_FIELDS} for entry in entries]
            expected = [_comparable_compact(item) for item in ref['skills']]
            if actual != expected:
                raise ValueError('ref mismatch')
            return entries
        raise ValueError('schema')
    except (ValueError, KeyError, TypeError, UnicodeError):
        raise _unavailable() from None
