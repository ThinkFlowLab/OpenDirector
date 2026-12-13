"""One composition point for desktop and the existing Harmony POSIX ports."""
from dataclasses import dataclass
import sys

from opendirector_contracts import ContractError
from opendirector_connection.platforms import desktop_support
from opendirector_backend.infrastructure.files.projects import LinuxProjectFiles, MacOSProjectFiles, WindowsProjectFiles
from opendirector_backend.infrastructure.files.assets import LinuxAssetFiles, MacOSAssetFiles, WindowsAssetFiles
from opendirector_backend.infrastructure.processes import LinuxProcessRunner, MacOSProcessRunner
from .platform import LinuxHostPlatform, MacOSHostPlatform, WindowsHostPlatform, PrivatePosixHostPlatform


@dataclass(frozen=True)
class PlatformServices:
    projects: object
    assets: object
    processes: object
    host: object


def platform_services(platform):
    if platform not in {'linux', 'win32', 'darwin', 'harmonyos'}:
        raise ContractError('UNSUPPORTED_PLATFORM', 'Unsupported platform services')
    if platform != 'harmonyos' and platform != sys.platform:
        raise ContractError('PLATFORM_RUNTIME_MISMATCH', 'Native platform services require the target operating system')
    if platform != 'harmonyos':
        support = desktop_support()
        if not support['supported']:raise ContractError('UNSUPPORTED_PLATFORM', support['reason'])
    if platform == 'win32':
        from opendirector_backend.infrastructure.windows_processes import WindowsProcessRunner
        return PlatformServices(WindowsProjectFiles(), WindowsAssetFiles(), WindowsProcessRunner(), WindowsHostPlatform())
    if platform == 'darwin':
        return PlatformServices(MacOSProjectFiles(), MacOSAssetFiles(), MacOSProcessRunner(), MacOSHostPlatform())
    return PlatformServices(LinuxProjectFiles(), LinuxAssetFiles(), LinuxProcessRunner(),
                            PrivatePosixHostPlatform() if platform == 'harmonyos' else LinuxHostPlatform())
