"""Background media processes must not inherit the server's stdin control pipe."""
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from PIL import Image
from process_helpers import python_cli

from opendirector.application.library import creation_assets
from opendirector.application.library.creation_assets import CreationAssets
from opendirector.application.media_tools import creation_video_compatibility
from opendirector.application.media_tools.creation_video_compatibility import CreationVideoCompatibility
from opendirector.application.motion import motion_web_render as motion
from opendirector.media import character_workshop, download_worker, probe, processing, thumbnails, workshop_dialogue

pytestmark = pytest.mark.cpu


@pytest.mark.parametrize(('command', 'expected'), [
    (['ffmpeg', '-v', 'error'], ['ffmpeg', '-nostdin', '-v', 'error']),
    (['/opt/bin/ffmpeg', '-nostdin', '-v', 'error'], ['/opt/bin/ffmpeg', '-nostdin', '-v', 'error']),
    ([r'C:\Program Files\ffmpeg\bin\ffmpeg.exe', '-version'],
     [r'C:\Program Files\ffmpeg\bin\ffmpeg.exe', '-nostdin', '-version']),
    (['ffprobe', '-v', 'error'], ['ffprobe', '-v', 'error']),
])
def test_processing_isolates_stdin_and_adds_nostdin_once(monkeypatch, command, expected):
    calls = []

    def fake_run(arguments, **kwargs):
        calls.append((list(arguments), kwargs))
        return subprocess.CompletedProcess(arguments, 0, b'', b'')

    monkeypatch.setattr(processing.subprocess, 'run', fake_run)
    processing._process(command, timeout=5)
    arguments, kwargs = calls[0]
    assert arguments == expected
    assert kwargs['stdin'] is subprocess.DEVNULL
    assert kwargs['capture_output'] is True and kwargs['timeout'] == 5


SHIM_SOURCE = """\
import os
import subprocess
import sys

args = sys.argv[1:]
if not ({is_ffmpeg!r} and "-nostdin" in args):
    os.read(0, 1)
raise SystemExit(subprocess.call([{real!r}, *args]))
"""

WATCH_WORKER_SOURCE = """\
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path
from PIL import Image
from opendirector.media import processing

ready = threading.Event()

def watch_parent():
    ready.set()
    while os.read(sys.stdin.fileno(), 1):
        pass

threading.Thread(target=watch_parent, name='opendirector-parent-watch', daemon=True).start()
if not ready.wait(5):
    raise SystemExit('watcher did not start')
time.sleep(0.05)

source = Path(sys.argv[1])
audio_out = Path(sys.argv[2])
frame_out = Path(sys.argv[3])
audio = processing.audio_track(source, audio_out, mode='background')
frame = processing.frame_at(source, 0.25, frame_out)
with Image.open(frame_out) as image:
    size = list(image.size)
print(json.dumps({
    'audioBytes': len(audio),
    'frameBytes': len(frame),
    'size': size,
    'ffmpeg': shutil.which('ffmpeg'),
    'ffprobe': shutil.which('ffprobe'),
}), flush=True)
"""

_READ_LIMIT = 64 * 1024


def _kill(process):
    try:
        process.kill()
    except OSError:
        pass


def _close_stdin(process):
    stream = process.stdin
    process.stdin = None
    if stream is not None and not stream.closed:
        stream.close()


def _terminate(process, timeout=10):
    if process.poll() is not None:
        return
    if os.name == 'nt':
        killed = False
        try:
            completed = subprocess.run(
                ['taskkill', '/PID', str(process.pid), '/T', '/F'],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=timeout, check=False)
            killed = completed.returncode == 0
        except (OSError, subprocess.SubprocessError):
            killed = False
        if not killed:
            _kill(process)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        if process.poll() is None:
            _kill(process)
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(process)
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired as error:
            raise AssertionError(f'worker process {process.pid} did not exit after termination') from error


def _read_bounded(path):
    with path.open('rb') as stream:
        data = stream.read(_READ_LIMIT + 1)
    text = data[:_READ_LIMIT].decode('utf-8', errors='replace')
    return text + '\n[truncated]' if len(data) > _READ_LIMIT else text


