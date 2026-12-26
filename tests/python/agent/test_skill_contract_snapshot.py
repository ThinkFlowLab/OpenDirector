from hashlib import sha256
import json
from pathlib import Path
import stat
import subprocess
import sys
from uuid import uuid4

import pytest

from opendirector.agent.skill_resources import helper_script, present
from opendirector.agent.skill_snapshot import (
    _fingerprint,
    load_skill_snapshot,
    prepare_skills,
    write_skill_snapshot,
)
from opendirector.domain.creation.skill_contract import approval_digest
from opendirector.domain.projects import ProjectError

pytestmark = pytest.mark.cpu


def document(name):
    return f'---\nname: {name}\ndescription: Snapshot contract\n---\n\nUse it.\n'


def contract_files(name, *, scripts=(), on_demand=(), resources=None):
    document_bytes = document(name).encode('utf-8')
    files = {'SKILL.md': document_bytes}
    for path, value in (resources or {}).items():
        files[path] = value.encode('utf-8') if isinstance(value, str) else value
    for path, value in scripts:
        files[path] = value.encode('utf-8')
    declared = []
    for path in sorted(files):
        if path == 'SKILL.md':
            continue
        value = files[path]
        is_script = path.startswith('scripts/') and path.endswith('.py')
        declared.append({
            'path': path,
            'role': 'script' if is_script else ('asset' if path in on_demand else 'reference'),
            'load': 'turn' if is_script or path not in on_demand else 'onDemand',
            'executable': is_script,
            'size': len(value),
            'sha256': sha256(value).hexdigest(),
        })
    contract = {
        'schemaVersion': 1,
        'name': name,
        'displayName': {'zh-CN': '中文名称', 'en-US': 'English Name'},
        'description': {'zh-CN': '中文描述', 'en-US': 'English description'},
        'version': '1.0.0',
        'license': 'MIT',
        'compatibleRuntime': ['*'],
        'dependencies': [],
        'resources': declared,
        'entry': 'SKILL.md',
        'checksums': {'SKILL.md': sha256(document_bytes).hexdigest(),
                      **{item['path']: item['sha256'] for item in declared}},
        'surface': 'selectable',
        'promptOptimization': None,
    }
    files['skill.json'] = json.dumps(contract, ensure_ascii=False, sort_keys=True).encode('utf-8')
    return files, contract


