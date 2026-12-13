"""Original M5/M6 UI scenarios through the actual production Harmony entry.

The development launcher redirects TaskHost to runtime_host.py and injects Linux
FFmpeg at the native executable boundary. All UI, HTTP, commands, Job execution,
files and assertions are original. No product test switches or cloud calls.
"""

from tests.support.artifacts import artifact_directory
import inspect
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest
from opendirector_cli.client import LocalClient
from opendirector_connection.discovery import discovery_path,read_private_json,verified_instance
from opendirector_local.harmony_paths import HarmonyApplicationPaths
import opendirector_cli.client as cli_module
import opendirector_local.bootstrap as bootstrap_module
import opendirector_connection.control as control_module
import opendirector_connection.discovery as discovery_module
from tests.integration.test_task_closure import TaskHost
from tests.e2e import test_local_media_edit as media
from tests.e2e import test_timeline_editor as editor
from tests.e2e import test_timeline_follow_export as exports
from tests.e2e import test_timeline_clip_details as details
from tests.e2e import test_timeline_editor_six as editing
from tests.e2e import test_timeline_audio_tracks as tracks
from tests.e2e import test_timeline_editor_refresh as layout
from tests.e2e import test_timeline_canvas as canvas
from tests.e2e import test_timeline_ui as ui
from tests.e2e import test_timeline_selection as selection
from tests.e2e import test_timeline_playback as playback
from tests.e2e import test_timeline_preparation as preparation
from tests.e2e import test_timeline_live_mix as mix
from tests.integration.test_harmony_playback_4d_mix_browser import GAIN_PROBE,VIDEO_PROBE
from playwright.sync_api import sync_playwright,expect
from tests.e2e.test_node_toolbar import imported
from tests.e2e.test_node_content import command
from tests.e2e.test_timeline_editor import edit,read

ROOT=Path(__file__).resolve().parents[2]
MODULES=[media,editor,exports,details,editing,tracks,layout,canvas,ui,selection,playback,preparation,mix]
SCENARIOS=[f for module in MODULES for name,f in vars(module).items() if name.startswith('test_') and inspect.isfunction(f)
           and f.__module__==module.__name__ and name!='test_failed_image_edit_keeps_selection_for_retry_and_assistant_layout'
           and 'failure' not in inspect.signature(f).parameters]

@pytest.fixture
def production_entry(monkeypatch):
    original_run=subprocess.run
    original_runtime=bootstrap_module.create_runtime
    def batch_runtime(*args,**kwargs):
        paths=discovery_module.application_paths()
        kwargs.setdefault("paths",HarmonyApplicationPaths(paths.data.parent,paths.cache.parent))
        return original_runtime(*args,**kwargs)
    monkeypatch.setattr(bootstrap_module,"create_runtime",batch_runtime)
    class ProductionTaskHost(TaskHost):
        def start(self):
            files=self.directory/'files';cache=self.directory/'cache';files.mkdir(exist_ok=True);cache.mkdir(exist_ok=True)
            app=self.directory/'app';app.mkdir(exist_ok=True)
            shutil.copyfile(ROOT/'apps/harmony/python/runtime_host.py',app/'runtime_host.py')
            if not (app/'workbench').exists():shutil.copytree(ROOT/'apps/web/dist',app/'workbench')
            (app/'media/bin').mkdir(parents=True,exist_ok=True);(app/'media/fonts').mkdir(exist_ok=True)
            for name in ['ffmpeg','ffprobe']:
                target=app/'media/bin'/name
                if not target.exists():target.symlink_to(shutil.which(name))
            font=app/'media/fonts/NotoSansCJKsc-Regular.otf'
            if not font.exists():font.symlink_to(ROOT/'apps/harmony/media/payload/fonts/NotoSansCJKsc-Regular.otf')
            self.paths=HarmonyApplicationPaths(files,cache).application_paths()
            for module in [discovery_module,control_module,cli_module]:monkeypatch.setattr(module,'application_paths',lambda:self.paths)
            environment=dict(os.environ,PYTHONPATH=':'.join(str(ROOT/p) for p in ['apps/local/src','packages/backend/src','packages/connection/src','packages/contracts/src']))
            self.process=subprocess.Popen([sys.executable,'-u',str(app/'runtime_host.py'),str(files)],stdin=subprocess.PIPE,stdout=self.log,stderr=self.log,text=True,env=environment)
            self.process.stdin.write(json.dumps(dict(cacheDir=str(cache),sdkApiVersion=26))+'\n');self.process.stdin.flush()
            deadline=time.monotonic()+45
            while time.monotonic()<deadline:
                assert self.process.poll() is None,(self.directory/'host.log').read_text()
                try:
                    record=read_private_json(discovery_path(self.paths));value=verified_instance(record)
                    if value['state']=='ready':return LocalClient(record['url'],token=record['token'],timeout=20)
                except Exception:pass
                time.sleep(.05)
            raise AssertionError((self.directory/'host.log').read_text())
        def stop(self):
            try:super().stop()
            finally:
                if self.process and self.process.stdin:self.process.stdin.close()
    for module in MODULES:monkeypatch.setattr(module,'TaskHost',ProductionTaskHost)
    def run(command,*args,**kwargs):
        if isinstance(command,list) and command[1:3]==['-m','opendirector_cli']:
            paths=discovery_module.application_paths()
            command=[command[0],str(ROOT/'tests/fixtures/harmony/workbench_cli.py'),*command[3:]]
            # The shared CLI runs against the same owned private host directories.
            files=paths.data.parent
            kwargs['env']=dict(kwargs.get('env',os.environ),OPENDIRECTOR_TEST_FILES_DIR=str(files),OPENDIRECTOR_TEST_CACHE_DIR=str(paths.cache.parent))
        return original_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)

