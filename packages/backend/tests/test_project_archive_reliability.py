"""Archive recovery, leases, hostile packages and readonly assistant history."""
from copy import deepcopy
from threading import Event
from uuid import uuid4
from zipfile import ZipFile
import os,time,json
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.project_archives.codec import Reader,Writer,safe_name
from opendirector_backend.modules.assets.publication import encoded
from .test_motion import runtime,new_node,edit,sample
from .test_project_archive_import import exported,uploaded,imported
from .test_project_archive_export import finish


def test_cancel_snapshot_releases_lease_and_restart_uses_original_request(runtime,monkeypatch):
 r=runtime;pid,nid=new_node(r);edit(r,pid,nid,dict(key='save',bundle=sample()));s=r.project_archives;entered=Event();go=Event();original=Writer.add
 def slow(writer,name,chunks,check=lambda:None):
  if name.startswith('assets/'):
   entered.set();go.wait(10);check()
  return original(writer,name,chunks,check)
 monkeypatch.setattr(Writer,'add',slow);req=dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),includeAssistant=False)
 try:
  s.start('export',req);assert entered.wait(20)
  assert not r.recycle.check(pid)['allowed']
  assert r.assets.deletions.readers
  s.cancel(req['operationId']);go.set();assert finish(s,req['operationId'])['status']=='cancelled'
  assert not r.assets.deletions.readers
  assert not s.path(req['operationId'],'.working').exists()
  assert not s.path(req['operationId'],'.opendirector').exists()
  # Model host-loss journal directly: accepted identity must survive restart.
  row=s._journal(req['operationId']);row['task'].update(status='running',errorCode=None);s.save_json(s.path(req['operationId'],'.task.json'),row)
  pending=s.pending()['items'];assert pending[0]['request']==req and pending[0]['task']['errorCode']=='PROJECT_ARCHIVE_INTERRUPTED'
  s.start('export',req);assert finish(s,req['operationId'])['status']=='succeeded'
  with pytest.raises(ContractError,match='OPERATION_ID_REUSED'):s.start('export',{**req,'includeAssistant':True})
 finally:go.set();s.close()


def test_optional_conversation_is_plain_readonly_and_does_not_restore_engine(runtime):
 from .test_agent_ledger import bindings
 r=runtime;pid,nid=new_node(r);s=r.project_archives;a=r.assistant;session=a.create_session(pid)
 run=a.accept(dict(contractVersion=1,projectId=pid,sessionId=session['sessionId'],requestId=str(uuid4()),text='归档讨论',references=[],previousRunId=None),**bindings())
 run=a.transition(pid,run['runId'],'running',expected_revision=run['revision']);a.finish(pid,run['runId'],status='succeeded',completion='complete',summary='只读答复')
 try:
  req=dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),includeAssistant=True);s.start('export',req);assert finish(s,req['operationId'])['status']=='succeeded'
  path=s.download(req['operationId'])
  with Reader(path,r.nodes.catalog) as reader:
   doc=reader.json('project/document.json');text=json.dumps(doc,ensure_ascii=False)
   assert '只读答复' in text and 'tool_catalog' not in text
  target,_,_=imported(s,uploaded(s,path));ctx=s.context(target);assert ctx['transcript'][0]['messages'][0]['text']=='归档讨论'
  assert a.query(dict(contractVersion=1,projectId=target,query='agent.session.list',payload=dict(after=0,limit=20)))['items']==[]
  # The unchecked default must also remove a previously imported transcript.
  with Reader(exported(r,target),r.nodes.catalog) as reader:assert reader.json('project/document.json')['context']['transcript']==[]
 finally:s.close()


