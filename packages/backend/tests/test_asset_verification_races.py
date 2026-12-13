"""A real hard-link cleanup race must not masquerade as corrupted media."""
from hashlib import sha256
import os
import time
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.infrastructure.files.assets import LinuxAssetFiles
from opendirector_backend.modules.assets.publication import verified_signature


@pytest.mark.parametrize('change',['unlink','bytes','continuous'])
def test_full_hash_retry_accepts_only_stable_original_bytes(tmp_path,monkeypatch,change):
    path=tmp_path/'asset';body=b'original immutable media'*400;path.write_bytes(body)
    link=tmp_path/'staged';os.link(path,link);files=LinuxAssetFiles();original=files.signature;calls=[]
    def signature(handle):
        calls.append(True)
        if len(calls)==2:
            # Filesystems may timestamp adjacent operations with the same clock tick.
            time.sleep(.02)
            if change=='bytes':path.write_bytes(b'x'*len(body))
            else:link.unlink()
        if len(calls)==4 and change=='continuous':time.sleep(.02);os.chmod(path,0o600)
        return original(handle)
    monkeypatch.setattr(files,'signature',signature)
    with path.open('rb') as handle:
        if change=='unlink':
            value=verified_signature(files,handle,'sha256:'+sha256(body).hexdigest(),len(body))
            assert value==original(handle) and len(calls)==4
        else:
            with pytest.raises(ContractError,match='ASSET_FILE_CORRUPT'):
                verified_signature(files,handle,'sha256:'+sha256(body).hexdigest(),len(body))
