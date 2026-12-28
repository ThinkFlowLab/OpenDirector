"""Discover skills from project, workspace, user and bundled layers."""
import asyncio
from collections import OrderedDict
import hashlib
import os
from pathlib import Path
import stat
import threading
from uuid import NAMESPACE_URL, UUID, uuid5

import yaml

from opendirector.application.library.skill_library import SkillLibrary
from opendirector.agent.skill_snapshot import _fingerprint, _is_link, _resource_path
from opendirector.domain.creation.skill_contract import (
    SkillContractInvalidError,
    SkillContractTooLargeError,
    approval_digest,
    contract_on_demand_paths,
    contract_scripts,
    parse_contract_files,
    parse_contract_schema,
)
from opendirector.domain.projects import ProjectError
from opendirector.installation import builtin_skills
from opendirector.ports.gateway import gateway

_CACHE_LIMIT = 32
_LIBRARIES: 'OrderedDict[tuple, SkillLibrary]' = OrderedDict()
_LIBRARIES_LOCK = threading.RLock()


class SkillCatalog(list):
    """Catalog rows produced by SkillLibrary discovery for turn capture."""


def is_selectable(row: dict) -> bool:
    contract = row.get('contract')
    if not isinstance(contract, dict):
        return True
    return contract.get('surface', 'selectable') != 'dependency'


def _installed_contract(path: Path, name: str):
    root = path.parent
    sidecar = root / 'skill.json'
    try:
        if _is_link(sidecar) or not sidecar.is_file():
            return None
        if sidecar.stat().st_size > 16384:
            raise SkillContractTooLargeError('skill.json exceeds the contract byte limit')
    except OSError:
        return None
    document = _normalized_text(path.read_bytes(), required=True)
    resources = dict(_legacy_resources(root))
    files = {'SKILL.md': document, **resources}
    sidecar_bytes = _normalized_text(sidecar.read_bytes(), required=True)
    contract, _ = parse_contract_files(sidecar_bytes, name, files)
    return contract


def _frozen_contract(entry: dict) -> dict | None:
    if entry.get('contractDigest') is None:
        return None
    for resource in entry.get('resources', ()):
        if (isinstance(resource, dict) and resource.get('path') == 'skill.json'
                and isinstance(resource.get('data'), (bytes, bytearray))):
            try:
                return parse_contract_schema(bytes(resource['data']), entry.get('name', '')).model_dump(mode='json')
            except (SkillContractInvalidError, SkillContractTooLargeError):
                return None
    return None


def skill_dependency_closure(rows: list[dict], selected_names: list[str], *, frozen: bool = False,
                             allow_missing: bool = False) -> list[str]:
    lookup = {}
    for item in rows:
        if isinstance(item, dict) and isinstance(item.get('name'), str):
            lookup.setdefault(item['name'], item)
    ordered = []
    seen = set()

    def fail():
        if frozen:
            return ProjectError(
                '本轮消息保存的技能快照不可用，请重新发送消息并选择技能。',
                409, code='skill_snapshot_unavailable')
        return _stale()

    def visit(name: str, required: bool = True):
        if name in seen:
            return
        row = lookup.get(name)
        if row is None:
            if allow_missing and not required:
                return
            raise fail()
        seen.add(name)
        ordered.append(name)
        contract = row.get('contract')
        if frozen and not isinstance(contract, dict):
            contract = _frozen_contract(row)
        dependencies = contract.get('dependencies') if isinstance(contract, dict) else ()
        if not isinstance(dependencies, (list, tuple)):
            raise fail()
        for dependency in dependencies:
            if not isinstance(dependency, str) or not dependency:
                raise fail()
            visit(dependency, required=False)

    for name in selected_names:
        visit(name)
    return ordered


def _desktop_skills(roots: list[Path], directory: Path | None) -> list[dict[str, str]]:
    found = {}
    for root in roots:
        source = ('builtin' if root == builtin_skills() else
                  'project' if directory is not None and root == directory / '.opendirector/skills' else 'workspace')
        for path in sorted(root.rglob('SKILL.md')):
            if path.is_symlink() or not path.is_file() or path.resolve() != path or path.stat().st_size > 65536:
                continue
            try:
                lines = path.read_text(encoding='utf-8-sig').splitlines()
                if not lines or lines[0] != '---':
                    continue
                metadata = yaml.safe_load('\n'.join(lines[1:lines.index('---', 1)]))
            except (ValueError, yaml.YAMLError, RecursionError):
                continue
            if not isinstance(metadata, dict):
                continue
            name, description = metadata.get('name'), metadata.get('description')
            if (not isinstance(name, str) or not name.strip() or name in {'.', '..'}
                    or '/' in name or '\\' in name or '\0' in name or not isinstance(description, str)):
                continue
            found.setdefault(name, dict(name=name, description=description, filePath=str(path), source=source))
    return list(found.values())


