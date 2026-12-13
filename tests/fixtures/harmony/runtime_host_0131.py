"""Application-owned persistent host. Stdin EOF ties its lifetime to its native owner."""
from __future__ import annotations
import json
import os
from pathlib import Path
import signal
import sys
import threading


import tests  # Opt in to the repository-only legacy stage modules.

def main():
    from opendirector_contracts import ContractError
    from opendirector_connection.discovery import discovery_path, read_private_json, verified_instance
    from opendirector_local.harmony import create_host_runtime, HarmonyHostPlatform
    from opendirector_local.host import run_host
    from opendirector_local.host_transport import create_host_app

    request=json.loads(sys.stdin.buffer.readline(40001))
    if set(request)!={'cacheDir','sdkApiVersion'} or request['sdkApiVersion']<26:
        raise ValueError('Unsupported host launch configuration')
    bundle=Path(__file__).parent/'media'
    os.environ['OPENDIRECTOR_SUBTITLE_FONT']=str(bundle/'fonts/NotoSansCJKsc-Regular.otf')
    runtime=create_host_runtime(sys.argv[1],request['cacheDir'],validation_faults=True,media_bundle=bundle)
    done=threading.Event()
    ready=threading.Event()
    output_lock=threading.Lock()
    paths=runtime.paths.application_paths()
    requested=threading.Event()
    controllers=[]

    def request_stop(_signal=None,_frame=None):
        requested.set()
        if controllers:controllers[0].request_stop()

    def installed(controller):
        controllers.append(controller)
        if requested.is_set():controller.request_stop()

    # Uvicorn replays captured signals at exit. The application handler keeps an
    # orderly shutdown a normal exit, including during its startup window.
    signal.signal(signal.SIGTERM,request_stop)

    def emit(value):
        with output_lock:
            prefix="OPENDIRECTOR_HOST_READY " if value["state"]=="ready" else "OPENDIRECTOR_HOST_STATE "
            print(prefix+json.dumps(value,ensure_ascii=False),flush=True)

    def parent_watch():
        # No control messages are accepted from a web page. Native owns this pipe.
        while os.read(sys.stdin.fileno(),4096):pass
        if not done.is_set():request_stop()

    def changed(value):
        if value['state']=='ready':ready.set()
        else:emit(value)

    def monitor():
        from opendirector_local.harmony_liveness import verified_liveness
        while not done.wait(.5):
            if not ready.is_set():continue
            try:
                record=read_private_json(discovery_path(paths))
                value=verified_liveness(record)
                if value['state'] in {'ready','recovering'}:
                    with output_lock:
                        print('OPENDIRECTOR_HOST_LIVE '+json.dumps(value,ensure_ascii=False),flush=True)
            except ContractError:
                pass  # No timer-only heartbeat: exact identity and fresh challenge must answer.
            if done.wait(1.5):return

    def details():
        # A slow scheduler or import may delay statistics. It cannot delay liveness.
        while not done.wait(.5):
            if not ready.is_set():continue
            try:
                record=read_private_json(discovery_path(paths))
                value=verified_instance(record)
                if value['state']=='ready':emit(dict(value,url=record['url'],pid=os.getpid()))
            except ContractError:pass
            if done.wait(1.5):return

    watcher=threading.Thread(target=parent_watch,name='opendirector-native-owner',daemon=True)
    observer=threading.Thread(target=monitor,name='opendirector-host-observer',daemon=True)
    detailer=threading.Thread(target=details,name='opendirector-host-statistics',daemon=True)
    watcher.start();observer.start();detailer.start()
    try:
        run_host(runtime=runtime,platform=HarmonyHostPlatform(),app_factory=create_host_app,
                 web_directory=Path(__file__).parent/"project-page",
                 on_state=changed,on_controller=installed,reuse_existing=False)
    finally:
        done.set();observer.join(timeout=3);detailer.join(timeout=3)


if __name__=='__main__':
    try:main()
    except BaseException as error:
        # Diagnostics contain a stable failure code, never private connection records.
        print('OPENDIRECTOR_HOST_STATE '+json.dumps({'state':'failed','code':getattr(error,'code',type(error).__name__)}),flush=True)
        sys.exit(1)
