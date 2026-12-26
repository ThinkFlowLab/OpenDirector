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
    monkeypatch.setattr(demucs, 'probe_file', lambda *a, **kw: dict(
        codec='pcm_s24le' if fmt == 'wav' else fmt, channels=2, sampleRate=44100, durationSeconds=2))
    paths = demucs.separate(source, output, stems=count, format=fmt, device=device, shifts=3)
    assert set(paths) == set(names.split())
    assert set(paths.values()) == set(output.iterdir())
    with pytest.raises(FileExistsError):
        demucs.separate(source, output)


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
    source.touch()
    monkeypatch.setattr(demucs, '_run', run)
    with pytest.raises((ValueError, RuntimeError)):
        demucs.separate(source, tmp_path / 'out', stems=2)
    assert list(tmp_path.iterdir()) == [source]


def test_cancel_reaps_process(tmp_path):
    cancel = Event()
    pid = tmp_path / 'pid'

    def stop():
        deadline = time.monotonic() + 5
        while not pid.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        cancel.set()

    thread = Thread(target=stop)
    thread.start()
    with pytest.raises(InterruptedError):
        demucs._run([sys.executable, '-c',
                     f'import os,time; open({str(pid)!r},"w").write(str(os.getpid())); time.sleep(20)'], cancel)
    thread.join()
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid.read_text()), 0)
