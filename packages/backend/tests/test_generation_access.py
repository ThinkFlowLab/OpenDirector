"""M4-01 shared configuration and real task lifecycle, without a model/network call."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from io import BytesIO
import json
from threading import Event
from time import monotonic,sleep
from uuid import uuid4

import pytest
from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.modules.models.generation import GenerationAdapter,ModelGeneration
from .test_node_content import request,version,current,text_request,png
from .test_references import create,query,add

PARAMETERS='urn:opendirector:test:generation-access-parameters'
SCHEMA={'$schema':'https://json-schema.org/draft/2020-12/schema','$id':PARAMETERS,'$defs':{'Parameters':{
    'type':'object','properties':{'count':{'type':'integer','minimum':1,'maximum':3}},'required':['count'],'additionalProperties':False}}}


def adapter(execute=None,**values):
    base=GenerationAdapter('test.text.generate','text','deepseek','controlled-generation','1.0','test.text.executor',
        lambda c:c['modelName']=='isolated-model',schemas=(SCHEMA,),input_kinds=('text',),
        parameter_schema_key='test.params.v1',parameter_schema_ref=PARAMETERS+'#/$defs/Parameters',defaults={'count':1},
        execute=execute,resume=execute,controls={'cancel':bool(execute),'reconcile':False,'resumeModes':['restart_local'] if execute else []})
    return replace(base,**values)


@pytest.fixture
def access():
    runtimes=[]
    def make(profile=None):
        r=create_runtime(generation_adapters=(profile,) if profile else ());runtimes.append(r)
        return r
    yield make
    for r in runtimes:r.jobs.stop();r.archives.close();r.processes.shutdown();r.projects.close_all()


def model(r,name='isolated-model',*,identity=None,key='test-only-secret',endpoint=None):
    if endpoint:
        # Trusted test composition changes the provider profile, never a client URL.
        providers=r.models.registry.providers
        providers['deepseek']=replace(providers['deepseek'],default_url=endpoint)
    value={'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':r.models.listing()['revision'],
        'config':{'kind':'text','id':identity,'providerId':'deepseek','modelName':name,'keyAction':'replace','apiKey':key},'testToken':None}
    asyncio.run(r.models.action(value))
    return next(m for m in r.models.listing()['models'] if m['modelName']==name)


def target(r,config,kind='text'):
    pid=r.projects.create('公共生成接入')['id'];node=create(r,pid,kind)
    read=query(r,pid,'generation.get',{'nodeId':node['id']})
    payload={'nodeId':node['id'],'specId':None,'promptParts':[{'type':'text','text':'original'}],
        'modelBinding':{'modelConfigId':config['id'],'modelId':config['modelName'],'capabilityKey':'test.text.generate'},
        'parameterSchemaKey':'test.params.v1','parameters':{'count':1}}
    command=request(pid,'generation.save',payload,read['expectedVersions'])
    return pid,node,command


def submission(r,pid,nid):
    read=query(r,pid,'generation.get',{'nodeId':nid})
    return request(pid,'creation.submit',{'nodeId':nid,'specId':read['spec']['id'],'source':'generation'},read['expectedVersions'])


def wait(r,pid,jid,predicate,timeout=10):
    deadline=monotonic()+timeout
    while monotonic()<deadline:
        detail=query(r,pid,'job.get',{'jobId':jid})
        if predicate(detail):return detail
        sleep(.03)
    raise AssertionError(str(detail))


def test_production_catalog_distinguishes_configured_unknown_and_unregistered_media(access):
    r=access();config=model(r);pid=r.projects.create('只读目录')['id'];node=create(r,pid)
    r.projects.close_all();before=r.projects.read(pid)
    value=query(r,pid,'generation.catalog',{'nodeId':node['id']})
    assert value['defaultModelConfigId']==config['id'] and len(value['items'])==1
    assert value['items'][0]['hasKey'] and value['items'][0]['capabilities']==[]
    assert 'test-only-secret' not in json.dumps(value)
    assert r.projects.read(pid)==before and r.projects.open_ids()==[]
    for kind in ['image','video','audio']:
        other=create(r,pid,kind)
        assert query(r,pid,'generation.catalog',{'nodeId':other['id']})['items']==[]
    assert 'creation.submit' not in r.commands.available_commands()


def test_metadata_registration_allows_valid_save_without_enabling_execution(access):
    r=access(adapter());config=model(r,key='');pid,node,command=target(r,config)
    receipt=r.commands.submit(command);assert receipt['outcome']=='applied'
    read=query(r,pid,'generation.get',{'nodeId':node['id']})
    assert read['modelAvailability']=={'available':True,'reason':None}
    capability=query(r,pid,'generation.catalog',{'nodeId':node['id']})['items'][0]['capabilities'][0]
    assert capability['parameterSchema']['properties']['count']['maximum']==3
    assert capability['execution']=={'available':False,'reason':'EXECUTOR_UNAVAILABLE'}
    assert not query(r,pid,'creation.preflight',{'nodeId':node['id']})['executionAvailable']
    assert not r.projects.read(pid)['jobs'] and r.commands.submit(command)==receipt


def test_registered_executor_without_key_keeps_configuration_but_rejects_submission(access):
    r=access(adapter(lambda ctx,c:None));config=model(r,key='');pid,node,save=target(r,config)
    assert r.commands.submit(save)['outcome']=='applied'
    capability=query(r,pid,'generation.catalog',{'nodeId':node['id']})['items'][0]['capabilities'][0]
    assert capability['execution']=={'available':False,'reason':'MODEL_KEY_REQUIRED'}
    assert not query(r,pid,'creation.preflight',{'nodeId':node['id']})['executionAvailable']
    assert r.commands.submit(submission(r,pid,node['id']))['error']['code']=='MODEL_KEY_REQUIRED'
    assert not r.projects.read(pid)['jobs']


def test_default_model_changes_do_not_redirect_an_accepted_task(access):
    calls=[]
    def run(ctx,connection):calls.append(connection['modelName']);ctx.output(0,'text',b'original binding')
    r=access(adapter(run));config=model(r);pid,node,save=target(r,config)
    assert r.commands.submit(save)['outcome']=='applied'
    receipt=r.commands.submit(submission(r,pid,node['id']));jid=receipt['jobIds'][0]
    other=model(r,'another-default')
    asyncio.run(r.models.action({'contractVersion':1,'action':'default','operationId':str(uuid4()),
        'expectedRevision':r.models.listing()['revision'],'id':other['id']}))
    r.jobs.start();detail=query(r,pid,'job.get',{'jobId':jid})
    assert detail['task']['actions']['resume']['available']
    assert r.commands.submit(request(pid,'job.resume',{'jobId':jid},[version(detail['task']['job'],'job')]))['outcome']=='applied'
    final=wait(r,pid,jid,lambda v:v['task']['job']['status']=='succeeded')
    assert calls==['isolated-model'] and final['inputSnapshot']['configuration']['model']['settingsBinding']['modelConfigId']==config['id']


def test_snapshot_settings_identity_must_match_its_saved_model_binding(access):
    from opendirector_backend.modules.jobs.inputs import snapshot_fingerprint
    r=access(adapter(lambda ctx,c:None));config=model(r);pid,node,save=target(r,config)
    assert r.commands.submit(save)['outcome']=='applied'
    receipt=r.commands.submit(submission(r,pid,node['id']))
    snapshot=deepcopy(query(r,pid,'job.get',{'jobId':receipt['jobIds'][0]})['inputSnapshot'])
    snapshot.update(id=str(uuid4()),operationId=str(uuid4()))
    snapshot['configuration']['model']['settingsBinding']['modelConfigId']=str(uuid4())
    snapshot['inputFingerprint']=snapshot_fingerprint(snapshot)
    with pytest.raises(ContractError,match='SNAPSHOT_MODEL_MISMATCH'):
        with r.projects.open(pid).transaction() as tx:tx.insert('inputSnapshots',snapshot)


@pytest.mark.parametrize('parameters,code',[({'count':4},'INVALID_PARAMETERS'),({'count':True},'INVALID_PARAMETERS'),
    ({'count':1,'apiKey':'never-store'},'INVALID_PARAMETERS'),({},'INVALID_PARAMETERS')])
def test_invalid_model_parameters_never_change_project_business_state(access,parameters,code):
    r=access(adapter());config=model(r);pid,node,command=target(r,config);before=r.projects.read(pid)
    command['payload']['parameters']=parameters
    receipt=r.commands.submit(command);assert receipt['outcome']=='rejected' and receipt['error']['code']==code
    after=r.projects.read(pid)
    for name in ['nodes','generationSpecs','jobs','inputSnapshots']:assert after[name]==before[name]
    assert 'never-store' not in json.dumps(receipt)


def test_shared_binding_preflight_frozen_credentials_outputs_and_reopen(access):
    entered=Event();release=Event();seen=[]
    def execute(ctx,connection):
        assert not ctx.coordinator.projects.open(ctx.project_id).active
        seen.append((ctx.snapshot,connection));entered.set();assert release.wait(8)
        ctx.output(0,'text',b'actual generated output from isolated executor')
    r=access(adapter(execute));config=model(r);pid,node,save=target(r,config)
    assert r.commands.submit(save)['outcome']=='applied'
    source=create(r,pid);assert r.commands.submit(text_request(pid,source,'reference'))['outcome']=='applied'
    add(r,pid,source['id'],node['id'])
    before=r.projects.read(pid);preflight=query(r,pid,'creation.preflight',{'nodeId':node['id']})
    assert preflight['inputsReady'] and preflight['executionAvailable'] and not preflight['issues']
    assert r.projects.read(pid)==before
    r.jobs.start();command=submission(r,pid,node['id']);receipt=r.commands.submit(command)
    assert receipt['outcome']=='accepted' and entered.wait(5);jid=receipt['jobIds'][0]
    release.set();detail=wait(r,pid,jid,lambda v:v['task']['job']['status']=='succeeded')
    assert len(seen)==1 and seen[0][1]['apiKey']=='test-only-secret'
    frozen=detail['inputSnapshot']['configuration']['model'];assert frozen['settingsBinding']['modelConfigId']==config['id']
    assert frozen['settingsBinding']['modelRevision']==config['revision'] and frozen['publicEndpoint']==config['url']
    assert 'test-only-secret' not in json.dumps(r.projects.read(pid))
    assert detail['adoptions'][0]['outcome']=='adopted'
    r.jobs.stop();r.projects.close_all();assert r.commands.submit(command)==receipt
    assert query(r,pid,'job.get',{'jobId':jid})['inputSnapshot']==detail['inputSnapshot']


def test_unsupported_model_input_is_reported_by_preflight_and_rejected_at_acceptance(access):
    r=access(adapter(lambda ctx,c:None));config=model(r);pid,node,save=target(r,config)
    assert r.commands.submit(save)['outcome']=='applied'
    source=create(r,pid,'image');upload=r.assets.upload(pid,'image',BytesIO(png()))
    assert r.commands.submit(request(pid,'node.import_file',{'nodeId':source['id'],'importToken':upload['importToken'],
        'name':'reference.png','incomingPolicy':'reject','impactFingerprint':None},[version(source)]))['outcome']=='applied'
    add(r,pid,source['id'],node['id'])
    value=query(r,pid,'creation.preflight',{'nodeId':node['id']})
    assert not value['executionAvailable'] and not value['inputsReady'] and any(i['code']=='MODEL_INPUT_NOT_SUPPORTED' for i in value['issues'])
    receipt=r.commands.submit(submission(r,pid,node['id']))
    assert receipt['error']['code']=='MODEL_INPUT_NOT_SUPPORTED' and not r.projects.read(pid)['jobs']


@pytest.mark.parametrize('change',['name','endpoint','key','delete'])
def test_changed_device_config_holds_accepted_queue_without_using_new_credentials(access,change):
    calls=[];r=access(adapter(lambda ctx,c:calls.append(c)))
    config=model(r);pid,node,save=target(r,config);assert r.commands.submit(save)['outcome']=='applied'
    command=submission(r,pid,node['id']);receipt=r.commands.submit(command);jid=receipt['jobIds'][0]
    frozen=query(r,pid,'job.get',{'jobId':jid})['inputSnapshot']
    if change=='delete':r.models.mutate({'action':'delete','operationId':str(uuid4()),'expectedRevision':r.models.listing()['revision'],'id':config['id']})
    else:model(r,'different-model' if change=='name' else config['modelName'],identity=config['id'],
        key='different-secret' if change=='key' else 'test-only-secret',endpoint='https://other.invalid/v1' if change=='endpoint' else None)
    assert r.commands.submit(command)==receipt
    # Recovery requires an explicit continue; changed bindings do not offer it.
    r.jobs.start();detail=query(r,pid,'job.get',{'jobId':jid})
    assert not detail['task']['actions']['resume']['available'] and calls==[] and detail['inputSnapshot']==frozen
    read=query(r,pid,'generation.get',{'nodeId':node['id']});clear=request(pid,'generation.save',{
        **save['payload'],'specId':read['spec']['id'],'promptParts':[{'type':'text','text':'keep unavailable binding'}]},read['expectedVersions'])
    assert r.commands.submit(clear)['outcome']=='applied'


def test_setting_change_during_preparation_is_rechecked_and_original_replay_survives(access):
    r=access(adapter(lambda ctx,c:None));config=model(r);pid,node,save=target(r,config);assert r.commands.submit(save)['outcome']=='applied'
    definition=r.commands.definitions['creation.submit'];original=definition.prepare
    with ThreadPoolExecutor(1) as pool:
        def prepare(command,digest):
            prepared=original(command,digest)
            try:
                # Preparation does not block a separate settings writer. Commit rechecks its result.
                pool.submit(model,r,config['modelName'],identity=config['id'],endpoint='https://changed.invalid/v1').result(timeout=3)
                return prepared
            except BaseException:prepared.close();raise
        r.commands.definitions['creation.submit']=replace(definition,prepare=prepare)
        command=submission(r,pid,node['id']);receipt=r.commands.submit(command)
    assert receipt['error']['code']=='INPUT_CHANGED' and not r.projects.read(pid)['jobs']
    assert r.commands.submit(command)==receipt


def test_adapters_must_be_explicit_and_defaults_must_match_their_schema(access):
    with pytest.raises(ContractError):access(adapter(defaults={'count':9}))
    r=access(adapter());config=model(r,'unrecognized-model');pid,node,save=target(r,config)
    assert query(r,pid,'generation.catalog',{'nodeId':node['id']})['items'][0]['capabilities']==[]
    assert r.commands.submit(save)['error']['code']=='MODEL_UNAVAILABLE'