def test_invalid_history_font_and_real_media_never_publish(runtime,tmp_path):
 r=runtime;pid,nid=new_node(r);edit(r,pid,nid,dict(key='save',bundle=sample()));s=r.project_archives
 try:
  source=exported(r,pid)
  with Reader(source,r.nodes.catalog) as reader:
   base=reader.json('project/document.json');members={n:b''.join(reader.chunks(n)) for n in reader.files};manifest={k:v for k,v in reader.manifest.items() if k!='files'}
  before=len(r.projects.list_projects()['projects'])
  for kind in ['history','font','asset']:
   doc=deepcopy(base);content=dict(members)
   if kind=='history':doc['history'][-1]['patches'][0]['fields']=[{'path':['projectId'],'before':'x','after':'y','hadBefore':True,'hadAfter':True}]
   elif kind=='font':doc['context']['fonts']['motion']='sha256:'+'0'*64
   else:
    # Rewrite a motion asset to valid JSON bytes with matching archive hashes
    # but invalid actual motion metadata; hidden publication must roll back.
    from hashlib import sha256
    asset=doc['state']['assets'][0];raw=b'{}';content[asset['storageKey']]=raw
    asset['fingerprint']='sha256:'+sha256(raw).hexdigest();asset['metadata']['sizeBytes']=len(raw)
   content['project/document.json']=encoded(doc);path=tmp_path/(kind+'.opendirector');w=Writer(path)
   for name,raw in content.items():w.add(name,[raw])
   w.finish(manifest)
   with pytest.raises((ContractError,AssertionError)):
    uid=uploaded(s,path);imported(s,uid)
   assert len(r.projects.list_projects()['projects'])==before
 finally:s.close()


@pytest.mark.parametrize('name',['../escape','C:/secret','a\\b','/root','CON','a/../b','a.','AUX.txt','a//b'])
def test_archive_member_names_are_portable(name):
 with pytest.raises(ContractError):safe_name(name)


def test_edits_during_pack_do_not_change_the_frozen_copy(runtime,monkeypatch):
 from .test_motion import submit,query
 r=runtime;pid,nid=new_node(r);edit(r,pid,nid,dict(key='save',bundle=sample()));s=r.project_archives;before=r.projects.read(pid)
 entered,go=Event(),Event();original=Writer.add
 def slow(writer,name,chunks,check=lambda:None):
  if name.startswith('assets/'):entered.set();go.wait(10)
  return original(writer,name,chunks,check)
 monkeypatch.setattr(Writer,'add',slow);oid=str(uuid4())
 try:
  s.start('export',dict(contractVersion=1,projectId=pid,operationId=oid,includeAssistant=False));assert entered.wait(15)
  node=next(n for n in before['nodes'] if n['id']==nid)
  assert submit(r,pid,'node.rename',dict(nodeId=nid,title='打包期间的新名称'),[dict(objectType='node',id=nid,revision=node['revision'])])['outcome']=='applied'
  go.set();assert finish(s,oid)['status']=='succeeded'
  with Reader(s.download(oid),r.nodes.catalog) as reader:assert reader.json('project/document.json')['state']==before
  assert r.projects.read(pid)['nodes'][0]['title']=='打包期间的新名称'
 finally:go.set();s.close()


def test_export_published_before_receipt_reuses_original_bytes(runtime,monkeypatch):
 from .test_motion import submit
 r=runtime;pid,nid=new_node(r);s=r.project_archives;original=s.files.replace;failed=[];oid=str(uuid4());request=dict(contractVersion=1,projectId=pid,operationId=oid,includeAssistant=False)
 def fault(source,target):
  original(source,target)
  if target.suffix=='.opendirector' and not failed:failed.append(True);raise OSError('published before journal')
 monkeypatch.setattr(s.files,'replace',fault)
 try:
  s.start('export',request);assert finish(s,oid)['errorCode']=='PROJECT_ARCHIVE_INTERRUPTED'
  before=s.path(oid,'.opendirector').read_bytes();node=r.projects.read(pid)['nodes'][0]
  submit(r,pid,'node.rename',dict(nodeId=nid,title='归档完成后的编辑'),[dict(objectType='node',id=nid,revision=node['revision'])])
  s.start('export',request);assert finish(s,oid)['status']=='succeeded';assert s.download(oid).read_bytes()==before
 finally:s.close()
