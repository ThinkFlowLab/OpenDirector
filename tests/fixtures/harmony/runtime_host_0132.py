"""Application-owned persistent host with bounded, observable startup phases."""
from __future__ import annotations
import json
import os
from pathlib import Path
import signal
import sys
import threading
import time


import tests  # Opt in to the repository-only legacy stage modules.

def main():
    begun=time.monotonic();output_lock=threading.Lock();done=threading.Event();requested=threading.Event();controllers=[]
    def line(prefix,value):
        with output_lock:print(prefix+json.dumps(value,ensure_ascii=False),flush=True)
    def emit_phase(name,step,**detail):
        line('OPENDIRECTOR_HOST_PHASE '+name+' ',dict(phase=name,step=step,elapsedMs=round(1000*(time.monotonic()-begun)),**detail))
    def request_stop(_signal=None,_frame=None):
        requested.set()
        if controllers:controllers[0].request_stop()
    signal.signal(signal.SIGTERM,request_stop)
    emit_phase('initializing','python-imports')
    request=json.loads(sys.stdin.buffer.readline(40001))
    if set(request)!={'cacheDir','sdkApiVersion'} or request['sdkApiVersion']<26:raise ValueError('Unsupported host launch configuration')
    def parent_watch():
        while os.read(sys.stdin.fileno(),4096):pass
        if not done.is_set():request_stop()
    threading.Thread(target=parent_watch,name='opendirector-native-owner',daemon=True).start()

    from opendirector_contracts import ContractError
    from opendirector_connection.discovery import discovery_path,read_private_json,verified_instance
    from opendirector_local.harmony import create_host_runtime,HarmonyHostPlatform
    from opendirector_local.harmony_liveness import verified_liveness
    from opendirector_local.host import run_host
    from opendirector_local.host_transport import create_host_app
    emit_phase('initializing','runtime-construction')
    bundle=Path(__file__).parent/'media';os.environ['OPENDIRECTOR_SUBTITLE_FONT']=str(bundle/'fonts/NotoSansCJKsc-Regular.otf')
    runtime=create_host_runtime(sys.argv[1],request['cacheDir'],validation_faults=True,media_bundle=bundle)
    paths=runtime.paths.application_paths()
    def installed(controller):
        controllers.append(controller)
        if requested.is_set():controller.request_stop()
    def transition(value):
        # State transitions are independent of slow task statistics. They do not
        # claim HTTP readiness; only a verified HTTP response can do that.
        line('OPENDIRECTOR_HOST_STATE ',value)
    def progress(step,phase='recovering',**detail):
        emit_phase(phase,step,**detail)
    def monitor():
        announced=False
        while not done.wait(.5):
            try:
                record=read_private_json(discovery_path(paths));value=verified_liveness(record)
                if value['state']=='ready' and not requested.is_set():
                    if not announced:
                        line('OPENDIRECTOR_HOST_HTTP_READY ',dict(value,url=record['url'],pid=os.getpid()));announced=True
                    else:line('OPENDIRECTOR_HOST_LIVE ',value)
                elif announced and value['state']=='recovering' and not requested.is_set():line('OPENDIRECTOR_HOST_LIVE ',value)
            except ContractError:pass
            # No one-shot ready-event gate: retry even if an initial callback was
            # skipped during a temporary project-open recovery.
            if done.wait(1.5):return
    def details():
        while not done.wait(.5):
            try:
                record=read_private_json(discovery_path(paths));value=verified_instance(record)
                if value['state']=='ready' and not requested.is_set():line('OPENDIRECTOR_HOST_READY ',dict(value,url=record['url'],pid=os.getpid()))
            except ContractError:pass
            if done.wait(1.5):return
    observer=threading.Thread(target=monitor,name='opendirector-host-observer',daemon=True)
    detailer=threading.Thread(target=details,name='opendirector-host-statistics',daemon=True)
    observer.start();detailer.start()
    try:
        run_host(runtime=runtime,platform=HarmonyHostPlatform(),app_factory=create_host_app,
                 web_directory=Path(__file__).parent/'project-page',on_transition=transition,on_startup=progress,
                 on_controller=installed,reuse_existing=False)
    finally:
        done.set();observer.join(timeout=3);detailer.join(timeout=3)


if __name__=='__main__':
    try:main()
    except BaseException as error:
        print('OPENDIRECTOR_HOST_STATE '+json.dumps({'state':'failed','code':getattr(error,'code',type(error).__name__)}),flush=True)
        sys.exit(1)
