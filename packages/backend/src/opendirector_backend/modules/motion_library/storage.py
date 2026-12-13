"""Atomic immutable versions, owned binary dependencies and durable receipts."""
from contextlib import contextmanager
import os
import sqlite3
from threading import RLock

from opendirector_contracts import ContractError
from opendirector_connection.filesystem import private_file


class MotionLibraryStore:
    def __init__(self, path):
        self.path, self.lock = path, RLock()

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
                # Also serialize the first reader against a creator which has
                # opened the database file but not committed its schema yet.
                db.execute('BEGIN IMMEDIATE')
                version = db.execute('PRAGMA user_version').fetchone()[0]
                if version == 0:
                    # SQLite serializes independent writers before schema creation.
                    for statement in (
                        'CREATE TABLE items(id TEXT PRIMARY KEY, version INTEGER NOT NULL, active INTEGER NOT NULL, metadata TEXT NOT NULL)',
                        'CREATE TABLE versions(id TEXT NOT NULL REFERENCES items(id), version INTEGER NOT NULL, metadata TEXT NOT NULL, bundle TEXT NOT NULL, resources TEXT NOT NULL, PRIMARY KEY(id,version))',
                        'CREATE TABLE blobs(fingerprint TEXT PRIMARY KEY, content BLOB NOT NULL)',
                        'CREATE TABLE operations(id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, response TEXT NOT NULL)',
                        'PRAGMA user_version=1',
                    ):
                        db.execute(statement)
                elif version != 1:
                    raise ContractError('MOTION_LIBRARY_STORE_VERSION', '动效库格式不受支持。')
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise
            finally:
                db.close()
