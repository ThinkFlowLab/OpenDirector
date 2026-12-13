"""Atomically create independent nodes using fixed, already-published project assets."""
from copy import deepcopy
from uuid import uuid4

from opendirector_contracts import ContractError
from ...kernel.commands import COMMANDS,CommandDefinition,CommandResult,Rejection
from ..projects.records import ProjectView
from ..projects.service import utc_now
from .sizing import initial_size
from .naming import NodeNames


class AssetNodes:
    def __init__(self,projects,publication,types,*,max_bytes=8*1024**3,jobs=None):
        self.projects,self.publication,self.types=projects,publication,types
        self.max_bytes=max_bytes;self.jobs=jobs

    def source_project(self,command):
        return command['payload'].get('sourceProjectId',command['projectId'])

    def prepare(self,command,fingerprint):
        if self.source_project(command)!=command['projectId']:
            return self.publication.copies.prepare(command,fingerprint,lambda:self.validate_sources(command))
        _project,assets=self.validate_sources(command)
        return [{'assetId':a['id'],'kind':a['kind'],'fingerprint':a['fingerprint']} for a in assets]

    def validate_sources(self,command):
        source_id=self.source_project(command)
        state=self.projects.read(source_id)
        assets={a['id']:a for a in state['assets']}
        seen=set();violations=[];total=0;verified=[]
        for index,item in enumerate(command['payload']['items']):
            ref=item['asset'];identity=ref['assetId'];path=f'/payload/items/{index}'
            try:
                if identity in seen:raise ContractError('DUPLICATE_ASSET','同一批次不能重复选择相同素材。')
                seen.add(identity)
                if 'title' in item and not item['title'].strip():raise ContractError('INVALID_ARGUMENT','节点名称不能为空。')
                asset=assets.get(identity)
                if asset is None:raise ContractError('ASSET_NOT_FOUND','素材不存在于指定来源工程。')
                if ref!={'assetId':identity,'kind':asset['kind'],'fingerprint':asset['fingerprint']}:
                    raise ContractError('ASSET_REF_MISMATCH','所选素材类型或内容指纹不匹配。')
                profile=self.types.get(asset['kind'])
                if not profile.get('initialBinding') or asset['kind'] not in {'text','image','video','audio'}:
                    raise ContractError('CAPABILITY_UNAVAILABLE','该素材类型尚未支持添加为节点。')
                total+=asset['metadata']['sizeBytes']
                if total>self.max_bytes:raise ContractError('ASSET_BATCH_TOO_LARGE','单次添加素材总大小超过 8 GiB，请分批添加。')
                self.publication.open_content(source_id,identity).close()
                verified.append(deepcopy(asset))
            except ContractError as error:
                violations.append({'path':path,'code':error.code,'objectId':identity})
        if violations:
            indexes='、'.join(str(int(v['path'].rsplit('/',1)[1])+1) for v in violations[:5])
            raise Rejection('ASSET_BATCH_INVALID',f'第 {indexes} 项素材无法添加，本批次未创建节点；请检查文件或重新选择。',
                            violations=violations,recovery='resolve_inputs')
        return state['project'],verified

    def add(self,tx,command,verified):
        network=self.jobs.imports.network_import(tx,command) if command['payload'].get('networkJobId') and self.jobs else None
        if command['payload'].get('networkJobId') and network is None:raise Rejection('DOWNLOAD_UNAVAILABLE','网络导入任务未装配。')
        items=[];now=utc_now()
        naming=NodeNames(tx.snapshot()['nodes'],reserved=(item['title'] for item in command['payload']['items'] if 'title' in item))
        importing=command['command']=='nodes.import_files'
        copying=not importing and self.source_project(command)!=command['projectId']
        for index,item in enumerate(command['payload']['items']):
            kind=verified['entries'][index]['upload']['kind'] if importing else item['asset']['kind']
            title=naming.take(self.types.get(kind),item.get('title'))
            node_id,result_id=str(uuid4()),str(uuid4())
            if importing:
                entry=verified['entries'][index];upload=entry['upload']
                asset={'id':entry['targetAssetId'],'projectId':command['projectId'],'schemaVersion':1,'revision':1,
                    'createdAt':now,'updatedAt':now,'kind':upload['kind'],'name':entry['name'],'fingerprint':upload['fingerprint'],
                    'storageKey':'assets/'+entry['targetAssetId'],'metadata':deepcopy(upload['metadata']),
                    'provenance':{'sourceKind':'upload','originNode':{'nodeId':node_id,'kind':upload['kind'],'titleAtCreation':title},
                        'operationId':command['operationId'],'jobId':None,'inputSnapshotId':None,'sourceAssets':[]}}
                if network:
                    asset['provenance'].update(sourceKind='downloaded',jobId=network['id'],networkSource=deepcopy(network['checkpoint']['download']['source']))
                tx.insert('assets',asset)
            elif copying:
                entry=verified['entries'][index];source=entry['source']
                asset={'id':entry['targetAssetId'],'projectId':command['projectId'],'schemaVersion':1,'revision':1,
                    'createdAt':now,'updatedAt':now,'kind':source['kind'],'name':source['name'],'fingerprint':source['fingerprint'],
                    'storageKey':'assets/'+entry['targetAssetId'],'metadata':deepcopy(source['metadata']),
                    'provenance':{'sourceKind':'imported','originNode':{'nodeId':node_id,'kind':source['kind'],'titleAtCreation':title},
                        'operationId':command['operationId'],'jobId':None,'inputSnapshotId':None,'sourceAssets':[],
                        'importSource':self.publication.copies.import_source(verified,entry)}}
                tx.insert('assets',asset)
            else:asset=tx.get('assets',item['asset']['assetId'])
            if not importing and not copying:
                from ..assets.lifecycle import require_available
                require_available(tx.snapshot(),asset['id'])
            ref={'assetId':asset['id'],'kind':asset['kind'],'fingerprint':asset['fingerprint']}
            if not copying and not importing and ref!=verified[index]:raise Rejection('ASSET_REF_MISMATCH','素材内容依据已变化，本批次未创建节点。')
            profile=self.types.get(asset['kind']);binding=deepcopy(profile['initialBinding'])
            if asset['kind']!='text':binding['role']='material'
            node={'id':node_id,'projectId':command['projectId'],'schemaVersion':2,'revision':1,'createdAt':now,'updatedAt':now,
                'kind':asset['kind'],'title':title,'presentation':{**item['position'],**initial_size(profile),
                    'initialSize':initial_size(profile),'zIndex':0,'groupId':None,'visible':True},
                'locked':False,'binding':binding,'currentResultVersionId':result_id,'selectionRevision':1,'runEpoch':0}
            sources=[r for r in tx.snapshot()['resultVersions'] if r['asset']==ref]
            source=min(sources,key=lambda r:(r['nodeId']!=asset['provenance']['originNode']['nodeId'],r['sequence'],r['createdAt'],r['id'])) if sources else None
            result={'id':result_id,'projectId':command['projectId'],'schemaVersion':1,'createdAt':now,'nodeId':node_id,
                'sequence':1,'kind':'uploaded' if importing else 'referenced','asset':ref,'operationId':command['operationId'],
                'jobId':None,'inputSnapshotId':None,'outputIndex':None,'sourceResultVersionId':source['id'] if source else None}
            if network:result.update(jobId=network['id'],outputIndex=0)
            tx.insert('resultVersions',result)
            node=self.projects.store.registry.normalize_record('nodes',node,ProjectView(tx.snapshot()))
            tx.insert('nodes',node)
            tx.insert('adoptionRecords',{'id':str(uuid4()),'projectId':command['projectId'],'schemaVersion':1,'createdAt':now,
                'nodeId':node_id,'operationId':command['operationId'],'jobId':network['id'] if network else None,'resultVersionId':result_id,
                'mode':'auto','outcome':'adopted','previousResultVersionId':None,
                'selectionRevisionBefore':0,'selectionRevisionAfter':1,'reasons':[]})
            mapping={'assetId':asset['id'],'nodeId':node_id,'resultVersionId':result_id}
            if copying:mapping.update(sourceProjectId=self.source_project(command),sourceAssetId=item['asset']['assetId'])
            items.append(mapping)
        if network:
            output=dict(outputIndex=0,asset=ref,resultVersionId=result_id,technicalCheck=dict(status='passed',synthetic=False))
            tx.update('jobs',{**network,'status':'succeeded','phase':'completed','progress':1,'finishedAt':now,'updatedAt':now,'revision':network['revision']+1,'error':None,'outputs':[output]},network['revision'])
        return CommandResult(location={'nodeId':items[0]['nodeId'],'resultVersionId':items[0]['resultVersionId'],'jobId':None,'items':items})

    def definitions(self):
        def finalize(command,receipt):
            if self.source_project(command)!=command['projectId']:self.publication.copies.finalize(command,receipt)
        return [CommandDefinition('nodes.add_assets',COMMANDS+'NodesAddAssetsCommand',self.add,prepare=self.prepare,after_commit=finalize),
                CommandDefinition('nodes.import_files',COMMANDS+'NodesImportFilesCommand',self.add,
                    prepare=lambda command,digest:self.publication.imports.prepare(command,digest,lambda:self.publication.imports.validate(command)),
                    after_commit=self.publication.imports.finalize,
                    transaction_guard=lambda c:self.jobs._lock if self.jobs and c['payload'].get('networkJobId') else __import__('contextlib').nullcontext())]
