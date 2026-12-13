"""Text-only application admission over the shared model service and Agent loop.

Retained input requests are device state. They contain no model credentials and
are separate from the formal Agent ledger; lookup never dispatches execution.
"""
from contextlib import contextmanager
from copy import deepcopy
import json
import os
import sqlite3
from threading import RLock

from opendirector_contracts import ContractError
from opendirector_backend.modules.assistant.rules import fingerprint, require, encoded
from opendirector_backend.modules.assistant.composer import check_parts
from opendirector_backend.modules.projects.service import utc_now


class AgentInputs:
    def __init__(self,path):
        self.path=path;self.lock=RLock()

    @contextmanager
    def transaction(self,*,write=False):
        with self.lock:
            if not write and not self.path.exists():
                yield None;return
            self.path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
            os.chmod(self.path.parent,0o700)
            fd=os.open(self.path,os.O_CREAT|os.O_RDWR,0o600);os.close(fd);os.chmod(self.path,0o600)
            db=sqlite3.connect(self.path,timeout=10)
            try:
                db.execute('PRAGMA synchronous=FULL')
                db.execute('CREATE TABLE IF NOT EXISTS inputs(serial INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT UNIQUE NOT NULL,project_id TEXT NOT NULL,session_id TEXT NOT NULL,value TEXT NOT NULL)')
                db.execute('CREATE INDEX IF NOT EXISTS input_session ON inputs(project_id,session_id,serial)')
                db.commit();db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                yield db;db.commit()
            except BaseException:db.rollback();raise
            finally:db.close()

    @staticmethod
    def get(db,identity):
        row=db.execute('SELECT value FROM inputs WHERE id=?',(identity,)).fetchone() if db else None
        return json.loads(row[0]) if row else None

    @staticmethod
    def save(db,value):
        db.execute('UPDATE inputs SET value=? WHERE id=?',(json.dumps(value,ensure_ascii=False),value['requestId']))


