"""Heartbeat/link validation cannot reconstruct the application schema catalog."""
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4
import pytest
from opendirector_contracts import ContractCatalog,ContractError
from opendirector_connection.probes import probe_catalog
from opendirector_local.harmony_liveness import verified_liveness
import opendirector_local.harmony_liveness as live


def test_host_protocol_subset_matches_full_contract_for_valid_and_invalid_responses(monkeypatch):
    subset=probe_catalog();full=ContractCatalog.builtin()
    assert {d['$id'] for d in subset.documents()}=={'urn:opendirector:contracts:v1:core','urn:opendirector:contracts:v1:host'}
    ref='urn:opendirector:contracts:v1:host#/$defs/HostLiveness'
    good=dict(contractVersion=1,instanceId=str(uuid4()),dataKey='b'*24,state='ready',challenge=str(uuid4()))
    for value in [good,dict(good,challenge='bad'),dict(good,state='unknown'),dict(good,secret='unexpected')]:
        outcomes=[]
        for c in [full,subset]:
            try:c.validate(ref,value);outcomes.append(True)
            except ContractError:outcomes.append(False)
        assert outcomes[0]==outcomes[1]
    monkeypatch.setattr(ContractCatalog,'builtin',classmethod(lambda cls:pytest.fail('full catalog rebuilt on heartbeat')))
    record=dict(instanceId=good['instanceId'],dataKey=good['dataKey']);challenges=[];timing=[]
    def response(_record,path):
        challenge=path.split('challenge=')[1];challenges.append(challenge)
        return dict(good,challenge=challenge)
    monkeypatch.setattr(live,'request_json',response)
    for _ in range(10):assert verified_liveness(record,on_timing=timing.append)['state']=='ready'
    assert len(set(challenges))==10 and all(t['success'] for t in timing)
    monkeypatch.setattr(live,'request_json',lambda *_:good)
    with pytest.raises(ContractError,match='INSTANCE_MISMATCH'):verified_liveness(record,on_timing=timing.append)
    assert timing[-1]['stage']=='identity' and not timing[-1]['success']


def test_cold_link_validator_checks_only_original_host_and_core_schemas():
    script='''import json
from jsonschema import Draft202012Validator
from opendirector_contracts import ContractCatalog
from opendirector_connection.probes import probe_catalog
calls=[];original=Draft202012Validator.check_schema
Draft202012Validator.check_schema=lambda schema,*a,**kw:(calls.append(schema['$id']),original(schema,*a,**kw))[-1]
ContractCatalog.builtin=classmethod(lambda cls:(_ for _ in ()).throw(AssertionError('full catalog used by link')))
first=probe_catalog();assert first is probe_catalog()
assert len(calls)==2
print(json.dumps({'validatedDocuments':calls,'fullCatalogBuilt':False}))
'''
    r=subprocess.run([sys.executable,'-c',script],capture_output=True,text=True,env=os.environ,timeout=10)
    assert r.returncode==0,r.stderr
    assert len(json.loads(r.stdout)['validatedDocuments'])==2
