import importlib.util
import json
from pathlib import Path
import re
import shutil
import sys
import types

import pytest

from opendirector.domain.creation.skill_contract import parse_contract_files

pytestmark = pytest.mark.cpu

REPO = Path(__file__).resolve().parents[3]
SKILLS = REPO / 'packages' / 'agent' / 'skills'
ORIGINAL = {
    'character-replacement', 'h3-image-prompt-writing',
    'h3-official-prompt-optimization', 'h3-prompt-optimization', 'happywan-edit',
    'science-explainer', 'screenplay', 'seedance-prompt-optimization', 'video-link-import',
}
STAGES = {
    'character-replacement-segment', 'character-replacement-prompt',
    'character-replacement-workflow', 'character-replacement-resume',
    'character-replacement-delivery', 'science-explainer-script',
    'science-explainer-voice', 'science-explainer-video', 'science-explainer-post',
}
PLAYBOOKS = {'video-general', 'video-short-drama', 'video-ecommerce'}
SHARED_STAGES = {'stage-script', 'stage-storyboard', 'stage-voice', 'stage-export'}


def _name(document: str, folder: str) -> str:
    match = re.match(r'^---\n(.*?)\n---\n', document, re.DOTALL)
    assert match, folder
    name_line = next(line for line in match.group(1).splitlines() if line.startswith('name:'))
    return name_line.split(':', 1)[1].strip()


def _files(folder: Path) -> dict[str, bytes]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob('*')) if path.is_file()
    }


def _contract(folder: Path):
    files = _files(folder)
    document = files['SKILL.md'].decode('utf-8')
    name = _name(document, folder.name)
    assert name == folder.name
    contract, digest = parse_contract_files(files['skill.json'], name, files)
    return contract, digest, files


def _paragraphs(text: str) -> set[str]:
    paragraphs = set()
    for block in re.split(r'\n\s*\n', text):
        normalized = re.sub(r'\s+', ' ', block).strip()
        if len(normalized) >= 120:
            paragraphs.add(normalized)
    return paragraphs


def test_builtin_packages_have_valid_contracts_and_evals():
    folders = sorted(path for path in SKILLS.iterdir() if path.is_dir())
    assert {folder.name for folder in folders} == ORIGINAL | STAGES | PLAYBOOKS | SHARED_STAGES
    parents = {}
    for folder in folders:
        contract, _, files = _contract(folder)
        assert contract.name == folder.name
        assert contract.schemaVersion == 1
        assert contract.version == '1.0.0'
        assert contract.license == 'Apache-2.0'
        assert contract.compatibleRuntime == ('*',)
        assert set(contract.displayName) == {'zh-CN', 'en-US'}
        assert set(contract.description) == {'zh-CN', 'en-US'}
        for text in (*contract.displayName.values(), *contract.description.values()):
            assert text.strip()
        assert re.search(r'[一-鿿]', contract.description['zh-CN'])
        if folder.name in ORIGINAL | PLAYBOOKS:
            assert contract.surface == 'selectable'
        else:
            assert contract.surface == 'dependency'
        if folder.name in SHARED_STAGES:
            assert contract.dependencies == ()
        assert len(files['SKILL.md']) <= 64 * 1024
        actual = set(files) - {'SKILL.md', 'skill.json'}
        assert {item.path for item in contract.resources} == actual
        assert set(contract.checksums) == actual | {'SKILL.md'}
        for dependency in contract.dependencies:
            assert dependency in ORIGINAL | STAGES | PLAYBOOKS | SHARED_STAGES
            assert dependency != contract.name
        if contract.dependencies:
            parents[contract.name] = set(contract.dependencies)
        evals = json.loads(files['evals/evals.json'])
        assert set(evals) == {'skill', 'version', 'cases', 'negatives'}
        assert evals['skill'] == contract.name and evals['version'] == contract.version
        assert evals['cases'] and evals['negatives']
        assert len({case['id'] for case in evals['cases']}) == len(evals['cases'])
        for case in evals['cases']:
            assert {'id', 'prompt', 'fixtures', 'routing', 'expect'} <= set(case)
            assert isinstance(case['routing']['expect'], list)
            assert isinstance(case['routing']['mustNot'], list)
            assert isinstance(case['expect']['objects'], list)
            assert isinstance(case['expect']['commands'], list)
            assert isinstance(case['expect']['artifacts'], list)
        for negative in evals['negatives']:
            assert set(negative) == {'prompt', 'routing'}
            assert isinstance(negative['routing']['mustNot'], list)
    assert parents['character-replacement'] == {
        'character-replacement-segment', 'character-replacement-prompt',
        'character-replacement-workflow', 'character-replacement-resume',
        'character-replacement-delivery',
    }
    assert parents['science-explainer'] == {
        'science-explainer-script', 'science-explainer-voice',
        'science-explainer-video', 'science-explainer-post',
    }
    for playbook in sorted(PLAYBOOKS):
        assert parents[playbook] == SHARED_STAGES
        contract, _, files = _contract(SKILLS / playbook)
        assert {item.path for item in contract.resources} == {
            'evals/evals.json', 'references/checklist.md',
        }
        assert files['references/checklist.md'].strip()
    for stage in sorted(SHARED_STAGES):
        contract, _, files = _contract(SKILLS / stage)
        assert {item.path for item in contract.resources} == {
            'evals/evals.json', 'references/checklist.md',
        }
        assert files['references/checklist.md'].strip()


