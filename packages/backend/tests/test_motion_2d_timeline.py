"""Extended 2D instructions pass through the existing transparent timeline composition."""
from io import BytesIO
from PIL import Image
from tests.support.motion_samples import sample
from .test_motion import runtime,new_node,edit as motion_edit
from .test_timeline_motion_render import output_runtime,color
from .test_timeline_commands import make,get,edit,assert_ok
from .test_timeline_render import render,finished
from .test_text_generation import imported
from .test_node_content import current,version


def test_extended_paths_gradient_shadow_clip_blur_and_segments_compose_in_timeline(output_runtime):
    r,_=output_runtime;pid,source=new_node(r);bundle=sample('chart')
    bundle['source']=bundle['source'][:-1]+'api.blur("badge",8);api.clip("group",[["M",0,0],["L",1280,0],["L",1280,720],["L",0,720],["Z"]]);}'
    motion_edit(r,pid,source,{'key':'save','bundle':bundle});nid=make(r,pid)
    body=BytesIO();Image.new('RGB',(1280,720),'#0000ff').save(body,format='PNG')
    picture=current(r,pid,imported(r,pid,'image',body.getvalue(),'blue.png')['id'])
    assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':picture['id']},[version(picture)]))
    motion=current(r,pid,source)
    assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':source},[version(motion)]))
    clip=get(r,pid,nid)['document']['data']['motionTrack']['clips'][0]
    assert_ok(edit(r,pid,nid,{'key':'trim','clipId':clip['id'],'sourceIn':0,'sourceOut':35280000,'start':0}))
    _,receipt=render(r,pid,nid);final,asset,path=finished(r,pid,receipt)
    assert final['task']['job']['status']=='succeeded'
    assert (asset['metadata']['width'],asset['metadata']['height'])==(1280,720)
    red,green,blue=color(path,.5,x=1,y=1)
    assert red<20 and green<20 and blue>230
    red,green,blue=color(path,.5,x=32,y=18)
    assert red>40 and blue<245,(red,green,blue)
