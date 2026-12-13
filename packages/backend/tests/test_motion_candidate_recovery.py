"""Explicit candidate repair keeps terminal history and uses public admission."""
from copy import deepcopy
import json
from uuid import uuid4

from .test_motion import runtime,query
from .test_models import sse
from .test_motion_author_generation import document
from .test_motion_generation_recovery import configured,start,done


def failed(r,*,publish=False,bad_patch=False):
    bad=document();bad['layers'][0]['content'][0]['y']=9999;calls=[];mode={'repair':False}
    def model(request):
        payload=json.loads(request.content);calls.append(payload)
        if not mode['repair']:
            if bad_patch and len(calls)>1:
                from opendirector_backend.modules.motion.generation_contract import fingerprint
                return sse(json.dumps(dict(format='motion.author.patch.v1',baseFingerprint=fingerprint(bad),changes=[dict(path='/layers/99/label',value='bad')])))
            return sse(json.dumps(bad))
        last=-2 if payload['messages'][-1]['content'].startswith('本次继续修复') else -1
        scope=json.loads(payload['messages'][last]['content'].split('\n',1)[1])
        return sse(json.dumps(dict(format='motion.author.patch.v1',baseFingerprint=scope['baseFingerprint'],
            changes=[dict(path='/layers/0/content/0/y',value=0)])))
    pid,nid,_,generator,_,found=configured(r,model,publish=publish)
    original=done(r,pid,start(r,pid,nid))
    assert original['status']=='failed' and original['error']['code']=='MOTION_REPAIR_NO_PROGRESS',original
    return pid,nid,original,mode,calls,found


def test_failed_candidate_repairs_in_new_job_without_new_node_or_rewriting_original(runtime):
    r=runtime;pid,nid,old,mode,calls,found=failed(r)
    plan=query(r,pid,'motion.repair_plan',nodeId=nid,sourceJobId=old['id'])
    assert plan['canRepair'],plan
    mode['repair']=True
    command=dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),command='motion.repair',
        expectedVersions=plan['expectedVersions'],payload=dict(nodeId=nid,sourceJobId=old['id'],inputFingerprint=plan['inputFingerprint']))
    receipt=r.commands.submit(command);assert receipt['outcome']=='accepted',receipt
    current=done(r,pid,receipt['jobIds'][0]);assert current['status']=='interrupted',current
    state=r.projects.read(pid);assert len(state['nodes'])==1 and len(state['jobs'])==2 and found
    assert query(r,pid,'job.get',jobId=old['id'])['task']['job']==old
    assert current['checkpoint']['motionGeneration']['rounds'][0]['purpose']=='repair'
    snapshot=next(v for v in state['inputSnapshots'] if v['id']==current['inputSnapshotId'])
    assert snapshot['configuration']['motionGeneration']['recovery']['sourceJobId']==old['id']
    assert r.commands.submit(command)['jobIds']==receipt['jobIds']
    assert len(r.projects.read(pid)['jobs'])==2 and len(calls)==3


def test_plan_rejects_missing_and_changed_sources_before_calls(runtime):
    r=runtime;pid,nid,old,mode,calls,found=failed(r);before=len(calls)
    missing=query(r,pid,'motion.repair_plan',nodeId=nid,sourceJobId=str(uuid4()))
    assert not missing['canRepair'] and missing['reason']=='MOTION_RECOVERY_SOURCE'
    spec=query(r,pid,'generation.get',nodeId=nid)
    from .test_motion import submit
    payload=dict(nodeId=nid,specId=spec['spec']['id'],**{k:spec['spec'][k] for k in ['modelBinding','parameterSchemaKey','parameters']},promptParts=[dict(type='text',text='已改变需求')])
    assert submit(r,pid,'generation.save',payload,spec['expectedVersions'])['outcome']=='applied'
    changed=query(r,pid,'motion.repair_plan',nodeId=nid,sourceJobId=old['id'])
    assert not changed['canRepair'] and changed['reason']=='MOTION_RECOVERY_INPUT_CHANGED'
    assert len(calls)==before and not found


