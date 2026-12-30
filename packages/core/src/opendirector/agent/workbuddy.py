from __future__ import annotations

import json
import math
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Mapping

SETTING_SOURCES = 'user'
DEFAULT_AUTH_ID = 'Tencent-Cloud.coding-copilot'
_AUTH_BACKUP_MARKER = re.compile(r'\.\d{4}-\d{2}-\d{2}T\d{2}[-:]\d{2}')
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


def logged_in_text(text: str) -> bool:
    return isinstance(text, str) and 'logged in as' in text.casefold()


def probe_login_failure(text: str) -> bool:
    if not isinstance(text, str):
        return False
    if _error_login_text(text):
        return True
    candidates = [text.strip(), *(line.strip() for line in text.splitlines() if line.strip())]
    for candidate in candidates:
        if not candidate.startswith(('{', '[')):
            continue
        try:
            value = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(value, dict) and login_failure(value):
            return True
        if isinstance(value, list) and any(isinstance(item, dict) and login_failure(item) for item in value):
            return True
    return False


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


def login_failure(raw: dict) -> bool:
    if not isinstance(raw, dict):
        return False
    error = raw.get('error')
    if error == 'authentication_failed' or _contains_auth_failure(error):
        return True
    kind = raw.get('type')
    if kind == 'assistant':
        message = raw.get('message')
        content = message.get('content') if isinstance(message, dict) else None
        for part in content or []:
            if (isinstance(part, dict) and part.get('type') == 'text'
                    and isinstance(part.get('text'), str) and login_failure_text(part['text'])):
                return True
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


def _encrypted_wrapper(value: Any) -> bool:
    return (isinstance(value, dict) and bool(value.get('$wbEncrypted'))
            and isinstance(value.get('envelope'), str) and bool(value['envelope']))


def _present_credential(value: Any) -> bool:
    return (isinstance(value, str) and bool(value.strip())) or _encrypted_wrapper(value)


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
    candidates = [resolved, *resolved.parents]
    seen: set[Path] = set()
    for parent in candidates[:7]:
        path = parent / 'product.json'
        if path in seen:
            continue
        seen.add(path)
        data = _read_json(path)
        if data and isinstance(data.get('authentication'), dict):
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


def _user_config_dir(executable: str | None, env: Mapping[str, str], platform: str) -> Path:
    configured = env.get('CODEBUDDY_CONFIG_DIR', '').strip()
    if configured:
        return Path(configured)
    product = _product_json(executable)
    layout = product.get('dataLayout') if isinstance(product, dict) else None
    config = layout.get('configDir') if isinstance(layout, dict) else None
    name = config.get('userDirName') if isinstance(config, dict) else None
    if isinstance(name, str) and name.strip():
        return _env_home(env, platform) / name.strip()
    return _env_home(env, platform) / '.codebuddy'


def _user_data_dir(env: Mapping[str, str], platform: str) -> Path:
    home = _env_home(env, platform)
    if platform == 'darwin':
        base = home / 'Library/Application Support/CodeBuddyExtension/Data/Public'
    elif platform == 'win32':
        base = home / 'AppData/Local/CodeBuddyExtension/Data/Public'
    else:
        base = home / '.local/share/CodeBuddyExtension/Data/Public'
    return base


def _is_auth_backup(path: Path) -> bool:
    return bool(_AUTH_BACKUP_MARKER.search(path.name))


def _auth_candidates(executable: str | None, env: Mapping[str, str], platform: str) -> list[Path]:
    override = env.get('CODEBUDDY_AUTH_FILE_PATH', '').strip()
    if len(override) >= 2 and override[0] == override[-1] == '"':
        override = override[1:-1].strip()
    if override and os.path.isabs(override):
        return [Path(override)]
    directory = _user_data_dir(env, platform) / 'auth'
    ids: list[str] = []
    product = _product_json(executable)
    auth = product.get('authentication') if isinstance(product, dict) else None
    product_id = auth.get('id') if isinstance(auth, dict) else None
    if isinstance(product_id, str) and product_id.strip():
        ids.append(product_id.strip())
    if DEFAULT_AUTH_ID not in ids:
        ids.append(DEFAULT_AUTH_ID)
    candidates = [directory / f'{item}.info' for item in ids]
    def mtime(path: Path) -> float:
        try:
            return path.stat().st_mtime
        except OSError:
            return 0.0
    try:
        extra = sorted((path for path in directory.glob('*.info') if not _is_auth_backup(path)),
                       key=mtime, reverse=True)
    except OSError:
        extra = []
    for path in extra:
        if path not in candidates:
            candidates.append(path)
    return candidates


def _valid_auth_file(path: Path, now_ms: float) -> bool:
    if Path(f'{path}.logged-out').exists():
        return False
    data = _read_json(path)
    if data is None:
        return False
    auth, account = data.get('auth'), data.get('account')
    if not isinstance(auth, dict) or not isinstance(account, dict):
        return False
    if not _present_credential(auth.get('accessToken')):
        return False
    expires = auth.get('expiresAt')
    if expires is not None:
        if isinstance(expires, bool):
            return False
        if isinstance(expires, str):
            try:
                expires = float(expires)
            except ValueError:
                return False
        if not isinstance(expires, (int, float)) or not math.isfinite(expires):
            return False
        if expires <= now_ms:
            if not _present_credential(auth.get('refreshToken')):
                return False
            refresh_expires = auth.get('refreshExpiresAt')
            if refresh_expires is not None:
                if isinstance(refresh_expires, bool):
                    return False
                if isinstance(refresh_expires, str):
                    try:
                        refresh_expires = float(refresh_expires)
                    except ValueError:
                        return False
                if (not isinstance(refresh_expires, (int, float))
                        or not math.isfinite(refresh_expires)
                        or refresh_expires <= now_ms):
                    return False
    return True


def _credentials_from_settings(executable: str | None, env: Mapping[str, str], platform: str) -> bool:
    data = _read_json(_user_config_dir(executable, env, platform) / 'settings.json')
    if data is None:
        return False
    settings_env = data.get('env')
    if isinstance(settings_env, dict):
        if _present_credential(settings_env.get('CODEBUDDY_AUTH_TOKEN')):
            return True
        if (not env.get('CODEBUDDY_API_KEY_DISABLED')
                and _present_credential(settings_env.get('CODEBUDDY_API_KEY'))):
            return True
    helper = data.get('apiKeyHelper')
    if (not env.get('CODEBUDDY_API_KEY_HELPER_DISABLED')
            and isinstance(helper, str) and bool(helper.strip())):
        return True
    return False


def has_valid_credentials(executable: str | None = None, *,
                          env: Mapping[str, str] | None = None,
                          platform: str | None = None,
                          now: float | None = None) -> bool:
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    now_ms = (time.time() if now is None else now) * 1000
    if _present_credential(env.get('CODEBUDDY_AUTH_TOKEN')):
        return True
    if (not env.get('CODEBUDDY_API_KEY_DISABLED')
            and _present_credential(env.get('CODEBUDDY_API_KEY'))):
        return True
    if _credentials_from_settings(executable, env, platform):
        return True
    return any(_valid_auth_file(path, now_ms) for path in _auth_candidates(executable, env, platform))
