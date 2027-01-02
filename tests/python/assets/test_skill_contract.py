import base64
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import zipfile

from fastapi.testclient import TestClient
import pytest

from opendirector import installation
from opendirector.agent.skill_resources import SKILL_ENGLISH
from opendirector.application.library.skill_library import SkillLibrary
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.wiring import configure_runtime
from opendirector_api.main import create_app
from project_paths import project_dir

pytestmark = pytest.mark.cpu


def text_doc(name, description='Demo skill', body='Use this skill.\n'):
    return f'---\nname: {name}\ndescription: {description}\n---\n\n{body}'


def package_files(name, *, scripts=(), resources=None, on_demand=(), contract_mut=None):
    document = text_doc(name)
    files = {'SKILL.md': document.encode('utf-8')}
    for path, content in (resources or {}).items():
        files[path] = content.encode('utf-8') if isinstance(content, str) else content
    for path, content in scripts:
        files[path] = content.encode('utf-8')
    declared = []
    for path in sorted(files):
        if path == 'SKILL.md':
            continue
        content = files[path]
        is_script = path.startswith('scripts/') and path.endswith('.py')
        declared.append({
            'path': path,
            'role': 'script' if is_script else ('asset' if path in on_demand else 'reference'),
            'load': 'turn' if is_script or path not in on_demand else 'onDemand',
            'executable': is_script,
            'size': len(content),
            'sha256': sha256(content).hexdigest(),
        })
    contract = {
        'schemaVersion': 1,
        'name': name,
        'displayName': {'zh-CN': '中文技能', 'en-US': 'English Skill'},
        'description': {'zh-CN': '中文描述', 'en-US': 'English description'},
        'version': '1.0.0',
        'license': 'MIT',
        'compatibleRuntime': ['*'],
        'dependencies': [],
        'resources': declared,
        'entry': 'SKILL.md',
        'checksums': {'SKILL.md': sha256(files['SKILL.md']).hexdigest(),
                      **{item['path']: item['sha256'] for item in declared}},
        'surface': 'selectable',
        'promptOptimization': None,
    }
    if contract_mut is not None:
        contract_mut(contract)
    files['skill.json'] = json.dumps(contract, ensure_ascii=False, sort_keys=True, indent=2).encode('utf-8')
    return files, contract


def package_zip(name, *, scripts=(), resources=None, on_demand=(), contract_mut=None):
    files, contract = package_files(name, scripts=scripts, resources=resources,
                                    on_demand=on_demand, contract_mut=contract_mut)
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for path, content in files.items():
            archive.writestr(path, content)
    return buffer.getvalue(), contract


def import_zip(client, name, *, operation_id=None, request=None, **fields):
    payload, contract = package_zip(name, **fields)
    response = client.post('/api/library/skills/import', json={
        'content': base64.b64encode(payload).decode('ascii'),
        'encoding': 'base64', 'format': 'zip',
        'operationId': operation_id or str(uuid4()), **(request or {}),
    })
    return response, contract


@pytest.fixture
def env(tmp_path, monkeypatch):
    configure_runtime()
    builtin = tmp_path / 'builtin'
    builtin.mkdir()
    monkeypatch.setattr(installation, 'builtin_skills', lambda: builtin)
    local = LocalProjects(tmp_path)
    app = create_app(local)
    client = TestClient(app, headers={'X-OpenDirector-Request': '1'})
    yield SimpleNamespace(tmp=tmp_path, builtin=builtin, local=local, app=app, client=client)
    client.close()


def make_project(tmp_path):
    configure_runtime()
    projects = CreationProjects(LocalProjects(tmp_path))
    project_id = uuid4()
    from opendirector.domain.creation.commands import parse_command
    projects.execute(parse_command(dict(
        projectId=project_id, commandId=uuid4(), type='project.create', payload={'name': 'Skill Project'},
    )))
    return project_id, project_dir(tmp_path, project_id)


def write_project_skill(root: Path, name: str, *, scripts=(), resources=None, on_demand=()):
    folder = root / name
    folder.mkdir(parents=True)
    files, contract = package_files(name, scripts=scripts, resources=resources, on_demand=on_demand)
    for path, content in files.items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return folder, contract


