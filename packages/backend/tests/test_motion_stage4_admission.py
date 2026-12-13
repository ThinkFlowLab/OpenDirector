"""Stage 4A: real shared admission and frozen identities, without running a renderer."""
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

import pytest
from opendirector_backend.modules.jobs.executors import Executor
from opendirector_backend.modules.jobs.inputs import snapshot_fingerprint
from opendirector_backend.modules.motion.program import VERSION,FRAME
from .test_motion import runtime,new_node,edit,working_edit,query,sample,image_bundle,delete_asset


def enabled(r):
    def never(_):raise AssertionError('Admission tests do not start a worker')
    r.jobs.executors._profiles['local.motion']=Executor('local.motion',VERSION,('motion_render',),
        dict(cancel=True,reconcile=False,resumeModes=['restart_local','register_outputs'],motionDeliveries=['image_node','video_node','download']),never,resume=never)


def request(r,pid,nid,delivery='video_node',**options):
    b=query(r,pid,'motion.get',nodeId=nid)
    image=delivery=='image_node'
    return dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),command='motion.extract_frame' if image else 'motion.render',
        expectedVersions=b['expectedVersions'],payload=dict(nodeId=nid,resultVersionId=b['resultVersionId'],
            **(dict(frame=90) if image else dict(delivery=delivery,background='#000000')),**options))


def test_unavailable_plan_explains_capability_without_queuing(runtime):
    r=runtime;pid,nid=new_node(r);edit(r,pid,nid,dict(key='save',bundle=sample()))
    before=r.projects.read(pid)
    p=query(r,pid,'motion.plan',nodeId=nid)
    assert not p['canRender'] and p['reason']=='MOTION_RENDERER_UNAVAILABLE'
    assert p['plan']['frameCount']==240 and p['plan']['output']['delivery']=='video_node'
    out=r.commands.submit(request(r,pid,nid));assert out['error']['code']=='MOTION_RENDERER_UNAVAILABLE',out
    assert not r.projects.read(pid)['jobs'] and r.projects.read(pid)['nodes']==before['nodes']


@pytest.mark.parametrize('delivery',['image_node','video_node','download'])
def test_freezing_each_delivery_and_replay_survives_later_work_edits(runtime,delivery):
    r=runtime;enabled(r);pid,nid=new_node(r);bundle,dependency=image_bundle(r,pid)
    rid=edit(r,pid,nid,dict(key='save',bundle=bundle))['location']['resultVersionId']
    p=query(r,pid,'motion.plan',nodeId=nid,delivery=delivery,**(dict(frame=90) if delivery=='image_node' else {}))
    assert p['canRender'] and p['plan']['output']['delivery']==delivery
    before_nodes=deepcopy(r.projects.read(pid)['nodes']);before_ids={n['id'] for n in before_nodes}
    cmd=request(r,pid,nid,delivery);out=r.commands.submit(cmd);assert out['outcome']=='accepted',out
    assert r.commands.submit(cmd)==out
    state=r.projects.read(pid);job=state['jobs'][0];frozen=deepcopy(state['inputSnapshots'][0])
    assert next(n for n in state['nodes'] if n['id']==nid)==next(n for n in before_nodes if n['id']==nid)
    assert frozen['configuration']['sourceResultVersionId']==rid
    assert frozen['inputFingerprint']==p['plan']['inputFingerprint']
    assert frozen['configuration']['output']['frame']==(90 if delivery=='image_node' else None)
    assert [v['role'] for v in frozen['resolvedInputs']]==['motion.source','motion.resource']
    assert frozen['resolvedInputs'][1]['asset']['assetId']==dependency['id']
    assert ('delivery' in job)==(delivery=='download') and not job['outputs']
    created=[n for n in state['nodes'] if n['id'] not in before_ids]
    assert len(created)==(1 if delivery=='video_node' else 0)
    if created:
        node=created[0];assert job['outputNodeId']==node['id'] and node['kind']=='video'
        assert node['currentResultVersionId'] is None and node['binding']['role']=='empty'
        assert (node['presentation']['width'],node['presentation']['height'])==(512,288)
    working_edit(r,pid,nid,dict(key='move',layerId='card',start=90*FRAME))
    r.projects.close_all();assert r.projects.read(pid)['inputSnapshots']==[frozen]
    assert r.commands.submit(cmd)==out and len(r.projects.read(pid)['jobs'])==1
    assert len([v for v in r.projects.read(pid)['resultVersions'] if v['nodeId']==nid])==1
    assert len(r.projects.read(pid)['nodes'])==len(state['nodes'])


