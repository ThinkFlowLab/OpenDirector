"""Real local files, public acceptance and the existing task/output channel."""
from io import BytesIO
import subprocess
from copy import deepcopy
import pytest
from .test_text_generation import runtime,imported
from .test_references import query
from .test_node_content import request,png,version
from .test_generation_access import wait
from threading import Event
from dataclasses import replace
from opendirector_backend.modules.jobs.executors import ExecutionInterrupted

def apply_edit(r,pid,nid,operation,*,start=True):
    base=query(r,pid,'media.edit_context',{'nodeId':nid})
    command=request(pid,'media.edit',{'nodeId':nid,'sourceResultVersionId':base['sourceResultVersionId'],
        'selectionRevision':base['selectionRevision'],'operation':operation},base['expectedVersions'])
    if start:r.jobs.start()
    receipt=r.commands.submit(command)
    assert receipt['outcome']=='accepted',receipt
    final=wait(r,pid,receipt['jobIds'][0],lambda d:d['task']['job']['status'] in {'succeeded','failed','interrupted'}) if start else None
    return final,command,receipt

def test_real_image_crop_is_edited_history_keeps_material_role_and_replays(runtime):
    r=runtime;pid=r.projects.create('编辑管线')['id'];n=imported(r,pid,'image',png(120,80),'original.png')
    before=deepcopy(r.projects.read(pid));op={'key':'image.transform','rotation':90,'flipHorizontal':True,'flipVertical':False,
        'rectangle':{'x':10,'y':20,'width':50,'height':70}}
    final,command,receipt=apply_edit(r,pid,n['id'],op)
    assert final['task']['job']['status']=='succeeded',final
    state=r.projects.read(pid);assert len(state['assets'])==2 and len(state['resultVersions'])==2
    node=state['nodes'][0];assert node['binding']['role']=='material'
    result=next(v for v in state['resultVersions'] if v['id']==node['currentResultVersionId']);assert result['kind']=='edited'
    asset=next(a for a in state['assets'] if a['id']==result['asset']['assetId'])
    assert (asset['metadata']['width'],asset['metadata']['height'])==(50,70)
    assert before['assets'][0] in state['assets'] and r.commands.submit(command)==receipt
    assert not state['editorDocuments'] and final['adoptions'][0]['outcome']=='adopted'
    r.projects.close_all();assert r.projects.read(pid)==state

def test_video_batch_repeated_frames_are_atomic_new_material_images(runtime,tmp_path):
    r=runtime;pid=r.projects.create('取帧管线')['id'];path=tmp_path/'video.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=96x64:r=10:d=2',
        '-c:v','libx264','-threads','1','-pix_fmt','yuv420p',str(path)],check=True,capture_output=True)
    n=imported(r,pid,'video',path.read_bytes(),'video.mp4');before=deepcopy(r.projects.read(pid)['nodes'][0])
    final,command,receipt=apply_edit(r,pid,n['id'],{'key':'video.extract_frames','positions':[1000000,0,1000000],'ticksPerSecond':1000000})
    assert final['task']['job']['status']=='succeeded',final
    state=r.projects.read(pid);images=[n for n in state['nodes'] if n['kind']=='image']
    assert len(images)==3 and len(state['assets'])==4 and all(n['binding']['role']=='material' for n in images)
    ordered=sorted(images,key=lambda n:n['presentation']['y'])
    assert [n['title'] for n in ordered]==['图片 1','图片 2','图片 3']
    results={v['id']:v for v in state['resultVersions']}
    assert [results[n['currentResultVersionId']]['outputIndex'] for n in ordered]==[0,1,2]
    assert next(n for n in state['nodes'] if n['id']==before['id'])==before
    assert r.commands.submit(command)==receipt and len(r.projects.read(pid)['nodes'])==4
    for image in images:
        result=next(v for v in state['resultVersions'] if v['id']==image['currentResultVersionId'])
        assert query(r,pid,'node.result_detail',{'nodeId':image['id'],'resultVersionId':result['id']})['evidenceState']=='recorded'