def _run_watched_worker(tmp_path, source, audio_out, frame_out, *, env=None, timeout=20):
    worker = tmp_path / 'watch_worker.py'
    worker.write_text(WATCH_WORKER_SOURCE, encoding='utf-8')
    logs = tmp_path / 'worker-logs'
    logs.mkdir(exist_ok=True)
    stdout_path, stderr_path = logs / 'stdout.txt', logs / 'stderr.txt'
    with stdout_path.open('wb') as stdout_file, stderr_path.open('wb') as stderr_file:
        process = subprocess.Popen(
            [sys.executable, str(worker), str(source), str(audio_out), str(frame_out)],
            stdin=subprocess.PIPE, stdout=stdout_file, stderr=stderr_file,
            env=env, start_new_session=os.name != 'nt',
        )
        timed_out = False
        try:
            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
        finally:
            _close_stdin(process)
            if process.poll() is None:
                _terminate(process)
        returncode = process.poll()
        if returncode is None:
            raise AssertionError(f'worker process {process.pid} is still running after cleanup')
    return {
        'timed_out': timed_out,
        'returncode': returncode,
        'stdout': _read_bounded(stdout_path),
        'stderr': _read_bounded(stderr_path),
    }


def _media_sample(tmp_path, ffmpeg):
    source = tmp_path / 'source.mp4'
    subprocess.run([
        ffmpeg, '-nostdin', '-v', 'error',
        '-f', 'lavfi', '-i', 'testsrc2=size=64x48:rate=24',
        '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
        '-t', '1', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-ac', '2', '-shortest',
        str(source),
    ], stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=30)
    return source


def _assert_worker_success(outcome):
    assert not outcome['timed_out'], (
        f'background media blocked while the parent control pipe was watched: '
        f"{outcome['stdout']!r} {outcome['stderr']!r}")
    assert outcome['returncode'] == 0, (
        f"media worker failed ({outcome['returncode']}): {outcome['stdout']!r} {outcome['stderr']!r}")
    result = json.loads(outcome['stdout'].strip().splitlines()[-1])
    assert result['audioBytes'] > 0 and result['frameBytes'] > 0
    assert result['size'] == [64, 48]
    return result


def _assert_media_outputs(audio_out, frame_out, ffprobe):
    with Image.open(frame_out) as image:
        assert image.size == (64, 48)
    duration = subprocess.run(
        [ffprobe, '-v', 'error', '-show_entries', 'format=duration',
         '-of', 'default=noprint_wrappers=1:nokey=1', str(audio_out)],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True, timeout=15,
    ).stdout.strip()
    assert 0.8 <= float(duration) <= 1.25


def test_terminate_falls_back_to_process_kill_when_windows_taskkill_fails(monkeypatch):
    real_subprocess = subprocess
    events = []

    class FakeProcess:
        pid = 4321

        def __init__(self):
            self.alive = True
            self.kill_calls = 0

        def poll(self):
            return None if self.alive else -9

        def kill(self):
            events.append('kill')
            self.kill_calls += 1
            self.alive = False

        def wait(self, timeout=None):
            events.append(('wait', timeout))
            if self.alive:
                raise real_subprocess.TimeoutExpired('worker', timeout)
            return -9

    process = FakeProcess()

    def fake_run(command, **kwargs):
        events.append(('taskkill', list(command), kwargs))
        return real_subprocess.CompletedProcess(command, 1, b'', b'')

    module = sys.modules[__name__]
    monkeypatch.setattr(module, 'os', SimpleNamespace(name='nt'))
    monkeypatch.setattr(module, 'subprocess', SimpleNamespace(
        run=fake_run, DEVNULL=real_subprocess.DEVNULL,
        SubprocessError=real_subprocess.SubprocessError, TimeoutExpired=real_subprocess.TimeoutExpired))
    module._terminate(process, timeout=3)
    assert process.kill_calls == 1 and process.poll() is not None
    assert events == [
        ('taskkill', ['taskkill', '/PID', '4321', '/T', '/F'],
         {'stdin': real_subprocess.DEVNULL, 'stdout': real_subprocess.DEVNULL,
          'stderr': real_subprocess.DEVNULL, 'timeout': 3, 'check': False}),
        'kill',
        ('wait', 3),
    ]


