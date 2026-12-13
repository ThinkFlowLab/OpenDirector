import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import stat
from uuid import uuid4

import httpx
import pytest
from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.modules.models.provider import Provider,ProviderRegistry


@pytest.fixture
def runtime():
    r=create_runtime();yield r
    r.archives.close();r.processes.shutdown();r.projects.close_all()


def config(provider='deepseek',**changes):
    return {'kind':'text','id':None,'providerId':provider,
            'modelName':'test-chat','keyAction':'replace','apiKey':'private-test-key',**changes}


def action(r,name,**values):
    return asyncio.run(r.models.action({'contractVersion':1,'action':name,**values}))


def save(r,c=None,**values):
    return action(r,'save',operationId=str(uuid4()),expectedRevision=r.models.listing()['revision'],config=c or config(),testToken=None,**values)


def transport(r,handler):r.models.adapter.transport=httpx.MockTransport(handler)


def sse(content='answer',finish='stop'):
    return httpx.Response(200,headers={'Content-Type':'text/event-stream'},content=''.join('data: '+json.dumps(v)+'\n\n' for v in [
        {'choices':[{'index':0,'delta':{'reasoning_content':'thinking'}}]},
        {'choices':[{'index':0,'delta':{'content':content}}]},
        {'choices':[{'index':0,'delta':{},'finish_reason':finish}],'usage':{'total_tokens':4}}])+'data: [DONE]\n\n')


def test_defaults_shared_connection_copy_on_edit_receipts_permissions_and_reopen(runtime):
    r=runtime;original=r.models.listing();assert original['revision']==0 and original['models']==[]
    first=save(r)['catalog'];a=first['models'][0]
    assert first['defaultModelIds']['text']==a['id'] and a['verification']=='untested' and a['hasKey']
    second=save(r,config(modelName='second'))['catalog'];b=next(m for m in second['models'] if m['id']!=a['id'])
    assert b['connectionId']==a['connectionId'] and second['defaultModelIds']['text']==a['id']
    command={'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':second['revision'],
             'config':config(id=a['id'],apiKey='replacement-secret'),'testToken':None}
    receipt=asyncio.run(r.models.action(command))
    assert asyncio.run(r.models.action(command))==receipt
    changed=receipt['catalog'];updated=next(m for m in changed['models'] if m['id']==a['id'])
    assert updated['connectionId']!=b['connectionId']
    assert r.models.config(b['id'])['apiKey']=='private-test-key'
    assert action(r,'operation',operationId=command['operationId'])['receipt']==receipt
    modified=deepcopy(command);modified['config']['modelName']='different'
    with pytest.raises(ContractError,match='OPERATION_ID_REUSED'):asyncio.run(r.models.action(modified))
    old=deepcopy(command);old['operationId']=str(uuid4())
    with pytest.raises(ContractError,match='VERSION_CONFLICT'):asyncio.run(r.models.action(old))
    # Public state and operation evidence contain no key; original inputs are never journaled.
    assert 'private-test-key' not in json.dumps(changed) and 'replacement-secret' not in json.dumps(receipt)
    assert stat.S_IMODE(r.models.store.path.stat().st_mode)==0o600
    assert stat.S_IMODE(r.models.store.path.parent.stat().st_mode)==0o700
    fresh=create_runtime()
    try:assert fresh.models.listing()==changed
    finally:fresh.archives.close();fresh.processes.shutdown();fresh.projects.close_all()
    cleared=save(r,config(id=a['id'],keyAction='clear',apiKey=''))['catalog']
    assert not next(m for m in cleared['models'] if m['id']==a['id'])['hasKey']
    out=action(r,'delete',id=a['id'],operationId=str(uuid4()),expectedRevision=cleared['revision'])['catalog']
    assert out['defaultModelIds']['text']==b['id'] and len(out['models'])==1
    assert r.models.config(b['id'])['apiKey']=='private-test-key'


