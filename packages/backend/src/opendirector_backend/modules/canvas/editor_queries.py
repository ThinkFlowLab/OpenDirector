"""Owned-document projections; never create a document to satisfy a read."""
from opendirector_contracts import ContractError
from .editors import builtin_document_editors


def execute(state, payload, commands, editors, kind, node_operations):
    node=next((n for n in state['nodes'] if n['id']==payload['nodeId']),None)
    if node is None:raise ContractError('NOT_FOUND','节点不存在于该工程。')
    available=commands.available_commands() if commands else set()
    editors=editors or builtin_document_editors()
    documents=sorted((d for d in state['editorDocuments'] if d['ownerNodeId']==node['id']),
                     key=lambda d:(d['id']!=node['binding'].get('documentId'),d['createdAt'],d['id']))
    if kind=='document.get':
        document=next((d for d in documents if d['id']==payload['documentId'] and d['projectId']==node['projectId']),None)
        if document is None:raise ContractError('NOT_FOUND','文档不属于指定节点。')
        if payload.get('revision') is not None and payload['revision']!=document['revision']:
            raise ContractError('VERSION_CONFLICT','文档已变化，请重新读取。')
        return {'nodeId':node['id'],'nodeRevision':node['revision'],'documentId':document['id'],'document':document,
                'context':editors.context(node,document,available)}
    if payload.get('changeCursor') is not None and payload['changeCursor']!=state['changeCursor']:
        raise ContractError('SNAPSHOT_CHANGED','编辑上下文已变化，请重新读取。')
    return {'nodeId':node['id'],'node':node,'state':'bound' if documents else 'not_bound',
            'primaryDocumentId':node['binding'].get('documentId'),
            'documents':[editors.context(node,d,available) for d in documents],
            'operations':[*node_operations,{'key':'document.get','available':bool(documents),'reason':None if documents else 'document_not_bound'}]}