@pytest.mark.skipif(not (shutil.which('ffmpeg') and shutil.which('ffprobe')), reason='requires local FFmpeg')
def test_audio_track_and_frame_at_finish_while_parent_control_pipe_is_watched(tmp_path):
    real_ffmpeg, real_ffprobe = shutil.which('ffmpeg'), shutil.which('ffprobe')
    source = _media_sample(tmp_path, real_ffmpeg)
    shims = tmp_path / 'shim-bin'
    shims.mkdir()
    python_cli(shims / 'ffmpeg', SHIM_SOURCE.format(is_ffmpeg=True, real=real_ffmpeg))
    python_cli(shims / 'ffprobe', SHIM_SOURCE.format(is_ffmpeg=False, real=real_ffprobe))
    audio_out, frame_out = tmp_path / 'track.mp3', tmp_path / 'frame.png'
    env = {**os.environ, 'PATH': str(shims) + os.pathsep + os.environ.get('PATH', '')}
    env.pop(processing.HWACCEL_SETTING, None)
    outcome = _run_watched_worker(tmp_path, source, audio_out, frame_out, env=env)
    result = _assert_worker_success(outcome)
    for name in ('ffmpeg', 'ffprobe'):
        assert result[name] and Path(result[name]).resolve().parent == shims.resolve()
    _assert_media_outputs(audio_out, frame_out, real_ffprobe)


@pytest.mark.skipif(os.name != 'nt', reason='native Windows control pipe regression')
def test_windows_real_ffmpeg_finishes_while_parent_control_pipe_is_watched(tmp_path):
    real_ffmpeg, real_ffprobe = shutil.which('ffmpeg'), shutil.which('ffprobe')
    assert real_ffmpeg and real_ffprobe, 'ffmpeg and ffprobe must be installed on PATH'
    assert Path(real_ffmpeg).is_file() and Path(real_ffprobe).is_file()
    source = _media_sample(tmp_path, real_ffmpeg)
    audio_out, frame_out = tmp_path / 'track.mp3', tmp_path / 'frame.png'
    env = dict(os.environ)
    env.pop(processing.HWACCEL_SETTING, None)
    outcome = _run_watched_worker(tmp_path, source, audio_out, frame_out, env=env)
    result = _assert_worker_success(outcome)
    for name, expected in (('ffmpeg', real_ffmpeg), ('ffprobe', real_ffprobe)):
        assert result[name] and Path(result[name]).is_file()
        assert os.path.normcase(str(Path(result[name]).resolve())) == os.path.normcase(str(Path(expected).resolve()))
    _assert_media_outputs(audio_out, frame_out, real_ffprobe)


def test_probe_helpers_isolate_stdin_without_nostdin(monkeypatch, tmp_path):
    calls = []

    def fake_run(command, **kwargs):
        calls.append((list(command), kwargs))
        if 'packet=pts_time,duration_time' in command:
            stdout = b'0.0,0.5\n1.0,0.5\n'
        elif '-count_frames' in command:
            stdout = json.dumps({'streams': [{'avg_frame_rate': '24/1', 'nb_read_frames': '24'}]}).encode()
        else:
            stdout = json.dumps({
                'streams': [{'codec_type': 'video', 'codec_name': 'h264', 'width': 64, 'height': 48,
                             'avg_frame_rate': '24/1', 'duration': '1.0', 'nb_read_packets': '24'}],
                'format': {'duration': '1.0', 'format_name': 'mp4'},
            }).encode()
        return subprocess.CompletedProcess(command, 0, stdout, b'')

    monkeypatch.setattr(probe.subprocess, 'run', fake_run)
    assert probe._packet_duration(tmp_path / 'media') == 1.5
    info = probe.probe_file(tmp_path / 'media', 'video', include_codecs=True, include_container=True, verify_packets=True)
    assert info['width'] == 64 and info['height'] == 48
    assert probe.count_video_frames(tmp_path / 'media', fps=24) == 24
    assert len(calls) == 3
    for command, kwargs in calls:
        assert kwargs['stdin'] is subprocess.DEVNULL
        assert command[0] == 'ffprobe' and '-nostdin' not in command


