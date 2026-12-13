"""Real motion frame jobs and atomic independent products over both backend compositions."""
from contextlib import contextmanager
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from threading import Event
from time import monotonic,sleep

import pytest
from PIL import Image
from opendirector_backend.modules.motion.execution import MotionExecution
from opendirector_backend.modules.jobs.results import identity
from .test_motion import runtime,new_node,edit,sample,query,submit
from .test_motion_stage4_frames import desktop
from .test_motion_stage4_admission import request


@pytest.fixture
def output_runtime(runtime):
    r=runtime
    # Linux uses actual Chromium pixels; the native Harmony file boundary is tested separately.
    provider=desktop(r)
    execution=MotionExecution(r.projects,r.assets,provider,r.processes)
    r.jobs.executors._profiles['local.motion']=execution.profile()
    yield r,provider
    r.jobs.stop()


def make(r):
    pid,nid=new_node(r);bundle=sample();bundle['source']=bundle['source'].replace('api.background("#000000")','api.background("transparent")')
    rid=edit(r,pid,nid,dict(key='save',bundle=bundle))['location']['resultVersionId']
    return pid,nid,rid


def wait(r,pid,jid,status):
    until=monotonic()+60
    while monotonic()<until:
        detail=query(r,pid,'job.get',jobId=jid);job=detail['task']['job']
        if job['status'] in status:return job
        sleep(.04)
    raise AssertionError(job)


def control(r,pid,jid,action):
    job=query(r,pid,'job.get',jobId=jid)['task']['job']
    out=submit(r,pid,'job.'+action,dict(jobId=jid),[dict(objectType='job',id=jid,revision=job['revision'])])
    assert out['outcome']=='applied',out


def test_real_png_product_is_independent_and_replay_does_not_duplicate(output_runtime):
    r,_=output_runtime;pid,nid,rid=make(r);before=r.projects.read(pid)
    plan=query(r,pid,'motion.plan',nodeId=nid,delivery='image_node',frame=90)
    assert plan['canRender'] and query(r,pid,'motion.plan',nodeId=nid)['canRender']
    cmd=request(r,pid,nid,'image_node');r.jobs.start();out=r.commands.submit(cmd);assert out['outcome']=='accepted',out
    job=wait(r,pid,out['jobIds'][0],{'succeeded','failed','interrupted'});assert job['status']=='succeeded',job
    state=r.projects.read(pid);image=next(n for n in state['nodes'] if n['id']==identity(job['id'],'motion-image-node/0'))
    assert image['kind']=='image' and image['binding']['role']=='material'
    result=next(v for v in state['resultVersions'] if v['id']==image['currentResultVersionId'])
    assert result['sourceResultVersionId']==rid and result['kind']=='rendered'
    assert next(n for n in state['nodes'] if n['id']==nid)['currentResultVersionId']==rid
    assert len(state['nodes'])==len(before['nodes'])+1 and len(state['assets'])==len(before['assets'])+1
    assert len([v for v in state['resultVersions'] if v['nodeId']==nid])==1
    content=r.assets.open_content(pid,result['asset']['assetId'])
    try:
        png=Image.open(BytesIO(content.handle.read())).convert('RGBA')
        assert png.size==(1280,720) and png.getpixel((0,0))[3]==0
    finally:content.close()
    assert r.commands.submit(cmd)==out and r.projects.read(pid)['jobs']==state['jobs']
    r.projects.close(pid);assert query(r,pid,'job.get',jobId=job['id'])['task']['job']['outputs']==job['outputs']


def test_cancel_after_real_frame_before_publication_does_not_create_a_product(output_runtime):
    r,provider=output_runtime;pid,nid,_=make(r);before=r.projects.read(pid);ready=Event();original=provider.session
    @contextmanager
    def held(context):
        with original(context) as session:
            class Surface:
                def frame(self,n):
                    session.frame(n);ready.set()
                    while True:context.wait(.02)
            yield Surface()
    provider.session=held
    r.jobs.start();out=r.commands.submit(request(r,pid,nid,'image_node'));assert out['outcome']=='accepted',out
    assert ready.wait(30);jid=out['jobIds'][0];control(r,pid,jid,'cancel')
    job=wait(r,pid,jid,{'cancelled','failed','interrupted'});assert job['status']=='cancelled',job
    after=r.projects.read(pid)
    assert not job['outputs'] and after['assets']==before['assets'] and after['resultVersions']==before['resultVersions']
    assert len(after['nodes'])==len(before['nodes'])


def test_invalid_png_handoff_fails_without_creating_node_or_asset(output_runtime):
    r,_=output_runtime;pid,nid,_=make(r);before=r.projects.read(pid)
    def invalid(ctx):ctx.output(0,'image',b'not a PNG')
    old=r.jobs.executors._profiles['local.motion'];r.jobs.executors._profiles['local.motion']=replace(old,execute=invalid)
    r.jobs.start();out=r.commands.submit(request(r,pid,nid,'image_node'));assert out['outcome']=='accepted',out
    job=wait(r,pid,out['jobIds'][0],{'succeeded','failed','interrupted'});assert job['status']=='failed',job
    after=r.projects.read(pid);assert not job['outputs'] and after['assets']==before['assets'] and after['resultVersions']==before['resultVersions']


def test_registration_recovery_reuses_the_verified_file_without_a_browser(output_runtime,monkeypatch):
    r,_=output_runtime;pid,nid,_=make(r);first=[];consumer=r.jobs.output_consumer;commit=consumer._commit
    def fail_once(ctx,plan):
        if not first:first.append(True);raise OSError('controlled database interruption')
        return commit(ctx,plan)
    monkeypatch.setattr(consumer,'_commit',fail_once)
    r.jobs.start();out=r.commands.submit(request(r,pid,nid,'image_node'));assert out['outcome']=='accepted',out
    jid=out['jobIds'][0];job=wait(r,pid,jid,{'succeeded','failed','interrupted'})
    assert job['status']=='interrupted' and job['checkpoint']['recovery']['mode']=='register_outputs',job
    assert len(r.projects.read(pid)['nodes'])==1
    old=r.jobs.executors._profiles['local.motion'];r.jobs.executors._profiles['local.motion']=replace(old,available=lambda:False)
    control(r,pid,jid,'resume');job=wait(r,pid,jid,{'succeeded','failed'});assert job['status']=='succeeded',job
    state=r.projects.read(pid);assert len(state['nodes'])==2 and len(state['resultVersions'])==2 and len(job['outputs'])==1
    assert job['outputs'][0]['resultVersionId']==identity(jid,'result/0')