def test_split_playbooks_keep_rules_in_one_place():
    science = (SKILLS / 'science-explainer' / 'SKILL.md').read_text(encoding='utf-8')
    assert '先配音、后拍视频' in science
    voice = (SKILLS / 'science-explainer-voice' / 'SKILL.md').read_text(encoding='utf-8')
    assert '先配音' in voice and '后拍视频' in voice
    assert '第 0 步' in science and 'MODE' in science
    science_stage_text = '\n'.join(
        (SKILLS / name / 'SKILL.md').read_text(encoding='utf-8')
        for name in (
            'science-explainer-script', 'science-explainer-voice',
            'science-explainer-video', 'science-explainer-post',
        )
    )
    assert '第 0 步' not in science_stage_text
    assert '不要碰' not in science_stage_text
    character = (SKILLS / 'character-replacement' / 'SKILL.md').read_text(encoding='utf-8')
    assert 'character-replacement-segment' in character
    assert 'character-replacement-workflow' in character
    for parent, stage_names in (
        ('science-explainer', (
            'science-explainer-script', 'science-explainer-voice',
            'science-explainer-video', 'science-explainer-post',
        )),
        ('character-replacement', STAGES - {
            'science-explainer-script', 'science-explainer-voice',
            'science-explainer-video', 'science-explainer-post',
        }),
    ):
        playbook = (SKILLS / parent / 'SKILL.md').read_text(encoding='utf-8')
        playbook_paragraphs = _paragraphs(playbook)
        for stage_name in sorted(stage_names):
            stage = (SKILLS / stage_name / 'SKILL.md').read_text(encoding='utf-8')
            assert not (_paragraphs(stage) & playbook_paragraphs)


def test_character_workflow_assets_are_declared_on_demand():
    contract, _, _ = _contract(SKILLS / 'character-replacement')
    by_path = {item.path: item for item in contract.resources}
    assets = [
        'assets/character-replacement.json',
        'assets/character-replacement-continuation.json',
    ]
    total = 0
    for path in assets:
        assert by_path[path].load == 'onDemand'
        total += by_path[path].size
    assert total > 250_000
    for folder in [SKILLS / 'character-replacement', *(SKILLS / name for name in STAGES if name.startswith('character-replacement-'))]:
        if folder.name == 'character-replacement':
            continue
        assert not any(path.startswith('assets/') for path in _files(folder))


def test_builtin_markdown_links_and_references_resolve():
    for folder in sorted(path for path in SKILLS.iterdir() if path.is_dir()):
        for path in sorted(folder.rglob('*.md')):
            text = path.read_text(encoding='utf-8')
            for target in re.findall(r'\[[^\]\n]*\]\(([^)\n]+)\)', text):
                target = target.strip().split()[0].strip('<>')
                if target.startswith(('http://', 'https://', '#', 'mailto:')):
                    continue
                relative = target.split('#', 1)[0]
                assert relative and (path.parent / relative).resolve().is_file(), f'{path}: {target}'
            for removed in ('video-segment.md', 'prompt-writing.md'):
                assert removed not in text, f'{path} references removed {removed}'
    guide = (REPO / 'skills' / 'opendirector' / 'SKILL.md').read_text(encoding='utf-8')
    assert 'opendirector skill read character-replacement workflow.md' not in guide


