"""Private, independent SQLite ledger. Transactions never call project/model APIs."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
from threading import RLock

from opendirector_contracts import ContractError
from opendirector_connection.filesystem import private_file
from opendirector_backend.modules.projects.service import utc_now
from .rules import ASSISTANT, ACTIVE, RECORD_SCHEMAS, encoded, safe_record


class AgentStore:
    def __init__(self, path: Path, catalog):
        self.path = path
        self.catalog = catalog
        self._lock = RLock()
        self._initialized = False

    @contextmanager
    def transaction(self, *, write=False):
        with self._lock:
            # Empty queries do not create a database or application directories.
            if not write and not self.path.exists():
                yield None
                return
            private_file(self.path)
            db = sqlite3.connect(self.path, timeout=10)
            db.row_factory = sqlite3.Row
            try:
                db.execute('PRAGMA foreign_keys=ON')
                db.execute('PRAGMA synchronous=FULL')
                if not self._initialized:
                    self._initialize(db)
                    self._initialized = True
                db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise
            finally:
                db.close()

    @staticmethod
    def _initialize(db):
        version = db.execute('PRAGMA user_version').fetchone()[0]
        if version not in {0, 1}:
            raise ContractError('AGENT_STORE_VERSION', 'Unsupported Agent ledger version')
        db.executescript('''
            CREATE TABLE IF NOT EXISTS sessions(
                serial INTEGER PRIMARY KEY AUTOINCREMENT,
                id TEXT UNIQUE NOT NULL, project_id TEXT NOT NULL, value TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS session_project ON sessions(project_id, serial);
            CREATE TABLE IF NOT EXISTS runs(
                serial INTEGER PRIMARY KEY AUTOINCREMENT,
                id TEXT UNIQUE NOT NULL, request_id TEXT UNIQUE NOT NULL,
                project_id TEXT NOT NULL, session_id TEXT NOT NULL REFERENCES sessions(id),
                status TEXT NOT NULL, fingerprint TEXT NOT NULL, value TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS run_project ON runs(project_id, serial);
            CREATE UNIQUE INDEX IF NOT EXISTS active_project ON runs(project_id)
                WHERE status IN ('queued','running','waiting_jobs','reconciling','stopping');
            CREATE TABLE IF NOT EXISTS records(
                serial INTEGER PRIMARY KEY AUTOINCREMENT,
                id TEXT UNIQUE NOT NULL, run_id TEXT NOT NULL REFERENCES runs(id),
                kind TEXT NOT NULL, parent_id TEXT, ordinal INTEGER, external_id TEXT,
                value TEXT NOT NULL,
                UNIQUE(run_id,kind,parent_id,ordinal));
            CREATE INDEX IF NOT EXISTS record_run ON records(run_id,kind,serial);
            CREATE UNIQUE INDEX IF NOT EXISTS operation_identity ON records(external_id)
                WHERE kind='operation_link';
            CREATE UNIQUE INDEX IF NOT EXISTS job_identity ON records(external_id)
                WHERE kind='job_link';
            CREATE TABLE IF NOT EXISTS messages(
                serial INTEGER PRIMARY KEY AUTOINCREMENT,
                id TEXT UNIQUE NOT NULL, session_id TEXT NOT NULL REFERENCES sessions(id),
                run_id TEXT NOT NULL REFERENCES runs(id), role TEXT NOT NULL, value TEXT NOT NULL,
                UNIQUE(run_id,role));
            CREATE INDEX IF NOT EXISTS message_session ON messages(session_id,serial);
            CREATE TABLE IF NOT EXISTS events(
                run_id TEXT NOT NULL REFERENCES runs(id), sequence INTEGER NOT NULL,
                value TEXT NOT NULL, PRIMARY KEY(run_id,sequence));
            CREATE TABLE IF NOT EXISTS usage_entries(
                run_id TEXT NOT NULL REFERENCES runs(id), kind TEXT NOT NULL,
                identity TEXT NOT NULL, amount INTEGER NOT NULL,
                PRIMARY KEY(run_id,kind,identity));
            CREATE TABLE IF NOT EXISTS execution_owners(
                run_id TEXT PRIMARY KEY REFERENCES runs(id),
                epoch INTEGER NOT NULL, owner_id TEXT NOT NULL, active INTEGER NOT NULL);
            CREATE UNIQUE INDEX IF NOT EXISTS resume_identity ON records(external_id)
                WHERE kind='run_control';
            CREATE TABLE IF NOT EXISTS active_clocks(
                run_id TEXT NOT NULL REFERENCES runs(id), entry_id TEXT NOT NULL,
                elapsed INTEGER NOT NULL, final INTEGER NOT NULL,
                PRIMARY KEY(run_id,entry_id));
            PRAGMA user_version=1;
        ''')
        db.commit()

    def validate(self, name, value):
        safe_record(value)
        return self.catalog.validate(ASSISTANT + name, value)

    def session(self, db, project_id, session_id):
        row = db.execute('SELECT value FROM sessions WHERE id=? AND project_id=?',
                         (session_id, project_id)).fetchone() if db else None
        if not row:
            raise ContractError('AGENT_SESSION_NOT_FOUND', 'Agent session not found in this project')
        return json.loads(row['value'])

    def run(self, db, project_id, run_id):
        row = db.execute('SELECT value FROM runs WHERE id=? AND project_id=?',
                         (run_id, project_id)).fetchone() if db else None
        if not row:
            raise ContractError('AGENT_RUN_NOT_FOUND', 'Agent run not found in this project')
        return json.loads(row['value'])

    def record(self, db, run_id, identity, kind=None):
        row = db.execute('SELECT value FROM records WHERE id=? AND run_id=?',
                         (identity, run_id)).fetchone()
        if not row:
            raise ContractError('AGENT_RECORD_NOT_FOUND', 'Agent record not found in this run')
        value = json.loads(row['value'])
        if kind is not None and value['kind'] != kind:
            raise ContractError('AGENT_RECORD_MISMATCH', 'Agent record has a different kind')
        return value

    def save_session(self, db, value):
        self.validate('Session', value)
        db.execute('UPDATE sessions SET value=? WHERE id=?', (encoded(value), value['sessionId']))

    def save_run(self, db, run):
        run['revision'] += 1
        run['updatedAt'] = utc_now()
        self.validate('Run', run)
        try:
            db.execute('UPDATE runs SET status=?,value=? WHERE id=?',
                       (run['status'], encoded(run), run['runId']))
        except sqlite3.IntegrityError as error:
            raise ContractError('AGENT_PROJECT_BUSY', 'This project already has an active Agent run') from error

    def insert_record(self, db, value, *, parent=None, ordinal=None, external=None):
        self.validate(RECORD_SCHEMAS[value['kind']], value)
        db.execute('INSERT INTO records(id,run_id,kind,parent_id,ordinal,external_id,value) VALUES(?,?,?,?,?,?,?)',
                   (value['id'], value['runId'], value['kind'], parent, ordinal, external, encoded(value)))

    def save_record(self, db, value):
        self.validate(RECORD_SCHEMAS[value['kind']], value)
        db.execute('UPDATE records SET value=? WHERE id=? AND run_id=?',
                   (encoded(value), value['id'], value['runId']))

    def event(self, db, run, kind, payload):
        sequence = db.execute('SELECT COALESCE(MAX(sequence),0)+1 FROM events WHERE run_id=?',
                              (run['runId'],)).fetchone()[0]
        value = dict(runId=run['runId'], projectId=run['projectId'], eventSequence=sequence,
                     type=kind, payload=payload, createdAt=utc_now())
        self.validate('RunEvent', value)
        db.execute('INSERT INTO events VALUES(?,?,?)', (run['runId'], sequence, encoded(value)))
        return value

    def active_runs(self, db):
        if db is None:
            return []
        return [json.loads(row[0]) for row in db.execute(
            "SELECT value FROM runs WHERE status IN ('queued','running','waiting_jobs','reconciling','stopping')")]
