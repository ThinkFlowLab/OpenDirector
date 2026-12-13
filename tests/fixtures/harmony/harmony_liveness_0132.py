"""Verify a fresh authenticated local response without waiting on business stats."""
from uuid import uuid4
from opendirector_contracts import ContractCatalog,ContractError
from opendirector_connection.discovery import HOST,request_json


def verified_liveness(record):
    challenge=str(uuid4())
    value=ContractCatalog.builtin().validate(HOST+'HostLiveness',
        request_json(record,'/api/v1/host/liveness?challenge='+challenge))
    if (value['instanceId']!=record['instanceId'] or value['dataKey']!=record['dataKey']
            or value['challenge']!=challenge):
        raise ContractError('INSTANCE_MISMATCH','Host liveness identity or challenge differs')
    return value
