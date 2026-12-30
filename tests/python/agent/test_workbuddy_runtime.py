import asyncio
import json
import os
import sys
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from opendirector.agent import catalog, cli_discovery, native, runtime, workbuddy
from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector_api.main import create_app
from process_helpers import assert_process_exited, python_cli

pytestmark = pytest.mark.cpu


@pytest.fixture(autouse=True)
def isolated_xdg(tmp_path, monkeypatch):
    for name in ('XDG_DATA_HOME', 'XDG_STATE_HOME', 'XDG_CONFIG_HOME'):
        monkeypatch.setenv(name, str(tmp_path / name))
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('USERPROFILE', str(home))
    for name in ('CODEBUDDY_AUTH_TOKEN', 'CODEBUDDY_API_KEY', 'CODEBUDDY_API_KEY_DISABLED',
                 'CODEBUDDY_API_KEY_HELPER_DISABLED', 'CODEBUDDY_AUTH_FILE_PATH',
                 'CODEBUDDY_CONFIG_DIR', 'WORKBUDDY_CONFIG_DIR'):
        monkeypatch.delenv(name, raising=False)


def workbuddy_cli(tmp_path, authenticated=True, *, user_id=None, serve=True, probe_stdout='', probe_stderr='', probe_code=0):
    record = tmp_path / 'codebuddy-calls.jsonl'
    state = {'authenticated': authenticated}
    if user_id is not None:
        state['account'] = {'userId': user_id}
    response_body = json.dumps({'data': state})
    source = f'''import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
args = sys.argv[1:]
with open({str(record)!r}, 'a', encoding='utf-8') as file:
    file.write(json.dumps({{'args': args, 'pid': os.getpid()}}) + '\\n')
if '--serve' in args:
    if not {serve!r}:
        raise SystemExit(1)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_GET(self):
            assert self.path == '/api/v1/auth/account/status'
            assert self.headers.get('x-codebuddy-request') == '1'
            assert self.headers.get('Authorization') == 'Bearer test-password'
            body = {response_body!r}.encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    server = HTTPServer(('127.0.0.1', 0), Handler)
    print('  Endpoint    http://127.0.0.1:' + str(server.server_port), flush=True)
    print('  Password    test-password', flush=True)
    server.serve_forever()
else:
    sys.stdout.write({probe_stdout!r})
    sys.stderr.write({probe_stderr!r})
    raise SystemExit({probe_code})
'''
    return python_cli(tmp_path / 'codebuddy', source), record


def recorded_calls(record):
    return [json.loads(line) for line in record.read_text(encoding='utf-8').splitlines()]


def default_auth_dir(tmp_path):
    home = tmp_path / 'home'
    if sys.platform == 'darwin':
        return home / 'Library/Application Support/CodeBuddyExtension/Data/Public/auth'
    if sys.platform == 'win32':
        return home / 'AppData/Local/CodeBuddyExtension/Data/Public/auth'
    return home / '.local/share/CodeBuddyExtension/Data/Public/auth'


def test_command_pins_permission_policy_and_turn_skills(tmp_path, monkeypatch):
    monkeypatch.setattr(native, 'executable', lambda _: 'codebuddy')
    work = tmp_path / 'work'
    work.mkdir()
    args, _ = native.command('workbuddy', work, 'socket', 'token', 'hy4-preview', '', [])
    assert args[0] == 'codebuddy'
    shell = 'PowerShell' if os.name == 'nt' else 'Bash'
    for flag, value in (('--output-format', 'stream-json'), ('--permission-mode', 'dontAsk'),
                        ('--setting-sources', 'user'), ('--model', 'hy4-preview'),
                        ('--tools', f'Skill,{shell},Read,ViewImage')):
        assert args[args.index(flag) + 1] == value
    allowed = args[args.index('--allowedTools') + 1:args.index('--permission-mode')]
    assert allowed == ['Skill(opendirector:*)', shell, 'Read', 'ViewImage']
    assert args[args.index('--input-format') + 1] == 'stream-json'
    assert '--replay-user-messages' in args
    assert '--strict-mcp-config' in args
    plugin = work / 'plugin'
    assert json.loads((plugin / '.claude-plugin/plugin.json').read_text())['name'] == 'opendirector'
    assert (plugin / 'skills').exists()


def test_workbuddy_command_keeps_user_settings_while_claude_isolates_them(tmp_path, monkeypatch):
    monkeypatch.setattr(native, 'executable', lambda runtime: f'/bin/{runtime}')
    for runtime_name, expected in [('workbuddy', 'user'), ('claude', '')]:
        work = tmp_path / runtime_name / 'work'
        work.mkdir(parents=True)
        args, _ = native.command(runtime_name, work, 'socket', 'token', 'model', '', [])
        assert args[args.index('--setting-sources') + 1] == expected
        assert (work / 'plugin' / '.claude-plugin' / 'plugin.json').is_file()


def test_auth_failure_maps_to_login_error_code():
    with pytest.raises(ProjectError) as error:
        native.text_events('workbuddy', {'type': 'assistant', 'error': 'authentication_failed'})
    assert error.value.code == 'agent_cli_login'
    assert '/login' in str(error.value)


@pytest.mark.parametrize('event', [
    {'type': 'result', 'is_error': True,
     'errors': ['Authentication required. Please use /login command to sign in to your account']},
    {'type': 'result', 'is_error': True,
     'errors': ['Authentication failed. Please use /login command to sign in to your account']},
    {'type': 'result', 'is_error': True,
     'result': 'Error: 401 Unauthorized'},
    {'type': 'result', 'is_error': True, 'error': 'Error: 401 Unauthorized'},
    {'type': 'result', 'is_error': True,
     'errors_info': [{'status': 401, 'category': 'custom_model_auth', 'details': '401 Unauthorized'}]},
    {'type': 'error', 'message': '401 Unauthorized'},
    {'type': 'error', 'error': 'Error: 401 Unauthorized'},
    {'type': 'error', 'message': 'Authentication failed. Please use /login command to sign in to your account'},
], ids=['result-errors-required', 'result-errors-failed', 'result-result-401', 'result-error-401',
        'result-errors-info', 'error-message-401', 'error-field-401', 'error-message-login-failed'])
def test_workbuddy_login_and_401_events_classify_as_login_failure(event):
    with pytest.raises(ProjectError) as error:
        native.text_events('workbuddy', event)
    assert error.value.code == 'agent_cli_login'
    assert error.value.status == 401
    assert 'codebuddy' in str(error.value) and '/login' in str(error.value)


ASSISTANT_ECHO_TEXTS = [
    ('Authentication required. Please use /login command to sign in to your account', 'login-required'),
    ('Authentication failed. Please use /login command to sign in to your account', 'login-failed'),
    ('Error: Authentication failed. Please use /login command to sign in to your account', 'error-login-failed'),
    ('401 Unauthorized', 'exact-401'),
    ('Error: 401 Unauthorized', 'error-401'),
]


