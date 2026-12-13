from copy import deepcopy
from io import BytesIO
from dataclasses import replace
from threading import Event
import json
import subprocess
import pytest
from .test_text_generation import runtime,imported
from .test_timeline_commands import make,get,edit,assert_ok,source
from .test_node_content import request,version,current
from .test_generation_access import wait
from opendirector_backend.modules.timeline.rules import TICKS


def ffmpeg(path,*args):
    subprocess.run(['ffmpeg','-v','error','-y',*args,'-threads','1',str(path)],check=True,capture_output=True,timeout=30)
def render(r,pid,nid,start=True):
    b=get(r,pid,nid);cmd=request(pid,'timeline.render',{'delivery':'video_node','nodeId':nid},b['expectedVersions'])
    if start:r.jobs.start()
    receipt=r.commands.submit(cmd,origin='cli');assert receipt['outcome']=='accepted',receipt
    return cmd,receipt

def finished(r,pid,receipt):
    final=wait(r,pid,receipt['jobIds'][0],lambda d:d['task']['job']['status'] in {'succeeded','failed','interrupted'},timeout=60)
    assert final['task']['job']['status']=='succeeded',json.dumps({'job':final['task']['job'],'adoptions':final.get('adoptions')},ensure_ascii=False)
    state=r.projects.read(pid);a=next(a for a in state['assets'] if a['id']==final['task']['job']['outputs'][0]['asset']['assetId'])
    return final,a,r.projects.store.directory(pid)/a['storageKey']

def frame(path,time):
    raw=subprocess.run(['ffmpeg','-v','error','-ss',str(time),'-i',str(path),'-frames:v','1','-vf','scale=64:36','-f','rawvideo','-pix_fmt','rgb24','pipe:1'],check=True,capture_output=True).stdout
    return raw


def test_real_render_mixed_frames_black_tail_audio_subtitle_reopen_and_history(runtime,tmp_path):
    r=runtime;pid=r.projects.create('真实时间线')['id'];nid=make(r,pid)
    wide=tmp_path/'wide.png';tall=tmp_path/'tall.png';sound=tmp_path/'sound.wav'
    ffmpeg(wide,'-f','lavfi','-i','color=red:s=320x180','-frames:v','1');ffmpeg(tall,'-f','lavfi','-i','color=blue:s=90x180','-frames:v','1')
    ffmpeg(sound,'-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=8','-c:a','pcm_s16le')
    for kind,path in [('image',wide),('image',tall),('audio',sound)]:
        n=imported(r,pid,kind,path.read_bytes(),path.name);n=current(r,pid,n['id']);assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]))
    n=source(r,pid,'尾部字幕 {字} \\N');assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]));cue=get(r,pid,nid)['subtitle']['data']['cues'][0]
    assert_ok(edit(r,pid,nid,{'key':'subtitle.time','clipId':cue['id'],'start':6*TICKS,'end':8*TICKS}))
    cmd,receipt=render(r,pid,nid);final,a,path=finished(r,pid,receipt)
    assert r.commands.submit(cmd)==receipt
    assert a['metadata']['width']==320 and a['metadata']['height']==180
    assert a['metadata']['duration']['ticks']/a['metadata']['duration']['ticksPerSecond']==8
    streams=json.loads(subprocess.run(['ffprobe','-v','error','-show_streams','-of','json',str(path)],capture_output=True,check=True).stdout)['streams']
    assert streams[0]['codec_name']=='h264' and streams[0]['r_frame_rate']=='30/1'
    assert streams[1]['codec_name']=='aac' and streams[1]['sample_rate']=='48000'
    red=frame(path,1);assert sum(red[0::3])>10*sum(red[2::3])
    pillar=frame(path,4);assert max(pillar[:3])<10 and max(pillar[32*3:33*3])>100
    tail=frame(path,7);assert max(tail[:64*3*20])<15 and max(tail)>100
    state=r.projects.read(pid);result=next(v for v in state['resultVersions'] if v['id']==get(r,pid,nid)['node']['currentResultVersionId'])
    assert result['kind']=='rendered' and a['provenance']['sourceKind']=='rendered' and final['adoptions'][0]['outcome']=='adopted'
    detail=r.queries.execute({'contractVersion':1,'projectId':pid,'query':'node.result_detail','payload':{'nodeId':nid,'resultVersionId':result['id']}})
    assert detail['evidenceState']=='recorded' and len(detail['historicalInputs'])==4
    r.projects.close(pid);assert r.projects.read(pid)==state


