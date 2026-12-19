import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import types

import pytest

from opendirector.agent import cli_transport, windows_media_guard


pytestmark = [pytest.mark.cpu, pytest.mark.ready]

ROOT = Path(__file__).resolve().parents[3]
REAL_PROBE = windows_media_guard._probe
PROCESS_GUARD = '''import os
import sys
import time
from opendirector.agent import windows_media_guard

tool, state, real, probe_count, launch_count, release, ready = sys.argv[1:8]
with open(ready, 'w', encoding='utf-8') as stream:
    stream.write('ready')

def probe(executable, env):
    with open(probe_count, 'a', encoding='utf-8') as stream:
        stream.write('probe\\n')
    deadline = time.monotonic() + 10
    while not os.path.exists(release):
        if time.monotonic() > deadline:
            raise TimeoutError('release wait timed out')
        time.sleep(0.01)
    return 0xC0000142

def runner(command, **kwargs):
    with open(launch_count, 'a', encoding='utf-8') as stream:
        stream.write('launch\\n')
    return 0

env = {
    **os.environ,
    'PATH': real + os.pathsep + os.environ.get('PATH', ''),
    'OPENDIRECTOR_MEDIA_TOOL_STATE': state,
    'OPENDIRECTOR_MEDIA_TOOL_SHIM': state + '-shim',
}
result = windows_media_guard.run_tool(tool, [], env=env, runner=runner, probe=probe)
sys.exit(windows_media_guard.exit_status(result))
'''
LOADER_FAILURES = (
    0xC0000142,
    0xC0000135,
    0xC000007B,
    0xC0000139,
    0xC0000138,
    0xC000012F,
)


def fake_tool(path, code=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('')
    return path


@pytest.fixture(autouse=True)
def successful_probe(monkeypatch):
    monkeypatch.setattr(windows_media_guard, '_probe', lambda executable, env: 0)


def make_script_tool(path, source):
    if os.name == 'nt':
        return windows_python_exe(path, source)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'#!{sys.executable}\n' + source, encoding='utf-8')
    path.chmod(0o755)
    return path


@pytest.fixture
def fake_launchers(monkeypatch):
    created = []

    def make(directory, tool):
        path = Path(directory) / f'{tool}.exe'
        path.write_bytes(b'launcher')
        created.append((Path(directory), tool))
        return path

    monkeypatch.setattr(windows_media_guard, 'make_launcher', make)
    return created


def subprocess_env(tmp_path, real_bin, **updates):
    shim = tmp_path / 'shim'
    state = tmp_path / 'state'
    path = os.pathsep.join([str(shim), str(real_bin)])
    values = {
        **os.environ,
        'PATH': path,
        windows_media_guard.STATE_ENV: str(state),
        windows_media_guard.SHIM_DIR_ENV: str(shim),
        'PYTHONPATH': os.pathsep.join(filter(None, [
            str(ROOT / 'packages/core/src'), os.environ.get('PYTHONPATH'),
        ])),
    }
    values.update(updates)
    return shim, state, values


@pytest.mark.parametrize('code, expected', [
    (0xC0000142, True),
    (-1073741502, True),
    (3221225794, True),
    (0xC0000135, True),
    (0xC000007B, True),
    (0xC0000139, True),
    (0xC0000138, True),
    (0xC000012F, True),
    (0, False),
    (1, False),
    (2, False),
    (255, False),
    (0xC0000005, False),
])
def test_initialization_status_classification(code, expected):
    assert windows_media_guard.initialization_failure(code) is expected
    assert windows_media_guard.status_code(code) == (code & 0xFFFFFFFF)
    if expected:
        assert '0x' + f'{code & 0xFFFFFFFF:08X}' in windows_media_guard.failure_message('ffmpeg', code)


def test_windows_environment_installs_media_tool_launchers(tmp_path, monkeypatch, fake_launchers):
    monkeypatch.setattr(cli_transport, '_windows', lambda: True)
    work = tmp_path / 'work'
    cli_bin = work / '.opendirector-bin'
    cli_bin.mkdir(parents=True)
    (cli_bin / 'ffmpeg.cmd').write_text('old')
    state_dir = cli_bin / '.media-state'
    state_dir.mkdir()
    (state_dir / 'ffmpeg.failed').write_text('C0000142')
    (state_dir / 'ffmpeg.healthy').write_text('1')
    env = cli_transport.environment(work, 'socket')
    assert Path(env['PATH'].split(os.pathsep)[0]) == cli_bin
    assert (cli_bin / 'opendirector.cmd').is_file()
    assert 'opendirector.cli %*' in (cli_bin / 'opendirector.cmd').read_text(encoding='utf-8')
    for tool in windows_media_guard.TOOLS:
        assert (cli_bin / f'{tool}.exe').is_file()
        assert not (cli_bin / f'{tool}.cmd').exists()
        assert (cli_bin, tool) in fake_launchers
        state = cli_bin / '.media-state'
        assert state.is_dir()
        assert not (state / f'{tool}.failed').exists()
        assert not (state / f'{tool}.healthy').exists()
    assert env[windows_media_guard.STATE_ENV] == str(cli_bin / '.media-state')
    assert env[windows_media_guard.SHIM_DIR_ENV] == str(cli_bin)


def test_make_launcher_uses_distlib_entry_point(tmp_path, monkeypatch):
    recorded = {}

    class Maker:
        def __init__(self, source_dir, target_dir):
            self.source_dir = source_dir
            self.target_dir = target_dir

        def make(self, specification, options=None):
            recorded['source_dir'] = self.source_dir
            recorded['specification'] = specification
            recorded['options'] = options
            recorded['settings'] = (self.force, self.clobber, getattr(self, 'executable', None), self.variants)
            path = Path(self.target_dir) / 'ffmpeg.exe'
            path.write_bytes(b'launcher')
            return [str(path)]

    scripts = types.ModuleType('distlib.scripts')
    scripts.ScriptMaker = Maker
    package = types.ModuleType('distlib')
    package.scripts = scripts
    monkeypatch.setitem(sys.modules, 'distlib', package)
    monkeypatch.setitem(sys.modules, 'distlib.scripts', scripts)

    path = windows_media_guard.make_launcher(tmp_path, 'ffmpeg')
    assert path == tmp_path / 'ffmpeg.exe'
    assert recorded['source_dir'] == str(Path(windows_media_guard.__file__).parent)
    assert recorded['specification'] == 'ffmpeg=opendirector.agent.windows_media_guard:main_ffmpeg'
    assert recorded['options'] == {'interpreter_args': ['-B', '-X', 'utf8']}
    assert recorded['settings'] == (True, True, None, {''})


