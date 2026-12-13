"""Real temporary video delivery, authenticated HTTP, expiry leases and recovery."""
import asyncio
from datetime import timedelta
from dataclasses import replace
from hashlib import sha256
from uuid import uuid4
import httpx
import pytest
from opendirector_contracts import ContractError
from opendirector_local.transport import create_app
from .test_motion import runtime,query
from .test_motion_stage4_outputs import output_runtime,make,wait,control
from .test_motion_stage4_admission import request


def test_temporary_video_creates_no_formal_product_and_http_can_retry(output_runtime):
    r,_=output_runtime;pid,nid,_=make(r);before=r.projects.read(pid);r.jobs.start()
    cmd=request(r,pid,nid,'download');out=r.commands.submit(cmd);assert out['outcome']=='accepted',out
    job=wait(r,pid,out['jobIds'][0],{'succeeded','failed','interrupted'});assert job['status']=='succeeded',job
    state=r.projects.read(pid)
    assert state['assets']==before['assets'] and state['resultVersions']==before['resultVersions'] and len(state['nodes'])==len(before['nodes'])
    assert not job['outputs'] and job['delivery']['file']['technicalCheck']['status']=='passed'
    file=job['delivery']['file'];app=create_app(r)
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1') as client:
            url=f'/api/v1/projects/{pid}/render-downloads/{job["id"]}/{file["token"]}'
            assert (await client.get(url)).status_code==401
            client.headers['Authorization']='Bearer '+app.state.host.auth.token
            head=await client.head(url);assert head.status_code==200 and int(head.headers['Content-Length'])==file['sizeBytes']
            first=await client.get(url);second=await client.get(url)
            assert first.content==second.content and 'sha256:'+sha256(first.content).hexdigest()==file['fingerprint']
            assert first.headers['Content-Disposition'].startswith('attachment;') and first.headers['Cache-Control']=='private, no-store'
            part=await client.get(url,headers={'Range':'bytes=0-63'});assert part.status_code==206 and part.content==first.content[:64]
            assert (await client.get(url[:-1]+('x' if url[-1]!='x' else 'y'))).status_code==404
            assert (await client.get(url.replace(pid,str(uuid4())))).status_code==404
    asyncio.run(scenario())
    assert r.commands.submit(cmd)==out
    service=r.jobs.output_consumer.downloads
    assert list(service.directory(pid).glob('*.mp4')) and not list(service.directory(pid).glob('*.json'))
    r.projects.close(pid);assert query(r,pid,'job.get',jobId=job['id'])['task']['job']['delivery']==job['delivery']


def test_temporary_delivery_database_interruption_resumes_same_file_and_identity(output_runtime,monkeypatch):
    r,_=output_runtime;pid,nid,_=make(r);service=r.jobs.output_consumer.downloads
    # Interrupt the common database commit after the durable temporary file is prepared.
    seen=[]
    deliver=service.deliver
    def interrupted(consumer,ctx,manifests):
        if not seen:
            seen.append(True)
            real=r.projects.open(pid).transaction
            # Fault at the publication transaction boundary, preserving prior job/checkpoint writes.
            def transaction():raise OSError('controlled delivery registration failure')
            project=r.projects.open(pid);monkeypatch.setattr(project,'transaction',transaction)
            try:return deliver(consumer,ctx,manifests)
            finally:monkeypatch.setattr(project,'transaction',real)
        return deliver(consumer,ctx,manifests)
    monkeypatch.setattr(service,'deliver',interrupted)
    r.jobs.start();out=r.commands.submit(request(r,pid,nid,'download'));assert out['outcome']=='accepted',out
    job=wait(r,pid,out['jobIds'][0],{'succeeded','failed','interrupted'});assert job['status']=='interrupted',job
    assert job['checkpoint']['recovery']['mode']=='register_outputs'
    profile=r.jobs.executors._profiles['local.motion'];r.jobs.executors._profiles['local.motion']=replace(profile,available=lambda:False)
    control(r,pid,job['id'],'resume');job=wait(r,pid,job['id'],{'succeeded','failed'});assert job['status']=='succeeded',job
    assert not job['outputs'] and len(r.projects.read(pid)['nodes'])==1
    assert len(list(service.directory(pid).glob('*.mp4')))==1


def test_expiry_cleanup_protects_a_live_reader_and_then_removes_file(output_runtime):
    r,_=output_runtime;pid,nid,_=make(r);service=r.jobs.output_consumer.downloads;service.ttl=timedelta(seconds=1)
    r.jobs.start();out=r.commands.submit(request(r,pid,nid,'download'));assert out['outcome']=='accepted',out
    job=wait(r,pid,out['jobIds'][0],{'succeeded','failed','interrupted'});assert job['status']=='succeeded',job
    content=service.open(pid,job['id'],job['delivery']['file']['token'])
    from time import sleep
    sleep(1.1);service.cleanup(pid)
    assert (service.directory(pid)/(job['id']+'.mp4')).exists() and b''.join(content.chunks())
    service.cleanup(pid);assert not (service.directory(pid)/(job['id']+'.mp4')).exists()
    with pytest.raises(ContractError,match='RENDER_DOWNLOAD_EXPIRED'):service.open(pid,job['id'],job['delivery']['file']['token'])


@pytest.mark.parametrize('reverse',[False,True])
def test_expired_uncommitted_delivery_is_reclaimed_without_discarding_job(output_runtime,monkeypatch,reverse):
    from datetime import datetime,timezone
    from opendirector_backend.modules.assets.publication import encoded
    from opendirector_backend.modules.jobs.results import identity
    r,_=output_runtime;pid,nid,_=make(r)
    out=r.commands.submit(request(r,pid,nid,'download'));assert out['outcome']=='accepted',out
    jid=out['jobIds'][0];service=r.jobs.output_consumer.downloads;directory=service.directory(pid)
    file={'id':identity(jid,'download/0'),'token':'a'*43,'fileName':'old.mp4','mimeType':'video/mp4','fingerprint':'sha256:'+'0'*64,
        'sizeBytes':1,'expiresAt':'2000-01-01T00:00:00Z','technicalCheck':{'status':'passed','synthetic':False}}
    service.files.write_once(directory/(jid+'.json'),encoded({'file':file,'manifest':{}}));service.files.write_once(directory/(jid+'.mp4'),b'x')
    iterdir=type(directory).iterdir
    monkeypatch.setattr(type(directory),'iterdir',lambda path:iter(sorted(iterdir(path),key=lambda p:p.suffix,reverse=reverse)) if path==directory else iterdir(path))
    service.cleanup(pid)
    assert not (directory/(jid+'.json')).exists() and not (directory/(jid+'.mp4')).exists()
    assert query(r,pid,'job.get',jobId=jid)['task']['job']['status']=='queued'
