"""Original workbench over the production Harmony entry and retained device data."""

from tests.support.artifacts import artifact_directory
from contextlib import contextmanager
import asyncio
import json
import os
from pathlib import Path
from queue import Queue,Empty
import shutil
import subprocess
import sys
from threading import Thread,Event
import time
from uuid import uuid4

import httpx
from playwright.sync_api import expect,sync_playwright
from opendirector_connection.discovery import read_private_json,discovery_path
from opendirector_local.harmony_paths import HarmonyApplicationPaths
from opendirector_local.harmony_connection import project_link

ROOT=Path(__file__).resolve().parents[2]
TEXT='原项目中的中文正文，切换正式工作台后仍保留。'


def command(client,pid,name,payload,versions=(),identity=None):
    envelope=dict(contractVersion=1,projectId=pid,operationId=identity or str(uuid4()),
                  command=name,payload=payload,expectedVersions=list(versions))
    response=client.post('/api/v1/commands',json=envelope)
    assert response.status_code==200,response.text
    assert response.json()['outcome']=='applied',response.text
    return envelope,response.json()


def seed_original(root):
    from opendirector_local.harmony import create_host_runtime
    files=root/'files';cache=root/'cache';files.mkdir(exist_ok=True);cache.mkdir(exist_ok=True)
    r=create_host_runtime(files,cache)
    try:
        pid=r.projects.create('原有项目')['id']
        node=r.commands.submit(dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),command='node.create',
            expectedVersions=[],payload=dict(kind='text',title='原文本节点',position=dict(x=0,y=0))))['location']['nodeId']
        receipt=r.commands.submit(dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),command='node.save_text',
            expectedVersions=[dict(objectType='node',id=node,revision=1)],payload=dict(nodeId=node,text=TEXT,format='plain',
            baseResultVersionId=None,baseSelectionRevision=0,importToken=None)))
        assert receipt['outcome']=='applied',receipt
        state=r.projects.read(pid)
        # Auxiliary device records must survive; startup must not replay them.
        request=r.requests.prepare(dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),command='project.rename',
            expectedVersions=[dict(objectType='project',id=pid,revision=state['project']['revision'])],payload=dict(name='未发送的原请求')))
        return pid,state
    finally:r.agent_engine.close();r.jobs.stop();r.processes.shutdown();r.projects.close_all()


@contextmanager
def running(root):
    files=root/'files';cache=root/'cache';files.mkdir(exist_ok=True);cache.mkdir(exist_ok=True)
    app=root/'app';app.mkdir(exist_ok=True)
    shutil.copyfile(ROOT/'apps/harmony/python/runtime_host.py',app/'runtime_host.py')
    if not (app/'workbench').exists():shutil.copytree(ROOT/'apps/web/dist',app/'workbench')
    (app/'media/bin').mkdir(parents=True,exist_ok=True);(app/'media/fonts').mkdir(exist_ok=True)
    for name in ['ffmpeg','ffprobe']:
        target=app/'media/bin'/name
        if not target.exists():target.symlink_to(shutil.which(name))
    font=app/'media/fonts/NotoSansCJKsc-Regular.otf'
    if not font.exists():font.symlink_to(ROOT/'apps/harmony/media/payload/fonts/NotoSansCJKsc-Regular.otf')
    executable=os.environ.get('OPENDIRECTOR_WORKBENCH_PYTHON',sys.executable)
    env=dict(os.environ)
    if executable==sys.executable:env['PYTHONPATH']=':'.join(str(ROOT/p) for p in ['apps/local/src','packages/backend/src','packages/connection/src','packages/contracts/src'])
    else:env.pop('PYTHONPATH',None)
    process=subprocess.Popen([executable,'-u',str(app/'runtime_host.py'),str(files)],stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=env)
    process.stdin.write(json.dumps(dict(cacheDir=str(cache),sdkApiVersion=26))+'\n');process.stdin.flush()
    lines=[];errors=[];queue=Queue()
    def read():
        for line in process.stdout:lines.append(line);queue.put(line)
    reader=Thread(target=read,daemon=True);reader.start()
    err_reader=Thread(target=lambda:errors.extend(process.stderr),daemon=True);err_reader.start()
    try:
        deadline=time.monotonic()+50
        while time.monotonic()<deadline:
            try:line=queue.get(timeout=.2)
            except Empty:
                assert process.poll() is None,''.join(errors+lines)
                continue
            if line.startswith('OPENDIRECTOR_HOST_HTTP_READY '):break
        else:raise AssertionError('No actual HTTP ready: '+''.join(errors+lines))
        paths=HarmonyApplicationPaths(files,cache).application_paths();record=read_private_json(discovery_path(paths))
        with httpx.Client(base_url=record['url'],headers={'Authorization':'Bearer '+record['token']},trust_env=False,timeout=10) as client:
            yield client,record,paths,lines
    finally:
        process.stdin.close()
        try:process.wait(timeout=20)
        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3);raise
        reader.join(3);err_reader.join(3);process.stdout.close();process.stderr.close()
        assert process.returncode==0,''.join(errors+lines)
        assert not any('ERROR:' in line or 'Traceback ' in line for line in errors),''.join(errors)


