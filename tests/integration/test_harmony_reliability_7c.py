"""Public HTTP responsiveness with real model stores on both compositions."""
import asyncio
from contextlib import contextmanager
from threading import Event, Timer
import time
from uuid import uuid4

import httpx
import pytest
from opendirector_local.bootstrap import create_runtime
from opendirector_local.harmony_paths import HarmonyApplicationPaths
from opendirector_local.harmony_workbench import create_workbench_runtime
from opendirector_local.transport import create_app
from packages.backend.tests.test_models import config, save
from tests.fixtures.harmony.credentials import MemoryVault


@pytest.fixture(params=['original', 'harmony'])
def runtime(request, tmp_path):
    files=tmp_path/'files'; cache=tmp_path/'cache'; files.mkdir(); cache.mkdir()
    r=(create_workbench_runtime(files,cache,media_bundle=tmp_path/'media',credential_vault=MemoryVault()) if request.param=='harmony'
       else create_runtime(paths=HarmonyApplicationPaths(files,cache)))
    try: yield r
    finally:
        r.agent_engine.close(); r.jobs.stop(); r.archives.close(); r.processes.shutdown(); r.projects.close_all()


def test_slow_model_settings_leave_http_liveness_available_and_keep_one_receipt(runtime):
    r=runtime; first=save(r)['catalog']; model=first['models'][0]
    app=create_app(r); host=app.state.host
    entered=Event(); release=Event(); transaction=r.models.store.transaction
    @contextmanager
    def slow_transaction():
        entered.set(); release.wait(2)
        with transaction() as tx: yield tx
    r.models.store.transaction=slow_transaction
    value=dict(contractVersion=1,action='save',operationId=str(uuid4()),expectedRevision=first['revision'],
               config=config(id=model['id'],keyAction='keep',apiKey='',modelName='saved-once'),testToken=None)
    # Release from another thread even if the HTTP event loop is blocked.
    timer=Timer(.8,release.set); timer.start()
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1',
                                     headers={'Authorization':'Bearer '+host.auth.token}) as c:
            started=time.monotonic(); action=asyncio.create_task(c.post('/api/v1/models/actions',json=value))
            while not entered.is_set(): await asyncio.sleep(.005)
            health=await c.get('/api/v1/host/liveness',params={'challenge':str(uuid4())})
            assert health.status_code==200 and health.json()['instanceId']==host.instance_id
            assert time.monotonic()-started<.4, 'Model settings blocked the HTTP event loop'
            assert not action.done()
            release.set(); response=await action; assert response.status_code==200
            receipt=response.json()
            assert (await c.post('/api/v1/models/actions',json=value)).json()==receipt
            assert receipt['catalog']['revision']==first['revision']+1
            assert receipt['catalog']['models'][0]['id']==model['id']
    try: asyncio.run(scenario())
    finally: release.set(); timer.join(); r.models.store.transaction=transaction


def test_disconnected_model_observer_keeps_work_tracked_until_store_is_released(runtime):
    r=runtime; first=save(r)['catalog']; app=create_app(r); host=app.state.host
    entered=Event(); release=Event(); transaction=r.models.store.transaction
    @contextmanager
    def slow_transaction():
        entered.set(); release.wait(2)
        with transaction() as tx: yield tx
    r.models.store.transaction=slow_transaction
    timer=Timer(.8,release.set); timer.start()
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1',
                                     headers={'Authorization':'Bearer '+host.auth.token}) as c:
            request=asyncio.create_task(c.post('/api/v1/models/actions',json=dict(
                contractVersion=1,action='operation',operationId=str(uuid4()))))
            while not entered.is_set(): await asyncio.sleep(.005)
            assert host._work==1, 'Model operation lifetime is not tracked by the host'
            request.cancel()
            try: await request
            except asyncio.CancelledError: pass
            assert host._work==1
            release.set()
            until=time.monotonic()+2
            while host._work and time.monotonic()<until: await asyncio.sleep(.01)
            assert host._work==0
    try: asyncio.run(scenario())
    finally: release.set(); timer.join(); r.models.store.transaction=transaction
    assert r.models.listing()==first
