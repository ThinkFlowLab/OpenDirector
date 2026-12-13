"""Production shared renderer, using Chromium for either backend assembly."""
from io import BytesIO
from PIL import Image
import pytest
from tests.support.spatial_samples import sample, source, camera, mesh
from .test_motion import runtime, new_node, edit
from .test_motion_stage4_admission import enabled, request
from .test_motion_stage4_frames import Context, desktop
from .test_motion_stage4_outputs import output_runtime, wait


@pytest.mark.parametrize('color', ['#c7000b80', '#76dfff80'])
def test_spatial_plane_preserves_alpha_and_linear_rgba8_color_precision(runtime, color):
    r=runtime;enabled(r);pid,nid=new_node(r);bundle=sample()
    bundle['scene']['layers']=bundle['scene']['layers'][:1]
    bundle['source']=source([('background',['transparent']), ('viewport',['world',camera()]),
                             ('object',['world','plane',mesh(color=color)])])
    edit(r,pid,nid,{'key':'save','bundle':bundle})
    receipt=r.commands.submit(request(r,pid,nid));assert receipt['outcome']=='accepted',receipt
    with desktop(r).session(Context(r,pid)) as surface:
        image=Image.open(BytesIO(surface.frame(0))).convert('RGBA')
        assert image.getpixel((0,0))==(0,0,0,0)
        pixel=image.getpixel((640,360));expected=tuple(int(color[n:n+2],16) for n in (1,3,5,7))
        def linear(value):
            v=value/255
            return v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4
        assert abs(pixel[3]-expected[3])<=1,(pixel,expected)
        # Linear RGBA8 quantizes before unpremultiplication: dark sRGB
        # channels may legitimately differ by >3, while linear error is bounded.
        assert all(abs(linear(a)*pixel[3]/255-linear(b)*expected[3]/255)<=1.5/255
                   for a,b in zip(pixel[:3],expected[:3])),(pixel,expected)
        assert surface.frame(0)==surface.frame(30)


@pytest.mark.parametrize('kind',['parallax','orbit','points','shader'])
def test_spatial_real_frames_reverse_seek_and_alpha(runtime,kind):
    r=runtime;enabled(r);pid,nid=new_node(r);bundle=sample(kind)
    edit(r,pid,nid,{'key':'save','bundle':bundle})
    receipt=r.commands.submit(request(r,pid,nid));assert receipt['outcome']=='accepted',receipt
    with desktop(r).session(Context(r,pid)) as surface:
        values={n:surface.frame(n) for n in [0,60,120,239]}
        for n in [120,0,239,60]:assert surface.frame(n)==values[n]
        assert len(set(values.values()))==4
        image=Image.open(BytesIO(values[120])).convert('RGBA')
        assert image.size==(1280,720) and image.getbbox() is not None
        assert image.getpixel((0,0))==(0,0,0,0)


def test_spatial_mixed_scene_at_1080p_and_frozen_image_texture(runtime):
    from .test_motion import image_bundle
    from opendirector_backend.modules.motion.program import read_source
    r=runtime;enabled(r);pid,nid=new_node(r);image,_=image_bundle(r,pid)
    bundle=sample('parallax',next(iter(image['resources'].values())))
    calls=read_source(bundle['source']);calls.append(('object',['world','sphere',mesh('sphere',(0,-2,0),'#e7d6fa')]))
    bundle['source']=source(calls);edit(r,pid,nid,{'key':'save','bundle':bundle})
    receipt=r.commands.submit(request(r,pid,nid,width=1920,height=1080));assert receipt['outcome']=='accepted',receipt
    with desktop(r).session(Context(r,pid)) as surface:
        before=surface.frame(120);surface.frame(0);assert surface.frame(120)==before
        assert Image.open(BytesIO(before)).size==(1920,1080)


def test_spatial_frame_and_video_publish_through_existing_jobs(output_runtime):
    r,_=output_runtime;pid,nid=new_node(r);bundle=sample('shader',frames=30)
    rid=edit(r,pid,nid,{'key':'save','bundle':bundle})['location']['resultVersionId'];r.jobs.start()
    for delivery in ['image_node','video_node']:
        cmd=request(r,pid,nid,delivery)
        if delivery=='image_node':cmd['payload']['frame']=15
        receipt=r.commands.submit(cmd);assert receipt['outcome']=='accepted',receipt
        job=wait(r,pid,receipt['jobIds'][0],{'succeeded','failed','interrupted'});assert job['status']=='succeeded',job
        version=next(v for v in r.projects.read(pid)['resultVersions'] if v['id']==job['outputs'][0]['resultVersionId'])
        assert version['sourceResultVersionId']==rid and version['nodeId']!=nid
        content=r.assets.open_content(pid,version['asset']['assetId'])
        try:
            assert (content.metadata['width'],content.metadata['height'])==(1280,720)
            if delivery=='video_node':assert content.metadata['hasAudio'] is False
        finally:content.close()


