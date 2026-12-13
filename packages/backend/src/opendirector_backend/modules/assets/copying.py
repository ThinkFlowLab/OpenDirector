"""Recoverable batch copies; only target-local files are published and registered."""
from contextlib import nullcontext
from copy import deepcopy
from hashlib import sha256
from uuid import uuid4

from opendirector_contracts import ContractError
from .publication import encoded,FILES


class AssetCopies:
    directory='copies'
    schema='AssetCopyManifest'
    unknown_code='UNTRACKED_COPY_FILE'

    def __init__(self,publication):
        self.publication=publication
        self.projects,self.files=publication.projects,publication.files

    def _paths(self,layout,operation_id):
        return (layout[self.directory]/(operation_id+'.json'),layout[self.directory]/(operation_id+'.ready'),
                layout[self.directory]/(operation_id+'.lock'))

    def _part(self,layout,manifest,entry):
        return layout[self.directory]/(manifest['request']['operationId']+'.'+entry['targetAssetId']+'.part')

    def _load(self,path,project_id):
        from ...kernel.commands import request_fingerprint
        manifest=self.publication._json(path,FILES+'AssetCopyManifest')
        request=manifest['request'];source_id=request['payload']['sourceProjectId']
        if (request['projectId']!=project_id or source_id==project_id or path.stem!=request['operationId'] or
            manifest['requestFingerprint']!=request_fingerprint(request) or len(manifest['entries'])!=len(request['payload']['items'])):
            raise ContractError('INVALID_PUBLICATION','Copy manifest identity does not match')
        target_ids=set();source_ids=set()
        for item,entry in zip(request['payload']['items'],manifest['entries']):
            source=entry['source'];ref={'assetId':source['id'],'kind':source['kind'],'fingerprint':source['fingerprint']}
            if (source['projectId']!=source_id or ref!=item['asset'] or entry['targetAssetId'] in target_ids or source['id'] in source_ids):
                raise ContractError('INVALID_PUBLICATION','Copy manifest content does not match its request')
            target_ids.add(entry['targetAssetId']);source_ids.add(source['id'])
        return manifest

    def _verify(self,path,asset):
        handle,signature=self.publication._verify(path,asset['fingerprint'],asset['metadata']['sizeBytes'])
        handle.close();return signature

    def _same_file(self,left,right):
        with self.files.read(left) as a,self.files.read(right) as b:
            return self.files.signature(a)[:2]==self.files.signature(b)[:2]

    def _marker(self,manifest):
        return ('sha256:'+sha256(encoded(manifest)).hexdigest()).encode()

    def _plan(self,command,validate):
        project,assets=validate()
        return {'sourceProjectName':project['name'],
            'entries':[{'source':deepcopy(asset),'targetAssetId':str(uuid4())} for asset in assets]}

    def _planning_lock(self,layout):return nullcontext()
    def _expected(self,entry):return entry['source']
    def _open(self,entry):return self.publication.open_content(entry['source']['projectId'],entry['source']['id'])
    def _cleanup(self,layout,manifest,receipt):pass

    def _matches(self,asset,item,manifest,entry):
        source=entry['source']
        return (item.get('sourceProjectId')==source['projectId'] and item.get('sourceAssetId')==source['id'] and
                asset['provenance'].get('importSource')==self.import_source(manifest,entry))

    def prepare(self,command,fingerprint,validate):
        layout=self.publication.layout(command['projectId'])
        path,ready,lock=self._paths(layout,command['operationId'])
        with self.files.lock(lock):
            previous=self.projects.store.operation(command['projectId'],command['operationId'])
            if previous:
                if previous['requestFingerprint']!=fingerprint:raise ContractError('OPERATION_ID_REUSED','Operation content changed')
                return None
            if path.exists():
                manifest=self._load(path,command['projectId'])
                if manifest['requestFingerprint']!=fingerprint:raise ContractError('OPERATION_ID_REUSED','Pending copy belongs to another request')
            else:
                with self._planning_lock(layout):
                    manifest={'schemaVersion':1,'request':deepcopy(command),'requestFingerprint':fingerprint,
                        **self._plan(command,validate)}
                    self.publication.catalog.validate(FILES+self.schema,manifest)
                    raw=encoded(manifest)
                    if len(raw)>16*1024*1024:raise ContractError('INVALID_ARGUMENT','Batch manifest is oversized')
                    self.files.write_once(path,raw)
            state=self.projects.read(command['projectId'])
            occupied={asset['id'] for asset in state['assets']}
            if any(entry['targetAssetId'] in occupied for entry in manifest['entries']):
                raise ContractError('INVALID_PUBLICATION','Copy target identity is already registered')
            if ready.exists():
                with self.files.read(ready) as handle:
                    if handle.read(256)!=self._marker(manifest):raise ContractError('INVALID_PUBLICATION','Copy readiness marker does not match')
            else:
                for entry in manifest['entries']:
                    part=self._part(layout,manifest,entry);source=self._expected(entry)
                    if part.exists():
                        try:self._verify(part,source);continue
                        except ContractError as error:
                            if error.code not in {'ASSET_FILE_MISSING','ASSET_FILE_CORRUPT'}:raise
                            self.files.remove(part)
                    content=self._open(entry)
                    try:
                        if content.fingerprint!=source['fingerprint'] or content.metadata!=source['metadata']:
                            raise ContractError('ASSET_REF_MISMATCH','Source content changed during copying')
                        with self.files.create(part) as output:
                            for block in content.chunks():output.write(block)
                            self.files.sync(output)
                    finally:content.close()
                    self._verify(part,source)
                self.files.write_once(ready,self._marker(manifest))
            for entry in manifest['entries']:
                part=self._part(layout,manifest,entry);destination=layout['assets']/entry['targetAssetId']
                self._verify(part,self._expected(entry))
                if destination.exists():
                    if not self._same_file(part,destination):raise ContractError('INVALID_PUBLICATION','Copy destination already contains unrelated content')
                else:self.files.publish(part,destination)
                self._verify(destination,self._expected(entry))
            return manifest

    def finalize(self,command,receipt):
        layout=self.publication.layout(command['projectId']);path,ready,lock=self._paths(layout,command['operationId'])
        with self.files.lock(lock):
            if not path.exists():return
            manifest=self._load(path,command['projectId'])
            from ...kernel.commands import request_fingerprint
            if manifest['requestFingerprint']!=request_fingerprint(command):raise ContractError('OPERATION_ID_REUSED','Copy request changed')
            state=self.projects.read(command['projectId']);saved={a['id']:a for a in state['assets']}
            if receipt['outcome']!='rejected':
                mappings=receipt['location'].get('items',[])
                if len(mappings)!=len(manifest['entries']):raise ContractError('INVALID_PUBLICATION','Copy receipt is incomplete')
                for entry,item in zip(manifest['entries'],mappings):
                    asset=saved.get(entry['targetAssetId']);source=self._expected(entry)
                    if (asset is None or item['assetId']!=asset['id'] or not self._matches(asset,item,manifest,entry) or
                        asset['provenance']['operationId']!=command['operationId'] or
                        asset['provenance']['originNode']['nodeId']!=item['nodeId'] or
                        asset['fingerprint']!=source['fingerprint'] or asset['metadata']!=source['metadata']):
                        raise ContractError('INVALID_PUBLICATION','Registered copy differs from its manifest')
                    self._verify(layout['assets']/asset['id'],asset)
            for entry in manifest['entries']:
                part=self._part(layout,manifest,entry);destination=layout['assets']/entry['targetAssetId']
                if receipt['outcome']=='rejected' and entry['targetAssetId'] not in saved and part.exists() and destination.exists():
                    if self._same_file(part,destination):self.files.remove(destination)
                self.files.remove(part)
            self._cleanup(layout,manifest,receipt)
            self.files.remove(ready);self.files.remove(path)

    def import_source(self,manifest,entry):
        source=entry['source']
        value={'projectId':source['projectId'],'projectName':manifest['sourceProjectName'],'assetId':source['id'],
            'assetName':source['name'],'fingerprint':source['fingerprint'],'assetCreatedAt':source['createdAt'],
            'sourceKind':source['provenance']['sourceKind'],'originNode':deepcopy(source['provenance']['originNode'])}
        network=source['provenance'].get('networkSource') or source['provenance'].get('importSource',{}).get('networkSource')
        if network:value['networkSource']=deepcopy(network)
        return value

    def pending_ids(self,layout):
        result=set()
        for path in layout[self.directory].glob('*.json'):
            try:result.update(entry['targetAssetId'] for entry in self._load(path,layout['root'].name)['entries'])
            except (ContractError,OSError):pass
        return result

    def recover(self,project_id,dispatcher,*,resume=False):
        layout=self.publication.layout(project_id);items=[];tracked=set()
        for path in sorted(layout[self.directory].glob('*.json')):
            tracked.add(path)
            operation_id=None
            try:
                manifest=self._load(path,project_id);command=manifest['request'];operation_id=command['operationId']
                tracked.add(self._paths(layout,operation_id)[1])
                tracked.update(self._part(layout,manifest,entry) for entry in manifest['entries'])
                record=self.projects.store.operation(project_id,operation_id)
                if record:
                    if record['requestFingerprint']!=manifest['requestFingerprint']:raise ContractError('INVALID_PUBLICATION','Copy operation fingerprint differs')
                    receipt=record['receipt'];self.finalize(command,receipt)
                    status='rejected' if receipt['outcome']=='rejected' else 'committed'
                elif resume:
                    receipt=dispatcher.submit(command,origin='system');status='rejected' if receipt['outcome']=='rejected' else 'resumed'
                else:status='pending'
                items.extend({'operationId':operation_id,'assetId':entry['targetAssetId'],'status':status,
                    'code':receipt['error']['code'] if status=='rejected' else ''} for entry in manifest['entries'])
            except (ContractError,OSError) as error:
                items.append({'operationId':operation_id,'assetId':None,'status':'issue','code':getattr(error,'code','PUBLICATION_IO_ERROR')})
        # Keep unknown files for inspection; never infer ownership from a filename.
        for path in sorted(layout[self.directory].iterdir()):
            if path not in tracked and path.suffix!='.lock':
                items.append({'operationId':None,'assetId':None,'status':'issue','code':self.unknown_code})
        return items
