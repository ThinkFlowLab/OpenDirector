"""Application-private original requests; observing recovery never replays a write."""
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
import stat
from threading import RLock
import time
from uuid import UUID,uuid5

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from opendirector_connection.discovery import data_key
from opendirector_connection.private_files import LinuxPrivateRequestFiles
from opendirector_backend.kernel.commands import ReceiptUnknown,creation_project_id,request_fingerprint
from .platform import PrivatePosixHostPlatform

COMMAND='urn:opendirector:contracts:v1:commands#/$defs/'
NAMESPACE=UUID('c73cc0df-e704-41eb-a6d5-139c5858c209')
class RequestJournal:
    def __init__(self,paths,commands):
        self.paths,self.commands=paths,commands
        self.catalog=commands.catalog;self.data_key=data_key(paths)
        self.root=paths.config/'hosts'/self.data_key/'requests'
        self.path=self.root/'requests.sqlite3'
        self.mutex=RLock();self.active=set()
        self.platform=PrivatePosixHostPlatform();self.files=LinuxPrivateRequestFiles()

    @contextmanager
    def _connection(self):
        if self.root.resolve()!=self.root:raise ContractError('REQUEST_JOURNAL_UNAVAILABLE','Request directory must be application-owned')
        self.files.directory(self.root)
        fd=os.open(self.path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
        try:
            info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:
                raise ContractError('REQUEST_JOURNAL_UNAVAILABLE','Request database must be private and owned by the application')
        finally:os.close(fd)
        connection=sqlite3.connect(self.path,timeout=5)
        try:
            connection.row_factory=sqlite3.Row
            connection.execute('PRAGMA synchronous=FULL')
            version=connection.execute('PRAGMA user_version').fetchone()[0]
            if version==0:
                connection.execute('BEGIN IMMEDIATE')
                version=connection.execute('PRAGMA user_version').fetchone()[0]
                if version==0:
                    if connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchone():
                        raise ContractError('REQUEST_JOURNAL_UNAVAILABLE','Unknown request database format; preserved without overwrite')
                    connection.execute('CREATE TABLE requests (id TEXT PRIMARY KEY, value TEXT NOT NULL CHECK(json_valid(value)))')
                    connection.execute('PRAGMA user_version=1');connection.commit()
                    self.platform.sync_directory(self.root)
            if connection.execute('PRAGMA user_version').fetchone()[0]!=1:
                raise ContractError('REQUEST_JOURNAL_UNAVAILABLE','Unsupported request database format; preserved without overwrite')
            with connection:yield connection
        except ContractError:raise
        except (sqlite3.DatabaseError,OSError,ValueError,KeyError,TypeError) as error:
            raise ContractError('REQUEST_JOURNAL_UNAVAILABLE','Request journal is unavailable; original files are preserved') from error
        finally:connection.close()

    @contextmanager
    def _db(self):
        try:
            with self._connection() as connection:yield connection
        except ContractError:raise
        except (sqlite3.DatabaseError,OSError,ValueError,KeyError,TypeError) as error:
            raise ContractError('REQUEST_JOURNAL_UNAVAILABLE','Request journal is unavailable; original files are preserved') from error

    def _validate_command(self,command):
        self.catalog.validate(COMMAND+'ReplayableCommand',command)
        definition=self.commands.definitions.get(command['command'])
        if not definition:raise ContractError('CAPABILITY_UNAVAILABLE','Command is not installed')
        self.catalog.validate(definition.schema_ref,command)
        ids=[(v['objectType'],v['id']) for v in command['expectedVersions']]
        if len(ids)!=len(set(ids)):raise ContractError('INVALID_ARGUMENT','Duplicate expectedVersions identity')
        return command

    def _identity(self,command):
        return str(uuid5(NAMESPACE,(command['projectId'] or 'creation')+':'+command['operationId']))

    def _receipt(self,request,receipt):
        self.catalog.validate(COMMAND+'Receipt',receipt)
        pid=request['projectId'] or creation_project_id(request['operationId'])
        if receipt['projectId']!=pid or receipt['operationId']!=request['operationId'] or receipt['command']!=request['command']:
            raise ContractError('RECEIPT_UNKNOWN','Receipt identity differs from the original request')
        return receipt

    def _decode(self,row):
        if row is None:raise ContractError('REQUEST_NOT_FOUND','Retained request not found')
        value=loads(row['value']);command=self._validate_command(value['request'])
        if (value['formatVersion']!=1 or value['dataKey']!=self.data_key or value['id']!=row['id'] or
            value['id']!=self._identity(command) or value['requestFingerprint']!=request_fingerprint(command) or
            value['state'] not in {'prepared','submitting','unknown','confirmed','refused','cancelled'}):
            raise ContractError('REQUEST_JOURNAL_UNAVAILABLE','Retained request identity or format differs')
        if value['state']=='confirmed':self._receipt(command,value['receipt'])
        return value

    def _read(self,db,identity):
        self.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',identity)
        return self._decode(db.execute('SELECT id,value FROM requests WHERE id=?',(identity,)).fetchone())

    def _save(self,db,value):
        db.execute('INSERT INTO requests VALUES (?,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value',
                   (value['id'],json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':'))))

    def _view(self,value):
        value=deepcopy(value)
        if value['state']=='submitting' and value['id'] not in self.active:value['state']='unknown'
        value['processing']=value['id'] in self.active
        value['targetProjectId']=value['request']['projectId'] or creation_project_id(value['request']['operationId'])
        return value

    def listing(self):
        with self.mutex:
            try:
                with self._db() as db:
                    values=[self._view(self._decode(row)) for row in db.execute('SELECT id,value FROM requests ORDER BY rowid')]
                issues=[]
            except (ContractError,OSError,sqlite3.DatabaseError,KeyError,TypeError) as error:
                values=[];issues=[{'code':'REQUEST_JOURNAL_UNAVAILABLE','message':'原请求记录不可读取，文件已保留，请复制报告后核对。'}]
            return {'contractVersion':1,'dataKey':self.data_key,'requests':[v for v in values if not v['acknowledged'] and v['state']!='cancelled'],
                    'recent':[v for v in values if v['acknowledged'] or v['state']=='cancelled'][-10:],'issues':issues}

    def prepare(self,command):
        command=self._validate_command(deepcopy(command));identity=self._identity(command)
        with self.mutex, self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT id,value FROM requests WHERE id=?',(identity,)).fetchone()
            if row:
                value=self._decode(row)
                if value['requestFingerprint']!=request_fingerprint(command):raise ContractError('OPERATION_ID_REUSED','A different request is already retained')
            else:
                value={'formatVersion':1,'id':identity,'dataKey':self.data_key,'request':command,
                       'requestFingerprint':request_fingerprint(command),'state':'prepared','receipt':None,
                       'failure':None,'lastCheck':None,'attempts':0,'acknowledged':False}
                self._save(db,value)
        # A command may have been completed through another public client.
        return self.reconcile(identity)

    def get(self,identity):
        with self.mutex,self._db() as db:return self._view(self._read(db,identity))

    def _lookup(self,value):
        request=value['request'];pid=request['projectId'] or creation_project_id(request['operationId'])
        result=self.commands.operation({'contractVersion':1,'projectId':request['projectId'],'query':'operation.get',
                                        'payload':{'operationId':request['operationId']}})
        if result['status']=='found':
            original=self.commands.projects.store.operation(pid,request['operationId'])
            if original['requestFingerprint']!=value['requestFingerprint']:
                raise ContractError('OPERATION_ID_REUSED','The public operation ledger contains another request')
            return self._receipt(request,result['receipt'])
        return None

    def reconcile(self,identity):
        with self.mutex,self._db() as db:
            value=self._read(db,identity)
            if identity in self.active:return self._view(value)
            if value['state'] in {'confirmed','refused','cancelled'}:return self._view(value)
            try:
                receipt=self._lookup(value)
                value['lastCheck']='found' if receipt else 'not_found'
                if receipt:value.update(state='confirmed',receipt=receipt,failure=None)
                elif value['state']!='prepared':value['state']='unknown'
            except ContractError as error:
                if error.code!='OPERATION_ID_REUSED':raise
                value.update(state='refused',failure={'code':error.code,'message':error.message})
            self._save(db,value);return self._view(value)

    def submit(self,identity,*,origin):
        value=self.reconcile(identity)
        with self.mutex,self._db() as db:
            db.execute('BEGIN IMMEDIATE');value=self._read(db,identity)
            if identity in self.active:raise ContractError('REQUEST_BUSY','Original request is processing; query it before retrying')
            if value['state'] in {'confirmed','refused'}:return self._view(value)
            if value['state']=='cancelled':raise ContractError('REQUEST_CANCELLED','This unsent request was cancelled')
            value.update(state='submitting',attempts=value['attempts']+1,failure=None);self._save(db,value)
            db.commit();self.active.add(identity)
        try:
            try:
                receipt=self.commands.submit(value['request'],origin=origin)
                self._receipt(value['request'],receipt)
            except ReceiptUnknown as error:
                self._finish(identity,state='unknown',failure={'code':error.code,'message':error.message})
            except ContractError as error:
                # A definitive public transport refusal is distinct from a durable business receipt.
                self._finish(identity,state='refused' if error.code in {'OPERATION_ID_REUSED','UNSUPPORTED_VERSION','SCHEMA_VALIDATION_FAILED','INVALID_ARGUMENT','CAPABILITY_UNAVAILABLE','PROJECT_UNAVAILABLE'} else 'unknown',failure={'code':error.code,'message':error.message})
            except BaseException:
                self._finish(identity,state='unknown');raise
            else:self._finish(identity,state='confirmed',receipt=receipt,failure=None,lastCheck='found')
        finally:
            with self.mutex:self.active.discard(identity)
        return self.get(identity)

    def _finish(self,identity,**values):
        with self.mutex,self._db() as db:
            value=self._read(db,identity);value.update(values);self._save(db,value)

    def acknowledge(self,identity,fingerprint):
        with self.mutex,self._db() as db:
            value=self._read(db,identity)
            if value['requestFingerprint']!=fingerprint:raise ContractError('OPERATION_ID_REUSED','Acknowledgement identity differs')
            if value['state'] not in {'confirmed','refused'}:raise ContractError('REQUEST_UNCONFIRMED','Only confirmed outcomes can be acknowledged')
            value['acknowledged']=True;self._save(db,value);return self._view(value)

    def cancel(self,identity):
        with self.mutex,self._db() as db:
            db.execute('BEGIN IMMEDIATE');value=self._read(db,identity)
            if value['state']!='prepared' or identity in self.active:
                raise ContractError('REQUEST_ALREADY_SENT','A sent or unknown request must be reconciled, not cancelled')
            receipt=self._lookup(value)
            if receipt:value.update(state='confirmed',receipt=receipt,lastCheck='found')
            else:value.update(state='cancelled',acknowledged=True)
            self._save(db,value);return self._view(value)