@pytest.mark.parametrize(('text', 'name'), ASSISTANT_ECHO_TEXTS, ids=[name for _, name in ASSISTANT_ECHO_TEXTS])
def test_workbuddy_assistant_login_echo_defers_delta_until_success(text, name):
    state = {}
    event = {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}}
    assert native.text_events('workbuddy', event, state) == []
    result = {'type': 'result', 'subtype': 'success', 'is_error': False, 'result': text}
    assert native.text_events('workbuddy', result, state) == [{'type': 'delta', 'text': text}]
    assert native.text_events('workbuddy', result, state) == []


@pytest.mark.parametrize(('text', 'name'), [
    ASSISTANT_ECHO_TEXTS[0],
    ASSISTANT_ECHO_TEXTS[3],
], ids=[ASSISTANT_ECHO_TEXTS[0][1], ASSISTANT_ECHO_TEXTS[3][1]])
def test_workbuddy_assistant_login_echo_fails_on_empty_failed_result(text, name):
    state = {}
    event = {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}}
    assert native.text_events('workbuddy', event, state) == []
    with pytest.raises(ProjectError) as error:
        native.text_events('workbuddy', {'type': 'result', 'is_error': True}, state)
    assert error.value.code == 'agent_cli_login'
    assert error.value.status == 401


def test_workbuddy_pending_echo_keeps_generic_failed_result():
    state = {}
    echo = {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'HTTP 401 Unauthorized'}]}}
    assert native.text_events('workbuddy', echo, state) == []
    with pytest.raises(ProjectError) as error:
        native.text_events('workbuddy',
            {'type': 'result', 'is_error': True, 'errors': ['model unavailable']}, state)
    assert error.value.code == 'operation_rejected'
    assert error.value.status == 502


def test_workbuddy_deferred_echo_preserves_following_text_order():
    state = {}
    echo = {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'HTTP 401 Unauthorized'}]}}
    follow = {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'follow-up'}]}}
    assert native.text_events('workbuddy', echo, state) == []
    assert native.text_events('workbuddy', follow, state) == []
    assert native.text_events('workbuddy', {'type': 'result', 'is_error': False}, state) == [
        {'type': 'delta', 'text': 'HTTP 401 Unauthorized'},
        {'type': 'delta', 'text': 'follow-up'},
    ]


def test_non_login_workbuddy_result_keeps_generic_failure():
    with pytest.raises(ProjectError) as error:
        native.text_events('workbuddy', {'type': 'result', 'is_error': True, 'errors': ['model unavailable']})
    assert error.value.code == 'operation_rejected'
    assert error.value.status == 502


def test_workbuddy_custom_model_auth_category_alone_is_not_login_failure():
    with pytest.raises(ProjectError) as error:
        native.text_events('workbuddy', {'type': 'result', 'is_error': True,
            'errors_info': [{'category': 'custom_model_auth', 'details': 'model unavailable'}]})
    assert error.value.code == 'operation_rejected'
    assert error.value.status == 502


def test_workbuddy_stream_accepts_normal_text_and_does_not_misread_401_prose():
    for text in ('An HTTP 401 response means the credential expired.',
                 'The API returned 401 Unauthorized for an upstream request.'):
        raw = {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}}
        assert native.text_events('workbuddy', raw) == [{'type': 'delta', 'text': text}]


@pytest.mark.parametrize('event', [
    {'type': 'result', 'is_error': False,
     'result': 'An HTTP 401 Unauthorized response means the credential expired.'},
    {'type': 'result', 'subtype': 'success',
     'result': 'The API returned HTTP 401 Unauthorized for an upstream request.'},
    {'type': 'result', 'is_error': False, 'message': 'HTTP 401 Unauthorized'},
    {'type': 'result', 'is_error': False,
     'errors_info': [{'status': 401, 'details': '401 Unauthorized'}]},
], ids=['result-401-prose', 'result-without-is-error', 'result-message-401', 'result-structured-fields-ignored'])
def test_workbuddy_successful_result_never_classifies_as_login_failure(event):
    assert workbuddy.login_failure(event) is False
    assert workbuddy.probe_login_failure(json.dumps(event)) is False
    assert native.text_events('workbuddy', event) == []


def test_workbuddy_failed_result_with_401_prose_classifies_as_login_failure():
    event = {'type': 'result', 'is_error': True,
             'result': 'Request failed with HTTP 401 Unauthorized'}
    assert workbuddy.login_failure(event) is True
    with pytest.raises(ProjectError) as error:
        native.text_events('workbuddy', event)
    assert error.value.code == 'agent_cli_login'
    assert error.value.status == 401


def test_probe_login_failure_ignores_successful_json_results_with_401_prose():
    events = [
        json.dumps({'type': 'result', 'is_error': False, 'result': 'HTTP 401 Unauthorized'}),
        json.dumps({'type': 'result', 'is_error': False, 'result': 'HTTP 401 Unauthorized'}, indent=2),
        'INFO workbuddy startup\n' + json.dumps(
            {'type': 'result', 'is_error': False, 'result': 'HTTP 401 Unauthorized'}, indent=2)
        + '\nMax turns (0) exceeded\n',
        json.dumps([{'type': 'result', 'is_error': False, 'result': 'HTTP 401 Unauthorized'}], indent=2),
    ]
    for output in events:
        assert workbuddy.probe_login_failure(output) is False


@pytest.mark.parametrize('output', [
    'Error: 401 Unauthorized\n',
    'Authentication required. Please use /login command to sign in to your account\n',
    json.dumps({'type': 'result', 'is_error': True, 'result': 'HTTP 401 Unauthorized'}),
    json.dumps({'type': 'result', 'is_error': True, 'result': 'HTTP 401 Unauthorized'}, indent=2),
    json.dumps({'type': 'result', 'is_error': False, 'result': 'HTTP 401 Unauthorized'}, indent=2)
    + '\nAuthentication failed. Please use /login command to sign in to your account\n',
    json.dumps([{'type': 'result', 'is_error': True, 'result': 'HTTP 401 Unauthorized'}], indent=2),
    json.dumps({'type': 'assistant', 'message': {'content': [
        {'type': 'text', 'text': 'HTTP 401 Unauthorized'}]}}),
    json.dumps({'type': 'assistant', 'message': {'content': [
        {'type': 'text', 'text': 'Authentication required. Please use /login command to sign in to your account'}]}},
        indent=2),
], ids=['plain-401', 'plain-login-gate', 'compact-failed-result', 'pretty-failed-result',
        'pretty-success-plus-plain-failed', 'pretty-failed-array', 'assistant-json-401',
        'assistant-pretty-login-gate'])
def test_probe_login_failure_detects_plain_and_failed_json_errors(output):
    assert workbuddy.probe_login_failure(output) is True


@pytest.mark.parametrize('text', [
    'HTTP 401 Unauthorized',
    'Authentication required. Please use /login command to sign in to your account',
], ids=['exact-401', 'login-gate'])
def test_probe_login_failure_ignores_echo_when_successful_result_present(text):
    assistant = {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}}
    success = {'type': 'result', 'subtype': 'success', 'is_error': False, 'result': text}
    outputs = [
        json.dumps(assistant) + '\n' + json.dumps(success),
        json.dumps(success) + '\n' + json.dumps(assistant),
        json.dumps(assistant, indent=2) + '\n' + json.dumps(success, indent=2),
        json.dumps(success, indent=2) + '\n' + json.dumps(assistant, indent=2),
        json.dumps([assistant, success]),
        json.dumps([assistant, success], indent=2),
    ]
    for output in outputs:
        assert workbuddy.probe_login_failure(output) is False