def test_repair_feedback_is_frozen_with_new_job_and_bound_to_preflight(runtime):
    from .test_models import sse
    r=runtime;pid,nid,old,mode,calls,found=failed(r)
    feedback='请修复实际的局部 y 坐标，保留其他内容。'
    plan=query(r,pid,'motion.repair_plan',nodeId=nid,sourceJobId=old['id'],feedback=feedback)
    plain=query(r,pid,'motion.repair_plan',nodeId=nid,sourceJobId=old['id'])
    assert plan['canRepair'] and plan['inputFingerprint']!=plain['inputFingerprint']
    requests=[]
    def model(request):
        wire=json.loads(request.content);requests.append(wire)
        assert wire['messages'][-1]['content'].endswith(feedback)
        scope=json.loads(wire['messages'][-2]['content'].split('\n',1)[1])
        return sse(json.dumps(dict(format='motion.author.patch.v1',baseFingerprint=scope['baseFingerprint'],
            changes=[dict(path='/layers/0/content/0/y',value=0)])))
    r.models.adapter.transport=__import__('httpx').MockTransport(model)
    command=dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),command='motion.repair',
        expectedVersions=plan['expectedVersions'],payload=dict(nodeId=nid,sourceJobId=old['id'],inputFingerprint=plan['inputFingerprint'],feedback=feedback))
    receipt=r.commands.submit(command);assert receipt['outcome']=='accepted',receipt
    current=done(r,pid,receipt['jobIds'][0]);assert current['status']=='interrupted',current
    state=r.projects.read(pid);snapshot=next(s for s in state['inputSnapshots'] if s['id']==current['inputSnapshotId'])
    assert snapshot['configuration']['motionGeneration']['recovery']['feedback']==feedback
    assert query(r,pid,'job.get',jobId=old['id'])['task']['job']==old
    assert len(requests)==1 and r.commands.submit(command)==receipt


def test_rejected_patch_recovers_the_previous_bound_candidate(runtime):
    r=runtime;pid,nid,old,mode,calls,found=failed(r,bad_patch=True)
    assert old['checkpoint']['motionGeneration']['candidate'] is None
    plan=query(r,pid,'motion.repair_plan',nodeId=nid,sourceJobId=old['id']);assert plan['canRepair'],plan
    mode['repair']=True
    receipt=r.commands.submit(dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),command='motion.repair',
        expectedVersions=plan['expectedVersions'],payload=dict(nodeId=nid,sourceJobId=old['id'],inputFingerprint=plan['inputFingerprint'])))
    assert receipt['outcome']=='accepted',receipt
    job=done(r,pid,receipt['jobIds'][0]);assert job['status']=='interrupted' and found,job
    assert len(calls)==3 and len(r.projects.read(pid)['jobs'])==2


def test_assistant_repair_uses_public_basis_and_wait_link_without_a_new_ui(runtime):
    from .test_agent_generation import agent,ok,invoke
    from .test_agent_tools import records
    r=runtime;pid,nid,old,mode,calls,found=failed(r);h=agent(r,pid)
    plan=ok(h,'motion_repair_plan',dict(nodeId=nid,sourceJobId=old['id'],feedback='保留设计，仅修复坐标。'))
    assert plan['data']['canRepair'] and plan['basisRef']
    mode['repair']=True
    out=ok(h,'motion_repair',dict(nodeId=nid,basisRef=plan['basisRef'],wait=False))
    assert out['data']['submitted'] and not out['data']['waitingRequested']
    current=done(r,pid,out['data']['jobId']);assert current['status']=='interrupted',current
    call=records(h,'tool_call')[-1]
    assert h['bridge'].execute(pid,h['run']['runId'],call['id'])==out
    assert len(r.projects.read(pid)['jobs'])==2 and len(calls)==3 and found


