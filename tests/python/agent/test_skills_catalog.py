"""Pure-Python skill discovery keeps large and concurrent catalogs complete."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
import json
import os
import subprocess
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from opendirector import installation
from opendirector.application.library import skill_library
from opendirector.agent import skills as skills_module
from opendirector.agent.skills import SkillCatalog, skills
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.wiring import configure_runtime
from opendirector_api.main import create_app
from project_paths import project_dir

pytestmark = pytest.mark.cpu

COUNT = 100
PADDED = 5


def document(name: str, description: str, body: str = 'Use this skill.\n') -> str:
    return f'---\nname: {name}\ndescription: {description}\n---\n\n{body}'


def write_skill(root, name: str, description: str, body: str = 'Use this skill.\n'):
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'SKILL.md').write_text(document(name, description, body), encoding='utf-8')
    return folder


def import_user(client, name: str, description: str):
    response = client.post('/api/library/skills/import', json={
        'content': document(name, description),
        'operationId': str(uuid4()),
    })
    assert response.status_code == 200, response.text


def write_contract_skill(root, name: str, surface: str = 'selectable'):
    folder = write_skill(root, name, 'Frontmatter description')
    digest = sha256((folder / 'SKILL.md').read_bytes()).hexdigest()
    contract = {
        'schemaVersion': 1,
        'name': name,
        'displayName': {'zh-CN': '中文技能', 'en-US': 'English Skill'},
        'description': {'zh-CN': '中文描述', 'en-US': 'English description'},
        'version': '1.0.0',
        'license': 'MIT',
        'compatibleRuntime': ['*'],
        'dependencies': [],
        'resources': [],
        'entry': 'SKILL.md',
        'checksums': {'SKILL.md': digest},
        'surface': surface,
        'promptOptimization': None,
    }
    (folder / 'skill.json').write_text(json.dumps(contract, ensure_ascii=False), encoding='utf-8')
    return folder


@pytest.fixture
def env(tmp_path, monkeypatch):
    configure_runtime()
    builtin = tmp_path / 'builtin'
    builtin.mkdir()
    monkeypatch.setattr(installation, 'builtin_skills', lambda: builtin)
    local = LocalProjects(tmp_path)
    client = TestClient(create_app(local), headers={
        'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': str(uuid4())})
    project_id = str(uuid4())
    root = f'/api/creation/projects/{project_id}'
    assert client.post(root + '/commands', json={
        'type': 'project.create', 'projectId': project_id, 'commandId': str(uuid4()),
        'payload': {'name': 'Skill catalog'}}).status_code == 200
    directory = project_dir(tmp_path, project_id)
    yield local, client, root, project_id, directory, builtin
    client.close()


def forbid_processes(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError('skill discovery spawned a subprocess')
    monkeypatch.setattr(subprocess, 'Popen', fail)
    monkeypatch.setattr(subprocess, 'run', fail)
    monkeypatch.setattr(asyncio, 'create_subprocess_exec', fail)
    monkeypatch.setenv('PATH', '')
    for key in list(os.environ):
        if key.startswith('OPENCODE_') or key.startswith('SKILLS_TEST_'):
            monkeypatch.delenv(key, raising=False)


def test_skill_discovery_is_pure_python_and_layer_priority(env, monkeypatch):
    local, client, root, project_id, directory, builtin = env
    forbid_processes(monkeypatch)
    assert not hasattr(skills_module, 'executable')
    workspace = local.repository / '.opendirector' / 'skills'
    project_skills = directory / '.opendirector' / 'skills'
    write_skill(builtin, 'builtin-only', 'builtin shared')
    write_skill(workspace, 'shared', 'workspace shared')
    project_skills.mkdir(parents=True)
    import_user(client, 'shared', 'user shared')
    import_user(client, 'user-only', 'user only')
    write_skill(project_skills, 'shared', 'project shared')
    write_skill(project_skills, 'project-only', 'project only')
    write_skill(workspace, 'workspace-only', 'workspace only')

    catalog = asyncio.run(skills(local.repository, directory, project_id))
    assert isinstance(catalog, SkillCatalog)
    rows = {row['name']: row for row in catalog}
    assert rows['shared']['source'] == 'project'
    assert rows['shared']['description'] == 'project shared'
    assert {key for key in rows['shared']} >= {
        'name', 'description', 'source', 'layer', 'skillId', 'version', 'documentFingerprint'}
    assert {row['source'] for row in catalog} == {'project', 'workspace', 'user', 'builtin'}

    response = client.get(root + '/assistant/skills')
    assert response.status_code == 200, response.text
    public = {row['name']: row for row in response.json()}
    assert set(public) == {'shared', 'project-only', 'workspace-only', 'builtin-only', 'user-only'}
    assert public['user-only']['source'] == 'user'
    assert all(set(row) == {'name', 'description', 'source'} for row in public.values())
    assert public['shared']['source'] == 'project'
    assert public['builtin-only']['source'] == 'builtin'
    detailed = client.get(root + '/assistant/skills', params={'name': 'shared'})
    assert detailed.status_code == 200, detailed.text
    detail = detailed.json()
    assert detail['source'] == 'project'
    assert detail['instructions'] == document('shared', 'project shared')
    assert detail['resources'] == [] and detail['scripts'] == []

    (project_skills / 'shared' / 'SKILL.md').unlink()
    rows = {row['name']: row for row in asyncio.run(skills(local.repository, directory, project_id))}
    assert rows['shared']['source'] == 'workspace'
    assert rows['shared']['description'] == 'workspace shared'
    (workspace / 'shared' / 'SKILL.md').unlink()
    rows = {row['name']: row for row in asyncio.run(skills(local.repository, directory, project_id))}
    assert rows['shared']['source'] == 'user'
    assert rows['shared']['description'] == 'user shared'
    assert client.get(root + '/assistant/skills', params={'name': 'shared'}).json()['source'] == 'user'


def test_skill_discovery_ignores_symlinks_invalid_names_and_oversized_documents(env, monkeypatch):
    local, client, root, project_id, directory, _ = env
    forbid_processes(monkeypatch)
    project_skills = directory / '.opendirector' / 'skills'
    project_skills.mkdir(parents=True)
    outside = local.repository / 'outside'
    outside.mkdir()
    (outside / 'SKILL.md').write_text(document('outside', 'outside'), encoding='utf-8')
    os.symlink(outside, project_skills / 'linked-directory')
    linked_file = project_skills / 'linked-file'
    linked_file.mkdir()
    os.symlink(outside / 'SKILL.md', linked_file / 'SKILL.md')
    write_skill(project_skills, 'invalid-name', 'invalid', '/')
    (project_skills / 'invalid-name' / 'SKILL.md').write_text(
        document('../escape', 'invalid'), encoding='utf-8')
    (project_skills / 'too-large').mkdir()
    body = '---\nname: too-large\ndescription: too large\n---\n\n' + 'x' * 65536
    (project_skills / 'too-large' / 'SKILL.md').write_text(body, encoding='utf-8')
    write_skill(project_skills, 'valid', 'valid skill')
    names = [row['name'] for row in asyncio.run(skills(local.repository, directory, project_id))]
    assert names == ['valid']


def test_discovery_cache_reuses_parsed_metadata_and_invalidates_on_change(env, monkeypatch):
    local, client, root, project_id, directory, _ = env
    project_skills = directory / '.opendirector' / 'skills'
    folder = write_skill(project_skills, 'cached', 'first description')
    parsed = []
    original = skill_library._parse_metadata

    def counted(*args, **kwargs):
        parsed.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(skill_library, '_parse_metadata', counted)
    first = asyncio.run(skills(local.repository, directory, project_id))
    assert first[0]['description'] == 'first description'
    assert len(parsed) == 1
    second = asyncio.run(skills(local.repository, directory, project_id))
    assert second[0]['description'] == 'first description'
    assert len(parsed) == 1
    write_skill(project_skills, 'cached', 'second description')
    changed = asyncio.run(skills(local.repository, directory, project_id))
    assert changed[0]['description'] == 'second description'
    assert len(parsed) == 2
    assert folder.joinpath('SKILL.md').is_file()


def test_windows_zero_identity_direntry_stats_still_resolve_skills_and_resources(env, monkeypatch):
    local, client, root, project_id, directory, _ = env
    project_skills = directory / '.opendirector' / 'skills'
    folder = write_skill(project_skills, 'windows-skill', 'windows description')
    references = folder / 'references'
    references.mkdir()
    (references / 'guide.md').write_text('guide', encoding='utf-8')
    original = os.scandir

    class Entry:
        def __init__(self, entry):
            self._entry = entry

        def __getattr__(self, name):
            return getattr(self._entry, name)

        def stat(self, *, follow_symlinks=True):
            values = list(self._entry.stat(follow_symlinks=follow_symlinks))
            values[1] = values[2] = values[3] = 0
            return os.stat_result(values)

    @contextmanager
    def zeroed(path):
        with original(path) as scan:
            yield [Entry(entry) for entry in scan]

    monkeypatch.setattr(skill_library.os, 'scandir', zeroed)
    catalog = asyncio.run(skills(local.repository, directory, project_id))
    assert [(row['name'], row['source']) for row in catalog] == [('windows-skill', 'project')]
    entries = list(skills_module.resolve_skill_entries(
        local.repository, directory, project_id, list(catalog), ['windows-skill']))
    assert [resource['path'] for resource in entries[0]['resources']] == ['references/guide.md']
    legacy = skills_module.legacy_skill_entries([{
        'name': 'windows-skill', 'description': 'windows description',
        'source': 'project', 'filePath': str(folder / 'SKILL.md'),
    }], ['windows-skill'])
    assert [resource['path'] for resource in legacy[0]['resources']] == ['references/guide.md']


def test_large_catalog_and_concurrent_requests_complete_without_subprocesses(env, monkeypatch):
    local, client, root, project_id, directory, _ = env
    forbid_processes(monkeypatch)
    project_skills = directory / '.opendirector' / 'skills'
    project_skills.mkdir(parents=True)
    pad = 'description-' + 'x' * 800
    for index in range(COUNT):
        name = f'fixture-{index:03d}'
        if index < PADDED:
            body = 'Use this skill.\n' + 'b' * (60 * 1024)
        else:
            body = 'Use this skill.\n'
        write_skill(project_skills, name, f'{pad}-{index}', body)

    catalog = asyncio.run(skills(local.repository, directory, project_id))
    assert len(catalog) == COUNT
    assert sum(len(row['description']) for row in catalog) > 65536
    sizes = [(project_skills / f'fixture-{index:03d}' / 'SKILL.md').stat().st_size
             for index in range(PADDED)]
    assert all(size > 60 * 1024 for size in sizes)

    async def load():
        return await asyncio.gather(*(skills(local.repository, directory, project_id) for _ in range(30)))

    catalogs = asyncio.run(load())
    assert len(catalogs) == 30
    assert all(len(catalog) == COUNT for catalog in catalogs)

    with ThreadPoolExecutor(max_workers=30) as pool:
        responses = list(pool.map(lambda _: client.get(root + '/assistant/skills'), range(30)))
    assert all(response.status_code == 200 for response in responses)
    assert all(len(response.json()) == COUNT for response in responses)

def test_legacy_external_row_with_invalid_sidecar_degrades_to_legacy(env):
    local, client, root, project_id, directory, builtin = env
    folder = write_skill(directory / '.opendirector' / 'skills', 'legacy-sidecar', 'legacy')
    (folder / 'skill.json').write_text(
        '{"schemaVersion": 1, "name": "legacy-sidecar"}', encoding='utf-8')
    entries = skills_module.legacy_skill_entries([{
        'name': 'legacy-sidecar', 'description': 'legacy', 'source': 'project',
        'filePath': str(folder / 'SKILL.md'),
    }], ['legacy-sidecar'])
    assert len(entries) == 1
    assert entries[0]['contract'] is None
    assert entries[0]['scripts'] == [] and entries[0]['onDemandPaths'] == []
    assert 'skill.json' in {resource['path'] for resource in entries[0]['resources']}


def test_skill_catalog_localizes_contract_rows_with_legacy_fallback(env):
    local, client, root, project_id, directory, builtin = env
    write_contract_skill(builtin, 'localized')
    write_skill(builtin, 'legacy', 'Legacy frontmatter description')
    zh = client.get(root + '/assistant/skills', headers={'Accept-Language': 'zh-CN,zh;q=0.9'})
    assert zh.status_code == 200, zh.text
    zh_rows = {row['name']: row for row in zh.json()}
    assert zh_rows['localized'] == {
        'name': 'localized', 'displayName': '中文技能',
        'description': '中文描述', 'source': 'builtin',
    }
    assert zh_rows['legacy'] == {
        'name': 'legacy', 'description': 'Legacy frontmatter description', 'source': 'builtin',
    }
    detail = client.get(
        root + '/assistant/skills', params={'name': 'localized'},
        headers={'Accept-Language': 'zh-CN'},
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()['displayName'] == '中文技能'
    assert detail.json()['description'] == '中文描述'

    en = client.get(root + '/assistant/skills', headers={'Accept-Language': 'en-US,en;q=0.9'})
    assert en.status_code == 200, en.text
    en_rows = {row['name']: row for row in en.json()}
    assert en_rows['localized'] == {
        'name': 'localized', 'displayName': 'English Skill',
        'description': 'English description', 'source': 'builtin',
    }
    assert en_rows['legacy'] == {
        'name': 'legacy', 'description': 'Legacy frontmatter description', 'source': 'builtin',
    }

    fallback = client.get(root + '/assistant/skills', headers={'Accept-Language': 'fr-FR'})
    assert fallback.status_code == 200, fallback.text
    assert {row['name']: row for row in fallback.json()}['localized']['displayName'] == 'English Skill'


def test_dependency_surface_skills_are_hidden_from_list_but_readable_by_name(env):
    local, client, root, project_id, directory, builtin = env
    write_contract_skill(builtin, 'parent')
    write_contract_skill(builtin, 'stage', surface='dependency')
    catalog = asyncio.run(skills(local.repository, directory, project_id))
    assert {row['name'] for row in catalog} == {'parent', 'stage'}
    rows = client.get(root + '/assistant/skills')
    assert rows.status_code == 200, rows.text
    assert {row['name'] for row in rows.json()} == {'parent'}
    detail = client.get(root + '/assistant/skills', params={'name': 'stage'})
    assert detail.status_code == 200, detail.text
    assert detail.json()['name'] == 'stage'


def test_malformed_contract_sidecar_is_hidden_from_list_and_rejected_on_detail(env):
    local, client, root, project_id, directory, builtin = env
    write_contract_skill(builtin, 'valid')
    malformed = write_contract_skill(builtin, 'malformed')
    (malformed / 'skill.json').write_text('{"surface": "selectable"}', encoding='utf-8')
    mismatch = write_contract_skill(builtin, 'mismatch')
    (mismatch / 'references').mkdir()
    (mismatch / 'references/extra.md').write_text('Extra\n', encoding='utf-8')
    rows = client.get(root + '/assistant/skills')
    assert rows.status_code == 200, rows.text
    assert {row['name'] for row in rows.json()} == {'valid'}
    for name in ('malformed', 'mismatch'):
        detail = client.get(root + '/assistant/skills', params={'name': name})
        assert detail.status_code == 404, detail.text
        assert detail.json()['code'] == 'skill_not_found'
