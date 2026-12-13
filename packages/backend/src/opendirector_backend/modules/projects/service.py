"""Local lifecycle and storage access. Public writes use the command dispatcher."""
from datetime import datetime,timezone
from functools import wraps
from threading import RLock
from uuid import uuid4

from opendirector_contracts import ContractError
from .ports import ProjectStore,ProjectSession


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00','Z')


def session_access(method):
    @wraps(method)
    def synchronized(self, *args, **kwargs):
        with self._mutex:
            return method(self, *args, **kwargs)
    return synchronized


class ProjectService:
    def __init__(self,store:ProjectStore):
        self.store=store
        self._sessions:dict[str,ProjectSession]={}
        self._mutex=RLock()
        self.on_open=None
        self.on_close=None
        self.before_open=None
        self.take_prepared=None

    def require_active(self,project_id):
        if self.store.availability_guard:self.store.availability_guard(project_id)

    def create(self,name:str) -> dict:
        self.store.registry.catalog.validate('urn:opendirector:contracts:v1:project-operations#/$defs/CreateProjectInput',{'name':name})
        if not name.strip():raise ContractError('INVALID_PROJECT_NAME','Project name must not be blank')
        now=utc_now()
        project={'id':str(uuid4()),'schemaVersion':1,'revision':1,'name':name,'createdAt':now,'updatedAt':now}
        self.store.create(project)
        return project

    def list_projects(self) -> dict:
        return self.store.list_projects()

    def read_records(self, project_id, collection):
        self.require_active(project_id)
        return self.store.inspect_records(project_id, collection)

    def open(self,project_id:str) -> ProjectSession:
        self.require_active(project_id)
        self.store.registry.catalog.validate('urn:opendirector:contracts:v1:project-operations#/$defs/ProjectIdentityInput',{'projectId':project_id})
        with self._mutex:
            if project_id in self._sessions:return self._sessions[project_id]
        # Idle preparation owns no service lock. Join/promote that work before
        # taking the existing publication lock, so other projects remain usable.
        if self.before_open:self.before_open(project_id)
        with self._mutex:
            prepared=self.take_prepared(project_id) if self.take_prepared else None
            try:self.require_active(project_id)
            except BaseException:
                if prepared:prepared.close()
                raise
            if project_id in self._sessions:
                if prepared:prepared.close()
                return self._sessions[project_id]
            if project_id not in self._sessions:
                if prepared is not None:
                    try:session=self.store.adopt_prepared(project_id,prepared)
                    except (ContractError,OSError):session=self.store.open(project_id)
                else:session=self.store.open(project_id)
                self._sessions[project_id]=session
                try:
                    if self.on_open:self.on_open(project_id,session)
                except BaseException:
                    session.close();self._sessions.pop(project_id,None)
                    raise
            return self._sessions[project_id]

    def evict(self,project_id):
        """Drop only an idle cache entry; explicit close retains its own semantics."""
        if not self._mutex.acquire(blocking=False):return False
        try:
            session=self._sessions.get(project_id)
            if session is None:return True
            if not session.mutex.acquire(blocking=False):return False
            try:
                if session.active:return False
                session.close();self._sessions.pop(project_id,None)
                return True
            finally:session.mutex.release()
        finally:self._mutex.release()

    def cached_states(self,identities):
        if not self._mutex.acquire(blocking=False):return {}
        try:return {pid:getattr(session,'_validated',None) for pid,session in self._sessions.items() if pid in identities}
        finally:self._mutex.release()

    @session_access
    def read(self,project_id:str) -> dict:
        self.require_active(project_id)
        if project_id in self._sessions:return self._sessions[project_id].snapshot()
        return self.store.inspect(project_id)

    @session_access
    def changes(self, project_id: str, after: int, limit: int = 128) -> dict:
        self.require_active(project_id)
        if project_id in self._sessions:
            return self._sessions[project_id].change_batch(after, limit)
        return self.store.change_batch(project_id, after, limit)

    @session_access
    def rename(self,project_id:str,name:str,expected_revision:int) -> dict:
        self.store.registry.catalog.validate('urn:opendirector:contracts:v1:project-operations#/$defs/RenameProjectInput',
            {'projectId':project_id,'name':name,'expectedRevision':expected_revision})
        was_open=project_id in self._sessions
        session=self.open(project_id)
        try:
            with session.transaction() as transaction:
                result=transaction.rename(name,expected_revision)
            return result
        finally:
            if not was_open:self.close(project_id)

    @session_access
    def close(self,project_id:str) -> None:
        session=self._sessions.get(project_id)
        if session is not None:
            session.close();self._sessions.pop(project_id,None)
            if self.on_close:self.on_close(project_id)

    def open_ids(self):
        # Snapshot for diagnostics; lifecycle admission prevents concurrent close/write.
        return sorted(tuple(self._sessions))

    @session_access
    def close_all(self) -> None:
        for identity in list(self._sessions):self.close(identity)
