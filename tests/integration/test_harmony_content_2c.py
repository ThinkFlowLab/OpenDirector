"""Real publication primitives and public node/asset transactions for stage 2C."""
from contextlib import contextmanager
from io import BytesIO
import json
from pathlib import Path
import errno
import os
from uuid import uuid4
import pytest
from PIL import Image
from playwright.sync_api import sync_playwright,expect
from opendirector_contracts import ContractError
from opendirector_backend.infrastructure.text_png_probe import TextPngMediaProbe
from opendirector_backend.kernel.commands import request_fingerprint
from opendirector_local.harmony import create_host_runtime
from opendirector_local.harmony_connection import project_link
from tests.integration.test_harmony_projects_2b import running,create,enter

ROOT=Path(__file__).resolve().parents[2]
SAMPLE=ROOT/'tests/fixtures/harmony/stage/python/project-page/sample.png'

@pytest.fixture(autouse=True)
def content_stage_scope(monkeypatch):
    monkeypatch.setenv('OPENDIRECTOR_LEGACY_CONTENT_ONLY','1')


def command(client,pid,name,payload,versions=()):
    req={'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':name,'expectedVersions':list(versions),'payload':payload}
    r=client.post('/api/v1/commands',json=req);assert r.status_code==200,r.text
    return req,r.json()


def state(client,pid):
    r=client.post('/api/v1/query',json={'contractVersion':1,'projectId':pid,'query':'project.snapshot','payload':{}})
    assert r.status_code==200,r.text
    return r.json()['state']


def node(client,pid,kind):
    req,r=command(client,pid,'node.create',{'kind':kind,'position':{'x':20,'y':40},'title':'2C '+kind})
    assert r['outcome']=='applied',r
    return next(n for n in state(client,pid)['nodes'] if n['id']==r['location']['nodeId'])


def text_request(pid,n,text):
    return {'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':'node.save_text',
     'expectedVersions':[{'objectType':'node','id':n['id'],'revision':n['revision']}],
     'payload':{'nodeId':n['id'],'text':text,'format':'plain','baseResultVersionId':n['currentResultVersionId'],
                'baseSelectionRevision':n['selectionRevision'],'importToken':None}}


def save_text(client,pid,n,text):
    req=text_request(pid,n,text);r=client.post('/api/v1/commands',json=req);assert r.status_code==200,r.text
    assert r.json()['outcome']=='applied',r.text
    return req,r.json()


def import_png(client,pid,n):
    r=client.post(f'/api/v1/projects/{pid}/uploads?kind=image',content=SAMPLE.read_bytes(),headers={'Content-Type':'application/octet-stream'})
    assert r.status_code==200,r.text
    upload=r.json()
    req,receipt=command(client,pid,'node.import_file',{'nodeId':n['id'],'importToken':upload['importToken'],'name':'sample.png','incomingPolicy':'reject','impactFingerprint':None},[{'objectType':'node','id':n['id'],'revision':n['revision']}])
    assert receipt['outcome']=='applied',receipt
    return req,receipt,upload


def content(client,pid,s,nid):
    n=next(n for n in s['nodes'] if n['id']==nid)
    result=next(r for r in s['resultVersions'] if r['id']==n['currentResultVersionId'])
    asset=next(a for a in s['assets'] if a['id']==result['asset']['assetId'])
    response=client.get(f'/api/v1/projects/{pid}/assets/{asset["id"]}/content')
    assert response.status_code==200,response.text
    return response,asset


def test_real_publication_primitives_and_unsupported_failure(tmp_path,monkeypatch):
    (tmp_path/'cache').mkdir();runtime=create_host_runtime(tmp_path,tmp_path/'cache')
    try:
        project=runtime.projects.create('publication foundation');pid=project['id']
        report=runtime.publication_check.run(pid)
        assert report['passed'] and len(report['items'])==5
        assert not list(Path(report['directory']).glob('.publication-check-*'))
        def unsupported(*a,**kw):raise OSError(errno.EOPNOTSUPP,'controlled unavailable hardlink')
        monkeypatch.setattr(runtime.assets.files,'publish',unsupported)
        failed=runtime.publication_check.run(pid)
        assert not failed['passed']
        with pytest.raises(ContractError,match='CAPABILITY_UNAVAILABLE'):runtime.publication_check.ensure(pid)
        def not_implemented(*a,**kw):raise NotImplementedError('controlled missing link primitive')
        monkeypatch.setattr(runtime.assets.files,'publish',not_implemented)
        unsupported_report=runtime.publication_check.run(pid)
        assert not unsupported_report['passed'] and any(i.get('code')=='PUBLICATION_UNSUPPORTED' for i in unsupported_report['items'])
    finally:runtime.projects.close_all();runtime.processes.shutdown()


