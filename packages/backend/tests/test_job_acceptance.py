"""Real admission transactions with a test-only binding, never a model call."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from threading import Barrier
from uuid import UUID, uuid4
from io import BytesIO
import json
import subprocess
import sys

import pytest
from opendirector_contracts import ContractError
from opendirector_contracts.catalog import data_directory, loads
from opendirector_backend.kernel.commands import CommandDispatcher, ReceiptUnknown
from opendirector_backend.modules.jobs.acceptance import GenerationAcceptance, GenerationAdmission, GenerationAdmissions
from opendirector_backend.modules.jobs.inputs import snapshot_fingerprint
from opendirector_local.bootstrap import create_runtime
from .test_node_content import create, current, request, version, text_request, png
from .test_references import add, remove_ref

CONFIG = 'ab2d535e-a326-463a-8749-af22b6f7f89c'
PARAMETERS = 'urn:opendirector:test:admission-parameters'
MODEL = {'adapterKey':'controlled-only','adapterVersion':'1.0','modelId':'controlled-model',
         'capabilityKey':'controlled.generate','publicEndpoint':'https://invalid.example/v1'}


@pytest.fixture
def harness():
    r=create_runtime(generation_adapters=())
    catalog=r.projects.store.registry.catalog.extend([{
        '$schema':'https://json-schema.org/draft/2020-12/schema','$id':PARAMETERS,
        '$defs':{'Parameters':{'type':'object','properties':{'temperature':{'type':'number','minimum':0,'maximum':1}},
                              'required':['temperature'],'additionalProperties':False}}}])
    profiles=[GenerationAdmission(kind,CONFIG,deepcopy(MODEL),'controlled-only.generate.v1',
                                  'controlled.parameters.v1',PARAMETERS+'#/$defs/Parameters')
              for kind in ['text','image','video','audio']]
    admissions=GenerationAdmissions(catalog,profiles)
    service=GenerationAcceptance(r.projects,r.assets,r.nodes,admissions)
    dispatcher=CommandDispatcher(r.projects,[*r.commands.definitions.values(),*service.definitions()])
    dispatcher.lifecycle=r.recycle
    yield SimpleNamespace(r=r,service=service,dispatcher=dispatcher,catalog=catalog,profiles=profiles)
    r.archives.close();r.processes.shutdown();r.projects.close_all()


def target(h,kind='text'):
    r=h.r;pid,node=create(r,kind)
    payload={'nodeId':node['id'],'specId':None,'promptParts':[{'type':'text','text':'生成内容'}],
             'modelBinding':None,'parameterSchemaKey':None,'parameters':{}}
    out=r.commands.submit(request(pid,'generation.save',payload,[version(node)]))
    assert out['outcome']=='applied',out
    # Fixture-only saved model block. Production model selection stays in M4.
    spec=r.projects.read(pid)['generationSpecs'][0]
    with r.projects.open(pid).transaction() as tx:
        tx.update('generationSpecs',{**spec,'revision':spec['revision']+1,
            'modelBinding':{'modelConfigId':CONFIG,'modelId':MODEL['modelId'],'capabilityKey':MODEL['capabilityKey']},
            'parameterSchemaKey':'controlled.parameters.v1','parameters':{'temperature':0.4}},spec['revision'])
    return pid,current(r,pid,node['id'])


def submission(h,pid,nid):
    state=h.r.projects.read(pid);node=next(n for n in state['nodes'] if n['id']==nid)
    spec=next(s for s in state['generationSpecs'] if s['id']==node['binding']['generationSpecId'])
    return request(pid,'creation.submit',{'nodeId':nid,'source':'generation','specId':spec['id']},
                   [version(node),version(spec,'generation_spec')])


def source(h,pid,text='参考正文'):
    _,node=create(h.r,'text',pid)
    assert h.r.commands.submit(text_request(pid,node,text))['outcome']=='applied'
    return current(h.r,pid,node['id'])


def prepared_hook(h,callback):
    definition=h.dispatcher.definitions['creation.submit'];original=definition.prepare
    def prepare(command,digest):
        prepared=original(command,digest)
        try:callback(command,prepared)
        except BaseException:prepared.close();raise
        return prepared
    h.dispatcher.definitions['creation.submit']=replace(definition,prepare=prepare)


def operation(h,pid,command):
    return h.dispatcher.operation({'contractVersion':1,'projectId':pid,'query':'operation.get',
                                   'payload':{'operationId':command['operationId']}})


@pytest.mark.parametrize('kind,origin',[('text','ui'),('image','cli'),('video','agent'),('audio','system')])
def test_acceptance_is_one_atomic_change_without_results_and_replays_after_reopen(harness,kind,origin):
    h=harness;r=h.r;pid,node=target(h,kind);before=r.projects.read(pid)
    command=submission(h,pid,node['id']);out=h.dispatcher.submit(command,origin=origin)
    assert out['outcome']=='accepted',out
    after=r.projects.read(pid);job=after['jobs'][0];snapshot=after['inputSnapshots'][0]
    assert UUID(job['id']).version==UUID(snapshot['id']).version==4
    assert after['changeCursor']==before['changeCursor']+1==out['changeCursor']
    # Non-undoable generation also updates the delivered canvas history state
    # (including redo-branch invalidation) in this same public change set.
    assert {c['objectType'] for c in out['changes']}=={'node','job','input_snapshot','history_state'}
    assert out['jobIds']==[job['id']] and out['location']=={'nodeId':node['id'],'jobId':job['id'],'resultVersionId':None}
    assert job['status']==job['phase']=='queued' and job['progress'] is None
    assert job['startedAt'] is job['finishedAt'] is job['checkpoint'] is job['error'] is None
    assert not job['cancelRequested'] and job['submission']=={'state':'not_submitted','remoteTaskId':None}
    latest=current(r,pid,node['id'])
    assert latest['runEpoch']==snapshot['adoptionGuard']['runEpoch']==node['runEpoch']+1
    assert latest['revision']==node['revision']+1 and latest['selectionRevision']==node['selectionRevision']
    assert latest['binding']==node['binding'] and latest['currentResultVersionId']==node['currentResultVersionId']
    assert snapshot['inputFingerprint']==snapshot_fingerprint(snapshot)
    assert snapshot['configuration']['model']==MODEL
    for field in ['assets','resultVersions','adoptionRecords','generationSpecs','references']:
        assert after[field]==before[field]
    assert h.dispatcher.submit(command)==out and operation(h,pid,command)['receipt']==out
    r.projects.close_all()
    assert r.projects.read(pid)==after
    # Durable replay precedes current capability availability, including a fresh runtime.
    assert r.commands.submit(command)==out
    code='''from opendirector_local.bootstrap import create_runtime
import json,sys
r=create_runtime(generation_adapters=())
try: print(json.dumps(r.commands.submit(json.loads(sys.argv[1]))))
finally: r.archives.close();r.processes.shutdown();r.projects.close_all()
'''
    result=subprocess.run([sys.executable,'-c',code,json.dumps(command)],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)==out


def test_all_references_freeze_even_without_tokens_and_later_changes_do_not_rewrite(harness):
    h=harness;r=h.r;pid,node=target(h);a=source(h,pid);b=source(h,pid,'另一个参考')
    one=add(r,pid,a['id'],node['id']);two=add(r,pid,b['id'],node['id'])
    spec=r.projects.read(pid)['generationSpecs'][0]
    with r.projects.open(pid).transaction() as tx:
        tx.update('generationSpecs',{**spec,'revision':spec['revision']+1,'promptParts':[
            {'type':'reference','referenceId':one['id']},{'type':'text','text':' 再次 '},
            {'type':'reference','referenceId':one['id']}]},spec['revision'])
    out=h.dispatcher.submit(submission(h,pid,node['id']));assert out['outcome']=='accepted',out
    frozen=deepcopy(r.projects.read(pid)['inputSnapshots'][0])
    assert [row['referenceId'] for row in frozen['resolvedInputs']]==[one['id'],two['id']]
    assert [row['sourceTrace']['resultVersionId'] for row in frozen['resolvedInputs']]==[
        a['currentResultVersionId'],b['currentResultVersionId']]
    assert r.commands.submit(text_request(pid,a,'新的上游内容'))['outcome']=='applied'
    assert r.commands.submit(remove_ref(r,pid,two))['outcome']=='applied'
    spec=r.projects.read(pid)['generationSpecs'][0]
    with r.projects.open(pid).transaction() as tx:
        tx.update('generationSpecs',{**spec,'revision':spec['revision']+1,'parameters':{'temperature':0.9}},spec['revision'])
    assert r.projects.read(pid)['inputSnapshots']==[frozen]
    aid=frozen['resolvedInputs'][0]['asset']['assetId']
    impact=r.assets.deletions.preview(r.projects.read(pid),[aid])
    assert not impact['allowed'] and impact['items'][0]['activeJobIds']==out['jobIds']
    assert r.projects.open(pid).usages('assets',aid)
    assert not r.assets.deletions.readers


def test_file_checks_are_outside_write_transaction_and_leases_last_through_commit(harness,monkeypatch):
    h=harness;r=h.r;pid,node=target(h);a=source(h,pid);add(r,pid,a['id'],node['id'])
    original=r.assets.open_content;seen=[]
    def open_content(*args):
        assert not r.projects.open(pid).active
        value=original(*args);seen.append(value);return value
    monkeypatch.setattr(r.assets,'open_content',open_content)
    definition=h.dispatcher.definitions['creation.submit'];accept=definition.handler
    def handle(tx,command,prepared):
        assert r.assets.deletions.readers
        return accept(tx,command,prepared)
    h.dispatcher.definitions['creation.submit']=replace(definition,handler=handle)
    assert h.dispatcher.submit(submission(h,pid,node['id']))['outcome']=='accepted'
    assert seen and all(content.handle.closed for content in seen) and not r.assets.deletions.readers


@pytest.mark.parametrize('case,code',[
    ('locked','NODE_LOCKED'),('material','CREATION_MODE_CONFLICT'),('no_model','MODEL_NOT_CONFIGURED'),
    ('bad_parameters','INVALID_PARAMETERS'),('schema_changed','PARAMETER_SCHEMA_CHANGED'),
    ('missing_versions','VERSION_REQUIRED'),('stale_version','VERSION_CONFLICT'),
    ('wrong_spec','GENERATION_SPEC_CHANGED'),('document','CAPABILITY_UNAVAILABLE'),
    ('blank_reference','INPUT_NOT_READY'),('empty_text','INPUT_NOT_READY'),
    ('deleted_asset','ASSET_DELETED'),('missing_file','ASSET_FILE_MISSING'),('corrupt_file','ASSET_FILE_CORRUPT'),
])
def test_invalid_submission_has_durable_rejection_and_no_partial_business_state(harness,case,code):
    h=harness;r=h.r;pid,node=target(h)
    if case in {'blank_reference','empty_text','deleted_asset','missing_file','corrupt_file'}:
        a=source(h,pid)
        if case=='blank_reference':_,a=create(r,'text',pid)
        if case=='empty_text':assert r.commands.submit(text_request(pid,a,''))['outcome']=='applied'
        if case not in {'blank_reference','empty_text'}:
            state=r.projects.read(pid);aid=next(v['asset']['assetId'] for v in state['resultVersions'] if v['id']==a['currentResultVersionId'])
            if case=='deleted_asset':
                impact=r.assets.deletions.preview(state,[aid])
                assert r.commands.submit(request(pid,'assets.delete',{'assetIds':[aid],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions']))['outcome']=='applied'
            elif case=='missing_file':(r.projects.store.directory(pid)/'assets'/aid).unlink()
            else:(r.projects.store.directory(pid)/'assets'/aid).write_bytes(b'corrupt')
        add(r,pid,a['id'],node['id'])
    if case=='locked':
        with r.projects.open(pid).transaction() as tx:
            n=tx.get('nodes',node['id'])
            tx.update('nodes',{**n,'revision':n['revision']+1,'locked':True},n['revision'])
    if case=='material':
        _,node=create(r,'image',pid)
        upload=r.assets.upload(pid,'image',BytesIO(png()))
        imported=r.commands.submit(request(pid,'node.import_file',{'nodeId':node['id'],
            'importToken':upload['importToken'],'name':'material.png','incomingPolicy':'reject',
            'impactFingerprint':None},[version(node)]))
        assert imported['outcome']=='applied',imported
        node=current(r,pid,node['id'])
    if case in {'no_model','bad_parameters','schema_changed'}:
        with r.projects.open(pid).transaction() as tx:
            spec=tx.snapshot()['generationSpecs'][0]
            patch={'modelBinding':None,'parameterSchemaKey':None,'parameters':{}} if case=='no_model' else (
                {'parameters':{'temperature':True}} if case=='bad_parameters' else {'parameterSchemaKey':'changed'})
            tx.update('generationSpecs',{**spec,**patch,'revision':spec['revision']+1},spec['revision'])
    command=(request(pid,'creation.submit',{'nodeId':node['id'],'source':'generation','specId':str(uuid4())},
                     [version(node)]) if case=='material' else submission(h,pid,node['id']))
    if case=='missing_versions':command['expectedVersions']=[]
    if case=='stale_version':command['expectedVersions'][0]['revision']-=1
    if case=='wrong_spec':command['payload']['specId']=str(uuid4())
    if case=='document':command['payload']={'nodeId':node['id'],'source':'document','documentId':str(uuid4())}
    before=r.projects.read(pid);out=h.dispatcher.submit(command)
    assert out['outcome']=='rejected' and out['error']['code']==code,out
    assert not out['jobIds'] and r.projects.read(pid)==before
    assert not r.assets.deletions.readers and h.dispatcher.submit(command)==out


@pytest.mark.parametrize('duplicate',[True,False])
def test_concurrent_submission_accepts_once_at_one_baseline(harness,duplicate):
    h=harness;pid,node=target(h);barrier=Barrier(2)
    command=submission(h,pid,node['id']);other=deepcopy(command)
    if not duplicate:other['operationId']=str(uuid4())
    prepared_hook(h,lambda *_:barrier.wait(timeout=20))
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(h.dispatcher.submit,[command,other]))
    if duplicate:assert results[0]==results[1]
    else:assert sorted(o['outcome'] for o in results)==['accepted','rejected']
    state=h.r.projects.read(pid)
    assert len(state['jobs'])==len(state['inputSnapshots'])==1 and current(h.r,pid,node['id'])['runEpoch']==1


@pytest.mark.parametrize('change,expected',[('content','INPUT_CHANGED'),('reference','VERSION_CONFLICT'),('rename',None)])
def test_acceptance_rechecks_current_inputs_but_ignores_source_display_changes(harness,change,expected):
    h=harness;r=h.r;pid,node=target(h);a=source(h,pid);ref=add(r,pid,a['id'],node['id'])
    command=submission(h,pid,node['id'])
    def mutate(*_):
        if change=='content':out=r.commands.submit(text_request(pid,a,'已变化'))
        elif change=='reference':out=r.commands.submit(remove_ref(r,pid,ref))
        else:out=r.commands.submit(request(pid,'node.rename',{'nodeId':a['id'],'title':'新的来源名称'},[version(a)]))
        assert out['outcome']=='applied',out
    prepared_hook(h,mutate)
    out=h.dispatcher.submit(command)
    if expected:
        assert out['error']['code']==expected,out
        assert not r.projects.read(pid)['jobs'] and current(r,pid,node['id'])['runEpoch']==0
    else:
        assert out['outcome']=='accepted',out
        assert r.projects.read(pid)['inputSnapshots'][0]['resolvedInputs'][0]['sourceTrace']['title']=='新的来源名称'
    assert not r.assets.deletions.readers


@pytest.mark.parametrize('table,event',[('records_inputSnapshots','INSERT'),('records_jobs','INSERT'),
                                       ('records_nodes','UPDATE'),('operations','INSERT')])
def test_write_fault_rolls_back_task_snapshot_epoch_and_receipt_then_retries_original(harness,table,event):
    h=harness;r=h.r;pid,node=target(h);a=source(h,pid);add(r,pid,a['id'],node['id'])
    command=submission(h,pid,node['id']);session=r.projects.open(pid);before=session.snapshot()
    session.connection.execute(f'CREATE TEMP TRIGGER fail_admission BEFORE {event} ON "{table}" BEGIN SELECT RAISE(ABORT,\'fault\'); END')
    with pytest.raises(ReceiptUnknown):h.dispatcher.submit(command)
    assert session.snapshot()==before and operation(h,pid,command)['status']=='not_found'
    assert not r.assets.deletions.readers
    session.connection.execute('DROP TRIGGER fail_admission')
    out=h.dispatcher.submit(command)
    assert out['outcome']=='accepted' and len(session.snapshot()['jobs'])==1
    assert h.dispatcher.submit(command)==out


def test_lost_reply_finds_committed_task_without_second_acceptance(harness,monkeypatch):
    h=harness;r=h.r;pid,node=target(h);a=source(h,pid);add(r,pid,a['id'],node['id'])
    command=submission(h,pid,node['id'])
    with monkeypatch.context() as patch:
        def lose_reply(*_):raise OSError('reply lost after commit')
        patch.setattr(h.dispatcher,'_after_commit',lose_reply)
        with pytest.raises(ReceiptUnknown):h.dispatcher.submit(command)
    state=r.projects.read(pid);assert len(state['jobs'])==1 and not r.assets.deletions.readers
    found=operation(h,pid,command)['receipt'];assert found['outcome']=='accepted'
    assert h.dispatcher.submit(command)==found and r.projects.read(pid)==state


def test_new_request_increments_epoch_without_cancelling_original(harness):
    h=harness;pid,node=target(h)
    first=h.dispatcher.submit(submission(h,pid,node['id']))
    second=h.dispatcher.submit(submission(h,pid,node['id']))
    assert first['jobIds']!=second['jobIds']
    state=h.r.projects.read(pid)
    assert current(h.r,pid,node['id'])['runEpoch']==2
    assert sorted(s['adoptionGuard']['runEpoch'] for s in state['inputSnapshots'])==[1,2]
    assert all(j['status']=='queued' and not j['cancelRequested'] for j in state['jobs'])


def test_default_runtime_does_not_offer_a_fake_executable_generation_capability(harness):
    h=harness;pid,node=target(h)
    assert h.r.admissions.definitions()==[]
    capability=next(c for c in h.r.capabilities.describe()['capabilities'] if c['key']=='creation.submit')
    assert not capability['availability']['available']
    with pytest.raises(ContractError,match='CAPABILITY_UNAVAILABLE'):
        h.r.commands.submit(submission(h,pid,node['id']))
    assert not h.r.projects.read(pid)['jobs']


def test_input_v1_matches_published_fixtures_and_excludes_trace_but_includes_execution_fields():
    state=loads((data_directory('examples')/'complete-project.example.json').read_bytes())
    for original in state['inputSnapshots']:
        assert snapshot_fingerprint(original)==original['inputFingerprint']
        changed=deepcopy(original);changed['targetNode']['title']='display only'
        changed['resolvedInputs'][0]['sourceTrace'].update(title='renamed',revision=999,resultVersionId=str(uuid4()))
        changed['configuration']['spec']['revision']+=1
        assert snapshot_fingerprint(changed)==original['inputFingerprint']
        changed['configuration']['model']['adapterVersion']='new-version'
        assert snapshot_fingerprint(changed)!=original['inputFingerprint']


@pytest.mark.parametrize('patch',[{'apiKey':'must-never-enter-project'},{'publicEndpoint':'https://user:secret@invalid.example/v1'},
                                  {'publicEndpoint':'https://invalid.example/v1?key=secret'}])
def test_admission_profiles_reject_secret_fields_or_endpoints(harness,patch):
    profile=replace(harness.profiles[0],model={**MODEL,**patch})
    with pytest.raises(ContractError):GenerationAdmissions(harness.catalog,[profile])
