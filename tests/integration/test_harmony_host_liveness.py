"""Slow scheduler statistics must not stall the HTTP loop or host heartbeat."""

from tests.support.artifacts import artifact_directory
import asyncio
from copy import deepcopy
import time
from threading import Event,Thread
from uuid import uuid4
import httpx
import pytest
from opendirector_contracts import ContractError
from opendirector_connection.discovery import verified_instance
from opendirector_local.host_transport import create_host_app
from opendirector_local.lifecycle import HostLifecycle
from tests.integration.test_harmony_media_4a import media_runtime


def test_slow_scheduler_status_does_not_block_http_loop_or_admission(media_runtime):
    r=media_runtime;controller=HostLifecycle(r,url='http://127.0.0.1:8765')
    app=create_host_app(r,controller=controller,restore=False)
    entered=Event();release=Event()
    def hold():
        with r.jobs._lock:entered.set();release.wait(3)
    thread=Thread(target=hold);thread.start();assert entered.wait(3)
    # Finite release makes the unfixed implementation fail instead of hanging pytest.
    timer=Thread(target=lambda:(time.sleep(.8),release.set()));timer.start()
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url=controller.url,headers={'Authorization':'Bearer '+controller.auth.token}) as client:
            start=time.monotonic();detail=asyncio.create_task(client.get('/api/v1/host/status'))
            await asyncio.sleep(.05)
            health=await client.get('/api/v1/health')
            assert health.status_code==200
            assert time.monotonic()-start<.4,'Business statistics blocked HTTP event loop'
            # Even a detailed worker waiting for stats cannot hold admission/lifecycle locks.
            response=await client.get('/api/v1/validation/media-4b-codecs')
            assert response.status_code==200 and not detail.done()
            release.set();assert (await detail).json()['state']=='ready'
    try:asyncio.run(scenario())
    finally:release.set();thread.join(3);timer.join(3)


def test_authenticated_liveness_bypasses_business_stats_and_checks_fresh_challenge(media_runtime,monkeypatch):
    from opendirector_local.harmony_liveness import verified_liveness
    import opendirector_local.harmony_liveness as live
    r=media_runtime;c=HostLifecycle(r,url='http://127.0.0.1:8765');app=create_host_app(r,controller=c,restore=False)
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url=c.url) as client:
            challenge=str(uuid4());url='/api/v1/host/liveness?challenge='+challenge
            assert (await client.get(url)).status_code==401
            headers={'Authorization':'Bearer '+c.auth.token}
            value=(await client.get(url,headers=headers)).json()
            assert value['challenge']==challenge and value['instanceId']==c.instance_id
            assert (await client.get('/api/v1/host/liveness?challenge=not-a-uuid',headers=headers)).status_code==400
            return value
    value=asyncio.run(scenario());record=dict(instanceId=c.instance_id,dataKey=c.data_key)
    def response(_record,path):return c.liveness(path.split('challenge=')[1])
    monkeypatch.setattr(live,'request_json',response);assert verified_liveness(record)['state']=='ready'
    for key in ['instanceId','dataKey','challenge']:
        def replay(_record,path,key=key):
            result=response(_record,path);result[key]='f'*24 if key=='dataKey' else str(uuid4());return result
        monkeypatch.setattr(live,'request_json',replay)
        with pytest.raises(ContractError,match='INSTANCE_MISMATCH'):verified_liveness(record)
    monkeypatch.setattr(live,'request_json',lambda *_:value)
    with pytest.raises(ContractError,match='INSTANCE_MISMATCH'):verified_liveness(record)


