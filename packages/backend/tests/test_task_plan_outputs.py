"""Dependency values use exact rendered slots and live temporary delivery."""
from copy import deepcopy
import pytest
from opendirector_contracts import ContractError
from .test_motion import runtime
from .test_motion_stage4_outputs import output_runtime,make,wait
from .test_motion_stage4_admission import request


def test_multi_output_binding_uses_its_slot_and_result_owner(output_runtime):
    r,_=output_runtime;pid,nid,_=make(r);cmd=request(r,pid,nid,'image_node')
    cmd['payload']['frames']=[0,119];cmd['payload'].pop('frame',None)
    r.jobs.start();receipt=r.commands.submit(cmd);assert receipt['outcome']=='accepted',receipt
    job=wait(r,pid,receipt['jobIds'][0],{'succeeded','failed','interrupted'});assert job['status']=='succeeded',job
    state=r.projects.read(pid);facts=dict(jobIds=[job['id']],receipt=receipt)
    binding=dict(value='resultVersionId',outputIndex=1)
    rid=r.jobs.plans._source(state,facts,binding)
    assert rid==job['outputs'][1]['resultVersionId'] and rid!=job['outputs'][0]['resultVersionId']
    owner=r.jobs.plans._source(state,facts,{**binding,'value':'nodeId'})
    assert owner!=nid and owner==next(v['nodeId'] for v in state['resultVersions'] if v['id']==rid)
    with pytest.raises(ContractError):r.jobs.plans._source(state,facts,{**binding,'outputIndex':2})


def test_download_dependency_checks_expiry_and_actual_file(output_runtime):
    r,_=output_runtime;pid,nid,_=make(r);r.jobs.start();receipt=r.commands.submit(request(r,pid,nid,'download'))
    job=wait(r,pid,receipt['jobIds'][0],{'succeeded','failed','interrupted'});assert job['status']=='succeeded',job
    state=r.projects.read(pid);facts=dict(jobIds=[job['id']],receipt=receipt);binding=dict(value='download')
    file=r.jobs.plans._source(state,facts,binding)
    assert file==job['delivery']['file'] and not job['outputs']
    expired=deepcopy(state);next(j for j in expired['jobs'] if j['id']==job['id'])['delivery']['file']['expiresAt']='2000-01-01T00:00:00Z'
    with pytest.raises(ContractError,match='过期'):r.jobs.plans._source(expired,facts,binding)
    (r.jobs.output_consumer.downloads.directory(pid)/(job['id']+'.mp4')).unlink()
    with pytest.raises((ContractError,OSError)):r.jobs.plans._source(state,facts,binding)


def test_generation_then_bound_mp4_runs_through_public_plan(output_runtime):
    from .test_motion_generation_recovery import configured,response
    from .motion_author_fixtures import canonical
    from tests.support.motion_samples import sample
    from .test_task_plans import plan,step
    from .test_generation_access import submission
    r,provider=output_runtime;value=canonical(sample('brand'))
    pid,nid,*_=configured(r,lambda request:response(value),frames=provider,publish=True)
    steps=[step(submission(r,pid,nid),'generate'),dict(id='render',command='motion.render',expectedVersions=[],
        payload=dict(nodeId=nid,delivery='download',background='#000000'),
        bindings=[dict(source='generate',path='/payload/resultVersionId',value='resultVersionId',outputIndex=0)])]
    receipt=plan(r,pid,steps);assert receipt['outcome']=='accepted',receipt
    root=wait(r,pid,receipt['jobIds'][0],{'succeeded','failed','interrupted'});assert root['status']=='succeeded',root
    facts=root['checkpoint']['taskPlan']['steps'];state=r.projects.read(pid)
    generated=next(j for j in state['jobs'] if j['id']==facts[0]['jobIds'][0])
    rendered=next(j for j in state['jobs'] if j['id']==facts[1]['jobIds'][0])
    assert facts[1]['request']['payload']['resultVersionId']==generated['outputs'][0]['resultVersionId']
    assert rendered['status']=='succeeded' and rendered['delivery']['file'] and not rendered['outputs']
    assert len(state['nodes'])==1 and len(state['jobs'])==3
