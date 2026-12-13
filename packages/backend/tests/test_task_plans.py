"""Dependency plans use real domain commands, frozen inputs and receipt replay."""
from copy import deepcopy
import json
from uuid import uuid4

import httpx
import pytest
from opendirector_backend.kernel.commands import ReceiptUnknown
from .test_motion import runtime,query,submit
from .test_text_generation import configure,save
from .test_models import sse
from .test_references import create,add
from .test_generation_access import submission,wait


def step(command,identity,**extra):
    return dict(id=identity,**{k:deepcopy(command[k]) for k in ['command','payload','expectedVersions']},**extra)


def plan(r,pid,steps):
    r.jobs.start()
    return submit(r,pid,'task.plan.submit',dict(title='依赖调度隔离验收',steps=steps))


def done(r,pid,jid):
    return wait(r,pid,jid,lambda v:v['task']['job']['status'] in {'succeeded','failed','interrupted','cancelled'})['task']['job']


def create_step(identity,**extra):
    return dict(id=identity,command='node.create',payload=dict(kind='text',title=identity,position=dict(x=0,y=0)),expectedVersions=[],**extra)


def test_plan_ordinary_steps_bind_new_nodes_and_replay_without_new_work(runtime):
    r=runtime;pid=r.projects.create('计划')['id']
    child=create_step('child',dependsOn=['parent'],bindings=[dict(source='parent',path='/payload/title',value='nodeId')])
    receipt=plan(r,pid,[create_step('parent'),child]);assert receipt['outcome']=='accepted',receipt
    job=done(r,pid,receipt['jobIds'][0]);assert job['status']=='succeeded',job
    facts=job['checkpoint']['taskPlan']['steps'];state=r.projects.read(pid)
    assert len(state['nodes'])==2 and len(state['jobs'])==1 and not job['outputs']
    parent=next(n for n in state['nodes'] if n['title']=='parent')
    assert next(n for n in state['nodes'] if n['id']!=parent['id'])['title']==parent['id']
    original=r.projects.store.operation(pid,job['operationId'])
    assert r.commands.submit(original['request'])==receipt
    assert len(r.projects.read(pid)['nodes'])==2 and all(s['status']=='completed' for s in facts)


def test_two_generation_branches_join_with_exact_result_bindings(runtime):
    r=runtime;model=configure(r);pid=r.projects.create('并行汇合')['id'];nodes=[create(r,pid) for _ in range(3)]
    for index,node in enumerate(nodes):save(r,pid,node,model,[dict(type='text',text=f'步骤{index}')])
    add(r,pid,nodes[0]['id'],nodes[2]['id']);add(r,pid,nodes[1]['id'],nodes[2]['id'])
    state=r.projects.read(pid);spec=next(s for s in state['generationSpecs'] if s['ownerNodeId']==nodes[2]['id'])
    refs=[ref for ref in state['references'] if ref['targetSpecId']==spec['id']];assert len(refs)==2
    calls=[]
    def respond(request):
        value=json.loads(request.content);calls.append(value)
        return sse('正式结果'+str(len(calls)))
    r.models.adapter.transport=httpx.MockTransport(respond)
    steps=[step(submission(r,pid,nodes[i]['id']),name) for i,name in enumerate(['a','b'])]
    steps.append(step(submission(r,pid,nodes[2]['id']),'join',dependsOn=['a','b'],bindings=[
        dict(source='a' if ref['sourceNodeId']==nodes[0]['id'] else 'b',path='/payload/inputResults/'+ref['id'],value='resultVersionId') for ref in refs]))
    receipt=plan(r,pid,steps);assert receipt['outcome']=='accepted',receipt
    job=done(r,pid,receipt['jobIds'][0]);assert job['status']=='succeeded',job
    state=r.projects.read(pid);facts=job['checkpoint']['taskPlan']['steps'];assert len(calls)==3
    bound=next(s for s in facts if s['stepId']=='join')['request']['payload']['inputResults']
    target_job=next(j for j in state['jobs'] if j['id']==facts[2]['jobIds'][0])
    snapshot=next(s for s in state['inputSnapshots'] if s['id']==target_job['inputSnapshotId'])
    assert snapshot['configuration']['inputResults']==bound
    assert '正式结果1' in json.dumps(calls[2],ensure_ascii=False) and '正式结果2' in json.dumps(calls[2],ensure_ascii=False)
    assert len(state['jobs'])==4 and all(j['status']=='succeeded' for j in state['jobs'])


