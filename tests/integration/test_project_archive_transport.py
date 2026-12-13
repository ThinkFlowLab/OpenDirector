"""Authenticated archive transfer over the shared desktop/Harmony composition."""
import asyncio,json
from urllib.parse import quote
from uuid import uuid4
import httpx
from opendirector_local.transport import create_app
from packages.backend.tests.test_motion import runtime,new_node,edit,sample
from packages.backend.tests.test_project_archive_export import finish


def test_archive_transport_auth_streaming_preview_import_and_head(runtime):
 r=runtime;pid,nid=new_node(r);edit(r,pid,nid,dict(key='save',bundle=sample()));app=create_app(r);service=r.project_archives
 async def check():
  async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1') as c:
   assert (await c.get('/api/v1/project-archives/tasks')).status_code==401
   c.headers['Authorization']='Bearer '+app.state.host.auth.token
   req=dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),includeAssistant=False,filename='宣传片 v2.opendirector')
   res=await c.post('/api/v1/project-archives/export',json=req);assert res.status_code==202,res.text
   task=await asyncio.to_thread(finish,service,req['operationId']);assert task['status']=='succeeded',task
   assert (await c.get('/api/v1/project-archives/tasks')).json()['items'][0]['task']==task
   assert (await c.post('/api/v1/project-archives/acknowledge',json=dict(contractVersion=1,operationId=req['operationId']))).json()==task
   assert (await c.get('/api/v1/project-archives/tasks')).json()['items']==[]
   url='/api/v1/project-archives/tasks/'+req['operationId']+'/download';head=await c.head(url);assert head.status_code==200 and not head.content
   assert head.headers['content-disposition'].endswith("filename*=UTF-8''"+quote(req['filename'],safe=''))
   data=await c.get(url);assert data.headers['content-disposition']==head.headers['content-disposition'];assert len(data.content)==int(head.headers['content-length'])
   uid=str(uuid4());url='/api/v1/project-archives/uploads/'+uid
   async def chunks():
    for index in range(0,len(data.content),1023):yield data.content[index:index+1023]
   preview=await c.post(url,content=chunks(),headers={'Content-Type':'application/octet-stream'});assert preview.status_code==200,preview.text
   assert preview.json()['nodeCount']==1
   req=dict(contractVersion=1,operationId=str(uuid4()),uploadId=uid,name='传输副本')
   res=await c.post('/api/v1/project-archives/import',json=req);assert res.status_code==202,res.text
   task=await asyncio.to_thread(finish,service,req['operationId']);assert task['status']=='succeeded',task
   assert (await c.post('/api/v1/project-archives/import',json=req)).json()==task
   assert (await c.get('/api/v1/project-archives/projects/'+task['projectId']+'/transcript')).json()=={'sessions':[]}
   bad=await c.post('/api/v1/project-archives/uploads/'+str(uuid4()),content=b'not a project',headers={'Content-Type':'application/octet-stream'})
   assert bad.status_code==400 and bad.json()['code']=='PROJECT_ARCHIVE_INVALID'
   bad=await c.post('/api/v1/project-archives/export',json={**req,'path':'/tmp/private'})
   assert bad.status_code==400
   code=app.state.host.auth.bootstrap();await c.post('/api/v1/session/exchange',json=dict(contractVersion=1,code=code),headers={'Origin':'http://127.0.0.1'})
   del c.headers['Authorization']
   assert (await c.post('/api/v1/project-archives/cancel',json=dict(contractVersion=1,operationId=req['operationId']),headers={'Origin':'http://127.0.0.1'})).status_code==403
 try:asyncio.run(check())
 finally:service.close()
