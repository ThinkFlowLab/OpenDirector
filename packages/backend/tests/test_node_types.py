from copy import deepcopy
import json

import pytest

from opendirector_contracts import ContractCatalog, ContractError
from opendirector_contracts.catalog import CORE_ID, builtin_node_definitions, data_directory
from opendirector_backend.modules.canvas.types import NodeTypeRegistry
from opendirector_backend.capabilities import CapabilityCatalog


def test_additional_type_composes_without_changing_shared_dispatch():
    catalog = ContractCatalog.builtin()
    schema = catalog.schema(CORE_ID + "#/$defs/TimelineNode")
    schema["properties"]["kind"] = {"const": "test.director"}
    def qualify_shared_references(value):
        if isinstance(value, dict):
            if isinstance(value.get("$ref"), str) and value["$ref"].startswith("#"):
                value["$ref"] = CORE_ID + value["$ref"]
            for child in value.values():
                qualify_shared_references(child)
        elif isinstance(value, list):
            for child in value:
                qualify_shared_references(child)
    qualify_shared_references(schema)
    extension = {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": "urn:opendirector:test:director",
                 "$defs": {"DirectorNode": schema}}
    profile = {"kind": "test.director", "displayName": "测试导演台", "nodeSchemaRef": extension["$id"] + "#/$defs/DirectorNode",
               "allowedBindings": ["editor"], "primaryDocumentKinds": ["test.scene"], "resultKinds": ["video"],
               "capabilityKeys": ["node.move", "reference.add"]}
    registry = NodeTypeRegistry(catalog.extend([extension]), [*builtin_node_definitions(), profile])
    assert len(registry.definitions()) == len(builtin_node_definitions()) + 1
    sample = json.loads((data_directory("examples") / "nodes.example.json").read_text())["valid"][-1]["value"]
    sample["kind"] = "test.director"
    registry.validate_node(sample)
    from opendirector_backend.modules.canvas.references import connection_issue
    from opendirector_backend.modules.canvas.reference_queries import candidates
    assert registry.get('test.director')['referenceTargets'] == ['text','image','video','audio','motion']
    assert connection_issue(registry, 'image', 'test.director') == 'REFERENCE_TYPE_NOT_ALLOWED'
    assert connection_issue(registry, 'test.director', 'image') is None
    projected = candidates({'nodes': [sample], 'generationSpecs': [], 'references': []},
                           {'anchorNodeId': sample['id'], 'direction': 'downstream'}, registry)
    assert next(row for row in projected['typeCandidates'] if row['kind'] == 'image')['allowed']
    registry.catalog.validate('urn:opendirector:contracts:v1:commands#/$defs/NodeCreateConnectedCommand', {
        'contractVersion': 1, 'projectId': sample['projectId'], 'operationId': sample['id'],
        'command': 'node.create_connected', 'expectedVersions': [],
        'payload': {'anchorNodeId': sample['id'], 'direction': 'downstream', 'kind': 'test.director',
                    'title': '扩展类型', 'position': {'x': 0, 'y': 0}}})
    with pytest.raises(ContractError):
        catalog.validate(CORE_ID + "#/$defs/Node", sample)
    assert "test.director" in registry.catalog.schema(CORE_ID + "#/$defs/NodeKind")["enum"]
    registry.catalog.validate('urn:opendirector:contracts:v1:canvas#/$defs/SearchQuery',{
        'contractVersion':1,'projectId':sample['projectId'],'query':'node.search','payload':{'kind':'test.director'}})
    registry.catalog.validate('urn:opendirector:contracts:v1:canvas#/$defs/SearchResponse',{
        'contractVersion':1,'projectId':sample['projectId'],'changeCursor':0,'items':[{'node':sample,'asset':None}],
        'counts':{'test.director':1},'total':1,'nextAfter':None})
    assert any(n["definition"]["kind"] == "test.director" for n in CapabilityCatalog(registry).describe()["nodeTypes"])
    snapshot = json.loads((data_directory("examples") / "complete-project.example.json").read_text())["inputSnapshots"][0]
    snapshot["targetNode"]["kind"] = "test.director"
    registry.catalog.validate("urn:opendirector:contracts:v1:project#/$defs/InputSnapshot", snapshot)


def test_registry_rejects_duplicates_mismatched_schema_and_unknown_type():
    catalog = ContractCatalog.builtin()
    profiles = builtin_node_definitions()
    with pytest.raises(ContractError, match="INVALID_NODE_TYPES"):
        NodeTypeRegistry(catalog, [*profiles, profiles[0]])
    incorrect = deepcopy(profiles)
    incorrect[0]["nodeSchemaRef"] = CORE_ID + "#/$defs/TimelineNode"
    with pytest.raises(ContractError, match="NODE_TYPE_SCHEMA_MISMATCH"):
        NodeTypeRegistry(catalog, incorrect)
    with pytest.raises(ContractError, match="UNSUPPORTED_NODE_TYPE"):
        NodeTypeRegistry(catalog, profiles).get("missing.type")


def test_registered_nodes_are_not_misrepresented_as_available():
    registry = NodeTypeRegistry(ContractCatalog.builtin(), builtin_node_definitions())
    catalog = CapabilityCatalog(registry)
    description = catalog.describe()
    assert all(not node["availability"]["available"] for node in description["nodeTypes"])
    assert next(c for c in description["capabilities"] if c["key"] == "capabilities.list")["availability"]["available"]
    with pytest.raises(ContractError, match="CAPABILITY_UNAVAILABLE"):
        catalog.require_available("node.create")


def test_reference_projection_is_derived_and_new_generation_types_join_without_pair_lists():
    catalog=ContractCatalog.builtin()
    profiles=builtin_node_definitions()
    assert all('referenceTargets' not in profile for profile in profiles)
    schema=catalog.schema(CORE_ID+'#/$defs/TextNode')
    schema['properties']['kind']={'const':'test.note'}
    def qualify(value):
        if isinstance(value,dict):
            if isinstance(value.get('$ref'),str) and value['$ref'].startswith('#'):value['$ref']=CORE_ID+value['$ref']
            for child in value.values():qualify(child)
        elif isinstance(value,list):
            for child in value:qualify(child)
    qualify(schema)
    uri='urn:opendirector:test:note'
    profile={**deepcopy(profiles[0]),'kind':'test.note','nodeSchemaRef':uri+'#/$defs/Node'}
    registry=NodeTypeRegistry(catalog.extend([{'$schema':'https://json-schema.org/draft/2020-12/schema',
        '$id':uri,'$defs':{'Node':schema}}]),[*profiles,profile])
    expected=['text','image','video','audio','motion','test.note']
    for kind in expected:
        assert registry.get(kind)['referenceTargets']==expected+(['timeline'] if kind in ['text','image','video','audio','motion'] else [])
    assert 'referenceTargets' not in registry.get('timeline')
    assert 'referenceTargets' not in registry.get('subject')
    projection=registry.get('image');projection['referenceTargets'].clear()
    assert registry.get('image')['referenceTargets']==[*expected,'timeline']
