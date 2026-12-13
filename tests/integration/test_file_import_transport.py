from .test_asset_transport import environment,run
from uuid import uuid4
import asyncio
import httpx


def envelope(pid,token,name):
    return {'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':'nodes.import_files',
        'expectedVersions':[],'payload':{'items':[{'importToken':token,'name':name,'position':{'x':200,'y':200}}]}}


def test_auto_staging_markdown_command_and_content_share_public_contract(environment):
    async def check(client,runtime,project,nodes):
        pid=project['id'];before=runtime.projects.read(pid)
        staged=await client.post(f'/api/v1/projects/{pid}/uploads',params={'kind':'auto','name':'正文.MD'},content='# 标题\n'.encode())
        assert staged.status_code==200,staged.text
        upload=staged.json();assert upload['kind']=='text' and upload['metadata']['format']=='markdown'
        assert runtime.projects.read(pid)==before
        command=envelope(pid,upload['importToken'],'正文.MD')
        response=await client.post('/api/v1/commands',json=command)
        assert response.status_code==200 and response.json()['outcome']=='applied',response.text
        receipt=response.json();aid=receipt['location']['items'][0]['assetId']
        content=await client.get(f'/api/v1/projects/{pid}/assets/{aid}/content?download=true')
        assert content.content=='# 标题\n'.encode() and 'attachment' in content.headers['content-disposition']
        assert (await client.post('/api/v1/commands',json=command)).json()==receipt
        assert not list(runtime.assets.layout(pid)['uploads'].iterdir())
    run(environment,check)


def test_auto_upload_rejections_cleanup_and_discard_origin_checks(environment):
    async def check(client,runtime,project,nodes):
        pid=project['id'];base=f'/api/v1/projects/{pid}/uploads'
        for name,body,code in [('document.pdf',b'%PDF-1.4','UNSUPPORTED_FILE_TYPE'),('fake.txt',b'%PDF-1.4','ASSET_KIND_MISMATCH'),('binary.txt',b'\xff\0','INVALID_MEDIA')]:
            response=await client.post(base,params={'kind':'auto','name':name},content=body)
            assert response.status_code>=400 and response.json()['code']==code,response.text
        staged=(await client.post(base,params={'kind':'auto','name':'body.txt'},content=b'body')).json()
        endpoint=base+'/'+staged['importToken']
        response=await client.delete(endpoint,headers={'Origin':'http://evil.invalid'})
        assert response.status_code==403
        assert (await client.delete(endpoint)).status_code==204
        assert (await client.delete(endpoint)).status_code==204
        assert not list(runtime.assets.layout(pid)['uploads'].iterdir())
    run(environment,check)


def test_pending_import_tokens_are_not_discarded_then_original_request_recovers(environment,monkeypatch):
    async def check(client,runtime,project,nodes):
        pid=project['id'];base=f'/api/v1/projects/{pid}/uploads'
        upload=(await client.post(base,params={'kind':'auto','name':'body.txt'},content=b'body')).json()
        command=envelope(pid,upload['importToken'],'body.txt')
        with monkeypatch.context() as patch:
            def fail(*_):raise OSError('publication interrupted')
            patch.setattr(runtime.assets.files,'publish',fail)
            response=await client.post('/api/v1/commands',json=command)
            assert response.json()['code']=='RECEIPT_UNKNOWN',response.text
        response=await client.delete(base+'/'+upload['importToken'])
        assert response.status_code==409 and response.json()['code']=='IMPORT_TOKEN_IN_USE'
        response=await client.post('/api/v1/commands',json=command)
        assert response.json()['outcome']=='applied',response.text
        assert not list(runtime.assets.layout(pid)['uploads'].iterdir())
    run(environment,check)


def test_development_origin_can_preflight_upload_cleanup(environment):
    from opendirector_local.transport import create_app
    from opendirector_local.lifecycle import HostLifecycle
    runtime,project,nodes=environment;origin='http://127.0.0.1:5173'
    controller=HostLifecycle(runtime,dev_origins=[origin]);app=create_app(runtime,controller=controller)
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1') as client:
            response=await client.options(f'/api/v1/projects/{project["id"]}/uploads/{uuid4()}',headers={
                'Origin':origin,'Access-Control-Request-Method':'DELETE','Access-Control-Request-Headers':'X-OpenDirector-CSRF'})
            assert response.status_code==200 and 'DELETE' in response.headers['access-control-allow-methods']
            assert response.headers['access-control-allow-origin']==origin
    asyncio.run(check())
