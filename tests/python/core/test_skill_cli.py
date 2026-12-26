"""Skill discovery and content across the standalone CLI, HTTP and agent turns."""
import asyncio
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from opendirector import cli, installation
from opendirector.agent.cli_transport import turn_environment
from opendirector.agent.context import RunContext
from opendirector.agent.gateway import ToolGateway
from opendirector.agent.skill_snapshot import prepare_skills
from opendirector.agent.tools import AgentTools
from opendirector.domain.creation.commands import parse_command
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector_api.main import create_app

pytestmark = pytest.mark.cpu


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    root = tmp_path / 'installed' / 'demo'
    (root / 'scripts').mkdir(parents=True)
    (root / 'SKILL.md').write_text('---\nname: demo\ndescription: Plan\n---\nPlan a shot.')
    (root / 'scripts/check.py').write_text('import sys\nprint(sys.argv[1:])\nsys.exit(7)')
    (root / 'SKILL.zh.md').write_text('规划镜头', encoding='utf-8')
    rows = [dict(name='demo', description='Plan', source='builtin', filePath=str(root / 'SKILL.md'))]
    monkeypatch.setattr(installation, 'builtin_skills', lambda: root.parent)
    monkeypatch.setattr('opendirector.agent.skills.builtin_skills', lambda: root.parent)
    for key in ('OPENDIRECTOR_AGENT_HOST', 'OPENDIRECTOR_AGENT_SOCKET', 'OPENDIRECTOR_PROJECT_ID'):
        monkeypatch.delenv(key, raising=False)
    return rows


def invoke(*args):
    result = CliRunner().invoke(cli.app, list(args))
    assert result.exit_code == 0, result.exception
    return json.loads(result.output)


def test_offline_skills_and_helper_arguments(catalog, capfd):
    assert invoke('skill', 'list') == {'skills': [dict(name='demo', description='Plan', source='builtin')]}
    assert invoke('skill', 'show', 'demo')['scripts'] == ['scripts/check.py']
    assert invoke('skill', 'read', 'demo', 'SKILL.zh.md')['content'] == '规划镜头'
    result = CliRunner().invoke(cli.app, ['skill', 'exec', 'demo', 'scripts/check.py', '--', '--fps', 'a b'])
    assert result.exit_code == 7
    assert "['--fps', 'a b']" in capfd.readouterr().out + result.output


def test_project_skill_reads_and_version_check(catalog, tmp_path, monkeypatch):
    remote = shutil.copytree(Path(catalog[0]['filePath']).parent, tmp_path / 'remote')
    selected = dict(catalog[0], source='project', filePath=str(remote / 'SKILL.md'))

    async def discover(*_):
        return [selected]

    monkeypatch.setattr('opendirector_api.agent.skills', discover)
    pid = str(uuid4())
    prefix = ['--url', 'http://testserver', '--project', pid, 'skill']
    url = f'/api/creation/projects/{pid}'
    with TestClient(create_app(LocalProjects(tmp_path)), headers={
            'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': str(uuid4())}) as api:
        assert api.post(url + '/commands', json={'type': 'project.create', 'projectId': pid,
            'commandId': str(uuid4()), 'payload': {'name': 'Skill test'}}).status_code == 200

        def forward(request):
            assert request.method == 'GET'
            return api.get(str(request.url.path), params=request.url.params, headers=dict(request.headers))

        client = httpx.Client
        monkeypatch.setattr(cli.httpx, 'Client', lambda **kw: client(**kw, transport=httpx.MockTransport(forward)))
        assert invoke(*prefix, 'list')['skills'][0]['source'] == 'project'
        assert invoke(*prefix, 'show', 'demo')['scripts'] == []
        assert invoke(*prefix, 'read', 'demo', 'SKILL.zh.md')['content'] == '规划镜头'
        result = CliRunner().invoke(cli.app, [*prefix, 'exec', 'demo', 'scripts/check.py'])
        assert isinstance(result.exception, ProjectError)
        assert result.exception.code == 'skill_script_untrusted'
        selected['source'] = 'builtin'
        (remote / 'scripts/check.py').write_text('print(42)')
        result = CliRunner().invoke(cli.app, [*prefix, 'exec', 'demo', 'scripts/check.py'])
        assert isinstance(result.exception, ProjectError)
        assert result.exception.code == 'skill_version_mismatch'
        for language, message in [('zh-CN', '技能资源'), ('en-US', 'skill resource')]:
            failure = api.get(url + '/assistant/skills', params={'name': 'demo', 'path': '../secret.md'},
                              headers={'Accept-Language': language})
            assert failure.status_code == 404
            assert failure.json()['code'] == 'skill_resource_unavailable'
            assert message in failure.json()['detail']


