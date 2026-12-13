"""Job-owned Windows child trees with bounded, cancellable stdin backpressure."""
import ctypes as C
from ctypes import wintypes as W
from pathlib import Path
from queue import Queue, Empty, Full
import subprocess
import sys
from threading import Thread
from time import monotonic, sleep

from opendirector_contracts import ContractError
from opendirector_connection import process_child
from opendirector_connection.windows_files import api, k, Close, checked
from .processes import LinuxProcessRunner


class BasicLimit(C.Structure):
    _fields_ = [('processTime', C.c_int64), ('jobTime', C.c_int64), ('flags', W.DWORD),
                ('minWorkingSet', C.c_size_t), ('maxWorkingSet', C.c_size_t),
                ('activeProcesses', W.DWORD), ('affinity', C.c_size_t),
                ('priority', W.DWORD), ('scheduling', W.DWORD)]


class IO(C.Structure):
    _fields_ = [(name, C.c_uint64) for name in ('readOps', 'writeOps', 'otherOps', 'readBytes', 'writeBytes', 'otherBytes')]


class ExtendedLimit(C.Structure):
    _fields_ = [('basic', BasicLimit), ('io', IO), ('processMemory', C.c_size_t),
                ('jobMemory', C.c_size_t), ('peakProcess', C.c_size_t), ('peakJob', C.c_size_t)]


CreateJob = api(k, 'CreateJobObjectW', W.HANDLE, W.LPVOID, W.LPCWSTR)
SetJob = api(k, 'SetInformationJobObject', W.BOOL, W.HANDLE, C.c_int, W.LPVOID, W.DWORD)
AssignJob = api(k, 'AssignProcessToJobObject', W.BOOL, W.HANDLE, W.HANDLE)
TerminateJob = api(k, 'TerminateJobObject', W.BOOL, W.HANDLE, W.UINT)


class WindowsProcessRunner(LinuxProcessRunner):
    def __init__(self):
        super().__init__()
        self._jobs = {}

    def _spawn(self, arguments, **options):
        job = checked(CreateJob(None, None))
        process = None
        try:
            limits = ExtendedLimit()
            limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            checked(SetJob(job, 9, C.byref(limits), C.sizeof(limits)))
            streaming = options.get('stdin') == subprocess.PIPE
            options['stdin'] = subprocess.PIPE
            # A Windows venv python.exe can be a redirector which creates the
            # real interpreter before AssignProcessToJobObject runs. The gate
            # uses the base executable directly and imports only the stdlib.
            interpreter = getattr(sys, '_base_executable', sys.executable)
            process = subprocess.Popen([interpreter, '-u', str(Path(process_child.__file__)), *map(str, arguments)],
                                       creationflags=subprocess.CREATE_NO_WINDOW, bufsize=0, **options)
            checked(AssignJob(job, int(process._handle)))
            self._jobs[process] = job
            process.stdin.write(b'G')
            process.stdin.flush()
            if not streaming:
                process.stdin.close()
                process.stdin = None
            return process
        except BaseException:
            if process is not None:
                process.kill()
                process.communicate()
                self._jobs.pop(process, None)
            Close(job)
            raise

    def _signal(self, process, _kind):
        with self._mutex:
            job = self._jobs.get(process)
            if job:
                checked(TerminateJob(job, 1))

    def _forget(self, process):
        with self._mutex:
            job = self._jobs.pop(process, None)
            if job:Close(job)
            self._children.discard(process)

    def _stream(self, arguments, source, timeout, *, check=None):
        with self._mutex:
            if self._stopping:raise ContractError('HOST_STOPPING', 'The host is stopping')
            process = self._spawn(arguments, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            self._children.add(process)
        deadline, tail, pending, errors = monotonic() + timeout, bytearray(), Queue(maxsize=2), []

        def guard():
            if check:check()
            if self._stopping:raise ContractError('HOST_STOPPING', 'The host stopped its child process')
            if monotonic() >= deadline:raise subprocess.TimeoutExpired(arguments, timeout)
            if errors:raise errors[0]

        def drain():
            while block := process.stderr.read(4096):
                tail.extend(block)
                if len(tail) > 65536:del tail[:-65536]

        def write():
            try:
                while True:
                    block = pending.get()
                    if block is None:break
                    view = memoryview(block)
                    while view:
                        count = process.stdin.write(view)
                        if not count:raise BrokenPipeError()
                        view = view[count:]
                process.stdin.flush()
            except (BrokenPipeError, OSError) as error:
                errors.append(error)
            finally:
                try:process.stdin.close()
                except OSError as error:
                    if not errors:errors.append(error)

        def enqueue(block):
            while True:
                guard()
                if process.poll() is not None:raise BrokenPipeError()
                try:pending.put(block, timeout=.05);return
                except Full:pass

        reader = Thread(target=drain, daemon=True)
        writer = Thread(target=write, daemon=True)
        reader.start();writer.start()
        try:
            try:
                # Iterate on the calling thread: frame sources can own synchronous
                # Playwright objects and must not be consumed by the writer thread.
                for block in source:
                    view = memoryview(block)
                    for offset in range(0, len(view), 65536):
                        enqueue(view[offset:offset + 65536])
                enqueue(None)
                while process.poll() is None:guard();sleep(.02)
            except BrokenPipeError:
                self._signal(process, None)
                process.wait()
            except BaseException:
                self._signal(process, None)
                process.wait()
                raise
            reader.join(timeout=2)
            if check:check()
            return subprocess.CompletedProcess(arguments, process.returncode, b'', bytes(tail))
        finally:
            self._signal(process, None)
            process.wait()
            # A writer waiting for input must also be released after producer failure.
            while writer.is_alive():
                try:pending.put(None, timeout=.05);break
                except Full:
                    try:pending.get_nowait()
                    except Empty:pass
            writer.join(timeout=2);reader.join(timeout=2)
            process.stderr.close()
            self._forget(process)