def test_tool_entrypoints_forward_to_guard(monkeypatch):
    calls = []
    monkeypatch.setattr(
        windows_media_guard, 'run_tool',
        lambda tool, arguments: calls.append((tool, arguments)) or -1073741502)
    monkeypatch.setattr(sys, 'argv', ['ffmpeg.exe', '-i', 'R&D.mp4'])
    assert windows_media_guard.main_ffmpeg() == -1073741502
    monkeypatch.setattr(sys, 'argv', ['ffprobe.exe', '-version'])
    assert windows_media_guard.main_ffprobe() == -1073741502
    assert calls == [('ffmpeg', ['-i', 'R&D.mp4']), ('ffprobe', ['-version'])]


@pytest.mark.parametrize('loader_code', LOADER_FAILURES)
def test_initialization_failure_blocks_same_turn_launch_of_only_that_tool(tmp_path, capsys, loader_code):
    shim = tmp_path / 'shim'
    state = tmp_path / 'state'
    real = tmp_path / 'real'
    fake_tool(real / 'ffmpeg.exe')
    fake_tool(real / 'ffprobe.exe')
    env = {
        'PATH': os.pathsep.join([str(shim), str(real)]),
        windows_media_guard.STATE_ENV: str(state),
        windows_media_guard.SHIM_DIR_ENV: str(shim),
    }
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return loader_code if Path(command[0]).name == 'ffmpeg.exe' else 0

    first = windows_media_guard.run_tool('ffmpeg', ['-version'], env=env, runner=runner)
    assert first == loader_code
    assert calls == [[str(real / 'ffmpeg.exe'), '-version']]
    assert (state / 'ffmpeg.failed').is_file()
    diagnostic = capsys.readouterr().err
    assert 'ffmpeg' in diagnostic and f'0x{loader_code:08X}' in diagnostic

    second = windows_media_guard.run_tool('ffmpeg', ['-i', 'missing.mp4'], env=env, runner=runner)
    assert windows_media_guard.status_code(second) == loader_code
    assert calls == [[str(real / 'ffmpeg.exe'), '-version']]
    diagnostic = capsys.readouterr().err
    assert 'not launched again' in diagnostic and 'blocked for this turn' in diagnostic

    probe = windows_media_guard.run_tool('ffprobe', ['-version'], env=env, runner=runner)
    assert probe == 0
    assert calls[-1] == [str(real / 'ffprobe.exe'), '-version']
    assert not (state / 'ffprobe.failed').exists()


def test_shim_exe_is_skipped_and_real_exe_resolved(tmp_path):
    shim = tmp_path / 'shim'
    state = tmp_path / 'state'
    real = tmp_path / 'real'
    fake_tool(shim / 'ffmpeg.exe')
    fake_tool(real / 'ffmpeg.exe')
    env = {
        'PATH': os.pathsep.join([str(shim), str(real)]),
        windows_media_guard.STATE_ENV: str(state),
        windows_media_guard.SHIM_DIR_ENV: str(shim),
    }
    calls = []
    result = windows_media_guard.run_tool(
        'ffmpeg', ['-version'], env=env,
        runner=lambda command, **kwargs: calls.append(command) or 0)
    assert result == 0
    assert calls == [[str(real / 'ffmpeg.exe'), '-version']]


@pytest.mark.parametrize('extension', ['.cmd', '.bat'])
def test_non_native_earlier_wrapper_is_not_executed(tmp_path, extension):
    shim = tmp_path / 'shim'
    state = tmp_path / 'state'
    earlier = tmp_path / 'earlier'
    later = tmp_path / 'later'
    fake_tool(shim / 'ffmpeg.exe')
    fake_tool(earlier / f'ffmpeg{extension}')
    real = fake_tool(later / 'ffmpeg.exe')
    env = {
        'PATH': os.pathsep.join([str(shim), str(earlier), str(later)]),
        'PATHEXT': '.COM;.EXE;.BAT;.CMD',
        windows_media_guard.STATE_ENV: str(state),
        windows_media_guard.SHIM_DIR_ENV: str(shim),
    }
    calls = []
    result = windows_media_guard.run_tool(
        'ffmpeg', ['-version'], env=env,
        runner=lambda command, **kwargs: calls.append(command) or 0)
    assert result == 0
    assert calls == [[str(real), '-version']]


@pytest.mark.parametrize('extension', ['.cmd', '.bat'])
def test_non_native_only_wrapper_is_not_executed(tmp_path, capsys, extension):
    real = tmp_path / 'real'
    fake_tool(real / f'ffmpeg{extension}')
    env = {
        'PATH': str(real),
        'PATHEXT': '.COM;.EXE;.BAT;.CMD',
        windows_media_guard.STATE_ENV: str(tmp_path / 'state'),
    }
    calls = []
    result = windows_media_guard.run_tool(
        'ffmpeg', ['-version'], env=env,
        runner=lambda command, **kwargs: calls.append(command) or 0)
    assert result == 9009
    assert calls == []
    assert '.exe or .com' in capsys.readouterr().err


def test_native_com_earlier_path_entry_is_resolved(tmp_path):
    earlier = tmp_path / 'earlier'
    later = tmp_path / 'later'
    launcher = fake_tool(earlier / 'ffmpeg.com')
    fake_tool(later / 'ffmpeg.exe')
    env = {
        'PATH': os.pathsep.join([str(earlier), str(later)]),
        'PATHEXT': '.COM;.EXE;.BAT;.CMD',
        windows_media_guard.STATE_ENV: str(tmp_path / 'state'),
    }
    calls = []
    windows_media_guard.run_tool(
        'ffmpeg', [], env=env,
        runner=lambda command, **kwargs: calls.append(command) or 0)
    assert calls == [[str(launcher)]]