def test_contract_import_preview_detail_export_copy_trust_update_and_delete(env):
    package, contract = package_zip(
        'Contract-Skill',
        scripts=[('scripts/helper.py', 'print("helper")\n')],
        resources={'references/guide.md': 'Guide\n'},
    )
    preview = env.client.post('/api/library/skills/preview', json={
        'content': base64.b64encode(package).decode('ascii'), 'encoding': 'base64', 'format': 'zip'})
    assert preview.status_code == 200, preview.text
    assert preview.json()['contract'] == contract
    assert preview.json()['contractDigest'].startswith('sha256:')

    created = env.client.post('/api/library/skills/import', json={
        'content': base64.b64encode(package).decode('ascii'), 'encoding': 'base64', 'format': 'zip',
        'operationId': 'contract-create'})
    assert created.status_code == 200, created.text
    receipt = created.json()
    assert receipt['source'] == 'user' and receipt['sha256']
    assert receipt['item']['contract'] == contract
    assert receipt['item']['scripts'] == ['scripts/helper.py']
    assert receipt['item']['scriptTrust'] == 'untrusted'
    skill_id = receipt['skillId']

    listing = env.client.get('/api/library/skills', params={'source': 'user', 'layer': 'user'})
    assert listing.status_code == 200
    row = listing.json()['items'][0]
    assert row['name'] == 'Contract-Skill'
    assert row['contract'] == contract
    assert row['contractDigest'] == receipt['item']['contractDigest']
    assert row['scripts'] == ['scripts/helper.py']
    assert row['scriptTrust'] == 'untrusted'
    assert env.client.get('/api/library/skills', params={'layer': 'user'}).json()['items'][0]['id'] == skill_id

    detail = env.client.get(f'/api/library/skills/{skill_id}').json()
    assert detail['contract'] == contract
    assert detail['contractDigest'] == row['contractDigest']
    assert detail['scripts'] == ['scripts/helper.py']
    assert detail['scriptTrust'] == 'untrusted'

    exported = env.client.get(f'/api/library/skills/{skill_id}/export')
    assert exported.status_code == 200
    with zipfile.ZipFile(BytesIO(exported.content)) as archive:
        assert set(archive.namelist()) == {'SKILL.md', 'skill.json', 'scripts/helper.py', 'references/guide.md'}
        assert json.loads(archive.read('skill.json')) == contract

    copied = env.client.post(f'/api/library/skills/{skill_id}/copy', json={
        'operationId': 'contract-copy', 'name': 'contract-copy'})
    assert copied.status_code == 200, copied.text
    copy_receipt = copied.json()
    copy_id = copy_receipt['skillId']
    assert copy_receipt['item']['contract']['name'] == 'contract-copy'
    assert copy_receipt['item']['contractDigest'] != row['contractDigest']
    assert copy_receipt['item']['scriptTrust'] == 'untrusted'
    copy_detail = env.client.get(f'/api/library/skills/{copy_id}').json()
    assert copy_detail['contract']['name'] == 'contract-copy'
    assert copy_detail['scripts'] == ['scripts/helper.py']
    copy_export = env.client.get(f'/api/library/skills/{copy_id}/export')
    with zipfile.ZipFile(BytesIO(copy_export.content)) as archive:
        copied_contract = json.loads(archive.read('skill.json'))
        assert copied_contract['name'] == 'contract-copy'
        assert copied_contract['checksums']['SKILL.md'] == sha256(archive.read('SKILL.md')).hexdigest()

    trust = env.client.post(f'/api/library/skills/{skill_id}/trust', json={
        'operationId': 'contract-trust', 'expectedVersion': 1,
        'documentFingerprint': detail['documentFingerprint']})
    assert trust.status_code == 200, trust.text
    assert trust.json()['action'] == 'trust'
    assert trust.json()['item']['scriptTrust'] == 'confirmed'
    replay = env.client.post(f'/api/library/skills/{skill_id}/trust', json={
        'operationId': 'contract-trust', 'expectedVersion': 1,
        'documentFingerprint': detail['documentFingerprint']})
    assert replay.status_code == 200 and replay.json() == trust.json()
    conflict = env.client.post(f'/api/library/skills/{skill_id}/trust', json={
        'operationId': 'contract-trust', 'expectedVersion': 2,
        'documentFingerprint': detail['documentFingerprint']})
    assert conflict.status_code == 409 and conflict.json()['code'] == 'skill_operation_conflict'
    assert env.client.get(f'/api/library/skills/{skill_id}').json()['scriptTrust'] == 'confirmed'

    updated_package, _ = package_zip('Contract-Skill', resources={'references/guide.md': 'Guide v2\n'})
    updated = env.client.post('/api/library/skills/import', json={
        'content': base64.b64encode(updated_package).decode('ascii'), 'encoding': 'base64', 'format': 'zip',
        'operationId': 'contract-update', 'skillId': skill_id, 'expectedVersion': 1})
    assert updated.status_code == 200, updated.text
    assert updated.json()['version'] == 2
    assert updated.json()['item']['scriptTrust'] == 'untrusted'
    assert env.client.get(f'/api/library/skills/{skill_id}').json()['scriptTrust'] == 'untrusted'

    no_trust = env.client.post(f'/api/library/skills/{skill_id}/trust', json={
        'operationId': 'contract-trust-2', 'expectedVersion': 2,
        'documentFingerprint': updated.json()['item']['documentFingerprint']})
    assert no_trust.status_code == 409 and no_trust.json()['code'] == 'skill_trust_not_required'

    trust_copy = env.client.post(f'/api/library/skills/{copy_id}/trust', json={
        'operationId': 'contract-trust-copy', 'expectedVersion': 1,
        'documentFingerprint': copy_detail['documentFingerprint']})
    assert trust_copy.status_code == 200 and trust_copy.json()['item']['scriptTrust'] == 'confirmed'

    deleted = env.client.request('DELETE', f'/api/library/skills/{skill_id}', json={
        'operationId': 'contract-delete', 'expectedVersion': 2})
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()['state'] == 'deleted'
    old = env.client.get(f'/api/library/skills/{skill_id}', params={'version': 1})
    assert old.status_code == 200 and old.json()['state'] == 'deleted'
    index = json.loads((env.tmp / '.opendirector' / 'skill-library' / 'index.json').read_text(encoding='utf-8'))
    assert f'user:{skill_id}' not in index['trust']
    restored = env.client.post('/api/library/skills/import', json={
        'content': base64.b64encode(package).decode('ascii'), 'encoding': 'base64', 'format': 'zip',
        'operationId': 'contract-readd'})
    assert restored.status_code == 200, restored.text
    assert restored.json()['skillId'] != skill_id


def test_mixed_case_same_name_conflicts_and_explicit_update(env):
    first, _ = import_zip(env.client, 'Case-Skill')
    assert first.status_code == 200, first.text
    skill_id = first.json()['skillId']
    duplicate, _ = import_zip(env.client, 'case-skill')
    assert (duplicate.status_code, duplicate.json()['code']) == (409, 'skill_name_conflict')
    updated, _ = import_zip(env.client, 'case-skill', request={
        'skillId': skill_id, 'expectedVersion': 1})
    assert updated.status_code == 200, updated.text
    assert updated.json()['item']['name'] == 'case-skill'
    stale, _ = import_zip(env.client, 'case-skill', request={
        'skillId': skill_id, 'expectedVersion': 1})
    assert (stale.status_code, stale.json()['code']) == (409, 'skill_version_conflict')