def test_spatial_harmony_file_frame_protocol(runtime,monkeypatch,tmp_path):
    if runtime.paths.platform!='harmonyos':pytest.skip('Harmony file protocol')
    from . import test_motion_stage4_frames as protocol
    r=runtime;enabled(r);pid,nid=new_node(r);edit(r,pid,nid,{'key':'save','bundle':sample('shader')})
    receipt=r.commands.submit(request(r,pid,nid,width=1920,height=1080));assert receipt['outcome']=='accepted',receipt
    monkeypatch.setattr(protocol,'context',lambda _:Context(r,pid))
    protocol.test_harmony_file_protocol_uses_shared_renderer_and_cancels_cleanly(r,tmp_path)


@pytest.mark.parametrize('kind',['points','shader'])
def test_particle_projected_size_scales_with_real_output_resolution(runtime,kind):
    from opendirector_backend.modules.motion.program import read_source
    import math
    r=runtime;enabled(r);pid,nid=new_node(r);bundle=sample(kind)
    bundle['scene']['layers']=bundle['scene']['layers'][:1]
    calls=[(op,args) for op,args in read_source(bundle['source']) if op not in {'text','spatial'}]
    spec=next(args[2] for op,args in calls if op=='object')
    spec.update(count=1,size=1,behavior='static',opacity=1)
    spec['distribution']={'type':'grid','size':[1,1,.01]}
    bundle['source']=source(calls);edit(r,pid,nid,{'key':'save','bundle':bundle})
    widths=[]
    for width,height in [(1280,720),(1920,1080)]:
        receipt=r.commands.submit(request(r,pid,nid,width=width,height=height));assert receipt['outcome']=='accepted',receipt
        ctx=Context(r,pid)
        # Context chooses the first snapshot by default; explicitly use this
        # accepted output's immutable snapshot and Job identity.
        state=r.projects.read(pid);job=next(j for j in state['jobs'] if j['id']==receipt['jobIds'][0])
        ctx.job_id=job['id'];ctx.snapshot=next(s for s in state['inputSnapshots'] if s['id']==job['inputSnapshotId'])
        with desktop(r).session(ctx) as surface:
            alpha=Image.open(BytesIO(surface.frame(0))).getchannel('A');bounds=alpha.getbbox();assert bounds
            span=bounds[2]-bounds[0];expected=height*.5/math.tan(math.radians(45)/2)/12
            assert expected*.75<=span<=expected*1.05,(kind,span,expected)
            widths.append(span)
    assert 1.4<widths[1]/widths[0]<1.6,widths


@pytest.mark.parametrize('kind',['points','shader'])
def test_subpixel_particles_fade_with_output_area_instead_of_becoming_opaque_pixels(runtime,kind):
    from opendirector_backend.modules.motion.program import read_source
    r=runtime;enabled(r);pid,nid=new_node(r);bundle=sample(kind)
    bundle['scene']['layers']=bundle['scene']['layers'][:1]
    calls=[(op,args) for op,args in read_source(bundle['source']) if op not in {'text','spatial'}]
    spec=next(args[2] for op,args in calls if op=='object')
    spec.update(count=1,size=.01,behavior='static',opacity=1,color='#ffffff')
    spec['distribution']={'type':'grid','size':[1,1,.01]};bundle['source']=source(calls)
    edit(r,pid,nid,{'key':'save','bundle':bundle});coverage=[]
    for width,height in [(1280,720),(640,360)]:
        receipt=r.commands.submit(request(r,pid,nid,width=width,height=height));assert receipt['outcome']=='accepted',receipt
        ctx=Context(r,pid);state=r.projects.read(pid);job=next(j for j in state['jobs'] if j['id']==receipt['jobIds'][0])
        ctx.job_id=job['id'];ctx.snapshot=next(s for s in state['inputSnapshots'] if s['id']==job['inputSnapshotId'])
        with desktop(r).session(ctx) as surface:
            histogram=Image.open(BytesIO(surface.frame(0))).getchannel('A').histogram()
            coverage.append(sum(value*count for value,count in enumerate(histogram)))
    # Compare integrated soft-sprite coverage, not its peak pixel: two-pixel
    # support preserves subpixel energy without making a sharp opaque dot.
    assert 20<coverage[0]<100 and 3<coverage[1]<35,coverage
    assert .15<coverage[1]/coverage[0]<.4,coverage
