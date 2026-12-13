"""Reject dependency drift and the wrong ABI before device delivery."""
import importlib.util
import json
from pathlib import Path
from zipfile import ZipFile

from packaging.tags import Tag
import pytest

ROOT = Path(__file__).resolve().parents[4]


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


@pytest.fixture
def probe(tmp_path, monkeypatch):
    value = module(ROOT / 'tests/fixtures/harmony/stage/python/agent_probe.py', 'agent_probe_test')
    monkeypatch.setattr(value, '__file__', str(tmp_path / 'agent_probe.py'))
    (tmp_path / 'vendor').mkdir()
    monkeypatch.setattr(value.metadata, 'version', lambda name: '1.0')
    return value, tmp_path / 'vendor/manifest.json'


def inventory(path, packages, omissions=()):
    path.write_text(json.dumps(dict(packages=packages, firstParty=[],
        agentRuntimeProfile=dict(metadataOmissions=list(omissions)))))


def test_profile_rejects_unreviewed_missing_dependency(probe):
    value, path = probe
    inventory(path, [dict(name='fixture', version='1.0', requiresDist=['missing-package>=1'])])
    with pytest.raises(AssertionError, match='Unreviewed dependency omission'):
        value.profile(None)


def test_profile_explicit_omission_is_not_claimed_as_full_sdk_check(probe):
    value, path = probe
    omission = dict(package='fixture', requirement='missing-package>=1')
    inventory(path, [dict(name='fixture', version='1.0', requiresDist=['missing-package>=1'])], [omission])
    result = value.profile(None)
    assert result['reviewedMetadataOmissions'] == [omission]
    assert result['fullSdkPipCheckClaimed'] is False


def test_profile_rejects_present_but_out_of_range_version(probe):
    value, path = probe
    inventory(path, [dict(name='fixture', version='1.0', requiresDist=['dependency>=2']),
                     dict(name='dependency', version='1.0', requiresDist=[])])
    with pytest.raises(AssertionError):
        value.profile(None)


def test_target_abi_excludes_linux_and_newer_cpython():
    value = module(ROOT / 'scripts/harmony/prepare_agent_dependencies.py', 'agent_prepare_test')
    assert value.target_tags({Tag('cp310', 'abi3', 'ohos_aarch64')})
    assert not value.target_tags({Tag('cp313', 'cp313', 'ohos_aarch64')})
    assert not value.target_tags({Tag('cp312', 'cp312', 'manylinux_2_17_aarch64')})


def test_inspection_rejects_a_host_elf_even_in_a_wheel(tmp_path):
    value = module(ROOT / 'scripts/harmony/prepare_agent_dependencies.py', 'agent_prepare_elf_test')
    path = tmp_path / 'fixture-1.0-py3-none-any.whl'
    elf = bytearray(64); elf[:6] = b'\x7fELF\x02\x01'; elf[18:20] = (62).to_bytes(2, 'little')
    with ZipFile(path, 'w') as archive:
        archive.writestr('fixture-1.0.dist-info/METADATA', 'Name: fixture\nVersion: 1.0\n')
        archive.writestr('fixture/native.so', elf)
    with pytest.raises(ValueError, match='Not AArch64'):
        value.inspect(path, 'fixture', '1.0', 'fixture')