def offline_contract_package(root, name, body, *, surface='selectable', dependencies=(),
                            resources=None, sidecar=None):
    folder = root / name
    folder.mkdir(parents=True)
    document = f'---\nname: {name}\ndescription: {name} skill\n---\n{body}'
    files = {'SKILL.md': document.encode('utf-8')}
    for path, content in (resources or {}).items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding='utf-8')
        files[path] = content.encode('utf-8')
    (folder / 'SKILL.md').write_text(document, encoding='utf-8')
    declared = []
    for path in sorted(files):
        if path == 'SKILL.md':
            continue
        data = files[path]
        declared.append({
            'path': path, 'role': 'reference', 'load': 'turn', 'executable': False,
            'size': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
        })
    contract = {
        'schemaVersion': 1, 'name': name,
        'displayName': {'zh-CN': name, 'en-US': name},
        'description': {'zh-CN': name, 'en-US': name},
        'version': '1.0.0', 'license': 'MIT', 'compatibleRuntime': ['*'],
        'dependencies': list(dependencies), 'resources': declared, 'entry': 'SKILL.md',
        'checksums': {
            'SKILL.md': hashlib.sha256(files['SKILL.md']).hexdigest(),
            **{item['path']: item['sha256'] for item in declared},
        },
        'surface': surface, 'promptOptimization': None,
    }
    if sidecar is None:
        sidecar = json.dumps(contract, ensure_ascii=False, sort_keys=True)
    (folder / 'skill.json').write_text(sidecar, encoding='utf-8')
    return folder


def test_offline_skill_list_hides_dependency_stages(tmp_path, monkeypatch):
    builtin = tmp_path / 'installed'
    offline_contract_package(builtin, 'parent', 'Parent body.\n', resources={'references/guide.md': 'Guide\n'})
    stage = offline_contract_package(
        builtin, 'stage', 'Stage body.\n', surface='dependency',
        resources={'evals/evals.json': '{"cases": []}'})
    offline_contract_package(builtin, 'malformed', 'Malformed body.\n', sidecar='{"surface": "dependency"}')
    mismatch = offline_contract_package(builtin, 'mismatch', 'Mismatch body.\n')
    (mismatch / 'references').mkdir()
    (mismatch / 'references/extra.md').write_text('Extra\n', encoding='utf-8')
    offline_contract_package(
        builtin, 'oversized', 'Oversized body.\n',
        sidecar='{"surface": "selectable"}' + ' ' * 17000)
    monkeypatch.setattr(installation, 'builtin_skills', lambda: builtin)
    monkeypatch.setattr('opendirector.agent.skills.builtin_skills', lambda: builtin)
    for key in ('OPENDIRECTOR_AGENT_HOST', 'OPENDIRECTOR_AGENT_SOCKET', 'OPENDIRECTOR_PROJECT_ID'):
        monkeypatch.delenv(key, raising=False)
    assert invoke('skill', 'list') == {'skills': [dict(name='parent', description='parent skill', source='builtin')]}
    assert invoke('skill', 'show', 'stage')['instructions'].endswith('Stage body.\n')
    for name in ('malformed', 'mismatch', 'oversized'):
        result = CliRunner().invoke(cli.app, ['skill', 'show', name])
        assert isinstance(result.exception, ProjectError)
        assert result.exception.status == (413 if name == 'oversized' else 422)
        assert result.exception.code == ('skill_too_large' if name == 'oversized' else 'skill_contract_invalid')
    assert stage.exists()


def test_agent_cli_reads_turn_snapshot(catalog, tmp_path):
    async def run():
        work = tmp_path / 'work'
        context = RunContext(runtime='codex', project_id=uuid4(), turn_id=uuid4(), session=str(uuid4()),
            directory=tmp_path, config=None, messages=[], selected_skills=[], skills=catalog)
        projects = CreationProjects(LocalProjects(tmp_path))
        projects.execute(parse_command(dict(type='project.create', projectId=context.project_id,
            commandId=uuid4(), payload={'name': 'Snapshot'})), source='ui')
        gateway = ToolGateway(AgentTools(projects, None, ModelConfigs(tmp_path)), context)
        gateway.roots = prepare_skills(work, catalog)
        Path(catalog[0]['filePath']).write_text('Later changes')
        async with turn_environment(work, gateway, asyncio.Queue(), socket_dir) as env:
            return await asyncio.to_thread(subprocess.run, [sys.executable, '-m', 'opendirector.cli',
                'skill', 'show', 'demo'], capture_output=True, env=env, timeout=30)

    with TemporaryDirectory() as socket_dir:
        result = asyncio.run(run())
    assert result.returncode == 0, result.stderr or result.stdout
    assert json.loads(result.stdout)['instructions'].endswith('Plan a shot.')


