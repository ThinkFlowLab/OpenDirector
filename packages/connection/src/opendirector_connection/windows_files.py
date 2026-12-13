"""Windows file handles, current-user ACLs, locks and write-through publication.

Imported only on Windows. Reparse points are rejected and parent handles deny
delete sharing while a path is opened, so a checked ancestor cannot be replaced.
"""
from contextlib import contextmanager
import ctypes as C
from ctypes import wintypes as W
from functools import lru_cache
import msvcrt
import os
import errno
from pathlib import Path

from opendirector_contracts import ContractError

k = C.WinDLL('kernel32', use_last_error=True)
a = C.WinDLL('advapi32', use_last_error=True)


def api(dll, name, result, *arguments):
    function = getattr(dll, name)
    function.restype, function.argtypes = result, list(arguments)
    return function


CreateFile = api(k, 'CreateFileW', W.HANDLE, W.LPCWSTR, W.DWORD, W.DWORD, W.LPVOID, W.DWORD, W.DWORD, W.HANDLE)
Close = api(k, 'CloseHandle', W.BOOL, W.HANDLE)
GetAttributes = api(k, 'GetFileInformationByHandleEx', W.BOOL, W.HANDLE, C.c_int, W.LPVOID, W.DWORD)
MoveFile = api(k, 'MoveFileExW', W.BOOL, W.LPCWSTR, W.LPCWSTR, W.DWORD)
SetInformation = api(k, 'SetFileInformationByHandle', W.BOOL, W.HANDLE, C.c_int, W.LPVOID, W.DWORD)
Flush = api(k, 'FlushFileBuffers', W.BOOL, W.HANDLE)
CreateDirectory = api(k, 'CreateDirectoryW', W.BOOL, W.LPCWSTR, W.LPVOID)
DriveType = api(k, 'GetDriveTypeW', W.UINT, W.LPCWSTR)
LocalFree = api(k, 'LocalFree', W.HLOCAL, W.HLOCAL)
GetCurrentProcess = api(k, 'GetCurrentProcess', W.HANDLE)
OpenToken = api(a, 'OpenProcessToken', W.BOOL, W.HANDLE, W.DWORD, C.POINTER(W.HANDLE))
TokenInformation = api(a, 'GetTokenInformation', W.BOOL, W.HANDLE, C.c_int, W.LPVOID, W.DWORD, C.POINTER(W.DWORD))
SidToString = api(a, 'ConvertSidToStringSidW', W.BOOL, W.LPVOID, C.POINTER(W.LPWSTR))
DescriptorFromString = api(a, 'ConvertStringSecurityDescriptorToSecurityDescriptorW', W.BOOL, W.LPCWSTR, W.DWORD, C.POINTER(W.LPVOID), C.POINTER(W.DWORD))
GetDacl = api(a, 'GetSecurityDescriptorDacl', W.BOOL, W.LPVOID, C.POINTER(W.BOOL), C.POINTER(W.LPVOID), C.POINTER(W.BOOL))
SetSecurity = api(a, 'SetSecurityInfo', W.DWORD, W.HANDLE, C.c_int, W.DWORD, W.LPVOID, W.LPVOID, W.LPVOID, W.LPVOID)
GetSecurity = api(a, 'GetSecurityInfo', W.DWORD, W.HANDLE, C.c_int, W.DWORD, C.POINTER(W.LPVOID), W.LPVOID, C.POINTER(W.LPVOID), W.LPVOID, C.POINTER(W.LPVOID))
GetAce = api(a, 'GetAce', W.BOOL, W.LPVOID, W.DWORD, C.POINTER(W.LPVOID))
INVALID = C.c_void_p(-1).value
READ_CONTROL, WRITE_DAC = 0x20000, 0x40000
BACKUP, NOFOLLOW = 0x02000000, 0x00200000


def checked(value):
    if not value:
        raise C.WinError(C.get_last_error())
    return value


def native_handle(descriptor):
    return msvcrt.get_osfhandle(descriptor)


class FileBasicInfo(C.Structure):
    _fields_ = [('creation', C.c_int64), ('access', C.c_int64), ('write', C.c_int64),
                ('change', C.c_int64), ('attributes', W.DWORD)]


def signature(descriptor):
    info = os.fstat(descriptor)
    basic = FileBasicInfo()
    checked(GetAttributes(native_handle(descriptor), 0, C.byref(basic), C.sizeof(basic)))
    # Python 3.11 st_ctime is Windows creation time. NTFS ChangeTime, unlike
    # creation time, invalidates verification after a same-size external edit
    # whose last-write timestamp was restored by a tool.
    return (info.st_dev, info.st_ino, info.st_size, basic.write, basic.change)