def test_native_pathext_order_is_preserved_within_one_directory(tmp_path):
    real = tmp_path / 'real'
    fake_tool(real / 'ffmpeg.exe')
    fake_tool(real / 'ffmpeg.com')
    fake_tool(real / 'ffmpeg.cmd')
    env = {
        'PATH': os.pathsep.join([str(real)]),
        'PATHEXT': '.CMD;.EXE;.COM',
        windows_media_guard.STATE_ENV: str(tmp_path / 'state'),
    }
    calls = []
    windows_media_guard.run_tool(
        'ffmpeg', [], env=env,
        runner=lambda command, **kwargs: calls.append(command) or 0)
    assert calls == [[str(real / 'ffmpeg.exe')]]


@pytest.mark.skipif(os.name == 'nt', reason='POSIX script fixture')
def test_native_com_earlier_path_launcher_runs_on_posix(tmp_path):
    shim = tmp_path / 'shim'
    earlier = tmp_path / 'earlier'
    later = tmp_path / 'later'
    fake_tool(shim / 'ffmpeg.exe')
    fake_tool(later / 'ffmpeg.exe')
    launcher = earlier / 'ffmpeg.com'
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text(
        f'#!{sys.executable}\n'
        'import json, sys\n'
        'print(json.dumps(sys.argv[1:], ensure_ascii=False))\n',
        encoding='utf-8',
    )
    launcher.chmod(0o755)
    _, state, env = subprocess_env(tmp_path, earlier)
    env['PATH'] = os.pathsep.join([str(shim), str(earlier), str(later)])
    result = subprocess.run(
        [sys.executable, '-m', 'opendirector.agent.windows_media_guard', 'ffmpeg', '-i', 'R&D.mp4'],
        capture_output=True, env=env, cwd=tmp_path, timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.decode('utf-8')) == ['-i', 'R&D.mp4']
    assert not (state / 'ffmpeg.failed').exists()


@pytest.mark.parametrize('exit_code', [1, 255])
def test_normal_nonzero_exit_is_not_marked_and_corrected_retry_runs(tmp_path, capsys, exit_code):
    shim = tmp_path / 'shim'
    state = tmp_path / 'state'
    real = tmp_path / 'real'
    fake_tool(real / 'ffmpeg.exe')
    env = {
        'PATH': os.pathsep.join([str(shim), str(real)]),
        windows_media_guard.STATE_ENV: str(state),
        windows_media_guard.SHIM_DIR_ENV: str(shim),
    }
    codes = iter([exit_code, 0])
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return next(codes)

    failed = windows_media_guard.run_tool('ffmpeg', ['-i', 'bad.mp4'], env=env, runner=runner)
    assert failed == exit_code
    assert not (state / 'ffmpeg.failed').exists()
    assert (state / 'ffmpeg.healthy').is_file()
    assert capsys.readouterr().err == ''

    corrected = windows_media_guard.run_tool('ffmpeg', ['-i', 'good.mp4'], env=env, runner=runner)
    assert corrected == 0
    assert len(calls) == 2
    assert not (state / 'ffmpeg.failed').exists()
    assert (state / 'ffmpeg.healthy').is_file()


def test_healthy_tool_later_loader_failure_blocks_retry(tmp_path, capsys):
    shim = tmp_path / 'shim'
    state = tmp_path / 'state'
    real = tmp_path / 'real'
    fake_tool(real / 'ffmpeg.exe')
    env = {
        'PATH': os.pathsep.join([str(shim), str(real)]),
        windows_media_guard.STATE_ENV: str(state),
        windows_media_guard.SHIM_DIR_ENV: str(shim),
    }
    warm = windows_media_guard.run_tool('ffmpeg', ['-version'], env=env, runner=lambda command, **kwargs: 0)
    assert warm == 0
    assert (state / 'ffmpeg.healthy').is_file()
    assert not (state / 'ffmpeg.failed').exists()
    calls = []

    def failing(command, **kwargs):
        calls.append(command)
        return 0xC0000139

    failed = windows_media_guard.run_tool('ffmpeg', ['-version'], env=env, runner=failing)
    assert windows_media_guard.status_code(failed) == 0xC0000139
    assert (state / 'ffmpeg.failed').is_file()
    assert not (state / 'ffmpeg.healthy').exists()
    assert '0xC0000139' in capsys.readouterr().err

    blocked = windows_media_guard.run_tool('ffmpeg', ['-version'], env=env, runner=failing)
    assert windows_media_guard.status_code(blocked) == 0xC0000139
    assert len(calls) == 1
    assert 'not launched again' in capsys.readouterr().err


def test_concurrent_probe_failure_launches_once_and_blocks(tmp_path, capsys):
    shim = tmp_path / 'shim'
    state = tmp_path / 'state'
    real = tmp_path / 'real'
    fake_tool(real / 'ffmpeg.exe')
    env = {
        'PATH': os.pathsep.join([str(shim), str(real)]),
        windows_media_guard.STATE_ENV: str(state),
        windows_media_guard.SHIM_DIR_ENV: str(shim),
    }
    probes = []
    launches = []
    release = threading.Event()
    second_probe = threading.Event()
    lock = threading.Lock()

    def probe(executable, env):
        with lock:
            probes.append(executable)
            if len(probes) == 2:
                second_probe.set()
            first = len(probes) == 1
        if first:
            release.wait(5)
            return 0xC0000142
        return 0

    def runner(command, **kwargs):
        launches.append(command)
        return 0

    results = []
    errors = []

    def call():
        try:
            results.append(
                windows_media_guard.run_tool('ffmpeg', ['-version'], env=env, runner=runner, probe=probe))
        except BaseException as error:
            errors.append(error)

    first = threading.Thread(target=call)
    second = threading.Thread(target=call)
    try:
        first.start()
        deadline = time.monotonic() + 5
        while not probes and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(probes) == 1
        second.start()
        assert not second_probe.wait(0.5)
        assert len(probes) == 1
    finally:
        release.set()
        first.join(5)
        second.join(5)
    assert not errors
    assert len(probes) == 1
    assert launches == []
    assert len(results) == 2
    assert all(windows_media_guard.status_code(code) == 0xC0000142 for code in results)
    assert (state / 'ffmpeg.failed').is_file()
    assert not (state / 'ffmpeg.healthy').exists()
    diagnostic = capsys.readouterr().err
    assert 'not launched again' in diagnostic