def test_readiness_uses_cli_auth_status_with_user_setting_sources(tmp_path, monkeypatch):
    cli, record = workbuddy_cli(tmp_path, True, user_id='user-1')
    monkeypatch.setattr(runtime.native, 'executable', lambda _: str(cli))
    assert asyncio.run(runtime.runtime_readiness('workbuddy')) == 'ready'
    calls = recorded_calls(record)
    assert len(calls) == 1
    assert calls[0]['args'] == ['--serve', '--setting-sources', 'user', '--port', '0', '--host', '127.0.0.1']
    assert_process_exited(calls[0]['pid'])


def test_readiness_detects_unauthenticated_cli_status(tmp_path, monkeypatch):
    cli, record = workbuddy_cli(tmp_path, False, probe_stderr='Max turns (0) exceeded\n')
    monkeypatch.setattr(runtime.native, 'executable', lambda _: str(cli))
    assert asyncio.run(runtime.runtime_readiness('workbuddy')) == 'needs_login'
    calls = recorded_calls(record)
    assert len(calls) == 1
    assert calls[0]['args'][calls[0]['args'].index('--setting-sources') + 1] == 'user'
    assert_process_exited(calls[0]['pid'])


@pytest.mark.parametrize(('authenticated', 'expected'), [
    (True, True),
    (False, False),
], ids=['signed-in', 'signed-out'])
def test_auth_status_reports_cli_authenticated_state(tmp_path, authenticated, expected):
    cli, _ = workbuddy_cli(tmp_path, authenticated, user_id='user-1')
    assert asyncio.run(workbuddy.auth_status(str(cli))) is expected


@pytest.mark.parametrize(('source', 'logged_out'), [
    ('env-auth-token', False),
    ('env-auth-token', True),
    ('env-api-key', False),
    ('settings-auth-token', False),
    ('settings-api-key', True),
    ('settings-api-key-helper', False),
    ('settings-api-key-helper', True),
    ('config-dir-settings-auth-token', False),
], ids=['env-auth-token-expired', 'env-auth-token-logged-out', 'env-api-key',
        'settings-auth-token', 'settings-api-key-logged-out',
        'settings-helper-expired', 'settings-helper-logged-out', 'config-dir-settings'])
def test_readiness_trusts_external_credentials_over_stale_selected_auth_file(
        tmp_path, monkeypatch, source, logged_out):
    cli, _ = workbuddy_cli(tmp_path, True, user_id='jwt-user-123')
    monkeypatch.setattr(runtime.native, 'executable', lambda _: str(cli))
    path = tmp_path / 'auth.info'
    path.write_text(json.dumps({'auth': {'expiresAt': 1000, 'refreshToken': ''},
                                'account': {'uid': 'user-1'}}), encoding='utf-8')
    monkeypatch.setenv('CODEBUDDY_AUTH_FILE_PATH', str(path))
    if logged_out:
        (tmp_path / 'auth.info.logged-out').write_text('logged out', encoding='utf-8')
    if source == 'env-auth-token':
        monkeypatch.setenv('CODEBUDDY_AUTH_TOKEN', 'jwt-token')
    elif source == 'env-api-key':
        monkeypatch.setenv('CODEBUDDY_API_KEY', 'key')
    else:
        settings = tmp_path / 'home' / '.codebuddy' / 'settings.json'
        if source == 'config-dir-settings-auth-token':
            settings = tmp_path / 'config' / 'settings.json'
            monkeypatch.setenv('CODEBUDDY_CONFIG_DIR', str(settings.parent))
        settings.parent.mkdir(parents=True, exist_ok=True)
        if source == 'settings-auth-token' or source == 'config-dir-settings-auth-token':
            payload = {'env': {'CODEBUDDY_AUTH_TOKEN': 'jwt-token'}}
        elif source == 'settings-api-key':
            payload = {'env': {'CODEBUDDY_API_KEY': 'key'}}
        else:
            helper = python_cli(tmp_path / 'helper', "print('token')\n")
            payload = {'apiKeyHelper': str(helper)}
        settings.write_text(json.dumps(payload), encoding='utf-8')
    assert asyncio.run(runtime.runtime_readiness('workbuddy')) == 'ready'


@pytest.mark.parametrize(('env_values', 'settings'), [
    ({'CODEBUDDY_API_KEY': 'key', 'CODEBUDDY_API_KEY_DISABLED': '1'}, {}),
    ({'CODEBUDDY_API_KEY_HELPER_DISABLED': '1'}, {'apiKeyHelper': '/missing/helper'}),
], ids=['api-key', 'api-key-helper'])
def test_readiness_ignores_disabled_api_key_and_helper_sources(tmp_path, monkeypatch, env_values, settings):
    cli, _ = workbuddy_cli(tmp_path, True, user_id='jwt-user-123')
    monkeypatch.setattr(runtime.native, 'executable', lambda _: str(cli))
    path = tmp_path / 'auth.info'
    path.write_text(json.dumps({'auth': {'expiresAt': 1000, 'refreshToken': ''},
                                'account': {'uid': 'user-1'}}), encoding='utf-8')
    monkeypatch.setenv('CODEBUDDY_AUTH_FILE_PATH', str(path))
    for name, value in env_values.items():
        monkeypatch.setenv(name, value)
    settings_path = tmp_path / 'home' / '.codebuddy' / 'settings.json'
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(json.dumps(settings), encoding='utf-8')
    assert asyncio.run(runtime.runtime_readiness('workbuddy')) == 'needs_login'


def test_readiness_reads_user_settings_from_product_data_layout(tmp_path, monkeypatch):
    bundle = tmp_path / 'bundle'
    bundle.mkdir()
    cli, _ = workbuddy_cli(bundle, True, user_id='jwt-user-123')
    (bundle / 'product.json').write_text(
        json.dumps({'dataLayout': {'configDir': {'userDirName': '.workbuddy'}}}), encoding='utf-8')
    monkeypatch.setattr(runtime.native, 'executable', lambda _: str(cli))
    path = tmp_path / 'auth.info'
    path.write_text(json.dumps({'auth': {'expiresAt': 1000, 'refreshToken': ''},
                                'account': {'uid': 'user-1'}}), encoding='utf-8')
    monkeypatch.setenv('CODEBUDDY_AUTH_FILE_PATH', str(path))
    settings = tmp_path / 'home' / '.workbuddy' / 'settings.json'
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({'env': {'CODEBUDDY_AUTH_TOKEN': 'jwt-token'}}), encoding='utf-8')
    assert asyncio.run(runtime.runtime_readiness('workbuddy')) == 'ready'