def test_stale_repair_basis_does_not_submit(runtime):
    from .test_agent_generation import agent,ok,invoke
    from .test_motion import submit
    r=runtime;pid,nid,old,mode,calls,found=failed(r);h=agent(r,pid)
    plan=ok(h,'motion_repair_plan',dict(nodeId=nid,sourceJobId=old['id']));before=len(calls)
    source=query(r,pid,'generation.get',nodeId=nid)
    payload=dict(nodeId=nid,specId=source['spec']['id'],**{k:source['spec'][k] for k in ['modelBinding','parameterSchemaKey','parameters']},promptParts=[dict(type='text',text='新需求')])
    assert submit(r,pid,'generation.save',payload,source['expectedVersions'])['outcome']=='applied'
    out=invoke(h,'motion_repair',dict(nodeId=nid,basisRef=plan['basisRef'],wait=False))
    assert out['status']=='failed' and out['error']['code']=='MOTION_RECOVERY_INPUT_CHANGED'
    assert len(calls)==before and len(r.projects.read(pid)['jobs'])==1


def test_expired_candidate_and_readonly_agent_cannot_start_paid_repair(runtime):
    from .test_agent_tools import start as start_agent,invoke
    r=runtime;pid,nid,old,mode,calls,found=failed(r);before=len(calls)
    h=dict(r=r,pid=pid,s=r.assistant,session=r.assistant.create_session(pid),bridge=r.agent_tools)
    start_agent(h,mode='read')
    result=invoke(h,'motion_repair',dict(nodeId=nid,basisRef=str(uuid4()),wait=False))
    assert result['status']=='rejected' and result['error']['code']=='AGENT_TOOL_SCOPE'
    artifact=old['checkpoint']['motionGeneration']['candidate']
    directory=r.queries.motion_recovery.candidates.directory(pid,old['id'])
    (directory/(artifact['token']+'.content')).unlink()
    plan=query(r,pid,'motion.repair_plan',nodeId=nid,sourceJobId=old['id'])
    assert not plan['canRepair'] and plan['reason']=='ASSET_FILE_MISSING'
    assert len(calls)==before and len(r.projects.read(pid)['jobs'])==1


def test_unknown_original_request_is_not_converted_into_a_new_repair(runtime):
    import httpx
    r=runtime;calls=[]
    def model(request):
        calls.append(request);return httpx.Response(503,json=dict(error=dict(message='controlled unknown')))
    pid,nid,_,_,_,_=configured(r,model);old=done(r,pid,start(r,pid,nid))
    assert old['submission']['state']=='unknown'
    plan=query(r,pid,'motion.repair_plan',nodeId=nid,sourceJobId=old['id'])
    assert not plan['canRepair'] and len(calls)==1 and len(r.projects.read(pid)['jobs'])==1


def test_assistant_default_wait_repair_publishes_and_adopts_only_the_checked_new_result(runtime):
    from .test_agent_generation import agent,ok
    from .test_agent_tools import records
    r=runtime;pid,nid,old,mode,calls,found=failed(r,publish=True);h=agent(r,pid)
    plan=ok(h,'motion_repair_plan',dict(nodeId=nid,sourceJobId=old['id']));mode['repair']=True
    out=ok(h,'motion_repair',dict(nodeId=nid,basisRef=plan['basisRef']))
    assert out['data']['waitResult']['outcome']=='completed',out
    state=r.projects.read(pid);node=next(n for n in state['nodes'] if n['id']==nid)
    assert len(state['nodes'])==1 and len(state['resultVersions'])==1 and len(state['jobs'])==2
    assert node['currentResultVersionId']==state['resultVersions'][0]['id']
    assert query(r,pid,'job.get',jobId=old['id'])['task']['job']==old
    assert len(records(h,'job_link'))==1 and len(calls)==3
