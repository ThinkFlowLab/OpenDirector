"""One host wait per tool batch, woken by task commits; no model polling."""
from threading import Event
from time import monotonic
from opendirector_contracts import ContractError


class JobWaitCoordinator:
    def __init__(self, bridge, *, fallback_seconds=5, coalesce_seconds=.5):
        self.bridge=bridge;self.ledger=bridge.ledger
        self.fallback_seconds=fallback_seconds;self.coalesce_seconds=coalesce_seconds

    def execute(self, pid, rid, call_id, run, args):
        ids=args['jobIds'];watched=set(ids);wake=Event()
        store=self.ledger.projects.store
        def committed(project_id, changes):
            if project_id==pid and any(c['objectType']=='job' and c['id'] in watched for c in changes):wake.set()
        # Subscribe BEFORE the first read, including a completion during setup.
        store.commit_listeners.append(committed)
        checkpoint=None;tasks=[]
        try:
            tasks,_=self.bridge.tasks.views(pid,ids)
            self.bridge.tasks.fit(run,'await_jobs',dict(tasks=tasks,outcome='completed',waitId=call_id))
            for task in tasks:self.ledger.observe_task(pid,rid,call_id,task)
            checkpoint=self.ledger.begin_job_wait(pid,rid,call_id,ids)
            if checkpoint['result'] is not None:return self.bridge.tasks.fit(run,'await_jobs',checkpoint['result'])
            last_read=monotonic();next_read=last_read+self.fallback_seconds
            while True:
                current,_=self.bridge._state(pid,rid,call_id)
                self.ledger.check_execution(pid,rid)
                if current['stopRequested']:outcome='stopped'
                elif current['status']=='interrupted':
                    raise ContractError('AGENT_WAIT_SUSPENDED','宿主已中断等待，保留原任务供显式恢复。')
                elif self.remaining(current)<=0:outcome='timeout'
                elif any(t['attention'] for t in tasks):outcome='attention'
                elif all(t['status']=='succeeded' for t in tasks):outcome='completed'
                else:outcome=None
                if outcome:
                    result=self.ledger.complete_job_wait(pid,rid,checkpoint['id'],tasks,outcome)['result']
                    return self.bridge.tasks.fit(run,'await_jobs',result)
                now=monotonic()
                if now>=next_read or wake.is_set() and now-last_read>=self.coalesce_seconds:
                    wake.clear()
                    tasks,_=self.bridge.tasks.views(pid,ids)
                    for task in tasks:self.ledger.observe_task(pid,rid,call_id,task,waiting=True)
                    last_read=monotonic();next_read=last_read+self.fallback_seconds
                    continue
                # Stop/shutdown responsiveness does not require another task read.
                if wake.is_set():Event().wait(min(.05,max(0,self.coalesce_seconds-(now-last_read))))
                else:wake.wait(min(.2,max(0,next_read-now),self.remaining(current)/1000))
        except ContractError as error:
            if checkpoint and error.code not in {'AGENT_WAIT_SUSPENDED','AGENT_EXECUTION_STALE'}:
                self.ledger.complete_job_wait(pid,rid,checkpoint['id'],tasks,'attention')
            raise
        finally:
            store.commit_listeners.remove(committed)

    @staticmethod
    def remaining(run):
        from .engine import RunExecution
        return RunExecution.wall_remaining(run)
