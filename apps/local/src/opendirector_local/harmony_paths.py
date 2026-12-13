"""Explicit Harmony sandbox paths shared by the host and its connection launcher."""
from pathlib import Path
from opendirector_contracts import ContractError
from opendirector_connection.paths import ApplicationPaths


class HarmonyApplicationPaths:
    platform = 'harmonyos'

    def __init__(self, files_dir, cache_dir):
        roots = [Path(files_dir), Path(cache_dir)]
        for path in roots:
            if not path.is_absolute() or '..' in path.parts or path.resolve() != path or not path.is_dir():
                raise ContractError('INVALID_RUNTIME_PATH', 'Use existing application-owned absolute sandbox roots')
        self.files, self.cache = roots

    def application_paths(self):
        base = self.files / 'opendirector'
        return ApplicationPaths(data=base, config=base/'config', cache=self.cache/'opendirector',
                                runtime=base/'runtime', projects=base/'projects')
