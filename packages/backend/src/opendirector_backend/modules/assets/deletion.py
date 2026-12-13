"""Durable content deletion preserves identities, references and history."""
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
from threading import RLock
from uuid import UUID,uuid5
import rfc8785

from opendirector_contracts import ContractError
from ...kernel.commands import COMMANDS,CommandDefinition,CommandResult,Rejection,request_fingerprint
from ..projects.service import utc_now
from .publication import FILES,encoded
from .lifecycle import deletion_map
from .usages import index,usage_key

NAMESPACE=UUID('9bf39219-f80a-415c-96c1-ec1db92f73f8')


class AssetDeletions:
    def __init__(self,publication):
        self.publication=publication;self.projects=publication.projects;self.files=publication.files
        self.gate=RLock();self.readers={};self.known={};self.cleanup_hooks=[]

    def lease(self,project_id,asset_ids,state=None):
        state=state or self.projects.read(project_id)
        identities=set(asset_ids)
        with self.gate:
            gone=self.known.setdefault(project_id,set());gone.update(deletion_map(state))
            if identities&gone:raise ContractError('ASSET_DELETED','素材已删除。')
            for aid in identities:self.readers[(project_id,aid)]=self.readers.get((project_id,aid),0)+1
        closed=False
        def release():
            nonlocal closed
            with self.gate:
                if closed:return
                closed=True
                for aid in identities:
                    key=(project_id,aid);self.readers[key]-=1
                    if not self.readers[key]:self.readers.pop(key)
        return release

    @contextmanager
    def guard(self,command):
        # Match ProjectService's lock order: service -> session -> lease gate.
        # File hashing and post-commit cleanup remain outside this scope.
        with self.projects._mutex:
            session=self.projects.open(command['projectId'])
            if not session.mutex.acquire(timeout=5):raise ContractError('PROJECT_BUSY','工程仍有写入操作，请核对后重试。')
            try:
                with self.gate:
                    try:yield
                    finally:self.known.setdefault(command['projectId'],set()).update(deletion_map(self.projects.read(command['projectId'])))
            finally:session.mutex.release()

    def pending(self,state,ignore=None):
        root=self.projects.store.directory(state['project']['id'])/'staging';busy={};unknown=False
        for folder,key in [('publications','asset'),('asset-copies','entries'),('file-imports','entries'),('asset-deletions','entries')]:
            directory=root/folder
            if not directory.exists():continue
            for path in directory.glob('*.json'):
                try:
                    schema={'publications':'PublishManifest','asset-copies':'AssetCopyManifest','file-imports':'FileImportManifest','asset-deletions':'AssetDeleteManifest'}[folder]
                    data=self.publication._json(path,FILES+schema);op=data['request']['operationId']
                    if op==ignore:continue
                    if folder=='publications':ids=[data['asset']['id']]
                    elif folder=='asset-deletions':ids=[e['asset']['id'] for e in data['entries']]
                    else:ids=[e['targetAssetId'] for e in data['entries']]
                    for aid in ids:busy.setdefault(aid,set()).add(op)
                except (ContractError,OSError):unknown=True
        return busy,unknown

    def cleanup_pending(self,state,asset_id):
        record=deletion_map(state).get(asset_id)
        if not record:return False
        return (self.projects.store.directory(state['project']['id'])/'staging'/'asset-deletions'/(record['operationId']+'.json')).exists()

    def preview(self,state,asset_ids,*,ignore=None):
        assets={a['id']:a for a in state['assets']};deleted=deletion_map(state)
        rows,active=index(state,self.projects.store.registry);busy,unknown=self.pending(state,ignore)
        items=[];affected=set();versions=[];footprints=[]
        for aid in asset_ids:
            if aid not in assets:raise ContractError('ASSET_NOT_FOUND','所选素材不存在于该工程，请刷新素材。')
            asset=assets[aid];uses=rows[aid];current=[r['nodeId'] for r in uses if r['type']=='current_node']
            reasons=[]
            def reason(code,message,identity=None):reasons.append({'code':code,'message':message,'objectId':identity})
            if aid not in deleted:
                for node in state['nodes']:
                    if node['id'] in current and node['locked']:reason('NODE_LOCKED','当前使用节点已锁定，请先解锁。',node['id'])
                for job in active.get(aid,[]):reason('ASSET_TASK_ACTIVE','素材仍被执行中或待核对任务占用。',job)
                with self.gate:
                    if self.readers.get((state['project']['id'],aid),0):reason('ASSET_READ_ACTIVE','素材仍在读取、预览分析或下载，请稍后重试。',aid)
                for op in sorted(busy.get(aid,[])):reason('ASSET_PUBLICATION_PENDING','该素材仍有发布或删除操作待核对。',op)
                if unknown:reason('ASSET_RECOVERY_REQUIRED','工程存在无法读取的发布清单，请先完成诊断。')
            result_count=sum(r['type']=='result_version' for r in uses);dependency_count=sum(r['type']=='dependency' for r in uses)
            items.append({'asset':asset,'deletion':deleted.get(aid),'cleanupPending':self.cleanup_pending(state,aid),
                'currentNodeIds':sorted(current),'resultVersionCount':result_count,'dependencyCount':dependency_count,
                'activeJobIds':sorted(active.get(aid,[])),'reasons':reasons})
            affected.update(current);versions.append({'objectType':'asset','id':aid,'revision':asset['revision']})
            footprints.append({'asset':asset,'deletion':deleted.get(aid),'uses':sorted(uses,key=usage_key),'reasons':reasons})
        digest='sha256:'+sha256(rfc8785.dumps(footprints)).hexdigest()
        return {'assetIds':list(asset_ids),'items':items,'currentNodeCount':len(affected),'resultVersionCount':sum(i['resultVersionCount'] for i in items),
            'dependencyCount':sum(i['dependencyCount'] for i in items),'bytesToClean':sum(i['asset']['metadata']['sizeBytes'] for i in items if not i['deletion']),
            'allowed':not any(i['reasons'] for i in items),'impactFingerprint':digest,'expectedVersions':versions}

    def _load(self,path,project_id):
        value=self.publication._json(path,FILES+'AssetDeleteManifest');command=value['request']
        if (command['projectId']!=project_id or command['operationId']!=path.stem or
            value['requestFingerprint']!=request_fingerprint(command) or
            [e['asset']['id'] for e in value['entries']]!=command['payload']['assetIds'] or
            any(e['asset']['projectId']!=project_id or e['deletionId']!=str(uuid5(NAMESPACE,project_id+e['asset']['id'])) for e in value['entries'])):
            raise ContractError('INVALID_PUBLICATION','Deletion manifest identity does not match')
        return value

    def prepare(self,command,digest):
        layout=self.publication.layout(command['projectId']);path=layout['deletions']/(command['operationId']+'.json')
        manifest=self._load(path,command['projectId']) if path.exists() else None
        if manifest and manifest['requestFingerprint']!=digest:raise ContractError('OPERATION_ID_REUSED','Pending deletion belongs to another request')
        state=self.projects.read(command['projectId']);impact=self.preview(state,command['payload']['assetIds'],ignore=command['operationId'])
        if impact['impactFingerprint']!=command['payload']['impactFingerprint']:raise Rejection('IMPACT_CHANGED','素材使用关系或占用已变化，请重新检查删除影响。')
        if not impact['allowed']:raise Rejection('ASSET_DELETE_BLOCKED','部分素材仍被锁定或占用，本批次未删除。',violations=[
            {'path':f'/payload/assetIds/{index}','code':reason['code'],'objectId':reason['objectId']} for index,item in enumerate(impact['items']) for reason in item['reasons']])
        if manifest:return manifest
        manifest={'schemaVersion':1,'request':deepcopy(command),'requestFingerprint':digest,'createdAt':utc_now(),
            'entries':[{'asset':deepcopy(i['asset']),'deletionId':str(uuid5(NAMESPACE,command['projectId']+i['asset']['id']))} for i in impact['items']]}
        self.publication.catalog.validate(FILES+'AssetDeleteManifest',manifest)
        raw=encoded(manifest)
        if len(raw)>16*1024*1024:raise ContractError('INVALID_ARGUMENT','Deletion manifest is oversized')
        self.files.write_once(path,raw)
        return manifest

    def delete(self,tx,command,manifest):
        state=tx.snapshot();impact=self.preview(state,command['payload']['assetIds'],ignore=command['operationId'])
        if impact['impactFingerprint']!=command['payload']['impactFingerprint']:raise Rejection('IMPACT_CHANGED','素材使用关系已变化，请重新检查。')
        if not impact['allowed']:raise Rejection('ASSET_DELETE_BLOCKED','素材仍被锁定或占用。')
        deleted=deletion_map(state)
        for entry in manifest['entries']:
            aid=entry['asset']['id']
            if aid not in deleted:tx.insert('assetDeletions',{'id':entry['deletionId'],'projectId':command['projectId'],'schemaVersion':1,
                'createdAt':manifest['createdAt'],'assetId':aid,'operationId':command['operationId']})
        return CommandResult(location={'nodeId':None,'resultVersionId':None,'jobId':None,'assetIds':command['payload']['assetIds']})

    def finalize(self,command,receipt):
        layout=self.publication.layout(command['projectId']);path=layout['deletions']/(command['operationId']+'.json')
        with self.files.lock(layout['deletions']/(command['operationId']+'.lock')):
            if not path.exists():return
            manifest=self._load(path,command['projectId'])
            if manifest['requestFingerprint']!=request_fingerprint(command):raise ContractError('OPERATION_ID_REUSED','Deletion request differs')
            if receipt['outcome']!='rejected':
                state=self.projects.read(command['projectId']);deleted=deletion_map(state);assets={a['id']:a for a in state['assets']}
                with self.gate:self.known.setdefault(command['projectId'],set()).update(deleted)
                for entry in manifest['entries']:
                    aid=entry['asset']['id'];saved=assets.get(aid)
                    if aid not in deleted or deleted[aid]['id']!=entry['deletionId'] or saved is None or any(saved[k]!=entry['asset'][k] for k in ['kind','fingerprint','storageKey','metadata','provenance']):
                        raise ContractError('INVALID_PUBLICATION','Deletion record differs from its manifest')
                    self.files.remove(layout['assets']/aid)
                    with self.publication._cache_lock:self.publication._verified.pop(str(layout['assets']/aid),None)
                for hook in self.cleanup_hooks:hook(command['projectId'],[e['asset'] for e in manifest['entries']])
            self.files.remove(path)

    def recover(self,project_id,dispatcher,*,resume=False):
        layout=self.publication.layout(project_id);items=[]
        for path in sorted(layout['deletions'].iterdir()):
            if path.suffix=='.lock':continue
            op=None
            try:
                if path.suffix!='.json':raise ContractError('UNTRACKED_DELETION_FILE','Unknown deletion staging file')
                value=self._load(path,project_id);command=value['request'];op=command['operationId']
                record=self.projects.store.operation(project_id,op)
                if record:
                    if record['requestFingerprint']!=value['requestFingerprint']:raise ContractError('INVALID_PUBLICATION','Deletion receipt differs')
                    receipt=record['receipt'];self.finalize(command,receipt);status='rejected' if receipt['outcome']=='rejected' else 'committed'
                elif resume:
                    receipt=dispatcher.submit(command,origin='system');status='rejected' if receipt['outcome']=='rejected' else 'resumed'
                else:status='pending'
                items.extend({'operationId':op,'assetId':e['asset']['id'],'status':status,'code':receipt['error']['code'] if status=='rejected' else ''} for e in value['entries'])
            except (ContractError,OSError) as error:items.append({'operationId':op,'assetId':None,'status':'issue','code':getattr(error,'code','ASSET_CLEANUP_PENDING')})
        return items

    def definitions(self):
        return [CommandDefinition('assets.delete',COMMANDS+'AssetsDeleteCommand',self.delete,
            required_versions=lambda command,_tx:{('asset',i) for i in command['payload']['assetIds']},
            prepare=self.prepare,after_commit=self.finalize,guard=self.guard)]
