"""Automatic placement measures verified source dimensions, without reflow."""
from copy import deepcopy
from .test_motion import runtime,submit
from .test_network_import import Transfer,request,wait
from .test_node_content import png
from opendirector_backend.modules.assistant.placement import position


def test_verified_large_import_avoids_existing_row_and_keeps_original_bytes(runtime):
    r=runtime;pid=r.projects.create('按真实尺寸导入')['id']
    source=submit(r,pid,'node.create',dict(kind='text',position=dict(x=0,y=0)))['location']['nodeId']
    lower=submit(r,pid,'node.create',dict(kind='text',position=dict(x=396,y=500)))['location']['nodeId']
    state=r.projects.read(pid);original=deepcopy(state['nodes']);profile=r.nodes.get('image')
    initial=position(state,profile,source);actual=position(state,profile,source,metadata=dict(width=2560,height=1440))
    assert initial['y']<actual['y']
    assert actual['y']>=800+64 and r.projects.read(pid)['nodes']==original
    r.downloads.http=Transfer(png(2560,1440));r.jobs.start();reply=r.commands.submit(request(r,pid))
    out=wait(r,pid,reply['jobIds'][0]);assert out['task']['job']['status']=='succeeded',out
    after=r.projects.read(pid);n=next(n for n in after['nodes'] if n['id'] not in {source,lower})
    assert n['presentation']['width']==1024 and n['presentation']['height']==576
    for old in original:assert next(v for v in after['nodes'] if v['id']==old['id'])==old
    asset=after['assets'][0];body=r.assets.open_content(pid,asset['id'])
    try:assert body.handle.read()==png(2560,1440)
    finally:body.close()


def test_automatic_placement_uses_video_display_dimensions_and_retains_explicit_profile_size(runtime):
    r=runtime;pid=r.projects.create('显示尺寸')['id'];state=r.projects.read(pid)
    state['nodes']=[dict(id='anchor',presentation=dict(x=0,y=0,width=300,height=300,groupId=None)),
                    dict(id='below',presentation=dict(x=396,y=500,width=300,height=100,groupId=None))]
    profile=r.nodes.get('video')
    pos=position(state,profile,'anchor',metadata=dict(width=720,height=1280,displaySize=dict(width=2560,height=1440)))
    assert pos['y']>=664
    assert position(state,r.nodes.get('text'),'anchor',metadata=dict(width=9000,height=9000))['y']==0
