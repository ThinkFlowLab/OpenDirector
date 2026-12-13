"""Priority restore and cooperative, bounded idle preparation on real SQLite projects."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from io import BytesIO
import json
import sqlite3
from threading import Event
from time import monotonic, sleep
from uuid import uuid4

import httpx
import pytest

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import data_directory, loads
from opendirector_local.bootstrap import create_runtime
from opendirector_local.lifecycle import HostLifecycle
from opendirector_local.transport import create_app
from packages.backend.tests.test_asset_publication import setup, registration
from packages.backend.tests.test_project_store import populate


class Preferences:
    def __init__(self,value):self.value=value
    def load(self):return deepcopy(self.value)
    def save(self,value):self.value=deepcopy(value)


def wait(predicate,timeout=5):
    deadline=monotonic()+timeout
    while not predicate():
        assert monotonic()<deadline,'Timed out waiting for idle preparation'
        sleep(.01)


@pytest.fixture
def host():
    runtime=create_runtime();host=HostLifecycle(runtime)
    host.loading.idle_seconds=0
    yield host
    host.finish();runtime.archives.close();runtime.project_archives.close()


def projects(host,count=5):
    ids=[host.runtime.projects.create('idle '+str(i))['id'] for i in range(count)]
    host.project_ids=set(ids);host.recent_project_ids=ids[:];host.last_project_id=ids[0]
    return ids


def hint(host,pid,busy,sequence=1,client=None):
    value=dict(contractVersion=1,projectId=pid,busy=busy,sequence=sequence,clientId=client or str(uuid4()))
    host.loading.activity(value)
    return value['clientId']


def test_restore_only_current_and_recovery_projects_before_ready(host,monkeypatch):
    ids=projects(host);host.workspace=Preferences(dict(formatVersion=1,projectIds=ids,lastProjectId=ids[0],recentProjectIds=ids))
    stage=host.runtime.projects.store.directory(ids[2])/'staging'/'uploads'
    stage.mkdir(parents=True);(stage/'pending.part').write_bytes(b'original upload')
    reads=[];original=host.runtime.projects.store._read
    def read(db,pid,**kwargs):reads.append(pid);return original(db,pid,**kwargs)
    monkeypatch.setattr(host.runtime.projects.store,'_read',read)
    host.restore()
    assert host.state=='ready' and set(host.runtime.projects.open_ids())=={ids[0],ids[2]}
    assert set(reads)=={ids[0],ids[2]}
    assert host.project_ids==set(ids) and host.workspace.value['projectIds']==sorted(ids)
    # Scheduler/control discovery must not force full reads of terminal/empty projects.
    host.jobs._candidates();host.jobs.controls._pending();host.jobs.controls._recover_running()
    assert set(reads)=={ids[0],ids[2]}


def test_terminal_jobs_without_optional_control_history_do_not_force_restoration(host,monkeypatch):
    state=loads((data_directory('examples')/'complete-project.example.json').read_bytes())
    session=populate(host.runtime.projects.store,state)
    pid=state['project']['id'];session.close()
    assert all(job['status']=='succeeded' and 'controlRequests' not in job for job in state['jobs'])
    def no_full_read(*_args,**_kwargs):raise AssertionError('Discovery must not materialize completed job projects')
    monkeypatch.setattr(host.runtime.projects,'read',no_full_read)
    assert not host.jobs.needs_recovery(pid)
    host.jobs.start()
    assert pid not in host.runtime.projects.open_ids() and not host.jobs.issues


def test_scan_of_old_running_snapshot_cannot_recover_a_finished_job(host,monkeypatch):
    state=loads((data_directory('examples')/'complete-project.example.json').read_bytes())
    session=populate(host.runtime.projects.store,state);session.close()
    pid=state['project']['id'];before=host.runtime.projects.read(pid);stale=deepcopy(before)
    old=stale['jobs'][0];old.update(status='running',executionId=str(uuid4()))
    manager=host.jobs;manager._owned.add(old['executionId']);manager._recovered.add(pid)
    manager._scan_all=False;manager._next_scan=monotonic()+30;manager._dirty.add(pid)
    original=host.runtime.projects.read;observations=[]
    def once(identity):
        observations.append(identity)
        return stale if len(observations)==1 else original(identity)
    monkeypatch.setattr(host.runtime.projects,'read',once)
    assert manager._candidates()==[] and not manager.issues
    assert original(pid)==before and len(observations)>=2


def test_idle_preparation_reuses_validation_and_preserves_database_and_workspace(host,monkeypatch):
    ids=projects(host);host.runtime.projects.open(ids[0]);host.loading.max_projects=2
    host.workspace=Preferences(dict(formatVersion=1,projectIds=sorted(ids),lastProjectId=ids[0],recentProjectIds=ids))
    before=deepcopy(host.workspace.value)
    store=host.runtime.projects.store;paths={pid:store._database(pid).read_bytes() for pid in ids}
    reads=[];original=store._read
    def read(db,pid,**kwargs):reads.append(pid);return original(db,pid,**kwargs)
    monkeypatch.setattr(store,'_read',read)
    host.loading.start();wait(lambda:len(host.loading.ready)==2)
    assert list(host.loading.ready)==ids[1:3] and host.state=='ready'
    assert host.runtime.projects.open_ids()==[ids[0]]
    assert host.workspace.value==before and all(store._database(pid).read_bytes()==raw for pid,raw in paths.items())
    prepared=host.loading.ready[ids[1]][0]
    session=host.runtime.projects.open(ids[1])
    assert session is prepared and not session.parked and reads.count(ids[1])==1
    assert host.runtime.projects.open(ids[1]) is session and reads.count(ids[1])==1


def test_preparation_pauses_for_interaction_without_blocking_current_reads_or_writes(host,monkeypatch):
    one,two=projects(host,2);host.runtime.projects.open(one)
    entered,release,continued=Event(),Event(),Event();store=host.runtime.projects.store;original=store.prepare_open
    def prepare(pid,checkpoint):
        entered.set();assert release.wait(5);checkpoint();continued.set()
        return original(pid,checkpoint)
    monkeypatch.setattr(store,'prepare_open',prepare)
    host.loading.start();assert entered.wait(3)
    client=hint(host,one,True);release.set()
    assert not continued.wait(.1)
    with ThreadPoolExecutor() as pool:
        result=pool.submit(host.work,host.runtime.projects.rename,one,'edited while warming',1).result(2)
    assert result['name']=='edited while warming' and host.state=='ready'
    hint(host,one,False,2,client);assert continued.wait(3)
    wait(lambda:two in host.loading.ready)


def test_switch_promotes_same_inflight_preparation_and_joins_once(host,monkeypatch):
    one,two=projects(host,2);host.runtime.projects.open(one)
    entered,release=Event(),Event();store=host.runtime.projects.store;original=store.prepare_open;seen=[]
    def prepare(pid,checkpoint):
        seen.append(pid);entered.set();assert release.wait(5)
        return original(pid,checkpoint)
    monkeypatch.setattr(store,'prepare_open',prepare)
    host.loading.start();assert entered.wait(3)
    hint(host,one,True)
    with ThreadPoolExecutor(2) as pool:
        opening=pool.submit(host.work,host.open_project,two,explicit=False)
        wait(lambda:two in host.loading.promoted)
        assert pool.submit(host.runtime.projects.read,one).result(1)['project']['id']==one
        release.set();assert opening.result(3)['project']['id']==two
    assert seen==[two] and two not in host.loading.ready and two not in host.loading.promoted


def test_switch_to_another_project_does_not_wait_for_background_target(host,monkeypatch):
    one,two,three=projects(host,3);host.runtime.projects.open(one)
    entered,release=Event(),Event();store=host.runtime.projects.store;original=store.prepare_open
    def prepare(pid,checkpoint):
        entered.set();assert release.wait(5);return original(pid,checkpoint)
    monkeypatch.setattr(store,'prepare_open',prepare)
    host.loading.start();assert entered.wait(3)
    try:
        with ThreadPoolExecutor() as pool:
            assert pool.submit(host.work,host.open_project,three,explicit=False).result(2)['project']['id']==three
        assert host.loading.current==two
    finally:release.set()


@pytest.mark.parametrize('change',['raw_sql','replacement','invalid_sql'])
def test_changed_prepared_database_never_inherits_stale_validation(host,change):
    one,two=projects(host,2);store=host.runtime.projects.store
    prepared=store.prepare_open(two,lambda:None);host.loading.ready[two]=(prepared,1)
    path=store._database(two)
    if change=='replacement':
        old=path.with_suffix('.old');path.rename(old);path.write_bytes(old.read_bytes())
    with sqlite3.connect(path) as db:
        value=json.loads(db.execute('SELECT payload FROM project_header').fetchone()[0])
        value['name']='external edit'
        if change=='invalid_sql':value['revision']=0
        db.execute('UPDATE project_header SET payload=?',(json.dumps(value),))
    if change=='invalid_sql':
        with pytest.raises(ContractError,match='SCHEMA_VALIDATION_FAILED'):host.runtime.projects.open(two)
        assert two not in host.runtime.projects.open_ids() and prepared.closed
    else:
        opened=host.runtime.projects.open(two)
        assert opened.snapshot()['project']['name']=='external edit'
        assert (opened is prepared)==(change=='raw_sql')
        assert opened.snapshot()['changeCursor']==0  # Raw writes did not bump it.


def test_prepared_connection_has_no_write_ownership_and_can_be_cancelled_without_publication(host):
    one,two=projects(host,2);store=host.runtime.projects.store
    prepared=store.prepare_open(two,lambda:None)
    try:
        with pytest.raises(ContractError,match='PROJECT_NOT_OPEN'):
            with prepared.transaction():pass
        with pytest.raises(sqlite3.OperationalError,match='readonly'):
            prepared.connection.execute('DELETE FROM project_header')
        # The parked connection does not hold a project.lock or a read transaction.
        other=store.open(two)
        with other.transaction() as tx:tx.rename('independent writer',1)
        other.close()
    finally:prepared.close()
    assert store.inspect(two)['project']['name']=='independent writer'


def test_asset_changes_after_preparation_are_still_reported_on_formal_open(host):
    runtime=host.runtime;project,node=setup(runtime);pid=project['id']
    upload=runtime.assets.upload(pid,'text',BytesIO(b'original screenshot notes'))
    runtime.commands.submit(registration(project,node,upload))
    state=runtime.projects.read(pid);runtime.projects.close_all()
    prepared=runtime.projects.store.prepare_open(pid,lambda:None)
    runtime.assets.prepare_project(pid,prepared,lambda:None)
    host.loading.ready[pid]=(prepared,1)
    path=runtime.projects.store.directory(pid)/'assets'/state['assets'][0]['id']
    path.write_bytes(b'changed bytes')
    host.open_project(pid)
    assert {'projectId':pid,'code':'ASSET_FILE_CORRUPT'} in host.issues
    with pytest.raises(ContractError,match='ASSET_FILE_CORRUPT'):runtime.assets.open_content(pid,state['assets'][0]['id'])


def test_cache_limits_include_retired_loaded_projects_and_protect_current_and_explicit(host):
    ids=projects(host,7);host.loading.max_projects=2
    for pid in ids:host.runtime.projects.open(pid)
    host.loading.explicit.add(ids[1]);host.loading.retired.update(ids)
    host.loading._trim()
    assert set(host.runtime.projects.open_ids())==set(ids[:4])
    assert host.project_ids==set(ids)  # Cache eviction is not a user close.
    assert not host.runtime.projects._sessions[ids[0]].closed


def test_oversized_project_not_retained_but_foreground_open_is_available(host):
    one,two=projects(host,2);host.runtime.projects.open(one);host.loading.max_bytes=1
    host.loading.start();wait(lambda:two in host.loading.skipped)
    assert two not in host.loading.ready
    assert host.work(host.open_project,two,explicit=False)['project']['id']==two


@pytest.mark.parametrize('mode',['save','request','job','agent','archive','playback','cooldown'])
def test_busy_signals_defer_background_admission(host,mode):
    one,two=projects(host,2);host.runtime.projects.open(one)
    if mode=='save':host._work=1
    elif mode=='request':host._requests=1
    elif mode=='job':host.jobs._ready[(one,str(uuid4()))]=1
    elif mode=='agent':host.agent.owned['busy']=object()
    elif mode=='archive':host.runtime.project_archives.running['busy']=object()
    elif mode=='playback':hint(host,one,True)
    else:host.loading.idle_seconds=30
    try:
        host.loading.start();sleep(.2)
        assert host.loading.current is None and not host.loading.ready
    finally:
        host._requests=host._work=0;host.jobs._ready.clear();host.agent.owned.clear();host.runtime.project_archives.running.clear()


def test_client_release_is_sequenced_and_expired_playback_does_not_pause_forever(host):
    one,two=projects(host,2);client=hint(host,one,True,2)
    hint(host,None,False,3,client);hint(host,one,True,2,client)
    assert not host.loading._busy()
    hint(host,one,True,4,client)
    assert host.loading._busy()
    with host.loading.condition:host.loading.clients[client]=(one,monotonic()-1,True,4)
    assert not host.loading._busy()  # Also expires while no preparation is running.
    host.loading._checkpoint(two)
    assert not host.loading._busy()


@pytest.mark.parametrize('action',['exclusive','stop','close'])
def test_directory_moves_and_shutdown_drain_paused_readers(host,monkeypatch,action):
    one,two=projects(host,2);host.runtime.projects.open(one)
    entered=Event();store=host.runtime.projects.store;original=host.assets.prepare_project;prepared=[]
    def prepare(pid,session,checkpoint):
        prepared.append(session);hint(host,one,True);entered.set();checkpoint()
        return original(pid,session,checkpoint)
    monkeypatch.setattr(host.assets,'prepare_project',prepare)
    host.loading.start();assert entered.wait(3)
    if action=='exclusive':
        def move():
            assert host.loading.current is None and not host.loading.ready
            root=store.directory(two);temporary=root.with_name('.temporary-test-move')
            root.rename(temporary);temporary.rename(root)
        host.exclusive_work(move)
    elif action=='stop':
        host.loading.close();assert not host.loading.thread.is_alive()
    else:
        host.close_project(two);assert two not in host.project_ids
    assert not host.loading.ready and host.loading.current is None and prepared[0].closed


def test_activity_route_requires_auth_csrf_and_never_writes_project_facts(host):
    one,two=projects(host,2);app=create_app(host.runtime,controller=host)
    before=host.runtime.projects.read(one)
    value=dict(contractVersion=1,clientId=str(uuid4()),projectId=one,busy=True,sequence=1)
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1') as client:
            assert (await client.post('/api/v1/workspace/activity',json=value)).status_code==401
            cookie,csrf=host.auth.exchange(host.auth.bootstrap());client.cookies.set(host.auth.cookie_name,cookie)
            assert (await client.post('/api/v1/workspace/activity',json=value,headers={'Origin':'http://127.0.0.1'})).status_code==403
            headers={'Origin':'http://127.0.0.1','X-OpenDirector-CSRF':csrf}
            assert (await client.post('/api/v1/workspace/activity',json=value,headers=headers)).status_code==200
            assert (await client.post('/api/v1/workspace/activity',json=dict(value,busy='yes'),headers=headers)).status_code==400
    asyncio.run(run())
    assert host.runtime.projects.read(one)==before and host.loading._busy()
