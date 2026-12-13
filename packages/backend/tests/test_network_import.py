"""New network Jobs have no placeholder node and publish through public imports."""
from copy import deepcopy
import asyncio,json,time
from uuid import uuid4
from threading import Event
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.jobs.executors import ExecutionInterrupted,ExecutionCancelled
from .test_text_generation import runtime
from .test_node_content import png

def request(r,pid,url='https://example.com/source.png',scope=None):return dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),command='asset.import_url',expectedVersions=[],payload=dict(scopeId=scope or str(uuid4()),url=url))
class Transfer:
 def __init__(self,body):self.body=body;self.calls=0;self.entered=Event();self.release=Event();self.release.set()
 async def guarded(self,url,path,saved,**kw):
  self.calls+=1;self.entered.set()
  while not self.release.is_set():kw['check']();await asyncio.sleep(.01)
  kw['check']();kw['charge'](len(self.body));kw['save'](dict(finalUrl=url,etag='"fixed"',totalBytes=len(self.body)));path.write_bytes(self.body);return dict(finalUrl=url,sizeBytes=len(self.body))
def observe(r,pid,jid):return r.queries.execute(dict(contractVersion=1,projectId=pid,query='job.get',payload=dict(jobId=jid)))
def wait(r,pid,jid):
 end=time.monotonic()+10
 while time.monotonic()<end:
  value=observe(r,pid,jid)
  if value['task']['job']['status'] in {'succeeded','failed','cancelled'} or value['task']['job']['status']=='interrupted' and value['task']['job'].get('dispatch',{}).get('state')!='ready':return value
  time.sleep(.02)
 raise AssertionError(value)

def test_admission_has_no_node_then_atomic_verified_material_and_source(runtime):
 r=runtime;pid=r.projects.create('网络导入')['id'];network=r.downloads;fake=Transfer(png(120,80));network.http=fake;fake.release.clear();before=deepcopy(r.projects.read(pid));r.jobs.start();cmd=request(r,pid)
 accepted=r.commands.submit(cmd);assert accepted['outcome']=='accepted',accepted
 jid=accepted['jobIds'][0];assert accepted['location']['nodeId'] is None and not r.projects.read(pid)['nodes'];assert fake.entered.wait(3)
 task=observe(r,pid,jid);assert task['inputSnapshot'] is None and task['task']['job']['kind']=='asset_import';assert r.commands.submit(cmd)==accepted
 fake.release.set();final=wait(r,pid,jid);assert final['task']['job']['status']=='succeeded',final
 state=r.projects.read(pid);assert len(state['nodes'])==len(state['assets'])==len(state['resultVersions'])==1 and not state['inputSnapshots'];n=state['nodes'][0];a=state['assets'][0];result=state['resultVersions'][0]
 assert n['binding']['role']=='material' and result['jobId']==jid and a['provenance']['sourceKind']=='downloaded' and a['provenance']['networkSource']['finalUrl']==cmd['payload']['url']
 assert n['currentResultVersionId']==result['id'] and fake.calls==1 and network.store.usage(pid,cmd['payload']['scopeId'])['files']==1
 assert r.commands.submit(cmd)==accepted and len(r.projects.read(pid)['nodes'])==1
 end=time.monotonic()+2
 while list(network.directory(pid).glob('*.part')) and time.monotonic()<end:time.sleep(.02)
 assert not list(network.directory(pid).glob('*.part'))

def test_invalid_binary_and_scope_quota_never_create_nodes(runtime):
 r=runtime;pid=r.projects.create('下载拒绝')['id'];fake=Transfer(b'<html>not media</html>');r.downloads.http=fake;r.jobs.start();scope=str(uuid4())
 for _ in range(6):
  reply=r.commands.submit(request(r,pid,scope=scope));assert reply['outcome']=='accepted';out=wait(r,pid,reply['jobIds'][0]);assert out['task']['job']['error']['code']=='DOWNLOAD_NOT_MEDIA'
 last=r.commands.submit(request(r,pid,scope=scope));assert last['outcome']=='rejected' and last['error']['code']=='DOWNLOAD_BUDGET_EXHAUSTED'
 assert not r.projects.read(pid)['nodes'] and not r.projects.read(pid)['assets'] and fake.calls==6

