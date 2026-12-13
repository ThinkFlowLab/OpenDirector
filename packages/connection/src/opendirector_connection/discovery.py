"""Read private discovery metadata and verify a loopback host's identity."""
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from .paths import desktop_paths, project_directory
from .filesystem import open_file, check_private, lock_held
from .probes import HOST, probe_catalog


def application_paths():
    return desktop_paths().application_paths()


def data_key(paths):
    return sha256(str(project_directory(paths).resolve()).encode()).hexdigest()[:24]


def ownership_directory(paths):
    return project_directory(paths) / '.host'


def legacy_discovery_path(paths):
    key = sha256(str(paths.data.resolve()).encode()).hexdigest()[:24]
    return paths.runtime / 'hosts' / key / 'instance.json'


def discovery_path(paths=None):
    paths = paths or application_paths()
    return paths.runtime / 'hosts' / data_key(paths) / 'instance.json'


def local_url(value):
    parsed = urlsplit(value)
    try:port = parsed.port
    except ValueError as error:raise ContractError('INVALID_LOCAL_URL', 'Invalid local port') from error
    if (parsed.scheme != 'http' or parsed.hostname not in {'127.0.0.1', 'localhost'} or
        parsed.username is not None or parsed.password is not None or parsed.path not in {'', '/'} or
        parsed.query or parsed.fragment or port is None):
        raise ContractError('INVALID_LOCAL_URL', 'Use an HTTP loopback origin with an explicit port')
    return value.rstrip('/')


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        raise ContractError('LOCAL_REDIRECT_REJECTED', 'Local API calls must not redirect')


def read_private_json(path, *, max_bytes=1024 * 1024):
    try:descriptor = open_file(path, os.O_RDONLY)
    except FileNotFoundError as error:raise ContractError('HOST_NOT_RUNNING', 'No local instance was discovered') from error
    except OSError as error:raise ContractError('INVALID_DISCOVERY', 'Cannot read private instance metadata') from error
    with os.fdopen(descriptor, 'rb') as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ContractError('INVALID_DISCOVERY', 'Instance metadata must be private and owned by the current user')
        check_private(handle.fileno())
        content = handle.read(max_bytes + 1)
    if len(content) > max_bytes:raise ContractError('INVALID_DISCOVERY', 'Instance metadata is oversized')
    return loads(content)


def discover(paths=None):
    paths = paths or application_paths()
    path = discovery_path(paths)
    legacy = not path.exists() and legacy_discovery_path(paths).exists()
    if legacy: path = legacy_discovery_path(paths)
    value = probe_catalog().validate(HOST + 'InstanceRecord', read_private_json(path))
    local_url(value['url'])
    expected = sha256(str(paths.data.resolve()).encode()).hexdigest()[:24] if legacy else data_key(paths)
    if value['dataKey'] != expected:raise ContractError('INVALID_DISCOVERY', 'Instance belongs to another workspace')
    return value


def request_json(record, path, payload=None, *, timeout=2):
    headers = {'Authorization': 'Bearer ' + record['token'], 'Accept': 'application/json'}
    body = None
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        body = json.dumps(payload).encode()
    try:
        with build_opener(ProxyHandler({}), NoRedirects).open(Request(local_url(record['url']) + path, data=body, headers=headers), timeout=timeout) as response:
            return loads(response.read())
    except (HTTPError, URLError, TimeoutError, OSError) as error:
        raise ContractError('HOST_UNAVAILABLE', 'The discovered instance did not accept the connection') from error


def verified_instance(record,*,catalog=None):
    value = (catalog or probe_catalog()).validate(HOST + 'HostStatus', request_json(record, '/api/v1/host/status'))
    if value['instanceId'] != record['instanceId'] or value['dataKey'] != record['dataKey']:
        raise ContractError('INSTANCE_MISMATCH', 'Discovered address belongs to another instance')
    return value


def owner_lock_held(paths=None):
    paths=paths or application_paths()
    return _lock_held(ownership_directory(paths)/'host.lock') or _lock_held(paths.data/'host.lock')


def _lock_held(path):
    if os.name == 'nt':return lock_held(path)
    import fcntl
    try:descriptor=os.open(path,os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK)
    except FileNotFoundError:return False
    except OSError as error:raise ContractError('INVALID_RUNTIME_PATH','Cannot inspect the host ownership file') from error
    with os.fdopen(descriptor,'a+b') as handle:
        info=os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid():
            raise ContractError('INVALID_RUNTIME_PATH','Host ownership requires a regular file owned by the current user')
        try:fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return True
        fcntl.flock(handle,fcntl.LOCK_UN)
        return False