def cli_contract_files(name, script_text, extra_scripts=(), script_path='scripts/run.py'):
    from hashlib import sha256
    document = f'---\nname: {name}\ndescription: Cli script\n---\n\nUse it.\n'
    files = {'SKILL.md': document.encode('utf-8')}
    declared = []
    for path, content in [(script_path, script_text), *extra_scripts]:
        data = content.encode('utf-8')
        files[path] = data
        declared.append({
            'path': path, 'role': 'script', 'load': 'turn', 'executable': True,
            'size': len(data), 'sha256': sha256(data).hexdigest(),
        })
    contract = {
        'schemaVersion': 1,
        'name': name,
        'displayName': {'zh-CN': '命令行技能', 'en-US': 'Cli Skill'},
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
    files['skill.json'] = json.dumps(contract, ensure_ascii=False, sort_keys=True).encode('utf-8')
    return files


def test_cli_fallback_executes_confirmed_materialized_script_and_rejects_tamper(
        catalog, tmp_path, monkeypatch, capfd):
    from project_paths import project_dir

    name = 'Project-Cli'
    script_text = (
        'import runpy, sys\n'
        'from pathlib import Path\n'
        "value = runpy.run_path(str(Path(__file__).with_name('sibling.py')))['value']\n"
        "print('cli-ok', value, *sys.argv[1:])\n"
    )
    sibling_text = "value = 'cli-sibling'\n"
    pid = str(uuid4())
    with TestClient(create_app(LocalProjects(tmp_path)), headers={
            'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': str(uuid4())}) as api:
        assert api.post(f'/api/creation/projects/{pid}/commands', json={
            'type': 'project.create', 'projectId': pid, 'commandId': str(uuid4()),
            'payload': {'name': 'Cli fallback'}}).status_code == 200
        folder = project_dir(tmp_path, pid) / '.opendirector' / 'skills' / name
        for relative, content in cli_contract_files(
                name, script_text, extra_scripts=[('scripts/sibling.py', sibling_text)]).items():
            target = folder / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        listing = api.get('/api/library/skills', params={
            'source': 'project', 'projectId': pid, 'layer': 'project'}).json()['items']
        row = next(item for item in listing if item['name'] == name)
        trust = api.post(f"/api/library/skills/{row['id']}/trust", json={
            'operationId': 'cli-fallback-trust', 'expectedVersion': 1,
            'documentFingerprint': row['documentFingerprint'], 'projectId': pid})
        assert trust.status_code == 200, trust.text

        def forward(request):
            assert request.method == 'GET'
            return api.get(str(request.url.path), params=request.url.params,
                           headers=dict(request.headers))

        client = httpx.Client
        monkeypatch.setattr(cli.httpx, 'Client',
                            lambda **kw: client(**kw, transport=httpx.MockTransport(forward)))
        work = tmp_path / 'turn-work'
        materialized = work / '.agents' / 'skills' / name
        (materialized / 'scripts').mkdir(parents=True)
        script = materialized / 'scripts' / 'run.py'
        script.write_text(script_text, encoding='utf-8')
        sibling = materialized / 'scripts' / 'sibling.py'
        sibling.write_text(sibling_text, encoding='utf-8')
        monkeypatch.setenv('OPENDIRECTOR_SKILL_ROOT', str(work / '.agents' / 'skills'))
        prefix = ['--url', 'http://testserver', '--project', pid, 'skill']
        result = CliRunner().invoke(cli.app, [*prefix, 'exec', name, 'scripts/run.py', '--', 'cli'])
        assert result.exit_code == 0, result.exception
        assert 'cli-ok cli-sibling cli' in capfd.readouterr().out + result.output
        sibling.write_text("value = 'tampered'\n", encoding='utf-8')
        sibling_tampered = CliRunner().invoke(cli.app, [*prefix, 'exec', name, 'scripts/run.py'])
        assert isinstance(sibling_tampered.exception, ProjectError)
        assert sibling_tampered.exception.code == 'skill_script_forbidden'
        sibling.write_text(sibling_text, encoding='utf-8')
        script.unlink()
        script.write_text('print("tampered")\n', encoding='utf-8')
        tampered = CliRunner().invoke(cli.app, [*prefix, 'exec', name, 'scripts/run.py'])
        assert isinstance(tampered.exception, ProjectError)
        assert tampered.exception.code == 'skill_script_forbidden'


def test_turn_environment_sets_materialized_skill_root(catalog, tmp_path):
    from tempfile import TemporaryDirectory

    async def run(socket_dir):
        work = tmp_path / 'work'
        context = RunContext(runtime='codex', project_id=uuid4(), turn_id=uuid4(),
                             session=str(uuid4()), directory=tmp_path, config=None, messages=[],
                             selected_skills=[], skills=catalog)
        projects = CreationProjects(LocalProjects(tmp_path))
        projects.execute(parse_command(dict(type='project.create', projectId=context.project_id,
            commandId=uuid4(), payload={'name': 'Environment'})), source='ui')
        gateway = ToolGateway(AgentTools(projects, None, ModelConfigs(tmp_path)), context)
        gateway.roots = prepare_skills(work, catalog)
        async with turn_environment(work, gateway, asyncio.Queue(), socket_dir) as env:
            return env.get('OPENDIRECTOR_SKILL_ROOT')

    with TemporaryDirectory() as socket_dir:
        value = asyncio.run(run(socket_dir))
    assert value == str(tmp_path / 'work' / '.agents' / 'skills')

def test_cli_collision_with_builtin_executes_confirmed_project_scripts(
        catalog, tmp_path, monkeypatch, capfd):
    from project_paths import project_dir

    name = 'demo'
    check_text = 'print("project-collision")\n'
    extra = [('scripts/run.py', 'import sys\nprint("project-run", *sys.argv[1:])\n')]
    pid = str(uuid4())
    with TestClient(create_app(LocalProjects(tmp_path)), headers={
            'X-OpenDirector-Request': '1', 'X-OpenDirector-Session': str(uuid4())}) as api:
        assert api.post(f'/api/creation/projects/{pid}/commands', json={
            'type': 'project.create', 'projectId': pid, 'commandId': str(uuid4()),
            'payload': {'name': 'Cli collision'}}).status_code == 200
        folder = project_dir(tmp_path, pid) / '.opendirector' / 'skills' / name
        for relative, content in cli_contract_files(
                name, check_text, extra_scripts=extra, script_path='scripts/check.py').items():
            target = folder / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        listing = api.get('/api/library/skills', params={
            'source': 'project', 'projectId': pid, 'layer': 'project'}).json()['items']
        row = next(item for item in listing if item['name'] == name)

        def forward(request):
            assert request.method == 'GET'
            return api.get(str(request.url.path), params=request.url.params,
                           headers=dict(request.headers))

        client = httpx.Client
        monkeypatch.setattr(cli.httpx, 'Client',
                            lambda **kw: client(**kw, transport=httpx.MockTransport(forward)))
        work = tmp_path / 'turn-work'
        materialized = work / '.agents' / 'skills' / name
        materialized.mkdir(parents=True)
        for path, content in [('scripts/check.py', check_text), *extra]:
            target = materialized / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding='utf-8')
        monkeypatch.setenv('OPENDIRECTOR_SKILL_ROOT', str(work / '.agents' / 'skills'))
        prefix = ['--url', 'http://testserver', '--project', pid, 'skill']
        for script in ('scripts/check.py', 'scripts/run.py'):
            untrusted = CliRunner().invoke(cli.app, [*prefix, 'exec', name, script])
            assert isinstance(untrusted.exception, ProjectError)
            assert untrusted.exception.code == 'skill_script_untrusted'
        for script in ('scripts/missing.py', 'README.md'):
            forbidden = CliRunner().invoke(cli.app, [*prefix, 'exec', name, script])
            assert isinstance(forbidden.exception, ProjectError)
            assert forbidden.exception.code == 'skill_script_forbidden'
        trust = api.post(f"/api/library/skills/{row['id']}/trust", json={
            'operationId': 'cli-collision-trust', 'expectedVersion': 1,
            'documentFingerprint': row['documentFingerprint'], 'projectId': pid})
        assert trust.status_code == 200, trust.text
        for script, expected in (('scripts/check.py', 'project-collision'),
                                 ('scripts/run.py', 'project-run')):
            result = CliRunner().invoke(cli.app, [*prefix, 'exec', name, script])
            assert result.exit_code == 0, result.exception
            assert expected in capfd.readouterr().out + result.output