def extended(path):
    path = Path(path).absolute()
    value = str(path)
    if value.upper().startswith('\\\\?\\UNC\\') or (value.startswith('\\\\') and not value.startswith('\\\\?\\')):
        raise ContractError('UNSUPPORTED_FILESYSTEM', 'Desktop state requires a local Windows filesystem')
    if DriveType(path.anchor) not in {2, 3}:
        raise ContractError('UNSUPPORTED_FILESYSTEM', 'Desktop state requires a local Windows drive')
    return value if value.startswith('\\\\?\\') else '\\\\?\\' + value


def handle(path, access=READ_CONTROL, *, share=3, disposition=3, security=None):
    value = CreateFile(extended(path), access, share, security, disposition, BACKUP | NOFOLLOW, None)
    if value == INVALID:
        raise C.WinError(C.get_last_error())
    try:
        attributes = (W.DWORD * 2)()
        checked(GetAttributes(value, 9, attributes, C.sizeof(attributes)))  # FileAttributeTagInfo
        if attributes[0] & 0x400:
            raise ContractError('INVALID_RUNTIME_PATH', 'Windows reparse points are not supported here')
        return value
    except BaseException:
        Close(value)
        raise


@contextmanager
def parents(path):
    handles = []
    try:
        for parent in reversed(Path(path).absolute().parents):
            handles.append(handle(parent, 0x80))  # FILE_READ_ATTRIBUTES; deny delete sharing
        yield
    finally:
        for item in reversed(handles):
            Close(item)


def sid_string(sid):
    value = W.LPWSTR()
    checked(SidToString(sid, C.byref(value)))
    try:
        return value.value
    finally:
        LocalFree(C.cast(value, W.HLOCAL))


@lru_cache(maxsize=1)
def user_sid():
    token, size = W.HANDLE(), W.DWORD()
    checked(OpenToken(GetCurrentProcess(), 8, C.byref(token)))
    try:
        TokenInformation(token, 1, None, 0, C.byref(size))
        data = C.create_string_buffer(size.value)
        checked(TokenInformation(token, 1, data, size, C.byref(size)))
        return sid_string(C.cast(data, C.POINTER(W.LPVOID))[0])
    finally:
        Close(token)


@contextmanager
def private_security():
    descriptor = W.LPVOID()
    checked(DescriptorFromString('D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;' + user_sid() + ')', 1, C.byref(descriptor), None))
    class Attributes(C.Structure):
        _fields_ = [('length', W.DWORD), ('descriptor', W.LPVOID), ('inherit', W.BOOL)]
    attributes = Attributes(C.sizeof(Attributes), descriptor, False)
    try:
        yield descriptor, C.byref(attributes)
    finally:
        LocalFree(descriptor)


def protect(value):
    with private_security() as (descriptor, _):
        present, defaulted, dacl = W.BOOL(), W.BOOL(), W.LPVOID()
        checked(GetDacl(descriptor, C.byref(present), C.byref(dacl), C.byref(defaulted)))
        result = SetSecurity(value, 1, 4 | 0x80000000, None, None, dacl, None)
        if result:
            raise C.WinError(result)
    check_private(value)


def check_private(value):
    owner, dacl, descriptor = W.LPVOID(), W.LPVOID(), W.LPVOID()
    result = GetSecurity(value, 1, 1 | 4, C.byref(owner), None, C.byref(dacl), None, C.byref(descriptor))
    if result:
        raise C.WinError(result)
    try:
        if sid_string(owner) != user_sid() or not dacl:
            raise ContractError('INVALID_DISCOVERY', 'Private Windows state requires a current-user owner and ACL')
        # ACL header: revision/reserved/size/ACE count/reserved. Only ordinary
        # allow ACEs for this user or SYSTEM may grant access to private state.
        count = C.cast(dacl, C.POINTER(W.WORD))[2]
        allowed = {user_sid(), 'S-1-5-18'}
        for index in range(count):
            ace = W.LPVOID()
            checked(GetAce(dacl, index, C.byref(ace)))
            kind = C.cast(ace, C.POINTER(C.c_ubyte))[0]
            flags = C.cast(ace, C.POINTER(C.c_ubyte))[1]
            if kind == 1 or flags & 8:  # deny ACE / inherit-only ACE
                continue
            if kind != 0 or sid_string(ace.value + 8) not in allowed:
                raise ContractError('INVALID_DISCOVERY', 'Windows private state grants access to another identity')
    finally:
        LocalFree(descriptor)


