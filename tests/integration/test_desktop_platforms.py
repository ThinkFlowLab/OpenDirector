"""Run these contracts on each real OS, including native Windows from PowerShell."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event
import time

import pytest

from opendirector_contracts import ContractError
from opendirector_connection.paths import desktop_paths, WindowsApplicationPaths, MacOSApplicationPaths
from opendirector_connection.platforms import desktop_support
from opendirector_connection.filesystem import private_directory, open_file, is_link
from opendirector_connection.discovery import read_private_json
from opendirector_connection.private_files import desktop_request_files
from opendirector_local.platform import desktop_host_platform
from opendirector_local.platform_services import platform_services


def test_first_desktop_targets_follow_browser_and_dependency_requirements():
    assert desktop_support(family='win32', architecture='AMD64', os_version='26100')['supported']
    assert not desktop_support(family='win32', architecture='AMD64', os_version='19045')['supported']
    assert desktop_support(family='darwin', architecture='arm64', os_version='14.0')['supported']
    assert not desktop_support(family='darwin', architecture='arm64', os_version='13.0')['supported']
    intel = desktop_support(family='darwin', architecture='x86_64', os_version='15.0')
    assert not intel['supported'] and 'Intel' in intel['reason']


def test_desktop_paths_are_absolute_and_platform_specific(tmp_path):
    env = {'OPENDIRECTOR_PROJECTS_DIR': str(tmp_path / 'projects')}
    windows = WindowsApplicationPaths(tmp_path, {**env, 'LOCALAPPDATA': str(tmp_path / 'local')}).application_paths()
    mac = MacOSApplicationPaths(tmp_path, env).application_paths()
    assert windows.config == tmp_path / 'local/OpenDirector/config'
    assert mac.config == tmp_path / 'Library/Application Support/OpenDirector/config'
    assert windows.projects == mac.projects == tmp_path / 'projects'
    for platform in ('linux', 'win32', 'darwin'):
        paths = desktop_paths(platform, home=tmp_path, environment={**env, 'OPENDIRECTOR_APP_HOME': str(tmp_path / platform)}).application_paths()
        assert all(p.is_absolute() for p in (paths.data, paths.config, paths.cache, paths.runtime, paths.projects))
        with pytest.raises(ContractError, match='INVALID_PROJECT_ROOT'):
            desktop_paths(platform, home=tmp_path, environment={'OPENDIRECTOR_PROJECTS_DIR': 'relative'}).application_paths()


def test_native_private_metadata_and_immutable_requests(tmp_path):
    host = desktop_host_platform()
    path = tmp_path / '配置 空格/state.json'
    host.write_private(path, {'title': 'OpenDirector 中文', 'number': 1})
    assert read_private_json(path) == {'title': 'OpenDirector 中文', 'number': 1}
    with os.fdopen(open_file(path, os.O_RDONLY), 'rb') as original:
        host.write_private(path, {'number': 2})
        assert json.loads(original.read()) == {'title': 'OpenDirector 中文', 'number': 1}
    assert read_private_json(path) == {'number': 2}
    if sys.platform == 'win32':
        long_path = tmp_path
        while len(str(long_path)) < 300:
            long_path /= '长路径 空格目录-0123456789'
        long_path /= 'state.json'
        host.write_private(long_path, {'version': 1})
        with os.fdopen(open_file(long_path, os.O_RDONLY), 'rb') as original:
            host.write_private(long_path, {'version': 2})
            assert json.loads(original.read()) == {'version': 1}
        assert read_private_json(long_path) == {'version': 2}
    request = path.parent / 'request.json'
    files = desktop_request_files()
    files.publish_once(request, {'original': True})
    files.publish_once(request, {'original': False})
    assert files.read(request) == {'original': True}
    assert not list(path.parent.glob('.writing-*'))


def test_native_lock_excludes_another_process_and_releases_after_exit(tmp_path):
    services = platform_services(sys.platform)
    path = tmp_path / 'ownership.lock'
    script = ('from pathlib import Path;import sys;'
              'from opendirector_local.platform_services import platform_services;'
              's=platform_services(sys.platform);'
              's.projects.lock(Path(sys.argv[1])).__enter__()')
    with services.projects.lock(path):
        result = subprocess.run([sys.executable, '-c', script, str(path)], capture_output=True, timeout=30)
        assert result.returncode != 0 and b'PROJECT_BUSY' in result.stderr
    with services.projects.lock(path):
        pass
    services.processes.shutdown()


def test_native_assets_publish_without_overwrite_and_keep_staging(tmp_path):
    services = platform_services(sys.platform)
    files = services.assets
    source, target = tmp_path / 'staged', tmp_path / 'formal'
    with files.create(source) as output:
        output.write(b'original');files.sync(output)
    files.publish(source, target)
    assert source.read_bytes() == target.read_bytes() == b'original'
    with pytest.raises(FileExistsError):files.publish(source, target)
    if sys.platform == 'win32':
        with pytest.raises(FileExistsError):files.publish(source, target.with_name('FORMAL'))
    files.write_once(tmp_path / 'receipt.json', b'first')
    with pytest.raises(FileExistsError):files.write_once(tmp_path / 'receipt.json', b'second')
    assert (tmp_path / 'receipt.json').read_bytes() == b'first'
    services.processes.shutdown()


def test_native_asset_signature_detects_same_size_edit_with_restored_mtime(tmp_path):
    services = platform_services(sys.platform)
    files, path = services.assets, tmp_path / 'content'
    files.write_once(path, b'first')
    before = path.stat()
    with files.read(path) as source:original = files.signature(source)
    time.sleep(.01)
    with path.open('r+b') as target:
        target.write(b'other');target.flush();os.fsync(target.fileno())
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    with files.read(path) as source:assert files.signature(source) != original
    services.processes.shutdown()


@pytest.fixture
def runner():
    value = platform_services(sys.platform).processes
    yield value
    value.shutdown()
    assert value.observation()['children'] == []


def test_native_process_stream_preserves_all_bytes_and_bounds_stderr(runner, tmp_path):
    output = tmp_path / 'stream.bin'
    code = 'import sys;from pathlib import Path;Path(sys.argv[1]).write_bytes(sys.stdin.buffer.read());sys.stderr.buffer.write(b"x"*100000)'
    blocks = [bytes(range(256)) * 400, b'\x00\r\n\x1a\xff' * 20001]
    result = runner.stream([sys.executable, '-c', code, str(output)], iter(blocks), 30)
    assert result.returncode == 0
    assert output.read_bytes() == b''.join(blocks)
    assert len(result.stderr) == 65536


def test_native_stream_timeout_under_backpressure_and_producer_failure(runner):
    arguments = [sys.executable, '-c', 'import time;time.sleep(30)']
    start = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        runner.stream(arguments, (b'x' * 1024 * 1024 for _ in range(100)), .5)
    assert time.monotonic() - start < 8
    assert runner.observation()['children'] == []

    def broken():
        yield b'first'
        raise ValueError('producer failed')
    with pytest.raises(ValueError, match='producer failed'):
        runner.stream(arguments, broken(), 10)
    assert runner.observation()['children'] == []


def test_native_process_cancellation_and_parallel_execution(runner):
    stop = Event()
    def check():
        if stop.is_set():raise ContractError('TEST_CANCELLED', 'cancelled')
    with ThreadPoolExecutor(max_workers=3) as pool:
        pending = pool.submit(runner.run, [sys.executable, '-c', 'import time;time.sleep(30)'], 60, check=check)
        first = pool.submit(runner.run, [sys.executable, '-c', 'print(1)'], 15)
        second = pool.submit(runner.run, [sys.executable, '-c', 'print(2)'], 15)
        assert first.result(timeout=20).stdout.strip() == b'1'
        assert second.result(timeout=20).stdout.strip() == b'2'
        stop.set()
        with pytest.raises(ContractError, match='TEST_CANCELLED'):pending.result(timeout=8)
    assert runner.observation()['children'] == []


@pytest.mark.skipif(sys.platform != 'win32', reason='Real Windows reparse points and ACLs required')
def test_windows_junctions_are_rejected_and_external_files_are_preserved(tmp_path):
    external = tmp_path / 'external'
    external.mkdir();(external / 'keep.txt').write_text('keep', encoding='utf-8')
    junction = tmp_path / 'junction'
    result = subprocess.run(['cmd.exe', '/c', 'mklink', '/J', str(junction), str(external)], capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
    try:
        assert is_link(junction)
        with pytest.raises(ContractError):private_directory(junction)
        with pytest.raises(ContractError):open_file(junction / 'keep.txt', os.O_RDONLY)
    finally:junction.rmdir()
    assert (external / 'keep.txt').read_text() == 'keep'


@pytest.mark.skipif(sys.platform != 'win32', reason='Real Windows ACL required')
def test_windows_discovery_rejects_world_readable_acl(tmp_path):
    import ctypes as C
    from ctypes import wintypes as W
    from opendirector_connection import windows_files as win
    path = tmp_path / 'private/state.json'
    desktop_host_platform().write_private(path, {'private': True})
    value = win.handle(path, win.READ_CONTROL | win.WRITE_DAC)
    descriptor, present, defaulted, dacl = W.LPVOID(), W.BOOL(), W.BOOL(), W.LPVOID()
    try:
        win.checked(win.DescriptorFromString('D:P(A;;FA;;;WD)', 1, C.byref(descriptor), None))
        win.checked(win.GetDacl(descriptor, C.byref(present), C.byref(dacl), C.byref(defaulted)))
        assert win.SetSecurity(value, 1, 4 | 0x80000000, None, None, dacl, None) == 0
    finally:
        win.LocalFree(descriptor);win.Close(value)
    with pytest.raises(ContractError, match='INVALID_DISCOVERY'):read_private_json(path)


def test_native_registered_recycle_removes_only_matching_identity(tmp_path):
    files = platform_services(sys.platform).projects
    if not hasattr(files, 'remove_tree'):
        pytest.skip('POSIX descriptor cleanup is covered by the shared recycle suite')
    archive = tmp_path / 'trash';archive.mkdir()
    target = archive / 'registered';target.mkdir()
    (target / 'child').mkdir();(target / 'child/data').write_bytes(b'owned')
    info = target.stat();signature = [str(info.st_dev), str(info.st_ino)]
    with pytest.raises(ContractError, match='INVALID_RECYCLE_PATH'):
        files.remove_tree(archive, target.name, ['0', '0'], Event())
    assert (target / 'child/data').read_bytes() == b'owned'
    files.remove_tree(archive, target.name, signature, Event())
    assert not target.exists()


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows Job Object ownership required')
def test_windows_host_crash_kills_its_managed_descendants(tmp_path):
    import ctypes as C
    from ctypes import wintypes as W
    from opendirector_connection.windows_files import api, k, Close
    pid_file = tmp_path / 'child.pid'
    host_file = tmp_path / 'host.pid'
    child = 'import time;time.sleep(60)'
    tool = ('import subprocess,sys,time;from pathlib import Path;'
            'p=subprocess.Popen([sys.executable,"-c",sys.argv[2]]);'
            'Path(sys.argv[1]).write_text(str(p.pid));time.sleep(60)')
    host_script = ('import sys,os;from pathlib import Path;'
                   'Path(sys.argv[4]).write_text(str(os.getpid()));'
                   'from opendirector_backend.infrastructure.windows_processes import WindowsProcessRunner;'
                   'r=WindowsProcessRunner();r.run([sys.executable,"-c",sys.argv[1],sys.argv[2],sys.argv[3]],120)')
    host = subprocess.Popen([sys.executable, '-c', host_script, tool, str(pid_file), child, str(host_file)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    process_handle = None
    try:
        deadline = time.monotonic() + 15
        while not pid_file.exists():
            assert time.monotonic() < deadline and host.poll() is None
            time.sleep(.03)
        OpenProcess = api(k, 'OpenProcess', W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
        GetExitCode = api(k, 'GetExitCodeProcess', W.BOOL, W.HANDLE, C.POINTER(W.DWORD))
        TerminateProcess = api(k, 'TerminateProcess', W.BOOL, W.HANDLE, W.UINT)
        process_handle = OpenProcess(0x1000, False, int(pid_file.read_text()))
        assert process_handle
        owner = OpenProcess(1, False, int(host_file.read_text()))
        assert owner
        try:assert TerminateProcess(owner, 1)
        finally:Close(owner)
        host.wait(timeout=5)
        code = W.DWORD()
        while time.monotonic() < deadline:
            assert GetExitCode(process_handle, C.byref(code))
            if code.value != 259:break
            time.sleep(.03)
        assert code.value != 259, 'Owned descendant survived host death'
    finally:
        if host.poll() is None:host.kill();host.wait(timeout=5)
        if process_handle:Close(process_handle)
        host.stderr.close()


def test_native_asset_publication_supports_long_local_paths(tmp_path):
    from opendirector_connection.filesystem import private_directory
    files=platform_services(sys.platform).assets
    directory=tmp_path
    while len(str(directory))<280:directory=directory/('long-local-directory-'+'a'*20)
    private_directory(directory)
    source=directory/'staged.bin';target=directory/'published.bin'
    files.write_once(source,b'portable archive asset')
    files.publish(source,target)
    with files.read(target) as handle:assert handle.read()==b'portable archive asset'
    with files.read(source) as handle:assert handle.read()==b'portable archive asset'
