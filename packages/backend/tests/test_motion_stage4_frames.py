"""4B: real shared Chromium drawing and the application-owned file frame protocol."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from threading import Event,Thread
import time
from uuid import uuid4

import pytest
from PIL import Image
from playwright.sync_api import sync_playwright
from opendirector_contracts import ContractError
from opendirector_backend.infrastructure.motion_frames import DesktopMotionFrames,DesktopFrameSession,atomic_json
from opendirector_backend.modules.jobs.executors import ExecutionFailure,ExecutionCancelled
from .test_motion import runtime,new_node,edit,image_bundle
from .test_motion_stage4_admission import enabled,request

ROOT=Path(__file__).resolve().parents[3]


class Context:
    def __init__(self,r,pid):
        state=r.projects.read(pid);self.snapshot=deepcopy(state['inputSnapshots'][0])
        self.project_id=pid;self.job_id=state['jobs'][0]['id'];self.execution_id=str(uuid4());self.stop=Event()
    def check_stop(self):
        if self.stop.is_set():raise ExecutionCancelled()
    def wait(self,seconds):self.stop.wait(seconds);self.check_stop()


def context(r):
    enabled(r);pid,nid=new_node(r);bundle,_=image_bundle(r,pid)
    bundle['source']=re.sub(r'api.background\("[^"]+"\)','api.background("transparent")',bundle['source'])
    bundle['source']=bundle['source'][:-1]+'api.text("card",0,20,14,"中文","#ffffff");}'
    edit(r,pid,nid,dict(key='save',bundle=bundle))
    out=r.commands.submit(request(r,pid,nid,width=1920,height=1080));assert out['outcome']=='accepted',out
    return Context(r,pid)


def desktop(r):
    value=DesktopMotionFrames(r.assets);value.font=r.motion_frames.font;value.configure(ROOT/'apps/web/dist');return value


def test_real_target_frames_resources_transparency_and_repeatable_seek(runtime):
    r=runtime;ctx=context(r);provider=desktop(r)
    assert provider.available()
    with provider.session(ctx) as session:
        frames={}
        for frame in [0,90,150,239,90]:
            raw=session.frame(frame)
            if frame in frames:assert raw==frames[frame]
            frames[frame]=raw
        image=Image.open(BytesIO(frames[90])).convert('RGBA')
        assert image.size==(1920,1080) and image.getpixel((0,0))[3]==0 and image.getbbox() is not None
        assert frames[0]!=frames[90]
        stats=session.statistics()
        assert stats['frames']==5 and stats['bytes']>0
        assert stats['drawMilliseconds']>0 and stats['pngMilliseconds']>0
        assert stats['frameRoundTripMilliseconds']>=stats['transportAndWaitMilliseconds']
        with pytest.raises(ExecutionFailure,match='MOTION_FRAME_FAILED'):session.frame(240)
    # A failed session releases its instance and resource ownership for the next attempt.
    with pytest.raises(ContractError,match='MOTION_NONDETERMINISTIC'):
        with provider.session(ctx) as session:
            assert session.frame(90)==frames[90]
            raise ContractError('MOTION_NONDETERMINISTIC','调用方的确定性检查失败。')


def test_harmony_file_protocol_uses_shared_renderer_and_cancels_cleanly(runtime,tmp_path):
    if runtime.paths.platform!='harmonyos':pytest.skip('Native file protocol belongs to the Harmony port')
    r=runtime;ctx=context(r);provider=r.motion_frames;root=provider.root
    ready=Event();stop=Event();errors=[]
    def application():
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],chromium_sandbox=False)
                try:
                    page=browser.new_page();page.goto((ROOT/'apps/web/dist/motion-host/index.html').as_uri())
                    atomic_json(root/'host.json',dict(protocol=1,updatedAt=time.time()*1000));ready.set()
                    while not (root/'request.json').exists() and not stop.wait(.01):pass
                    identity=json.loads((root/'request.json').read_text());directory=root/identity['executionId']
                    atomic_json(directory/'claim',{})
                    raw=(directory/'input.json').read_text();value=json.loads(raw);client=DesktopFrameSession(ctx,page,value)
                    client.call('begin')
                    for offset in range(0,len(raw),262144):assert client.call('append',raw[offset:offset+262144])
                    client.call('commit');client.wait('ready',45);atomic_json(directory/'ready.json',identity)
                    while (root/'request.json').exists() and not stop.is_set():
                        path=directory/'next.json'
                        if not path.exists():time.sleep(.01);continue
                        target=json.loads(path.read_text());path.unlink();data=client.frame(target['frame'])
                        (directory/'frame.png').write_bytes(data)
                        atomic_json(directory/'frame.json',{**target,'size':len(data),'pngFingerprint':'sha256:'+sha256(data).hexdigest()})
                    if directory.exists():atomic_json(directory/'released',{})
                finally:browser.close()
        except ExecutionCancelled:
            directory=root/ctx.execution_id
            if directory.exists():atomic_json(directory/'released',{})
        except BaseException as error:errors.append(error);ready.set()
    thread=Thread(target=application,daemon=True);thread.start()
    try:
        assert ready.wait(20) and not errors,errors
        with provider.session(ctx) as session:
            first=session.frame(90);assert Image.open(BytesIO(first)).size==(1920,1080)
            assert session.frame(90)==first
            ctx.stop.set()
            with pytest.raises(ExecutionCancelled):session.frame(120)
        assert not (root/'request.json').exists() and not (root/ctx.execution_id).exists()
    finally:stop.set();thread.join(10)
    assert not thread.is_alive() and not errors,errors


def test_harmony_rejects_stale_execution_ack_and_cleans_its_request(runtime):
    if runtime.paths.platform!='harmonyos':pytest.skip('Native file protocol belongs to the Harmony port')
    r=runtime;ctx=context(r);provider=r.motion_frames;root=provider.root
    atomic_json(root/'host.json',dict(protocol=1,updatedAt=time.time()*1000))
    def stale():
        while not (root/'request.json').exists():time.sleep(.01)
        identity=json.loads((root/'request.json').read_text());identity['executionId']=str(uuid4())
        atomic_json(root/ctx.execution_id/'ready.json',identity)
    thread=Thread(target=stale,daemon=True);thread.start()
    with pytest.raises(ExecutionFailure,match='MOTION_FRAME_IDENTITY'):
        with provider.session(ctx):pass
    thread.join(3)
    assert not (root/'request.json').exists() and not (root/ctx.execution_id).exists()


def test_harmony_host_start_reclaims_only_its_old_execution_directories(runtime):
    if runtime.paths.platform!='harmonyos':pytest.skip('Native file protocol belongs to the Harmony port')
    provider=runtime.motion_frames;root=provider.root;old=root/str(uuid4());old.mkdir()
    atomic_json(old/'released',{});atomic_json(root/'request.json',{'executionId':old.name})
    other=root/'other-application-data';other.mkdir();(other/'keep').write_text('retained')
    provider.configure(None)
    assert not old.exists() and not (root/'request.json').exists() and (other/'keep').read_text()=='retained'


def test_motion_font_is_authenticated_and_bound_to_its_fingerprint(runtime):
    import asyncio
    import httpx
    from opendirector_local.transport import create_app
    r=runtime;app=create_app(r);fingerprint=r.motion_frames.font.fingerprint()
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1') as client:
            path='/api/v1/motion/font?fingerprint='+fingerprint
            assert (await client.get(path)).status_code==401
            client.headers['Authorization']='Bearer '+app.state.host.auth.token
            response=await client.get(path)
            assert response.status_code==200 and 'sha256:'+sha256(response.content).hexdigest()==fingerprint
            changed=await client.get('/api/v1/motion/font?fingerprint=sha256:'+'0'*64)
            assert changed.status_code==400 and changed.json()['code']=='MOTION_FONT_CHANGED'
    asyncio.run(scenario())
