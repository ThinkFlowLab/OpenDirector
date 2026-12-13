"""Durable playback observations over real formal outputs; never device acceptance."""

from tests.support.artifacts import artifact_directory
from copy import deepcopy
import json
from pathlib import Path
from uuid import uuid4
import pytest
from opendirector_contracts import ContractError
from tests.integration.test_harmony_media_4a import media_runtime

ROOT=Path(__file__).resolve().parents[2]
def source(r):
    r.jobs.start();s=r.timeline_validation;s.start(str(uuid4()),lambda f:f());s.thread.join(180)
    assert s.report['passed'],s.report
    return s

def event(kind='media',mode='export',**detail):return dict(id=str(uuid4()),at=10000,kind=kind,mode=mode,detail=detail or dict(event='play'))

def test_requires_completed_4c_without_creating_any_project(media_runtime):
    r=media_runtime;s=r.playback_validation
    with pytest.raises(ContractError,match='CAPABILITY_UNAVAILABLE'):s.attach(str(uuid4()))
    assert not r.projects.list_projects()['projects']


def test_attach_events_validation_idempotency_and_durable_reopen(media_runtime):
    r=media_runtime;source(r);s=r.playback_validation;before=r.projects.read(r.timeline_validation.report['projectId']);identity=str(uuid4())
    first=s.attach(identity);assert first['report']['sourceUnchanged']
    assert s.attach(identity)['report']['sourceUnchanged'];assert before==r.projects.read(before['project']['id'])
    e=event();assert s.append(identity,[e,e])['accepted']==1
    assert s.append(identity,[e])['accepted']==0
    changed=deepcopy(e);changed['detail']['event']='pause'
    with pytest.raises(ContractError,match='REQUEST_ID_REUSED'):s.append(identity,[changed])
    bad=event('sample','timeline',media=[dict(key={},readyState=4)],clockPlaying=True)
    with pytest.raises(ContractError):s.append(identity,[event(),bad])
    with pytest.raises(ContractError):s.append(identity,[event('control',event={})])
    assert s.read()['report']['totalEvents']==1
    sample=event('sample','timeline',event='sample',clockPlaying=True,media=[dict(key='audio:voice',time=2.01,target=2.02,rate=1,paused=False,seeking=False,warming=False,readyState=4,graphConnected=True,gain=.6,graphError=None)])
    s.append(identity,[sample,event('cleanup','timeline',event='timeline-disposed',contextState='closed',playingAfterPause=0,sourcesRemaining=0,framesStopped=True,errors=[])])
    from opendirector_local.harmony_playback import PlaybackValidation
    reopened=PlaybackValidation(r,s.probe.bundle);data=reopened.read()
    assert data['report']['totalEvents']==3 and data['report']['sourceUnchanged']
    assert data['evidence']['graphConnectedKeys']==['audio:voice'] and data['evidence']['drift']['samples']==1
    assert abs(data['evidence']['drift']['maxSeconds']-.01)<1e-6
    assert data['exitEvidence']['status']=='pending' and before==r.projects.read(before['project']['id'])
    failed=deepcopy(sample['detail']['media'][0]);failed.update(assetId=str(uuid4()),kind='video',sourceUrl='/api/v1/projects/example/assets/example/content',networkState=3,mediaError=dict(code=4,message='controlled format error'))
    failure=event('notification','timeline',event='failure',error='controlled format error',triggerKey=failed['key'],clockPlaying=False,media=[failed])
    assert reopened.append(identity,[failure])['accepted']==1
    assert reopened.append(identity,[failure])['accepted']==0
    persisted=PlaybackValidation(r,s.probe.bundle).read()
    assert persisted['evidence']['failureSnapshots'][-1]['detail']['media'][0]['assetId']==failed['assetId']
    assert persisted['evidence']['failureSnapshots'][-1]['detail']['media'][0]['mediaError']['code']==4
    bad=deepcopy(failure);bad['id']=str(uuid4());bad['detail']['media'][0]['mediaError']['code']={}
    with pytest.raises(ContractError):reopened.append(identity,[bad])
    (artifact_directory('harmony-4d')/'backend-observation.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')


def test_real_owned_render_cancel_does_not_publish_outputs(media_runtime):
    r=media_runtime;r.jobs.start();p=r.playback_validation.probe;identity=str(uuid4())
    p.start_probe(identity,'cancel',lambda f:f());p.thread.join(40)
    data=p.read();assert data['report']['passed'],data
    assert data['report']['childrenReaped'] and data['report']['ownedChildPids']
    assert len(data['jobs'])==1 and data['jobs'][0]['job']['status']=='cancelled' and not data['jobs'][0]['job']['outputs']
    assert p.start_probe(identity,'cancel',lambda _:pytest.fail('Original render replayed'))['report']['passed']
    assert all(not c['running'] for c in r.processes.observation()['children'])
    (artifact_directory('harmony-4d')/'cancel-observation.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')


def test_explicit_stop_of_exit_probe_preserves_the_cancelled_job(media_runtime):
    import time
    r=media_runtime;r.jobs.start();p=r.playback_validation.probe;identity=str(uuid4())
    p.start_probe(identity,'exit',lambda f:f());deadline=time.monotonic()+30
    while p.report.get('phase')!='ready-to-exit' and time.monotonic()<deadline:time.sleep(.05)
    assert p.report.get('phase')=='ready-to-exit',p.read()
    p.stop(identity);p.thread.join(10);deadline=time.monotonic()+10;data=p.read()
    while data['jobs'][0]['job']['status']!='cancelled' and time.monotonic()<deadline:
        time.sleep(.05);data=p.read()
    assert data['report']['status']=='stopped',data
    assert len(data['jobs'])==1 and data['jobs'][0]['job']['status']=='cancelled'
    assert not data['jobs'][0]['job']['outputs']
    assert all(not child['running'] for child in r.processes.observation()['children'])
