"""Invoke Demucs 4 CLI from PATH, with ffprobe for output validation."""
import os
from pathlib import Path
import signal
import subprocess
import time
from tempfile import TemporaryDirectory, TemporaryFile
from threading import Event
from typing import Literal

from opendirector.domain.projects import ProjectError
from opendirector.infrastructure.rename import rename_path
from opendirector.media.probe import media_output, probe_file


_FOUR = ('vocals', 'drums', 'bass', 'other')
_STEMS = {2: ('vocals', 'no_vocals'), 4: _FOUR, 6: (*_FOUR, 'guitar', 'piano')}
_FORMATS = {'wav': ('--int24', ('pcm_s24le', 'pcm_s16le')), 'flac': ('--flac', ('flac',)),
            'mp3': ('--mp3', ('mp3',))}


def _active_workers(group):
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        try:
            fields = (entry / 'stat').read_bytes().rsplit(b') ', 1)[1].split()
        except (FileNotFoundError, ProcessLookupError):
            continue
        if int(fields[2]) == group and fields[0] != b'Z':
            return True
    return False


def _run(args, cancel):
    with TemporaryFile() as log:
        process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            while not os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
                if cancel.wait(0.1):
                    raise InterruptedError('demucs_cancelled')
        finally:
            deadline = time.monotonic() + 5
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired as error:
                raise RuntimeError('demucs_shutdown_timeout') from error
            while _active_workers(process.pid):
                if time.monotonic() >= deadline:
                    raise RuntimeError('demucs_shutdown_timeout')
                time.sleep(0.02)
        if cancel.is_set():
            raise InterruptedError('demucs_cancelled')
        if process.returncode:
            log.seek(max(0, log.tell() - 2048))
            raise RuntimeError('demucs_failed', log.read().decode(errors='replace'))


def _decoded_frames(path, *, cancel=None):
    try:
        report = media_output([
            'ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-protocol_whitelist', 'file,pipe',
            '-i', str(path.absolute()), '-map', '0:a:0', '-af', 'aresample=44100,asetnsamples=n=44100:p=0',
            '-ac', '1', '-c:a', 'pcm_s16le', '-f', 'framecrc', '-',
        ], cancel=cancel)
        frames = sum(int(line.split(b',')[3]) for line in report.splitlines() if line.startswith(b'0,'))
        if frames <= 0:
            raise ValueError('invalid_demucs_duration')
        return frames
    except subprocess.SubprocessError as error:
        raise ValueError('invalid_demucs_duration') from error


def _validate(path, cancel, operation, *args, **kwargs):
    if cancel.is_set():
        raise InterruptedError('demucs_cancelled')
    try:
        return operation(path, *args, cancel=cancel, **kwargs)
    finally:
        if cancel.is_set():
            raise InterruptedError('demucs_cancelled')


def separate(source: Path, output: Path, *, stems: Literal[2, 4, 6] = 4,
             device: Literal['auto', 'cpu', 'cuda'] = 'auto', shifts: int = 1,
             format: Literal['wav', 'flac', 'mp3'] = 'wav',
             cancel: Event | None = None) -> dict[str, Path]:
    """Publish one new directory only after all requested tracks pass inspection."""
    if (stems not in _STEMS or device not in ('auto', 'cpu', 'cuda')
            or type(shifts) is not int or not 1 <= shifts <= 10 or format not in _FORMATS):
        raise ValueError('invalid_demucs_options')
    if not source.is_file():
        raise FileNotFoundError(source)
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    cancel = cancel or Event()
    if cancel.is_set():
        raise InterruptedError('demucs_cancelled')

    model = 'htdemucs_6s' if stems == 6 else 'htdemucs'
    flag, codecs = _FORMATS[format]
    args = ['demucs', '-n', model, '--shifts', str(shifts), flag, '--filename', '{stem}.{ext}']
    if device != 'auto':
        args.extend(['-d', device])
    if stems == 2:
        args.extend(['--two-stems', 'vocals'])

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix='.demucs-') as tmp:
        _run([*args, '-o', tmp, str(source.absolute())], cancel)
        folder = Path(tmp) / model
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError('invalid_demucs_directory')
        paths = {name: output / f'{name}.{format}' for name in _STEMS[stems]}
        if {file.name for file in folder.iterdir()} != {path.name for path in paths.values()}:
            raise ValueError('unexpected_demucs_tracks')
        properties = set()
        source_frames = None
        tolerance = 2 * 1152 if format == 'mp3' else 1
        for path in paths.values():
            if cancel.is_set():
                raise InterruptedError('demucs_cancelled')
            track = folder / path.name
            if track.is_symlink() or not track.is_file():
                raise ValueError('invalid_demucs_track')
            info = _validate(track, cancel, probe_file, 'audio', include_codecs=True, include_container=True, verify_packets=True)
            if (info['container'] != format or info['codec'] not in codecs
                    or (info['sampleRate'], info['channels']) != (44100, 2)):
                raise ValueError('invalid_demucs_track')
            if source_frames is None:
                source_frames = _validate(source, cancel, _decoded_frames)
            frames = _validate(track, cancel, _decoded_frames)
            if abs(frames - source_frames) > tolerance:
                raise ValueError('misaligned_demucs_tracks')
            properties.add((info['durationSeconds'], info['codec'], frames))
        if len(properties) != 1:
            raise ValueError('misaligned_demucs_tracks')
        if cancel.is_set():
            raise InterruptedError('demucs_cancelled')
        try:
            rename_path(folder, output, allow_fallback=False)
        except ProjectError as error:
            if error.status == 409:
                raise FileExistsError(output) from error
            raise OSError('demucs_publication_failed') from error
        return paths