def test_running_download_cancel_is_local_and_has_no_placeholder(runtime):
 r=runtime;pid=r.projects.create('取消下载')['id'];fake=Transfer(png());fake.release.clear();r.downloads.http=fake;r.jobs.start();accepted=r.commands.submit(request(r,pid));jid=accepted['jobIds'][0];assert fake.entered.wait(3);job=observe(r,pid,jid)['task']['job']
 cancel=dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),command='job.cancel',expectedVersions=[dict(objectType='job',id=jid,revision=job['revision'])],payload=dict(jobId=jid))
 assert r.commands.submit(cancel)['outcome']=='applied';out=wait(r,pid,jid);assert out['task']['job']['status']=='cancelled' and not r.projects.read(pid)['nodes']

def control(r,pid,jid,key):
 job=observe(r,pid,jid)['task']['job'];return r.commands.submit(dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),command='job.'+key,expectedVersions=[dict(objectType='job',id=jid,revision=job['revision'])],payload=dict(jobId=jid)))

def test_import_commit_lost_response_never_duplicates_and_can_reopen(runtime,monkeypatch):
 r=runtime;pid=r.projects.create('入库丢响应')['id'];fake=Transfer(png());r.downloads.http=fake;submit=r.commands.submit
 def lost(command,**kw):
  value=submit(command,**kw)
  if command['command']=='nodes.import_files':raise ConnectionError('simulated lost receipt')
  return value
 monkeypatch.setattr(r.commands,'submit',lost);r.jobs.start();cmd=request(r,pid);receipt=submit(cmd);jid=receipt['jobIds'][0];final=wait(r,pid,jid);assert final['task']['job']['status']=='succeeded'
 deadline=time.monotonic()+2
 while r.jobs.active_count and time.monotonic()<deadline:time.sleep(.01)
 assert fake.calls==1 and len(r.projects.read(pid)['nodes'])==1
 with monkeypatch.context() as m:
  m.setattr(r.commands,'submit',submit);assert submit(cmd)==receipt
 assert len(r.projects.read(pid)['assets'])==1

def test_download_ready_restart_requires_explicit_resume_and_no_refetch(runtime,monkeypatch):
 from opendirector_local.bootstrap import create_runtime
 r=runtime;pid=r.projects.create('完整下载恢复')['id'];fake=Transfer(png());r.downloads.http=fake;stage=r.downloads.stage
 def pause(*args):stage(*args);raise ExecutionInterrupted()
 monkeypatch.setattr(r.downloads,'stage',pause);r.jobs.start();receipt=r.commands.submit(request(r,pid));jid=receipt['jobIds'][0];assert wait(r,pid,jid)['task']['job']['status']=='interrupted'
 assert not r.projects.read(pid)['nodes'];r.jobs.stop();r.projects.close_all()
 other=create_runtime(generation_adapters=());untouched=Transfer(png());other.downloads.http=untouched
 try:
  other.jobs.start();job=observe(other,pid,jid)['task']['job'];assert job['status']=='interrupted' and untouched.calls==0 and not other.projects.read(pid)['nodes']
  assert control(other,pid,jid,'resume')['outcome']=='applied';out=wait(other,pid,jid);assert out['task']['job']['status']=='succeeded' and untouched.calls==0 and len(other.projects.read(pid)['nodes'])==1
 finally:other.jobs.stop();other.processes.shutdown();other.archives.close();other.projects.close_all()

