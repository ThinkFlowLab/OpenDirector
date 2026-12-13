"""Frozen authoring policy, durable request history and conservative recovery."""
from copy import deepcopy
from uuid import uuid4

import pytest
from opendirector_contracts import ContractCatalog, ContractError
from opendirector_backend.modules.jobs.inputs import snapshot_fingerprint
from opendirector_backend.modules.jobs.rules import recovery_reason, validate_update
from opendirector_backend.modules.motion.generation_contract import (
    SCHEMA, LIMITS, configuration, fingerprint, validate_checkpoint,
    validate_checkpoint_update, validate_configuration,
    require_generation_budget,
)
from .test_motion import runtime, new_node, query,submit
from .test_project_store import fixture_state
from .job_fixtures import task_pair

FP='sha256:'+'a'*64


def policy(parameters=None):
    return configuration(parameters or {},working_document={'id':str(uuid4()),'revision':1},font_fingerprint=FP)


def checkpoint(config, *, state='completed'):
    return {'policyVersion':config['policyVersion'],'startedAt':'2026-12-05T10:00:00Z','elapsedMilliseconds':0,'stage':'checking',
            'rounds':[{'round':0,'requestId':str(uuid4()),'state':state,
                       'executionId':str(uuid4()),'estimatedInputTokens':10,
                       'response':{'token':str(uuid4()),'fingerprint':FP,'sizeBytes':100} if state=='completed' else None,
                       'finishReason':'stop' if state=='completed' else None,'usage':{'inputTokens':10,'outputTokens':10}}],
            'candidate':None,'evidence':None,'diagnostics':[]}


@pytest.mark.parametrize('ratio,size',[('16:9',(1280,720)),('9:16',(720,1280)),('1:1',(960,960))])
@pytest.mark.parametrize('duration',[5,8,15])
def test_policy_geometry_immutable_limits_and_fingerprint(ratio,size,duration):
    config=policy({'ratio':ratio,'duration':duration})
    assert (config['output']['width'],config['output']['height'])==size
    assert config['output']['duration']==duration*35280000
    validate_configuration(config,{'ratio':ratio,'duration':duration})
    config['limits']['maxRequests']=7
    assert LIMITS['maxRequests']==6
    with pytest.raises(ContractError):validate_configuration(config,{'ratio':ratio,'duration':duration})


def test_evidence_bound_to_candidate_configuration_renderer_and_frames():
    config=policy();state=checkpoint(config)
    state.update(stage='publishing',candidate=deepcopy(state['rounds'][0]['response']))
    state['evidence']={'candidateFingerprint':FP,'configurationFingerprint':fingerprint(config),
                       'rendererVersion':config['rendererVersion'],'checkerVersion':config['checkerVersion'],
                       'frames':[0,239],'passed':True}
    validate_checkpoint(state,config)
    for key,value in [('candidateFingerprint','sha256:'+'b'*64),('configurationFingerprint','sha256:'+'c'*64),
                      ('rendererVersion','wrong'),('checkerVersion','wrong'),('frames',[0,240]),('frames',[0,0]),('passed',False)]:
        bad=deepcopy(state);bad['evidence'][key]=value
        with pytest.raises(ContractError):validate_checkpoint(bad,config)


def test_rounds_are_append_only_and_unknown_requests_cannot_be_followed():
    config=policy();old={'checkpoint':{'motionGeneration':checkpoint(config)}}
    for mutation in ['remove','identity','response','usage','reset']:
        bad=deepcopy(old);value=bad['checkpoint']['motionGeneration']
        if mutation=='remove':value['rounds']=[]
        elif mutation=='identity':value['rounds'][0]['requestId']=str(uuid4())
        elif mutation=='response':value['rounds'][0]['response']['fingerprint']='sha256:'+'b'*64
        elif mutation=='usage':value['rounds'][0]['usage']['inputTokens']=100
        else:bad['checkpoint']={}
        with pytest.raises(ContractError,match='MOTION_GENERATION_HISTORY'):validate_checkpoint_update(old,bad)
    state=checkpoint(config,state='unknown')
    another=deepcopy(state['rounds'][0]);another.update(round=1,requestId=str(uuid4()),state='not_submitted')
    state['rounds'].append(another)
    with pytest.raises(ContractError,match='MOTION_GENERATION_REQUEST_UNKNOWN'):validate_checkpoint(state,config)


def test_budgets_response_and_completed_round_provenance():
    config=policy()
    for kind in ['response','tokens','rounds','candidate']:
        state=checkpoint(config)
        if kind=='response':state['rounds'][0]['response']['sizeBytes']=LIMITS['maxResponseBytes']+1
        elif kind=='tokens':state['rounds'][0]['usage']['outputTokens']=LIMITS['maxOutputTokens']+1
        elif kind=='rounds':state['rounds'][0]['round']=1
        else:state.update(candidate=state['rounds'][0]['response'],rounds=[])
        if kind=='tokens':
            validate_checkpoint(state,config)
            with pytest.raises(ContractError):require_generation_budget(state,config)
        else:
            with pytest.raises(ContractError):validate_checkpoint(state,config)


