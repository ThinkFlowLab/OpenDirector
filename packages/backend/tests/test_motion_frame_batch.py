"""Batch motion capture: order, original size, atomicity, cancellation and recovery on both hosts."""
from contextlib import contextmanager
from dataclasses import replace
from io import BytesIO
from threading import Event
import pytest
from PIL import Image
from opendirector_contracts import ContractError
from opendirector_backend.modules.jobs.executors import ExecutionFailure
from opendirector_backend.modules.motion.results import image_node_id
from .test_motion import runtime,query
from .test_motion_stage4_outputs import output_runtime,make,wait,control
from .test_motion_stage4_admission import request


def batch(r,pid,nid,frames):
    cmd=request(r,pid,nid,'image_node');cmd['payload'].pop('frame');cmd['payload']['frames']=frames
    return cmd


def test_five_frames_keep_order_repeats_original_size_and_one_publication(output_runtime):
    r,_=output_runtime;pid,nid,rid=make(r);frames=[0,90,239,90,30];before=r.projects.read(pid)
    plan=query(r,pid,'motion.plan',nodeId=nid,delivery='image_node',frames=frames)
    assert plan['canRender'] and plan['plan']['frameCount']==5
    assert plan['plan']['output']['frames']==frames and plan['plan']['output']['frame'] is None
    cmd=batch(r,pid,nid,frames);r.jobs.start();out=r.commands.submit(cmd);assert out['outcome']=='accepted',out
    job=wait(r,pid,out['jobIds'][0],{'succeeded','failed','interrupted'});assert job['status']=='succeeded',job
    state=r.projects.read(pid);assert len(state['nodes'])==len(before['nodes'])+5 and len(job['outputs'])==5
    for index,output in enumerate(job['outputs']):
        assert output['outputIndex']==index
        node=next(n for n in state['nodes'] if n['id']==image_node_id(job['id'],index))
        result=next(v for v in state['resultVersions'] if v['id']==node['currentResultVersionId'])
        assert result['sourceResultVersionId']==rid and result['id']==output['resultVersionId']
        content=r.assets.open_content(pid,output['asset']['assetId'])
        try:
            image=Image.open(BytesIO(content.handle.read())).convert('RGBA')
            assert image.size==(1280,720) and image.getpixel((0,0))[3]==0
        finally:content.close()
    assert job['outputs'][1]['asset']['fingerprint']==job['outputs'][3]['asset']['fingerprint']
    assert len({(n['presentation']['x'],n['presentation']['y']) for n in state['nodes']})==6
    assert r.commands.submit(cmd)==out and len(r.projects.read(pid)['nodes'])==6


@pytest.mark.parametrize('mode',['cancel','interrupt'])
def test_partial_capture_never_publishes_half_a_batch_and_can_resume(output_runtime,mode):
    r,provider=output_runtime;pid,nid,_=make(r);before=r.projects.read(pid);original=provider.session;ready=Event();seen=[]
    @contextmanager
    def interrupted(ctx):
        with original(ctx) as session:
            class Surface:
                def frame(self,n):
                    seen.append(n)
                    if n==90:
                        ready.set()
                        if mode=='interrupt':raise ExecutionFailure('MOTION_FRAME_TIMEOUT','controlled frame failure')
                        while True:ctx.wait(.02)
                    return session.frame(n)
            yield Surface()
    provider.session=interrupted;r.jobs.start();out=r.commands.submit(batch(r,pid,nid,[0,90,239]));assert out['outcome']=='accepted',out
    assert ready.wait(30);jid=out['jobIds'][0]
    if mode=='cancel':control(r,pid,jid,'cancel')
    job=wait(r,pid,jid,{'cancelled','failed','interrupted'});assert job['status']==('cancelled' if mode=='cancel' else 'interrupted'),job
    state=r.projects.read(pid);assert not job['outputs'] and state['assets']==before['assets'] and len(state['nodes'])==1
    if mode=='interrupt':
        assert job['checkpoint']['recovery']['mode']=='restart_local'
        provider.session=original;control(r,pid,jid,'resume');job=wait(r,pid,jid,{'succeeded','failed'})
        assert job['status']=='succeeded' and len(job['outputs'])==3 and len(r.projects.read(pid)['nodes'])==4


def test_registration_resume_publishes_all_images_once_without_renderer(output_runtime,monkeypatch):
    r,_=output_runtime;pid,nid,_=make(r);consumer=r.jobs.output_consumer;commit=consumer._commit;attempt=[]
    def stop(ctx,plan):
        if not attempt:attempt.append(True);raise OSError('controlled registration failure')
        return commit(ctx,plan)
    monkeypatch.setattr(consumer,'_commit',stop);r.jobs.start();out=r.commands.submit(batch(r,pid,nid,[0,239,0]));assert out['outcome']=='accepted',out
    jid=out['jobIds'][0];job=wait(r,pid,jid,{'succeeded','failed','interrupted'});assert job['status']=='interrupted',job
    assert job['checkpoint']['recovery']['mode']=='register_outputs' and len(r.projects.read(pid)['nodes'])==1
    profile=r.jobs.executors._profiles['local.motion'];r.jobs.executors._profiles['local.motion']=replace(profile,available=lambda:False)
    control(r,pid,jid,'resume');job=wait(r,pid,jid,{'succeeded','failed'});assert job['status']=='succeeded',job
    assert len(job['outputs'])==3 and len(r.projects.read(pid)['nodes'])==4


@pytest.mark.parametrize('frames',[[],[0]*6])
def test_invalid_batch_size_rejected_by_the_shared_contract(output_runtime,frames):
    r,_=output_runtime;pid,nid,_=make(r)
    with pytest.raises(ContractError):r.commands.submit(batch(r,pid,nid,frames))
    assert not r.projects.read(pid)['jobs']


def test_out_of_bounds_and_resizing_rejected_before_job_creation(output_runtime):
    r,_=output_runtime;pid,nid,_=make(r)
    cmd=batch(r,pid,nid,[240]);out=r.commands.submit(cmd);assert out['error']['code']=='MOTION_FRAME_RANGE',out
    cmd=batch(r,pid,nid,[0]);cmd['payload'].update(width=1920,height=1080)
    out=r.commands.submit(cmd);assert out['error']['code']=='MOTION_OUTPUT_SIZE',out
    assert not r.projects.read(pid)['jobs']


def test_one_invalid_png_rejects_the_whole_batch(output_runtime):
    r,_=output_runtime;pid,nid,_=make(r);before=r.projects.read(pid);buffer=BytesIO()
    Image.new('RGBA',(1280,720),(0,0,0,0)).save(buffer,format='PNG');raw=buffer.getvalue()
    def invalid(ctx):
        for index,data in enumerate([raw,b'broken png',raw]):ctx.output(index,'image',data)
    old=r.jobs.executors._profiles['local.motion'];r.jobs.executors._profiles['local.motion']=replace(old,execute=invalid)
    r.jobs.start();out=r.commands.submit(batch(r,pid,nid,[0,90,239]));assert out['outcome']=='accepted',out
    job=wait(r,pid,out['jobIds'][0],{'succeeded','failed','interrupted'});assert job['status']=='failed',job
    state=r.projects.read(pid)
    assert not job['outputs'] and state['assets']==before['assets'] and state['resultVersions']==before['resultVersions'] and len(state['nodes'])==1
