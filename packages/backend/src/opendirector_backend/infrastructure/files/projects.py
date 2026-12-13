"""Platform port for local project ownership and atomic directory publication."""
from contextlib import AbstractContextManager, contextmanager
import os
from pathlib import Path
from typing import Protocol

from opendirector_contracts import ContractError
from opendirector_connection.filesystem import exclusive_lock, sync_directory


class ProjectFiles(Protocol):
    def directory(self, path: Path) -> None: ...
    def lock(self, path: Path) -> AbstractContextManager[None]: ...
    def sync_directory(self, path: Path) -> None: ...
    def publish(self, staging: Path, destination: Path) -> None: ...


class LinuxProjectFiles:
    def directory(self, path):
        path.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def lock(self, path: Path):
        import fcntl
        with path.open('a+b') as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ContractError('PROJECT_BUSY', 'Project is open in another runtime') from error
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def sync_directory(self, path: Path) -> None:
        descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def publish(self, staging: Path, destination: Path) -> None:
        # The caller owns the parent-directory lock; never replace an existing project.
        if destination.exists():
            raise ContractError('PROJECT_ALREADY_EXISTS', destination.name)
        self.sync_directory(staging)
        staging.rename(destination)
        self.sync_directory(destination.parent)


class MacOSProjectFiles(LinuxProjectFiles):
    """POSIX locking and publication; must be accepted on the target APFS host."""


class WindowsProjectFiles:
    def directory(self, path):
        from opendirector_connection.filesystem import private_directory
        private_directory(path)

    def lock(self, path):
        return exclusive_lock(path)

    def sync_directory(self, path):
        sync_directory(path)

    def publish(self, staging, destination):
        from opendirector_connection.windows_files import move
        try:
            move(staging, destination)
        except FileExistsError as error:
            raise ContractError('PROJECT_ALREADY_EXISTS', destination.name) from error

    def remove_tree(self, root, identity, signature, stop):
        from .windows_recycle import remove_tree
        remove_tree(root, identity, signature, stop)
