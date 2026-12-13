from copy import deepcopy
from uuid import uuid4

import pytest
from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime
from .test_node_content import create,current,request,text_request,version
from .test_references import seed_history,query,select,remove_ref,add
from .test_generation_configuration import read,save_request
from .test_asset_deletion import command as delete_command
from .test_asset_nodes import addition


@pytest.fixture
def runtime():
    r=create_runtime();yield r;r.archives.close();r.processes.shutdown();r.projects.close_all()


def detail(r,pid,nid,rid):return query(r,pid,'node.result_detail',{'nodeId':nid,'resultVersionId':rid})


def test_details_are_readonly_complete_and_survive_deleted_owner(runtime):
    r=runtime;pid,n=create(r)
    r.commands.submit(text_request(pid,n,' first\n'))
    first=current(r,pid,n['id']);rid=first['currentResultVersionId']
    r.commands.submit(text_request(pid,first,'second'))
    before=r.projects.read(pid);value=detail(r,pid,n['id'],rid)
    assert not value['isCurrent'] and not value['isLatest'] and value['canAdopt']
    assert value['evidenceState']==value['comparison']['state']=='not_applicable'
    assert value['snapshot'] is None and value['historicalInputs']==[]
    assert r.projects.read(pid)==before
    r.projects.close(pid);assert pid not in r.projects.open_ids()
    assert detail(r,pid,n['id'],rid)==value and pid not in r.projects.open_ids()
    impact=query(r,pid,'nodes.delete_preview',{'nodeIds':[n['id']]})['impact']
    assert r.commands.submit(request(pid,'nodes.delete',{'nodeIds':[n['id']],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions']))['outcome']=='applied'
    value=detail(r,pid,n['id'],rid)
    assert value['origin']['state']=='deleted' and value['assetStatus']=='available'
    assert value['current']['node'] is None and value['adoptionReason']=='NODE_DELETED'


@pytest.mark.parametrize('failure',['deleted','missing','corrupt'])
def test_file_states_are_distinct_and_block_adoption(runtime,failure):
    r=runtime;pid,n=create(r);r.commands.submit(text_request(pid,n,'original'))
    n=current(r,pid,n['id']);state=r.projects.read(pid);aid=state['assets'][0]['id'];path=r.projects.store.directory(pid)/'assets'/aid
    if failure=='deleted':assert r.commands.submit(delete_command(r,pid,[aid]))['outcome']=='applied'
    elif failure=='missing':path.unlink()
    else:path.write_bytes(b'bad')
    value=detail(r,pid,n['id'],n['currentResultVersionId'])
    assert value['isCurrent'] and value['assetStatus']==failure and not value['canAdopt']
    assert value['adoptionReason']!='ALREADY_CURRENT'
    assert value['asset']['id']==aid and r.projects.read(pid)['nodes'][0]==n


def test_shared_and_cross_project_origin_is_not_fabricated_generation(runtime):
    r=runtime;pid,n=create(r);r.commands.submit(text_request(pid,n,'source'))
    asset=r.projects.read(pid)['assets'][0]
    for target in [pid,r.projects.create('复制目标')['id']]:
        cmd=addition(target,[asset])
        if target!=pid:cmd['payload']['sourceProjectId']=pid
        out=r.commands.submit(cmd);item=out['location']['items'][0]
        value=detail(r,target,item['nodeId'],item['resultVersionId'])
        assert value['result']['kind']=='referenced' and value['snapshot'] is None
        assert value['evidenceState']=='not_applicable'
        if target==pid:assert value['origin']['nodeId']==n['id']
        else:assert value['asset']['provenance']['importSource']['projectId']==pid


def test_frozen_generation_inputs_compare_to_current_config_without_mutation(runtime):
    r=runtime;pid,_=seed_history(r);state=r.projects.read(pid)
    result=next(v for v in state['resultVersions'] if v['kind']=='generated' and v['id']==next(n for n in state['nodes'] if n['id']==v['nodeId'])['currentResultVersionId'])
    nid=result['nodeId'];value=detail(r,pid,nid,result['id'])
    assert value['evidenceState']=='recorded' and value['snapshot']['id']==result['inputSnapshotId']
    assert value['comparison']['state']=='matched',value['comparison']
    frozen=deepcopy(value['snapshot']);old=value['historicalInputs'][0];source=old['sourceNodeId']
    versions=sorted((v for v in state['resultVersions'] if v['nodeId']==source),key=lambda v:v['sequence'])
    other=next(v for v in versions if v['id']!=old['resultVersionId'])
    select(r,pid,source,other['id'])
    changed=detail(r,pid,nid,result['id'])
    assert changed['snapshot']==frozen and changed['historicalInputs'][0]['asset']['id']==old['asset']['id']
    assert changed['comparison']['state']=='changed' and 'references' in changed['comparison']['changedFields']
    assert changed['comparison']['inputs'][0]['state']=='changed'
    config=read(r,pid,nid);cmd=save_request(config,'new prompt',modelBinding=config['spec']['modelBinding'],parameterSchemaKey=config['spec']['parameterSchemaKey'],parameters=config['spec']['parameters'])
    assert r.commands.submit(cmd)['outcome']=='applied'
    # Model editing is intentionally unavailable in this phase. A valid stored
    # configuration fixture exercises parameter comparison without opening it.
    spec=read(r,pid,nid)['spec']
    with r.projects.open(pid).transaction() as tx:
        changed_spec=deepcopy(spec);changed_spec['parameters']={'test':1};changed_spec['revision']+=1
        tx.update('generationSpecs',changed_spec,spec['revision'])
    changed=detail(r,pid,nid,result['id']);assert {'prompt','parameters','references'}<=set(changed['comparison']['changedFields'])
    before=r.projects.read(pid);assert detail(r,pid,nid,result['id'])==changed and r.projects.read(pid)==before
    r.projects.close(pid);assert detail(r,pid,nid,result['id'])['snapshot']==frozen


def test_removed_source_and_deleted_input_remain_explainable(runtime):
    r=runtime;pid,_=seed_history(r);state=r.projects.read(pid)
    result=next(v for v in state['resultVersions'] if v['kind']=='generated' and v['inputSnapshotId'])
    value=detail(r,pid,result['nodeId'],result['id']);frozen=deepcopy(value['snapshot']);old=value['historicalInputs'][0]
    assert r.commands.submit(delete_command(r,pid,[old['asset']['id']]))['outcome']=='applied'
    gone=detail(r,pid,result['nodeId'],result['id'])
    assert gone['historicalInputs'][0]['assetStatus']=='deleted' and gone['snapshot']==frozen
    source=old['sourceNodeId'];impact=query(r,pid,'nodes.delete_preview',{'nodeIds':[source]})['impact']
    assert r.commands.submit(request(pid,'nodes.delete',{'nodeIds':[source],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions']))['outcome']=='applied'
    gone=detail(r,pid,result['nodeId'],result['id'])
    assert gone['historicalInputs'][0]['sourceNodeState']=='deleted' and gone['historicalInputs'][0]['sourceTitle']==old['sourceTitle']
    assert gone['comparison']['inputs'][0]['state']=='removed' and gone['snapshot']==frozen


def test_wrong_node_unknown_version_and_locked_history(runtime):
    r=runtime;pid,n=create(r);r.commands.submit(text_request(pid,n,'body'));n=current(r,pid,n['id']);_,other=create(r,pid=pid)
    with pytest.raises(ContractError,match='NOT_FOUND'):detail(r,pid,other['id'],n['currentResultVersionId'])
    with pytest.raises(ContractError,match='NOT_FOUND'):detail(r,pid,n['id'],str(uuid4()))
    assert r.commands.submit(request(pid,'node.set_lock',{'nodeId':n['id'],'locked':True},[version(n)]))['outcome']=='applied'
    value=detail(r,pid,n['id'],n['currentResultVersionId'])
    assert value['adoptionReason']=='NODE_LOCKED' and value['assetStatus']=='available'


def test_missing_attribution_does_not_substitute_current_configuration(runtime):
    r=runtime;pid,_=seed_history(r,missing_inputs=True);state=r.projects.read(pid)
    n=next(n for n in state['nodes'] if n['kind']=='video')
    value=detail(r,pid,n['id'],n['currentResultVersionId'])
    assert value['evidenceState']=='unavailable' and value['snapshot'] is None
    assert value['comparison']['state']=='unavailable' and value['historicalInputs']==[]
    assert value['current']['spec'] is not None and r.projects.read(pid)==state


def test_recreated_reference_compares_by_semantics_and_empty_input_is_not_ready(runtime):
    r=runtime;pid,_=seed_history(r);state=r.projects.read(pid)
    n=next(n for n in state['nodes'] if n['kind']=='video');rid=n['currentResultVersionId']
    value=detail(r,pid,n['id'],rid);old_ref=value['current']['references'][0]
    old_spec=value['current']['spec'];frozen=deepcopy(value['snapshot'])
    assert r.commands.submit(remove_ref(r,pid,old_ref))['outcome']=='applied'
    new_ref=add(r,pid,old_ref['sourceNodeId'],n['id']);parts=deepcopy(old_spec['promptParts'])
    for part in parts:
        if part['type']=='reference':part['referenceId']=new_ref['id']
    config=read(r,pid,n['id'])
    out=r.commands.submit(save_request(config,promptParts=parts,modelBinding=config['spec']['modelBinding'],parameterSchemaKey=config['spec']['parameterSchemaKey'],parameters=config['spec']['parameters']))
    assert out['outcome']=='applied',out
    assert detail(r,pid,n['id'],rid)['comparison']['state']=='matched'
    _,empty=create(r,pid=pid);add(r,pid,empty['id'],n['id'])
    changed=detail(r,pid,n['id'],rid)
    row=next(row for row in changed['comparison']['inputs'] if row['sourceNodeId']==empty['id'])
    assert row['state']=='added' and row['current']['assetStatus']=='not_ready'
    assert changed['snapshot']==frozen
