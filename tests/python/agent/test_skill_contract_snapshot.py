import base64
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


def entry_from_files(name, *, source='user', layer=None, trust='untrusted', project_scope=None,
                     script_list=None, resource_map=None, on_demand=None):
    chosen_scripts = list(script_list) if script_list is not None else [
        ('scripts/run.py', 'import sys\nprint("script-ok", *sys.argv[1:])\n')]
    chosen_resources = dict(resource_map) if resource_map is not None else {
        'references/guide.md': 'Guide\n', 'assets/big.json': '{"blob": "' + 'x' * 5000 + '"}\n'}
    on_demand_paths = tuple(on_demand) if on_demand is not None else ('assets/big.json',)
    files, contract = contract_files(
        name,
        scripts=chosen_scripts,
        resources=chosen_resources,
        on_demand=on_demand_paths,
    )
    document_bytes = files['SKILL.md']
    resources = [
        {'path': path, 'digest': sha256(data).hexdigest(), 'size': len(data), 'data': data}
        for path, data in sorted(files.items()) if path != 'SKILL.md'
    ]
    skill_id = uuid4()
    scripts = sorted(path for path, _ in chosen_scripts)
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
        'onDemandPaths': list(on_demand_paths),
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
    assert stat.S_IMODE(script.stat().st_mode) == 0o500
    assert stat.S_IMODE((root / 'SKILL.md').stat().st_mode) == 0o400
    assert stat.S_IMODE((root / 'references/guide.md').stat().st_mode) == 0o400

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
    assert helper != script
    assert helper.read_bytes() == script.read_bytes()
    assert stat.S_IMODE(helper.stat().st_mode) == 0o500
    result = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', str(helper), 'arg'],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == 'script-ok arg'

    blob_files = list((tmp_path / 'agent-runs/skill-snapshots/blobs').glob('*.json'))
    turn_blob = next(path for path in blob_files
                     if 'assets/big.json' not in path.read_text(encoding='utf-8'))
    assert 'big.json' not in turn_blob.read_text(encoding='utf-8')
    assert len(blob_files) == 2


def test_confirmed_helper_copy_keeps_sibling_tree_and_rejects_tampering(tmp_path):
    run_text = (
        "import runpy, sys\n"
        "from pathlib import Path\n"
        "value = runpy.run_path(str(Path(__file__).with_name('sibling.py')))['value']\n"
        "template = Path(__file__).parents[1].joinpath('templates', 'note.txt').read_text().strip()\n"
        "print(value, template, *sys.argv[1:])\n"
    )
    sibling_text = "value = 'sibling-ok'\n"
    entry = entry_from_files(
        'helper-tree', trust='confirmed',
        script_list=[('scripts/run.py', run_text), ('scripts/sibling.py', sibling_text)],
        resource_map={'templates/note.txt': 'template-ok\n'},
        on_demand=(),
    )
    ref = write_skill_snapshot(tmp_path, [entry])
    loaded = load_skill_snapshot(tmp_path, ref)
    work = tmp_path / 'work'
    prepare_skills(work, loaded)
    root = work / '.agents/skills/helper-tree'
    helper = helper_script(loaded, 'helper-tree', 'scripts/run.py')
    assert helper != root / 'scripts/run.py'
    assert (helper.parent / 'sibling.py').read_text(encoding='utf-8') == sibling_text
    assert (helper.parents[1] / 'templates/note.txt').read_text(encoding='utf-8') == 'template-ok\n'
    result = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', str(helper), 'arg'],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == 'sibling-ok template-ok arg'
    sibling = root / 'scripts/sibling.py'
    sibling.chmod(0o700)
    sibling.unlink()
    sibling.write_text("value = 'tampered'\n", encoding='utf-8')
    with pytest.raises(ProjectError) as error:
        helper_script(loaded, 'helper-tree', 'scripts/run.py')
    assert (error.value.status, error.value.code) == (403, 'skill_script_forbidden')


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
    assert script.is_file() and stat.S_IMODE(script.stat().st_mode) == 0o500
    assert present(loaded, 'builtin-skill')['scripts'] == ['scripts/run.py']
    helper = helper_script(loaded, 'builtin-skill', 'scripts/run.py')
    assert helper != script and helper.read_bytes() == script.read_bytes()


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