def test_original_data_product_routes_receipts_and_restart(tmp_path):
    pid,before=seed_original(tmp_path)
    with running(tmp_path) as (client,record,paths,lines):
        health=client.get('/api/v1/health').json();assert health['platform']=='harmonyos' and health['browserSupport']==['arkweb']
        capabilities=client.get('/api/v1/capabilities').json()
        assert any(row['key']=='project.rename' and row['availability']['available'] for row in capabilities['capabilities'])
        for url in ['/project-check','/media-check','/api/v1/validation/media-4d','/api/v1/media-transfers']:
            assert client.get(url).status_code==404,url
        entered=client.post('/api/v1/workspace/enter',json=dict(contractVersion=1,projectId=pid)).json()
        assert entered['state']==before
        asset=before['assets'][0];path=f'/api/v1/projects/{pid}/assets/{asset["id"]}/content'
        assert client.get(path).content==TEXT.encode()
        assert client.get(path,headers={'Range':'bytes=0-8'}).content==TEXT.encode()[:9]
        assert client.get(f'/api/v1/projects/{pid}/view').json()['viewport'] is None
        request,receipt=command(client,None,'project.create',dict(name='正式新项目'))
        assert client.post('/api/v1/commands',json=request).json()==receipt
        new_pid=receipt['projectId']
        command(client,new_pid,'project.rename',dict(name='正式改名'),[dict(objectType='project',id=new_pid,revision=1)])
        challenge=str(uuid4());assert client.get('/api/v1/host/liveness',params={'challenge':challenge}).json()['challenge']==challenge
        bootstrap=client.post('/api/v1/host/bootstrap',json=dict(contractVersion=1)).json()['url']
        code=bootstrap.split('#code=')[1]
        with httpx.Client(base_url=record['url'],headers={'Origin':record['url']},trust_env=False) as browser:
            assert browser.post('/api/v1/session/exchange',json=dict(contractVersion=1,code=code)).status_code==200
            assert browser.get('/api/v1/session').status_code==200
            assert browser.post('/api/v1/session/exchange',json=dict(contractVersion=1,code=code)).status_code==401
            assert browser.post('/api/v1/workspace/enter',json=dict(contractVersion=1,projectId=pid)).status_code==403
        first_id=record['instanceId']
    with running(tmp_path) as (client,record,paths,lines):
        assert record['instanceId']!=first_id
        assert client.post('/api/v1/commands',json=request).json()==receipt
        entered=client.post('/api/v1/workspace/enter',json=dict(contractVersion=1,projectId=pid)).json()
        assert entered['state']==before
        assert {r['name'] for r in client.get('/api/v1/projects').json()['projects']}=={'原有项目','正式改名'}
        assert not list(paths.data.glob('harmony-media*'))