def test_bundled_skill_copy_matches_source_tree(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location('od_build_backend_skills', REPO / 'build_backend.py')
    build_backend = importlib.util.module_from_spec(spec)
    if importlib.util.find_spec('setuptools') is None:
        meta = types.SimpleNamespace(
            build_wheel=None, build_editable=None, build_sdist=None,
            get_requires_for_build_wheel=None, get_requires_for_build_editable=None,
            get_requires_for_build_sdist=None, prepare_metadata_for_build_wheel=None,
            prepare_metadata_for_build_editable=None,
        )
        monkeypatch.setitem(sys.modules, 'setuptools', types.SimpleNamespace(build_meta=meta))
    spec.loader.exec_module(build_backend)
    fake = tmp_path / 'root'
    shutil.copytree(SKILLS, fake / 'packages/agent/skills')
    (fake / 'dist/assets/motion-templates').mkdir(parents=True)
    for name in ('three.min.js', 'LICENSE'):
        (fake / 'dist/assets/motion-templates' / name).write_text('ok', encoding='utf-8')
    (fake / 'packages/core/src/opendirector').mkdir(parents=True)
    monkeypatch.setattr(build_backend, 'ROOT', fake)
    monkeypatch.setattr(build_backend.shutil, 'which', lambda _: 'npm')
    monkeypatch.setattr(build_backend.subprocess, 'run', lambda *a, **k: None)
    monkeypatch.setenv('OPENDIRECTOR_DESKTOP_WHEEL', '1')
    build_backend.prepare_resources()
    source = _files(SKILLS)
    bundled = _files(fake / 'packages/core/src/opendirector/_bundled/skills')
    assert bundled == source
    manifest = (REPO / 'MANIFEST.in').read_text(encoding='utf-8')
    assert 'recursive-include packages/agent/skills *' in manifest


def test_category_playbooks_route_to_shared_stages_with_inline_fallbacks():
    for playbook in sorted(PLAYBOOKS):
        text = (SKILLS / playbook / 'SKILL.md').read_text(encoding='utf-8')
        headings = re.findall(r'^### (stage-[a-z-]+)$', text, re.MULTILINE)
        assert set(headings) == SHARED_STAGES
        assert len(headings) == len(SHARED_STAGES)
        sections = re.split(r'^### stage-[a-z-]+$', text, flags=re.MULTILINE)[1:]
        assert len(sections) == len(SHARED_STAGES)
        for section in sections:
            assert '不可用' in section or '缺失' in section or 'pending' in section
        playbook_paragraphs = _paragraphs(text)
        for stage in sorted(SHARED_STAGES):
            stage_text = (SKILLS / stage / 'SKILL.md').read_text(encoding='utf-8')
            assert not (_paragraphs(stage_text) & playbook_paragraphs)


@pytest.mark.parametrize('filename', [
    'skill-coverage-matrix.md', 'skill-coverage-matrix.zh-CN.md',
])
def test_skill_coverage_matrix_references_existing_evidence(filename):
    document = (REPO / 'docs' / 'development' / filename).read_text(encoding='utf-8')
    rows = []
    for line in document.splitlines():
        if not line.startswith('| `'):
            continue
        cells = [cell.strip() for cell in line.strip('|').split('|')]
        assert len(cells) == 5, line
        playbook, stage = (cell.strip('`') for cell in cells[:2])
        status, evidence, anchor = cells[2], cells[3], cells[4].strip('`')
        rows.append((playbook, stage, status, evidence, anchor))
    assert len(rows) == 12
    assert {(playbook, stage) for playbook, stage, _, _, _ in rows} == {
        (playbook, stage) for playbook in PLAYBOOKS for stage in SHARED_STAGES
    }
    for playbook, stage, status, evidence, anchor in rows:
        assert playbook in PLAYBOOKS and stage in SHARED_STAGES
        assert status in {'完整', '降级', '未覆盖（待评测）', '未覆盖', '不适用'}
        if status not in {'完整', '降级', '未覆盖（待评测）'}:
            continue
        match = re.fullmatch(r'\[`([^`]+)`\]\(([^)]+)\)', evidence)
        assert match, evidence
        case_id, link = match.groups()
        assert link == f'../../packages/agent/skills/{playbook}/evals/evals.json'
        assert (REPO / 'docs' / 'development' / link).resolve().is_file()
        evals = json.loads((SKILLS / playbook / 'evals/evals.json').read_text(encoding='utf-8'))
        assert case_id in {case['id'] for case in evals['cases']}
        text = (SKILLS / playbook / 'SKILL.md').read_text(encoding='utf-8')
        assert re.search(rf'^{re.escape(anchor)}$', text, re.MULTILINE), anchor


def test_skill_asset_import_kinds_and_eval_artifact_kinds_are_valid():
    media_kinds = {'text', 'image', 'video', 'audio', 'file'}
    eval_kinds = {'document', 'text', 'asset', 'image', 'video', 'audio', 'timeline', 'plan',
                  'verification', 'prompt', 'edit', 'commands'}
    suffix_kinds = {'.md': 'text', '.srt': 'text', '.json': 'text', '.txt': 'text',
                    '.mp3': 'audio', '.wav': 'audio', '.mp4': 'video'}
    for folder in sorted(SKILLS / name for name in PLAYBOOKS | SHARED_STAGES):
        document = (folder / 'SKILL.md').read_text(encoding='utf-8')
        for source, kind in re.findall(r'opendirector asset import ([^\s`]+) --kind ([a-z]+)', document):
            assert kind in media_kinds, (folder.name, source, kind)
            suffix = Path(source).suffix.lower()
            if suffix in suffix_kinds:
                assert kind == suffix_kinds[suffix], (folder.name, source, kind)
        evals = json.loads((folder / 'evals' / 'evals.json').read_text(encoding='utf-8'))
        for case in evals['cases']:
            artifacts = case.get('expect', {}).get('artifacts', [])
            for artifact in artifacts:
                assert artifact['kind'] in eval_kinds, (folder.name, case['id'], artifact)


def test_shared_skill_eval_prompts_name_expected_objects():
    for name in sorted(PLAYBOOKS | SHARED_STAGES):
        evals = json.loads((SKILLS / name / 'evals' / 'evals.json').read_text(encoding='utf-8'))
        for case in evals['cases']:
            for item in case['expect']['objects']:
                needle = item if isinstance(item, str) else item['name']
                assert needle.casefold() in case['prompt'].casefold(), (name, case['id'], needle)
