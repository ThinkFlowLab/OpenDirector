import os
from pathlib import Path
import sys
from threading import Event, Thread
import time
import wave

import pytest

from opendirector.integrations import demucs


pytestmark = [pytest.mark.cpu, pytest.mark.skipif(sys.platform != 'linux', reason='Linux CLI')]


@pytest.mark.parametrize('count,fmt,device,names', [
    (2, 'mp3', 'cpu', 'vocals no_vocals'),
    (4, 'wav', 'auto', 'vocals drums bass other'),
    (6, 'flac', 'cuda', 'vocals drums bass other guitar piano'),
])
def test_cli_arguments_and_publication(tmp_path, monkeypatch, count, fmt, device, names):
    source = tmp_path / '音乐 clip.wav'
    source.touch()
    output = tmp_path / 'tracks'

    def run(args, cancel):
        model = 'htdemucs_6s' if count == 6 else 'htdemucs'
        assert args[:5] == ['demucs', '-n', model, '--shifts', '3']
        assert args[5] == ('--int24' if fmt == 'wav' else '--' + fmt)
        assert args[6:8] == ['--filename', '{stem}.{ext}']
        options = [] if device == 'auto' else ['-d', device]
        assert args[8:-3] == options + (['--two-stems', 'vocals'] if count == 2 else [])
        assert args[-3] == '-o' and args[-1] == str(source)
        stage = Path(args[-2]) / model
        stage.mkdir()
        for name in names.split():
            (stage / f'{name}.{fmt}').touch()
        assert not output.exists()

    monkeypatch.setattr(demucs, '_run', run)
    monkeypatch.setattr(demucs, '_decoded_frames', lambda path, **kwargs: 88200)
    monkeypatch.setattr(demucs, 'probe_file', lambda *a, **kw: dict(
        container=fmt, codec='pcm_s24le' if fmt == 'wav' else fmt, channels=2, sampleRate=44100, durationSeconds=2))
    paths = demucs.separate(source, output, stems=count, format=fmt, device=device, shifts=3)
    assert set(paths) == set(names.split())
    assert set(paths.values()) == set(output.iterdir())
    with pytest.raises(FileExistsError):
        demucs.separate(source, output)


@pytest.mark.parametrize('collision', [True, False], ids=['late-directory', 'unsupported-noreplace'])
def test_publication_requires_atomic_no_replace(tmp_path, monkeypatch, collision):
    import ctypes
    import errno

    source = tmp_path / 'input.wav'
    source.touch()
    output = tmp_path / 'tracks'
    original = None

    def run(args, cancel):
        nonlocal original
        folder = Path(args[-2]) / 'htdemucs'
        folder.mkdir()
        for name in ('vocals', 'no_vocals'):
            (folder / f'{name}.wav').touch()
        if collision:
            output.mkdir()
            original = output.stat()
            exists = Path.exists
            monkeypatch.setattr(Path, 'exists', lambda path: path != output and exists(path))
        else:
            def unsupported(*args):
                ctypes.set_errno(errno.EINVAL)
                return -1

            from types import SimpleNamespace
            monkeypatch.setattr(ctypes, 'CDLL', lambda *a, **kw: SimpleNamespace(renameat2=unsupported))

    monkeypatch.setattr(demucs, '_run', run)
    monkeypatch.setattr(demucs, '_decoded_frames', lambda path, **kwargs: 88200)
    monkeypatch.setattr(demucs, 'probe_file', lambda *a, **kw: dict(
        container='wav', codec='pcm_s24le', sampleRate=44100, channels=2, durationSeconds=2))
    with pytest.raises(FileExistsError if collision else OSError):
        demucs.separate(source, output, stems=2)
    if collision:
        assert os.path.samestat(original, output.stat())
        assert not list(output.iterdir())
    else:
        assert not os.path.lexists(output)
    assert not list(tmp_path.glob('.demucs-*'))


@pytest.mark.parametrize('options', [dict(shifts=0), dict(shifts=11), dict(stems=3),
                                     dict(device='gpu'), dict(format='ogg')])
def test_invalid_options_rejected_before_launch(tmp_path, options):
    with pytest.raises(ValueError):
        demucs.separate(tmp_path, tmp_path, **options)


