"""Process-local host protocol validators from the original host/core schemas.

Only management response contracts are used by a launch-only link process.
Both documents receive full schema validation, and each response is validated.
"""
from threading import RLock
from opendirector_contracts import ContractCatalog
from opendirector_contracts.catalog import data_directory,loads
HOST='urn:opendirector:contracts:v1:host#/$defs/'
_lock=RLock()
_catalog=None


def probe_catalog():
    global _catalog
    with _lock:
        if _catalog is None:
            folder=data_directory('schema')
            candidate=ContractCatalog(loads((folder/name).read_bytes()) for name in ('core.schema.json','host.schema.json'))
            candidate.prepare(*(HOST+name for name in ('InstanceRecord','HostStatus','HostLiveness')))
            _catalog=candidate
        return _catalog
