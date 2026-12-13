from copy import deepcopy
from uuid import uuid4

import pytest
from opendirector_cli.client import LocalClient
from opendirector_contracts import ContractError
from .test_asset_transport import environment,run


def create(runtime,pid):
    out=runtime.commands.submit({'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':'node.create','expectedVersions':[],
        'payload':{'kind':'text','position':{'x':0,'y':0}}})
    assert out['outcome']=='applied'
    return out['location']['nodeId']


def test_http_history_detail_scope_readonly_and_deleted_content(environment):
    async def check(client,runtime,project,nodes):
        pid=project['id'];nid=create(runtime,pid)
        request={'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':'node.save_text','expectedVersions':[{'objectType':'node','id':nid,'revision':1}],
            'payload':{'nodeId':nid,'text':'完整历史正文','format':'plain','baseResultVersionId':None,'baseSelectionRevision':0,'importToken':None}}
        result=await client.post('/api/v1/commands',json=request);assert result.json()['outcome']=='applied',result.text
        rid=result.json()['location']['resultVersionId']
        query={'contractVersion':1,'projectId':pid,'query':'node.result_detail','payload':{'nodeId':nid,'resultVersionId':rid}}
        before=runtime.projects.read(pid)
        response=await client.post('/api/v1/query',json=query);assert response.status_code==200,response.text
        detail=response.json();assert detail['result']['id']==rid and detail['isCurrent'] and detail['assetStatus']=='available'
        assert runtime.projects.read(pid)==before
        wrong=deepcopy(query);wrong['payload']['nodeId']=nodes['video']['id']
        assert (await client.post('/api/v1/query',json=wrong)).status_code==404
        wrong=deepcopy(query);wrong['payload']['force']=True
        assert (await client.post('/api/v1/query',json=wrong)).status_code==400
        aid=detail['asset']['id']
        preview={'contractVersion':1,'projectId':pid,'query':'assets.delete_preview','payload':{'assetIds':[aid]}}
        impact=(await client.post('/api/v1/query',json=preview)).json()['impact']
        delete={'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':'assets.delete','expectedVersions':impact['expectedVersions'],'payload':{'assetIds':[aid],'impactFingerprint':impact['impactFingerprint']}}
        assert (await client.post('/api/v1/commands',json=delete)).json()['outcome']=='applied'
        gone=(await client.post('/api/v1/query',json=query)).json()
        assert gone['assetStatus']=='deleted' and gone['isCurrent'] and gone['result']==detail['result']
        assert (await client.get(f'/api/v1/projects/{pid}/assets/{aid}/content')).status_code==410
    run(environment,check)


@pytest.mark.parametrize('field',['nodeId','result','asset'])
def test_cli_checks_history_response_identity(environment,monkeypatch,field):
    runtime,project,nodes=environment;pid=project['id'];nid=create(runtime,pid)
    request={'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':'node.save_text','expectedVersions':[{'objectType':'node','id':nid,'revision':1}],
        'payload':{'nodeId':nid,'text':'body','format':'plain','baseResultVersionId':None,'baseSelectionRevision':0,'importToken':None}}
    rid=runtime.commands.submit(request)['location']['resultVersionId']
    query={'contractVersion':1,'projectId':pid,'query':'node.result_detail','payload':{'nodeId':nid,'resultVersionId':rid}}
    value=runtime.queries.execute(query)
    if field=='nodeId':value['nodeId']=str(uuid4())
    elif field=='result':value['result']['id']=str(uuid4())
    else:value['asset']['id']=str(uuid4())
    client=object.__new__(LocalClient);client.catalog=runtime.nodes.catalog
    monkeypatch.setattr(client,'_post',lambda *_:value)
    with pytest.raises(ContractError,match='QUERY_RESPONSE_MISMATCH'):client.query(query)
