"""Retained projects, torn upload, real native deadlines and first-ready handoff."""

from tests.support.artifacts import artifact_directory
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from uuid import uuid4
import httpx
import pytest
from opendirector_connection.discovery import discovery_path,read_private_json
from opendirector_local.harmony import create_host_runtime,HarmonyApplicationPaths,HarmonyHostPlatform
from opendirector_local.platform import WorkspaceState
from tests.integration.test_harmony_media_4a import fixture_bundle
ROOT=Path(__file__).resolve().parents[2]

@pytest.fixture(scope='module')
def driver(tmp_path_factory):
    out=tmp_path_factory.mktemp('startup-native')/'driver'
    subprocess.run(['g++','-std=c++17','-pthread','-I',str(ROOT/'apps/harmony/entry/src/main/cpp'),str(ROOT/'tests/fixtures/harmony/native-tests/host_liveness_integration.cpp'),str(ROOT/'apps/harmony/entry/src/main/cpp/host_supervisor.cpp'),str(ROOT/'apps/harmony/entry/src/main/cpp/probe_runner.cpp'),'-o',str(out)],check=True)
    return out

class Application:
    def __init__(self,tmp,driver,mode):
        self.tmp=tmp;self.driver=driver;self.mode=mode;app=tmp/'app';app.mkdir();self.app=app
        fixture_bundle(tmp).rename(app/'media');(app/'project-page').mkdir()
        # Controlled stage fixtures explicitly use the archived development entry.
        # The production entry and native supervisor are covered by 5A tests.
        shutil.copyfile(ROOT/'tests/fixtures/harmony/runtime_stage_host.py',app/'runtime_host.py')
        self.files=tmp/'files';self.files.mkdir();self.cache=tmp/'cache';self.cache.mkdir()
        r=create_host_runtime(self.files,self.cache,validation_faults=True,media_bundle=app/'media')
        try:
            f=r.media_validation.fixture();self.pid=f['projectId'];self.image=next(i for i in f['items'] if i['name']=='image.png')['assetId']
            def command(name,payload,versions=()):
                result=r.commands.submit(dict(contractVersion=1,projectId=self.pid,operationId=str(uuid4()),command=name,payload=payload,expectedVersions=list(versions)))
                assert result['outcome']=='applied',result;return result
            nid=command('node.create',dict(kind='text',title='保留的创作简报',position=dict(x=0,y=0)))['location']['nodeId']
            command('node.save_text',dict(nodeId=nid,text='关闭重开仍保留的正文 🎬',format='plain',baseResultVersionId=None,baseSelectionRevision=0,importToken=None),[dict(objectType='node',id=nid,revision=1)])
            state=r.projects.read(self.pid);rv=next(n for n in state['nodes'] if n['id']==nid)['currentResultVersionId'];self.text=next(v for v in state['resultVersions'] if v['id']==rv)['asset']['assetId']
            self.ids=[self.pid]+[r.projects.create('历史项目 '+str(i))['id'] for i in range(5)]
            self.partial_pid=min(self.ids);upload=r.assets.start_file_upload(self.partial_pid,'tone.mp3');upload.write(b'unfinished mp3 upload');upload.handle.close();self.partial=upload.path
            WorkspaceState(r.paths.application_paths(),HarmonyHostPlatform()).save(dict(formatVersion=1,projectIds=sorted(self.ids),lastProjectId=self.pid,recentProjectIds=[self.pid]))
        finally:r.agent_engine.close();r.jobs.stop();r.projects.close_all();r.processes.shutdown()
        self.entry=app/'entry.py';self.entry.write_text('''import tests
import runpy,sys,time,threading,json
from pathlib import Path
app=Path(__file__).parent
mode='''+repr(mode)+'''
first=not (app/'booted').exists()
(app/'booted').write_text('retained')
if mode=='cold' and first:
 print('OPENDIRECTOR_HOST_PHASE initializing '+json.dumps(dict(phase='initializing',step='controlled-cold-initialization')),flush=True)
 time.sleep(17)
import opendirector_local.harmony as h
import opendirector_local.host as host
create=h.create_host_runtime

def factory(*args,**kwargs):
 r=create(*args,**kwargs);recover=r.assets.recover;pending=[True]
 def retained(pid,*a,**kw):
  if pending[0] and first and mode in ('cold','stop'):
   pending[0]=False
   (app/'recovering').write_text(pid)
   time.sleep(14 if mode=='cold' else 3)
  return recover(pid,*a,**kw)
 r.assets.recover=retained
 return r
h.create_host_runtime=factory
original=host.run_host
if mode=='lost-ready':
 def run(*a,**kw):
  installed=kw.get('on_controller')
  def controller(c):
   if installed:installed(c)
   def dropped():
    entered=threading.Event()
    def slow_stats():
     with c.jobs._lock:entered.set();time.sleep(5)
    threading.Thread(target=slow_stats,daemon=True).start();entered.wait(3)
   c.ready_callback=dropped
  kw['on_controller']=controller
  return original(*a,**kw)
 host.run_host=run
runpy.run_path(str(app/'runtime_host.py'),run_name='__main__')
''')
        self.events=[];self.proc=None

    def start(self):
        self.status=self.tmp/'native.json';self.stopfile=self.tmp/'stop';self.stopfile.unlink(missing_ok=True);self.status.unlink(missing_ok=True)
        self.log=(self.tmp/'native.log').open('ab')
        env={**os.environ,'PYTHONPATH':':'.join(str(ROOT/p) for p in ['','apps/local/src','packages/backend/src','packages/connection/src','packages/contracts/src'])}
        self.proc=subprocess.Popen([str(self.driver),sys.executable,str(self.entry),str(self.files),json.dumps(dict(cacheDir=str(self.cache),sdkApiVersion=26)),str(self.status),str(self.stopfile)],env=env,stdout=self.log,stderr=self.log)

    def read(self):
        result=json.loads(self.status.read_text()) if self.status.exists() else dict(state='starting')
        key=(result.get('state'),result.get('startupPhase'),(result.get('startup') or {}).get('step'))
        if not self.events or self.events[-1]['key']!=key:self.events.append(dict(key=key,at=time.time(),value=result))
        return result

    def wait(self,predicate,timeout=60):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            value=self.read()
            if predicate(value):return value
            assert value['state']!='failed',value
            time.sleep(.05)
        raise AssertionError(self.read())

    def client(self):
        record=read_private_json(discovery_path(HarmonyApplicationPaths(self.files,self.cache).application_paths()))
        return httpx.Client(base_url=record['url'],headers={'Authorization':'Bearer '+record['token']},trust_env=False,timeout=5)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.stopfile.write_text('stop')
            try:self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:self.proc.kill();self.proc.wait();raise
        if hasattr(self,'log'):self.log.close()

    def verify(self):
        with self.client() as c:
            status=c.get('/api/v1/host/status').json();assert status['state']=='ready'
            assert self.pid in status['openProjects']
            assert set(self.ids)<={p['id'] for p in c.get('/api/v1/projects').json()['projects']}
            # Idle projects are restored on demand under the current loading policy.
            for pid in self.ids:
                response=c.post('/api/v1/query',json=dict(contractVersion=1,projectId=pid,query='project.snapshot',payload={}))
                assert response.status_code==200,response.text
                assert response.json()['state']['project']['id']==pid
            status=c.get('/api/v1/host/status').json()
            assert any(i['code']=='INCOMPLETE_UPLOAD' and i['projectId']==self.partial_pid for i in status['issues'])
            assert c.get(f'/api/v1/projects/{self.pid}/assets/{self.text}/content').content=='关闭重开仍保留的正文 🎬'.encode()
            assert c.get(f'/api/v1/projects/{self.pid}/assets/{self.image}/content').content.startswith(b'\x89PNG')
            assert self.partial.read_bytes()==b'unfinished mp3 upload'


