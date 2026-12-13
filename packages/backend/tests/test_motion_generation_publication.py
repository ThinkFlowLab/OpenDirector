"""6F: production adapters publish one checked result and atomically adopt its document."""
from contextlib import contextmanager
from copy import deepcopy
import json
from threading import Event
from time import monotonic,sleep

import httpx
import pytest
from opendirector_contracts import ContractError
from .test_motion import runtime,new_node,query,submit,edit,working_edit
from .test_motion_stage2 import bind
from .test_text_generation import configure
from .test_models import sse
from .test_motion_generation_inputs import admission
from .test_motion_generation_recovery import Frames
from .motion_author_fixtures import author,canonical
from .test_motion_stage4_outputs import wait,control
from tests.support.motion_samples import sample


def prepare(r,handler,*,base=False):
    configure(r);pid,nid=new_node(r)
    if base:edit(r,pid,nid,{'key':'save','bundle':sample('brand')})
    bind(r,pid,nid)
    config=query(r,pid,'generation.get',nodeId=nid);spec=config['spec']
    result=submit(r,pid,'generation.save',{'nodeId':nid,'specId':spec['id'],
        'promptParts':[{'type':'text','text':'制作简洁品牌动画'}],
        **{k:spec[k] for k in ['modelBinding','parameterSchemaKey','parameters']}},config['expectedVersions'])
    assert result['outcome']=='applied',result
    generator=r.jobs.output_consumer.motion_generation;frames=Frames(r);frames.available=lambda:True
    generator.frames=frames;r.models.adapter.transport=httpx.MockTransport(handler)
    return pid,nid,generator,frames


def start(r,pid,nid):
    r.jobs.start();base=query(r,pid,'generation.get',nodeId=nid)
    command={'contractVersion':1,'projectId':pid,'operationId':__import__('uuid').uuid4().__str__(),
        'command':'creation.submit','expectedVersions':base['expectedVersions'],
        'payload':{'nodeId':nid,'specId':base['spec']['id'],'source':'generation'}}
    receipt=r.commands.submit(command);assert receipt['outcome']=='accepted',receipt
    return receipt['jobIds'][0],command


def test_production_repair_publishes_only_final_motion_and_rebases_document_atomically(runtime):
    r=runtime;good=canonical(sample('brand'));bad=author(good);bad['layers'][0]['startFrame']=.5;calls=[]
    def model(req):calls.append(req);return sse(json.dumps(bad if len(calls)==1 else author(good)))
    pid,nid,_,_=prepare(r,model);jid,command=start(r,pid,nid)
    job=wait(r,pid,jid,{'succeeded','failed','interrupted'});assert job['status']=='succeeded',(job,r.jobs.issues)
    assert len(calls)==2 and len(job['outputs'])==1
    assert job['executorKey']=='local.motion.generate.deepseek'
    assert 'local.motion.generate.minimax' in r.jobs.executors._profiles
    state=r.projects.read(pid);assert len(state['assets'])==len(state['resultVersions'])==1
    version=state['resultVersions'][0];doc=state['editorDocuments'][0];node=state['nodes'][0]
    assert version['asset']['kind']=='motion' and node['currentResultVersionId']==version['id']
    assert doc['data']['bundle']==good and doc['data']['baseResultVersionId']==version['id']
    assert doc['data']['baseSelectionRevision']==node['selectionRevision']
    assert doc['data']['undoStack']==doc['data']['redoStack']==[]
    assert not query(r,pid,'motion.get',nodeId=nid,scope='working')['working']['dirty']
    assert state['adoptionRecords'][-1]['outcome']=='adopted'
    before=deepcopy(state);assert r.commands.submit(command)['jobIds']==[jid]
    r.jobs.recover_project(pid);assert r.projects.read(pid)==before and len(calls)==2
    r.projects.close_all();assert r.projects.read(pid)==before