def entry_from_files(name, *, source='user', layer=None, trust='untrusted', project_scope=None):
    files, contract = contract_files(
        name,
        scripts=[('scripts/run.py', 'import sys\nprint("script-ok", *sys.argv[1:])\n')],
        resources={'references/guide.md': 'Guide\n', 'assets/big.json': '{"blob": "' + 'x' * 5000 + '"}\n'},
        on_demand=('assets/big.json',),
    )
    document_bytes = files['SKILL.md']
    resources = [
        {'path': path, 'digest': sha256(data).hexdigest(), 'size': len(data), 'data': data}
        for path, data in sorted(files.items()) if path != 'SKILL.md'
    ]
    skill_id = uuid4()
    scripts = ['scripts/run.py']
    fingerprint = _fingerprint(document_bytes, [(item['path'], item['data']) for item in resources])
    contract_digest = 'sha256:' + sha256(json.dumps(
        {**contract, 'resources': sorted(contract['resources'], key=lambda item: item['path'])},
        ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()
    entry_layer = layer or source
    approval = None
    if trust == 'confirmed':
        key = (f'user:{skill_id}' if source == 'user'
               else f'readonly:{entry_layer}:{project_scope or ""}:{skill_id}')
        approval = approval_digest(
            key=key, skill_id=str(skill_id), layer=entry_layer, project_id=project_scope,
            version=1, fingerprint=fingerprint, scripts=scripts,
        )
    return {
        'name': name,
        'description': 'Snapshot contract',
        'source': source,
        'layer': entry_layer,
        'skillId': str(skill_id),
        'version': 1,
        'documentFingerprint': fingerprint,
        'document': document(name),
        'resources': resources,
        'contract': contract,
        'contractDigest': contract_digest,
        'scripts': scripts,
        'scriptTrust': trust,
        'scriptApproval': approval,
        'scriptProjectId': project_scope if trust == 'confirmed' else None,
        'onDemandPaths': ['assets/big.json'],
    }


def test_confirmed_contract_script_writes_executable_only_from_snapshot(tmp_path):
    entry = entry_from_files('trusted-skill', trust='confirmed')
    ref = write_skill_snapshot(tmp_path, [entry])
    assert ref['skills'][0]['scriptTrust'] == 'confirmed'
    assert ref['skills'][0]['scripts'] == ['scripts/run.py']
    loaded = load_skill_snapshot(tmp_path, ref)
    assert loaded[0]['scriptTrust'] == 'confirmed'
    work = tmp_path / 'work'
    prepare_skills(work, loaded)
    root = work / '.agents/skills/trusted-skill'
    assert (root / 'SKILL.md').read_bytes() == entry['document'].encode('utf-8')
    assert (root / 'references/guide.md').read_text(encoding='utf-8') == 'Guide\n'
    assert not (root / 'assets/big.json').exists()
    script = root / 'scripts/run.py'
    assert script.is_file()
    assert stat.S_IMODE(script.stat().st_mode) == 0o555
    assert stat.S_IMODE((root / 'SKILL.md').stat().st_mode) == 0o444
    assert stat.S_IMODE((root / 'references/guide.md').stat().st_mode) == 0o444

    manifest = present(loaded, 'trusted-skill')
    assert manifest['displayName'] == 'English Name'
    assert manifest['description'] == 'English description'
    assert manifest['scripts'] == ['scripts/run.py']
    assert manifest['scriptTrust'] == 'confirmed'
    assert 'assets/big.json' in manifest['resources']
    assert 'skill.json' not in manifest['resources']
    assert present(loaded, 'trusted-skill', 'assets/big.json')['content'].startswith('{"blob":')
    assert present(loaded, 'trusted-skill', 'scripts/run.py')['content'].startswith('import sys')
    localized = present(loaded, 'trusted-skill', language='zh-CN')
    assert localized['displayName'] == '中文名称' and localized['description'] == '中文描述'

    helper = helper_script(loaded, 'trusted-skill', 'scripts/run.py')
    assert helper == script
    result = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', str(helper), 'arg'],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == 'script-ok arg'

    blob_files = list((tmp_path / 'agent-runs/skill-snapshots/blobs').glob('*.json'))
    turn_blob = next(path for path in blob_files
                     if 'assets/big.json' not in path.read_text(encoding='utf-8'))
    assert 'big.json' not in turn_blob.read_text(encoding='utf-8')
    assert len(blob_files) == 2


def test_untrusted_script_is_not_materialized_read_or_executed(tmp_path):
    entry = entry_from_files('untrusted-skill', trust='untrusted')
    ref = write_skill_snapshot(tmp_path, [entry])
    loaded = load_skill_snapshot(tmp_path, ref)
    work = tmp_path / 'work'
    prepare_skills(work, loaded)
    root = work / '.agents/skills/untrusted-skill'
    assert not (root / 'scripts/run.py').exists()
    manifest = present(loaded, 'untrusted-skill')
    assert manifest['scriptTrust'] == 'untrusted'
    assert manifest['scripts'] == []
    assert 'scripts/run.py' not in manifest['resources']
    with pytest.raises(ProjectError) as read:
        present(loaded, 'untrusted-skill', 'scripts/run.py')
    assert (read.value.status, read.value.code) == (403, 'skill_script_untrusted')
    with pytest.raises(ProjectError) as execute:
        helper_script(loaded, 'untrusted-skill', 'scripts/run.py')
    assert (execute.value.status, execute.value.code) == (403, 'skill_script_untrusted')


def test_builtin_script_trusts_automatically_but_still_snapshots(tmp_path):
    entry = entry_from_files('builtin-skill', source='builtin', trust='builtin')
    ref = write_skill_snapshot(tmp_path, [entry])
    loaded = load_skill_snapshot(tmp_path, ref)
    work = tmp_path / 'work'
    prepare_skills(work, loaded)
    script = work / '.agents/skills/builtin-skill/scripts/run.py'
    assert script.is_file() and stat.S_IMODE(script.stat().st_mode) == 0o555
    assert present(loaded, 'builtin-skill')['scripts'] == ['scripts/run.py']
    assert helper_script(loaded, 'builtin-skill', 'scripts/run.py') == script


def test_on_demand_blob_tamper_and_missing_are_rejected(tmp_path):
    entry = entry_from_files('on-demand-skill', trust='confirmed')
    ref = write_skill_snapshot(tmp_path, [entry])
    loaded = load_skill_snapshot(tmp_path, ref)
    big = next(item for item in entry['resources'] if item['path'] == 'assets/big.json')
    assert loaded[0]['onDemandResources'][0]['path'] == 'assets/big.json'
    assert loaded[0]['onDemandResources'][0]['digest'] == big['digest']
    assert present(loaded, 'on-demand-skill', 'assets/big.json')['content'].startswith('{"blob":')

    blobs = list((tmp_path / 'agent-runs/skill-snapshots/blobs').glob('*.json'))
    on_demand_blob = next(path for path in blobs
                          if json.loads(path.read_text(encoding='utf-8')).get('path') == 'assets/big.json')
    stored = json.loads(on_demand_blob.read_text(encoding='utf-8'))
    stored['data'] = 'AAAA'
    on_demand_blob.write_text(json.dumps(stored), encoding='utf-8')
    with pytest.raises(ProjectError) as tampered:
        load_skill_snapshot(tmp_path, ref)
    assert (tampered.value.status, tampered.value.code) == (409, 'skill_snapshot_unavailable')
    on_demand_blob.unlink()
    with pytest.raises(ProjectError) as missing:
        load_skill_snapshot(tmp_path, ref)
    assert (missing.value.status, missing.value.code) == (409, 'skill_snapshot_unavailable')


def test_on_demand_paths_require_a_valid_contract(tmp_path):
    document_text = document('lonely-skill')
    data = b'large asset\n'
    document_bytes = document_text.encode('utf-8')
    fingerprint = _fingerprint(document_bytes, [('references/asset.txt', data)])
    entry = {
        'name': 'lonely-skill', 'description': 'Snapshot contract', 'source': 'user', 'layer': 'user',
        'skillId': str(uuid4()), 'version': 1, 'documentFingerprint': fingerprint,
        'document': document_text,
        'resources': [{'path': 'references/asset.txt', 'digest': sha256(data).hexdigest(),
                       'size': len(data), 'data': data}],
        'contract': None, 'contractDigest': None, 'scripts': [], 'scriptTrust': 'untrusted',
        'scriptApproval': None, 'onDemandPaths': ['references/asset.txt'],
    }
    with pytest.raises(ProjectError) as error:
        write_skill_snapshot(tmp_path, [entry])
    assert (error.value.status, error.value.code) == (409, 'skill_snapshot_unavailable')


def test_v2_snapshot_remains_readable_with_legacy_defaults(tmp_path):
    document_text = document('legacy-v2')
    data = b'guide data\n'
    document_bytes = document_text.encode('utf-8')
    fingerprint = _fingerprint(document_bytes, [('references/guide.md', data)])
    skill_id = str(uuid4())
    content = {'document': document_text, 'resources': [{
        'path': 'references/guide.md', 'digest': sha256(data).hexdigest(),
        'size': len(data), 'data': 'Z3VpZGUgZGF0YQo=',
    }]}
    from opendirector.agent.skill_snapshot import _canonical_digest
    content_digest = _canonical_digest(content)
    compact = {
        'name': 'legacy-v2', 'description': 'Legacy skill', 'source': 'user', 'layer': 'user',
        'skillId': skill_id, 'version': 1, 'documentFingerprint': fingerprint,
    }
    manifest_entry = {**compact, 'contentDigest': content_digest}
    payload = {'schemaVersion': 2, 'skills': [manifest_entry]}
    digest = _canonical_digest(payload)
    root = tmp_path / 'agent-runs/skill-snapshots'
    blobs = root / 'blobs'
    blobs.mkdir(parents=True)
    (blobs / (content_digest.split(':', 1)[1] + '.json')).write_text(
        json.dumps(content, ensure_ascii=False), encoding='utf-8')
    (root / (digest.split(':', 1)[1] + '.json')).write_text(
        json.dumps({**payload, 'digest': digest}, ensure_ascii=False), encoding='utf-8')
    loaded = load_skill_snapshot(tmp_path, {'digest': digest, 'skills': [compact]})
    assert loaded[0]['name'] == 'legacy-v2'
    assert loaded[0]['contractDigest'] is None
    assert loaded[0]['scripts'] == []
    assert loaded[0]['scriptTrust'] == 'untrusted'
    assert present(loaded, 'legacy-v2', 'references/guide.md')['content'] == 'guide data\n'


def test_tampered_materialized_script_is_not_executed(tmp_path):
    entry = entry_from_files('tamper-skill', trust='confirmed')
    ref = write_skill_snapshot(tmp_path, [entry])
    loaded = load_skill_snapshot(tmp_path, ref)
    work = tmp_path / 'work'
    prepare_skills(work, loaded)
    script = work / '.agents/skills/tamper-skill/scripts/run.py'
    script.chmod(0o755)
    script.unlink()
    script.write_text('print("tampered")\n', encoding='utf-8')
    with pytest.raises(ProjectError) as error:
        helper_script(loaded, 'tamper-skill', 'scripts/run.py')
    assert (error.value.status, error.value.code) == (403, 'skill_script_forbidden')


@pytest.mark.parametrize('field,value', [
    ('scriptApproval', 'a' * 64),
    ('contractDigest', 'sha256:' + '0' * 64),
    ('scripts', ['scripts/other.py']),
    ('onDemandPaths', ['references/guide.md']),
])
def test_snapshot_write_rejects_tampered_contract_bindings(tmp_path, field, value):
    entry = entry_from_files('binding-skill', trust='confirmed')
    entry[field] = value
    with pytest.raises(ProjectError) as error:
        write_skill_snapshot(tmp_path, [entry])
    assert (error.value.status, error.value.code) == (409, 'skill_snapshot_unavailable')


def test_snapshot_load_rejects_tampered_compact_binding(tmp_path):
    entry = entry_from_files('binding-load', source='project', trust='confirmed',
                             project_scope='project-1')
    ref = write_skill_snapshot(tmp_path, [entry])
    assert load_skill_snapshot(tmp_path, ref)[0]['scriptProjectId'] == 'project-1'
    for field, value in (
        ('scriptApproval', 'a' * 64),
        ('scriptProjectId', 'project-2'),
        ('contractDigest', 'sha256:' + '0' * 64),
        ('scripts', ['scripts/other.py']),
    ):
        bad = json.loads(json.dumps(ref))
        bad['skills'][0][field] = value
        with pytest.raises(ProjectError) as error:
            load_skill_snapshot(tmp_path, bad)
        assert (error.value.status, error.value.code) == (409, 'skill_snapshot_unavailable')


def test_manifest_size_projection_includes_on_demand_refs_before_writing_blobs(tmp_path, monkeypatch):
    from opendirector.agent import skill_snapshot

    entry = entry_from_files('projected-skill', trust='confirmed')
    first = tmp_path / 'first'
    ref = write_skill_snapshot(first, [entry])
    stored_path = (first / 'agent-runs' / 'skill-snapshots'
                   / (ref['digest'].split(':', 1)[1] + '.json'))
    actual = stored_path.stat().st_size
    other = tmp_path / 'other'
    monkeypatch.setattr(skill_snapshot, '_SNAPSHOT_MAX_BYTES', actual - 1)
    with pytest.raises(ProjectError) as caught:
        write_skill_snapshot(other, [entry])
    assert (caught.value.status, caught.value.code) == (413, 'skill_too_large')
    assert not list(other.rglob('*.json'))


def test_manifest_on_demand_path_tamper_is_rejected(tmp_path):
    from opendirector.agent.skill_snapshot import _canonical_digest
    entry = entry_from_files('path-tamper', trust='confirmed')
    ref = write_skill_snapshot(tmp_path, [entry])
    root = tmp_path / 'agent-runs/skill-snapshots'
    stored_path = root / (ref['digest'].split(':', 1)[1] + '.json')
    stored = json.loads(stored_path.read_text(encoding='utf-8'))
    stored['skills'][0]['onDemandResources'][0]['path'] = 'references/guide.md'
    payload = {'schemaVersion': stored['schemaVersion'], 'skills': stored['skills']}
    digest = _canonical_digest(payload)
    stored['digest'] = digest
    (root / (digest.split(':', 1)[1] + '.json')).write_text(
        json.dumps(stored, ensure_ascii=False), encoding='utf-8')
    tampered_ref = {'digest': digest, 'skills': ref['skills']}
    with pytest.raises(ProjectError) as error:
        load_skill_snapshot(tmp_path, tampered_ref)
    assert (error.value.status, error.value.code) == (409, 'skill_snapshot_unavailable')