def test_contract_validation_errors_are_specific_bilingual_and_do_not_echo_upload(env):
    marker = 'SENSITIVE_UPLOAD_MARKER_123'
    cases = []
    def add_case(label, mutate):
        cases.append((label, package_zip('bad-skill', contract_mut=mutate)[0]))

    add_case('unknown-field', lambda c: c.update(extra=marker))
    add_case('wrong-name', lambda c: c.update(name='other-skill'))
    add_case('bad-display-name', lambda c: c['displayName'].pop('zh-CN'))
    add_case('bad-version', lambda c: c.update(version='v1'))
    add_case('bad-version-prerelease', lambda c: c.update(version='1.0.0-..'))
    add_case('bad-version-leading-zero', lambda c: c.update(version='01.0.0'))
    add_case('bool-schema-version', lambda c: c.update(schemaVersion=True))
    add_case('float-schema-version', lambda c: c.update(schemaVersion=1.0))
    add_case('bad-runtime', lambda c: c.update(compatibleRuntime=['*', 'pi']))
    add_case('self-dependency', lambda c: c.update(dependencies=['bad-skill']))
    cases.append(('casefold-self-dependency', package_zip(
        'Case-Dep', contract_mut=lambda c: c.update(dependencies=['case-dep']))[0]))
    add_case('bad-resource-path', lambda c: c.update(resources=[{
        'path': '../escape.md', 'role': 'reference', 'load': 'turn', 'executable': False,
        'size': 1, 'sha256': '0' * 64}]))
    add_case('undeclared-resource', lambda c: c.update(resources=[{
        'path': 'references/missing.md', 'role': 'reference', 'load': 'turn', 'executable': False,
        'size': 1, 'sha256': '0' * 64}]))
    add_case('bad-checksum', lambda c: c['checksums'].update({'SKILL.md': '0' * 64}))
    add_case('missing-checksum', lambda c: c['checksums'].pop('SKILL.md'))
    add_case('on-demand-identity', lambda c: c.update(resources=[{
        'path': 'SKILL.md', 'role': 'reference', 'load': 'onDemand', 'executable': False,
        'size': 1, 'sha256': '0' * 64}]))
    add_case('script-role', lambda c: c.update(resources=[{
        'path': 'references/a.md', 'role': 'script', 'load': 'turn', 'executable': True,
        'size': 1, 'sha256': '0' * 64}]))
    def non_executable_script(contract):
        for resource in contract['resources']:
            if resource['path'] == 'scripts/helper.py':
                resource.update(role='example', executable=False)
    cases.append(('non-executable-script', package_zip(
        'bad-skill', scripts=[('scripts/helper.py', 'print("example")\n')],
        contract_mut=non_executable_script)[0]))
    add_case('bad-prompt-optimization', lambda c: c.update(promptOptimization={
        'kind': 'image', 'profiles': ['', '']}))

    for label, payload in cases:
        response = env.client.post('/api/library/skills/import', json={
            'content': base64.b64encode(payload).decode('ascii'), 'encoding': 'base64',
            'format': 'zip', 'operationId': f'bad-{label}'})
        assert response.status_code == 422, (label, response.status_code, response.text)
        assert response.json()['code'] == 'skill_contract_invalid', label
        assert marker not in response.text
        assert response.headers['cache-control'] == 'no-store'

    malformed = zipfile_bytes({'SKILL.md': text_doc('bad-json'),
                               'skill.json': '{' + marker + '}'})
    response = env.client.post('/api/library/skills/import', json={
        'content': base64.b64encode(malformed).decode('ascii'), 'encoding': 'base64',
        'format': 'zip', 'operationId': 'bad-json'})
    assert (response.status_code, response.json()['code']) == (422, 'skill_contract_invalid')
    assert marker not in response.text
    duplicate = zipfile_bytes({'SKILL.md': text_doc('bad-dup'),
                               'skill.json': '{"name": "bad-dup", "name": "bad-dup"}'})
    response = env.client.post('/api/library/skills/import', json={
        'content': base64.b64encode(duplicate).decode('ascii'), 'encoding': 'base64',
        'format': 'zip', 'operationId': 'bad-dup'})
    assert (response.status_code, response.json()['code']) == (422, 'skill_contract_invalid')

    too_large = zipfile_bytes({'SKILL.md': text_doc('big-contract'),
                               'skill.json': json.dumps({'x': 'y' * (16 * 1024)})})
    response = env.client.post('/api/library/skills/import', json={
        'content': base64.b64encode(too_large).decode('ascii'), 'encoding': 'base64',
        'format': 'zip', 'operationId': 'big-contract'})
    assert (response.status_code, response.json()['code']) == (413, 'skill_too_large')

    english = env.client.post('/api/library/skills/import',
        json={'content': base64.b64encode(cases[0][1]).decode('ascii'), 'encoding': 'base64',
              'format': 'zip', 'operationId': 'bilingual-en'},
        headers={'Accept-Language': 'en-US'})
    assert english.status_code == 422
    assert english.json()['detail'] == SKILL_ENGLISH['skill_contract_invalid']
    chinese = env.client.post('/api/library/skills/import',
        json={'content': base64.b64encode(cases[0][1]).decode('ascii'), 'encoding': 'base64',
              'format': 'zip', 'operationId': 'bilingual-zh'},
        headers={'Accept-Language': 'zh-CN'})
    assert chinese.status_code == 422 and '技能包契约无效' in chinese.json()['detail']


def zipfile_bytes(files):
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for path, content in files.items():
            archive.writestr(path, content)
    return buffer.getvalue()


def test_readonly_contract_trust_and_invalid_sidecar_isolation(env):
    project_id, directory = make_project(env.tmp)
    project_root = directory / '.opendirector' / 'skills'
    folder, contract = write_project_skill(
        project_root, 'Project-Contract', scripts=[('scripts/run.py', 'print(1)\n')])
    invalid_folder, _ = write_project_skill(project_root, 'Broken-Contract')
    (invalid_folder / 'skill.json').write_text('{"schemaVersion": 1, "name": "Broken-Contract"}', encoding='utf-8')

    listing = env.client.get('/api/library/skills', params={
        'source': 'project', 'projectId': str(project_id), 'layer': 'project'})
    assert listing.status_code == 200, listing.text
    rows = listing.json()['items']
    assert [row['name'] for row in rows] == ['Project-Contract']
    row = rows[0]
    assert row['contract'] == contract
    assert row['scripts'] == ['scripts/run.py']
    assert row['scriptTrust'] == 'untrusted'
    detail = env.client.get(f"/api/library/skills/{row['id']}", params={'projectId': str(project_id)})
    assert detail.status_code == 200 and detail.json()['scriptTrust'] == 'untrusted'
    trusted = env.client.post(f"/api/library/skills/{row['id']}/trust", json={
        'operationId': 'project-trust', 'expectedVersion': 1, 'projectId': str(project_id),
        'documentFingerprint': row['documentFingerprint']})
    assert trusted.status_code == 200, trusted.text
    assert trusted.json()['item']['scriptTrust'] == 'confirmed'
    assert trusted.json()['source'] == 'project'
    assert env.client.get(f"/api/library/skills/{row['id']}",
                          params={'projectId': str(project_id)}).json()['scriptTrust'] == 'confirmed'

    updated_files, _ = package_files(
        'Project-Contract', scripts=[('scripts/run.py', 'print(2)\n')])
    for path, content in updated_files.items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    changed = env.client.get('/api/library/skills', params={
        'source': 'project', 'projectId': str(project_id), 'layer': 'project'}).json()['items'][0]
    assert changed['scriptTrust'] == 'untrusted'
    assert changed['version'] == 1

    workspace = env.tmp / '.opendirector' / 'skills'
    write_project_skill(workspace, 'Workspace-Contract', resources={'references/a.md': 'A\n'})
    layers = env.client.get('/api/library/skills', params={
        'source': 'project', 'projectId': str(project_id), 'layer': 'workspace'}).json()['items']
    assert [item['name'] for item in layers] == ['Workspace-Contract']
    no_script_trust = env.client.post(f"/api/library/skills/{layers[0]['id']}/trust", json={
        'operationId': 'workspace-trust', 'expectedVersion': 1,
        'documentFingerprint': layers[0]['documentFingerprint']})
    assert (no_script_trust.status_code, no_script_trust.json()['code']) == (
        409, 'skill_trust_not_required')

    write_project_skill(env.builtin, 'Builtin-Contract', scripts=[('scripts/run.py', 'print(1)\n')])
    builtin = env.client.get('/api/library/skills', params={'source': 'builtin'}).json()['items'][0]
    assert builtin['scriptTrust'] == 'builtin'
    builtin_trust = env.client.post(f"/api/library/skills/{builtin['id']}/trust", json={
        'operationId': 'builtin-trust', 'expectedVersion': 1,
        'documentFingerprint': builtin['documentFingerprint']})
    assert (builtin_trust.status_code, builtin_trust.json()['code']) == (409, 'skill_trust_not_required')
    assert env.client.get('/api/library/skills', params={'layer': 'invalid'}).status_code == 422


