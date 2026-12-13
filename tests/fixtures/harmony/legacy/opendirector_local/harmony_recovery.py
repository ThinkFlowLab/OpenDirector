"""Retain explicit Agent resume identity; observation never resumes execution."""
from copy import deepcopy
import json
from threading import RLock

from opendirector_contracts import ContractError
from opendirector_backend.modules.assistant.rules import fingerprint,require
from opendirector_backend.modules.projects.service import utc_now
from .harmony_agent import AgentInputs


class AgentRecovery:
    def __init__(self,runtime):
        self.runtime=runtime;self.engine=runtime.agent_engine;self.ledger=runtime.assistant
        self.inputs=AgentInputs(runtime.paths.application_paths().data/'assistant'/'resume-requests.sqlite3')
        self.lock=RLock();self.active=set()

    def current(self,pid,rid):
        self.ledger._project(pid)
        with self.ledger.store.transaction() as db:return self.ledger.store.run(db,pid,rid)

    def observed(self,record):
        require(fingerprint(record['request'])==record['fingerprint'] and
            record['request']==dict(contractVersion=1,projectId=record['projectId'],runId=record['runId'],requestId=record['requestId']),
            'AGENT_RECORD_MISMATCH','原恢复请求身份或指纹不符，未继续执行。')
        run=self.current(record['projectId'],record['runId'])
        require(run['sessionId']==record['sessionId'],'AGENT_RECORD_MISMATCH','原恢复请求会话不符。')
        control=self.ledger.control(record['request'])
        with self.lock:processing=record['requestId'] in self.active
        return dict(contractVersion=1,projectId=record['projectId'],request=record['request'],control=control,run=run,
            state='accepted' if control else 'processing' if processing else record['phase'],lastError=record['lastError'])

    def listing(self,pid,rid):
        self.current(pid,rid)
        with self.inputs.transaction() as db:
            rows=[] if db is None else db.execute('SELECT value FROM inputs WHERE project_id=? AND json_extract(value,\'$.runId\')=? ORDER BY serial DESC LIMIT 21',(pid,rid)).fetchall()
        return dict(contractVersion=1,projectId=pid,runId=rid,items=[self.observed(json.loads(row[0])) for row in rows[:20]],olderRecordsRetained=len(rows)>20)

    def resume(self,value):
        self.engine._checked('ResumeRequest',value)
        pid,rid,identity=value['projectId'],value['runId'],value['requestId'];run=self.current(pid,rid)
        with self.lock:
            with self.inputs.transaction(write=True) as db:
                record=self.inputs.get(db,identity)
                if record:require(record['request']==value,'AGENT_CONTROL_ID_REUSED','恢复身份已用于其他请求。')
                else:
                    record=dict(requestId=identity,projectId=pid,sessionId=run['sessionId'],runId=rid,
                        request=deepcopy(value),fingerprint=fingerprint(value),createdAt=utc_now(),phase='prepared',lastError=None)
                    db.execute('INSERT INTO inputs(id,project_id,session_id,value) VALUES(?,?,?,?)',(identity,pid,run['sessionId'],json.dumps(record,ensure_ascii=False)))
            found=self.observed(record)
            if found['control']:return dict(contractVersion=1,projectId=pid,requestId=identity,run=found['run'])
            require(identity not in self.active,'AGENT_INPUT_BUSY','原恢复请求仍在处理，请先读取原记录。')
            self.active.add(identity)
        try:
            context_validation=getattr(self.runtime,'context_validation',None)
            if context_validation:context_validation.read(pid,run['sessionId'])
            with self.inputs.transaction(write=True) as db:
                record=self.inputs.get(db,identity);record.update(phase='unknown',lastError=None);self.inputs.save(db,record)
            result=self.engine.resume(value)
            with self.inputs.transaction(write=True) as db:
                record=self.inputs.get(db,identity);record.update(phase='accepted',lastError=None);self.inputs.save(db,record)
            return result
        except Exception as error:
            with self.inputs.transaction(write=True) as db:
                record=self.inputs.get(db,identity);record['lastError']=getattr(error,'code','AGENT_RESUME_UNKNOWN');self.inputs.save(db,record)
            if isinstance(error,ContractError):raise
            raise ContractError('AGENT_RESUME_UNKNOWN','原恢复请求结果待核对，未更换身份重发。') from None
        finally:
            with self.lock:self.active.discard(identity)
