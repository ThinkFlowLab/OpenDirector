"""Actual silent MP4, strict frame clock, frozen source and encoding failure isolation."""
import json
from contextlib import contextmanager
from threading import Event
from io import BytesIO
from PIL import Image
import pytest
from .test_motion import runtime,edit,query
from .test_motion_stage4_outputs import output_runtime,make,wait,control
from .test_motion_stage4_admission import request


def test_real_video_240_frames_keeps_frozen_source_and_independent_result(output_runtime):
    r,provider=output_runtime;pid,nid,rid=make(r);before=r.projects.read(pid);ready=Event();go=Event();original=provider.session
    @contextmanager
    def held(ctx):
        ready.set()
        while not go.wait(.02):ctx.check_stop()
        with original(ctx) as session:yield session
    provider.session=held
    cmd=request(r,pid,nid,'video_node');cmd['payload']['background']='#ffffff'
    r.jobs.start();out=r.commands.submit(cmd);assert out['outcome']=='accepted',out
    assert ready.wait(15)
    edit(r,pid,nid,dict(key='move',layerId='card',start=35280000))
    go.set();job=wait(r,pid,out['jobIds'][0],{'succeeded','failed','interrupted'});assert job['status']=='succeeded',job
    timing=job['checkpoint']['motionRenderMetrics']
    assert timing['frames']==240 and timing['bytes']>0
    assert timing['drawMilliseconds']>0 and timing['pngMilliseconds']>0
    assert timing['streamMilliseconds']>=timing['frameRoundTripMilliseconds']
    state=r.projects.read(pid);result=next(v for v in state['resultVersions'] if v['id']==job['outputs'][0]['resultVersionId'])
    assert result['nodeId']!=nid and result['sourceResultVersionId']==rid
    assert next(n for n in state['nodes'] if n['id']==result['nodeId'])['kind']=='video'
    assert next(n for n in state['nodes'] if n['id']==nid)['currentResultVersionId']!=rid
    asset=next(a for a in state['assets'] if a['id']==result['asset']['assetId']);facts=asset['metadata']
    assert (facts['width'],facts['height'])==(1280,720) and not facts['hasAudio']
    source=r.projects.store.directory(pid)/'assets'/asset['id']
    probe=r.processes.run(['ffprobe','-v','error','-count_frames','-show_entries','stream=codec_name,nb_read_frames','-of','json',str(source)],30)
    assert json.loads(probe.stdout)['streams']==[dict(codec_name='h264',nb_read_frames='240')]
    pixels=r.processes.run(['ffmpeg','-v','error','-i',str(source),'-frames:v','1','-f','image2pipe','-c:v','png','pipe:1'],30)
    png=Image.open(BytesIO(pixels.stdout)).convert('RGB');assert min(png.getpixel((0,0)))>245
    assert r.commands.submit(cmd)==out and len(state['nodes'])==len(before['nodes'])+1
    assert not (r.projects.store.directory(pid)/'staging'/'local-media'/job['id']).exists()


def test_encoder_failure_and_cancellation_leave_source_and_no_product(output_runtime,monkeypatch):
    r,provider=output_runtime;pid,nid,_=make(r);before=r.projects.read(pid)
    def broken(*args,**kwargs):
        # Consume a real frame before failing the encoder boundary.
        next(iter(args[1]));raise OSError('controlled encoder/disk failure')
    monkeypatch.setattr(r.processes,'stream',broken)
    r.jobs.start();out=r.commands.submit(request(r,pid,nid,'video_node'));assert out['outcome']=='accepted',out
    job=wait(r,pid,out['jobIds'][0],{'succeeded','failed','interrupted'});assert job['status']=='failed',job
    state=r.projects.read(pid);assert state['assets']==before['assets'] and state['resultVersions']==before['resultVersions'] and not job['outputs']
    assert not r.processes.observation()['children']


def test_cancel_live_encoder_reaps_owned_child_and_no_partial_product(output_runtime):
    r,provider=output_runtime;pid,nid,_=make(r);before=r.projects.read(pid);ready=Event();original=provider.session
    @contextmanager
    def held(ctx):
        with original(ctx) as session:
            class Surface:
                def frame(self,n):
                    if n==5:
                        ready.set()
                        while True:ctx.wait(.02)
                    return session.frame(n)
            yield Surface()
    provider.session=held
    r.jobs.start();out=r.commands.submit(request(r,pid,nid,'video_node'));assert out['outcome']=='accepted',out
    assert ready.wait(30);jid=out['jobIds'][0];assert r.processes.observation()['children']
    control(r,pid,jid,'cancel');job=wait(r,pid,jid,{'cancelled','failed','interrupted'});assert job['status']=='cancelled',job
    assert not r.processes.observation()['children']
    state=r.projects.read(pid);assert state['assets']==before['assets'] and state['resultVersions']==before['resultVersions']
    assert not (r.projects.store.directory(pid)/'staging'/'local-media'/jid).exists()


