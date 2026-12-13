import asyncio
from io import BytesIO
import json
import subprocess
import sys
from uuid import uuid4
from zipfile import ZipFile
import httpx

from opendirector_local.bootstrap import create_runtime
from opendirector_local.transport import create_app
from opendirector_connection.control import HostControl
from opendirector_cli.client import LocalClient


def create(c,pid,text):
    out=c.submit({'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':'node.create','expectedVersions':[],
        'payload':{'kind':'text','title':'same','position':{'x':0,'y':0}}});nid=out['location']['nodeId']
    c.submit({'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':'node.save_text','expectedVersions':[{'objectType':'node','id':nid,'revision':1}],
        'payload':{'nodeId':nid,'text':text,'format':'plain','baseResultVersionId':None,'baseSelectionRevision':0,'importToken':None}})
    return next(a['id'] for a in c.snapshot(pid)['assets'] if a['provenance']['originNode']['nodeId']==nid)


def test_archive_http_validates_selection_auth_origin_and_streams_zip():
    r=create_runtime();app=create_app(r)
    try:
        pid=r.projects.create('source')['id']
        class Client:
            def submit(self,c):return r.commands.submit(c)
            def snapshot(self,p):return r.projects.read(p)
        ids=[create(Client(),pid,'first'),create(Client(),pid,'second')];before=r.projects.read(pid);r.projects.close_all()
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1') as c:
                url=f'/api/v1/projects/{pid}/assets/archive';payload={'contractVersion':1,'assetIds':ids}
                assert (await c.post(url,json=payload)).status_code==401
                c.headers['Authorization']='Bearer '+app.state.host.auth.token
                assert (await c.post(url,json=payload,headers={'Origin':'http://evil.invalid'})).status_code==403
                assert (await c.post(url,json={'contractVersion':1,'assetIds':[]})).status_code==400
                result=await c.post(url,json=payload);assert result.status_code==200,result.text
                ticket=result.json();download=url+'/'+ticket['downloadToken']
                head=await c.head(download);assert head.status_code==200 and int(head.headers['content-length'])==ticket['sizeBytes']
                response=await c.get(download);assert response.status_code==200 and response.headers['content-type']=='application/zip'
                assert 'attachment' in response.headers['content-disposition'] and response.headers['cache-control']=='private, no-store'
                with ZipFile(BytesIO(response.content)) as archive:
                    assert archive.namelist()==['same.txt','same (2).txt'] and [archive.read(n) for n in archive.namelist()]==[b'first',b'second']
                assert (await c.get(download)).status_code==404
        asyncio.run(check());assert r.projects.read(pid)==before and r.projects.open_ids()==[]
    finally:r.archives.close();r.processes.shutdown();r.projects.close_all()


def test_cli_bundle_download_is_read_only_and_never_overwrites_output(tmp_path):
    host=HostControl();host.start(timeout=30)
    try:
        c=LocalClient();pid=c.enter_workspace()['workspace']['projectId'];ids=[create(c,pid,'one'),create(c,pid,'two')];before=c.snapshot(pid)
        target=tmp_path/'materials.zip'
        args=[sys.executable,'-m','opendirector_cli','asset','bundle','--project',pid,'--output',str(target)]
        for aid in ids:args+=['--asset',aid]
        out=subprocess.run(args,capture_output=True,text=True,timeout=30);assert out.returncode==0,(out.stdout,out.stderr)
        assert json.loads(out.stdout)['assetIds']==ids
        with ZipFile(target) as archive:assert sorted(archive.read(n) for n in archive.namelist())==[b'one',b'two']
        old=target.read_bytes();out=subprocess.run(args,capture_output=True,text=True,timeout=30)
        assert out.returncode==2 and json.loads(out.stderr)['code']=='OUTPUT_EXISTS' and target.read_bytes()==old
        assert c.snapshot(pid)==before
    finally:host.stop(timeout=20)
