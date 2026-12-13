"""Audio configuration uses shared settings and never starts speech execution."""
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


NAMES=('speech-2.8-hd','speech-2.8-turbo')


def audio(**changes):return config('minimax',**{'kind':'audio','modelName':NAMES[0],**changes})


def control(r,name,identity):
    return action(r,name,id=identity,operationId=str(uuid4()),expectedRevision=r.models.listing()['revision'])['catalog']


def test_audio_discovery_is_local_keyless_and_media_testing_remains_unavailable(runtime):
    r=runtime;transport(r,lambda req:pytest.fail('Audio settings must not contact speech, voice or models APIs'))
    before=r.models.listing()
    assert next(p for p in before['providers'] if p['id']=='minimax')['kinds']==['text','image','video','audio']
    found=action(r,'discover',config=audio(modelName='',keyAction='keep',apiKey=''))
    assert found=={'contractVersion':1,'action':'discover','kind':'audio','source':'builtin',
                  'models':[{'id':name,'name':name} for name in NAMES]}
    assert r.models.listing()==before
    model=save(r,audio(modelName='future-speech-alias'))['catalog']['models'][0]
    assert model['modelName']=='future-speech-alias' and model['verification']=='untested' and model['testedAt'] is None
    assert action(r,'discover',config=audio(id=model['id'],keyAction='keep',apiKey=''))==found
    with pytest.raises(ContractError,match='MODEL_TEST_UNAVAILABLE'):action(r,'test',config=audio())
    with pytest.raises(ContractError,match='MODEL_TEST_UNAVAILABLE'):
        action(r,'save',config=audio(),testToken=str(uuid4()),operationId=str(uuid4()),expectedRevision=r.models.listing()['revision'])
    for operation in ['discover','save']:
        with pytest.raises(ContractError,match='MODEL_KIND_UNAVAILABLE'):
            if operation=='save':save(r,config('deepseek',kind='audio'))
            else:action(r,operation,config=config('deepseek',kind='audio'))
    assert r.models.listing()['models']==[model]


def test_audio_defaults_credentials_edit_delete_replay_and_reopen_are_category_scoped(runtime):
    r=runtime
    others=[save(r,config('minimax',kind=kind,modelName=name))['catalog']['models'][-1]
        for kind,name in [('text','chat'),('image','MiniMax-H3-Image'),('video','MiniMax-H3')]]
    models=[save(r,audio(modelName=name))['catalog']['models'][-1] for name in [*NAMES,'manual-speech']]
    a,b,c=models
    defaults={**{m['kind']:m['id'] for m in others},'audio':a['id']}
    assert r.models.listing()['defaultModelIds']==defaults
    assert a['url']==b['url']==others[0]['url']==others[1]['url']=='https://api.minimax.cn/v1'
    assert a['connectionId']==b['connectionId']==others[0]['connectionId']==others[1]['connectionId']
    assert others[2]['connectionId']!=a['connectionId']
    edited=save(r,audio(id=a['id'],modelName='renamed-speech',keyAction='keep',apiKey=''))['catalog']
    assert [m['id'] for m in edited['models']]==[m['id'] for m in [*others,*models]]
    assert r.models.config(a['id'])['apiKey']=='private-test-key'
    changed=save(r,audio(id=a['id'],modelName='renamed-speech',apiKey='new-audio-key'))['catalog']
    assert changed['defaultModelIds']==defaults
    assert all(r.models.config(m['id'])['apiKey']=='private-test-key' for m in [*others,b,c])
    assert r.models.config(a['id'])['apiKey']=='new-audio-key'
    assert 'new-audio-key' not in json.dumps(changed) and 'private-test-key' not in json.dumps(changed)
    selected=control(r,'default',c['id']);assert selected['defaultModelIds']=={**defaults,'audio':c['id']}
    assert control(r,'delete',b['id'])['defaultModelIds']==selected['defaultModelIds']
    command={'contractVersion':1,'action':'delete','id':c['id'],'operationId':str(uuid4()),'expectedRevision':r.models.listing()['revision']}
    receipt=asyncio.run(r.models.action(command))
    assert receipt['catalog']['defaultModelIds']==defaults and asyncio.run(r.models.action(command))==receipt
    reused={**command,'id':a['id']}
    with pytest.raises(ContractError,match='OPERATION_ID_REUSED'):asyncio.run(r.models.action(reused))
    fresh=create_runtime()
    try:
        assert fresh.models.listing()==r.models.listing()
        assert action(fresh,'operation',operationId=command['operationId'])['receipt']==receipt
        assert fresh.models.config(a['id'])['apiKey']=='new-audio-key'
    finally:fresh.jobs.stop();fresh.archives.close();fresh.processes.shutdown();fresh.projects.close_all()
    cleared=save(r,audio(id=a['id'],modelName='renamed-speech',keyAction='clear',apiKey=''))['catalog']
    assert not next(m for m in cleared['models'] if m['id']==a['id'])['hasKey']
    final=control(r,'delete',a['id'])
    assert final['defaultModelIds']=={**defaults,'audio':None} and [m['id'] for m in final['models']]==[m['id'] for m in others]


