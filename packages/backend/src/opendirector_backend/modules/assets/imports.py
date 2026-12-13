"""External staged files share batch publication and recovery with asset copies."""
from copy import deepcopy
from uuid import uuid4
from opendirector_contracts import ContractError
from ...kernel.commands import Rejection,request_fingerprint
from .copying import AssetCopies
from .publication import FILES
from .import_policy import POLICY,describe_file,file_kind


class AssetImports(AssetCopies):
    directory='imports'
    schema='FileImportManifest'
    unknown_code='UNTRACKED_IMPORT_FILE'

    def _load(self,path,project_id):
        manifest=self.publication._json(path,FILES+self.schema);command=manifest['request']
        if (command['projectId']!=project_id or path.stem!=command['operationId'] or
            manifest['requestFingerprint']!=request_fingerprint(command) or
            len(manifest['entries'])!=len(command['payload']['items'])):
            raise ContractError('INVALID_PUBLICATION','Import manifest identity does not match')
        targets=set();tokens=set()
        for entry,item in zip(manifest['entries'],command['payload']['items']):
            upload=entry['upload'];token=upload['importToken']
            if (upload['projectId']!=project_id or token!=item['importToken'] or entry['name']!=item['name'] or
                entry['targetAssetId'] in targets or token in tokens or file_kind(entry['name'])!=upload['kind']):
                raise ContractError('INVALID_PUBLICATION','Import manifest differs from its request')
            targets.add(entry['targetAssetId']);tokens.add(token)
        return manifest

    def validate(self,command):
        uploads=[];seen=set();violations=[];total=0
        for index,item in enumerate(command['payload']['items']):
            token=item['importToken']
            try:
                if token in seen:raise ContractError('DUPLICATE_UPLOAD','同一批次不能重复使用上传凭证。')
                seen.add(token)
                if 'title' in item and not item['title'].strip():raise ContractError('INVALID_ARGUMENT','节点名称不能为空。')
                upload,content=self.publication.open_upload(command['projectId'],token)
                try:
                    kind,metadata=describe_file(self.publication.probe,self.publication.layout(command['projectId'])['uploads']/(token+'.part'),content.size,item['name'])
                    expected=deepcopy(upload['metadata'])
                    if kind=='text':expected['format']=metadata['format']
                    if kind!=upload['kind'] or metadata!=expected:raise ContractError('ASSET_KIND_MISMATCH','文件内容与上传凭证不匹配。')
                    upload=deepcopy(upload);upload['metadata']=metadata
                    total+=metadata['sizeBytes']
                    if total>POLICY['maxBatchBytes']:raise ContractError('ASSET_BATCH_TOO_LARGE','单批文件不能超过 8 GiB。')
                    uploads.append(upload)
                finally:content.close()
            except ContractError as error:
                violations.append({'path':f'/payload/items/{index}','code':error.code,'objectId':token})
        if violations:
            names='、'.join(command['payload']['items'][int(v['path'].rsplit('/',1)[1])]['name'] for v in violations[:5])
            raise Rejection('FILE_BATCH_INVALID',f'{names} 无法导入，本批次未创建素材或节点，请检查格式、内容及大小。',violations=violations,recovery='resolve_inputs')
        return uploads

    def _planning_lock(self,layout):return self.files.lock(layout['staging']/'publication.lock')

    def _plan(self,command,validate):
        uploads=validate()
        self.publication.assert_uploads_available(command['projectId'],[u['importToken'] for u in uploads],command['operationId'])
        return {'entries':[{'upload':u,'name':item['name'],'targetAssetId':str(uuid4())} for u,item in zip(uploads,command['payload']['items'])]}

    def _expected(self,entry):return entry['upload']

    def _open(self,entry):
        expected=entry['upload'];upload,content=self.publication.open_upload(expected['projectId'],expected['importToken'])
        comparable=deepcopy(upload['metadata'])
        if upload['kind']=='text':comparable['format']=expected['metadata']['format']
        if upload['kind']!=expected['kind'] or upload['fingerprint']!=expected['fingerprint'] or comparable!=expected['metadata']:
            content.close();raise ContractError('INVALID_PUBLICATION','Import upload changed after validation')
        content.metadata=deepcopy(expected['metadata'])
        return content

    def _matches(self,asset,item,manifest,entry):
        return (asset['name']==entry['name'] and asset['kind']==entry['upload']['kind'] and
            asset['provenance']['sourceKind']==('downloaded' if manifest['request']['payload'].get('networkJobId') else 'upload') and 'importSource' not in asset['provenance'] and
            'sourceProjectId' not in item and 'sourceAssetId' not in item)

    def discard_prepared(self,command):
        """Discard only a fenced, uncommitted manifest; this creates no receipt."""
        from ...kernel.commands import request_fingerprint
        layout=self.publication.layout(command['projectId']);path,ready,lock=self._paths(layout,command['operationId'])
        with self.files.lock(lock):
            if not path.exists():return
            manifest=self._load(path,command['projectId'])
            if manifest['requestFingerprint']!=request_fingerprint(command):raise ContractError('OPERATION_ID_REUSED','Prepared import identity differs')
            saved={a['id'] for a in self.projects.read(command['projectId'])['assets']}
            if any(e['targetAssetId'] in saved for e in manifest['entries']):raise ContractError('IMPORT_ALREADY_REGISTERED','Registered import cannot be discarded')
            for entry in manifest['entries']:
                part=self._part(layout,manifest,entry);destination=layout['assets']/entry['targetAssetId']
                if part.exists() and destination.exists() and self._same_file(part,destination):self.files.remove(destination)
                self.files.remove(part)
            self.files.remove(ready);self.files.remove(path)

    def _cleanup(self,layout,manifest,receipt):
        if receipt['outcome']=='rejected':return
        with self._planning_lock(layout):
            for entry in manifest['entries']:
                token=entry['upload']['importToken']
                self.files.remove(layout['uploads']/(token+'.part'))
                self.files.remove(layout['uploads']/(token+'.json'))
