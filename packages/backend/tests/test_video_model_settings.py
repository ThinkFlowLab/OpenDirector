"""Video settings are isolated from other categories and do not start generation."""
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


NAMES=('MiniMax-H3','MiniMax-H3-Highspeed','MiniMax-H3-Lite','MiniMax-H3-Max')


def video(**changes):return config('minimax',**{'kind':'video','modelName':NAMES[0],**changes})


def control(r,name,identity):
    return action(r,name,id=identity,operationId=str(uuid4()),expectedRevision=r.models.listing()['revision'])['catalog']


def test_video_discovery_is_local_keyless_and_does_not_test_or_change_settings(runtime):
    r=runtime;transport(r,lambda req:pytest.fail('Video settings must not contact the provider'))
    before=r.models.listing()
    assert next(p for p in before['providers'] if p['id']=='minimax')['kinds']==['text','image','video','audio']
    found=action(r,'discover',config=video(modelName='',keyAction='keep',apiKey=''))
    assert found=={'contractVersion':1,'action':'discover','kind':'video','source':'builtin',
                  'models':[{'id':name,'name':name} for name in NAMES]}
    assert r.models.listing()==before
    saved=save(r,video(modelName='future-video-alias'))['catalog']['models'][0]
    assert saved['modelName']=='future-video-alias' and saved['url']=='https://api.minimax.cn/v2'
    assert saved['verification']=='untested' and saved['testedAt'] is None
    assert action(r,'discover',config=video(id=saved['id'],keyAction='keep',apiKey=''))==found
    for operation in ['test','save']:
        args={'config':video()}
        if operation=='save':args.update(testToken=str(uuid4()),operationId=str(uuid4()),expectedRevision=r.models.listing()['revision'])
        with pytest.raises(ContractError,match='MODEL_TEST_UNAVAILABLE'):action(r,operation,**args)
    assert r.models.listing()['models']==[saved]


def test_video_urls_keys_edit_defaults_delete_replay_and_reopen(runtime):
    r=runtime
    text=save(r,config('minimax'))['catalog']['models'][-1]
    image=save(r,config('minimax',kind='image',modelName='MiniMax-H3-Image'))['catalog']['models'][-1]
    videos=[save(r,video(modelName=name))['catalog']['models'][-1] for name in NAMES]
    assert text['url']==image['url']=='https://api.minimax.cn/v1'
    assert text['connectionId']==image['connectionId']
    assert all(v['url']=='https://api.minimax.cn/v2' and v['connectionId']!=text['connectionId'] for v in videos)
    assert len({v['connectionId'] for v in videos})==1
    defaults={'text':text['id'],'image':image['id'],'video':videos[0]['id'],'audio':None}
    assert r.models.listing()['defaultModelIds']==defaults
    edited=save(r,video(id=videos[0]['id'],modelName='edited-video',keyAction='keep',apiKey=''))['catalog']
    assert [v['id'] for v in edited['models']]==[text['id'],image['id'],*[v['id'] for v in videos]]
    assert r.models.config(videos[0]['id'])['apiKey']=='private-test-key'
    changed=save(r,video(id=videos[0]['id'],modelName='edited-video',apiKey='new-video-key'))['catalog']
    assert changed['defaultModelIds']==defaults
    assert r.models.config(videos[1]['id'])['apiKey']==r.models.config(text['id'])['apiKey']=='private-test-key'
    assert r.models.config(videos[0]['id'])['apiKey']=='new-video-key'
    assert 'new-video-key' not in json.dumps(changed) and 'private-test-key' not in json.dumps(changed)
    selected=control(r,'default',videos[3]['id'])
    assert selected['defaultModelIds']=={**defaults,'video':videos[3]['id']}
    assert control(r,'delete',videos[1]['id'])['defaultModelIds']==selected['defaultModelIds']
    command={'contractVersion':1,'action':'delete','id':videos[3]['id'],'operationId':str(uuid4()),'expectedRevision':r.models.listing()['revision']}
    receipt=asyncio.run(r.models.action(command))
    assert receipt['catalog']['defaultModelIds']==defaults and asyncio.run(r.models.action(command))==receipt
    fresh=create_runtime()
    try:
        assert fresh.models.listing()==r.models.listing()
        assert action(fresh,'operation',operationId=command['operationId'])['receipt']==receipt
        assert fresh.models.config(videos[0]['id'])['url']=='https://api.minimax.cn/v2'
        assert fresh.models.config(videos[0]['id'])['apiKey']=='new-video-key'
    finally:fresh.jobs.stop();fresh.archives.close();fresh.processes.shutdown();fresh.projects.close_all()
    assert control(r,'delete',videos[0]['id'])['defaultModelIds']=={**defaults,'video':videos[2]['id']}
    final=control(r,'delete',videos[2]['id'])
    assert final['defaultModelIds']=={**defaults,'video':None} and [m['id'] for m in final['models']]==[text['id'],image['id']]