@pytest.mark.parametrize(('helper_kind', 'logged_out'), [
    ('missing', False),
    ('failing', True),
    ('empty', False),
    ('nonzero-output', False),
], ids=['missing-expired', 'failing-logged-out', 'empty-output', 'nonzero-output'])
def test_readiness_rejects_unusable_api_key_helper_for_stale_auth_file(
        tmp_path, monkeypatch, helper_kind, logged_out):
    if helper_kind == 'missing':
        helper = str(tmp_path / 'missing-helper')
    elif helper_kind == 'failing':
        helper = str(python_cli(tmp_path / 'failing-helper', 'raise SystemExit(1)\n'))
    elif helper_kind == 'empty':
        helper = str(python_cli(tmp_path / 'empty-helper', "print('   ')\n"))
    else:
        helper = str(python_cli(tmp_path / 'nonzero-helper',
                                "print('token')\nraise SystemExit(2)\n"))
    settings = tmp_path / 'home' / '.codebuddy' / 'settings.json'
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({'apiKeyHelper': helper}), encoding='utf-8')
    path = tmp_path / 'auth.info'
    path.write_text(json.dumps({'auth': {'expiresAt': 1000, 'refreshToken': ''},
                                'account': {'uid': 'user-1'}}), encoding='utf-8')
    monkeypatch.setenv('CODEBUDDY_AUTH_FILE_PATH', str(path))
    if logged_out:
        (tmp_path / 'auth.info.logged-out').write_text('logged out', encoding='utf-8')
    cli, _ = workbuddy_cli(tmp_path, True, user_id='jwt-user-123')
    monkeypatch.setattr(runtime.native, 'executable', lambda _: str(cli))
    assert asyncio.run(runtime.runtime_readiness('workbuddy')) == 'needs_login'


def test_readiness_executes_api_key_helper_only_for_stale_auth_file(tmp_path, monkeypatch):
    marker = tmp_path / 'helper-executed'
    helper = python_cli(tmp_path / 'helper',
                        f"open({str(marker)!r}, 'w', encoding='utf-8').write('ran')\nprint('token')\n")
    settings = tmp_path / 'home' / '.codebuddy' / 'settings.json'
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({'apiKeyHelper': str(helper)}), encoding='utf-8')
    path = tmp_path / 'auth.info'
    path.write_text(json.dumps({'auth': {'expiresAt': 4102444800000, 'refreshToken': ''},
                                'account': {'uid': 'user-1'}}), encoding='utf-8')
    monkeypatch.setenv('CODEBUDDY_AUTH_FILE_PATH', str(path))
    cli, _ = workbuddy_cli(tmp_path, True, user_id='user-1')
    monkeypatch.setattr(runtime.native, 'executable', lambda _: str(cli))
    assert asyncio.run(runtime.runtime_readiness('workbuddy')) == 'ready'
    assert not marker.exists()
    path.write_text(json.dumps({'auth': {'expiresAt': 1000, 'refreshToken': ''},
                                'account': {'uid': 'user-1'}}), encoding='utf-8')
    assert asyncio.run(runtime.runtime_readiness('workbuddy')) == 'ready'
    assert marker.exists()


def test_readiness_skips_api_key_helper_when_disabled(tmp_path, monkeypatch):
    marker = tmp_path / 'helper-executed'
    helper = python_cli(tmp_path / 'helper',
                        f"open({str(marker)!r}, 'w', encoding='utf-8').write('ran')\nprint('token')\n")
    settings = tmp_path / 'home' / '.codebuddy' / 'settings.json'
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({'apiKeyHelper': str(helper)}), encoding='utf-8')
    path = tmp_path / 'auth.info'
    path.write_text(json.dumps({'auth': {'expiresAt': 1000, 'refreshToken': ''},
                                'account': {'uid': 'user-1'}}), encoding='utf-8')
    monkeypatch.setenv('CODEBUDDY_AUTH_FILE_PATH', str(path))
    monkeypatch.setenv('CODEBUDDY_API_KEY_HELPER_DISABLED', '1')
    cli, _ = workbuddy_cli(tmp_path, True, user_id='jwt-user-123')
    monkeypatch.setattr(runtime.native, 'executable', lambda _: str(cli))
    assert asyncio.run(runtime.runtime_readiness('workbuddy')) == 'needs_login'
    assert not marker.exists()


def test_readiness_rejects_timed_out_api_key_helper(tmp_path, monkeypatch):
    helper = python_cli(tmp_path / 'helper', 'import time\ntime.sleep(5)\nprint("token")\n')
    settings = tmp_path / 'home' / '.codebuddy' / 'settings.json'
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({'apiKeyHelper': str(helper)}), encoding='utf-8')
    path = tmp_path / 'auth.info'
    path.write_text(json.dumps({'auth': {'expiresAt': 1000, 'refreshToken': ''},
                                'account': {'uid': 'user-1'}}), encoding='utf-8')
    monkeypatch.setenv('CODEBUDDY_AUTH_FILE_PATH', str(path))
    monkeypatch.setattr(workbuddy, '_HELPER_TIMEOUT', 0.5)
    cli, _ = workbuddy_cli(tmp_path, True, user_id='jwt-user-123')
    monkeypatch.setattr(runtime.native, 'executable', lambda _: str(cli))
    assert asyncio.run(runtime.runtime_readiness('workbuddy')) == 'needs_login'


def test_readiness_resolves_relative_api_key_helper_from_workdir(tmp_path, monkeypatch):
    work = tmp_path / 'work'
    work.mkdir()
    helper = python_cli(work / 'helper', "print('token')\n")
    settings = tmp_path / 'home' / '.codebuddy' / 'settings.json'
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({'apiKeyHelper': helper.name}), encoding='utf-8')
    path = tmp_path / 'auth.info'
    path.write_text(json.dumps({'auth': {'expiresAt': 1000, 'refreshToken': ''},
                                'account': {'uid': 'user-1'}}), encoding='utf-8')
    monkeypatch.setenv('CODEBUDDY_AUTH_FILE_PATH', str(path))
    monkeypatch.chdir(work)
    cli, _ = workbuddy_cli(tmp_path, True, user_id='jwt-user-123')
    monkeypatch.setattr(runtime.native, 'executable', lambda _: str(cli))
    assert asyncio.run(runtime.runtime_readiness('workbuddy')) == 'ready'


def test_readiness_rejects_stale_selected_auth_file_for_login_credentials(tmp_path, monkeypatch):
    cli, _ = workbuddy_cli(tmp_path, True, user_id='user-1')
    monkeypatch.setattr(runtime.native, 'executable', lambda _: str(cli))
    path = tmp_path / 'auth.info'
    path.write_text(json.dumps({'auth': {'expiresAt': 1000, 'refreshToken': ''},
                                'account': {'uid': 'user-1'}}), encoding='utf-8')
    monkeypatch.setenv('CODEBUDDY_AUTH_FILE_PATH', str(path))
    assert asyncio.run(runtime.runtime_readiness('workbuddy')) == 'needs_login'


