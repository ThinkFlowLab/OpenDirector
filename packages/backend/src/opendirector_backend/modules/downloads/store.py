"""Durable download attempt quotas; no per-chunk canvas changes."""
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
import json,os,sqlite3
from opendirector_contracts import ContractError
from opendirector_connection.filesystem import private_file
LIMITS=dict(files=6,fileBytes=512*1024**2,responseBytes=1024**3,timeoutSeconds=300)
def require(ok,code,message):
 if not ok:raise ContractError(code,message)
class DownloadStore:
 def __init__(self,path):self.path=Path(path);self.lock=RLock();self.initialized=False
 @contextmanager
 def transaction(self):
  with self.lock:
   private_file(self.path)
   db=sqlite3.connect(self.path,timeout=10);db.row_factory=sqlite3.Row
   try:
    if not self.initialized:
     db.executescript('PRAGMA journal_mode=WAL; CREATE TABLE IF NOT EXISTS scopes(id TEXT PRIMARY KEY,project TEXT,limits TEXT,files INTEGER,bytes INTEGER);CREATE TABLE IF NOT EXISTS requests(id TEXT PRIMARY KEY,scope TEXT,project TEXT,fingerprint TEXT);');self.initialized=True
    db.execute('BEGIN IMMEDIATE');yield db;db.commit()
   except BaseException:db.rollback();raise
   finally:db.close()
 def reserve(self,pid,scope,oid,fingerprint):
  with self.transaction() as db:
   old=db.execute('SELECT * FROM requests WHERE id=?',(oid,)).fetchone()
   if old:require(old['scope']==scope and old['project']==pid and old['fingerprint']==fingerprint,'OPERATION_ID_REUSED','下载原操作身份与输入不符。');return
   row=db.execute('SELECT * FROM scopes WHERE id=?',(scope,)).fetchone()
   if row:require(row['project']==pid,'DOWNLOAD_SCOPE_MISMATCH','下载额度属于其他工程。')
   else:db.execute('INSERT INTO scopes VALUES(?,?,?,0,0)',(scope,pid,json.dumps(LIMITS)));row=db.execute('SELECT * FROM scopes WHERE id=?',(scope,)).fetchone()
   require(row['files']<LIMITS['files'] and row['bytes']<LIMITS['responseBytes'],'DOWNLOAD_BUDGET_EXHAUSTED','本次下载文件数量或流量额度已用完。')
   db.execute('UPDATE scopes SET files=files+1 WHERE id=?',(scope,));db.execute('INSERT INTO requests VALUES(?,?,?,?)',(oid,scope,pid,fingerprint))
 def charge(self,pid,scope,count):
  with self.transaction() as db:
   row=db.execute('SELECT * FROM scopes WHERE id=?',(scope,)).fetchone();require(row and row['project']==pid,'DOWNLOAD_SCOPE_MISMATCH','找不到本次下载额度。');new=row['bytes']+count
   db.execute('UPDATE scopes SET bytes=? WHERE id=?',(new,scope))
  require(new<=LIMITS['responseBytes'],'DOWNLOAD_BUDGET_EXHAUSTED','本次累计下载流量超过上限。')
 def usage(self,pid,scope):
  with self.transaction() as db:
   row=db.execute('SELECT * FROM scopes WHERE id=?',(scope,)).fetchone();require(row and row['project']==pid,'DOWNLOAD_SCOPE_MISMATCH','找不到本次下载额度。');return dict(files=row['files'],responseBytes=row['bytes'])
