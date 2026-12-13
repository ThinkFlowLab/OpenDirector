"""Opt-in legacy stage modules for development; never installed in product wheels."""
from importlib import import_module
from pathlib import Path


def enable():
    root=Path(__file__).parent
    for name in ['opendirector_local','opendirector_backend.infrastructure']:
        package=import_module(name)
        directory=str(root.joinpath(*name.split('.')))
        if directory not in package.__path__:package.__path__.append(directory)
