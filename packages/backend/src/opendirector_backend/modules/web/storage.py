"""Device-private immutable web requests/snapshots and quotas."""
from contextlib import contextmanager
from hashlib import sha256
import json,os,sqlite3
from threading import RLock
from opendirector_contracts import ContractError
from opendirector_connection.filesystem import private_file

LIMITS=dict(searches=6,reads=12,responseBytes=10485760)
def encoded(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def digest(value):return 'sha256:'+sha256(encoded(value).encode()).hexdigest()
def require(ok,code,message):
    if not ok:raise ContractError(code,message)


class WebStore:
    def __init__(self,path):self.path=path;self.lock=RLock()

    @contextmanager
    def transaction(self,write=False):
        with self.lock:
            if not write and not self.path.exists():yield None;return
            if self.path.is_symlink():raise ContractError('WEB_STORE_UNAVAILABLE','联网存储路径不可用。')
            private_file(self.path)
            db=sqlite3.connect(self.path,timeout=10);db.row_factory=sqlite3.Row
            try:
                db.executescript('''PRAGMA secure_delete=ON;
                    CREATE TABLE IF NOT EXISTS scopes(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,binding TEXT NOT NULL,usage TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS requests(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,fingerprint TEXT NOT NULL,value TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS snapshots(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,value TEXT NOT NULL);
                ''');db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                yield db;db.commit()
            except BaseException:db.rollback();raise
            finally:db.close()

    def request(self,pid,rid):
        with self.transaction() as db:
            row=db.execute('SELECT * FROM requests WHERE id=?',(rid,)).fetchone() if db else None
            if row:require(row['project_id']==pid,'WEB_REQUEST_NOT_FOUND','找不到当前工程的网络请求。')
            return json.loads(row['value']) if row else None

    def begin(self,request,binding,fresh):
        with self.transaction(True) as db:
            old=db.execute('SELECT * FROM requests WHERE id=?',(request['requestId'],)).fetchone()
            if old:
                require(old['project_id']==request['projectId'] and old['fingerprint']==digest(request),'WEB_REQUEST_ID_REUSED','网络请求身份已用于不同内容。')
                return json.loads(old['value']),False
            scope=db.execute('SELECT * FROM scopes WHERE id=?',(request['scopeId'],)).fetchone()
            if scope:
                require(scope['project_id']==request['projectId'],'WEB_SCOPE_MISMATCH','联网额度不属于当前工程。')
                require(not fresh or json.loads(scope['binding'])==binding,'WEB_POLICY_CHANGED','联网执行策略与原研究范围不一致。')
                usage=json.loads(scope['usage'])
            else:
                usage=dict(searches=0,reads=0,responseBytes=0)
                db.execute('INSERT INTO scopes VALUES(?,?,?,?)',(request['scopeId'],request['projectId'],encoded(binding),encoded(usage)))
            if fresh:
                key='searches' if request['operation']=='web.search' else 'reads'
                require(usage[key]<binding['limits'][key],'WEB_BUDGET_EXHAUSTED','本次运行的联网次数额度已用完。')
                require(usage['responseBytes']<binding['limits']['responseBytes'],'WEB_BUDGET_EXHAUSTED','本次运行的联网读取体积额度已用完。')
                usage[key]+=1;db.execute('UPDATE scopes SET usage=? WHERE id=?',(encoded(usage),request['scopeId']))
            result=dict(contractVersion=1,projectId=request['projectId'],scopeId=request['scopeId'],requestId=request['requestId'],status='dispatched',data=None,error=None)
            db.execute('INSERT INTO requests VALUES(?,?,?,?)',(request['requestId'],request['projectId'],digest(request),encoded(result)))
            return result,True

    def charge_bytes(self,request,amount):
        with self.transaction(True) as db:
            scope=db.execute('SELECT * FROM scopes WHERE id=?',(request['scopeId'],)).fetchone();usage=json.loads(scope['usage']);binding=json.loads(scope['binding'])
            usage['responseBytes']+=amount;db.execute('UPDATE scopes SET usage=? WHERE id=?',(encoded(usage),request['scopeId']))
        require(usage['responseBytes']<=binding['limits']['responseBytes'],'WEB_BUDGET_EXHAUSTED','联网读取体积超过本次运行额度，已停止读取。')

    def usage(self,pid,scope_id):
        with self.transaction() as db:
            row=db.execute('SELECT * FROM scopes WHERE id=?',(scope_id,)).fetchone() if db else None
            if not row:return dict(searches=0,reads=0,responseBytes=0)
            require(row['project_id']==pid,'WEB_SCOPE_MISMATCH','联网额度不属于当前工程。')
            return json.loads(row['usage'])

    def finish(self,request,*,data=None,error=None,snapshot=None):
        with self.transaction(True) as db:
            row=db.execute('SELECT value FROM requests WHERE id=? AND project_id=?',(request['requestId'],request['projectId'])).fetchone();value=json.loads(row[0])
            if value['status']!='dispatched':return value
            if snapshot:db.execute('INSERT INTO snapshots VALUES(?,?,?)',(snapshot['id'],request['projectId'],encoded(snapshot)))
            value.update(status='failed' if error else 'succeeded',data=data,error=error)
            db.execute('UPDATE requests SET value=? WHERE id=?',(encoded(value),request['requestId']))
            return value

    def snapshot(self,pid,sid):
        with self.transaction() as db:
            row=db.execute('SELECT * FROM snapshots WHERE id=?',(sid,)).fetchone() if db else None
            require(row is not None and row['project_id']==pid,'WEB_SNAPSHOT_NOT_FOUND','找不到当前工程的网页快照。')
            return json.loads(row['value'])
