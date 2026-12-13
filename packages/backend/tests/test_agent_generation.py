"""Generation tools: public contracts, frozen inputs and original accepted Jobs."""
from copy import deepcopy
from uuid import uuid4
import pytest
from .test_generation_access import access,adapter,model,target,submission
from .test_node_content import request,text_request,current
from .test_references import create,query,add


def test_catalog_by_kind_does_not_create_a_node(access):
    r=access(adapter(lambda ctx:None));m=model(r);pid=r.projects.create('M8-08 能力查询')['id'];before=r.projects.read(pid)
    out=query(r,pid,'generation.catalog',{'kind':'text'})
    assert out['nodeId'] is None and out['items'][0]['modelConfigId']==m['id']
    assert out['items'][0]['capabilities'][0]['defaults']=={'count':1}
    assert r.projects.read(pid)==before


def test_preflight_fingerprint_rejects_changed_reference_before_submit(access):
    r=access(adapter(lambda ctx:None));m=model(r);pid,n,save=target(r,m)
    assert r.commands.submit(save)['outcome']=='applied';source=create(r,pid)
    assert r.commands.submit(text_request(pid,source,'原参考'))['outcome']=='applied'
    add(r,pid,source['id'],n['id'])
    p=query(r,pid,'creation.preflight',{'nodeId':n['id']});assert p['executionAvailable'] and p['inputBasisFingerprint']
    command=submission(r,pid,n['id']);command['payload']['expectedInputFingerprint']=p['inputBasisFingerprint']
    source=current(r,pid,source['id']);assert r.commands.submit(text_request(pid,source,'修改参考'))['outcome']=='applied'
    out=r.commands.submit(command);assert out['outcome']=='rejected' and out['error']['code']=='INPUT_CHANGED'
    assert not r.projects.read(pid)['jobs']


def test_preflight_fingerprint_rejects_model_revision_change(access):
    r=access(adapter(lambda ctx:None));m=model(r);pid,n,save=target(r,m);r.commands.submit(save)
    p=query(r,pid,'creation.preflight',{'nodeId':n['id']});assert p['inputBasisFingerprint']
    # A prompt/spec change is rejected without submitting another paid task.
    cmd=submission(r,pid,n['id']);cmd['payload']['expectedInputFingerprint']=p['inputBasisFingerprint']
    model(r,identity=m['id'],key='changed-private-test-key')
    out=r.commands.submit(cmd);assert out['outcome']=='rejected' and out['error']['code']=='INPUT_CHANGED'
    assert not r.projects.read(pid)['jobs']

from .test_agent_tools import start,invoke,records


def agent(r,pid):
    h=dict(r=r,pid=pid,s=r.assistant,session=r.assistant.create_session(pid),bridge=r.agent_tools)
    start(h);return h


def ok(h,name,args):
    out=invoke(h,name,args);assert out['status']=='succeeded',out;return out


def test_four_node_types_and_default_configuration_use_public_commands(access):
    r=access(adapter(lambda ctx:None));m=model(r);pid=r.projects.create('四类节点')['id'];h=agent(r,pid)
    created=[ok(h,'node_create',{'kind':kind}) for kind in ['text','image','video','audio']]
    state=r.projects.read(pid);assert {n['kind'] for n in state['nodes']}=={'text','image','video','audio'}
    nid=created[0]['location']['nodeId'];config=ok(h,'generation_get',{'nodeId':nid})
    saved=ok(h,'generation_save',{'nodeId':nid,'basisRef':config['basisRef'],'promptParts':[{'type':'text','text':'新的创作任务'}]})
    value=query(r,pid,'generation.get',{'nodeId':nid})
    assert value['spec']['parameters']=={'count':1} and value['spec']['modelBinding']['modelConfigId']==m['id']
    preflight=ok(h,'creation_preflight',{'nodeId':nid});assert preflight['basisRef'] and preflight['data']['executionAvailable']
    assert not r.projects.read(pid)['jobs']


