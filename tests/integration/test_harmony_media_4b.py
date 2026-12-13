"""Formal Harmony media composition with real local tools, never device claims."""

from tests.support.artifacts import artifact_directory
from pathlib import Path
import json
from uuid import uuid4
import pytest
from tests.integration.test_harmony_media_4a import media_runtime

ROOT=Path(__file__).resolve().parents[2]

def test_complete_formal_media_checks(media_runtime):
    r=media_runtime;r.jobs.start();s=r.edit_validation;identity=str(uuid4());s.start(identity,lambda fn:fn());s.thread.join(240)
    value=s.read();(artifact_directory('harmony-4b-edit')/'first-run.json').write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    assert not s.thread.is_alive(),value
    assert value['report']['status']=='finished' and value['report']['passed'],value
    assert len(value['report']['checks'])==27 and value['report']['formalRenderJobs']==0
    assert len(value['jobs'])==21
    assert s.start(identity,lambda fn:pytest.fail('Acknowledged check replayed'))['report']['passed']
    assert len(r.projects.list_projects()['projects'])==1
    from opendirector_local.harmony_media_edits import MediaEditValidation
    import time
    reopened=MediaEditValidation(r,s.bundle)
    assert reopened.read()['report']['passed'] and reopened.start(identity,lambda fn:pytest.fail('Persisted check replayed'))['report']['passed']
    second=str(uuid4());s.start(second,lambda fn:(time.sleep(.2),fn()));s.stop(second);s.thread.join(10)
    assert s.read()['report']['status']=='stopped'
    assert s.start(identity,lambda fn:pytest.fail('Historical check replayed'))['report']['passed']
    assert s.read()['report']['requestId']==second and len(r.projects.list_projects()['projects'])==1


def test_public_preview_routes_validate_cache_hits_and_formal_commands(media_runtime):
    import asyncio
    import httpx
    from opendirector_local.host_transport import create_host_app
    from opendirector_local.lifecycle import HostLifecycle
    from opendirector_contracts import ContractError
    r=media_runtime;f=r.media_validation.fixture();pid=f['projectId'];controller=HostLifecycle(r,url='http://127.0.0.1:8765');app=create_host_app(r,controller=controller,restore=False)
    headers={'Authorization':'Bearer '+controller.auth.token}
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url=controller.url,headers=headers) as c:
            video=next(i for i in f['items'] if i['kind']=='video');audio=next(i for i in f['items'] if i['kind']=='audio')
            base=f'/api/v1/projects/{pid}/assets/'
            thumb=await c.get(base+video['assetId']+'/thumbnail');assert thumb.status_code==200 and thumb.content.startswith(b'\x89PNG')
            assert (await c.get(base+video['assetId']+'/thumbnail',headers={'If-None-Match':thumb.headers['etag']})).status_code==304
            timing=(await c.get(base+video['assetId']+'/video-frames')).json();tick=timing['positions'][-1]
            assert (await c.get(base+video['assetId']+'/frame',params={'tick':tick})).status_code==200
            assert (await c.get(base+video['assetId']+'/frame',params={'tick':tick+1})).status_code==400
            wave=await c.get(base+audio['assetId']+'/waveform');assert wave.status_code==200 and wave.json()['waveform']['peaks']
            assert (await c.get(base+video['assetId']+'/waveform')).status_code==400
            source=r.projects.store.directory(pid)/'assets'/video['assetId'];saved=source.with_suffix('.saved');source.rename(saved)
            try:
                # ETag/cache availability never makes a missing source valid.
                assert (await c.get(base+video['assetId']+'/thumbnail',headers={'If-None-Match':thumb.headers['etag']})).status_code==404
            finally:saved.rename(source)
            response=await c.post('/api/v1/query',json=dict(contractVersion=1,projectId=pid,query='media.edit_context',payload=dict(nodeId=video['nodeId'])))
            assert response.status_code==200 and all(o['available'] for o in response.json()['operations'])
            challenge=str(uuid4());assert (await c.get('/api/v1/host/liveness',params={'challenge':challenge})).json()['challenge']==challenge
            caps=(await c.get('/api/v1/capabilities')).json();assert 'media.edit' in json.dumps(caps)
    asyncio.run(scenario())


def test_faults_are_scoped_to_original_operation_and_unrelated_job_still_edits(media_runtime):
    r=media_runtime;r.jobs.start();f=r.media_validation.fixture();item=next(i for i in f['items'] if i['kind']=='image')
    s=r.edit_validation
    s.report=dict(requestId=str(uuid4()),projectId=f['projectId'],operations={},jobIds=[],checks=[],fixture=dict(projectId=f['projectId'],items=[]),status='running')
    op=dict(key='image.transform',rotation=90,flipHorizontal=False,flipVertical=False,rectangle=dict(x=0,y=0,width=50,height=60))
    # One explicitly armed original write fails; the other uses the real runner.
    one=s._edit('bad',item,op,'failed_encode');two=s._edit('good',item,op)
    assert s._await(one,'failed')['task']['job']['outputs']==[]
    assert s._await(two)['task']['job']['outputs']
    assert r.jobs.accepting
