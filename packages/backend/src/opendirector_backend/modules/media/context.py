"""Read current formal media without creating documents or edit sessions."""
from opendirector_contracts import ContractError
from .operations import duration

def edit_context(state,node_id,publication,available):
    node=next((n for n in state['nodes'] if n['id']==node_id),None)
    if node is None:raise ContractError('NOT_FOUND','节点不存在。')
    result=next((r for r in state['resultVersions'] if r['id']==node['currentResultVersionId']),None)
    asset=next((a for a in state['assets'] if result and a['id']==result['asset']['assetId']),None)
    reason=None
    if node['locked']:reason='NODE_LOCKED'
    elif node['kind'] not in ('image','video','audio'):reason='EDIT_SOURCE_KIND'
    elif node['binding']['role'] not in ('material','generation') or not asset:reason='INPUT_NOT_READY'
    elif publication:
        try:
            source=publication.open_content(node['projectId'],asset['id'])
            source.close()
        except ContractError as error:reason=error.code
    keys={'image':['image.transform'],'video':['media.trim','video.extract_frames'],'audio':['media.trim']}.get(node['kind'],[])
    operations=[]
    for key in keys:
        issue=reason
        if issue is None and key=='media.trim' and duration(asset['metadata'])<1:issue='EDIT_TOO_SHORT'
        if issue is None and 'media.edit' not in available:issue='not_implemented'
        operations.append({'key':key,'available':issue is None,'reason':issue})
    return {'nodeId':node_id,'node':node,'asset':asset,'sourceResultVersionId':node['currentResultVersionId'],
            'selectionRevision':node['selectionRevision'],'expectedVersions':[{'objectType':'node','id':node_id,'revision':node['revision']}],
            'operations':operations}
