"""Shared shipped painter, production frozen resources and pixel repeatability."""
from io import BytesIO
from PIL import Image
import pytest

from tests.support.motion_samples import sample
from .test_motion import runtime,new_node,edit,image_bundle,sample as basic_sample
from .test_motion_stage4_admission import enabled,request
from .test_motion_stage4_frames import Context,desktop
from .test_motion_stage4_outputs import output_runtime,wait


@pytest.mark.parametrize('kind',['brand','chart','images','transition'])
def test_extended_samples_real_frames_fixed_resources_and_reverse_seeking(runtime,kind):
    r=runtime;enabled(r);pid,nid=new_node(r)
    original,_=image_bundle(r,pid);ref=original['resources']['logo'] if 'logo' in original['resources'] else next(iter(original['resources'].values()))
    bundle=sample(kind,(ref,ref) if kind=='images' else (ref,))
    edit(r,pid,nid,dict(key='save',bundle=bundle))
    receipt=r.commands.submit(request(r,pid,nid));assert receipt['outcome']=='accepted',receipt
    with desktop(r).session(Context(r,pid)) as frames:
        values={frame:frames.frame(frame) for frame in [0,29,30,120,179,180,239]}
        for frame in [120,0,239,30]:assert frames.frame(frame)==values[frame]
    for raw in values.values():
        image=Image.open(BytesIO(raw)).convert('RGBA');assert image.size==(1280,720)
        assert image.getpixel((0,0))[3]==0
    middle=Image.open(BytesIO(values[120])).convert('RGBA')
    assert middle.getbbox() is not None and values[0]!=values[120]
    # Gradient samples have different RGB; Alpha is retained for composition.
    if kind=='brand':
        assert middle.getpixel((450,260))!=middle.getpixel((800,460))
        assert 0<middle.getpixel((800,460))[3]<255


def test_extended_effects_publish_real_png_and_mp4_through_existing_jobs(output_runtime):
    r,_=output_runtime;pid,nid=new_node(r);bundle=sample('transition')
    rid=edit(r,pid,nid,dict(key='save',bundle=bundle))['location']['resultVersionId']
    r.jobs.start()
    for delivery in ['image_node','video_node']:
        receipt=r.commands.submit(request(r,pid,nid,delivery));assert receipt['outcome']=='accepted',receipt
        job=wait(r,pid,receipt['jobIds'][0],{'succeeded','failed','interrupted'})
        assert job['status']=='succeeded',job
        result=next(v for v in r.projects.read(pid)['resultVersions'] if v['id']==job['outputs'][0]['resultVersionId'])
        assert result['sourceResultVersionId']==rid and result['nodeId']!=nid
        content=r.assets.open_content(pid,result['asset']['assetId'])
        try:
            assert (content.metadata['width'],content.metadata['height'])==(1280,720)
            if delivery=='video_node':assert content.metadata['hasAudio'] is False
        finally:content.close()


@pytest.mark.parametrize('effect',['blur','shadow'])
def test_effect_pixels_extend_outside_the_original_shape(runtime,effect):
    r=runtime;enabled(r);pid,nid=new_node(r);bundle=basic_sample()
    suffix='api.blur("card",8);' if effect=='blur' else 'api.shadow("card",8,0,0,"#000000");'
    bundle['source']=bundle['source'][:-1]+suffix+'}'
    edit(r,pid,nid,dict(key='save',bundle=bundle))
    receipt=r.commands.submit(request(r,pid,nid));assert receipt['outcome']=='accepted',receipt
    with desktop(r).session(Context(r,pid)) as frames:image=Image.open(BytesIO(frames.frame(90))).convert('RGBA')
    if effect=='blur':
        assert 0<image.getpixel((15,50))[3]<200 and image.getpixel((70,50))[3]>240
    else:assert image.getpixel((124,50))==(0,0,0,255)


def test_text_pixels_do_not_inherit_embedding_page_font_synthesis(runtime):
    r=runtime;enabled(r);pid,nid=new_node(r)
    edit(r,pid,nid,{'key':'save','bundle':sample('brand')})
    receipt=r.commands.submit(request(r,pid,nid));assert receipt['outcome']=='accepted',receipt
    with desktop(r).session(Context(r,pid)) as surface:
        surface.page.evaluate("document.documentElement.style.fontSynthesis='weight'")
        normal=Image.open(BytesIO(surface.frame(120))).convert('RGBA')
        surface.page.evaluate("document.documentElement.style.fontSynthesis='none'")
        embedded=Image.open(BytesIO(surface.frame(120))).convert('RGBA')
        assert normal.size==embedded.size and normal.tobytes()==embedded.tobytes()
        assert surface.page.locator('canvas').first.evaluate('el=>el.style.fontSynthesis')=='weight'