@pytest.mark.parametrize('outcome', ['loader', 'oserror'])
def test_probe_failure_blocks_without_launching_actual(tmp_path, capsys, outcome):
    shim = tmp_path / 'shim'
    state = tmp_path / 'state'
    real = tmp_path / 'real'
    fake_tool(real / 'ffmpeg.exe')
    env = {
        'PATH': os.pathsep.join([str(shim), str(real)]),
        windows_media_guard.STATE_ENV: str(state),
        windows_media_guard.SHIM_DIR_ENV: str(shim),
    }
    probes = []
    launches = []

    def probe(executable, env):
        probes.append(executable)
        if outcome == 'loader':
            return 0xC0000142
        raise OSError('probe failed')

    def runner(command, **kwargs):
        launches.append(command)
        return 0

    first = windows_media_guard.run_tool(
        'ffmpeg', ['-sample'], env=env, runner=runner, probe=probe)
    assert first != 0
    assert len(probes) == 1
    assert launches == []
    assert (state / 'ffmpeg.failed').is_file()
    assert not (state / 'ffmpeg.healthy').exists()
    diagnostic = capsys.readouterr().err
    if outcome == 'loader':
        assert '0xC0000142' in diagnostic
    else:
        assert 'probe failed' in diagnostic

    second = windows_media_guard.run_tool(
        'ffmpeg', ['-sample'], env=env, runner=runner, probe=probe)
    assert windows_media_guard.status_code(second) == windows_media_guard.status_code(first)
    assert len(probes) == 1
    assert launches == []
    assert 'not launched again' in capsys.readouterr().err


def test_probe_non_loader_code_marks_healthy(tmp_path):
    shim = tmp_path / 'shim'
    state = tmp_path / 'state'
    real = tmp_path / 'real'
    fake_tool(real / 'ffmpeg.exe')
    env = {
        'PATH': os.pathsep.join([str(shim), str(real)]),
        windows_media_guard.STATE_ENV: str(state),
        windows_media_guard.SHIM_DIR_ENV: str(shim),
    }
    probes = []
    launches = []

    def probe(executable, env):
        probes.append(executable)
        return 1

    result = windows_media_guard.run_tool(
        'ffmpeg', ['-sample'], env=env,
        runner=lambda command, **kwargs: launches.append(command) or 0,
        probe=probe)
    assert result == 0
    assert len(probes) == 1
    assert len(launches) == 1
    assert (state / 'ffmpeg.healthy').is_file()
    assert not (state / 'ffmpeg.failed').exists()


def test_default_probe_runs_version_with_devnull(tmp_path, monkeypatch):
    calls = []
    executable = tmp_path / 'ffmpeg.exe'
    env = {'PATHEXT': '.EXE'}
    monkeypatch.setattr(
        windows_media_guard.subprocess, 'run',
        lambda command, **kwargs: calls.append((command, kwargs)) or types.SimpleNamespace(returncode=7))
    assert REAL_PROBE(executable, env) == 7
    command, kwargs = calls[0]
    assert command == [str(executable), '-version']
    assert kwargs == {
        'env': env,
        'stdin': windows_media_guard.subprocess.DEVNULL,
        'stdout': windows_media_guard.subprocess.DEVNULL,
        'stderr': windows_media_guard.subprocess.DEVNULL,
        'timeout': windows_media_guard.PROBE_TIMEOUT,
        'check': False,
    }


def test_probe_timeout_is_retryable(tmp_path, monkeypatch, capsys):
    shim = tmp_path / 'shim'
    state = tmp_path / 'state'
    real = tmp_path / 'real'
    fake_tool(real / 'ffmpeg.exe')
    env = {
        'PATH': os.pathsep.join([str(shim), str(real)]),
        windows_media_guard.STATE_ENV: str(state),
        windows_media_guard.SHIM_DIR_ENV: str(shim),
    }
    attempts = []
    launches = []

    def probe(executable, env):
        attempts.append(executable)
        if len(attempts) == 1:
            raise windows_media_guard.subprocess.TimeoutExpired(
                [str(executable), '-version'], windows_media_guard.PROBE_TIMEOUT)
        return 0

    def runner(command, **kwargs):
        launches.append(command)
        return 0

    timed_out = windows_media_guard.run_tool(
        'ffmpeg', ['-sample'], env=env, runner=runner, probe=probe)
    assert timed_out == windows_media_guard.PROBE_TIMEOUT_EXIT
    assert launches == []
    assert not (state / 'ffmpeg.failed').exists()
    assert not (state / 'ffmpeg.healthy').exists()
    diagnostic = capsys.readouterr().err
    assert 'timed out' in diagnostic and 'retry' in diagnostic
    assert windows_media_guard._LOCKS == {}

    retried = windows_media_guard.run_tool(
        'ffmpeg', ['-sample'], env=env, runner=runner, probe=probe)
    assert retried == 0
    assert len(attempts) == 2
    assert launches == [[str(real / 'ffmpeg.exe'), '-sample']]
    assert (state / 'ffmpeg.healthy').is_file()
    assert not (state / 'ffmpeg.failed').exists()


