from copy import deepcopy
from uuid import uuid4
import pytest
from opendirector_contracts import ContractError
from opendirector_cli.client import LocalClient
from .test_asset_transport import environment, run


def command(pid, name, payload, versions=()):
    return {'contractVersion':1,'operationId':str(uuid4()),'projectId':pid,'command':name,
            'payload':payload,'expectedVersions':list(versions)}


def test_timeline_http_command_query_undo_and_reopen(environment):
    async def check(client,runtime,project,nodes):
        pid=project['id'];cmd=command(pid,'timeline.create',{'position':{'x':100,'y':50}})
        response=await client.post('/api/v1/commands',json=cmd)
        assert response.status_code==200,response.text
        nid=response.json()['location']['nodeId']
        q={'contractVersion':1,'projectId':pid,'query':'timeline.get','payload':{'nodeId':nid}}
        response=await client.post('/api/v1/query',json=q)
        assert response.status_code==200,response.text
        base=response.json()
        add=command(pid,'timeline.edit',{'nodeId':nid,'operation':{'key':'track.add'}},base['expectedVersions'])
        response=await client.post('/api/v1/commands',json=add)
        assert response.status_code==200,response.text
        assert response.json()['outcome']=='applied'
        runtime.projects.close(pid)
        saved=(await client.post('/api/v1/query',json=q)).json()
        assert len(saved['document']['data']['audioTracks'])==1
        undo=command(pid,'timeline.edit',{'nodeId':nid,'operation':{'key':'undo'}},saved['expectedVersions'])
        assert (await client.post('/api/v1/commands',json=undo)).json()['outcome']=='applied'
        assert not (await client.post('/api/v1/query',json=q)).json()['document']['data']['audioTracks']
    run(environment,check)


@pytest.mark.parametrize('field',['node','document','subtitle'])
def test_cli_timeline_ownership_guard(environment,monkeypatch,field):
    runtime,project,_=environment;pid=project['id']
    receipt=runtime.commands.submit(command(pid,'timeline.create',{'position':{'x':0,'y':0}}))
    q={'contractVersion':1,'projectId':pid,'query':'timeline.get','payload':{'nodeId':receipt['location']['nodeId']}}
    value=runtime.queries.execute(q)
    client=object.__new__(LocalClient);client.catalog=runtime.nodes.catalog
    monkeypatch.setattr(client,'_post',lambda *_:deepcopy(value))
    assert client.query(q)['document']==value['document']
    if field=='node':value['node']['id']=str(uuid4())
    else:value[field]['ownerNodeId']=str(uuid4())
    with pytest.raises(ContractError,match='QUERY_RESPONSE_MISMATCH'):client.query(q)


def test_public_plan_and_verified_font_are_readonly(environment):
    async def check(client,runtime,project,nodes):
        from opendirector_backend.modules.timeline.fonts import font_identity
        pid=project['id'];receipt=runtime.commands.submit(command(pid,'timeline.create',{'position':{'x':0,'y':0}}))
        nid=receipt['location']['nodeId'];before=runtime.projects.read(pid)
        q={'contractVersion':1,'projectId':pid,'query':'timeline.plan','payload':{'nodeId':nid}}
        response=await client.post('/api/v1/query',json=q)
        assert response.status_code==200,response.text
        plan=response.json()['plan'];assert plan['duration']==0 and not plan['issues']
        font=await client.get('/api/v1/timeline/font',params={'fingerprint':font_identity()})
        assert font.status_code==200 and len(font.content)>1000
        assert (await client.get('/api/v1/timeline/font',params={'fingerprint':'wrong'})).status_code==400
        assert runtime.projects.read(pid)==before
    run(environment,check)


def test_cli_plan_rejects_foreign_node_identity(environment,monkeypatch):
    runtime,project,_=environment;pid=project['id']
    receipt=runtime.commands.submit(command(pid,'timeline.create',{'position':{'x':0,'y':0}}))
    q={'contractVersion':1,'projectId':pid,'query':'timeline.plan','payload':{'nodeId':receipt['location']['nodeId']}}
    value=runtime.queries.execute(q);client=object.__new__(LocalClient);client.catalog=runtime.nodes.catalog
    monkeypatch.setattr(client,'_post',lambda *_:deepcopy(value));assert client.query(q)['plan']['duration']==0
    value['nodeId']=str(uuid4())
    with pytest.raises(ContractError,match='QUERY_RESPONSE_MISMATCH'):client.query(q)
