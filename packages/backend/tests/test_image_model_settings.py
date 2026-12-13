"""Image configuration uses local discovery and defaults isolated from text execution."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from uuid import uuid4

import pytest
from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime
from .test_models import runtime,config,action,save,transport
from .test_references import create,query,request


def image(**changes):return config('minimax',**{'kind':'image','modelName':'MiniMax-H3-Image',**changes})


def control(r,name,identity):
    return action(r,name,id=identity,operationId=str(uuid4()),expectedRevision=r.models.listing()['revision'])['catalog']


def test_image_discovery_is_keyless_local_and_never_verifies_or_changes_models(runtime):
    r=runtime;calls=[];transport(r,lambda req:calls.append(req))
    before=r.models.listing()
    found=action(r,'discover',config=image(keyAction='keep',apiKey=''))
    assert found=={'contractVersion':1,'action':'discover','kind':'image','source':'builtin','models':[
        {'id':name,'name':name} for name in ['MiniMax-H3-Image','MiniMax-H3-Image-Highspeed']]}
    assert r.models.listing()==before and calls==[]
    saved=save(r,image(modelName='manual-image-alias'))['catalog']['models'][0]
    assert saved['kind']=='image' and saved['modelName']=='manual-image-alias' and saved['verification']=='untested'
    assert saved['capabilities']['chat']=='unknown' and saved['testedAt'] is None
    assert action(r,'discover',config=image(id=saved['id'],keyAction='keep',apiKey=''))==found
    with pytest.raises(ContractError,match='MODEL_TEST_UNAVAILABLE'):action(r,'test',config=image())
    with pytest.raises(ContractError,match='MODEL_TEST_UNAVAILABLE'):
        action(r,'save',config=image(),testToken=str(uuid4()),operationId=str(uuid4()),expectedRevision=r.models.listing()['revision'])
    assert calls==[] and r.models.listing()['models']==[saved]


@pytest.mark.parametrize('kind,provider',[('image','deepseek'),('video','deepseek'),('audio','deepseek')])
def test_unavailable_provider_categories_reject_before_io(runtime,kind,provider):
    r=runtime;calls=[];transport(r,lambda req:calls.append(req));before=r.models.listing()
    for command in ['discover','save']:
        with pytest.raises(ContractError,match='MODEL_KIND_UNAVAILABLE'):
            if command=='save':save(r,config(provider,kind=kind))
            else:action(r,command,config=config(provider,kind=kind))
    assert r.models.listing()==before and calls==[]


def test_category_defaults_shared_key_edit_delete_replay_and_reopen(runtime):
    r=runtime
    text=save(r,config('minimax',modelName='shared-name'))['catalog']['models'][-1]
    first=save(r,image(modelName='shared-name'))['catalog']['models'][-1]
    second=save(r,image(modelName='second'))['catalog']['models'][-1]
    assert text['id']!=first['id'] and text['connectionId']==first['connectionId']==second['connectionId']
    defaults={'text':text['id'],'image':first['id'],'video':None,'audio':None}
    assert r.models.listing()['defaultModelIds']==defaults
    changed=save(r,image(id=first['id'],modelName='renamed',apiKey='new-image-key'))['catalog']
    assert [m['id'] for m in changed['models']]==[text['id'],first['id'],second['id']]
    assert changed['defaultModelIds']==defaults and r.models.config(text['id'])['apiKey']=='private-test-key'
    before=deepcopy(changed)
    with pytest.raises(ContractError,match='MODEL_KIND_MISMATCH'):
        save(r,config('minimax',id=first['id'],keyAction='keep',apiKey=''))
    assert r.models.listing()==before
    assert control(r,'default',second['id'])['defaultModelIds']=={**defaults,'image':second['id']}
    command={'contractVersion':1,'action':'delete','operationId':str(uuid4()),'expectedRevision':r.models.listing()['revision'],'id':second['id']}
    receipt=asyncio.run(r.models.action(command))
    assert receipt['catalog']['defaultModelIds']==defaults
    assert asyncio.run(r.models.action(command))==receipt
    assert control(r,'delete',first['id'])['defaultModelIds']=={**defaults,'image':None}
    fresh=create_runtime()
    try:
        assert fresh.models.listing()==r.models.listing()
        assert fresh.models.config(text['id'])['apiKey']=='private-test-key'
        assert action(fresh,'operation',operationId=command['operationId'])['receipt']==receipt
    finally:fresh.jobs.stop();fresh.archives.close();fresh.processes.shutdown();fresh.projects.close_all()


def test_image_identity_is_excluded_from_text_chat_and_generation(runtime):
    r=runtime;text=save(r)['catalog']['models'][0];media=save(r,image())['catalog']['models'][-1]
    pid=r.projects.create('分类隔离')['id'];node=create(r,pid);picture=create(r,pid,'image');before=r.projects.read(pid)
    text_catalog=query(r,pid,'generation.catalog',{'nodeId':node['id']})
    assert [m['modelConfigId'] for m in text_catalog['items']]==[text['id']]
    picture_catalog=query(r,pid,'generation.catalog',{'nodeId':picture['id']})
    assert picture_catalog['defaultModelConfigId']==media['id']
    assert [m['modelConfigId'] for m in picture_catalog['items']]==[media['id']]
    capability=picture_catalog['items'][0]['capabilities'][0]
    assert capability['kind']=='image' and capability['defaults']['area']=='1K'
    assert capability['execution']['available']  # M4-03 now registers the production adapter.
    with pytest.raises(ContractError,match='MODEL_KIND_MISMATCH'):
        r.chat.reserve({'contractVersion':1,'projectId':pid,'sessionId':None,'modelId':media['id'],'requestId':str(uuid4()),'text':'hello'})
    assert r.chat.read(pid)['session'] is None
    capability=text_catalog['items'][0]['capabilities'][0]['key']
    read=query(r,pid,'generation.get',{'nodeId':node['id']})
    receipt=r.commands.submit(request(pid,'generation.save',{'nodeId':node['id'],'specId':None,'promptParts':[],
        'modelBinding':{'modelConfigId':media['id'],'modelId':media['modelName'],'capabilityKey':capability},
        'parameterSchemaKey':None,'parameters':{}},read['expectedVersions']))
    assert receipt['outcome']=='rejected' and receipt['error']['code']=='MODEL_KIND_MISMATCH'
    for collection in ['nodes','generationSpecs','jobs','inputSnapshots']:assert r.projects.read(pid)[collection]==before[collection]


def test_cross_category_writes_use_one_revision_without_overwriting_defaults(runtime):
    r=runtime;text=save(r)['catalog']['models'][0];revision=r.models.listing()['revision']
    def submit(kind):
        try:return action(r,'save',config=image() if kind=='image' else config(),testToken=None,
            operationId=str(uuid4()),expectedRevision=revision)['catalog']
        except ContractError as error:return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:out=list(pool.map(submit,['image','text']))
    assert sum(isinstance(v,dict) for v in out)==1 and 'VERSION_CONFLICT' in out
    assert r.models.listing()['defaultModelIds']['text']==text['id']
    assert r.models.listing()['revision']==revision+1


def test_text_storage_upgrade_preserves_keys_order_default_and_operation_query(runtime):
    r=runtime;receipt=save(r);model=receipt['catalog']['models'][0]
    # Reconstruct the preceding text-only storage format, including persisted receipts.
    with r.models.store.transaction() as tx:
        state=r.models.store.state(tx);state['schemaVersion']=1
        state['defaultModelId']=state.pop('defaultModelIds')['text']
        for item in state['models']:item.pop('kind')
        r.models.store.save(tx,state)
        legacy=deepcopy(receipt);catalog=legacy['catalog'];catalog['defaultModelId']=catalog.pop('defaultModelIds')['text']
        for item in catalog['models']:item.pop('kind')
        for item in catalog['providers']:item.pop('kinds')
        tx.execute('UPDATE operations SET receipt=? WHERE id=?',(json.dumps(legacy),receipt['operationId']))
    # Operation lookup must upgrade even before the first listing.
    assert action(r,'operation',operationId=receipt['operationId'])['receipt']==receipt
    assert r.models.listing()==receipt['catalog'] and r.models.config(model['id'])['apiKey']=='private-test-key'
    with r.models.store.transaction() as tx:
        assert r.models.store.state(tx)['schemaVersion']==2
        tx.execute('UPDATE settings SET value=? WHERE id=1',(json.dumps({'schemaVersion':999}),))
    with pytest.raises(ContractError,match='MODEL_SETTINGS_UNSUPPORTED'):r.models.listing()
    with r.models.store.transaction() as tx:
        assert json.loads(tx.execute('SELECT value FROM settings WHERE id=1').fetchone()[0])=={'schemaVersion':999}
