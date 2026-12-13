"""Network/runtime tests never discover or modify the user's real workbench."""
import pytest
from pathlib import Path
import os
import sys


@pytest.fixture(autouse=True)
def isolated_workbench_directories(tmp_path,monkeypatch):
    if sys.platform in {'win32','darwin'}:
        monkeypatch.setenv('OPENDIRECTOR_APP_HOME',str(tmp_path/'app'))
    monkeypatch.setenv("PYTHONPATH",str(Path(__file__).resolve().parents[1])+os.pathsep+os.environ.get("PYTHONPATH",""))
    for variable,directory in [('XDG_DATA_HOME','data'),('XDG_CONFIG_HOME','config'),
                               ('XDG_CACHE_HOME','cache'),('XDG_RUNTIME_DIR','run'),
                               ('OPENDIRECTOR_PROJECTS_DIR','projects')]:
        monkeypatch.setenv(variable,str(tmp_path/directory))
