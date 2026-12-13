"""4A tool diagnostics and formal imports on development host, not OHOS execution."""
import json
from pathlib import Path
import shutil
import time
from threading import Thread
from uuid import uuid4

import pytest
from opendirector_contracts import ContractError
from opendirector_local.harmony import create_host_runtime
from opendirector_backend.modules.timeline import fonts

SOURCE=Path(__file__).resolve().parents[2]/'apps/harmony/media/payload'

def fixture_bundle(tmp_path):
    bundle=tmp_path/'bundle';shutil.copytree(SOURCE,bundle,ignore=shutil.ignore_patterns('bin','licenses'))
    shutil.copytree(Path(__file__).resolve().parents[1]/'fixtures/harmony/stage/media',bundle,dirs_exist_ok=True)
    (bundle/'bin').mkdir()
    for n in ['ffmpeg','ffprobe']:(bundle/'bin'/n).symlink_to(shutil.which(n))
    # Development mirror points at host tools, and never represents an OHOS artifact audit.
    (bundle/'manifest.json').write_text(json.dumps({'files':[]}))
    return bundle

def development_host_entry(tmp_path):
    """Real host/pages and development tools; never execute the OHOS binaries."""
    app=tmp_path/'host-app'
    if not app.exists():
        app.mkdir();fixture_bundle(tmp_path).rename(app/'media')
        shutil.copytree(Path(__file__).resolve().parents[1]/'fixtures/harmony/stage/python/project-page',app/'project-page')
    # Stage suites keep an explicit development entry; the shipped runtime_host
    # now starts the production workbench and never mounts stage checks.
    shutil.copyfile(Path(__file__).resolve().parents[1]/'fixtures/harmony/runtime_stage_host.py',app/'runtime_host.py')
    return app/'runtime_host.py'


@pytest.fixture
def media_runtime(tmp_path,monkeypatch):
    b=fixture_bundle(tmp_path);monkeypatch.setenv('OPENDIRECTOR_SUBTITLE_FONT',str(b/'fonts/NotoSansCJKsc-Regular.otf'));fonts.font_file.cache_clear()
    (tmp_path/'files').mkdir();(tmp_path/'cache').mkdir()
    r=create_host_runtime(tmp_path/'files',tmp_path/'cache',validation_faults=True,media_bundle=b)
    yield r
    for service in [r.playback_validation.probe,r.timeline_validation,r.edit_validation,r.codec_validation]:
        if service:
            service.cancel.set()
            if service.thread:service.thread.join(10)
    r.media_validation.cancel.set()
    if r.media_validation.thread:r.media_validation.thread.join(10)
    r.agent_engine.close();r.jobs.stop();r.projects.close_all();r.processes.shutdown();fonts.font_file.cache_clear()

def test_real_diagnostics_imports_idempotency_and_readonly_reopen(media_runtime):
    r=media_runtime;s=r.media_validation;request=str(uuid4());s.start(request,lambda fn:fn());thread=s.thread;thread.join(60)
    report=s.read()['report'];assert report['passed'],report
    assert report['scope']=='development-host' and report['formalRenderJobs']==0
    s.start(request,lambda fn:fn());assert s.thread is thread
    f=s.fixture();assert len(f['items'])==5 and s.fixture()==f
    state=r.projects.read(f['projectId']);assert len(state['nodes'])==len(state['assets'])==len(state['resultVersions'])==5
    video=next(i for i in f['items'] if i['kind']=='video');timing=s.frames.timing(f['projectId'],video['assetId']);assert len(timing['positions'])==180
    assert len(r.projects.list_projects()['projects'])==1

def test_stop_and_integrity_failure_do_not_succeed_or_execute_tampered_tools(media_runtime):
    s=media_runtime.media_validation
    s.start(str(uuid4()),lambda fn:(time.sleep(.15),fn()));s.stop(s.read()['report']['requestId']);s.thread.join(10)
    assert s.read()['report']['status']=='stopped' and not s.read()['report']['passed']
    (s.bundle/'manifest.json').write_text(json.dumps({'files':[{'path':'../escape','size':0,'sha256':'x'}]}))
    s.start(str(uuid4()),lambda fn:fn());s.thread.join(10)
    report=s.read()['report'];assert report['status']=='failed' and len(report['checks'])==1
    with pytest.raises(ContractError):s.stop(str(uuid4()))

def test_fixed_font_missing_never_silently_falls_back(tmp_path,monkeypatch):
    monkeypatch.setenv('OPENDIRECTOR_SUBTITLE_FONT',str(tmp_path/'missing.otf'));fonts.font_file.cache_clear()
    try:
        with pytest.raises(ContractError,match='固定字幕字体'):fonts.font_file()
    finally:fonts.font_file.cache_clear()
