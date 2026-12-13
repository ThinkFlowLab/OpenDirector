"""Recoverable, project-scoped temporary delivery without formal Asset/ResultVersion rows."""
from datetime import datetime,timedelta,timezone
from secrets import token_urlsafe,compare_digest
from threading import RLock
from uuid import UUID
from copy import deepcopy
import re
from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from ..assets.publication import Content,encoded
from ..jobs.results import identity
from ..jobs.events import record_event
from ..projects.service import utc_now

SCHEMA='urn:opendirector:contracts:v1:jobs#/$defs/RenderTemporaryFile'


class RenderDownloads:
    ttl=timedelta(hours=24)
    budget=4*1024**3
    def __init__(self,projects,publication,outputs):
        self.projects,self.publication,self.outputs=projects,publication,outputs
        self.files=publication.files;self.catalog=projects.store.registry.catalog;self.lock=RLock();self.live={}

    def directory(self,pid):
        root=self.projects.store.directory(pid)
        for path in (root,root/'staging'):self.files.check_directory(path) if path==root else self.files.directory(path)
        path=root/'staging'/'render-downloads';self.files.directory(path);return path

    def cleanup(self,pid):
        with self.lock:
            # Cache expiry needs validated Job facts, not unrelated documents or
            # historical input snapshots from every project in the workspace.
            jobs={j['id']:j for j in self.projects.read_records(pid,'jobs')};directory=self.directory(pid)
            names=set()
            for path in directory.iterdir():
                if path.name.startswith('.writing-'):
                    try:UUID(path.name[len('.writing-'):])
                    except ValueError:continue
                    self.files.remove(path);continue
                if path.suffix not in {'.mp4','.json'}:continue
                try:UUID(path.stem)
                except ValueError:continue
                names.add(path.stem)
            # Decide once per task, before removing its journal; directory order is irrelevant.
            for jid in names:
                job=jobs.get(jid);file=(job or {}).get('delivery',{}).get('file');journal=directory/(jid+'.json')
                if job and not file and journal.exists():
                    with self.files.read(journal) as handle:row=loads(handle.read(65537))
                    file=self.catalog.validate(SCHEMA,row['file'])
                expired=bool(file and datetime.fromisoformat(file['expiresAt'].replace('Z','+00:00'))<=datetime.now(timezone.utc))
                keep=job and (job['status'] not in {'succeeded','failed','cancelled'} or job['status']=='succeeded' and file) and not expired
                if not keep and not self.live.get((pid,jid)):
                    for suffix in ('.json','.mp4'):self.files.remove(directory/(jid+suffix))

    def deliver(self,consumer,context,manifests):
        coordinator=context.coordinator;job=coordinator.registration_job(context);pid,jid=job['projectId'],job['id']
        if len(manifests)!=1 or manifests[0]['outputIndex']!=0:raise ContractError('INVALID_PUBLICATION','临时下载交付槽位不符。')
        manifest=manifests[0];self.outputs._identity(manifest,job)
        facts=consumer._facts(pid,manifest)
        consumer._asset(job,context.snapshot,manifest,facts)  # Reuse media specifications, never publish an asset.
        with self.lock:
            for project in self.projects.list_projects()['projects']:self.cleanup(project['id'])
            self.cleanup(pid);directory=self.directory(pid);journal=directory/(jid+'.json');path=directory/(jid+'.mp4')
            if journal.exists():
                with self.files.read(journal) as handle:row=loads(handle.read(65537))
                if set(row)!={'file','manifest'} or row['manifest']!=manifest:raise ContractError('INVALID_PUBLICATION','临时交付依据已变化。')
                file=self.catalog.validate(SCHEMA,row['file'])
                if file['id']!=identity(jid,'download/0') or file['fingerprint']!=manifest['fingerprint'] or file['sizeBytes']!=manifest['sizeBytes']:
                    raise ContractError('INVALID_PUBLICATION','临时交付身份不符。')
            else:
                if coordinator.work_budget.download_bytes()+manifest['sizeBytes']>self.budget:
                    raise ContractError('RENDER_DOWNLOAD_BUDGET','临时视频空间不足，请等待旧下载过期后重试。')
                title=context.snapshot['targetNode']['title']
                title=re.sub(r'[\\/\x00-\x1f\x7f]','_',title)[:180] or 'OpenDirector-video'
                file={'id':identity(jid,'download/0'),'token':token_urlsafe(32),'fileName':title+'.mp4','mimeType':'video/mp4',
                    'fingerprint':manifest['fingerprint'],'sizeBytes':manifest['sizeBytes'],
                    'expiresAt':(datetime.now(timezone.utc)+self.ttl).isoformat().replace('+00:00','Z'),
                    'technicalCheck':{'status':'passed','synthetic':False}}
                self.catalog.validate(SCHEMA,file);self.files.write_once(journal,encoded({'file':file,'manifest':manifest}))
            if not path.exists():self.files.publish(consumer._body(pid,manifest),path)
            handle,_=self.publication._verify(path,file['fingerprint'],file['sizeBytes']);handle.close()
            key=(pid,jid);self.live[key]=self.live.get(key,0)+1
        # A file lease protects this verified delivery while committing. Do not
        # wait for the coordinator while holding the download/cache mutex.
        try:
            with coordinator._lock:
                coordinator.registration_job(context)
                with self.projects.open(pid).transaction() as tx:
                    before=tx.get('jobs',jid);now=utc_now();cp=deepcopy(before['checkpoint'])
                    cp.update(stage='outputs_registered',executionOutcome='completed',outputChecks=[{'manifestId':manifest['id'],
                        'outputIndex':0,'fingerprint':manifest['fingerprint'],'status':'passed','error':None}]);cp.pop('recovery',None);cp.pop('registrationError',None)
                    if before['cancelRequested'] or before['checkpoint'].get('executionOutcome')=='failed':
                        raise ContractError('INVALID_PUBLICATION','取消或失败的任务不能交付临时下载。')
                    after={**before,'revision':before['revision']+1,'updatedAt':now,'status':'succeeded','phase':'completed',
                        'progress':1,'finishedAt':now,'error':None,'checkpoint':cp,'delivery':{'target':'download','file':file},'dispatch':{'state':'ready','reason':None}}
                    tx.update('jobs',after,before['revision']);record_event(tx,before,after,'outputs_registered')
        finally:
            with self.lock:
                self.live[key]-=1
                if not self.live[key]:del self.live[key]
        self.clean_handoff(after)

    def clean_handoff(self,job):
        file=job.get('delivery',{}).get('file')
        if job['status']!='succeeded' or not file:return
        directory=self.outputs.directory(job['projectId'])
        for check in job['checkpoint'].get('outputChecks',[]):
            for suffix in ('.content','.json','.plan.json'):self.files.remove(directory/(check['manifestId']+suffix))
        self.files.remove(self.directory(job['projectId'])/(job['id']+'.json'))

    def open(self,pid,jid,token):
        try:valid=str(UUID(pid))==pid and str(UUID(jid))==jid and re.fullmatch(r'[A-Za-z0-9_-]{32,128}',token)
        except ValueError:valid=False
        if not valid:
            raise ContractError('NOT_FOUND','临时下载不存在。')
        with self.lock:
            self.cleanup(pid);state=self.projects.read(pid);job=next((j for j in state['jobs'] if j['id']==jid),None)
            file=(job or {}).get('delivery',{}).get('file')
            if not file or job['status']!='succeeded' or not compare_digest(file['token'],token):raise ContractError('NOT_FOUND','临时下载不存在。')
            if datetime.fromisoformat(file['expiresAt'].replace('Z','+00:00'))<=datetime.now(timezone.utc):
                raise ContractError('RENDER_DOWNLOAD_EXPIRED','临时视频已过期，请明确重新渲染。')
            handle,signature=self.publication._verify(self.directory(pid)/(jid+'.mp4'),file['fingerprint'],file['sizeBytes'])
            key=(pid,jid);self.live[key]=self.live.get(key,0)+1
            def release():
                with self.lock:
                    self.live[key]-=1
                    if not self.live[key]:del self.live[key]
            return Content(handle,{'sizeBytes':file['sizeBytes'],'mimeType':'video/mp4'},file['fingerprint'],self.files,signature,file['fileName'],release)