def test_failed_branch_blocks_only_its_dependants_and_preserves_independent_work(runtime):
    r=runtime;pid=r.projects.create('失败分支')['id'];bad=dict(id='bad',command='creation.submit',
        payload=dict(nodeId=str(uuid4()),specId=str(uuid4()),source='generation'),expectedVersions=[])
    receipt=plan(r,pid,[bad,create_step('blocked',dependsOn=['bad']),create_step('kept')])
    assert receipt['outcome']=='accepted',receipt
    job=done(r,pid,receipt['jobIds'][0]);assert job['status']=='failed',job
    state=r.projects.read(pid);assert [n['title'] for n in state['nodes']]==['kept']
    assert [s['status'] for s in job['checkpoint']['taskPlan']['steps']]==['failed','blocked','completed']


@pytest.mark.parametrize('mode',['cycle','missing','duplicate'])
def test_invalid_graph_rejects_before_any_job_or_node_is_created(runtime,mode):
    r=runtime;pid=r.projects.create('拒绝')['id'];steps=[create_step('a'),create_step('b')]
    if mode=='cycle':steps[0]['dependsOn']=['b'];steps[1]['dependsOn']=['a']
    elif mode=='missing':steps[1]['dependsOn']=['absent']
    else:steps[1]['id']='a'
    receipt=plan(r,pid,steps);assert receipt['outcome']=='rejected',receipt
    state=r.projects.read(pid);assert not state['jobs'] and not state['nodes']


def test_lost_step_receipt_resumes_original_operation_without_duplicate_nodes(runtime,monkeypatch):
    r=runtime;pid=r.projects.create('回执恢复')['id'];original=r.commands.submit;lost=[]
    def submit_command(command,**kwargs):
        receipt=original(command,**kwargs)
        if command['command']=='node.create' and not lost:lost.append(command['operationId']);raise ReceiptUnknown(command)
        return receipt
    monkeypatch.setattr(r.commands,'submit',submit_command)
    receipt=plan(r,pid,[create_step('once')]);job=done(r,pid,receipt['jobIds'][0])
    assert job['status']=='interrupted' and len(r.projects.read(pid)['nodes'])==1,job
    monkeypatch.setattr(r.commands,'submit',original)
    result=submit(r,pid,'job.resume',dict(jobId=job['id']),[dict(objectType='job',id=job['id'],revision=job['revision'])])
    assert result['outcome']=='applied',result
    resumed=wait(r,pid,job['id'],lambda v:v['task']['job']['status'] in {'succeeded','failed','cancelled'})['task']['job']
    assert resumed['status']=='succeeded',resumed
    assert len(r.projects.read(pid)['nodes'])==1
    assert resumed['checkpoint']['taskPlan']['steps'][0]['operationId']==lost[0]


def test_explicit_old_result_is_frozen_and_foreign_result_is_rejected(runtime):
    from .test_references import save_text
    r=runtime;model=configure(r);pid=r.projects.create('固定版本')['id']
    source=create(r,pid);target=create(r,pid);other=create(r,pid)
    old=save_text(r,pid,source['id'],'固定旧文案')['currentResultVersionId']
    save_text(r,pid,source['id'],'稍后修改的新文案')
    foreign=save_text(r,pid,other['id'],'其他节点')['currentResultVersionId']
    save(r,pid,target,model,[dict(type='text',text='根据参考生成')]);add(r,pid,source['id'],target['id'])
    ref=r.projects.read(pid)['references'][0];seen=[]
    r.models.adapter.transport=httpx.MockTransport(lambda request:seen.append(json.loads(request.content)) or sse('完成'))
    bad=submission(r,pid,target['id']);bad['payload']['inputResults']={ref['id']:foreign}
    assert r.commands.submit(bad)['outcome']=='rejected'
    command=submission(r,pid,target['id']);command['payload']['inputResults']={ref['id']:old}
    r.jobs.start();receipt=r.commands.submit(command);assert receipt['outcome']=='accepted',receipt
    job=done(r,pid,receipt['jobIds'][0]);assert job['status']=='succeeded',job
    assert '固定旧文案' in json.dumps(seen,ensure_ascii=False) and '稍后修改的新文案' not in json.dumps(seen,ensure_ascii=False)


