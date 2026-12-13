"""Reuse schema proofs, never response/identity validation results."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import time
from uuid import uuid4
import pytest
from opendirector_contracts import ContractCatalog,ContractError


def test_shared_builtin_single_flight_and_composition_isolation():
    class Observed(ContractCatalog):
        builds=0
        @classmethod
        def builtin(cls):
            cls.builds+=1;time.sleep(.03)
            return cls([{'$schema':'https://json-schema.org/draft/2020-12/schema','$id':'urn:shared-test','type':'integer'}])
    with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(lambda _:Observed.shared_builtin(),range(8)))
    assert Observed.builds==1 and all(x is results[0] for x in results)
    results[0].validate('urn:shared-test',1)
    with pytest.raises(ContractError):results[0].validate('urn:shared-test','bad')
    exported=results[0].documents();exported[0]['type']='string'
    assert results[0].documents()[0]['type']=='integer'
    assert Observed.builtin() is not results[0] and Observed.builds==2


def test_failed_shared_build_is_not_cached():
    class Retriable(ContractCatalog):
        builds=0
        @classmethod
        def builtin(cls):
            cls.builds+=1
            if cls.builds==1:raise ValueError('controlled initialization failure')
            return cls([{'$schema':'https://json-schema.org/draft/2020-12/schema','$id':'urn:retry-test','type':'integer'}])
    with pytest.raises(ValueError):Retriable.shared_builtin()
    assert Retriable.shared_builtin() is Retriable.shared_builtin() and Retriable.builds==2


def test_prepared_validator_rechecks_every_response_concurrently():
    ref='urn:opendirector:contracts:v1:host#/$defs/HostLiveness';c=ContractCatalog.builtin().prepare(ref)
    compiled=c._compiled_validators[ref]
    def validate(i):
        v=dict(contractVersion=1,instanceId=str(uuid4()),dataKey='a'*24,state='ready',challenge=str(uuid4()))
        if i%2:
            v['challenge']='invalid'
            with pytest.raises(ContractError):c.validate(ref,v)
        else:c.validate(ref,v)
    with ThreadPoolExecutor(max_workers=6) as pool:list(pool.map(validate,range(60)))
    assert c._compiled_validators[ref] is compiled
    bad=dict(contractVersion=1,instanceId=str(uuid4()),dataKey='a'*24,state='ready',challenge=str(uuid4()),token='unexpected')
    with pytest.raises(ContractError):c.validate(ref,bad)
    with pytest.raises(ContractError):c.prepare('urn:missing')
