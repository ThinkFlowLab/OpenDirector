"""Run with python -I: validate installed product wheels without repository imports."""
import asyncio
import json
from pathlib import Path
import sys
from uuid import uuid4

site, root = [Path(v).resolve() for v in sys.argv[1:]]
sys.path.insert(0, str(site))
import opendirector_local
import opendirector_backend
from opendirector_local.bootstrap import create_runtime
from opendirector_local.harmony_paths import HarmonyApplicationPaths
from opendirector_local.harmony_workbench import create_workbench_runtime
from opendirector_contracts import ContractError

assert Path(opendirector_local.__file__).is_relative_to(site)
assert Path(opendirector_backend.__file__).is_relative_to(site)
for name in ['files', 'cache']:
    (root/name).mkdir(parents=True, exist_ok=True)

class Vault:
    def __init__(self):
        self.key = None
        self.creates = 0
    def read(self, alias):
        assert alias == 'opendirector.model-settings.master-key.v1'
        return self.key
    def create(self, alias, key):
        self.creates += 1
        assert self.key is None
        self.key = key
        return key

def close(r):
    r.agent_engine.close(); r.jobs.stop(); r.archives.close(); r.processes.shutdown(); r.projects.close_all()

legacy = create_runtime(paths=HarmonyApplicationPaths(root/'files', root/'cache'))
request = dict(contractVersion=1, action='save', operationId=str(uuid4()), expectedRevision=0,
    config=dict(kind='text', id=None, providerId='deepseek', modelName='wheel-controlled',
                keyAction='replace', apiKey='isolated-wheel-key'), testToken=None)
receipt = asyncio.run(legacy.models.action(request))
model = receipt['catalog']['models'][0]
close(legacy)
vault = Vault()
for cycle in range(2):
    r = create_workbench_runtime(root/'files', root/'cache', media_bundle=root/'media', credential_vault=vault)
    try:
        assert r.models.listing() == receipt['catalog']
        assert r.models.config(model['id'])['apiKey'] == 'isolated-wheel-key'
        operation = asyncio.run(r.models.action(dict(contractVersion=1, action='operation', operationId=request['operationId'])))
        assert operation['receipt'] == receipt
        assert b'isolated-wheel-key' not in r.models.store.path.read_bytes()
        assert vault.creates == 1
        if cycle:
            key = vault.key; vault.key = None
            try:
                r.models.config(model['id'])
            except ContractError as error:
                assert error.code == 'MODEL_CREDENTIAL_STORE_UNAVAILABLE'
            else:
                raise AssertionError('Missing master key must not become an empty credential')
            assert vault.creates == 1
            vault.key = key
    finally:
        close(r)
print(json.dumps(dict(passed=True, source='installed-product-wheels', repositoryImports=False,
    legacyMigrated=True, ciphertextAtRestVerified=True, originalReceiptAndIdsPreserved=True,
    compositionReconstructed=True, missingMasterKeyDidNotRotate=True,
    systemAssetServiceExercised=False, liveExternalModelRequests=0), indent=2))