def test_blocking_probe_does_not_block_second_caller_indefinitely(tmp_path, capsys):
    shim = tmp_path / 'shim'
    state = tmp_path / 'state'
    real = tmp_path / 'real'
    fake_tool(real / 'ffmpeg.exe')
    env = {
        'PATH': os.pathsep.join([str(shim), str(real)]),
        windows_media_guard.STATE_ENV: str(state),
        windows_media_guard.SHIM_DIR_ENV: str(shim),
    }
    first_probe = threading.Event()
    probes = []
    launches = []
    lock = threading.Lock()
    results = []
    errors = []

    def probe(executable, env):
        with lock:
            probes.append(executable)
            first = len(probes) == 1
        if first:
            first_probe.set()
            time.sleep(0.15)
            raise windows_media_guard.subprocess.TimeoutExpired(
                [str(executable), '-version'], windows_media_guard.PROBE_TIMEOUT)
        return 0

    def runner(command, **kwargs):
        launches.append(command)
        return 0

    def call():
        try:
            results.append(
                windows_media_guard.run_tool(
                    'ffmpeg', ['-sample'], env=env, runner=runner, probe=probe))
        except BaseException as error:
            errors.append(error)

    first = threading.Thread(target=call)
    second = threading.Thread(target=call)
    try:
        first.start()
        assert first_probe.wait(5)
        second.start()
        first.join(5)
        second.join(5)
    finally:
        if first.is_alive() or second.is_alive():
            first.join(0.1)
            second.join(0.1)
    assert not first.is_alive() and not second.is_alive()
    assert not errors
    assert len(probes) == 2
    assert windows_media_guard.PROBE_TIMEOUT_EXIT in [
        windows_media_guard.status_code(code) for code in results
    ]
    assert 0 in results
    assert launches == [[str(real / 'ffmpeg.exe'), '-sample']]
    assert (state / 'ffmpeg.healthy').is_file()
    assert 'timed out' in capsys.readouterr().err


@pytest.mark.skipif(os.name == 'nt', reason='POSIX blocking script fixture')
def test_default_probe_timeout_kills_blocking_tool_and_is_retryable(tmp_path, monkeypatch, capsys):
    shim = tmp_path / 'shim'
    state = tmp_path / 'state'
    real = tmp_path / 'real'
    marker = tmp_path / 'probe-marker'
    source = (
        'import os, sys, time\n'
        'if sys.argv[1:] == ["-version"]:\n'
        '    path = os.environ["FAKE_PROBE_MARKER"]\n'
        '    if not os.path.exists(path):\n'
        '        with open(path, "w", encoding="utf-8") as stream:\n'
        '            stream.write("blocked")\n'
        '        time.sleep(5)\n'
        '    sys.exit(0)\n'
        'sys.exit(0)\n'
    )
    make_script_tool(real / 'ffmpeg.exe', source)
    env = {
        'PATH': os.pathsep.join([str(shim), str(real)]),
        windows_media_guard.STATE_ENV: str(state),
        windows_media_guard.SHIM_DIR_ENV: str(shim),
        'FAKE_PROBE_MARKER': str(marker),
    }
    monkeypatch.setattr(windows_media_guard, '_probe', REAL_PROBE)
    monkeypatch.setattr(windows_media_guard, 'PROBE_TIMEOUT', 0.2)
    launches = []

    def runner(command, **kwargs):
        launches.append(command)
        return 0

    timed_out = windows_media_guard.run_tool('ffmpeg', ['-sample'], env=env, runner=runner)
    assert timed_out == windows_media_guard.PROBE_TIMEOUT_EXIT
    assert launches == []
    assert not (state / 'ffmpeg.failed').exists()
    assert not (state / 'ffmpeg.healthy').exists()
    assert 'timed out' in capsys.readouterr().err
    assert windows_media_guard._LOCKS == {}

    retried = windows_media_guard.run_tool('ffmpeg', ['-sample'], env=env, runner=runner)
    assert retried == 0
    assert launches == [[str(real / 'ffmpeg.exe'), '-sample']]
    assert (state / 'ffmpeg.healthy').is_file()
    assert not (state / 'ffmpeg.failed').exists()


def test_concurrent_normal_calls_both_succeed(tmp_path):
    shim = tmp_path / 'shim'
    state = tmp_path / 'state'
    real = tmp_path / 'real'
    fake_tool(real / 'ffmpeg.exe')
    env = {
        'PATH': os.pathsep.join([str(shim), str(real)]),
        windows_media_guard.STATE_ENV: str(state),
        windows_media_guard.SHIM_DIR_ENV: str(shim),
    }
    launched = []
    lock = threading.Lock()

    def runner(command, **kwargs):
        with lock:
            launched.append(command)
        return 0

    results = []
    threads = [
        threading.Thread(
            target=lambda: results.append(
                windows_media_guard.run_tool('ffmpeg', ['-version'], env=env, runner=runner)))
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert results == [0, 0]
    assert len(launched) == 2
    assert not (state / 'ffmpeg.failed').exists()
    assert not list((state).glob('*.failed'))


def test_cold_concurrent_calls_overlap_after_probe(tmp_path):
    shim = tmp_path / 'shim'
    state = tmp_path / 'state'
    real = tmp_path / 'real'
    fake_tool(real / 'ffmpeg.exe')
    env = {
        'PATH': os.pathsep.join([str(shim), str(real)]),
        windows_media_guard.STATE_ENV: str(state),
        windows_media_guard.SHIM_DIR_ENV: str(shim),
    }
    probes = []
    barrier = threading.Barrier(2, timeout=2)
    launched = []
    lock = threading.Lock()
    results = []
    errors = []

    def probe(executable, env):
        probes.append(executable)
        return 0

    def runner(command, **kwargs):
        barrier.wait()
        with lock:
            launched.append(command)
        return 0

    def call():
        try:
            results.append(
                windows_media_guard.run_tool(
                    'ffmpeg', ['-version'], env=env, runner=runner, probe=probe))
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=call) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert not errors
    assert len(probes) == 1
    assert results == [0, 0]
    assert len(launched) == 2
    assert (state / 'ffmpeg.healthy').is_file()
    assert not (state / 'ffmpeg.failed').exists()
    assert windows_media_guard._LOCKS == {}


