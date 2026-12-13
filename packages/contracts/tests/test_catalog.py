from copy import deepcopy
import json

import pytest

from opendirector_contracts import ContractCatalog, ContractError
from opendirector_contracts.catalog import builtin_node_definitions, data_directory, loads
from opendirector_contracts.__main__ import check_examples


def test_all_published_examples_validate_offline():
    catalog = ContractCatalog.builtin().compose_nodes(builtin_node_definitions())
    assert check_examples(catalog) == 468
    assert len(catalog.bundle()["$defs"]) > 25


@pytest.mark.parametrize("text,code", [
    ('{"x":1,"x":2}', "DUPLICATE_JSON_KEY"),
    ('{"x":NaN}', "INVALID_JSON_NUMBER"),
    ('{"x":1e400}', "INVALID_JSON_NUMBER"),
    ('{"x":9007199254740992}', "INVALID_JSON_NUMBER"),
    ('{"x":' + '9' * 400 + '}', "INVALID_JSON_NUMBER"),
    ('{"x":"\\ud800"}', "INVALID_UNICODE"),
    ('{"x":', "INVALID_JSON"),
])
def test_transport_rejects_values_that_break_interoperability(text, code):
    with pytest.raises(ContractError) as caught:
        loads(text)
    assert caught.value.code == code


def test_external_schema_resolution_is_explicit():
    catalog = ContractCatalog.builtin()
    with pytest.raises(ContractError, match="UNKNOWN_SCHEMA"):
        catalog.validate("https://invalid.example/schema", {})
    with pytest.raises(ContractError, match="DUPLICATE_SCHEMA"):
        catalog.extend(catalog.documents())


def test_unknown_fields_and_role_mismatch_still_rejected():
    catalog = ContractCatalog.builtin()
    example = json.loads((data_directory("examples") / "nodes.example.json").read_text())["valid"][0]["value"]
    for changed in [dict(example, force=True), dict(example, binding={"role": "editor", "documentId": example["id"]})]:
        with pytest.raises(ContractError, match="SCHEMA_VALIDATION_FAILED"):
            catalog.validate("urn:opendirector:contracts:v1:core#/$defs/Node", changed)


def test_date_time_and_schema_reference_formats_are_actually_asserted():
    catalog = ContractCatalog.builtin()
    with pytest.raises(ContractError, match="SCHEMA_VALIDATION_FAILED"):
        catalog.validate("urn:opendirector:contracts:v1:core#/$defs/Timestamp", "2026-99-99T00:00:00Z")
    profile = builtin_node_definitions()[0]
    profile["nodeSchemaRef"] = "invalid uri%%%"
    with pytest.raises(ContractError, match="SCHEMA_VALIDATION_FAILED"):
        catalog.validate("urn:opendirector:contracts:v1:runtime#/$defs/NodeTypeDefinition", profile)


def test_missing_format_implementation_cannot_silently_disable_constraints():
    resource = {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": "urn:opendirector:test:format",
                "$defs": {"Value": {"type": "string", "format": "unimplemented-format"}}}
    with pytest.raises(ContractError, match="CONTRACT_FORMAT_UNAVAILABLE"):
        ContractCatalog([resource])


def test_catalog_is_not_mutable_through_returned_objects():
    catalog = ContractCatalog.builtin()
    document = catalog.documents()[0]
    document.clear()
    assert catalog.documents()[0]


def test_live_reference_roles_are_explicit_without_restricting_legacy_evidence():
    catalog=ContractCatalog.builtin()
    reference=json.loads((data_directory('examples')/'complete-project.example.json').read_text())['references'][0]
    catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Reference',reference)
    reference['role']='first_frame'
    with pytest.raises(ContractError,match='SCHEMA_VALIDATION_FAILED'):
        catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Reference',reference)
    catalog.validate('urn:opendirector:contracts:v1:core#/$defs/LegacyReference',reference)