def test_video_category_address_and_concurrent_mutations_are_guarded(runtime):
    r=runtime;original=save(r,video())['catalog']['models'][0];before=r.models.listing()
    with pytest.raises(ContractError,match='MODEL_KIND_MISMATCH'):
        save(r,config('minimax',id=original['id'],kind='image',keyAction='keep',apiKey=''))
    with pytest.raises(ContractError,match='SCHEMA_VALIDATION_FAILED'):
        save(r,video(url='https://untrusted.example/v2'))
    assert r.models.listing()==before
    # A saved connection with another base cannot silently retain its credential.
    with r.models.store.transaction() as tx:
        state=r.models.store.state(tx);next(c for c in state['connections'] if c['id']==original['connectionId'])['url']='https://api.minimax.cn/v1'
        r.models.store.save(tx,state)
    with pytest.raises(ContractError,match='MODEL_CONFIGURATION_CHANGED'):r.models.config(original['id'])
    with pytest.raises(ContractError,match='MODEL_KEY_REQUIRED'):
        save(r,video(id=original['id'],keyAction='keep',apiKey=''))
    save(r,video(id=original['id']))
    baseline=r.models.listing();revision=baseline['revision']
    def submit(kind):
        try:return action(r,'save',config=video(modelName='second') if kind=='video' else config('minimax',kind='image'),
            testToken=None,operationId=str(uuid4()),expectedRevision=revision)['catalog']
        except ContractError as error:return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:out=list(pool.map(submit,['image','video']))
    assert sum(isinstance(v,dict) for v in out)==1 and 'VERSION_CONFLICT' in out
    assert r.models.listing()['defaultModelIds']['video']==original['id'] and r.models.listing()['revision']==revision+1


def test_configured_video_never_enters_chat_or_other_categories_or_starts_execution(runtime):
    r=runtime;text=save(r)['catalog']['models'][0]
    image=save(r,config('minimax',kind='image',modelName='MiniMax-H3-Image'))['catalog']['models'][-1]
    model=save(r,video())['catalog']['models'][-1]
    pid=r.projects.create('视频配置隔离')['id'];nodes={kind:create(r,pid,kind) for kind in ['text','image','video']}
    before=deepcopy(r.projects.read(pid))
    for kind,expected in [('text',text),('image',image),('video',model)]:
        catalog=query(r,pid,'generation.catalog',{'nodeId':nodes[kind]['id']})
        assert [m['modelConfigId'] for m in catalog['items']]==[expected['id']]
        assert catalog['defaultModelConfigId']==expected['id']
        if kind=='video':assert catalog['items'][0]['capabilities'][0]['key']=='minimax.video'
    with pytest.raises(ContractError,match='MODEL_KIND_MISMATCH'):
        r.chat.reserve({'contractVersion':1,'projectId':pid,'sessionId':None,'modelId':model['id'],'requestId':str(uuid4()),'text':'hello'})
    node=nodes['video'];read=query(r,pid,'generation.get',{'nodeId':node['id']})
    saved=r.commands.submit(request(pid,'generation.save',{'nodeId':node['id'],'specId':None,'promptParts':[{'type':'text','text':'video idea'}],
        'modelBinding':None,'parameterSchemaKey':None,'parameters':{}},read['expectedVersions']))
    assert saved['outcome']=='applied'
    read=query(r,pid,'generation.get',{'nodeId':node['id']})
    assert not query(r,pid,'creation.preflight',{'nodeId':node['id']})['executionAvailable']
    rejected=r.commands.submit(request(pid,'creation.submit',{'nodeId':node['id'],'specId':read['spec']['id'],'source':'generation'},read['expectedVersions']))
    assert rejected['outcome']=='rejected' and not r.projects.read(pid)['jobs'] and not r.projects.read(pid)['inputSnapshots']
    for kind in ['text','image']:assert next(n for n in r.projects.read(pid)['nodes'] if n['id']==nodes[kind]['id'])==next(n for n in before['nodes'] if n['id']==nodes[kind]['id'])