def test_frozen_inflight_edit_retains_output_without_adopting(runtime,tmp_path):
    r=runtime;pid=r.projects.create('冻结导出')['id'];nid=make(r,pid);n=source(r,pid,'冻结字幕');assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]))
    # Keep this inexpensive while proving pure-subtitle black video.
    ready,release=Event(),Event();profile=r.jobs.executors._profiles['local.timeline']
    def execute(context):ready.set();assert release.wait(15);profile.execute(context)
    r.jobs.executors._profiles['local.timeline']=replace(profile,execute=execute)
    cmd,receipt=render(r,pid,nid)
    try:
        assert ready.wait(10);cue=get(r,pid,nid)['subtitle']['data']['cues'][0]
        assert_ok(edit(r,pid,nid,{'key':'subtitle.edit','clipId':cue['id'],'text':'后续编辑'}))
    finally:release.set()
    final,a,path=finished(r,pid,receipt)
    assert final['adoptions'][0]['outcome']=='retained'
    assert 'CONFIGURATION_CHANGED' in final['adoptions'][0]['reasons']
    assert get(r,pid,nid)['node']['currentResultVersionId'] is None
    assert get(r,pid,nid)['subtitle']['data']['cues'][0]['text']=='后续编辑'
    assert a['metadata']['width']==1920 and max(frame(path,1))>100


def test_empty_and_deleted_inputs_reject_without_task(runtime,tmp_path):
    r=runtime;pid=r.projects.create('预检')['id'];nid=make(r,pid)
    b=get(r,pid,nid);bad=r.commands.submit(request(pid,'timeline.render',{'delivery':'video_node','nodeId':nid},b['expectedVersions']))
    assert bad['error']['code']=='TIMELINE_EMPTY' and not r.projects.read(pid)['jobs']
    n=source(r,pid);assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]));a=r.projects.read(pid)['assets'][0]
    (r.projects.store.directory(pid)/a['storageKey']).unlink()
    b=get(r,pid,nid);bad=r.commands.submit(request(pid,'timeline.render',{'delivery':'video_node','nodeId':nid},b['expectedVersions']))
    assert bad['error']['code']=='ASSET_FILE_MISSING' and not r.projects.read(pid)['jobs']


def test_video_nonzero_origin_native_audio_delay_and_exact_source_trim(runtime,tmp_path):
    import array,math
    r=runtime;pid=r.projects.create('视频同步')['id'];nid=make(r,pid);movie=tmp_path/'offset.mp4'
    ffmpeg(movie,'-f','lavfi','-i','color=green:s=160x90:r=30:d=3','-itsoffset','0.2','-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=2.8','-c:v','libx264','-c:a','aac','-output_ts_offset','10')
    n=imported(r,pid,'video',movie.read_bytes(),'offset.mp4');n=current(r,pid,n['id']);assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]))
    cmd,receipt=render(r,pid,nid);final,a,path=finished(r,pid,receipt)
    assert abs(a['metadata']['duration']['ticks']/a['metadata']['duration']['ticksPerSecond']-3)<.04
    samples=array.array('f',subprocess.run(['ffmpeg','-v','error','-i',str(path),'-vn','-ac','1','-ar','48000','-f','f32le','pipe:1'],capture_output=True,check=True).stdout)
    def rms(start,end):
        values=samples[round(start*48000):round(end*48000)];return math.sqrt(sum(v*v for v in values)/len(values))
    assert rms(.03,.12)<.001 and rms(.4,.8)>.03
    onset=next(i/48000 for i,value in enumerate(samples) if abs(value)>.005)
    assert abs(onset-.2)<1/30
    assert max(frame(path,1))>70


def test_queued_cancel_and_completed_handoff_recovery_are_idempotent(runtime,tmp_path):
    from opendirector_backend.modules.jobs.executors import ExecutionInterrupted
    r=runtime;pid=r.projects.create('渲染恢复')['id'];nid=make(r,pid);path=tmp_path/'small.png';ffmpeg(path,'-f','lavfi','-i','color=yellow:s=160x90','-frames:v','1')
    n=imported(r,pid,'image',path.read_bytes(),'small.png');n=current(r,pid,n['id']);assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]))
    cmd,receipt=render(r,pid,nid,start=False);job=r.projects.read(pid)['jobs'][0]
    assert_ok(r.commands.submit(request(pid,'job.cancel',{'jobId':job['id']},[{'objectType':'job','id':job['id'],'revision':job['revision']}])))
    assert r.projects.read(pid)['jobs'][0]['status']=='cancelled' and r.commands.submit(cmd)==receipt
    original=r.jobs.output;interrupted=[]
    def output(context,index,kind,source,*,check=None):
        if not interrupted:interrupted.append(True);raise ExecutionInterrupted()
        return original(context,index,kind,source,check=check)
    r.jobs.output=output;cmd,receipt=render(r,pid,nid)
    wait(r,pid,receipt['jobIds'][0],lambda d:d['task']['job']['status']=='interrupted')
    # Restart from the verified local file without recreating the render or duplicating history.
    job=next(j for j in r.projects.read(pid)['jobs'] if j['id']==receipt['jobIds'][0])
    assert_ok(r.commands.submit(request(pid,'job.resume',{'jobId':job['id']},[{'objectType':'job','id':job['id'],'revision':job['revision']}])))
    wait(r,pid,job['id'],lambda d:d['task']['job']['status']=='succeeded')
    final,a,path=finished(r,pid,receipt)
    assert len([v for v in r.projects.read(pid)['resultVersions'] if v['nodeId']==nid])==1
    assert r.commands.submit(cmd)==receipt and path.exists()


