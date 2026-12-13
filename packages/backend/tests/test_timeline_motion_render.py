"""Real Chromium pixels + FFmpeg composition through the shared timeline Job."""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from io import BytesIO
from threading import Event

from PIL import Image
import pytest
from opendirector_backend.modules.timeline.execution import TimelineExecution
from opendirector_backend.modules.timeline.rules import TICKS
from opendirector_backend.modules.jobs.inputs import snapshot_fingerprint
from .test_motion import runtime,new_node,edit as motion_edit,sample,query,submit
from .test_motion_stage4_frames import desktop
from .test_motion_stage4_outputs import wait,control
from .test_timeline_commands import make,get,edit,assert_ok
from .test_timeline_render import render,finished,frame
from .test_text_generation import imported
from .test_node_content import current,version


@pytest.fixture
def output_runtime(runtime):
    r=runtime;provider=desktop(r)
    r.commands.definitions['timeline.render'].handler.__self__.motion_frames=provider
    r.jobs.executors._profiles['local.timeline']=TimelineExecution(r.projects,r.assets,r.processes,r.video_frames,motion_frames=provider).profile()
    yield r,provider
    r.jobs.stop()


def scene():
    bundle=sample();bundle['scene'].update(width=320,height=180)
    layer=bundle['scene']['layers'][0];layer.update(start=0,sourceIn=0,sourceOut=8*TICKS,sourceDuration=8*TICKS)
    layer['pose'].update(x=0,y=0)
    bundle['source']='export default function motion(api) { api.background("transparent"); api.rect("card",0,0,100,60,0,"#ff0000"); api.tween("card","offsetX",0,80,0,240,"linear"); api.tween("card","opacity",0.5,0.5,0,240,"linear"); }'
    return bundle


def setup(r,*,pictures=True):
    pid,source=new_node(r);rid=motion_edit(r,pid,source,{'key':'save','bundle':scene()})['location']['resultVersionId'];nid=make(r,pid)
    if pictures:
        for color in ('#0000ff','#00ff00'):
            content=BytesIO();Image.new('RGB',(320,180),color).save(content,format='PNG')
            node=current(r,pid,imported(r,pid,'image',content.getvalue(),color[1:]+'.png')['id'])
            assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':node['id']},[version(node)]))
    node=current(r,pid,source);assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':source},[version(node)]))
    clip=get(r,pid,nid)['document']['data']['motionTrack']['clips'][0]
    assert_ok(edit(r,pid,nid,{'key':'trim','clipId':clip['id'],'sourceIn':2*TICKS,'sourceOut':6*TICKS,'start':TICKS}))
    assert_ok(edit(r,pid,nid,{'key':'transform','clipId':clip['id'],'transform':{'x':16.5,'y':8.5,'scale':.5}}))
    return pid,source,nid,rid


def color(path,second,x=12,y=4):
    raw=frame(path,second);return tuple(raw[(y*64+x)*3:(y*64+x)*3+3])