def test_character_workshop_media_processes_isolate_stdin(monkeypatch, tmp_path):
    runs, checks, popens = [], [], []

    def fake_run(command, **kwargs):
        runs.append((list(command), kwargs))
        if 'showinfo' in ' '.join(command):
            return subprocess.CompletedProcess(command, 0, b'', b'pts_time:0.5\n')
        return subprocess.CompletedProcess(command, 0, b'', b'')

    def fake_check_output(command, **kwargs):
        checks.append((list(command), kwargs))
        if '-show_frames' in command:
            frames = [{'best_effort_timestamp_time': '0.0', 'duration_time': '0.04'},
                      {'best_effort_timestamp_time': '0.04', 'duration_time': '0.04'}]
            return json.dumps({'streams': [{'width': 64, 'height': 48, 'avg_frame_rate': '25/1', 'start_time': '0.0'}],
                               'frames': frames}).encode()
        return b'0\n'

    class FakePopen:
        def __init__(self, args, **kwargs):
            popens.append((list(args), kwargs))
            self.stdout = io.BytesIO(bytes(96 * 54 * 3))
            self._returncode = 0

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def kill(self):
            self._returncode = -9

        def wait(self):
            return 0

        def poll(self):
            return self._returncode

    monkeypatch.setattr(character_workshop.subprocess, 'run', fake_run)
    monkeypatch.setattr(character_workshop.subprocess, 'check_output', fake_check_output)
    monkeypatch.setattr(character_workshop.subprocess, 'Popen', FakePopen)
    monkeypatch.setattr(character_workshop, '_frame_sync_option', lambda: '-fps_mode')

    character_workshop.ffmpeg('-i', 'in.mp4', 'out.mp4')
    assert character_workshop.shot_change_times('clip.mp4') == [0.5]
    info = character_workshop.facts('clip.mp4')
    assert info['width'] == 64 and info['duration'] > 0
    assert character_workshop.reference_audio('clip.mp4', info, 0, 1)
    assert character_workshop.audio_only('clip.mp4', tmp_path / 'audio.aac') is True
    assert len(list(character_workshop._scene_frames('clip.mp4', [0.0]))) == 1

    for command, kwargs in runs:
        assert kwargs['stdin'] is subprocess.DEVNULL
        assert command[0] == 'ffmpeg' and command.count('-nostdin') == 1
    for command, kwargs in checks:
        assert kwargs['stdin'] is subprocess.DEVNULL
        assert command[0] == 'ffprobe' and '-nostdin' not in command
    command, kwargs = popens[0]
    assert kwargs['stdin'] is subprocess.DEVNULL
    assert command[0] == 'ffmpeg' and command.count('-nostdin') == 1


def test_workshop_dialogue_isolates_stdin(monkeypatch):
    calls = []
    fake_vad = types.SimpleNamespace(Vad=lambda mode: types.SimpleNamespace(is_speech=lambda frame, rate: False))
    monkeypatch.setitem(sys.modules, 'webrtcvad', fake_vad)

    def fake_run(command, **kwargs):
        calls.append((list(command), kwargs))
        return subprocess.CompletedProcess(command, 0, b'', b'')

    monkeypatch.setattr(workshop_dialogue.subprocess, 'run', fake_run)
    assert workshop_dialogue.speech_intervals('clip.mp4', 0.4) == []
    command, kwargs = calls[0]
    assert kwargs['stdin'] is subprocess.DEVNULL
    assert command[0] == 'ffmpeg' and command.count('-nostdin') == 1