def test_partial_binary_resumes_with_persisted_strong_etag(runtime):
 import httpcore
 from opendirector_backend.modules.downloads.transport import DownloadHTTP
 from .test_download_stream import Response,Pool
 r=runtime;pid=r.projects.create('断点续传')['id'];body=png(120,80);split=len(body)//2;requests=[]
 class Partial(Response):
  async def aiter_stream(self):yield body[:split];raise httpcore.ReadError('controlled interruption')
 responses=[Partial(200,{'content-type':'image/png','content-length':len(body),'etag':'"stable"'},[])]
 r.downloads.http=DownloadHTTP(pool_factory=lambda **_:Pool(responses,requests));r.jobs.start();cmd=request(r,pid);receipt=r.commands.submit(cmd);jid=receipt['jobIds'][0];paused=wait(r,pid,jid);assert paused['task']['job']['status']=='interrupted',paused
 assert not r.projects.read(pid)['nodes']
 responses[:]=[Response(206,{'content-type':'image/png','content-length':len(body)-split,'content-range':f'bytes {split}-{len(body)-1}/{len(body)}','etag':'"stable"'},[body[split:]])]
 assert control(r,pid,jid,'resume')['outcome']=='applied';final=wait(r,pid,jid);assert final['task']['job']['status']=='succeeded',final
 assert len(requests)==2 and r.downloads.store.usage(pid,cmd['payload']['scopeId'])==dict(files=1,responseBytes=len(body))
 a=r.projects.read(pid)['assets'][0]
 file=r.assets.open_content(pid,a['id'])
 try:assert file.handle.read()==body
 finally:file.close()

def test_explicit_new_operation_can_import_same_url_without_silent_merge(runtime):
 r=runtime;pid=r.projects.create('同址新意图')['id'];r.downloads.http=Transfer(png());r.jobs.start();scope=str(uuid4())
 for _ in range(2):
  reply=r.commands.submit(request(r,pid,scope=scope));assert wait(r,pid,reply['jobIds'][0])['task']['job']['status']=='succeeded'
 assert len(r.projects.read(pid)['nodes'])==2 and len(r.projects.read(pid)['assets'])==2

def test_copy_downloaded_asset_to_other_project_keeps_original_network_facts(runtime):
 r=runtime;pid=r.projects.create('网络来源')['id'];r.downloads.http=Transfer(png());r.jobs.start();reply=r.commands.submit(request(r,pid));assert wait(r,pid,reply['jobIds'][0])['task']['job']['status']=='succeeded';source=r.projects.read(pid)['assets'][0];target=r.projects.create('来源接手')['id']
 envelope=dict(contractVersion=1,projectId=target,operationId=str(uuid4()),command='nodes.add_assets',expectedVersions=[],payload=dict(sourceProjectId=pid,items=[dict(asset=dict(assetId=source['id'],kind=source['kind'],fingerprint=source['fingerprint']),position=dict(x=0,y=0))]))
 receipt=r.commands.submit(envelope);assert receipt['outcome']=='applied',receipt
 copied=r.projects.read(target)['assets'][0];assert copied['provenance']['importSource']['networkSource']==source['provenance']['networkSource']

def test_cancel_during_media_probe_terminates_without_waiting_for_probe_timeout(runtime,monkeypatch):
 r=runtime;pid=r.projects.create('校验时取消')['id'];r.downloads.http=Transfer(png());probe=r.assets.probe.describe;entered=Event()
 def delayed(*args,**kw):
  if kw.get('check'):
   entered.set()
   while True:kw['check']();time.sleep(.01)
  return probe(*args,**kw)
 monkeypatch.setattr(r.assets.probe,'describe',delayed);r.jobs.start();reply=r.commands.submit(request(r,pid));jid=reply['jobIds'][0];assert entered.wait(3);at=time.monotonic();assert control(r,pid,jid,'cancel')['outcome']=='applied';assert wait(r,pid,jid)['task']['job']['status']=='cancelled';assert time.monotonic()-at<1 and not r.projects.read(pid)['nodes']