def test_host_reopens_complete_output_handoff_without_second_render(runtime,tmp_path):
    from opendirector_local.bootstrap import create_runtime
    r=runtime;pid=r.projects.create('交接重开')['id'];nid=make(r,pid);path=tmp_path/'small.png';ffmpeg(path,'-f','lavfi','-i','color=yellow:s=160x90','-frames:v','1')
    n=imported(r,pid,'image',path.read_bytes(),'small.png');n=current(r,pid,n['id']);assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]))
    ready,release=Event(),Event();profile=r.jobs.executors._profiles['local.timeline'];calls=[]
    def execute(context):
        calls.append(context.job_id);profile.execute(context);ready.set();release.wait(15)
    r.jobs.executors._profiles['local.timeline']=replace(profile,execute=execute)
    cmd,receipt=render(r,pid,nid)
    try:assert ready.wait(15);r.jobs.stop()
    finally:release.set()
    r.projects.close_all();other=create_runtime()
    try:
        # No executor invocation is permitted; recovery must only register verified bytes.
        current_profile=other.jobs.executors._profiles['local.timeline']
        def unexpected(_context):raise AssertionError('render repeated')
        other.jobs.executors._profiles['local.timeline']=replace(current_profile,execute=unexpected,resume=unexpected)
        other.jobs.start();wait(other,pid,receipt['jobIds'][0],lambda d:d['task']['job']['status']=='succeeded')
        final,a,path=finished(other,pid,receipt)
        assert len(calls)==1 and len(final['task']['job']['outputs'])==1
        assert len([v for v in other.projects.read(pid)['resultVersions'] if v['nodeId']==nid])==1
        assert other.commands.submit(cmd)==receipt
    finally:other.jobs.stop();other.archives.close();other.processes.shutdown();other.projects.close_all()


def test_transparent_image_blends_with_black_like_browser_preview(runtime,tmp_path):
    from PIL import Image
    r=runtime;pid=r.projects.create('透明图片合成')['id'];nid=make(r,pid);body=BytesIO();Image.new('RGBA',(160,90),(255,0,0,128)).save(body,format='PNG')
    n=imported(r,pid,'image',body.getvalue(),'alpha.png');n=current(r,pid,n['id']);assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]))
    cmd,receipt=render(r,pid,nid);final,a,path=finished(r,pid,receipt);pixels=frame(path,1)
    assert 115<sum(pixels[0::3])/(64*36)<140 and max(pixels[2::3])<15


def test_delete_timeline_keeps_rendered_material_and_frozen_history(runtime,tmp_path):
    r=runtime;pid=r.projects.create('成片归属删除')['id'];nid=make(r,pid);path=tmp_path/'small.png';ffmpeg(path,'-f','lavfi','-i','color=yellow:s=160x90','-frames:v','1')
    n=imported(r,pid,'image',path.read_bytes(),'small.png');n=current(r,pid,n['id']);assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]))
    cmd,receipt=render(r,pid,nid);final,a,path=finished(r,pid,receipt);before=r.projects.read(pid)
    q=r.queries.execute({'contractVersion':1,'projectId':pid,'query':'nodes.delete_preview','payload':{'nodeIds':[nid]}})['impact']
    assert q['canDelete']
    assert_ok(r.commands.submit(request(pid,'nodes.delete',{'nodeIds':[nid],'impactFingerprint':q['impactFingerprint']},q['expectedVersions'])))
    after=r.projects.read(pid);assert not any(n['id']==nid for n in after['nodes'])
    assert a in after['assets'] and before['resultVersions']==after['resultVersions'] and path.exists()
    assert r.queries.execute({'contractVersion':1,'projectId':pid,'query':'job.get','payload':{'jobId':receipt['jobIds'][0]}})['task']['job']['status']=='succeeded'