def test_reference_add_remove_and_stale_source_do_not_bypass_public_versions(access):
    r=access(adapter(lambda ctx:None));model(r);pid=r.projects.create('参考控制')['id'];h=agent(r,pid)
    source=ok(h,'node_create',{'kind':'text'});sid=source['location']['nodeId']
    ok(h,'text_save',dict(nodeId=sid,basisRef=source['basisRef'],text='参考正文'))
    target=ok(h,'node_create',{'kind':'text'});tid=target['location']['nodeId']
    source_basis=ok(h,'node_read',{'nodeId':sid});config=ok(h,'generation_get',{'nodeId':tid})
    r.commands.submit(text_request(pid,current(r,pid,sid),'用户修改后的正文'))
    stale=invoke(h,'reference_add',dict(nodeId=tid,sourceNodeId=sid,basisRef=config['basisRef'],sourceBasisRef=source_basis['basisRef']))
    assert stale['status']=='rejected' and stale['error']['code']=='VERSION_CONFLICT',stale
    source_basis=ok(h,'node_read',{'nodeId':sid});config=ok(h,'generation_get',{'nodeId':tid})
    ok(h,'reference_add',dict(nodeId=tid,sourceNodeId=sid,basisRef=config['basisRef'],sourceBasisRef=source_basis['basisRef']))
    config=ok(h,'generation_get',{'nodeId':tid});assert len(config['data']['references'])==1
    rid=config['data']['references'][0]['id']
    ok(h,'reference_remove',dict(nodeId=tid,referenceId=rid,basisRef=config['basisRef']))
    assert not query(r,pid,'generation.get',{'nodeId':tid})['references']
    assert not r.projects.read(pid)['jobs']


def test_invalid_parameters_and_wrong_basis_never_submit_generation(access):
    r=access(adapter(lambda ctx:None));model(r);pid=r.projects.create('参数校验')['id'];h=agent(r,pid)
    made=ok(h,'node_create',{'kind':'text'});nid=made['location']['nodeId'];cfg=ok(h,'generation_get',{'nodeId':nid})
    out=invoke(h,'generation_save',dict(nodeId=nid,basisRef=cfg['basisRef'],parameters={'count':99}))
    assert out['status']=='rejected' and out['error']['code']=='INVALID_PARAMETERS',out
    out=invoke(h,'generation_save',dict(nodeId=nid,basisRef=made['basisRef'],promptParts=[]))
    assert out['error']['code']=='AGENT_BASIS_INVALID'
    assert not r.projects.read(pid)['jobs']

from threading import Event
from concurrent.futures import ThreadPoolExecutor
from time import monotonic,sleep
from .test_agent_tools import pending
from opendirector_backend.modules.assistant.recovery import Reconciler
from opendirector_contracts import ContractError


def prepared(h):
    made=ok(h,'node_create',{'kind':'text'});nid=made['location']['nodeId']
    cfg=ok(h,'generation_get',{'nodeId':nid})
    ok(h,'generation_save',dict(nodeId=nid,basisRef=cfg['basisRef'],promptParts=[{'type':'text','text':'新的生成内容'}]))
    return nid,ok(h,'creation_preflight',{'nodeId':nid})


def test_submit_wait_registers_outputs_and_links_job_once(access):
    r=access(adapter(lambda ctx,_config:ctx.output(0,'text',b'formal output')));model(r);r.jobs.start()
    pid=r.projects.create('自动等待')['id'];h=agent(r,pid);nid,pre=prepared(h)
    out=ok(h,'creation_submit',{'nodeId':nid,'basisRef':pre['basisRef']})
    assert out['data']['waitResult']['outcome']=='completed' and out['location']['resultVersionId'],out
    assert len(records(h,'job_link'))==len(records(h,'job_wait'))==1
    assert not records(h,'job_link')[0]['waiting']
    assert r.projects.read(pid)['jobs'][0]['id']==out['data']['jobId']
    assert r.projects.read(pid)['jobs'][0]['outputs'][0]['resultVersionId']==out['location']['resultVersionId']
    replay=h['bridge'].execute(pid,h['run']['runId'],records(h,'tool_call')[-1]['id'])
    assert replay==out and len(r.projects.read(pid)['jobs'])==1


