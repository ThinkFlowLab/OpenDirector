from copy import deepcopy
from itertools import product

import pytest
from opendirector_contracts import ContractCatalog, ContractError
from opendirector_backend.modules.jobs.rules import (
    actions, adoption_reasons, holds_resources, validate_control, validate_record, validate_update,
)
from .job_fixtures import task_pair
from .test_project_store import fixture_state, store, populate
from opendirector_backend.modules.jobs.queries import bucket


CAPABILITIES = {'cancel':True,'reconcile':True,
                'resumeModes':['restart_local','poll_remote','register_outputs']}
STATES = ['queued','running','interrupted','succeeded','failed','cancelled']
# Independent expected behavior, rather than deriving expectations from the implementation.
ALLOWED = {('queued','running'),('queued','cancelled'),('running','interrupted'),
           ('running','succeeded'),('running','failed'),('running','cancelled'),
           ('interrupted','running'),('interrupted','succeeded'),('interrupted','failed'),
           ('interrupted','cancelled')}


def record(state, status):
    _, job = task_pair(state, status)
    if status == 'interrupted':
        job['checkpoint'] = {'stage':'execute','attempt':1,'recovery':{'mode':'restart_local'}}
    if status in {'succeeded','failed','cancelled'}:
        job['finishedAt'] = job['updatedAt']
    if status == 'succeeded':
        job.update(progress=1, outputs=deepcopy(state['jobs'][0]['outputs']))
    if status == 'failed':
        job['error'] = {'code':'EXECUTION_FAILED','message':'isolated failure'}
    if status == 'cancelled':
        job['cancelRequested'] = True
    return job


@pytest.mark.parametrize('source,target', list(product(STATES, repeat=2)))
def test_complete_transition_matrix(fixture_state, source, target):
    before = record(fixture_state, source)
    after = deepcopy(before)
    if source != target:
        candidate = record(fixture_state, target)
        for key in ['status','phase','progress','error','cancelRequested','finishedAt']:
            after[key] = candidate[key]
        if target == 'running':
            after['startedAt'] = after['acceptedAt']
        if target == 'succeeded':
            after['outputs'] = candidate['outputs']
        if source == 'interrupted' and target == 'running':
            after['checkpoint']['attempt'] = 2
    if source == target or (source,target) in ALLOWED:
        validate_update(before,after)
    else:
        with pytest.raises(ContractError,match='JOB_INVALID_TRANSITION'):
            validate_update(before,after)


@pytest.mark.parametrize('status', STATES)
def test_action_projections_validate_and_do_not_mutate(fixture_state,status):
    job = record(fixture_state,status); original = deepcopy(job)
    value = {'job':job,'actions':actions(job,CAPABILITIES),'holdsResources':holds_resources(job)}
    ContractCatalog.builtin().validate('urn:opendirector:contracts:v1:jobs#/$defs/Observation',value)
    assert job == original
    assert value['actions']['cancel']['available'] == (status not in {'succeeded','failed','cancelled'})
    assert value['actions']['resume']['available'] == (status == 'interrupted')
    assert value['holdsResources'] == (status not in {'succeeded','failed','cancelled'})


@pytest.mark.parametrize('submission,cancellation', [('unknown','not_requested'),('submitting','not_requested'),
                                                    ('accepted','unknown'),('accepted','requested')])
def test_unknown_or_pending_remote_work_never_releases_resources_or_resubmits(fixture_state,submission,cancellation):
    job = record(fixture_state,'interrupted')
    job['submission'] = {'state':submission,'remoteTaskId':'remote-original'}
    job['remoteCancellation'] = cancellation
    value = actions(job,CAPABILITIES)
    assert value['reconcile']['available']
    assert not value['resume']['available'] and not value['cancel']['available']
    for status in ['succeeded','failed','cancelled']:
        job['status'] = status
        assert holds_resources(job)


