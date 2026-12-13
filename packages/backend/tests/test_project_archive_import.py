from copy import deepcopy
from uuid import uuid4
import time
from opendirector_backend.modules.project_archives.codec import Reader
from .test_motion import runtime,new_node,edit,working_edit,sample,query,submit
from .test_project_archive_export import finish


def exported(r,pid):
 service=r.project_archives;oid=str(uuid4());service.start('export',dict(contractVersion=1,projectId=pid,operationId=oid,includeAssistant=False));t=finish(service,oid);assert t['status']=='succeeded',t
 return service.download(oid)


def uploaded(service,path):
 uid=str(uuid4())
 with service.begin_upload(uid) as out:out.write(path.read_bytes());service.files.sync(out)
 service.finish_upload(uid);return uid


def imported(service,uid,name='副本',oid=None):
 req=dict(contractVersion=1,operationId=oid or str(uuid4()),uploadId=uid,name=name);service.start('import',req);t=finish(service,req['operationId']);assert t['status']=='succeeded',t;return t['projectId'],req,t


def test_import_preserves_formal_working_timeline_undo_and_source(runtime):
 r=runtime;pid,nid=new_node(r);edit(r,pid,nid,dict(key='save',bundle=sample()));b=sample();b['source']=b['source'].replace('#c7000b','#0b00c7');working_edit(r,pid,nid,dict(key='save',bundle=b))
 tid=submit(r,pid,'timeline.create',dict(position=dict(x=10,y=10)))['location']['nodeId']
 source=r.projects.read(pid);v=query(r,pid,'timeline.get',nodeId=tid);submit(r,pid,'timeline.edit',dict(nodeId=tid,operation=dict(key='add',sourceNodeId=nid)),v['expectedVersions']+[dict(objectType='node',id=nid,revision=next(n for n in source['nodes'] if n['id']==nid)['revision'])])
 extra=submit(r,pid,'node.create',dict(kind='text',position=dict(x=50,y=60)))['location']['nodeId']
 before=r.projects.read(pid);service=r.project_archives
 try:
  uid=uploaded(service,exported(r,pid));target,request,task=imported(service,uid)
  assert service.start('import',request)==task
  other,_,_=imported(service,uid);assert other!=target and target!=pid
  value=query(r,target,'motion.get',nodeId=nid,scope='working');assert value['bundle']==b and value['working']['dirty']
  assert query(r,target,'timeline.get',nodeId=tid)['document']['data']==query(r,pid,'timeline.get',nodeId=tid)['document']['data']
  state=r.projects.read(target)
  for asset in state['assets']:
   content=r.assets.open_content(target,asset['id'])
   try:assert content.fingerprint==asset['fingerprint']
   finally:content.close()
  # Canvas action head is re-keyed for this project and restores live identities.
  status=query(r,target,'history.status');assert status['undo']['available'],status
  assert submit(r,target,'history.undo',dict(historyRevision=status['revision'],actionId=status['undo']['actionId']))['outcome']=='applied'
  assert r.projects.read(pid)==before
  r.projects.close(target);assert r.projects.read(target)['project']['id']==target
 finally:service.close()


def test_library_reference_stays_fixed_after_global_delete_and_reexport(runtime):
 from .test_motion_library import save as save_library,set_library_prompt
 r=runtime;pid,nid=new_node(r);item=save_library(r.motion_library)['item'];set_library_prompt(r,pid,nid,[item]);service=r.project_archives
 try:
  r.motion_library.delete(dict(contractVersion=1,operationId=str(uuid4()),libraryId=item['libraryId'],expectedVersion=item['version']))
  path=exported(r,pid);uid=uploaded(service,path)
  target,_,_=imported(service,uid)
  value=r.motion_library.project_fixed(dict(libraryId=item['libraryId'],version=item['version']),target);assert value['item']==item
  base=query(r,target,'generation.get',nodeId=nid)
  out=submit(r,target,'generation.save',dict(nodeId=nid,specId=base['spec']['id'],promptParts=base['spec']['promptParts'],parameters=base['spec']['parameters'],parameterSchemaKey=base['spec']['parameterSchemaKey'],modelBinding=base['spec']['modelBinding']),base['expectedVersions']);assert out['outcome']=='applied',out
  final=exported(r,target)
  with Reader(final,r.nodes.catalog) as reader:reader.verify();assert reader.json('project/document.json')['context']['libraries'][0]['item']==item
 finally:service.close()


def test_failure_after_publish_recovers_same_project(runtime,monkeypatch):
 r=runtime;pid,nid=new_node(r);service=r.project_archives
 try:
  uid=uploaded(service,exported(r,pid));original=r.projects.store.files.publish;calls=[]
  def fault(source,target):
   original(source,target)
   if target.parent==r.projects.store.root and target.name!=pid and not calls:calls.append(True);raise OSError('after commit')
  monkeypatch.setattr(r.projects.store.files,'publish',fault)
  req=dict(contractVersion=1,operationId=str(uuid4()),uploadId=uid,name='恢复')
  service.start('import',req);t=finish(service,req['operationId']);assert t['status']=='failed',t
  count=len(r.projects.list_projects()['projects']);service.start('import',req);t=finish(service,req['operationId']);assert t['status']=='succeeded',t
  assert len(r.projects.list_projects()['projects'])==count
 finally:service.close()


def test_imported_private_library_can_submit_a_new_generation(runtime):
 from .test_motion_library import save as save_library,set_library_prompt
 from .test_motion_generation_inputs import enable_admission,admission,frozen
 from .test_text_generation import configure
 from .test_motion_stage2 import bind
 r=runtime;configure(r);enable_admission(r);pid,nid=new_node(r);bind(r,pid,nid)
 item=save_library(r.motion_library)['item'];assert set_library_prompt(r,pid,nid,[item])['outcome']=='applied';s=r.project_archives
 try:
  uid=uploaded(s,exported(r,pid));target,_,_=imported(s,uid)
  r.motion_library.delete(dict(contractVersion=1,operationId=str(uuid4()),libraryId=item['libraryId'],expectedVersion=item['version']))
  result=admission(r,target,nid);assert result['outcome']=='accepted',result
  state=r.projects.read(target);job=next(j for j in state['jobs'] if j['id']==result['jobIds'][0]);assert not job.get('archiveOrigin')
  assert frozen(r,target)['resolvedInputs'][0]['sourceTrace']['library']['libraryId']==item['libraryId']
  submit(r,target,'job.cancel',dict(jobId=job['id']),[dict(objectType='job',id=job['id'],revision=job['revision'])])
  from .test_agent_generation import agent,ok
  h=agent(r,target);selection={k:item[k] for k in ['libraryId','version']}
  read=ok(h,'motion_library_get',selection)
  added=ok(h,'motion_library_add',{**selection,'basisRef':read['basisRef']})
  assert added['location']['nodeId']!=nid
 finally:s.close()
