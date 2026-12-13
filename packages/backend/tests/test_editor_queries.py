from copy import deepcopy
from uuid import uuid4

import pytest
from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.modules.canvas.editors import DocumentEditor,DocumentEditorRegistry
from .test_node_content import create,request,text_request,version
from .test_references import seed_history,query


@pytest.fixture
def runtime():
    value=create_runtime()
    yield value
    value.archives.close();value.processes.shutdown();value.projects.close_all()


@pytest.mark.parametrize('kind',['text','image','video','audio'])
def test_unbound_context_is_readonly_without_manufacturing_documents(runtime,kind):
    r=runtime;pid,n=create(r,kind)
    before=r.projects.read(pid);r.projects.close(pid)
    context=query(r,pid,'node.editor_context',{'nodeId':n['id']})
    assert context['state']=='not_bound' and context['documents']==[] and context['primaryDocumentId'] is None
    assert context['node']==n and pid not in r.projects.open_ids()
    assert next(o for o in context['operations'] if o['key']=='document.get')['reason']=='document_not_bound'
    assert r.projects.read(pid)==before
    if kind=='text':
        assert r.commands.submit(text_request(pid,n,'正式正文'))['outcome']=='applied'
        context=query(r,pid,'node.editor_context',{'nodeId':n['id']})
        assert context['documents']==[] and context['node']['currentResultVersionId']
    with pytest.raises(ContractError,match='NOT_FOUND'):
        query(r,pid,'document.get',{'nodeId':n['id'],'documentId':str(uuid4())})


def test_owned_documents_revision_scope_capabilities_and_reopen(runtime):
    r=runtime;pid,_=seed_history(r);before=r.projects.read(pid)
    assert before['editorDocuments']
    for document in before['editorDocuments']:
        nid=document['ownerNodeId'];payload={'nodeId':nid,'documentId':document['id'],'revision':document['revision']}
        context=query(r,pid,'node.editor_context',{'nodeId':nid,'changeCursor':before['changeCursor']})
        info=next(d for d in context['documents'] if d['documentId']==document['id'])
        result=query(r,pid,'document.get',payload)
        assert result['document']==document and result['context']==info
        if document['kind'] in {'timeline','subtitle'}:
            assert info['editable'] and info['editingReason'] is None
            assert info['editor']['saveCommand']=='timeline.edit'
            assert info['editor']['executeCommand']==('timeline.render' if document['kind']=='timeline' else None)
        else:
            assert not info['editable'] and info['editingReason']=='not_implemented'
            assert info['operations']==[{'key':'document.get','available':True,'reason':None}]
            assert info['editor'] is not None and not info['editor']['availability']['available']
            assert info['editor']['saveCommand'] is None and info['editor']['executeCommand'] is None
        other=next(n['id'] for n in before['nodes'] if n['id']!=nid)
        for wrong in [{**payload,'nodeId':other},{**payload,'documentId':str(uuid4())}]:
            with pytest.raises(ContractError,match='NOT_FOUND'):query(r,pid,'document.get',wrong)
        with pytest.raises(ContractError,match='VERSION_CONFLICT'):
            query(r,pid,'document.get',{**payload,'revision':document['revision']+1})
        with pytest.raises(ContractError,match='SNAPSHOT_CHANGED'):
            query(r,pid,'node.editor_context',{'nodeId':nid,'changeCursor':before['changeCursor']+1})
        r.projects.close(pid)
        assert query(r,pid,'document.get',payload)==result and pid not in r.projects.open_ids()
    other_project=r.projects.create('其他工程')['id']
    with pytest.raises(ContractError,match='NOT_FOUND'):
        query(r,other_project,'document.get',payload)
    assert r.projects.read(pid)==before
    catalog=r.capabilities.describe()
    assert all(item['availability']['available']==(item['nodeKind'] in {'timeline','motion'}) for item in catalog['documentEditors'])
    assert {'node.editor_context','document.get'} <= {item['key'] for item in catalog['capabilities'] if item['availability']['available']}
    assert 'document.save' not in r.commands.available_commands()


def test_unknown_node_extra_fields_and_generic_document_writes_are_rejected(runtime):
    r=runtime;pid,n=create(r);before=r.projects.read(pid)
    with pytest.raises(ContractError,match='NOT_FOUND'):
        query(r,pid,'node.editor_context',{'nodeId':str(uuid4())})
    with pytest.raises(ContractError,match='SCHEMA_VALIDATION_FAILED'):
        query(r,pid,'node.editor_context',{'nodeId':n['id'],'create':True})
    with pytest.raises(ContractError,match='CAPABILITY_UNAVAILABLE'):
        r.commands.submit(request(pid,'document.save',{'documentId':str(uuid4()),'data':{}},[version(n)]))
    assert r.projects.read(pid)==before


def test_extension_declaration_requires_delivered_command_and_honors_lock():
    definition=DocumentEditor('test.director','test.scene','test.scene.edit',save_command='test.scene.save')
    registry=DocumentEditorRegistry([definition])
    node={'kind':'test.director','locked':False,'binding':{'documentId':'test-document'}}
    document={'id':'test-document','kind':'test.scene','revision':3,'data':{'sceneTitle':'第一幕'}}
    before=deepcopy(document)
    assert not registry.context(node,document)['editable']
    ready=registry.context(node,document,{'test.scene.save'})
    assert ready['editable'] and ready['primary'] and ready['editor']['availability']['available']
    assert ready['operations'][-1]=={'key':'test.scene.save','available':True,'reason':None}
    node['locked']=True
    locked=registry.context(node,document,{'test.scene.save'})
    assert not locked['editable'] and locked['editingReason']=='node_locked'
    assert locked['operations'][-1]['reason']=='node_locked'
    assert locked['operations'][0]['available']
    document['data']['operationKey']='test.unregistered'
    assert registry.context(node,document,{'test.scene.save'})['editor'] is None
    assert before['data']=={'sceneTitle':'第一幕'}
    with pytest.raises(ContractError,match='INVALID_EDITOR_REGISTRY'):
        DocumentEditorRegistry([definition,definition])
