"""Real project storage and browser/API verification for Harmony stage 2B."""
from contextlib import contextmanager
import json
from pathlib import Path
from queue import Queue,Empty
import os
import subprocess
import sys
from threading import Thread
import time
from uuid import uuid4
from urllib.parse import urlsplit,parse_qs

import httpx
import pytest
from playwright.sync_api import sync_playwright,expect
from opendirector_connection.discovery import discovery_path,read_private_json
from opendirector_local.harmony_paths import HarmonyApplicationPaths
from opendirector_local.harmony_connection import project_link
from opendirector_local.harmony import create_host_runtime

ROOT=Path(__file__).resolve().parents[2]


@contextmanager
def running(tmp_path):
    files=tmp_path/'files';cache=tmp_path/'cache';files.mkdir(exist_ok=True);cache.mkdir(exist_ok=True)
    from tests.integration.test_harmony_media_4a import development_host_entry
    p=subprocess.Popen([sys.executable,'-u',str(development_host_entry(tmp_path)),str(files)],
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    p.stdin.write(json.dumps({'cacheDir':str(cache),'sdkApiVersion':26})+'\n');p.stdin.flush()
    q=Queue();reader=Thread(target=lambda:[q.put(line) for line in p.stdout],daemon=True);reader.start()
    try:
        deadline=time.monotonic()+25
        while time.monotonic()<deadline:
            try:line=q.get(timeout=.2)
            except Empty:continue
            if line.startswith('OPENDIRECTOR_HOST_READY '):break
        else:raise AssertionError('No verified ready event')
        paths=HarmonyApplicationPaths(files,cache).application_paths()
        record=read_private_json(discovery_path(paths))
        with httpx.Client(base_url=record['url'],headers={'Authorization':'Bearer '+record['token']},trust_env=False,timeout=8) as client:
            yield p,client,record,paths
    finally:
        if not p.stdin.closed:p.stdin.close()
        try:p.wait(timeout=10)
        except subprocess.TimeoutExpired:p.kill();p.wait(timeout=3)
        reader.join(timeout=2);p.stdout.close();p.stderr.close()


def create(client,name='鸿蒙 2B 正式项目'):
    request={'contractVersion':1,'projectId':None,'operationId':str(uuid4()),'command':'project.create','expectedVersions':[],'payload':{'name':name}}
    receipt=client.post('/api/v1/commands',json=request)
    assert receipt.status_code==200,receipt.text
    assert receipt.json()['outcome']=='applied'
    return request,receipt.json()


def enter(client,pid):
    result=client.post('/api/v1/workspace/enter',json={'contractVersion':1,'projectId':pid})
    assert result.status_code==200,result.text
    return result.json()


def rename(client,pid,revision,name):
    request={'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':'project.rename',
             'expectedVersions':[{'objectType':'project','id':pid,'revision':revision}],'payload':{'name':name}}
    response=client.post('/api/v1/commands',json=request)
    assert response.status_code==200,response.text
    return request,response.json()


def test_formal_project_commands_receipts_and_reopen(tmp_path):
    with running(tmp_path) as (_,client,record,paths):
        assert client.get('/api/v1/projects').json()['projects']==[]
        assert client.get('/api/v1/workspace').json()['projectId'] is None
        request,receipt=create(client);pid=receipt['projectId']
        assert client.post('/api/v1/commands',json=request).json()==receipt
        state=enter(client,pid)['state']
        assert state['formatVersion']==2 and state['project']['revision']==1
        assert client.get('/api/v1/host/status').json()['openProjects']==[pid]
        req,changed=rename(client,pid,1,'重命名后仍保存')
        assert changed['outcome']=='applied'
        assert client.get('/api/v1/projects').json()['projects'][0]['name']=='重命名后仍保存'
        assert client.post('/api/v1/projects/'+pid+'/close',json={'contractVersion':1}).json()['closed']
        assert client.get('/api/v1/host/status').json()['openProjects']==[]
        result=enter(client,pid)
        assert result['state']['project']['revision']==2
        assert paths.projects.joinpath(pid).is_dir()
        assert not list(paths.projects.glob('.creating-*'))
        assert record['token'] not in json.dumps(result)


def test_project_workspace_and_operation_survive_normal_restart(tmp_path):
    with running(tmp_path) as (_,client,first,paths):
        creation,receipt=create(client);pid=receipt['projectId'];enter(client,pid)
        request,renamed=rename(client,pid,1,'宿主与应用重启后保留')
    with running(tmp_path) as (_,client,second,_):
        assert first['instanceId']!=second['instanceId']
        assert client.get('/api/v1/host/status').json()['openProjects']==[pid]
        workspace=client.get('/api/v1/workspace').json()
        assert workspace['projectId']==pid and workspace['recentProjectIds']==[pid]
        assert workspace['projects'][0]['name']=='宿主与应用重启后保留'
        assert client.post('/api/v1/commands',json=creation).json()==receipt
        query={'contractVersion':1,'projectId':pid,'query':'operation.get','payload':{'operationId':request['operationId']}}
        assert client.post('/api/v1/query',json=query).json()['receipt']==renamed
        client.post('/api/v1/projects/'+pid+'/close',json={'contractVersion':1}).raise_for_status()
    with running(tmp_path) as (_,client,_,__):
        assert client.get('/api/v1/host/status').json()['openProjects']==[]
        assert client.get('/api/v1/projects').json()['projects'][0]['id']==pid
        assert enter(client,pid)['state']['project']['name']=='宿主与应用重启后保留'


def test_revision_conflict_and_identity_reuse_never_overwrite(tmp_path):
    with running(tmp_path) as (_,client,__,___):
        creation,receipt=create(client);pid=receipt['projectId'];enter(client,pid)
        _,success=rename(client,pid,1,'先完成的修改')
        _,conflict=rename(client,pid,1,'不应覆盖')
        assert conflict['outcome']=='rejected' and conflict['error']['code']=='VERSION_CONFLICT'
        reused={**creation,'payload':{'name':'换了内容'}}
        assert client.post('/api/v1/commands',json=reused).status_code==409
        assert client.get('/api/v1/projects').json()['projects'][0]['name']=='先完成的修改'
        assert len(client.get('/api/v1/projects').json()['projects'])==1


def test_project_lock_released_on_close_and_exit(tmp_path):
    from opendirector_contracts import ContractError
    with running(tmp_path) as (_,client,__,___):
        _,receipt=create(client);pid=receipt['projectId'];enter(client,pid)
        competitor=create_host_runtime(tmp_path/'files',tmp_path/'cache')
        try:
            with pytest.raises(ContractError,match='PROJECT_BUSY'):competitor.projects.store.open(pid)
            client.post('/api/v1/projects/'+pid+'/close',json={'contractVersion':1}).raise_for_status()
            session=competitor.projects.store.open(pid);session.close()
            enter(client,pid)
        finally:competitor.projects.close_all();competitor.processes.shutdown()
    session=competitor.projects.store.open(pid);assert session.snapshot()['project']['id']==pid;session.close()


def test_bootstrap_one_use_csrf_and_unavailable_modules(tmp_path):
    with running(tmp_path) as (_,client,record,paths):
        link=project_link(tmp_path/'files',tmp_path/'cache')
        assert link['instanceId']==record['instanceId'] and record['token'] not in json.dumps(link)
        code=parse_qs(urlsplit(link['url']).fragment)['code'][0]
        with httpx.Client(base_url=record['url'],trust_env=False,headers={'Origin':record['url']}) as browser:
            exchanged=browser.post('/api/v1/session/exchange',json={'contractVersion':1,'code':code})
            assert exchanged.status_code==200
            assert 'HttpOnly' in exchanged.headers['set-cookie'] and 'SameSite=strict' in exchanged.headers['set-cookie']
            assert browser.post('/api/v1/session/exchange',json={'contractVersion':1,'code':code}).status_code==401
            assert browser.post('/api/v1/commands',json={'contractVersion':1}).status_code==403
            assert browser.get('/api/v1/workspace').status_code==200
        caps=client.get('/api/v1/capabilities').json()
        assert {x['key'] for x in caps['capabilities']}=={'system.health','project.list','project.snapshot','project.changes','operation.get','project.create','project.rename','node.create','node.save_text','node.import_file','node.get','node.results','node.import_file_preview','agent.query','agent.session.create','agent.session.draft','agent.run.submit','agent.run.stop','agent.run.reconcile','models.catalog','models.action','skills.list','skills.get','skills.action','skills.preview','skills.export','generation.get','generation.catalog','generation.save','creation.submit','job.list','job.get','job.wait','job.cancel','job.reconcile','job.resume','agent.run.resume','media.edit','media.edit_context','node.capabilities','node.result_detail','node.select_result','node.set_lock','timeline.create','timeline.edit','timeline.render'}
        assert {x['definition']['kind'] for x in caps['nodeTypes']}=={'text','image','audio','video','timeline'}
        assert client.get('/api/v1/agent/runs').status_code==501
        assert client.post('/api/v1/query',json={'query':'asset.list'}).status_code==501


def test_browser_real_project_page_can_create_rename_and_refresh(tmp_path):
    with running(tmp_path) as (_,client,record,paths):
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=browser.new_page()
                page.goto(project_link(tmp_path/'files',tmp_path/'cache')['url'])
                page.get_by_role('status').filter(has_text='已完成').wait_for()
                assert page.url.endswith('/project-check') and '#' not in page.url
                page.get_by_label('新项目名称').fill('网页真实创建的项目')
                page.get_by_role('button',name='创建项目',exact=True).click()
                page.locator('.project .name',has_text='网页真实创建的项目').wait_for()
                page.get_by_label('修改后的项目名称').fill('网页修改后持久化')
                page.get_by_role('button',name='重命名项目',exact=True).click()
                page.locator('.project .name',has_text='网页修改后持久化').wait_for()
                page.reload();page.get_by_role('status').filter(has_text='已完成').wait_for()
                assert page.locator('.project .name').inner_text()=='网页修改后持久化'
                assert len(client.get('/api/v1/projects').json()['projects'])==1
                page.get_by_role('button',name='关闭项目',exact=True).click()
                expect(page.locator("#current")).to_contain_text('"open": false')
                page.get_by_role('button',name='打开项目',exact=True).click()
                expect(page.locator("#current")).to_contain_text('"open": true')
                assert client.get('/api/v1/host/status').json()['instanceId']==record['instanceId']
            finally:browser.close()


def test_committed_project_survives_abrupt_host_exit(tmp_path):
    with running(tmp_path) as (process,client,__,___):
        _,receipt=create(client,'崩溃恢复项目');pid=receipt['projectId'];enter(client,pid)
        request,renamed=rename(client,pid,1,'提交完成后异常退出仍保留')
        process.kill();process.wait(timeout=3)
    with running(tmp_path) as (_,client,__,___):
        assert client.get('/api/v1/host/status').json()['openProjects']==[pid]
        state=enter(client,pid)['state']
        assert state['project']['name']=='提交完成后异常退出仍保留' and state['project']['revision']==2
        query={'contractVersion':1,'projectId':pid,'query':'operation.get','payload':{'operationId':request['operationId']}}
        assert client.post('/api/v1/query',json=query).json()['receipt']==renamed


def test_invalid_workspace_and_broken_project_are_reported_without_overwrite(tmp_path):
    from opendirector_connection.discovery import data_key
    with running(tmp_path) as (_,client,__,paths):
        _,receipt=create(client,'保留完整的正常项目');pid=receipt['projectId'];enter(client,pid)
    workspace_path=paths.config/'hosts'/data_key(paths)/'workspace.json'
    corrupt=b'{"formatVersion":999,"projectIds":[]}'
    workspace_path.write_bytes(corrupt);workspace_path.chmod(0o600)
    broken=paths.projects/str(uuid4());broken.mkdir();(broken/'project.sqlite3').write_bytes(b'not a database')
    before=(broken/'project.sqlite3').read_bytes()
    with running(tmp_path) as (_,client,__,___):
        status=client.get('/api/v1/host/status').json()
        assert status['issues'] and status['openProjects']==[]
        listing=client.get('/api/v1/projects').json()
        assert listing['issues']
        assert listing['projects'][0]['id']==pid
        assert workspace_path.read_bytes()==corrupt
        assert (broken/'project.sqlite3').read_bytes()==before


def test_fixed_connection_launcher_only_returns_verified_one_use_link(tmp_path):
    with running(tmp_path) as (_,client,record,__):
        launcher=ROOT/'apps/harmony/python/runtime_link.py'
        result=subprocess.run([sys.executable,str(launcher),str(tmp_path/'files')],
            input=json.dumps({'cacheDir':str(tmp_path/'cache')}),capture_output=True,text=True,timeout=15)
        assert result.returncode==0,result.stderr
        link=json.loads(result.stdout)
        assert link['instanceId']==record['instanceId'] and record['token'] not in result.stdout+result.stderr
        code=parse_qs(urlsplit(link['url']).fragment)['code'][0]
        assert client.post('/api/v1/session/exchange',json={'contractVersion':1,'code':code},headers={'Origin':record['url']}).status_code==200
        rejected=subprocess.run([sys.executable,str(launcher),str(tmp_path/'files')],
            input=json.dumps({'cacheDir':str(tmp_path/'cache'),'command':'project.create'}),capture_output=True,text=True,timeout=15)
        assert rejected.returncode==1 and json.loads(rejected.stdout)['code']=='ValueError'
        assert client.get('/api/v1/projects').json()['projects']==[]
