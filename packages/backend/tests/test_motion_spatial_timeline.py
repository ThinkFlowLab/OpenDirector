from io import BytesIO
from PIL import Image
from tests.support.spatial_samples import sample
from .test_motion import runtime,new_node,edit as motion_edit,query
from .test_timeline_motion_render import output_runtime,color
from .test_timeline_commands import make,get,edit,assert_ok
from .test_timeline_render import render
from .test_text_generation import imported
from .test_node_content import current,version


def test_spatial_overlay_uses_the_single_existing_motion_track(output_runtime):
    r,_=output_runtime;pid,source=new_node(r)
    motion_edit(r,pid,source,{'key':'save','bundle':sample('shader',frames=30)})
    nid=make(r,pid);body=BytesIO();Image.new('RGB',(1280,720),'#0000ff').save(body,format='PNG')
    picture=current(r,pid,imported(r,pid,'image',body.getvalue(),'blue.png')['id'])
    assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':picture['id']},[version(picture)]))
    motion=current(r,pid,source)
    assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':source},[version(motion)]))
    assert len(get(r,pid,nid)['document']['data']['motionTrack']['clips'])==1
    _,receipt=render(r,pid,nid)
    # Spatial software rendering is slower than the generic test helper's
    # short polling window. Keep the production task timeout unchanged.
    import time
    deadline=time.monotonic()+90
    while True:
        job=query(r,pid,'job.get',jobId=receipt['jobIds'][0])
        if job['task']['job']['status'] in {'succeeded','failed','interrupted'}:break
        assert time.monotonic()<deadline,job['task']['job']
        time.sleep(.1)
    assert job['task']['job']['status']=='succeeded'
    asset=next(a for a in r.projects.read(pid)['assets'] if a['id']==job['task']['job']['outputs'][0]['asset']['assetId'])
    path=r.projects.store.directory(pid)/asset['storageKey']
    # Bottom-left stays outside both the title and the animated point cloud.
    red,green,blue=color(path,.5,x=0,y=35)
    assert red<20 and green<20 and blue>230
    # The point cloud must actually contribute, rather than only pass metadata.
    import subprocess
    raw=subprocess.check_output(['ffmpeg','-v','error','-ss','0.5','-i',str(path),'-frames:v','1','-f','image2pipe','-vcodec','png','-'])
    image=Image.open(BytesIO(raw)).convert('RGB')
    assert sum(1 for rr,gg,bb in image.getdata() if gg>40 and rr<180)>500
