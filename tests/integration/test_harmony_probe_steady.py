"""Native watchdog survives idle, cold page links and real codec processing."""

from tests.support.artifacts import artifact_directory
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4
import httpx
from tests.integration.test_harmony_startup import Application,driver,ROOT


def test_prior_monitor_exceeds_watchdog_when_each_schema_build_is_slow(tmp_path,driver):
    app=Application(tmp_path,driver,'prior-schema-work')
    shutil.copyfile(ROOT/'tests/fixtures/harmony/runtime_host_0132.py',app.app/'runtime_host.py')
    shutil.copyfile(ROOT/'tests/fixtures/harmony/harmony_liveness_0132.py',app.app/'prior_liveness.py')
    app.entry.write_text('''import tests
import runpy,threading,time
from pathlib import Path
from opendirector_contracts import ContractCatalog
import opendirector_local.harmony_liveness as live
import opendirector_connection.discovery as discovery
app=Path(__file__).parent
old=runpy.run_path(str(app/'prior_liveness.py'));live.verified_liveness=old['verified_liveness']
def prior_status(record):
 return ContractCatalog.builtin().validate(discovery.HOST+'HostStatus',discovery.request_json(record,'/api/v1/host/status'))
discovery.verified_instance=prior_status
original=ContractCatalog.builtin;counts=threading.local()
def slow(cls):
 if threading.current_thread().name in {'opendirector-host-observer','opendirector-host-statistics'}:
  counts.value=getattr(counts,'value',0)+1
  if counts.value>1:
   (app/'blocked-schema-work').touch();time.sleep(13)
 return original()
ContractCatalog.builtin=classmethod(slow)
runpy.run_path(str(app/'runtime_host.py'),run_name='__main__')
''')
    try:
        app.start();app.wait(lambda v:v['state']=='ready')
        app.wait(lambda v:(app.app/'blocked-schema-work').exists())
        end=time.monotonic()+16
        while time.monotonic()<end:
            value=app.read()
            if value.get('code')=='HOST_HEARTBEAT_TIMEOUT':break
            time.sleep(.1)
        assert value['code']=='HOST_HEARTBEAT_TIMEOUT'
        (artifact_directory('harmony-4b-probe-fix')/'prior-schema-work-observation.json').write_text(json.dumps(dict(
            scope='development-controlled-prior-schema-rebuild',deviceExecuted=False,priorVersion='0.13.2',
            schemaBuildDelaySeconds=13,watchdogTimeoutMs=10000,observedFailure=value['code']),indent=2)+'\n')
    finally:app.stop()