def test_frozen_configuration_remains_readable_when_application_capabilities_change():
    config=policy();config.pop('spatialPolicy')
    # Persisted facts are validated against their parameters, not regenerated
    # using the latest application's defaults. No legacy executor is selected.
    config['promptVersion']='motion-author-recorded';config['capabilityVersion']='motion-recorded'
    validate_configuration(config,{})
    changed=deepcopy(config);changed['output']['width']=960
    with pytest.raises(ContractError):validate_configuration(changed,{})


def test_completed_response_only_resumes_local_stages_and_not_uncertain_remote(fixture_state):
    _,job=task_pair(fixture_state,'interrupted');config=policy()
    job['checkpoint']={'stage':'checking','attempt':1,'recovery':{'mode':'continue_motion'},'motionGeneration':checkpoint(config)}
    job['submission']={'state':'accepted','remoteTaskId':None}
    assert recovery_reason(job) is None
    for state in ['submitting','unknown']:
        bad=deepcopy(job);bad['submission']['state']=state
        assert recovery_reason(bad)=='JOB_RECONCILIATION_REQUIRED'
    bad=deepcopy(job);bad['checkpoint']['motionGeneration']['rounds'][0].update(state='unknown',response=None)
    assert recovery_reason(bad)=='MOTION_GENERATION_RESPONSE_MISSING'
    bad=deepcopy(job);bad['checkpoint'].pop('motionGeneration')
    with pytest.raises(ContractError,match='MOTION_GENERATION_HISTORY'):validate_update(job,bad)


def test_frozen_motion_inputs_and_checkpoint_persist_on_both_hosts(runtime,fixture_state):
    r=runtime;pid,nid=new_node(r);state=r.projects.read(pid)
    node=state['nodes'][0];doc=state['editorDocuments'][0];spec=state['generationSpecs'][0]
    snapshot,job=task_pair(fixture_state,'running')
    snapshot.update(projectId=pid,targetNode={'nodeId':nid,'kind':'motion','title':node['title']},resolvedInputs=[])
    snapshot['configuration'].update(spec=spec,motionGeneration=configuration(spec['parameters'],
        working_document={'id':doc['id'],'revision':doc['revision']},font_fingerprint=FP))
    snapshot['configuration']['model'].pop('settingsBinding',None)
    snapshot['adoptionGuard']={'selectionRevision':node['selectionRevision'],'runEpoch':node['runEpoch'],
        'configurationVersions':[{'objectType':'generation_spec','id':spec['id'],'revision':spec['revision']},
                                 {'objectType':'editor_document','id':doc['id'],'revision':doc['revision']}]}
    snapshot['inputFingerprint']=snapshot_fingerprint(snapshot)
    changed=deepcopy(snapshot);changed['configuration']['motionGeneration']['fontFingerprint']='sha256:'+'b'*64
    assert snapshot_fingerprint(changed)!=snapshot['inputFingerprint']
    forged=deepcopy(snapshot);foreign=str(uuid4())
    forged['configuration']['motionGeneration']['workingDocument']['id']=foreign
    forged['adoptionGuard']['configurationVersions'][-1]['id']=foreign
    forged['inputFingerprint']=snapshot_fingerprint(forged)
    with pytest.raises(ContractError,match='MOTION_GENERATION_BASELINE'):
        with r.projects.open(pid).transaction() as tx:tx.insert('inputSnapshots',forged)
    job.update(projectId=pid,targetNodeId=nid,checkpoint={'stage':'checking','attempt':1,
        'motionGeneration':checkpoint(snapshot['configuration']['motionGeneration'])})
    with r.projects.open(pid).transaction() as tx:
        tx.insert('inputSnapshots',snapshot);tx.insert('jobs',job)
    r.projects.close_all()
    actual=r.projects.read(pid)
    assert actual['inputSnapshots'][0]==snapshot and actual['jobs'][0]==job
    original=deepcopy(actual)
    bad=deepcopy(job);bad['revision']+=1;bad['checkpoint']['motionGeneration']['rounds'][0]['requestId']=str(uuid4())
    with pytest.raises(ContractError,match='MOTION_GENERATION_HISTORY'):
        with r.projects.open(pid).transaction() as tx:tx.update('jobs',bad,job['revision'])
    assert r.projects.read(pid)==original
    assert not query(r,pid,'creation.preflight',nodeId=nid)['executionAvailable']
    impact=query(r,pid,'nodes.delete_preview',nodeIds=[nid])['impact']
    result=submit(r,pid,'nodes.delete',{'nodeIds':[nid],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])
    assert result['outcome']=='applied',result
    r.projects.close_all()
    retained=r.projects.read(pid)
    assert retained['jobs']==[job] and retained['inputSnapshots']==[snapshot] and not retained['nodes']