def test_v1_index_is_normalized_and_rewritten_as_v2(env):
    response = env.client.post('/api/library/skills/import', json={
        'content': text_doc('legacy-index'), 'operationId': 'legacy-create'})
    assert response.status_code == 200, response.text
    skill_id = response.json()['skillId']
    index_path = env.tmp / '.opendirector' / 'skill-library' / 'index.json'
    modern = json.loads(index_path.read_text(encoding='utf-8'))
    v1 = {
        'version': 1,
        'revision': modern['revision'],
        'entries': modern['entries'],
        'operations': {},
    }
    for key, operation in modern['operations'].items():
        receipt = {k: v for k, v in operation['response'].items() if k not in {'source', 'sha256'}}
        receipt['item'] = {k: v for k, v in receipt['item'].items()
                           if k not in {'contract', 'contractDigest', 'scripts', 'scriptTrust'}}
        generated = dict(operation)
        generated['response'] = receipt
        v1['operations'][key] = generated
    index_path.write_text(json.dumps(v1, ensure_ascii=False), encoding='utf-8')
    service = SkillLibrary(CreationProjects(env.local))
    items = service.list(source='user').items
    assert [item.name for item in items] == ['legacy-index']
    assert items[0].contract is None and items[0].scripts == ()
    assert items[0].scriptTrust == 'untrusted'
    detail = service.get(skill_id)
    assert detail.contract is None and detail.scripts == () and detail.scriptTrust == 'untrusted'
    updated = env.client.post('/api/library/skills/import', json={
        'content': text_doc('legacy-index', body='Updated.\n'),
        'operationId': 'legacy-update', 'skillId': skill_id, 'expectedVersion': 1})
    assert updated.status_code == 200, updated.text
    written = json.loads(index_path.read_text(encoding='utf-8'))
    assert written['version'] == 2 and written['trust'] == {}
    replayed_list = env.client.get('/api/library/skills', params={'source': 'user'})
    assert replayed_list.status_code == 200


def test_library_discovery_and_resolution_integrate_contract_trust_and_on_demand(env):
    import asyncio
    from opendirector.agent.skill_resources import helper_script, present
    from opendirector.agent.skill_snapshot import (
        load_skill_snapshot, prepare_skills, write_skill_snapshot,
    )
    from opendirector.agent.skills import resolve_skill_entries, skills as discover

    project_id, directory = make_project(env.tmp)
    response, contract = import_zip(
        env.client, 'integrated-contract',
        scripts=[('scripts/run.py', 'print("ok")\n')],
        resources={'references/guide.md': 'Guide\n', 'assets/big.json': '{"v": "' + 'y' * 5000 + '"}'},
        on_demand=('assets/big.json',),
    )
    assert response.status_code == 200, response.text
    skill_id = response.json()['skillId']
    catalog = asyncio.run(discover(env.local.repository, directory, project_id))
    row = next(item for item in catalog if item['name'] == 'integrated-contract')
    assert row['contract'] == contract
    assert row['scripts'] == ['scripts/run.py'] and row['scriptTrust'] == 'untrusted'
    entries = list(resolve_skill_entries(
        env.local.repository, directory, project_id, catalog, ['integrated-contract']))
    assert len(entries) == 1 and entries[0]['onDemandPaths'] == ['assets/big.json']
    ref = write_skill_snapshot(env.tmp / 'turns', entries)
    assert len(ref['skills']) == 1
    loaded = load_skill_snapshot(env.tmp / 'turns', ref)
    work = env.tmp / 'work'
    prepare_skills(work, loaded)
    assert not (work / '.agents/skills/integrated-contract/scripts/run.py').exists()
    assert not (work / '.agents/skills/integrated-contract/assets/big.json').exists()
    manifest = present(loaded, 'integrated-contract')
    assert manifest['scriptTrust'] == 'untrusted' and manifest['scripts'] == []
    assert present(loaded, 'integrated-contract', 'assets/big.json')['content'].startswith('{"v": "')
    blobs = list((env.tmp / 'turns/agent-runs/skill-snapshots/blobs').glob('*.json'))
    assert len(blobs) == 2
    turn_blob = next(path for path in blobs
                     if 'assets/big.json' not in path.read_text(encoding='utf-8'))
    assert 'yyyyyyyy' not in turn_blob.read_text(encoding='utf-8')

    trust = env.client.post(f'/api/library/skills/{skill_id}/trust', json={
        'operationId': 'integrated-trust', 'expectedVersion': 1,
        'documentFingerprint': response.json()['item']['documentFingerprint']})
    assert trust.status_code == 200 and trust.json()['item']['scriptTrust'] == 'confirmed'
    catalog = asyncio.run(discover(env.local.repository, directory, project_id))
    entries = list(resolve_skill_entries(
        env.local.repository, directory, project_id, catalog, ['integrated-contract']))
    assert entries[0]['scriptTrust'] == 'confirmed' and entries[0]['scriptApproval']
    ref = write_skill_snapshot(env.tmp / 'turns', entries)
    loaded = load_skill_snapshot(env.tmp / 'turns', ref)
    prepare_skills(env.tmp / 'work', loaded)
    helper = helper_script(loaded, 'integrated-contract', 'scripts/run.py')
    assert helper != env.tmp / 'work/.agents/skills/integrated-contract/scripts/run.py'
    assert helper.read_text(encoding='utf-8') == 'print("ok")\n'