def test_real_transparent_composition_crosses_picture_cut_and_has_one_output(output_runtime):
    r,provider=output_runtime;pid,source,nid,rid=setup(r);before=r.projects.read(pid);seen=[];original=provider.session
    @contextmanager
    def capture(context,source=None):
        with original(context,source=source) as port:
            class Surface:
                def frame(self,n):seen.append(n);return port.frame(n)
            yield Surface()
    provider.session=capture
    cmd,receipt=render(r,pid,nid);final,asset,path=finished(r,pid,receipt)
    assert seen==list(range(60,180)),seen
    assert final['task']['job']['kind']=='timeline_render' and len(final['task']['job']['outputs'])==1
    state=r.projects.read(pid)
    assert len(state['jobs'])==1 and len(state['nodes'])==len(before['nodes'])+1 and len(state['assets'])==len(before['assets'])+1
    assert final['adoptions'][0]['outcome']=='adopted',final['adoptions']
    assert get(r,pid,nid)['node']['currentResultVersionId']==final['adoptions'][0]['resultVersionId']
    snapshot=next(s for s in state['inputSnapshots'] if s['id']==state['jobs'][0]['inputSnapshotId'])
    assert snapshot['configuration']['motionFontFingerprint']==provider.font.fingerprint()
    assert snapshot['inputFingerprint']==snapshot_fingerprint(snapshot)
    assert next(i for i in snapshot['resolvedInputs'] if i['role']=='motion')['sourceTrace']['resultVersionId']==rid
    assert color(path,.5)[2]>230
    red,green,blue=color(path,1.1);assert 105<red<150 and green<20 and 105<blue<150,(red,green,blue)
    red,green,blue=color(path,3.5);assert 105<red<150 and 105<green<150 and blue<20,(red,green,blue)
    red,green,blue=color(path,5.2);assert red<20 and green>230 and blue<20
    assert r.commands.submit(cmd)==receipt
    matches=query(r,pid,'timeline.plan',nodeId=nid)['matchingOutputs']
    assert len(matches)==1 and matches[0]['currentlyAdopted']
    assert matches[0]['jobId']==receipt['jobIds'][0] and matches[0]['resultVersionId']==final['adoptions'][0]['resultVersionId']
    renders=r.commands.definitions['timeline.render'].handler.__self__
    retained=deepcopy(state)
    next(n for n in retained['nodes'] if n['id']==nid)['currentResultVersionId']=None
    assert not renders.matching_outputs(retained,nid)[0]['currentlyAdopted']
    assert retained['jobs']==state['jobs']
    clip=get(r,pid,nid)['document']['data']['motionTrack']['clips'][0]
    assert_ok(edit(r,pid,nid,dict(key='transform',clipId=clip['id'],transform=dict(x=20,y=0,scale=1))))
    assert query(r,pid,'timeline.plan',nodeId=nid)['matchingOutputs']==[]


def test_motion_render_adoption_rechecks_the_frozen_font_and_current_timeline(output_runtime):
    r,provider=output_runtime;pid,source,nid,_=setup(r,pictures=False)
    _,receipt=render(r,pid,nid,start=False)
    state=r.projects.read(pid);snapshot=state['inputSnapshots'][0]
    node=next(n for n in state['nodes'] if n['id']==nid)
    versions,fingerprint=r.jobs.output_consumer._current_basis(state,snapshot,node)
    assert versions==snapshot['adoptionGuard']['configurationVersions']
    assert fingerprint==snapshot['inputFingerprint']
    # The dependency remains part of the comparison; the fix must not merely
    # force adoption whenever a motion render has produced valid bytes.
    class DifferentFont:
        def fingerprint(self):return 'sha256:'+'0'*64
    original_font=provider.font
    provider.font=DifferentFont()
    assert r.jobs.output_consumer._current_basis(state,snapshot,node)[1]!=snapshot['inputFingerprint']
    provider.font=original_font
    clip=get(r,pid,nid)['document']['data']['motionTrack']['clips'][0]
    assert_ok(edit(r,pid,nid,{'key':'move','clipId':clip['id'],'start':2*TICKS}))
    changed=r.projects.read(pid);node=next(n for n in changed['nodes'] if n['id']==nid)
    versions,fingerprint=r.jobs.output_consumer._current_basis(changed,snapshot,node)
    assert versions!=snapshot['adoptionGuard']['configurationVersions']
    assert fingerprint!=snapshot['inputFingerprint']


