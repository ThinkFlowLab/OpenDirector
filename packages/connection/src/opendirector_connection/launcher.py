"""Platform seam for detached startup and graphical browser launch."""
import os
import base64
from pathlib import Path
import platform
import re
import shutil
import subprocess
from typing import Protocol
from urllib.parse import urlsplit
import webbrowser
import sys

from opendirector_contracts import ContractError


class HostLauncher(Protocol):
    def spawn(self,arguments:list[str],directory:Path) -> subprocess.Popen: ...
    def open_browser(self,url:str) -> None: ...


class LinuxHostLauncher:
    def spawn(self,arguments,directory):
        if directory.is_symlink():raise ContractError('INVALID_RUNTIME_PATH','Invalid runtime directory')
        directory.mkdir(parents=True,exist_ok=True,mode=0o700)
        if directory.stat().st_uid!=os.getuid():raise ContractError('INVALID_RUNTIME_PATH','Runtime directory belongs to another user')
        directory.chmod(0o700)
        descriptor=os.open(directory/'host.log',os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW,0o600)
        with os.fdopen(descriptor,'ab') as log:
            return subprocess.Popen(arguments,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True,close_fds=True)

    def open_browser(self,url):
        validate_browser_url(url)
        self._open_validated_browser(url)

    def _open_validated_browser(self,url):
        wsl=bool(os.environ.get('WSL_DISTRO_NAME') or os.environ.get('WSL_INTEROP') or 'microsoft' in platform.release().lower())
        if wsl:
            viewer=shutil.which('wslview')
            if viewer and self._open([viewer,url]):return
            powershell=shutil.which('powershell.exe')
            if powershell:
                # Encode the URL as data and the script as UTF-16LE: no shell interpolation.
                data=base64.b64encode(url.encode('utf-8')).decode('ascii')
                script="Start-Process -ErrorAction Stop -FilePath ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('"+data+"')))"
                encoded=base64.b64encode(script.encode('utf-16le')).decode('ascii')
                if self._open([powershell,'-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',encoded]):return
        else:
            opener=shutil.which('xdg-open')
            if opener and self._open([opener,url]):return
            gio=shutil.which('gio')
            if gio and self._open([gio,'open',url]):return
            if not opener and not gio:
                try:
                    if webbrowser.open(url,new=2):return
                except webbrowser.Error:pass
        raise ContractError('BROWSER_OPEN_FAILED','The host is ready, but the system browser could not be opened')

    def _open(self,arguments):
        try:
            # Desktop helpers may otherwise print the short-lived bootstrap credential in an error.
            result=subprocess.run(arguments,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10,check=False)
            return result.returncode==0
        except (OSError,subprocess.TimeoutExpired):return False


def validate_browser_url(url):
    parsed=urlsplit(url)
    try:port=parsed.port
    except ValueError as error:raise ContractError('INVALID_BROWSER_URL','Invalid local browser address') from error
    if (parsed.scheme!='http' or parsed.hostname not in {'127.0.0.1','localhost'} or port is None or
        parsed.username is not None or parsed.password is not None or parsed.path!='/bootstrap' or parsed.query or
        not re.fullmatch(r'code=[A-Za-z0-9_-]{32,128}',parsed.fragment)):
        raise ContractError('INVALID_BROWSER_URL','Expected a local one-time workbench link')


class MacOSHostLauncher(LinuxHostLauncher):
    def open_browser(self, url):
        validate_browser_url(url)
        if not self._open(['/usr/bin/open', url]):
            raise ContractError('BROWSER_OPEN_FAILED', 'The host is ready, but the system browser could not be opened')


class WindowsHostLauncher(LinuxHostLauncher):
    def spawn(self, arguments, directory):
        from .filesystem import private_directory, private_file, open_file
        private_directory(directory)
        private_file(directory / 'host.log')
        descriptor = open_file(directory / 'host.log', os.O_WRONLY | os.O_CREAT | os.O_APPEND)
        with os.fdopen(descriptor, 'ab') as log:
            return subprocess.Popen(arguments, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
                                    close_fds=True)

    def open_browser(self, url):
        validate_browser_url(url)
        try:os.startfile(url)
        except OSError as error:
            raise ContractError('BROWSER_OPEN_FAILED', 'The host is ready, but the system browser could not be opened') from error


def desktop_launcher(platform=None):
    implementations = {'linux': LinuxHostLauncher, 'win32': WindowsHostLauncher, 'darwin': MacOSHostLauncher}
    try:return implementations[platform or sys.platform]()
    except KeyError as error:raise ContractError('UNSUPPORTED_PLATFORM', 'Unsupported desktop launcher') from error