def test_visual_track_gain_and_mute_reach_real_output_and_frozen_history(runtime,tmp_path):
    import array,math
    r=runtime;pid=r.projects.create('画面轨混音')['id'];nid=make(r,pid);movie=tmp_path/'tone.mp4'
    ffmpeg(movie,'-f','lavfi','-i','color=blue:s=160x90:r=30:d=1','-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=1','-c:v','libx264','-c:a','aac')
    n=imported(r,pid,'video',movie.read_bytes(),'tone.mp4');n=current(r,pid,n['id'])
    assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':n['id']},[version(n)]))
    b=get(r,pid,nid);track=b['document']['data']['visualTrack'];clip=track['clips'][0]
    assert_ok(edit(r,pid,nid,{'key':'volume','clipId':clip['id'],'volume':.5,'muted':False}))
    assert_ok(edit(r,pid,nid,{'key':'volume','trackId':track['id'],'volume':.5,'muted':False}))
    def rms(path):
        raw=subprocess.run(['ffmpeg','-v','error','-i',str(path),'-vn','-ac','1','-ar','48000','-f','f32le','pipe:1'],capture_output=True,check=True).stdout
        values=array.array('f',raw)[12000:36000];return math.sqrt(sum(v*v for v in values)/len(values))
    _,receipt=render(r,pid,nid);final,asset,path=finished(r,pid,receipt)
    assert rms(path)/rms(movie)==pytest.approx(.25,rel=.05)
    assert_ok(edit(r,pid,nid,{'key':'volume','trackId':track['id'],'volume':1,'muted':True}))
    _,receipt=render(r,pid,nid);_,_,silent=finished(r,pid,receipt)
    assert rms(silent)<.00001
    state=r.projects.read(pid)
    frozen=next(v['configuration']['document']['data']['visualTrack'] for v in state['inputSnapshots'] if v['id']==final['task']['job']['inputSnapshotId'])
    assert frozen['volume']==.5 and frozen['muted'] is False
    versions=[v for v in state['documentVersions'] if v['documentId']==b['document']['id']]
    assert any(v['data']['visualTrack'].get('volume')==.5 and not v['data']['visualTrack'].get('muted') for v in versions)


@pytest.mark.parametrize('image_format', ['png', 'jpeg'])
def test_native_video_and_audio_before_black_subtitle_tail(runtime,tmp_path,image_format):
    import array,math
    from .test_agent_media_edit import av_source
    from .test_node_content import png
    r=runtime;pid=r.projects.create('有声视频字幕尾段')['id'];nid=make(r,pid)
    if image_format=='jpeg':
        # Full-range JPEG -> limited-range H.264 changes the decoder format
        # at the concat boundary, so filter-local frame counters restart.
        from PIL import Image
        encoded=BytesIO();Image.new('RGB',(640,360),'navy').save(encoded,format='JPEG');data=encoded.getvalue()
    else:data=png(640,360)
    image=imported(r,pid,'image',data,'source.'+image_format)
    movie=tmp_path/'tagged.mp4'
    ffmpeg(movie,'-f','lavfi','-i','color=blue:s=160x90:r=24:d=3','-f','lavfi','-i','sine=frequency=500:sample_rate=32000:duration=3',
           '-c:v','libx264','-c:a','aac','-pix_fmt','yuv420p','-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709')
    video=imported(r,pid,'video',movie.read_bytes(),movie.name);audio=av_source(r,pid,tmp_path,'audio');text=source(r,pid,'M8-10 本地编排与成片验收')
    for n in [image,video,audio,text]:assert_ok(edit(r,pid,nid,dict(key='add',sourceNodeId=n['id']),[version(current(r,pid,n['id']))]))
    q=get(r,pid,nid);visual=q['document']['data']['visualTrack']['clips'];cue=q['subtitle']['data']['cues'][0]
    assert_ok(edit(r,pid,nid,dict(key='duration',clipId=visual[0]['id'],duration=2*TICKS)))
    assert_ok(edit(r,pid,nid,dict(key='trim',clipId=visual[1]['id'],sourceIn=TICKS//2,sourceOut=2*TICKS)))
    assert_ok(edit(r,pid,nid,dict(key='subtitle.time',clipId=cue['id'],start=7*TICKS//2,end=9*TICKS//2)))
    cmd,receipt=render(r,pid,nid);final,asset,path=finished(r,pid,receipt)
    tail=frame(path,4);assert max(tail[:64*3*20])<15 and max(tail)>80
    before=frame(path,3.3);assert max(before[:64*3*20])>30
    samples=array.array('f',subprocess.run(['ffmpeg','-v','error','-i',str(path),'-vn','-ac','1','-ar','48000','-f','f32le','pipe:1'],capture_output=True,check=True).stdout)
    def rms(start,end):
        values=samples[round(start*48000):round(end*48000)];return math.sqrt(sum(v*v for v in values)/len(values))
    # Native clip starts at 2 s and is only 1.5 s long. A delay longer than
    # the clip must not shift its audio into the subtitle-only black tail.
    assert rms(3.2,3.4)>.01 and rms(3.8,4.3)<.00001