def test_formal_status_lock_wait_does_not_block_liveness_or_health(tmp_path):
    from opendirector_local.harmony_workbench import create_workbench_runtime
    from opendirector_local.lifecycle import HostLifecycle
    from opendirector_local.transport import create_app
    files=tmp_path/'files';cache=tmp_path/'cache';files.mkdir();cache.mkdir()
    r=create_workbench_runtime(files,cache,media_bundle=ROOT/'apps/harmony/media/payload')
    c=HostLifecycle(r,url='http://127.0.0.1:8765');app=create_app(r,controller=c)
    entered=Event();release=Event()
    def hold():
        with r.jobs._lock:entered.set();release.wait(3)
    thread=Thread(target=hold);thread.start();assert entered.wait(3)
    timer=Thread(target=lambda:(time.sleep(.8),release.set()));timer.start()
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url=c.url,
                headers={'Authorization':'Bearer '+c.auth.token}) as client:
            start=time.monotonic();detail=asyncio.create_task(client.get('/api/v1/host/status'))
            await asyncio.sleep(.05)
            challenge=str(uuid4());response=await client.get('/api/v1/host/liveness',params=dict(challenge=challenge))
            assert response.json()['challenge']==challenge
            assert (await client.get('/api/v1/health')).status_code==200
            assert time.monotonic()-start<.4 and not detail.done()
            release.set();assert (await detail).json()['state']=='ready'
    try:asyncio.run(scenario())
    finally:
        release.set();thread.join(3);timer.join(3)
        r.agent_engine.close();r.jobs.stop();r.archives.close();r.processes.shutdown();r.projects.close_all()


def test_formal_workbench_local_sync_ignores_system_offline_flag(tmp_path):
    pid,before=seed_original(tmp_path)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox'])
        context=browser.new_context(viewport=dict(width=1440,height=1000));page=context.new_page();errors=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        # Simulate the advisory network flag only; all HTTP and SSE traffic is real.
        page.add_init_script("Object.defineProperty(navigator,'onLine',{configurable:true,get:()=>false});")
        with running(tmp_path) as (client,record,paths,lines):
            page.goto(project_link(tmp_path/'files',tmp_path/'cache')['url'])
            heading=page.get_by_role('button',name='重命名画布',exact=True)
            status=page.locator('.project-sync-status')
            notice=page.get_by_text('signal is aborted without reason',exact=True)
            expect(heading).to_have_text('原有项目',timeout=30000)
            expect(status).to_have_text('已同步',timeout=15000)
            page.evaluate("window.dispatchEvent(new Event('offline'))")
            command(client,pid,'project.rename',dict(name='离线标志下的实时变更'),
                [dict(objectType='project',id=pid,revision=before['project']['revision'])])
            expect(heading).to_have_text('离线标志下的实时变更')
            # A healthy connection must survive longer than the 20-second watchdog.
            page.wait_for_timeout(21000)
            expect(status).to_have_text('已同步');expect(notice).to_have_count(0)
            state=client.post('/api/v1/workspace/enter',json=dict(contractVersion=1,projectId=pid)).json()['state']
            command(client,pid,'project.rename',dict(name='心跳之后仍可实时同步'),
                [dict(objectType='project',id=pid,revision=state['project']['revision'])])
            expect(heading).to_have_text('心跳之后仍可实时同步')
            page.get_by_role('button',name='设置',exact=True).click()
            expect(page.get_by_role('menuitem',name='重新连接',exact=True)).to_have_count(0)
            page.keyboard.press('Escape')
            # The native owner now supplies the handoff; no settings entry in the app.
            fresh=project_link(tmp_path/'files',tmp_path/'cache')
            with page.expect_response(lambda response:response.url.endswith('/api/v1/session/exchange')):
                page.evaluate('value=>window.__opendirectorWorkbench.reconnect(value.url,value.instanceId)',fresh)
            expect(status).to_have_text('已同步',timeout=15000)
            page.reload()
            expect(status).to_have_text('已同步',timeout=15000)
            expect(heading).to_have_text('心跳之后仍可实时同步');expect(notice).to_have_count(0)
            expect(page.get_by_text(TEXT,exact=True).first).to_be_visible()
            assert page.evaluate('navigator.onLine') is False
            after=client.post('/api/v1/workspace/enter',json=dict(contractVersion=1,projectId=pid)).json()['state']
            assert after['nodes']==before['nodes'] and after['assets']==before['assets']
            assert not errors,errors
        context.close();browser.close()


