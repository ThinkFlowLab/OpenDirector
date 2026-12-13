"""OS primitives shared by host and independent clients, without backend imports."""
from contextlib import contextmanager
import os
from pathlib import Path
import stat

from opendirector_contracts import ContractError


def is_link(path):
    """Include Windows junctions and other reparse points, not only symlinks."""
    try:
        value = Path(path).lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(value.st_mode) or bool(getattr(value, 'st_file_attributes', 0) & 0x400)


def open_file(path, flags, mode=0o600):
    if os.name == 'nt':
        from .windows_files import open_file as implementation
        return implementation(Path(path), flags, mode)
    return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, mode)


def private_directory(path):
    path = Path(path)
    if os.name == 'nt':
        from .windows_files import private_directory as implementation
        return implementation(path)
    if is_link(path):
        raise ContractError('INVALID_RUNTIME_PATH', 'Private directory cannot be a link')
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.stat().st_uid != os.getuid():
        raise ContractError('INVALID_RUNTIME_PATH', 'Private directory belongs to another user')
    path.chmod(0o700)


def private_file(path):
    private_directory(path.parent)
    descriptor = open_file(path, os.O_CREAT | os.O_RDWR)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ContractError('INVALID_RUNTIME_PATH', 'Private state requires a regular file')
        if os.name == 'nt':
            from .windows_files import protect, native_handle
            protect(native_handle(descriptor))
        else:
            os.fchmod(descriptor, 0o600)
    finally:
        os.close(descriptor)


def check_private(descriptor):
    if os.name == 'nt':
        from .windows_files import check_private as implementation, native_handle
        return implementation(native_handle(descriptor))
    info = os.fstat(descriptor)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ContractError('INVALID_DISCOVERY', 'Private state must be owned by the current user')


def sync_directory(path):
    if os.name == 'nt':
        from .windows_files import sync_directory as implementation
        return implementation(Path(path))
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


@contextmanager
def exclusive_lock(path, *, busy='PROJECT_BUSY', current_user=False):
    descriptor = open_file(path, os.O_CREAT | os.O_RDWR)
    with os.fdopen(descriptor, 'a+b') as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ContractError('INVALID_RUNTIME_PATH', 'Ownership requires a regular file')
        if current_user:
            if os.name == 'nt':check_private(handle.fileno())
            elif os.fstat(handle.fileno()).st_uid != os.getuid():
                raise ContractError('INVALID_RUNTIME_PATH', 'Ownership file belongs to another user')
        if os.name == 'nt':
            from .windows_files import lock, unlock, native_handle
            token = lock(native_handle(handle.fileno()), busy)
            try:
                yield
            finally:
                unlock(native_handle(handle.fileno()), token)
        else:
            import fcntl
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ContractError(busy, 'Another runtime owns this directory') from error
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)


def lock_held(path):
    if not Path(path).exists():
        return False
    try:
        with exclusive_lock(path, busy='HOST_ALREADY_RUNNING'):
            return False
    except ContractError as error:
        if error.code == 'HOST_ALREADY_RUNNING':
            return True
        raise