def test_default_deletion_uses_first_remaining_without_reordering_edits_and_replays(runtime):
    r=runtime
    for name in ['first','second','third']:save(r,config(modelName=name))
    a,b,c=[model['id'] for model in r.models.listing()['models']]
    edited=save(r,config(id=a,modelName='first-edited',keyAction='keep',apiKey=''))['catalog']
    assert [model['id'] for model in edited['models']]==[a,b,c]
    selected=action(r,'default',id=c,operationId=str(uuid4()),expectedRevision=edited['revision'])['catalog']
    remaining=action(r,'delete',id=b,operationId=str(uuid4()),expectedRevision=selected['revision'])['catalog']
    assert remaining['defaultModelIds']['text']==c and [model['id'] for model in remaining['models']]==[a,c]
    command={'contractVersion':1,'action':'delete','id':c,'operationId':str(uuid4()),'expectedRevision':remaining['revision']}
    receipt=asyncio.run(r.models.action(command));fallback=receipt['catalog']
    assert fallback['defaultModelIds']['text']==a and fallback['revision']==remaining['revision']+1
    assert asyncio.run(r.models.action(command))==receipt and r.models.listing()==fallback
    with pytest.raises(ContractError,match='VERSION_CONFLICT'):
        action(r,'delete',id=a,operationId=str(uuid4()),expectedRevision=remaining['revision'])
    assert r.models.listing()==fallback
    fresh=create_runtime()
    try:assert fresh.models.listing()==fallback
    finally:fresh.archives.close();fresh.processes.shutdown();fresh.projects.close_all()
    added=save(r,config(modelName='fourth'))['catalog'];d=added['models'][-1]['id']
    assert added['defaultModelIds']['text']==a and [model['id'] for model in added['models']]==[a,d]
    final=action(r,'delete',id=a,operationId=str(uuid4()),expectedRevision=added['revision'])['catalog']
    assert final['defaultModelIds']['text']==d
    empty=action(r,'delete',id=d,operationId=str(uuid4()),expectedRevision=final['revision'])['catalog']
    assert empty['models']==[] and empty['defaultModelIds']['text'] is None


def test_existing_missing_default_is_resolved_read_only_and_persisted_on_next_write(runtime):
    r=runtime
    first=save(r,config(modelName='first'))['catalog']['models'][0]['id']
    save(r,config(modelName='second'))
    with r.models.store.transaction() as tx:
        state=r.models.store.state(tx);state['defaultModelIds']['text']=None;r.models.store.save(tx,state)
    listed=r.models.listing()
    assert listed['defaultModelIds']['text']==first
    with r.models.store.transaction() as tx:
        untouched=r.models.store.state(tx)
        assert untouched['defaultModelIds']['text'] is None and untouched['revision']==listed['revision']
    saved=save(r,config(id=first,modelName='first-edited',keyAction='keep',apiKey=''))['catalog']
    with r.models.store.transaction() as tx:assert r.models.store.state(tx)['defaultModelIds']['text']==first
    assert saved['defaultModelIds']['text']==first and [m['id'] for m in saved['models']]==[m['id'] for m in listed['models']]


