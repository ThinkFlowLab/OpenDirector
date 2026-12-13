import asyncio
from io import BytesIO
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import wave
from urllib.error import URLError
from urllib.request import urlopen
from uuid import uuid4

import httpx
import pytest
from playwright.sync_api import sync_playwright

from opendirector_cli.client import LocalClient
from opendirector_local.bootstrap import create_runtime
from opendirector_connection.discovery import discover,request_json


def seed(runtime):
    project=runtime.projects.create('HTTP 文件工程')
    nodes={}
    for kind in ['text','video','audio']:
        nodes[kind]={'id':str(uuid4()),'projectId':project['id'],'schemaVersion':2,'revision':1,
            'createdAt':project['createdAt'],'updatedAt':project['updatedAt'],'kind':kind,'title':kind,
            'presentation':{'x':0,'y':0,'width':200,'height':100,'zIndex':0,'groupId':None,'visible':True},
            'locked':False,'binding':{'role':'text' if kind=='text' else 'empty','generationSpecId':None},'currentResultVersionId':None,'selectionRevision':0,'runEpoch':0}
    with runtime.projects.open(project['id']).transaction() as transaction:
        for node in nodes.values():transaction.insert('nodes',node)
    return project,nodes


def command(project,node,upload):
    return {'contractVersion':1,'projectId':project['id'],'operationId':str(uuid4()),'command':'asset.register_file',
        'expectedVersions':[{'objectType':'node','id':node['id'],'revision':1}],
        'payload':{'nodeId':node['id'],'importToken':upload['importToken'],'name':'file'}}


@pytest.fixture
def environment(tmp_path,monkeypatch):
    for variable,child in [('XDG_DATA_HOME','data'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),('XDG_RUNTIME_DIR','run'),('OPENDIRECTOR_PROJECTS_DIR','projects')]:
        monkeypatch.setenv(variable,str(tmp_path/child))
    runtime=create_runtime()
    project,nodes=seed(runtime)
    yield runtime,project,nodes
    runtime.projects.close_all()


async def uploaded(client,project,node,body=b'0123456789'):
    response=await client.post(f'/api/v1/projects/{project["id"]}/uploads?kind={node["kind"]}',content=body,
        headers={'Content-Type':'application/octet-stream'})
    assert response.status_code==200,response.text
    request=command(project,node,response.json())
    registered=await client.post('/api/v1/commands',json=request)
    assert registered.status_code==200 and registered.json()['outcome']=='applied',registered.text
    asset_id=registered.json()['changes'][0]['id']
    return f'/api/v1/projects/{project["id"]}/assets/{asset_id}/content',registered.json()


def run(environment,callback):
    runtime,project,nodes=environment
    from opendirector_local.transport import create_app
    from opendirector_local.media_transfers import install_media_transfers
    app=install_media_transfers(create_app(runtime))
    async def execute():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1',
            headers={'Authorization':'Bearer '+app.state.host.auth.token}) as client:
            await callback(client,runtime,project,nodes)
    asyncio.run(execute())


@pytest.mark.parametrize('header,expected,status',[
    (None,b'0123456789',200),('bytes=2-5',b'2345',206),('bytes=6-',b'6789',206),('bytes=-3',b'789',206),
    ('bytes=7-100',b'789',206),('bytes=10-',b'',416),('bytes=3-1',b'',416),('bytes=-0',b'',416),
    ('bytes=0-1,4-5',b'',416),('invalid',b'',416)])
def test_http_byte_ranges(environment,header,expected,status):
    async def check(client,runtime,project,nodes):
        path,_=await uploaded(client,project,nodes['text'])
        response=await client.get(path,headers={'Range':header} if header else {})
        assert response.status_code==status and response.content==expected
        assert response.headers['accept-ranges']=='bytes'
        assert response.headers['content-length']==str(len(expected))
        if status==206:assert response.headers['content-range'].endswith('/10')
        if status==416:assert response.headers['content-range']=='bytes */10'
    run(environment,check)


def test_head_etag_if_range_and_empty_text(environment):
    async def check(client,runtime,project,nodes):
        path,_=await uploaded(client,project,nodes['text'])
        initial=await client.get(path)
        etag=initial.headers['etag']
        assert initial.headers['content-type']=='text/plain; charset=utf-8'
        head=await client.head(path,headers={'Range':'bytes=2-3'})
        assert head.status_code==200 and head.content==b'' and head.headers['content-length']=='10'
        assert (await client.get(path,headers={'If-None-Match':etag})).status_code==304
        assert (await client.get(path,headers={'If-None-Match':'W/'+etag})).status_code==304
        assert (await client.get(path,headers={'Range':'bytes=1-2','If-Range':etag})).content==b'12'
        assert (await client.get(path,headers={'Range':'bytes=1-2','If-Range':'"other"'})).status_code==200
        empty,_=await uploaded(client,project,nodes['text'],b'')
        assert (await client.get(empty)).content==b''
        assert (await client.get(empty,headers={'Range':'bytes=0-0'})).status_code==416
    run(environment,check)