@pytest.mark.parametrize(('auth', 'logged_out', 'expected'), [
    ({'expiresAt': 4102444800000, 'refreshToken': ''}, False, 'ready'),
    ({'expiresAt': 1000, 'refreshToken': ''}, False, 'needs_login'),
    ({'expiresAt': 1000, 'refreshToken': 'refresh', 'refreshExpiresAt': 1000}, False, 'needs_login'),
    ({'expiresAt': 1000, 'refreshToken': 'refresh'}, False, 'ready'),
    ({'expiresAt': 4102444800000, 'refreshToken': ''}, True, 'needs_login'),
], ids=['active', 'expired-access', 'expired-refresh', 'refreshable', 'logged-out-marker'])
def test_readiness_validates_workbuddy_auth_file(tmp_path, monkeypatch, auth, logged_out, expected):
    cli, _ = workbuddy_cli(tmp_path, True, user_id='user-1')
    monkeypatch.setattr(runtime.native, 'executable', lambda _: str(cli))
    path = tmp_path / 'auth.info'
    path.write_text(json.dumps({'auth': auth, 'account': {'uid': 'user-1', 'nickname': 'User'}}), encoding='utf-8')
    monkeypatch.setenv('CODEBUDDY_AUTH_FILE_PATH', str(path))
    if logged_out:
        (tmp_path / 'auth.info.logged-out').write_text('logged out', encoding='utf-8')
    assert asyncio.run(runtime.runtime_readiness('workbuddy')) == expected


@pytest.mark.parametrize('probe_output', [
    'Authentication required. Please use /login command to sign in to your account\n',
    'Authentication failed. Please use /login command to sign in to your account\n',
    'Error: 401 Unauthorized\n',
    json.dumps({'type': 'error', 'message': '401 Unauthorized'}) + '\n',
    json.dumps({'type': 'result', 'is_error': True, 'result': 'Error: 401 Unauthorized'}) + '\n',
    json.dumps({'type': 'result', 'is_error': True, 'result': 'HTTP 401 Unauthorized'}, indent=2) + '\n',
    json.dumps({'type': 'result', 'is_error': True,
                'errors_info': [{'status': 401, 'category': 'custom_model_auth',
                                 'details': '401 Unauthorized'}]}) + '\n',
], ids=['required', 'failed', 'error-401', 'json-error-401', 'json-result-401', 'json-result-401-pretty',
        'json-errors-info'])
def test_readiness_detects_probe_login_failure_even_with_valid_auth_file(tmp_path, monkeypatch, probe_output):
    cli, record = workbuddy_cli(tmp_path, serve=False, probe_stderr=probe_output)
    monkeypatch.setattr(runtime.native, 'executable', lambda _: str(cli))
    path = tmp_path / 'auth.info'
    path.write_text(json.dumps({'auth': {
        'accessToken': 'token', 'expiresAt': 4102444800000, 'refreshToken': ''},
        'account': {'uid': 'user-1'}}), encoding='utf-8')
    monkeypatch.setenv('CODEBUDDY_AUTH_FILE_PATH', str(path))
    assert asyncio.run(runtime.runtime_readiness('workbuddy')) == 'needs_login'
    calls = recorded_calls(record)
    assert len(calls) == 2
    probe = calls[1]['args']
    assert probe[probe.index('--max-turns') + 1] == '0'
    assert probe[probe.index('--setting-sources') + 1] == 'user'
    assert_process_exited(calls[1]['pid'])


@pytest.mark.parametrize('probe_output', [
    'Logged in as user@example.com\n',
    '',
    json.dumps({'type': 'result', 'is_error': False, 'result': 'HTTP 401 Unauthorized'}, indent=2) + '\n',
    json.dumps({'type': 'assistant', 'message': {'content': [
        {'type': 'text', 'text': 'HTTP 401 Unauthorized'}]}})
    + '\n' + json.dumps({'type': 'result', 'is_error': False, 'result': 'HTTP 401 Unauthorized'}, indent=2) + '\n',
], ids=['logged-in-text', 'empty-output', 'pretty-success-result', 'echo-with-success-result'])
def test_readiness_does_not_accept_zero_turn_probe_as_ready(tmp_path, monkeypatch, probe_output):
    cli, record = workbuddy_cli(tmp_path, serve=False, probe_stdout=probe_output)
    monkeypatch.setattr(runtime.native, 'executable', lambda _: str(cli))
    path = tmp_path / 'auth.info'
    path.write_text(json.dumps({'auth': {
        'accessToken': 'token', 'expiresAt': 4102444800000, 'refreshToken': ''},
        'account': {'uid': 'user-1'}}), encoding='utf-8')
    monkeypatch.setenv('CODEBUDDY_AUTH_FILE_PATH', str(path))
    assert asyncio.run(runtime.runtime_readiness('workbuddy')) == 'unknown'
    calls = recorded_calls(record)
    assert len(calls) == 2
    assert_process_exited(calls[1]['pid'])


@pytest.mark.parametrize('helper_kind', ['missing', 'failing'])
def test_readiness_requires_cli_auth_even_with_configured_api_key_helper(tmp_path, monkeypatch, helper_kind):
    helper = (str(python_cli(tmp_path / 'failing-helper', 'raise SystemExit(1)\n'))
              if helper_kind == 'failing' else str(tmp_path / 'missing-helper'))
    settings = tmp_path / 'home' / '.codebuddy' / 'settings.json'
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({'apiKeyHelper': helper}), encoding='utf-8')
    cli, record = workbuddy_cli(tmp_path, False, probe_stderr='Max turns (0) exceeded\n')
    monkeypatch.setattr(runtime.native, 'executable', lambda _: str(cli))
    assert asyncio.run(runtime.runtime_readiness('workbuddy')) == 'needs_login'
    calls = recorded_calls(record)
    assert len(calls) == 1
    assert_process_exited(calls[0]['pid'])


def test_readiness_ignores_unrelated_valid_auth_file_when_selected_logged_out(tmp_path, monkeypatch):
    auth_dir = default_auth_dir(tmp_path)
    auth_dir.mkdir(parents=True)
    payload = json.dumps({'auth': {'expiresAt': 4102444800000, 'refreshToken': ''},
                          'account': {'uid': 'user-1'}})
    (auth_dir / 'Tencent-Cloud.coding-copilot.info').write_text(payload, encoding='utf-8')
    (auth_dir / 'Tencent-Cloud.coding-copilot.info.logged-out').write_text('logged out', encoding='utf-8')
    (auth_dir / 'Other-Provider.info').write_text(payload, encoding='utf-8')
    cli, _ = workbuddy_cli(tmp_path, True, user_id='user-1')
    monkeypatch.setattr(runtime.native, 'executable', lambda _: str(cli))
    assert asyncio.run(runtime.runtime_readiness('workbuddy')) == 'needs_login'