def test_retained_six_projects_and_incomplete_upload_cross_old_30_seconds_then_restart(tmp_path,driver):
    app=Application(tmp_path,driver,'cold')
    try:
        app.start();ready=app.wait(lambda s:s['state']=='ready',timeout=65)
        assert ready['startupElapsedMs']>=31000 and ready['liveness']['state']=='ready'
        app.verify();app.stop();app.start();app.wait(lambda s:s['state']=='ready');app.verify()
        (artifact_directory('harmony-4b-startup-fix')/'cold-restart-observation.json').write_text(json.dumps(dict(scope='development-host-real-native-retained-startup',deviceExecuted=False,events=app.events,originalDeadlineMs=30000,retainedProjects=6,incompleteUploadPreserved=True,textAndPngReadable=True),ensure_ascii=False,indent=2)+'\n')
    finally:app.stop()


def test_first_ready_without_transition_callback_or_statistics(tmp_path,driver):
    app=Application(tmp_path,driver,'lost-ready')
    try:
        app.start();ready=app.wait(lambda s:s['state']=='ready')
        assert ready['liveness']['state']=='ready'
        # Full statistics are deliberately blocked; real HTTP identity proves ready.
        assert ready['status']['state']=='starting'
        from opendirector_local.harmony_connection import project_link
        start=time.monotonic();link=project_link(app.files,app.cache)
        assert link['instanceId']==ready['liveness']['instanceId'] and time.monotonic()-start<2
        app.verify()
    finally:app.stop()


def test_stop_during_project_recovery_then_restart(tmp_path,driver):
    app=Application(tmp_path,driver,'stop')
    try:
        app.start();app.wait(lambda s:s.get('startupPhase')=='recovering' and (app.app/'recovering').exists())
        app.stop();assert app.read()['state']=='stopped' and not app.read()['code']
        app.start();app.wait(lambda s:s['state']=='ready');app.verify()
    finally:app.stop()
