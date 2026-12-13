import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from io import BytesIO
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from threading import Event,Thread
import time
from urllib.parse import urlsplit,parse_qs
from uuid import uuid4

import httpx
import pytest
from playwright.sync_api import sync_playwright

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import data_directory,loads
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import (discover,discovery_path,verified_instance,request_json,
    read_private_json,owner_lock_held,application_paths)
from opendirector_local.bootstrap import create_runtime
from opendirector_local.lifecycle import HostLifecycle
from opendirector_local.platform import LinuxHostPlatform,WorkspaceState
from opendirector_local.security import SessionAuthority
from opendirector_local.transport import create_app
from opendirector_backend.infrastructure.processes import LinuxProcessRunner
from opendirector_backend.kernel.commands import request_fingerprint

ROOT=Path(__file__).resolve().parents[2]


def creation():
    return {'contractVersion':1,'projectId':None,'operationId':str(uuid4()),'command':'project.create',
        'expectedVersions':[],'payload':{'name':'生命周期工程'}}


@pytest.fixture
def app():
    runtime=create_runtime()
    app=create_app(runtime)
    yield app,runtime
    runtime.projects.close_all()


@pytest.fixture
def host():
    control=HostControl()
    yield control
    try:control.stop(timeout=10)
    except ContractError:pass


@pytest.mark.parametrize('path,method',[
    ('/api/v1/capabilities','GET'),('/api/v1/host/status','GET'),('/api/v1/projects','GET'),
    ('/api/v1/commands','POST'),('/api/v1/workspace/start/complete','POST'),('/api/v1/projects/00000000-0000-4000-8000-000000000001/uploads?kind=text','POST'),
    ('/api/v1/projects/00000000-0000-4000-8000-000000000001/assets/00000000-0000-4000-8000-000000000002/content','GET')])
def test_private_apis_require_credentials_before_work_is_admitted(app,path,method):
    application,runtime=app
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),base_url='http://127.0.0.1') as client:
            response=await client.request(method,path)
            assert response.status_code==401 and response.json()['code']=='UNAUTHORIZED'
            assert (await client.get('/api/v1/health')).status_code==200
            assert runtime.projects.list_projects()['projects']==[]
    asyncio.run(check())


def test_browser_bootstrap_is_one_use_and_cookie_mutations_require_csrf(app):
    application,runtime=app
    authority=application.state.host.auth
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),base_url='http://127.0.0.1') as client:
            started=await client.post('/api/v1/host/bootstrap',json={'contractVersion':1},headers={'Authorization':'Bearer '+authority.token})
            code=parse_qs(urlsplit(started.json()['url']).fragment)['code'][0]
            exchanged=await client.post('/api/v1/session/exchange',json={'contractVersion':1,'code':code},headers={'Origin':'http://127.0.0.1'})
            assert exchanged.status_code==200 and 'HttpOnly' in exchanged.headers['set-cookie'] and 'SameSite=strict' in exchanged.headers['set-cookie']
            csrf=exchanged.json()['csrfToken']
            assert (await client.get('/api/v1/capabilities')).status_code==200
            assert (await client.post('/api/v1/commands',json=creation(),headers={'Origin':'http://127.0.0.1'})).status_code==403
            assert (await client.post('/api/v1/workspace/start/complete',json={'contractVersion':1,'projectId':'00000000-0000-4000-8000-000000000001'},headers={'Origin':'http://127.0.0.1'})).status_code==403
            headers={'Origin':'http://127.0.0.1','X-OpenDirector-CSRF':csrf}
            assert (await client.post('/api/v1/commands',json=creation(),headers=headers)).json()['outcome']=='applied'
            reused=await client.post('/api/v1/session/exchange',json={'contractVersion':1,'code':code},headers={'Origin':'http://127.0.0.1'})
            assert reused.status_code==401 and reused.json()['code']=='BOOTSTRAP_EXPIRED'
            foreign=await client.get('/api/v1/capabilities',headers={'Origin':'https://example.com'})
            assert foreign.status_code==403
    asyncio.run(check())


def test_bootstrap_expiration_and_session_rejection_after_instance_rotation():
    old=SessionAuthority(str(uuid4()))
    code=old.bootstrap();old._codes[code]=time.monotonic()-1
    with pytest.raises(ContractError,match='BOOTSTRAP_EXPIRED'):old.exchange(code)
    cookie,_=old.exchange(old.bootstrap())
    headers={'cookie':old.cookie_name+'='+cookie}
    assert old.authenticate(headers)[0]=='cookie'
    with pytest.raises(ContractError,match='UNAUTHORIZED'):SessionAuthority(str(uuid4())).authenticate(headers)


