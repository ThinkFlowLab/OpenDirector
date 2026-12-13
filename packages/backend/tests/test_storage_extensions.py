from copy import deepcopy
import sqlite3
from uuid import uuid4

import pytest

from opendirector_contracts import ContractCatalog, ContractError
from opendirector_contracts.catalog import CORE_ID, builtin_node_definitions, data_directory, loads
from opendirector_backend.composition import create_storage_registry
from opendirector_backend.infrastructure.files.projects import LinuxProjectFiles
from opendirector_backend.infrastructure.project_store import SQLiteProjectStore
from opendirector_backend.modules.canvas.types import NodeTypeRegistry
from opendirector_backend.modules.projects.records import RecordAdapter, Dependency


def qualify(schema, identity):
    if isinstance(schema, dict):
        if schema.get('$ref', '').startswith('#'):
            schema['$ref'] = identity + schema['$ref']
        for value in schema.values(): qualify(value, identity)
    if isinstance(schema, list):
        for value in schema: qualify(value, identity)
    return schema


def test_new_collection_new_node_and_new_document_use_existing_repository(tmp_path):
    catalog = ContractCatalog.builtin()
    project_uri = 'urn:opendirector:contracts:v1:project'
    extension_uri = 'urn:opendirector:test:extension'
    node = qualify(catalog.schema(CORE_ID + '#/$defs/TimelineNode'), CORE_ID)
    node['properties']['kind'] = {'const': 'test.director'}
    document = qualify(deepcopy(catalog.schema(project_uri + '#/$defs/EditorDocument')['oneOf'][0]), project_uri)
    history = qualify(deepcopy(catalog.schema(project_uri + '#/$defs/DocumentVersion')['oneOf'][0]), project_uri)
    for variant in [document, history]:
        variant['properties']['kind'] = {'const': 'test.scene'}
        variant['properties']['data'] = {'type': 'object', 'properties': {'sceneTitle': {'type': 'string'}},
                                         'required': ['sceneTitle'], 'additionalProperties': False}
    annotation = {'type': 'object', 'properties': {
        'id': {'$ref': CORE_ID + '#/$defs/Id'}, 'projectId': {'$ref': CORE_ID + '#/$defs/Id'},
        'schemaVersion': {'const': 1}, 'revision': {'$ref': CORE_ID + '#/$defs/Revision'},
        'createdAt': {'$ref': CORE_ID + '#/$defs/Timestamp'}, 'updatedAt': {'$ref': CORE_ID + '#/$defs/Timestamp'},
        'nodeId': {'$ref': CORE_ID + '#/$defs/Id'}, 'label': {'type': 'string'}},
        'required': ['id', 'projectId', 'schemaVersion', 'revision', 'createdAt', 'updatedAt', 'nodeId', 'label'],
        'additionalProperties': False}
    extension = {'$schema': 'https://json-schema.org/draft/2020-12/schema', '$id': extension_uri,
                 '$defs': {'Node': node, 'Document': document, 'History': history, 'Annotation': annotation}}
    catalog = catalog.extend([extension]).extend_union(project_uri + '#/$defs/EditorDocument', [extension_uri + '#/$defs/Document'])
    catalog = catalog.extend_union(project_uri + '#/$defs/DocumentVersion', [extension_uri + '#/$defs/History'])
    profile = {'kind': 'test.director', 'displayName': '测试导演台', 'nodeSchemaRef': extension_uri + '#/$defs/Node',
               'allowedBindings': ['editor'], 'primaryDocumentKinds': ['test.scene'], 'resultKinds': ['video'],
               'capabilityKeys': ['node.move']}
    types = NodeTypeRegistry(catalog, [*builtin_node_definitions(), profile])
    definition = {'collection': 'annotations', 'recordType': 'annotation', 'schemaRef': extension_uri + '#/$defs/Annotation',
                  'storageVersion': 1, 'mutable': True, 'immutableFields': ['nodeId'], 'monotonicFields': []}
    registry = create_storage_registry(types, extra_documents={'test.scene': RecordAdapter()},
        extra_definitions=[definition], extra_adapters={'annotations': RecordAdapter(
            lambda record, _view: [Dependency('nodes', record['nodeId'], 'nodeId')])})
    baseline = create_storage_registry(NodeTypeRegistry(ContractCatalog.builtin(), builtin_node_definitions()))
    original = SQLiteProjectStore(tmp_path / 'projects', baseline, LinuxProjectFiles())
    extended = SQLiteProjectStore(original.root, registry, original.files)
    fixture = loads((data_directory('examples') / 'complete-project.example.json').read_bytes())
    original.create(fixture['project'])
    identity = fixture['project']['id']
    assert extended.inspect(identity)['annotations'] == []  # New empty collection requires no destructive rewrite.
    assert original.inspect(identity)['nodes'] == []
    director = deepcopy(next(n for n in fixture['nodes'] if n['kind'] == 'timeline'))
    document_id = str(uuid4())
    director.update(kind='test.director', currentResultVersionId=None,
                    binding={'role': 'editor', 'documentId': document_id})
    record = deepcopy(fixture['editorDocuments'][0])
    record.update(id=document_id, kind='test.scene', ownerNodeId=director['id'], data={'sceneTitle': '第一幕'})
    note = {key: record[key] for key in ['projectId', 'schemaVersion', 'revision', 'createdAt', 'updatedAt']}
    note.update(id=str(uuid4()), nodeId=director['id'], label='镜头备注')
    session = extended.open(identity)
    with session.transaction() as tx:
        tx.insert('annotations', note)
        tx.insert('editorDocuments', record)
        tx.insert('nodes', director)
    session.close()
    state = extended.inspect(identity)
    assert state['annotations'] == [note] and state['nodes'] == [director]
    assert state['editorDocuments'] == [record]
    from opendirector_backend.modules.projects.service import ProjectService
    from opendirector_backend.modules.projects.queries import ProjectQueries
    queries = ProjectQueries(ProjectService(extended), None)
    projected = queries.execute({'contractVersion': 1, 'projectId': identity,
                                  'query': 'project.snapshot', 'payload': {}})['state']
    assert projected['nodes'] == [director] and projected['annotations'] == [note]
    from opendirector_backend.modules.canvas.editors import DocumentEditor,DocumentEditorRegistry
    queries.editors=DocumentEditorRegistry([DocumentEditor('test.director','test.scene','test.scene.edit')])
    def editor_query(name,payload):
        return queries.execute({'contractVersion':1,'projectId':identity,'query':name,'payload':payload})
    context=editor_query('node.editor_context',{'nodeId':director['id']})
    assert context['state']=='bound' and context['primaryDocumentId']==record['id']
    assert context['documents'][0]['editor']['operationKey']=='test.scene.edit'
    detail=editor_query('document.get',{'nodeId':director['id'],'documentId':record['id'],'revision':record['revision']})
    assert detail['document']==record and not detail['context']['editable']
    assert extended.inspect(identity)==state
    with sqlite3.connect(extended._database(identity)) as connection:
        assert connection.execute('PRAGMA user_version').fetchone()[0] == extended.target_version
        assert connection.execute('SELECT name FROM collection_manifest WHERE name=?', ('annotations',)).fetchone()
    bytes_before = original._database(identity).read_bytes()
    with pytest.raises(ContractError): original.open(identity)
    assert original._database(identity).read_bytes() == bytes_before
    reopened = extended.open(identity)
    assert reopened.usages('nodes', director['id'])
    updated = deepcopy(note)
    updated.update(label='修改备注', revision=note['revision'] + 1)
    with reopened.transaction() as tx:
        tx.update('annotations', updated, note['revision'])
    reopened.close()
    assert extended.inspect(identity)['annotations'] == [updated]