@pytest.mark.parametrize('variant',['good','truncated','corrupt','jpeg','animated','video'])
def test_text_png_probe_real_decode_and_rejection(tmp_path,variant):
    path=tmp_path/'content'
    data=SAMPLE.read_bytes()
    if variant=='truncated':data=data[:60]
    if variant=='corrupt':data=data[:50]+bytes([data[50]^255])+data[51:]
    if variant in {'jpeg','animated'}:
        out=BytesIO();a=Image.new('RGB',(16,12),'blue')
        if variant=='jpeg':a.save(out,format='JPEG')
        else:a.save(out,format='PNG',save_all=True,append_images=[Image.new('RGB',(16,12),'red')],duration=100,loop=0)
        data=out.getvalue()
    path.write_bytes(data);probe=TextPngMediaProbe()
    if variant=='good':
        facts=probe.describe(path,'image',len(data));assert facts['width']==256 and facts['height']==144 and facts['mimeType']=='image/png'
    else:
        with pytest.raises(ContractError):probe.describe(path,'video' if variant=='video' else 'image',len(data))


def test_text_versions_png_replay_and_restart(tmp_path):
    with running(tmp_path) as (_,client,__,___):
        _,r=create(client,'2C 内容项目');pid=r['projectId'];enter(client,pid)
        check=client.post(f'/api/v1/projects/{pid}/publication-check',json={'contractVersion':1}).json();assert check['passed']
        n=node(client,pid,'text');first,receipt=save_text(client,pid,n,'第一版中文\n第二行 🎬')
        assert client.post('/api/v1/commands',json=first).json()==receipt
        n=next(v for v in state(client,pid)['nodes'] if v['id']==n['id'])
        _,r=save_text(client,pid,n,'第二版正文\n内容保留')
        image=node(client,pid,'image');request,imported,upload=import_png(client,pid,image)
        assert client.post('/api/v1/commands',json=request).json()==imported
        s=state(client,pid)
        assert len(s['assets'])==3 and len(s['resultVersions'])==3
        assert content(client,pid,s,n['id'])[0].text=='第二版正文\n内容保留'
        response,asset=content(client,pid,s,image['id']);assert response.content==SAMPLE.read_bytes()
        assert asset['fingerprint']==upload['fingerprint'] and asset['metadata']['width']==256
        old=s['resultVersions'][0]['asset']['assetId']
        assert client.get(f'/api/v1/projects/{pid}/assets/{old}/content').status_code==200
    with running(tmp_path) as (_,client,__,___):
        s2=state(client,pid)
        assert s2==s
        assert content(client,pid,s2,n['id'])[0].text=='第二版正文\n内容保留'
        assert content(client,pid,s2,image['id'])[0].content==SAMPLE.read_bytes()
        assert client.get('/api/v1/host/status').json()['issues']==[]


def test_rejections_ranges_auth_and_scope(tmp_path):
    with running(tmp_path) as (_,client,record,___):
        _,r=create(client);pid=r['projectId'];enter(client,pid)
        n=node(client,pid,'text');req,_=save_text(client,pid,n,'保留原文')
        stale=text_request(pid,n,'过期修改');r=client.post('/api/v1/commands',json=stale)
        assert r.json()['outcome']=='rejected' and r.json()['error']['code']=='VERSION_CONFLICT'
        assert content(client,pid,state(client,pid),n['id'])[0].text=='保留原文'
        _,r=command(client,pid,'node.create',{'kind':'video','position':{'x':0,'y':0}})
        assert r['outcome']=='rejected'
        assert client.post(f'/api/v1/projects/{pid}/uploads?kind=video',content=b'fake').status_code==501
        assert client.post(f'/api/v1/projects/{pid}/uploads?kind=image',content=b'not a png').status_code==400
        s=state(client,pid);response,asset=content(client,pid,s,n['id'])
        path=f'/api/v1/projects/{pid}/assets/{asset["id"]}/content'
        assert client.get(path,headers={'Range':'bytes=0-2'}).status_code==206
        assert client.head(path).status_code==200
        import httpx
        with httpx.Client(base_url=record['url'],trust_env=False) as unauth:
            assert unauth.get(path).status_code==401
        assert client.get('/api/v1/agent/runs').status_code==501


