"""Lifecycle journal and receipt observations remain outside movable project databases."""
from contextlib import contextmanager,closing
from pathlib import Path
import sqlite3
import os
import stat

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from .project_store import encode

RECYCLE = 'urn:opendirector:contracts:v1:recycle#/$defs/'
APPLICATION_ID = 0x4D555352


class ProjectRecycleStore:
    def __init__(self, projects):
        self.projects = projects
        self.root, self.catalog, self.files = projects.root, projects.registry.catalog, projects.files
        self.directory, self.archive = self.root / '.lifecycle', self.root / '.trash'
        self.path = self.directory / 'operations.sqlite3'
        self._check_paths()
        if self.path.exists():
            with self.connection():pass

    def _check_paths(self):
        for path in [self.root, self.directory, self.archive]:
            if path.is_symlink(): raise ContractError('INVALID_RECYCLE_PATH',str(path))
        if self.path.is_symlink(): raise ContractError('INVALID_RECYCLE_PATH',str(self.path))

    def _initialize(self):
        self._check_paths()
        for path in [self.root,self.directory,self.archive]:self.files.directory(path)
        with self.files.lock(self.directory / 'initialize.lock'):
            with self.connection(initialize=True) as connection:
                if connection.execute('PRAGMA application_id').fetchone()[0]==0:
                    if connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchone():
                        raise ContractError('UNSUPPORTED_RECYCLE_FORMAT','Unrecognized lifecycle database')
                    connection.execute('BEGIN IMMEDIATE')
                    connection.execute('CREATE TABLE operations(project_id TEXT NOT NULL,operation_id TEXT NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(project_id,operation_id))')
                    connection.execute('CREATE TABLE entries(entry_id TEXT PRIMARY KEY,project_id TEXT NOT NULL,payload TEXT NOT NULL)')
                    connection.execute('CREATE TABLE observations(project_id TEXT NOT NULL,operation_id TEXT NOT NULL,fingerprint TEXT NOT NULL,PRIMARY KEY(project_id,operation_id))')
                    connection.execute(f'PRAGMA application_id={APPLICATION_ID}')
                    connection.execute('PRAGMA user_version=1')
                if connection.execute('PRAGMA user_version').fetchone()[0]==1:
                    connection.execute('BEGIN IMMEDIATE') if not connection.in_transaction else None
                    connection.execute('CREATE TABLE empty_batches(operation_id TEXT PRIMARY KEY,payload TEXT NOT NULL)')
                    connection.execute('CREATE TABLE purged_projects(project_id TEXT PRIMARY KEY,payload TEXT NOT NULL)')
                    connection.execute('PRAGMA user_version=2')
            self.files.sync_directory(self.directory)

    @contextmanager
    def connection(self,initialize=False):
        self._check_paths()
        connection=sqlite3.connect(self.path if initialize else self.path.absolute().as_uri()+'?mode=rw',uri=not initialize,timeout=5)
        try:
            connection.execute('PRAGMA synchronous=FULL')
            identity=connection.execute('PRAGMA application_id').fetchone()[0]
            version=connection.execute('PRAGMA user_version').fetchone()[0]
            if not (initialize and identity==version==0) and (identity!=APPLICATION_ID or version not in {1,2}):
                raise ContractError('UNSUPPORTED_RECYCLE_FORMAT','Preserve the lifecycle database and use a compatible version')
            with connection: yield connection
        finally: connection.close()

    @contextmanager
    def lock(self):
        self._initialize()
        with self.files.lock(self.directory / 'operations.lock'): yield

    def operation(self,project_id,operation_id):
        self._check_paths()
        if not self.path.exists():return None
        with self.connection() as connection:
            row=connection.execute('SELECT payload FROM operations WHERE project_id=? AND operation_id=?',(project_id,operation_id)).fetchone()
        if not row:return None
        value=self.catalog.validate(RECYCLE+'OperationRecord',loads(row[0]))
        request,receipt=value['request'],value['receipt']
        if (request['projectId']!=project_id or request['operationId']!=operation_id or
            request['command'] not in {'project.trash','project.restore'} or
            (value['stage']=='done') != (receipt is not None) or receipt is not None and
            (receipt['projectId']!=project_id or receipt['operationId']!=operation_id or receipt['command']!=request['command'])):
            raise ContractError('RECYCLE_INTEGRITY_FAILED','Lifecycle operation identity mismatch')
        return value

    def save(self,operation,entry=None):
        self.catalog.validate(RECYCLE+'OperationRecord',operation)
        if entry:self.catalog.validate(RECYCLE+'EntryRecord',entry)
        if not self.path.exists():self._initialize()
        with self.connection() as connection:
            connection.execute('INSERT OR REPLACE INTO operations VALUES(?,?,?)',
                (operation['request']['projectId'],operation['request']['operationId'],encode(operation)))
            if entry:connection.execute('INSERT OR REPLACE INTO entries VALUES(?,?,?)',
                (entry['trashId'],entry['project']['id'],encode(entry)))

    def entries(self):
        self._check_paths()
        if not self.path.exists():return []
        with self.connection() as connection:
            rows=connection.execute('SELECT entry_id,project_id,payload FROM entries ORDER BY entry_id').fetchall()
        result=[]
        for identity,project_id,raw in rows:
            value=self.catalog.validate(RECYCLE+'EntryRecord',loads(raw))
            if value['trashId']!=identity or value['project']['id']!=project_id:
                raise ContractError('RECYCLE_INTEGRITY_FAILED','Recycle entry identity mismatch')
            result.append(value)
        return result

    def entry(self,identity):
        self.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',identity)
        return next((e for e in self.entries() if e['trashId']==identity),None)

    def pending(self):
        self._check_paths()
        if not self.path.exists():return []
        with self.connection() as connection:
            rows=connection.execute('SELECT project_id,operation_id FROM operations').fetchall()
        return [value for p,o in rows if (value:=self.operation(p,o))['stage']=='prepared']

    def archive_directory(self,identity):
        self.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',identity)
        path=self.archive / identity
        if self.archive.is_symlink() or path.is_symlink():raise ContractError('INVALID_RECYCLE_PATH',str(path))
        return path

    def move(self,source:Path,destination:Path):
        if source.is_symlink() or destination.is_symlink():raise ContractError('INVALID_RECYCLE_PATH','Project move cannot follow symbolic links')
        if not source.is_dir():raise ContractError('RECYCLE_SOURCE_MISSING','Original project directory is missing')
        if destination.exists():raise ContractError('PROJECT_ALREADY_EXISTS','Destination exists; no files were overwritten')
        self.files.publish(source,destination)
        self.files.sync_directory(source.parent)

    def observe(self,project_id,operation_id,fingerprint):
        if not self.path.exists():self._initialize()
        with self.connection() as connection:
            return bool(connection.execute('INSERT OR IGNORE INTO observations VALUES(?,?,?)',(project_id,operation_id,fingerprint)).rowcount)

    def acknowledge(self,project_id,operation_id):
        self._check_paths()
        if not self.path.exists():return
        with self.connection() as connection:
            connection.execute('DELETE FROM observations WHERE project_id=? AND operation_id=?',(project_id,operation_id))

    def unconfirmed(self,project_id):
        self._check_paths()
        if not self.path.exists():return []
        with self.connection() as connection:
            return [r[0] for r in connection.execute('SELECT operation_id FROM observations WHERE project_id=? ORDER BY operation_id',(project_id,))]

    def empty_records(self):
        if not self.path.exists():return []
        with self.connection() as connection:
            if connection.execute('PRAGMA user_version').fetchone()[0]<2:return []
            rows=connection.execute('SELECT operation_id,payload FROM empty_batches ORDER BY operation_id').fetchall()
        result=[]
        for identity,raw in rows:
            value=self.catalog.validate(RECYCLE+'EmptyRecord',loads(raw))
            from ..modules.projects.empty_recycle import empty_fingerprint
            if value['request']['operationId']!=identity or value['batch']['operationId']!=identity:
                raise ContractError('RECYCLE_INTEGRITY_FAILED','清理批次身份不匹配。')
            targets=[(i['trashId'],i['projectId']) for i in value['request']['items']]
            items=[(i['trashId'],i['projectId']) for i in value['batch']['items']]
            if targets!=items or value['requestFingerprint']!=empty_fingerprint(value['request']):
                raise ContractError('RECYCLE_INTEGRITY_FAILED','清理批次范围或指纹不匹配。')
            result.append(value)
        return result

    def empty_record(self,identity):
        self.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',identity)
        return next((r for r in self.empty_records() if r['request']['operationId']==identity),None)

    def purge_claim(self,identity):
        if not self.path.exists():return None
        with self.connection() as connection:
            if connection.execute('PRAGMA user_version').fetchone()[0]<2:return None
            row=connection.execute('SELECT payload FROM purged_projects WHERE project_id=?',(identity,)).fetchone()
        if not row:return None
        value=loads(row[0])
        if value.get('projectId')!=identity or value.get('status') not in {'purging','purged'}:
            raise ContractError('RECYCLE_INTEGRITY_FAILED','永久删除记录身份不匹配。')
        for key in ['projectId','trashId','operationId']:
            self.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',value.get(key))
        if value['status']=='purging':
            signature=value.get('directoryIdentity')
            if not isinstance(signature,list) or len(signature)!=2 or any(not isinstance(n,str) or not n.isdecimal() for n in signature):
                raise ContractError('RECYCLE_INTEGRITY_FAILED','清理目录身份记录无效。')
        return value

    def save_empty(self,record,claims=(),entries=()):
        self.catalog.validate(RECYCLE+'EmptyRecord',record)
        with self.connection() as connection:
            connection.execute('INSERT OR REPLACE INTO empty_batches VALUES(?,?)',
                (record['request']['operationId'],encode(record)))
            for claim in claims:
                connection.execute('INSERT OR REPLACE INTO purged_projects VALUES(?,?)',(claim['projectId'],encode(claim)))
                if claim['status']=='purged':
                    # Ordinary history lives in the removed project database. Old
                    # lifecycle receipts are no longer exposed for this identity.
                    for table in ['entries','operations','observations']:
                        connection.execute('DELETE FROM '+table+' WHERE project_id=?',(claim['projectId'],))
            for entry in entries:
                self.catalog.validate(RECYCLE+'EntryRecord',entry)
                connection.execute('INSERT OR REPLACE INTO entries VALUES(?,?,?)',
                    (entry['trashId'],entry['project']['id'],encode(entry)))

    def finish_purge(self,record,identity):
        claim=self.purge_claim(identity)
        if not claim or claim['operationId']!=record['request']['operationId']:
            raise ContractError('RECYCLE_INTEGRITY_FAILED','永久删除记录归属不符。')
        terminal={k:claim[k] for k in ['projectId','trashId','operationId']}
        terminal.update(status='purged',purgedAt=record['batch']['updatedAt'])
        self.save_empty(record,claims=[terminal])

    def archive_identity(self,entry):
        """Read only the registered project header before authorizing removal."""
        from .project_store import connect,APPLICATION_ID as PROJECT_APPLICATION
        path=self.archive_directory(entry['trashId']);database=path/'project.sqlite3'
        if not path.is_dir() or database.is_symlink() or not database.is_file():
            raise ContractError('RECYCLE_SOURCE_MISSING','回收工程目录或数据库缺失，未开始清理。')
        try:
            with closing(connect(database,readonly=True)) as connection:
                if connection.execute('PRAGMA application_id').fetchone()[0]!=PROJECT_APPLICATION:
                    raise ContractError('RECYCLE_INTEGRITY_FAILED','回收工程数据库身份无效。')
                row=connection.execute('SELECT payload FROM project_header WHERE singleton=1').fetchone()
                project=self.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Project',loads(row[0])) if row else None
                if project!=entry['project']:
                    raise ContractError('TRASH_ENTRY_UNAVAILABLE','回收工程身份或版本已变化，未开始清理。')
        except sqlite3.DatabaseError as error:
            raise ContractError('RECYCLE_INTEGRITY_FAILED','回收工程数据库不可读取，记录已保留。') from error
        info=path.stat(follow_symlinks=False)
        return [str(info.st_dev),str(info.st_ino)]

    def remove_archive(self,identity,signature,stop):
        """Remove an owned directory through anchored, no-follow descriptors."""
        self.archive_directory(identity)  # Validate IDs and parent paths first.
        if hasattr(self.files, 'remove_tree'):
            return self.files.remove_tree(self.archive, identity, signature, stop)
        flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
        def checkpoint():
            if stop.is_set():raise ContractError('RECYCLE_CLEANUP_STOPPED','清理已暂停，将在工作台重启后继续。')
        def visit(fd,remove):
            for item in os.listdir(fd):
                checkpoint();info=os.stat(item,dir_fd=fd,follow_symlinks=False)
                if stat.S_ISLNK(info.st_mode) or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                    raise ContractError('INVALID_RECYCLE_PATH','回收目录中存在符号链接或异常文件，清理待处理。')
                if stat.S_ISDIR(info.st_mode):
                    child=os.open(item,flags,dir_fd=fd)
                    try:
                        opened=os.fstat(child)
                        if (info.st_dev,info.st_ino)!=(opened.st_dev,opened.st_ino):
                            raise ContractError('INVALID_RECYCLE_PATH','清理期间目录身份变化。')
                        visit(child,remove)
                    finally:os.close(child)
                    now=os.stat(item,dir_fd=fd,follow_symlinks=False)
                    if (info.st_dev,info.st_ino)!=(now.st_dev,now.st_ino):
                        raise ContractError('INVALID_RECYCLE_PATH','清理期间目录身份变化。')
                    if remove:os.rmdir(item,dir_fd=fd)
                elif remove:os.unlink(item,dir_fd=fd)
            if remove:os.fsync(fd)
        parent=os.open(self.archive,flags)
        try:
            checkpoint()
            try:info=os.stat(identity,dir_fd=parent,follow_symlinks=False)
            except FileNotFoundError:
                os.fsync(parent);return  # Removal completed before its final journal write.
            if [str(info.st_dev),str(info.st_ino)]!=signature or not stat.S_ISDIR(info.st_mode):
                raise ContractError('INVALID_RECYCLE_PATH','回收目录身份变化，未删除替代目录。')
            fd=os.open(identity,flags,dir_fd=parent)
            try:
                opened=os.fstat(fd)
                if [str(opened.st_dev),str(opened.st_ino)]!=signature:raise ContractError('INVALID_RECYCLE_PATH','回收目录身份变化。')
                visit(fd,False)  # Reject nested links before removing any file.
                visit(fd,True)
            finally:os.close(fd)
            now=os.stat(identity,dir_fd=parent,follow_symlinks=False)
            if [str(now.st_dev),str(now.st_ino)]!=signature:raise ContractError('INVALID_RECYCLE_PATH','回收目录身份变化。')
            checkpoint();os.rmdir(identity,dir_fd=parent);os.fsync(parent)
        finally:os.close(parent)
