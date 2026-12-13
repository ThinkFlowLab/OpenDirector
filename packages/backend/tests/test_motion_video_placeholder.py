"""Durable early video nodes, guarded completion and original-size even padding."""
from contextlib import contextmanager
from io import BytesIO
from threading import Event

import pytest
from PIL import Image
from opendirector_backend.infrastructure.motion_frames import frozen_input
from .test_motion import runtime,new_node,edit,query,submit
from .test_motion_stage4_admission import request
from .test_motion_stage4_outputs import output_runtime,wait,control
from .test_canvas_history import recover
from tests.support.motion_acceptance import scene


@pytest.mark.parametrize('change',['layout','delete','restore','lock'])
def test_completion_updates_same_node_and_respects_user_changes(output_runtime,change):
    r,provider=output_runtime;pid,nid=new_node(r)
    edit(r,pid,nid,dict(key='save',bundle=scene(320,180,seconds=1,transparent=True)))
    cmd=request(r,pid,nid);out=r.commands.submit(cmd);assert out['outcome']=='accepted',out
    jid=out['jobIds'][0];state=r.projects.read(pid);job=state['jobs'][0];dest=job['outputNodeId']
    pending=next(n for n in state['nodes'] if n['id']==dest)
    assert pending['currentResultVersionId'] is None and len(state['nodes'])==2
    r.projects.close_all();assert r.commands.submit(cmd)==out
    ready,go=Event(),Event();original=provider.session
    @contextmanager
    def held(ctx):
        ready.set()
        while not go.wait(.02):ctx.check_stop()
        with original(ctx) as session:yield session
    provider.session=held;r.jobs.start()
    if query(r,pid,'job.get',jobId=jid)['task']['job'].get('dispatch',{}).get('state')=='held':control(r,pid,jid,'resume')
    assert ready.wait(20),query(r,pid,'job.get',jobId=jid)['task']['job']
    if change=='layout':
        for key,payload in [('node.move',dict(x=123,y=456)),('node.rename',dict(title='我的导出视频'))]:
            node=next(n for n in r.projects.read(pid)['nodes'] if n['id']==dest)
            receipt=submit(r,pid,key,dict(nodeId=dest,**payload),[dict(objectType='node',id=dest,revision=node['revision'])])
            assert receipt['outcome']=='applied',receipt
    elif change=='lock':
        receipt=submit(r,pid,'node.set_lock',dict(nodeId=dest,locked=True),[dict(objectType='node',id=dest,revision=pending['revision'])])
        assert receipt['outcome']=='applied',receipt
    else:
        preview=query(r,pid,'nodes.delete_preview',nodeIds=[dest])['impact']
        receipt=submit(r,pid,'nodes.delete',dict(nodeIds=[dest],impactFingerprint=preview['impactFingerprint']),preview['expectedVersions'])
        assert receipt['outcome']=='applied',receipt
        if change=='restore':
            receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
            receipt,_=recover(r,pid,'redo');assert receipt['outcome']=='applied',receipt
            receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
    go.set();job=wait(r,pid,jid,{'succeeded','failed','interrupted'});assert job['status']=='succeeded',job
    state=r.projects.read(pid);result=next(v for v in state['resultVersions'] if v['id']==job['outputs'][0]['resultVersionId'])
    assert result['nodeId']==dest and len(job['outputs'])==1
    adoption=next(a for a in state['adoptionRecords'] if a['jobId']==jid)
    if change=='layout':
        node=next(n for n in state['nodes'] if n['id']==dest)
        assert node['currentResultVersionId']==result['id'] and node['title']=='我的导出视频'
        assert (node['presentation']['x'],node['presentation']['y'])==(123,456)
        assert (node['presentation']['width'],node['presentation']['height'])==(128,72)
        assert adoption['outcome']=='adopted'
    else:
        assert adoption['outcome']=='retained'
        assert ('TARGET_DELETED' if change=='delete' else 'TARGET_LOCKED' if change=='lock' else 'SELECTION_CHANGED') in adoption['reasons']
        if change=='delete':assert all(n['id']!=dest for n in state['nodes'])
        else:assert next(n for n in state['nodes'] if n['id']==dest)['currentResultVersionId'] is None
    assert r.commands.submit(cmd)==out and len(r.projects.read(pid)['nodes'])==len(state['nodes'])


def test_odd_original_size_pads_encoding_without_resizing_shared_frames(output_runtime):
    r,provider=output_runtime;pid,nid=new_node(r)
    edit(r,pid,nid,dict(key='save',bundle=scene(321,181,seconds=1,transparent=True)))
    for delivery in ('video_node','download'):
        seen=[];original=provider.session
        @contextmanager
        def observed(ctx):
            with frozen_input(ctx,r.assets,provider.font) as (value,_):seen.append((value['width'],value['height']))
            with original(ctx) as session:
                class Surface:
                    def frame(self,n):
                        raw=session.frame(n);assert Image.open(BytesIO(raw)).size==(321,181);return raw
                yield Surface()
        provider.session=observed;r.jobs.start()
        out=r.commands.submit(request(r,pid,nid,delivery));assert out['outcome']=='accepted',out
        jid=out['jobIds'][0];snapshot=next(s for s in r.projects.read(pid)['inputSnapshots'] if s['operationId']==out['operationId'])
        assert snapshot['configuration']['background']=='#000000'
        assert snapshot['configuration']['output']==dict(delivery=delivery,width=322,height=182,frameRate=30,frame=None,padToEven=True)
        job=wait(r,pid,jid,{'succeeded','failed','interrupted'});assert job['status']=='succeeded',job
        assert seen==[(321,181)]
        if delivery=='video_node':
            state=r.projects.read(pid);asset=next(a for a in state['assets'] if a['id']==job['outputs'][0]['asset']['assetId'])
            assert (asset['metadata']['width'],asset['metadata']['height'])==(322,182)
            assert len(state['nodes'])==2
        else:
            assert job['delivery']['file'] and not job['outputs']
            assert len(r.projects.read(pid)['nodes'])==2
        provider.session=original