def test_download_is_a_verified_stream_with_a_safe_unicode_filename(environment):
    async def check(client,runtime,project,nodes):
        upload=await client.post(f'/api/v1/projects/{project["id"]}/uploads?kind=text',content='完整正文'.encode())
        request=command(project,nodes['text'],upload.json());request['payload']['name']='ignored/中文\\正文\r\n.txt'
        receipt=(await client.post('/api/v1/commands',json=request)).json();assert receipt['outcome']=='applied'
        aid=receipt['changes'][0]['id'];path=f'/api/v1/projects/{project["id"]}/assets/{aid}/content?download=true'
        before=runtime.projects.read(project['id']);download=await client.get(path)
        assert download.status_code==200 and download.content=='完整正文'.encode()
        header=download.headers['content-disposition'];assert header.startswith('attachment;')
        assert 'filename*=UTF-8\'\'%E6%AD%A3%E6%96%87.txt' in header and '\r' not in header and 'ignored' not in header
        assert (await client.head(path)).content==b'' and runtime.projects.read(project['id'])==before
        (runtime.assets.layout(project['id'])['assets']/aid).unlink()
        assert (await client.get(path)).status_code==404
    run(environment,check)


def test_published_unregistered_bytes_are_hidden_until_recovery_commits(environment):
    async def check(client,runtime,project,nodes):
        response=await client.post(f'/api/v1/projects/{project["id"]}/uploads?kind=text',content=b'recover')
        request=command(project,nodes['text'],response.json())
        session=runtime.projects.open(project['id'])
        session.connection.execute("CREATE TEMP TRIGGER inject_failure BEFORE INSERT ON operations BEGIN SELECT RAISE(ABORT,'fault'); END")
        failed=await client.post('/api/v1/commands',json=request)
        assert failed.status_code==503 and failed.json()['code']=='RECEIPT_UNKNOWN'
        layout=runtime.assets.layout(project['id'])
        manifest=json.loads((layout['publications']/(request['operationId']+'.json')).read_text())
        asset_id=manifest['asset']['id']
        path=f'/api/v1/projects/{project["id"]}/assets/{asset_id}/content'
        assert (await client.get(path)).status_code==404
        session.connection.execute('DROP TRIGGER inject_failure')
        recovery=await client.post(f'/api/v1/projects/{project["id"]}/assets/recovery',json={'contractVersion':1,'resume':True})
        assert recovery.status_code==200 and recovery.json()['items'][0]['status']=='resumed'
        assert (await client.get(path)).content==b'recover'
    run(environment,check)


def test_upload_validation_origin_limits_and_disconnect_cleanup(environment):
    async def check(client,runtime,project,nodes):
        endpoint=f'/api/v1/projects/{project["id"]}/uploads?kind=text'
        assert (await client.post(endpoint,content=b'abc',headers={'Origin':'https://example.com'})).status_code==403
        assert (await client.post(endpoint.replace('text','unknown'),content=b'abc')).status_code==400
        assert (await client.post(endpoint,content=b'\xff')).status_code==400
        runtime.assets.max_upload_bytes=3
        assert (await client.post(endpoint,content=b'1234')).status_code==413
        async def broken():
            yield b'ab'
            raise RuntimeError('disconnected upload')
        with pytest.raises(RuntimeError,match='disconnected upload'):
            await client.post(endpoint,content=broken())
        assert not list(runtime.assets.layout(project['id'])['uploads'].glob('*.part'))
        assert runtime.projects.read(project['id'])['assets']==[]
    run(environment,check)


def test_http_reports_missing_and_corrupt_registered_content_before_sending_bytes(environment):
    async def check(client,runtime,project,nodes):
        path,receipt=await uploaded(client,project,nodes['text'])
        assert (await client.get(path)).status_code==200  # Populate the verification cache.
        physical=runtime.assets.layout(project['id'])['assets']/receipt['changes'][0]['id']
        physical.write_bytes(b'xxxxxxxxxx')
        corrupt=await client.get(path,headers={'If-None-Match':'*'})
        assert corrupt.status_code==409 and corrupt.json()['code']=='ASSET_FILE_CORRUPT'
        physical.unlink()
        missing=await client.get(path)
        assert missing.status_code==404 and missing.json()['code']=='ASSET_FILE_MISSING'
    run(environment,check)


def test_waveform_http_is_typed_readonly_and_does_not_hide_missing_audio(environment):
    async def check(client,runtime,project,nodes):
        body=BytesIO()
        with wave.open(body,'wb') as f:
            f.setparams((1,2,8000,0,'NONE','not compressed'));f.writeframes(b'\0\0'*8000)
        path,receipt=await uploaded(client,project,nodes['audio'],body.getvalue())
        waveform=path.removesuffix('/content')+'/waveform';before=runtime.projects.read(project['id'])
        response=await client.get(waveform);assert response.status_code==200,response.text
        value=response.json();runtime.nodes.catalog.validate('urn:opendirector:contracts:v1:files#/$defs/AudioWaveformResponse',value)
        assert not any(value['waveform']['peaks']) and value['assetId']==receipt['changes'][0]['id']
        assert (await client.get(waveform)).json()==value and runtime.projects.read(project['id'])==before
        (runtime.assets.layout(project['id'])['assets']/value['assetId']).unlink()
        missing=await client.get(waveform)
        assert missing.status_code==404 and missing.json()['code']=='ASSET_FILE_MISSING'
    run(environment,check)