class TextAgentApplication:
    def __init__(self,runtime):
        self.runtime=runtime;self.engine=runtime.agent_engine;self.ledger=runtime.assistant
        self.inputs=AgentInputs(runtime.paths.application_paths().data/'assistant'/'inputs.sqlite3')
        self.lock=RLock();self.submitting=set()

    def identity(self,value):
        self.runtime.nodes.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',value)

    def textual(self,value):
        require(all(p.get('type')!='reference' or p.get('kind')=='text' for p in value.get('parts',[])),
                'CAPABILITY_UNAVAILABLE','3D 仅支持正式文本参考，媒体参考尚未接入；原输入保留。')

    def references(self,pid,value):
        for reference in value.get('references',[]):
            _state,node,result,asset=self.runtime.agent_tools.reads.node_context(pid,reference['nodeId'])
            require(node['kind']=='text','CAPABILITY_UNAVAILABLE','3D 仅支持正式文本参考，未继续发送。')
            if reference['resultVersionId'] is not None:
                detail=self.runtime.agent_tools.reads.queries.execute(dict(contractVersion=1,projectId=pid,
                    query='node.result_detail',payload=dict(nodeId=node['id'],resultVersionId=reference['resultVersionId'])))
                result,asset=detail['result'],detail['asset']
            require(result is not None and asset is not None and asset['kind']=='text',
                    'AGENT_REFERENCE_UNAVAILABLE','参考节点尚无正式文本，请先保存正文。')
            self.runtime.agent_tools.reads.asset_entry(pid,asset['id'])

    def session(self,value):
        return self.engine.create_session(value)

    def draft(self,value):
        self.engine._checked('DraftSaveRequest',value);self.textual(value['draft'])
        self.ledger._project(value['projectId'])
        result=self.ledger.save_draft(value['projectId'],value['sessionId'],value['draft'],value['expectedRevision'])
        return dict(contractVersion=1,projectId=value['projectId'],session=result)

    def prepare(self,value):
        self.engine._checked('SubmitRequest',value);self.textual(value['input']);check_parts(value['input'])
        require(value['input']['text'].strip(),'INVALID_ARGUMENT','请输入消息。')
        pid=value['input']['projectId'];sid=value['input']['sessionId'];identity=value['input']['requestId']
        self.ledger._project(pid)
        with self.ledger.store.transaction() as db:session=self.ledger.store.session(db,pid,sid)
        digest=fingerprint(value)
        # The lock covers only private admission metadata, never model I/O.
        with self.lock:
            with self.inputs.transaction() as db:old=self.inputs.get(db,identity)
            if old:
                require(old['requestFingerprint']==digest,'AGENT_REQUEST_ID_REUSED','原 requestId 已用于不同的输入，请核对原请求。')
                return self.observed(old)
            self.references(pid,value['input'])
            context_validation=getattr(self.runtime,'context_validation',None)
            if context_validation:context_validation.read(pid,sid)
            binding,_config=self.engine._model(value['modelId'])
            original=dict(requestId=identity,projectId=pid,sessionId=sid,request=deepcopy(value),
                requestFingerprint=digest,modelBinding=binding,draftRevision=session['revision'],createdAt=utc_now(),phase='prepared',attempts=0,lastError=None)
            original['preparedFingerprint']=self.prepared_fingerprint(original)
            with self.inputs.transaction(write=True) as db:
                old=self.inputs.get(db,identity)
                if old:
                    require(old['requestFingerprint']==digest,'AGENT_REQUEST_ID_REUSED','原输入身份已被使用。')
                    original=old
                else:db.execute('INSERT INTO inputs(id,project_id,session_id,value) VALUES(?,?,?,?)',
                    (identity,pid,sid,json.dumps(original,ensure_ascii=False)))
        return self.observed(original)

    def observed(self,record):
        self.check_record(record)
        pid=record['projectId'];identity=record['requestId'];run=None
        with self.ledger.store.transaction() as db:
            row=db.execute('SELECT value FROM runs WHERE request_id=? AND project_id=?',(identity,pid)).fetchone() if db else None
            if row:run=json.loads(row[0])
        if run:
            require(run['inputFingerprint']==fingerprint(record['request']['input']) and
                    run['model']==record['modelBinding'] and run['sessionId']==record['sessionId'] and
                    run['authorization']['mode']==record['request']['mode'],
                    'AGENT_RECORD_MISMATCH','原输入与已接受的运行身份不符。')
        with self.lock:processing=identity in self.submitting
        return dict(contractVersion=1,projectId=pid,input=record,run=run,processing=processing,
                    state='accepted' if run else 'processing' if processing else record['phase'])

    @staticmethod
    def prepared_fingerprint(record):
        return fingerprint({key:record[key] for key in ['requestFingerprint','modelBinding','draftRevision']})

    def check_record(self,record):
        require(fingerprint(record['request'])==record['requestFingerprint'] and
                self.prepared_fingerprint(record)==record['preparedFingerprint'] and
                record['request']['input']['projectId']==record['projectId'] and
                record['request']['input']['sessionId']==record['sessionId'] and
                record['request']['input']['requestId']==record['requestId'],
                'AGENT_RECORD_MISMATCH','保留输入的身份或指纹不符，未继续提交。')

    def lookup(self,pid,identity):
        self.identity(pid);self.identity(identity);self.ledger._project(pid)
        with self.inputs.transaction() as db:record=self.inputs.get(db,identity)
        require(record is not None and record['projectId']==pid,'AGENT_INPUT_NOT_FOUND','当前项目没有该保留输入。')
        return self.observed(record)

    def listing(self,pid,sid,before=0):
        self.identity(pid);self.identity(sid);self.ledger._project(pid)
        require(type(before) is int and 0<=before<=9007199254740991,'INVALID_ARGUMENT','输入续读游标无效。')
        with self.ledger.store.transaction() as db:self.ledger.store.session(db,pid,sid)
        with self.inputs.transaction() as db:
            rows=[] if db is None else db.execute('SELECT serial,value FROM inputs WHERE project_id=? AND session_id=? AND serial<? ORDER BY serial DESC LIMIT 21',(pid,sid,before or 9007199254740991)).fetchall()
        items=[];size=0;last=before
        for serial,raw in rows[:20]:
            item=self.observed(json.loads(raw));length=len(encoded(item).encode())
            if items and size+length>2*1024*1024:break
            items.append(item);size+=length;last=serial
        return dict(contractVersion=1,projectId=pid,sessionId=sid,items=items,
                    nextCursor=last if len(rows)>len(items) else None)

    def discard(self,pid,identity):
        # A same-host fence proves this request has no executor and no accepted
        # Run. Model I/O only starts after durable Run admission in AgentRuntime.
        with self.lock:
            found=self.lookup(pid,identity)
            require(not found['processing'] and found['run'] is None,'AGENT_INPUT_BUSY','原输入已接受或仍在处理，请先核对原运行。')
            with self.inputs.transaction(write=True) as db:
                record=self.inputs.get(db,identity);record.update(phase='cancelled',lastError=None);self.inputs.save(db,record)
        return self.observed(record)

    def submit(self,value,*,origin='ui'):
        observed=self.prepare(value);record=observed['input'];identity=record['requestId'];pid=record['projectId']
        if observed['run'] is not None:return dict(contractVersion=1,projectId=pid,run=observed['run'])
        with self.lock:
            require(identity not in self.submitting,'AGENT_INPUT_BUSY','原输入仍在处理中，请查询原记录。')
            with self.inputs.transaction() as db:current=self.inputs.get(db,identity)
            self.check_record(current)
            require(current['phase']!='cancelled','AGENT_INPUT_CANCELLED','该未接受输入已结束，请明确发起新的输入。')
            self.submitting.add(identity)
        try:
            with self.inputs.transaction(write=True) as db:
                record=self.inputs.get(db,identity);record.update(phase='unknown',attempts=record['attempts']+1,lastError=None)
                self.check_record(record)
                self.inputs.save(db,record)
            request=deepcopy(record['request']);request['modelId']=record['modelBinding']['modelId']
            self.references(pid,request['input'])
            return self.engine.submit(request,origin=origin,expected_model=record['modelBinding'])
        except Exception as error:
            with self.inputs.transaction(write=True) as db:
                record=self.inputs.get(db,identity)
                record['lastError']=getattr(error,'code','AGENT_SUBMIT_UNKNOWN');self.inputs.save(db,record)
            if isinstance(error,ContractError):raise
            raise ContractError('AGENT_SUBMIT_UNKNOWN','输入接受结果未知，请查询原记录；原输入与草稿保留。') from None
        finally:
            with self.lock:self.submitting.discard(identity)

    def model_action(self,value):
        self.runtime.models.checked('Action',value)
        require(value['action']!='voices','CAPABILITY_UNAVAILABLE','3C 尚未开放音频模型。')
        if 'config' in value:require(value['config']['kind']=='text','CAPABILITY_UNAVAILABLE','3C 仅开放文本模型配置。')
        return self.runtime.models.action(value)

    def artifact_value(self,pid,link,offset=0):
        receipt=link['receipt'];location=receipt['location']
        value=dict(operationId=link['operationId'],nodeId=location['nodeId'],
                   resultVersionId=location['resultVersionId'],command=receipt['command'],content=None,error=None)
        if location['resultVersionId']:
            try:
                detail,*_=self.runtime.agent_tools.reads.history(pid,dict(mode='detail',nodeId=location['nodeId'],
                                        resultVersionId=location['resultVersionId'],offset=offset,limit=4096),4096)
                value.update(content=detail['content'],asset=detail['asset'],assetStatus=detail['assetStatus'])
            except ContractError as error:value['error']=error.code
        return value

    def artifacts(self,pid,rid,after=0):
        self.identity(pid);self.identity(rid);self.ledger._project(pid)
        require(type(after) is int and 0<=after<=9007199254740991,'INVALID_ARGUMENT','成果续读游标无效。')
        with self.ledger.store.transaction() as db:
            self.ledger.store.run(db,pid,rid)
            rows=db.execute("SELECT serial,value FROM records WHERE run_id=? AND kind='operation_link' AND serial>? "
                "AND json_extract(value,'$.status')='settled' AND json_extract(value,'$.receipt.outcome')='applied' "
                "AND json_extract(value,'$.receipt.command') IN ('node.create','node.save_text') ORDER BY serial LIMIT 21",(rid,after)).fetchall()
        return dict(contractVersion=1,projectId=pid,runId=rid,items=[self.artifact_value(pid,json.loads(row[1])) for row in rows[:20]],
                    nextCursor=rows[19][0] if len(rows)>20 else None)

    def artifact(self,pid,rid,operation_id,offset=0):
        self.identity(pid);self.identity(rid);self.identity(operation_id);self.ledger._project(pid)
        require(type(offset) is int and 0<=offset<=9007199254740991,'INVALID_ARGUMENT','正文读取偏移无效。')
        with self.ledger.store.transaction() as db:
            self.ledger.store.run(db,pid,rid)
            row=db.execute("SELECT value FROM records WHERE run_id=? AND kind='operation_link' AND external_id=?",(rid,operation_id)).fetchone()
        require(row is not None,'AGENT_RECORD_NOT_FOUND','当前运行没有该正式操作。')
        link=json.loads(row[0])
        require(link['status']=='settled' and link['receipt']['outcome']=='applied' and
                link['receipt']['command'] in {'node.create','node.save_text'},'AGENT_RECORD_MISMATCH','该操作尚无正式文本成果。')
        return dict(contractVersion=1,projectId=pid,runId=rid,item=self.artifact_value(pid,link,offset))
