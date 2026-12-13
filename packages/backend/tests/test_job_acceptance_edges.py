"""Admission races, resource handoff and authenticated common transport."""
import asyncio
from copy import deepcopy
from dataclasses import replace
from io import BytesIO
from uuid import uuid4

import httpx
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.capabilities import CapabilityCatalog
from opendirector_backend.modules.jobs.acceptance import GenerationAdmissions
from opendirector_backend.modules.jobs.inputs import snapshot_fingerprint
from opendirector_backend.modules.jobs.rules import adoption_reasons
from opendirector_local.transport import create_app
from .test_job_acceptance import harness, target, source, submission, prepared_hook
from .test_node_content import request, version, current, text_request, png
from .test_references import add


def delete_request(r,pid,aid):
    impact=r.assets.deletions.preview(r.projects.read(pid),[aid])
    return impact,request(pid,'assets.delete',{'assetIds':[aid],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])


def test_file_lease_hands_off_to_durable_job_occupancy_without_deletion_gap(harness):
    h=harness;r=h.r;pid,node=target(h);a=source(h,pid);add(r,pid,a['id'],node['id'])
    def competing_delete(_command,prepared):
        aid=prepared.basis['inputs'][0]['asset']['assetId']
        impact,command=delete_request(r,pid,aid)
        assert any(reason['code']=='ASSET_READ_ACTIVE' for reason in impact['items'][0]['reasons'])
        assert not impact['items'][0]['activeJobIds']
        refused=r.commands.submit(command)
        assert refused['outcome']=='rejected' and refused['error']['code']=='ASSET_DELETE_BLOCKED'
    prepared_hook(h,competing_delete)
    out=h.dispatcher.submit(submission(h,pid,node['id']));assert out['outcome']=='accepted',out
    frozen=r.projects.read(pid)['inputSnapshots'][0];aid=frozen['resolvedInputs'][0]['asset']['assetId']
    impact,_=delete_request(r,pid,aid)
    reasons={reason['code'] for reason in impact['items'][0]['reasons']}
    assert 'ASSET_TASK_ACTIVE' in reasons and 'ASSET_READ_ACTIVE' not in reasons
    assert impact['items'][0]['activeJobIds']==out['jobIds'] and not r.assets.deletions.readers


def test_deletion_winning_before_file_lease_prevents_acceptance(harness,monkeypatch):
    h=harness;r=h.r;pid,node=target(h);a=source(h,pid);add(r,pid,a['id'],node['id'])
    original=r.assets.open_content;deleted=[]
    def delete_then_open(project_id,aid):
        if not deleted:
            _,command=delete_request(r,pid,aid)
            deleted.append(aid)
            assert r.commands.submit(command)['outcome']=='applied'
        return original(project_id,aid)
    monkeypatch.setattr(r.assets,'open_content',delete_then_open)
    out=h.dispatcher.submit(submission(h,pid,node['id']))
    assert out['outcome']=='rejected' and out['error']['code']=='ASSET_DELETED'
    state=r.projects.read(pid)
    assert deleted and not state['jobs'] and not state['inputSnapshots']
    assert current(r,pid,node['id'])['runEpoch']==0 and not r.assets.deletions.readers


def test_accepted_first_generation_protects_empty_node_from_upload(harness):
    h=harness;r=h.r;pid,node=target(h,'image')
    out=h.dispatcher.submit(submission(h,pid,node['id']));assert out['outcome']=='accepted'
    node=current(r,pid,node['id']);upload=r.assets.upload(pid,'image',BytesIO(png()))
    spec=r.projects.read(pid)['generationSpecs'][0]
    refused=r.commands.submit(request(pid,'node.import_file',{'nodeId':node['id'],
        'importToken':upload['importToken'],'name':'competing.png','incomingPolicy':'reject',
        'impactFingerprint':None},[version(node),version(spec,'generation_spec')]))
    assert refused['outcome']=='rejected' and refused['error']['code']=='CREATION_IN_PROGRESS'
    state=r.projects.read(pid)
    assert current(r,pid,node['id'])['binding']['role']=='empty'
    assert not state['assets'] and not state['resultVersions'] and len(state['jobs'])==1


def test_manual_text_save_remains_an_edit_and_protects_selection(harness):
    h=harness;r=h.r;pid,node=target(h)
    assert h.dispatcher.submit(submission(h,pid,node['id']))['outcome']=='accepted'
    frozen=deepcopy(r.projects.read(pid)['inputSnapshots'][0])
    node=current(r,pid,node['id'])
    assert r.commands.submit(text_request(pid,node,'用户自己的改稿'))['outcome']=='applied'
    state=r.projects.read(pid);node=current(r,pid,node['id'])
    assert len(state['jobs'])==1 and node['runEpoch']==frozen['adoptionGuard']['runEpoch']
    assert state['inputSnapshots']==[frozen]
    assert adoption_reasons(frozen,node,configuration_versions=frozen['adoptionGuard']['configurationVersions'],
                            input_fingerprint=frozen['inputFingerprint'])==['SELECTION_CHANGED']


