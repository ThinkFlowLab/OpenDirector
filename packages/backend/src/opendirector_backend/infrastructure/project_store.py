"""Per-project SQLite repository. Business record schemas belong to the registry."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from copy import deepcopy
from dataclasses import dataclass
import json
import re
from pathlib import Path
import shutil
import sqlite3
import tempfile
from threading import RLock
from typing import Callable
from uuid import uuid4

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from ..modules.projects.records import StorageRegistry
from ..modules.projects.service import utc_now
from .files.projects import ProjectFiles

PROJECT = 'urn:opendirector:contracts:v1:core#/$defs/Project'
IDENTITY = 'urn:opendirector:contracts:v1:project-operations#/$defs/ProjectIdentityInput'
APPLICATION_ID = 0x4D555345
COMMANDS = 'urn:opendirector:contracts:v1:commands#/$defs/'


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def field_value(record,path):
    for part in path.split('.'):
        if not isinstance(record,dict):return None
        record=record.get(part)
    return record


def table(name):
    # Names are validated by CollectionDefinition; quoting still prevents SQL injection.
    return '"records_' + name.replace('"', '""') + '"'


def connect(path, readonly=False):
    connection = sqlite3.connect(path.resolve().as_uri() + ('?mode=ro' if readonly else '?mode=rw'),
                                 uri=True, isolation_level=None, timeout=5, check_same_thread=False)
    connection.execute('PRAGMA foreign_keys=ON')
    return connection


@dataclass(frozen=True)
class Migration:
    source: int
    target: int
    apply: Callable[[sqlite3.Connection], None]


def command_ledger_migration(connection):
    connection.execute('CREATE TABLE operations (operation_id TEXT PRIMARY KEY, request_fingerprint TEXT NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)))')
    connection.execute('CREATE TABLE change_sets (cursor INTEGER PRIMARY KEY, operation_id TEXT NOT NULL UNIQUE REFERENCES operations(operation_id), payload TEXT NOT NULL CHECK(json_valid(payload)))')


class SQLiteProjectStore:
    def __init__(self, root: Path, registry: StorageRegistry, files: ProjectFiles,
                 *, target_version=9, migrations=None, change_retention=1000):
        self.root, self.registry, self.files = Path(root), registry, files
        self.archive_resolver = None
        self.availability_guard = None
        self.terminal_guard = None
        self.commit_listeners = []
        self.target_version = target_version
        if not isinstance(change_retention, int) or isinstance(change_retention, bool) or change_retention < 1:
            raise ValueError('Change notification retention must be positive')
        self.change_retention = change_retention
        if migrations is None:
            from .node_migration import migrate_nodes
            from .node_layout_migration import migrate_node_layout
            from .timeline_layout_migration import migrate_timeline_layout
            from .media_layout_migration import migrate_media_layout
            from .motion_layout_migration import migrate_motion_layout
            from .motion_working_migration import migrate_motion_working
            migrations=(Migration(1,2,command_ledger_migration),
                        Migration(2,3,lambda connection:migrate_nodes(connection,self.registry,encode,table)),
                        Migration(3,4,lambda connection:migrate_node_layout(connection,self.registry,encode,table)),
                        Migration(4,5,lambda connection:migrate_timeline_layout(connection,self.registry,encode,table)),
                        Migration(5,6,lambda connection:migrate_timeline_layout(connection,self.registry,encode,table)),
                        Migration(6,7,lambda connection:migrate_media_layout(connection,self.registry,encode,table)),
                        Migration(7,8,lambda connection:migrate_motion_layout(connection,self.registry,encode,table)),
                        Migration(8,9,lambda connection:migrate_motion_working(connection,self.registry,encode,table)))
        self.migrations = {m.source: m for m in migrations}
        if len(self.migrations) != len(migrations) or target_version < 1:
            raise ValueError('Invalid migration registry')

    def directory(self, project_id):
        self.registry.catalog.validate(IDENTITY, {'projectId': project_id})
        if self.terminal_guard:self.terminal_guard(project_id)
        directory = self.root / project_id
        if directory.is_symlink():
            raise ContractError('INVALID_PROJECT_PATH', project_id)
        return directory

    def _database(self, project_id):
        path = self.directory(project_id) / 'project.sqlite3'
        if path.is_symlink() or not path.is_file():
            raise ContractError('PROJECT_NOT_FOUND', project_id)
        return path

    def create(self, project, initialize=None):
        if self.availability_guard: self.availability_guard(project['id'])
        self.registry.catalog.validate(PROJECT, project)
        state = self.registry.empty(project)
        self.registry.validate(state)
        self.files.directory(self.root)
        with self.files.lock(self.root / '.projects.lock'):
            destination = self.directory(project['id'])
            if destination.exists():
                raise ContractError('PROJECT_ALREADY_EXISTS', project['id'])
            staging = Path(tempfile.mkdtemp(prefix='.creating-', dir=self.root))
            try:
                connection = sqlite3.connect(staging / 'project.sqlite3', isolation_level=None)
                try:
                    connection.execute('PRAGMA foreign_keys=ON')
                    connection.execute('PRAGMA synchronous=FULL')
                    connection.execute('BEGIN IMMEDIATE')
                    connection.execute('CREATE TABLE project_header (singleton INTEGER PRIMARY KEY CHECK(singleton=1), payload TEXT NOT NULL CHECK(json_valid(payload)), change_cursor INTEGER NOT NULL CHECK(change_cursor>=0))')
                    connection.execute('INSERT INTO project_header VALUES(1,?,0)', (encode(project),))
                    connection.execute('CREATE TABLE collection_manifest (name TEXT PRIMARY KEY, definition TEXT NOT NULL CHECK(json_valid(definition)))')
                    connection.execute('CREATE TABLE record_identities (id TEXT PRIMARY KEY, collection TEXT NOT NULL, last_revision INTEGER, deleted INTEGER NOT NULL CHECK(deleted IN (0,1)), highest_counters TEXT NOT NULL CHECK(json_valid(highest_counters)))')
                    connection.execute('CREATE TABLE record_dependencies (source_collection TEXT NOT NULL, source_id TEXT NOT NULL, field TEXT NOT NULL, target_collection TEXT NOT NULL, target_id TEXT NOT NULL, required INTEGER NOT NULL, usage TEXT NOT NULL)')
                    connection.execute('CREATE INDEX dependencies_target ON record_dependencies(target_collection,target_id)')
                    for definition in self.registry.definitions():
                        self._create_collection(connection, definition)
                    connection.execute(f'PRAGMA application_id={APPLICATION_ID}')
                    connection.execute('PRAGMA user_version=1')
                    connection.execute('COMMIT')
                    if self.target_version != 1:
                        self._migrate(connection, staging / 'project.sqlite3', backup=False,project_id=project['id'])
                    if initialize is not None:
                        owner = nullcontext()
                        owner.__enter__()
                        staged_session = SQLiteProjectSession(self, project['id'], connection, owner)
                        try:
                            initialize(staged_session)
                        finally:
                            staged_session.close()
                finally:
                    connection.close()
                self.files.publish(staging, destination)
            finally:
                if staging.exists():
                    shutil.rmtree(staging)

    def _create_collection(self, connection, definition):
        connection.execute(f'CREATE TABLE {table(definition["collection"])} (id TEXT PRIMARY KEY REFERENCES record_identities(id), revision INTEGER, payload TEXT NOT NULL CHECK(json_valid(payload)))')
        connection.execute('INSERT INTO collection_manifest VALUES(?,?)',
                           (definition['collection'], encode(definition)))

    def _header_check(self, connection):
        if connection.execute('PRAGMA application_id').fetchone()[0] != APPLICATION_ID:
            raise ContractError('INVALID_PROJECT_DATABASE', 'Unrecognized database')
        version = connection.execute('PRAGMA user_version').fetchone()[0]
        if version < 1 or version > self.target_version:
            raise ContractError('UNSUPPORTED_STORAGE_VERSION', str(version))
        return version

    def _read(self, connection, project_id, *, verified_state=None, checkpoint=None):
        if checkpoint:checkpoint()
        version = self._header_check(connection)
        if version != self.target_version:
            raise ContractError('PROJECT_MIGRATION_REQUIRED', str(version))
        header = connection.execute('SELECT payload,change_cursor FROM project_header WHERE singleton=1').fetchone()
        if header is None:
            raise ContractError('PROJECT_INTEGRITY_FAILED', 'Project header is missing')
        project_json, cursor = header
        project = loads(project_json)
        self.registry.catalog.validate(PROJECT, project)
        if project['id'] != project_id:
            raise ContractError('PROJECT_ID_MISMATCH', project_id)
        state = self.registry.empty(project)
        state['changeCursor'] = cursor
        for name, raw in connection.execute('SELECT name,definition FROM collection_manifest'):
            expected = self.registry.definition(name)
            if loads(raw) != expected:
                raise ContractError('UNSUPPORTED_COLLECTION_VERSION', name)
            state[name] = []
            for identity, revision, raw_record in connection.execute(f'SELECT id,revision,payload FROM {table(name)} ORDER BY id'):
                if checkpoint:checkpoint()
                record = loads(raw_record)
                if not isinstance(record, dict) or record.get('id') != identity or record.get('revision') != revision:
                    raise ContractError('PROJECT_INTEGRITY_FAILED', name)
                state[name].append(record)
        # A transaction may supply its exact, already validated final contents.
        # Re-read SQL and check identities regardless; changed/raw SQL contents
        # cannot inherit an earlier proof merely by sharing a change counter.
        if verified_state is None or encode(state) != encode(verified_state):
            if checkpoint:self.registry.validate(state,checkpoint=checkpoint)
            else:self.registry.validate(state)
        identities = {r[0]: r[1:] for r in connection.execute('SELECT id,collection,last_revision,deleted FROM record_identities')}
        live = {r['id']: (d['collection'], r.get('revision'), 0) for d in self.registry.definitions() for r in state[d['collection']]}
        if any(identities.get(i) != value for i, value in live.items()) or any(not value[2] and i not in live for i, value in identities.items()):
            raise ContractError('PROJECT_INTEGRITY_FAILED', 'Record identity index disagrees with content')
        return state

    def prepare_open(self, project_id, checkpoint):
        """Park a fully validated, query-only connection without project ownership.

        The same connection's data_version invalidates its proof on adoption.
        No migration, recovery, write or ProjectService callback runs here.
        """
        checkpoint()
        connection=None
        try:
            connection=connect(self._database(project_id))
            connection.execute('PRAGMA query_only=ON')
            connection.execute('BEGIN')
            validated=self._read(connection,project_id,checkpoint=checkpoint)
            session=SQLiteProjectSession(self,project_id,connection,nullcontext(),validated)
            session.parked=True
            connection.execute('ROLLBACK')
            return session
        except BaseException as error:
            if connection is not None:connection.close()
            if isinstance(error,sqlite3.DatabaseError):
                raise ContractError('PROJECT_DATABASE_ERROR','Cannot prepare project database') from error
            raise

    def adopt_prepared(self, project_id, session):
        if session.store is not self or session.project_id!=project_id or not session.parked:
            raise ContractError('PROJECT_ID_MISMATCH',project_id)
        ownership=self.files.lock(self.directory(project_id)/'project.lock')
        try:
            ownership.__enter__()
        except BaseException:
            session.close();raise
        session.ownership=ownership
        try:
            session._check()
            session.connection.execute('PRAGMA query_only=OFF')
            session.connection.execute('PRAGMA synchronous=FULL')
            session.parked=False
            # Reuse only this connection's unchanged validated snapshot. Raw
            # SQL edits and database replacement retain their existing checks.
            session.snapshot()
            return session
        except BaseException as error:
            session.close()
            if isinstance(error,sqlite3.DatabaseError):
                raise ContractError('PROJECT_DATABASE_ERROR','Cannot adopt prepared project database') from error
            raise

    def _migrate(self, connection, path, *, backup=True,project_id=None):
        version = self._header_check(connection)
        if version == self.target_version:
            return
        row=connection.execute('SELECT payload FROM project_header WHERE singleton=1').fetchone()
        if row is None:raise ContractError('PROJECT_INTEGRITY_FAILED','Project header is missing')
        header=loads(row[0])
        self.registry.catalog.validate(PROJECT,header)
        if project_id is not None and header['id']!=project_id:
            raise ContractError('PROJECT_ID_MISMATCH',project_id)
        chain = []
        current = version
        while current != self.target_version:
            migration = self.migrations.get(current)
            if migration is None or not current < migration.target <= self.target_version:
                raise ContractError('PROJECT_MIGRATION_UNAVAILABLE', str(current))
            chain.append(migration)
            current = migration.target
        backup_path = path.parent / ('backup-v' + str(version) + '-' + str(uuid4()) + '.sqlite3')
        if backup:
            with sqlite3.connect(backup_path) as backup_connection:
                connection.backup(backup_connection)
            self.files.sync_directory(path.parent)
        connection.execute('BEGIN EXCLUSIVE')
        try:
            for migration in chain:
                # Do not use executescript: it implicitly commits an active transaction.
                connection.set_authorizer(lambda action, *_args: sqlite3.SQLITE_DENY if action in
                    (sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT, sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH)
                    else sqlite3.SQLITE_OK)
                try:
                    migration.apply(connection)
                finally:
                    connection.set_authorizer(None)
                if not connection.in_transaction:
                    raise RuntimeError('Migration ended its transaction')
                connection.execute(f'PRAGMA user_version={migration.target}')
            identity = loads(connection.execute('SELECT payload FROM project_header').fetchone()[0])['id']
            self._read(connection, identity)
            if connection.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ContractError('PROJECT_INTEGRITY_FAILED', identity)
            connection.execute('COMMIT')
        except BaseException as error:
            if connection.in_transaction:
                connection.execute('ROLLBACK')
            raise ContractError('PROJECT_MIGRATION_FAILED', f'Original preserved; backup: {backup_path.name}') from error

    def open(self, project_id):
        path = self._database(project_id)
        return self.open_directory(project_id,path.parent)

    def open_directory(self, project_id, directory):
        path = Path(directory) / 'project.sqlite3'
        if path.is_symlink() or not path.is_file():raise ContractError('PROJECT_NOT_FOUND',project_id)
        ownership = self.files.lock(path.parent / 'project.lock')
        ownership.__enter__()
        connection = None
        try:
            connection = connect(path)
            connection.execute('PRAGMA synchronous=FULL')
            self._migrate(connection, path,project_id=project_id)
            connection.execute('BEGIN')
            try:
                validated = self._read(connection, project_id)
                session=SQLiteProjectSession(self, project_id, connection, ownership, validated)
            finally:connection.execute('ROLLBACK')
            return session
        except BaseException as error:
            if connection is not None:
                connection.close()
            ownership.__exit__(None, None, None)
            if isinstance(error, sqlite3.DatabaseError):
                raise ContractError('PROJECT_DATABASE_ERROR', 'Cannot open project database') from error
            raise

    def inspect(self, project_id):
        try:
            connection = connect(self._database(project_id), readonly=True)
            try:
                connection.execute('BEGIN')
                return self._read(connection, project_id)
            finally:
                connection.close()
        except sqlite3.DatabaseError as error:
            raise ContractError('PROJECT_DATABASE_ERROR', 'Cannot read project database') from error

    def inspect_records(self, project_id, collection):
        """Validate one committed collection independently of unrelated records.

        This proves only its stored records and identities, never that the whole
        project can be executed or its dependencies resolved.
        """
        definition = self.registry.definition(collection)
        connection = connect(self._database(project_id), readonly=True)
        try:
            connection.execute('BEGIN')
            if self._header_check(connection) != self.target_version:
                raise ContractError('PROJECT_MIGRATION_REQUIRED', project_id)
            header = connection.execute('SELECT payload FROM project_header WHERE singleton=1').fetchone()
            if header is None:
                raise ContractError('PROJECT_INTEGRITY_FAILED', 'Project header is missing')
            project = self.registry.catalog.validate(PROJECT, loads(header[0]))
            if project['id'] != project_id:
                raise ContractError('PROJECT_ID_MISMATCH', project_id)
            manifest = connection.execute('SELECT definition FROM collection_manifest WHERE name=?', (collection,)).fetchone()
            if manifest is None or loads(manifest[0]) != definition:
                raise ContractError('UNSUPPORTED_COLLECTION_VERSION', collection)
            records = []
            for identity, revision, raw in connection.execute(f'SELECT id,revision,payload FROM {table(collection)} ORDER BY id'):
                record = loads(raw)
                self.registry.validate_record(collection, record)
                if record.get('id') != identity or record.get('revision') != revision or record.get('projectId') != project_id:
                    raise ContractError('PROJECT_INTEGRITY_FAILED', collection)
                records.append(record)
            indexed = {row[0]: row[1:] for row in connection.execute(
                'SELECT id,last_revision,deleted FROM record_identities WHERE collection=?', (collection,))}
            live = {row['id']: (row.get('revision'), 0) for row in records}
            if any(indexed.get(key) != value for key, value in live.items()) or any(not value[1] and key not in live for key, value in indexed.items()):
                raise ContractError('PROJECT_INTEGRITY_FAILED', 'Record identity index disagrees with content')
            return records
        except sqlite3.DatabaseError as error:
            raise ContractError('PROJECT_DATABASE_ERROR', 'Cannot read project collection') from error
        finally:
            connection.close()

    def list_projects(self):
        projects, issues = [], []
        if self.root.exists():
            for directory in sorted(self.root.iterdir()):
                if directory.name.startswith('.') or not directory.is_dir():
                    continue
                try:
                    if self.availability_guard:self.availability_guard(directory.name)
                    try:projects.append(self.summary(directory.name))
                    except ContractError as error:
                        if error.code!='PROJECT_MIGRATION_REQUIRED':raise
                        # Listing stays read-only. Explicit opening performs the backed-up migration.
                        connection=connect(self._database(directory.name),readonly=True)
                        try:
                            current=self._header_check(connection)
                            while current!=self.target_version:
                                step=self.migrations.get(current)
                                if step is None or not current<step.target<=self.target_version:
                                    raise ContractError('PROJECT_MIGRATION_UNAVAILABLE',str(current))
                                current=step.target
                            row=connection.execute('SELECT payload FROM project_header WHERE singleton=1').fetchone()
                            if row is None:raise ContractError('PROJECT_INTEGRITY_FAILED','Project header is missing')
                            project=loads(row[0])
                            self.registry.catalog.validate(PROJECT,project)
                            if project['id']!=directory.name:raise ContractError('PROJECT_ID_MISMATCH',directory.name)
                            projects.append(project)
                        finally:connection.close()
                except (ContractError, OSError) as error:
                    if isinstance(error,ContractError) and error.code in {'PROJECT_TRASHED','PROJECT_PURGING','PROJECT_PURGED'}:continue
                    issues.append({'directory': directory.name, 'code': getattr(error, 'code', 'PROJECT_IO_ERROR'),
                                   'message': str(error)})
        result = {'projects': projects, 'issues': issues}
        return self.registry.catalog.validate('urn:opendirector:contracts:v1:project-operations#/$defs/ProjectList', result)

    def record_headers(self,project_id,collection,fields):
        """Read-only discovery hints; never a substitute for full use-case validation."""
        definition=self.registry.definition(collection)
        if (not fields or len(fields)>8 or len(set(fields))!=len(fields) or
            any(not isinstance(name,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*',name) or name in {'id','revision'} for name in fields)):
            raise ContractError('INVALID_ARGUMENT','Invalid record header fields')
        connection=connect(self._database(project_id),readonly=True)
        try:
            connection.execute('BEGIN')
            if self._header_check(connection)!=self.target_version:raise ContractError('PROJECT_MIGRATION_REQUIRED',project_id)
            row=connection.execute('SELECT payload FROM project_header WHERE singleton=1').fetchone()
            if row is None:raise ContractError('PROJECT_INTEGRITY_FAILED','Project header is missing')
            project=self.registry.catalog.validate(PROJECT,loads(row[0]))
            if project['id']!=project_id:raise ContractError('PROJECT_ID_MISMATCH',project_id)
            manifest=connection.execute('SELECT definition FROM collection_manifest WHERE name=?',(collection,)).fetchone()
            if manifest is None or loads(manifest[0])!=definition:raise ContractError('UNSUPPORTED_COLLECTION_VERSION',collection)
            columns=','.join(f"json_extract(payload,'$.{name}')" for name in fields)
            return [dict(zip(['id','revision',*fields],row)) for row in connection.execute(f'SELECT id,revision,{columns} FROM {table(collection)} ORDER BY id')]
        except sqlite3.DatabaseError as error:
            raise ContractError('PROJECT_DATABASE_ERROR','Cannot read project record headers') from error
        finally:connection.close()

    def summary(self, project_id):
        """Listing identifies a project; opening it validates its full contents."""
        connection = connect(self._database(project_id), readonly=True)
        try:
            connection.execute('BEGIN')
            if self._header_check(connection) != self.target_version:
                raise ContractError('PROJECT_MIGRATION_REQUIRED', project_id)
            row = connection.execute('SELECT payload FROM project_header WHERE singleton=1').fetchone()
            if row is None:raise ContractError('PROJECT_INTEGRITY_FAILED', 'Project header is missing')
            project = self.registry.catalog.validate(PROJECT, loads(row[0]))
            if project['id'] != project_id:raise ContractError('PROJECT_ID_MISMATCH', project_id)
            for name, definition in connection.execute('SELECT name,definition FROM collection_manifest'):
                if loads(definition) != self.registry.definition(name):
                    raise ContractError('UNSUPPORTED_COLLECTION_VERSION', name)
                # Refuse unknown record formats without loading/validating every row.
                for (raw,) in connection.execute(f"SELECT payload FROM {table(name)} GROUP BY json_extract(payload,'$.schemaVersion'),json_extract(payload,'$.kind')"):
                    self.registry.validate_record(name, loads(raw))
            return project
        except sqlite3.DatabaseError as error:
            raise ContractError('PROJECT_DATABASE_ERROR', 'Cannot read project summary') from error
        finally:connection.close()

    def change_batch(self, project_id, after, limit=128):
        connection = None
        try:
            connection = connect(self._database(project_id), readonly=True)
            connection.execute('BEGIN')
            if self._header_check(connection) != self.target_version:
                raise ContractError('PROJECT_MIGRATION_REQUIRED', project_id)
            return read_change_batch(connection, self.registry.catalog, project_id, after, limit)
        except sqlite3.DatabaseError as error:
            raise ContractError('STORAGE_UNAVAILABLE', 'Cannot read project changes') from error
        finally:
            if connection is not None:
                connection.close()

    def operation(self, project_id, operation_id):
        self.registry.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id', operation_id)
        try:path = self._database(project_id)
        except ContractError as error:
            if error.code!='PROJECT_NOT_FOUND' or not self.archive_resolver:raise
            directory=self.archive_resolver(project_id)
            if directory is None:raise
            path=directory / 'project.sqlite3'
        connection = None
        try:
            connection = connect(path, readonly=True)
            connection.execute('BEGIN')
            if self._header_check(connection) != self.target_version:
                raise ContractError('PROJECT_MIGRATION_REQUIRED', project_id)
            project = loads(connection.execute('SELECT payload FROM project_header WHERE singleton=1').fetchone()[0])
            self.registry.catalog.validate(PROJECT, project)
            if project['id'] != project_id:
                raise ContractError('PROJECT_ID_MISMATCH', project_id)
            return read_operation(connection, self.registry.catalog, operation_id)
        except sqlite3.DatabaseError as error:
            raise ContractError('STORAGE_UNAVAILABLE', 'Cannot query the operation ledger') from error
        finally:
            if connection is not None:
                connection.close()

    def history(self, project_id, *, before=None, limit=51):
        """Read history and its guard in one read snapshot, without opening a writer."""
        connection = connect(self._database(project_id), readonly=True)
        try:
            connection.execute('BEGIN')
            if self._header_check(connection) != self.target_version:
                raise ContractError('PROJECT_MIGRATION_REQUIRED', project_id)
            state = self._read(connection, project_id)
            h = next(iter(state.get("historyStates", [])), None)
            identities = ([h["undoIds"][-1]] if h and h["undoIds"] else []) + ([h["redoIds"][-1]] if h and h["redoIds"] else [])
            latest = read_history(connection, limit=1)
            return state, read_history(connection, before=before, limit=limit), read_history(connection, ids=identities), latest[0]["sequence"] if latest else 0
        except sqlite3.DatabaseError as error:
            raise ContractError('STORAGE_UNAVAILABLE','Cannot read canvas history') from error
        finally:
            connection.close()


def read_history(connection, *, ids=None, before=None, limit=101):
    if ids == [] or not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='canvas_action_history'").fetchone():
        return []
    where, args = [], []
    if ids is not None:
        where.append('id IN (' + ','.join('?' for _ in ids) + ')'); args.extend(ids)
    if before is not None:
        where.append('sequence < ?'); args.append(before)
    sql = 'SELECT sequence,payload FROM canvas_action_history' + (' WHERE ' + ' AND '.join(where) if where else '')
    return [loads(raw) | {'sequence': sequence} for sequence, raw in
            connection.execute(sql + ' ORDER BY sequence DESC LIMIT ?', (*args, limit))]


def read_operation(connection, catalog, operation_id):
    row = connection.execute('SELECT request_fingerprint,payload FROM operations WHERE operation_id=?', (operation_id,)).fetchone()
    if row is None:
        return None
    record = catalog.validate(COMMANDS + 'OperationRecord', loads(row[1]))
    receipt, request = record['receipt'], record['request']
    project = loads(connection.execute('SELECT payload FROM project_header WHERE singleton=1').fetchone()[0])
    if (record['requestFingerprint'] != row[0] or request['operationId'] != operation_id or
            receipt['operationId'] != operation_id or receipt['command'] != request['command'] or
            receipt['projectId'] != project['id'] or request['projectId'] not in (None, project['id'])):
        raise ContractError('PROJECT_INTEGRITY_FAILED', 'Operation ledger identity mismatch')
    return record


def read_change_batch(connection, catalog, project_id, after, limit):
    """Header, retained range and batch belong to one short SQLite read snapshot."""
    catalog.validate('urn:opendirector:contracts:v1:sync#/$defs/ChangesQuery', {
        'contractVersion': 1, 'projectId': project_id, 'query': 'project.changes',
        'payload': {'after': after, 'limit': limit}})
    header = connection.execute('SELECT payload,change_cursor FROM project_header WHERE singleton=1').fetchone()
    if header is None:
        raise ContractError('PROJECT_INTEGRITY_FAILED', 'Missing project header')
    project, head = loads(header[0]), header[1]
    catalog.validate(PROJECT, project)
    if project['id'] != project_id:
        raise ContractError('PROJECT_ID_MISMATCH', project_id)
    minimum = connection.execute('SELECT MIN(cursor) FROM change_sets').fetchone()[0]
    floor = head if minimum is None else minimum - 1
    if floor < 0 or floor > head:
        raise ContractError('PROJECT_INTEGRITY_FAILED', 'Invalid change history range')
    reason = 'cursor_ahead' if after > head else 'history_truncated' if after < floor else None
    changes = []
    if reason is None:
        for cursor, raw in connection.execute('SELECT cursor,payload FROM change_sets WHERE cursor>? ORDER BY cursor LIMIT ?', (after, limit)):
            item = catalog.validate(COMMANDS + 'ChangeSet', loads(raw))
            if item['cursor'] != cursor or item['projectId'] != project_id:
                raise ContractError('PROJECT_INTEGRITY_FAILED', 'Change record identity mismatch')
            changes.append(item)
        if ([item['cursor'] for item in changes] != list(range(after + 1, after + len(changes) + 1))
                or len(changes) != min(limit, head - after)):
            reason, changes = 'history_gap', []
    value = {'contractVersion': 1, 'projectId': project_id, 'after': after,
             'cursor': (changes[-1]['cursor'] if changes else after) if reason is None else head,
             'headCursor': head, 'floorCursor': floor, 'status': 'ok' if reason is None else 'resync_required',
             'reason': reason, 'changes': changes}
    return catalog.validate('urn:opendirector:contracts:v1:sync#/$defs/ChangeBatch', value)


class SQLiteProjectSession:
    def __init__(self, store, project_id, connection, ownership, validated=None):
        self.store, self.project_id = store, project_id
        self.connection, self.ownership = connection, ownership
        self.mutex, self.closed, self.active = RLock(), False, False
        self.parked=False
        self._validated = validated
        self._path=Path(connection.execute('PRAGMA database_list').fetchone()[2])
        stat=self._path.stat();self._identity=(stat.st_dev,stat.st_ino)
        self._stamp = self._version()

    def _version(self):
        # data_version detects other connections, total_changes detects this one,
        # including out-of-band SQL and rolled-back writes. Never trust cursor alone.
        stat=self._path.stat()
        return self.connection.execute('PRAGMA data_version').fetchone()[0], self.connection.total_changes,stat.st_mtime_ns,stat.st_size

    def _check(self):
        if self.closed:
            raise ContractError('PROJECT_CLOSED', self.project_id)
        try:stat=self._path.stat()
        except FileNotFoundError as error:raise ContractError('PROJECT_NOT_FOUND',self.project_id) from error
        if (stat.st_dev,stat.st_ino)!=self._identity:
            raise ContractError('PROJECT_DATABASE_CHANGED','Project database was replaced; reopen to validate it')

    def snapshot(self):
        with self.mutex:
            self._check()
            if self.active:
                raise ContractError('PROJECT_TRANSACTION_ACTIVE', 'Use the transaction snapshot')
            self.connection.execute('BEGIN')
            try:
                stamp = self._version()
                if self._validated is None or stamp != self._stamp:
                    self._validated = self.store._read(self.connection, self.project_id)
                    self._stamp = stamp
                # Callers own their projection; mutation must never poison a later query.
                return deepcopy(self._validated)
            finally:
                self.connection.execute('ROLLBACK')

    @contextmanager
    def transaction(self, timeout=5):
        if self.parked:raise ContractError('PROJECT_NOT_OPEN','Prepared project has no write ownership')
        committed_changes = []
        if not self.mutex.acquire(timeout=timeout):
            raise ContractError('COMMAND_PENDING', 'Write queue is busy; query the original operation')
        try:
            self._check()
            if self.active:
                raise ContractError('PROJECT_TRANSACTION_ACTIVE', 'Nested transactions are unsupported')
            self.active = True
            transaction = None
            try:
                self.connection.execute('BEGIN IMMEDIATE')
                transaction = SQLiteProjectTransaction(self)
                yield transaction
                if transaction.failed:
                    raise ContractError('PROJECT_TRANSACTION_FAILED', 'A rejected mutation invalidated the transaction')
                state, dependencies = transaction.validate()
                if transaction.changed:
                    for collection, identity in transaction.changed:
                        self.connection.execute('DELETE FROM record_dependencies WHERE source_collection=? AND source_id=?', (collection, identity))
                    self.connection.executemany('INSERT INTO record_dependencies VALUES(?,?,?,?,?,?,?)',
                        [(c, i, d.field, d.target_collection, d.target_id, int(d.required), d.usage)
                         for c, i, d in dependencies if (c, i) in transaction.changed])
                committed_changes = transaction.changes()
                validated = None
                if committed_changes:
                    self.connection.execute('UPDATE project_header SET change_cursor=change_cursor+1')
                    state=deepcopy(state)
                    state['changeCursor']+=1
                    self.store.registry.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Counter',state['changeCursor'])
                    validated = self.store._read(self.connection, self.project_id,verified_state=state)
                before_commit=self.connection.execute('PRAGMA data_version').fetchone()[0]
                self.connection.execute('COMMIT')
                if validated is not None:
                    stamp=self._version()
                    # An external writer can commit immediately after our COMMIT.
                    # Its version must not label the earlier validated state.
                    self._validated=validated if stamp[0]==before_commit else None
                    self._stamp=stamp
            except BaseException as error:
                committed_changes = []
                if self.connection.in_transaction:
                    self.connection.execute('ROLLBACK')
                if isinstance(error, sqlite3.DatabaseError):
                    raise ContractError('STORAGE_UNAVAILABLE', 'Transaction result must be checked by operationId') from error
                raise
            finally:
                if transaction is not None:
                    transaction.finished = True
                self.active = False
        finally:
            self.mutex.release()
        # No callback runs under the session lock or can invalidate a committed receipt.
        if committed_changes:
            for listener in tuple(self.store.commit_listeners):
                try:listener(self.project_id, committed_changes)
                except Exception:pass

    def operation(self, operation_id):
        with self.mutex:
            self._check()
            return read_operation(self.connection, self.store.registry.catalog, operation_id)

    def inspect_operation(self, operation_id):
        """Check a receipt at an idle write queue, without business mutations.

        The caller must separately fence its original submitter. A mere absent
        row, even under this short transaction, cannot fence future submissions.
        """
        if not self.mutex.acquire(blocking=False):
            raise ContractError('COMMAND_PENDING', '原操作写队列仍在工作，请稍后核对。')
        timeout = None
        try:
            self._check()
            if self.active:
                raise ContractError('COMMAND_PENDING', '原操作写队列仍在工作，请稍后核对。')
            timeout = self.connection.execute('PRAGMA busy_timeout').fetchone()[0]
            self.connection.execute('PRAGMA busy_timeout=0')
            try:
                self.connection.execute('BEGIN IMMEDIATE')
            except sqlite3.OperationalError as error:
                raise ContractError('COMMAND_PENDING', '工程写队列繁忙，尚不能证明原操作未提交。') from error
            try:
                return read_operation(self.connection, self.store.registry.catalog, operation_id)
            finally:
                self.connection.execute('ROLLBACK')
        finally:
            if timeout is not None:
                self.connection.execute('PRAGMA busy_timeout='+str(timeout))
            self.mutex.release()

    def change_sets(self, after):
        with self.mutex:
            self._check()
            self.store.registry.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Counter', after)
            return [self.store.registry.catalog.validate(COMMANDS + 'ChangeSet', loads(row[0])) for row in
                self.connection.execute('SELECT payload FROM change_sets WHERE cursor>? ORDER BY cursor', (after,))]

    def change_batch(self, after, limit=128):
        with self.mutex:
            self._check()
            if self.active:
                raise ContractError('PROJECT_TRANSACTION_ACTIVE', 'Read changes outside a write transaction')
            self.connection.execute('BEGIN')
            try:
                return read_change_batch(self.connection, self.store.registry.catalog, self.project_id, after, limit)
            finally:
                self.connection.execute('ROLLBACK')

    def usages(self, collection, identity):
        self.store.registry.definition(collection)
        with self.mutex:
            self._check()
            return [dict(zip(['collection', 'id', 'field', 'required', 'usage'], row)) for row in
                    self.connection.execute('SELECT source_collection,source_id,field,required,usage FROM record_dependencies WHERE target_collection=? AND target_id=? ORDER BY source_collection,source_id,field', (collection, identity))]

    def close(self):
        with self.mutex:
            if self.active:
                raise ContractError('PROJECT_TRANSACTION_ACTIVE', 'Cannot close an active transaction')
            if not self.closed:
                self.connection.close()
                self.ownership.__exit__(None, None, None)
                self.closed = True


def mutation(method):
    def guarded(self, *args, **kwargs):
        self._check()
        if self.finalized:
            raise ContractError('OPERATION_FINALIZED', 'No mutations after recording the receipt')
        try:
            return method(self, *args, **kwargs)
        except BaseException:
            self.failed = True
            raise
    return guarded


class SQLiteProjectTransaction:
    def __init__(self, session):
        self.session, self.connection, self.store = session, session.connection, session.store
        self.changed, self.project_changed, self.failed, self.finished = set(), False, False, False
        self.project_removed = False
        self.before, self.project_created, self.finalized = {}, False, False
        self._validation = None
        self.original_project = loads(self.connection.execute('SELECT payload FROM project_header').fetchone()[0])

    def _check(self):
        if self.finished or not self.session.active:
            raise ContractError('TRANSACTION_CLOSED', 'Transaction is no longer active')
        if self.failed:
            raise ContractError('PROJECT_TRANSACTION_FAILED', 'Transaction must roll back')

    def snapshot(self):
        self._check()
        # Validation is deferred until commit so a batch can insert mutually referencing records.
        raw, cursor = self.connection.execute('SELECT payload,change_cursor FROM project_header').fetchone()
        state = self.store.registry.empty(loads(raw))
        state['changeCursor'] = cursor
        for (name,) in self.connection.execute('SELECT name FROM collection_manifest'):
            state[name] = [loads(row[0]) for row in self.connection.execute(f'SELECT payload FROM {table(name)} ORDER BY id')]
        return state

    def get(self, collection, identity):
        self._check()
        self.store.registry.definition(collection)
        if self.connection.execute('SELECT 1 FROM collection_manifest WHERE name=?', (collection,)).fetchone():
            row = self.connection.execute(f'SELECT payload FROM {table(collection)} WHERE id=?', (identity,)).fetchone()
            if row:
                return loads(row[0])
        raise ContractError('OBJECT_NOT_FOUND', f'{collection}/{identity}')

    def validate(self):
        # Equality of detached SQL snapshots also detects writes made outside
        # mutation helpers and writes rolled back to a savepoint.
        state=self.snapshot()
        signature=encode(state)
        if self._validation is None or signature != self._validation[0]:
            dependencies=self.store.registry.validate(state)
            self._validation=(signature,dependencies)
        return state,self._validation[1]

    def _validate(self, collection, value):
        self.store.registry.validate_record(collection, value)
        if value['projectId'] != self.session.project_id or value['id'] == self.session.project_id:
            raise ContractError('CROSS_PROJECT_OBJECT', value['id'])

    @contextmanager
    def business_scope(self):
        self._check()
        before = (deepcopy(self.before), set(self.changed), self.project_changed, self.project_created, self.project_removed)
        self.connection.execute('SAVEPOINT command_business')
        try:
            yield
            self._check()
            self.validate()
            self.connection.execute('RELEASE command_business')
        except BaseException:
            self.connection.execute('ROLLBACK TO command_business')
            self.connection.execute('RELEASE command_business')
            self.before, self.changed, self.project_changed, self.project_created, self.project_removed = before
            self.failed = False
            raise

    def changes(self):
        self._check()
        changes = []
        project = loads(self.connection.execute('SELECT payload FROM project_header').fetchone()[0])
        if self.project_created or project != self.original_project:
            changes.append({'objectType': 'project', 'id': project['id'], 'action': 'created' if self.project_created else 'deleted' if self.project_removed else 'updated', 'revision': project['revision']})
        for (collection, identity), before in sorted(self.before.items()):
            row = self.connection.execute(f'SELECT payload FROM {table(collection)} WHERE id=?', (identity,)).fetchone()
            after = loads(row[0]) if row else None
            if before == after:
                continue
            definition = self.store.registry.definition(collection)
            revision = after.get('revision') if after else self.connection.execute(
                'SELECT last_revision FROM record_identities WHERE id=?', (identity,)).fetchone()[0]
            changes.append({'objectType': definition['recordType'], 'id': identity,
                'action': 'created' if before is None else 'deleted' if after is None else 'updated', 'revision': revision})
        return changes

    def pending_cursor(self):
        self._check()
        cursor = self.connection.execute('SELECT change_cursor FROM project_header').fetchone()[0]
        return cursor + bool(self.changes())

    def history_rows(self, **options):
        self._check()
        return read_history(self.connection, **options)

    def append_history(self, value):
        self._check()
        self.connection.execute('CREATE TABLE IF NOT EXISTS canvas_action_history(sequence INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT NOT NULL UNIQUE,payload TEXT NOT NULL)')
        self.connection.execute('INSERT INTO canvas_action_history(id,payload) VALUES(?,?)', (value['id'], encode(value)))

    def replace_history(self, value):
        self._check()
        self.connection.execute('UPDATE canvas_action_history SET payload=? WHERE id=?',
                                (encode({k:v for k,v in value.items() if k!='sequence'}), value['id']))

    @mutation
    def restore(self, collection, value):
        """Restore a captured identity with fresh revisions, never reset tombstone counters."""
        identity = self.connection.execute('SELECT collection,last_revision,highest_counters,deleted FROM record_identities WHERE id=?', (value['id'],)).fetchone()
        if not identity or identity[0] != collection or not identity[3]:
            raise ContractError('HISTORY_CONFLICT', '原对象身份不能恢复。')
        definition = self.store.registry.definition(collection)
        if not definition['mutable']:
            raise ContractError('IMMUTABLE_RECORD', collection)
        value = deepcopy(value)
        value['revision'] = identity[1] + 1
        value['updatedAt'] = utc_now()
        highest = loads(identity[2])
        for key in definition['monotonicFields']:
            value[key] = max(value[key], highest[key]) + 1
        self._validate(collection, value)
        self.before.setdefault((collection, value['id']), None)
        self.connection.execute(f'INSERT INTO {table(collection)} VALUES(?,?,?)', (value['id'], value['revision'], encode(value)))
        self.connection.execute('UPDATE record_identities SET deleted=0,last_revision=?,highest_counters=? WHERE id=?',
                                (value['revision'], encode({k:value[k] for k in definition['monotonicFields']}), value['id']))
        self.changed.add((collection, value['id']))

    def operation(self, operation_id):
        self._check()
        return read_operation(self.connection, self.store.registry.catalog, operation_id)

    @mutation
    def mark_project_created(self):
        self.project_created = True

    @mutation
    def record_operation(self, record, change_set):
        self.store.registry.catalog.validate(COMMANDS + 'OperationRecord', record)
        receipt = record['receipt']
        operation_id = record['request']['operationId']
        if receipt['projectId'] != self.session.project_id or receipt['operationId'] != operation_id or receipt['command'] != record['request']['command']:
            raise ContractError('OPERATION_RECEIPT_MISMATCH', operation_id)
        if receipt['changes'] != self.changes() or receipt['changeCursor'] != self.pending_cursor():
            raise ContractError('OPERATION_CHANGES_MISMATCH', operation_id)
        if bool(receipt['changes']) != (change_set is not None):
            raise ContractError('OPERATION_NOTIFICATION_MISMATCH', operation_id)
        if change_set is not None:
            self.store.registry.catalog.validate(COMMANDS + 'ChangeSet', change_set)
            expected = {'contractVersion': 1, 'projectId': receipt['projectId'], 'cursor': receipt['changeCursor'],
                        'operationId': operation_id, 'committedAt': record['committedAt'], 'changes': receipt['changes']}
            if change_set != expected:
                raise ContractError('OPERATION_NOTIFICATION_MISMATCH', operation_id)
        self.connection.execute('INSERT INTO operations VALUES(?,?,?)', (operation_id, record['requestFingerprint'], encode(record)))
        if change_set is not None:
            self.connection.execute('INSERT INTO change_sets VALUES(?,?,?)', (change_set['cursor'], operation_id, encode(change_set)))
            # Only disposable notifications are bounded; operation receipts remain durable.
            self.connection.execute('DELETE FROM change_sets WHERE cursor<=?',
                                    (change_set['cursor'] - self.store.change_retention,))
        self.finalized = True

    @mutation
    def insert(self, collection, value):
        self._validate(collection, value)
        if self.connection.execute('SELECT 1 FROM record_identities WHERE id=?', (value['id'],)).fetchone():
            raise ContractError('OBJECT_ID_ALREADY_USED', value['id'])
        self.before.setdefault((collection, value['id']), None)
        definition = self.store.registry.definition(collection)
        if not self.connection.execute('SELECT 1 FROM collection_manifest WHERE name=?', (collection,)).fetchone():
            self.store._create_collection(self.connection, definition)
        counters = {key: value[key] for key in definition['monotonicFields']}
        self.connection.execute('INSERT INTO record_identities VALUES(?,?,?,0,?)', (value['id'], collection, value.get('revision'), encode(counters)))
        self.connection.execute(f'INSERT INTO {table(collection)} VALUES(?,?,?)', (value['id'], value.get('revision'), encode(value)))
        self.changed.add((collection, value['id']))

    def _mutable(self, collection, identity, expected_revision):
        definition = self.store.registry.definition(collection)
        if not definition['mutable']:
            raise ContractError('IMMUTABLE_RECORD', collection)
        current = self.get(collection, identity)
        if type(expected_revision) is not int or current['revision'] != expected_revision:
            raise ContractError('REVISION_CONFLICT', identity)
        return definition, current

    @mutation
    def update(self, collection, value, expected_revision):
        self._validate(collection, value)
        definition, current = self._mutable(collection, value['id'], expected_revision)
        self.before.setdefault((collection, value['id']), current)
        if value['revision'] != expected_revision + 1:
            raise ContractError('INVALID_REVISION_ADVANCE', value['id'])
        for key in ['id', 'projectId', 'schemaVersion', 'createdAt', *definition['immutableFields']]:
            if field_value(value,key) != field_value(current,key):
                raise ContractError('IMMUTABLE_FIELD', key)
        for key in definition['monotonicFields']:
            if value[key] < current[key]:
                raise ContractError('COUNTER_REGRESSION', key)
        self.store.registry.validate_update(collection, current, value)
        self.connection.execute(f'UPDATE {table(collection)} SET revision=?,payload=? WHERE id=?', (value['revision'], encode(value), value['id']))
        counters = {key: value[key] for key in definition['monotonicFields']}
        self.connection.execute('UPDATE record_identities SET last_revision=?,highest_counters=? WHERE id=?', (value['revision'], encode(counters), value['id']))
        self.changed.add((collection, value['id']))

    @mutation
    def delete(self, collection, identity, expected_revision):
        _, current = self._mutable(collection, identity, expected_revision)
        self.before.setdefault((collection, identity), current)
        self.connection.execute(f'DELETE FROM {table(collection)} WHERE id=?', (identity,))
        self.connection.execute('UPDATE record_identities SET deleted=1,last_revision=? WHERE id=?', (expected_revision + 1, identity))
        self.changed.add((collection, identity))

    @mutation
    def rename(self, name, expected_revision):
        self.store.registry.catalog.validate('urn:opendirector:contracts:v1:project-operations#/$defs/RenameProjectInput',
            {'projectId': self.session.project_id, 'name': name, 'expectedRevision': expected_revision})
        if not name.strip():
            raise ContractError('INVALID_PROJECT_NAME', 'Project name must not be blank')
        project = loads(self.connection.execute('SELECT payload FROM project_header').fetchone()[0])
        if project['revision'] != expected_revision:
            raise ContractError('REVISION_CONFLICT', self.session.project_id)
        if project['name'] != name:
            project.update(name=name, revision=expected_revision + 1, updatedAt=utc_now())
            self.connection.execute('UPDATE project_header SET payload=?', (encode(project),))
            self.project_changed = True
        return deepcopy(project)

    @mutation
    def mark_lifecycle(self, removed=False):
        project=loads(self.connection.execute('SELECT payload FROM project_header').fetchone()[0])
        project.update(revision=project['revision']+1,updatedAt=utc_now())
        self.store.registry.catalog.validate(PROJECT,project)
        self.connection.execute('UPDATE project_header SET payload=?',(encode(project),))
        self.project_changed,self.project_removed=True,removed