@pytest.mark.parametrize('scenario',SCENARIOS,ids=lambda f:f.__name__)
def test_original_media_workflow_on_production_entry(scenario,production_entry,tmp_path):
    scenario(tmp_path)

@pytest.mark.parametrize('failure',['missing','timeout'])
def test_original_media_failure_on_production_entry(failure,production_entry,tmp_path):
    playback.test_video_load_failure_stops_clock_and_notifies_instead_of_skipping_clip(tmp_path,failure)


@pytest.mark.parametrize('container',['mp4','webm'])
def test_actual_native_sound_overlaps_bgm_and_voice_in_original_editor(container,production_entry,tmp_path):
    host=media.TaskHost(tmp_path/'host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId']
        movie=tmp_path/('native.'+container)
        video_codec=['-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac'] if container=='mp4' else ['-c:v','libvpx','-c:a','libopus']
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=160x90:r=30:d=18','-f','lavfi','-i','sine=frequency=220:duration=18',*video_codec,'-threads','1',str(movie)],check=True,timeout=45)
        video=imported(client,pid,'video',movie.read_bytes(),movie.name,0,0)
        sounds=[]
        for frequency,name in [(440,'bgm'),(880,'voice')]:
            path=tmp_path/(name+'.wav')
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i',f'sine=frequency={frequency}:duration=18','-ar','48000',str(path)],check=True,timeout=30)
            sounds.append(imported(client,pid,'audio',path.read_bytes(),path.name,0,350))
        nid=command(client,pid,'timeline.create',dict(position=dict(x=600,y=0)),[])['location']['nodeId']
        for source in [video,sounds[0]]:edit(client,pid,nid,dict(key='add',sourceNodeId=source))
        edit(client,pid,nid,dict(key='track.add'))
        track=read(client,pid,nid)['document']['data']['audioTracks'][1]['id']
        edit(client,pid,nid,dict(key='add',sourceNodeId=sounds[1],trackId=track))
        document=read(client,pid,nid)['document']['data']
        video_asset=document['visualTrack']['clips'][0]['asset']['assetId']
        sound_assets=[row['clips'][0]['asset']['assetId'] for row in document['audioTracks']]
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            context=browser.new_context(viewport=dict(width=1600,height=1000));context.add_init_script(GAIN_PROBE)
            page=context.new_page()
            from opendirector_connection.discovery import discover,request_json
            page.goto(request_json(discover(),'/api/v1/host/bootstrap',dict(contractVersion=1))['url'])
            expect(page.locator('.project-sync-status')).to_have_text('已同步')
            choice=page.get_by_role('region',name='选择创作起点',exact=True)
            if choice.count():choice.get_by_role('button',name='从画布开始').click()
            page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click()
            dialog=page.get_by_role('dialog',name='时间线编辑器');player=dialog.get_by_test_id('timeline-player')
            player.get_by_role('slider',name='时间线监听音量',exact=True).fill('1')
            player.get_by_role('button',name='播放时间线',exact=True).click()
            page.wait_for_function('Number(document.querySelector("[aria-label=时间线播放进度]").value)/35280000>1.5')
            page.evaluate(VIDEO_PROBE,video_asset)
            assert player.locator(f'audio[data-asset-id="{video_asset}"]').count()==0
            # Observe actual decoded graph signals concurrently, before device output.
            page.evaluate("""ids=>{window.signalProbes=ids.map(id=>{const row=mixNodes[id],node=row.gain.context.createAnalyser();row.gain.connect(node);return {id,row,node}})}""",[video_asset,*sound_assets])
            def levels():
                return page.evaluate("""()=>signalProbes.map(({id,row,node})=>{const data=new Float32Array(node.fftSize);node.getFloatTimeDomainData(data);return {id,playing:!row.element.paused,level:Math.sqrt(data.reduce((sum,v)=>sum+v*v,0)/data.length)}})""")
            from tests.integration.test_task_closure import eventually
            observed=eventually(levels,lambda values:all(row['playing'] and row['level']>.005 for row in values))
            player.get_by_role('button',name='时间线静音',exact=True).click()
            eventually(levels,lambda values:all(row['level']<.00001 for row in values))
            player.get_by_role('button',name='取消时间线静音',exact=True).click()
            eventually(levels,lambda values:all(row['level']>.005 for row in values))
            for volume in ['0','1']:
                player.get_by_role('slider',name='时间线监听音量',exact=True).fill(volume)
                eventually(levels,lambda values:all(row['level']<.00001 if volume=='0' else row['level']>.005 for row in values))
            assert page.evaluate('mixVideoEvents')==[]
            player.get_by_role('button',name='暂停时间线',exact=True).click()
            assert player.locator('video,audio').evaluate_all('nodes=>nodes.every(e=>e.paused)')
            player.get_by_role('slider',name='时间线播放进度').fill(str(3*35280000))
            player.get_by_role('button',name='播放时间线',exact=True).click()
            eventually(levels,lambda values:all(row['playing'] and row['level']>.005 for row in values))
            expect(player.locator('.timeline-audio-error,.timeline-playback-error')).to_have_count(0)
            resources=player.locator('video,audio').element_handles()
            dialog.get_by_role('button',name='关闭时间线编辑器',exact=True).click()
            assert all(element.evaluate('e=>e.paused&&!e.getAttribute("src")') for element in resources)
            (artifact_directory('harmony-5d')/('overlap-'+container+'.json')).write_text(json.dumps(dict(container=container,passed=True,graphSignals=observed,acousticDeviceMeasurement=False),indent=2)+'\n')
            browser.close()
    finally:host.stop()
