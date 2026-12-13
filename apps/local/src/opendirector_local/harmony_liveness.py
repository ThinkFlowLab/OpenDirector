"""Verify every fresh authenticated response using prepared host-only validators."""
from time import monotonic
from uuid import uuid4
from opendirector_contracts import ContractError
from opendirector_connection.discovery import HOST,request_json
from opendirector_connection.probes import probe_catalog


def verified_liveness(record,*,catalog=None,on_timing=None):
    validator=catalog if catalog is not None else probe_catalog()
    challenge=str(uuid4());start=monotonic();received=None;stage='http';success=False
    try:
        raw=request_json(record,'/api/v1/host/liveness?challenge='+challenge)
        received=monotonic();stage='validation'
        value=validator.validate(HOST+'HostLiveness',raw);stage='identity'
        if (value['instanceId']!=record['instanceId'] or value['dataKey']!=record['dataKey']
                or value['challenge']!=challenge):
            raise ContractError('INSTANCE_MISMATCH','Host liveness identity or challenge differs')
        success=True;return value
    finally:
        if on_timing:
            now=monotonic()
            on_timing(dict(httpMs=round(1000*((received or now)-start),3),validationMs=round(1000*(now-received),3) if received else 0,
                totalMs=round(1000*(now-start),3),stage=stage,success=success))