@pytest.fixture
def host(environment,tmp_path):
    runtime,project,nodes=environment
    runtime.projects.close_all()
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0));port=listener.getsockname()[1]
    url=f'http://127.0.0.1:{port}'
    log_path=tmp_path/'asset-host.log'
    log=log_path.open('w')
    process=subprocess.Popen([sys.executable,'-m','opendirector_local','--port',str(port)],env=dict(os.environ),
        stdout=log,stderr=log,text=True)
    try:
        deadline=time.monotonic()+30
        while True:
            assert process.poll() is None,log_path.read_text()
            try:
                with urlopen(url+'/api/v1/health',timeout=.5):break
            except (URLError,TimeoutError):
                assert time.monotonic()<deadline,log_path.read_text()
                time.sleep(.05)
        yield url,project,nodes
    finally:
        process.terminate()
        try:process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill();process.wait(timeout=5)
        log.close()


def test_python_client_streams_upload_and_reads_range_from_real_host(host):
    url,project,nodes=host
    client=LocalClient(url)
    upload=client.upload(project['id'],'text',BytesIO('流式文本'.encode()))
    receipt=client.submit(command(project,nodes['text'],upload))
    with client.open_content(project['id'],receipt['changes'][0]['id'],byte_range='bytes=0-2') as response:
        assert response.status==206 and response.read()=='流'.encode()


def test_sandboxed_browser_loads_real_registered_video_and_seeks(host,tmp_path):
    url,project,nodes=host
    path=tmp_path/'preview.mp4'
    result=subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=blue:s=64x48:r=25:d=1',
        '-c:v','libx264','-pix_fmt','yuv420p','-threads','1','-movflags','+faststart',str(path)],capture_output=True,timeout=30)
    assert result.returncode==0,result.stderr
    client=LocalClient(url)
    with path.open('rb') as source:upload=client.upload(project['id'],'video',source)
    receipt=client.submit(command(project,nodes['video'],upload))
    endpoint=f'/api/v1/projects/{project["id"]}/assets/{receipt["changes"][0]["id"]}/content'
    statuses=[]
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(channel='chromium',chromium_sandbox=True)
        try:
            page=browser.new_page()
            page.on('response',lambda response:statuses.append(response.status) if '/content' in response.url else None)
            page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url'])
            page.wait_for_url(url+'/')
            page.evaluate('(src)=>{const v=document.createElement("video");v.id="preview";v.controls=true;v.src=src;document.body.append(v)}',endpoint)
            page.wait_for_function('document.querySelector("video").readyState>=1')
            assert page.locator('video').evaluate('v=>v.videoWidth')==64
            page.locator('video').evaluate('v=>v.currentTime=0.5')
            page.wait_for_function('!document.querySelector("video").seeking && document.querySelector("video").currentTime>=0.5')
            assert 206 in statuses
        finally:browser.close()
    output=Path(__file__).resolve().parents[2]/'.local/m1-04'
    output.mkdir(parents=True,exist_ok=True)
    (output/'browser-report.json').write_text(json.dumps({'status':'passed','sandbox':True,'realVideoMetadata':True,
        'seek':True,'range206':True,'width':64,'height':48},indent=2)+'\n')


def test_correlated_media_transfers_record_actual_ranges_and_remain_bounded(environment):
    async def check(client,runtime,project,nodes):
        path,_=await uploaded(client,project,nodes['text']);element=str(uuid4())
        response=await client.get(path+'?playback='+element,headers={'Range':'bytes=2-5'})
        assert response.status_code==206 and response.content==b'2345'
        records=(await client.get('/api/v1/media-transfers')).json()['records'];row=records[-1]
        assert row['elementId']==element and row['status']==206 and row['range']=='bytes=2-5'
        assert row['contentRange']=='bytes 2-5/10' and row['declaredBytes']==row['sentBytes']==4
        assert row['serverCompleted'] and row['error'] is None
        await client.get(path+'?playback=invalid')
        assert (await client.get('/api/v1/media-transfers')).json()['records']==records
        await client.get(path+'?playback='+element,headers={'Range':'bytes=10-'})
        row=(await client.get('/api/v1/media-transfers')).json()['records'][-1];assert row['status']==416 and row['sentBytes']==0
        for _ in range(130):await client.head(path+'?playback='+element)
        rows=(await client.get('/api/v1/media-transfers')).json()['records'];assert len(rows)==128 and rows[-1]['method']=='HEAD' and rows[-1]['sentBytes']==0
    run(environment,check)