def test_condition_adoption_preserves_completed_asset_when_node_is_locked(runtime):
    r=runtime;pid=r.projects.create('条件采用')['id'];n=imported(r,pid,'image',png(100,80),'source.png')
    ready,release=Event(),Event();profile=r.jobs.executors._profiles['local.media']
    def execute(context):
        profile.execute(context);ready.set();assert release.wait(10)
    r.jobs.executors._profiles['local.media']=replace(profile,execute=execute)
    r.jobs.start();base=query(r,pid,'media.edit_context',{'nodeId':n['id']})
    operation={'key':'image.transform','rotation':90,'flipHorizontal':False,'flipVertical':False,'rectangle':{'x':0,'y':0,'width':80,'height':100}}
    receipt=r.commands.submit(request(pid,'media.edit',{'nodeId':n['id'],'sourceResultVersionId':base['sourceResultVersionId'],
        'selectionRevision':base['selectionRevision'],'operation':operation},base['expectedVersions']))
    try:
        assert ready.wait(10)
        current=next(n for n in r.projects.read(pid)['nodes'] if n['id']==base['nodeId'])
        assert r.commands.submit(request(pid,'node.set_lock',{'nodeId':n['id'],'locked':True},[version(current)]))['outcome']=='applied'
    finally:release.set()
    final=wait(r,pid,receipt['jobIds'][0],lambda d:d['task']['job']['status']=='succeeded')
    assert final['adoptions'][0]['outcome']=='retained' and 'TARGET_LOCKED' in final['adoptions'][0]['reasons']
    assert r.projects.read(pid)['nodes'][0]['currentResultVersionId']==base['sourceResultVersionId']

def test_interrupted_frame_handoff_resumes_without_partial_nodes_or_duplicate_outputs(runtime,tmp_path):
    r=runtime;pid=r.projects.create('取帧恢复')['id'];path=tmp_path/'source.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=64x48:r=10:d=2','-c:v','libx264','-threads','1',str(path)],check=True,capture_output=True)
    n=imported(r,pid,'video',path.read_bytes(),'source.mp4');original=r.jobs.output;interrupted=[]
    def output(context,index,kind,source,**options):
        value=original(context,index,kind,source,**options)
        if not interrupted:interrupted.append(True);raise ExecutionInterrupted()
        return value
    r.jobs.output=output
    final,_command,receipt=apply_edit(r,pid,n['id'],{'key':'video.extract_frames','positions':[0,500000,1000000],'ticksPerSecond':1000000})
    assert final['task']['job']['status']=='interrupted',final
    assert len(r.projects.read(pid)['nodes'])==1 and len(r.projects.read(pid)['assets'])==1
    job=final['task']['job']
    assert r.commands.submit(request(pid,'job.resume',{'jobId':job['id']},[{'objectType':'job','id':job['id'],'revision':job['revision']}]))['outcome']=='applied'
    completed=wait(r,pid,job['id'],lambda d:d['task']['job']['status'] in {'succeeded','failed'})
    assert completed['task']['job']['status']=='succeeded',completed
    assert len(r.projects.read(pid)['nodes'])==4 and len(completed['task']['job']['outputs'])==3

def test_queued_cancel_has_no_outputs_and_replaying_acceptance_does_not_restart(runtime):
    r=runtime;pid=r.projects.create('编辑取消')['id'];n=imported(r,pid,'image',png(100,80),'source.png')
    operation={'key':'image.transform','rotation':90,'flipHorizontal':False,'flipVertical':False,'rectangle':{'x':0,'y':0,'width':80,'height':100}}
    _,command,receipt=apply_edit(r,pid,n['id'],operation,start=False)
    job=r.projects.read(pid)['jobs'][0]
    assert r.commands.submit(request(pid,'job.cancel',{'jobId':job['id']},[{'objectType':'job','id':job['id'],'revision':job['revision']}]))['outcome']=='applied'
    assert r.projects.read(pid)['jobs'][0]['status']=='cancelled' and len(r.projects.read(pid)['assets'])==1
    assert r.commands.submit(command)==receipt

@pytest.mark.parametrize('extension,codec,rate,channels',[
    ('wav','pcm_s24le',44100,2),('wav','pcm_f32le',48000,1),('flac','flac',44100,2),
    ('mp3','libmp3lame',44100,2),('ogg','libvorbis',44100,2),('ogg','libopus',48000,2),('ogg','libopus',48000,6)])
