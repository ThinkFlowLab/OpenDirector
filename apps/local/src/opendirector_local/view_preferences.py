"""Device view preferences survive browser origin changes; never part of project content."""
from threading import RLock

from opendirector_contracts import ContractError
from opendirector_connection.discovery import data_key,read_private_json
from .lifecycle import HOST
from .platform import LinuxHostPlatform


class ProjectViewPreferences:
    def __init__(self,runtime,platform=None):
        self.runtime=runtime
        self.platform=platform or runtime.platform_services.host
        paths=runtime.paths.application_paths()
        self.directory=paths.config/'hosts'/data_key(paths)/'project-views'
        self.catalog=runtime.nodes.catalog
        self.mutex=RLock()

    def _path(self,identity):
        self.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',identity)
        self.runtime.projects.require_active(identity)
        if not (self.runtime.projects.store.directory(identity)/'project.sqlite3').is_file():
            raise ContractError('PROJECT_NOT_FOUND',identity)
        return self.directory/(identity+'.json')

    def _load(self,path,identity):
        if not path.exists() and not path.is_symlink():return None
        value=self.catalog.validate(HOST+'ProjectViewRecord',read_private_json(path))
        if value['projectId']!=identity:raise ContractError('VIEW_STATE_ID_MISMATCH','Device preference identity mismatch')
        return value['viewport']

    def read(self,identity):
        with self.mutex:
            viewport=self._load(self._path(identity),identity)
            return self.catalog.validate(HOST+'ProjectView',{'contractVersion':1,'projectId':identity,'viewport':viewport})

    def save(self,identity,value):
        self.catalog.validate(HOST+'ProjectViewInput',value)
        with self.mutex:
            path=self._path(identity)
            self._load(path,identity)  # Preserve unsupported or damaged preference files.
            self.platform.write_private(path,{'version':1,'projectId':identity,'viewport':value['viewport']})
            return self.read(identity)
