"""Visual suggestions never substitute for the strict technical evidence."""
from copy import deepcopy
from io import BytesIO
import pytest
from PIL import Image
from opendirector_contracts import ContractCatalog
from opendirector_backend.modules.motion.program import compile_program,SCHEMA
from opendirector_backend.modules.motion.review import ReviewFrames,review_program,review_messages
from .test_motion_expressive import expressive
from .test_motion import runtime,new_node,edit,query,working_edit


def png(color):
    output=BytesIO();Image.new('RGBA',(1280,720),color).save(output,format='PNG');return output.getvalue()


def test_report_distinguishes_information_motion_from_global_transform_and_does_not_claim_visual_pass():
    bundle=expressive();program=compile_program(bundle);review=review_program(program)
    assert review['visualPassed'] is None and review['facts']['informationMotionLayers']>=3
    assert not any(v['code']=='SUBJECT_GLOBAL_TRANSFORMS' for v in review['issues'])
    transformed=deepcopy(program)
    transformed['calls']=[v for v in transformed['calls'] if v['op']!='tween']
    before=deepcopy(transformed);review=review_program(transformed)
    assert not review['issues']
    assert transformed==before
    ContractCatalog.shared_builtin().validate(SCHEMA+'Review',review)


def test_real_sample_contact_has_bound_frames_and_changes_with_new_candidate():
    report=review_program(compile_program(expressive()));capture=ReviewFrames(120)
    for frame in [119,99,79,60,40,20,0,0]:capture.add(frame,png((frame,0,0,255)))
    raw=capture.finish(report)
    assert Image.open(BytesIO(raw)).size==(2304,1380)
    assert [v['frame'] for v in report['sampledFrames']]==[0,20,40,60,79,99,119]
    assert all(v['meanChange']>0 for v in report['sampledFrames'][1:])
    assert report['sampledFrames'][0]['meanChange'] is None
    assert capture.images=={}
    ContractCatalog.shared_builtin().validate(SCHEMA+'Review',report)


def test_unavailable_frames_do_not_fabricate_visual_success_or_contact():
    report=review_program(compile_program(expressive()));capture=ReviewFrames(120);capture.add(0,b'not-a-png')
    assert capture.finish(report) is None and report['sampledFrames']==[] and report['visualPassed'] is None


def test_text_model_gets_structured_feedback_and_vision_gets_actual_contact():
    report=review_program(compile_program(expressive()));scope={'baseFingerprint':report['sourceFingerprint']}
    assert isinstance(review_messages(report,scope)[0]['content'],str)
    media=review_messages(report,scope,contact=png('red'))[0]['content']
    assert media[1]['type']=='image_url' and media[1]['image_url']['url'].startswith('data:image/png;base64,')


def test_public_review_is_read_only_and_working_evidence_does_not_follow_a_new_fingerprint(runtime):
    r=runtime;pid,nid=new_node(r)
    assert query(r,pid,'motion.review',nodeId=nid)['review'] is None
    edit(r,pid,nid,{'key':'save','bundle':expressive()});before=deepcopy(r.projects.read(pid))
    report=query(r,pid,'motion.review',nodeId=nid)
    assert report['review']['sourceFingerprint']==compile_program(expressive())['sourceFingerprint']
    assert report['evidenceSourceJobId'] is None and r.projects.read(pid)==before
    working_edit(r,pid,nid,{'key':'transform','layerId':'bar','pose':dict(x=30,y=30,scale=1,rotation=0)})
    draft=query(r,pid,'motion.review',nodeId=nid,scope='working')
    assert draft['review']['sourceFingerprint']!=report['review']['sourceFingerprint'] and draft['review']['sampledFrames']==[]




def test_dark_text_on_a_gradient_backplate_is_not_recolored_from_root_background():
    from tests.support.spatial_samples import source
    bundle=expressive();layer=deepcopy(bundle['scene']['layers'][0]);layer.update(width=640,height=360,pose=dict(x=0,y=0,scale=1,rotation=0));bundle['scene']['layers']=[layer]
    fill={'type':'linear','from':[0,0],'to':[640,360],'stops':[{'at':0,'color':'#ffffff'},{'at':1,'color':'#eeeeee'}]}
    calls=[('background',['transparent']),('rect',[layer['id'],0,0,640,360,0,fill]),('text',[layer['id'],40,90,42,'深色正文','#111111'])]
    bundle['source']=source(calls)
    assert not any(v['code']=='TEXT_DARK_ON_OUTPUT' for v in review_program(compile_program(bundle))['issues'])
    bundle['source']=source([calls[0],calls[2]])
    assert any(v['code']=='TEXT_DARK_ON_OUTPUT' for v in review_program(compile_program(bundle))['issues'])


def test_pure_geometry_does_not_trigger_an_instruction_to_add_text_or_effects():
    from tests.support.spatial_samples import source
    bundle=expressive();bundle['scene']['layers']=bundle['scene']['layers'][:1];bundle['source']=source([('background',['transparent']),('rect',['bar',0,0,220,80,8,'#123456'])])
    report=review_program(compile_program(bundle));assert not report['issues'] and report['facts']['textCalls']==0
    text=review_messages(report,{'baseFingerprint':report['sourceFingerprint']})[0]['content']
    assert '纯图形或有意停留' in text and '空patch表示无须修改' in text
    assert '结构示例' not in text and '#ffffff' not in text