def test_thumbnail_helpers_isolate_background_paths_and_preserve_stream_stdin(monkeypatch):
    calls = []

    def fake_run(command, *args, **kwargs):
        calls.append((list(command), kwargs))
        return subprocess.CompletedProcess(command, 0, b'', b'')

    monkeypatch.setattr(thumbnails.subprocess, 'run', fake_run)
    assert thumbnails._render(b'video', 'video') is None
    assert calls[-1][1]['stdin'] == subprocess.DEVNULL
    assert '-nostdin' in calls[-1][0]

    calls.clear()
    active = io.BytesIO(b'video')
    assert thumbnails._render_stream(active, 'video', None) is None
    assert calls[-1][1]['stdin'] is active
    assert '-nostdin' in calls[-1][0]

    calls.clear()
    monkeypatch.setattr(thumbnails, 'os', SimpleNamespace(name='nt'))

    def fake_windows_run(command, *args, **kwargs):
        calls.append((list(command), kwargs))
        return subprocess.CompletedProcess(command, 1 if 'fd:' in command else 0, b'', b'fd unavailable')

    monkeypatch.setattr(thumbnails.subprocess, 'run', fake_windows_run)
    fallback_stream = io.BytesIO(b'video')
    assert thumbnails._render_stream(fallback_stream, 'video', None) is None
    assert calls[0][1]['stdin'] is fallback_stream
    assert calls[1][1]['stdin'] == subprocess.DEVNULL
    assert all('-nostdin' in command for command, _ in calls)


def test_creation_asset_preview_preserves_stream_stdin_and_isolates_fallback(monkeypatch, tmp_path):
    calls = []
    class BindingStream(io.BytesIO):
        binding_version = 'v1'

        def check(self):
            pass

    def fake_run(command, *args, **kwargs):
        calls.append((list(command), kwargs))
        Path(command[-1]).write_bytes(b'preview')
        return subprocess.CompletedProcess(command, 0, b'preview', b'')

    asset = SimpleNamespace(kind='video', id=uuid4(), metadata=SimpleNamespace(model_dump=lambda mode='json': {}))
    monkeypatch.setattr(creation_assets.subprocess, 'run', fake_run)
    monkeypatch.setattr(creation_assets, 'gateway', lambda: SimpleNamespace(
        directory=lambda path: Path(path), child=lambda root, name: Path(root) / name))
    service = object.__new__(CreationAssets)

    active_stream = BindingStream(b'video')
    service.open_media = lambda *args, **kwargs: (active_stream, asset)
    active_target = tmp_path / 'active'
    active_target.mkdir()
    result = service.preview(uuid4(), asset.id, active_target)
    assert Path(result['preview']['path']).read_bytes() == b'preview'
    assert calls[-1][1]['stdin'] is active_stream
    assert '-nostdin' in calls[-1][0]

    calls.clear()
    service.open_media = lambda *args, **kwargs: (io.BytesIO(b'video'), asset)
    fallback_target = tmp_path / 'fallback'
    fallback_target.mkdir()
    result = service.preview(uuid4(), asset.id, fallback_target)
    assert Path(result['preview']['path']).read_bytes() == b'preview'
    assert calls[-1][1]['stdin'] == subprocess.DEVNULL
    assert '-nostdin' in calls[-1][0]


def test_creation_video_thumbnail_preserves_stream_stdin_and_isolates_fallback(monkeypatch, tmp_path):
    calls = []
    source = tmp_path / 'video.bin'
    source.write_bytes(b'video')

    def fake_run(command, *args, **kwargs):
        calls.append((list(command), kwargs))
        return subprocess.CompletedProcess(command, 0, b'frame', b'')

    monkeypatch.setattr(creation_assets.subprocess, 'run', fake_run)
    with source.open('rb') as active:
        assert CreationAssets._video_thumbnail(active) == b'frame'
        assert calls[-1][1]['stdin'] is active
        assert '-nostdin' in calls[-1][0]

    calls.clear()

    def fake_fallback_run(command, *args, **kwargs):
        calls.append((list(command), kwargs))
        if 'fd:' in command:
            raise subprocess.CalledProcessError(1, command, output=b'', stderr=b'decode unavailable')
        return subprocess.CompletedProcess(command, 0, b'frame', b'')

    monkeypatch.setattr(creation_assets.subprocess, 'run', fake_fallback_run)
    monkeypatch.setattr(creation_assets, 'os', SimpleNamespace(name='nt', fstat=os.fstat))
    with source.open('rb') as fallback:
        assert CreationAssets._video_thumbnail(fallback) == b'frame'
        assert calls[0][1]['stdin'] is fallback
        assert calls[1][1]['stdin'] == subprocess.DEVNULL
    assert all('-nostdin' in command for command, _ in calls)


