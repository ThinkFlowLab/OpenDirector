"""Original generation scenarios on the actual production Harmony entry."""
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
import opendirector_connection.control as control_module
import opendirector_connection.discovery as discovery_module
from tests.integration.test_task_closure import TaskHost
from tests.integration import test_model_generation_closure as closure
from tests.integration import test_image_generation_transport as image
from tests.integration import test_audio_generation_transport as audio
from tests.e2e import test_image_generation as image_ui
from tests.e2e import test_video_generation as video_ui
from tests.e2e import test_audio_generation as audio_ui

ROOT=Path(__file__).resolve().parents[2]
MODULES=[closure,image,audio,image_ui,video_ui,audio_ui]
SCENARIOS=[f for module in MODULES for name,f in vars(module).items()
           if name.startswith('test_') and inspect.isfunction(f) and f.__module__==module.__name__]


@pytest.fixture
def production_entry(monkeypatch):
    original_run=subprocess.run
    class ProductionTaskHost(TaskHost):
        def start(self):
            files=self.directory/'files';cache=self.directory/'cache';app=self.directory/'app'
            files.mkdir(exist_ok=True);cache.mkdir(exist_ok=True);app.mkdir(exist_ok=True)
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
            env=dict(os.environ,PYTHONPATH=':'.join(str(ROOT/p) for p in ['', 'apps/local/src','packages/backend/src','packages/connection/src','packages/contracts/src','apps/cli/src']))
            self.process=subprocess.Popen([sys.executable,'-u','-m','tests.fixtures.harmony.generation_host',self.module,str(self.directory),str(app/'runtime_host.py')],stdin=subprocess.PIPE,stdout=self.log,stderr=self.log,text=True,env=env)
            self.process.stdin.write(json.dumps(dict(cacheDir=str(cache),sdkApiVersion=26))+'\n');self.process.stdin.flush()
            deadline=time.monotonic()+45
            while time.monotonic()<deadline:
                assert self.process.poll() is None,(self.directory/'host.log').read_text()
                try:
                    record=read_private_json(discovery_path(self.paths))
                    if verified_instance(record)['state']=='ready':return LocalClient(record['url'],token=record['token'],timeout=20)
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
            kwargs['env']=dict(kwargs.get('env',os.environ),OPENDIRECTOR_TEST_FILES_DIR=str(paths.data.parent),OPENDIRECTOR_TEST_CACHE_DIR=str(paths.cache.parent))
        return original_run(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)


@pytest.mark.parametrize('scenario',SCENARIOS,ids=lambda f:f.__name__)
def test_original_generation_on_production_entry(scenario,production_entry,tmp_path):
    scenario(tmp_path)
