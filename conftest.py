"""All tests, including package tests and their children, use an isolated project root."""
import pytest
import sys


@pytest.fixture(autouse=True)
def isolated_projects_root(tmp_path, monkeypatch):
    if sys.platform in {'win32','darwin'}:
        monkeypatch.setenv('OPENDIRECTOR_APP_HOME',str(tmp_path/'app'))
    monkeypatch.setenv('OPENDIRECTOR_PROJECTS_DIR', str(tmp_path / 'projects'))
    for variable, directory in [('XDG_DATA_HOME', 'data'), ('XDG_CONFIG_HOME', 'config'),
                                ('XDG_CACHE_HOME', 'cache'), ('XDG_RUNTIME_DIR', 'run')]:
        monkeypatch.setenv(variable, str(tmp_path / directory))