@pytest.mark.parametrize('mode,submission,remote_id,allowed', [
    ('restart_local','not_submitted',None,True),
    ('restart_local','accepted','remote-original',False),
    ('poll_remote','accepted','remote-original',True),
    ('poll_remote','accepted',None,False),
    ('poll_remote','unknown','remote-original',False),
    ('register_outputs','accepted',None,True),
])
def test_resume_requires_matching_basis_and_executor(fixture_state,mode,submission,remote_id,allowed):
    job = record(fixture_state,'interrupted')
    job['submission'] = {'state':submission,'remoteTaskId':remote_id}
    basis = {'mode':mode}
    if mode == 'register_outputs':basis['publicationIds'] = [job['id']]
    job['checkpoint']['recovery'] = basis
    assert actions(job,CAPABILITIES)['resume']['available'] == allowed
    assert not actions(job,None)['resume']['available']
    assert not actions(job,{**CAPABILITIES,'resumeModes':[]})['resume']['available']
    job['cancelRequested'] = True
    if mode=='register_outputs':assert actions(job,CAPABILITIES)['resume']['available']
    else:assert actions(job,CAPABILITIES)['resume']['reason'] == 'CANCELLATION_PENDING'


def test_no_checkpoint_no_fake_resume_and_cancel_capability_is_honest(fixture_state):
    job = record(fixture_state,'interrupted'); job['checkpoint'] = None
    assert actions(job,CAPABILITIES)['resume']['reason'] == 'JOB_RECOVERY_BASIS_MISSING'
    assert actions(job,{'cancel':False,'reconcile':False,'resumeModes':[]})['cancel']['available']
    assert actions(job,None)['cancel']['available']
    job['submission']={'state':'accepted','remoteTaskId':'original-remote'}
    assert actions(job,{'cancel':False,'reconcile':False,'resumeModes':[]})['cancel']['reason'] == 'JOB_CANCEL_UNSUPPORTED'
    assert actions(job,None)['cancel']['reason'] == 'EXECUTOR_UNAVAILABLE'
    job = record(fixture_state,'queued')
    assert actions(job,None)['cancel']['available']
    job['cancelRequested'] = True
    assert actions(job,CAPABILITIES)['cancel']['reason'] == 'CANCELLATION_PENDING'


def test_live_submitting_and_registration_are_active_but_interrupted_work_needs_attention(fixture_state):
    job=record(fixture_state,'running');job.update(error=None,dispatch={'state':'ready','reason':None})
    job['submission']={'state':'submitting','remoteTaskId':None}
    assert bucket(job)=='active' and not actions(job,CAPABILITIES)['reconcile']['available']
    job.update(phase='awaiting_registration',submission={'state':'accepted','remoteTaskId':None},
        checkpoint={'stage':'awaiting_registration','attempt':1,'executionOutcome':'completed',
                    'recovery':{'mode':'register_outputs','publicationIds':[job['id']]}})
    assert bucket(job)=='active'
    assert all(not v['available'] and v['reason']=='JOB_REGISTRATION_IN_PROGRESS' for v in actions(job,CAPABILITIES).values())
    job.update(status='interrupted',dispatch={'state':'held','reason':'registration_failed'})
    job['checkpoint']['registrationError']={'code':'DISK_FULL','message':'磁盘空间不足'}
    assert bucket(job)=='attention' and actions(job,{**CAPABILITIES,'resumeModes':['register_outputs']})['resume']['available']
    assert holds_resources(job)


def test_storage_rejects_terminal_regression_and_rolls_back_other_mutations(store,fixture_state):
    session = populate(store,fixture_state); before = session.snapshot()
    job = deepcopy(before['jobs'][0]); job.update(status='running',finishedAt=None,revision=job['revision']+1)
    with pytest.raises(ContractError,match='JOB_INVALID_TRANSITION'):
        with session.transaction() as tx:
            tx.rename('must roll back',before['project']['revision'])
            tx.update('jobs',job,job['revision']-1)
    assert session.snapshot() == before
    session.close()


