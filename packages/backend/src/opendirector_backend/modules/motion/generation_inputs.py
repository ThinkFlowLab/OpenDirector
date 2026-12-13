"""Immutable authoring bases and logical motion-to-text projection for all hosts."""
from copy import deepcopy
import json

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from ...kernel.commands import Rejection
from ..assets.lifecycle import require_available
from .generation_contract import configuration
from .program import compile_program
from .working import require_clean


def transport_kind(kind):
    return 'text' if kind=='motion' else kind


def model_rows(rows):
    """Dependency bytes belong to the frozen renderer, not extra media prompts."""
    return [row for row in rows if row['role']!='motion.resource']


def text_projection(raw,*,author=False):
    bundle=loads(raw);compile_program(bundle)
    if author:
        from .author_document import project_author
        return '当前动效内容（由当前规范化分镜投影，保留用户实际编辑；不是旧模型响应或视频）：\n'+json.dumps(project_author(bundle),ensure_ascii=False,separators=(',',':'))
    return '动效分镜参考（受控 JavaScript、场景与固定资源，不是视频）：\n'+json.dumps(bundle,ensure_ascii=False,separators=(',',':'))


def validate_text_content(config,rows):
    from ..models.media_inputs import validate_content
    projected=[]
    for row in model_rows(rows):
        if row['asset']['kind']=='motion':
            row=deepcopy(row);row['asset']['kind']='text'
            row['metadata']={'mimeType':'text/plain','sizeBytes':row['metadata']['sizeBytes']}
        projected.append(row)
    validate_content(config,projected)


class MotionGenerationInputs:
    def __init__(self,font,model_config=None,library_bindings=None):
        self.font,self.model_config,self.library_bindings=font,model_config,library_bindings

    def freeze(self,state,basis):
        """Pure record projection plus application-font identity, before durable admission."""
        node=basis['node'];assets={a['id']:a for a in state['assets']}
        results={r['id']:r for r in state['resultVersions']};rows=basis['inputs']
        if self.library_bindings and node['kind']=='motion':
            library_rows=self.library_bindings.rows(state,basis['spec']['promptParts'],basis.get('acceptedLibraryInputs',()))
            if library_rows and len(rows)+len(library_rows)>64:
                raise Rejection('REFERENCE_LIMIT','单次最多引用64个节点或动效库项。')
            for row in library_rows:
                row['order']=len(rows);rows.append(row)
        resources={};base=None
        def row_for(ref,source,role,rid=None,trace=None):
            require_available(state,ref['assetId']);asset=assets.get(ref['assetId'])
            if asset is None or asset['kind']!=ref['kind'] or asset['fingerprint']!=ref['fingerprint']:
                raise Rejection('INPUT_CHANGED','动效固定资源身份已变化。')
            return {'referenceId':None,'role':role,'order':len(rows),'subjectSlot':None,
                    'asset':deepcopy(ref),'metadata':deepcopy(asset['metadata']),
                    'sourceTrace':deepcopy(trace) if trace is not None else {'nodeId':source['id'],'kind':source['kind'],'title':source['title'],
                                   'revision':source['revision'],'resultVersionId':rid}}
        if node['kind']=='motion':
            require_clean(state,node)
            result=results.get(node['currentResultVersionId'])
            if result:
                if result['asset']['kind']!='motion':raise Rejection('MOTION_GENERATION_BASELINE','创作基础不是动效分镜。')
                base={'resultVersionId':result['id'],'asset':deepcopy(result['asset'])}
                # Preserve explicit self-reference tokens, but do not duplicate its fixed bytes.
                if not any(r['asset']==result['asset'] and r['sourceTrace']['nodeId']==node['id']
                           and r['sourceTrace']['resultVersionId']==result['id'] for r in rows):
                    rows.append(row_for(result['asset'],node,'motion.base',result['id']))
        nodes={n['id']:n for n in state['nodes']}
        for row in list(rows):
            if node['kind']=='motion' and row['asset']['kind']=='image':resources[row['asset']['assetId']]=row['asset']
            if row['asset']['kind']!='motion':continue
            for ref in row['metadata']['dependencies']:
                if ref['kind']!='image':raise Rejection('MOTION_GENERATION_RESOURCE_KIND','当前二维分镜不接受此资源类型。')
                old=resources.get(ref['assetId'])
                if old is not None and old!=ref:raise Rejection('INPUT_CHANGED','同一动效资源的固定身份不一致。')
                resources[ref['assetId']]=deepcopy(ref)
                if not any(r['asset']==ref for r in rows):
                    trace=row['sourceTrace']
                    rows.append(row_for(ref,None if 'library' in trace else nodes[trace['nodeId']],'motion.resource',
                                        trace=trace if 'library' in trace else None))
        if node['kind']=='motion':
            doc=next(d for d in state['editorDocuments'] if d['id']==node['binding']['documentId'])
            basis['motionGeneration']=configuration(basis['spec']['parameters'],
                working_document={'id':doc['id'],'revision':doc['revision']},base=base,
                font_fingerprint=self.font.fingerprint(),resources=resources.values(),
                model=self.model_config(basis['spec']['modelBinding']['modelConfigId']) if self.model_config else None)
        return basis