def test_video_compatibility_and_motion_probes_isolate_stdin(monkeypatch, tmp_path):
    compat_calls = []

    def fake_compat_run(command, **kwargs):
        compat_calls.append((list(command), kwargs))
        return subprocess.CompletedProcess(command, 0, json.dumps({'streams': [
            {'codec_type': 'video', 'codec_name': 'h264'},
            {'codec_type': 'audio', 'codec_name': 'aac'},
        ]}).encode(), b'')

    monkeypatch.setattr(creation_video_compatibility.subprocess, 'run', fake_compat_run)
    assert CreationVideoCompatibility._probe_streams(tmp_path / 'video.mkv') == ('h264', ['aac'])
    command, kwargs = compat_calls[0]
    assert kwargs['stdin'] is subprocess.DEVNULL
    assert command[0] == 'ffprobe' and '-nostdin' not in command

    motion_calls = []
    fake_ffprobe = tmp_path / 'ffprobe'
    fake_ffprobe.write_bytes(b'')

    def fake_motion_run(command, **kwargs):
        motion_calls.append((list(command), kwargs))
        stdout = 'audio\n' if 'stream=codec_type' in command else '1.5\n'
        return subprocess.CompletedProcess(command, 0, stdout, '')

    monkeypatch.setattr(motion.subprocess, 'run', fake_motion_run)
    monkeypatch.setattr(motion.shutil, 'which', lambda name: str(fake_ffprobe) if name == 'ffprobe' else None)
    assert motion._file_has_audio_stream(str(tmp_path / 'ffmpeg'), tmp_path / 'clip.mp4') is True
    assert motion._probe_audio_duration(str(tmp_path / 'ffmpeg'), tmp_path / 'clip.mp4') == 1.5
    for command, kwargs in motion_calls:
        assert kwargs['stdin'] is subprocess.DEVNULL
        assert command[0] == str(fake_ffprobe) and '-nostdin' not in command


def test_download_worker_confined_popen_isolates_stdin(monkeypatch):
    yt_dlp = pytest.importorskip('yt_dlp')
    external = pytest.importorskip('yt_dlp.downloader.external')
    calls = []

    def fake_popen(self, args, *rest, **kwargs):
        calls.append((args, rest, kwargs))

    monkeypatch.setattr(subprocess.Popen, '__init__', fake_popen)
    monkeypatch.setattr(external.ExternalFD, 'real_download', external.ExternalFD.real_download)
    download_worker.confine(yt_dlp)
    yt_dlp.utils.Popen(['ffmpeg', '-i', 'in.mp4', 'out.mp4'], stdout=subprocess.DEVNULL)
    yt_dlp.utils.Popen(['ffprobe', '-version'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    yt_dlp.utils.Popen(['ffmpeg', '-i', 'in.mp4', 'out.mp4'], stdin=subprocess.PIPE)
    yt_dlp.utils.Popen(['ffmpeg'], -1, None, None)
    assert calls[0][0][:2] == ['ffmpeg', '-nostdin']
    assert calls[0][2]['stdin'] is subprocess.DEVNULL
    assert calls[1][0] == ['ffprobe', '-version']
    assert calls[1][2]['stdin'] is subprocess.DEVNULL
    assert calls[2][0][:2] == ['ffmpeg', '-nostdin']
    assert calls[2][2]['stdin'] is subprocess.PIPE
    assert calls[3][1][2] is subprocess.DEVNULL
