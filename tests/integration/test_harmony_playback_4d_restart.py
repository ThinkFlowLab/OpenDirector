"""Real C++ owner, live FFmpeg child, clean exit and durable identity-linked evidence."""

from tests.support.artifacts import artifact_directory
import json
import os
from pathlib import Path
import time
from uuid import uuid4
import pytest
from tests.integration.test_harmony_startup import Application,driver,ROOT


def read_json(client,path,app):
    deadline=time.monotonic()+15
    while True:
        response=client.get(path)
        # New projects and the final 4C reopen briefly fence admission while
        # HostLifecycle._opened restores assets. Never restart a validation.
        if response.status_code==503 and response.json().get('code')=='HOST_RECOVERING' and time.monotonic()<deadline:
            time.sleep(.2);continue
        assert response.status_code==200,(response.text,app.read())
        return response.json()


def test_native_exit_during_render_reaps_children_and_reopens_original_source(tmp_path,driver):
    app=Application(tmp_path,driver,'4d-exit');first_id=None
    try:
        app.start();app.wait(lambda s:s['state']=='ready')
        with app.client() as client:
            receipt=client.post('/api/v1/validation/media-4c/start',json=dict(contractVersion=1,requestId=str(uuid4())));assert receipt.status_code==200,receipt.text
            until=time.monotonic()+130
            while time.monotonic()<until:
                value=read_json(client,'/api/v1/validation/media-4c',app)
                if value['report']['status']!='running':break
                assert app.read()['state']=='ready';time.sleep(.2)
            assert value['report']['passed'],value
            source=value['report'];identity=str(uuid4())
            linked=client.post('/api/v1/validation/media-4d/attach',json=dict(contractVersion=1,requestId=identity));assert linked.status_code==200,linked.text
            first_id=linked.json()['report']['instanceId']
            request_id=str(uuid4());start=client.post('/api/v1/validation/media-4d/work',json=dict(contractVersion=1,requestId=request_id,mode='exit'));assert start.status_code==200,start.text
            until=time.monotonic()+30
            while time.monotonic()<until:
                probe=read_json(client,'/api/v1/validation/media-4d',app)['workProbe']['report']
                if probe.get('phase')=='ready-to-exit':break
                time.sleep(.1)
            assert probe['phase']=='ready-to-exit' and probe['ownedChildPids'],probe
            pids=probe['ownedChildPids'];jid=probe['jobId']
        app.stop();native=json.loads((app.files/'opendirector-host-exit.json').read_text())
        assert native['state']=='stopped' and native['exitCode']==0 and native['signal']==0,native
        for pid in pids:
            with pytest.raises(ProcessLookupError):os.kill(pid,0)
        app.start();app.wait(lambda s:s['state']=='ready')
        with app.client() as client:
            after=read_json(client,'/api/v1/validation/media-4d',app)
            assert after['exitEvidence']['status']=='passed' and after['exitEvidence']['duringOwnedRender']=='passed',after
            assert after['exitEvidence']['matchedInstanceId']==first_id
            assert after['report']['requestId']==identity and after['report']['sourceUnchanged']
            assert after['source']['projectId']==source['projectId']
            job=next(j['job'] for j in after['workProbe']['jobs'] if j['job']['id']==jid)
            assert job['status']=='interrupted' and not job['outputs'] and job['dispatch']['state']=='held'
            count=len(after['workProbe']['jobs']);time.sleep(1)
            assert len(client.get('/api/v1/validation/media-4d').json()['workProbe']['jobs'])==count
            # A stale native record must not be accepted for a different Python instance.
            journal=app.files/'opendirector-host-exit.json';original=journal.read_text();corrupt=json.loads(original);corrupt['statusJson']=json.dumps(dict(instanceId=str(uuid4())))
            journal.write_text(json.dumps(corrupt));assert client.get('/api/v1/validation/media-4d').json()['exitEvidence']['status']=='pending';journal.write_text(original)
            failed=json.loads(original);failed['code']='HOST_STOP_TIMEOUT';failed['signal']=9;journal.write_text(json.dumps(failed))
            assert client.get('/api/v1/validation/media-4d').json()['exitEvidence']['status']=='failed';journal.write_text(original)
        app.verify()
        (artifact_directory('harmony-4d')/'restart-observation.json').write_text(json.dumps(dict(scope='development-real-native-exit-and-restart',deviceExecuted=False,passed=True,hostInstanceId=first_id,childPids=pids,childrenGone=True,sourcePreserved=True,exitNativeRecord=native,observation=after),ensure_ascii=False,indent=2)+'\n')
    finally:app.stop()
