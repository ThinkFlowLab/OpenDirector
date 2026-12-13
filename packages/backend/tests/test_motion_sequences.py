"""Finite authored sequences compile to the same absolute-time tween contract."""
from copy import deepcopy
from io import BytesIO
import json
import pytest
from PIL import Image
from opendirector_contracts import ContractError
from opendirector_backend.modules.motion.program import compile_program,FRAME
from .test_motion import runtime,new_node,edit,sample
from .test_motion_stage4_admission import enabled,request
from .test_motion_stage4_frames import desktop,Context


def sequence_bundle(**overrides):
    bundle=sample();scene=bundle['scene'];scene.update(width=640,height=360,duration=180*FRAME)
    group=deepcopy(scene['layers'][0]);group.update(id='group',label='流程',parentId=None,width=600,height=300,start=0,sourceIn=0,sourceOut=180*FRAME,sourceDuration=180*FRAME,pose=dict(x=0,y=0,scale=1,rotation=0),anchors={})
    scene['layers']=[group]
    for i in range(3):
        layer=deepcopy(group);layer.update(id='item-'+str(i),parentId='group',width=500,height=80,pose=dict(x=20,y=20+100*i,scale=1,rotation=0));scene['layers'].append(layer)
    spec=dict(property='width',**{'from':20,'to':120},start=0,end=30,ease='linear',targets=['item-0','item-1','item-2'],stagger=15,repeat=2,delay=10,yoyo=True);spec.update(overrides)
    source='api.background("transparent");'+''.join('api.rect("item-'+str(i)+'",0,0,120,80,8,"#c7000b");' for i in range(3))
    source+='api.sequence("group",'+json.dumps(spec)+');'
    bundle['source']='export default function motion(api) {'+source+'}'
    return bundle


def test_sequence_expansion_has_absolute_times_yoyo_and_original_source_identity():
    bundle=sequence_bundle();original=deepcopy(bundle);program=compile_program(bundle)
    rows=[c['args'] for c in program['calls'] if c['op']=='tween']
    assert len(rows)==6 and rows[0]==['item-0','width',20,120,0,30,'linear']
    assert rows[1]==['item-0','width',120,20,40,70,'linear']
    assert rows[-1]==['item-2','width',120,20,70,100,'linear']
    assert bundle==original and all(c['op']!='sequence' for c in program['calls'])


@pytest.mark.parametrize('spec',[
    {'targets':['group']},{'targets':['item-0','item-0']},{'targets':['missing']},
    {'repeat':17},{'repeat':16,'end':50},{'stagger':999},
    {'ease':'elastic.out'},{'end':0},{'property':'unknown'},
])
def test_sequence_rejects_unbounded_invalid_or_wrong_owner_targets(spec):
    with pytest.raises(ContractError):compile_program(sequence_bundle(**spec))


def test_expanded_overlap_is_rejected_with_original_source_call_path():
    bundle=sequence_bundle();bundle['source']=bundle['source'][:-1]+'api.tween("item-0","width",20,120,20,40,"linear");}'
    with pytest.raises(ContractError) as info:compile_program(bundle)
    assert info.value.path=='/source/calls/5'


def test_follow_rejects_multiple_subpaths_and_competing_offsets():
    bundle=sequence_bundle();suffix='api.follow("item-0",[["M",0,0],["L",200,0]]);api.tween("item-0","offsetX",0,10,0,20,"linear");'
    bundle['source']=bundle['source'][:-1]+suffix+'}'
    with pytest.raises(ContractError):compile_program(bundle)


def test_real_stagger_repeat_and_path_motion_share_reverse_seek_pixels(runtime):
    r=runtime;enabled(r);pid,nid=new_node(r);bundle=sequence_bundle()
    bundle['source']=bundle['source'][:-1]+'api.follow("item-0",[["M",0,0],["L",200,0]]);api.tween("item-0","pathProgress",0,1,90,150,"linear");}'
    edit(r,pid,nid,{'key':'save','bundle':bundle});receipt=r.commands.submit(request(r,pid,nid));assert receipt['outcome']=='accepted',receipt
    with desktop(r).session(Context(r,pid)) as surface:
        frames={f:surface.frame(f) for f in [0,30,70,120,179]}
        for f in [179,70,0,120,30]:assert surface.frame(f)==frames[f]
    images={f:Image.open(BytesIO(raw)).convert('RGBA') for f,raw in frames.items()}
    assert images[30].getpixel((100,50))[3]==255 and images[30].getpixel((100,250))[3]==0
    assert images[70].getpixel((100,50))[3]==0
    assert images[120].getpixel((130,50))[3]==255 and images[120].getpixel((30,50))[3]==0
