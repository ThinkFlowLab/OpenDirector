"""Staging and recoverable immutable publication; SQLite and platform primitives are injected."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from threading import RLock
from uuid import uuid4

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from ..projects.service import utc_now

FILES='urn:opendirector:contracts:v1:files#/$defs/'
CORE='urn:opendirector:contracts:v1:core#/$defs/'
PROJECT='urn:opendirector:contracts:v1:project#/$defs/'
CHUNK=1024*1024


def encoded(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')


def verified_signature(files,handle,fingerprint,size,checkpoint=None):
    # Publication cleanup may unlink a staging hard link during hashing, changing ctime.
    # Re-hash with a fresh signature; never accept changed bytes or endlessly changing files.
    for _ in range(2):
        signature=files.signature(handle);handle.seek(0);digest=sha256();count=0
        while chunk:=handle.read(CHUNK):
            if checkpoint:checkpoint()
            digest.update(chunk);count+=len(chunk)
        if count!=size or 'sha256:'+digest.hexdigest()!=fingerprint:
            raise ContractError('ASSET_FILE_CORRUPT','Content fingerprint or size does not match')
        if files.signature(handle)==signature:return signature
    raise ContractError('ASSET_FILE_CORRUPT','Content changed during verification')


@dataclass
class Content:
    handle: object
    metadata: dict
    fingerprint: str
    files: object
    signature: tuple
    name: str | None = None
    release: object = None

    @property
    def size(self):return self.metadata['sizeBytes']

    def close(self):
        self.handle.close()
        if self.release:
            release,self.release=self.release,None
            release()

    def chunks(self,start=0,length=None):
        remaining=self.size-start if length is None else length
        try:
            self.handle.seek(start)
            while remaining:
                if self.files.signature(self.handle)!=self.signature:
                    # Removing a staged hard link changes ctime without changing content.
                    # Recheck the open file before rejecting legitimate metadata-only changes.
                    position=self.handle.tell()
                    signature=verified_signature(self.files,self.handle,self.fingerprint,self.size)
                    self.handle.seek(position)
                    self.signature=signature
                chunk=self.handle.read(min(CHUNK,remaining))
                if not chunk:raise ContractError('ASSET_FILE_CORRUPT','Unexpected end of content')
                remaining-=len(chunk)
                yield chunk
        finally:self.close()


class Upload:
    def __init__(self,service,project_id,kind,*,name=None,token=None):
        self.service,self.project_id,self.kind=service,project_id,kind
        self.token=token or str(uuid4());service.identity(self.token)
        self.path=service.layout(project_id)['uploads']/(self.token+'.part')
        self.handle=service.files.create(self.path)
        self.size,self.digest,self.finished=0,sha256(),False
        self.name=name

    def write(self,chunk):
        if self.finished or self.handle.closed:raise ContractError('UPLOAD_CLOSED','Upload is closed')
        if not isinstance(chunk,bytes):raise ContractError('INVALID_ARGUMENT','Upload chunks must be bytes')
        if self.size+len(chunk)>self.service.max_upload_bytes:
            raise ContractError('UPLOAD_TOO_LARGE','Upload exceeds the configured limit')
        self.handle.write(chunk)
        self.digest.update(chunk)
        self.size+=len(chunk)

    def finish(self,*,text_format='plain',check=None):
        if self.finished or self.handle.closed:raise ContractError('UPLOAD_CLOSED','Upload is closed')
        self.service.files.sync(self.handle)
        self.handle.close()
        if self.name is not None:
            from .import_policy import describe_file
            self.kind,metadata=describe_file(self.service.probe,self.path,self.size,self.name,check=check)
            text_format=metadata.get('format','plain')
        else:metadata=self.service.probe.describe(self.path,self.kind,self.size)
        if self.kind=='text':
            if text_format not in {'plain','markdown'}:raise ContractError('INVALID_ARGUMENT','Unknown text format')
            metadata['format']=text_format
        value={'contractVersion':1,'projectId':self.project_id,'importToken':self.token,'kind':self.kind,
               'fingerprint':'sha256:'+self.digest.hexdigest(),'metadata':metadata,'createdAt':utc_now()}
        self.service.catalog.validate(FILES+'UploadReceipt',value)
        self.service.files.write_once(self.path.with_suffix('.json'),encoded(value))
        self.finished=True
        return value

    def abort(self):
        if not self.handle.closed:self.handle.close()
        if not self.finished:self.service.files.remove(self.path)


class AssetPublication:
    def __init__(self,projects,nodes,files,probe,*,max_upload_bytes=2*1024**3):
        self.projects,self.nodes,self.files,self.probe=projects,nodes,files,probe
        self.catalog=projects.store.registry.catalog
        self.max_upload_bytes=max_upload_bytes
        self._verified={}
        self._cache_lock=RLock()
        self.pending_hooks=[]
        self.recovery_hooks=[]
        from .copying import AssetCopies
        self.copies=AssetCopies(self)
        from .imports import AssetImports
        self.imports=AssetImports(self)
        from .deletion import AssetDeletions
        self.deletions=AssetDeletions(self)

    def identity(self,value):self.catalog.validate(CORE+'Id',value)

    def layout(self,project_id):
        self.identity(project_id)
        # Opening obtains the project ownership lock; no SQLite write transaction is held during file I/O.
        self.projects.open(project_id)
        root=self.projects.store.directory(project_id)
        result={'root':root,'assets':root/'assets','staging':root/'staging',
                'uploads':root/'staging'/'uploads','publications':root/'staging'/'publications','copies':root/'staging'/'asset-copies',
                'imports':root/'staging'/'file-imports','deletions':root/'staging'/'asset-deletions'}
        for name in ['assets','staging','uploads','publications','copies','imports','deletions']:self.files.directory(result[name])
        return result

    def start_upload(self,project_id,kind):
        self.catalog.validate(FILES+'UploadKind',kind)
        return Upload(self,project_id,kind)

    def start_file_upload(self,project_id,name):
        from .import_policy import file_kind
        return Upload(self,project_id,file_kind(name),name=name)

    def assert_uploads_available(self,project_id,tokens,operation_id=None):
        layout=self.layout(project_id);wanted=set(tokens)
        for folder,schema,key in [('publications','PublishManifest',None),('imports','FileImportManifest','entries')]:
            for path in layout[folder].glob('*.json'):
                manifest=self._json(path,FILES+schema);request=manifest['request']
                if request['operationId']==operation_id:continue
                claimed={e['upload']['importToken'] for e in manifest[key]} if key else {manifest['importToken']}
                record=self.projects.store.operation(project_id,request['operationId'])
                if wanted&claimed and not (record and record['receipt']['outcome']=='rejected'):
                    raise ContractError('IMPORT_TOKEN_IN_USE','上传凭证正由其他发布操作使用，请核对原请求。')

    def discard_upload(self,project_id,token):
        self.identity(token);layout=self.layout(project_id)
        with self.files.lock(layout['staging']/'publication.lock'):
            self.assert_uploads_available(project_id,[token])
            self.files.remove(layout['uploads']/(token+'.part'))
            self.files.remove(layout['uploads']/(token+'.json'))

    def upload(self,project_id,kind,source,*,text_format='plain'):
        writer=self.start_upload(project_id,kind)
        try:
            while chunk:=source.read(CHUNK):writer.write(chunk)
            return writer.finish(text_format=text_format)
        except BaseException:
            writer.abort()
            raise

    def _json(self,path,schema):
        limit=16*1024*1024 if schema in {FILES+'AssetCopyManifest',FILES+'FileImportManifest',FILES+'AssetDeleteManifest'} else 8*1024*1024 if schema==FILES+'PublishManifest' else 1024*1024
        with self.files.read(path) as handle:
            raw=handle.read(limit+1)
        if len(raw)>limit:raise ContractError('INVALID_PUBLICATION','Publication metadata is oversized')
        return self.catalog.validate(schema,loads(raw))

    def _verify(self,path,fingerprint,size,*,cache=False,checkpoint=None):
        handle=self.files.read(path)
        try:
            signature=self.files.signature(handle)
            key=str(path)
            with self._cache_lock:known=self._verified.get(key)
            if not cache or known!=(signature,fingerprint,size):
                signature=verified_signature(self.files,handle,fingerprint,size,checkpoint)
                if cache:
                    with self._cache_lock:
                        if len(self._verified)>=1024:self._verified.clear()
                        self._verified[key]=(signature,fingerprint,size)
            handle.seek(0)
            return handle,signature
        except BaseException:
            handle.close()
            raise

    def prepare_project(self,project_id,session,checkpoint):
        from .lifecycle import deletion_map
        state=session.snapshot();deleted=deletion_map(state)
        root=self.projects.store.directory(project_id)/'assets'
        for asset in state['assets']:
            checkpoint()
            if asset['id'] in deleted:continue
            handle,_=self._verify(root/asset['id'],asset['fingerprint'],asset['metadata']['sizeBytes'],cache=True,checkpoint=checkpoint)
            handle.close()

    def open_upload(self,project_id,token):
        """Verified staged bytes for typed import use cases, never an arbitrary file path."""
        self.identity(token)
        self.identity(project_id)
        directory=self.projects.store.directory(project_id)/'staging'/'uploads'
        try:
            self.files.check_directory(directory)
            upload=self._json(directory/(token+'.json'),FILES+'UploadReceipt')
            if upload['projectId']!=project_id or upload['importToken']!=token:
                raise ContractError('IMPORT_SOURCE_UNAVAILABLE','Upload identity does not match')
            handle,signature=self._verify(directory/(token+'.part'),upload['fingerprint'],upload['metadata']['sizeBytes'])
            return upload,Content(handle,upload['metadata'],upload['fingerprint'],self.files,signature)
        except FileNotFoundError as error:
            raise ContractError('IMPORT_SOURCE_UNAVAILABLE','上传暂存已不可用，请重新选择文件。') from error
        except ContractError as error:
            if error.code=='ASSET_FILE_MISSING':raise ContractError('IMPORT_SOURCE_UNAVAILABLE','上传暂存已不可用，请重新选择文件。') from error
            raise

    def _manifest(self,path,project_id):
        from ...kernel.commands import request_fingerprint
        manifest=self._json(path,FILES+'PublishManifest')
        request,asset=manifest['request'],manifest['asset']
        if (request['projectId']!=project_id or asset['projectId']!=project_id or
            path.stem!=request['operationId'] or manifest['requestFingerprint']!=request_fingerprint(request) or
            asset['provenance']['operationId']!=request['operationId'] or
            asset['storageKey']!='assets/'+asset['id']):
            raise ContractError('INVALID_PUBLICATION','Publication identity does not match')
        return manifest

    def prepare(self,command,fingerprint):
        layout=self.layout(command['projectId'])
        path=layout['publications']/(command['operationId']+'.json')
        with self.files.lock(layout['staging']/'publication.lock'):
            existing=self.projects.store.operation(command['projectId'],command['operationId'])
            if existing:
                if existing['requestFingerprint']!=fingerprint:raise ContractError('OPERATION_ID_REUSED','Operation content changed')
                return None  # A concurrent commit is replayed inside the dispatcher transaction.
            if path.exists():
                manifest=self._manifest(path,command['projectId'])
            else:
                token=command['payload']['importToken']
                upload=self._json(layout['uploads']/(token+'.json'),FILES+'UploadReceipt')
                state=self.projects.read(command['projectId'])
                owner=next((n for n in state['nodes'] if n['id']==command['payload']['nodeId']),None)
                if owner is None:raise ContractError('OBJECT_NOT_FOUND','Origin node is missing')
                if owner['locked']:raise ContractError('NODE_LOCKED','Origin node content is locked')
                if upload['kind'] not in self.nodes.get(owner['kind'])['resultKinds']:
                    raise ContractError('ASSET_KIND_MISMATCH','Asset does not match its origin node')
                now=utc_now()
                asset={'id':str(uuid4()),'projectId':command['projectId'],'schemaVersion':1,'revision':1,
                    'createdAt':now,'updatedAt':now,'kind':upload['kind'],'name':command['payload']['name'],
                    'fingerprint':upload['fingerprint'],'metadata':upload['metadata'],
                    'provenance':{'sourceKind':'upload','originNode':{'nodeId':owner['id'],'kind':owner['kind'],'titleAtCreation':owner['title']},
                        'operationId':command['operationId'],'jobId':None,'inputSnapshotId':None,'sourceAssets':[]}}
                asset['storageKey']='assets/'+asset['id']
                manifest={'schemaVersion':1,'request':command,'requestFingerprint':fingerprint,'importToken':token,'asset':asset}
            if manifest['requestFingerprint']!=fingerprint:
                raise ContractError('OPERATION_ID_REUSED','Pending publication belongs to a different request')
            return self._publish_plan_locked(layout,manifest)

    def publish_plan(self,manifest):
        """Shared prepared-file boundary for future typed text/job-output adapters."""
        self.catalog.validate(FILES+'PublishManifest',manifest)
        layout=self.layout(manifest['asset']['projectId'])
        with self.files.lock(layout['staging']/'publication.lock'):
            return self._publish_plan_locked(layout,deepcopy(manifest))

    def _publish_plan_locked(self,layout,manifest):
        from ...kernel.commands import request_fingerprint
        self.catalog.validate(FILES+'PublishManifest',manifest)
        command=manifest['request']
        project_id=manifest['asset']['projectId']
        path=layout['publications']/(command['operationId']+'.json')
        if (command['projectId']!=project_id or manifest['requestFingerprint']!=request_fingerprint(command) or
            manifest['asset']['provenance']['operationId']!=command['operationId'] or
            manifest['asset']['storageKey']!='assets/'+manifest['asset']['id']):
            raise ContractError('INVALID_PUBLICATION','Publication request identity does not match')
        existing=self.projects.store.operation(project_id,command['operationId'])
        if existing:
            if existing['requestFingerprint']!=manifest['requestFingerprint']:
                raise ContractError('OPERATION_ID_REUSED','Operation content changed')
            return None
        if path.exists():
            stored=self._manifest(path,project_id)
            if stored['requestFingerprint']!=manifest['requestFingerprint']:
                raise ContractError('OPERATION_ID_REUSED','Pending publication belongs to a different request')
            manifest=stored
        else:
            token=manifest['importToken']
            self.assert_uploads_available(project_id,[token],command['operationId'])
            for other in sorted(layout['publications'].glob('*.json')):
                pending=self._manifest(other,project_id)
                if pending['importToken']==token:
                    recorded=self.projects.store.operation(project_id,pending['request']['operationId'])
                    if recorded and recorded['receipt']['outcome']=='rejected':continue
                    raise ContractError('IMPORT_TOKEN_IN_USE','Upload already belongs to another publication')
            upload=self._json(layout['uploads']/(token+'.json'),FILES+'UploadReceipt')
            asset=manifest['asset']
            if (upload['projectId']!=project_id or upload['importToken']!=token or
                upload['fingerprint']!=asset['fingerprint'] or upload['metadata']!=asset['metadata'] or upload['kind']!=asset['kind']):
                raise ContractError('INVALID_PUBLICATION','Prepared asset differs from its verified upload')
            handle,_=self._verify(layout['uploads']/(token+'.part'),asset['fingerprint'],asset['metadata']['sizeBytes'])
            handle.close()
            content=encoded(manifest)
            limit=8*1024*1024 if command['command']=='node.save_text' else 1024*1024
            if len(content)>limit:raise ContractError('INVALID_ARGUMENT','Publication metadata is oversized')
            self.files.write_once(path,content)
        asset=manifest['asset']
        self._publish_file(layout,layout['uploads']/(manifest['importToken']+'.part'),asset)
        return deepcopy(asset)

    def _publish_file(self,layout,source,asset):
        handle,signature=self._verify(source,asset['fingerprint'],asset['metadata']['sizeBytes'])
        handle.close()
        destination=layout['assets']/asset['id']
        if not destination.exists():self.files.publish(source,destination)
        handle,published=self._verify(destination,asset['fingerprint'],asset['metadata']['sizeBytes'])
        handle.close()
        if published[:2]!=signature[:2]:
            raise ContractError('INVALID_PUBLICATION','Destination is not owned by the prepared publication')

    def publish_verified_file(self,project_id,source,asset):
        """Publish an owning domain's durable plan through the shared file boundary."""
        self.catalog.validate(PROJECT+'Asset',asset)
        if asset['projectId']!=project_id or asset['storageKey']!='assets/'+asset['id']:
            raise ContractError('INVALID_PUBLICATION','Prepared asset identity differs')
        layout=self.layout(project_id)
        with self.files.lock(layout['staging']/'publication.lock'):
            self._publish_file(layout,source,asset)

    def finalize(self,command,receipt):
        if receipt['outcome']=='rejected':return
        layout=self.layout(command['projectId'])
        path=layout['publications']/(command['operationId']+'.json')
        with self.files.lock(layout['staging']/'publication.lock'):
            if not path.exists():return
            manifest=self._manifest(path,command['projectId'])
            state=self.projects.read(command['projectId'])
            saved=next((a for a in state['assets'] if a['id']==manifest['asset']['id']),None)
            fixed=['id','projectId','createdAt',*self.projects.store.registry.definition('assets')['immutableFields']]
            if saved is None or any(saved[key]!=manifest['asset'][key] for key in fixed):
                raise ContractError('INVALID_PUBLICATION','Registered asset differs from its publication')
            handle,_=self._verify(layout['assets']/saved['id'],saved['fingerprint'],saved['metadata']['sizeBytes'])
            handle.close()
            token=manifest['importToken']
            # The durable operation receipt now replaces the manifest as the source of identity.
            self.files.remove(layout['uploads']/(token+'.part'))
            self.files.remove(layout['uploads']/(token+'.json'))
            self.files.remove(path)

    def open_content(self,project_id,asset_id,*,state=None):
        self.identity(project_id)
        self.identity(asset_id)
        state=self.projects.read(project_id) if state is None else state
        if state['project']['id']!=project_id:raise ContractError('CROSS_PROJECT_OBJECT','Content snapshot belongs to another project')
        asset=next((a for a in state['assets'] if a['id']==asset_id),None)
        if asset is None:raise ContractError('ASSET_NOT_FOUND','Asset is not registered')
        release=self.deletions.lease(project_id,[asset_id],state)
        try:
            directory=self.projects.store.directory(project_id)/'assets'
            self.files.check_directory(directory)
            handle,signature=self._verify(directory/asset_id,asset['fingerprint'],asset['metadata']['sizeBytes'],cache=True)
            return Content(handle,deepcopy(asset['metadata']),asset['fingerprint'],self.files,signature,asset['name'],release)
        except BaseException:release();raise

    def recover(self,project_id,dispatcher,*,resume=False,on_progress=None):
        layout=self.layout(project_id)
        items=[]
        if on_progress:on_progress(action='publication-scan')
        for path in sorted(layout['publications'].glob('*.json')):
            if on_progress:on_progress(action='recover-publication',operationId=path.stem)
            operation_id=asset_id=None
            try:
                manifest=self._manifest(path,project_id)
                request,asset=manifest['request'],manifest['asset']
                operation_id,asset_id=request['operationId'],asset['id']
                published=layout['assets']/asset_id
                candidate=published if published.exists() else layout['uploads']/(manifest['importToken']+'.part')
                handle,_=self._verify(candidate,asset['fingerprint'],asset['metadata']['sizeBytes'])
                handle.close()
                record=self.projects.store.operation(project_id,operation_id)
                if record:
                    if record['requestFingerprint']!=manifest['requestFingerprint']:
                        raise ContractError('INVALID_PUBLICATION','Operation fingerprint differs')
                    receipt=record['receipt']
                    status='rejected' if receipt['outcome']=='rejected' else 'committed'
                    if status=='committed':self.finalize(request,receipt)
                elif resume:
                    receipt=dispatcher.submit(request,origin='system')
                    status='rejected' if receipt['outcome']=='rejected' else 'resumed'
                else:status='pending'
                items.append({'operationId':operation_id,'assetId':asset_id,'status':status,
                    'code':receipt['error']['code'] if status=='rejected' else ''})
            except (ContractError,OSError) as error:
                items.append({'operationId':operation_id,'assetId':asset_id,'status':'issue','code':getattr(error,'code','PUBLICATION_IO_ERROR')})
        if on_progress:on_progress(action='copy-recovery')
        items.extend(self.copies.recover(project_id,dispatcher,resume=resume))
        if on_progress:on_progress(action='import-recovery')
        items.extend(self.imports.recover(project_id,dispatcher,resume=resume))
        if on_progress:on_progress(action='deletion-recovery')
        items.extend(self.deletions.recover(project_id,dispatcher,resume=resume))
        for recover in self.recovery_hooks:
            items.extend(recover(project_id,dispatcher,resume=resume))
        # Registered bytes and unmanaged files are checked without adopting or deleting unknown files.
        state=self.projects.read(project_id)
        from .lifecycle import deletion_map
        deleted=deletion_map(state)
        known={a['id'] for a in state['assets']}
        pending=self.copies.pending_ids(layout)|self.imports.pending_ids(layout)
        for lookup in self.pending_hooks:
            try:pending.update(lookup(project_id))
            except (ContractError,OSError) as error:
                items.append({'operationId':None,'assetId':None,'status':'issue','code':getattr(error,'code','PUBLICATION_IO_ERROR')})
        for path in layout['publications'].glob('*.json'):
            try:pending.add(self._manifest(path,project_id)['asset']['id'])
            except (ContractError,OSError):pass
        for index,asset in enumerate(state['assets']):
            if asset['id'] in deleted:continue
            if on_progress:on_progress(action='verify-asset',assetId=asset['id'],assetIndex=index+1,assetTotal=len(state['assets']))
            try:
                handle,_=self._verify(layout['assets']/asset['id'],asset['fingerprint'],asset['metadata']['sizeBytes'],cache=True)
                handle.close()
            except (ContractError,OSError) as error:
                items.append({'operationId':None,'assetId':asset['id'],'status':'issue','code':getattr(error,'code','PUBLICATION_IO_ERROR')})
        for path in sorted(layout['assets'].iterdir()):
            if path.name not in known|pending:
                items.append({'operationId':None,'assetId':None,'status':'issue','code':'UNREGISTERED_FILE'})
        for path in sorted(layout['uploads'].glob('*.part')):
            if not path.with_suffix('.json').exists():
                items.append({'operationId':None,'assetId':None,'status':'issue','code':'INCOMPLETE_UPLOAD'})
                if on_progress:on_progress(action='incomplete-upload',uploadToken=path.stem)
        result={'contractVersion':1,'projectId':project_id,'items':items}
        return self.catalog.validate(FILES+'RecoveryReport',result)
