"""Real native watchdog + retained media Job handoff across an actual host exit."""

from tests.support.artifacts import artifact_directory
import json
from pathlib import Path
import time
from uuid import uuid4
from tests.integration.test_harmony_startup import Application,driver,ROOT


def test_native_host_partial_media_handoff_restart_and_explicit_continue(tmp_path,driver):
    app=Application(tmp_path,driver,'4b-restart')
    app.entry.write_text('''import tests
import runpy,time
from pathlib import Path
import opendirector_local.harmony as harmony
app=Path(__file__).parent;original=harmony.create_host_runtime

def create(*a,**kw):
 r=original(*a,**kw);s=r.edit_validation;control=s._control
 def pause(jid,action):
  if action=='resume' and s.report['activity']['check']=='partial_output' and not (app/'paused-once').exists():
   (app/'paused-once').write_text(jid)
   while r.jobs.accepting:time.sleep(.05)
   raise InterruptedError('controlled shutdown before explicit media resume')
  return control(jid,action)
 s._control=pause
 return r
harmony.create_host_runtime=create
runpy.run_path(str(app/'runtime_host.py'),run_name='__main__')
''')
    identity=str(uuid4());before=None;after=None;challenges=set()
    try:
        app.start();app.wait(lambda v:v['state']=='ready')
        with app.client() as c:
            response=c.post('/api/v1/validation/media-4b/start',json=dict(contractVersion=1,requestId=identity));assert response.status_code==200,response.text
            end=time.monotonic()+130
            while time.monotonic()<end:
                state=app.read();assert state['state']=='ready' and state['running'],state
                challenges.add(state['liveness']['challenge'])
                if (app.app/'paused-once').exists():break
                time.sleep(.15)
            assert (app.app/'paused-once').exists()
            before=c.get('/api/v1/validation/media-4b').json();pid=before['fixture']['projectId'];jobs=set(j['job']['id'] for j in before['jobs'])
            interrupted=next(j['job'] for j in before['jobs'] if j['job']['id']==(app.app/'paused-once').read_text())
            assert interrupted['status']=='interrupted' and not interrupted['outputs']
        app.stop();assert app.read()['state']=='stopped'
        app.start();app.wait(lambda v:v['state']=='ready')
        with app.client() as c:
            observed=c.get('/api/v1/validation/media-4b').json();assert observed['report']['status']=='interrupted' and observed['report']['requestId']==identity
            count=len(observed['report']['operations']);time.sleep(2)
            observed=c.get('/api/v1/validation/media-4b').json();assert len(observed['report']['operations'])==count
            result=c.post('/api/v1/validation/media-4b/resume',json=dict(contractVersion=1,requestId=identity));assert result.status_code==200,result.text
            end=time.monotonic()+60
            while time.monotonic()<end:
                state=app.read();assert state['state']=='ready' and state['running'],state
                after=c.get('/api/v1/validation/media-4b').json()
                if after['report']['status']!='running':break
                time.sleep(.2)
            assert after['report']['passed'] and after['report']['status']=='finished',after
            assert after['fixture']['projectId']==pid and {j['job']['id'] for j in after['jobs']}==jobs
        app.verify();assert len(challenges)>3
        (artifact_directory('harmony-4b-edit')/'restart-observation.json').write_text(json.dumps(dict(scope='development-native-host-real-media-restart',deviceExecuted=False,
            nativeHeartbeatTimeoutMs=10000,uniqueChallenges=len(challenges),originalRequestId=identity,projectId=pid,jobCount=len(jobs),
            noAutomaticValidationReplay=True,explicitOriginalResumePassed=True,originalSixProjectsPreserved=True,report=after),ensure_ascii=False,indent=2)+'\n')
    finally:app.stop()
