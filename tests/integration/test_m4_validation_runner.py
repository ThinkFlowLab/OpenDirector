"""Exercise the opt-in live runner with controlled transport, never paid keys."""
import asyncio
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
from uuid import uuid4

from opendirector_local.bootstrap import create_runtime
from .test_task_closure import TaskHost
from .test_model_generation_closure import MODELS


def test_runner_retains_project_without_changing_source_settings_or_old_project(tmp_path,monkeypatch):
    runtime=create_runtime()
    paths=runtime.paths.application_paths()
    try:
        existing=runtime.projects.create('Existing project must remain untouched')['id']
        before=runtime.projects.read(existing)
        for kind,(provider,name,*_) in MODELS.items():
            asyncio.run(runtime.models.action({'contractVersion':1,'action':'save','operationId':str(uuid4()),
                'expectedRevision':runtime.models.listing()['revision'],'config':{'id':None,'kind':kind,'providerId':provider,
                'modelName':name,'keyAction':'replace','apiKey':'closure-'+kind+'-key'},'testToken':None}))
    finally:
        runtime.archives.close();runtime.processes.shutdown();runtime.projects.close_all()
    settings=paths.config/'models/settings.sqlite3'
    with sqlite3.connect(settings.as_uri()+'?mode=ro',uri=True) as db:
        original=db.execute('SELECT value FROM settings WHERE id=1').fetchone()[0]
    source=Path(__file__).resolve().parents[2]/'tests/support/generation_validation.py'
    spec=importlib.util.spec_from_file_location('m4_validation_runner',source)
    runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)
    host=TaskHost(tmp_path/'host',module='tests.model_generation_host')
    class ControlledHost:
        def start(self,**kwargs):return host.start()
        def stop(self,**kwargs):return host.stop()
    monkeypatch.setattr(runner,'HostControl',ControlledHost)
    report=tmp_path/'evidence/report.json'
    runner.run_workflow(name='Controlled generation isolation',report=report)
    evidence=json.loads(report.read_text());pid=evidence['projectId']
    assert evidence['status']=='passed' and evidence['projectRetained'] and evidence['retainedProjectReopened']
    assert Path(evidence['executionRoot']).is_relative_to(report.parent)
    assert (paths.projects/pid/'project.sqlite3').is_file()
    fresh=create_runtime()
    try:
        assert fresh.projects.read(existing)==before
        retained=fresh.projects.read(pid)
        assert len(retained['jobs'])==4 and len(retained['resultVersions'])==4 and len(retained['references'])==3
        for case in evidence['cases']:
            assert case['status']=='succeeded' and case['downloadBytes']>0
        public=json.dumps(retained)
        assert all('closure-'+kind+'-key' not in public for kind in MODELS)
    finally:
        fresh.archives.close();fresh.processes.shutdown();fresh.projects.close_all()
    with sqlite3.connect(settings.as_uri()+'?mode=ro',uri=True) as db:
        assert db.execute('SELECT value FROM settings WHERE id=1').fetchone()[0]==original
