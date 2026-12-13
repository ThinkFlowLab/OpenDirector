"""Reused structural proofs cannot hide changed SQL or broken relationships."""
from copy import deepcopy
from uuid import uuid4

import pytest
from opendirector_contracts import ContractError
from .test_project_queries import runtime, create


def add(r,pid):
    out=r.commands.submit({'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),
        'command':'node.create','expectedVersions':[],
        'payload':{'kind':'text','position':{'x':0,'y':0}}})
    assert out['outcome']=='applied'
    return out['location']['nodeId']


def test_command_reuses_one_complete_domain_proof(runtime,monkeypatch):
    _,out=create(runtime);pid=out['projectId'];registry=runtime.projects.store.registry
    runtime.projects.open(pid)  # Cold opening must still perform its own validation.
    runtime.projects.read(pid)
    original=registry.validate;calls=[]
    def validate(state):
        calls.append(state['changeCursor']);return original(state)
    monkeypatch.setattr(registry,'validate',validate)
    nid=add(runtime,pid)
    assert len(calls)==1
    assert runtime.projects.read(pid)['nodes'][0]['id']==nid
    assert len(calls)==1


@pytest.mark.parametrize('path,value',[('$.presentation.x','true'),('$.title','""')])
def test_raw_sql_after_validation_invalidates_proof_even_for_boolean_number_equality(runtime,path,value):
    _,out=create(runtime);pid=out['projectId'];nid=add(runtime,pid)
    session=runtime.projects.open(pid);before=session.snapshot()
    with pytest.raises(ContractError):
        with session.transaction() as tx:
            tx.validate()
            session.connection.execute('UPDATE records_nodes SET payload=json_set(payload,?,json(?)) WHERE id=?',(path,value,nid))
    assert session.snapshot()==before


def test_structural_cache_does_not_cache_cross_record_dependencies(runtime):
    _,out=create(runtime);pid=out['projectId'];a=add(runtime,pid);b=add(runtime,pid)
    n=next(n for n in runtime.projects.read(pid)['nodes'] if n['id']==b)
    receipt=runtime.commands.submit({'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':'reference.add',
        'expectedVersions':[{'objectType':'node','id':b,'revision':n['revision']}],
        'payload':{'sourceNodeId':a,'targetNodeId':b,'role':'reference'}})
    assert receipt['outcome']=='applied'
    state=runtime.projects.read(pid);registry=runtime.projects.store.registry
    registry.validate(state)
    changed=deepcopy(state);changed['nodes']=[n for n in changed['nodes'] if n['id']!=a]
    with pytest.raises(ContractError,match='PROJECT_REFERENCE_MISSING'):registry.validate(changed)


def test_cached_structure_rejects_coerced_json_keys_and_extra_record_fields(runtime):
    _,out=create(runtime);pid=out['projectId'];add(runtime,pid)
    registry=runtime.projects.store.registry;node=runtime.projects.read(pid)['nodes'][0]
    registry.validate_record('nodes',node)
    changed=deepcopy(node);changed[1]='not a JSON object key'
    with pytest.raises(ContractError,match='INVALID_JSON_KEY'):registry.validate_record('nodes',changed)
    changed=deepcopy(node);changed['extra']=True
    with pytest.raises(ContractError,match='SCHEMA_VALIDATION_FAILED'):registry.validate_record('nodes',changed)


def test_envelope_still_rejects_missing_extra_and_wrong_collection_types(runtime):
    _,out=create(runtime);state=runtime.projects.read(out['projectId']);registry=runtime.projects.store.registry
    cases=[{**state,'extra':[]},{**state,'nodes':{}},{k:v for k,v in state.items() if k!='nodes'}]
    for changed in cases:
        with pytest.raises(ContractError,match='SCHEMA_VALIDATION_FAILED'):registry.validate(changed)
