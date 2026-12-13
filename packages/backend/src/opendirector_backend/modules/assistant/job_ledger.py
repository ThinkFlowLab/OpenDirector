"""Durable observations and wait boundaries; never submit or poll a task here."""
from copy import deepcopy
from datetime import datetime, timedelta
from .rules import require


class JobLedger:
    def observe_task(self, pid, rid, call_id, task, *, waiting=False):
        self.store.catalog.validate('urn:opendirector:contracts:v1:assistant-tools#/$defs/JobView',task)
        require(task['projectId']==pid,'AGENT_RECORD_MISMATCH','任务观察不属于当前工程。')
        with self.store.transaction(write=True) as db:
            run=self.store.run(db,pid,rid);self._check_execution(db,rid)
            call=self.store.record(db,rid,call_id,'tool_call')
            require(call['status']=='dispatched' or call['status']=='unknown' and run['status']=='interrupted' and not self.owner_active(rid),
                'AGENT_STATE_CONFLICT','任务观察需要已派发的调用或已隔离的中断核对。')
            existing=next((v for v in self._records(db,rid,'job_observation') if v['jobId']==task['jobId']),None)
            if existing:
                require(task['revision']>=existing['observation']['revision'],'AGENT_RECORD_MISMATCH','任务观察不能倒退。')
                if existing['observation']==task and existing['waiting']==waiting and existing['callId']==call_id:return existing
                existing.update(callId=call_id,waiting=waiting,observation=deepcopy(task));value=existing
                self.store.save_record(db,value)
            else:
                value=self._record(run,'job_observation',callId=call_id,jobId=task['jobId'],source='observed',waiting=waiting,observation=deepcopy(task))
                self.store.insert_record(db,value)
            self.store.event(db,run,'job.observation',{'recordId':value['id']})
        return value

    def begin_job_wait(self, pid, rid, call_id, job_ids):
        with self.store.transaction(write=True) as db:
            run=self.store.run(db,pid,rid);self._dispatchable(run)
            call=self.store.record(db,rid,call_id,'tool_call')
            require(call['status']=='dispatched','AGENT_STATE_CONFLICT','等待需要正式调用。')
            value=next((v for v in self._records(db,rid,'job_wait') if v['callId']==call_id),None)
            if value:
                require(value['jobIds']==job_ids,'AGENT_RECORD_MISMATCH','等待任务集合不能变化。')
            else:
                observed={v['jobId'] for v in self._records(db,rid,'job_observation') if v['callId']==call_id}
                require(set(job_ids)<=observed,'AGENT_RECORD_MISMATCH','请先核对当前工程的全部等待任务。')
                deadline=datetime.fromisoformat(run['createdAt'].replace('Z','+00:00'))+timedelta(milliseconds=run['budget']['wallTimeMs'])
                value=self._record(run,'job_wait',callId=call_id,jobIds=deepcopy(job_ids),deadlineAt=deadline.isoformat(timespec='milliseconds').replace('+00:00','Z'),state='waiting',result=None)
                self.store.insert_record(db,value,parent=call_id,ordinal=0)
                self.store.event(db,run,'job.waiting',{'recordId':value['id']})
            if value['state']=='waiting':
                for observation in self._records(db,rid,'job_observation'):
                    if observation['jobId'] in job_ids and observation['callId']==call_id and not observation['waiting']:
                        observation['waiting']=True;self.store.save_record(db,observation)
                self._change(db,run,'waiting_jobs')
        return value

    def complete_job_wait(self, pid, rid, wait_id, tasks, outcome):
        with self.store.transaction(write=True) as db:
            run=self.store.run(db,pid,rid);self._check_execution(db,rid)
            value=self.store.record(db,rid,wait_id,'job_wait')
            result=dict(tasks=deepcopy(tasks),outcome=outcome,waitId=wait_id)
            if value['state']!='waiting':
                require(value['result']==result,'AGENT_RECORD_MISMATCH','等待结果已固定。');return value
            require([t['jobId'] for t in tasks]==value['jobIds'] and all(t['projectId']==pid for t in tasks),
                'AGENT_RECORD_MISMATCH','等待结果的工程或任务集合不符。')
            observations={v['jobId']:v for v in self._records(db,rid,'job_observation')}
            require(all(t['revision']>=observations[t['jobId']]['observation']['revision'] for t in tasks),
                'AGENT_RECORD_MISMATCH','等待结算不能回退已保存的任务观察。')
            value.update(state=outcome,result=result);self.store.save_record(db,value)
            for observation in self._records(db,rid,'job_observation'):
                if observation['callId']==value['callId'] and observation['waiting']:
                    observation['waiting']=False;self.store.save_record(db,observation)
            for link in self._records(db,rid,'job_link'):
                if link['jobId'] in value['jobIds'] and link['waiting']:
                    link['waiting']=False;self.store.save_record(db,link)
            self.store.event(db,run,'job.wait_finished',{'recordId':wait_id})
            if run['status']=='waiting_jobs' and not run['stopRequested']:self._change(db,run,'running')
        return value
