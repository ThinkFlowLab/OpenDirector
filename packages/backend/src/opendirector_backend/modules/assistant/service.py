"""Agent ledger application boundary; execution is added in later M8 steps.

Every method settles its own short transaction before returning. None calls a
model, dispatches a project command, waits for a Job, or resumes an engine.
"""
from copy import deepcopy
from datetime import datetime, timezone
import json
from uuid import uuid4

from opendirector_contracts import ContractError
from opendirector_backend.modules.projects.service import utc_now
from .rules import (ASSISTANT, ACTIVE, FINAL, TRANSITIONS, DEFAULT_BUDGET,
                    encoded, fingerprint, require)
from .coordination import ExecutionLedger
from .job_ledger import JobLedger
from .composer import empty_draft, check_draft, check_parts


def identity():
    return str(uuid4())


class AgentService(ExecutionLedger, JobLedger):
    def __init__(self, store, projects):
        self.store = store
        self.projects = projects
        self._init_coordination()

    def _project(self, project_id):
        self.store.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id', project_id)
        self.projects.require_active(project_id)
        self.projects.store.summary(project_id)

    def create_session(self, project_id, title='新对话'):
        self._project(project_id)
        now = utc_now()
        value = dict(sessionId=identity(), projectId=project_id, revision=1,
                     title=title, draft=empty_draft(), contextEpoch=0, createdAt=now, updatedAt=now)
        self.store.validate('Session', value)
        with self.store.transaction(write=True) as db:
            db.execute('INSERT INTO sessions(id,project_id,value) VALUES(?,?,?)',
                       (value['sessionId'], project_id, encoded(value)))
        return value

    def save_draft(self, project_id, session_id, draft, expected_revision):
        self._project(project_id)
        self.store.validate('ComposerDraft',draft)
        draft=check_draft(draft)
        with self.store.transaction(write=True) as db:
            value = self.store.session(db, project_id, session_id)
            require(value['revision'] == expected_revision, 'VERSION_CONFLICT', 'Agent session changed')
            value.update(draft=draft, revision=value['revision'] + 1, updatedAt=utc_now())
            self.store.save_session(db, value)
        return value

    def accept(self, request, *, model, tool_catalog, authorization,
               budget=None, skills=(), skill_snapshots=(), reference_snapshots=(), network_snapshot=None, library_snapshots=(), origin='internal'):
        """Internal durable admission seam, NOT a publicly callable executor."""
        self.store.validate('Input', request)
        check_parts(request)
        self._project(request['projectId'])
        digest = fingerprint(request)
        with self.store.transaction(write=True) as db:
            previous = db.execute('SELECT fingerprint,value FROM runs WHERE request_id=?',
                                  (request['requestId'],)).fetchone()
            if previous:
                require(previous['fingerprint'] == digest, 'AGENT_REQUEST_ID_REUSED',
                        'requestId already belongs to different input')
                return json.loads(previous['value'])
            session = self.store.session(db, request['projectId'], request['sessionId'])
            require(not db.execute('SELECT 1 FROM runs WHERE project_id=? AND status IN '
                    "('queued','running','waiting_jobs','reconciling','stopping')",
                    (request['projectId'],)).fetchone(), 'AGENT_PROJECT_BUSY',
                    'This project already has an active Agent run')
            # A new intent must not evade unresolved writes left by an old run.
            unresolved = db.execute("SELECT r.value FROM records r JOIN runs u ON u.id=r.run_id "
                                    "WHERE u.project_id=? AND r.kind='operation_link'",
                                    (request['projectId'],)).fetchall()
            require(not any(json.loads(row[0])['status'] in {'dispatched', 'unknown'} for row in unresolved),
                    'AGENT_RECONCILIATION_REQUIRED', 'Reconcile the original operation before accepting new work')
            require(not db.execute("SELECT 1 FROM runs WHERE session_id=? AND status='interrupted'",(session['sessionId'],)).fetchone(),
                    'AGENT_SESSION_UNSETTLED','会话仍有中断运行，请先恢复或停止该运行；也可以新建会话。')
            if request['previousRunId']:
                previous_run = self.store.run(db, request['projectId'], request['previousRunId'])
                require(previous_run['sessionId'] == request['sessionId'], 'AGENT_RECORD_MISMATCH',
                        'Previous run belongs to another session')
            self.store.validate('ModelBinding', model)
            self.store.validate('ToolCatalogBinding', tool_catalog)
            self.store.validate('Authorization', authorization)
            require(set(authorization['toolNames']) <= set(tool_catalog['toolNames']),
                    'AGENT_TOOL_SCOPE', 'Authorization exceeds the frozen tool catalog')
            now = utc_now()
            run = dict(runId=identity(), requestId=request['requestId'], sessionId=request['sessionId'],
                       projectId=request['projectId'], revision=1, input=deepcopy(request),
                       inputFingerprint=digest, origin=origin, model=deepcopy(model),
                       toolCatalog=deepcopy(tool_catalog), authorization=deepcopy(authorization),
                       budget=deepcopy(DEFAULT_BUDGET if budget is None else budget),
                       usage=dict(modelRequests=0, toolCalls=0, jobs=0, activeTimeMs=0),
                       status='queued', stopRequested=False, stopReason=None, completion='pending',
                       summary='', createdAt=now, updatedAt=now, finishedAt=None)
            self.store.validate('Run', run)
            db.execute('INSERT INTO runs(id,request_id,project_id,session_id,status,fingerprint,value) VALUES(?,?,?,?,?,?,?)',
                       (run['runId'], run['requestId'], run['projectId'], run['sessionId'],
                        run['status'], digest, encoded(run)))
            require(len(library_snapshots)==len(request.get('motionLibraries',[])), 'AGENT_RECORD_MISMATCH', '动效库引用缺少固定依据。')
            for selection,item in zip(request.get('motionLibraries',[]),library_snapshots):
                self.store.catalog.validate('urn:opendirector:contracts:v1:motion-library#/$defs/Item',item)
                require(all(item[k]==v for k,v in selection.items()),'AGENT_RECORD_MISMATCH','动效库版本不属于本次输入。')
                facts=dict(objectVersions=[],selections=[],snapshot=dict(scope='motion_library_input',item=deepcopy(item)))
                evidence=self._record(run,'read_basis',**facts,fingerprint=fingerprint(facts))
                self.store.insert_record(db,evidence)
                self.store.event(db,run,'basis.saved',{'basisRef':evidence['id']})
            for skill in skills:
                self.store.validate('SkillInput', skill)
            if request.get('skill') is not None:
                require(len(skills)==len(skill_snapshots)==1,'AGENT_RECORD_MISMATCH','技能选择缺少固定内容。')
                selected=request['skill'];snapshot=skill_snapshots[0];skill=skills[0]
                self.store.catalog.validate('urn:opendirector:contracts:v1:skills#/$defs/GetResponse',snapshot)
                meta=snapshot['skill'];document=snapshot['document']
                require(selected['skillId']==meta['skillId']==skill['skillId'] and
                        (selected['version'] is None or selected['version']==meta['version']) and
                        skill['version']==str(meta['version']) and skill['source']==meta['source'] and
                        skill['instructions']==document['instructions'] and meta['fingerprint']==fingerprint(document) and
                        skill['resources']==[dict(resourceId=r['path'],fingerprint=fingerprint(r['content'])) for r in document['resources']],
                        'AGENT_RECORD_MISMATCH','技能内容与本次选择或固定版本不符。')
            require(not skill_snapshots or len(skill_snapshots)==len(skills),'AGENT_RECORD_MISMATCH','技能快照数量不符。')
            for index,skill in enumerate(skills):
                evidence=self._record(run,'skill_evidence',input=deepcopy(skill),fingerprint=fingerprint(skill))
                if skill_snapshots:evidence['snapshot']=deepcopy(skill_snapshots[index])
                self.store.insert_record(db,evidence)
            if reference_snapshots:
                require(len(reference_snapshots)==len(request['references']),'AGENT_RECORD_MISMATCH','引用快照数量不符。')
                for original,snapshot in zip(request['references'],reference_snapshots):
                    require(snapshot['scope']=='input_reference' and snapshot['nodeId']==original['nodeId'] and
                            (original['resultVersionId'] is None or snapshot['resultVersionId']==original['resultVersionId']),
                            'AGENT_RECORD_MISMATCH','引用快照不属于本次输入。')
                    facts=dict(objectVersions=[],selections=[],snapshot=deepcopy(snapshot))
                    evidence=self._record(run,'read_basis',**facts,fingerprint=fingerprint(facts))
                    self.store.insert_record(db,evidence)
                    self.store.event(db,run,'basis.saved',{'basisRef':evidence['id']})
            if network_snapshot is not None:
                facts=dict(objectVersions=[],selections=[],snapshot=dict(scope='web_configuration',binding=deepcopy(network_snapshot)))
                evidence=self._record(run,'read_basis',**facts,fingerprint=fingerprint(facts))
                self.store.insert_record(db,evidence)
                self.store.event(db,run,'basis.saved',{'basisRef':evidence['id']})
            self._message(db, run, 'user', request['text'])
            # Accepting input does not clear a different draft or change context.
            session.update(revision=session['revision'] + 1, updatedAt=now)
            self.store.save_session(db, session)
            self.store.event(db, run, 'run.accepted', {'requestId':run['requestId']})
        return run

    @staticmethod
    def _record(run, kind, **values):
        return dict(id=identity(), runId=run['runId'], projectId=run['projectId'],
                    createdAt=utc_now(), kind=kind, **values)

    def _message(self, db, run, role, text):
        value = dict(messageId=identity(), sessionId=run['sessionId'], runId=run['runId'],
                     projectId=run['projectId'], role=role, text=text, createdAt=utc_now())
        self.store.validate('Message', value)
        db.execute('INSERT INTO messages(id,session_id,run_id,role,value) VALUES(?,?,?,?,?)',
                   (value['messageId'], run['sessionId'], run['runId'], role, encoded(value)))

    def _change(self, db, run, status, reason=None):
        require(status in TRANSITIONS.get(run['status'], set()), 'AGENT_STATE_CONFLICT',
                'Invalid Agent run state transition')
        if status in {'running', 'waiting_jobs', 'reconciling'}:
            require(not run['stopRequested'], 'AGENT_STOP_REQUESTED', 'Run has a durable stop request')
        run.update(status=status, stopReason=reason)
        self.store.save_run(db, run)
        self.store.event(db, run, 'run.state', {'status':status, 'stopReason':reason})

    def transition(self, project_id, run_id, status, *, expected_revision, reason=None):
        require(status not in FINAL, 'AGENT_STATE_CONFLICT', 'Use finish to commit a terminal result')
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            self._check_execution(db, run_id)
            require(run['revision'] == expected_revision, 'VERSION_CONFLICT', 'Agent run changed')
            self._change(db, run, status, reason)
        return run

    def request_stop(self, project_id, run_id):
        """Persist a gate only; cancellation and reconciliation are M8-04."""
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            if run['stopRequested'] or run['status'] in FINAL:
                return run
            require(run['status'] in ACTIVE | {'interrupted'}, 'AGENT_STATE_CONFLICT', 'Run cannot stop')
            run.update(stopRequested=True, status='interrupted' if run['status']=='interrupted' else 'stopping', stopReason='user_stop')
            self.store.save_run(db, run)
            self.store.event(db, run, 'run.stop_requested', {})
        return run

    def _dispatchable(self, run):
        self.check_execution(run['projectId'], run['runId'])
        require(run['status'] == 'running' and not run['stopRequested'],
                'AGENT_NOT_DISPATCHABLE', 'Run does not allow new work')
        elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(run['createdAt'].replace('Z', '+00:00'))).total_seconds() * 1000
        require(elapsed < run['budget']['wallTimeMs'] and
                run['usage']['activeTimeMs'] < run['budget']['activeTimeMs'],
                'AGENT_BUDGET_EXHAUSTED', 'Agent time budget exhausted')

    def _charge(self, db, run, kind, key, amount=1, *, settlement=False):
        self.store.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Counter', amount)
        existing = db.execute('SELECT amount FROM usage_entries WHERE run_id=? AND kind=? AND identity=?',
                              (run['runId'], kind, key)).fetchone()
        if existing:
            require(existing[0] == amount, 'AGENT_RECORD_MISMATCH', 'Usage identity has a different amount')
            return False
        require(settlement or run['usage'][kind] + amount <= run['budget'][kind],
                'AGENT_BUDGET_EXHAUSTED', 'Agent ' + kind + ' budget exhausted')
        db.execute('INSERT INTO usage_entries VALUES(?,?,?,?)', (run['runId'], kind, key, amount))
        run['usage'][kind] += amount
        return True

    def account_active_time(self, project_id, run_id, entry_id, milliseconds):
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            self.store.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id', entry_id)
            clock = db.execute('SELECT * FROM active_clocks WHERE run_id=? AND entry_id=?',(run_id,entry_id)).fetchone()
            if clock:
                self._check_execution(db,run_id)
                elapsed=max(milliseconds,clock['elapsed'])
                if clock['final']:
                    require(elapsed==clock['elapsed'],'AGENT_RECORD_MISMATCH','已结算的活跃时间不能重复增长。')
                    return run
                self._clock_delta(db,run,entry_id,clock['elapsed'],elapsed)
                db.execute('UPDATE active_clocks SET final=1 WHERE run_id=? AND entry_id=?',(run_id,entry_id))
                return run
            # Settling time remains allowed after a stop; it never dispatches work.
            if self._charge(db, run, 'activeTimeMs', entry_id, milliseconds, settlement=True):
                self.store.save_run(db, run)
                self.store.event(db, run, 'usage.recorded', {'entryId':entry_id, 'activeTimeMs':milliseconds})
        return run

    def _refs(self, db, run, refs, kind):
        for reference in refs:
            self.store.record(db, run['runId'], reference, kind)

    def save_basis(self, project_id, run_id, *, object_versions, selections, snapshot):
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            self._dispatchable(run)
            facts = dict(objectVersions=deepcopy(object_versions), selections=deepcopy(selections), snapshot=deepcopy(snapshot))
            value = self._record(run, 'read_basis', **facts, fingerprint=fingerprint(facts))
            self.store.insert_record(db, value)
            self.store.event(db, run, 'basis.saved', {'basisRef':value['id']})
        return value

    def save_context(self, project_id, run_id, *, summary, basis_refs, skill_evidence_ids, pending_call_ids, job_ids, coverage=None):
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            self._dispatchable(run)
            self._refs(db, run, basis_refs, 'read_basis')
            self._refs(db, run, skill_evidence_ids, 'skill_evidence')
            self._refs(db, run, pending_call_ids, 'tool_call')
            linked_jobs = {json.loads(row[0])['jobId'] for row in db.execute(
                "SELECT value FROM records WHERE run_id=? AND kind IN ('job_link','job_observation')", (run_id,))}
            require(set(job_ids) <= linked_jobs, 'AGENT_RECORD_MISMATCH', 'Context references an unlinked Job')
            session = self.store.session(db, project_id, run['sessionId'])
            session.update(contextEpoch=session['contextEpoch'] + 1,
                           revision=session['revision'] + 1, updatedAt=utc_now())
            facts = dict(contextEpoch=session['contextEpoch'], summary=summary,
                         basisRefs=deepcopy(basis_refs), skillEvidenceIds=deepcopy(skill_evidence_ids),
                         pendingCallIds=deepcopy(pending_call_ids), jobIds=deepcopy(job_ids))
            if coverage is not None:
                from .context import ContextAssembler
                groups=ContextAssembler.groups(db,self,run)
                ContextAssembler.validate_coverage(groups,coverage)
                require(coverage['summaryStepId'] is not None,'AGENT_RECORD_MISMATCH','摘要缺少正式模型步骤。')
                step=self.store.record(db,run_id,coverage['summaryStepId'],'model_step')
                require(step.get('purpose')=='context_summary' and step['status']=='completed' and
                        step['request']['compaction']==dict(coverage,summaryStepId=None) and step['response']['text']==summary,
                        'AGENT_RECORD_MISMATCH','摘要检查点与正式步骤不符。')
                facts['coverage']=deepcopy(coverage)
            value = self._record(run, 'context_checkpoint', **facts, fingerprint=fingerprint(facts))
            self.store.insert_record(db, value)
            self.store.save_session(db, session)
            self.store.event(db, run, 'context.saved', {'checkpointId':value['id'], 'contextEpoch':session['contextEpoch']})
        return value

    def begin_model(self, project_id, run_id, request, *, purpose='execution'):
        self.store.validate('ModelRequestBasis', request)
        require(purpose in {'execution','context_summary'} and (purpose=='context_summary')==('compaction' in request),
                'AGENT_RECORD_MISMATCH','模型步骤用途与压缩依据不符。')
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            self._dispatchable(run)
            session = self.store.session(db, project_id, run['sessionId'])
            require(request['contextEpoch'] == session['contextEpoch'] and
                    request['toolCatalogVersion'] == run['toolCatalog']['version'],
                    'AGENT_RECORD_MISMATCH', 'Model request has a different context or tool catalog')
            self._refs(db, run, request['basisRefs'], 'read_basis')
            for projection in request.get('toolProjections',[]):
                descriptor=projection['descriptor']
                require(purpose=='execution' and descriptor['name']=='generation_save' and descriptor['mode']=='write'
                    and descriptor['name'] in run['authorization']['toolNames'],
                    'AGENT_TOOL_SCOPE','参数工具投影不属于本次生成工具范围。')
                self._refs(db,run,[projection['basisRef']],'read_basis')
            self._refs(db, run, request['skillEvidenceIds'], 'skill_evidence')
            from .media import content_records
            require(purpose=='execution' or not request.get('mediaInputs'),
                    'AGENT_RECORD_MISMATCH','摘要步骤不重新提交媒体内容。')
            content_records(db,self,run,request)
            counts = db.execute("SELECT COUNT(*),COALESCE(SUM(json_extract(value,'$.status')='dispatched'),0) "
                                "FROM records WHERE run_id=? AND kind='model_step'", (run_id,)).fetchone()
            calls = self._records(db, run_id, 'tool_call')
            require(not counts[1] and
                    not any(v['status'] in {'pending', 'dispatched', 'unknown'} for v in calls),
                    'AGENT_UNSETTLED_WORK', 'Settle the previous model/tool batch before another model request')
            value = self._record(run, 'model_step', sequence=counts[0] + 1, status='dispatched',
                                 request=deepcopy(request), response=None, partialText='', partialReasoning='',
                                 error=None, finishedAt=None,purpose=purpose)
            self._charge(db, run, 'modelRequests', value['id'])
            self.store.insert_record(db, value, parent=run_id, ordinal=value['sequence'])
            self.store.save_run(db, run)
            self.store.event(db, run, 'model.dispatched', {'stepId':value['id'], 'sequence':value['sequence']})
        return value

    @staticmethod
    def _records(db, run_id, kind):
        return [json.loads(row[0]) for row in db.execute(
            'SELECT value FROM records WHERE run_id=? AND kind=? ORDER BY serial', (run_id, kind))]

    def save_partial(self, project_id, run_id, step_id, *, text, reasoning):
        """Caller supplies a coalesced snapshot, never individual token writes."""
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            self._check_execution(db, run_id)
            step = self.store.record(db, run_id, step_id, 'model_step')
            require(step['status'] == 'dispatched', 'AGENT_STATE_CONFLICT', 'Model step is already settled')
            require(text.startswith(step['partialText']) and reasoning.startswith(step['partialReasoning']),
                    'AGENT_RECORD_MISMATCH', 'Partial model text cannot replace previously saved text')
            if step['partialText'] == text and step['partialReasoning'] == reasoning:
                return step
            delta = {'stepId':step_id, 'textDelta':text[len(step['partialText']):],
                     'reasoningDelta':reasoning[len(step['partialReasoning']):]}
            step.update(partialText=text, partialReasoning=reasoning)
            self.store.save_record(db, step)
            self.store.event(db, run, 'model.partial', delta)
        return step

    def complete_model(self, project_id, run_id, step_id, *, response, tools):
        """Commit the entire response and ordered tool batch in ONE transaction.

        Invalid JSON arguments/unknown tools remain raw recorded intents. The
        strict bridge in M8-02 rejects them; this method executes nothing.
        """
        self.store.validate('ModelResponse', response)
        self.store.validate('ToolBatch', tools)
        require(len({t['providerCallId'] for t in tools}) == len(tools),
                'AGENT_RECORD_MISMATCH', 'Duplicate provider tool ID within a model step')
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            self._check_execution(db, run_id)
            step = self.store.record(db, run_id, step_id, 'model_step')
            existing = [v for v in self._records(db, run_id, 'tool_call') if v['stepId'] == step_id]
            require(step.get('purpose','execution')=='execution' or not tools,
                    'AGENT_CONTEXT_SUMMARY_INVALID','摘要步骤不能登记可执行工具批次。')
            if step['status'] == 'completed':
                require(step['response'] == response and [v['intent'] for v in existing] == tools,
                        'AGENT_RECORD_MISMATCH', 'A complete model response is immutable')
                return existing
            require(step['status'] in {'dispatched', 'interrupted'}, 'AGENT_STATE_CONFLICT', 'Model step cannot complete')
            require(response['text'].startswith(step['partialText']) and response['reasoning'].startswith(step['partialReasoning']),
                    'AGENT_RECORD_MISMATCH', 'Final response must contain the saved partial text')
            # Keep all returned calls even when the batch exceeds its limit. It
            # must never be truncated to a prefix that can accidentally execute.
            remaining = run['budget']['toolCalls'] - run['usage']['toolCalls']
            over_budget = len(tools) > remaining
            if tools:
                self._charge(db, run, 'toolCalls', step_id, len(tools), settlement=True)
            now = utc_now()
            blocked = over_budget or run['stopRequested'] or run['status'] != 'running'
            values = []
            for index, intent in enumerate(tools, 1):
                value = self._record(run, 'tool_call', stepId=step_id, sequence=index,
                                     intent=deepcopy(intent), status='not_executed' if blocked else 'pending',
                                     result={'code':'budget_exhausted' if over_budget else 'run_not_dispatchable'} if blocked else None,
                                     finishedAt=now if blocked else None)
                self.store.insert_record(db, value, parent=step_id, ordinal=index)
                values.append(value)
            step.update(status='completed', response=deepcopy(response), finishedAt=now)
            self.store.save_record(db, step)
            self.store.save_run(db, run)
            self.store.event(db, run, 'model.completed', {'stepId':step_id,
                'callIds':[v['id'] for v in values], 'toolBudgetExceeded':over_budget})
        return values

    def fail_model(self, project_id, run_id, step_id, error):
        self.store.validate('Failure', error)
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            self._check_execution(db, run_id)
            step = self.store.record(db, run_id, step_id, 'model_step')
            require(step['status'] == 'dispatched', 'AGENT_STATE_CONFLICT', 'Model step is already settled')
            step.update(status='failed', error=deepcopy(error), finishedAt=utc_now())
            self.store.save_record(db, step)
            self.store.event(db, run, 'model.failed', {'stepId':step_id})
        return step

    def dispatch_tool(self, project_id, run_id, call_id):
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            self._dispatchable(run)
            value = self.store.record(db, run_id, call_id, 'tool_call')
            require(value['status'] == 'pending', 'AGENT_STATE_CONFLICT', 'Tool call cannot be dispatched twice')
            require(value['intent']['name'] in run['authorization']['toolNames'],
                    'AGENT_TOOL_SCOPE', 'Tool is outside the frozen authorization')
            earlier = [v for v in self._records(db, run_id, 'tool_call')
                       if v['stepId'] == value['stepId'] and v['sequence'] < value['sequence']]
            require(not any(v['status'] in {'pending', 'dispatched', 'unknown'} for v in earlier),
                    'AGENT_UNSETTLED_WORK', 'Tools must be dispatched in recorded order')
            self._refs(db, run, value['intent']['basisRefs'], 'read_basis')
            value['status'] = 'dispatched'
            self.store.save_record(db, value)
            self.store.event(db, run, 'tool.dispatched', {'callId':call_id})
        return value

    def settle_tool(self, project_id, run_id, call_id, *, status, result, recovered=False):
        require(status in {'succeeded','failed','rejected','not_executed','unknown'},
                'AGENT_STATE_CONFLICT', 'Invalid tool settlement')
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            value = self.store.record(db, run_id, call_id, 'tool_call')
            if value['status'] in {'succeeded','failed','rejected','not_executed'}:
                require(value['status'] == status and value['result'] == result,
                        'AGENT_RECORD_MISMATCH', 'Settled tool result is immutable')
                return value
            links = [v for v in self._records(db, run_id, 'operation_link') if v['callId'] == call_id]
            require(value['status'] != 'pending' or status in {'rejected', 'not_executed'} or
                    recovered and run['status']=='interrupted' and not self.owner_active(run_id)
                    and links and all(v['status']=='settled' for v in links),
                    'AGENT_STATE_CONFLICT', 'A tool must be dispatched before returning a result')
            if status == 'not_executed':
                require(all(v['status'] in {'prepared','not_executed'} for v in links), 'AGENT_UNSETTLED_WORK',
                        'A submitted operation cannot be reported as not executed')
            if status not in {'unknown', 'not_executed'}:
                require(all(v['status'] == 'settled' for v in links), 'AGENT_UNSETTLED_WORK',
                        'Settle original operations before reporting a tool result')
                linked_operations = {v['operationId'] for v in self._records(db, run_id, 'job_link')}
                require(all(v['receipt']['outcome'] != 'accepted' or v['operationId'] in linked_operations for v in links),
                        'AGENT_UNSETTLED_WORK', 'Record accepted Jobs before reporting the tool result')
            require(len(encoded(result).encode('utf-8')) <= run['budget']['toolResultBytes'],
                    'AGENT_RECORD_TOO_LARGE', 'Return a bounded result with a detail reference')
            value.update(status=status, result=deepcopy(result), finishedAt=None if status == 'unknown' else utc_now())
            self.store.save_record(db, value)
            self.store.event(db, run, 'tool.finished', {'callId':call_id, 'status':status})
        return value

    def prepare_operation(self, project_id, run_id, call_id, *, sub_index, envelope):
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            call = self.store.record(db, run_id, call_id, 'tool_call')
            self.store.catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/Command', envelope)
            require(envelope['projectId'] == project_id, 'AGENT_RECORD_MISMATCH', 'Operation belongs to another project')
            existing = db.execute("SELECT value FROM records WHERE kind='operation_link' AND parent_id=? AND ordinal=?",
                                  (call_id, sub_index)).fetchone()
            if existing:
                value = json.loads(existing[0])
                require(value['envelope'] == envelope, 'AGENT_RECORD_MISMATCH', 'Original operation envelope is immutable')
                return value
            self._dispatchable(run)
            require(run['authorization']['mode'] == 'write' and call['status'] == 'dispatched',
                    'AGENT_TOOL_SCOPE', 'This run/call does not allow a write operation')
            siblings = [v for v in self._records(db, run_id, 'operation_link') if v['callId'] == call_id]
            require(sub_index == len(siblings), 'AGENT_RECORD_MISMATCH', 'Sub-operations must retain their original order')
            value = self._record(run, 'operation_link', callId=call_id, subIndex=sub_index,
                                 operationId=envelope['operationId'], envelope=deepcopy(envelope),
                                 status='prepared', receipt=None, recoveryEvidence=None)
            require(not db.execute("SELECT 1 FROM records WHERE kind='operation_link' AND external_id=?",
                    (value['operationId'],)).fetchone(), 'AGENT_RECORD_MISMATCH', 'Operation already belongs to another call')
            self.store.insert_record(db, value, parent=call_id, ordinal=sub_index, external=value['operationId'])
            self.store.event(db, run, 'operation.prepared', {'linkId':value['id'], 'operationId':value['operationId']})
        return value

    def dispatch_operation(self, project_id, run_id, link_id):
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            self._dispatchable(run)
            value = self.store.record(db, run_id, link_id, 'operation_link')
            require(value['status'] == 'prepared', 'AGENT_STATE_CONFLICT', 'Original operation already dispatched')
            call = self.store.record(db, run_id, value['callId'], 'tool_call')
            require(call['status'] == 'dispatched', 'AGENT_STATE_CONFLICT', 'Owning tool call is no longer executing')
            siblings = [v for v in self._records(db, run_id, 'operation_link')
                        if v['callId'] == value['callId'] and v['subIndex'] < value['subIndex']]
            require(all(v['status'] == 'settled' for v in siblings), 'AGENT_UNSETTLED_WORK',
                    'Settle preceding sub-operations first')
            if value['envelope']['command']=='asset.import_url':
                db.execute('INSERT OR IGNORE INTO usage_entries VALUES(?,?,?,?)',(run['runId'],'downloads',value['operationId'],1))
            if value['envelope']['command'] in {'creation.submit', 'media.edit', 'timeline.render', 'motion.render', 'motion.extract_frame', 'motion.repair', 'motion.inspect'}:
                # Reserve before submitting to the project DB. Rejection keeps
                # the slot; an accepted Job must always remain recordable.
                self._charge(db, run, 'jobs', value['operationId'])
                self.store.save_run(db, run)
            value['status'] = 'dispatched'
            self.store.save_record(db, value)
            self.store.event(db, run, 'operation.dispatched', {'linkId':link_id})
        return value

    def settle_operation(self, project_id, run_id, link_id, receipt):
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            value = self.store.record(db, run_id, link_id, 'operation_link')
            self.store.catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/Receipt', receipt)
            require(receipt['operationId'] == value['operationId'] and receipt['projectId'] == project_id
                    and receipt['command'] == value['envelope']['command'],
                    'AGENT_RECORD_MISMATCH', 'Receipt differs from the original operation')
            if value['status'] == 'settled':
                require(value['receipt'] == receipt, 'AGENT_RECORD_MISMATCH', 'Formal receipt is immutable')
                return value
            require(value['status'] in {'dispatched', 'unknown'}, 'AGENT_STATE_CONFLICT', 'Operation was not dispatched')
            value.update(status='settled', receipt=deepcopy(receipt))
            self.store.save_record(db, value)
            self.store.event(db, run, 'operation.settled', {'linkId':link_id, 'outcome':receipt['outcome']})
        return value

    def mark_operation_unknown(self, project_id, run_id, link_id):
        """A bridge dispatch lost its result; record uncertainty without replay."""
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            value = self.store.record(db, run_id, link_id, 'operation_link')
            if value['status'] in {'unknown','settled'}:return value
            require(value['status']=='dispatched','AGENT_STATE_CONFLICT','Only a dispatched operation can become unknown')
            value['status']='unknown'
            self.store.save_record(db,value)
            self.store.event(db,run,'operation.unknown',{'linkId':link_id})
        return value

    def link_job(self, project_id, run_id, call_id, operation_id, *, waiting=True):
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            self.store.record(db, run_id, call_id, 'tool_call')
            links = [v for v in self._records(db, run_id, 'operation_link')
                     if v['callId'] == call_id and v['operationId'] == operation_id]
            require(len(links) == 1 and links[0]['status'] == 'settled' and
                    links[0]['receipt']['outcome'] == 'accepted', 'AGENT_RECORD_MISMATCH',
                    'Job requires the original accepted operation receipt')
            # Current public generation/edit/render commands accept one Job.
            # Do not guess a single identity if a future command accepts many.
            require(len(links[0]['receipt']['jobIds']) == 1, 'AGENT_RECORD_MISMATCH',
                    'This operation must accept exactly one Job')
            job_id = links[0]['receipt']['jobIds'][0]
            existing = db.execute("SELECT value FROM records WHERE kind='job_link' AND external_id=?", (job_id,)).fetchone()
            if existing:
                value = json.loads(existing[0])
                require(value['runId'] == run_id and value['callId'] == call_id,
                        'AGENT_RECORD_MISMATCH', 'Job belongs to another call')
                return value
            reserved = db.execute("SELECT 1 FROM usage_entries WHERE run_id=? AND kind='jobs' AND identity=?",
                                  (run_id, operation_id)).fetchone()
            download=(links[0]['envelope']['command']=='asset.import_url' and db.execute("SELECT 1 FROM usage_entries WHERE run_id=? AND kind='downloads' AND identity=?",(run_id,operation_id)).fetchone())
            require(reserved is not None or download is not None and bool(download), 'AGENT_RECORD_MISMATCH', 'Job submission did not reserve a slot')
            value = self._record(run, 'job_link', callId=call_id, operationId=operation_id,
                                 jobId=job_id, waiting=waiting, observation=None)
            self.store.insert_record(db, value, parent=call_id, external=job_id)
            self.store.event(db, run, 'job.linked', {'linkId':value['id'], 'jobId':job_id})
        return value

    def observe_job(self, project_id, run_id, link_id, observation, *, waiting):
        self.store.catalog.validate('urn:opendirector:contracts:v1:jobs#/$defs/GetResponse', observation)
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            value = self.store.record(db, run_id, link_id, 'job_link')
            require(observation['projectId'] == project_id and observation['task']['job']['id'] == value['jobId'],
                    'AGENT_RECORD_MISMATCH', 'Observation belongs to another Job')
            if value['observation'] is not None:
                require(observation['task']['job']['revision'] >= value['observation']['task']['job']['revision'],
                        'AGENT_RECORD_MISMATCH', 'Job observation cannot move backwards')
                if value['observation'] == observation and value['waiting'] == waiting:
                    return value
            value.update(observation=deepcopy(observation), waiting=waiting)
            self.store.save_record(db, value)
            self.store.event(db, run, 'job.observed', {'linkId':link_id})
        return value

    def finish(self, project_id, run_id, *, status, completion, summary, reason=None):
        require(status in FINAL, 'AGENT_STATE_CONFLICT', 'Run result must be terminal')
        with self.store.transaction(write=True) as db:
            run = self.store.run(db, project_id, run_id)
            self._check_execution(db, run_id)
            if run['status'] in FINAL:
                require((run['status'], run['completion'], run['summary'], run['stopReason']) ==
                        (status, completion, summary, reason), 'AGENT_RECORD_MISMATCH', 'Terminal run is immutable')
                return run
            require(status in TRANSITIONS[run['status']], 'AGENT_STATE_CONFLICT', 'Invalid terminal transition')
            require(not any(v['status'] == 'dispatched' for v in self._records(db, run_id, 'model_step')),
                    'AGENT_UNSETTLED_WORK', 'Model request has not settled')
            require(not any(v['status'] in {'dispatched','unknown'} for v in self._records(db, run_id, 'operation_link')),
                    'AGENT_UNSETTLED_WORK', 'Original write result still needs reconciliation')
            calls = self._records(db, run_id, 'tool_call')
            require(not any(v['status'] in {'dispatched','unknown'} for v in calls),
                    'AGENT_UNSETTLED_WORK', 'Dispatched tool has not settled')
            if status == 'succeeded':
                require(completion == 'complete' and not any(v['status'] == 'pending' for v in calls),
                        'AGENT_UNSETTLED_WORK', 'Successful run cannot omit pending calls')
                require(not any(v['waiting'] for v in self._records(db, run_id, 'job_link')),
                        'AGENT_UNSETTLED_WORK', 'Requested Job waiting has not settled')
                require(not any(v['state']=='waiting' for v in self._records(db,run_id,'job_wait')),
                        'AGENT_UNSETTLED_WORK','Requested host wait has not settled')
            for call in calls:
                if call['status'] == 'pending':
                    call.update(status='not_executed', result={'code':'run_finished'}, finishedAt=utc_now())
                    self.store.save_record(db, call)
                    self.store.event(db, run, 'tool.finished', {'callId':call['id'], 'status':'not_executed'})
            run.update(status=status, completion=completion, summary=summary,
                       stopReason=reason, finishedAt=utc_now())
            self.store.save_run(db, run)
            self._message(db, run, 'assistant', summary)
            self.store.event(db, run, 'run.finished', {'status':status, 'completion':completion})
        return run

    def interrupt_active(self):
        """Host startup only: retain facts, mark interruption, execute NOTHING."""
        with self.store.transaction() as db:
            if not self.store.active_runs(db) and not (db and db.execute(
                    'SELECT 1 FROM execution_owners WHERE active=1 LIMIT 1').fetchone()):
                return []
        interrupted = []
        with self.store.transaction(write=True) as db:
            runs = self.store.active_runs(db)
            # A crash may occur after suspend/finish marks interrupted but
            # before the worker releases its lease. Such a run is no longer
            # in active_runs, yet its old executor and dispatched records must
            # be fenced by the new host just like an ordinary active run.
            runs.extend(json.loads(row[0]) for row in db.execute(
                "SELECT r.value FROM runs r JOIN execution_owners e ON e.run_id=r.id "
                "WHERE e.active=1 AND r.status='interrupted'"))
            db.execute('UPDATE execution_owners SET active=0,epoch=epoch+1 WHERE active=1')
            for run in runs:
                for step in self._records(db, run['runId'], 'model_step'):
                    if step['status'] == 'dispatched':
                        step.update(status='interrupted', finishedAt=utc_now())
                        self.store.save_record(db, step)
                for link in self._records(db, run['runId'], 'operation_link'):
                    if link['status'] == 'dispatched':
                        link['status'] = 'unknown'
                        self.store.save_record(db, link)
                        self.store.event(db, run, 'operation.unknown', {'linkId':link['id']})
                for call in self._records(db, run['runId'], 'tool_call'):
                    if call['status'] == 'dispatched':
                        call['status'] = 'unknown'
                        self.store.save_record(db, call)
                run.update(status='interrupted', stopReason='host_interrupted')
                self.store.save_run(db, run)
                self.store.event(db, run, 'run.interrupted', {'stopRequested':run['stopRequested']})
                interrupted.append(run['runId'])
        return interrupted

    def query(self, request):
        try:
            self.store.validate('Query', request)
        except ContractError as error:
            # JSON Schema union errors can otherwise echo the entire invalid
            # caller payload. Public diagnostics only describe its structure.
            raise ContractError(error.code, 'Agent query does not match the public schema', error.path) from None
        pid, name, payload = request['projectId'], request['query'], request['payload']
        self._project(pid)
        result = dict(contractVersion=1, projectId=pid)
        with self.store.transaction() as db:
            if name.startswith('agent.session.') and name != 'agent.session.list':
                session = self.store.session(db, pid, payload['sessionId'])
            if name.startswith('agent.run.') and name != 'agent.run.list':
                run = self.store.run(db, pid, payload['runId'])
            if name == 'agent.session.thread':
                response='ThreadResponse'
                bound=payload['before'] or 9007199254740991
                rows=db.execute('SELECT serial,value FROM runs WHERE session_id=? AND serial<? ORDER BY serial DESC LIMIT ?',
                    (session['sessionId'],bound,payload['limit']+1))
                items,presentations,cursor=self._thread_page(db,rows,payload['limit'])
                row=db.execute("SELECT value FROM runs WHERE project_id=? AND status IN ('queued','running','waiting_jobs','reconciling','stopping')",(pid,)).fetchone()
                result.update(session=session,items=list(reversed(items)),presentations=list(reversed(presentations)),nextBefore=cursor,activeRun=json.loads(row[0]) if row else None)
            elif name == 'agent.session.get':
                response = 'SessionGetResponse'
                result['session'] = session
            elif name == 'agent.run.get':
                response = 'RunGetResponse'
                result['run'] = run
            elif name == 'agent.run.events':
                response = 'RunEventsResponse'
                latest = db.execute('SELECT COALESCE(MAX(sequence),0) FROM events WHERE run_id=?', (run['runId'],)).fetchone()[0]
                require(payload['after'] <= latest, 'AGENT_EVENT_CURSOR_INVALID', 'Event cursor is ahead of this run')
                rows = db.execute('SELECT sequence AS serial,value FROM events WHERE run_id=? AND sequence>? ORDER BY sequence LIMIT ?',
                                  (run['runId'], payload['after'], payload['limit'] + 1))
                events, _ = self._page(rows, payload['limit'])
                last = events[-1]['eventSequence'] if events else payload['after']
                result.update(runId=run['runId'], after=payload['after'], events=events,
                              nextSequence=last, latestSequence=latest, hasMore=last < latest)
            else:
                if name == 'agent.session.list':
                    response, table, where, values = 'SessionListResponse', 'sessions', 'project_id=?', [pid]
                elif name == 'agent.session.messages':
                    response, table, where, values = 'SessionMessagesResponse', 'messages', 'session_id=?', [session['sessionId']]
                    result['sessionId'] = session['sessionId']
                elif name == 'agent.run.list':
                    response, table, where, values = 'RunListResponse', 'runs', 'project_id=?', [pid]
                    if payload['sessionId']:
                        self.store.session(db, pid, payload['sessionId'])
                        where += ' AND session_id=?'
                        values.append(payload['sessionId'])
                else:
                    response, table, where, values = 'RunRecordsResponse', 'records', 'run_id=? AND kind=?', [run['runId'], payload['kind']]
                    result.update(runId=run['runId'], kind=payload['kind'])
                # table/where are fixed host constants, never interpolated input.
                rows = db.execute(f'SELECT serial,value FROM {table} WHERE {where} AND serial>? ORDER BY serial LIMIT ?',
                                  (*values, payload['after'], payload['limit'] + 1)) if db else []
                items, next_cursor = self._page(rows, payload['limit'])
                result.update(items=items, nextCursor=next_cursor)
        return self.store.catalog.validate(ASSISTANT + response, result)

    @staticmethod
    def _thread_page(db,rows,limit):
        # Project display text in SQL: never load nested model request contexts just
        # to render a historical reply. Include the projection in the page byte budget.
        items,presentations,size,last=[],[],0,None
        for row in rows:
            if len(items)==limit:return items,presentations,last
            run=json.loads(row['value']);rid=run['runId']
            final=db.execute("SELECT json_extract(value,'$.response.text') FROM records WHERE run_id=? AND kind='model_step' "
                "AND json_extract(value,'$.purpose')='execution' AND json_extract(value,'$.response.providerFields.finishReason')='stop' "
                "ORDER BY serial DESC LIMIT 1",(rid,)).fetchone() if run['finishedAt'] and run['status']=='succeeded' else None
            details=db.execute("SELECT 1 FROM records WHERE run_id=? AND (kind='tool_call' OR kind='model_step' AND "
                "json_extract(value,'$.purpose')='execution' AND (length(COALESCE(json_extract(value,'$.response.reasoning'),''))>0 "
                "OR length(COALESCE(json_extract(value,'$.partialReasoning'),''))>0 "
                "OR COALESCE(json_extract(value,'$.response.providerFields.finishReason'),'')!='stop' AND "
                "length(COALESCE(json_extract(value,'$.response.text'),json_extract(value,'$.partialText'),''))>0)) LIMIT 1",(rid,)).fetchone()
            presentation=dict(runId=rid,text=(final[0] if final and final[0] else run['summary']) if run['finishedAt'] else None,hasDetails=bool(details))
            length=len(row['value'].encode('utf-8'))+len(encoded(presentation).encode('utf-8'))+2
            if items and size+length>4*1024*1024-1024:return items,presentations,last
            items.append(run);presentations.append(presentation);size+=length;last=row['serial']
        return items,presentations,None

    @staticmethod
    def _page(rows, limit):
        # Bound both row count and bytes; don't fetch 100 multi-MiB model rows
        # merely to answer a page. Records remain intact and resumable.
        items, size, last = [], 0, None
        for row in rows:
            length = len(row['value'].encode('utf-8')) + 1
            if len(items) == limit or items and size + length > 4 * 1024 * 1024 - 1024:
                return items, last
            items.append(json.loads(row['value']))
            size += length
            last = row['serial']
        return items, None