def test_warmed_concurrent_calls_overlap(tmp_path):
    shim = tmp_path / 'shim'
    state = tmp_path / 'state'
    real = tmp_path / 'real'
    fake_tool(real / 'ffmpeg.exe')
    env = {
        'PATH': os.pathsep.join([str(shim), str(real)]),
        windows_media_guard.STATE_ENV: str(state),
        windows_media_guard.SHIM_DIR_ENV: str(shim),
    }
    warm = windows_media_guard.run_tool('ffmpeg', ['-version'], env=env, runner=lambda command, **kwargs: 0)
    assert warm == 0
    assert (state / 'ffmpeg.healthy').is_file()
    barrier = threading.Barrier(2, timeout=2)
    launched = []
    lock = threading.Lock()
    results = []
    errors = []

    def runner(command, **kwargs):
        barrier.wait()
        with lock:
            launched.append(command)
        return 0

    def call():
        try:
            results.append(
                windows_media_guard.run_tool('ffmpeg', ['-version'], env=env, runner=runner))
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=call) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert not errors
    assert results == [0, 0]
    assert len(launched) == 2
    assert windows_media_guard._LOCKS == {}


def test_locks_registry_releases_distinct_state_dirs(tmp_path):
    shim = tmp_path / 'shim'
    real = tmp_path / 'real'
    fake_tool(real / 'ffmpeg.exe')
    for index in range(6):
        state = tmp_path / f'state-{index}'
        env = {
            'PATH': os.pathsep.join([str(shim), str(real)]),
            windows_media_guard.STATE_ENV: str(state),
            windows_media_guard.SHIM_DIR_ENV: str(shim),
        }
        code = 0xC0000142 if index % 2 else 0
        result = windows_media_guard.run_tool(
            'ffmpeg', ['-version'], env=env,
            runner=lambda command, **kwargs: code)
        assert result == code
    assert windows_media_guard._LOCKS == {}


def test_concurrent_tools_have_independent_locks(tmp_path):
    shim = tmp_path / 'shim'
    state = tmp_path / 'state'
    real = tmp_path / 'real'
    fake_tool(real / 'ffmpeg.exe')
    fake_tool(real / 'ffprobe.exe')
    env = {
        'PATH': os.pathsep.join([str(shim), str(real)]),
        windows_media_guard.STATE_ENV: str(state),
        windows_media_guard.SHIM_DIR_ENV: str(shim),
    }
    ffmpeg_started = threading.Event()
    release_ffmpeg = threading.Event()
    ffprobe_done = threading.Event()
    results = {}
    errors = []

    def ffmpeg_runner(command, **kwargs):
        ffmpeg_started.set()
        release_ffmpeg.wait(5)
        return 0xC0000142

    def ffprobe_runner(command, **kwargs):
        ffprobe_done.set()
        return 0

    def run(tool, runner):
        try:
            results[tool] = windows_media_guard.run_tool(tool, ['-version'], env=env, runner=runner)
        except BaseException as error:
            errors.append(error)

    ffmpeg_thread = threading.Thread(target=run, args=('ffmpeg', ffmpeg_runner))
    ffprobe_thread = threading.Thread(target=run, args=('ffprobe', ffprobe_runner))
    try:
        ffmpeg_thread.start()
        assert ffmpeg_started.wait(5)
        ffprobe_thread.start()
        assert ffprobe_done.wait(0.5)
    finally:
        release_ffmpeg.set()
        ffmpeg_thread.join(5)
        ffprobe_thread.join(5)
    assert not errors
    assert results['ffprobe'] == 0
    assert windows_media_guard.status_code(results['ffmpeg']) == 0xC0000142
    assert (state / 'ffmpeg.failed').is_file()
    assert not (state / 'ffprobe.failed').exists()


def test_new_turn_environment_resets_failed_media_tool_state(
        tmp_path, monkeypatch, capsys, fake_launchers):
    monkeypatch.setattr(cli_transport, '_windows', lambda: True)
    work = tmp_path / 'work'
    work.mkdir()
    real = tmp_path / 'real'
    fake_tool(real / 'ffmpeg.exe')
    first_env = cli_transport.environment(work, 'socket-1')
    first_env['PATH'] = os.pathsep.join([str(work / '.opendirector-bin'), str(real)])

    failed = windows_media_guard.run_tool(
        'ffmpeg', ['-version'], env=first_env, runner=lambda command, **kwargs: 0xC0000142)
    assert windows_media_guard.status_code(failed) == 0xC0000142
    assert (work / '.opendirector-bin/.media-state/ffmpeg.failed').is_file()
    (work / '.opendirector-bin/.media-state/ffprobe.healthy').write_text('1')
    capsys.readouterr()

    second_env = cli_transport.environment(work, 'socket-2')
    second_env['PATH'] = os.pathsep.join([str(work / '.opendirector-bin'), str(real)])
    assert not (work / '.opendirector-bin/.media-state/ffmpeg.failed').exists()
    assert not (work / '.opendirector-bin/.media-state/ffprobe.healthy').exists()
    calls = []
    retried = windows_media_guard.run_tool(
        'ffmpeg', ['-version'], env=second_env,
        runner=lambda command, **kwargs: calls.append(command) or 0)
    assert retried == 0
    assert calls == [[str(real / 'ffmpeg.exe'), '-version']]


def test_startup_oserror_marks_tool_and_blocks_retry(tmp_path, capsys):
    shim = tmp_path / 'shim'
    state = tmp_path / 'state'
    real = tmp_path / 'real'
    fake_tool(real / 'ffmpeg.exe')
    env = {
        'PATH': os.pathsep.join([str(shim), str(real)]),
        windows_media_guard.STATE_ENV: str(state),
        windows_media_guard.SHIM_DIR_ENV: str(shim),
    }
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        raise OSError('loader failure')

    assert windows_media_guard.run_tool('ffmpeg', ['-version'], env=env, runner=runner) != 0
    assert 'loader failure' in capsys.readouterr().err
    assert (state / 'ffmpeg.failed').is_file()
    blocked = windows_media_guard.run_tool('ffmpeg', ['-version'], env=env, runner=runner)
    assert blocked != 0
    assert len(calls) == 1
    assert 'not launched again' in capsys.readouterr().err


