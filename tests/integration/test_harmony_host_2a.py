"""Stage 2A uses real subprocesses, authenticated HTTP and shared host ownership."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
from queue import Queue, Empty
import signal
import subprocess
import sys
from threading import Thread
import time

import httpx
import pytest

from opendirector_connection.discovery import discovery_path, ownership_directory, read_private_json, verified_instance
from opendirector_contracts import ContractError
from opendirector_local.harmony import HarmonyApplicationPaths, HarmonyHostPlatform, create_host_runtime
from opendirector_local.lifecycle import HostLifecycle

ROOT=Path(__file__).resolve().parents[2]
ENTRY=ROOT/'apps/harmony/python/runtime_host.py'


@contextmanager
def child(tmp_path):
    files=tmp_path/'files';cache=tmp_path/'cache'
    files.mkdir(exist_ok=True);cache.mkdir(exist_ok=True)
    from tests.integration.test_harmony_media_4a import development_host_entry
    entry=development_host_entry(tmp_path)
    process=subprocess.Popen([sys.executable,'-u',str(entry),str(files)],stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    process.stdin.write(json.dumps({'cacheDir':str(cache),'sdkApiVersion':26})+'\n');process.stdin.flush()
    queue=Queue()
    reader=Thread(target=lambda:[queue.put(line) for line in process.stdout],daemon=True);reader.start()
    paths=HarmonyApplicationPaths(files,cache).application_paths()
    try:yield process,queue,paths
    finally:
        if process.poll() is None:
            process.stdin.close()
            try:process.wait(timeout=8)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3)
        reader.join(timeout=2)
        process.stdout.close();process.stderr.close()
        if not process.stdin.closed:process.stdin.close()


def event(queue,prefix='OPENDIRECTOR_HOST_READY ',timeout=15):
    deadline=time.monotonic()+timeout
    observed=[]
    while time.monotonic()<deadline:
        try:line=queue.get(timeout=min(.2,max(.001,deadline-time.monotonic())))
        except Empty:continue
        observed.append(line)
        if line.startswith(prefix):return json.loads(line[len(prefix):])
    raise AssertionError('Missing '+prefix+repr(observed))


def test_paths_ignore_desktop_environment_and_reject_indirect_roots(tmp_path,monkeypatch):
    files=tmp_path/'files';cache=tmp_path/'cache';files.mkdir();cache.mkdir()
    monkeypatch.setenv('OPENDIRECTOR_PROJECTS_DIR','/not-the-application')
    paths=HarmonyApplicationPaths(files,cache).application_paths()
    assert paths.projects==files/'opendirector/projects' and paths.cache==cache/'opendirector'
    link=tmp_path/'link';link.symlink_to(files)
    with pytest.raises(ContractError):HarmonyApplicationPaths(link,cache)
    with pytest.raises(ContractError):HarmonyApplicationPaths('relative',cache)


def test_ready_identity_authentication_capability_boundaries_and_clean_stop(tmp_path):
    with child(tmp_path) as (process,queue,paths):
        ready=event(queue);record=read_private_json(discovery_path(paths))
        assert ready['state']=='ready' and ready['instanceId']==record['instanceId']
        assert verified_instance(record)['dataKey']==ready['dataKey']
        headers={'Authorization':'Bearer '+record['token']}
        with httpx.Client(base_url=record['url'],trust_env=False) as client:
            health=client.get('/api/v1/health').json()
            assert health['platform']=='harmonyos' and health['browserSupport']==['arkweb']
            assert client.get('/api/v1/host/status').status_code==401
            assert client.post('/api/v1/host/stop',json={'contractVersion':1}).status_code==401
            assert client.get('/api/v1/host/status',headers={**headers,'Origin':'https://foreign.test'}).status_code==403
            for path in ['/api/v1/commands','/api/v1/agent/runs','/api/v1/nonexistent-capability']:
                assert client.get(path,headers=headers).status_code==501
            assert client.post('/api/v1/host/stop',json={'contractVersion':1},headers=headers).status_code==202
        assert process.wait(timeout=8)==0
        assert not discovery_path(paths).exists()
        with HarmonyHostPlatform().ownership(ownership_directory(paths)):pass
        assert record['token'] not in json.dumps(ready)


def test_multiple_observers_keep_one_instance_and_duplicate_owner_is_rejected(tmp_path):
    with child(tmp_path) as (process,queue,paths):
        first=event(queue)
        for _ in range(3):
            record=read_private_json(discovery_path(paths))
            assert verified_instance(record)['instanceId']==first['instanceId']
        with child(tmp_path) as (competitor,other,_):
            assert competitor.wait(timeout=10)==1
        assert process.poll() is None
        assert verified_instance(record)['instanceId']==first['instanceId']


def test_parent_pipe_eof_stops_host_and_restart_rotates_identity(tmp_path):
    with child(tmp_path) as (process,queue,paths):
        first=event(queue);process.stdin.close()
        assert process.wait(timeout=8)==0
        assert not discovery_path(paths).exists()
    with child(tmp_path) as (_,queue,_):
        second=event(queue)
        assert second['instanceId']!=first['instanceId'] and second['dataKey']==first['dataKey']


def test_crash_stale_pid_and_record_never_signal_unrelated_process(tmp_path):
    with child(tmp_path) as (process,queue,paths):
        first=event(queue);record=read_private_json(discovery_path(paths))
        process.kill();process.wait(timeout=3)
        assert discovery_path(paths).exists()
    # Poisoned old PID is deliberately the test runner; recovery must only use the lock.
    HarmonyHostPlatform().write_private(discovery_path(paths),dict(record,pid=os.getpid()))
    with child(tmp_path) as (_,queue,_):
        second=event(queue)
        assert second['instanceId']!=first['instanceId']
        with pytest.raises(ContractError):verified_instance(record)


def test_stop_while_starting_releases_lock_and_allows_restart(tmp_path):
    with child(tmp_path) as (process,queue,paths):
        event(queue,'OPENDIRECTOR_HOST_STATE ')
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=8) in (0,-signal.SIGTERM),process.stderr.read()
    with child(tmp_path) as (_,queue,_):assert event(queue)['state']=='ready'


def test_host_composition_does_not_import_agent_or_full_transport(tmp_path):
    tmp_path.joinpath('cache').mkdir()
    code='''import sys, tests
from opendirector_local.harmony import create_host_runtime
from opendirector_local.host import run_host
runtime=create_host_runtime(sys.argv[1],sys.argv[2])
assert runtime.agent_engine is not None and runtime.agent_engine.thread is None and runtime.jobs is not None and runtime.jobs._thread is None
assert 'opendirector_local.bootstrap' not in sys.modules
assert 'opendirector_local.transport' not in sys.modules
assert not any(k.startswith(('openjiuwen','tokenizers')) for k in sys.modules)
'''
    result=subprocess.run([sys.executable,'-c',code,str(tmp_path),str(tmp_path/'cache')],capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr


def test_initialization_error_never_reports_ready(tmp_path):
    cache=tmp_path/'cache';cache.mkdir()
    runtime=create_host_runtime(tmp_path,cache)
    class BrokenWorkspace:
        def load(self):raise OSError('injected disk failure')
    controller=HostLifecycle(runtime,workspace=BrokenWorkspace())
    with pytest.raises(OSError):controller.restore()
    assert controller.state=='failed'
    controller.finish()
