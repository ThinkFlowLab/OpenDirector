"""WorkBuddy Code (codebuddy CLI) readiness credentials and login failures."""
from __future__ import annotations

import json
import math
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Mapping

# WorkBuddy needs user settings (env/apiKeyHelper credentials) in both readiness
# probes and conversation turns; project/local settings stay isolated.
SETTING_SOURCES = 'user'
DEFAULT_AUTH_ID = 'Tencent-Cloud.coding-copilot'
_AUTH_BACKUP_MARKER = re.compile(r'\.\d{4}-\d{2}-\d{2}T\d{2}[-:]\d{2}')


def login_failure_text(text: str) -> bool:
    """Whether a WorkBuddy message is its sign-in gate rather than model output."""
    if not isinstance(text, str):
        return False
    normalized = ' '.join(text.split()).casefold()
    if not normalized:
        return False
    if 'authentication required' in normalized and '/login' in normalized:
        return True
    if normalized.startswith('authentication required'):
        return True
    if re.fullmatch(r'(?:http\s+)?401\s+unauthorized[.!]?', normalized):
        return True
    if normalized.startswith(('401 unauthorized:', '401 unauthorized ')) and len(normalized) <= 240:
        return True
    return False


def logged_in_text(text: str) -> bool:
    return isinstance(text, str) and 'logged in as' in text.casefold()


def probe_login_failure(text: str) -> bool:
    """Recognize sign-in failures in plain or JSON probe output."""
    if login_failure_text(text):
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
        return login_failure_text(value)
    if isinstance(value, dict):
        status = value.get('status')
        if status == 401 or (isinstance(status, str) and status.strip() == '401'):
            return True
        category = value.get('category') or value.get('type') or value.get('code')
        if isinstance(category, str) and ('auth' in category.casefold() or 'login' in category.casefold()):
            return True
        for key in ('details', 'message', 'error', 'reason', 'description'):
            if isinstance(value.get(key), str) and login_failure_text(value[key]):
                return True
        return False
    if isinstance(value, (list, tuple)):
        return any(_contains_auth_failure(item) for item in value)
    return False


def login_failure(raw: dict) -> bool:
    """Classify WorkBuddy's unauthenticated assistant prompt and 401/result errors."""
    if not isinstance(raw, dict):
        return False
    if raw.get('error') == 'authentication_failed':
        return True
    error = raw.get('error')
    if isinstance(error, str) and login_failure_text(error):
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
        status = raw.get('status')
        if status == 401 or (isinstance(status, str) and status.strip() == '401'):
            return True
        if _contains_auth_failure(raw.get('errors')) or _contains_auth_failure(raw.get('errors_info')):
            return True
        if raw.get('is_error'):
            for key in ('result', 'message', 'details'):
                value = raw.get(key)
                if isinstance(value, str) and login_failure_text(value):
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
    """Whether a local credential source WorkBuddy can use is present and valid.

    Reads only process environment, user settings, and the local sign-in file
    (including its logout marker and token expiry), so readiness stays offline.
    """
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