def test_submit_only_returns_job_and_stop_does_not_cancel_it(access):
    release=Event()
    def execute(ctx,_config):assert release.wait(8);ctx.output(0,'text',b'kept')
    r=access(adapter(execute));model(r);r.jobs.start();pid=r.projects.create('只提交')['id'];h=agent(r,pid);nid,pre=prepared(h)
    try:
        out=ok(h,'creation_submit',dict(nodeId=nid,basisRef=pre['basisRef'],wait=False))
        assert out['data']['waitResult'] is None and not records(h,'job_link')[0]['waiting']
        assert not records(h,'job_wait')
        h['s'].request_stop(pid,h['run']['runId']);assert not r.projects.read(pid)['jobs'][0]['cancelRequested']
    finally:release.set()


def test_lost_submit_response_recovers_original_job_without_resubmission(access,monkeypatch):
    r=access(adapter(lambda ctx,_config:ctx.output(0,'text',b'original')));model(r);r.jobs.start();pid=r.projects.create('回执丢失')['id'];h=agent(r,pid);nid,pre=prepared(h)
    original=r.commands.submit;sent=[]
    def lose(command,**kwargs):
        sent.append(command['operationId']);result=original(command,**kwargs)
        if command['command']=='creation.submit':raise OSError('lost after acceptance')
        return result
    monkeypatch.setattr(r.commands,'submit',lose)
    out=invoke(h,'creation_submit',dict(nodeId=nid,basisRef=pre['basisRef']));assert out['status']=='unknown',out
    h['s'].interrupt_active();recovery=Reconciler(h['s'],h['bridge']);first=recovery.reconcile(pid,h['run']['runId'])
    until=monotonic()+5
    while not first['recovery']['canResume'] and monotonic()<until:
        sleep(.03);first=recovery.reconcile(pid,h['run']['runId'])
    assert first['recovery']['canResume'] and len(records(h,'job_link'))==1,first
    assert recovery.reconcile(pid,h['run']['runId'])['recovery']['canResume']
    h['s'].transition(pid,h['run']['runId'],'reconciling',expected_revision=first['run']['revision'])
    current=h['bridge']._state(pid,h['run']['runId'],records(h,'tool_call')[-1]['id'])[0]
    h['s'].transition(pid,h['run']['runId'],'running',expected_revision=current['revision'])
    c=records(h,'tool_call')[-1];finished=h['bridge'].execute(pid,h['run']['runId'],c['id'])
    assert finished['status']=='succeeded' and finished['data']['waitResult']['outcome']=='completed',finished
    assert len(sent)==1 and len(r.projects.read(pid)['jobs'])==1


def test_explicit_result_selection_preserves_versions(access):
    r=access(adapter(lambda ctx,_config:ctx.output(0,'text',b'candidate')));model(r);r.jobs.start();pid=r.projects.create('候选采用')['id'];h=agent(r,pid);nid,pre=prepared(h)
    first=ok(h,'creation_submit',dict(nodeId=nid,basisRef=pre['basisRef']))['location']['resultVersionId']
    pre=ok(h,'creation_preflight',{'nodeId':nid});second=ok(h,'creation_submit',dict(nodeId=nid,basisRef=pre['basisRef']))['location']['resultVersionId']
    assert second!=first
    basis=ok(h,'node_read',{'nodeId':nid})
    chosen=ok(h,'node_select_result',dict(nodeId=nid,resultVersionId=first,basisRef=basis['basisRef']))
    assert chosen['location']['resultVersionId']==first and current(r,pid,nid)['currentResultVersionId']==first
    assert len(r.projects.read(pid)['resultVersions'])==2
