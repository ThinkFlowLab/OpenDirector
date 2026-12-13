"""Reuse schema-definition proofs without weakening payload or context validation."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator, FormatChecker, SchemaError
from opendirector_contracts import ContractCatalog, ContractError
from opendirector_contracts import catalog as module


def document(kind='integer', identity='urn:proof-test'):
    return {'$schema': 'https://json-schema.org/draft/2020-12/schema', '$id': identity, 'type': kind}


@pytest.fixture
def proofs(monkeypatch):
    original = Draft202012Validator.check_schema
    calls = []
    def observe(cls, value):
        calls.append(deepcopy(value))
        original(value)
    monkeypatch.setattr(Draft202012Validator, 'check_schema', classmethod(observe))
    cache = module._SchemaProofCache()
    monkeypatch.setattr(module, '_SCHEMA_PROOFS', cache)
    return cache, calls


def test_unchanged_documents_share_proofs_across_composition_but_changed_content_does_not(proofs):
    _cache, calls = proofs
    source = document()
    first = ContractCatalog([source])
    first.extend([document('string', 'urn:new-proof')])
    reordered = dict(reversed(list(source.items())))
    ContractCatalog([reordered])
    assert len(calls) == 2
    changed = ContractCatalog([document('string')])
    assert len(calls) == 3
    first.validate('urn:proof-test', 1)
    changed.validate('urn:proof-test', 'new')
    with pytest.raises(ContractError):changed.validate('urn:proof-test', 1)
    for _ in range(2):
        with pytest.raises(SchemaError):ContractCatalog([document('invalid-type')])
    assert len(calls) == 5


def test_shared_definition_does_not_reuse_another_catalogs_reference_context(proofs):
    _cache, calls = proofs
    reference = {'$schema': 'https://json-schema.org/draft/2020-12/schema', '$id': 'urn:proof-reference', '$ref': 'urn:proof-target'}
    first = ContractCatalog([reference, document('integer', 'urn:proof-target')])
    second = ContractCatalog([reference, document('string', 'urn:proof-target')])
    assert len(calls) == 3
    first.validate('urn:proof-reference', 1)
    second.validate('urn:proof-reference', 'text')
    with pytest.raises(ContractError):first.validate('urn:proof-reference', 'text')
    with pytest.raises(ContractError):second.validate('urn:proof-reference', 1)
    with pytest.raises(ContractError, match='DUPLICATE_SCHEMA'):first.extend([reference])


def test_proof_hits_still_require_available_formats(proofs, monkeypatch):
    _cache, calls = proofs
    schema = dict(document('string'), format='date-time')
    first = ContractCatalog([schema])
    with pytest.raises(ContractError):first.validate('urn:proof-test', 'invalid-date')
    monkeypatch.delitem(FormatChecker.checkers, 'date-time')
    with pytest.raises(ContractError, match='CONTRACT_FORMAT_UNAVAILABLE'):ContractCatalog([schema])
    assert len(calls) == 1


def test_python_tuple_cannot_inherit_a_json_array_proof(proofs):
    _cache, calls = proofs
    ContractCatalog([document(['integer', 'string'])])
    for _ in range(2):
        with pytest.raises(SchemaError):ContractCatalog([document(('integer', 'string'))])
    assert len(calls) == 3


def test_schema_and_exported_copies_cannot_mutate_existing_proofs(proofs):
    _cache, calls = proofs
    source = document()
    first = ContractCatalog([source])
    source['type'] = 'invalid-type'
    exported = first.documents()
    exported[0]['type'] = 'invalid-type'
    for changed in [source, exported[0]]:
        with pytest.raises(SchemaError):ContractCatalog([changed])
    ContractCatalog([document()])
    assert len(calls) == 3
    first.validate('urn:proof-test', 1)


def test_concurrent_catalogs_check_once_and_reject_bad_payloads(proofs):
    _cache, calls = proofs
    def build(index):
        catalog = ContractCatalog([document()])
        if index % 2:
            with pytest.raises(ContractError):catalog.validate('urn:proof-test', 'not an integer')
        else:catalog.validate('urn:proof-test', index)
    with ThreadPoolExecutor(max_workers=8) as pool:list(pool.map(build, range(32)))
    assert len(calls) == 1


def test_eviction_and_oversized_documents_are_checked_again(proofs, monkeypatch):
    _cache, calls = proofs
    cache = module._SchemaProofCache(max_entries=2, max_bytes=1024)
    monkeypatch.setattr(module, '_SCHEMA_PROOFS', cache)
    for identity in ['urn:one', 'urn:two', 'urn:three', 'urn:one']:
        ContractCatalog([document(identity=identity)])
    assert len(calls) == 4 and len(cache.values) == 2 and cache.bytes <= 1024
    large = dict(document(), description='x' * 1200)
    for _ in range(2):ContractCatalog([large])
    assert len(calls) == 6 and len(cache.values) == 2
    small_budget = module._SchemaProofCache(max_bytes=200)
    monkeypatch.setattr(module, '_SCHEMA_PROOFS', small_budget)
    for index in range(20):ContractCatalog([document(identity='urn:budget:' + str(index))])
    assert small_budget.bytes <= 200 and len(small_budget.values) < 20


def test_replaced_checker_cannot_inherit_old_proofs(proofs, monkeypatch):
    ContractCatalog([document()])
    def unavailable(cls, value):raise RuntimeError('new validation context')
    monkeypatch.setattr(Draft202012Validator, 'check_schema', classmethod(unavailable))
    with pytest.raises(RuntimeError, match='new validation context'):ContractCatalog([document()])
