"""Source sampling/masks retain original assets and deterministic target frames."""
from copy import deepcopy
from io import BytesIO
import json
import pytest
from PIL import Image
from opendirector_contracts import ContractError
from opendirector_backend.modules.motion.program import compile_program,FRAME
from .test_motion import runtime,new_node,edit,sample,image_bundle
from .test_motion_stage4_admission import enabled,request
from .test_motion_stage4_frames import desktop,Context

SAMPLE=dict(columns=40,rows=24,seed=42,spread=90,size=1,shape='square',settle=True)
NOISE=dict(columns=40,rows=24,seed=42,softness=.1,direction='horizontal',strength=.6)


def bundle_for(kind,base=None):
    bundle=deepcopy(base or sample());bundle['scene'].update(width=640,height=360,duration=120*FRAME)
    layer=bundle['scene']['layers'][0];layer.update(width=100,height=60,start=0,sourceIn=0,sourceOut=120*FRAME,sourceDuration=120*FRAME)
    layer['pose']=dict(x=160,y=120,scale=1,rotation=0)
    source='api.image("card","photo",0,0,100,60);' if kind=='image' else 'api.text("card",4,40,24,"Muse","#ffffff");' if kind=='text' else 'api.rect("card",0,0,100,60,0,"#c7000b");'
    op='noise' if kind=='noise' else 'sample';spec=NOISE if op=='noise' else SAMPLE
    bundle['source']='export default function motion(api) {api.background("transparent");'+source+'api.'+op+'("card",'+json.dumps(spec)+');api.tween("card","'+('noiseProgress' if op=='noise' else 'sampleProgress')+'",0,1,0,60,"linear");}'
    return bundle


@pytest.mark.parametrize('kind',['text','noise'])
def test_sampled_effects_use_checked_typed_specs_and_existing_draw_calls(kind):
    program=compile_program(bundle_for(kind));assert any(v['op'] in {'sample','noise'} for v in program['calls'])


@pytest.mark.parametrize('change',[
    dict(columns=128,rows=128),dict(seed=4294967296),dict(shape='arbitrary'),dict(size=0),dict(extra=True),
])
def test_invalid_sample_grids_and_parameters_are_rejected_without_reduction(change):
    bundle=bundle_for('text');spec={**SAMPLE,**change};bundle['source']=bundle['source'].replace(json.dumps(SAMPLE),json.dumps(spec))
    with pytest.raises(ContractError):compile_program(bundle)


def test_sample_requires_one_fixed_text_or_image_and_refuses_mutating_sampled_content():
    bundle=bundle_for('text');bundle['source']=bundle['source'][:-1]+'api.tween("card","counter",0,3,0,30,"linear");}'
    with pytest.raises(ContractError):compile_program(bundle)
    bundle=bundle_for('noise');bundle['source']=bundle['source'].replace('api.noise(', 'api.sample(').replace(json.dumps(NOISE),json.dumps(SAMPLE)).replace('noiseProgress','sampleProgress')
    with pytest.raises(ContractError):compile_program(bundle)


@pytest.mark.parametrize('kind',['image','text','noise'])
def test_real_sample_and_mask_frames_end_cleanly_seek_backward_and_rebuild(runtime,kind):
    r=runtime;enabled(r);pid,nid=new_node(r);base=image_bundle(r,pid)[0] if kind=='image' else None
    bundle=bundle_for(kind,base);edit(r,pid,nid,dict(key='save',bundle=bundle));receipt=r.commands.submit(request(r,pid,nid));assert receipt['outcome']=='accepted',receipt
    with desktop(r).session(Context(r,pid)) as surface:
        frames={f:surface.frame(f) for f in [0,15,30,60,119]}
        for f in [60,0,119,15,30]:assert surface.frame(f)==frames[f]
    with desktop(r).session(Context(r,pid)) as rebuilt:assert rebuilt.frame(30)==frames[30]
    images={f:Image.open(BytesIO(v)).convert('RGBA') for f,v in frames.items()}
    assert images[119].getbbox() and frames[0]!=frames[30]!=frames[119]
    if kind=='noise':
        assert images[0].getbbox() is None and images[119].getpixel((180,140))==(199,0,11,255)
        assert images[30].getchannel('A').getextrema()==(0,255)
    else:
        early=images[0].getbbox();late=images[119].getbbox()
        assert early[0]<late[0] or early[2]>late[2]