@pytest.mark.parametrize('field,value,code', [
    ('executorKey','other-executor','JOB_IDENTITY_IMMUTABLE'),
    ('acceptedAt','2026-11-06T00:00:00Z','JOB_IDENTITY_IMMUTABLE'),
    ('outputs',[],'JOB_OUTPUT_IMMUTABLE'),
    ('phase','restarting','JOB_TERMINAL_FACT_IMMUTABLE'),
    ('submission',{'state':'accepted','remoteTaskId':'different-task'},'JOB_REMOTE_ID_IMMUTABLE'),
    ('submission',{'state':'not_submitted','remoteTaskId':None},'JOB_REMOTE_ID_IMMUTABLE'),
])
def test_storage_preserves_identity_and_terminal_output_facts(store,fixture_state,field,value,code):
    session = populate(store,fixture_state); before = session.snapshot()
    job = deepcopy(before['jobs'][0]); job[field] = value; job['revision'] += 1
    # An empty output set is rejected structurally before cross-record update checks.
    expected = 'SCHEMA_VALIDATION_FAILED' if field == 'outputs' else code
    with pytest.raises(ContractError,match=expected):
        with session.transaction() as tx:tx.update('jobs',job,job['revision']-1)
    assert session.snapshot() == before
    session.close()


def test_frozen_input_cannot_be_updated_or_deleted(store,fixture_state):
    session = populate(store,fixture_state); before = session.snapshot()
    snapshot = deepcopy(before['inputSnapshots'][0]); snapshot['targetNode']['title'] = 'changed'
    for delete in [False,True]:
        with pytest.raises(ContractError,match='IMMUTABLE_RECORD'):
            with session.transaction() as tx:
                if delete:tx.delete('inputSnapshots',snapshot['id'],1)
                else:tx.update('inputSnapshots',snapshot,1)
        assert session.snapshot() == before
    session.close()


def test_safe_resume_increments_attempt_on_original_job_and_reopens(store,fixture_state):
    session = populate(store,fixture_state)
    snapshot,job = task_pair(fixture_state,'running')
    with session.transaction() as tx:
        tx.insert('inputSnapshots',snapshot);tx.insert('jobs',job)
    with session.transaction() as tx:
        job.update(status='interrupted',revision=2,
                   checkpoint={'stage':'execute','attempt':1,'recovery':{'mode':'restart_local'}})
        tx.update('jobs',job,1)
    with session.transaction() as tx:
        job.update(status='running',revision=3)
        job['checkpoint']['attempt'] = 2
        tx.update('jobs',job,2)
    pid = session.project_id; session.close()
    reopened = store.open(pid)
    saved = reopened.snapshot()
    assert next(j for j in saved['jobs'] if j['id']==job['id']) == job
    assert next(s for s in saved['inputSnapshots'] if s['id']==snapshot['id']) == snapshot
    reopened.close()


@pytest.mark.parametrize('change,code', [('attempt','JOB_INVALID_ATTEMPT'),('unsafe','JOB_RESUME_UNSAFE'),
                                       ('cancel','JOB_CANCEL_REGRESSION'),('output','JOB_OUTPUT_IMMUTABLE')])
def test_attempt_cancel_and_output_guards(fixture_state,change,code):
    before = record(fixture_state,'interrupted'); after = deepcopy(before)
    if change == 'attempt':
        after['status'] = 'running'  # Attempt must advance for an explicit continuation.
    elif change == 'unsafe':
        before['submission']['state'] = 'unknown'
        after = deepcopy(before);after['status']='running';after['checkpoint']['attempt']=2
    elif change == 'cancel':
        before['cancelRequested'] = True
    else:
        before['outputs'] = deepcopy(fixture_state['jobs'][0]['outputs'])
    with pytest.raises(ContractError,match=code):validate_update(before,after)


