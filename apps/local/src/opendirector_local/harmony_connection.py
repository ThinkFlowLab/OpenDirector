"""Launch-only connection handoff: a one-use URL, never the host's bearer token."""
from urllib.parse import urlsplit,parse_qs
from opendirector_contracts import ContractError
from opendirector_connection.discovery import (HOST, data_key, discovery_path,read_private_json,
                                           request_json,local_url)
from .harmony_paths import HarmonyApplicationPaths
from .harmony_liveness import verified_liveness
from opendirector_connection.probes import probe_catalog


def project_link(files_dir,cache_dir):
    paths=HarmonyApplicationPaths(files_dir,cache_dir).application_paths()
    record=probe_catalog().validate(HOST+'InstanceRecord',read_private_json(discovery_path(paths)))
    local_url(record['url'])
    if record['dataKey']!=data_key(paths):raise ContractError('INSTANCE_MISMATCH','Wrong application workspace')
    status=verified_liveness(record)
    if status['state']!='ready':raise ContractError('HOST_NOT_READY','Wait for the application host')
    value=request_json(record,'/api/v1/host/bootstrap',{'contractVersion':1})
    url=value['url'];parsed=urlsplit(url)
    if (parsed.scheme+'://'+parsed.netloc!=record['url'] or parsed.path!='/bootstrap' or parsed.query
        or set(parse_qs(parsed.fragment))!={'code'}):
        raise ContractError('INVALID_LOCAL_URL','Unexpected project page link')
    return {'url':url,'instanceId':record['instanceId'],'dataKey':record['dataKey']}
