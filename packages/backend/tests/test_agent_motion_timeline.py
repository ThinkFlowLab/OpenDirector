"""7E: current public motion track semantics, immutable sources and cross-entry facts."""
from copy import deepcopy
from .test_motion import runtime,new_node,sample,edit,working_edit,query,submit
from .test_agent_generation import agent,ok,invoke
from .test_agent_timeline import change,add_node,make_agent
from .test_agent_tools import records
from opendirector_backend.modules.timeline.rules import FRAME


def setup(r):
    pid,nid=new_node(r);rid=edit(r,pid,nid,dict(key='save',bundle=sample()))['location']['resultVersionId'];h=agent(r,pid)
    return h,nid,rid,make_agent(h)


def test_motion_track_intake_pose_timing_and_source_version_remain_public(runtime):
    r=runtime;h,nid,rid,tl=setup(r);pid=h['pid'];add_node(h,tl,nid,startSeconds=2)
    get=ok(h,'timeline_get',dict(nodeId=tl));row=get['data']['items'][0];cid=row['clipId']
    assert row['kind']=='motion' and row['startSeconds']==2 and row['sourceResultVersionId']==rid
    assert next(t for t in get['data']['tracks'] if t['kind']=='motion')['clipCount']==1
    pose=dict(x=50,y=60,scale=.5)
    change(h,tl,dict(key='transform',clipId=cid,transform=pose),clipId=cid)
    change(h,tl,dict(key='trim',clipId=cid,startSeconds=1.5,sourceInSeconds=1,sourceOutSeconds=5),clipId=cid)
    row=ok(h,'timeline_get',dict(nodeId=tl,clipId=cid))['data']['items'][0]
    assert row['startSeconds']==1.5 and row['sourceInSeconds']==1 and row['durationSeconds']==4 and row['transform']==pose
    edit(r,pid,nid,dict(key='transform',layerId='card',pose=dict(x=30,y=20,scale=1,rotation=0)))
    row=ok(h,'timeline_get',dict(nodeId=tl,clipId=cid))['data']['items'][0];assert row['sourceResultVersionId']==rid
    fresh=ok(h,'node_read',dict(nodeId=nid));change(h,tl,dict(key='source.update',clipId=cid,sourceBasisRef=fresh['basisRef']),clipId=cid)
    row=ok(h,'timeline_get',dict(nodeId=tl,clipId=cid))['data']['items'][0];assert row['sourceResultVersionId']!=rid and row['transform']==pose
    plan=ok(h,'timeline_plan',dict(nodeId=tl));assert plan['data']['canRender'] and plan['data']['items'][0]['kind']=='motion'
    assert not r.projects.read(pid)['jobs']


def test_motion_intake_publishes_no_draft_and_guards_late_work_revision(runtime,monkeypatch):
    r=runtime;h,nid,rid,tl=setup(r);pid=h['pid']
    working_edit(r,pid,nid,dict(key='move',layerId='card',start=FRAME))
    ref=ok(h,'node_read',dict(nodeId=nid));base=ok(h,'timeline_get',dict(nodeId=tl));args=dict(nodeId=tl,basisRef=base['basisRef'],operation=dict(key='add',sourceNodeId=nid,sourceBasisRef=ref['basisRef']))
    assert invoke(h,'timeline_edit',args)['error']['code']=='MOTION_PUBLISH_REQUIRED'
    working_edit(r,pid,nid,dict(key='discard'));original=h['bridge'].commands.submit
    def race(command,**kwargs):
        if command['command']=='timeline.edit':working_edit(r,pid,nid,dict(key='move',layerId='card',start=FRAME))
        return original(command,**kwargs)
    monkeypatch.setattr(h['bridge'].commands,'submit',race)
    result=invoke(h,'timeline_edit',args);assert result['error']['code']=='VERSION_CONFLICT',result
    assert not query(r,pid,'timeline.get',nodeId=tl)['document']['data']['motionTrack']['clips']
    assert len([v for v in r.projects.read(pid)['resultVersions'] if v['nodeId']==nid])==1


def test_motion_track_restrictions_and_local_history_match_public_commands(runtime):
    r=runtime;h,nid,_,tl=setup(r);pid=h['pid'];add_node(h,tl,nid)
    row=ok(h,'timeline_get',dict(nodeId=tl))['data']['items'][0];cid=row['clipId']
    source=ok(h,'node_read',dict(nodeId=nid));base=ok(h,'timeline_get',dict(nodeId=tl))
    result=invoke(h,'timeline_edit',dict(nodeId=tl,basisRef=base['basisRef'],operation=dict(key='add',sourceNodeId=nid,sourceBasisRef=source['basisRef'],index=0)))
    assert result['error']['code']=='TIMELINE_OPERATION_UNSUPPORTED'
    change(h,tl,dict(key='split',clipId=cid,positionSeconds=3),clipId=cid)
    rows=ok(h,'timeline_get',dict(nodeId=tl))['data']['items'];assert len(rows)==2 and rows[0]['endSeconds']==rows[1]['startSeconds']==3
    change(h,tl,dict(key='undo'));assert len(ok(h,'timeline_get',dict(nodeId=tl))['data']['items'])==1
    change(h,tl,dict(key='redo'));assert len(ok(h,'timeline_get',dict(nodeId=tl))['data']['items'])==2
    # A public (canvas/CLI) mutation is immediately visible to the same assistant query.
    base=query(r,pid,'timeline.get',nodeId=tl);first=rows[0]
    receipt=submit(r,pid,'timeline.edit',dict(nodeId=tl,operation=dict(key='transform',clipId=first['clipId'],transform=dict(x=18,y=24,scale=.7))),base['expectedVersions'])
    assert receipt['outcome']=='applied'
    result=ok(h,'timeline_get',dict(nodeId=tl,clipId=first['clipId']));assert result['data']['items'][0]['transform']==dict(x=18,y=24,scale=.7)