def test_explicit_development_origin_is_supported_without_allowing_other_origins():
    runtime=create_runtime()
    controller=HostLifecycle(runtime,url='http://127.0.0.1:8765',dev_origins=['http://127.0.0.1:5173'])
    application=create_app(runtime,controller=controller)
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),base_url='http://127.0.0.1:8765',
            headers={'Authorization':'Bearer '+controller.auth.token}) as client:
            allowed=await client.post('/api/v1/commands',json=creation(),headers={'Origin':'http://127.0.0.1:5173'})
            assert allowed.status_code==200 and allowed.headers['access-control-allow-origin']=='http://127.0.0.1:5173'
            denied=await client.post('/api/v1/commands',json=creation(),headers={'Origin':'http://127.0.0.1:5174'})
            assert denied.status_code==403
    try:asyncio.run(check())
    finally:runtime.projects.close_all()


def test_shutdown_waits_for_actual_worker_and_closes_project_afterwards():
    runtime=create_runtime();controller=HostLifecycle(runtime)
    project=runtime.projects.create('drain')
    runtime.projects.open(project['id'])
    entered,release,finished=Event(),Event(),Event()
    def write():
        entered.set()
        assert release.wait(5)
        with runtime.projects.open(project['id']).transaction() as tx:tx.rename('committed before close',1)
    worker=Thread(target=lambda:controller.work(write));worker.start()
    assert entered.wait(5)
    with pytest.raises(ContractError,match='PROJECT_BUSY'):controller.close_project(project['id'])
    controller.begin_stop()
    with pytest.raises(ContractError,match='HOST_STOPPING'):controller.work(lambda:None)
    closer=Thread(target=lambda:(controller.finish(),finished.set()));closer.start()
    assert not finished.wait(.05)
    release.set();worker.join(timeout=5);closer.join(timeout=5)
    assert finished.is_set() and controller.state=='stopped'
    assert runtime.projects.store.inspect(project['id'])['project']['name']=='committed before close'
    runtime.projects.store.open(project['id']).close()


def test_disconnected_http_observer_does_not_cancel_accepted_work_or_close_its_database():
    from opendirector_backend.kernel.commands import CommandDefinition,CommandResult,COMMANDS
    runtime=create_runtime();project=runtime.projects.create('disconnected')
    entered,release,finished=Event(),Event(),Event()
    def handler(transaction,request):
        entered.set();assert release.wait(5)
        transaction.rename('committed after disconnect',1)
        return CommandResult()
    runtime.commands.definitions['project.rename']=CommandDefinition('project.rename',COMMANDS+'ProjectRenameCommand',handler)
    application=create_app(runtime);controller=application.state.host
    request={'contractVersion':1,'operationId':str(uuid4()),'projectId':project['id'],'command':'project.rename',
        'expectedVersions':[{'objectType':'project','id':project['id'],'revision':1}],'payload':{'name':'ignored by test handler'}}
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),base_url='http://127.0.0.1',
            headers={'Authorization':'Bearer '+controller.auth.token}) as client:
            observer=asyncio.create_task(client.post('/api/v1/commands',json=request))
            assert await asyncio.to_thread(entered.wait,5)
            observer.cancel()
            with pytest.raises(asyncio.CancelledError):await observer
            controller.begin_stop()
            closer=Thread(target=lambda:(controller.finish(),finished.set()));closer.start()
            assert not await asyncio.to_thread(finished.wait,.05)
            release.set();await asyncio.to_thread(closer.join,5)
    asyncio.run(check())
    assert finished.is_set()
    assert runtime.projects.store.inspect(project['id'])['project']['name']=='committed after disconnect'
    assert runtime.projects.store.operation(project['id'],request['operationId'])['receipt']['outcome']=='applied'


def test_managed_child_is_terminated_and_reaped_on_shutdown():
    runner=LinuxProcessRunner();errors=[]
    def execute():
        try:runner.run([sys.executable,'-c','import time;time.sleep(60)'],timeout=30)
        except ContractError as error:errors.append(error.code)
    worker=Thread(target=execute);worker.start()
    deadline=time.monotonic()+5
    while not runner._children:
        assert time.monotonic()<deadline;time.sleep(.01)
    children=list(runner._children)
    runner.shutdown();worker.join(timeout=5)
    assert not worker.is_alive() and errors==['HOST_STOPPING']
    assert all(child.poll() is not None for child in children)
    assert not runner._children


