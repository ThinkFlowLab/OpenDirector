"""Device model secrets encrypted using an application-private ASSET master key.

Only serialization differs from ModelSettingsStore. Public model semantics,
transactions, fingerprints, operation receipts and provider calls are unchanged.
"""
from base64 import b64decode, b64encode
from copy import deepcopy
import json
import os

from opendirector_backend.infrastructure.model_settings import ModelSettingsStore
from opendirector_contracts import ContractError
from .harmony_asset import NativeAssetVault, unavailable

ALIAS = 'opendirector.model-settings.master-key.v1'
FORMAT = 'asset-aesgcm-v1'


def corrupt():
    return ContractError('MODEL_CREDENTIAL_STORE_CORRUPT',
                         '安全凭据校验失败，原模型配置已保留，请核对设备上的模型设置。')


def cipher(key):
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        raise unavailable() from None
    return AESGCM(key)


class HarmonyModelSettingsStore(ModelSettingsStore):
    def __init__(self, path, *, vault=None):
        super().__init__(path)
        self.vault = vault if vault is not None else NativeAssetVault()

    def _key(self, *, create=False):
        key = self.vault.read(ALIAS)
        if key is None and create:
            key = self.vault.create(ALIAS, os.urandom(32))
        if not isinstance(key, bytes) or len(key) != 32:
            raise unavailable('/credentials/master-key')
        return key

    @staticmethod
    def _aad(connection):
        return json.dumps({'format': FORMAT, **{k: connection[k] for k in ['id', 'providerId', 'url']}},
                          sort_keys=True, separators=(',', ':')).encode()

    def state(self, connection):
        state = super().state(connection)
        migrate = False
        key = None
        for item in state['connections']:
            if 'credentialStorage' in item:
                storage = item['credentialStorage']
                if storage != FORMAT or 'apiKey' in item:
                    raise corrupt()
                # Missing/unavailable ASSET must never create a replacement key
                # for existing ciphertext, or turn it into an empty credential.
                if key is None:
                    key = self._key()
                aes = cipher(key)
                try:
                    sealed = b64decode(item['encryptedApiKey'], validate=True)
                    if not 28 <= len(sealed) <= 12 + 8192 + 16:
                        raise ValueError('Invalid envelope length')
                    plaintext = aes.decrypt(sealed[:12], sealed[12:], self._aad(item)).decode('ascii')
                except Exception:
                    raise corrupt() from None
                item.pop('credentialStorage'); item.pop('encryptedApiKey')
                item['apiKey'] = plaintext
            elif 'encryptedApiKey' in item or not isinstance(item.get('apiKey'), str):
                raise corrupt()
            else:
                migrate = migrate or bool(item['apiKey'])
        if migrate:
            # ASSET is written/read back before replacing the SQLite row. A
            # rollback retains plaintext for retry; an orphan master key is safe
            # to reuse and is never rotated. secure_delete is set by the base.
            self.save(connection, state)
        return state

    def save(self, connection, state):
        stored = deepcopy(state)
        key = None
        for item in stored['connections']:
            secret = item.get('apiKey')
            if not isinstance(secret, str) or 'credentialStorage' in item or 'encryptedApiKey' in item:
                raise corrupt()
            if secret:
                if key is None:
                    row = connection.execute('SELECT value FROM settings WHERE id=1').fetchone()
                    sealed_exists = bool(row and any('credentialStorage' in item for item in
                                                     json.loads(row[0])['connections']))
                    key = self._key(create=not sealed_exists)
                nonce = os.urandom(12)
                try:
                    plaintext = secret.encode('ascii')
                    if len(plaintext) > 8192:
                        raise ValueError('Invalid key length')
                except (ValueError, UnicodeError):
                    raise corrupt() from None
                item['encryptedApiKey'] = b64encode(nonce + cipher(key).encrypt(nonce, plaintext, self._aad(item))).decode('ascii')
                item['credentialStorage'] = FORMAT
                item.pop('apiKey')
        super().save(connection, stored)
