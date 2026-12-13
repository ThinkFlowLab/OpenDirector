"""Project import admission and host-owned completion via public file import."""
import asyncio,json,time,shutil,os
from copy import deepcopy
from pathlib import Path
from uuid import UUID,uuid5
from urllib.parse import urlsplit,unquote
from opendirector_contracts import ContractError
from ...kernel.commands import CommandDefinition,CommandResult,Rejection,COMMANDS
from ..projects.service import utc_now
from ..jobs.executors import Executor,ExecutionInterrupted,ExecutionCancelled
from ..jobs.rules import TERMINAL
from ..web.network import public_url
from ..assets.publication import Upload,encoded
from ..assistant.placement import position
from .store import require,LIMITS
from .transport import DownloadHTTP
D='urn:opendirector:contracts:v1:downloads#/$defs/'
def identity(oid,name):return str(uuid5(UUID(oid),name))

class NetworkImports:
 def __init__(self,projects,assets,coordinator,store,web):
  self.projects,self.assets,self.jobs,self.store,self.web=projects,assets,coordinator,store,web;self.http=DownloadHTTP();self.commands=None;coordinator.imports=self
 def profile(self):return Executor('network.import','1',('asset_import',),dict(cancel=True,reconcile=False,resumeModes=['restart_local']),self.execute,resume=self.execute)
 def directory(self,pid):
  path=self.assets.layout(pid)['staging']/'network-imports';self.assets.files.directory(path);return path
 def paths(self,pid,jid):
  path=self.directory(pid);return path/(jid+'.part'),path/(jid+'.json')
 def proof(self,pid,args):
  page=public_url(args['sourcePage']) if args.get('sourcePage') else None
  if args.get('sourceRef'):
   reference=args['sourceRef'];snapshot=self.web.store.snapshot(pid,reference['snapshotId'])
   if snapshot['operation']=='web.search':
    row=next((v for v in snapshot['sources'] if v['sourceId']==reference['sourceId']),None);require(row and row['url']==args['url'],'DOWNLOAD_SOURCE_MISMATCH','下载地址不属于指定检索来源。');page=page or row['url']
   else:
    source=snapshot['source'];require(source['sourceId']==reference['sourceId'] and (source['url']==args['url'] or any(v['url']==args['url'] for v in snapshot['links'])),'DOWNLOAD_SOURCE_MISMATCH','下载地址不在指定网页的已读取链接中。');page=page or source['url']
  return page
 def prepare(self,command,fingerprint):
  require(self.jobs.accepting,'HOST_STOPPING','宿主正在退出。');args=deepcopy(command['payload']);args['url']=public_url(args['url']);page=self.proof(command['projectId'],args)
  if page:args['sourcePage']=page
  if 'title' in args:require(bool(args['title'].strip()),'INVALID_ARGUMENT','节点名称不能为空。')
  self.store.reserve(command['projectId'],args['scopeId'],command['operationId'],fingerprint)
  return dict(args,limits=deepcopy(LIMITS))
 def accept(self,tx,command,config):
  require(self.jobs.accepting,'HOST_STOPPING','宿主正在退出。');jid=identity(command['operationId'],'network-import');now=utc_now()
  job=dict(id=jid,projectId=command['projectId'],schemaVersion=1,revision=1,createdAt=now,updatedAt=now,operationId=command['operationId'],targetNodeId=None,kind='asset_import',executorKey='network.import',inputSnapshotId=None,networkImport=config,status='queued',phase='queued',progress=None,acceptedAt=now,startedAt=None,finishedAt=None,submission=dict(state='not_submitted',remoteTaskId=None),checkpoint=None,error=None,cancelRequested=False,remoteCancellation='not_requested',outputs=[])
  tx.insert('jobs',job);return CommandResult(outcome='accepted',job_ids=(jid,),location=dict(nodeId=None,resultVersionId=None,jobId=jid))
 def definitions(self):return [CommandDefinition('asset.import_url',COMMANDS+'AssetImportUrlCommand',self.accept,prepare=self.prepare,transaction_guard=lambda _:self.jobs._lock,after_commit=lambda c,r:self.jobs.notify() if r['outcome']=='accepted' else None)]
 def ready(self,pid,jid,job=None):
  job=job or self.jobs._records(pid,jid)[0];value=(job['checkpoint'] or {}).get('download');require(value is not None,'DOWNLOAD_NOT_READY','文件还未完成校验。')
  upload,content=self.assets.open_upload(pid,value['importToken'])
  try:require(content.fingerprint==value['fingerprint'] and content.size==value['sizeBytes'],'DOWNLOAD_FILE_CHANGED','已校验下载内容发生变化。')
  finally:content.close()
  return value
 def network_import(self,tx,command):
  jid=command['payload'].get('networkJobId')
  if not jid:return None
  job=tx.get('jobs',jid);require(job['kind']=='asset_import' and job['status']=='running' and not job['cancelRequested'] and self.jobs.accepting,'DOWNLOAD_IMPORT_FENCED','下载任务已取消或执行权失效，未创建节点。')
  require((job['checkpoint'] or {}).get('importRequest')==command,'DOWNLOAD_IMPORT_MISMATCH','导入信封与原任务不符。')
  return job
 def save_checkpoint(self,ctx,**fields):
  def update(job):
   cp=self.jobs._checkpoint(job,job['phase']);cp.update(deepcopy(fields));job['checkpoint']=cp
  return self.jobs._change(ctx.project_id,ctx.job_id,'progress',update,context=ctx)
 def metadata(self,pid,jid):
  _,path=self.paths(pid,jid)
  if not path.exists():return {}
  with self.assets.files.read(path) as handle:raw=handle.read(8193)
  require(len(raw)<=8192,'DOWNLOAD_FILE_INVALID','下载元数据过大。');value=json.loads(raw);require(isinstance(value,dict),'DOWNLOAD_FILE_INVALID','下载元数据无效。');return value
 def save_metadata(self,pid,jid,value):
  _,path=self.paths(pid,jid);temporary=path.with_name('.'+path.name+'.'+__import__('uuid').uuid4().hex)
  try:
   self.assets.files.write_once(temporary,encoded(value));self.assets.files.replace(temporary,path)
  finally:self.assets.files.remove(temporary)
 def classify(self,path):
  with self.assets.files.read(path) as handle:header=handle.read(32)
  if header.startswith(b'\x89PNG\r\n\x1a\n'):return 'image','download.png'
  if header.startswith(b'\xff\xd8\xff'):return 'image','download.jpg'
  if header.startswith(b'RIFF') and header[8:12]==b'WEBP':return 'image','download.webp'
  if header[4:8]==b'ftyp':return 'video','download.mp4'
  if header.startswith(b'\x1aE\xdf\xa3'):return 'video','download.webm'
  if header.startswith(b'RIFF') and header[8:12]==b'WAVE':return 'audio','download.wav'
  if header.startswith(b'fLaC'):return 'audio','download.flac'
  if header.startswith(b'OggS'):return 'audio','download.ogg'
  if header.startswith(b'ID3') or len(header)>1 and header[0]==255 and header[1]&224==224:return 'audio','download.mp3'
  raise ContractError('DOWNLOAD_NOT_MEDIA','实际内容不是支持的图片、视频或音频，未导入。')
 def stage(self,ctx,path,meta):
  ctx.check_stop();config=ctx.snapshot['configuration'];pid,jid=ctx.project_id,ctx.job_id;kind,name=self.classify(path);token=identity(jid,'upload')
  candidate=unquote(urlsplit(config['url']).path.rsplit('/',1)[-1]);suffix=Path(name).suffix
  if candidate and len(candidate)<=240 and candidate.strip()==candidate and not any(c in candidate for c in '/\\\0\r\n'):
   stem=Path(candidate).stem;name=(stem or 'download')+suffix
  layout=self.assets.layout(pid);upath=layout['uploads']/(token+'.part');receipt=layout['uploads']/(token+'.json')
  if receipt.exists():
   upload,content=self.assets.open_upload(pid,token);content.close()
  else:
   self.assets.files.remove(upath);u=Upload(self.assets,pid,kind,name=name,token=token)
   try:
    with self.assets.files.read(path) as source:
     while chunk:=source.read(1024**2):ctx.check_stop();u.write(chunk)
    upload=u.finish(check=ctx.check_stop)
   except BaseException:u.abort();raise
  from hashlib import sha256
  digest=sha256()
  with self.assets.files.read(path) as source:
   while chunk:=source.read(1024**2):ctx.check_stop();digest.update(chunk)
  require(upload['kind']==kind and upload['fingerprint']=='sha256:'+digest.hexdigest() and upload['metadata']['sizeBytes']==path.stat().st_size,'DOWNLOAD_FILE_CHANGED','下载文件与原暂存不一致。')
  facts=dict(sourcePage=config.get('sourcePage'),requestedUrl=config['url'],finalUrl=meta['finalUrl'],fetchedAt=meta['fetchedAt'],fingerprint=upload['fingerprint'],title=config.get('title'),author=None,license=None,sourceRef=config.get('sourceRef'))
  value=dict(importToken=token,fileName=name,sizeBytes=upload['metadata']['sizeBytes'],fingerprint=upload['fingerprint'],kind=kind,source=facts);self.save_checkpoint(ctx,download=value);return value
 def import_file(self,ctx,ready):
  ctx.check_stop();job=ctx.job();command=(job['checkpoint'] or {}).get('importRequest')
  if command is None:
   upload,content=self.assets.open_upload(ctx.project_id,ready['importToken'])
   try:metadata=upload['metadata']
   finally:content.close()
   item=dict(importToken=ready['importToken'],name=ready['fileName'],position=position(self.projects.read(ctx.project_id),self.assets.nodes.get(ready['kind']),metadata=metadata))
   if job['networkImport'].get('title'):item['title']=job['networkImport']['title']
   command=dict(contractVersion=1,projectId=ctx.project_id,operationId=identity(ctx.job_id,'formal-import'),command='nodes.import_files',expectedVersions=[],payload=dict(networkJobId=ctx.job_id,items=[item]));self.save_checkpoint(ctx,importRequest=command)
  # Original command dispatcher handles replay/unknown results before preparing files.
  receipt=self.commands.submit(command,origin='system')
  require(receipt['outcome']=='applied','DOWNLOAD_IMPORT_FAILED',receipt['error']['message'] if receipt['error'] else '文件尚未正式入库。')
  self.cleanup(self.jobs._records(ctx.project_id,ctx.job_id)[0])
 def execute(self,ctx):
  pid,jid=ctx.project_id,ctx.job_id;path,_=self.paths(pid,jid);config=ctx.snapshot['configuration']
  try:
   self.jobs.work_budget.check(pid)
   ctx.check_stop();ready=(ctx.job()['checkpoint'] or {}).get('download')
   if ready is None:
    meta=self.metadata(pid,jid)
    if path.exists() and meta.get('totalBytes') and path.stat().st_size==meta['totalBytes']:meta['complete']=True
    if not meta.get('complete'):
     old_spent=meta.get('spentSeconds',0);start=time.monotonic();require(old_spent<LIMITS['timeoutSeconds'],'DOWNLOAD_TIMEOUT','该文件已用完下载时间额度。')
     def save(value):meta.update(value);meta.setdefault('fetchedAt',utc_now());self.save_metadata(pid,jid,meta)
     def progress(count,total):
      meta['spentSeconds']=old_spent+time.monotonic()-start;self.save_metadata(pid,jid,meta);ctx.report('downloading',min(.8,.8*count/total) if total else None)
     ctx.report('downloading',0)
     try:received=asyncio.run(self.http.guarded(config['url'],path,meta,limit=config['limits']['fileBytes'],seconds=config['limits']['timeoutSeconds']-old_spent,check=ctx.check_stop,charge=lambda n:self.store.charge(pid,config['scopeId'],n),progress=progress,save=save))
     finally:
      # DNS/connect/header failures also consume this file's cumulative timeout.
      meta['spentSeconds']=old_spent+time.monotonic()-start;self.save_metadata(pid,jid,meta)
     save(dict(received,complete=True))
    ctx.report('validating',.85);ready=self.stage(ctx,path,meta)
   ctx.report('importing',.9);self.import_file(ctx,ready)
  except (ExecutionInterrupted,ExecutionCancelled) as error:
   try:self.finish(ctx,'cancelled' if isinstance(error,ExecutionCancelled) else 'interrupted',None)
   except ExecutionInterrupted:pass
  except Exception as error:
   # A formal import can have committed before its response was lost.
   job=self.jobs._records(pid,jid)[0]
   if job['status'] in TERMINAL:self.cleanup(job);return
   code=getattr(error,'code','DOWNLOAD_TIMEOUT' if isinstance(error,TimeoutError) else 'DOWNLOAD_NETWORK_FAILED')
   resumable=code in {'DOWNLOAD_NETWORK_FAILED','DOWNLOAD_INCOMPLETE','TEMP_WORKSPACE_BUDGET','TEMP_WORKSPACE_DISK_FULL'} or code!='DOWNLOAD_IMPORT_FAILED' and (job['checkpoint'] or {}).get('download') is not None
   self.finish(ctx,'cancelled' if job['cancelRequested'] else 'interrupted' if resumable else 'failed',None if job['cancelRequested'] else dict(code=code,message=getattr(error,'message','下载或正式导入未完成；已保留可核对结果。')))
 def finish(self,ctx,status,error):
  def update(job):
   cp=self.jobs._checkpoint(job,status);cp['recovery']={'mode':'restart_local'};job.update(status=status,phase=status,checkpoint=cp,error=error,dispatch=dict(state='held' if status=='interrupted' else 'ready',reason='resume_required' if status=='interrupted' else None))
   if status!='interrupted':job['finishedAt']=utc_now()
  saved=self.jobs._change(ctx.project_id,ctx.job_id,{'failed':'fail','interrupted':'interrupt','cancelled':'cancel_confirm'}[status],update,context=ctx);self.cleanup(saved)
 def recover(self,pid,job):
  command=(job['checkpoint'] or {}).get('importRequest')
  if command:
   found=self.commands.inspect_original(command)
   if found and found['outcome']=='applied':self.cleanup(self.jobs._records(pid,job['id'])[0]);return
   if found and found['outcome']=='rejected':
    def rejected(value):value.update(status='failed',phase='failed',progress=None,finishedAt=utc_now(),error=dict(code='DOWNLOAD_IMPORT_FAILED',message=found['error']['message']),dispatch=dict(state='ready',reason=None))
    self.cleanup(self.jobs._change(pid,job['id'],'fail',rejected));return
  def update(value):
   if value['status']=='running':value['status']='interrupted'
   if value['checkpoint'] is not None:value['checkpoint']['recovery']={'mode':'restart_local'}
   value['dispatch']=dict(state='held',reason='host_restart')
  self.jobs._change(pid,job['id'],'hold',update)
 def cleanup(self,job):
  if job['status'] not in TERMINAL:return
  pid,jid=job['projectId'],job['id'];path,meta=self.paths(pid,jid)
  if job['status'] in TERMINAL:
   command=(job['checkpoint'] or {}).get('importRequest')
   if command:
    receipt=self.commands.inspect_original(command)
    if receipt:self.assets.imports.finalize(command,receipt)
    elif job['status']!='succeeded':self.assets.imports.discard_prepared(command)
  for file in [path,meta]:self.assets.files.remove(file)
  # The upload has a deterministic identity, even if the host died before checkpointing it.
  token=identity(jid,'upload');self.assets.discard_upload(pid,token)