def test_v2_and_legacy_scripts_are_untrusted_and_not_materialized(tmp_path):
    from opendirector.agent.skill_snapshot import _canonical_digest
    from opendirector.agent.skills import legacy_skill_entries

    knowledge = tmp_path / 'legacy' / 'mixed-legacy'
    (knowledge / 'scripts').mkdir(parents=True)
    (knowledge / 'references').mkdir()
    document_text = document('mixed-legacy')
    script_data = b'print("legacy")\n'
    guide_data = b'guide\n'
    (knowledge / 'SKILL.md').write_text(document_text, encoding='utf-8')
    (knowledge / 'scripts/Hack.PY').write_bytes(script_data)
    (knowledge / 'references/guide.md').write_bytes(guide_data)
    legacy = legacy_skill_entries([{
        'name': 'mixed-legacy', 'description': 'Legacy skill', 'source': 'project',
        'filePath': str(knowledge / 'SKILL.md'),
    }], ['mixed-legacy'])
    ref = write_skill_snapshot(tmp_path / 'legacy-turns', legacy)
    loaded = load_skill_snapshot(tmp_path / 'legacy-turns', ref)
    assert loaded[0]['scripts'] == [] and loaded[0]['scriptTrust'] == 'untrusted'
    manifest = present(loaded, 'mixed-legacy')
    assert manifest['scripts'] == [] and manifest['scriptTrust'] == 'untrusted'
    assert 'scripts/Hack.PY' not in manifest['resources']
    with pytest.raises(ProjectError) as blocked:
        present(loaded, 'mixed-legacy', 'scripts/Hack.PY')
    assert (blocked.value.status, blocked.value.code) == (403, 'skill_script_untrusted')
    work = tmp_path / 'legacy-work'
    prepare_skills(work, loaded)
    assert not (work / '.agents/skills/mixed-legacy/scripts/Hack.PY').exists()
    assert (work / '.agents/skills/mixed-legacy/references/guide.md').is_file()

    builtin_entries = legacy_skill_entries([{
        'name': 'mixed-legacy', 'description': 'Legacy skill', 'source': 'builtin',
        'filePath': str(knowledge / 'SKILL.md'),
    }], ['mixed-legacy'])
    builtin_ref = write_skill_snapshot(tmp_path / 'builtin-turns', builtin_entries)
    builtin_loaded = load_skill_snapshot(tmp_path / 'builtin-turns', builtin_ref)
    builtin_manifest = present(builtin_loaded, 'mixed-legacy')
    assert builtin_manifest['scripts'] == ['scripts/Hack.PY']
    assert builtin_manifest['scriptTrust'] == 'builtin'
    prepare_skills(tmp_path / 'builtin-work', builtin_loaded)
    materialized = tmp_path / 'builtin-work/.agents/skills/mixed-legacy/scripts/Hack.PY'
    assert materialized.read_bytes() == script_data
    assert stat.S_IMODE(materialized.stat().st_mode) == 0o500

    v2_doc = document('mixed-v2')
    v2_files = {'SKILL.md': v2_doc.encode('utf-8'), 'references/guide.md': guide_data,
                'scripts/Hack.PY': script_data}
    v2_fingerprint = _fingerprint(v2_files['SKILL.md'], [
        ('references/guide.md', guide_data), ('scripts/Hack.PY', script_data)])
    v2_content = {'document': v2_doc, 'resources': [
        {'path': path, 'digest': sha256(data).hexdigest(), 'size': len(data),
         'data': base64.b64encode(data).decode('ascii')}
        for path, data in sorted(v2_files.items()) if path != 'SKILL.md'
    ]}
    v2_content_digest = _canonical_digest(v2_content)
    v2_compact = {
        'name': 'mixed-v2', 'description': 'Legacy snapshot', 'source': 'user', 'layer': 'user',
        'skillId': str(uuid4()), 'version': 1, 'documentFingerprint': v2_fingerprint,
    }
    v2_payload = {'schemaVersion': 2, 'skills': [{**v2_compact, 'contentDigest': v2_content_digest}]}
    v2_digest = _canonical_digest(v2_payload)
    root = tmp_path / 'v2/agent-runs/skill-snapshots'
    (root / 'blobs').mkdir(parents=True)
    (root / 'blobs' / (v2_content_digest.split(':', 1)[1] + '.json')).write_text(
        json.dumps(v2_content, ensure_ascii=False), encoding='utf-8')
    (root / (v2_digest.split(':', 1)[1] + '.json')).write_text(
        json.dumps({**v2_payload, 'digest': v2_digest}, ensure_ascii=False), encoding='utf-8')
    v2_loaded = load_skill_snapshot(tmp_path / 'v2', {'digest': v2_digest, 'skills': [v2_compact]})
    assert v2_loaded[0]['scripts'] == [] and v2_loaded[0]['scriptTrust'] == 'untrusted'
    v2_manifest = present(v2_loaded, 'mixed-v2')
    assert v2_manifest['scripts'] == [] and v2_manifest['scriptTrust'] == 'untrusted'
    assert 'scripts/Hack.PY' not in v2_manifest['resources']
    with pytest.raises(ProjectError) as v2_blocked:
        present(v2_loaded, 'mixed-v2', 'scripts/Hack.PY')
    assert (v2_blocked.value.status, v2_blocked.value.code) == (403, 'skill_script_untrusted')
    v2_work = tmp_path / 'v2-work'
    prepare_skills(v2_work, v2_loaded)
    assert not (v2_work / '.agents/skills/mixed-v2/scripts/Hack.PY').exists()
    rewritten = write_skill_snapshot(tmp_path / 'v2-rewrite', v2_loaded)
    v2_rewritten = load_skill_snapshot(tmp_path / 'v2-rewrite', rewritten)
    assert present(v2_rewritten, 'mixed-v2')['scripts'] == []
    prepare_skills(tmp_path / 'v2-rewrite-work', v2_rewritten)
    assert not (tmp_path / 'v2-rewrite-work/.agents/skills/mixed-v2/scripts/Hack.PY').exists()


