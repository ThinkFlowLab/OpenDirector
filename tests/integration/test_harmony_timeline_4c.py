"""Real formal composition, marker measurements and durable original receipts on dev host."""

from tests.support.artifacts import artifact_directory
import json
from pathlib import Path
from uuid import uuid4
import pytest
from tests.integration.test_harmony_media_4a import media_runtime

ROOT=Path(__file__).resolve().parents[2]

def test_complete_formal_timeline_and_readonly_reopen(media_runtime,monkeypatch):
    r=media_runtime;r.jobs.start();s=r.timeline_validation;request_id=str(uuid4())
    s.start(request_id,lambda fn:fn());s.thread.join(300)
    report=s.read();(artifact_directory('harmony-4c')/'full-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    assert not s.thread.is_alive(),report
    assert report['report']['passed'],report
    assert len(report['report']['checks'])==16 and len(report['jobs'])==7
    assert report['plan']['duration']==12*35280000
    assert report['report']['formalRenderJobs']==7 and report['report']['liveModelRequests']==0
    assert s.start(request_id,lambda fn:pytest.fail('Original check replayed'))['report']['passed']
    from opendirector_local.harmony_timeline import TimelineValidation
    other=TimelineValidation(r,s.bundle);assert other.read()['report']['passed']
    assert other.start(request_id,lambda fn:pytest.fail('Persisted check replayed'))['report']['passed']
    assert len(r.projects.list_projects()['projects'])==1
    # Real negative controls: missing voice/mix and erased subtitle pixels must fail.
    altered=s.inputs/'without-subtitles.mp4'
    s._process([s.bundle/'bin/ffmpeg','-v','error','-y','-i',s._output_path(),'-vf','drawbox=x=0:y=580:w=1280:h=140:color=black:t=fill','-c:v','libx264','-preset','ultrafast','-threads','1','-c:a','copy',altered])
    delayed=s.inputs/'delayed-audio.mp4'
    s._process([s.bundle/'bin/ffmpeg','-v','error','-y','-i',s._output_path(),'-i',s._path(s._item('voice')['assetId']),'-filter_complex','[1:a]asplit=2[inv][shift];[inv]volume=-0.6,adelay=2000:all=1[a];[shift]volume=0.6,adelay=2200:all=1[b];[0:a][a][b]amix=inputs=3:duration=first:normalize=0[m]','-map','0:v:0','-map','[m]','-c:v','copy','-c:a','aac','-threads','1',delayed])
    from copy import deepcopy
    original=deepcopy(s.report)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(s,'_persist',lambda:None)
            patch.setattr(s,'_output_path',lambda:altered)
            with pytest.raises(RuntimeError,match='中文字幕'):s._subtitles()
            patch.setattr(s,'_output_path',lambda:s._path(s._item('bgm')['assetId']))
            with pytest.raises(RuntimeError,match='BGM|旁白'):s._sounds()
            patch.setattr(s,'_output_path',lambda:delayed)
            with pytest.raises(RuntimeError,match='旁白实际'):s._sounds()
    finally:s.report=original


def test_timeline_tools_are_explicit_and_absent_without_media(tmp_path):
    from opendirector_local.harmony import create_host_runtime
    from opendirector_contracts import ContractError
    (tmp_path/'files').mkdir();(tmp_path/'cache').mkdir()
    r=create_host_runtime(tmp_path/'files',tmp_path/'cache')
    try:
        assert r.timeline_validation is None
        assert 'timeline.render' not in r.commands.available_commands()
    finally:r.agent_engine.close();r.jobs.stop();r.projects.close_all();r.processes.shutdown()


def test_formal_render_rejects_unavailable_input_and_preserves_project(media_runtime):
    from opendirector_backend.modules.timeline.rules import TICKS
    r=media_runtime;s=r.timeline_validation
    s.report=dict(stage='4C',requestId=str(uuid4()),projectId=None,fixture=None,operations={},jobIds=[],checks=[],status='running')
    s._prepare();nid=s._tiny('missing-source');before=s._get(nid);path=s._path(s._item('small')['assetId']);data=path.read_bytes()
    try:
        path.unlink()
        receipt=s._command('reject/missing-source','timeline.render',dict(delivery='video_node',nodeId=nid),before['expectedVersions'])
        assert receipt['outcome']=='rejected' and receipt['error']['code']=='ASSET_FILE_MISSING'
        assert not receipt['jobIds'] and not r.projects.read(s.report['projectId'])['jobs']
    finally:path.write_bytes(data)
    assert s._get(nid)['document']==before['document']
    content=r.assets.open_content(s.report['projectId'],s._item('small')['assetId'])
    try:assert content.handle.read()==data
    finally:content.close()
