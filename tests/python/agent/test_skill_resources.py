"""Public skill documents and local helper identity."""
import os
import shutil
import stat
import subprocess
import sys

import pytest

from opendirector import installation
from opendirector.agent.skill_resources import helper_script, present
from opendirector.domain.projects import ProjectError
from process_helpers import directory_link


pytestmark = pytest.mark.cpu


def catalog(root, source='project'):
    return [dict(name=root.name, description='用例', source=source, filePath=str(root / 'SKILL.md'))]


@pytest.fixture
def skill(tmp_path):
    root = tmp_path / 'example'
    (root / 'references').mkdir(parents=True)
    (root / 'scripts').mkdir()
    (root / 'SKILL.md').write_text('Instructions', encoding='utf-8')
    (root / 'references/中文.md').write_text('工作流', encoding='utf-8')
    (root / 'scripts/helper.py').write_text('print(42)')
    (root / 'scripts/template.jinja').write_text('{{ name }}')
    return root


def test_public_catalog_and_content(skill):
    rows = catalog(skill)
    assert present(rows) == {'skills': [{'name': 'example', 'description': '用例', 'source': 'project'}]}
    result = present(rows, 'example')
    assert 'filePath' not in result
    assert result['instructions'] == 'Instructions'
    assert result['scripts'] == []
    assert result['scriptTrust'] == 'untrusted'
    assert result['resources'] == ['references/中文.md', 'scripts/template.jinja']
    with pytest.raises(ProjectError) as blocked:
        present(rows, 'example', 'scripts/helper.py')
    assert (blocked.value.status, blocked.value.code) == (403, 'skill_script_untrusted')
    assert present(rows, 'example', 'references/中文.md') == {
        'name': 'example', 'path': 'references/中文.md', 'content': '工作流',
        'digest': 'sha256:c71d0bca46eb0d78ca37dfddc72fde24393e653377e9a7168498ab3206dd5165'}
    for invalid, code in [([], 'skill_not_found'), (rows * 2, 'skill_ambiguous')]:
        with pytest.raises(ProjectError) as caught:
            present(invalid, 'example')
        assert caught.value.code == code


def test_digest_covers_listed_resources_and_ignores_untrusted_helper(skill, tmp_path):
    copy = shutil.copytree(skill, tmp_path / 'copy' / 'example')
    digest = present(catalog(skill), 'example')['digest']
    assert present(catalog(copy), 'example')['digest'] == digest
    (copy / 'scripts/helper.py').write_text('changed')
    assert present(catalog(copy), 'example')['digest'] == digest
    shutil.copyfile(skill / 'scripts/helper.py', copy / 'scripts/helper.py')
    for path in ['scripts/template.jinja', 'SKILL.md', 'references/中文.md']:
        (copy / path).write_text('changed')
        assert present(catalog(copy), 'example')['digest'] != digest
        shutil.copyfile(skill / path, copy / path)


def test_inline_present_matches_filesystem_digest_with_non_presentable_resource(skill):
    (skill / 'assets').mkdir()
    (skill / 'assets/poster.png').write_bytes(b'\x89PNG\r\n\x1a\n')
    rows = catalog(skill)
    legacy = present(rows, 'example')
    inline = {
        'name': 'example', 'description': '用例', 'source': 'project',
        'document': 'Instructions',
        'resources': [
            {'path': 'references/中文.md', 'data': '工作流'.encode('utf-8')},
            {'path': 'scripts/helper.py', 'data': b'print(42)'},
            {'path': 'scripts/template.jinja', 'data': b'{{ name }}'},
            {'path': 'assets/poster.png', 'data': b'\x89PNG\r\n\x1a\n'},
        ],
    }
    projected = present([inline], 'example')
    assert projected['digest'] == legacy['digest']
    assert projected['instructions'] == legacy['instructions']
    assert projected['resources'] == legacy['resources']
    assert projected['scripts'] == legacy['scripts']


