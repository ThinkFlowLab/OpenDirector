"""Transient progress for a file-producing FFmpeg operation."""
import os
import subprocess
import tempfile
from time import monotonic, time_ns
from typing import Required, TypedDict


class MediaProgress(TypedDict, total=False):
    reportedAt: Required[int]
    advancedAt: int
    processedMs: int
    totalMs: int
    frame: int


class FFmpegProgress:
    def __init__(self, total_ms: int | None):
        self.total_ms = total_ms
        self.latest: MediaProgress | None = None
        self._fields = {}

    def consume(self, stream):
        values = self._fields
        for line in stream:
            if not line.endswith(b'\n'):
                stream.seek(-len(line), 1)
                break
            key, _, value = line.strip().partition(b'=')
            if key in (b'out_time_us', b'frame') and value.isdigit() and len(value) <= 16:
                values[key] = int(value)
            if key != b'progress' or value not in (b'continue', b'end'):
                continue
            now = time_ns() // 1_000_000
            sample: MediaProgress = {'reportedAt': now}
            previous = self.latest or {}
            if 'advancedAt' in previous:
                sample['advancedAt'] = previous['advancedAt']
            if self.total_ms and self.total_ms > 0:
                sample['totalMs'] = self.total_ms
            if b'out_time_us' in values or 'processedMs' in previous:
                sample['processedMs'] = max(values.get(b'out_time_us', 0) // 1000, previous.get('processedMs', 0))
            if b'frame' in values or 'frame' in previous:
                sample['frame'] = max(values.get(b'frame', 0), previous.get('frame', 0))
            if (sample.get('processedMs', 0) > previous.get('processedMs', 0)
                    or sample.get('frame', 0) > previous.get('frame', 0)):
                sample['advancedAt'] = now
            self.latest = sample
            values.clear()

    def run(self, arguments, timeout):
        def open_reader(path, flags):
            return os.open(path, flags | getattr(os, 'O_TEMPORARY', 0))

        command = [arguments[0], '-progress', 'pipe:1', '-nostats', *arguments[1:]]
        with tempfile.NamedTemporaryFile() as output, tempfile.TemporaryFile() as errors:
            with open(output.name, 'rb', opener=open_reader) as reports, subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=output, stderr=errors,
            ) as process:
                deadline = monotonic() + timeout
                try:
                    while process.returncode is None:
                        try:
                            process.wait(timeout=min(0.2, deadline - monotonic()))
                        except subprocess.TimeoutExpired:
                            if monotonic() >= deadline:
                                raise subprocess.TimeoutExpired(command, timeout) from None
                        self.consume(reports)
                finally:
                    if process.returncode is None:
                        process.kill()
                errors.seek(0)
                return subprocess.CompletedProcess(command, process.returncode, stderr=errors.read())