def open_file(path, flags, mode=0o600):
    access = (0x80000000 if flags & os.O_RDWR or not flags & os.O_WRONLY else 0)
    if flags & (os.O_RDWR | os.O_WRONLY):
        access |= 0x40000000
    access |= READ_CONTROL | (WRITE_DAC if flags & os.O_CREAT else 0)
    disposition = 1 if flags & os.O_EXCL else 4 if flags & os.O_CREAT else 3
    # Read leases must survive atomic publication of a newer metadata entry.
    # Ownership locks and writers retain deny-delete sharing.
    share = 3 if flags & (os.O_WRONLY | os.O_RDWR) else 7
    with parents(path), private_security() as (_, security):
        value = handle(path, access, share=share, disposition=disposition, security=security)
    try:
        descriptor = msvcrt.open_osfhandle(value, (flags & (os.O_APPEND | os.O_WRONLY | os.O_RDWR)) | os.O_BINARY)
    except BaseException:
        Close(value)
        raise
    try:
        if flags & os.O_TRUNC:
            os.ftruncate(descriptor, 0)
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def private_directory(path):
    missing, cursor = [], path
    while not cursor.exists():
        missing.append(cursor)
        cursor = cursor.parent
    for directory in reversed(missing):
        with parents(directory), private_security() as (_, security):
            if not CreateDirectory(extended(directory), security) and C.get_last_error() != 183:
                raise C.WinError(C.get_last_error())
    with parents(path):
        value = handle(path, READ_CONTROL | WRITE_DAC)
        try:
            protect(value)
        finally:
            Close(value)


class Overlapped(C.Structure):
    _fields_ = [('Internal', C.c_size_t), ('InternalHigh', C.c_size_t),
                ('Offset', W.DWORD), ('OffsetHigh', W.DWORD), ('hEvent', W.HANDLE)]


Lock = api(k, 'LockFileEx', W.BOOL, W.HANDLE, W.DWORD, W.DWORD, W.DWORD, W.DWORD, C.POINTER(Overlapped))
Unlock = api(k, 'UnlockFileEx', W.BOOL, W.HANDLE, W.DWORD, W.DWORD, W.DWORD, C.POINTER(Overlapped))


def lock(value, busy):
    token = Overlapped()
    if not Lock(value, 3, 0, 1, 0, C.byref(token)):
        code = C.get_last_error()
        if code in {32, 33}:
            raise ContractError(busy, 'Another runtime owns this directory')
        raise C.WinError(code)
    return token


def unlock(value, token):
    checked(Unlock(value, 0, 1, 0, C.byref(token)))


def move(source, destination, *, replace=False):
    with parents(source), parents(destination):
        if not replace:
            try:Path(destination).lstat()
            except FileNotFoundError:pass
            else:raise FileExistsError(errno.EEXIST, 'Destination already exists', str(destination))
        if replace:
            # MoveFileEx(REPLACE_EXISTING) cannot replace an open destination,
            # even when its reader granted FILE_SHARE_DELETE. Windows 11's
            # POSIX rename preserves the old read lease while publishing the
            # new entry atomically, matching the desktop metadata contract.
            class RenameInfo(C.Structure):
                _fields_ = [('flags', W.DWORD), ('root', W.HANDLE),
                            ('length', W.DWORD), ('name', W.WCHAR * 1)]
            name = extended(destination).encode('utf-16-le')
            # Win32 also resolves the NUL-terminated name; include its final
            # WCHAR in the buffer, but not in FileNameLength.
            data = C.create_string_buffer(max(C.sizeof(RenameInfo), RenameInfo.name.offset + len(name) + 2))
            info = RenameInfo.from_buffer(data)
            info.flags, info.length = 3, len(name)  # REPLACE_IF_EXISTS | POSIX_SEMANTICS
            C.memmove(C.addressof(data) + RenameInfo.name.offset, name, len(name))
            value = handle(source, 0x10000 | 0x80, share=7)  # DELETE | FILE_READ_ATTRIBUTES
            try:
                checked(SetInformation(value, 22, data, len(data)))  # FileRenameInfoEx
            finally:
                Close(value)
        else:
            checked(MoveFile(extended(source), extended(destination), 8))  # WRITE_THROUGH
        sync_directory(Path(destination).parent)
        if Path(source).parent != Path(destination).parent:
            sync_directory(Path(source).parent)


def sync_directory(path):
    # Backup-semantics handles to owned local directories can be flushed when
    # opened for GENERIC_WRITE. Fail closed if the filesystem cannot provide it.
    with parents(path):
        value = handle(path, 0x40000000)
        try:
            checked(Flush(value))
        finally:
            Close(value)
