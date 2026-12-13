"""Read-only task observations shared by browser, CLI and bounded waiters."""
from datetime import datetime
from threading import Event
from time import monotonic

from opendirector_contracts import ContractError
from .rules import actions,holds_resources,TERMINAL,job_bucket

JOBS='urn:opendirector:contracts:v1:jobs#/$defs/'
QUERIES={'job.list':'List','job.get':'Get','job.wait':'Wait'}


def bucket(job):
    return job_bucket(job)


def order(job):return datetime.fromisoformat(job['acceptedAt'].replace('Z','+00:00')),job['id']


class JobQueries:
    def __init__(self,coordinator):
        self.coordinator=coordinator;self.projects=coordinator.projects
        self.catalog=self.projects.store.registry.catalog

    def observe(self,job,state):
        snapshot=self.coordinator.snapshot(job,state)
        with self.coordinator._lock:scheduling=self.coordinator.scheduling(job)
        return {'job':job,'actions':actions(job,self.coordinator.capabilities(job,snapshot)),
                'holdsResources':holds_resources(job),'scheduling':scheduling}

    def get_many(self, project_id, job_ids):
        # Same public Get contract, one consistent project read for a host wait.
        for jid in job_ids:
            self.catalog.validate(JOBS+'GetQuery',dict(contractVersion=1,projectId=project_id,query='job.get',payload=dict(jobId=jid)))
        state=self.projects.read(project_id)
        return [self.get_response(project_id,jid,state) for jid in job_ids],state

    def get_response(self, pid, jid, state):
        job=next((j for j in state['jobs'] if j['id']==jid),None)
        if job is None:raise ContractError('NOT_FOUND','Task does not exist in this project')
        return self.catalog.validate(JOBS+'GetResponse',dict(contractVersion=1,projectId=pid,changeCursor=state['changeCursor'],
            task=self.observe(job,state),inputSnapshot=None if job['kind'] in {'asset_import','task_plan'} else self.coordinator.snapshot(job,state),
            adoptions=[a for a in state['adoptionRecords'] if a['jobId']==jid]))

    def execute(self,query):
        name=QUERIES[query['query']];self.catalog.validate(JOBS+name+'Query',query)
        pid=query['projectId'];payload=query['payload'];deadline=monotonic()+payload.get('timeoutMs',0)/1000
        while True:
            state=self.projects.read(pid)
            response={'contractVersion':1,'projectId':pid,'changeCursor':state['changeCursor']}
            if name=='List':
                rows=[j for j in state['jobs'] if (not payload.get('statuses') or j['status'] in payload['statuses'])
                    and (not payload.get('targetNodeId') or j['targetNodeId']==payload['targetNodeId'] or j['kind']=='asset_import' and any(v['nodeId']==payload['targetNodeId'] and any(o['resultVersionId']==v['id'] for o in j['outputs']) for v in state['resultVersions']))
                    and (not payload.get('bucket') or bucket(j)==payload['bucket'])]
                rows.sort(key=order,reverse=True);cursor=payload.get('after')
                if cursor:
                    after=(datetime.fromisoformat(cursor['acceptedAt'].replace('Z','+00:00')),cursor['jobId'])
                    rows=[j for j in rows if order(j)<after]
                limit=payload.get('limit',50);page=rows[:limit]
                response.update(items=[self.observe(j,state) for j in page],nextCursor=(
                    {'acceptedAt':page[-1]['acceptedAt'],'jobId':page[-1]['id']} if len(rows)>limit else None))
            else:
                job=next((j for j in state['jobs'] if j['id']==payload['jobId']),None)
                if job is None:raise ContractError('NOT_FOUND','Task does not exist in this project')
                response['task']=self.observe(job,state)
                if name=='Get':
                    return self.get_response(pid,job['id'],state)
                else:
                    if payload['afterRevision']>job['revision']:raise ContractError('JOB_REVISION_AHEAD','Task revision is ahead of the host')
                    expired=monotonic()>=deadline
                    if job['revision']==payload['afterRevision'] and job['status'] not in TERMINAL and not expired:
                        if not self.coordinator.accepting:raise ContractError('HOST_STOPPING','Host is stopping')
                        Event().wait(min(.1,max(0,deadline-monotonic())))
                        continue
                    response['timedOut']=expired and job['revision']==payload['afterRevision'] and job['status'] not in TERMINAL
            return self.catalog.validate(JOBS+name+'Response',response)