def test_block_aliases_and_non_resources(skill, tmp_path):
    directory_link(skill / 'references/alias', tmp_path)
    (tmp_path / 'outside.md').write_text('secret')
    os.link(tmp_path / 'outside.md', skill / 'references/linked.md')
    (skill / 'references/.secret.md').write_text('hidden')
    (skill / 'credentials.json').write_text('{}')
    if hasattr(os, 'mkfifo'):
        os.mkfifo(skill / 'references/pipe.txt')
    rows = catalog(skill)
    resources = present(rows, 'example')['resources']
    for path in ['references/alias/outside.md', 'references/linked.md', 'references/pipe.txt',
                 'references/.secret.md', 'credentials.json', '../outside.md', 'scripts/../SKILL.md',
                 'scripts\\helper.py', '/SKILL.md', 'C:/SKILL.md', 'SKILL.md:stream', '']:
        assert path not in resources
        with pytest.raises(ProjectError) as caught:
            present(rows, 'example', path)
        assert caught.value.code == 'skill_resource_unavailable'


def test_only_local_builtin_scripts_can_run(skill, tmp_path, monkeypatch):
    monkeypatch.setattr(installation, 'builtin_skills', lambda: tmp_path)
    local = catalog(skill, 'builtin')
    assert present(local, 'example')['scripts'] == ['scripts/helper.py']
    helper = helper_script(local, 'example', 'scripts/helper.py')
    assert helper != skill / 'scripts/helper.py'
    assert helper.read_bytes() == (skill / 'scripts/helper.py').read_bytes()
    assert stat.S_IMODE(helper.stat().st_mode) == 0o500
    other = shutil.copytree(skill, tmp_path / 'workspace' / 'example')
    for rows in [catalog(skill), catalog(other, 'workspace'), catalog(other, 'builtin')]:
        with pytest.raises(ProjectError) as caught:
            helper_script(rows, 'example', 'scripts/helper.py')
        assert caught.value.code == 'skill_script_forbidden'
    for path in ['scripts/../scripts/helper.py', 'scripts/template.jinja', 'references/helper.py']:
        with pytest.raises(ProjectError):
            helper_script(local, 'example', path)


def test_local_builtin_helper_copies_sibling_scripts_and_resources(tmp_path, monkeypatch):
    monkeypatch.setattr(installation, 'builtin_skills', lambda: tmp_path)
    root = tmp_path / 'multi'
    (root / 'scripts').mkdir(parents=True)
    (root / 'references').mkdir()
    (root / 'SKILL.md').write_text('Instructions', encoding='utf-8')
    (root / 'references/note.txt').write_text('note-ok\n', encoding='utf-8')
    (root / 'scripts/sibling.py').write_text("value = 'builtin-sibling'\n", encoding='utf-8')
    run_text = (
        "import runpy, sys\n"
        "from pathlib import Path\n"
        "value = runpy.run_path(str(Path(__file__).with_name('sibling.py')))['value']\n"
        "note = Path(__file__).parents[1].joinpath('references', 'note.txt').read_text().strip()\n"
        "print(value, note, *sys.argv[1:])\n"
    )
    (root / 'scripts/run.py').write_text(run_text, encoding='utf-8')
    helper = helper_script(catalog(root, 'builtin'), 'multi', 'scripts/run.py')
    assert helper != root / 'scripts/run.py'
    assert (helper.parent / 'sibling.py').read_text(encoding='utf-8') == "value = 'builtin-sibling'\n"
    assert (helper.parents[1] / 'references/note.txt').read_text(encoding='utf-8') == 'note-ok\n'
    result = subprocess.run([sys.executable, '-I', '-B', str(helper), 'arg'],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == 'builtin-sibling note-ok arg'


def test_invalid_text_and_oversized_resource(skill):
    for data, code in [(b'\xff', 'skill_resource_unavailable'), (b'a' * 1_048_577, 'skill_resource_too_large')]:
        (skill / 'references/data.txt').write_bytes(data)
        with pytest.raises(ProjectError) as caught:
            present(catalog(skill), 'example', 'references/data.txt')
        assert caught.value.code == code