def test_private_metadata_and_unknown_workspace_formats_are_preserved(tmp_path):
    platform=LinuxHostPlatform();path=tmp_path/'private'/'state.json'
    platform.write_private(path,{'value':1})
    assert path.stat().st_mode&0o777==0o600 and path.parent.stat().st_mode&0o777==0o700
    path.chmod(0o644)
    with pytest.raises(ContractError,match='INVALID_DISCOVERY'):read_private_json(path)
    link=tmp_path/'link';link.symlink_to(path)
    with pytest.raises(ContractError,match='INVALID_DISCOVERY'):read_private_json(link)
    workspace=WorkspaceState(application_paths(),platform)
    platform.write_private(workspace.path,{'formatVersion':999,'projectIds':[]})
    before=workspace.path.read_bytes()
    with pytest.raises(ContractError):workspace.load()
    workspace.save({'formatVersion':1,'projectIds':[]})
    assert workspace.path.read_bytes()==before


def test_real_host_is_discovered_reused_and_stopped_with_locks_released(host):
    first=host.start(timeout=15)
    record=discover()
    assert owner_lock_held() and record['state']=='ready'
    assert discovery_path().stat().st_mode&0o777==0o600
    assert LocalClient().read('/api/v1/capabilities','CapabilityCatalog')['contractVersion']==1
    repeated=host.start(timeout=5)
    assert repeated['reused'] and repeated['instanceId']==first['instanceId']
    second=subprocess.run([sys.executable,'-m','opendirector_local'],capture_output=True,text=True,timeout=15)
    assert second.returncode==0,second.stderr
    assert json.loads(second.stdout)['reused'] and discover()['pid']==record['pid']
    assert record['token'] not in second.stdout+second.stderr
    host.stop(timeout=15)
    assert not owner_lock_held() and not discovery_path().exists()
    rebound=host.start(port=urlsplit(first['url']).port,timeout=15)
    assert rebound['instanceId']!=first['instanceId'] and rebound['url']==first['url']


def test_simultaneous_launchers_share_one_instance(host):
    with ThreadPoolExecutor(2) as pool:statuses=list(pool.map(lambda _:HostControl().start(timeout=15),range(2)))
    assert statuses[0]['instanceId']==statuses[1]['instanceId']
    assert verified_instance(discover())['state']=='ready'