def test_real_host_idle_page_handoff_media_and_failed_probe_diagnostics(tmp_path,driver):
    app=Application(tmp_path,driver,'probe-steady')
    shutil.copytree(ROOT/'tests/fixtures/harmony/stage/python/project-page',app.app/'project-page',dirs_exist_ok=True)
    app.entry.write_text('''import tests
import runpy,sys,time
from pathlib import Path
from jsonschema import Draft202012Validator
from opendirector_contracts import ContractCatalog,ContractError
import opendirector_local.harmony as harmony
import opendirector_local.harmony_liveness as live
import opendirector_connection.discovery as discovery
from opendirector_connection.probes import probe_catalog
app=Path(__file__).parent
original=harmony.create_host_runtime

def create(*args,**kwargs):
 r=original(*args,**kwargs);probe_catalog()
 def forbidden(cls):raise AssertionError('full builtin catalog reconstructed after runtime creation')
 ContractCatalog.builtin=classmethod(forbidden)
 check=Draft202012Validator.check_schema
 def slow(schema,*a,**kw):
  if schema['$id'] not in {'urn:opendirector:contracts:v1:host','urn:opendirector:contracts:v1:core'}:
   time.sleep(13)
  return check(schema,*a,**kw)
 Draft202012Validator.check_schema=slow
 return r
harmony.create_host_runtime=create
request=discovery.request_json

def network(record,path,*a,**kw):
 if (app/'disconnect').exists():raise ContractError('HOST_UNAVAILABLE','controlled observer outage')
 return request(record,path,*a,**kw)
live.request_json=network;discovery.request_json=network
runpy.run_path(str(app/'runtime_host.py'),run_name='__main__')
''')
    challenges=[];timings=[];links=0;watch_started=None;media=None
    def sample():
        value=app.read();assert value['state']=='ready' and value['running'],value
        current=(value.get('liveness') or {}).get('challenge')
        if current and (not challenges or challenges[-1]!=current):challenges.append(current)
        if (value.get('probe') or {}).get('success'):timings.append(value['probe'])
    try:
        app.start();app.wait(lambda s:s['state']=='ready');watch_started=time.monotonic();due=watch_started
        # Each page link uses a new Python process, matching the native bridge.
        while time.monotonic()-watch_started<60:
            sample()
            if links<6 and time.monotonic()>=due:
                script='''import json,sys
from jsonschema import Draft202012Validator
from opendirector_contracts import ContractCatalog
from opendirector_local.harmony_connection import project_link
calls=[];check=Draft202012Validator.check_schema
Draft202012Validator.check_schema=lambda schema,*a,**kw:(calls.append(schema['$id']),check(schema,*a,**kw))[-1]
ContractCatalog.builtin=classmethod(lambda cls:(_ for _ in ()).throw(AssertionError('cold link built full catalog')))
link=project_link(sys.argv[1],sys.argv[2]);assert len(calls)==2
print(json.dumps(link))
'''
                started=time.monotonic();run=subprocess.run([sys.executable,'-c',script,str(app.files),str(app.cache)],capture_output=True,text=True,env=os.environ,timeout=10)
                assert run.returncode==0,run.stderr;link=json.loads(run.stdout)
                assert time.monotonic()-started<5
                with httpx.Client(trust_env=False,timeout=3) as browser:
                    base=link['url'].split('/bootstrap')[0];code=link['url'].split('#code=')[1]
                    assert browser.get(base+'/bootstrap').status_code==200
                    response=browser.post(base+'/api/v1/session/exchange',json=dict(contractVersion=1,code=code),headers={'Origin':base})
                    assert response.status_code==200
                    assert browser.get(base+'/project-check').status_code==200
                    assert browser.get(base+'/api/v1/capabilities').status_code==200
                links+=1;due=watch_started+links*8
            time.sleep(.2)
        assert links==6 and len(challenges)>=20
        with app.client() as c:
            request=str(uuid4());response=c.post('/api/v1/validation/media-4b-codecs/start',json=dict(contractVersion=1,requestId=request));assert response.status_code==200,response.text
            end=time.monotonic()+130
            while time.monotonic()<end:
                sample();media=c.get('/api/v1/validation/media-4b-codecs').json()
                if media['report']['status']!='running':break
                time.sleep(.5)
            assert media['report']['passed'] and len(media['report']['checks'])==10,media
        app.verify();sample()
        healthy_seconds=time.monotonic()-watch_started
        # Failure diagnostics must not be accepted as liveness by native watchdog.
        (app.app/'disconnect').write_text('controlled outage')
        end=time.monotonic()+15
        while time.monotonic()<end:
            final=app.read()
            if final.get('code')=='HOST_HEARTBEAT_TIMEOUT':break
            time.sleep(.2)
        assert final['code']=='HOST_HEARTBEAT_TIMEOUT'
        assert final['probe']['lastFailure']['code']=='HOST_UNAVAILABLE' and not final['probe']['success']
        out=dict(scope='development-real-native-idle-links-media',applicationVersion='0.13.3',deviceExecuted=False,
            idleSeconds=60,healthyObservedSeconds=healthy_seconds,coldLinkProcesses=links,uniqueHeartbeatChallenges=len(challenges),
            nonHostSchemaRebuildFaultSeconds=13,fullCatalogForbiddenAfterStartup=True,allCodecChecksPassed=media['report']['passed'],codecCheckCount=10,
            maxObservedProbeMs=max(t['attemptMs'] for t in timings),
            finalExpectedOutage=dict(code=final['code'],probe=final['probe']))
        (artifact_directory('harmony-4b-probe-fix')/'steady-observation.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n')
    finally:app.stop()