@pytest.mark.parametrize('delivery',['image_node','video_node','download'])
def test_exporting_old_motion_does_not_supersede_an_inflight_generation(runtime,delivery):
    from .test_motion_stage4_admission import request as output_request
    from opendirector_backend.modules.jobs.executors import Executor,ExecutionInterrupted
    from opendirector_backend.modules.motion.program import VERSION
    ready=Event();release=Event();r=runtime
    def model(_):
        ready.set();assert release.wait(30)
        return sse(json.dumps(author(sample('chart'))))
    pid,nid,_,_=prepare(r,model,base=True)
    # Keep the output task explicitly paused: this test isolates acceptance's
    # effect on adoption, independently of the already tested media encoder.
    def paused(_):raise ExecutionInterrupted()
    r.jobs.executors._profiles['local.motion']=Executor('local.motion',VERSION,('motion_render',),
        dict(cancel=True,reconcile=False,resumeModes=['restart_local'],motionDeliveries=['image_node','video_node','download']),paused)
    jid,_=start(r,pid,nid)
    try:
        assert ready.wait(30)
        before=query(r,pid,'node.get',nodeId=nid)['node']
        receipt=r.commands.submit(output_request(r,pid,nid,delivery));assert receipt['outcome']=='accepted',receipt
        after=query(r,pid,'node.get',nodeId=nid)['node']
        assert after['runEpoch']==before['runEpoch']
        release.set();job=wait(r,pid,jid,{'succeeded','failed','interrupted'})
        assert job['status']=='succeeded',job
        current=query(r,pid,'node.get',nodeId=nid)['node']
        assert current['currentResultVersionId']==job['outputs'][0]['resultVersionId']
        state=r.projects.read(pid)
        fixed=next(s for s in state['inputSnapshots'] if s['operationId']==receipt['operationId'])
        assert fixed['configuration']['sourceResultVersionId']==before['currentResultVersionId']
        assert fixed['configuration']['sourceResultVersionId']!=current['currentResultVersionId']
    finally:release.set()


@pytest.mark.parametrize('change',['draft','lock','config','selection'])
def test_concurrent_user_changes_retain_generation_history_without_overwriting_work(runtime,change):
    r=runtime;pid,nid,_,frames=prepare(r,lambda _:sse(json.dumps(author(sample('chart')))),base=True)
    ready=Event();release=Event();original=frames.session
    @contextmanager
    def held(context,**kwargs):
        ready.set();assert release.wait(20)
        with original(context,**kwargs) as surface:yield surface
    frames.session=held;jid,_=start(r,pid,nid);assert ready.wait(20)
    if change=='draft':working_edit(r,pid,nid,{'key':'transform','layerId':'card','pose':{'x':100,'y':200,'scale':1,'rotation':0}})
    elif change=='selection':edit(r,pid,nid,{'key':'save','bundle':sample('transition')})
    elif change=='lock':
        node=query(r,pid,'node.get',nodeId=nid)['node']
        out=submit(r,pid,'node.set_lock',{'nodeId':nid,'locked':True},[{'objectType':'node','id':nid,'revision':node['revision']}]);assert out['outcome']=='applied',out
    else:assert bind(r,pid,nid,{'ratio':'9:16','duration':10})['outcome']=='applied'
    doc=deepcopy(r.projects.read(pid)['editorDocuments'][0]);node=query(r,pid,'node.get',nodeId=nid)['node']
    release.set();job=wait(r,pid,jid,{'succeeded','failed','interrupted'})
    assert job['status']=='succeeded',(job,r.jobs.issues)
    state=r.projects.read(pid);assert state['editorDocuments'][0]==doc
    assert query(r,pid,'node.get',nodeId=nid)['node']['currentResultVersionId']==node['currentResultVersionId']
    adoption=next(a for a in state['adoptionRecords'] if a['jobId']==jid)
    assert adoption['outcome']=='retained' and adoption['reasons']


def test_document_sync_failure_rolls_back_registration_and_resumes_without_model_request(runtime,monkeypatch):
    from opendirector_backend.modules.motion import working
    r=runtime;calls=[];pid,nid,_,_=prepare(r,lambda req:(calls.append(req) or sse(json.dumps(author(sample('brand'))))))
    original=working.write;failed=[]
    def fail(*args):
        if not failed:failed.append(True);raise ContractError('CONTROLLED_REGISTER_FAILURE','受控事务失败')
        return original(*args)
    monkeypatch.setattr(working,'write',fail);jid,_=start(r,pid,nid)
    job=wait(r,pid,jid,{'interrupted','failed','succeeded'})
    assert job['status']=='interrupted' and job['checkpoint']['recovery']['mode']=='register_outputs',job
    state=r.projects.read(pid);assert not state['assets'] and not state['resultVersions']
    assert state['editorDocuments'][0]['data']['bundle'] is None
    control(r,pid,jid,'resume');until=monotonic()+20
    while monotonic()<until:
        job=query(r,pid,'job.get',jobId=jid)['task']['job']
        if job['status']=='succeeded':break
        sleep(.02)
    assert job['status']=='succeeded' and len(calls)==1,(job,r.jobs.issues)
    state=r.projects.read(pid);assert len(state['assets'])==len(state['resultVersions'])==1
    assert state['editorDocuments'][0]['data']['baseResultVersionId']==job['outputs'][0]['resultVersionId']
