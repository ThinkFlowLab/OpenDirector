"""Finite, non-billable runtime checks; never creates a formal OpenDirector project."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.metadata
import io
import json
import os
from pathlib import Path
import platform
import re
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time

APP = Path(__file__).resolve().parent
CA = APP / 'certs/cacert.pem'


def emit(value):
    print(json.dumps(value, ensure_ascii=False), flush=True)


def filesystem(work):
    target = work / 'atomic.json'
    temporary = work / 'atomic.tmp'
    with temporary.open('wb') as stream:
        stream.write(b'{"value":1}')
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, target)
    assert json.loads(target.read_text()) == {'value': 1}
    fd = os.open(work, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return 'write/fsync/atomic replace/directory fsync'


def sqlite(work):
    database = work / 'probe.sqlite3'
    with sqlite3.connect(database) as connection:
        connection.execute('CREATE TABLE probe(value INTEGER NOT NULL)')
        connection.execute('INSERT INTO probe VALUES (1)')
        connection.commit()
        connection.execute('INSERT INTO probe VALUES (2)')
        connection.rollback()
    with sqlite3.connect(database) as connection:
        assert connection.execute('SELECT value FROM probe').fetchall() == [(1,)]
    return 'commit/rollback/reopen, SQLite ' + sqlite3.sqlite_version


def file_lock(work):
    import fcntl
    with (work / 'lock').open('a') as owner, (work / 'lock').open('a') as competitor:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            try:
                fcntl.flock(competitor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                pass
            else:
                raise AssertionError('Conflicting lock was not rejected')
        finally:
            fcntl.flock(owner, fcntl.LOCK_UN)
        fcntl.flock(competitor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(competitor, fcntl.LOCK_UN)
    return 'exclusive conflict/release/reacquire'


def async_threads(_):
    async def check():
        assert await asyncio.to_thread(lambda: 6 * 7) == 42
        task = asyncio.create_task(asyncio.sleep(30))
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            return 'asyncio/thread executor/task cancellation'
        raise AssertionError('Cancellation was ignored')
    return asyncio.run(check())


def child_process(_):
    result = subprocess.run([sys.executable, '-s', '-S', '-B', '-c', 'print(6 * 7)'],
                            capture_output=True, text=True, timeout=5, check=True)
    assert result.stdout.strip() == '42'
    # The child exits on pipe EOF if this probe is cancelled, rather than sleeping
    # independently after the native owner has terminated the diagnostic process.
    with subprocess.Popen([sys.executable, '-s', '-S', '-B', '-c',
                           'import sys; sys.stdin.buffer.read()'], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        try:
            child.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            child.kill()
            child.communicate(timeout=3)
            return 'child execution and timeout/reap'
        raise AssertionError('Child timeout was ignored')


def contracts(_):
    from opendirector_contracts import ContractCatalog, ContractError
    from opendirector_contracts.catalog import loads
    import rfc8785
    catalog = ContractCatalog.builtin()
    assert catalog is not None
    assert loads('{"text":"鸿蒙"}') == {'text': '鸿蒙'}
    try:
        loads('{"a":1,"a":2}')
    except ContractError as error:
        assert error.code == 'DUPLICATE_JSON_KEY'
    else:
        raise AssertionError('Duplicate key accepted')
    import jsonschema
    schema = {'type': 'object', 'properties': {'value': {'type': 'integer'}},
              'required': ['value'], 'additionalProperties': False}
    jsonschema.validate({'value': 1}, schema)
    try:
        jsonschema.validate({'value': 'invalid'}, schema)
    except jsonschema.ValidationError:
        pass
    else:
        raise AssertionError('Invalid schema value accepted')
    assert rfc8785.dumps({'b': 2, 'a': 1}) == b'{"a":1,"b":2}'
    return 'packaged contract catalog/positive and negative validation/canonical JSON'


def rust_extensions(_):
    from pydantic import BaseModel, Field, ValidationError
    from rpds import HashTrieMap
    class Model(BaseModel):
        count: int = Field(gt=0)
    assert Model(count=1).model_dump() == {'count': 1}
    try:
        Model(count=0)
    except ValidationError:
        pass
    else:
        raise AssertionError('Pydantic validation failed')
    original = HashTrieMap({'value': 1})
    modified = original.insert('value', 2)
    assert original['value'] == 1 and modified['value'] == 2
    return 'Pydantic validation/immutable rpds map'


def image_text(_):
    from PIL import Image
    import regex
    image = Image.new('RGB', (16, 12), (20, 80, 160))
    for fmt in ('PNG', 'JPEG'):
        stream = io.BytesIO()
        image.save(stream, format=fmt)
        stream.seek(0)
        with Image.open(stream) as decoded:
            decoded.load()
            assert decoded.size == (16, 12) and decoded.format == fmt
    assert regex.findall(r'\X', '鸿蒙👩‍🚀') == ['鸿', '蒙', '👩‍🚀']
    assert regex.fullmatch(r'\p{Han}+', '鸿蒙') is not None
    return 'PNG/JPEG encode and decode/Chinese and emoji graphemes'


class SilentHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b'{"ok":true}'
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@contextmanager
def untrusted_server():
    server = HTTPServer(('127.0.0.1', 0), SilentHandler)
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(APP / 'untrusted-cert.pem', APP / 'untrusted-key.pem')
        server.socket = context.wrap_socket(server.socket, server_side=True)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server.server_address[1]
        finally:
            server.shutdown()
            worker.join(3)
            assert not worker.is_alive()
    finally:
        server.server_close()


def tls_rejection(_):
    import httpx
    context = ssl.create_default_context(cafile=str(CA))
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    with untrusted_server() as port, httpx.Client(verify=context, trust_env=False, timeout=3) as client:
        try:
            client.get(f'https://127.0.0.1:{port}/')
        except httpx.ConnectError as error:
            message = str(error).lower()
            assert 'certificate' in message and 'verify' in message, str(error)
        else:
            raise AssertionError('Untrusted certificate accepted')
    return 'httpx rejected local self-signed fixture with verification enabled'


def public_https(_):
    import httpx
    context = ssl.create_default_context(cafile=str(CA))
    with httpx.Client(verify=context, trust_env=False, timeout=8, follow_redirects=False) as client:
        response = client.get('https://www.huawei.com/')
        assert 100 <= response.status_code <= 599
        return 'verified HTTPS, status ' + str(response.status_code)


def http_stream(_):
    from fastapi import FastAPI
    from starlette.responses import StreamingResponse
    import httpx
    import uvicorn
    app = FastAPI()

    @app.get('/probe')
    async def probe():
        return {'ok': True}

    @app.get('/events')
    async def events():
        async def body():
            yield 'event: probe\ndata: {"ok":true}\n\n'
        return StreamingResponse(body(), media_type='text/event-stream')

    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', loop='asyncio', http='h11',
                                         ws='none', lifespan='off', log_level='critical',
                                         access_log=False, timeout_graceful_shutdown=2))
    worker = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
    worker.start()
    try:
        deadline = time.monotonic() + 5
        while not server.started and worker.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert server.started, 'uvicorn did not start'
        with httpx.Client(trust_env=False, timeout=3) as client:
            assert client.get(f'http://127.0.0.1:{port}/probe').json() == {'ok': True}
            with client.stream('GET', f'http://127.0.0.1:{port}/events') as response:
                assert response.status_code == 200
                assert 'event: probe\ndata: {"ok":true}\n\n' in ''.join(response.iter_text())
    finally:
        server.should_exit = True
        worker.join(5)
        sock.close()
    assert not worker.is_alive(), 'uvicorn thread did not shut down'
    return 'real FastAPI/uvicorn loopback request/SSE/clean shutdown'


def dependency_versions(_):
    manifest = json.loads((APP / 'vendor/manifest.json').read_text())
    versions = []
    for package in manifest['packages'] + manifest['firstParty']:
        name, expected = package['name'], package['version']
        actual = importlib.metadata.version(name)
        assert actual == expected, f'{name}: expected {expected}, got {actual}'
        versions.append(name + '==' + actual)
    return str(len(versions)) + ' locked distributions matched'


def run(work: Path, network: bool, scope: str, sdk_api: int | None = None, *, agent: bool = False):
    checks = [('filesystem', filesystem), ('sqlite', sqlite), ('file-lock', file_lock),
              ('asyncio-thread', async_threads), ('subprocess', child_process),
              ('contracts', contracts), ('rust-extensions', rust_extensions),
              ('image-text', image_text), ('tls-rejection', tls_rejection),
              ('http-stream', http_stream)]
    if scope == 'device':
        checks.insert(0, ('dependency-versions', dependency_versions))
    if network:
        checks.append(('https-public', public_https))
    if agent:
        from agent_probe import CHECKS
        checks.extend(CHECKS)
    environment = {'scope': scope, 'python': sys.version, 'executable': sys.executable,
                   'machine': platform.machine(), 'system': platform.system(),
                   'release': platform.release(), 'openssl': ssl.OPENSSL_VERSION,
                   'pythonPath': sys.path, 'networkRequested': network, 'agentProfileRequested': agent}
    emit({'event': 'environment', **environment})
    results = []
    if scope == 'device':
        baseline = [('python-version', sys.version_info[:3] == (3, 12, 15), platform.python_version()),
                    ('architecture', platform.machine().lower() in {'aarch64', 'arm64'}, platform.machine()),
                    ('kernel', bool(re.search(r'(^|[^0-9])1\.13\.0([^0-9]|$)', platform.release())), platform.release()),
                    ('sdk-api', isinstance(sdk_api, int) and sdk_api >= 26, str(sdk_api))]
        for name, passed, detail in baseline:
            result = {'name': name, 'status': 'passed' if passed else 'failed', 'detail': detail, 'elapsedMs': 0}
            results.append(result)
            emit({'event': 'check', **result})
    with tempfile.TemporaryDirectory(prefix='opendirector-stage1-', dir=work) as directory:
        for name, function in checks:
            start = time.monotonic()
            try:
                detail = function(Path(directory))
                result = {'name': name, 'status': 'passed', 'detail': detail}
            except Exception as error:
                result = {'name': name, 'status': 'failed',
                          'detail': (type(error).__name__ + ': ' + str(error))[:3000]}
            result['elapsedMs'] = round((time.monotonic() - start) * 1000)
            results.append(result)
            emit({'event': 'check', **result})
    report = {'schemaVersion': 1, 'stage': '3A' if agent else '1', 'environment': environment, 'checks': results,
              'passed': all(r['status'] == 'passed' for r in results),
              'targetBaseline': {'api': 26, 'kernel': '1.13.0', 'python': '3.12.15'},
              'platformBaselineVerified': scope == 'device' and all(r['status'] == 'passed' for r in results[:4])}
    report_dir = work / ('opendirector-stage3a' if agent else 'opendirector-stage1')
    report_dir.mkdir(exist_ok=True)
    temporary = report_dir / 'report.tmp'
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    os.replace(temporary, report_dir / 'report.json')
    emit({'event': 'summary', 'passed': report['passed'], 'scope': scope,
          'report': str(report_dir / 'report.json'), 'total': len(results),
          'failed': sum(r['status'] == 'failed' for r in results)})
    return report


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Expected application filesDir')
    config = json.loads(sys.stdin.read(4097) or '{}')
    if not isinstance(config, dict) or set(config) - {'scope', 'network', 'sdkApiVersion', 'agent'}:
        raise SystemExit('Unexpected diagnostic configuration')
    scope = config.get('scope', 'device')
    network = config.get('network', True)
    sdk_api = config.get('sdkApiVersion')
    agent = config.get('agent', False)
    if scope not in {'device', 'host'} or not isinstance(network, bool) or not isinstance(agent, bool):
        raise SystemExit('Invalid scope/network configuration')
    if sdk_api is not None and (not isinstance(sdk_api, int) or isinstance(sdk_api, bool)):
        raise SystemExit('Invalid API version')
    report = run(Path(sys.argv[1]).resolve(strict=True), network, scope, sdk_api, agent=agent)
    raise SystemExit(0 if report['passed'] else 1)
