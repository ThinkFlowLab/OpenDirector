import json
import subprocess
import sys
from uuid import uuid4

import httpx
import pytest
from opendirector_cli.client import LocalClient
from opendirector_contracts import ContractError
from .test_asset_transport import environment,run


def test_model_configuration_validation_conflicts_and_chat_scope(environment):
    async def check(client,runtime,project,nodes):
        state=runtime.projects.read(project['id'])
        catalog=(await client.get('/api/v1/models')).json();assert catalog['models']==[]
        secret='transport-secret'
        config={'kind':'text','id':None,'providerId':'deepseek','modelName':'model-a','keyAction':'replace','apiKey':secret}
        operation={'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':0,'config':config,'testToken':None}
        invalid={**operation,'unknown':secret}
        rejected=await client.post('/api/v1/models/actions',json=invalid)
        assert rejected.status_code==400 and secret not in rejected.text
        with_url={**operation,'config':{**config,'url':'https://untrusted.example/v1'}}
        rejected=await client.post('/api/v1/models/actions',json=with_url)
        assert rejected.status_code==400 and secret not in rejected.text
        saved=await client.post('/api/v1/models/actions',json=operation);assert saved.status_code==200,saved.text
        assert saved.json()['catalog']['models'][0]['url']=='https://api.deepseek.com'
        assert secret not in saved.text;mid=saved.json()['catalog']['models'][0]['id']
        assert (await client.post('/api/v1/models/actions',json=operation)).json()==saved.json()
        conflict=await client.post('/api/v1/models/actions',json={**operation,'operationId':str(uuid4())})
        assert conflict.status_code==409
        runtime.models.adapter.transport=httpx.MockTransport(lambda req:httpx.Response(200,content='data: {"choices":[{"delta":{"content":"answer"}}]}\n\ndata: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'))
        request={'contractVersion':1,'projectId':project['id'],'sessionId':None,'modelId':mid,'requestId':str(uuid4()),'text':'中文'*22500}
        response=await client.post('/api/v1/chat',json=request);assert response.status_code==200,response.text
        frames=[json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        assert frames[-1]['session']['messages'][-1]['content']=='answer'
        restored=(await client.get('/api/v1/chat/state',params={'projectId':project['id']})).json()['session']
        assert restored==frames[-1]['session']
        assert (await client.post('/api/v1/chat',json=request)).json()['code']=='CHAT_REQUEST_EXISTS'
        assert runtime.projects.read(project['id'])==state
    run(environment,check)


def test_cli_rejects_invalid_credentials_payload_without_echo_or_journal():
    result=subprocess.run([sys.executable,'-m','opendirector_cli','model','action','--file','-'],
        input=json.dumps({'contractVersion':1,'action':'save','apiKey':'do-not-echo-this-key'}),capture_output=True,text=True,timeout=20)
    assert result.returncode==2 and not result.stdout
    assert 'do-not-echo-this-key' not in result.stderr
    assert json.loads(result.stderr)['code']=='SCHEMA_VALIDATION_FAILED'


def test_cli_checks_category_in_discovery_and_default_receipts(environment,monkeypatch):
    async def check(client,runtime,project,nodes):
        value={'contractVersion':1,'action':'discover','config':{'id':None,'kind':'image','providerId':'minimax','modelName':'','keyAction':'keep'}}
        runtime.models.adapter.transport=httpx.MockTransport(lambda req:pytest.fail('Image discovery must not perform network IO'))
        discovered=(await client.post('/api/v1/models/actions',json=value)).json()
        assert discovered['kind']=='image' and discovered['source']=='builtin' and len(discovered['models'])==2
        cli=LocalClient('http://127.0.0.1:1',token='test-only')
        monkeypatch.setattr(cli,'_post',lambda *args,**kwargs:{**discovered,'kind':'text'})
        with pytest.raises(ContractError,match='QUERY_RESPONSE_MISMATCH'):cli.model_action(value)
        saved=(await client.post('/api/v1/models/actions',json={'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':0,
            'config':{**value['config'],'modelName':'manual-image'},'testToken':None})).json()
        catalog=saved['catalog'];identity=catalog['models'][0]['id']
        catalog['defaultModelIds']={'text':identity,'image':None,'video':None,'audio':None}
        monkeypatch.setattr(cli,'_get',lambda *args:catalog)
        with pytest.raises(ContractError,match='QUERY_RESPONSE_MISMATCH'):cli.model_list()
        monkeypatch.setattr(cli,'_post',lambda *args,**kwargs:saved)
        with pytest.raises(ContractError,match='QUERY_RESPONSE_MISMATCH'):
            cli.model_action({'contractVersion':1,'action':'save','operationId':saved['operationId'],'expectedRevision':0,
                'config':{**value['config'],'modelName':'manual-image'},'testToken':None})
    run(environment,check)