def test_real_video_full_hd_dimensions(output_runtime,monkeypatch):
    r,_=output_runtime;pid,nid,_=make(r);stages=[];report=r.jobs.report
    def observe(ctx,phase,progress):stages.append(phase);return report(ctx,phase,progress)
    monkeypatch.setattr(r.jobs,'report',observe);r.jobs.start()
    out=r.commands.submit(request(r,pid,nid,'video_node',width=1920,height=1080));assert out['outcome']=='accepted',out
    job=wait(r,pid,out['jobIds'][0],{'succeeded','failed','interrupted'});assert job['status']=='succeeded',job
    asset=next(a for a in r.projects.read(pid)['assets'] if a['id']==job['outputs'][0]['asset']['assetId'])
    assert (asset['metadata']['width'],asset['metadata']['height'])==(1920,1080)
    assert {'motion_preparing','motion_drawing','motion_encoding','motion_validating'}<=set(stages)


@pytest.mark.parametrize('size',[(720,1280),(720,720)])
def test_portrait_and_square_video_and_download_decode_to_identical_frames(output_runtime,size):
    from .test_motion import new_node,sample
    r,_=output_runtime;pid,nid=new_node(r);bundle=sample();bundle['scene'].update(width=size[0],height=size[1])
    bundle['source']=bundle['source'].replace('api.background("#000000")','api.background("transparent")')
    edit(r,pid,nid,dict(key='save',bundle=bundle));r.jobs.start();paths=[]
    for delivery in ('video_node','download'):
        cmd=request(r,pid,nid,delivery);cmd['payload']['background']='#ffffff'
        out=r.commands.submit(cmd);assert out['outcome']=='accepted',out
        job=wait(r,pid,out['jobIds'][0],{'succeeded','failed','interrupted'});assert job['status']=='succeeded',job
        paths.append(r.projects.store.directory(pid)/'assets'/job['outputs'][0]['asset']['assetId'] if delivery=='video_node'
            else r.jobs.output_consumer.downloads.directory(pid)/(job['id']+'.mp4'))
    checks=[]
    for path in paths:
        result=r.processes.run(['ffmpeg','-v','error','-i',str(path),'-map','0:v:0','-f','framemd5','pipe:1'],60)
        assert result.returncode==0;rows=[line for line in result.stdout.splitlines() if not line.startswith(b'#')]
        assert len(rows)==240;checks.append(rows)
    assert checks[0]==checks[1]
    state=r.projects.read(pid);assert len(state['nodes'])==2 and len(state['assets'])==2


def test_host_stop_reopens_frozen_job_and_resumes_without_duplicate_product(output_runtime):
    from opendirector_local.bootstrap import create_runtime
    from opendirector_backend.modules.motion.execution import MotionExecution
    from .test_motion_stage4_frames import desktop
    r,provider=output_runtime;pid,nid,rid=make(r);ready=Event();original=provider.session
    @contextmanager
    def held(ctx):
        with original(ctx) as session:
            class Surface:
                def frame(self,n):
                    if n==5:
                        ready.set()
                        while True:ctx.wait(.02)
                    return session.frame(n)
            yield Surface()
    provider.session=held;r.jobs.start();cmd=request(r,pid,nid,'video_node');out=r.commands.submit(cmd)
    assert out['outcome']=='accepted' and ready.wait(30)
    jid=out['jobIds'][0];sid=query(r,pid,'job.get',jobId=jid)['task']['job']['inputSnapshotId']
    r.jobs.stop();r.processes.shutdown();r.projects.close_all()
    if r.paths.platform=='harmonyos':
        from opendirector_local.harmony_workbench import create_workbench_runtime
        from tests.fixtures.harmony.credentials import MemoryVault
        restored=create_workbench_runtime(r.paths.files,r.paths.cache,media_bundle=r.paths.files.parent/'media',credential_vault=MemoryVault())
    else:restored=create_runtime(paths=r.paths)
    try:
        port=desktop(restored);restored.jobs.executors._profiles['local.motion']=MotionExecution(restored.projects,restored.assets,port,restored.processes).profile()
        restored.jobs.start();job=query(restored,pid,'job.get',jobId=jid)['task']['job']
        assert job['status']=='interrupted' and job['inputSnapshotId']==sid and not job['outputs'],job
        assert restored.commands.submit(cmd)==out
        control(restored,pid,jid,'resume');job=wait(restored,pid,jid,{'succeeded','failed'});assert job['status']=='succeeded',job
        assert job['inputSnapshotId']==sid and len(job['outputs'])==1
        state=restored.projects.read(pid);assert len(state['nodes'])==2 and len(state['resultVersions'])==2
        assert next(v for v in state['resultVersions'] if v['id']==job['outputs'][0]['resultVersionId'])['sourceResultVersionId']==rid
    finally:
        restored.jobs.stop();restored.processes.shutdown();restored.archives.close();restored.projects.close_all()
