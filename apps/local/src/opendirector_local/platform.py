"""Host ownership, loopback binding and durable private device state."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import stat
from typing import Protocol
from uuid import uuid4

from opendirector_contracts import ContractError,ContractCatalog
from opendirector_connection.discovery import HOST,data_key,read_private_json
from opendirector_connection.launcher import LinuxHostLauncher
from opendirector_connection.filesystem import private_directory, open_file, exclusive_lock, sync_directory


class HostPlatform(Protocol):
    def ownership(self,data:Path): ...
    def bind(self,port:int) -> socket.socket: ...
    def write_private(self,path:Path,value:dict) -> None: ...
    def open_browser(self,url:str) -> None: ...


class PrivatePosixHostPlatform:
    def private_directory(self,path):
        private_directory(path)

    @contextmanager
    def ownership(self,data):
        self.private_directory(data)
        with exclusive_lock(data/'host.lock',busy='HOST_ALREADY_RUNNING',current_user=True):yield

    def bind(self,port):
        listener=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        try:
            listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            listener.bind(('127.0.0.1',port));listener.listen(128)
            return listener
        except OSError as error:
            listener.close()
            raise ContractError('HOST_BIND_FAILED','Cannot bind the requested loopback port') from error

    def write_private(self,path,value):
        self.private_directory(path.parent)
        temporary=path.parent/('.writing-'+str(uuid4()))
        try:
            descriptor=open_file(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(descriptor,'w',encoding='utf-8') as handle:
                json.dump(value,handle,ensure_ascii=False,sort_keys=True)
                handle.flush();os.fsync(handle.fileno())
            if path.is_symlink():raise ContractError('INVALID_RUNTIME_PATH','Private metadata cannot be a symbolic link')
            if os.name == 'nt':
                from opendirector_connection.windows_files import move
                move(temporary,path,replace=True)
            else:temporary.replace(path)
            self.sync_directory(path.parent)
        finally:temporary.unlink(missing_ok=True)

    def sync_directory(self,path):
        sync_directory(path)

    def remove_record(self,path,instance_id):
        try:value=read_private_json(path)
        except ContractError:return
        if isinstance(value,dict) and value.get('instanceId')==instance_id:
            path.unlink();self.sync_directory(path.parent)

    def open_browser(self,url):
        raise ContractError('CAPABILITY_UNAVAILABLE','This host uses an embedded application window')


class LinuxHostPlatform(PrivatePosixHostPlatform):
    def open_browser(self,url):
        LinuxHostLauncher().open_browser(url)


class MacOSHostPlatform(PrivatePosixHostPlatform):
    def open_browser(self, url):
        from opendirector_connection.launcher import MacOSHostLauncher
        MacOSHostLauncher().open_browser(url)


class WindowsHostPlatform(PrivatePosixHostPlatform):
    def bind(self, port):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind(('127.0.0.1', port));listener.listen(128)
            return listener
        except OSError as error:
            listener.close()
            raise ContractError('HOST_BIND_FAILED', 'Cannot bind the requested loopback port') from error

    def open_browser(self, url):
        from opendirector_connection.launcher import WindowsHostLauncher
        WindowsHostLauncher().open_browser(url)


def desktop_host_platform():
    import sys
    implementations = {'linux': LinuxHostPlatform, 'win32': WindowsHostPlatform, 'darwin': MacOSHostPlatform}
    try:return implementations[sys.platform]()
    except KeyError as error:raise ContractError('UNSUPPORTED_PLATFORM', 'Unsupported desktop host') from error


class WorkspaceState:
    def __init__(self,paths,platform):
        self.path=paths.config/'hosts'/data_key(paths)/'workspace.json'
        self.platform,self.writable=platform,True
        self.catalog=ContractCatalog.shared_builtin()

    def load(self):
        if not self.path.exists():return {'formatVersion':1,'projectIds':[]}
        try:return self.catalog.validate(HOST+'WorkspaceState',read_private_json(self.path))
        except ContractError:
            self.writable=False
            raise

    def save(self,value):
        if self.writable:self.platform.write_private(self.path,self.catalog.validate(HOST+'WorkspaceState',value))
