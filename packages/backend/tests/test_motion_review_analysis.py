"""Advisory geometry/timing agrees with production evaluation without editing source."""
from copy import deepcopy
from pathlib import Path
import json,shutil,subprocess
import pytest
from opendirector_contracts import ContractCatalog,ContractError
from opendirector_backend.modules.motion.program import compile_program,FRAME,SCHEMA,EASES
from opendirector_backend.modules.motion.validation import probe_frames
from opendirector_backend.modules.motion.review_analysis import projector,review_frames
from opendirector_backend.modules.motion.review import review_program,validate_visual_scope,ReviewFrames
from .test_motion_expressive import expressive
from .test_motion_review import png


def source(calls):return 'export default function motion(api) {'+''.join('api.'+op+'('+','.join(json.dumps(v) for v in args)+');' for op,args in calls)+'}'


def one_layer(calls):
    b=expressive();b['scene']['layers']=b['scene']['layers'][:1];b['scene']['layers'][0]['width']=220;b['scene']['layers'][0]['height']=100
    b['source']=source([('background',['transparent']),*calls]);return b


def test_visual_samples_are_preserved_when_many_animation_boundaries_are_thinned():
    b=one_layer([('rect',['bar',0,0,220,80,8,'#123456']),*[('tween',['bar','opacity',.5,1,i,i+1,'linear']) for i in range(0,120,2)]])
    p=compile_program(b);frames=probe_frames(p);capture=ReviewFrames(120);report=review_program(p)
    assert len(frames)<=24 and set(review_frames(120))<=set(frames)
    for f in frames:capture.add(f,png((f,0,0,255)))
    assert capture.finish(report) and [v['frame'] for v in report['sampledFrames']]==review_frames(120)
    assert len(report['sampledFrames'])==7 and any(30<f<100 for f in review_frames(120))


def test_dynamic_parent_zoom_affects_readability_but_hidden_text_is_not_reported():
    b=one_layer([('text',['bar',10,50,32,'readable','#ffffff'])]);child=deepcopy(b['scene']['layers'][0]);child['id']='group';child['label']='group';child['width']=640;child['height']=360
    b['scene']['layers'][0]['parentId']='group';b['scene']['layers'].append(child)
    b['source']=source([('background',['transparent']),('text',['bar',10,50,32,'readable','#ffffff']),('tween',['group','zoom',.1,.1,0,120,'linear'])])
    before=deepcopy(b);r=review_program(compile_program(b));assert b==before
    assert any(v['code']=='TEXT_SMALL' and v['layerId']=='bar' for v in r['issues'])
    b['source']=b['source'][:-1]+'api.tween("group","opacity",0,0,0,120,"linear");}'
    assert not any(v['code']=='TEXT_SMALL' for v in review_program(compile_program(b))['issues'])


def test_effective_window_crop_preserves_existing_source_animation_and_scope():
    b=one_layer([('rect',['bar',0,0,220,80,8,'#123456']),('tween',['bar','opacity',0,1,30,40,'linear']),('tween',['bar','opacity',1,0,80,90,'linear'])])
    p=compile_program(b);r=review_program(p);assert any(v['code']=='TIME_PADDING' for v in r['issues'])
    cropped=deepcopy(b);cropped['scene']['layers'][0].update(start=30*FRAME,sourceIn=30*FRAME,sourceOut=90*FRAME)
    validate_visual_scope(b,cropped,r);q=compile_program(cropped);a=projector(p);c=projector(q)
    for f in [30,35,40,60,80,89]:assert a(f)['bar']==c(f)['bar']
    assert not any(v['code']=='TIME_PADDING' for v in review_program(q)['issues'])
    bad=deepcopy(cropped);bad['scene']['layers'][0]['start']+=FRAME
    with pytest.raises(ContractError,match='MOTION_VISUAL_SCOPE'):validate_visual_scope(b,bad,r)
    bad=deepcopy(cropped);bad['scene']['layers'][0]['sourceDuration']=90*FRAME
    with pytest.raises(ContractError,match='MOTION_VISUAL_SCOPE'):validate_visual_scope(b,bad,r)
    # Always-visible full-length backgrounds receive no padding suggestion.
    b['source']=source([('background',['transparent']),('rect',['bar',0,0,220,80,8,'#123456'])])
    assert not any(v['code']=='TIME_PADDING' for v in review_program(compile_program(b))['issues'])


def test_single_draw_layers_are_advisory_and_never_merged_or_rejected():
    b=one_layer([]);template=b['scene']['layers'][0];b['scene']['layers']=[];calls=[('background',['transparent'])]
    for i in range(64):
        v=deepcopy(template);v.update(id=f'part-{i}',width=20,height=20,anchors={},pose=dict(x=i%16*30,y=i//16*30,scale=1,rotation=0));b['scene']['layers'].append(v)
        calls.append(('rect',[v['id'],0,0,20,20,0,'#123456']))
    b['source']=source(calls);before=deepcopy(b);r=review_program(compile_program(b));assert b==before
    assert any(v['code']=='LAYER_GRANULARITY' and v['level']=='suggestion' for v in r['issues'])
    assert r['metrics']['singleDrawLeafLayers']==64 and r['metrics']['leafLayerCount']==64
    ContractCatalog.shared_builtin().validate(SCHEMA+'Review',r)


@pytest.mark.skipif(shutil.which('node') is None,reason='offline evaluator parity requires development Node')
def test_projection_and_sampling_match_production_gsap_for_every_registered_ease():
    cases=[]
    for curve in sorted(EASES):
        b=one_layer([('text',['bar',10,50,32,'test','#ffffff']),('tween',['bar','zoom',.2,1.5,10,90,curve]),('tween',['bar','opacity',0,1,10,90,curve])])
        group=deepcopy(b['scene']['layers'][0]);group.update(id='group',parentId=None,start=10*FRAME,sourceIn=20*FRAME,sourceOut=120*FRAME,width=640,height=360,pose=dict(x=50,y=20,scale=.8,rotation=27))
        b['scene']['layers'][0]['parentId']='group';b['scene']['layers'].append(group)
        b['source']=b['source'][:-1]+'api.tween("group","scaleX",1,0.7,0,120,"sine.inOut");}'
        cases.append(dict(program=compile_program(b),frames=[0,9,10,11,30,51,89,100,109,119]))
    root=Path(__file__).resolve().parents[3]
    proc=subprocess.run(['node','tests/support/compare_motion_review_projection.mjs'],cwd=root,input=json.dumps(cases),text=True,capture_output=True,timeout=60)
    assert proc.returncode==0,proc.stderr[-2000:]
    for case,expected in zip(cases,json.loads(proc.stdout)):
        assert probe_frames(case['program'])==expected['probes']
        actual=projector(case['program'])
        for f,rows in zip(case['frames'],expected['frames']):
            for row in rows:
                got=actual(f)[row['id']];assert got['active']==row['active'] and got['localTicks']==row['localTicks']
                assert got['opacity']==pytest.approx(row['opacity'],abs=1e-9)
                assert got['matrix']==pytest.approx(row['matrix'],abs=1e-8)


def test_parent_crop_shortens_effective_scene_window_of_full_source_child():
    b=one_layer([('rect',['bar',0,0,220,80,8,'#123456'])]);group=deepcopy(b['scene']['layers'][0]);group.update(id='group',start=30*FRAME,sourceIn=30*FRAME,sourceOut=90*FRAME)
    b['scene']['layers'][0]['parentId']='group';b['scene']['layers'].append(group)
    report=review_program(compile_program(b))
    assert report['metrics']['fullSpanLayerCount']==0