def test_audio_trim_preserves_format_rate_channels_and_effective_sample_interval(runtime,tmp_path,extension,codec,rate,channels):
    import json
    r=runtime;pid=r.projects.create('音频精度')['id'];path=tmp_path/('source.'+extension)
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i',f'sine=frequency=997:sample_rate={rate}:duration=3',
        '-ac',str(channels),'-c:a',codec,'-threads','1',str(path)],check=True,capture_output=True)
    n=imported(r,pid,'audio',path.read_bytes(),path.name)
    final,_command,_receipt=apply_edit(r,pid,n['id'],{'key':'media.trim','sourceIn':250000,'sourceOut':1750000,'ticksPerSecond':1000000})
    assert final['task']['job']['status']=='succeeded',final
    state=r.projects.read(pid);result=next(v for v in state['resultVersions'] if v['id']==state['nodes'][0]['currentResultVersionId'])
    asset=next(a for a in state['assets'] if a['id']==result['asset']['assetId']);out=r.projects.store.directory(pid)/asset['storageKey']
    assert asset['metadata']['sampleRate']==rate and asset['metadata']['channels']==channels
    assert asset['metadata']['mimeType']==state['assets'][next(i for i,a in enumerate(state['assets']) if a['id']!=asset['id'])]['metadata']['mimeType']
    def decoded(p):return subprocess.run(['ffmpeg','-v','error','-i',str(p),'-f','s32le','-c:a','pcm_s32le','pipe:1'],check=True,capture_output=True).stdout
    body=decoded(out);assert len(body)//(4*channels)==round(rate*1.5)
    assert asset['metadata']['duration']['ticks']/asset['metadata']['duration']['ticksPerSecond']==1.5
    if extension in ('wav','flac'):
        original=decoded(path);start=round(rate*.25)*channels*4
        assert body==original[start:start+len(body)]
        def probe(p):return json.loads(subprocess.run(['ffprobe','-v','error','-show_streams','-of','json',str(p)],check=True,capture_output=True).stdout)['streams'][0]
        assert probe(path)['codec_name']==probe(out)['codec_name']


@pytest.mark.parametrize('extension,codec',[('png','png'),('jpg','mjpeg'),('webp','libwebp')])
def test_images_keep_source_format_alpha_and_normalize_exif(runtime,tmp_path,extension,codec):
    import struct
    r=runtime;pid=r.projects.create('图像格式')['id'];path=tmp_path/('source.'+extension)
    args=['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=1024x1024,format=rgba,colorchannelmixer=aa=0.5','-frames:v','1','-c:v',codec,'-threads','1',str(path)]
    subprocess.run(args,check=True,capture_output=True)
    if extension=='jpg':
        # Orientation 6: browser and processor must both see 80×120 upright pixels.
        exif=b'Exif\0\0II'+struct.pack('<H',42)+struct.pack('<I',8)+struct.pack('<H',1)+struct.pack('<HHI',274,3,1)+struct.pack('<H',6)+b'\0\0'+struct.pack('<I',0)
        raw=path.read_bytes();path.write_bytes(raw[:2]+b'\xff\xe1'+struct.pack('>H',len(exif)+2)+exif+raw[2:])
    n=imported(r,pid,'image',path.read_bytes(),path.name)
    op={'key':'image.transform','rotation':0,'flipHorizontal':True,'flipVertical':False,'rectangle':{'x':10,'y':10,'width':50,'height':70}}
    final,_,_=apply_edit(r,pid,n['id'],op);assert final['task']['job']['status']=='succeeded',final
    state=r.projects.read(pid);result=next(v for v in state['resultVersions'] if v['id']==state['nodes'][0]['currentResultVersionId'])
    asset=next(a for a in state['assets'] if a['id']==result['asset']['assetId']);out=r.projects.store.directory(pid)/asset['storageKey']
    assert asset['metadata']['mimeType']=={'png':'image/png','jpg':'image/jpeg','webp':'image/webp'}[extension]
    assert (asset['metadata']['width'],asset['metadata']['height'])==(50,70)
    pixels=subprocess.run(['ffmpeg','-v','error','-i',str(out),'-f','rawvideo','-pix_fmt','rgba','-threads','1','pipe:1'],check=True,capture_output=True).stdout
    if extension!='jpg':assert set(pixels[3::4])=={128}
    if extension=='jpg':
        # Metadata's normalized direction may no longer invert the newly cropped pixel dimensions.
        assert asset['metadata']['displayAspectRatio']=={'numerator':5,'denominator':7}


