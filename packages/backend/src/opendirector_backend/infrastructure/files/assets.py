"""Linux file primitives behind an explicit asset-file port."""
from contextlib import contextmanager
import os
from pathlib import Path
import stat
from typing import BinaryIO, Protocol
from uuid import uuid4

from opendirector_contracts import ContractError
from .projects import LinuxProjectFiles
from opendirector_connection.filesystem import is_link, open_file


class AssetFiles(Protocol):
    def directory(self,path:Path) -> None: ...
    def check_directory(self,path:Path) -> None: ...
    def create(self,path:Path) -> BinaryIO: ...
    def read(self,path:Path) -> BinaryIO: ...
    def sync(self,handle:BinaryIO) -> None: ...
    def write_once(self,path:Path,content:bytes) -> None: ...
    def publish(self,source:Path,destination:Path) -> None: ...
    def replace(self,source:Path,destination:Path) -> None: ...
    def flush_file(self,path:Path) -> None: ...
    def remove(self,path:Path) -> None: ...
    def signature(self,handle:BinaryIO) -> tuple: ...
    def lock(self,path:Path): ...


class LinuxAssetFiles:
    def __init__(self):
        self.projects=LinuxProjectFiles()

    def directory(self,path):
        if path.is_symlink():raise ContractError('INVALID_ASSET_PATH','Symlink directory rejected')
        existed=path.exists()
        path.mkdir(exist_ok=True)
        if not path.is_dir():raise ContractError('INVALID_ASSET_PATH','Expected a directory')
        if not existed:self.projects.sync_directory(path.parent)

    def create(self,path):
        return os.fdopen(os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600),'wb')

    def check_directory(self,path):
        if path.is_symlink():raise ContractError('INVALID_ASSET_PATH','Symlink directory rejected')
        if not path.is_dir():raise ContractError('ASSET_FILE_MISSING','Asset directory is missing')

    def read(self,path):
        try:
            descriptor=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        except FileNotFoundError as error:
            raise ContractError('ASSET_FILE_MISSING','Content file is missing') from error
        except OSError as error:
            if path.is_symlink():raise ContractError('INVALID_ASSET_PATH','Symlink content rejected') from error
            raise
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            os.close(descriptor)
            raise ContractError('INVALID_ASSET_PATH','Only regular content files are supported')
        return os.fdopen(descriptor,'rb')

    def sync(self,handle):
        handle.flush()
        os.fsync(handle.fileno())

    def write_once(self,path,content):
        temporary=path.parent/('.writing-'+str(uuid4()))
        try:
            with self.create(temporary) as handle:
                handle.write(content)
                self.sync(handle)
            os.link(temporary,path,follow_symlinks=False)
            self.projects.sync_directory(path.parent)
        finally:
            temporary.unlink(missing_ok=True)

    def publish(self,source,destination):
        # A hard link on the same filesystem publishes atomically without replacing a destination.
        # Keep the staged link until the database confirms registration.
        if source.is_symlink():raise ContractError('INVALID_ASSET_PATH','Symlink source rejected')
        os.link(source,destination,follow_symlinks=False)
        self.projects.sync_directory(destination.parent)

    def replace(self,source,destination):
        source.replace(destination)
        self.projects.sync_directory(destination.parent)

    def flush_file(self,path):
        with self.read(path) as handle:self.sync(handle)

    def remove(self,path):
        path.unlink(missing_ok=True)
        self.projects.sync_directory(path.parent)

    def signature(self,handle):
        value=os.fstat(handle.fileno())
        return (value.st_dev,value.st_ino,value.st_size,value.st_mtime_ns,value.st_ctime_ns)

    def lock(self,path):
        return self.projects.lock(path)


class MacOSAssetFiles(LinuxAssetFiles):
    def __init__(self):
        from .projects import MacOSProjectFiles
        self.projects = MacOSProjectFiles()


class WindowsAssetFiles(LinuxAssetFiles):
    def __init__(self):
        from .projects import WindowsProjectFiles
        self.projects = WindowsProjectFiles()

    def directory(self, path):
        from opendirector_connection.windows_files import parents, CreateDirectory, extended, C
        if is_link(path):raise ContractError('INVALID_ASSET_PATH', 'Reparse directory rejected')
        with parents(path):
            if not CreateDirectory(extended(path),None) and C.get_last_error() != 183:
                raise C.WinError(C.get_last_error())
        self.check_directory(path)

    def check_directory(self, path):
        from opendirector_connection.windows_files import handle, parents, Close
        if not path.is_dir():raise ContractError('ASSET_FILE_MISSING', 'Asset directory is missing')
        with parents(path):
            opened = handle(path, 0x80)
            Close(opened)

    def create(self, path):
        return os.fdopen(open_file(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY), 'wb')

    def read(self, path):
        try:descriptor = open_file(path, os.O_RDONLY)
        except FileNotFoundError as error:raise ContractError('ASSET_FILE_MISSING', 'Content file is missing') from error
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            os.close(descriptor)
            raise ContractError('INVALID_ASSET_PATH', 'Only regular content files are supported')
        return os.fdopen(descriptor, 'rb')

    def write_once(self, path, content):
        temporary = path.parent / ('.writing-' + str(uuid4()))
        try:
            with self.create(temporary) as target:
                target.write(content)
                self.sync(target)
            from opendirector_connection.windows_files import move
            move(temporary, path)
        finally:temporary.unlink(missing_ok=True)

    def replace(self,source,destination):
        from opendirector_connection.windows_files import move
        move(source,destination,replace=True)

    def flush_file(self,path):
        with os.fdopen(open_file(path,os.O_RDWR),'r+b') as handle:self.sync(handle)

    def signature(self,handle):
        from opendirector_connection.windows_files import signature
        return signature(handle.fileno())

    def publish(self, source, destination):
        # Retain staging until registration, just as on POSIX. Both entries must
        # stay on the same local filesystem; hard-link creation never replaces.
        from opendirector_connection.windows_files import parents, move, extended
        temporary = destination.parent / ('.publishing-' + str(uuid4()))
        try:
            with parents(source), parents(destination):
                if is_link(source):raise ContractError('INVALID_ASSET_PATH', 'Reparse source rejected')
                os.link(extended(source), extended(temporary), follow_symlinks=False)
                move(temporary, destination)
        finally:temporary.unlink(missing_ok=True)
