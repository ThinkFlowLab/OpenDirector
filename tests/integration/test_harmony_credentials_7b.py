"""ASSET-protected model settings retain the original public model semantics."""
import asyncio
from contextlib import contextmanager
import json
from uuid import uuid4

import pytest
from opendirector_backend.infrastructure.model_settings import ModelSettingsStore
from opendirector_contracts import ContractError
from opendirector_local.harmony_credentials import ALIAS, FORMAT, HarmonyModelSettingsStore
from opendirector_local.harmony_asset import unavailable
from opendirector_local.harmony_workbench import create_workbench_runtime
from tests.fixtures.harmony.credentials import MemoryVault
from packages.backend.tests import test_models as original


@pytest.fixture
def runtime(tmp_path):
    (tmp_path/'files').mkdir(); (tmp_path/'cache').mkdir()
    vault = MemoryVault()
    r = create_workbench_runtime(tmp_path/'files', tmp_path/'cache', media_bundle=tmp_path/'media', credential_vault=vault)
    try:
        yield r, vault
    finally:
        r.archives.close(); r.processes.shutdown(); r.projects.close_all()


def raw(store):
    import sqlite3
    with sqlite3.connect(store.path) as connection:
        row = connection.execute('SELECT value FROM settings WHERE id=1').fetchone()
    return json.loads(row[0]) if row else None


def test_shared_models_keep_ids_defaults_copy_on_edit_replay_and_clear(runtime):
    r, vault = runtime
    first = original.save(r)['catalog']; a = first['models'][0]
    second = original.save(r, original.config(modelName='second'))['catalog']; b = second['models'][1]
    assert a['connectionId'] == b['connectionId'] and second['defaultModelIds']['text'] == a['id']
    change = dict(contractVersion=1, action='save', operationId=str(uuid4()), expectedRevision=second['revision'],
                  config=original.config(id=a['id'], apiKey='replacement-isolated-secret'), testToken=None)
    receipt = asyncio.run(r.models.action(change))
    assert asyncio.run(r.models.action(change)) == receipt
    assert original.action(r, 'operation', operationId=change['operationId'])['receipt'] == receipt
    assert r.models.config(b['id'])['apiKey'] == 'private-test-key'
    assert r.models.config(a['id'])['apiKey'] == 'replacement-isolated-secret'
    assert vault.creates == 1 and len(vault.key) == 32
    body = r.models.store.path.read_bytes()
    for secret in [b'private-test-key', b'replacement-isolated-secret']:
        assert secret not in body and secret.decode() not in json.dumps(receipt)
    assert all(item['credentialStorage'] == FORMAT and 'apiKey' not in item for item in raw(r.models.store)['connections'])
    cleared = original.save(r, original.config(id=a['id'], keyAction='clear', apiKey=''))['catalog']
    assert not next(m for m in cleared['models'] if m['id'] == a['id'])['hasKey']
    deleted = original.action(r, 'delete', id=b['id'], operationId=str(uuid4()), expectedRevision=cleared['revision'])['catalog']
    assert len(deleted['models']) == 1 and r.models.config(a['id'])['apiKey'] == ''
    assert all(not item.get('encryptedApiKey') for item in raw(r.models.store)['connections'])


def test_plaintext_upgrade_keeps_public_receipts_revision_and_all_four_kinds(runtime):
    r, vault = runtime
    legacy = ModelSettingsStore(r.models.store.path); secure = r.models.store; r.models.store = legacy
    receipts = []
    for kind, provider, name in [('text','deepseek','chat'), ('image','minimax','MiniMax-H3-Image'),
                                 ('video','minimax','MiniMax-H3'), ('audio','minimax','speech-2.8-hd')]:
        receipts.append(original.save(r, original.config(provider, kind=kind, modelName=name)))
    before = r.models.listing(); keys = {m['id']:r.models.config(m['id']) for m in before['models']}
    assert b'private-test-key' in legacy.path.read_bytes()
    r.models.store = secure
    assert r.models.listing() == before
    assert {m['id']:r.models.config(m['id']) for m in before['models']} == keys
    for receipt in receipts:
        assert original.action(r, 'operation', operationId=receipt['operationId'])['receipt'] == receipt
    assert b'private-test-key' not in secure.path.read_bytes() and vault.creates == 1
    fresh = HarmonyModelSettingsStore(secure.path, vault=vault)
    with fresh.transaction() as tx:
        assert {c['apiKey'] for c in fresh.state(tx)['connections']} == {'private-test-key'}


def test_original_maximum_length_key_is_not_reduced_to_asset_blob_limit(runtime):
    r, vault = runtime
    secret = 'a' * 8192
    model = original.save(r, original.config(apiKey=secret))['catalog']['models'][0]
    assert r.models.config(model['id'])['apiKey'] == secret
    assert len(vault.key) == 32 and secret.encode() not in r.models.store.path.read_bytes()