def installed_catalog(*, selectable: bool = False) -> list[dict[str, str]]:
    rows = _desktop_skills([builtin_skills()], None)
    if not selectable:
        return rows
    result = []
    for row in rows:
        try:
            contract = _installed_contract(Path(row['filePath']), row['name'])
        except (OSError, ProjectError, SkillContractInvalidError, SkillContractTooLargeError):
            continue
        contract_data = contract.model_dump(mode='json') if contract is not None else None
        if is_selectable({'contract': contract_data}):
            result.append(row)
    return result


class _ScopedProjects:
    def __init__(self, repository: Path, directory: Path, scope_id: str):
        self.repository = Path(repository)
        self.directory = Path(directory)
        self.scope_id = scope_id
        self.library_state_dir = self.repository / '.opendirector'
        self.root = self.repository / '.opendirector' / '.scoped-skill-projects'

    def list_projects(self, *, navigation: bool = False):
        return {'projects': [{'id': self.scope_id, 'path': str(self.directory)}]}


class _ScopedSkillLibrary(SkillLibrary):
    def __init__(self, projects: _ScopedProjects):
        super().__init__(projects)
        self.scope_id = projects.scope_id
        self.scope_directory = projects.directory

    def _project_rows(self):
        return [(self.scope_id, self.scope_directory)]

    def _scan_readonly(self, root: Path, source: str, layer: str, project_id: str | None):
        try:
            if not root.is_dir() or root.is_symlink() or root.resolve() != root.absolute():
                return []
        except OSError:
            return []
        return super()._scan_readonly(root, source, layer, project_id)


def _scope_id(directory: Path, project_id) -> str:
    if project_id is not None and str(project_id):
        return str(project_id)
    manifest = Path(directory) / 'project.json'
    try:
        if not manifest.is_symlink() and manifest.is_file():
            data = gateway().read_json(manifest)
            if isinstance(data, dict) and data.get('id'):
                return str(data['id'])
    except (ProjectError, OSError, ValueError, TypeError):
        pass
    return str(uuid5(NAMESPACE_URL, f'opendirector-skill-scope:{Path(directory).resolve()}'))


def _library_for(repository: Path, directory: Path, project_id) -> tuple[_ScopedSkillLibrary, str]:
    repository = Path(repository).resolve()
    directory = Path(directory).resolve()
    scope_id = _scope_id(directory, project_id)
    key = (id(gateway()), str(repository), str(directory), scope_id, str(builtin_skills()))
    with _LIBRARIES_LOCK:
        library = _LIBRARIES.get(key)
        if library is None:
            library = _ScopedSkillLibrary(_ScopedProjects(repository, directory, scope_id))
            _LIBRARIES[key] = library
            _LIBRARIES.move_to_end(key)
            while len(_LIBRARIES) > _CACHE_LIMIT:
                _LIBRARIES.popitem(last=False)
        else:
            _LIBRARIES.move_to_end(key)
    return library, scope_id


def _stale() -> ProjectError:
    return ProjectError('技能已失效，请重新选择。', 409, code='skill_stale')


def _discover(repository: Path, directory: Path, project_id) -> SkillCatalog:
    library, scope_id = _library_for(repository, directory, project_id)
    rows = []
    cursor = None
    while True:
        page = library.list(source='all', project_id=scope_id, limit=200, cursor=cursor)
        for summary in page.items:
            rows.append({
                'name': summary.name,
                'description': summary.description,
                'source': summary.layer,
                'layer': summary.layer,
                'skillId': str(summary.id),
                'version': summary.version,
                'documentFingerprint': summary.documentFingerprint,
                'contract': (summary.contract.model_dump(mode='json')
                             if summary.contract is not None else None),
                'contractDigest': summary.contractDigest,
                'scripts': list(summary.scripts),
                'scriptTrust': summary.scriptTrust,
            })
        if page.nextCursor is None:
            break
        cursor = page.nextCursor
    return SkillCatalog(rows)


async def skills(repository: Path, directory: Path, project_id=None) -> SkillCatalog:
    return await asyncio.to_thread(_discover, repository, directory, project_id)