@pytest.mark.skipif(os.name == 'nt', reason='POSIX executable fixture')
def test_complex_arguments_stdio_and_exit_code_pass_through(tmp_path):
    shim = tmp_path / 'shim'
    real = tmp_path / 'real'
    script = real / 'ffmpeg.exe'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(
        f'#!{sys.executable}\n'
        'import json, os, sys\n'
        'if sys.argv[1:] == ["-version"]:\n'
        '    sys.exit(0)\n'
        'data = sys.stdin.buffer.read()\n'
        'out = json.dumps({"argv": sys.argv[1:], "stdin": data.decode("utf-8")}, ensure_ascii=False)\n'
        'sys.stdout.buffer.write(out.encode("utf-8"))\n'
        'sys.stderr.buffer.write("媒体错误".encode("utf-8"))\n'
        'sys.exit(int(os.environ.get("FAKE_EXIT", "0")))\n',
        encoding='utf-8',
    )
    script.chmod(0o755)
    decoy = shim / 'ffmpeg.exe'
    decoy.parent.mkdir(parents=True, exist_ok=True)
    decoy.write_text(f'#!{sys.executable}\nimport sys\nsys.exit(99)\n', encoding='utf-8')
    decoy.chmod(0o755)
    arguments = [
        '-vf', "drawtext=text='100% 猫|cat&dog'",
        'input file "quoted".mp4',
        '-progress', 'pipe:1', '-',
    ]
    stdin = '猫 stdin\n'.encode('utf-8')

    _, state, env = subprocess_env(tmp_path, real, FAKE_EXIT='7')
    command = [sys.executable, '-m', 'opendirector.agent.windows_media_guard', 'ffmpeg', *arguments]
    first = subprocess.run(command, input=stdin, capture_output=True, env=env, cwd=tmp_path, timeout=20)
    assert first.returncode == 7
    assert first.stderr == '媒体错误'.encode('utf-8')
    assert json.loads(first.stdout.decode('utf-8')) == {'argv': arguments, 'stdin': '猫 stdin\n'}
    assert not (state / 'ffmpeg.failed').exists()

    env['FAKE_EXIT'] = '0'
    retried = subprocess.run(command, input=stdin, capture_output=True, env=env, cwd=tmp_path, timeout=20)
    assert retried.returncode == 0
    assert json.loads(retried.stdout.decode('utf-8')) == {'argv': arguments, 'stdin': '猫 stdin\n'}
    assert not (state / 'ffmpeg.failed').exists()


def windows_python_exe(path, source):
    from distlib.scripts import ScriptMaker

    script = path.with_suffix('.py')
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text('#!python\n' + source, encoding='utf-8', newline='\n')
    maker = ScriptMaker(str(script.parent), str(script.parent))
    maker.clobber = True
    maker.force = True
    return Path(maker.make(script.name)[0])