@pytest.mark.parametrize('failure', ['missing', 'length', 'exit'])
def test_failure_never_publishes(tmp_path, monkeypatch, failure):
    launch = demucs._run

    def run(args, cancel):
        if failure == 'exit':
            return launch([sys.executable, '-c', 'raise SystemExit(1)'], cancel)
        stage = Path(args[-2]) / 'htdemucs'
        stage.mkdir()
        for name in ('vocals', 'no_vocals'):
            with wave.open(str(stage / f'{name}.wav'), 'wb') as audio:
                audio.setparams((2, 3, 44100, 0, 'NONE', ''))
                audio.writeframes(bytes(600 if name == 'vocals' else 1200))
            if failure == 'missing':
                break

    source = tmp_path / 'input.wav'
    with wave.open(str(source), 'wb') as audio:
        audio.setparams((2, 3, 44100, 0, 'NONE', ''))
        audio.writeframes(bytes(600))
    monkeypatch.setattr(demucs, '_run', run)
    with pytest.raises((ValueError, RuntimeError)):
        demucs.separate(source, tmp_path / 'out', stems=2)
    assert list(tmp_path.iterdir()) == [source]


@pytest.mark.parametrize('bad', ['codec', 'sampleRate', 'channels', 'symlink', 'directory'])
def test_invalid_track_never_publishes(tmp_path, monkeypatch, bad):
    source = tmp_path / 'input.wav'
    source.touch()

    def run(args, cancel):
        stage = Path(args[-2]) / 'htdemucs'
        stage.mkdir()
        (stage / 'vocals.wav').touch()
        other = stage / 'no_vocals.wav'
        if bad == 'symlink':
            other.symlink_to(source)
        elif bad == 'directory':
            other.mkdir()
        else:
            other.touch()

    def probe(path, *args, **kwargs):
        info = dict(container='wav', codec='pcm_s24le', sampleRate=44100, channels=2, durationSeconds=2)
        if bad in info:
            info[bad] = {'codec': 'mp3', 'sampleRate': 48000, 'channels': 1}[bad]
        return info

    monkeypatch.setattr(demucs, '_run', run)
    monkeypatch.setattr(demucs, '_decoded_frames', lambda path, **kwargs: 88200)
    monkeypatch.setattr(demucs, 'probe_file', probe)
    with pytest.raises(ValueError, match='invalid_demucs_track'):
        demucs.separate(source, tmp_path / 'out', stems=2)
    assert list(tmp_path.iterdir()) == [source]


def test_cancel_reaps_process_group(tmp_path, monkeypatch):
    source = tmp_path / 'input.wav'
    source.touch()
    cli = tmp_path / 'demucs'
    cli.write_text(f"""#!{sys.executable}
import os, subprocess, sys, time
from pathlib import Path
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)'])
Path('pids.tmp').write_text(f'{{os.getpid()}} {{child.pid}}')
Path('pids.tmp').rename('pids')
time.sleep(10)
""")
    cli.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('PATH', str(tmp_path))
    cancel = Event()
    pids = tmp_path / 'pids'

    def stop():
        deadline = time.monotonic() + 5
        while not pids.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        cancel.set()

    thread = Thread(target=stop)
    thread.start()
    try:
        with pytest.raises(InterruptedError, match='demucs_cancelled'):
            demucs.separate(source, tmp_path / 'out', cancel=cancel)
    finally:
        thread.join()
    parent, child = pids.read_text().split()
    with pytest.raises(ProcessLookupError):
        os.kill(int(parent), 0)
    status = Path('/proc') / child / 'stat'
    deadline = time.monotonic() + 2
    while True:
        try:
            if status.read_text().rsplit(')', 1)[1].split()[0] == 'Z':
                break
        except FileNotFoundError:
            break
        assert time.monotonic() < deadline, 'Demucs descendant survived cancellation'
        time.sleep(0.01)
    assert not (tmp_path / 'out').exists()
    assert not list(tmp_path.glob('.demucs-*'))


@pytest.mark.parametrize('status', [0, 1])
def test_leader_exit_stops_worker(tmp_path, monkeypatch, status):
    monkeypatch.chdir(tmp_path)
    worker = """from pathlib import Path
import time
with Path('heartbeat').open('ab', buffering=0) as out:
    for _ in range(150):
        out.write(b'.')
        time.sleep(0.02)
"""
    leader = f"""import subprocess, sys, time
from pathlib import Path
subprocess.Popen([sys.executable, '-c', {worker!r}])
while not Path('heartbeat').exists():
    time.sleep(0.01)
sys.exit({status})
"""
    args = [sys.executable, '-c', leader]
    if status:
        with pytest.raises(RuntimeError, match='demucs_failed'):
            demucs._run(args, Event())
    else:
        demucs._run(args, Event())
    size = Path('heartbeat').stat().st_size
    time.sleep(0.15)
    assert Path('heartbeat').stat().st_size == size