def test_v1_index_entry_with_invalid_legacy_sidecar_lists_gets_and_deletes(env):
    from opendirector.application.library.skill_library import _document_fingerprint
    from opendirector.infrastructure.skill_library_store import SkillLibraryStore

    response = env.client.post('/api/library/skills/import', json={
        'content': text_doc('legacy-sidecar'), 'operationId': 'legacy-sidecar-create'})
    assert response.status_code == 200, response.text
    skill_id = response.json()['skillId']
    index_path = env.tmp / '.opendirector' / 'skill-library' / 'index.json'
    modern = json.loads(index_path.read_text(encoding='utf-8'))
    entry = modern['entries'][skill_id]
    version = entry['versions'][0]
    sidecar = b'{"schemaVersion": 1, "name": "arbitrary legacy resource"}'
    store = SkillLibraryStore(env.tmp / '.opendirector')
    store.put_blob(sidecar)
    version['resources'] = [*version['resources'], {
        'path': 'skill.json', 'digest': sha256(sidecar).hexdigest(), 'size': len(sidecar),
    }]
    version['documentFingerprint'] = _document_fingerprint({
        'SKILL.md': version['document'].encode('utf-8'), 'skill.json': sidecar,
    })
    v1 = {
        'version': 1,
        'revision': modern['revision'],
        'entries': modern['entries'],
        'operations': {},
    }
    for key, operation in modern['operations'].items():
        receipt = {k: v for k, v in operation['response'].items() if k not in {'source', 'sha256'}}
        receipt['item'] = {k: v for k, v in receipt['item'].items()
                           if k not in {'contract', 'contractDigest', 'scripts', 'scriptTrust'}}
        generated = dict(operation)
        generated['response'] = receipt
        v1['operations'][key] = generated
    index_path.write_text(json.dumps(v1, ensure_ascii=False), encoding='utf-8')
    service = SkillLibrary(CreationProjects(env.local))
    items = service.list(source='user').items
    assert [item.name for item in items] == ['legacy-sidecar']
    assert items[0].contract is None and items[0].scripts == ()
    detail = service.get(skill_id)
    assert detail.contract is None and detail.scripts == ()
    assert {item.path for item in detail.resources} == {'skill.json'}
    deleted = env.client.request('DELETE', f'/api/library/skills/{skill_id}', json={
        'operationId': 'legacy-sidecar-delete', 'expectedVersion': 1})
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()['state'] == 'deleted'
    written = json.loads(index_path.read_text(encoding='utf-8'))
    assert written['version'] == 2


@pytest.mark.parametrize('entries,operations', [
    ([], {}), ({}, []), ({}, None), ({}, 'operations'),
])
def test_index_rejects_malformed_v1_root_collections_without_overwrite(env, entries, operations):
    index_path = env.tmp / '.opendirector' / 'skill-library' / 'index.json'
    index_path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps({
        'version': 1, 'revision': 1, 'entries': entries, 'operations': operations,
    }).encode('utf-8')
    index_path.write_bytes(raw)
    service = SkillLibrary(CreationProjects(env.local))
    with pytest.raises(ProjectError) as caught:
        service.list(source='user')
    assert caught.value.code == 'skill_storage_corrupt'
    assert index_path.read_bytes() == raw


@pytest.mark.parametrize('bad_version', [True, 1.0])
def test_index_rejects_non_integer_v1_version_without_overwrite(env, bad_version):
    response = env.client.post('/api/library/skills/import', json={
        'content': text_doc('version-shape'), 'operationId': 'version-shape-create'})
    assert response.status_code == 200, response.text
    index_path = env.tmp / '.opendirector' / 'skill-library' / 'index.json'
    modern = json.loads(index_path.read_text(encoding='utf-8'))
    v1 = {
        'version': bad_version,
        'revision': modern['revision'],
        'entries': modern['entries'],
        'operations': {},
    }
    for key, operation in modern['operations'].items():
        receipt = {k: v for k, v in operation['response'].items() if k not in {'source', 'sha256'}}
        receipt['item'] = {k: v for k, v in receipt['item'].items()
                           if k not in {'contract', 'contractDigest', 'scripts', 'scriptTrust'}}
        generated = dict(operation)
        generated['response'] = receipt
        v1['operations'][key] = generated
    raw = json.dumps(v1, ensure_ascii=False).encode('utf-8')
    index_path.write_bytes(raw)
    service = SkillLibrary(CreationProjects(env.local))
    with pytest.raises(ProjectError) as caught:
        service.list(source='user')
    assert caught.value.code == 'skill_storage_corrupt'
    assert index_path.read_bytes() == raw


def test_readonly_sidecar_validation_defers_off_page_resource_reads(env, monkeypatch):
    project_id, directory = make_project(env.tmp)
    root = directory / '.opendirector' / 'skills'
    payload = json.dumps({'payload': 'z' * (32 * 1024)})
    for name in ('side-a', 'side-b', 'side-c', 'side-d'):
        write_project_skill(root, name, resources={'assets/large.json': payload})
    service = SkillLibrary(CreationProjects(env.local))
    reads = {}
    original_read = Path.read_bytes

    def recording_read(self):
        data = original_read(self)
        reads[self] = reads.get(self, 0) + len(data)
        return data

    monkeypatch.setattr(Path, 'read_bytes', recording_read)
    listing = service.list(source='project', project_id=project_id, limit=2)
    assert [item.name for item in listing.items] == ['side-a', 'side-b']
    assert listing.nextCursor is not None
    for name in ('side-a', 'side-b'):
        folder = root / name
        assert folder / 'SKILL.md' in reads and folder / 'skill.json' in reads
        assert folder / 'assets' / 'large.json' in reads
    for name in ('side-c', 'side-d'):
        folder = root / name
        assert folder / 'SKILL.md' in reads and folder / 'skill.json' in reads
        assert folder / 'assets' / 'large.json' not in reads
    for item in listing.items:
        assert item.contract is not None
        assert item.contractDigest is not None and item.contractDigest.startswith('sha256:')
    page = listing.items[0]
    detail = service.get(page.id, project_id=project_id)
    assert detail.contract == page.contract
    assert detail.documentFingerprint == page.documentFingerprint

def test_readonly_page_checksum_mismatch_is_isolated(env):
    project_id, directory = make_project(env.tmp)
    root = directory / '.opendirector' / 'skills'
    write_project_skill(root, 'good-skill', resources={'references/guide.md': 'Guide\n'})
    bad_root, _ = write_project_skill(root, 'bad-skill', resources={'references/guide.md': 'Guide\n'})
    service = SkillLibrary(CreationProjects(env.local))
    listing = service.list(source='project', project_id=project_id)
    assert sorted(item.name for item in listing.items) == ['bad-skill', 'good-skill']
    bad = next(item for item in listing.items if item.name == 'bad-skill')
    (bad_root / 'references' / 'guide.md').write_text('Tampered\n', encoding='utf-8')
    after = service.list(source='project', project_id=project_id)
    assert [item.name for item in after.items] == ['good-skill']
    with pytest.raises(ProjectError) as error:
        service.get(bad.id, project_id=project_id)
    assert (error.value.status, error.value.code) == (422, 'skill_contract_invalid')


def test_readonly_checksum_mismatch_does_not_shadow_lower_layer(env):
    project_id, directory = make_project(env.tmp)
    project_root = directory / '.opendirector' / 'skills'
    bad_root, _ = write_project_skill(
        project_root, 'shared-name', resources={'references/guide.md': 'Guide\n'})
    workspace_root = env.tmp / '.opendirector' / 'skills'
    write_project_skill(
        workspace_root, 'shared-name', resources={'references/guide.md': 'Workspace\n'})
    service = SkillLibrary(CreationProjects(env.local))
    initial = service.list(source='project', project_id=project_id)
    assert [item.name for item in initial.items] == ['shared-name']
    assert initial.items[0].layer == 'project'
    bad_id = initial.items[0].id
    (bad_root / 'references' / 'guide.md').write_text('Tampered\n', encoding='utf-8')
    listing = service.list(source='project', project_id=project_id)
    assert [item.name for item in listing.items] == ['shared-name']
    item = listing.items[0]
    assert item.layer == 'workspace' and item.source == 'project'
    assert item.id != bad_id
    assert item.shadowedSources == () and item.shadowedLayers == ()
    with pytest.raises(ProjectError) as error:
        service.get(bad_id, project_id=project_id)
    assert (error.value.status, error.value.code) == (422, 'skill_contract_invalid')