@pytest.mark.parametrize('mutation,code', [('kind','JOB_INPUT_MISMATCH'),('duplicate','DUPLICATE_OUTPUT_SLOT'),
                                         ('slot','JOB_OUTPUT_MISMATCH'),('cycle','JOB_RETRY_CYCLE')])
def test_cross_record_evidence_is_validated_atomically(store,fixture_state,mutation,code):
    state = deepcopy(fixture_state)
    job = state['jobs'][0]
    if mutation == 'kind':job['kind']='media_edit'
    if mutation == 'duplicate':job['outputs'].append(deepcopy(job['outputs'][0]))
    if mutation == 'slot':job['outputs'][0]['outputIndex']=99
    if mutation == 'cycle':job['retryOfJobId']=job['id']
    store.create(state['project']);session=store.open(state['project']['id']);before=session.snapshot()
    with pytest.raises(ContractError,match=code):
        with session.transaction() as tx:
            for definition in store.registry.definitions():
                for value in state[definition['collection']]:tx.insert(definition['collection'],value)
    assert session.snapshot()==before
    session.close()


def test_timestamp_and_cancel_confirmation_facts(fixture_state):
    job = record(fixture_state,'running')
    job['startedAt'] = '2026-11-06T00:00:00Z'
    with pytest.raises(ContractError,match='JOB_TIMESTAMP_ORDER'):validate_record(job)
    job = record(fixture_state,'cancelled'); job['cancelRequested']=False
    with pytest.raises(ContractError,match='JOB_CANCEL_NOT_REQUESTED'):validate_record(job)


def test_control_preconditions_recheck_version_ownership_and_current_availability(fixture_state):
    catalog = ContractCatalog.builtin();job=record(fixture_state,'queued')
    command = {'contractVersion':1,'operationId':job['operationId'],'projectId':job['projectId'],
               'command':'job.cancel','payload':{'jobId':job['id']},
               'expectedVersions':[{'objectType':'job','id':job['id'],'revision':job['revision']}]}
    validate_control(command,job,catalog=catalog)
    job['revision']+=1
    with pytest.raises(ContractError,match='REVISION_CONFLICT'):validate_control(command,job,catalog=catalog)
    command['expectedVersions'][0]['revision']=job['revision']
    job['cancelRequested']=True
    with pytest.raises(ContractError,match='CANCELLATION_PENDING'):validate_control(command,job,catalog=catalog)
    job['cancelRequested']=False
    command['projectId']=job['id']
    with pytest.raises(ContractError,match='CROSS_PROJECT_OBJECT'):validate_control(command,job,catalog=catalog)
    command['projectId']=job['projectId'];command['expectedVersions'][0]['id']=job['operationId']
    with pytest.raises(ContractError,match='JOB_CONTROL_TARGET_MISMATCH'):validate_control(command,job,catalog=catalog)


def test_cancel_completion_race_preserves_completion_without_claiming_cancelled(fixture_state):
    before=record(fixture_state,'running');before['cancelRequested']=True
    after=deepcopy(before)
    after.update(status='succeeded',phase='complete',progress=1,finishedAt=before['updatedAt'],
                 outputs=deepcopy(fixture_state['jobs'][0]['outputs']))
    validate_update(before,after)
    validate_record(after)
    assert after['cancelRequested'] and actions(after,CAPABILITIES)['cancel']['reason']=='JOB_FINISHED'


@pytest.mark.parametrize('state',['accepted','unknown'])
def test_known_or_unknown_remote_submission_cannot_be_sent_again(fixture_state,state):
    before=record(fixture_state,'running');before['submission']={'state':state,'remoteTaskId':None}
    after=deepcopy(before);after['submission']['state']='submitting'
    with pytest.raises(ContractError,match='JOB_SUBMISSION_REGRESSION'):validate_update(before,after)


