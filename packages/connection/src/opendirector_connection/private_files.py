"""Platform seam for private, immutable request files written before network submission."""
import json
import os
from pathlib import Path
import tempfile
from typing import Protocol

from opendirector_contracts import ContractError
from .discovery import read_private_json
from .filesystem import private_directory, sync_directory
import sys


class PrivateRequestFiles(Protocol):
    def directory(self,path:Path) -> None: ...
    def read(self,path:Path) -> dict: ...
    def publish_once(self,path:Path,value:dict) -> None: ...


class LinuxPrivateRequestFiles:
    def directory(self,path):
        if path.is_symlink():raise ContractError('INVALID_REQUEST_PATH','Request directories cannot be symbolic links')
        missing=[];cursor=path
        while not cursor.exists():
            if cursor.is_symlink():raise ContractError('INVALID_REQUEST_PATH','Request directories cannot be symbolic links')
            missing.append(cursor);cursor=cursor.parent
        path.mkdir(parents=True,exist_ok=True,mode=0o700)
        if path.stat().st_uid!=os.getuid():raise ContractError('INVALID_REQUEST_PATH','Request directory belongs to another user')
        path.chmod(0o700)
        for created in reversed(missing):
            descriptor=os.open(created.parent,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(descriptor)
            finally:os.close(descriptor)

    def read(self,path):
        return read_private_json(path)

    def publish_once(self,path,value):
        self.directory(path.parent)
        descriptor,temporary=tempfile.mkstemp(prefix='.writing-',dir=path.parent)
        try:
            with os.fdopen(descriptor,'w',encoding='utf-8') as handle:
                json.dump(value,handle,ensure_ascii=False,sort_keys=True,allow_nan=False)
                handle.write('\n');handle.flush();os.fsync(handle.fileno())
            try:os.link(temporary,path,follow_symlinks=False)
            except FileExistsError:pass  # The caller validates and compares the existing request.
            descriptor=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(descriptor)
            finally:os.close(descriptor)
        finally:Path(temporary).unlink(missing_ok=True)


class WindowsPrivateRequestFiles(LinuxPrivateRequestFiles):
    def directory(self, path):
        private_directory(path)

    def publish_once(self, path, value):
        from .filesystem import open_file
        from .windows_files import move
        from uuid import uuid4
        self.directory(path.parent)
        temporary = path.parent / ('.writing-' + str(uuid4()))
        try:
            with os.fdopen(open_file(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY), 'w', encoding='utf-8') as target:
                json.dump(value, target, ensure_ascii=False, sort_keys=True, allow_nan=False)
                target.flush();os.fsync(target.fileno())
            try:move(temporary, path)
            except FileExistsError:pass
        finally:temporary.unlink(missing_ok=True)


def desktop_request_files():
    return WindowsPrivateRequestFiles() if sys.platform == 'win32' else LinuxPrivateRequestFiles()
