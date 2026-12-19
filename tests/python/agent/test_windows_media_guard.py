import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from opendirector.agent import cli_transport, windows_media_guard


pytestmark = [pytest.mark.cpu, pytest.mark.ready]

ROOT = Path(__file__).resolve().parents[3]


def fake_tool(path, code=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('')
    return path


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


def test_windows_environment_installs_media_tool_wrappers(tmp_path, monkeypatch):
    monkeypatch.setattr(cli_transport, '_windows', lambda: True)
    work = tmp_path / 'work'
    work.mkdir()
    env = cli_transport.environment(work, 'socket')
    cli_bin = work / '.opendirector-bin'
    assert Path(env['PATH'].split(os.pathsep)[0]) == cli_bin
    assert (cli_bin / 'opendirector.cmd').is_file()
    for tool in windows_media_guard.TOOLS:
        wrapper = cli_bin / f'{tool}.cmd'
        assert wrapper.is_file()
        text = wrapper.read_text(encoding='utf-8')
        assert f'opendirector.agent.windows_media_guard {tool} %*' in text
        assert sys.executable in text
        state = cli_bin / '.media-state'
        assert state.is_dir()
        assert (state / f'{tool}.failed').parent == state
    assert env[windows_media_guard.STATE_ENV] == str(cli_bin / '.media-state')
    assert env[windows_media_guard.SHIM_DIR_ENV] == str(cli_bin)


def test_initialization_failure_blocks_same_turn_launch_of_only_that_tool(tmp_path, capsys):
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
        return -1073741502 if Path(command[0]).name == 'ffmpeg.exe' else 0

    first = windows_media_guard.run_tool('ffmpeg', ['-version'], env=env, runner=runner)
    assert first == -1073741502
    assert calls == [[str(real / 'ffmpeg.exe'), '-version']]
    assert (state / 'ffmpeg.failed').is_file()
    diagnostic = capsys.readouterr().err
    assert 'ffmpeg' in diagnostic and '0xC0000142' in diagnostic

    second = windows_media_guard.run_tool('ffmpeg', ['-i', 'missing.mp4'], env=env, runner=runner)
    assert windows_media_guard.status_code(second) == 0xC0000142
    assert calls == [[str(real / 'ffmpeg.exe'), '-version']]
    diagnostic = capsys.readouterr().err
    assert 'not launched again' in diagnostic and 'blocked for this turn' in diagnostic

    probe = windows_media_guard.run_tool('ffprobe', ['-version'], env=env, runner=runner)
    assert probe == 0
    assert calls[-1] == [str(real / 'ffprobe.exe'), '-version']
    assert not (state / 'ffprobe.failed').exists()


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
    assert capsys.readouterr().err == ''

    corrected = windows_media_guard.run_tool('ffmpeg', ['-i', 'good.mp4'], env=env, runner=runner)
    assert corrected == 0
    assert len(calls) == 2
    assert not (state / 'ffmpeg.failed').exists()


def test_new_turn_environment_resets_failed_media_tool_state(tmp_path, monkeypatch, capsys):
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
    capsys.readouterr()

    second_env = cli_transport.environment(work, 'socket-2')
    second_env['PATH'] = os.pathsep.join([str(work / '.opendirector-bin'), str(real)])
    assert not (work / '.opendirector-bin/.media-state/ffmpeg.failed').exists()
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


def test_complex_arguments_stdio_and_exit_code_pass_through(tmp_path):
    shim = tmp_path / 'shim'
    real = tmp_path / 'real'
    script = real / 'ffmpeg.exe'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(
        f'#!{sys.executable}\n'
        'import json, os, sys\n'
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


@pytest.mark.skipif(os.name != 'nt', reason='Windows cmd wrapper test')
def test_windows_cmd_wrapper_runs_guard_and_reports_missing_real_tool(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    env = cli_transport.environment(work, 'socket')
    env['PATH'] = str(work / '.opendirector-bin')
    wrapper = work / '.opendirector-bin' / 'ffmpeg.cmd'
    result = subprocess.run(
        [os.environ['COMSPEC'], '/d', '/c', str(wrapper), '-version'],
        cwd=work, env=env, capture_output=True, timeout=20,
    )
    assert result.returncode == 9009
    assert b'ffmpeg.exe was not found on PATH.' in result.stderr
