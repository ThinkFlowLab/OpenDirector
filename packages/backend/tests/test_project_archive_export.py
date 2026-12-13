import time
from copy import deepcopy
from uuid import uuid4
from opendirector_backend.modules.project_archives.codec import Reader
from .test_motion import runtime,new_node,edit,sample,query,submit


def finish(service,oid):
 end=time.monotonic()+30
 while time.monotonic()<end:
  t=service.task(oid)
  if t['status'] in {'succeeded','failed','cancelled'}:return t
  time.sleep(.03)
 raise TimeoutError('archive not complete')


def test_export_is_complete_independent_and_does_not_change_source(runtime):
 r=runtime;pid,nid=new_node(r);edit(r,pid,nid,dict(key='save',bundle=sample()));before=r.projects.read(pid);service=r.project_archives
 req=dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),includeAssistant=False,filename='自定义工程包 🎬.opendirector')
 try:
  service.start('export',req);task=finish(service,req['operationId']);assert task['status']=='succeeded' and task['filename']==req['filename'],task
  with Reader(service.download(req['operationId']),r.nodes.catalog) as reader:
   reader.verify();d=reader.json('project/document.json');assert d['state']==before
   assert set(reader.files)=={'project/document.json',*['assets/'+a['id'] for a in before['assets']]}
  assert r.projects.read(pid)==before
  assert service.start('export',req)==task
  assert service.pending()['items'][0]['request']==req
  assert service.acknowledge(req['operationId'])==task
  assert service.pending()['items']==[]
 finally:service.close()


def test_export_rejects_active_task_without_cancelling_it(runtime):
 from .test_text_generation import configure,save
 from .test_references import create
 from .test_generation_access import submission
 r=runtime;pid=r.projects.create('任务')['id'];n=create(r,pid);save(r,pid,n,configure(r),[dict(type='text',text='归档')]);r.commands.submit(submission(r,pid,n['id']));before=r.projects.read(pid);service=r.project_archives;oid=str(uuid4())
 try:
  service.start('export',dict(contractVersion=1,projectId=pid,operationId=oid,includeAssistant=False));t=finish(service,oid)
  assert t['status']=='failed' and t['errorCode']=='PROJECT_ARCHIVE_UNSETTLED',t
  assert r.projects.read(pid)==before
 finally:service.close()