def test_audio_category_url_and_concurrent_revision_guards(runtime):
    r=runtime;model=save(r,audio())['catalog']['models'][0];before=r.models.listing()
    with pytest.raises(ContractError,match='MODEL_KIND_MISMATCH'):
        save(r,config('minimax',id=model['id'],kind='video',keyAction='keep',apiKey=''))
    with pytest.raises(ContractError,match='SCHEMA_VALIDATION_FAILED'):
        save(r,audio(url='https://untrusted.example'))
    assert r.models.listing()==before
    with r.models.store.transaction() as tx:
        state=r.models.store.state(tx);next(c for c in state['connections'] if c['id']==model['connectionId'])['url']='https://api.minimax.cn/v2'
        r.models.store.save(tx,state)
    with pytest.raises(ContractError,match='MODEL_CONFIGURATION_CHANGED'):r.models.config(model['id'])
    with pytest.raises(ContractError,match='MODEL_KEY_REQUIRED'):save(r,audio(id=model['id'],keyAction='keep',apiKey=''))
    save(r,audio(id=model['id']));baseline=r.models.listing()
    def submit(kind):
        try:return action(r,'save',config=audio(modelName='second') if kind=='audio' else config('minimax',kind='image'),
            testToken=None,operationId=str(uuid4()),expectedRevision=baseline['revision'])['catalog']
        except ContractError as error:return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:out=list(pool.map(submit,['audio','image']))
    assert sum(isinstance(v,dict) for v in out)==1 and 'VERSION_CONFLICT' in out
    assert r.models.listing()['revision']==baseline['revision']+1 and r.models.listing()['defaultModelIds']['audio']==model['id']


def test_audio_configuration_cannot_enter_chat_other_catalogs_or_create_tasks(runtime):
    r=runtime;transport(r,lambda req:pytest.fail('Configuration must not call a model'))
    models={kind:save(r,config('minimax',kind=kind,modelName=name))['catalog']['models'][-1]
        for kind,name in [('text','chat'),('image','MiniMax-H3-Image'),('video','MiniMax-H3'),('audio',NAMES[0])]}
    pid=r.projects.create('音频配置隔离')['id'];nodes={kind:create(r,pid,kind) for kind in models};before=deepcopy(r.projects.read(pid))
    for kind,node in nodes.items():
        catalog=query(r,pid,'generation.catalog',{'nodeId':node['id']})
        assert [m['modelConfigId'] for m in catalog['items']]==[models[kind]['id']]
        assert catalog['defaultModelConfigId']==models[kind]['id']
        if kind=='audio':assert catalog['items'][0]['capabilities'][0]['key']=='minimax.audio'
    assert r.projects.read(pid)==before
    with pytest.raises(ContractError,match='MODEL_KIND_MISMATCH'):
        r.chat.reserve({'contractVersion':1,'projectId':pid,'sessionId':None,'modelId':models['audio']['id'],'requestId':str(uuid4()),'text':'hello'})
    node=nodes['audio'];read=query(r,pid,'generation.get',{'nodeId':node['id']})
    saved=r.commands.submit(request(pid,'generation.save',{'nodeId':node['id'],'specId':None,'promptParts':[{'type':'text','text':'待朗读稿'}],
        'modelBinding':None,'parameterSchemaKey':None,'parameters':{}},read['expectedVersions']))
    assert saved['outcome']=='applied'
    read=query(r,pid,'generation.get',{'nodeId':node['id']})
    assert not query(r,pid,'creation.preflight',{'nodeId':node['id']})['executionAvailable']
    rejected=r.commands.submit(request(pid,'creation.submit',{'nodeId':node['id'],'specId':read['spec']['id'],'source':'generation'},read['expectedVersions']))
    assert rejected['outcome']=='rejected' and not r.projects.read(pid)['jobs'] and not r.projects.read(pid)['inputSnapshots']
    assert all(next(n for n in r.projects.read(pid)['nodes'] if n['id']==nodes[kind]['id'])==nodes[kind] for kind in ['text','image','video'])
