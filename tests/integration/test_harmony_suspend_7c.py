"""Real SIGSTOP/SIGCONT of an isolated native supervisor; not a device sleep test."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import pytest
from tests.integration.test_task_closure import eventually

ROOT=Path(__file__).resolve().parents[2]


@pytest.fixture(scope='module')
def supervisor(tmp_path_factory):
    root=tmp_path_factory.mktemp('native-suspend'); source=ROOT/'apps/harmony/entry/src/main/cpp'
    binary=root/'supervisor'
    subprocess.run(['g++','-std=c++17','-pthread','-I',str(source),str(ROOT/'tests/fixtures/harmony/native-tests/host_suspend_integration.cpp'),str(source/'host_supervisor.cpp'),str(source/'probe_runner.cpp'),'-o',str(binary)],check=True)
    return binary


@pytest.mark.parametrize('mode',['ready','stalled-after-resume','startup','explicit-stop'])
def test_dispatch_pause_recovers_but_dead_host_and_explicit_stop_still_terminate(tmp_path,supervisor,mode):
    marker=tmp_path/'child'; entry=tmp_path/'child.py'; status=tmp_path/'status'; stop=tmp_path/'stop'
    entry.write_text('import os,time\nfrom pathlib import Path\nPath('+repr(str(marker))+').write_text(str(os.getpid()))\n'+
        ("print('OPENDIRECTOR_HOST_PHASE recovering {}',flush=True);time.sleep(.4)\n" if mode=='startup' else '')+
        "print('OPENDIRECTOR_HOST_HTTP_READY {}',flush=True)\n"+
        ("time.sleep(30)\n" if mode=='stalled-after-resume' else "while True: print('OPENDIRECTOR_HOST_LIVE {}',flush=True);time.sleep(.04)\n"))
    owner=subprocess.Popen([str(supervisor),sys.executable,str(entry),str(tmp_path),str(status),str(stop)])
    def state():
        try:return json.loads(status.read_text())
        except (OSError,ValueError):return {}
    child=None
    try:
        eventually(lambda:marker.exists(),bool,timeout=5); child=int(marker.read_text())
        if mode!='startup': eventually(state,lambda s:s.get('state')=='ready',timeout=5)
        # Stop child first to avoid generating a fresh heartbeat before owner pause.
        os.kill(child,signal.SIGSTOP); os.kill(owner.pid,signal.SIGSTOP)
        time.sleep(1.8 if mode=='startup' else .8)
        if mode=='explicit-stop': stop.touch()
        os.kill(owner.pid,signal.SIGCONT)
        # Let the watchdog run before any fresh client liveness can arrive.
        time.sleep(.12); os.kill(child,signal.SIGCONT)
        if mode=='stalled-after-resume':
            final=eventually(state,lambda s:s.get('code')=='HOST_HEARTBEAT_TIMEOUT' and not s.get('running'),timeout=3)
            assert final['state']=='failed'
        elif mode=='explicit-stop':
            final=eventually(state,lambda s:s.get('state')=='stopped' and not s.get('running'),timeout=3)
        else:
            time.sleep(.8); assert state()['state']=='ready',state()
            if mode=='startup': assert state()['startupElapsedMs']<1200,state()
            stop.touch(); eventually(state,lambda s:s.get('state')=='stopped' and not s.get('running'),timeout=3)
        owner.wait(timeout=3); assert owner.returncode==0
    finally:
        for pid in [owner.pid,child]:
            if pid:
                try:os.kill(pid,signal.SIGCONT)
                except ProcessLookupError:pass
        stop.touch()
        try:owner.wait(timeout=4)
        except subprocess.TimeoutExpired:
            owner.kill(); owner.wait()
            if child:
                try:os.kill(child,signal.SIGKILL)
                except ProcessLookupError:pass
