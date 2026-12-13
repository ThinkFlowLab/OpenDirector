"""Bounded child execution with Linux process ownership and shutdown cleanup."""
import os
import signal
import subprocess
import select
from threading import Thread
from threading import RLock
from typing import Protocol
from time import monotonic,sleep

from opendirector_contracts import ContractError

KILL = getattr(signal, 'SIGKILL', signal.SIGTERM)


class ProcessRunner(Protocol):
    def run(self,arguments:list[str],timeout:float,*,check=None) -> subprocess.CompletedProcess: ...
    def stream(self,arguments,source,timeout,*,check=None) -> subprocess.CompletedProcess: ...
    def shutdown(self) -> None: ...


class LinuxProcessRunner:
    def __init__(self):
        self._mutex,self._children,self._stopping=RLock(),set(),False

    def _spawn(self, arguments, **options):
        return subprocess.Popen(arguments, start_new_session=True, **options)

    def _forget(self, process):
        with self._mutex:self._children.discard(process)

    def run(self,arguments,timeout,*,check=None):
        resources=getattr(self,'resources',None)
        if resources is None:return self._run(arguments,timeout,check=check)
        from ..modules.jobs.resources import CURRENT_CHECK
        with resources.scope({'heavy':1},check=check or CURRENT_CHECK.get()):
            return self._run(arguments,timeout,check=check)

    def _run(self,arguments,timeout,*,check=None):
        with self._mutex:
            if self._stopping:raise ContractError('HOST_STOPPING','The host is stopping')
            process=self._spawn(arguments,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            self._children.add(process)
        try:
            try:
                deadline=monotonic()+timeout
                while True:
                    if check:check()
                    remaining=deadline-monotonic()
                    if remaining<=0:raise subprocess.TimeoutExpired(arguments,timeout)
                    try:
                        stdout,stderr=process.communicate(timeout=min(.1,remaining) if check else remaining)
                        break
                    except subprocess.TimeoutExpired:
                        if monotonic()>=deadline:raise
            except BaseException:
                self._signal(process,KILL)
                process.communicate()
                raise
            if self._stopping:raise ContractError('HOST_STOPPING','The host stopped its child process')
            return subprocess.CompletedProcess(arguments,process.returncode,stdout,stderr)
        finally:
            self._forget(process)

    def _signal(self,process,kind):
        if process.poll() is None:
            try:os.killpg(process.pid,kind)
            except ProcessLookupError:pass

    def stream(self,arguments,source,timeout,*,check=None):
        resources=getattr(self,'resources',None)
        if resources is None:return self._stream(arguments,source,timeout,check=check)
        from ..modules.jobs.resources import CURRENT_CHECK
        with resources.scope({'heavy':1},check=check or CURRENT_CHECK.get()):
            return self._stream(arguments,source,timeout,check=check)

    def _stream(self,arguments,source,timeout,*,check=None):
        """Consume bounded chunks with pipe backpressure and the same child ownership."""
        with self._mutex:
            if self._stopping:raise ContractError('HOST_STOPPING','The host is stopping')
            process=self._spawn(arguments,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
            self._children.add(process)
        tail=bytearray();deadline=monotonic()+timeout
        def drain():
            while block:=process.stderr.read(4096):
                tail.extend(block)
                if len(tail)>65536:del tail[:-65536]
        reader=Thread(target=drain,daemon=True);reader.start()
        def guard():
            if check:check()
            if self._stopping:raise ContractError('HOST_STOPPING','The host stopped its child process')
            if monotonic()>=deadline:raise subprocess.TimeoutExpired(arguments,timeout)
        try:
            os.set_blocking(process.stdin.fileno(),False)
            try:
                for block in source:
                    guard();view=memoryview(block)
                    while view:
                        guard()
                        if process.poll() is not None:raise BrokenPipeError()
                        if select.select([], [process.stdin], [], .1)[1]:
                            try:view=view[os.write(process.stdin.fileno(),view[:65536]):]
                            except BlockingIOError:pass
                process.stdin.close()
                while process.poll() is None:guard();sleep(.02)
            except BrokenPipeError:
                self._signal(process,KILL);process.wait()
            except BaseException:
                self._signal(process,KILL);process.wait();raise
            reader.join(timeout=2);guard()
            return subprocess.CompletedProcess(arguments,process.returncode,b'',bytes(tail))
        finally:
            self._signal(process,KILL);process.wait()
            if not process.stdin.closed:process.stdin.close()
            reader.join(timeout=2);process.stderr.close()
            self._forget(process)

    def observation(self):
        """Only this runner's owned children, never an application-wide process claim."""
        with self._mutex:
            return {'stopping':self._stopping,'children':[
                {'pid':child.pid,'running':child.poll() is None,'returnCode':child.returncode}
                for child in self._children]}

    def shutdown(self):
        with self._mutex:
            self._stopping=True
            children=list(self._children)
        for child in children:self._signal(child,signal.SIGTERM)
        for child in children:
            try:child.wait(timeout=1)
            except subprocess.TimeoutExpired:self._signal(child,KILL)


class MacOSProcessRunner(LinuxProcessRunner):
    """macOS uses the same POSIX process groups and cancellable pipe transport."""