def test_unavailable_vault_does_not_replace_or_clear_existing_plaintext(runtime):
    r, vault = runtime
    secure = r.models.store; r.models.store = ModelSettingsStore(secure.path)
    before = original.save(r)['catalog']; state = raw(r.models.store)
    r.models.store = secure; vault.available = False
    with pytest.raises(ContractError, match='MODEL_CREDENTIAL_STORE_UNAVAILABLE') as failure:
        r.models.listing()
    assert 'private-test-key' not in str(failure.value) and raw(secure) == state
    vault.available = True
    assert r.models.listing() == before


def test_rollback_after_vault_write_preserves_old_state_and_reuses_verified_key(runtime):
    r, vault = runtime
    secure = r.models.store; r.models.store = ModelSettingsStore(secure.path)
    before = original.save(r)['catalog']; old = raw(secure); r.models.store = secure
    with pytest.raises(RuntimeError, match='interrupted'):
        with secure.transaction() as tx:
            secure.state(tx)
            assert vault.key is not None
            raise RuntimeError('interrupted after migration before SQLite commit')
    assert raw(secure) == old and vault.creates == 1
    assert r.models.listing() == before and vault.creates == 1
    assert b'private-test-key' not in secure.path.read_bytes()


def test_missing_master_key_for_ciphertext_fails_without_generating_another_key(runtime):
    r, vault = runtime
    before = original.save(r)['catalog']; stored = raw(r.models.store); key = vault.key
    vault.key = None
    with pytest.raises(ContractError, match='MODEL_CREDENTIAL_STORE_UNAVAILABLE'):
        r.models.config(before['models'][0]['id'])
    assert vault.creates == 1 and raw(r.models.store) == stored
    vault.key = key
    assert r.models.listing() == before


@pytest.mark.parametrize('field', ['encryptedApiKey', 'url', 'id', 'providerId', 'credentialStorage'])
def test_tampering_is_rejected_without_disclosing_or_rewriting_secrets(runtime, field):
    r, vault = runtime
    original.save(r); state = raw(r.models.store)
    state['connections'][0][field] = 'tampered'
    with r.models.store.transaction() as tx:
        tx.execute('UPDATE settings SET value=? WHERE id=1', (json.dumps(state),))
    with pytest.raises(ContractError, match='MODEL_CREDENTIAL_STORE_CORRUPT') as failure:
        r.models.listing()
    assert 'private-test-key' not in str(failure.value) and raw(r.models.store) == state


def test_vault_access_is_rechecked_after_unlock_and_receipts_are_not_replayed(runtime):
    r, vault = runtime
    receipt = original.save(r); state = raw(r.models.store)
    vault.available = False
    with pytest.raises(ContractError, match='MODEL_CREDENTIAL_STORE_UNAVAILABLE'):
        original.action(r, 'operation', operationId=receipt['operationId'])
    assert raw(r.models.store) == state
    vault.available = True
    assert original.action(r, 'operation', operationId=receipt['operationId'])['receipt'] == receipt
    assert r.models.listing() == receipt['catalog']


def test_existing_ciphertext_is_read_after_actual_composition_reconstruction(runtime, tmp_path):
    r, vault = runtime
    before = original.save(r)['catalog']
    fresh = create_workbench_runtime(tmp_path/'files', tmp_path/'cache', media_bundle=tmp_path/'media', credential_vault=vault)
    try:
        assert fresh.models.listing() == before
        assert fresh.models.config(before['models'][0]['id'])['apiKey'] == 'private-test-key'
    finally:
        fresh.archives.close(); fresh.processes.shutdown(); fresh.projects.close_all()


def test_master_key_lost_between_read_and_save_is_not_silently_rotated(runtime):
    r, vault = runtime
    before = original.save(r)['catalog']; stored = raw(r.models.store); key = vault.key
    with pytest.raises(ContractError, match='MODEL_CREDENTIAL_STORE_UNAVAILABLE'):
        with r.models.store.transaction() as tx:
            state = r.models.store.state(tx)
            vault.key = None
            r.models.store.save(tx, state)
    assert raw(r.models.store) == stored and vault.creates == 1
    vault.key = key
    assert r.models.listing() == before


def test_failed_asset_readback_keeps_plaintext_for_a_verified_migration_retry(runtime):
    r, vault = runtime
    secure = r.models.store; r.models.store = ModelSettingsStore(secure.path)
    before = original.save(r)['catalog']; stored = raw(secure)
    class ReadbackFails(MemoryVault):
        def create(self, alias, key):
            super().create(alias, key)
            raise unavailable()
    failing = ReadbackFails(); secure.vault = failing; r.models.store = secure
    with pytest.raises(ContractError, match='MODEL_CREDENTIAL_STORE_UNAVAILABLE'):
        r.models.listing()
    assert raw(secure) == stored and failing.key is not None
    assert r.models.listing() == before and failing.creates == 1