def test_motion_only_frozen_source_survives_edits_and_registration_recovery(output_runtime):
    r,_=output_runtime;pid,source,nid,rid=setup(r,pictures=False)
    ready,release=Event(),Event();profile=r.jobs.executors._profiles['local.timeline']
    def held(context):
        ready.set()
        while not release.is_set():context.wait(.02)
        profile.execute(context)
    r.jobs.executors._profiles['local.timeline']=replace(profile,execute=held)
    # Start before accepting: boot deliberately holds jobs already present on disk.
    r.jobs.start()
    cmd,receipt=render(r,pid,nid,start=False);snapshot=deepcopy(r.projects.read(pid)['inputSnapshots'][0])
    assert ready.wait(15)
    bundle=scene();bundle['source']=bundle['source'].replace('#ff0000','#00ff00')
    motion_edit(r,pid,source,{'key':'save','bundle':bundle})
    consumer=r.jobs.output_consumer;commit=consumer._commit;calls=[]
    def interruption(context,plan):
        if not calls:calls.append(True);raise OSError('controlled registration interruption')
        return commit(context,plan)
    consumer._commit=interruption;release.set();jid=receipt['jobIds'][0]
    interrupted=wait(r,pid,jid,{'interrupted','failed','succeeded'});assert interrupted['status']=='interrupted',interrupted
    assert interrupted['checkpoint']['recovery']['mode']=='register_outputs'
    control(r,pid,jid,'resume');job=wait(r,pid,jid,{'succeeded','failed'});assert job['status']=='succeeded',job
    final,asset,path=finished(r,pid,receipt)
    assert color(path,1.1)[0]>100 and color(path,1.1)[1]<20
    assert r.projects.read(pid)['inputSnapshots'][0]==snapshot
    assert len(r.projects.read(pid)['jobs'])==1


def test_cancel_stream_drawing_leaves_no_timeline_result_or_child_job(output_runtime):
    r,provider=output_runtime;pid,source,nid,_=setup(r,pictures=False);ready=Event();original=provider.session
    @contextmanager
    def held(context,source=None):
        with original(context,source=source) as port:
            class Surface:
                def frame(self,n):
                    port.frame(n);ready.set()
                    while True:context.wait(.02)
            yield Surface()
    provider.session=held;before=r.projects.read(pid);_,receipt=render(r,pid,nid);jid=receipt['jobIds'][0]
    assert ready.wait(30);control(r,pid,jid,'cancel');job=wait(r,pid,jid,{'cancelled','failed','interrupted'})
    assert job['status']=='cancelled' and not job['outputs']
    after=r.projects.read(pid);assert after['assets']==before['assets'] and len(after['jobs'])==1
    assert get(r,pid,nid)['node']['currentResultVersionId'] is None


