"""Published SDK installation uses ordinary pins without a source checkout."""
import importlib.util
from pathlib import Path

import pytest
from packaging.requirements import Requirement
import tomllib

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('setup_python_environment', ROOT / 'scripts/setup_python_environment.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


def test_current_pins_cover_local_runtime_and_assistant_declarations():
    pins = {r.name.lower().replace('_', '-'): next(iter(r.specifier)).version
            for r in map(Requirement, installer.requirements())}
    for package in installer.LOCAL_PACKAGES:
        metadata = tomllib.loads((ROOT / package / 'pyproject.toml').read_text())['project']
        requirements = [*metadata.get('dependencies', []), *metadata.get('optional-dependencies', {}).get('agent', [])]
        for item in map(Requirement, requirements):
            name = item.name.lower().replace('_', '-')
            if name.startswith('opendirector-'):
                continue
            assert name in pins and pins[name] in item.specifier, item
    from opendirector_backend.modules.assistant.sdk import SDK_VERSION
    assert pins['openjiuwen'] == SDK_VERSION == '0.1.20'


def test_installer_replaces_same_version_sdk_with_public_wheel_without_rebuilding(monkeypatch,tmp_path):
    report=tmp_path/'dependencies.json'
    monkeypatch.setattr(installer.sys,'argv',['setup_python_environment.py','--dependency-report',str(report)])
    commands=[]
    monkeypatch.setattr(installer,'run',lambda command,**kwargs:commands.append(list(map(str,command))))
    installer.main()
    pip=[c for c in commands if c[1:3]==['-m','pip']]
    public=next(c for c in pip if 'openjiuwen==0.1.20' in c)
    assert all(flag in public for flag in ['--no-deps','--force-reinstall','--only-binary=:all:'])
    assert public[public.index('--index-url')+1]=='https://pypi.org/simple'
    assert public[public.index('--report')+1]==str(report.with_suffix('.sdk.json'))
    assert any('-r' in c and str(ROOT/'requirements.txt') in c for c in pip)
    assert sum(c.count('-e') for c in pip)==len(installer.LOCAL_PACKAGES)
    assert not any('git' in c or 'build' in c for c in commands)
    assert pip[-1][-1]=='check'


@pytest.mark.parametrize('option',['--framework-source','--framework-wheel'])
def test_obsolete_local_sdk_options_are_removed(monkeypatch,option):
    monkeypatch.setattr(installer.sys,'argv',['setup_python_environment.py',option,'unused'])
    with pytest.raises(SystemExit) as caught:installer.main()
    assert caught.value.code==2


@pytest.mark.parametrize('contents',['httpx>=0.28\n','openjiuwen==0.1.20\nopenjiuwen==0.1.20\n','httpx==0.28.1\n'])
def test_installation_still_rejects_unpinned_duplicate_or_missing_sdk_requirements(monkeypatch,tmp_path,contents):
    (tmp_path/'requirements.txt').write_text(contents)
    monkeypatch.setattr(installer,'ROOT',tmp_path)
    with pytest.raises(ValueError):installer.requirements()