def test_concurrent_guard_processes_share_state_lock(tmp_path):
    real = tmp_path / 'real'
    state = tmp_path / 'state'
    probe_count = tmp_path / 'probe.txt'
    launch_count = tmp_path / 'launch.txt'
    release = tmp_path / 'release'
    fake_tool(real / 'ffmpeg.exe')
    helper = tmp_path / 'guard_process.py'
    helper.write_text(PROCESS_GUARD, encoding='utf-8')
    env = {
        **os.environ,
        'PYTHONPATH': os.pathsep.join(filter(None, [
            str(ROOT / 'packages/core/src'), os.environ.get('PYTHONPATH'),
        ])),
    }

    def command(ready):
        return [
            sys.executable, str(helper), 'ffmpeg', str(state), str(real),
            str(probe_count), str(launch_count), str(release), str(ready),
        ]

    first_ready = tmp_path / 'ready-first'
    second_ready = tmp_path / 'ready-second'
    first = subprocess.Popen(
        command(first_ready), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    second = None
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if first_ready.exists() and probe_count.exists() and probe_count.read_text(encoding='utf-8').strip():
                break
            if first.poll() is not None:
                break
            time.sleep(0.01)
        assert probe_count.exists() and len(probe_count.read_text(encoding='utf-8').splitlines()) == 1
        second = subprocess.Popen(
            command(second_ready), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not second_ready.exists():
            assert second.poll() is None
            time.sleep(0.01)
        assert second_ready.exists()
        deadline = time.monotonic() + 0.5
        while time.monotonic() < deadline:
            assert len(probe_count.read_text(encoding='utf-8').splitlines()) == 1
            time.sleep(0.02)
        assert second.poll() is None
        release.write_text('go', encoding='utf-8')
        first_out, first_err = first.communicate(timeout=10)
        second_out, second_err = second.communicate(timeout=10)
    finally:
        try:
            release.write_text('go', encoding='utf-8')
        except OSError:
            pass
        for process in (first, second):
            if process is not None and process.poll() is None:
                process.kill()
                process.wait(timeout=5)
    assert first.returncode != 0
    assert second.returncode != 0
    assert b'not launched again' in second_err
    assert len(probe_count.read_text(encoding='utf-8').splitlines()) == 1
    assert not launch_count.exists() or not launch_count.read_text(encoding='utf-8').strip()
    assert (state / 'ffmpeg.failed').is_file()


@pytest.mark.skipif(os.name != 'nt', reason='Windows generated launcher test')
def test_windows_generated_launcher_passes_arguments_stdio_exit_and_blocks(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    real = tmp_path / 'real'
    real.mkdir()
    count = tmp_path / 'count.txt'
    env = cli_transport.environment(work, 'socket-1')
    source = (
        'import json, os, sys\n'
        'if sys.argv[1:] == ["-version"]:\n'
        '    sys.exit(0)\n'
        'with open(os.environ["FAKE_COUNT"], "a", encoding="utf-8") as stream:\n'
        '    stream.write("call\\n")\n'
        'data = sys.stdin.buffer.read()\n'
        'out = json.dumps({"argv": sys.argv[1:], "stdin": data.decode("utf-8")}, ensure_ascii=False)\n'
        'sys.stdout.buffer.write(out.encode("utf-8"))\n'
        'sys.stderr.buffer.write("媒体错误".encode("utf-8"))\n'
        'sys.exit(int(os.environ.get("FAKE_EXIT", "0")))\n'
    )
    windows_python_exe(real / 'ffmpeg.exe', source)
    shim_dir = work / '.opendirector-bin'
    env['PATH'] = os.pathsep.join([str(shim_dir), str(real), env.get('PATH', '')])
    env['FAKE_COUNT'] = str(count)
    env['FAKE_EXIT'] = '7'
    arguments = [
        '-filter_complex', '[0:a]pan=stereo|c0=c0|c1=c1',
        'C:\\clips\\R&D\\100%\\input file "quoted".mp4',
        '场景𠮷.mp4',
    ]
    command = [str(shim_dir / 'ffmpeg.exe'), *arguments]
    stdin = '猫 stdin\n'.encode('utf-8')

    first = subprocess.run(
        command, input=stdin, capture_output=True, env=env, cwd=work, timeout=20,
    )
    assert first.returncode == 7
    assert first.stderr == '媒体错误'.encode('utf-8')
    assert json.loads(first.stdout.decode('utf-8')) == {'argv': arguments, 'stdin': '猫 stdin\n'}
    assert len(count.read_text(encoding='utf-8').splitlines()) == 1

    env['FAKE_EXIT'] = '0'
    retried = subprocess.run(
        command, input=stdin, capture_output=True, env=env, cwd=work, timeout=20,
    )
    assert retried.returncode == 0
    assert json.loads(retried.stdout.decode('utf-8')) == {'argv': arguments, 'stdin': '猫 stdin\n'}
    assert len(count.read_text(encoding='utf-8').splitlines()) == 2

    env['FAKE_EXIT'] = '-1073741502'
    failed = subprocess.run(
        command, input=stdin, capture_output=True, env=env, cwd=work, timeout=20,
    )
    assert windows_media_guard.status_code(failed.returncode) == 0xC0000142
    assert b'0xC0000142' in failed.stderr
    assert len(count.read_text(encoding='utf-8').splitlines()) == 3

    blocked = subprocess.run(
        command, input=stdin, capture_output=True, env=env, cwd=work, timeout=20,
    )
    assert windows_media_guard.status_code(blocked.returncode) == 0xC0000142
    assert b'not launched again' in blocked.stderr
    assert len(count.read_text(encoding='utf-8').splitlines()) == 3

    next_env = cli_transport.environment(work, 'socket-2')
    next_env['PATH'] = os.pathsep.join([str(shim_dir), str(real), next_env.get('PATH', '')])
    next_env['FAKE_COUNT'] = str(count)
    next_env['FAKE_EXIT'] = '0'
    reset = subprocess.run(
        command, input=stdin, capture_output=True, env=next_env, cwd=work, timeout=20,
    )
    assert reset.returncode == 0
    assert len(count.read_text(encoding='utf-8').splitlines()) == 4


@pytest.mark.skipif(os.name != 'nt', reason='Windows PowerShell launcher test')
def test_windows_powershell_uses_path_launcher_and_blocks_failed_tool(tmp_path):
    from opendirector.agent.windows_powershell import system_powershell

    work = tmp_path / 'work'
    work.mkdir()
    real = tmp_path / 'real'
    real.mkdir()
    args_file = tmp_path / 'args.json'
    count = tmp_path / 'count.txt'
    env = cli_transport.environment(work, 'socket')
    source = (
        'import json, os, sys\n'
        'if sys.argv[1:] == ["-version"]:\n'
        '    sys.exit(0)\n'
        'with open(os.environ["FAKE_COUNT"], "a", encoding="utf-8") as stream:\n'
        '    stream.write("call\\n")\n'
        'with open(os.environ["FAKE_ARGS_FILE"], "w", encoding="utf-8") as stream:\n'
        '    json.dump(sys.argv[1:], stream, ensure_ascii=False)\n'
        'sys.stderr.buffer.write("媒体错误".encode("utf-8"))\n'
        'sys.exit(int(os.environ.get("FAKE_EXIT", "0")))\n'
    )
    windows_python_exe(real / 'ffmpeg.exe', source)
    shim_dir = work / '.opendirector-bin'
    env['PATH'] = os.pathsep.join([str(shim_dir), str(real), env.get('PATH', '')])
    env['FAKE_ARGS_FILE'] = str(args_file)
    env['FAKE_COUNT'] = str(count)
    env['FAKE_EXIT'] = '0'
    wrapper = shim_dir / 'ffmpeg.exe'
    arguments = [
        '-filter_complex', '[0:a]pan=stereo|c0=c0|c1=c1',
        "C:\\clips\\R&D\\100%\\input file 'quoted'.mp4",
        '场景𠮷.mp4',
    ]

    def quote(value):
        return "'" + value.replace("'", "''") + "'"

    def run(command):
        script = (
            f"$resolved = (Get-Command {command}).Source; "
            f"if ($resolved -ne {quote(str(wrapper))}) {{ exit 91 }}; "
            '& ' + command + ' ' + ' '.join(quote(value) for value in arguments)
            + '; exit $LASTEXITCODE'
        )
        return subprocess.run(
            [str(system_powershell()), '-NoProfile', '-NonInteractive', '-Command', script],
            cwd=work, env=env, input=b'', capture_output=True, timeout=30,
        )

    first = run('ffmpeg')
    assert first.returncode == 0, first.stderr.decode(errors='replace')
    assert json.loads(args_file.read_text(encoding='utf-8')) == arguments
    assert len(count.read_text(encoding='utf-8').splitlines()) == 1

    explicit = run('ffmpeg.exe')
    assert explicit.returncode == 0, explicit.stderr.decode(errors='replace')
    assert json.loads(args_file.read_text(encoding='utf-8')) == arguments
    assert len(count.read_text(encoding='utf-8').splitlines()) == 2

    env['FAKE_EXIT'] = '-1073741502'
    failed = run('ffmpeg')
    output = failed.stdout + failed.stderr
    assert failed.returncode != 0
    assert b'0xC0000142' in output
    assert len(count.read_text(encoding='utf-8').splitlines()) == 3

    env['FAKE_EXIT'] = '0'
    blocked = run('ffmpeg')
    output = blocked.stdout + blocked.stderr
    assert blocked.returncode != 0
    assert b'not launched again' in output
    assert len(count.read_text(encoding='utf-8').splitlines()) == 3