def test_cancel_partial_handoff_cleans_only_temporary_files(runtime,tmp_path):
    r=runtime;pid=r.projects.create('取帧取消清理')['id'];path=tmp_path/'source.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=64x48:r=10:d=2','-c:v','libx264','-threads','1',str(path)],check=True,capture_output=True)
    n=imported(r,pid,'video',path.read_bytes(),'source.mp4');original=r.jobs.output
    def output(context,index,kind,source,**options):
        value=original(context,index,kind,source,**options);raise ExecutionInterrupted()
    r.jobs.output=output
    final,_,_=apply_edit(r,pid,n['id'],{'key':'video.extract_frames','positions':[0,1000000],'ticksPerSecond':1000000})
    job=final['task']['job'];assert job['status']=='interrupted'
    assert r.commands.submit(request(pid,'job.cancel',{'jobId':job['id']},[{'objectType':'job','id':job['id'],'revision':job['revision']}]))['outcome']=='applied'
    state=r.projects.read(pid);assert len(state['nodes'])==1 and len(state['assets'])==1
    assert not r.jobs.outputs.recover(state['jobs'][0])
    assert not (r.projects.store.directory(pid)/'staging'/'local-media'/job['id']).exists()
    assert (r.projects.store.directory(pid)/state['assets'][0]['storageKey']).exists()


def test_vfr_tail_and_display_rotation_use_real_frame_timestamps(runtime,tmp_path):
    r=runtime;pid=r.projects.create('VFR方向')['id'];path=tmp_path/'base.mp4';source=tmp_path/'rotated.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=96x64:r=10:d=2',
        '-vf',r'select=not(mod(n\,3))','-fps_mode','vfr','-c:v','libx264','-threads','1',str(path)],check=True,capture_output=True)
    subprocess.run(['ffmpeg','-v','error','-display_rotation:v:0','90','-i',str(path),'-c','copy',str(source)],check=True,capture_output=True)
    n=imported(r,pid,'video',source.read_bytes(),'source.mp4');s=r.projects.read(pid);aid=s['assets'][0]['id']
    timings=r.video_frames.timing(pid,aid);assert timings['positions']==[0,300000,600000,900000,1200000,1500000,1800000]
    final,_,_=apply_edit(r,pid,n['id'],{'key':'video.extract_frames','positions':[1899999],'ticksPerSecond':1000000})
    assert final['task']['job']['status']=='succeeded',final
    assert final['inputSnapshot']['configuration']['operation']['positions']==[1800000]
    state=r.projects.read(pid);out=final['task']['job']['outputs'][0];asset=next(a for a in state['assets'] if a['id']==out['asset']['assetId'])
    assert (asset['metadata']['width'],asset['metadata']['height'])==(64,96)
    def raw(p,extra=()):return subprocess.run(['ffmpeg','-v','error','-i',str(p),*extra,'-frames:v','1','-pix_fmt','rgb24','-threads','1','-f','rawvideo','pipe:1'],check=True,capture_output=True).stdout
    assert raw(r.projects.store.directory(pid)/asset['storageKey'])==raw(source,['-ss','1.8'])


def test_nonzero_video_clock_is_relative_and_trim_preserves_audio_offset(runtime,tmp_path):
    import json
    r=runtime;pid=r.projects.create('非零时钟')['id'];path=tmp_path/'clock.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=96x64:r=10:d=3',
        '-itsoffset','0.2','-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=2.8',
        '-c:v','libx264','-c:a','aac','-threads','1','-output_ts_offset','10',str(path)],check=True,capture_output=True)
    n=imported(r,pid,'video',path.read_bytes(),'clock.mp4');s=r.projects.read(pid);timing=r.video_frames.timing(pid,s['assets'][0]['id'])
    assert 9900000<=timing['sourceOffsetTicks']<=10000000 and timing['positions'][0]<100000
    # Trim relative to the source clock; timestamps and soundtrack retain their relative offset.
    final,_,_=apply_edit(r,pid,n['id'],{'key':'media.trim','sourceIn':0,'sourceOut':2000000,'ticksPerSecond':1000000})
    assert final['task']['job']['status']=='succeeded',final
    state=r.projects.read(pid);asset=next(a for a in state['assets'] if a['id']==final['task']['job']['outputs'][0]['asset']['assetId'])
    streams=json.loads(subprocess.run(['ffprobe','-v','error','-show_streams','-of','json',str(r.projects.store.directory(pid)/asset['storageKey'])],capture_output=True,check=True).stdout)['streams']
    video=next(s for s in streams if s['codec_type']=='video');audio=next(s for s in streams if s['codec_type']=='audio')
    assert float(video['start_time'])<.05 and .15<float(audio['start_time'])-float(video['start_time'])<.25


