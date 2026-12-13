"""Read-only original-operation reconciliation. Business replay requires resume."""
from opendirector_contracts import ContractError
from opendirector_backend.kernel.commands import request_fingerprint
from opendirector_backend.modules.projects.service import utc_now
from .rules import FINAL, require, settled_library_writes


class Reconciler:
    def __init__(self, ledger, bridge):
        self.ledger, self.bridge = ledger, bridge

    def current(self, pid, rid):
        with self.ledger.store.transaction() as db:
            return self.ledger.store.run(db, pid, rid)

    def records(self, rid, kind):
        with self.ledger.store.transaction() as db:
            return self.ledger._records(db, rid, kind)

    def response(self, pid, rid):
        return dict(contractVersion=1, projectId=pid, run=self.current(pid,rid),
                    recovery=self.ledger.recovery_summary(pid,rid))

    def reconcile(self, pid, rid):
        run = self.current(pid, rid)
        if run['status'] in FINAL or self.ledger.owner_active(rid):
            return self.response(pid, rid)
        with self.ledger.execution_guard(rid, blocking=False) as acquired:
            if not acquired:
                return self.response(pid, rid)
            run = self.current(pid, rid)
            require(run['status']=='interrupted', 'AGENT_STATE_CONFLICT', '请先等待原执行器结束或由宿主标记中断。')
            blocked = None
            blocked_links = set()
            for link in self.records(rid,'operation_link'):
                if link['status'] in {'settled','not_executed'}:
                    continue
                try:
                    # The run guard + revoked lease fence the original Agent
                    # submitter. The public command boundary checks the queue
                    # and original request fingerprint, never submits anything.
                    receipt = self.bridge.commands.inspect_original(link['envelope'])
                    self.ledger.recover_operation(pid,rid,link['id'],receipt=receipt,
                        evidence=dict(checkedAt=utc_now(),source='command_queue_fence',
                                      requestFingerprint=request_fingerprint(link['envelope'])))
                except ContractError as error:
                    blocked = error.code
                    blocked_links.add(link['id'])
                except Exception:
                    blocked = 'AGENT_RECONCILIATION_FAILED'
                    blocked_links.add(link['id'])
            for call in self.records(rid,'tool_call'):
                if call['status'] in {'succeeded','failed','rejected','not_executed'}:
                    continue
                links = [v for v in self.records(rid,'operation_link') if v['callId']==call['id']]
                if call['intent']['name'] in {'motion_library_save','motion_library_delete'} and call['status'] in {'dispatched','unknown'} and not links:
                    try:self.bridge.library_tools.recover(pid,rid,run,call)
                    except ContractError as error:blocked=error.code
                    except Exception:blocked='MOTION_LIBRARY_RECOVERY_FAILED'
                    continue
                if call['intent']['name'] in {'web_search','web_read'} and call['status'] in {'dispatched','unknown'} and not links:
                    try:self.bridge.web.recover(pid,rid,run,call)
                    except ContractError as error:blocked=error.code
                    except Exception:blocked='WEB_RECOVERY_FAILED'
                    continue
                if call['intent']['name']=='await_jobs' and call['status'] in {'dispatched','unknown'} and not links:
                    try:self.recover_wait(pid,rid,run,call)
                    except ContractError as error:blocked=error.code
                    except Exception:blocked='AGENT_WAIT_RECONCILIATION_FAILED'
                    continue
                if any(v['status'] in {'dispatched','unknown'} or v['id'] in blocked_links for v in links):
                    continue
                if links and all(v['status']=='settled' for v in links):
                    require(len(links)==1, 'AGENT_RECOVERY_UNAVAILABLE', '本阶段不核对多子操作工具。')
                    link=links[0]
                    if call['intent']['name'] in {'creation_submit','media_edit','timeline_render','asset_import_url','motion_render','motion_extract_frame','motion_repair','motion_inspect'} and link['receipt']['outcome']=='accepted':
                        handler={'asset_import_url':self.bridge.network,'media_edit':self.bridge.media,'creation_submit':self.bridge.generation,'timeline_render':self.bridge.timeline,'motion_render':self.bridge.motion,'motion_extract_frame':self.bridge.motion,'motion_repair':self.bridge.motion,'motion_inspect':self.bridge.motion}[call['intent']['name']]
                        handler.recover_submission(pid,rid,run,call,link)
                        continue
                    result=self.bridge.receipt_result(pid,rid,run,call['intent']['name'],link['envelope'],link,link['receipt'])
                    self.bridge._settle(pid,rid,call['id'],run,result,recovered=True)
                elif self.current(pid,rid)['stopRequested']:
                    for link in links:
                        self.ledger.cancel_prepared_operation(pid,rid,link['id'])
                    result=self.bridge._result(call['intent']['name'],'not_executed',code='AGENT_STOPPED',
                        message='未继续执行该调用；已经提交的操作另按正式回执保留。')
                    self.bridge._settle(pid,rid,call['id'],run,result)
                elif call['status'] in {'dispatched','unknown'}:
                    if not links and self.bridge.registry.definitions.get(call['intent']['name'],{}).get('mode')=='read':
                        # Don't claim a previous read never ran. Its result was
                        # lost; return a failed result and let resumed reasoning
                        # explicitly request a fresh read if needed.
                        result=self.bridge._result(call['intent']['name'],'failed',code='AGENT_READ_INTERRUPTED',
                            message='原只读调用中断，结果未保存；需要时请重新读取。')
                        self.bridge._settle(pid,rid,call['id'],run,result)
                    else:
                        self.ledger.recover_pending_call(pid,rid,call['id'],reason='original_not_submitted')
            run, summary = self.ledger.save_recovery_summary(pid,rid,blocked=blocked)
            if run['stopRequested'] and not summary['unknown'] and not blocked:
                applied=[v for v in self.records(rid,'operation_link') if v['status']=='settled' and v['receipt']['outcome'] in {'applied','accepted'}]
                text=run['summary']+' 已停止，已完成的内容和素材保留。'
                self.ledger.finish(pid,rid,status='stopped',completion='partial' if applied or settled_library_writes(self.records(rid,'tool_call')) else 'none',summary=text,reason='user_stop')
            return self.response(pid,rid)

    def recover_wait(self, pid, rid, run, call):
        args=self.bridge.registry.arguments('await_jobs',call['intent']['arguments'])
        checkpoints=[v for v in self.records(rid,'job_wait') if v['callId']==call['id']]
        if not checkpoints:
            self.ledger.recover_pending_call(pid,rid,call['id'],reason='wait_not_started')
            return
        require(len(checkpoints)==1 and checkpoints[0]['jobIds']==args['jobIds'],
            'AGENT_RECORD_MISMATCH','原等待集合与调用不符。')
        checkpoint=checkpoints[0]
        if checkpoint['state']=='waiting':
            tasks,_=self.bridge.tasks.views(pid,args['jobIds'])
            for task in tasks:self.ledger.observe_task(pid,rid,call['id'],task,waiting=True)
            outcome=('stopped' if run['stopRequested'] else 'timeout' if self.bridge.waiter.remaining(run)<=0
                else 'attention' if any(t['attention'] for t in tasks)
                else 'completed' if all(t['status']=='succeeded' for t in tasks) else None)
            if outcome:checkpoint=self.ledger.complete_job_wait(pid,rid,checkpoint['id'],tasks,outcome)
            else:
                self.ledger.recover_pending_call(pid,rid,call['id'],reason='resume_original_job_wait')
                return
        result=self.bridge.tasks.fit(run,'await_jobs',checkpoint['result'])
        self.bridge._settle(pid,rid,call['id'],run,result,recovered=True)
