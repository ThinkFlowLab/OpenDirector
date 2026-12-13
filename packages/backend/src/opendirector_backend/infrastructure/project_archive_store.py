"""SQLite archive adapter: portable facts, rebuilt indexes, atomic store publication."""
from .project_store import table,encode,read_history,read_operation
from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from ..modules.project_archives.model import SCHEMA,require


def capture(session):
    with session.mutex:
        session._check();db=session.connection;db.execute('BEGIN')
        try:
            state=session.store._read(db,session.project_id)
            identities=[dict(id=i,collection=c,lastRevision=r,deleted=bool(d),highestCounters=loads(h)) for i,c,r,d,h in db.execute('SELECT id,collection,last_revision,deleted,highest_counters FROM record_identities ORDER BY id')]
            require(db.execute("SELECT count(*) FROM sqlite_master WHERE name='canvas_action_history'").fetchone()[0]==0 or db.execute('SELECT count(*) FROM canvas_action_history').fetchone()[0]<=100000,'PROJECT_ARCHIVE_TOO_LARGE','工程历史超过 100000 条，无法完整归档。')
            history=read_history(db,limit=100000)
            operations=[read_operation(db,session.store.registry.catalog,row[0]) for row in db.execute('SELECT operation_id FROM operations ORDER BY rowid')]
            value=dict(state=state,identities=identities,history=history,operationHistory=operations,context={})
            session.store.registry.catalog.validate(SCHEMA+'Document',value)
            return value
        finally:db.execute('ROLLBACK')


def validate_document(value,registry):
    registry.catalog.validate(SCHEMA+'Document',value);state=value['state'];registry.validate(state)
    ids={v['id']:v for v in value['identities']};require(len(ids)==len(value['identities']),'PROJECT_ARCHIVE_CORRUPT','对象身份重复。')
    live={v['id']:(d,v) for d in registry.definitions() for v in state[d['collection']]}
    require(len(live)==sum(len(state[d['collection']]) for d in registry.definitions()),'PROJECT_ARCHIVE_CORRUPT','跨集合对象身份重复。')
    for key,row in ids.items():
        definition=registry.definition(row['collection'])
        current=live.get(key)
        require(row['deleted']==(current is None),'PROJECT_ARCHIVE_CORRUPT','对象身份与内容不一致。')
        if current:
            require(current[0]['collection']==row['collection'] and current[1].get('revision')==row['lastRevision'],'PROJECT_ARCHIVE_CORRUPT','对象版本不一致。')
            require(all(row['highestCounters'].get(k,0)>=current[1].get(k,0) for k in definition['monotonicFields']),'PROJECT_ARCHIVE_CORRUPT','对象计数水位无效。')
    require(set(live)<=set(ids),'PROJECT_ARCHIVE_CORRUPT','对象身份缺失。')
    seen=set()
    for h in value['history']:
        require(isinstance(h,dict) and set(h)>={'sequence','id','patches'} and isinstance(h['sequence'],int) and h['sequence']>0 and h['id'] not in seen,'PROJECT_ARCHIVE_CORRUPT','画布操作历史无效。');seen.add(h['id'])
        registry.catalog.validate('urn:opendirector:contracts:v1:canvas#/$defs/HistoryItem',{k:v for k,v in h.items() if k!='patches'})
        for patch in h['patches']:
            require(set(patch)=={'collection','id','before','after','fields'},'PROJECT_ARCHIVE_CORRUPT','历史恢复依据无效。')
            require(patch['collection'] in {'nodes','groups','generationSpecs','references','editorDocuments'},'PROJECT_ARCHIVE_CORRUPT','历史恢复集合不受支持。')
            registry.definition(patch['collection'])
            from ..modules.canvas.history import changed_fields
            before,after=patch['before'],patch['after']
            require(before is not None or after is not None,'PROJECT_ARCHIVE_CORRUPT','历史恢复条目为空。')
            require(patch['fields']==(changed_fields(before,after) if before and after else []),'PROJECT_ARCHIVE_CORRUPT','历史恢复字段不符。')
            for key in ['before','after']:
                if patch[key] is not None:
                    registry.validate_record(patch['collection'],patch[key]);require(patch[key]['id']==patch['id'] and patch[key]['projectId']==state['project']['id'],'PROJECT_ARCHIVE_CORRUPT','历史恢复身份不符。')
    for head in state.get('historyStates',[]):require(set(head['undoIds']+head['redoIds'])<=seen,'PROJECT_ARCHIVE_CORRUPT','撤销历史条目缺失。')
    for record in value['operationHistory']:
        registry.catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/OperationRecord',record)
    return value


def publish(store,document,prepare_files):
    """Caller has cloned and fully validated the portable facts before this call."""
    validate_document(document,store.registry)
    def initialize(session):
        db=session.connection;db.execute('BEGIN IMMEDIATE')
        try:
            db.executemany('INSERT INTO record_identities(id,collection,last_revision,deleted,highest_counters) VALUES(?,?,?,?,?)',[(v['id'],v['collection'],v['lastRevision'],int(v['deleted']),encode(v['highestCounters'])) for v in document['identities']])
            for d in store.registry.definitions():
                db.executemany(f'INSERT INTO {table(d["collection"])} VALUES(?,?,?)',[(v['id'],v.get('revision'),encode(v)) for v in document['state'][d['collection']]])
            if document['history']:
                db.execute('CREATE TABLE canvas_action_history(sequence INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT NOT NULL UNIQUE,payload TEXT NOT NULL)')
                db.executemany('INSERT INTO canvas_action_history VALUES(?,?,?)',[(h['sequence'],h['id'],encode({k:v for k,v in h.items() if k!='sequence'})) for h in document['history']])
            dependencies=store.registry.validate(document['state'])
            db.executemany('INSERT INTO record_dependencies VALUES(?,?,?,?,?,?,?)',[(c,i,d.field,d.target_collection,d.target_id,int(d.required),d.usage) for c,i,d in dependencies])
            store._read(db,session.project_id)
            require(db.execute('PRAGMA integrity_check').fetchone()[0]=='ok','PROJECT_ARCHIVE_CORRUPT','导入数据库校验失败。')
            db.execute('COMMIT')
            prepare_files(session._path.parent)
        except BaseException:
            if db.in_transaction:db.execute('ROLLBACK')
            raise
    store.create(document['state']['project'],initialize=initialize)