def snapshot_preflight_entries(catalog: list[dict], project_id) -> list[dict]:
    rows = []
    for row in catalog:
        if not isinstance(row, dict):
            rows.append(row)
            continue
        source, layer = row.get('source'), row.get('layer')
        item = {
            'name': row.get('name'),
            'description': row.get('description'),
            'source': source,
            'layer': layer,
            'skillId': row.get('skillId'),
            'version': row.get('version'),
            'documentFingerprint': row.get('documentFingerprint'),
            'contract': row.get('contract'),
            'contractDigest': row.get('contractDigest'),
            'scripts': row.get('scripts', []),
            'scriptTrust': row.get('scriptTrust', 'builtin' if source == 'builtin' else 'untrusted'),
        }
        if item['scriptTrust'] == 'confirmed':
            scope = None
            if layer == 'project':
                scope = str(project_id) if project_id is not None else None
            try:
                skill_id = str(UUID(str(row.get('skillId'))))
                key = (f'user:{skill_id}' if source == 'user'
                       else f'readonly:{layer}:{scope or ""}:{skill_id}')
                item['scriptProjectId'] = scope
                item['scriptApproval'] = approval_digest(
                    key=key, skill_id=skill_id, layer=layer, project_id=scope,
                    version=row.get('version'), fingerprint=row.get('documentFingerprint'),
                    scripts=list(row.get('scripts') or ()),
                )
            except (ValueError, TypeError, KeyError):
                pass
        rows.append(item)
    return rows


def _validated_row(row: dict) -> dict:
    skill_id, version = row.get('skillId'), row.get('version')
    fingerprint = row.get('documentFingerprint')
    if not skill_id or type(version) is not int or not isinstance(fingerprint, str):
        raise _stale()
    try:
        key = UUID(str(skill_id))
    except (ValueError, TypeError):
        raise _stale() from None
    return {'skillId': key, 'version': version, 'fingerprint': fingerprint}


def _content_entry(row: dict, content) -> dict:
    if (content.state != 'active' or content.version != row.get('version')
            or content.metadata.name != row.get('name')
            or content.fingerprint != row.get('documentFingerprint')):
        raise _stale()
    if row.get('layer') not in {None, content.layer} or row.get('source') not in {None, content.layer}:
        raise _stale()
    return {
        'name': content.metadata.name,
        'description': content.metadata.description,
        'source': content.layer,
        'layer': content.layer,
        'skillId': str(content.id),
        'version': content.version,
        'documentFingerprint': content.fingerprint,
        'document': content.document,
        'resources': [
            {'path': resource.path, 'digest': resource.digest, 'size': resource.size,
             'data': bytes(resource.data)}
            for resource in content.resources
        ],
        'contract': (content.contract.model_dump(mode='json')
                     if content.contract is not None else None),
        'contractDigest': content.contract_digest,
        'scripts': list(content.scripts),
        'scriptTrust': content.script_trust,
        'scriptApproval': content.script_approval,
        'scriptProjectId': content.project_id if content.script_trust == 'confirmed' else None,
        'onDemandPaths': list(contract_on_demand_paths(content.contract)),
    }


def resolve_skill_entries(repository: Path, directory: Path, project_id,
                          catalog: list[dict], names: list[str], *,
                          required_names: set[str] | None = None):
    library, scope_id = _library_for(repository, directory, project_id)
    required = set(names) if required_names is None else set(required_names)
    lookup = {}
    for item in catalog:
        lookup.setdefault(item['name'], item)
    selected = []
    for name in names:
        row = lookup.get(name)
        if row is None:
            if name in required:
                raise _stale()
            continue
        try:
            ref = _validated_row(row)
        except (ProjectError, OSError, ValueError, TypeError, KeyError):
            if name in required:
                raise _stale() from None
            continue
        selected.append((name, row, ref))
    requests = [ref for _, _, ref in selected]

    def generate():
        iterator = iter(library.iter_snapshot_contents(scope_id, requests))
        broken = None
        for name, row, _ in selected:
            if broken is None:
                try:
                    content, error = next(iterator)
                except StopIteration:
                    broken = _stale()
                except (ProjectError, OSError, ValueError, TypeError, KeyError) as failure:
                    broken = failure if isinstance(failure, ProjectError) else _stale()
                else:
                    if error is not None:
                        if error.code in {'skill_not_found', 'skill_version_not_found'}:
                            error = _stale()
                        if name in required:
                            raise error
                        continue
                    try:
                        yield _content_entry(row, content)
                    except ProjectError:
                        if name in required:
                            raise
                    except (OSError, ValueError, TypeError, KeyError):
                        if name in required:
                            raise _stale() from None
                    continue
            if name in required:
                raise broken

    return generate()


def _snapshot_unavailable() -> ProjectError:
    return ProjectError('技能内容不可用，请重新选择。', 409, code='skill_stale')


def _normalized_text(data: bytes, *, required: bool) -> bytes | None:
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        if required:
            raise _snapshot_unavailable() from None
        return data
    return text.replace('\r\n', '\n').replace('\r', '\n').encode('utf-8')