def test_workbuddy_stale_credentials_uses_selected_auth_file_and_ignores_backups(tmp_path):
    env = {'HOME': str(tmp_path)}
    auth_dir = tmp_path / '.local/share/CodeBuddyExtension/Data/Public/auth'
    auth_dir.mkdir(parents=True)
    selected = auth_dir / 'Tencent-Cloud.coding-copilot.info'
    selected.write_text(json.dumps({'auth': {'expiresAt': 1000, 'refreshToken': ''},
                                    'account': {'uid': 'user-1'}}), encoding='utf-8')
    active = json.dumps({'auth': {'expiresAt': 4102444800000, 'refreshToken': ''},
                         'account': {'uid': 'user-1'}})
    (auth_dir / 'Tencent-Cloud.coding-copilot.2026-12-30T04-17-20-000Z.1.uuid.info').write_text(active, encoding='utf-8')
    (auth_dir / 'Other-Provider.info').write_text(active, encoding='utf-8')
    assert workbuddy.stale_credentials(env=env, platform='linux', now=2)
    selected.write_text(active, encoding='utf-8')
    assert not workbuddy.stale_credentials(env=env, platform='linux', now=2)


@pytest.mark.parametrize(('auth', 'logged_out', 'expected'), [
    ({'expiresAt': 4102444800000, 'refreshToken': ''}, False, False),
    ({'expiresAt': 1000, 'refreshToken': ''}, False, True),
    ({'expiresAt': 1000, 'refreshToken': 'refresh', 'refreshExpiresAt': 1000}, False, True),
    ({'expiresAt': 1000, 'refreshToken': 'refresh'}, False, False),
    ({'expiresAt': 4102444800000, 'refreshToken': ''}, True, True),
    ({'expiresAt': 'unknown', 'refreshToken': ''}, False, False),
], ids=['active', 'expired-access', 'expired-refresh', 'refreshable', 'logged-out-marker', 'malformed-expiry'])
def test_workbuddy_stale_credentials_checks_expiry_refresh_and_logout_marker(tmp_path, auth, logged_out, expected):
    path = tmp_path / 'auth.info'
    path.write_text(json.dumps({'auth': auth, 'account': {'uid': 'user-1'}}), encoding='utf-8')
    if logged_out:
        (tmp_path / 'auth.info.logged-out').write_text('logged out', encoding='utf-8')
    env = {'CODEBUDDY_AUTH_FILE_PATH': str(path)}
    assert workbuddy.stale_credentials(env=env, platform='linux', now=2) is expected


def test_workbuddy_stale_credentials_uses_product_auth_id(tmp_path):
    bundle = tmp_path / 'bundle'
    bundle.mkdir()
    executable = bundle / 'codebuddy'
    executable.write_text('', encoding='utf-8')
    (bundle / 'product.json').write_text(json.dumps({'authentication': {'id': 'Custom-Auth'}}), encoding='utf-8')
    auth_dir = tmp_path / '.local/share/CodeBuddyExtension/Data/Public/auth'
    auth_dir.mkdir(parents=True)
    expired = json.dumps({'auth': {'expiresAt': 1000, 'refreshToken': ''}, 'account': {'uid': 'user-1'}})
    active = json.dumps({'auth': {'expiresAt': 4102444800000, 'refreshToken': ''}, 'account': {'uid': 'user-1'}})
    (auth_dir / 'Custom-Auth.info').write_text(expired, encoding='utf-8')
    (auth_dir / 'Tencent-Cloud.coding-copilot.info').write_text(active, encoding='utf-8')
    env = {'HOME': str(tmp_path)}
    assert workbuddy.stale_credentials(str(executable), env=env, platform='linux', now=2)


def test_stream_events_translate_like_claude_protocol():
    raw = {'type': 'assistant', 'session_id': 's1',
           'message': {'content': [{'type': 'text', 'text': '你好'}]}}
    assert native.event_like('workbuddy', raw)
    assert native.text_events('workbuddy', raw) == [{'type': 'delta', 'text': '你好'}]
    assert not native.event_like('workbuddy', {'type': 'assistant', 'message': {'content': ['x']}})
    assert not native.event_like('workbuddy', {'type': 'unknown'})
    assert native.reported_model('workbuddy', {'type': 'system', 'subtype': 'init', 'model': 'hy4-preview'}) == 'hy4-preview'


def test_discovery_prefers_path_then_windows_desktop_bundle(tmp_path, monkeypatch):
    monkeypatch.setattr(cli_discovery.shutil, 'which', lambda _: None)
    monkeypatch.setattr(cli_discovery.sys, 'platform', 'win32')
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    bundled = tmp_path / 'Programs/WorkBuddy AI/resources/app.asar.unpacked/cli/bin/codebuddy.exe'
    bundled.parent.mkdir(parents=True)
    bundled.touch()
    bundled.chmod(0o755)
    assert cli_discovery.cli_executable('codebuddy') == str(bundled)
    monkeypatch.setattr(cli_discovery.shutil, 'which', lambda name: '/usr/bin/' + name)
    assert cli_discovery.cli_executable('codebuddy') == '/usr/bin/codebuddy'


@pytest.mark.skipif(os.name == 'nt', reason='POSIX desktop bundle layout')
def test_discovery_macos_desktop_bundle(tmp_path, monkeypatch):
    monkeypatch.setattr(cli_discovery.shutil, 'which', lambda _: None)
    monkeypatch.setattr(cli_discovery.sys, 'platform', 'darwin')
    monkeypatch.setattr(cli_discovery.Path, 'home', lambda: tmp_path)
    bundled = tmp_path / 'Applications/WorkBuddy AI.app/Contents/Resources/app.asar.unpacked/cli/bin/codebuddy'
    bundled.parent.mkdir(parents=True)
    bundled.touch()
    bundled.chmod(0o755)
    assert cli_discovery.cli_executable('codebuddy') == str(bundled)


def test_model_catalog_uses_control_response(tmp_path, monkeypatch):
    cli = python_cli(tmp_path / 'codebuddy', '''import json, sys
request = json.loads(sys.stdin.readline())
assert request['type'] == 'control_request'
print(json.dumps({'type': 'control_response', 'response': {'subtype': 'success',
    'request_id': request['request_id'], 'response': {'models': [
        {'id': 'hy4flash-free', 'name': 'Hy4 flash'},
        {'id': 'hy4flash', 'name': 'Hy4 flash'},
        {'id': 'hy4std', 'name': 'Hy4'}]}}}), flush=True)
sys.stdin.read()
''')
    monkeypatch.setattr(catalog, 'executable', lambda _: str(cli))
    rows = asyncio.run(catalog.model_choices('workbuddy'))
    assert [row['id'] for row in rows] == ['hy4flash-free', 'hy4flash', 'hy4std']
    assert rows[0]['label'] == 'Hy4 flash (hy4flash-free)'
    assert rows[1]['label'] == 'Hy4 flash (hy4flash)'
    assert rows[2]['label'] == 'Hy4'
    assert rows[0]['efforts'] == []