@pytest.mark.parametrize('provider',['deepseek','minimax'])
def test_online_discovery_test_proofs_and_profile_request_fields(runtime,provider):
    r=runtime;requests=[]
    def handler(request):
        requests.append(request)
        if request.method=='GET':return httpx.Response(200,json={'data':[{'id':'test-chat'},{'id':'test-chat'},{'id':'second','name':'Second'}]})
        return sse()
    transport(r,handler);c=config(provider)
    found=action(r,'discover',config=c)
    assert [m['id'] for m in found['models']]==['test-chat','second']
    endpoint=r.models.registry.get(provider).default_url
    assert str(requests[0].url)==endpoint+'/models'
    assert requests[0].headers['authorization']=='Bearer private-test-key'
    tested=action(r,'test',config=c);assert tested['state']=='passed'
    assert str(requests[-1].url)==endpoint+'/chat/completions'
    payload=json.loads(requests[-1].content)
    assert ('max_tokens' if provider=='deepseek' else 'max_completion_tokens') in payload
    assert not {'temperature','thinking','tools'}&payload.keys()
    result=asyncio.run(r.models.action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':0,'config':c,'testToken':tested['token']}))
    assert result['catalog']['models'][0]['verification']=='passed'
    modified=config(provider,modelName='changed')
    result=asyncio.run(r.models.action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':1,'config':modified,'testToken':tested['token']}))
    assert result['catalog']['models'][-1]['verification']=='untested'


@pytest.mark.parametrize('status,code',[(401,'MODEL_AUTH_FAILED'),(403,'MODEL_FORBIDDEN'),(404,'MODEL_NOT_FOUND'),(429,'MODEL_RATE_LIMITED'),(500,'MODEL_REMOTE_ERROR'),(302,'MODEL_REMOTE_ERROR')])
def test_discovery_errors_do_not_leak_remote_body_or_change_settings(runtime,status,code):
    r=runtime;before=r.models.listing()
    transport(r,lambda request:httpx.Response(status,json={'error':'private-test-key'},headers={'location':'https://other.example'}))
    with pytest.raises(ContractError) as failure:action(r,'discover',config=config())
    assert failure.value.code==code and 'private-test-key' not in str(failure.value)
    assert r.models.listing()==before


def test_invalid_inputs_empty_and_bad_directories_keep_manual_configuration(runtime):
    r=runtime
    for value in [None,{'data':'bad'},{'data':[{'id':''}]},{'data':[{'id':1}]}]:
        transport(r,lambda req:httpx.Response(200,json=value))
        with pytest.raises(ContractError,match='MODEL_RESPONSE_INVALID'):action(r,'discover',config=config())
    transport(r,lambda req:httpx.Response(200,json={'data':[]}));assert action(r,'discover',config=config())['models']==[]
    assert save(r,config(modelName='manual-alias'))['catalog']['models'][0]['modelName']=='manual-alias'
    malformed={'contractVersion':1,'action':'save','apiKey':'sensitive-marker'}
    with pytest.raises(ContractError) as failure:asyncio.run(r.models.action(malformed))
    assert 'sensitive-marker' not in str(failure.value)
    extra=ProviderRegistry([Provider('future','Future','https://future.example/v1')]);assert extra.get('future').name=='Future'


@pytest.mark.parametrize('action_name',['save','discover','test'])
def test_client_url_is_rejected_before_io_without_echoing_credentials(runtime,action_name):
    r=runtime;calls=[];transport(r,lambda req:calls.append(req))
    value={'contractVersion':1,'action':action_name,'config':config(url='https://untrusted.example/v1')}
    if action_name=='save':value.update(operationId=str(uuid4()),expectedRevision=0,testToken=None)
    with pytest.raises(ContractError) as error:asyncio.run(r.models.action(value))
    assert error.value.code=='SCHEMA_VALIDATION_FAILED'
    assert 'private-test-key' not in str(error.value) and calls==[] and r.models.listing()['models']==[]


def test_switching_provider_cannot_keep_another_providers_key(runtime):
    r=runtime;original=save(r)['catalog']['models'][0];before=r.models.listing()
    for name in ['save','discover','test']:
        values={'config':config('minimax',id=original['id'],keyAction='keep',apiKey='')}
        if name=='save':values.update(operationId=str(uuid4()),expectedRevision=before['revision'],testToken=None)
        with pytest.raises(ContractError,match='MODEL_KEY_REQUIRED'):action(r,name,**values)
    assert r.models.listing()==before
    changed=save(r,config('minimax',id=original['id'],apiKey='minimax-key'))['catalog']['models'][0]
    assert changed['id']==original['id'] and changed['url']=='https://api.minimax.cn/v1'
    assert r.models.config(changed['id'])['apiKey']=='minimax-key'


def test_chat_multiturn_duplicate_identity_model_deletion_and_reopen(runtime):
    r=runtime;pid=r.projects.create('chat')['id'];before=r.projects.read(pid)
    mid=save(r)['catalog']['models'][0]['id'];requests=[]
    def handler(request):requests.append(json.loads(request.content));return sse('真实协议替身正文')
    transport(r,handler)
    value={'contractVersion':1,'projectId':pid,'sessionId':None,'modelId':mid,'requestId':str(uuid4()),'text':'first'}
    async def run(v):return [event async for event in r.chat.events(r.chat.reserve(v))]
    events=asyncio.run(run(value));session=events[-1]['session']
    assert session['state']=='completed' and session['messages'][-1]['reasoning_content']=='thinking'
    assert session['messages'][-1]['content']=='真实协议替身正文'
    assert r.chat.read(pid)['session']==session and r.projects.read(pid)==before
    with pytest.raises(ContractError,match='CHAT_REQUEST_EXISTS'):r.chat.reserve(value)
    second={**value,'requestId':str(uuid4()),'sessionId':session['id'],'text':'second'}
    asyncio.run(run(second));assert len(requests[-1]['messages'])==3
    assert requests[-1]['messages'][1]['reasoning_content']=='thinking'
    action(r,'delete',id=mid,operationId=str(uuid4()),expectedRevision=r.models.listing()['revision'])
    assert r.chat.read(pid)['session']['modelId']==mid
    with pytest.raises(ContractError,match='MODEL_CONFIG_NOT_FOUND'):r.chat.reserve({**second,'requestId':str(uuid4())})
    fresh=create_runtime()
    try:assert fresh.chat.read(pid)==r.chat.read(pid)
    finally:fresh.archives.close();fresh.processes.shutdown();fresh.projects.close_all()


def test_interrupted_stream_and_cancel_preserve_partial_and_never_resubmit(runtime):
    r=runtime;pid=r.projects.create('partial')['id'];mid=save(r)['catalog']['models'][0]['id'];calls=[]
    transport(r,lambda req:(calls.append(req) or httpx.Response(200,content='data: {"choices":[{"delta":{"content":"partial"}}]}\n\n')))
    value={'contractVersion':1,'projectId':pid,'sessionId':None,'modelId':mid,'requestId':str(uuid4()),'text':'hello'}
    async def interrupted():return [event async for event in r.chat.events(r.chat.reserve(value))]
    events=asyncio.run(interrupted());assert events[-1]['session']['state']=='failed'
    assert events[-1]['session']['messages'][-1]['content']=='partial' and len(calls)==1
    transport(r,lambda req:sse())
    async def cancel():
        generator=r.chat.events(r.chat.reserve({**value,'requestId':str(uuid4())}));await anext(generator)
        await anext(generator);await generator.aclose()
    asyncio.run(cancel());stored=r.chat.read(pid)['session']
    assert stored['state']=='interrupted' and stored['messages'][-1]['reasoning_content']=='thinking'
    # A host restart reconciles an orphaned in-progress record without another call.
    reserved=r.chat.reserve({**value,'requestId':str(uuid4())});r.chat.live.clear()
    assert r.chat.read(pid)['session']['state']=='interrupted'


def test_tools_are_assembled_but_not_executed_and_cross_project_sessions_rejected(runtime):
    r=runtime;pid=r.projects.create('tools')['id'];other=r.projects.create('other')['id'];mid=save(r)['catalog']['models'][0]['id']
    frames=[{'choices':[{'delta':{'tool_calls':[{'index':0,'id':'call_1','function':{'name':'read','arguments':'{"a":'}}]}}]},
            {'choices':[{'delta':{'tool_calls':[{'index':0,'function':{'arguments':'1}'}}]},'finish_reason':'tool_calls'}]}]
    transport(r,lambda req:httpx.Response(200,content=''.join('data: '+json.dumps(v)+'\n\n' for v in frames)+'data: [DONE]\n\n'))
    value={'contractVersion':1,'projectId':pid,'sessionId':None,'modelId':mid,'requestId':str(uuid4()),'text':'hello'}
    async def run():return [e async for e in r.chat.events(r.chat.reserve(value))]
    session=asyncio.run(run())[-1]['session'];assert session['state']=='failed'
    assert session['messages'][-1]['raw']['tool_calls'][0]['function']['arguments']=='{"a":1}'
    with pytest.raises(ContractError,match='NOT_FOUND'):r.chat.reserve({**value,'projectId':other,'sessionId':session['id'],'requestId':str(uuid4())})


def test_concurrent_configuration_writes_use_one_revision(runtime):
    r=runtime;r.models.listing()
    def submit(index):
        try:
            return action(r,'save',operationId=str(uuid4()),expectedRevision=0,config=config(modelName=str(index)),testToken=None)['catalog']['revision']
        except ContractError as error:return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:out=list(pool.map(submit,[1,2]))
    assert sorted(map(str,out))==['1','VERSION_CONFLICT']
    assert len(r.models.listing()['models'])==1


def test_explicit_stop_cancels_the_live_read_and_keeps_frozen_model_evidence(runtime):
    r=runtime;pid=r.projects.create('cancel')['id'];mid=save(r)['catalog']['models'][0]['id']
    async def run():
        ready=asyncio.Event()
        class Stream(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b'data: {"choices":[{"delta":{"content":"kept"}}]}\n\n'
                await asyncio.Event().wait()
        transport(r,lambda req:httpx.Response(200,stream=Stream()))
        value={'contractVersion':1,'projectId':pid,'sessionId':None,'modelId':mid,'requestId':str(uuid4()),'text':'hello'}
        async def consume():
            async for event in r.chat.events(r.chat.reserve(value)):
                if event['type']=='delta':ready.set()
        task=asyncio.create_task(consume());await asyncio.wait_for(ready.wait(),3)
        assert r.chat.cancel({'contractVersion':1,'projectId':pid,'requestId':value['requestId']})['cancelled']
        with pytest.raises(asyncio.CancelledError):await task
        stored=r.chat.read(pid,request_id=value['requestId'])['session']
        assert stored['state']=='cancelled' and stored['messages'][-1]['content']=='kept'
        evidence=stored['messages'][-1]['raw']
        assert evidence['model']=='test-chat' and evidence['configurationRevision']==1
        assert 'private-test-key' not in json.dumps(stored)
    asyncio.run(run())
