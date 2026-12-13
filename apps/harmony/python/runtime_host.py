"""Application-owned persistent host with bounded, observable startup phases."""
from __future__ import annotations
import json
import os
from pathlib import Path
import signal
import sys
import threading
import time


def main():
    begun=time.monotonic();output_lock=threading.Lock();done=threading.Event();requested=threading.Event();controllers=[]
    output_closed=False
    def line(prefix,value):
        nonlocal output_closed
        lost_owner=False
        with output_lock:
            if output_closed:return
            try:print(prefix+json.dumps(value,ensure_ascii=False),flush=True)
            except BrokenPipeError:
                # The native owner can disappear without an exit callback.
                # Reporting its loss must not interrupt the actual stop/reap.
                output_closed=True;lost_owner=True
                fd=os.open(os.devnull,os.O_WRONLY)
                try:os.dup2(fd,sys.stdout.fileno())
                finally:os.close(fd)
        if lost_owner:request_stop()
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
    from opendirector_connection.probes import probe_catalog
    from opendirector_local.harmony_workbench import create_workbench_runtime,HarmonyHostPlatform
    from opendirector_local.harmony_liveness import verified_liveness
    from opendirector_local.host import run_host
    from opendirector_local.transport import create_app
    emit_phase('initializing','runtime-construction')
    bundle=Path(__file__).parent/'media';os.environ['OPENDIRECTOR_SUBTITLE_FONT']=str(bundle/'fonts/NotoSansCJKsc-Regular.otf')
    runtime=create_workbench_runtime(sys.argv[1],request['cacheDir'],media_bundle=bundle)
    emit_phase('initializing','prepare-host-validators')
    validators=probe_catalog()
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
        announced=False;last_success=None;last_failure=None;attempt=0
        while not done.wait(.5):
            start=time.monotonic();timing={};stage='discovery';attempt+=1
            try:
                record=read_private_json(discovery_path(paths));record_ms=round(1000*(time.monotonic()-start),3)
                stage='http-validation';value=verified_liveness(record,catalog=validators,on_timing=timing.update)
                now=time.monotonic()
                line('OPENDIRECTOR_HOST_PROBE ',dict(attempt=attempt,recordReadMs=record_ms,**timing,
                    attemptMs=round(1000*(now-start),3),previousSuccessAgeMs=round(1000*(now-last_success),3) if last_success else None,lastFailure=last_failure))
                last_success=now
                if value['state']=='ready' and not requested.is_set():
                    if not announced:
                        line('OPENDIRECTOR_HOST_HTTP_READY ',dict(value,url=record['url'],pid=os.getpid()));announced=True
                    else:line('OPENDIRECTOR_HOST_LIVE ',value)
                elif announced and value['state']=='recovering' and not requested.is_set():line('OPENDIRECTOR_HOST_LIVE ',value)
            except Exception as error:
                last_failure=dict(code=getattr(error,'code',type(error).__name__),stage=timing.get('stage',stage),observedAt=time.time())
                line('OPENDIRECTOR_HOST_PROBE ',dict(timing,attempt=attempt,success=False,attemptMs=round(1000*(time.monotonic()-start),3),
                    previousSuccessAgeMs=round(1000*(time.monotonic()-last_success),3) if last_success else None,lastFailure=last_failure))
            if done.wait(1.5):return
    def details():
        while not done.wait(.5):
            try:
                record=read_private_json(discovery_path(paths));value=verified_instance(record,catalog=validators)
                if value['state']=='ready' and not requested.is_set():line('OPENDIRECTOR_HOST_READY ',dict(value,url=record['url'],pid=os.getpid()))
            except ContractError:pass
            if done.wait(1.5):return
    observer=threading.Thread(target=monitor,name='opendirector-host-observer',daemon=True)
    detailer=threading.Thread(target=details,name='opendirector-host-statistics',daemon=True)
    observer.start();detailer.start()
    try:
        run_host(runtime=runtime,platform=HarmonyHostPlatform(),app_factory=create_app,
                 web_directory=Path(__file__).parent/'workbench',on_transition=transition,on_startup=progress,
                 on_controller=installed,reuse_existing=False)
    finally:
        done.set();observer.join(timeout=3);detailer.join(timeout=3)


if __name__=='__main__':
    try:main()
    except BaseException as error:
        print('OPENDIRECTOR_HOST_STATE '+json.dumps({'state':'failed','code':getattr(error,'code',type(error).__name__)}),flush=True)
        sys.exit(1)