def test_inspection_dependency_requires_readable_report_and_exact_new_node_mapping(runtime):
    from .test_motion_inspection import setup,request
    from opendirector_contracts import ContractError
    r=runtime;pid,nid,service,_=setup(r)
    receipt=r.commands.submit(request(r,pid,nid,frames=[0]));job=done(r,pid,receipt['jobIds'][0])
    fact=dict(jobIds=[job['id']],receipt=receipt);binding=dict(value='inspection')
    evidence=r.jobs.plans._source(r.projects.read(pid),fact,binding)
    assert evidence['frames']==[0]
    contact=evidence['contact'];(service.files.directory(pid,job['id'])/(contact['token']+'.content')).unlink()
    with pytest.raises(ContractError,match='检查报告'):r.jobs.plans._source(r.projects.read(pid),fact,binding)


def test_cancel_during_step_preparation_prevents_its_late_business_write(runtime,monkeypatch):
    from threading import Event
    r=runtime;pid=r.projects.create('计划停止边界')['id'];entered=Event();release=Event();original=r.commands.submit
    def held(command,**options):
        if command['command']=='node.create':entered.set();assert release.wait(10)
        return original(command,**options)
    monkeypatch.setattr(r.commands,'submit',held)
    receipt=plan(r,pid,[create_step('late')]);assert entered.wait(10)
    root=query(r,pid,'job.get',jobId=receipt['jobIds'][0])['task']['job']
    try:
        cancel=submit(r,pid,'job.cancel',dict(jobId=root['id']),[dict(objectType='job',id=root['id'],revision=root['revision'])])
        assert cancel['outcome']=='applied',cancel
    finally:release.set()
    job=done(r,pid,root['id']);assert job['status']=='cancelled',job
    assert not r.projects.read(pid)['nodes']
    fact=job['checkpoint']['taskPlan']['steps'][0]
    assert r.projects.store.operation(pid,fact['operationId'])['receipt']['error']['code']=='TASK_PLAN_STOPPED'


def test_current_adoption_requirement_pauses_without_switching_output_and_resumes(runtime,monkeypatch):
    from .test_node_content import text_request
    from .test_references import save_text,select,node as current_node
    r=runtime;pid=r.projects.create('采用条件')['id'];source=create(r,pid)
    original=r.jobs.plans._source;changed=[]
    def switch(state,fact,binding):
        if binding.get('requireCurrent') and not changed:
            changed.append(True);save_text(r,pid,source['id'],'用户后来选择的文案');state=r.projects.read(pid)
        return original(state,fact,binding)
    monkeypatch.setattr(r.jobs.plans,'_source',switch)
    first=step(text_request(pid,source,'上游确切文案'),'first')
    dependent=create_step('dependent',bindings=[dict(source='first',path='/payload/title',value='resultVersionId',requireCurrent=True)])
    receipt=plan(r,pid,[first,dependent,create_step('independent')]);root=done(r,pid,receipt['jobIds'][0])
    assert root['status']=='interrupted',root
    fact=root['checkpoint']['taskPlan']['steps'][1];assert fact['status']=='attention'
    assert fact['error']['code']=='TASK_PLAN_RESULT_NOT_SELECTED'
    rid=root['checkpoint']['taskPlan']['steps'][0]['receipt']['location']['resultVersionId']
    assert current_node(r,pid,source['id'])['currentResultVersionId']!=rid
    assert len(r.projects.read(pid)['nodes'])==2
    select(r,pid,source['id'],rid)
    control=submit(r,pid,'job.resume',dict(jobId=root['id']),[dict(objectType='job',id=root['id'],revision=root['revision'])])
    assert control['outcome']=='applied',control
    final=wait(r,pid,root['id'],lambda v:v['task']['job']['status'] in {'succeeded','failed'})['task']['job']
    assert final['status']=='succeeded',final
    assert any(n['title']==rid for n in r.projects.read(pid)['nodes'])
    assert final['checkpoint']['taskPlan']['steps'][1]['operationId']==fact['operationId']