def test_model_catalog_tolerates_slow_workbuddy_initialize(tmp_path, monkeypatch):
    assert catalog.WORKBUDDY_INITIALIZE_TIMEOUT >= 30 > catalog.DEFAULT_INITIALIZE_TIMEOUT
    monkeypatch.setattr(catalog, 'DEFAULT_INITIALIZE_TIMEOUT', 0.05)
    monkeypatch.setattr(catalog, 'WORKBUDDY_INITIALIZE_TIMEOUT', 2.0)
    cli = python_cli(tmp_path / 'slow-codebuddy', '''import json, sys, time
time.sleep(0.15)
request = json.loads(sys.stdin.readline())
print(json.dumps({'type': 'control_response', 'response': {'subtype': 'success',
    'request_id': request['request_id'], 'response': {'models': [
        {'id': 'hy4flash-free', 'name': 'Hy4 flash'}]}}}), flush=True)
sys.stdin.read()
''')
    monkeypatch.setattr(catalog, 'executable', lambda _: str(cli))
    rows = asyncio.run(catalog.model_choices('workbuddy'))
    assert rows == [{'id': 'hy4flash-free', 'label': 'Hy4 flash', 'efforts': []}]


def test_silent_zero_exit_reports_output_invalid(tmp_path, monkeypatch):
    local = LocalProjects(tmp_path)
    script = tmp_path / 'silent_cli.py'
    script.write_text('import sys\nsys.stdin.read()\n', encoding='utf-8')
    monkeypatch.setattr(native, 'executable', lambda _: sys.executable)
    monkeypatch.setattr(native, 'command', lambda kind, work, socket, token, model, model_url, catalog, **kwargs: (
        [sys.executable, str(script)], {**os.environ, **(kwargs.get('bridge_env') or {})}))
    with TestClient(create_app(local), headers={'X-OpenDirector-Request': '1',
            'X-OpenDirector-Session': str(uuid4())}) as client:
        pid = str(uuid4())
        path = f'/api/creation/projects/{pid}'
        assert client.post(path + '/commands', json={'type': 'project.create', 'projectId': pid,
            'commandId': str(uuid4()), 'payload': {'name': 'Silent CLI'}}).status_code == 200
        assert client.post(path + '/open').status_code == 200
        response = client.post(path + '/assistant/turns', json={'id': str(uuid4()),
            'runtime': 'workbuddy', 'runtimeModel': 'hy4flash-free', 'text': 'Reply OK.'})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        reply = events[-1]['conversation']['messages'][-1]
        assert reply['errorCode'] == 'agent_cli_output_invalid'


def test_workbuddy_successful_result_with_401_prose_completes_turn(tmp_path, monkeypatch):
    local = LocalProjects(tmp_path)
    script = tmp_path / 'prose_cli.py'
    script.write_text(
        "import json, sys\n"
        "sys.stdin.read()\n"
        "text = 'The API returned HTTP 401 Unauthorized for an upstream request.'\n"
        "print(json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}}))\n"
        "print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'result': text}))\n",
        encoding='utf-8')
    monkeypatch.setattr(native, 'executable', lambda _: sys.executable)
    monkeypatch.setattr(native, 'command', lambda kind, work, socket, token, model, model_url, catalog, **kwargs: (
        [sys.executable, str(script)], {**os.environ, **(kwargs.get('bridge_env') or {})}))
    with TestClient(create_app(local), headers={'X-OpenDirector-Request': '1',
            'X-OpenDirector-Session': str(uuid4())}) as client:
        pid = str(uuid4())
        path = f'/api/creation/projects/{pid}'
        assert client.post(path + '/commands', json={'type': 'project.create', 'projectId': pid,
            'commandId': str(uuid4()), 'payload': {'name': 'WorkBuddy successful prose'}}).status_code == 200
        assert client.post(path + '/open').status_code == 200
        response = client.post(path + '/assistant/turns', json={'id': str(uuid4()),
            'runtime': 'workbuddy', 'runtimeModel': 'hy4flash-free', 'text': 'Explain HTTP 401.'})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        reply = events[-1]['conversation']['messages'][-1]
        assert reply['status'] == 'complete'
        assert reply.get('errorCode') in (None, '')
        assert 'HTTP 401 Unauthorized' in reply['text']


@pytest.mark.parametrize('reply_text', [
    'HTTP 401 Unauthorized',
    'Authentication required. Please use /login command to sign in to your account',
], ids=['exact-401', 'exact-login-gate'])
def test_workbuddy_exact_assistant_echo_completes_successful_turn(tmp_path, monkeypatch, reply_text):
    local = LocalProjects(tmp_path)
    script = tmp_path / 'echo_cli.py'
    script.write_text(
        "import json, sys\n"
        "sys.stdin.read()\n"
        f"text = {reply_text!r}\n"
        "print(json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}}))\n"
        "print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'result': text}))\n",
        encoding='utf-8')
    monkeypatch.setattr(native, 'executable', lambda _: sys.executable)
    monkeypatch.setattr(native, 'command', lambda kind, work, socket, token, model, model_url, catalog, **kwargs: (
        [sys.executable, str(script)], {**os.environ, **(kwargs.get('bridge_env') or {})}))
    with TestClient(create_app(local), headers={'X-OpenDirector-Request': '1',
            'X-OpenDirector-Session': str(uuid4())}) as client:
        pid = str(uuid4())
        path = f'/api/creation/projects/{pid}'
        assert client.post(path + '/commands', json={'type': 'project.create', 'projectId': pid,
            'commandId': str(uuid4()), 'payload': {'name': 'WorkBuddy exact echo'}}).status_code == 200
        assert client.post(path + '/open').status_code == 200
        response = client.post(path + '/assistant/turns', json={'id': str(uuid4()),
            'runtime': 'workbuddy', 'runtimeModel': 'hy4flash-free', 'text': 'Reply exactly.'})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        reply = events[-1]['conversation']['messages'][-1]
        assert reply['status'] == 'complete'
        assert reply.get('errorCode') in (None, '')
        assert reply['text'] == reply_text


def test_workbuddy_exact_401_echo_with_empty_failed_result_is_login_failure(tmp_path, monkeypatch):
    local = LocalProjects(tmp_path)
    script = tmp_path / 'empty_failed_cli.py'
    script.write_text(
        "import json, sys\n"
        "sys.stdin.read()\n"
        "print(json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'HTTP 401 Unauthorized'}]}}))\n"
        "print(json.dumps({'type': 'result', 'is_error': True}))\n",
        encoding='utf-8')
    monkeypatch.setattr(native, 'executable', lambda _: sys.executable)
    monkeypatch.setattr(native, 'command', lambda kind, work, socket, token, model, model_url, catalog, **kwargs: (
        [sys.executable, str(script)], {**os.environ, **(kwargs.get('bridge_env') or {})}))
    with TestClient(create_app(local), headers={'X-OpenDirector-Request': '1',
            'X-OpenDirector-Session': str(uuid4())}) as client:
        pid = str(uuid4())
        path = f'/api/creation/projects/{pid}'
        assert client.post(path + '/commands', json={'type': 'project.create', 'projectId': pid,
            'commandId': str(uuid4()), 'payload': {'name': 'WorkBuddy empty failed echo'}}).status_code == 200
        assert client.post(path + '/open').status_code == 200
        response = client.post(path + '/assistant/turns', json={'id': str(uuid4()),
            'runtime': 'workbuddy', 'runtimeModel': 'hy4flash-free', 'text': 'Reply exactly.'})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        reply = events[-1]['conversation']['messages'][-1]
        assert reply['status'] == 'interrupted'
        assert reply['errorCode'] == 'agent_cli_login'