@pytest.mark.parametrize('delivery,options,code',[
    ('image_node',dict(frame=240),'MOTION_FRAME_RANGE'),
    ('video_node',dict(width=1280),'MOTION_OUTPUT_INVALID'),
    ('video_node',dict(width=1279,height=720),'MOTION_OUTPUT_INVALID'),
    ('video_node',dict(width=1280,height=1280),'MOTION_OUTPUT_ASPECT'),
    ('download',dict(width=4096,height=4096),'MOTION_OUTPUT_TOO_LARGE'),
])
def test_invalid_output_never_creates_a_job(runtime,delivery,options,code):
    r=runtime;enabled(r);pid,nid=new_node(r);edit(r,pid,nid,dict(key='save',bundle=sample()))
    cmd=request(r,pid,nid,delivery)
    cmd['payload'].update(options)
    out=r.commands.submit(cmd);assert out['error']['code']==code,out
    assert r.projects.read(pid)['jobs']==[]


def test_dirty_work_requires_publication_but_explicit_formal_history_remains_addressable(runtime):
    r=runtime;enabled(r);pid,nid=new_node(r);rid=edit(r,pid,nid,dict(key='save',bundle=sample()))['location']['resultVersionId']
    stale=request(r,pid,nid)
    working_edit(r,pid,nid,dict(key='move',layerId='card',start=90*FRAME))
    p=query(r,pid,'motion.plan',nodeId=nid);assert p['reason']=='MOTION_PUBLISH_REQUIRED' and not p['canRender']
    out=r.commands.submit(stale);assert out['outcome']=='rejected'
    p=query(r,pid,'motion.plan',nodeId=nid,resultVersionId=rid);assert p['canRender']
    # Explicit history uses the captured result; it never silently exports the newer working draft.
    out=r.commands.submit(request(r,pid,nid));assert out['outcome']=='accepted',out
    assert r.projects.read(pid)['inputSnapshots'][0]['configuration']['sourceResultVersionId']==rid


def test_deleted_dependency_is_rejected_during_admission(runtime,monkeypatch):
    r=runtime;enabled(r);pid,nid=new_node(r);bundle,dependency=image_bundle(r,pid);edit(r,pid,nid,dict(key='save',bundle=bundle))
    definition=r.commands.definitions['motion.render']
    def prepare(command,digest):
        delete_asset(r,pid,dependency['id']);return definition.prepare(command,digest)
    monkeypatch.setitem(r.commands.definitions,'motion.render',replace(definition,prepare=prepare))
    out=r.commands.submit(request(r,pid,nid));assert out['outcome']=='rejected',out
    assert r.projects.read(pid)['jobs']==[]


def test_queued_video_cancel_keeps_empty_node_without_publishing_content(runtime):
    r=runtime;enabled(r);pid,nid=new_node(r);edit(r,pid,nid,dict(key='save',bundle=sample()))
    before=r.projects.read(pid);cmd=request(r,pid,nid);out=r.commands.submit(cmd);assert out['outcome']=='accepted',out
    job=r.projects.read(pid)['jobs'][0]
    cancelled=r.jobs.cancel(pid,job['id'],job['revision']);assert cancelled['status']=='cancelled'
    state=r.projects.read(pid);node=next(n for n in state['nodes'] if n['id']==job['outputNodeId'])
    assert node['currentResultVersionId'] is None and node['binding']['role']=='empty'
    assert state['assets']==before['assets'] and state['resultVersions']==before['resultVersions']
    r.projects.close_all();assert r.commands.submit(cmd)==out
    assert len(r.projects.read(pid)['nodes'])==2


def test_output_settings_change_the_fingerprint_but_do_not_rewrite_legacy_projection():
    import rfc8785
    from hashlib import sha256
    value=dict(configuration=dict(type='motion_render',sourceResultVersionId=str(uuid4()),rendererVersion=VERSION,background='#000000'),resolvedInputs=[])
    legacy='sha256:'+sha256(rfc8785.dumps(dict(fingerprintVersion='input-v1',configuration=value['configuration'],inputs=[]))).hexdigest()
    assert snapshot_fingerprint(value)==legacy
    value['configuration']['output']=dict(delivery='video_node',width=1280,height=720,frameRate=30,frame=None)
    first=snapshot_fingerprint(value);assert first!=legacy
    for key,change in [('delivery','download'),('width',1920),('frame',1)]:
        other=deepcopy(value);other['configuration']['output'][key]=change
        assert snapshot_fingerprint(other)!=first
    other=deepcopy(value);other['configuration']['fontFingerprint']='sha256:'+'a'*64
    assert snapshot_fingerprint(other)!=first
