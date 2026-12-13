"""Device-only SQLite settings; secrets never enter project storage or command journals."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
from threading import RLock
from opendirector_contracts import ContractError
from opendirector_connection.filesystem import private_file


class ModelSettingsStore:
    def __init__(self,path:Path):
        self.path=path
        self.lock=RLock()

    @contextmanager
    def transaction(self):
        with self.lock:
            with self._transaction() as connection:yield connection

    @contextmanager
    def _transaction(self):
        private_file(self.path)
        connection=sqlite3.connect(self.path,timeout=15)
        try:
            connection.execute('PRAGMA secure_delete=ON')
            connection.execute('CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY, value TEXT NOT NULL)')
            connection.execute('CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, receipt TEXT NOT NULL)')
            connection.execute('CREATE TABLE IF NOT EXISTS tests(id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, state TEXT NOT NULL, at REAL NOT NULL)')
            connection.execute('CREATE TABLE IF NOT EXISTS model_discovery(connection TEXT PRIMARY KEY, value TEXT NOT NULL)')
            connection.execute('CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY, project_id TEXT NOT NULL, value TEXT NOT NULL, updated REAL NOT NULL)')
            connection.execute('CREATE TABLE IF NOT EXISTS chat_requests(id TEXT PRIMARY KEY, session_id TEXT NOT NULL)')
            connection.commit();connection.execute('BEGIN IMMEDIATE')
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback();raise
        finally:connection.close()

    def state(self,connection):
        row=connection.execute('SELECT value FROM settings WHERE id=1').fetchone()
        state=json.loads(row[0]) if row else {'schemaVersion':2,'revision':0,'models':[],'connections':[],
            'defaultModelIds':dict.fromkeys(['text','image','video','audio'])}
        if state.get('schemaVersion')==1:
            # One storage upgrade preserves existing text identities and credentials;
            # no legacy action fields or alternative writable defaults are retained.
            self._classify_text(state);state['schemaVersion']=2;self.save(connection,state)
            for identity,raw in connection.execute('SELECT id,receipt FROM operations').fetchall():
                receipt=json.loads(raw);self._classify_text(receipt['catalog'])
                connection.execute('UPDATE operations SET receipt=? WHERE id=?',(json.dumps(receipt,ensure_ascii=False),identity))
        if state.get('schemaVersion')!=2:raise ContractError('MODEL_SETTINGS_UNSUPPORTED','模型设置格式不受支持，原配置保持不变。')
        return state

    @staticmethod
    def _classify_text(value):
        value['defaultModelIds']={'text':value.pop('defaultModelId'), 'image':None,'video':None,'audio':None}
        for model in value['models']:model['kind']='text'
        for provider in value.get('providers',[]):provider['kinds']=['text','image','video','audio'] if provider['id']=='minimax' else ['text']

    def save(self,connection,state):
        connection.execute('INSERT OR REPLACE INTO settings VALUES(1,?)',(json.dumps(state,ensure_ascii=False),))
