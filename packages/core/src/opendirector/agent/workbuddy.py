from __future__ import annotations

import asyncio
import json
import math
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Mapping

import httpx

from opendirector.agent.process import terminate

SETTING_SOURCES = 'user'
DEFAULT_AUTH_ID = 'Tencent-Cloud.coding-copilot'
_SERVE_ENDPOINT = re.compile(r'^Endpoint\s+(http://127\.0\.0\.1:\d+)$')
_SERVE_PASSWORD = re.compile(r'^Password\s+(\S+)$')
_HELPER_TIMEOUT = 10
_LOGIN_GATES = (
    'authentication required. please use /login command to sign in to your account',
    'authentication failed. please use /login command to sign in to your account',
)
_LOGIN_PROMPT = 'please use /login command to sign in to your account'
_UNAUTHORIZED_401 = re.compile(r'^(?:http\s+)?401\s+unauthorized[.!]?$')
_UNAUTHORIZED_PHRASE = re.compile(r'\b401\s+unauthorized\b')
_AUTH_STATUS_VALUES = {
    'auth',
    'auth_failed',
    'auth_required',
    'authentication_error',
    'authentication_failed',
    'authentication_required',
    'login_failed',
    'login_required',
    'not_authenticated',
    'unauthorized',
    'unauthenticated',
}


def _normalized(text: str) -> str:
    return ' '.join(text.split()).casefold()


def _gate_text(text: str) -> str:
    return re.sub(r'^error:\s*', '', _normalized(text))


