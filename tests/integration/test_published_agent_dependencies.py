"""Official SDK packaging keeps artifact integrity without SDK source scanning."""
from hashlib import sha256
from importlib.util import module_from_spec,spec_from_file_location
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

ROOT=Path(__file__).resolve().parents[2]
spec=spec_from_file_location('prepare_agent_dependencies',ROOT/'scripts/harmony/prepare_agent_dependencies.py')
preparation=module_from_spec(spec);spec.loader.exec_module(preparation)


def wheel_bytes():
    buffer=BytesIO()
    with ZipFile(buffer,'w') as archive:
        archive.writestr('openjiuwen/__init__.py',b'# published SDK fixture\n')
        archive.writestr('openjiuwen-0.1.20.dist-info/METADATA','Name: openjiuwen\nVersion: 0.1.20\nRequires-Python: >=3.11,<3.14\n')
    return buffer.getvalue()


@pytest.mark.parametrize('corrupt_download',[False,True])
def test_harmony_replaces_cached_same_version_only_after_verifying_public_download(monkeypatch,tmp_path,corrupt_download):
    wheels=tmp_path/'wheels';wheels.mkdir();filename='openjiuwen-0.1.20-py3-none-any.whl'
    path=wheels/filename;previous=b'cached local source build';path.write_bytes(previous)
    public=wheel_bytes();url='https://files.pythonhosted.org/sdk/'+filename
    info=dict(urls=[dict(filename=filename,url=url,digests=dict(sha256=sha256(public).hexdigest()))])
    monkeypatch.setattr(preparation,'DEST',tmp_path)
    calls=[]
    def fetch(address):
        calls.append(address)
        if address.startswith('https://pypi.org/'):return json.dumps(info).encode()
        assert address==url
        return b'bad download' if corrupt_download else public
    monkeypatch.setattr(preparation,'fetch',fetch)
    if corrupt_download:
        with pytest.raises(ValueError,match='SHA256'):preparation.package('openjiuwen','0.1.20',[])
        assert path.read_bytes()==previous
    else:
        result=preparation.package('openjiuwen','0.1.20',[])
        assert path.read_bytes()==public and result['url']==url and not result['nativeFiles']
        assert result['sha256']==sha256(public).hexdigest()
    assert len(calls)==2 and not list(wheels.glob('*.download'))


def test_harmony_inventories_share_the_published_sdk_and_refreshed_product_wheels():
    root=ROOT/'apps/harmony/dependencies'
    active=json.loads((root/'manifest.json').read_text());prepared=json.loads((root/'agent-manifest.json').read_text())
    assert active['firstParty']==prepared['firstParty']
    for inventory in (active,prepared):
        sdk=next(p for p in inventory['packages'] if p['name']=='openjiuwen')
        assert sdk['version']=='0.1.20' and sdk['filename'].endswith('-py3-none-any.whl')
        assert sdk['url'].startswith('https://files.pythonhosted.org/')
        assert inventory['agentRuntimeProfile']['framework']['sha256']==sdk['sha256']
        assert 'frameworkSource' not in inventory['agentRuntimeProfile']
        assert not inventory.get('deviceVerified',False)