def test_self_reference_freezes_existing_content_before_increasing_run_epoch(harness):
    h=harness;r=h.r;pid,node=target(h)
    assert r.commands.submit(text_request(pid,node,'先前正式正文'))['outcome']=='applied'
    node=current(r,pid,node['id']);add(r,pid,node['id'],node['id'])
    before=current(r,pid,node['id']);out=h.dispatcher.submit(submission(h,pid,node['id']))
    assert out['outcome']=='accepted',out
    snapshot=r.projects.read(pid)['inputSnapshots'][0]
    assert snapshot['resolvedInputs'][0]['sourceTrace']['resultVersionId']==before['currentResultVersionId']
    after=current(r,pid,node['id'])
    assert after['currentResultVersionId']==before['currentResultVersionId']
    assert after['selectionRevision']==snapshot['adoptionGuard']['selectionRevision']==before['selectionRevision']
    assert after['runEpoch']==before['runEpoch']+1


def test_execution_profile_change_during_prepare_does_not_silently_change_model(harness):
    h=harness;pid,node=target(h)
    def change_profile(*_):
        h.service.admissions=GenerationAdmissions(h.catalog,[replace(p,model={**p.model,
            'publicEndpoint':'https://changed.invalid/v1'}) for p in h.profiles])
    prepared_hook(h,change_profile)
    out=h.dispatcher.submit(submission(h,pid,node['id']))
    assert out['outcome']=='rejected' and out['error']['code']=='INPUT_CHANGED'
    assert not h.r.projects.read(pid)['jobs'] and current(h.r,pid,node['id'])['runEpoch']==0


def test_replay_precedes_changed_capabilities_and_reused_identity_is_rejected(harness):
    h=harness;pid,node=target(h);command=submission(h,pid,node['id'])
    out=h.dispatcher.submit(command)
    h.service.admissions=GenerationAdmissions(h.catalog)
    assert h.dispatcher.submit(command)==out
    changed=deepcopy(command);changed['payload']['specId']=str(uuid4())
    with pytest.raises(ContractError,match='OPERATION_ID_REUSED'):h.dispatcher.submit(changed)
    assert len(h.r.projects.read(pid)['jobs'])==1


def test_authenticated_http_command_snapshot_and_operation_queries_share_acceptance(harness):
    h=harness;pid,node=target(h)
    controlled=replace(h.r,commands=h.dispatcher,
                       capabilities=CapabilityCatalog(h.r.nodes,h.dispatcher.available_commands()))
    app=create_app(controlled);command=submission(h,pid,node['id'])
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1',
                headers={'Authorization':'Bearer '+app.state.host.auth.token}) as client:
            unauthorized=await client.post('/api/v1/commands',json=command,headers={'Authorization':'Bearer wrong'})
            assert unauthorized.status_code==401 and not h.r.projects.read(pid)['jobs']
            response=await client.post('/api/v1/commands',json=command)
            assert response.status_code==200,response.text
            out=response.json();assert out['outcome']=='accepted'
            assert h.dispatcher.submit(command,origin='cli')==out
            found=await client.post('/api/v1/query',json={'contractVersion':1,'projectId':pid,
                'query':'operation.get','payload':{'operationId':command['operationId']}})
            assert found.status_code==200 and found.json()['receipt']==out
            snapshot=await client.post('/api/v1/query',json={'contractVersion':1,'projectId':pid,
                'query':'project.snapshot','payload':{}})
            assert snapshot.status_code==200 and len(snapshot.json()['state']['jobs'])==1
            acknowledged=await client.post('/api/v1/operations/acknowledge',json={
                'contractVersion':1,'projectId':pid,'operationId':command['operationId']})
            assert acknowledged.status_code==200 and acknowledged.json()['acknowledged']
    asyncio.run(exercise())


@pytest.mark.parametrize('mutation,code',[('fingerprint','INPUT_FINGERPRINT_MISMATCH'),
                                        ('owner','SNAPSHOT_CONFIGURATION_MISMATCH'),
                                        ('source','SNAPSHOT_RESULT_MISMATCH')])
def test_snapshot_storage_rejects_forged_semantics_or_sources(harness,mutation,code):
    from opendirector_contracts.catalog import data_directory,loads
    state=loads((data_directory('examples')/'complete-project.example.json').read_bytes())
    snapshot=state['inputSnapshots'][0]
    if mutation=='fingerprint':snapshot['inputFingerprint']='sha256:'+'0'*64
    elif mutation=='owner':snapshot['configuration']['spec']['ownerNodeId']=str(uuid4())
    else:
        snapshot['resolvedInputs'][0]['sourceTrace']['nodeId']=str(uuid4())
        snapshot['inputFingerprint']=snapshot_fingerprint(snapshot)
    with pytest.raises(ContractError,match=code):harness.r.projects.store.registry.validate(state)
