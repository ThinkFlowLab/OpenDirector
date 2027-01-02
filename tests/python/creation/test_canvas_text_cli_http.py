"""Real CLI bridge and listening API coverage, separate from TestClient adapters."""
import asyncio
import json
import socket
import sys
import tempfile
from uuid import uuid4

import httpx
import pytest
import uvicorn

from opendirector import cli
from opendirector.agent import cli_transport
from opendirector.agent.context import RunContext
from opendirector.agent.gateway import ToolGateway
from opendirector.agent.tools import AgentTools
from opendirector.domain.creation.commands import parse_command
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.model_configs import ModelConfigs
from opendirector_api.localization import localized_error_for_language
from opendirector_api.main import create_app


pytestmark = pytest.mark.cpu


@pytest.mark.merge
@pytest.mark.parametrize('listening', [True, False], ids=['listening-api', 'closed-api'])
def test_live_cli_complete_source_uses_http_listener(tmp_path, monkeypatch, listening):
    for key in ('OPENDIRECTOR_AGENT_SOCKET', 'OPENDIRECTOR_AGENT_HOST', 'OPENDIRECTOR_AGENT_PORT'):
        monkeypatch.delenv(key, raising=False)

    async def check():
        local = LocalProjects(tmp_path)
        projects = CreationProjects(local)
        pid, session = uuid4(), str(uuid4())
        projects.execute(parse_command(dict(type='project.create', projectId=pid,
            commandId=uuid4(), payload=dict(name='Real HTTP Markdown CLI'))))
        projects.open(pid, session)
        with local.transaction() as db:
            directory, _, _ = projects._load(db, pid)
        run = RunContext(runtime='codex', project_id=pid, turn_id=uuid4(), session=session,
            directory=directory, config=None, messages=[], selected_skills=[])
        gateway = ToolGateway(AgentTools(projects, None, ModelConfigs(tmp_path)), run)
        app = create_app(local)
        content_requests = []

        with socket.socket() as listener, tempfile.TemporaryDirectory() as temporary:
            listener.bind(('127.0.0.1', 0))
            address = listener.getsockname()
            url = f'http://{address[0]}:{address[1]}'

            @app.middleware('http')
            async def count_source_reads(request, call_next):
                if request.url.path.endswith('/content'):
                    assert request.scope['server'] == address
                    content_requests.append(request.url.path)
                return await call_next(request)

            server = uvicorn.Server(uvicorn.Config(app, log_level='error', ws='none'))
            serving = asyncio.create_task(server.serve(sockets=[listener])) if listening else None
            if not listening:
                listener.close()
            try:
                if serving:
                    async with asyncio.timeout(10):
                        while not server.started:
                            if serving.done():
                                await serving
                                pytest.fail('API exited before listening')
                            await asyncio.sleep(0.01)
                async with cli_transport.turn_environment(tmp_path, gateway, asyncio.Queue(), temporary) as env:
                    env['OPENDIRECTOR_API_URL'] = url
                    env['OPENDIRECTOR_LANGUAGE'] = 'en-US'
                    env.pop('OPENDIRECTOR_SESSION', None)

                    async def invoke(*args, status=0):
                        projects.heartbeat(session, pid)
                        process = await asyncio.create_subprocess_exec(sys.executable, '-m', 'opendirector.cli',
                            '--project', str(pid), 'canvas', 'text', *args, env=env,
                            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                        try:
                            stdout, stderr = await asyncio.wait_for(process.communicate(), 10)
                        finally:
                            if process.returncode is None:
                                process.kill()
                                await process.wait()
                        assert process.returncode == status, (stdout, stderr)
                        return json.loads(stdout)

                    source = ('\ufeff# 第一节\r\nOriginal\r\n\r\n## Second\r\n' + '完整 source\r\n' * 6000
                              + '\r\n## Third\r\n```js\r\nconst x = "quotes `ticks`";\r\n```\r\n').encode('utf-8')
                    assert len(source) > 64 * 1024
                    path = tmp_path / 'source.md'
                    path.write_bytes(source)
                    created = await invoke('create', '--file', str(path), '--x', '15', '--y', '-20',
                        '--width', '480', '--height', '320')
                    item_id = created['itemId']
                    assert created['status'] == 'applied'
                    item, = projects.snapshot(pid).canvasItems
                    assert str(item.id) == item_id
                    assert (item.width, item.height, item.revision) == (480, 320, 1)
                    assert created['canvasItems'][0]['revision'] == 1
                    shown = await invoke('show', '--id', item_id, status=0 if listening else 1)
                    if not listening:
                        # Negative control: the bridge works, but a closed HTTP port cannot read source.
                        assert 'running API' in shown['error'] and url in shown['error']
                        assert shown['code'] == 'asset_text_api_unavailable'
                        assert not content_requests
                        return
                    assert shown['text'].encode('utf-8') == source
                    assert (shown['width'], shown['height'], shown['revision']) == (480, 320, 1)
                    revised = source.replace(b'Original', b'Revised', 1)
                    path.write_bytes(revised)
                    updated = await invoke('update', '--id', item_id, '--file', str(path),
                        '--expected-version', shown['expectedVersion'])
                    assert updated['status'] == 'applied' and updated['canvasItems'][0]['revision'] == 2
                    after = await invoke('show', '--id', item_id)
                    assert after['text'].encode('utf-8') == revised
                    assert (after['width'], after['height'], after['revision']) == (480, 320, 2)
                    reopened = CreationProjects(LocalProjects(tmp_path)).snapshot(pid)
                    item, = reopened.canvasItems
                    assert (item.width, item.height, item.revision) == (480, 320, 2)
                    assert len(content_requests) == 2
                    assert all(path.startswith(f'/api/creation/projects/{pid}/assets/') for path in content_requests)
                    names = {json.loads(identity)[0] for identity, _ in gateway.calls.values()}
                    assert names == {'execute_command', 'query'}
            finally:
                server.should_exit = True
                if serving:
                    await asyncio.wait_for(serving, 10)

    asyncio.run(check())


@pytest.mark.ready
@pytest.mark.parametrize('language,hint', [('en-US', 'running API'), ('zh-CN', '正在运行的 API')], ids=['en-US', 'zh-CN'])
def test_unreachable_source_read_has_localized_api_hint(language, hint, monkeypatch, capsys):
    monkeypatch.setenv('OPENDIRECTOR_LANGUAGE', language)
    with socket.socket() as closed:
        closed.bind(('127.0.0.1', 0))
        url = f'http://127.0.0.1:{closed.getsockname()[1]}'
        closed.close()
        client = cli.Client(uuid4(), url, None, None)
        try:
            with pytest.raises(ProjectError) as failure:
                cli.text_content(client, uuid4())
            assert failure.value.code == 'asset_text_api_unavailable'
            assert hint in str(failure.value) and url in str(failure.value)
            assert 'canvas text show' in str(failure.value)
            localized = localized_error_for_language(language, chinese=str(failure.value),
                status=failure.value.status, code=failure.value.code)
            assert hint in localized
            monkeypatch.setattr(cli, 'app', lambda **kwargs: cli.text_content(client, uuid4()))
            with pytest.raises(SystemExit) as exit:
                cli.main()
            assert exit.value.code == 1
            payload = json.loads(capsys.readouterr().out)
            assert payload['code'] == 'asset_text_api_unavailable'
            assert hint in payload['error'] and url in payload['error']
        finally:
            client.http.close()


@pytest.mark.ready
@pytest.mark.parametrize('body', [b'', b' \r\n', b'{"detail":"","code":"proxy_error"}'],
                         ids=['empty-body', 'whitespace-body', 'empty-detail'])
def test_empty_http_failure_has_status_and_url(body, monkeypatch, capsys):
    client = cli.Client(uuid4(), 'http://api.test', None, None)
    client.http.close()
    with httpx.Client(base_url='http://api.test', transport=httpx.MockTransport(
            lambda request: httpx.Response(502, content=body))) as client.http:
        monkeypatch.setattr(cli, 'app', lambda **kwargs: cli.text_content(client, uuid4()))
        with pytest.raises(SystemExit) as exit:
            cli.main()
        assert exit.value.code == 1
        payload = json.loads(capsys.readouterr().out)
        assert payload['error'].strip(), payload
        assert '502' in payload['error'] and any(part.startswith('http://api.test/') for part in payload['error'].split())
        if body.startswith(b'{'):
            assert payload['code'] == 'proxy_error'


@pytest.mark.parametrize('title,file,previous_name,expected', [
    ('开场', 'opening.md', None, '开场.md'),
    ('  结尾  ', 'ending.md', None, '结尾.md'),
    ('notes.md', 'x.md', None, 'notes.md'),
    ('notes.TXT', 'x.md', None, 'notes.md'),
    (None, '/tmp/drafts/opening.md', None, 'opening.md'),
    ('', 'opening.txt', None, 'opening.md'),
    (None, '-', None, 'text.md'),
    ('   ', '-', None, 'text.md'),
    ('.md', 'opening.md', None, 'opening.md'),
    ('a/b\\c\x01', 'x.md', None, 'a_b_c_.md'),
    (None, 'revised.md', '开场.md', '开场.md'),
    (None, 'revised.md', 'notes.txt', 'notes.txt'),
    ('ignored', 'revised.md', 'Notes.MD', 'Notes.MD'),
    ('ignored', 'revised.md', 'text.md', 'text.md'),
    ('x' * 300, 'x.md', None, 'x' * 252 + '.md'),
    (None, '-', 'text.md', 'text.md'),
    (None, 'revised.md', 'captions.srt', 'revised.md'),
    (None, '-', 'captions.srt', 'text.md'),
    (None, 'revised.md', 'notes', 'revised.md'),
    (None, '-', 'notes', 'text.md'),
    (None, 'revised.md', '.md', 'revised.md'),
], ids=['title', 'title-trimmed', 'title-md', 'title-txt', 'file-name', 'file-txt', 'stdin',
        'blank-stdin', 'title-only-suffix', 'invalid-characters', 'update-keeps-previous',
        'update-keeps-txt-name', 'update-keeps-uppercase-suffix', 'update-keeps-legacy-name',
        'long-title', 'legacy-stdin', 'update-non-markdown-previous', 'update-non-markdown-previous-stdin',
        'update-extensionless-previous', 'update-extensionless-previous-stdin', 'update-dot-only-previous'])
def test_text_asset_name_prefers_previous_then_title_then_file(title, file, previous_name, expected):
    from pathlib import Path
    assert cli.text_asset_name(title, Path(file), previous_name) == expected


@pytest.mark.parametrize('error', [
    ProjectError('missing', 404, code='missing_object'),
    OSError('disconnected'),
    httpx.ConnectError('unreachable'),
], ids=['project-error', 'os-error', 'http-error'])
def test_previous_text_asset_name_falls_back_on_query_error(error):
    from pathlib import Path

    class FailingClient:
        def query(self, kind, **arguments):
            raise error

    previous_name = cli.previous_text_asset_name(FailingClient(), {'assetId': str(uuid4())})
    assert previous_name is None
    assert cli.text_asset_name(file=Path('revised.md'), previous_name=previous_name) == 'revised.md'


def test_cli_text_asset_names_follow_titles_and_survive_updates(tmp_path, monkeypatch):
    for key in ('OPENDIRECTOR_AGENT_SOCKET', 'OPENDIRECTOR_AGENT_HOST', 'OPENDIRECTOR_AGENT_PORT'):
        monkeypatch.delenv(key, raising=False)

    async def check():
        local = LocalProjects(tmp_path)
        projects = CreationProjects(local)
        pid, session = uuid4(), str(uuid4())
        projects.execute(parse_command(dict(type='project.create', projectId=pid,
            commandId=uuid4(), payload=dict(name='Text asset names'))))
        projects.open(pid, session)
        with local.transaction() as db:
            directory, _, _ = projects._load(db, pid)
        run = RunContext(runtime='codex', project_id=pid, turn_id=uuid4(), session=session,
            directory=directory, config=None, messages=[], selected_skills=[])
        gateway = ToolGateway(AgentTools(projects, None, ModelConfigs(tmp_path)), run)

        def names():
            return sorted(asset.name for asset in projects.snapshot(pid).assets if asset.kind == 'text')

        with tempfile.TemporaryDirectory() as temporary:
            async with cli_transport.turn_environment(tmp_path, gateway, asyncio.Queue(), temporary) as env:
                env.pop('OPENDIRECTOR_SESSION', None)

                async def invoke(*args):
                    projects.heartbeat(session, pid)
                    process = await asyncio.create_subprocess_exec(sys.executable, '-m', 'opendirector.cli',
                        '--project', str(pid), 'canvas', 'text', *args, env=env,
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                    stdout, stderr = await asyncio.wait_for(process.communicate(), 20)
                    assert process.returncode == 0, (stdout, stderr)
                    return json.loads(stdout)

                opening, ending = tmp_path / 'opening.md', tmp_path / 'ending.md'
                opening.write_text('# 开场', encoding='utf-8')
                ending.write_text('# 结尾', encoding='utf-8')
                created = await invoke('create', '--file', str(opening), '--title', '开场', '--x', '120', '--y', '380')
                await invoke('create', '--file', str(ending), '--x', '520', '--y', '380')
                assert names() == sorted(['ending.md', '开场.md'])

                item_id = created['itemId']
                item, = [item for item in projects.snapshot(pid).canvasItems if str(item.id) == item_id]
                revised = tmp_path / 'revised.md'
                revised.write_text('# 开场（改）', encoding='utf-8')
                updated = await invoke('update', '--id', item_id, '--file', str(revised),
                    '--expected-version', f'canvas_item:{item_id}:{item.revision}')
                assert updated['status'] == 'applied'
                assert names() == sorted(['ending.md', '开场.md', '开场.md'])
                bound = [item for item in projects.snapshot(pid).canvasItems if str(item.id) == item_id][0]
                current = bound.binding.objectRef.assetId
                current_asset = next(asset for asset in projects.snapshot(pid).assets if asset.id == current)
                assert current_asset.name == '开场.md'

    asyncio.run(check())


@pytest.mark.parametrize('saved_name', ['notes.txt', 'Notes.MD'])
def test_cli_text_update_keeps_noncanonical_previous_asset_name(tmp_path, monkeypatch, saved_name):
    for key in ('OPENDIRECTOR_AGENT_SOCKET', 'OPENDIRECTOR_AGENT_HOST', 'OPENDIRECTOR_AGENT_PORT'):
        monkeypatch.delenv(key, raising=False)

    async def check():
        local = LocalProjects(tmp_path)
        projects = CreationProjects(local)
        pid, session = uuid4(), str(uuid4())
        projects.execute(parse_command(dict(type='project.create', projectId=pid,
            commandId=uuid4(), payload=dict(name='Noncanonical text asset names'))))
        projects.open(pid, session)
        with local.transaction() as db:
            directory, _, _ = projects._load(db, pid)
        run = RunContext(runtime='codex', project_id=pid, turn_id=uuid4(), session=session,
            directory=directory, config=None, messages=[], selected_skills=[])
        gateway = ToolGateway(AgentTools(projects, None, ModelConfigs(tmp_path)), run)

        with tempfile.TemporaryDirectory() as temporary:
            async with cli_transport.turn_environment(tmp_path, gateway, asyncio.Queue(), temporary) as env:
                env.pop('OPENDIRECTOR_SESSION', None)

                async def invoke(*args):
                    projects.heartbeat(session, pid)
                    process = await asyncio.create_subprocess_exec(sys.executable, '-m', 'opendirector.cli',
                        '--project', str(pid), 'canvas', 'text', *args, env=env,
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                    stdout, stderr = await asyncio.wait_for(process.communicate(), 20)
                    assert process.returncode == 0, (stdout, stderr)
                    return json.loads(stdout)

                source = tmp_path / 'notes.md'
                source.write_text('# Notes', encoding='utf-8')
                created = await invoke('create', '--file', str(source), '--x', '20', '--y', '40')
                item_id = created['itemId']

                def bound_asset():
                    item = next(item for item in projects.snapshot(pid).canvasItems if str(item.id) == item_id)
                    asset_id = item.binding.objectRef.assetId
                    return item, next(asset for asset in projects.snapshot(pid).assets if asset.id == asset_id)

                item, asset = bound_asset()
                projects.heartbeat(session, pid)
                renamed = projects.execute(parse_command(dict(type='asset.updateMetadata', projectId=pid,
                    commandId=uuid4(), payload=dict(assetId=str(asset.id), name=saved_name),
                    expectedVersions=[dict(objectType='asset', id=str(asset.id), revision=asset.revision)])),
                    session=session)
                assert renamed.status == 'applied', renamed
                assert bound_asset()[1].name == saved_name
                item, old_asset = bound_asset()
                projects.heartbeat(session, pid)
                rebound = projects.execute(parse_command(dict(type='canvas.materialize', projectId=pid,
                    commandId=uuid4(), payload=dict(itemId=item_id, asset=dict(assetId=str(old_asset.id),
                        kind=old_asset.kind, fingerprint=old_asset.fingerprint, revision=old_asset.revision)),
                    expectedVersions=[dict(objectType='canvas_item', id=item_id, revision=item.revision)])),
                    session=session)
                assert rebound.status == 'applied', rebound

                revised = tmp_path / 'revised.md'
                revised.write_text('# Notes, revised', encoding='utf-8')
                item, _ = bound_asset()
                updated = await invoke('update', '--id', item_id, '--file', str(revised),
                    '--expected-version', f'canvas_item:{item_id}:{item.revision}')
                assert updated['status'] == 'applied', updated
                _, current = bound_asset()
                assert current.name == saved_name
                assert [a.name for a in projects.snapshot(pid).assets if a.kind == 'text'] == [saved_name, saved_name]

    asyncio.run(check())
