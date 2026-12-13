"""Checked text/shape attributes across both public runtime assemblies."""
from copy import deepcopy
from io import BytesIO
import json

import pytest
from PIL import Image
from opendirector_contracts import ContractError
from opendirector_backend.modules.motion.program import compile_program,FRAME
from .test_motion import runtime,new_node,edit,query,sample,working_edit
from .test_motion_stage4_admission import enabled,request
from .test_motion_stage4_frames import desktop,Context


def expressive():
    bundle=sample();scene=bundle['scene'];scene.update(width=640,height=360,duration=120*FRAME)
    template=deepcopy(scene['layers'][0]);scene['layers']=[]
    for name,x,y,w,h in [('bar',20,20,220,80),('number',20,120,240,80),('copy',300,20,300,240),('flow',20,280,540,60)]:
        layer=deepcopy(template);layer.update(id=name,label=name,parentId=None,width=w,height=h,start=0,sourceIn=0,sourceOut=120*FRAME,sourceDuration=120*FRAME)
        layer['pose']=dict(x=x,y=y,scale=1,rotation=0);scene['layers'].append(layer)
    calls=[('background',['transparent']),('rect',['bar',0,0,220,80,8,'#c7000b']),
        ('tween',['bar','width',20,220,0,90,'linear']),('tween',['bar','color','#c7000b','#00bbaa',0,90,'linear']),
        ('style',['number',{'fontWeight':400,'prefix':'任务 ','suffix':' 个','decimals':0}]),
        ('text',['number',0,48,32,'0','#ffffff']),('tween',['number','counter',0,120,0,90,'linear']),
        ('style',['copy',{'fontWeight':700,'letterSpacing':2,'lineHeight':1.4,'textAlign':'center','wrapWidth':260}]),
        ('text',['copy',150,48,32,'画布连接创意\nAI 助手','#ffffff']),('tween',['copy','textProgress',0,1,0,60,'linear']),
        ('style',['flow',{'dash':[12,8]}]),('line',['flow',[0,20,520,20],4,'#ffffff']),
        ('tween',['flow','dashOffset',0,-100,0,120,'linear']),('tween',['flow','reveal',0,1,0,60,'linear'])]
    bundle['source']='export default function motion(api) {'+''.join('api.'+op+'('+','.join(json.dumps(a,ensure_ascii=False) for a in args)+');' for op,args in calls)+'}'
    return bundle


def test_styles_and_attributes_are_compiled_without_executable_source():
    bundle=expressive();program=compile_program(bundle)
    assert any(c['op']=='style' for c in program['calls'])
    assert bundle==expressive()


def test_related_drawing_errors_reuse_strict_checks_without_mutating_candidate():
    from opendirector_backend.modules.motion.drawing_diagnostics import drawing_diagnostics
    bundle=expressive();bundle['source']=bundle['source'].replace('api.rect("bar",0,0,220,80,8', 'api.rect("bar",0,1000,220,80,8')
    bundle['source']=bundle['source'].replace('api.text("number",0,48,32','api.text("number",0,1000,32')
    original=deepcopy(bundle);errors=drawing_diagnostics(bundle)
    assert len(errors)==2 and errors[0]['path']=='/source/calls/1' and all(v['code']=='MOTION_SOURCE_ARGUMENT' for v in errors)
    assert bundle==original


@pytest.mark.parametrize('suffix',[
    'api.style("bar",{"fontWeight":500});',
    'api.style("bar",{"dash":[0,0]});',
    'api.style("bar",{"wrapWidth":221});',
    'api.style("bar",{"unknown":true});',
    'api.tween("bar","width",20,221,0,90,"linear");',
    'api.tween("bar","color","red","#ffffff",0,90,"linear");',
    'api.tween("bar","counter",0,120,0,90,"linear");',
])
def test_invalid_style_or_geometry_is_rejected(suffix):
    bundle=expressive();bundle['source']=bundle['source'].replace('api.tween("bar","width",20,220,0,90,"linear");','')
    bundle['source']=bundle['source'][:-1]+suffix+'}'
    with pytest.raises(ContractError):compile_program(bundle)


def test_expression_working_edits_keep_styles_and_animation_source(runtime):
    r=runtime;pid,nid=new_node(r);bundle=expressive();edit(r,pid,nid,{'key':'save','bundle':bundle})
    working_edit(r,pid,nid,{'key':'transform','layerId':'bar','pose':dict(x=40,y=40,scale=.8,rotation=10)})
    assert query(r,pid,'motion.get',nodeId=nid,scope='working')['bundle']['source']==bundle['source']
    working_edit(r,pid,nid,{'key':'undo'})
    assert query(r,pid,'motion.get',nodeId=nid,scope='working')['bundle']==bundle


def test_real_text_color_width_reveal_and_dash_seek_is_repeatable(runtime):
    r=runtime;enabled(r);pid,nid=new_node(r);edit(r,pid,nid,{'key':'save','bundle':expressive()})
    receipt=r.commands.submit(request(r,pid,nid));assert receipt['outcome']=='accepted',receipt
    with desktop(r).session(Context(r,pid)) as surface:
        frames={f:surface.frame(f) for f in [0,30,60,90,119]}
        for f in [90,30,119,0,60]:assert surface.frame(f)==frames[f]
    images={f:Image.open(BytesIO(raw)).convert('RGBA') for f,raw in frames.items()}
    assert images[0].getpixel((100,50))[3]==0
    assert images[90].getpixel((100,50))==(0,187,170,255)
    assert images[30].getpixel((100,50))==(133,62,64,255)
    assert images[0].crop((300,20,600,260)).getbbox() is None
    assert images[60].crop((300,20,600,260)).getbbox() is not None
    assert frames[30]!=frames[60]!=frames[90]
