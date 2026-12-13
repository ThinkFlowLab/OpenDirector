"""Shared receipt-backed waiting and recovery; never creates a second Job."""
from opendirector_contracts import ContractError
from .rules import require


class SubmittedJobs:
    def fixed_source(self,pid,rid,nid,result_id):
        with self.ledger.store.transaction() as db:
            fixed=[r['snapshot'] for r in self.ledger._records(db,rid,'read_basis') if r['snapshot'].get('scope')=='input_reference' and r['snapshot']['nodeId']==nid]
            if not fixed or fixed[0]['resultVersionId']==result_id:return
            calls=self.ledger._records(db,rid,'tool_call');jobs={j['jobId'] for j in self.ledger._records(db,rid,'job_link')}
        # Sequential edits may consume outputs of this Run's own formal writes.
        for call in calls:
            if call['status']!='succeeded' or not call['result']:continue
            result=call['result'];location=result.get('location')
            if location and location.get('nodeId')==nid and location.get('resultVersionId')==result_id:return
            if call['intent']['name']=='media_edit' and any(o['nodeId']==nid and o['resultVersionId']==result_id for o in (result.get('data') or {}).get('outputs',[])):return
        state=self.bridge.reads.snapshot(pid)
        require(any(v['id']==result_id and v['nodeId']==nid and v.get('jobId') in jobs for v in state['resultVersions']),
            'AGENT_REFERENCE_CHANGED','本轮明确引用的来源已被其他操作更换版本，未静默使用新内容；请确认后重新发起。')

    def bound_submission(self,run,result):
        try:return self.bridge._checked_result(run,result)
        except ContractError as error:
            if error.code!='AGENT_RECORD_TOO_LARGE':raise
        data=result['data'];tasks=data['waitResult']['tasks'] if data['waitResult'] else [data['task']]
        for task in tasks:
            if task:
                task.update(outputs=[],adoptions=[],controls=[],detailsTruncated=True)
                if task['error']:task['error']['message']=task['error']['message'][:256]
        try:return self.bridge._checked_result(run,result)
        except ContractError:
            return self.bridge._result(result['tool'],'failed',code='AGENT_RECORD_TOO_LARGE',operation=result['operationId'],
                message='任务 '+data['jobId']+' 已正式提交，结果过大；请查询原任务，不要再次生成。')

    def waits(self,rid,call_id):
        with self.ledger.store.transaction() as db:return [w for w in self.ledger._records(db,rid,'job_wait') if w['callId']==call_id]

    def wait_after_submit(self,pid,rid,call_id,run,result):
        if result['status']!='succeeded' or not result['data']['waitingRequested'] or not result['data']['jobId']:return result
        if result['data']['waitResult'] is None:
            current,_=self.bridge._state(pid,rid,call_id)
            if current['stopRequested']:return result
            waiting=self.bridge.waiter.execute(pid,rid,call_id,run,dict(jobIds=[result['data']['jobId']]))
            with self.ledger.store.transaction() as db:
                link=next(v for v in self.ledger._records(db,rid,'operation_link') if v['callId']==call_id)
            return self.submission_result(pid,rid,run,link['envelope'],link,link['receipt'],wait_result=waiting['data'])
        return result

    def recover_submission(self,pid,rid,run,call,link):
        receipt=link['receipt'];args=self.bridge.registry.arguments(call['intent']['name'],call['intent']['arguments'])
        self.ledger.link_job(pid,rid,call['id'],link['operationId'],waiting=args.get('wait',True))
        checkpoints=self.waits(rid,call['id'])
        if call['status']=='pending' and not run['stopRequested'] and (not checkpoints or checkpoints[0]['state']=='waiting'):return
        if args.get('wait',True) and not run['stopRequested'] and (not checkpoints or checkpoints[0]['state']=='waiting'):
            self.ledger.recover_pending_call(pid,rid,call['id'],reason='accepted_job_wait')
            return
        if checkpoints and checkpoints[0]['state']=='waiting':
            tasks,_=self.bridge.tasks.views(pid,receipt['jobIds'])
            self.ledger.complete_job_wait(pid,rid,checkpoints[0]['id'],tasks,'stopped')
        result=self.submission_result(pid,rid,run,link['envelope'],link,receipt)
        self.bridge._settle(pid,rid,call['id'],run,result,recovered=True)
