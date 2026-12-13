"""Local content writes: verified files, immutable results and explicit adoption share one transaction."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import rfc8785
from opendirector_contracts import ContractError
from ...kernel.commands import COMMANDS,CommandDefinition,CommandResult,Rejection
from ..projects.records import ProjectView
from ..projects.service import utc_now
from ..jobs.rules import holds_resources
from .commands import update,node_versions


def fingerprint(data):return 'sha256:'+sha256(data).hexdigest()


class NodeContent:
    def __init__(self,projects,publication,*,text_limit=1024*1024):
        self.projects,self.publication=projects,publication
        self.text_limit=text_limit

    def node(self,state,identity):
        node=next((n for n in state['nodes'] if n['id']==identity),None)
        if node is None:raise Rejection('NOT_FOUND','节点不存在。')
        return node

    def writable(self,node):
        if node['locked']:raise Rejection('NODE_LOCKED','节点内容已锁定。')

    def text_source(self,project_id,token):
        upload,content=self.publication.open_upload(project_id,token)
        try:
            if upload['kind']!='text':raise Rejection('ASSET_KIND_MISMATCH','请选择文本文件。')
            if content.size>self.text_limit:raise Rejection('TEXT_TOO_LARGE','当前正文导入上限为 1 MiB，请缩小文件。')
            raw=content.handle.read()
            text=raw.decode('utf-8-sig')
            if '\0' in text:raise UnicodeError('NUL')
            return upload,text
        except UnicodeError as error:raise Rejection('INVALID_MEDIA','文本必须为 UTF-8 编码。') from error
        finally:content.close()

    def text_preview(self,state,p):
        node=self.node(state,p['nodeId'])
        if node['kind']!='text':raise Rejection('ASSET_KIND_MISMATCH','该节点不支持正文导入。')
        self.writable(node)
        suffix=Path(p['fileName']).suffix.lower()
        if suffix not in {'.txt','.md'}:raise Rejection('INVALID_MEDIA','请选择 .txt 或 .md 文件。')
        upload,text=self.text_source(node['projectId'],p['importToken'])
        return {'nodeId':node['id'],'text':text,'format':'markdown' if suffix=='.md' else 'plain',
            'fileName':p['fileName'],'fileFingerprint':upload['fingerprint'],'decodedTextFingerprint':fingerprint(text.encode())}

    def import_impact(self,state,node):
        spec=next((s for s in state['generationSpecs'] if s['id']==node['binding'].get('generationSpecId')),None)
        refs=sorted((r for r in state['references'] if spec and r['targetSpecId']==spec['id']),key=lambda r:r['id'])
        versions=[{'objectType':'node','id':node['id'],'revision':node['revision']}]
        if spec:versions.append({'objectType':'generation_spec','id':spec['id'],'revision':spec['revision']})
        versions += [{'objectType':'reference','id':r['id'],'revision':r['revision']} for r in refs]
        digest=fingerprint(rfc8785.dumps({'node':node,'spec':spec,'references':refs})) if refs else None
        return spec,refs,versions,digest

    def check_import(self,state,node):
        self.writable(node)
        if node['binding']['role'] not in {'empty','material'}:
            raise Rejection('CREATION_MODE_CONFLICT','该节点不支持上传替换，请继续使用原创作方式。')
        if any(j['targetNodeId']==node['id'] and holds_resources(j) for j in state['jobs']):
            raise Rejection('CREATION_IN_PROGRESS','节点仍有执行中或待恢复任务。')

    def import_preview(self,state,p):
        node=self.node(state,p['nodeId']);self.check_import(state,node)
        upload,content=self.publication.open_upload(node['projectId'],p['importToken']);content.close()
        if upload['kind']!=node['kind']:raise Rejection('ASSET_KIND_MISMATCH','文件与节点类型不匹配。')
        _spec,refs,versions,digest=self.import_impact(state,node)
        return {'nodeId':node['id'],'upload':upload,'expectedVersions':versions,
            'incomingReferenceIds':[r['id'] for r in refs],'impactFingerprint':digest}

    def current_text(self,state,node):
        if not node['currentResultVersionId']:return None
        result=next(r for r in state['resultVersions'] if r['id']==node['currentResultVersionId'])
        asset=next(a for a in state['assets'] if a['id']==result['asset']['assetId'])
        from ..assets.lifecycle import deletion_map
        if asset['id'] in deletion_map(state):return (None,None)
        content=self.publication.open_content(node['projectId'],asset['id'])
        try:return asset['fingerprint'],asset['metadata']['format']
        finally:content.close()

    def prepare_text(self,command,digest):
        p=command['payload'];state=self.projects.read(command['projectId']);node=self.node(state,p['nodeId'])
        self.writable(node)
        if node['kind']!='text':raise Rejection('ASSET_KIND_MISMATCH','该节点不是文本节点。')
        if node['currentResultVersionId']!=p['baseResultVersionId'] or node['selectionRevision']!=p['baseSelectionRevision']:
            raise Rejection('VERSION_CONFLICT','正文已变化，草稿已保留，请明确更新编辑基线。')
        data=p['text'].encode('utf-8')
        if len(data)>self.text_limit:raise Rejection('TEXT_TOO_LARGE','当前正文保存上限为 1 MiB，草稿已保留。')
        if b'\0' in data:raise Rejection('INVALID_MEDIA','正文不能包含 NUL 字符。')
        # Resume the existing manifest before allocating a new staged upload or asset identity.
        path=self.publication.layout(command['projectId'])['publications']/(command['operationId']+'.json')
        if path.exists():return {'asset':self.publication.prepare(command,digest)}
        source='manual'
        if p['importToken']:
            _upload,original=self.text_source(command['projectId'],p['importToken'])
            if original==p['text']:source='upload'
        current=self.current_text(state,node)
        # Leaving a new text node empty is not a formal result. Clearing an
        # existing result still publishes an empty version and keeps its history.
        if (current is None and not data) or current==(fingerprint(data),p['format']):return {'noChange':True}
        upload=self.publication.upload(command['projectId'],'text',BytesIO(data),text_format=p['format'])
        now=utc_now();identity=str(uuid4())
        asset={'id':identity,'projectId':node['projectId'],'schemaVersion':1,'revision':1,'createdAt':now,'updatedAt':now,
            'kind':'text','name':node['title']+('.md' if p['format']=='markdown' else '.txt'),
            'fingerprint':upload['fingerprint'],'metadata':upload['metadata'],'storageKey':'assets/'+identity,
            'provenance':{'sourceKind':source,'originNode':{'nodeId':node['id'],'kind':node['kind'],'titleAtCreation':node['title']},
                'operationId':command['operationId'],'jobId':None,'inputSnapshotId':None,'sourceAssets':[]}}
        return {'asset':self.publication.publish_plan({'schemaVersion':1,'request':command,'requestFingerprint':digest,
            'importToken':upload['importToken'],'asset':asset})}

    def prepare_import(self,command,digest):
        state=self.projects.read(command['projectId']);self.check_import(state,self.node(state,command['payload']['nodeId']))
        return self.publication.prepare(command,digest)

    def adopt(self,tx,command,node,result,*,mode):
        now=utc_now();before=node['selectionRevision'];previous=node['currentResultVersionId']
        changed=deepcopy(node);changed['currentResultVersionId']=result['id'];changed['selectionRevision']=before+1
        changed=self.projects.store.registry.normalize_record('nodes',changed,ProjectView(tx.snapshot()))
        update(tx,'nodes',node,{k:v for k,v in changed.items() if k not in {'revision','updatedAt'}})
        tx.insert('adoptionRecords',{'id':str(uuid4()),'projectId':node['projectId'],'schemaVersion':1,'createdAt':now,
            'nodeId':node['id'],'operationId':command['operationId'],'jobId':None,'resultVersionId':result['id'],
            'mode':mode,'outcome':'adopted','previousResultVersionId':previous,
            'selectionRevisionBefore':before,'selectionRevisionAfter':before+1,'reasons':[]})
        return CommandResult(location={'nodeId':node['id'],'resultVersionId':result['id'],'jobId':None})

    def register(self,tx,command,node,asset,kind,*,source_result_id=None):
        tx.insert('assets',asset)
        sequence=max((r['sequence'] for r in tx.snapshot()['resultVersions'] if r['nodeId']==node['id']),default=0)+1
        result={'id':str(uuid4()),'projectId':node['projectId'],'schemaVersion':1,'createdAt':utc_now(),'nodeId':node['id'],
            'sequence':sequence,'kind':kind,'asset':{k:asset[k] for k in ['kind','fingerprint']}|{'assetId':asset['id']},
            'operationId':command['operationId'],'jobId':None,'inputSnapshotId':None,'outputIndex':None,'sourceResultVersionId':source_result_id}
        tx.insert('resultVersions',result)
        return self.adopt(tx,command,node,result,mode='auto')

    def save_text(self,tx,command,prepared):
        p=command['payload'];node=tx.get('nodes',p['nodeId']);self.writable(node)
        if node['kind']!='text':raise Rejection('ASSET_KIND_MISMATCH','该节点不是文本节点。')
        if node['currentResultVersionId']!=p['baseResultVersionId'] or node['selectionRevision']!=p['baseSelectionRevision']:
            raise Rejection('VERSION_CONFLICT','正文已变化，草稿已保留。')
        if prepared.get('noChange'):
            if node['currentResultVersionId']:
                from ..assets.lifecycle import require_available
                result=tx.get('resultVersions',node['currentResultVersionId'])
                require_available(tx.snapshot(),result['asset']['assetId'])
            return CommandResult(location={'nodeId':node['id'],'resultVersionId':node['currentResultVersionId'],'jobId':None})
        asset=prepared['asset']
        if asset is None:raise RuntimeError('Missing prepared text publication')
        return self.register(tx,command,node,asset,'uploaded' if asset['provenance']['sourceKind']=='upload' else 'manual')

    def import_file(self,tx,command,asset):
        p=command['payload'];state=tx.snapshot();node=tx.get('nodes',p['nodeId']);self.check_import(state,node)
        spec,refs,_versions,digest=self.import_impact(state,node)
        if refs and p['incomingPolicy']!='remove_confirmed':raise Rejection('REFERENCE_IMPACT_REQUIRED','上传前请确认移除当前入边。')
        if p['incomingPolicy']=='remove_confirmed' and p['impactFingerprint']!=digest:
            raise Rejection('IMPACT_CHANGED','参考关系已变化，请重新检查。')
        if asset is None:raise RuntimeError('Missing prepared media publication')
        if asset['kind']!=node['kind']:raise Rejection('ASSET_KIND_MISMATCH','文件与节点类型不匹配。')
        if refs:
            from .references import touch_spec
            identities={r['id'] for r in refs}
            for reference in refs:tx.delete('references',reference['id'],reference['revision'])
            touch_spec(tx,spec,remove_tokens=identities)
        changed=deepcopy(node);changed['binding']['role']='material'
        return self.register(tx,command,changed,asset,'uploaded')

    def import_versions(self,command,tx):
        node=tx.get('nodes',command['payload']['nodeId'])
        return {(v['objectType'],v['id']) for v in self.import_impact(tx.snapshot(),node)[2]}

    def prepare_select(self,command,_digest):
        state=self.projects.read(command['projectId']);node=self.node(state,command['payload']['nodeId']);self.writable(node)
        result=next((r for r in state['resultVersions'] if r['id']==command['payload']['resultVersionId']),None)
        if result is None or result['nodeId']!=node['id']:raise Rejection('NOT_FOUND','该版本不属于此节点。')
        if node['kind']=='motion':
            from ..motion.service import Motions
            from ..motion.working import require_clean
            require_clean(state,node)
            return Motions(self.projects,self.publication,self.publication.nodes,self).read(node['projectId'],result)
        else:self.publication.open_content(node['projectId'],result['asset']['assetId']).close()

    def select(self,tx,command,_prepared):
        p=command['payload'];node=tx.get('nodes',p['nodeId']);self.writable(node);result=tx.get('resultVersions',p['resultVersionId'])
        if result['nodeId']!=node['id']:raise Rejection('NOT_FOUND','该版本不属于此节点。')
        from ..assets.lifecycle import require_available
        require_available(tx.snapshot(),result['asset']['assetId'])
        if node['kind']=='motion':
            from ..motion.service import require_result_available
            require_result_available(tx.snapshot(),result)
            from ..motion.working import require_clean,empty,write
            require_clean(tx.snapshot(),node)
            out=self.adopt(tx,command,node,result,mode='explicit')
            latest=tx.get('nodes',node['id'])
            doc=tx.get('editorDocuments',node['binding']['documentId'])
            write(tx,doc,empty(latest,_prepared),command['operationId'])
            return out
        return self.adopt(tx,command,node,result,mode='explicit')

    def definitions(self):
        return [CommandDefinition('node.save_text',COMMANDS+'NodeSaveTextCommand',self.save_text,node_versions,
                    self.prepare_text,self.publication.finalize),
                CommandDefinition('node.import_file',COMMANDS+'NodeImportFileCommand',self.import_file,self.import_versions,
                    self.prepare_import,self.publication.finalize),
                CommandDefinition('node.select_result',COMMANDS+'NodeSelectResultCommand',self.select,node_versions,self.prepare_select)]