@pytest.mark.skipif(os.name != 'nt', reason='Windows npm shim layout')
def test_windows_cmd_shim_resolves_to_node_entry(tmp_path, monkeypatch):
    shim = tmp_path / 'codebuddy.cmd'
    shim.write_text('@echo off\n', encoding='utf-8')
    entry = tmp_path / 'node_modules/@tencent-ai/codebuddy-code/bin/codebuddy'
    entry.parent.mkdir(parents=True)
    entry.write_text('// entry\n', encoding='utf-8')
    monkeypatch.setattr(native, 'executable', lambda _: str(shim))
    monkeypatch.setattr(native.shutil, 'which', lambda name: 'C:\\nodejs\\node.exe' if name == 'node' else None)
    work = tmp_path / 'work'
    work.mkdir()
    args, _ = native.command('workbuddy', work, 'sock', 'tok', None, '', [])
    assert args[0] == 'C:\\nodejs\\node.exe'
    assert args[1] == str(entry)
    assert args[2] == '-p'


def test_cleanup_failure_does_not_mask_primary_turn_error(tmp_path, monkeypatch):
    local = LocalProjects(tmp_path)
    script = tmp_path / 'failing_cli.py'
    script.write_text('import sys\nsys.stdin.read()\nprint("provider rejected the model")\nraise SystemExit(1)\n',
                      encoding='utf-8')
    monkeypatch.setattr(native, 'executable', lambda _: sys.executable)
    monkeypatch.setattr(native, 'command', lambda kind, work, socket, token, model, model_url, catalog, **kwargs: (
        [sys.executable, str(script)], {**os.environ, **(kwargs.get('bridge_env') or {})}))
    async def unconfirmable(process, *, group=False):
        raise native.ProcessCleanupError()
    monkeypatch.setattr(native, 'terminate', unconfirmable)
    with TestClient(create_app(local), headers={'X-OpenDirector-Request': '1',
            'X-OpenDirector-Session': str(uuid4())}) as client:
        pid = str(uuid4())
        path = f'/api/creation/projects/{pid}'
        assert client.post(path + '/commands', json={'type': 'project.create', 'projectId': pid,
            'commandId': str(uuid4()), 'payload': {'name': 'Cleanup mask'}}).status_code == 200
        assert client.post(path + '/open').status_code == 200
        response = client.post(path + '/assistant/turns', json={'id': str(uuid4()),
            'runtime': 'workbuddy', 'runtimeModel': 'no-such-model', 'text': 'Reply OK.'})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        reply = events[-1]['conversation']['messages'][-1]
        assert reply['errorCode'] == 'agent_cli_exit'
        assert 'provider rejected the model' in reply['error']


def test_terminate_reaps_an_already_exited_child(tmp_path):
    async def scenario():
        process = await asyncio.create_subprocess_exec(
            sys.executable, '-c', 'pass', stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL, start_new_session=True)
        await asyncio.sleep(0.3)
        await native.terminate(process, group=True)
        assert process.returncode is not None
    asyncio.run(scenario())


def test_readiness_detects_login_gate_on_stderr(tmp_path, monkeypatch):
    from opendirector.agent import runtime
    cli = python_cli(tmp_path / 'codebuddy', "import sys\nprint('Authentication required. Please use /login command to sign in to your account', file=sys.stderr)\n")
    monkeypatch.setattr(runtime.native, 'executable', lambda _: str(cli))
    assert asyncio.run(runtime.runtime_readiness('workbuddy')) == 'needs_login'


def test_unconfirmed_cleanup_surfaces_without_primary_failure(tmp_path, monkeypatch):
    local = LocalProjects(tmp_path)
    script = tmp_path / 'cleanup_cli.py'
    script.write_text('import sys, json\nsys.stdin.read()\n'
                      'print(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "cleanup check"}]}}))\n',
                      encoding='utf-8')
    monkeypatch.setattr(native, 'executable', lambda _: sys.executable)
    monkeypatch.setattr(native, 'command', lambda kind, work, socket, token, model, model_url, catalog, **kwargs: (
        [sys.executable, str(script)], {**os.environ, **(kwargs.get('bridge_env') or {})}))
    async def unconfirmable(process, *, group=False):
        raise native.ProcessCleanupError()
    monkeypatch.setattr(native, 'terminate', unconfirmable)
    with TestClient(create_app(local), headers={'X-OpenDirector-Request': '1',
            'X-OpenDirector-Session': str(uuid4())}) as client:
        pid = str(uuid4())
        path = f'/api/creation/projects/{pid}'
        assert client.post(path + '/commands', json={'type': 'project.create', 'projectId': pid,
            'commandId': str(uuid4()), 'payload': {'name': 'Cleanup surface'}}).status_code == 200
        assert client.post(path + '/open').status_code == 200
        response = client.post(path + '/assistant/turns', json={'id': str(uuid4()),
            'runtime': 'workbuddy', 'runtimeModel': 'no-such-model', 'text': 'Reply OK.'})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        reply = events[-1]['conversation']['messages'][-1]
        assert reply['errorCode'] == 'agent_cli_cleanup_failed'


def test_workbuddy_login_failure_turn_stores_login_error_code(tmp_path, monkeypatch):
    local = LocalProjects(tmp_path)
    script = tmp_path / 'login_cli.py'
    script.write_text(
        "import json, sys\n"
        "sys.stdin.read()\n"
        "print(json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'text', "
        "'text': 'Authentication required. Please use /login command to sign in to your account'}]}}))\n"
        "print(json.dumps({'type': 'result', 'is_error': True, "
        "'errors': ['Authentication required. Please use /login command to sign in to your account']}))\n",
        encoding='utf-8')
    monkeypatch.setattr(native, 'executable', lambda _: sys.executable)
    monkeypatch.setattr(native, 'command', lambda kind, work, socket, token, model, model_url, catalog, **kwargs: (
        [sys.executable, str(script)], {**os.environ, **(kwargs.get('bridge_env') or {})}))
    with TestClient(create_app(local), headers={'X-OpenDirector-Request': '1',
            'X-OpenDirector-Session': str(uuid4())}) as client:
        pid = str(uuid4())
        path = f'/api/creation/projects/{pid}'
        assert client.post(path + '/commands', json={'type': 'project.create', 'projectId': pid,
            'commandId': str(uuid4()), 'payload': {'name': 'WorkBuddy login'}}).status_code == 200
        assert client.post(path + '/open').status_code == 200
        response = client.post(path + '/assistant/turns', json={'id': str(uuid4()),
            'runtime': 'workbuddy', 'runtimeModel': 'hy4flash-free', 'text': 'Reply OK.'})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        reply = events[-1]['conversation']['messages'][-1]
        assert reply['errorCode'] == 'agent_cli_login'
        assert 'codebuddy' in reply['error'] and '/login' in reply['error']
        assert reply['status'] == 'interrupted'