from .test_timeline_motion_render import output_runtime,scene,color


def test_assistant_timeline_export_matches_transparent_motion_pixels(output_runtime):
    from io import BytesIO
    from PIL import Image
    from .test_text_generation import imported
    r,_=output_runtime;pid,nid=new_node(r);rid=edit(r,pid,nid,dict(key='save',bundle=scene()))['location']['resultVersionId'];h=agent(r,pid);tl=make_agent(h)
    raw=BytesIO();Image.new('RGB',(320,180),'#0000ff').save(raw,format='PNG');image=imported(r,pid,'image',raw.getvalue(),'blue.png')
    add_node(h,tl,image['id']);add_node(h,tl,nid,startSeconds=.5)
    row=next(v for v in ok(h,'timeline_get',dict(nodeId=tl))['data']['items'] if v['kind']=='motion');cid=row['clipId']
    change(h,tl,dict(key='trim',clipId=cid,startSeconds=.5,sourceInSeconds=0,sourceOutSeconds=2),clipId=cid)
    change(h,tl,dict(key='transform',clipId=cid,transform=dict(x=16.5,y=8.5,scale=.5)),clipId=cid)
    r.jobs.start();p=ok(h,'timeline_plan',dict(nodeId=tl));out=ok(h,'timeline_render',dict(nodeId=tl,basisRef=p['basisRef']))
    assert out['data']['waitResult']['outcome']=='completed' and out['location']['nodeId']==tl
    state=r.projects.read(pid);assert len(state['jobs'])==1 and len(state['nodes'])==4
    job=state['jobs'][0];asset=next(a for a in state['assets'] if a['id']==out['location']['assetId']);path=r.projects.store.directory(pid)/'assets'/asset['id']
    assert color(path,.25)[2]>230
    red,green,blue=color(path,1.0);assert 105<red<150 and green<20 and 105<blue<150,(red,green,blue)
    assert color(path,2.7)[2]>230
    frozen=next(s for s in state['inputSnapshots'] if s['id']==job['inputSnapshotId']);assert next(v for v in frozen['resolvedInputs'] if v['role']=='motion')['sourceTrace']['resultVersionId']==rid


def test_assistant_motion_transparency_over_actual_decoded_mp4(output_runtime,tmp_path):
    from .test_text_generation import imported
    r,_=output_runtime;pid,nid=new_node(r);rid=edit(r,pid,nid,dict(key='save',bundle=scene()))['location']['resultVersionId'];h=agent(r,pid);tl=make_agent(h)
    path=tmp_path/'blue-green.mp4'
    encoded=r.processes.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=0x0000ff:s=320x180:r=30:d=1.5','-f','lavfi','-i','color=c=0x00ff00:s=320x180:r=30:d=1.5','-filter_complex','[0:v][1:v]concat=n=2:v=1:a=0[v]','-map','[v]','-c:v','libx264','-pix_fmt','yuv420p','-threads','1',str(path)],30)
    assert encoded.returncode==0,encoded.stderr
    video=imported(r,pid,'video',path.read_bytes(),'blue-green.mp4');add_node(h,tl,video['id']);add_node(h,tl,nid,startSeconds=.5)
    row=next(v for v in ok(h,'timeline_get',dict(nodeId=tl))['data']['items'] if v['kind']=='motion');cid=row['clipId']
    change(h,tl,dict(key='trim',clipId=cid,startSeconds=.5,sourceInSeconds=0,sourceOutSeconds=2),clipId=cid)
    change(h,tl,dict(key='transform',clipId=cid,transform=dict(x=16.5,y=8.5,scale=.5)),clipId=cid)
    r.jobs.start();plan=ok(h,'timeline_plan',dict(nodeId=tl));out=ok(h,'timeline_render',dict(nodeId=tl,basisRef=plan['basisRef']))
    assert out['data']['waitResult']['outcome']=='completed',out
    state=r.projects.read(pid);asset=next(a for a in state['assets'] if a['id']==out['location']['assetId']);movie=r.projects.store.directory(pid)/'assets'/asset['id']
    assert color(movie,.25)[2]>230
    red,green,blue=color(movie,1);assert 105<red<150 and green<20 and 105<blue<150,(red,green,blue)
    red,green,blue=color(movie,2);assert 105<red<150 and 105<green<150 and blue<20,(red,green,blue)
    assert color(movie,2.75)[1]>230
    assert len(state['jobs'])==1 and len(state['nodes'])==4
    assert next(s for s in state['inputSnapshots'] if s['id']==state['jobs'][0]['inputSnapshotId'])['configuration']['document']['data']['visualTrack']['clips'][0]['kind']=='video'
