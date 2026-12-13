"""Single-process local host; device metadata never enters an engineering project."""
from threading import Thread
import time

import uvicorn
from opendirector_contracts import ContractError
from opendirector_backend.modules.projects.service import utc_now
from opendirector_connection.discovery import HOST,discover,discovery_path,request_json,verified_instance,ownership_directory
from .lifecycle import HostLifecycle
from .platform import LinuxHostPlatform,WorkspaceState


class LocalServer(uvicorn.Server):
    def __init__(self,config,controller):
        super().__init__(config);self.controller=controller

    def handle_exit(self,sig,frame):
        self.controller.begin_stop()
        super().handle_exit(sig,frame)


def run_host(*,port=0,web_directory=None,open_browser=False,dev_origins=(),platform=None,
             runtime=None,app_factory=None,on_state=None,on_controller=None,reuse_existing=True,on_transition=None,on_startup=None):
    if runtime is None:
        from .bootstrap import create_runtime
        runtime=create_runtime()
    if app_factory is None:
        from .transport import create_app
        app_factory=create_app
    paths=runtime.paths.application_paths()
    platform=platform or runtime.platform_services.host
    try:
        with platform.ownership(ownership_directory(paths)):
            listener=platform.bind(port)
            url='http://127.0.0.1:'+str(listener.getsockname()[1])
            workspace=WorkspaceState(paths,platform)
            controller=HostLifecycle(runtime,url=url,dev_origins=dev_origins,workspace=workspace)
            controller.state='starting'
            controller.startup_callback=on_startup
            record={'contractVersion':1,'instanceId':controller.instance_id,'dataKey':controller.data_key,
                'pid':__import__('os').getpid(),'url':url,'token':controller.auth.token,'startedAt':utc_now(),'state':'starting'}
            runtime.nodes.catalog.validate(HOST+'InstanceRecord',record)
            path=discovery_path(paths)
            try:
                platform.write_private(path,record)
                def notify(state):
                    if on_transition:on_transition({key:record[key] for key in ('contractVersion','instanceId','dataKey','pid','url')}|{'state':state})
                    if on_state:on_state(dict(controller.status(),url=url))
                def changed(state):
                    platform.write_private(path,dict(record,state=state))
                    notify(state)
                controller.ready_callback=lambda:changed('ready')
                controller.stopping_callback=lambda:changed('stopping')
                notify('starting')
                app=app_factory(runtime,web_directory,controller=controller,restore=True)
                config=uvicorn.Config(app,host='127.0.0.1',port=listener.getsockname()[1],workers=1,
                    timeout_graceful_shutdown=5,access_log=False)
                server=LocalServer(config,controller)
                controller.stop_callback=lambda:setattr(server,'should_exit',True)
                if on_controller:on_controller(controller)
                if open_browser:
                    def launch_when_ready():
                        deadline=time.monotonic()+60
                        while time.monotonic()<deadline and controller.state not in {'stopping','stopped'}:
                            try:
                                if verified_instance(record)['state']=='ready':
                                    bootstrap=request_json(record,'/api/v1/host/bootstrap',{'contractVersion':1})
                                    try:platform.open_browser(bootstrap['url'])
                                    except ContractError:
                                        import logging
                                        logging.getLogger(__name__).warning('Browser launch failed; use opendirector launch --print-url for a fresh local link')
                                    return
                            except ContractError:pass
                            time.sleep(.1)
                    Thread(target=launch_when_ready,name='opendirector-browser-launch',daemon=True).start()
                server.run(sockets=[listener])
                return {'contractVersion':1,'state':'stopped','url':url,'instanceId':controller.instance_id}
            finally:
                controller.finish()
                listener.close()
                platform.remove_record(path,controller.instance_id)
                notify('stopped')
    except ContractError as error:
        if error.code!='HOST_ALREADY_RUNNING':raise
        if not reuse_existing:raise
        deadline=time.monotonic()+10
        while True:
            try:
                record=discover(paths);status=verified_instance(record);break
            except ContractError as unavailable:
                if time.monotonic()>=deadline:
                    raise ContractError('HOST_ALREADY_RUNNING','An instance owns this workspace; wait for startup or inspect its status') from unavailable
                time.sleep(.1)
        if open_browser:
            bootstrap=request_json(record,'/api/v1/host/bootstrap',{'contractVersion':1})
            try:platform.open_browser(bootstrap['url'])
            except ContractError:
                return dict(status,url=record['url'],reused=True,browserOpened=False,browserError='BROWSER_OPEN_FAILED',openUrl=bootstrap['url'])
        return dict(status,url=record['url'],reused=True)