def test_shadow_info_ignores_deferred_checksum_mismatch(env):
    project_id, directory = make_project(env.tmp)
    project_root = directory / '.opendirector' / 'skills'
    write_project_skill(
        project_root, 'visible-name', resources={'references/guide.md': 'Guide\n'})
    workspace_root = env.tmp / '.opendirector' / 'skills'
    workspace_skill, _ = write_project_skill(
        workspace_root, 'visible-name', resources={'references/guide.md': 'Workspace\n'})
    service = SkillLibrary(CreationProjects(env.local))
    item = next(item for item in service.list(source='project', project_id=project_id).items
                if item.name == 'visible-name')
    assert item.layer == 'project'
    assert item.shadowedSources == ('project',) and item.shadowedLayers == ('workspace',)
    (workspace_skill / 'references/guide.md').write_text('Tampered\n', encoding='utf-8')
    detail = service.get(item.id, project_id=project_id)
    assert detail.shadowedSources == () and detail.shadowedLayers == ()
    listed = next(item for item in service.list(source='project', project_id=project_id).items
                  if item.name == 'visible-name')
    assert listed.shadowedSources == () and listed.shadowedLayers == ()


def test_shadow_info_ignores_invalid_readonly_sidecar(env):
    created = env.client.post('/api/library/skills/import', json={
        'content': text_doc('shadowed-user'), 'operationId': 'shadowed-user-create'})
    assert created.status_code == 200, created.text
    skill_id = created.json()['skillId']
    builtin_root = env.builtin
    folder, _ = write_project_skill(builtin_root, 'shadowed-user')
    (folder / 'skill.json').write_text(
        '{"schemaVersion": 1, "name": "shadowed-user"}', encoding='utf-8')
    detail = env.client.get(f'/api/library/skills/{skill_id}').json()
    assert detail['shadowedSources'] == [] and detail['shadowedLayers'] == []


def test_copy_rejects_contract_that_becomes_self_dependency(env):
    created, _ = import_zip(
        env.client, 'dep-owner',
        contract_mut=lambda contract: contract.update(dependencies=['copy-target']),
    )
    assert created.status_code == 200, created.text
    skill_id = created.json()['skillId']
    copied = env.client.post(f'/api/library/skills/{skill_id}/copy', json={
        'operationId': 'self-dep-copy', 'name': 'copy-target'})
    assert (copied.status_code, copied.json()['code']) == (422, 'skill_contract_invalid')
    detail = env.client.get(f'/api/library/skills/{skill_id}').json()
    assert detail['contract']['name'] == 'dep-owner'


def test_corrupted_stored_user_sidecar_is_not_trusted_and_fails_detail(env):
    import asyncio
    from opendirector.agent.skill_resources import present
    from opendirector.agent.skill_snapshot import (
        load_skill_snapshot, prepare_skills, write_skill_snapshot,
    )
    from opendirector.agent.skills import resolve_skill_entries, skills as discover
    from opendirector.application.library.skill_library import _document_fingerprint
    from opendirector.infrastructure.skill_library_store import SkillLibraryStore

    project_id, directory = make_project(env.tmp)
    created, _ = import_zip(
        env.client, 'Corrupt-User',
        scripts=[('scripts/run.py', 'print("run")\n')],
        resources={'references/guide.md': 'Guide\n'},
    )
    assert created.status_code == 200, created.text
    skill_id = created.json()['skillId']
    store = SkillLibraryStore(env.tmp / '.opendirector')
    index_path = env.tmp / '.opendirector' / 'skill-library' / 'index.json'
    modern = json.loads(index_path.read_text(encoding='utf-8'))
    version = modern['entries'][skill_id]['versions'][0]
    sidecar = next(item for item in version['resources'] if item['path'] == 'skill.json')
    changed = json.loads(store.read_blob(sidecar['digest']).decode('utf-8'))
    changed['checksums']['SKILL.md'] = '0' * 64
    data = json.dumps(changed, ensure_ascii=False, sort_keys=True).encode('utf-8')
    store.put_blob(data)
    sidecar['digest'] = sha256(data).hexdigest()
    sidecar['size'] = len(data)
    files = {'SKILL.md': store.read_blob(version['document'])}
    for resource in version['resources']:
        files[resource['path']] = store.read_blob(resource['digest'])
    version['documentFingerprint'] = _document_fingerprint(files)
    index_path.write_text(json.dumps(modern, ensure_ascii=False), encoding='utf-8')
    service = SkillLibrary(CreationProjects(env.local))
    items = service.list(source='user').items
    assert [item.name for item in items] == ['Corrupt-User']
    assert items[0].contract is not None and items[0].scripts == ('scripts/run.py',)
    detail = service.get(skill_id)
    assert detail.contract is None and detail.scripts == ()
    trusted = env.client.post(f'/api/library/skills/{skill_id}/trust', json={
        'operationId': 'corrupt-trust', 'expectedVersion': 1,
        'documentFingerprint': detail.documentFingerprint})
    assert (trusted.status_code, trusted.json()['code']) == (422, 'skill_contract_invalid')
    assert service.get(skill_id).scriptTrust == 'untrusted'
    catalog = asyncio.run(discover(env.local.repository, directory, project_id))
    entries = list(resolve_skill_entries(
        env.local.repository, directory, project_id, catalog, ['Corrupt-User']))
    assert len(entries) == 1
    assert entries[0]['contractDigest'] is None and entries[0]['scripts'] == []
    assert entries[0]['scriptTrust'] == 'untrusted'
    ref = write_skill_snapshot(env.tmp / 'turns', entries)
    loaded = load_skill_snapshot(env.tmp / 'turns', ref)
    assert loaded[0]['contractDigest'] is None
    assert loaded[0]['scripts'] == [] and loaded[0]['scriptTrust'] == 'untrusted'
    assert present(loaded, 'Corrupt-User')['scripts'] == []
    with pytest.raises(ProjectError) as read:
        present(loaded, 'Corrupt-User', 'scripts/run.py')
    assert (read.value.status, read.value.code) == (403, 'skill_script_untrusted')
    prepare_skills(env.tmp / 'work', loaded)
    root = env.tmp / 'work/.agents/skills/Corrupt-User'
    assert not (root / 'scripts/run.py').exists()
    assert (root / 'skill.json').is_file()