def test_vfr_nonzero_pts_native_audio_subtitle_and_motion_tail(output_runtime,tmp_path):
    import array,math,json,subprocess
    from .test_timeline_render import ffmpeg
    from .test_timeline_commands import source as text_source
    r,_=output_runtime;pid,source,nid,_=setup(r,pictures=False);movie=tmp_path/'vfr-offset.mp4'
    bundle=scene();bundle['scene']['layers'][0].update(width=320,height=180)
    bundle['source']=bundle['source'].replace('100,60,0,','320,180,0,')
    motion_edit(r,pid,source,{'key':'save','bundle':bundle})
    clip=get(r,pid,nid)['document']['data']['motionTrack']['clips'][0];node=current(r,pid,source)
    assert_ok(edit(r,pid,nid,{'key':'source.update','clipId':clip['id']},[version(node)]))
    assert_ok(edit(r,pid,nid,{'key':'transform','clipId':clip['id'],'transform':{'x':0,'y':0,'scale':1}}))
    ffmpeg(movie,'-f','lavfi','-i','color=blue:s=320x180:r=30:d=3','-itsoffset','0.2','-f','lavfi','-i',
        'sine=frequency=440:sample_rate=48000:duration=2.8','-vf',"select=if(lt(t\\,1)\\,not(mod(n\\,2))\\,1)",
        '-fps_mode','vfr','-c:v','libx264','-c:a','aac','-output_ts_offset','10')
    packets=json.loads(subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-show_packets','-show_entries','packet=pts_time','-of','json',str(movie)],check=True,capture_output=True).stdout)['packets']
    pts=sorted(float(p['pts_time']) for p in packets);assert pts[0]>=10 and len({round(b-a,4) for a,b in zip(pts,pts[1:])})>1
    node=current(r,pid,imported(r,pid,'video',movie.read_bytes(),movie.name)['id'])
    assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':node['id']},[version(node)]))
    text=text_source(r,pid,'字幕位于动效上方');assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':text['id']},[version(text)]))
    cue=get(r,pid,nid)['subtitle']['data']['cues'][0]
    assert_ok(edit(r,pid,nid,{'key':'subtitle.time','clipId':cue['id'],'start':2*TICKS,'end':5*TICKS}))
    _,receipt=render(r,pid,nid);_,asset,path=finished(r,pid,receipt)
    assert asset['metadata']['duration']['ticks']/asset['metadata']['duration']['ticksPerSecond']==5
    r0,g,b=color(path,1.2);assert 100<r0<155 and g<25 and 100<b<155,(r0,g,b)
    r0,g,b=color(path,3.5);assert r0>100 and g<25 and b<25,(r0,g,b)
    raw=subprocess.run(['ffmpeg','-v','error','-ss','3.5','-i',str(path),'-frames:v','1','-f','rawvideo','-pix_fmt','rgb24','pipe:1'],check=True,capture_output=True).stdout
    # Native-resolution white caption pixels remain above the translucent full-height red motion.
    assert any(min(raw[i:i+3])>180 for i in range(125*320*3,len(raw),3))
    samples=array.array('f',subprocess.run(['ffmpeg','-v','error','-i',str(path),'-vn','-ac','1','-ar','48000','-f','f32le','pipe:1'],check=True,capture_output=True).stdout)
    def rms(a,b):
        values=samples[round(a*48000):round(b*48000)];return math.sqrt(sum(v*v for v in values)/len(values))
    assert rms(.03,.12)<.001 and rms(.4,.8)>.03 and rms(3.5,4)<.001
    onset=next(i/48000 for i,v in enumerate(samples) if abs(v)>.005);assert abs(onset-.2)<1/30


def test_two_motion_sources_freeze_image_and_font_and_preserve_opaque_background(output_runtime):
    from .test_motion import image_bundle
    r,provider=output_runtime;pid,source=new_node(r);bundle,dependency=image_bundle(r,pid)
    bundle['scene'].update(width=320,height=180)
    bundle['source']=bundle['source'][:-1]+'api.text("card",0,20,14,"中文","#ffffff");}'
    motion_edit(r,pid,source,{'key':'save','bundle':bundle})
    source2=submit(r,pid,'node.create',{'kind':'motion','position':{'x':400,'y':0}})['location']['nodeId']
    opaque=scene();opaque['source']=opaque['source'].replace('transparent','#000000')
    motion_edit(r,pid,source2,{'key':'save','bundle':opaque});nid=make(r,pid)
    stream=BytesIO();Image.new('RGB',(320,180),'blue').save(stream,format='PNG')
    image=current(r,pid,imported(r,pid,'image',stream.getvalue(),'blue.png')['id'])
    assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':image['id']},[version(image)]))
    for index,identity in enumerate([source,source2]):
        node=current(r,pid,identity);assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':identity},[version(node)]))
        clip=get(r,pid,nid)['document']['data']['motionTrack']['clips'][-1];source_in=3*TICKS if index==0 else 0
        assert_ok(edit(r,pid,nid,{'key':'trim','clipId':clip['id'],'sourceIn':source_in,'sourceOut':source_in+TICKS//2,'start':index*TICKS}))
    sources=[];original=provider.session
    @contextmanager
    def capture(context,source=None):
        sources.append(source['assetId'])
        with original(context,source=source) as port:yield port
    provider.session=capture;_,receipt=render(r,pid,nid);_,_,path=finished(r,pid,receipt)
    snapshot=r.projects.read(pid)['inputSnapshots'][0]
    assert {x['asset']['assetId'] for x in snapshot['resolvedInputs'] if x['role']=='motion.resource'}=={dependency['id']}
    assert len(sources)==2 and len(set(sources))==2
    assert color(path,.8,x=60,y=2)[2]>230 # transparent gap keeps the picture
    assert max(color(path,1.2,x=60,y=2))<20 # authored black is opaque, never keyed away