def test_import_job_can_be_found_by_its_output_node(runtime):
 r=runtime;pid=r.projects.create('按成果查任务')['id'];r.downloads.http=Transfer(png());r.jobs.start();receipt=r.commands.submit(request(r,pid));assert wait(r,pid,receipt['jobIds'][0])['task']['job']['status']=='succeeded';nid=r.projects.read(pid)['nodes'][0]['id']
 out=r.queries.execute(dict(contractVersion=1,projectId=pid,query='job.list',payload=dict(targetNodeId=nid,limit=10)))
 assert len(out['items'])==1 and out['items'][0]['job']['id']==receipt['jobIds'][0]

def test_definite_formal_import_rejection_is_not_an_endless_resume(runtime,monkeypatch):
 r=runtime;pid=r.projects.create('确定拒绝')['id'];r.downloads.http=Transfer(png());submit=r.commands.submit
 def reject(cmd,**kw):
  if cmd['command']=='nodes.import_files':return dict(outcome='rejected',error=dict(message='正式输入被确定拒绝。'))
  return submit(cmd,**kw)
 monkeypatch.setattr(r.commands,'submit',reject);r.jobs.start();reply=submit(request(r,pid));out=wait(r,pid,reply['jobIds'][0]);assert out['task']['job']['status']=='failed' and out['task']['job']['error']['code']=='DOWNLOAD_IMPORT_FAILED' and not out['task']['actions']['resume']['available'];assert not r.projects.read(pid)['nodes']

def test_uncommitted_import_cleanup_owns_only_prepared_files_and_creates_no_receipt(runtime,monkeypatch):
 from opendirector_backend.kernel.commands import request_fingerprint
 r=runtime;pid=r.projects.create('未提交文件清理')['id'];r.downloads.http=Transfer(png());stage=r.downloads.stage
 def pause(*args):stage(*args);raise ExecutionInterrupted()
 monkeypatch.setattr(r.downloads,'stage',pause);r.jobs.start();accepted=r.commands.submit(request(r,pid));jid=accepted['jobIds'][0]
 job=wait(r,pid,jid)['task']['job'];assert job['status']=='interrupted';ready=job['checkpoint']['download']
 command=dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),command='nodes.import_files',expectedVersions=[],payload=dict(networkJobId=jid,items=[dict(importToken=ready['importToken'],name=ready['fileName'],position=dict(x=0,y=0))]))
 imports=r.assets.imports;manifest=imports.prepare(command,request_fingerprint(command),lambda:imports.validate(command));layout=r.assets.layout(pid)
 destination=layout['assets']/manifest['entries'][0]['targetAssetId'];unrelated=layout['assets']/str(uuid4());unrelated.write_bytes(b'unrelated')
 assert destination.exists();imports.discard_prepared(command)
 assert not destination.exists() and unrelated.read_bytes()==b'unrelated' and not imports._paths(layout,command['operationId'])[0].exists()
 assert r.commands.inspect_original(command) is None and not r.projects.read(pid)['assets']
 assert (layout['uploads']/(ready['importToken']+'.part')).exists()

def test_connection_failures_before_headers_still_consume_cumulative_file_timeout(runtime):
 r=runtime;pid=r.projects.create('连接耗时计量')['id']
 class ConnectionFailure:
  async def guarded(self,*args,**kwargs):await asyncio.sleep(.12);raise ConnectionError('no headers')
 r.downloads.http=ConnectionFailure();r.jobs.start();reply=r.commands.submit(request(r,pid));jid=reply['jobIds'][0]
 assert wait(r,pid,jid)['task']['job']['status']=='interrupted';first=r.downloads.metadata(pid,jid)['spentSeconds'];assert first>=.1
 assert control(r,pid,jid,'resume')['outcome']=='applied';assert wait(r,pid,jid)['task']['job']['status']=='interrupted'
 assert r.downloads.metadata(pid,jid)['spentSeconds']>=first+.1 and not r.projects.read(pid)['nodes']
