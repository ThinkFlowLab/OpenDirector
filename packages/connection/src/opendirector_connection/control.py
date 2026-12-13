"""Launcher API usable by a desktop entry, the CLI, and local integrations."""
from pathlib import Path
import sys
import time

from opendirector_contracts import ContractError
from .discovery import application_paths,discover,discovery_path,request_json,verified_instance,owner_lock_held,data_key
from .launcher import desktop_launcher


class HostControl:
    def __init__(self,paths=None,launcher=None):
        self.paths=paths or application_paths()
        self.launcher=launcher or desktop_launcher()

    def status(self):
        record=discover(self.paths)
        try:status=verified_instance(record)
        except ContractError:
            if record['state']=='stopping' and owner_lock_held(self.paths):
                return {'contractVersion':1,'instanceId':record['instanceId'],'state':'stopping','url':record['url'],'verified':False}
            raise
        return dict(status,url=record['url'])

    def start(self,*,port=0,web_directory=None,dev_origins=(),timeout=60):
        if not 0<=port<=65535:raise ContractError('INVALID_ARGUMENT','Invalid local port')
        try:
            status=self.status()
            if status.get('dataKey') != data_key(self.paths):
                raise ContractError('HOST_RESTART_REQUIRED','Stop the previous host, then launch again to use the projects directory')
            if status['state']=='ready':return dict(status,reused=True)
            if status['state']=='stopping':raise ContractError('HOST_STOPPING','Wait for the current instance to stop')
            process=None
        except ContractError as error:
            if error.code in {'HOST_STOPPING','HOST_RESTART_REQUIRED'}:raise
            if owner_lock_held(self.paths):
                process=None
            else:
                process=self._spawn(port,web_directory,dev_origins)
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            try:
                status=self.status()
                if status['state']=='ready':return dict(status,reused=False)
            except ContractError:pass
            if process is not None and process.poll() not in (None,0):
                if not owner_lock_held(self.paths):
                    raise ContractError('HOST_START_FAILED','Host startup failed; inspect the private host log')
            time.sleep(.1)
        raise ContractError('HOST_START_TIMEOUT','Instance has not become ready; preserve it and inspect status')

    def _spawn(self,port,web_directory,dev_origins):
        directory=discovery_path(self.paths).parent
        arguments=[sys.executable,'-m','opendirector_local','--port',str(port)]
        if web_directory is not None:arguments+=['--web-dir',str(Path(web_directory).resolve())]
        for origin in dev_origins:arguments+=['--dev-origin',origin]
        return self.launcher.spawn(arguments,directory)

    def launch(self,*,print_url=False,**options):
        status=self.start(**options)
        record=discover(self.paths)
        value=request_json(record,'/api/v1/host/bootstrap',{'contractVersion':1})
        if print_url:return dict(status,browserOpened=False,openUrl=value['url'])
        try:self.launcher.open_browser(value['url'])
        except (ContractError,OSError):
            value=request_json(record,'/api/v1/host/bootstrap',{'contractVersion':1})
            return dict(status,browserOpened=False,browserError='BROWSER_OPEN_FAILED',openUrl=value['url'])
        return dict(status,browserOpened=True)

    def stop(self,timeout=30):
        record=discover(self.paths)
        verified_instance(record)
        try:request_json(record,'/api/v1/host/stop',{'contractVersion':1})
        except ContractError:pass  # The response may be lost as the socket closes; inspect the original instance.
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            try:
                current=discover(self.paths)
                if current['instanceId']!=record['instanceId']:return {'contractVersion':1,'state':'stopped'}
                verified_instance(current)
            except ContractError:
                if not discovery_path(self.paths).exists() and not owner_lock_held(self.paths):return {'contractVersion':1,'state':'stopped'}
            time.sleep(.1)
        raise ContractError('HOST_STOP_TIMEOUT','Host is still stopping; its resources were not forcefully closed')
