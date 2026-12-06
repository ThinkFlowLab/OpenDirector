"""Process lifecycle for the managed ComfyUI server (loopback only)."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from opendirector.local_h3.errors import LocalH3Error
from opendirector.local_h3.installer import Installer, Layout


def _port_available(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(('127.0.0.1', port))
            return True
        except OSError:
            return False


def _total_ram_bytes() -> int:
    if os.name != 'nt':
        return 0
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [('length', ctypes.c_ulong), ('memory_load', ctypes.c_ulong),
                    ('total_phys', ctypes.c_ulonglong), ('avail_phys', ctypes.c_ulonglong),
                    ('total_page_file', ctypes.c_ulonglong), ('avail_page_file', ctypes.c_ulonglong),
                    ('total_virtual', ctypes.c_ulonglong), ('avail_virtual', ctypes.c_ulonglong),
                    ('avail_extended_virtual', ctypes.c_ulonglong)]

    status = MemoryStatus()
    status.length = ctypes.sizeof(MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return 0
    return int(status.total_phys)


def low_memory_args() -> list[str]:
    """Pinned memory and async offload need more RAM than a 32 GB laptop has."""
    if _total_ram_bytes() and _total_ram_bytes() < 48 * 1024 ** 3:
        return ['--cache-none', '--disable-async-offload', '--disable-pinned-memory']
    return []


def _total_vram_mb() -> int:
    try:
        output = subprocess.run(['nvidia-smi', '--query-gpu=memory.total', '--format=csv,noheader,nounits'],
                                capture_output=True, text=True, timeout=10)
        return max(int(line.strip()) for line in output.stdout.splitlines() if line.strip().isdigit())
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def low_vram_args() -> list[str]:
    """Dynamic VRAM streaming crashed on an 8 GB RTX 5060; use estimate loading there."""
    vram = _total_vram_mb()
    return ['--disable-dynamic-vram'] if vram and vram < 10 * 1024 else []


@dataclass
class Running:
    pid: int
    port: int
    started_at: int


class Supervisor:
    def __init__(self, installer: Installer, *, vram_headroom_gb: float = 0.8, fast_disk: bool = True,
                 port: int | None = None):
        self.installer = installer
        self.layout: Layout = installer.layout
        self.vram_headroom_gb = vram_headroom_gb
        self.fast_disk = fast_disk
        self.port = port or int(os.environ.get('OPENDIRECTOR_LOCAL_H3_PORT') or 18188)
        self._process: subprocess.Popen | None = None

    @property
    def log_path(self) -> Path:
        return self.layout.logs / 'comfyui.log'

    def running(self) -> Running | None:
        try:
            value = json.loads(self.layout.runtime_state.read_text(encoding='utf-8-sig'))
            return Running(int(value['pid']), int(value['port']), int(value.get('startedAt') or 0))
        except (OSError, ValueError, KeyError):
            return None

    def healthy(self, port: int, timeout: float = 2.0) -> bool:
        try:
            response = httpx.get(f'http://127.0.0.1:{port}/system_stats', timeout=timeout)
            return response.status_code == 200 and 'system' in response.json()
        except (httpx.HTTPError, ValueError):
            return False

    def start(self, *, timeout: float = 240.0) -> Running:
        if not self.installer.status().installed:
            raise LocalH3Error('local_h3_not_installed')
        current = self.running()
        if current and self.healthy(current.port):
            return current
        self.layout.ensure()
        port = self.port
        if not _port_available(port):
            raise LocalH3Error('local_h3_start', detail=f'port {port} is already in use')
        args = [
            str(self.layout.python), '-s', str(self.layout.source / 'main.py'),
            '--listen', '127.0.0.1', '--port', str(port), '--disable-auto-launch',
            '--models-directory', str(self.layout.models),
            '--output-directory', str(self.layout.outputs),
            '--input-directory', str(self.layout.inputs),
            '--temp-directory', str(self.layout.temp),
            '--user-directory', str(self.layout.user),
            '--vram-headroom', str(self.vram_headroom_gb),
        ]
        if self.fast_disk:
            args.append('--fast-disk')
        args.extend(low_memory_args())
        args.extend(low_vram_args())
        args.extend(os.environ.get('OPENDIRECTOR_LOCAL_H3_ARGS', '').split())
        environment = {key: value for key, value in os.environ.items()
                       if key not in {'PYTHONHOME', 'PYTHONPATH', 'VIRTUAL_ENV'}}
        environment.update({'PYTHONUNBUFFERED': '1', 'PYTHONIOENCODING': 'utf-8'})
        log = self.log_path.open('ab')
        self._process = subprocess.Popen(args, cwd=str(self.layout.source), env=environment,
                                         stdout=log, stderr=subprocess.STDOUT,
                                         creationflags=getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0))
        self._watch_exit(self._process)
        started = int(time.time())
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                raise LocalH3Error('local_h3_start', detail=self.log_tail())
            if self.healthy(port):
                self.layout.runtime_state.write_text(json.dumps(
                    {'pid': self._process.pid, 'port': port, 'startedAt': started}), encoding='utf-8')
                return Running(self._process.pid, port, started)
            time.sleep(1.0)
        self.stop()
        raise LocalH3Error('local_h3_timeout', seconds=int(timeout))

    def stop(self, *, timeout: float = 30.0) -> bool:
        current = self.running()
        if current is None:
            return False
        subprocess.run(['taskkill', '/PID', str(current.pid), '/T', '/F'],
                       capture_output=True, text=True)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not self.healthy(current.port, timeout=0.5):
                break
            time.sleep(0.5)
        self.layout.runtime_state.unlink(missing_ok=True)
        self._process = None
        return True

    def _watch_exit(self, process: subprocess.Popen) -> None:
        def watch() -> None:
            code = process.wait()
            try:
                with (self.layout.logs / 'comfyui-exit.log').open('a', encoding='utf-8') as handle:
                    handle.write(f'{time.strftime("%Y-%m-%dT%H:%M:%S")} pid={process.pid} exit={code}\n')
            except OSError:
                pass
        threading.Thread(target=watch, name='h3-exit-watch', daemon=True).start()

    def log_tail(self, lines: int = 12) -> str:
        try:
            content = self.log_path.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            return ''
        return ' | '.join(content[-lines:])