@pytest.mark.parametrize('case', ['model-link', 'short', 'container', 'cancel'])
def test_output_validation(tmp_path, monkeypatch, case):
    import subprocess

    def tone(path, seconds, container='wav'):
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=stereo',
                        '-t', str(seconds), '-c:a', 'pcm_s24le', '-f', container, str(path)], check=True)

    source = tmp_path / 'input.wav'
    tone(source, 2)
    external = tmp_path / 'external'
    external.mkdir()
    cancel = Event()
    for name in ['vocals', 'no_vocals']:
        tone(external / f'{name}.wav', 1 if case == 'short' else 2,
             'matroska' if case == 'container' else 'wav')

    def run(args, cancel):
        folder = Path(args[-2]) / 'htdemucs'
        if case == 'model-link':
            folder.symlink_to(external, target_is_directory=True)
        else:
            external.rename(folder)

    probe = demucs.probe_file
    calls = []

    def inspect(path, *args, **kwargs):
        calls.append(path)
        if case == 'cancel':
            cancel.set()
            time.sleep(0.05)
            raise ValueError('probe error')
        return probe(path, *args, **kwargs)

    monkeypatch.setattr(demucs, '_run', run)
    monkeypatch.setattr(demucs, 'probe_file', inspect)
    start = time.monotonic()
    with pytest.raises(InterruptedError if case == 'cancel' else ValueError):
        demucs.separate(source, tmp_path / 'out', stems=2, cancel=cancel)
    if case == 'cancel':
        assert len(calls) == 1 and time.monotonic() - start < 3
    if case == 'model-link':
        assert not calls and len(list(external.iterdir())) == 2
    assert not os.path.lexists(tmp_path / 'out')
    assert not list(tmp_path.glob('.demucs-*'))


@pytest.mark.parametrize('stage', ['probe', 'packets', 'decode'])
def test_cancel_blocked_validation(tmp_path, monkeypatch, stage):
    source = tmp_path / 'input.wav'
    source.touch()
    marker = tmp_path / 'running'
    cancel = Event()

    def run(args, cancel):
        folder = Path(args[-2]) / 'htdemucs'
        folder.mkdir()
        for name in ('vocals', 'no_vocals'):
            (folder / f'{name}.wav').touch()

    monkeypatch.setattr(demucs, '_run', run)
    monkeypatch.setenv('PATH', str(tmp_path) + os.pathsep + os.environ['PATH'])
    for name in ('ffprobe', 'ffmpeg'):
        tool = tmp_path / name
        tool.write_text(f"""#!{sys.executable}
import json, os, sys, time
from pathlib import Path
if {name!r} == 'ffprobe' and {stage!r} != 'probe' and '-show_format' in sys.argv:
    stream = dict(codec_type='audio', codec_name='pcm_s24le', sample_rate='44100', channels=2, nb_read_packets=1)
    print(json.dumps(dict(streams=[stream], format=dict(format_name='wav', duration=int({stage!r} == 'decode')))))
else:
    Path({str(marker)!r}).write_text(str(os.getpid()))
    time.sleep(6)
""")
        tool.chmod(0o755)

    def stop():
        deadline = time.monotonic() + 5
        while not (marker.exists() and marker.stat().st_size) and time.monotonic() < deadline:
            time.sleep(0.01)
        cancel.set()

    worker = Thread(target=stop)
    worker.start()
    start = time.monotonic()
    try:
        with pytest.raises(InterruptedError, match='demucs_cancelled'):
            demucs.separate(source, tmp_path / 'out', stems=2, cancel=cancel)
    finally:
        worker.join()
    assert time.monotonic() - start < 3
    with pytest.raises(ProcessLookupError):
        os.kill(int(marker.read_text()), 0)
    assert not (tmp_path / 'out').exists()
    assert not list(tmp_path.glob('.demucs-*'))


def test_unconfirmed_shutdown_fails(monkeypatch):
    monkeypatch.setattr(demucs, '_active_workers', lambda group: True)
    with pytest.raises(RuntimeError, match='demucs_shutdown_timeout'):
        demucs._run([sys.executable, '-c', 'pass'], Event())

def test_decoded_frames_includes_partial_final_block(tmp_path):
    source = tmp_path / 'resampled.wav'
    with wave.open(str(source), 'wb') as audio:
        audio.setparams((1, 2, 48000, 0, 'NONE', ''))
        audio.writeframes(bytes(72000 * 2))
    assert demucs._decoded_frames(source) == 66150
