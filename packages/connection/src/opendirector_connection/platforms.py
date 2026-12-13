"""Desktop installation targets, also executable before local packages install."""
import platform
import sys


def desktop_support(*, family=None, architecture=None, os_version=None):
    family = family or sys.platform
    architecture = architecture or platform.machine()
    supported, reason = True, ''
    if family == 'linux':
        os_version = os_version or platform.release()
    elif family == 'win32':
        if os_version is None:os_version = str(sys.getwindowsversion().build)
        if architecture.lower() not in {'amd64', 'x86_64'}:
            supported, reason = False, 'The first Windows release requires x64 Python'
        elif int(os_version) < 22000:
            supported, reason = False, 'The desktop browser runtime requires Windows 11 or later'
    elif family == 'darwin':
        os_version = os_version or platform.mac_ver()[0]
        if architecture.lower() != 'arm64':
            supported, reason = False, 'The first macOS release requires native Apple Silicon Python; Intel and Rosetta are deferred'
        elif not os_version or int(os_version.split('.')[0]) < 14:
            supported, reason = False, 'The desktop browser runtime requires macOS 14 or later'
    else:
        supported, reason = False, 'Unsupported desktop operating system'
    return dict(platform=family, architecture=architecture, osVersion=os_version,
                supported=supported, reason=reason)