def _legacy_description(document: str) -> str:
    lines = document.splitlines()
    if lines and lines[0].strip() == '---':
        try:
            end = lines.index('---', 1)
            metadata = yaml.safe_load('\n'.join(lines[1:end]))
        except (ValueError, yaml.YAMLError, RecursionError):
            metadata = None
        if isinstance(metadata, dict):
            description = metadata.get('description')
            if isinstance(description, str) and description.strip():
                return description.strip()
    raise _snapshot_unavailable()


def _legacy_resources(root: Path) -> list[tuple[str, bytes]]:
    files: list[tuple[str, bytes]] = []
    pending = [(root, '')]
    try:
        while pending:
            folder, prefix = pending.pop()
            with os.scandir(folder) as scan:
                entries = sorted(scan, key=lambda entry: entry.name)
            for entry in entries:
                name = entry.name
                if (name.startswith('.') or name in {'__pycache__', 'node_modules'}
                        or any(ch in name for ch in '\\:') or '\0' in name):
                    continue
                if entry.is_symlink():
                    continue
                relative = prefix + name
                if entry.is_dir(follow_symlinks=False):
                    pending.append((Path(entry.path), relative + '/'))
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                info = os.lstat(entry.path)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or relative == 'SKILL.md':
                    continue
                try:
                    _resource_path(relative)
                except ValueError:
                    continue
                data = Path(entry.path).read_bytes()
                normalized = _normalized_text(data, required=False)
                files.append((relative, normalized))
    except OSError:
        raise _snapshot_unavailable() from None
    files.sort(key=lambda item: item[0])
    return files


def _legacy_entry(row: dict) -> dict:
    if not isinstance(row, dict):
        raise _stale()
    name = row.get('name')
    file_path = row.get('filePath')
    if not isinstance(name, str) or not name or not isinstance(file_path, str):
        raise _stale()
    path = Path(file_path)
    root = path.parent
    try:
        info = path.lstat()
        if (path.name != 'SKILL.md' or _is_link(path) or not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1 or root.is_symlink() or root.resolve() != root.absolute()):
            raise _snapshot_unavailable()
        document_bytes = _normalized_text(path.read_bytes(), required=True)
    except OSError:
        raise _snapshot_unavailable() from None
    document = document_bytes.decode('utf-8')
    description = row.get('description')
    if not isinstance(description, str) or not description.strip():
        description = _legacy_description(document)
    else:
        description = description.strip()
    source = row.get('source')
    if source not in {'builtin', 'user', 'project', 'workspace'}:
        source = 'project'
    resources = _legacy_resources(root)
    skill_id = row.get('skillId')
    try:
        UUID(str(skill_id))
    except (ValueError, TypeError):
        skill_id = uuid5(NAMESPACE_URL, f'opendirector-legacy-skill:{root.resolve()}')
    version = row.get('version')
    if type(version) is not int or version < 1:
        version = 1
    fingerprint = _fingerprint(document_bytes, resources)
    contract = None
    contract_digest = None
    scripts = []
    on_demand = []
    sidecar = next((data for resource_path, data in resources if resource_path == 'skill.json'), None)
    if sidecar is not None:
        try:
            contract, contract_digest = parse_contract_files(
                sidecar, name, {'SKILL.md': document_bytes, **dict(resources)},
            )
        except (SkillContractInvalidError, SkillContractTooLargeError):
            contract, contract_digest = None, None
        scripts = list(contract_scripts(contract))
        on_demand = list(contract_on_demand_paths(contract))
    script_trust = 'builtin' if source == 'builtin' else 'untrusted'
    return {
        'name': name,
        'description': description,
        'source': source,
        'layer': source,
        'skillId': str(skill_id),
        'version': version,
        'documentFingerprint': fingerprint,
        'document': document,
        'resources': [
            {'path': resource_path, 'digest': hashlib.sha256(data).hexdigest(),
             'size': len(data), 'data': data}
            for resource_path, data in resources
        ],
        'contract': contract.model_dump(mode='json') if contract is not None else None,
        'contractDigest': contract_digest,
        'scripts': scripts,
        'scriptTrust': script_trust,
        'scriptApproval': None,
        'scriptProjectId': None,
        'onDemandPaths': on_demand,
    }


def legacy_skill_entries(rows: list[dict], names: list[str], *,
                         required_names: set[str] | None = None) -> list[dict]:
    required = set(names) if required_names is None else set(required_names)
    lookup = {}
    for item in rows:
        if isinstance(item, dict) and isinstance(item.get('name'), str):
            lookup.setdefault(item['name'], item)
    entries = []
    for name in names:
        row = lookup.get(name)
        if row is None:
            if name in required:
                raise _stale()
            continue
        try:
            entries.append(_legacy_entry(row))
        except (ProjectError, OSError, ValueError, TypeError, KeyError) as error:
            if name in required:
                if isinstance(error, ProjectError):
                    raise
                raise _snapshot_unavailable() from None
    return entries