def test_running_process_cancel_kills_child_and_releases_runner(tmp_path):
    from opendirector_backend.infrastructure.processes import LinuxProcessRunner
    from opendirector_backend.modules.jobs.executors import ExecutionCancelled
    from time import monotonic
    import sys
    runner=LinuxProcessRunner();start=monotonic()
    def check():
        if monotonic()-start>.2:raise ExecutionCancelled()
    try:
        with pytest.raises(ExecutionCancelled):runner.run([sys.executable,'-c','import time;time.sleep(600)'],5,check=check)
        assert monotonic()-start<2 and not runner._children
    finally:runner.shutdown()


def test_webm_trim_keeps_vp9_opus_display_and_duration(runtime,tmp_path):
    r=runtime;pid=r.projects.create('WebM裁剪')['id'];path=tmp_path/'source.webm'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=96x64:r=10:d=3','-f','lavfi','-i','sine=sample_rate=48000:duration=3',
        '-c:v','libvpx-vp9','-c:a','libopus','-threads','1',str(path)],check=True,capture_output=True)
    n=imported(r,pid,'video',path.read_bytes(),'source.webm')
    final,_,_=apply_edit(r,pid,n['id'],{'key':'media.trim','sourceIn':100000,'sourceOut':2100000,'ticksPerSecond':1000000})
    assert final['task']['job']['status']=='succeeded',final
    state=r.projects.read(pid);a=next(a for a in state['assets'] if a['id']==final['task']['job']['outputs'][0]['asset']['assetId'])
    assert a['metadata']['mimeType']=='video/webm' and a['metadata']['hasAudio']
    assert (a['metadata']['width'],a['metadata']['height'])==(96,64)
    assert 1.8<a['metadata']['duration']['ticks']/a['metadata']['duration']['ticksPerSecond']<2.1


def test_local_edits_retain_verified_generation_reference_ancestry(runtime):
    from .test_image_generation import setup,save,transport
    from .test_text_generation import launch
    from .test_references import create,save_text,add,status
    r=runtime;pid,n,model=setup(r);upstream=create(r,pid,'text');save_text(r,pid,upstream['id'],'画面描述')
    ref=add(r,pid,upstream['id'],n['id']);assert save(r,pid,n,model,parts=[{'type':'reference','referenceId':ref['id']}])['outcome']=='applied'
    transport(r,[],[]);generated,_,_=launch(r,pid,n);assert generated['task']['job']['status']=='succeeded'
    assert status(r,pid,ref)['state']=='matched'
    for width in (120,110):
        final,_,_=apply_edit(r,pid,n['id'],{'key':'image.transform','rotation':0,'flipHorizontal':False,'flipVertical':False,
            'rectangle':{'x':0,'y':0,'width':width,'height':100}})
        assert final['task']['job']['status']=='succeeded'
        current=status(r,pid,ref);assert current['state']=='matched' and current['usedInput']['sourceNodeId']==upstream['id']
    save_text(r,pid,upstream['id'],'新描述');assert status(r,pid,ref)['state']=='stale'


def test_extracted_png_uses_display_pixels_for_nonsquare_video_samples(runtime,tmp_path):
    import struct
    r=runtime;pid=r.projects.create('像素宽高比')['id'];path=tmp_path/'source.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=96x64:r=10:d=2','-vf','setsar=2','-c:v','libx264','-threads','1',str(path)],check=True,capture_output=True)
    n=imported(r,pid,'video',path.read_bytes(),'source.mp4');aid=r.projects.read(pid)['assets'][0]['id']
    preview,_=r.video_frames.preview(pid,aid,0);w,h=struct.unpack('!II',preview[16:24]);assert abs(w/h-3)<.03
    final,_,_=apply_edit(r,pid,n['id'],{'key':'video.extract_frames','positions':[0],'ticksPerSecond':1000000});assert final['task']['job']['status']=='succeeded'
    a=next(a for a in r.projects.read(pid)['assets'] if a['id']==final['task']['job']['outputs'][0]['asset']['assetId']);assert (a['metadata']['width'],a['metadata']['height'])==(192,64)