def test_definitive_rejection_can_release_occupation_but_timeout_cannot(fixture_state):
    before=record(fixture_state,'running');before['submission']['state']='submitting'
    after=deepcopy(before)
    after.update(status='failed',finishedAt=after['updatedAt'],
                 error={'code':'REMOTE_SUBMISSION_REJECTED','message':'authoritative rejection'})
    after['submission']['state']='not_submitted'
    validate_update(before,after)
    assert not holds_resources(after)
    after['error']['code']='TIMEOUT'
    with pytest.raises(ContractError,match='JOB_SUBMISSION_REGRESSION'):validate_update(before,after)


def test_queued_cancel_request_prevents_later_start(fixture_state):
    before=record(fixture_state,'queued');before['cancelRequested']=True
    after=deepcopy(before);after.update(status='running',startedAt=before['acceptedAt'])
    with pytest.raises(ContractError,match='CANCELLATION_PENDING'):validate_update(before,after)


def test_adoption_ignores_layout_but_guards_user_changes_and_newer_run(fixture_state):
    snapshot = fixture_state['inputSnapshots'][0]
    node = deepcopy(next(n for n in fixture_state['nodes'] if n['id']==snapshot['targetNode']['nodeId']))
    node.update(locked=False,selectionRevision=snapshot['adoptionGuard']['selectionRevision'],
                runEpoch=snapshot['adoptionGuard']['runEpoch'])
    kwargs = {'configuration_versions':snapshot['adoptionGuard']['configurationVersions'],
              'input_fingerprint':snapshot['inputFingerprint']}
    assert adoption_reasons(snapshot,node,**kwargs)==[]
    node['revision']+=1;node['title']='renamed';node['presentation']['x']+=100
    assert adoption_reasons(snapshot,node,**kwargs)==[]
    assert adoption_reasons(snapshot,None,**kwargs)==['TARGET_DELETED']
    node['locked']=True;node['selectionRevision']+=1;node['runEpoch']+=1
    assert adoption_reasons(snapshot,node,configuration_versions=[],input_fingerprint='different')==[
        'TARGET_LOCKED','SELECTION_CHANGED','RUN_SUPERSEDED','CONFIGURATION_CHANGED','INPUTS_CHANGED']


@pytest.mark.parametrize('mutation,code',[('duplicate','DUPLICATE_OUTPUT_CHECK'),
    ('fingerprint','JOB_OUTPUT_CHECK_MISMATCH'),('outcome','JOB_COMPLETION_EVIDENCE_INVALID')])
def test_registered_output_checks_and_completion_evidence_are_validated(store,fixture_state,mutation,code):
    state=deepcopy(fixture_state);job=state['jobs'][0];output=job['outputs'][0]
    check={'manifestId':job['id'],'outputIndex':output['outputIndex'],'fingerprint':output['asset']['fingerprint'],
           'status':'passed','error':None}
    job['checkpoint']={'stage':'completed','attempt':1,'executionOutcome':'completed','outputChecks':[check]}
    if mutation=='duplicate':job['checkpoint']['outputChecks'].append(deepcopy(check))
    if mutation=='fingerprint':check['fingerprint']='sha256:'+'0'*64
    if mutation=='outcome':job['checkpoint']['executionOutcome']='failed'
    with pytest.raises(ContractError,match=code):store.registry.validate(state)


def test_recorded_output_checks_cannot_be_removed_on_interrupted_task(fixture_state):
    before=record(fixture_state,'interrupted')
    before['checkpoint']['outputChecks']=[{'manifestId':before['id'],'outputIndex':0,
        'fingerprint':'sha256:'+'0'*64,'status':'failed','error':{'code':'INVALID_MEDIA','message':'bad'}}]
    after=deepcopy(before);after['checkpoint']['outputChecks']=[]
    with pytest.raises(ContractError,match='JOB_OUTPUT_CHECK_IMMUTABLE'):validate_update(before,after)
