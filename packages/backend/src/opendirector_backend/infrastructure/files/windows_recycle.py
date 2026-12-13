"""Delete only handle-pinned, registered Windows recycle directories."""
import ctypes as C
from ctypes import wintypes as W
import os
from pathlib import Path

from opendirector_contracts import ContractError
from opendirector_connection.windows_files import api, k, handle, parents, Close, checked, sync_directory

SetInformation = api(k, 'SetFileInformationByHandle', W.BOOL, W.HANDLE, C.c_int, W.LPVOID, W.DWORD)


def remove_tree(root, identity, signature, stop):
    path = Path(root) / identity

    def checkpoint():
        if stop.is_set():
            raise ContractError('RECYCLE_CLEANUP_STOPPED', '清理已暂停，将在工作台重启后继续。')

    def dispose(value):
        checkpoint()
        pending = W.BOOL(True)
        checked(SetInformation(value, 4, C.byref(pending), C.sizeof(pending)))

    def visit(directory, remove):
        # Every directory remains open without delete sharing through its visit.
        for child in directory.iterdir():
            checkpoint()
            opened = handle(child, 0x10000 | 0x80)  # DELETE | FILE_READ_ATTRIBUTES
            try:
                if child.is_dir():
                    visit(child, remove)
                elif not child.is_file():
                    raise ContractError('INVALID_RECYCLE_PATH', '回收目录中存在异常文件。')
                if remove:
                    dispose(opened)
            finally:
                Close(opened)

    with parents(path):
        checkpoint()
        try:
            opened = handle(path, 0x10000 | 0x80)
        except FileNotFoundError:
            sync_directory(root)
            return  # Directory removed before the final lifecycle journal write.
        try:
            value = path.stat(follow_symlinks=False)
            if not path.is_dir() or [str(value.st_dev), str(value.st_ino)] != signature:
                raise ContractError('INVALID_RECYCLE_PATH', '回收目录身份变化，未删除替代目录。')
            visit(path, False)
            visit(path, True)
            dispose(opened)
        finally:
            Close(opened)
        sync_directory(root)