def test_formal_workbench_create_switch_unknown_receipt_reload_and_reconnect(tmp_path):
    pid,before=seed_original(tmp_path)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox'])
        context=browser.new_context(viewport=dict(width=1440,height=1000));page=context.new_page();errors=[];failed=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        observed=[]
        def response_seen(response):
            from urllib.parse import urlsplit
            path=urlsplit(response.url).path
            if '/api/' in path:
                observed.append(dict(method=response.request.method,path=path,status=response.status))
                if response.status>=400:failed.append((path,response.status))
        page.on('response',response_seen)
        with running(tmp_path) as (client,record,paths,lines):
            page.goto(project_link(tmp_path/'files',tmp_path/'cache')['url'])
            expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('原有项目',timeout=30000)
            expect(page.get_by_text('原文本节点',exact=True).first).to_be_visible()
            expect(page.get_by_text(TEXT,exact=True).first).to_be_visible()
            page.get_by_role('button',name='画布菜单',exact=True).click()
            page.get_by_role('menuitem',name='新建项目',exact=True).click()
            expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('未命名画布',timeout=15000)
            page.get_by_role('button',name='从画布开始',exact=False).click()
            lost=[]
            def lose(route):lost.append(route.request.post_data_json);route.fetch();route.abort()
            page.route('**/api/v1/commands',lose)
            page.get_by_role('button',name='重命名画布',exact=True).click()
            page.get_by_role('textbox',name='画布名称',exact=True).fill('正式页面提交，回执暂时丢失')
            page.get_by_role('textbox',name='画布名称',exact=True).press('Enter')
            expect(page.get_by_role('button',name='核对结果',exact=True)).to_be_visible()
            assert len(lost)==1
            page.unroute('**/api/v1/commands',lose);page.reload()
            expect(page.get_by_role('button',name='核对结果',exact=True)).to_be_visible()
            page.get_by_role('button',name='核对结果',exact=True).click()
            expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('正式页面提交，回执暂时丢失')
            page.get_by_role('button',name='画布菜单',exact=True).click()
            page.get_by_role('menuitemradio',name='原有项目',exact=True).click()
            expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('原有项目')
            page.reload();expect(page.get_by_text(TEXT,exact=True).first).to_be_visible(timeout=20000)
            assert client.post('/api/v1/workspace/enter',json=dict(contractVersion=1,projectId=pid)).json()['state']==before
            assert not errors,errors
            assert not failed,failed
            page.screenshot(path=str(artifact_directory('harmony-5a')/'workbench.png'))
            (artifact_directory('harmony-5a')/'request-observation.json').write_text(json.dumps(dict(scope='development-browser-production-workbench',requests=observed),ensure_ascii=False,indent=2)+'\n')
            old_url=record['url']
        with running(tmp_path) as (client,record,paths,lines):
            page.goto(project_link(tmp_path/'files',tmp_path/'cache')['url'])
            expect(page.get_by_role('button',name='重命名画布',exact=True)).to_have_text('原有项目',timeout=30000)
            expect(page.get_by_text(TEXT,exact=True).first).to_be_visible()
            assert len(client.get('/api/v1/projects').json()['projects'])==2
            assert not errors,errors
        context.close();browser.close()
