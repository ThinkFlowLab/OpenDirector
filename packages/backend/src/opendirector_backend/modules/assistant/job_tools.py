"""Bounded public task facts; neither a new executor nor a CLI wrapper."""
from copy import deepcopy
from opendirector_contracts import ContractError



def job_view(response, nodes, versions, *, detail=True):
    observed=response['task'];job=observed['job'];controls=job.get('controlRequests',[])
    pending=any(c['state'] in {'pending','running'} for c in controls)
    # A live synchronous request is legitimately 'submitting'. It remains
    # unsettled for cancel authorization, but is ordinary progress for waiting.
    uncertain=(job['submission']['state']=='unknown' or job['submission']['state']=='submitting' and job['status']!='running'
        or job['remoteCancellation']=='unknown')
    attention=(job['status'] in {'failed','cancelled'} or not pending and (
        job['status']=='interrupted' or uncertain or job.get('dispatch',{}).get('state')=='held'))
    error=job['error'];node=nodes.get(job['targetNodeId']);outputs=[];adopted=0
    for output in job['outputs']:
        version=versions.get(output['resultVersionId'])
        # A source video is not the owner of its extracted images.
        owner=nodes.get(version['nodeId']) if version else None
        current=bool(owner and owner['currentResultVersionId']==output['resultVersionId']);adopted+=int(current)
        outputs.append(dict(outputIndex=output['outputIndex'],assetId=output['asset']['assetId'],resultVersionId=output['resultVersionId'],
            nodeId=version['nodeId'] if version else None,kind=output['asset']['kind'],title=owner['title'][:256] if owner else None,nodeExists=owner is not None,currentlyAdopted=current))
    target=job['targetNodeId']
    if job['kind']=='asset_import' and outputs:
        target=outputs[0]['nodeId'];node=nodes.get(target)
    return dict(jobId=job['id'],projectId=job['projectId'],targetNodeId=target,
        targetTitle=(node['title'] if node else job.get('networkImport',{}).get('title','网络素材导入') if job['kind']=='asset_import' else job['plan']['title'] if job['kind']=='task_plan' else '已删除节点')[:256],targetExists=node is not None,
        currentOutputAdopted=bool(adopted),currentOutputAdoptedCount=adopted,revision=job['revision'],kind=job['kind'],status=job['status'],
        phase=job['phase'][:256],progress=job['progress'],submissionState=job['submission']['state'],cancelRequested=job['cancelRequested'],
        remoteCancellation=job['remoteCancellation'],actions=deepcopy(observed['actions']),
        error=dict(code=error['code'][:256],message=error['message'][:2048]) if error else None,holdsResources=observed['holdsResources'],
        outputs=outputs[:32],
        outputCount=len(job['outputs']),adoptions=[dict(resultVersionId=a['resultVersionId'],outcome=a['outcome'],reasons=a['reasons'][:32])
            for a in response.get('adoptions',[])[:32]],adoptionKnown=detail,
        detailsTruncated=len(job['outputs'])>32 or len(response.get('adoptions',[]))>32 or len(controls)>8,
        controls=[{k:c[k] for k in ['operationId','action','state']} for c in controls[-8:]],attention=attention,
        **({'scheduling':deepcopy(observed['scheduling'])} if 'scheduling' in observed else {}))


class TaskReads:
    def __init__(self, bridge):
        self.bridge=bridge;self.queries=bridge.reads.queries;self.ledger=bridge.ledger

    def views(self, pid, job_ids):
        responses,state=self.queries.jobs.get_many(pid,job_ids)
        nodes={n['id']:n for n in state['nodes']}
        versions={v['id']:v for v in state['resultVersions']}
        return [job_view(value,nodes,versions) for value in responses],state['changeCursor']

    def fit(self, run, name, data, *, basis=None):
        result=self.bridge._result(name,data=deepcopy(data),basis=basis)
        try:return self.bridge._checked_result(run,result)
        except ContractError as error:
            if error.code!='AGENT_RECORD_TOO_LARGE':raise
        tasks=result['data'].get('tasks',[result['data'].get('task')])
        for task in tasks:
            if task is None:continue
            task.update(outputs=[],adoptions=[],controls=[],detailsTruncated=True)
            if task['error']:task['error']['message']=task['error']['message'][:256]
        return self.bridge._checked_result(run,result)

    def list(self, pid, args, limit):
        payload=dict(args,limit=limit)
        value=self.queries.execute(dict(contractVersion=1,projectId=pid,query='job.list',payload=payload))
        state=self.bridge.reads.snapshot(pid);nodes={n['id']:n for n in state['nodes']}
        versions={v['id']:v for v in state['resultVersions']}
        return dict(items=[job_view({'task':row},nodes,versions,detail=False) for row in value['items']],
            nextCursor=value['nextCursor'],changeCursor=value['changeCursor'])

    def read(self, pid, rid, call_id, run, name, args):
        if name=='job_list':
            limit=args.get('limit',10)
            while True:
                data=self.list(pid,args,limit);result=self.bridge._result(name,data=data)
                try:return self.bridge._checked_result(run,result)
                except Exception as error:
                    if getattr(error,'code',None)!='AGENT_RECORD_TOO_LARGE' or limit<=1:raise
                    limit=max(1,limit//2)
        tasks,cursor=self.views(pid,[args['jobId']]);task=tasks[0]
        result=self.fit(run,name,dict(task=task,changeCursor=cursor),basis='00000000-0000-4000-8000-000000000000')
        self.ledger.observe_task(pid,rid,call_id,task)
        result['basisRef']=self.bridge._save_basis(pid,rid,dict(scope='job_current',projectId=pid,jobId=task['jobId'],revision=task['revision']),
            [dict(objectType='job',id=task['jobId'],revision=task['revision'])],[])
        return result