def test_protected_helper_copy_ignores_replacement_after_validation(tmp_path):
    entry = entry_from_files('race-skill', trust='confirmed')
    ref = write_skill_snapshot(tmp_path, [entry])
    loaded = load_skill_snapshot(tmp_path, ref)
    work = tmp_path / 'work'
    prepare_skills(work, loaded)
    source = work / '.agents/skills/race-skill/scripts/run.py'
    original = source.read_bytes()
    protected = helper_script(loaded, 'race-skill', 'scripts/run.py')
    assert protected != source
    source.chmod(0o700)
    source.unlink()
    source.write_text('print("tampered")\n', encoding='utf-8')
    assert protected.read_bytes() == original
    assert stat.S_IMODE(protected.stat().st_mode) == 0o500
    assert stat.S_IMODE(protected.parent.stat().st_mode) == 0o700
    result = subprocess.run([sys.executable, '-I', '-B', str(protected), 'arg'],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert 'script-ok arg' in result.stdout


def test_multi_entry_manifest_overflow_rejects_before_any_blob(tmp_path, monkeypatch):
    from opendirector.agent import skill_snapshot

    first = entry_from_files('first-skill', trust='confirmed')
    second = entry_from_files('second-skill', trust='confirmed')
    second['description'] = 'x' * 20_000
    baseline = tmp_path / 'baseline'
    ref = write_skill_snapshot(baseline, [first])
    stored = baseline / 'agent-runs/skill-snapshots' / (ref['digest'].split(':', 1)[1] + '.json')
    monkeypatch.setattr(skill_snapshot, '_SNAPSHOT_MAX_BYTES', stored.stat().st_size + 2000)
    for label, entries in (
        ('list', [first, second]),
        ('generator', (item for item in [first, second])),
    ):
        target = tmp_path / label
        with pytest.raises(ProjectError) as caught:
            write_skill_snapshot(target, entries)
        assert (caught.value.status, caught.value.code) == (413, 'skill_too_large')
        assert not list(target.rglob('*.json'))


def test_materialized_modes_are_owner_only(tmp_path):
    entry = entry_from_files('owner-only', trust='confirmed')
    ref = write_skill_snapshot(tmp_path, [entry])
    work = tmp_path / 'work'
    prepare_skills(work, load_skill_snapshot(tmp_path, ref))
    root = work / '.agents/skills/owner-only'
    assert stat.S_IMODE((root / 'SKILL.md').stat().st_mode) == 0o400
    assert stat.S_IMODE((root / 'references/guide.md').stat().st_mode) == 0o400
    assert stat.S_IMODE((root / 'scripts/run.py').stat().st_mode) == 0o500
    assert not (root / 'assets/big.json').exists()
    for path in root.rglob('*'):
        if path.is_file():
            assert stat.S_IMODE(path.stat().st_mode) & 0o077 == 0



def test_snapshot_rejects_aggregate_on_demand_size_before_loading_any_blob(tmp_path, monkeypatch):
    from opendirector.agent import skill_snapshot
    from opendirector.agent.skill_snapshot import _canonical_digest

    entry = entry_from_files('oversized-on-demand', trust='confirmed')
    ref = write_skill_snapshot(tmp_path, [entry])
    root = tmp_path / 'agent-runs/skill-snapshots'
    stored_path = root / (ref['digest'].split(':', 1)[1] + '.json')
    stored = json.loads(stored_path.read_text(encoding='utf-8'))
    template = stored['skills'][0]['onDemandResources'][0]
    stored['skills'][0]['onDemandResources'] = [
        {'path': 'assets/a.json', 'digest': 'a' * 64, 'size': 9 * 1024 * 1024,
         'blobDigest': template['blobDigest']},
        {'path': 'assets/b.json', 'digest': 'b' * 64, 'size': 9 * 1024 * 1024,
         'blobDigest': template['blobDigest']},
    ]
    payload = {'schemaVersion': stored['schemaVersion'], 'skills': stored['skills']}
    digest = _canonical_digest(payload)
    stored['digest'] = digest
    (root / (digest.split(':', 1)[1] + '.json')).write_text(
        json.dumps(stored, ensure_ascii=False), encoding='utf-8')
    called = []

    def load(*args, **kwargs):
        called.append(1)
        raise AssertionError('on-demand blob loaded before manifest bound check')

    monkeypatch.setattr(skill_snapshot, '_load_on_demand_blob', load)
    with pytest.raises(ProjectError) as error:
        load_skill_snapshot(tmp_path, {'digest': digest, 'skills': ref['skills']})
    assert (error.value.status, error.value.code) == (409, 'skill_snapshot_unavailable')
    assert called == []