def test_manual_launch_reuses_host_and_prints_only_a_fresh_one_use_link(host):
    host.start(timeout=15)
    original=discover()
    result=subprocess.run([sys.executable,'-m','opendirector_cli','launch','--print-url'],capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr
    value=json.loads(result.stdout)
    assert value['state']=='ready' and value['reused'] and value['browserOpened'] is False
    assert discover()['pid']==original['pid'] and original['token'] not in result.stdout+result.stderr
    code=parse_qs(urlsplit(value['openUrl']).fragment)['code'][0]
    with httpx.Client(base_url=original['url'],headers={'Origin':original['url']},trust_env=False) as client:
        exchanged=client.post('/api/v1/session/exchange',json={'contractVersion':1,'code':code})
        assert exchanged.status_code==200
        assert client.get('/api/v1/capabilities').status_code==200


def test_stale_pid_record_does_not_control_an_unrelated_process(host):
    platform=LinuxHostPlatform();runtime=create_runtime();controller=HostLifecycle(runtime)
    record={'contractVersion':1,'instanceId':controller.instance_id,'dataKey':controller.data_key,'pid':os.getpid(),
        'url':'http://127.0.0.1:1','token':controller.auth.token,'startedAt':'2026-11-07T00:00:00Z','state':'ready'}
    platform.write_private(discovery_path(),record)
    # Stale-record recovery is a correctness check, not a startup benchmark.
    # Retain the public launcher's normal budget under parallel SDK builds.
    status=host.start()
    assert status['instanceId']!=record['instanceId'] and discover()['pid']!=os.getpid()


def test_live_instance_identity_mismatch_is_not_reused_or_overwritten(host):
    host.start(timeout=15)
    record=discover();tampered=dict(record,instanceId=str(uuid4()))
    platform=LinuxHostPlatform();platform.write_private(discovery_path(),tampered)
    try:
        with pytest.raises(ContractError,match='INSTANCE_MISMATCH'):verified_instance(discover())
        with pytest.raises(ContractError,match='HOST_START_TIMEOUT'):host.start(timeout=.2)
        assert read_private_json(discovery_path())['instanceId']==tampered['instanceId']
    finally:platform.write_private(discovery_path(),record)


def seed_pending_publication():
    runtime=create_runtime();project=runtime.projects.create('恢复工程')
    example=loads((data_directory('examples')/'complete-project.example.json').read_bytes())
    node=deepcopy(next(n for n in example['nodes'] if n['kind']=='text'))
    node.update(id=str(uuid4()),projectId=project['id'],revision=1,binding={'role':'text','generationSpecId':None},currentResultVersionId=None,selectionRevision=0,runEpoch=0)
    with runtime.projects.open(project['id']).transaction() as tx:tx.insert('nodes',node)
    upload=runtime.assets.upload(project['id'],'text',BytesIO(b'recover original bytes'))
    request={'contractVersion':1,'projectId':project['id'],'operationId':str(uuid4()),'command':'asset.register_file',
        'expectedVersions':[{'objectType':'node','id':node['id'],'revision':1}],
        'payload':{'nodeId':node['id'],'importToken':upload['importToken'],'name':'restored'}}
    asset=runtime.assets.prepare(request,request_fingerprint(request))
    runtime.projects.close_all()
    WorkspaceState(runtime.paths.application_paths(),LinuxHostPlatform()).save({'formatVersion':1,'projectIds':[project['id']]})
    return project,request,asset


def test_startup_resumes_original_publication_and_restores_open_projects(host):
    project,request,asset=seed_pending_publication()
    host.start(timeout=15)
    original=discover()
    assert project['id'] in host.status()['openProjects']
    client=LocalClient();receipt=client.operation(project['id'],request['operationId'])['receipt']
    assert receipt['changes'][0]['id']==asset['id']
    with client.open_content(project['id'],asset['id']) as content:assert content.read()==b'recover original bytes'
    host.stop(timeout=15)
    host.start(timeout=15)
    new=discover()
    assert new['instanceId']!=original['instanceId'] and new['token']!=original['token']
    assert LocalClient().operation(project['id'],request['operationId'])['receipt']==receipt
    closed=request_json(new,f'/api/v1/projects/{project["id"]}/close',{'contractVersion':1})
    assert closed['closed'] and project['id'] not in host.status()['openProjects']
    host.stop(timeout=15);host.start(timeout=15)
    assert host.status()['openProjects']==[]
    opened=request_json(discover(),f'/api/v1/projects/{project["id"]}/open',{'contractVersion':1})
    assert opened['project']['id']==project['id']


def test_abrupt_host_exit_releases_owner_lock_and_rotates_credentials_on_restart(host):
    host.start(timeout=15);old=discover()
    os.kill(old['pid'],signal.SIGKILL)
    deadline=time.monotonic()+5
    while owner_lock_held():
        assert time.monotonic()<deadline;time.sleep(.02)
    assert discovery_path().exists()
    host.start(timeout=15)
    assert discover()['instanceId']!=old['instanceId']
    with pytest.raises(ContractError):request_json(old,'/api/v1/host/status')


def test_graphical_exit_and_browser_close_are_separate_lifecycles(host):
    status=host.start(web_directory=ROOT/'apps/web/dist',timeout=15)
    record=discover()
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(channel='chromium',chromium_sandbox=True)
        try:
            context=browser.new_context()
            page=context.new_page()
            link=request_json(record,'/api/v1/host/bootstrap',{'contractVersion':1})['url']
            page.goto(link);page.get_by_role('status').filter(has_text='本机已连接').wait_for()
            assert '#code=' not in page.url
            # Connection can precede completion of background SDK preparation.
            deadline=time.monotonic()+60
            while host.status()['state']!='ready':
                assert time.monotonic()<deadline;time.sleep(.05)
            page.close()
            assert host.status()['state']=='ready'
            page=context.new_page();page.goto(status['url'])
            page.get_by_role('status').filter(has_text='本机已连接').wait_for()
            # Connection precedes project activation; wait for the keyed project
            # view before opening a menu that would otherwise be remounted.
            page.locator('.project-sync-status').filter(has_text='已同步').wait_for()
            page.get_by_role('button',name='设置',exact=True).click()
            page.get_by_role('menuitem',name='退出工作台').click()
            page.get_by_role('status').filter(has_text='已请求退出').wait_for()
            assert page.locator('.project-sync-status').count()==0
            deadline=time.monotonic()+10
            while discovery_path().exists():
                assert time.monotonic()<deadline;time.sleep(.05)
        finally:browser.close()
    output=ROOT/'.local/m1-05';output.mkdir(parents=True,exist_ok=True)
    (output/'browser-report.json').write_text(json.dumps({'status':'passed','sandbox':True,'oneUseBootstrap':True,
        'fragmentRemoved':True,'closeTabKeepsHost':True,'graphicalExitStopsHost':True},indent=2)+'\n')