@pytest.mark.parametrize('legacy',[True,False],ids=['prior-heartbeat-reproduces-timeout','fixed-heartbeat-keeps-host-alive'])
def test_real_native_host_slow_mp3_import(tmp_path,legacy):
    """Actual 10 s native watchdog + real HTTP + a 12 s scheduler-lock contention."""
    import json,os,shutil,subprocess,sys
    from pathlib import Path
    from opendirector_local.harmony import HarmonyApplicationPaths
    from opendirector_connection.discovery import discovery_path,read_private_json
    from tests.integration.test_harmony_media_4a import fixture_bundle
    root=Path(__file__).resolve().parents[2];app=tmp_path/'app';app.mkdir();bundle=fixture_bundle(tmp_path);bundle.rename(app/'media')
    # The only legacy input is the prior monitor source, retained as a regression
    # fixture. Both runs execute the current formal import and transport services.
    monitor=root/'tests/fixtures/harmony/runtime_host_013.py' if legacy else root/'tests/fixtures/harmony/runtime_stage_host.py'
    shutil.copyfile(monitor,app/'runtime_host.py');(app/'project-page').mkdir()
    entry=app/'entry.py';marker=tmp_path/'slow-probe-entered'
    entry.write_text('''import runpy,sys,time
import tests  # opt in to the stage-only diagnostic composition
from pathlib import Path
import opendirector_local.harmony as h
original=h.create_host_runtime

def create(*a,**kw):
 r=original(*a,**kw);describe=r.assets.probe.describe;pending=[True]
 def probe(path,kind,size,**options):
  if kind=='audio' and pending[0]:
   pending[0]=False
   with r.jobs._lock:
    Path('''+repr(str(marker))+''').write_text('tone.mp3 upload probe')
    time.sleep(12)
  return describe(path,kind,size,**options)
 r.assets.probe.describe=probe
 return r
h.create_host_runtime=create
runpy.run_path(str(Path(__file__).with_name('runtime_host.py')),run_name='__main__')
''')
    binary=tmp_path/'native-supervisor'
    subprocess.run(['g++','-std=c++17','-pthread','-I',str(root/'apps/harmony/entry/src/main/cpp'),str(root/'tests/fixtures/harmony/native-tests/host_liveness_integration.cpp'),str(root/'apps/harmony/entry/src/main/cpp/host_supervisor.cpp'),str(root/'apps/harmony/entry/src/main/cpp/probe_runner.cpp'),'-o',str(binary)],check=True)
    files=tmp_path/'files';files.mkdir();cache=tmp_path/'cache';cache.mkdir();status=tmp_path/'native.json';stop=tmp_path/'stop'
    env={**os.environ,'PYTHONPATH':':'.join(str(root/x) for x in ['','apps/local/src','packages/backend/src','packages/connection/src','packages/contracts/src'])}
    proc=subprocess.Popen([str(binary),sys.executable,str(entry),str(files),json.dumps(dict(cacheDir=str(cache),sdkApiVersion=26)),str(status),str(stop)],env=env)
    def read():return json.loads(status.read_text()) if status.exists() else {'state':'starting'}
    def wait(predicate,timeout=40):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            value=read()
            if predicate(value):return value
            time.sleep(.05)
        raise AssertionError(read())
    try:
        wait(lambda v:v['state']=='ready')
        record=read_private_json(discovery_path(HarmonyApplicationPaths(files,cache).application_paths()))
        with httpx.Client(base_url=record['url'],headers={'Authorization':'Bearer '+record['token']},timeout=3,trust_env=False) as client:
            start=client.post('/api/v1/validation/media-4b-codecs/start',json=dict(contractVersion=1,requestId=str(uuid4())));assert start.status_code==200,start.text
            wait(lambda _:marker.exists())
            started=time.monotonic()
            if legacy:
                value=wait(lambda v:v.get('code')=='HOST_HEARTBEAT_TIMEOUT',timeout=18)
                assert value['state']=='failed'
            else:
                from opendirector_local.harmony_liveness import verified_liveness
                while time.monotonic()-started<12.5:
                    assert verified_liveness(record)['state']=='ready'
                    assert read()['state']=='ready' and read()['running']
                    time.sleep(.3)
                value=client.get('/api/v1/validation/media-4b-codecs').json()
                assert value['report']['status']=='running' and len(value['report']['checks'])>=3
                client.post('/api/v1/validation/media-4b-codecs/stop',json=dict(contractVersion=1,requestId=value['report']['requestId']))
                wait(lambda _:client.get('/api/v1/validation/media-4b-codecs').json()['report']['status']=='stopped',10)
                assert read()['state']=='ready'
        result=dict(legacyMonitor=legacy,blockedProbeSeconds=12,nativeHeartbeatTimeoutMs=10000,observation=read(),scope='development-host-native-supervisor-with-real-media-import',deviceExecuted=False)
        (artifact_directory('harmony-4b-heartbeat-fix')/('slow-import-before.json' if legacy else 'slow-import-after.json')).write_text(json.dumps(result,indent=2)+'\n')
    finally:
        stop.write_text('stop')
        try:proc.wait(timeout=20)
        except subprocess.TimeoutExpired:proc.kill();proc.wait();raise
