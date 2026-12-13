"""Durable execution ownership and control identities, separate from business writes."""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import json
from threading import Lock, RLock
from uuid import uuid4
from uuid import UUID, uuid5

from .rules import FINAL, encoded, fingerprint, require
from opendirector_backend.modules.projects.service import utc_now

_execution = ContextVar('opendirector_agent_execution', default=None)


class ExecutionLedger:
    def _init_coordination(self):
        self._guards_lock = Lock()
        self._guards = {}

    @contextmanager
    def execution_guard(self, run_id, *, blocking=True):
        with self._guards_lock:
            guard = self._guards.setdefault(run_id, RLock())
        acquired = guard.acquire(blocking=blocking)
        try:
            yield acquired
        finally:
            if acquired:
                guard.release()

    @contextmanager
    def execution_scope(self, run_id, lease):
        token = _execution.set((str(self.store.path.resolve()), run_id, lease['ownerId'], lease['epoch']))
        try:
            yield
        finally:
            _execution.reset(token)

    def _check_execution(self, db, run_id):
        scope = _execution.get()
        if scope is None:
            return  # Internal admission/reconciliation; never model-controlled.
        row = db.execute('SELECT epoch,owner_id,active FROM execution_owners WHERE run_id=?', (run_id,)).fetchone()
        require(scope[:2] == (str(self.store.path.resolve()), run_id) and row is not None and row['active']
                and (row['owner_id'], row['epoch']) == scope[2:],
                'AGENT_EXECUTION_STALE', '原执行器已失去所有权，不能继续派发或覆盖当前运行。')

    def check_execution(self, project_id, run_id):
        with self.store.transaction() as db:
            self.store.run(db, project_id, run_id)
            self._check_execution(db, run_id)

    def owner_active(self, run_id):
        with self.store.transaction() as db:
            row = db.execute('SELECT active FROM execution_owners WHERE run_id=?', (run_id,)).fetchone() if db else None
        return bool(row and row['active'])

    def control(self, request):
        with self.store.transaction() as db:
            return self._control(db, request) if db else None

    def _control(self, db, request):
        row = db.execute("SELECT value FROM records WHERE kind='run_control' AND external_id=?",
                         (request['requestId'],)).fetchone()
        if row is None:
            return None
        value = json.loads(row[0])
        require(value['request'] == request and value['fingerprint'] == fingerprint(request),
                'AGENT_CONTROL_ID_REUSED', '恢复请求身份已经用于其他运行或请求。')
        return value

    def claim_execution(self, project_id, run_id, owner_id, *, request=None):
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            if request:
                self.store.validate('ResumeRequest', request)
                require(request['projectId'] == project_id and request['runId'] == run_id,
                        'AGENT_RECORD_MISMATCH', '恢复请求不属于目标运行。')
                previous = self._control(db, request)
                if previous:
                    return run, None, previous
                require(run['status'] == 'interrupted' and not run['stopRequested'],
                        'AGENT_RESUME_UNAVAILABLE', '只有未停止的中断运行可以恢复；终态请建立关联的新任务。')
                require(not any(v['status'] in {'unknown','dispatched'} for kind in ('operation_link','tool_call')
                                for v in self._records(db,run_id,kind)),
                        'AGENT_RECONCILIATION_REQUIRED', '请先核对原调用及原操作。')
            else:
                require(run['status'] == 'queued', 'AGENT_STATE_CONFLICT', '新执行器只能占有 queued 运行。')
            previous = db.execute('SELECT * FROM execution_owners WHERE run_id=?', (run_id,)).fetchone()
            require(not previous or not previous['active'], 'AGENT_RUN_OWNED', '原执行器仍在结算，请稍后核对。')
            epoch = previous['epoch'] + 1 if previous else 1
            db.execute('INSERT OR REPLACE INTO execution_owners VALUES(?,?,?,1)', (run_id, epoch, owner_id))
            control = None
            if request:
                # Unique active_project index makes competing/newer work win
                # cleanly; the control and lease roll back with the transition.
                self._change(db, run, 'reconciling', 'explicit_resume')
                self._change(db, run, 'running')
                control = self._record(run, 'run_control', action='resume', request=deepcopy(request),
                    fingerprint=fingerprint(request), executionEpoch=epoch, status='accepted')
                self.store.insert_record(db, control, external=request['requestId'])
                self.store.event(db, run, 'run.resume_accepted', {'controlId':control['id'], 'executionEpoch':epoch})
        return run, dict(ownerId=owner_id, epoch=epoch), control

    def release_execution(self, run_id, lease):
        with self.store.transaction(write=True) as db:
            db.execute('UPDATE execution_owners SET active=0 WHERE run_id=? AND epoch=? AND owner_id=?',
                       (run_id, lease['epoch'], lease['ownerId']))

    def suspend_execution(self, project_id, run_id):
        """Host shutdown parks work; it is not a user request to stop forever."""
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            if run['status'] in FINAL or run['stopRequested'] or run['status']=='interrupted':
                return run
            run.update(status='interrupted', stopReason='host_shutdown')
            self.store.save_run(db, run)
            self.store.event(db, run, 'run.interrupted', {'stopRequested':False})
        return run

    def park_unowned_run(self, project_id, run_id):
        with self.store.transaction(write=True) as db:
            run=self.store.run(db,project_id,run_id)
            if run['status'] in FINAL or run['status']=='interrupted' or self.owner_active(run_id):return run
            for step in self._records(db,run_id,'model_step'):
                if step['status']=='dispatched':
                    step.update(status='interrupted',finishedAt=utc_now());self.store.save_record(db,step)
            for kind in ('operation_link','tool_call'):
                for item in self._records(db,run_id,kind):
                    if item['status']=='dispatched':
                        item['status']='unknown';self.store.save_record(db,item)
            run.update(status='interrupted',stopReason='owner_missing')
            self.store.save_run(db,run)
            self.store.event(db,run,'run.interrupted',{'stopRequested':run['stopRequested']})
        return run

    def open_active_clock(self, project_id, run_id, entry_id):
        with self.store.transaction(write=True) as db:
            self.store.run(db, project_id, run_id)
            self._check_execution(db, run_id)
            db.execute('INSERT INTO active_clocks VALUES(?,?,0,0)', (run_id, entry_id))

    def checkpoint_active_clock(self, project_id, run_id, entry_id, milliseconds):
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            self._check_execution(db, run_id)
            row = db.execute('SELECT * FROM active_clocks WHERE run_id=? AND entry_id=?', (run_id,entry_id)).fetchone()
            require(row is not None and not row['final'], 'AGENT_STATE_CONFLICT', '活跃时间检查点已经结算。')
            self._clock_delta(db, run, entry_id, row['elapsed'], max(milliseconds,row['elapsed']))
        return run

    def _clock_delta(self, db, run, entry_id, before, after):
        if after == before:
            return
        self.store.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Counter', after)
        key=str(uuid5(UUID(entry_id),'active/'+str(after)))
        self._charge(db,run,'activeTimeMs',key,after-before,settlement=True)
        db.execute('UPDATE active_clocks SET elapsed=? WHERE run_id=? AND entry_id=?', (after,run['runId'],entry_id))
        self.store.save_run(db,run)
        self.store.event(db,run,'usage.recorded',{'entryId':entry_id,'activeTimeMs':after-before})

    def recover_pending_call(self, project_id, run_id, call_id, *, reason):
        """Only the fenced reconciler may return an unsubmitted call to pending."""
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            require(run['status'] == 'interrupted' and not self.owner_active(run_id),
                    'AGENT_RUN_OWNED', '原执行器尚未停止，不能重置调用。')
            call = self.store.record(db, run_id, call_id, 'tool_call')
            require(call['status'] in {'unknown','dispatched'}, 'AGENT_STATE_CONFLICT', '该调用不需要恢复。')
            links = [v for v in self._records(db, run_id, 'operation_link') if v['callId'] == call_id]
            accepted=(reason=='accepted_job_wait' and call['intent']['name'] in {'creation_submit','media_edit','timeline_render','motion_render','motion_extract_frame','motion_repair','motion_inspect'} and len(links)==1
                and links[0]['status']=='settled' and links[0]['receipt']['outcome']=='accepted'
                and any(j['operationId']==links[0]['operationId'] for j in self._records(db,run_id,'job_link')))
            require(all(link['status'] == 'prepared' for link in links) or accepted, 'AGENT_UNSETTLED_WORK', '原写入仍待核对。')
            call.update(status='pending', result=None, finishedAt=None)
            self.store.save_record(db, call)
            self.store.event(db, run, 'tool.recovered', {'callId':call_id, 'status':'pending', 'reason':reason})
        return call

    def recover_operation(self, project_id, run_id, link_id, *, receipt, evidence):
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            require(run['status'] == 'interrupted' and not self.owner_active(run_id),
                    'AGENT_RUN_OWNED', '原执行器尚未停止，不能核对并改写其调度记录。')
            link = self.store.record(db, run_id, link_id, 'operation_link')
            if link['status'] in {'settled','not_executed'}:
                return link
            self.store.validate('RecoveryEvidence', evidence)
            if receipt is not None:
                self.store.catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/Receipt', receipt)
                require(receipt['projectId'] == project_id and receipt['operationId'] == link['operationId']
                        and receipt['command'] == link['envelope']['command'],
                        'AGENT_RECORD_MISMATCH', '核对回执不属于原操作。')
                link.update(status='settled', receipt=deepcopy(receipt))
            else:
                if link['status'] == 'prepared' and link.get('recoveryEvidence') is not None:
                    return link
                link.update(status='prepared', recoveryEvidence=deepcopy(evidence))
            self.store.save_record(db, link)
            self.store.event(db, run, 'operation.reconciled', {'linkId':link_id, 'found':receipt is not None})
        return link

    def cancel_prepared_operation(self, project_id, run_id, link_id):
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            require(run['stopRequested'] and not self.owner_active(run_id), 'AGENT_RUN_OWNED', '只能取消已停止且未提交的原操作。')
            link = self.store.record(db, run_id, link_id, 'operation_link')
            if link['status'] == 'not_executed':
                return link
            require(link['status'] == 'prepared', 'AGENT_UNSETTLED_WORK', '已派发操作必须先核对。')
            link.update(status='not_executed')
            self.store.save_record(db, link)
            self.store.event(db, run, 'operation.not_executed', {'linkId':link_id})
        return link

    def recovery_summary(self, project_id, run_id):
        with self.store.transaction() as db:
            run = self.store.run(db, project_id, run_id)
            calls = self._records(db, run_id, 'tool_call')
            links = self._records(db, run_id, 'operation_link')
            owner = db.execute('SELECT active FROM execution_owners WHERE run_id=?', (run_id,)).fetchone()
        active = bool(owner and owner['active'])
        unknown = sum(v['status'] in {'unknown','dispatched'} for v in calls)
        # A missing tool result can coexist with a known or unknown write.
        unknown += sum(v['status'] in {'unknown','dispatched'} and not any(c['id']==v['callId'] and
                       c['status'] in {'unknown','dispatched'} for c in calls) for v in links)
        return dict(completed=sum(v['status']=='succeeded' for v in calls),
                    failed=sum(v['status'] in {'failed','rejected'} for v in calls),
                    notExecuted=sum(v['status']=='not_executed' for v in calls),
                    pending=sum(v['status']=='pending' for v in calls), unknown=unknown,
                    executionActive=active,
                    canResume=run['status']=='interrupted' and not run['stopRequested'] and not unknown and not active
                              and not (run['stopReason'] or '').startswith('reconcile/'))

    def save_recovery_summary(self, project_id, run_id, *, blocked=None):
        summary = self.recovery_summary(project_id, run_id)
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            if run['status'] != 'interrupted':
                return run, summary
            text = f"已完成 {summary['completed']} 项；失败 {summary['failed']} 项；未执行 {summary['notExecuted']} 项；待执行 {summary['pending']} 项；待核对 {summary['unknown']} 项。"
            reason = 'reconcile/'+blocked if blocked else ('reconciliation_required' if summary['unknown'] else 'awaiting_resume')
            if blocked:
                summary['canResume'] = False
                text += ' 原操作尚不能确认（'+blocked+'）。'
            if run['summary'] != text or run['stopReason'] != reason:
                run.update(summary=text, stopReason=reason)
                self.store.save_run(db, run)
                self.store.event(db, run, 'run.reconciled', summary)
        return run, summary