def test_script_packages_require_valid_contract_and_classify_mixed_case_scripts(env):
    import asyncio
    from opendirector.agent.skill_resources import helper_script, present
    from opendirector.agent.skill_snapshot import load_skill_snapshot, prepare_skills, write_skill_snapshot
    from opendirector.agent.skills import resolve_skill_entries, skills as discover
    import stat

    no_sidecar = zipfile_bytes({
        'SKILL.md': text_doc('No-Sidecar'),
        'scripts/Hack.PY': 'print("hack")\n',
    })
    preview = env.client.post('/api/library/skills/preview', json={
        'content': base64.b64encode(no_sidecar).decode('ascii'),
        'encoding': 'base64', 'format': 'zip'})
    assert (preview.status_code, preview.json()['code']) == (422, 'skill_contract_invalid')
    imported = env.client.post('/api/library/skills/import', json={
        'content': base64.b64encode(no_sidecar).decode('ascii'),
        'encoding': 'base64', 'format': 'zip', 'operationId': 'no-sidecar-import'})
    assert (imported.status_code, imported.json()['code']) == (422, 'skill_contract_invalid')

    mixed_reference, _ = package_zip('Mixed-Reference', scripts=[('scripts/Hack.PY', 'print(1)\n')])
    rejected = env.client.post('/api/library/skills/import', json={
        'content': base64.b64encode(mixed_reference).decode('ascii'),
        'encoding': 'base64', 'format': 'zip', 'operationId': 'mixed-reference-import'})
    assert (rejected.status_code, rejected.json()['code']) == (422, 'skill_contract_invalid')

    def as_executable(contract):
        next(item for item in contract['resources']
             if item['path'] == 'scripts/Hack.PY').update(role='script', executable=True)

    mixed_executable, _ = package_zip(
        'Mixed-Executable', scripts=[('scripts/Hack.PY', 'print("mixed-ok")\n')],
        contract_mut=as_executable)
    created = env.client.post('/api/library/skills/import', json={
        'content': base64.b64encode(mixed_executable).decode('ascii'),
        'encoding': 'base64', 'format': 'zip', 'operationId': 'mixed-execute-import'})
    assert created.status_code == 200, created.text
    receipt = created.json()
    assert receipt['item']['scripts'] == ['scripts/Hack.PY']
    assert receipt['item']['scriptTrust'] == 'untrusted'

    project_id, directory = make_project(env.tmp)
    catalog = asyncio.run(discover(env.local.repository, directory, project_id))
    entries = list(resolve_skill_entries(
        env.local.repository, directory, project_id, catalog, ['Mixed-Executable']))
    ref = write_skill_snapshot(env.tmp / 'mixed-turns', entries)
    loaded = load_skill_snapshot(env.tmp / 'mixed-turns', ref)
    manifest = present(loaded, 'Mixed-Executable')
    assert manifest['scripts'] == [] and manifest['scriptTrust'] == 'untrusted'
    with pytest.raises(ProjectError) as blocked:
        present(loaded, 'Mixed-Executable', 'scripts/Hack.PY')
    assert (blocked.value.status, blocked.value.code) == (403, 'skill_script_untrusted')
    prepare_skills(env.tmp / 'mixed-work', loaded)
    root = env.tmp / 'mixed-work/.agents/skills/Mixed-Executable'
    assert not (root / 'scripts/Hack.PY').exists()
    assert (root / 'SKILL.md').is_file()

    trust = env.client.post(f"/api/library/skills/{receipt['skillId']}/trust", json={
        'operationId': 'mixed-trust', 'expectedVersion': 1,
        'documentFingerprint': receipt['item']['documentFingerprint']})
    assert trust.status_code == 200, trust.text
    assert trust.json()['item']['scriptTrust'] == 'confirmed'
    catalog = asyncio.run(discover(env.local.repository, directory, project_id))
    entries = list(resolve_skill_entries(
        env.local.repository, directory, project_id, catalog, ['Mixed-Executable']))
    ref = write_skill_snapshot(env.tmp / 'mixed-turns', entries)
    loaded = load_skill_snapshot(env.tmp / 'mixed-turns', ref)
    assert present(loaded, 'Mixed-Executable')['scripts'] == ['scripts/Hack.PY']
    assert present(loaded, 'Mixed-Executable', 'scripts/Hack.PY')['content'] == 'print("mixed-ok")\n'
    prepare_skills(env.tmp / 'mixed-work', loaded)
    script = env.tmp / 'mixed-work/.agents/skills/Mixed-Executable/scripts/Hack.PY'
    assert script.is_file() and stat.S_IMODE(script.stat().st_mode) == 0o500
    helper = helper_script(loaded, 'Mixed-Executable', 'scripts/Hack.PY')
    assert helper != script and helper.read_bytes() == script.read_bytes()
    assert script.stat().st_mode & 0o077 == 0


