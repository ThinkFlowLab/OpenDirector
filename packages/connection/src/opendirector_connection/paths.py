"""Application paths selected at the desktop boundary; projects remain portable."""
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Protocol
import os
import sys
from opendirector_contracts import ContractError


@dataclass(frozen=True)
class ApplicationPaths:
    data: Path
    config: Path
    cache: Path
    runtime: Path
    projects: Path | None = None


def project_directory(paths: ApplicationPaths) -> Path:
    return paths.projects if paths.projects is not None else paths.data / 'projects'


def default_workspace_root(home: Path) -> Path:
    # Source installation is anchored to this checkout, never the terminal's cwd.
    candidate = Path(__file__).resolve().parents[4]
    if (candidate / 'apps/local/pyproject.toml').is_file() and (candidate / 'package.json').is_file():
        return candidate
    return home / 'OpenDirector'


class ApplicationPathProvider(Protocol):
    platform: str

    def application_paths(self) -> ApplicationPaths: ...


class LinuxApplicationPaths:
    platform = "linux"

    def __init__(self, home: Path, environment: Mapping[str, str]):
        self._home = home
        self._environment = dict(environment)

    def _base(self, variable: str, fallback: Path) -> Path:
        raw = self._environment.get(variable)
        candidate = Path(raw) if raw else fallback
        return candidate if candidate.is_absolute() else fallback

    def _paths(self, data, config, cache, runtime):
        root = self._environment.get('OPENDIRECTOR_APP_HOME')
        if root:
            root = Path(root)
            if not root.is_absolute():
                raise ContractError('INVALID_RUNTIME_PATH', 'OPENDIRECTOR_APP_HOME must be absolute')
            data, config, cache, runtime = (root / name for name in ('data', 'config', 'cache', 'run'))
        raw = self._environment.get('OPENDIRECTOR_PROJECTS_DIR')
        projects = Path(raw) if raw else default_workspace_root(self._home) / 'projects'
        if not projects.is_absolute():
            raise ContractError('INVALID_PROJECT_ROOT', 'OPENDIRECTOR_PROJECTS_DIR must be absolute')
        if self.platform == 'win32':
            from .filesystem import is_link
            if any(is_link(parent) for parent in (projects, *projects.parents)):
                raise ContractError('INVALID_PROJECT_ROOT', 'Windows project roots cannot traverse reparse points')
        return ApplicationPaths(data, config, cache, runtime, projects.resolve())

    def application_paths(self) -> ApplicationPaths:
        data = self._base("XDG_DATA_HOME", self._home / ".local/share") / "opendirector"
        config = self._base("XDG_CONFIG_HOME", self._home / ".config") / "opendirector"
        cache = self._base("XDG_CACHE_HOME", self._home / ".cache") / "opendirector"
        raw_runtime = self._environment.get("XDG_RUNTIME_DIR")
        runtime = Path(raw_runtime) / "opendirector" if raw_runtime and Path(raw_runtime).is_absolute() else cache / "run"
        return self._paths(data, config, cache, runtime)


class WindowsApplicationPaths(LinuxApplicationPaths):
    platform = 'win32'

    def application_paths(self):
        base = self._base('LOCALAPPDATA', self._home / 'AppData/Local') / 'OpenDirector'
        return self._paths(base / 'data', base / 'config', base / 'cache', base / 'run')


class MacOSApplicationPaths(LinuxApplicationPaths):
    platform = 'darwin'

    def application_paths(self):
        base = self._home / 'Library/Application Support/OpenDirector'
        return self._paths(base / 'data', base / 'config', self._home / 'Library/Caches/OpenDirector', base / 'run')


def desktop_paths(platform=None, *, home=None, environment=None):
    platform = platform or sys.platform
    implementations = {'linux': LinuxApplicationPaths, 'win32': WindowsApplicationPaths, 'darwin': MacOSApplicationPaths}
    if platform not in implementations:
        raise ContractError('UNSUPPORTED_PLATFORM', 'Supported desktop platforms are Linux, Windows and macOS')
    environment = dict(os.environ if environment is None else environment)
    home = Path.home() if home is None else Path(home)
    return implementations[platform](home, environment)
