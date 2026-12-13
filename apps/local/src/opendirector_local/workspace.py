"""Canvas selection is device state; project writes still use the shared command kernel."""
from threading import RLock
from uuid import uuid4

from opendirector_contracts import ContractError
from opendirector_backend.kernel.commands import creation_project_id

HOST = 'urn:opendirector:contracts:v1:host#/$defs/'


class WorkspaceSelection:
    def __init__(self, runtime, controller):
        self.runtime, self.controller = runtime, controller
        self.mutex = RLock()

    def describe(self):
        with self.mutex:
            listing = self.runtime.projects.list_projects()
            paths = self.runtime.paths.application_paths()
            root = self.runtime.projects.store.root
            legacy = paths.data / 'projects'
            has_legacy = legacy.resolve() != root.resolve() and legacy.is_dir() and any(
                entry.is_dir() and not entry.name.startswith('.') for entry in legacy.iterdir())
            recent = self.controller.recent_project_ids
            available = {p['id'] for p in listing['projects']}
            projects = sorted(listing['projects'], key=lambda p: (p['updatedAt'], p['id']), reverse=True)
            projects.sort(key=lambda p: recent.index(p['id']) if p['id'] in recent else len(recent))
            value = {'contractVersion': 1, 'projectsRoot': str(root),
                'legacyProjectsRoot': str(legacy) if has_legacy else None,
                'projectId': self.controller.last_project_id if self.controller.last_project_id in available else None,
                'recentProjectIds': [i for i in recent if i in available],
                'pendingStartProjectIds': sorted(self.controller.pending_start_project_ids & available),
                'projects': projects, 'issues': listing['issues']}
            return self.runtime.nodes.catalog.validate(HOST + 'WorkspaceInfo', value)

    def enter(self, value, *, force_default=False):
        self.runtime.nodes.catalog.validate(HOST + 'WorkspaceEnterInput', value)
        with self.mutex:
            root = self.runtime.projects.store.root
            root.mkdir(parents=True, exist_ok=True)
            # A simultaneous first visit, even from another local process, cannot create a second default.
            with self.runtime.projects.store.files.lock(root / '.selection.lock'):
                info = self.describe()
                identity = value['projectId']
                if identity is None:
                    identity = info['projectId'] or (info['projects'][0]['id'] if info['projects'] else None)
                    if identity is None and (force_default or not info['issues'] and info['legacyProjectsRoot'] is None):
                        operation_id = str(uuid4())
                        identity = creation_project_id(operation_id)
                        previous = set(self.controller.pending_start_project_ids)
                        self.controller.pending_start_project_ids = (previous & {p['id'] for p in info['projects']}) | {identity}
                        # Persist the presentation intent before creation. A lost reply or
                        # restart must not turn the default into an unmarked existing project.
                        try:
                            self.controller._save_workspace()
                        except BaseException:
                            self.controller.pending_start_project_ids = previous
                            raise
                        receipt = self.runtime.commands.submit({'contractVersion': 1, 'projectId': None,
                            'operationId': operation_id, 'command': 'project.create', 'expectedVersions': [],
                            'payload': {'name': '未命名画布'}}, origin='system')
                        identity = receipt['projectId']
                if identity is None:
                    return {'contractVersion': 1, 'workspace': info, 'state': None}
                if identity not in {p['id'] for p in self.describe()['projects']}:
                    raise ContractError('PROJECT_NOT_FOUND', identity)
                self.controller.open_project(identity,explicit=False)
                state = self.runtime.projects.read(identity)
                old_last, old_recent = self.controller.last_project_id, list(self.controller.recent_project_ids)
                self.controller.last_project_id = identity
                self.controller.recent_project_ids = [identity, *[i for i in old_recent if i != identity]]
                try:
                    self.controller._save_workspace()
                except BaseException:
                    self.controller.last_project_id, self.controller.recent_project_ids = old_last, old_recent
                    raise
                self.controller.loading.selected(identity)
                result = {'contractVersion': 1, 'workspace': self.describe(), 'state': state}
                return self.runtime.projects.store.registry.catalog.validate(HOST + 'WorkspaceEntered', result)

    def complete_start(self, value):
        self.runtime.nodes.catalog.validate(HOST + 'WorkspaceStartCompleteInput', value)
        with self.mutex:
            identity = value['projectId']
            if identity in self.controller.pending_start_project_ids:
                self.controller.pending_start_project_ids.remove(identity)
                try:
                    self.controller._save_workspace()
                except BaseException:
                    self.controller.pending_start_project_ids.add(identity)
                    raise
            return self.describe()

    def after_trash(self,project_id):
        if self.controller.last_project_id==project_id or not self.describe()['projects']:
            self.enter({'contractVersion':1,'projectId':None},force_default=True)
