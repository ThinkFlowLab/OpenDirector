"""Real codec processing with host tools; no OHOS execution or listening claim."""

from tests.support.artifacts import artifact_directory
import json
from pathlib import Path
import time
from uuid import uuid4
import pytest
from opendirector_contracts import ContractError
from opendirector_local.harmony_codecs import CodecValidation
from tests.integration.test_harmony_media_4a import media_runtime


def test_actual_codec_outputs_and_original_request_not_replayed(media_runtime):
    s=media_runtime.codec_validation;request=str(uuid4());s.start(request,lambda fn:fn());thread=s.thread;thread.join(240)
    report=s.read()['report'];assert report['status']=='finished' and report['passed'],report
    assert len(report['checks'])==10
    assert report['scope']=='development-host' and report['formalRenderJobs']==0
    f=s.read()['fixture'];assert len(f['items'])==14 and all(i['status']=='available' for i in f['items'])
    snapshot=media_runtime.projects.read(f['projectId']);assert len(snapshot['assets'])==len(snapshot['resultVersions'])==14
    (artifact_directory('harmony-4b-codecs')/'host-observation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    # A newer aborted request must not make an older acknowledged request execute again.
    second=str(uuid4());s.start(second,lambda fn:(time.sleep(.1),fn()));s.stop(second);s.thread.join(10)
    replay=s.start(request,lambda fn:pytest.fail('Acknowledged diagnostic replayed'))
    assert replay['report']['requestId']==request and replay['report']['passed']
    assert s.read()['report']['requestId']==second
    assert len(media_runtime.projects.list_projects()['projects'])==1
    reopened=CodecValidation(media_runtime,s.bundle)
    assert reopened.read()['report']['status']=='stopped'
    assert reopened.start(request,lambda fn:pytest.fail('Persisted request replayed'))['fixture']==f
    assert media_runtime.media_validation.read()['report'] is None


def test_corrupt_bundle_fails_before_any_process_or_project(media_runtime,monkeypatch):
    s=media_runtime.codec_validation
    (s.bundle/'manifest.json').write_text(json.dumps({'files':[{'path':'../escape','size':0,'sha256':'x'}]}))
    monkeypatch.setattr(media_runtime.processes,'run',lambda *a,**k:pytest.fail('Tampered tool executed'))
    s.start(str(uuid4()),lambda fn:fn());s.thread.join(10)
    r=s.read()['report'];assert r['status']=='failed' and len(r['checks'])==1
    assert not media_runtime.projects.list_projects()['projects']
    with pytest.raises(ContractError):s.stop(str(uuid4()))


def test_measurement_wrapper_cancellation_stops_nested_child(tmp_path):
    import os
    import sys
    from opendirector_backend.infrastructure.processes import LinuxProcessRunner
    runner=LinuxProcessRunner();marker=tmp_path/'child.pid'
    source="import os,time;from pathlib import Path;Path("+repr(str(marker))+").write_text(str(os.getpid()));time.sleep(60)"
    def check():
        if marker.exists():raise InterruptedError('stop nested codec process')
    try:
        with pytest.raises(InterruptedError):runner.run([sys.executable,'-m','tests.fixtures.harmony.legacy.opendirector_local.codec_measure',sys.executable,'-c',source],10,check=check)
        child=int(marker.read_text())
        # A killed orphan may briefly be a zombie pending the OS reaper; it cannot execute.
        status=Path('/proc')/str(child)/'status'
        assert not status.exists() or '\nState:\tZ' in status.read_text()
        assert runner.run([sys.executable,'-c','print("reusable")'],5).stdout.strip()==b'reusable'
    finally:runner.shutdown()
