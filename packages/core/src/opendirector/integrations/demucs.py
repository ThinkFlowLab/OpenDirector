"""Invoke Demucs 4 CLI from PATH, with ffprobe for output validation."""
import os
from pathlib import Path
import signal
import subprocess
from tempfile import TemporaryDirectory, TemporaryFile
from threading import Event
from typing import Literal

from opendirector.media.probe import probe_file


_FOUR = ('vocals', 'drums', 'bass', 'other')
_STEMS = {2: ('vocals', 'no_vocals'), 4: _FOUR, 6: (*_FOUR, 'guitar', 'piano')}
_FORMATS = {'wav': ('--int24', ('pcm_s24le', 'pcm_s16le')), 'flac': ('--flac', ('flac',)),
            'mp3': ('--mp3', ('mp3',))}


def _run(args, cancel):
    with TemporaryFile() as log:
        with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log,
                              stderr=subprocess.STDOUT, start_new_session=True) as process:
            try:
                while process.poll() is None:
                    if cancel.wait(0.1):
                        raise InterruptedError('demucs_cancelled')
            finally:
                if process.poll() is None:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
        if process.returncode:
            log.seek(max(0, log.tell() - 2048))
            raise RuntimeError('demucs_failed', log.read().decode(errors='replace'))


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
        paths = {name: output / f'{name}.{format}' for name in _STEMS[stems]}
        if {file.name for file in folder.iterdir()} != {path.name for path in paths.values()}:
            raise ValueError('unexpected_demucs_tracks')
        properties = set()
        for path in paths.values():
            if cancel.is_set():
                raise InterruptedError('demucs_cancelled')
            track = folder / path.name
            if track.is_symlink() or not track.is_file():
                raise ValueError('invalid_demucs_track')
            info = probe_file(track, 'audio', include_codecs=True, include_container=True, verify_packets=True)
            if info['codec'] not in codecs or (info['sampleRate'], info['channels']) != (44100, 2):
                raise ValueError('invalid_demucs_track')
            properties.add((info['durationSeconds'], info['codec']))
        if len(properties) != 1:
            raise ValueError('misaligned_demucs_tracks')
        if cancel.is_set():
            raise InterruptedError('demucs_cancelled')
        if output.exists() or output.is_symlink():
            raise FileExistsError(output)
        folder.rename(output)
        return paths