@pytest.mark.parametrize('boundary',['prepared','committed'])
def test_interrupted_publication_resumes_original_operation(tmp_path,boundary):
    import subprocess,sys
    files=tmp_path/'files';cache=tmp_path/'cache';files.mkdir();cache.mkdir()
    code=r'''
import json,os,sys
import tests
from dataclasses import replace
from uuid import uuid4
from opendirector_local.harmony import create_host_runtime,HarmonyHostPlatform
from opendirector_local.lifecycle import HostLifecycle
from opendirector_local.platform import WorkspaceState
from opendirector_backend.kernel.commands import request_fingerprint
r=create_host_runtime(sys.argv[1],sys.argv[2]);c=HostLifecycle(r,workspace=WorkspaceState(r.paths.application_paths(),HarmonyHostPlatform()));c.restore()
def req(pid,key,payload,versions=[]):return dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),command=key,expectedVersions=versions,payload=payload)
pid=r.commands.submit(req(None,'project.create',{'name':'发布中断项目'}))['projectId'];c.open_project(pid)
created=r.commands.submit(req(pid,'node.create',{'kind':'text','position':{'x':0,'y':0}}));nid=created['location']['nodeId']
n=r.projects.read(pid)['nodes'][0]
request=req(pid,'node.save_text',dict(nodeId=nid,text='中断恢复必须保留原操作及素材身份',format='plain',baseResultVersionId=None,baseSelectionRevision=0,importToken=None),[dict(objectType='node',id=nid,revision=n['revision'])])
r.publication_check.ensure(pid)
d=r.commands.definitions['node.save_text'];prepared=d.prepare(request,request_fingerprint(request));asset=prepared['asset']
if sys.argv[3]=='committed':
 def interruption(*args):raise OSError('controlled crash boundary after DB commit')
 r.commands.definitions['node.save_text']=replace(d,after_commit=interruption)
 receipt=r.commands.submit(request)
 assert receipt['outcome']=='applied'
print(json.dumps(dict(projectId=pid,nodeId=nid,assetId=asset['id'],request=request)),flush=True)
os._exit(73)
'''
    result=subprocess.run([sys.executable,'-c',code,str(files),str(cache),boundary],capture_output=True,text=True,timeout=20)
    assert result.returncode==73,result.stderr
    original=json.loads(result.stdout)
    pid=original['projectId']
    manifest=files/'opendirector/projects'/pid/'staging/publications'/(original['request']['operationId']+'.json')
    assert manifest.exists()
    with running(tmp_path) as (_,client,__,___):
        s=state(client,pid)
        assert len(s['assets'])==len(s['resultVersions'])==1
        assert s['assets'][0]['id']==original['assetId']
        assert content(client,pid,s,original['nodeId'])[0].text=='中断恢复必须保留原操作及素材身份'
        replay=client.post('/api/v1/commands',json=original['request']).json()
        assert replay['outcome']=='applied' and replay['operationId']==original['request']['operationId']
        assert not manifest.exists()
        assert client.get('/api/v1/host/status').json()['issues']==[]


def test_corrupt_registered_png_is_reported_and_preserved(tmp_path):
    with running(tmp_path) as (_,client,__,paths):
        _,r=create(client);pid=r['projectId'];enter(client,pid)
        n=node(client,pid,'image');import_png(client,pid,n)
        s=state(client,pid);response,asset=content(client,pid,s,n['id'])
        path=paths.projects/pid/asset['storageKey'];damaged=b'damaged registered content';path.write_bytes(damaged)
        result=client.get(f'/api/v1/projects/{pid}/assets/{asset["id"]}/content')
        assert result.status_code>=400 and result.json()['code']=='ASSET_FILE_CORRUPT'
        assert path.read_bytes()==damaged
    with running(tmp_path) as (_,client,__,___):
        issues=client.get('/api/v1/host/status').json()['issues']
        assert any(i['code']=='ASSET_FILE_CORRUPT' for i in issues)
        assert path.read_bytes()==damaged
        assert state(client,pid)['assets'][0]['id']==asset['id']


def test_browser_reads_saved_text_and_actual_png(tmp_path):
    with running(tmp_path) as (_,client,record,___):
        _,r=create(client,'网页内容验收');pid=r['projectId'];enter(client,pid)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=browser.new_page();page.goto(project_link(tmp_path/'files',tmp_path/'cache')['url'])
                expect(page.locator('#message')).to_have_text('已完成')
                page.get_by_role('button',name='检查发布底座',exact=True).click()
                expect(page.locator('#foundation-report')).to_contain_text('"passed": true')
                page.get_by_role('button',name='新建文本节点',exact=True).click()
                expect(page.get_by_label('节点正文')).to_be_enabled()
                page.get_by_label('节点正文').fill('浏览器保存的中文\n第二行内容')
                page.get_by_role('button',name='刷新项目',exact=True).click()
                expect(page.get_by_label('节点正文')).to_have_value('浏览器保存的中文\n第二行内容')
                expect(page.get_by_role('button',name='创建项目',exact=True)).to_be_disabled()
                page.get_by_role('button',name='保存正文',exact=True).click()
                expect(page.locator('.saved-text')).to_have_text('浏览器保存的中文\n第二行内容')
                page.get_by_role('button',name='新建图片节点',exact=True).click()
                expect(page.get_by_role('button',name='保存内置 PNG 到当前图片节点')).to_be_enabled()
                page.get_by_role('button',name='保存内置 PNG 到当前图片节点').click()
                expect(page.get_by_text('正式图片已读取 · 256×144',exact=True)).to_be_visible()
                assert page.locator('img.preview').evaluate('(img)=>img.complete&&img.naturalWidth===256&&img.naturalHeight===144')
                page.reload();expect(page.locator('#message')).to_have_text('已完成')
                expect(page.locator('.saved-text')).to_have_text('浏览器保存的中文\n第二行内容')
                expect(page.get_by_text('正式图片已读取 · 256×144',exact=True)).to_be_visible()
                assert client.get('/api/v1/host/status').json()['instanceId']==record['instanceId']
            finally:browser.close()
