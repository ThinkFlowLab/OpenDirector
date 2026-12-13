"""Project-scoped portable content and durable archive transfer operations."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from threading import RLock,Event
from uuid import UUID,uuid4,uuid5
from datetime import datetime,timezone
from contextlib import contextmanager
import shutil,time
from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from opendirector_connection.filesystem import private_directory
from ...infrastructure.project_archive_store import capture,validate_document
from ..assets.publication import encoded
from ..assets.lifecycle import deletion_map
from ..jobs.rules import holds_resources
from ..projects.service import utc_now
from .codec import Reader,Writer,MAX_BYTES,MAX_JSON
from .model import SCHEMA,require,clone_document
from .names import valid_filename,default_filename

NAMESPACE=UUID('5666a532-31fb-4ae4-b0be-fc33a6b837b4')
CONTEXT='archive-context.json'


class Cancelled(Exception):pass


class ProjectArchives:
    def __init__(self,projects,assets,library,assistant,jobs,cache,*,ledger=None,font=None,version='0.1.0'):
        self.projects,self.assets,self.library,self.assistant,self.jobs=projects,assets,library,assistant,jobs
        self.catalog=projects.store.registry.catalog;self.files=assets.files;self.root=Path(cache);self.version=version;self.ledger=Path(ledger) if ledger is not None else self.root;self.font=font
        self.lock=RLock();self.pool=ThreadPoolExecutor(max_workers=2,thread_name_prefix='project-archive');self.running={};self.uploads=set();self.progress_at={};self.closed=False
    def checked(self,name,value):return self.catalog.validate(SCHEMA+name,value)
    def path(self,identity,suffix):
        self.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',identity)
        root=self.ledger if suffix=='.task.json' else self.root
        private_directory(root);return root/(identity+suffix)
    def read_json(self,path):
        with self.files.read(path) as f:raw=f.read(MAX_JSON+1)
        require(len(raw)<=MAX_JSON,'PROJECT_ARCHIVE_TOO_LARGE','工程元数据超过限制。');return loads(raw)
    def save_json(self,path,value):
        temporary=path.with_name('.writing-'+str(uuid4()))
        try:self.files.write_once(temporary,encoded(value));self.files.replace(temporary,path)
        finally:
            if temporary.exists():self.files.remove(temporary)
    def context(self,pid):
        self.projects.require_active(pid);path=self.projects.store.directory(pid)/CONTEXT
        return self.read_json(path) if path.exists() else {}
    def library_dependency(self,pid,selection):
        entry=next((e for e in self.context(pid).get('libraries',[]) if all(e['item'][k]==v for k,v in selection.items())),None)
        if entry is None:return None
        item=entry['item'];require(item==self.library.metadata(item['libraryId'],item['version'],item['source'],item['name'],item['description'],entry['bundle'],entry['resources'],item['updatedAt']),'PROJECT_ARCHIVE_CORRUPT','工程内库参考内容不符。')
        blobs={}
        for rid,path in entry['blobPaths'].items():
            require(path=='dependencies/blobs/'+entry['resources'][rid]['fingerprint'].removeprefix('sha256:'),'PROJECT_ARCHIVE_CORRUPT','库资源路径不符。')
            with self.files.read(self.projects.store.directory(pid)/path) as f:raw=f.read(64*1024**2+1)
            require(len(raw)==entry['resources'][rid]['metadata']['sizeBytes'] and 'sha256:'+sha256(raw).hexdigest()==entry['resources'][rid]['fingerprint'],'PROJECT_ARCHIVE_CORRUPT','工程内库资源已损坏。');blobs[rid]=raw
        return {**{k:entry[k] for k in ['item','bundle','resources']},'blobs':blobs}
    def _journal(self,oid):
        path=self.path(oid,'.task.json');require(path.exists(),'PROJECT_ARCHIVE_NOT_FOUND','归档操作不存在。')
        row=self.read_json(path);self.checked('Task',row['task'])
        require(row['task']['operationId']==oid,'PROJECT_ARCHIVE_CORRUPT','归档操作身份不符。');return row
    def task(self,oid):
        with self.lock:
            row=self._journal(oid)
            if row['task']['status'] in {'running','queued'} and oid not in self.running:
                row['task'].update(status='failed',phase='interrupted',error='宿主已重启，可使用原操作继续。',errorCode='PROJECT_ARCHIVE_INTERRUPTED');self.save_json(self.path(oid,'.task.json'),row)
            if oid in self.running and row['task']['status'] in {'failed','cancelled'}:
                return {**row['task'],'status':'running','phase':'settling'}
            return row['task']
    def pending(self):
        with self.lock:
            private_directory(self.ledger);items=[]
            for path in sorted(self.ledger.glob('*.task.json'),key=lambda p:p.stat().st_mtime,reverse=True):
                oid=path.name.removesuffix('.task.json');task=self.task(oid)
                unobserved=task['status']=='succeeded' and not self._journal(oid).get('acknowledged',False)
                if task['kind']=='export':unobserved=unobserved and self.path(oid,'.opendirector').exists()
                if task['status'] in {'running','queued'} or task['errorCode']=='PROJECT_ARCHIVE_INTERRUPTED' or unobserved:
                    items.append(dict(task=task,request=self._journal(oid)['request']))
            return self.checked('TaskList',dict(contractVersion=1,items=items))
    def acknowledge(self,oid):
        with self.lock:
            row=self._journal(oid);require(row['task']['status'] in {'succeeded','failed','cancelled'},'PROJECT_ARCHIVE_NOT_READY','操作尚未结束。')
            row['acknowledged']=True;self.save_json(self.path(oid,'.task.json'),row);return self.task(oid)
    def prune(self):
        # Journals are durable; completed transfer bytes expire after one day.
        with self.lock:
            private_directory(self.root);protected=set(self.running)
            protected.update(self.uploads)
            for oid in self.running:
                upload=self._journal(oid)['request'].get('uploadId')
                if upload:protected.add(upload)
            cutoff=datetime.now(timezone.utc).timestamp()-86400
            for path in self.root.iterdir():
                if path.suffix not in {'.upload','.uploading','.working','.opendirector'} or path.stem in protected:continue
                try:
                    if path.stat().st_mtime<cutoff:self.files.remove(path)
                except OSError:pass # An active platform download may hold the file open.
    def project_reasons(self,pid):
        with self.lock:
            active=any(self._journal(oid)['request'].get('projectId')==pid for oid in self.running)
        return [dict(code='PROJECT_ARCHIVE_ACTIVE',message='工程正在导出，请等待归档完成或取消后再删除。')] if active else []
    def _progress(self,oid,**changes):
        now=time.monotonic()
        if now-self.progress_at.get(oid,0)>=.3:
            self.progress_at[oid]=now;self._update(oid,**changes)
    def _update(self,oid,**changes):
        with self.lock:
            row=self._journal(oid);row['task'].update(changes);self.checked('Task',row['task']);self.save_json(self.path(oid,'.task.json'),row)
    def start(self,kind,request):
        require(kind in {'export','import'},'INVALID_ARGUMENT','未知归档操作。')
        self.checked('ExportRequest' if kind=='export' else 'ImportRequest',request)
        if kind=='export' and 'filename' in request:valid_filename(request['filename'])
        oid=request['operationId'];digest=sha256(encoded(dict(kind=kind,request=request))).hexdigest()
        filename=request.get('filename')
        if kind=='export' and filename is None and not self.path(oid,'.task.json').exists():
            filename=default_filename(self.projects.read(request['projectId'])['project']['name'])
        with self.lock:
            require(not self.closed,'PROJECT_ARCHIVE_UNAVAILABLE','归档服务已关闭。')
            path=self.path(oid,'.task.json')
            if path.exists():
                row=self._journal(oid);require(row['requestFingerprint']==digest,'OPERATION_ID_REUSED','归档操作身份已被其他请求使用。')
                if oid in self.running:return self.task(oid)
                if row['task']['status'] in {'succeeded','cancelled'}:return row['task']
                require(row['task']['errorCode']=='PROJECT_ARCHIVE_INTERRUPTED' or row['task']['status'] in {'running','queued'},'PROJECT_ARCHIVE_FAILED','原操作已明确失败，请检查原因后重新提交。')
            else:
                require(len(self.running)<8,'PROJECT_ARCHIVE_BUSY','待处理归档较多，请稍后重试。')
                row=dict(request=deepcopy(request),requestFingerprint=digest,createdAt=utc_now(),task=dict(contractVersion=1,operationId=oid,kind=kind,status='queued',phase='queued',progress=0,error=None,errorCode=None,projectId=request.get('projectId'),filename=filename,sizeBytes=None))
                self.save_json(path,row)
            require(len(self.running)<8,'PROJECT_ARCHIVE_BUSY','待处理归档较多，请稍后重试。')
            event=Event();self.running[oid]=event;self.pool.submit(self._run,oid,event);return row['task']
    def cancel(self,oid):
        with self.lock:
            task=self.task(oid)
            if oid in self.running:self.running[oid].set()
            elif task['status'] not in {'succeeded','cancelled'}:self._update(oid,status='cancelled',phase='cancelled',error=None,errorCode=None)
            return self.task(oid)
    def _run(self,oid,event):
        def check():
            if event.is_set():raise Cancelled()
        try:
            with self.jobs.resources.scope({'transfer':1},owner='project-archive:'+oid,check=check):
                row=self._journal(oid);self._update(oid,status='running',phase='checking',error=None,errorCode=None,progress=0)
                if row['task']['kind']=='export':self._export(oid,row['request'],check)
                else:self._import(oid,row['request'],check)
        except Cancelled:
            self._update(oid,status='failed' if self.closed else 'cancelled',phase='interrupted' if self.closed else 'cancelled',error='宿主已停止，可使用原操作继续。' if self.closed else None,errorCode='PROJECT_ARCHIVE_INTERRUPTED' if self.closed else None)
        except Exception as e:
            if not isinstance(e,ContractError):
                import logging
                logging.getLogger(__name__).exception('Archive operation %s interrupted',oid)
            code=('PROJECT_ARCHIVE_INTERRUPTED' if e.code=='HOST_STOPPING' else e.code) if isinstance(e,ContractError) else 'PROJECT_ARCHIVE_INTERRUPTED' if isinstance(e,OSError) else 'PROJECT_ARCHIVE_IO_ERROR'
            message=e.message if isinstance(e,ContractError) else '工程归档失败，请检查文件和可用磁盘空间。'
            self._update(oid,status='failed',phase='failed',error=message,errorCode=code)
        finally:
            working=self.path(oid,'.working')
            if working.exists():self.files.remove(working)
            self.jobs.resources.forget('project-archive:'+oid)
            with self.lock:self.running.pop(oid,None);self.progress_at.pop(oid,None)
    def close(self):
        with self.lock:
            self.closed=True
            for event in self.running.values():event.set()
        self.pool.shutdown(wait=True,cancel_futures=False)
    def _space(self,size):
        require(self.jobs.work_budget.footprint()+sum(p.stat().st_size for p in self.root.iterdir() if p.is_file())+size<=16*1024**3,'PROJECT_ARCHIVE_TOO_LARGE','归档临时空间已达 16 GiB 预算，请先清理已下载归档。')
        require(shutil.disk_usage(self.root).free>=size*2+64*1024**2,'PROJECT_ARCHIVE_DISK_FULL','空间不足，无法完整准备工程归档。')
    @contextmanager
    def frozen(self,pid,include_assistant):
        release=lambda:None
        # Same project->session->asset gate order as ordinary deletion/publication.
        with self.projects._mutex:
            session=self.projects.open(pid)
            with session.mutex:
                d=capture(session);state=d['state']
                require(all(not holds_resources(j) for j in state['jobs']),'PROJECT_ARCHIVE_UNSETTLED','工程仍有未结算任务，请先处理。')
                stage=self.projects.store.directory(pid)/'staging'
                for folder in ['publications','asset-copies','file-imports','asset-deletions','motion-library-additions','motion-library-references']:
                    root=stage/folder
                    require(not root.exists() or not any(root.glob('*.json')),'PROJECT_ARCHIVE_UNSETTLED','工程仍有待登记内容，请先核对原操作。')
                with self.assistant.store.transaction() as db:
                    active=db.execute("SELECT 1 FROM runs WHERE project_id=? AND status IN ('queued','running','waiting_jobs','reconciling','stopping','interrupted')",(pid,)).fetchone() if db else None
                    require(active is None,'PROJECT_ARCHIVE_UNSETTLED','工程助手仍有未结算运行，请先处理。')
                    transcript=[]
                    if include_assistant and db:
                        for _,raw in db.execute('SELECT id,value FROM sessions WHERE project_id=? ORDER BY serial',(pid,)):
                            s=loads(raw);messages=[loads(v[0]) for v in db.execute('SELECT value FROM messages WHERE session_id=? ORDER BY serial',(s['sessionId'],))]
                            transcript.append(dict(title=s['title'],messages=[dict(role=m['role'],text=m['text'],createdAt=m['createdAt']) for m in messages]))
                d['context']=self.context(pid)
                if include_assistant:transcript=d['context'].get('transcript',[])+transcript
                d['context']['transcript']=transcript
                gone=set(deletion_map(state));assets=[a for a in state['assets'] if a['id'] not in gone]
                release=self.assets.deletions.lease(pid,[a['id'] for a in assets],state)
        try:yield d,assets
        finally:release()
    def selections(self,doc):
        selections={}
        def collect(value):
            if isinstance(value,list):
                for item in value:collect(item)
            elif isinstance(value,dict):
                if value.get('type')=='motion_library' and 'libraryId' in value and 'version' in value:
                    selections[value['libraryId'],value['version']]={k:value[k] for k in ['libraryId','version']}
                for item in value.values():collect(item)
        collect(doc['state']);collect(doc['history']);return selections
    def font_requirements(self,state):
        result={}
        records=state['editorDocuments']+state['documentVersions']
        if any(v['kind']=='motion' and v['data'].get('bundle') for v in records) and self.font:
            result['motion']=self.font.fingerprint()
        subtitle={v['data']['defaultStyle']['fontFingerprint'] for v in records if v['kind']=='subtitle'}
        if subtitle:
            from ..timeline.fonts import font_identity
            require(subtitle=={font_identity()},'PROJECT_ARCHIVE_FONT_UNAVAILABLE','当前设备的字幕固定字体与工程要求不符。')
            result['subtitle']=next(iter(subtitle))
        return result
    def archive_library(self,selection,pid,state):
        try:return self.library.project_fixed(selection,pid)
        except ContractError as error:
            if error.code!='MOTION_LIBRARY_NOT_FOUND':raise
        # Private archive recovery: prove the retained catalog version against
        # the project's owned immutable input, never reactivate a global item.
        from ..motion_library.bindings import input_asset_id
        from ..motion_library.service import bytes_fingerprint
        import rfc8785
        with self.library.store.transaction() as db:
            row=db.execute('SELECT metadata FROM versions WHERE id=? AND version=?',(selection['libraryId'],selection['version'])).fetchone() if db else None
            require(row is not None,'PROJECT_ARCHIVE_DEPENDENCY_MISSING','工程固定动效库版本缺失。')
            item=loads(row[0])
        with self.library.accepted([item]):value=self.library.fixed(selection)
        namespace=state['project'].get('archiveOrigin',{}).get('referenceNamespace',pid)
        bundle=deepcopy(value['bundle'])
        for ref in bundle['resources'].values():ref['assetId']=input_asset_id(namespace,selection,'resource/'+ref['assetId'])
        aid=input_asset_id(namespace,selection);asset=next((a for a in state['assets'] if a['id']==aid),None)
        require(asset is not None and asset['fingerprint']==bytes_fingerprint(rfc8785.dumps(bundle)),'PROJECT_ARCHIVE_DEPENDENCY_MISSING','工程缺少固定动效库版本的内容依据。')
        return value
    def _export(self,oid,request,check):
        filename=valid_filename(self.task(oid)['filename'])
        pid=request['projectId'];working=self.path(oid,'.working');target=self.path(oid,'.opendirector')
        if target.exists():
            with Reader(target,self.catalog) as reader:
                reader.verify(check);doc=reader.json('project/document.json')
                require(doc['state']['project']['id']==pid,'PROJECT_ARCHIVE_IDENTITY','已发布归档身份不符。')
            self._update(oid,status='succeeded',phase='complete',progress=1,filename=filename,sizeBytes=target.stat().st_size);return
        with self.frozen(pid,request['includeAssistant']) as (doc,assets):
            total=sum(a['metadata']['sizeBytes'] for a in assets);self.prune();self._space(total);check()
            doc['context'].setdefault('referenceNamespace',pid)
            # Freeze all referenced catalog versions, including imported local ones.
            selections=self.selections(doc)
            dependencies=[];blobs={}
            for selection in selections.values():
                value=self.archive_library(selection,pid,doc['state']);entry={k:deepcopy(value[k]) for k in ['item','bundle','resources']};entry['blobPaths']={}
                for rid,raw in value['blobs'].items():
                    name='dependencies/blobs/'+sha256(raw).hexdigest();blobs[name]=raw;entry['blobPaths'][rid]=name
                dependencies.append(entry)
            doc['context']['libraries']=dependencies
            doc['context']['fonts']=self.font_requirements(doc['state'])
            # Keep original receipts as provenance, not as new-project replay rights.
            prior=doc['context'].pop('operationHistory',[]);doc['operationHistory']=prior+doc['operationHistory']
            # Sanitized historical jobs have no temporary download grants.
            from .model import historical_jobs
            historical_jobs(doc['state'])
            validate_document(doc,self.projects.store.registry)
            raw=encoded(doc);require(len(raw)<=MAX_JSON,'PROJECT_ARCHIVE_TOO_LARGE','工程元数据超过 64 MiB。')
            writer=Writer(working)
            try:
                writer.add('project/document.json',[raw],check);done=0
                for asset in assets:
                    check();self._progress(oid,phase='packing',progress=.05+.85*done/max(total,1))
                    content=self.assets.open_content(pid,asset['id'],state=doc['state'])
                    try:writer.add('assets/'+asset['id'],content.chunks(),check)
                    finally:content.close()
                    done+=asset['metadata']['sizeBytes']
                for name,body in blobs.items():writer.add(name,[body],check)
                manifest=writer.finish(dict(format='opendirector-project',archiveVersion=1,createdAt=utc_now(),producer=dict(application='OpenDirector',version=self.version),projectName=doc['state']['project']['name'],requiredCapabilities=['project-v1','motion-v1','timeline-v2','library-dependencies-v1',*(['assistant-transcript-v1'] if doc['context'].get('transcript') else [])]))
            finally:writer.close()
            self.files.flush_file(working);check();self.files.replace(working,target)
        self._update(oid,status='succeeded',phase='complete',progress=1,filename=filename,sizeBytes=target.stat().st_size)
    def download(self,oid):
        task=self.task(oid);require(task['status']=='succeeded' and task['kind']=='export','PROJECT_ARCHIVE_NOT_READY','归档尚未完成。')
        path=self.path(oid,'.opendirector');require(path.exists(),'PROJECT_ARCHIVE_NOT_FOUND','归档文件不存在，请重新导出。');return path
    def begin_upload(self,identity):
        path=self.path(identity,'.uploading');require(not self.path(identity,'.upload').exists(),'PROJECT_ARCHIVE_UPLOAD_EXISTS','此上传已存在，请核对原文件。')
        with self.lock:
            require(identity not in self.uploads and len(self.uploads)<2,'PROJECT_ARCHIVE_BUSY','工程包正在上传，请稍后重试。')
            self.prune();self._space(0);out=self.files.create(path);self.uploads.add(identity);return out
    def write_upload(self,out,part):
        with self.lock:self._space(len(part));out.write(part)
    def finish_upload(self,identity):
        try:
            source=self.path(identity,'.uploading');require(source.stat().st_size<=MAX_BYTES,'PROJECT_ARCHIVE_TOO_LARGE','工程包超过 8 GiB。');self.files.flush_file(source);self.files.publish(source,self.path(identity,'.upload'));self.files.remove(source)
            return self.preview(identity)
        finally:
            with self.lock:self.uploads.discard(identity)
    def abort_upload(self,identity):
        with self.lock:self.uploads.discard(identity)
        path=self.path(identity,'.uploading')
        if path.exists():self.files.remove(path)
    def _inspect(self,identity,check=lambda:None):
        outer_check=check
        def check():
            outer_check();require(not self.closed,'PROJECT_ARCHIVE_INTERRUPTED','宿主已停止，请重新核对工程包。')
        path=self.path(identity,'.upload');require(path.exists(),'PROJECT_ARCHIVE_NOT_FOUND','上传文件不存在，请重新选择。')
        try:
            with Reader(path,self.catalog) as reader:
                reader.verify(check);doc=reader.json('project/document.json');validate_document(doc,self.projects.store.registry)
                require(all(not holds_resources(j) for j in doc['state']['jobs']),'PROJECT_ARCHIVE_UNSETTLED','工程包含未结算任务，不能跨设备继续执行。')
                require(reader.manifest['projectName']==doc['state']['project']['name'],'PROJECT_ARCHIVE_CORRUPT','清单项目名称与内容不符。')
                state=doc['state'];gone=set(deletion_map(state));expected={'project/document.json'}
                for a in state['assets']:
                    require(a['storageKey']=='assets/'+a['id'],'PROJECT_ARCHIVE_CORRUPT','素材存储身份不符。')
                    if a['id'] not in gone:
                        expected.add(a['storageKey']);file=reader.files.get(a['storageKey'])
                        require(file is not None and 'sha256:'+file['sha256']==a['fingerprint'] and file['sizeBytes']==a['metadata']['sizeBytes'],'PROJECT_ARCHIVE_CORRUPT','素材内容与工程记录不符。')
                ctx=doc['context'];require(set(ctx)<={'referenceNamespace','sourceProjectId','libraries','transcript','operationHistory','importOperationId','importFingerprint','fonts'},'PROJECT_ARCHIVE_CORRUPT','工程依赖声明不受支持。')
                self.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',ctx.get('referenceNamespace',state['project']['id']))
                require(ctx.get('referenceNamespace',state['project']['id'])==state['project'].get('archiveOrigin',{}).get('referenceNamespace',state['project']['id']),'PROJECT_ARCHIVE_CORRUPT','工程参考命名空间不一致。')
                seen=set()
                for entry in ctx.get('libraries',[]):
                    require(set(entry)=={'item','bundle','resources','blobPaths'},'PROJECT_ARCHIVE_CORRUPT','库参考声明无效。');item=entry['item'];key=(item['libraryId'],item['version'])
                    require(key not in seen,'PROJECT_ARCHIVE_CORRUPT','库参考版本重复。');seen.add(key)
                    require(item==self.library.metadata(item['libraryId'],item['version'],item['source'],item['name'],item['description'],entry['bundle'],entry['resources'],item['updatedAt']),'PROJECT_ARCHIVE_CORRUPT','库参考内容不符。')
                    require(set(entry['resources'])==set(entry['blobPaths']),'PROJECT_ARCHIVE_CORRUPT','库资源不完整。')
                    for rid,a in entry['resources'].items():
                        name=entry['blobPaths'][rid];require(name=='dependencies/blobs/'+a['fingerprint'].removeprefix('sha256:'),'PROJECT_ARCHIVE_CORRUPT','库资源路径不符。');expected.add(name)
                        file=reader.files.get(name);require(file is not None and 'sha256:'+file['sha256']==a['fingerprint'] and file['sizeBytes']==a['metadata']['sizeBytes'],'PROJECT_ARCHIVE_CORRUPT','库资源内容不符。')
                require(set(self.selections(doc))<=seen,'PROJECT_ARCHIVE_CORRUPT','工程缺少固定动效库依赖。')
                require(ctx.get('fonts',{})==self.font_requirements(state),'PROJECT_ARCHIVE_FONT_UNAVAILABLE','当前设备的固定字体与工程要求不符，请安装工程所需版本。')
                require(set(reader.files)==expected,'PROJECT_ARCHIVE_CORRUPT','工程包包含未声明的工程资源。')
                for row in ctx.get('transcript',[]):
                    require(set(row)=={'title','messages'} and isinstance(row['title'],str),'PROJECT_ARCHIVE_CORRUPT','归档对话格式无效。')
                    for m in row['messages']:
                        require(set(m)=={'role','text','createdAt'} and m['role'] in {'user','assistant'} and isinstance(m['text'],str) and isinstance(m['createdAt'],str),'PROJECT_ARCHIVE_CORRUPT','归档消息格式无效。')
                # Compile working and historical motion bundles through existing limits.
                from ..motion.program import compile_program
                for record in state['editorDocuments']+state['documentVersions']:
                    if record['kind']=='motion' and record['data'].get('bundle'):compile_program(record['data']['bundle'],self.catalog)
                return doc,reader.manifest
        except ContractError as error:
            if error.code.startswith('PROJECT_ARCHIVE_'):raise
            raise ContractError('PROJECT_ARCHIVE_CORRUPT','工程数据未通过校验：'+error.code,error.path) from error
        except (KeyError,ValueError,TypeError,AttributeError) as error:raise ContractError('PROJECT_ARCHIVE_CORRUPT','工程包结构或记录无效。') from error
    def preview(self,identity):
        doc,manifest=self._inspect(identity);state=doc['state'];warnings=[]
        if any(s['modelBinding'] for s in state['generationSpecs']):warnings.append('模型密钥不会随工程迁移；再次生成前请检查本机模型配置。')
        if state.get('assetDeletions'):warnings.append('已删除素材的记录会保留，不恢复已删除文件。')
        return self.checked('Preview',dict(contractVersion=1,uploadId=identity,name=state['project']['name'],sourceProjectId=state['project']['id'],nodeCount=len(state['nodes']),assetCount=len(state['assets']),totalBytes=sum(f['sizeBytes'] for f in manifest['files']),includesAssistant=bool(doc['context'].get('transcript')),warnings=warnings))
    def _import(self,oid,request,check):
        target_id=str(uuid5(NAMESPACE,oid));destination=self.projects.store.directory(target_id)
        if destination.exists():
            ctx=self.context(target_id);require(ctx.get('importOperationId')==oid and ctx.get('importFingerprint')==self._journal(oid)['requestFingerprint'],'PROJECT_ARCHIVE_IDENTITY','目标工程身份已被占用。')
            self.projects.read(target_id);self._update(oid,status='succeeded',phase='complete',progress=1,projectId=target_id);return
        source,manifest=self._inspect(request['uploadId'],check);check();self._space(sum(f['sizeBytes'] for f in manifest['files']))
        doc=clone_document(source,target_id,request['name'],self.projects.store.registry);validate_document(doc,self.projects.store.registry)
        ctx=deepcopy(doc['context']);ctx['operationHistory']=doc['operationHistory'];ctx.update(importOperationId=oid,importFingerprint=self._journal(oid)['requestFingerprint'])
        self._update(oid,phase='importing',progress=.15)
        path=self.path(request['uploadId'],'.upload')
        from ...infrastructure.project_archive_store import publish
        from ..motion.program import compile_program
        with Reader(path,self.catalog) as reader:
            # Verify again while copying; all generated local paths are controlled.
            def prepare(root):
                for folder in ['assets','dependencies','dependencies/blobs']:self.files.directory(root/folder)
                entries=[(a['storageKey'],a) for a in doc['state']['assets'] if a['id'] not in deletion_map(doc['state'])]
                entries += [(name,entry['resources'][rid]) for entry in ctx.get('libraries',[]) for rid,name in entry['blobPaths'].items()]
                done=set()
                for index,(name,a) in enumerate(entries):
                    if name in done:continue
                    done.add(name);check();target=root/name;digest=sha256();size=0
                    with self.files.create(target) as out:
                        for part in reader.chunks(name):check();size+=len(part);digest.update(part);out.write(part)
                        self.files.sync(out)
                    require('sha256:'+digest.hexdigest()==a['fingerprint'] and size==a['metadata']['sizeBytes'],'PROJECT_ARCHIVE_CORRUPT','导入时素材摘要不符。')
                    # Decode/probe owned bytes before the hidden project can publish.
                    with self.jobs.resources.scope({'heavy':1},owner='project-archive:'+oid,check=check):
                        actual=self.assets.probe.describe(target,a.get('kind','image'),size,check=check)
                    if a.get('kind')=='text':actual['format']=a['metadata']['format']
                    require(actual==a['metadata'],'PROJECT_ARCHIVE_CORRUPT','素材实际格式与工程记录不符。')
                    self._progress(oid,progress=.15+.8*(index+1)/max(len(entries),1))
                self.files.write_once(root/CONTEXT,encoded(ctx));check()
            publish(self.projects.store,doc,prepare)
        self._update(oid,status='succeeded',phase='complete',progress=1,projectId=target_id)