def test_trust_requires_reviewed_fingerprint_and_rejects_swapped_packages(env):
    created, _ = import_zip(
        env.client, 'Fingerprint-User', scripts=[('scripts/run.py', 'print("user")\n')])
    assert created.status_code == 200, created.text
    skill_id = created.json()['skillId']
    detail = env.client.get(f'/api/library/skills/{skill_id}').json()
    missing = env.client.post(f'/api/library/skills/{skill_id}/trust', json={
        'operationId': 'missing-fingerprint', 'expectedVersion': 1})
    assert (missing.status_code, missing.json()['code']) == (422, 'invalid_input')
    wrong = 'sha256:' + '0' * 64
    conflict = env.client.post(f'/api/library/skills/{skill_id}/trust', json={
        'operationId': 'wrong-fingerprint', 'expectedVersion': 1,
        'documentFingerprint': wrong})
    assert (conflict.status_code, conflict.json()['code']) == (409, 'skill_version_conflict')
    assert env.client.get(f'/api/library/skills/{skill_id}').json()['scriptTrust'] == 'untrusted'
    trusted = env.client.post(f'/api/library/skills/{skill_id}/trust', json={
        'operationId': 'correct-fingerprint', 'expectedVersion': 1,
        'documentFingerprint': detail['documentFingerprint']})
    assert trusted.status_code == 200, trusted.text
    replay_changed = env.client.post(f'/api/library/skills/{skill_id}/trust', json={
        'operationId': 'correct-fingerprint', 'expectedVersion': 1,
        'documentFingerprint': wrong})
    assert replay_changed.status_code == 409
    assert replay_changed.json()['code'] == 'skill_operation_conflict'

    project_id, directory = make_project(env.tmp)
    layers = [
        ('project', directory / '.opendirector' / 'skills', str(project_id)),
        ('workspace', env.tmp / '.opendirector' / 'skills', None),
    ]
    for layer, root, scope in layers:
        name = f'Swap-{layer}'
        folder, _ = write_project_skill(
            root, name, scripts=[('scripts/run.py', 'print("A")\n')],
            resources={'references/guide.md': 'A\n'})
        params = {'source': 'project', 'projectId': str(project_id), 'layer': layer}
        original = env.client.get('/api/library/skills', params=params).json()['items'][0]
        files, _ = package_files(
            name, scripts=[('scripts/run.py', 'print("B")\n')],
            resources={'references/guide.md': 'B\n'})
        for path, content in files.items():
            target = folder / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        request = {
            'operationId': f'{layer}-swapped-trust', 'expectedVersion': 1,
            'documentFingerprint': original['documentFingerprint'],
        }
        if scope is not None:
            request['projectId'] = scope
        rejected = env.client.post(f"/api/library/skills/{original['id']}/trust", json=request)
        assert (rejected.status_code, rejected.json()['code']) == (409, 'skill_version_conflict')
        current = env.client.get('/api/library/skills', params=params).json()['items'][0]
        assert current['scriptTrust'] == 'untrusted'
        assert current['documentFingerprint'] != original['documentFingerprint']
        request['documentFingerprint'] = current['documentFingerprint']
        approved = env.client.post(f"/api/library/skills/{original['id']}/trust", json=request)
        assert approved.status_code == 200, approved.text
        assert approved.json()['item']['scriptTrust'] == 'confirmed'
        replay = dict(request, documentFingerprint=original['documentFingerprint'])
        changed_replay = env.client.post(f"/api/library/skills/{original['id']}/trust", json=replay)
        assert changed_replay.status_code == 409
        assert changed_replay.json()['code'] == 'skill_operation_conflict'
        files, _ = package_files(
            name, scripts=[('scripts/run.py', 'print("A")\n')],
            resources={'references/guide.md': 'A\n'})
        for path, content in files.items():
            (folder / path).write_bytes(content)
        reverted = env.client.get('/api/library/skills', params=params).json()['items'][0]
        assert reverted['scriptTrust'] == 'untrusted'


def test_missing_or_corrupt_sidecar_blob_does_not_break_listing_but_fails_detail(env):
    import asyncio
    from opendirector.agent.skills import resolve_skill_entries, skills as discover
    from opendirector.infrastructure.skill_library_store import SkillLibraryStore

    project_id, directory = make_project(env.tmp)
    healthy = env.client.post('/api/library/skills/import', json={
        'content': text_doc('Healthy-User'), 'operationId': 'healthy-user'})
    assert healthy.status_code == 200, healthy.text
    missing, _ = import_zip(
        env.client, 'Missing-Sidecar', scripts=[('scripts/run.py', 'print("missing")\n')],
        resources={'references/guide.md': 'missing\n'})
    corrupt, _ = import_zip(
        env.client, 'Corrupt-Sidecar-Blob', scripts=[('scripts/run.py', 'print("corrupt")\n')],
        resources={'references/guide.md': 'corrupt\n'})
    assert missing.status_code == 200 and corrupt.status_code == 200
    store = SkillLibraryStore(env.tmp / '.opendirector')
    index_path = env.tmp / '.opendirector' / 'skill-library' / 'index.json'
    index = json.loads(index_path.read_text(encoding='utf-8'))
    missing_sidecar = next(
        item for item in index['entries'][missing.json()['skillId']]['versions'][-1]['resources']
        if item['path'] == 'skill.json')
    corrupt_sidecar = next(
        item for item in index['entries'][corrupt.json()['skillId']]['versions'][-1]['resources']
        if item['path'] == 'skill.json')
    assert missing_sidecar['digest'] != corrupt_sidecar['digest']
    store.blob_path(missing_sidecar['digest']).unlink()
    store.blob_path(corrupt_sidecar['digest']).write_bytes(b'{corrupt')

    listing = env.client.get('/api/library/skills', params={
        'source': 'user', 'search': 'Healthy'})
    assert listing.status_code == 200, listing.text
    assert [row['name'] for row in listing.json()['items']] == ['Healthy-User']
    all_rows = env.client.get('/api/library/skills', params={'source': 'user'})
    assert all_rows.status_code == 200, all_rows.text
    rows = {row['name']: row for row in all_rows.json()['items']}
    assert set(rows) == {'Healthy-User', 'Missing-Sidecar', 'Corrupt-Sidecar-Blob'}
    for damaged in ('Missing-Sidecar', 'Corrupt-Sidecar-Blob'):
        assert rows[damaged]['contract'] is not None
        assert rows[damaged]['scripts'] == ['scripts/run.py']
        assert rows[damaged]['scriptTrust'] == 'untrusted'
    healthy_detail = env.client.get(f"/api/library/skills/{healthy.json()['skillId']}")
    assert healthy_detail.status_code == 200, healthy_detail.text
    missing_detail = env.client.get(f"/api/library/skills/{missing.json()['skillId']}")
    assert (missing_detail.status_code, missing_detail.json()['code']) == (410, 'skill_blob_missing')
    corrupt_detail = env.client.get(f"/api/library/skills/{corrupt.json()['skillId']}")
    assert (corrupt_detail.status_code, corrupt_detail.json()['code']) == (409, 'skill_blob_corrupt')

    catalog = asyncio.run(discover(env.local.repository, directory, project_id))
    names = [row['name'] for row in catalog]
    assert 'Healthy-User' in names and 'Missing-Sidecar' in names
    entries = list(resolve_skill_entries(
        env.local.repository, directory, project_id, catalog,
        ['Missing-Sidecar', 'Healthy-User', 'Corrupt-Sidecar-Blob'],
        required_names={'Healthy-User'}))
    assert [entry['name'] for entry in entries] == ['Healthy-User']
    for name, status, code in [('Missing-Sidecar', 410, 'skill_blob_missing'),
                               ('Corrupt-Sidecar-Blob', 409, 'skill_blob_corrupt')]:
        with pytest.raises(ProjectError) as failed:
            list(resolve_skill_entries(
                env.local.repository, directory, project_id, catalog, [name],
                required_names={name}))
        assert (failed.value.status, failed.value.code) == (status, code)



def test_listing_sidecar_bearing_user_skill_does_not_read_skill_blobs(env, monkeypatch):
    created, _ = import_zip(
        env.client, 'No-Read-List', scripts=[('scripts/run.py', 'print("run")\n')],
        resources={'references/guide.md': 'Guide\n'},
    )
    assert created.status_code == 200, created.text
    service = SkillLibrary(CreationProjects(env.local))

    def fail(digest):
        raise AssertionError(f'listing read skill blob {digest}')

    monkeypatch.setattr(service.store, 'read_blob', fail)
    row = next(item for item in service.list(source='user').items if item.name == 'No-Read-List')
    assert row.contract is not None
    assert row.scripts == ('scripts/run.py',)
