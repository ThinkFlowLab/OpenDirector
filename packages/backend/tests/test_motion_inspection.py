"""Inspection is durable local evidence, never a generated media version."""
from copy import deepcopy
from uuid import uuid4
from .test_motion import runtime,new_node,edit,query,submit,sample,working_edit
from .test_motion_generation_recovery import Frames,done


def setup(r):
    pid,nid=new_node(r);edit(r,pid,nid,dict(key='save',bundle=sample()))
    port=Frames(r);port.available=lambda:True;service=r.queries.motion_inspections;service.frames=port
    r.jobs.executors._profiles['local.motion.inspect']=service.profile()
    r.jobs.start()
    return pid,nid,service,port


def request(r,pid,nid,**args):
    payload=dict(nodeId=nid,**args);plan=query(r,pid,'motion.inspect_plan',**payload)
    assert plan['canInspect'],plan
    command=dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),command='motion.inspect',
                 payload={**payload,'inputFingerprint':plan['inputFingerprint']},expectedVersions=plan['expectedVersions'])
    return command


def test_inspection_preserves_content_caches_and_replays_receipt(runtime):
    r=runtime;pid,nid,service,port=setup(r);before=r.projects.read(pid)
    command=request(r,pid,nid,frames=[0,15,119]);out=r.commands.submit(command)
    assert out['outcome']=='accepted',out
    job=done(r,pid,out['jobIds'][0]);assert job['status']=='succeeded',job
    assert r.commands.submit(command)['jobIds']==out['jobIds']
    after=r.projects.read(pid)
    for key in ['nodes','editorDocuments','generationSpecs','assets','resultVersions']:assert after[key]==before[key],key
    result=query(r,pid,'motion.inspection',jobId=job['id'],includeContact=True)
    assert result['evidence']['frames']==[0,15,119] and result['contact'].startswith('data:image/png;base64,')
    assert [v['frame'] for v in result['evidence']['review']['sampledFrames']]==[0,15,119]
    cached=query(r,pid,'motion.inspect_plan',nodeId=nid,frames=[0,15,119]);assert cached['cachedJobId']==job['id']
    assert len(after['jobs'])==1 and not job['outputs']


def test_inspection_rejects_stale_basis_and_out_of_range_then_expires_without_deleting_content(runtime):
    r=runtime;pid,nid,service,port=setup(r)
    bad=query(r,pid,'motion.inspect_plan',nodeId=nid,frames=[240]);assert not bad['canInspect']
    assert not query(r,pid,'motion.inspect_plan',nodeId=str(uuid4()))['canInspect']
    assert not query(r,pid,'motion.inspect_plan',nodeId=nid,sourceJobId=str(uuid4()))['canInspect']
    command=request(r,pid,nid,scope='working',frames=[0,119])
    working_edit(r,pid,nid,dict(key='move',layerId='card',start=0))
    # Force a semantic edit if the initial start already was zero.
    pose=deepcopy(sample()['scene']['layers'][0]['pose']);pose['x']+=1
    working_edit(r,pid,nid,dict(key='transform',layerId='card',pose=pose))
    assert r.commands.submit(command)['outcome']=='rejected'
    command=request(r,pid,nid,scope='formal',frames=[0]);out=r.commands.submit(command)
    job=done(r,pid,out['jobIds'][0]);assert job['status']=='succeeded',job
    evidence=query(r,pid,'motion.inspection',jobId=job['id'])['evidence'];artifact=evidence['contact']
    (service.files.directory(pid,job['id'])/(artifact['token']+'.content')).unlink()
    value=query(r,pid,'motion.inspection',jobId=job['id']);assert value['status']=='expired' and value['evidence'] is None
    assert len(r.projects.read(pid)['resultVersions'])==1


def test_assistant_inspection_uses_existing_wait_and_read_basis(runtime):
    from .test_agent_generation import agent,ok
    r=runtime;pid,nid,service,port=setup(r);h=agent(r,pid)
    planned=ok(h,'motion_inspect_plan',dict(nodeId=nid,frames=[0,239]))
    assert planned['basisRef'] and planned['data']['cachedJobId'] is None
    submitted=ok(h,'motion_inspect',dict(nodeId=nid,basisRef=planned['basisRef']))
    assert submitted['data']['waitResult']['outcome']=='completed',submitted
    jid=submitted['data']['jobId'];value=ok(h,'motion_inspection_get',dict(jobId=jid))
    assert value['basisRef'] and value['data']['evidence']['frames']==[0,239]
    assert 'base64,' not in str(value)
    cached=ok(h,'motion_inspect_plan',dict(nodeId=nid,frames=[0,239]))
    assert cached['basisRef'] is None and cached['data']['cachedJobId']==jid
    from types import SimpleNamespace
    from threading import Event
    import json
    from .test_text_generation import configure
    from opendirector_backend.modules.assistant.context import ContextAssembler
    from opendirector_backend.modules.assistant.media import materialize
    config=r.models.config(configure(r,'minimax','MiniMax-M4')['id'])
    basis=ContextAssembler(r.assistant,config=config).build(h['run'])
    assert len(basis['mediaInputs'])==1
    owner=SimpleNamespace(stop=Event(),current=lambda:h['run'],ledger=r.assistant,bridge=h['bridge'],pid=pid)
    sent=materialize(owner,basis,config,[])
    assert any(isinstance(m['content'],list) and any(b['type']=='image_url' for b in m['content']) for m in sent)
    assert all(isinstance(m['content'],str) for m in sent if m['role']=='tool')
    assert 'base64,' not in json.dumps(basis)
    text_config=deepcopy(config);text_config['discoveredInputKinds']=['text']
    text_basis=ContextAssembler(r.assistant,config=text_config).build(h['run'])
    assert not text_basis.get('mediaInputs')
