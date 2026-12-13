"""Controlled wire fixtures over the unmodified production runtime entry.

Only provider/download HTTP is replaced. The real Harmony composition, runtime
entry, transport, jobs, publication and private storage execute normally.
"""
import importlib
from pathlib import Path
import runpy
import sys


def main():
    from tests.controlled_network import local_connections_only
    local_connections_only()
    fixture,directory,entry=sys.argv[1:]
    directory=Path(directory);entry=Path(entry)
    import opendirector_local.harmony_workbench as product
    from tests.fixtures.harmony.credentials import FileVault
    original=product.create_workbench_runtime
    controlled=importlib.import_module(fixture)
    def runtime(**options):
        # Preserve the scenario's scheduling policy at the shared composition port.
        shared=product.create_runtime
        product.create_runtime=lambda **ports:shared(**{**ports,**options})
        try:
            return original(directory/'files',directory/'cache',media_bundle=entry.parent/'media',
                            credential_vault=FileVault(directory/'isolated-test-vault.key'))
        finally:product.create_runtime=shared
    controlled.create_runtime=runtime
    product.create_workbench_runtime=lambda *_args,**_kwargs:controlled.runtime(directory)
    sys.argv=[str(entry),str(directory/'files')]
    runpy.run_path(str(entry),run_name='__main__')


if __name__=='__main__':main()