def _status_name(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return value.strip().casefold().replace('-', '_').replace(' ', '_')


def _status_401(value: Any) -> bool:
    return value == 401 or (isinstance(value, str) and value.strip() == '401')


def login_failure_text(text: str) -> bool:
    if not isinstance(text, str):
        return False
    normalized = _gate_text(text)
    if not normalized:
        return False
    if any(normalized == gate or normalized == f'{gate}.' for gate in _LOGIN_GATES):
        return True
    return bool(_UNAUTHORIZED_401.fullmatch(normalized))


def _error_login_text(text: str) -> bool:
    if not isinstance(text, str):
        return False
    normalized = _normalized(text)
    if not normalized:
        return False
    if login_failure_text(text):
        return True
    if any(gate in normalized for gate in _LOGIN_GATES):
        return True
    if _LOGIN_PROMPT in normalized:
        return True
    return bool(_UNAUTHORIZED_PHRASE.search(normalized))


def _probe_json_state(value: Any, state: dict) -> bool:
    if isinstance(value, str):
        return _error_login_text(value)
    if isinstance(value, list):
        return any(_probe_json_state(item, state) for item in value)
    if not isinstance(value, dict):
        return False
    if value.get('type') == 'result' and not value.get('is_error'):
        state['success'] = True
        return False
    if structured_login_failure(value):
        return True
    if assistant_echo(value):
        state['echo'] = True
    return False


def probe_login_failure(text: str) -> bool:
    if not isinstance(text, str):
        return False
    state = {'success': False, 'echo': False}
    decoder = json.JSONDecoder()
    plain_start = 0
    index = 0
    while index < len(text):
        if text[index] in '{[':
            try:
                value, end = decoder.raw_decode(text, index)
            except ValueError:
                index += 1
                continue
            if _error_login_text(text[plain_start:index]):
                return True
            if _probe_json_state(value, state):
                return True
            index = end
            plain_start = end
            continue
        index += 1
    if _error_login_text(text[plain_start:]):
        return True
    return state['echo'] and not state['success']


def _contains_auth_failure(value: Any) -> bool:
    if isinstance(value, str):
        if _status_name(value) in _AUTH_STATUS_VALUES:
            return True
        return _error_login_text(value)
    if isinstance(value, dict):
        if _status_401(value.get('status')) or _status_401(value.get('statusCode')):
            return True
        for key in ('category', 'type', 'code'):
            if _status_name(value.get(key)) in _AUTH_STATUS_VALUES:
                return True
        for key in ('details', 'message', 'error', 'reason', 'description'):
            if key in value and _contains_auth_failure(value[key]):
                return True
        return False
    if isinstance(value, (list, tuple)):
        return any(_contains_auth_failure(item) for item in value)
    return False


def assistant_echo(raw: dict) -> bool:
    if not isinstance(raw, dict) or raw.get('type') != 'assistant':
        return False
    message = raw.get('message')
    content = message.get('content') if isinstance(message, dict) else None
    return any(
        isinstance(part, dict) and part.get('type') == 'text'
        and isinstance(part.get('text'), str) and login_failure_text(part['text'])
        for part in content or [])


def structured_login_failure(raw: dict) -> bool:
    if not isinstance(raw, dict):
        return False
    kind = raw.get('type')
    if kind == 'result' and not raw.get('is_error'):
        return False
    error = raw.get('error')
    if error == 'authentication_failed' or _contains_auth_failure(error):
        return True
    if kind == 'assistant':
        return False
    if kind in {'result', 'error'} or raw.get('is_error'):
        if _status_401(raw.get('status')) or _status_401(raw.get('statusCode')):
            return True
        if _contains_auth_failure(raw.get('errors')) or _contains_auth_failure(raw.get('errors_info')):
            return True
        for key in ('result', 'message', 'details'):
            value = raw.get(key)
            if isinstance(value, str):
                if _error_login_text(value):
                    return True
            elif _contains_auth_failure(value):
                return True
    return False


def login_failure(raw: dict) -> bool:
    return assistant_echo(raw) or structured_login_failure(raw)


def _diagnostic(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, dict):
        return any(_diagnostic(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_diagnostic(item) for item in value)
    return value is not None


def failed_result_without_diagnostic(raw: dict) -> bool:
    if not isinstance(raw, dict) or raw.get('type') != 'result' or not raw.get('is_error'):
        return False
    return not any(_diagnostic(raw.get(key)) for key in (
        'result', 'message', 'details', 'error', 'errors', 'errors_info', 'status', 'statusCode'))


def _present_credential(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    return (isinstance(value, dict) and bool(value.get('$wbEncrypted'))
            and isinstance(value.get('envelope'), str) and bool(value['envelope']))


def _read_json(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _product_json(executable: str | None) -> dict | None:
    if not executable:
        return None
    try:
        resolved = Path(executable).resolve()
    except OSError:
        resolved = Path(executable)
    seen: set[Path] = set()
    for parent in [resolved, *resolved.parents][:7]:
        path = parent / 'product.json'
        if path in seen:
            continue
        seen.add(path)
        data = _read_json(path)
        if data and (isinstance(data.get('authentication'), dict) or isinstance(data.get('dataLayout'), dict)):
            return data
    return None


def _env_home(env: Mapping[str, str], platform: str) -> Path:
    name = 'USERPROFILE' if platform == 'win32' else 'HOME'
    if env.get(name):
        return Path(env[name])
    try:
        return Path.home()
    except RuntimeError:
        return Path('')


def _user_data_dir(env: Mapping[str, str], platform: str) -> Path:
    home = _env_home(env, platform)
    if platform == 'darwin':
        base = home / 'Library/Application Support/CodeBuddyExtension/Data/Public'
    elif platform == 'win32':
        base = home / 'AppData/Local/CodeBuddyExtension/Data/Public'
    else:
        base = home / '.local/share/CodeBuddyExtension/Data/Public'
    return base


def _selected_auth_file(executable: str | None, env: Mapping[str, str], platform: str) -> Path:
    override = env.get('CODEBUDDY_AUTH_FILE_PATH', '').strip()
    if len(override) >= 2 and override[0] == override[-1] == '"':
        override = override[1:-1].strip()
    if override and os.path.isabs(override):
        return Path(os.path.normpath(override))
    product = _product_json(executable)
    auth = product.get('authentication') if isinstance(product, dict) else None
    product_id = auth.get('id') if isinstance(auth, dict) else None
    auth_id = product_id.strip() if isinstance(product_id, str) and product_id.strip() else DEFAULT_AUTH_ID
    return _user_data_dir(env, platform) / 'auth' / f'{auth_id}.info'


def _settings_file(executable: str | None, env: Mapping[str, str], platform: str) -> Path:
    config_dir = env.get('CODEBUDDY_CONFIG_DIR', '').strip()
    if config_dir:
        return Path(config_dir) / 'settings.json'
    product = _product_json(executable)
    layout = product.get('dataLayout') if isinstance(product, dict) else None
    config = layout.get('configDir') if isinstance(layout, dict) else None
    name = config.get('userDirName') if isinstance(config, dict) else None
    if isinstance(name, str) and name.strip():
        return _env_home(env, platform) / name.strip() / 'settings.json'
    return _env_home(env, platform) / '.codebuddy' / 'settings.json'


def _configured(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _helper_command(helper: str, env: Mapping[str, str], platform: str) -> str:
    text = helper.strip()
    if text.startswith('file://'):
        text = text[7:]
    elif text.startswith('file:'):
        text = text[5:]
    if text.startswith('~/'):
        return str(_env_home(env, platform) / text[2:])
    if Path(text).is_absolute():
        return text
    return str(Path.cwd() / text)


def _helper_shell(env: Mapping[str, str], platform: str) -> list[str] | None:
    configured = env.get('CODEBUDDY_CODE_SHELL', '').strip().casefold()
    if configured:
        if configured == 'cmd':
            return None
        if configured == 'powershell':
            executable = shutil.which('pwsh') or shutil.which('powershell')
            if not executable:
                return None
            prefix = (['-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden', '-Command']
                      if platform == 'win32' else ['-NoProfile', '-NonInteractive', '-Command'])
            return [executable, *prefix]
        if configured in {'bash', 'zsh', 'sh'}:
            executable = shutil.which(configured) or (configured if configured != 'sh' else '/bin/sh')
            return [executable, '-c']
        return None
    if platform == 'win32':
        bash = shutil.which('bash')
        if bash:
            return [bash, '-c']
        executable = shutil.which('pwsh') or shutil.which('powershell')
        if not executable:
            return None
        return [executable, '-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden', '-Command']
    shell = env.get('SHELL', '').strip()
    if shell and (shutil.which(shell) or os.path.isfile(shell)):
        return [shell, '-c']
    return ['/bin/sh', '-c']


async def _helper_token(helper: str, env: Mapping[str, str], platform: str) -> bool:
    shell = _helper_shell(env, platform)
    if shell is None:
        return False
    try:
        process = await asyncio.create_subprocess_exec(
            *shell, _helper_command(helper, env, platform),
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return False
    try:
        async with asyncio.timeout(_HELPER_TIMEOUT):
            output, _ = await process.communicate()
    except TimeoutError:
        return False
    finally:
        await terminate(process, group=True)
    if process.returncode != 0:
        return False
    return bool(output.decode('utf-8', 'replace').strip())


async def _external_credentials(executable: str | None = None, *,
                                env: Mapping[str, str] | None = None,
                                platform: str | None = None) -> bool:
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    settings = _read_json(_settings_file(executable, env, platform)) or {}
    settings_env = settings.get('env') if isinstance(settings.get('env'), dict) else {}
    if _configured(env.get('CODEBUDDY_AUTH_TOKEN')) or _configured(settings_env.get('CODEBUDDY_AUTH_TOKEN')):
        return True
    if not env.get('CODEBUDDY_API_KEY_DISABLED') and (
            _configured(env.get('CODEBUDDY_API_KEY')) or _configured(settings_env.get('CODEBUDDY_API_KEY'))):
        return True
    if env.get('CODEBUDDY_API_KEY_HELPER_DISABLED'):
        return False
    helper = settings.get('apiKeyHelper')
    if not _configured(helper):
        return False
    return await _helper_token(helper, env, platform)


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return None
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def stale_credentials(executable: str | None = None, *,
                      env: Mapping[str, str] | None = None,
                      platform: str | None = None,
                      now: float | None = None) -> bool:
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    now_ms = (time.time() if now is None else now) * 1000
    path = _selected_auth_file(executable, env, platform)
    if Path(f'{path}.logged-out').exists():
        return True
    data = _read_json(path)
    auth = data.get('auth') if isinstance(data, dict) else None
    if not isinstance(auth, dict):
        return False
    expires = _number(auth.get('expiresAt'))
    if expires is None or expires > now_ms:
        return False
    if not _present_credential(auth.get('refreshToken')):
        return True
    refresh_expires = _number(auth.get('refreshExpiresAt'))
    return refresh_expires is not None and refresh_expires <= now_ms


async def auth_status(executable: str) -> bool | None:
    try:
        process = await asyncio.create_subprocess_exec(
            executable, '--serve', '--setting-sources', SETTING_SOURCES,
            '--port', '0', '--host', '127.0.0.1',
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return None
    endpoint = password = None
    try:
        async with asyncio.timeout(15):
            while endpoint is None or password is None:
                line = await process.stdout.readline()
                if not line:
                    return None
                text = line.decode('utf-8', 'replace').strip()
                if endpoint is None:
                    match = _SERVE_ENDPOINT.fullmatch(text)
                    if match:
                        endpoint = match.group(1)
                if password is None:
                    match = _SERVE_PASSWORD.fullmatch(text)
                    if match:
                        password = match.group(1)
            async with httpx.AsyncClient(trust_env=False, timeout=5) as client:
                response = await client.get(
                    f'{endpoint}/api/v1/auth/account/status',
                    headers={'x-codebuddy-request': '1', 'Authorization': f'Bearer {password}'})
            if response.status_code != 200:
                return None
            data = response.json()
            state = data.get('data') if isinstance(data, dict) else None
            authenticated = state.get('authenticated') if isinstance(state, dict) else None
            return authenticated if isinstance(authenticated, bool) else None
    except (OSError, TimeoutError, ValueError, httpx.HTTPError):
        return None
    finally:
        await terminate(process, group=True)


async def _probe_login_failure(executable: str) -> bool:
    try:
        process = await asyncio.create_subprocess_exec(
            executable, '-p', '--max-turns', '0', '--output-format', 'json',
            '--no-session-persistence', '--setting-sources', SETTING_SOURCES, 'ping',
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, start_new_session=True)
    except OSError:
        return False
    try:
        async with asyncio.timeout(30):
            output, error = await process.communicate()
    except TimeoutError:
        return False
    finally:
        await terminate(process, group=True)
    return probe_login_failure((output + error).decode('utf-8', 'replace'))


async def readiness(executable: str) -> str:
    status = await auth_status(executable)
    if status is None:
        return 'needs_login' if await _probe_login_failure(executable) else 'unknown'
    if not status:
        return 'needs_login'
    if not stale_credentials(executable):
        return 'ready'
    return 'ready' if await _external_credentials(executable) else 'needs_login'