def test_unknown_commit_ack_reconciles_the_original_model_operation(runtime):
    r, vault = runtime
    before = original.save(r)['catalog']
    value = dict(contractVersion=1, action='save', operationId=str(uuid4()), expectedRevision=before['revision'],
                 config=original.config(id=before['models'][0]['id'], apiKey='new-key-after-unknown-commit'), testToken=None)
    transaction = r.models.store._transaction
    @contextmanager
    def lost_ack():
        with transaction() as connection:
            yield connection
        raise OSError('simulated lost commit acknowledgment')
    r.models.store._transaction = lost_ack
    with pytest.raises(OSError, match='lost commit'):
        asyncio.run(r.models.action(value))
    r.models.store._transaction = transaction
    receipt = original.action(r, 'operation', operationId=value['operationId'])['receipt']
    assert receipt is not None and asyncio.run(r.models.action(value)) == receipt
    assert receipt['catalog']['revision'] == before['revision'] + 1
    assert vault.creates == 1
    assert r.models.config(before['models'][0]['id'])['apiKey'] == 'new-key-after-unknown-commit'
    assert b'new-key-after-unknown-commit' not in r.models.store.path.read_bytes()


def test_schema_one_upgrade_retains_old_model_and_receipt_identity(runtime):
    r, vault = runtime
    secure = r.models.store; r.models.store = ModelSettingsStore(secure.path)
    receipt = original.save(r); expected = receipt['catalog']; stored = raw(secure)
    def downgrade(value):
        value['defaultModelId'] = value.pop('defaultModelIds')['text']
        for model in value['models']:
            model.pop('kind')
        for provider in value.get('providers', []):
            provider.pop('kinds')
    downgrade(stored); stored['schemaVersion'] = 1
    with secure.transaction() as tx:
        tx.execute('UPDATE settings SET value=? WHERE id=1', (json.dumps(stored),))
        old_receipt = json.loads(json.dumps(receipt)); downgrade(old_receipt['catalog'])
        tx.execute('UPDATE operations SET receipt=? WHERE id=?', (json.dumps(old_receipt), receipt['operationId']))
    r.models.store = secure
    assert r.models.listing() == expected
    assert original.action(r, 'operation', operationId=receipt['operationId'])['receipt'] == receipt
    assert raw(secure)['schemaVersion'] == 2 and b'private-test-key' not in secure.path.read_bytes()


def test_unavailable_credentials_stop_before_provider_test_and_unlock_keeps_identity(runtime):
    import httpx
    r, vault = runtime
    before = original.save(r)['catalog']; model = before['models'][0]; calls = []
    def respond(request):
        calls.append(request)
        return original.sse('OK')
    r.models.adapter.transport = httpx.MockTransport(respond)
    config = original.config(id=model['id'], keyAction='keep', apiKey='')
    vault.available = False
    with pytest.raises(ContractError, match='MODEL_CREDENTIAL_STORE_UNAVAILABLE'):
        original.action(r, 'test', config=config)
    assert not calls
    vault.available = True
    assert original.action(r, 'test', config=config)['state'] == 'passed'
    assert len(calls) == 1 and r.models.listing() == before


def test_http_secure_storage_failure_is_explicit_while_existing_workspace_remains_available(runtime):
    import httpx
    from opendirector_local.transport import create_app
    r, vault = runtime
    before = original.save(r)['catalog']; project = r.projects.create('凭据异常仍可读取的工程')
    app = create_app(r)
    async def execute():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://127.0.0.1',
                                     headers={'Authorization':'Bearer '+app.state.host.auth.token}) as client:
            vault.available = False
            response = await client.get('/api/v1/models')
            assert response.status_code == 400
            assert response.json()['code'] == 'MODEL_CREDENTIAL_STORE_UNAVAILABLE'
            assert 'private-test-key' not in response.text
            assert (await client.get('/api/v1/health')).status_code == 200
            projects = await client.get('/api/v1/projects')
            assert projects.status_code == 200 and any(p['id']==project['id'] for p in projects.json()['projects'])
            vault.available = True
            assert (await client.get('/api/v1/models')).json() == before
    asyncio.run(execute())


@pytest.mark.parametrize('shape', ['unmarked-ciphertext', 'null-marker'])
def test_damaged_envelope_cannot_masquerade_as_an_explicitly_cleared_key(runtime, shape):
    r, vault = runtime
    original.save(r); stored = raw(r.models.store); item = stored['connections'][0]
    item['apiKey'] = ''
    if shape == 'unmarked-ciphertext':
        item.pop('credentialStorage')
    else:
        item['credentialStorage'] = None
    with r.models.store.transaction() as tx:
        tx.execute('UPDATE settings SET value=? WHERE id=1', (json.dumps(stored),))
    with pytest.raises(ContractError, match='MODEL_CREDENTIAL_STORE_CORRUPT'):
        r.models.listing()
    assert raw(r.models.store) == stored and vault.creates == 1
