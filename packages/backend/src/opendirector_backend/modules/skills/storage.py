"""Private user versions and successful management receipts, outside projects."""
from contextlib import contextmanager
import os
import sqlite3
from threading import RLock

from opendirector_contracts import ContractError
from opendirector_connection.filesystem import private_file


class SkillStore:
    def __init__(self, path):
        self.path = path
        self.lock = RLock()

    @contextmanager
    def transaction(self, *, write=False):
        with self.lock:
            if not write and not self.path.exists():
                yield None
                return
            private_file(self.path)
            db = sqlite3.connect(self.path, timeout=10)
            db.row_factory = sqlite3.Row
            try:
                db.execute('PRAGMA synchronous=FULL')
                db.execute('PRAGMA foreign_keys=ON')
                version = db.execute('PRAGMA user_version').fetchone()[0]
                if version == 0:
                    # First-use callers may be in separate service instances.
                    # Recheck under SQLite's write lock, not only a Python lock.
                    db.execute('BEGIN IMMEDIATE')
                    version=db.execute('PRAGMA user_version').fetchone()[0]
                    schema='''
                        CREATE TABLE skills(id TEXT PRIMARY KEY, version INTEGER NOT NULL,
                            active INTEGER NOT NULL, metadata TEXT NOT NULL);
                        CREATE TABLE versions(id TEXT NOT NULL REFERENCES skills(id),
                            version INTEGER NOT NULL, metadata TEXT NOT NULL, document TEXT NOT NULL,
                            PRIMARY KEY(id,version));
                        CREATE TABLE operations(id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, response TEXT NOT NULL);
                        PRAGMA user_version=1;
                    '''
                    if version==0:
                        for statement in schema.split(';'):
                            if statement.strip():db.execute(statement)
                    elif version!=1:
                        raise ContractError('SKILL_STORE_VERSION','技能库格式不受支持。')
                    db.commit()
                elif version != 1:
                    raise ContractError('SKILL_STORE_VERSION', '技能库格式不受支持。')
                db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise
            finally:
                db.close()
