from copy import deepcopy
from pathlib import Path
import runpy
from uuid import uuid4

import pytest
from opendirector_cli.client import LocalClient
from opendirector_contracts import ContractError
from .test_asset_transport import environment,run

seed_history=runpy.run_path(str(Path(__file__).resolve().parents[2]/'packages/backend/tests/test_references.py'))['seed_history']


def test_http_editor_query_scope_readonly_and_revision_guard(environment):
    async def check(client,runtime,project,nodes):
        pid,_=seed_history(runtime);before=runtime.projects.read(pid)
        document=before['editorDocuments'][0];nid=document['ownerNodeId']
        query={'contractVersion':1,'projectId':pid,'query':'document.get',
               'payload':{'nodeId':nid,'documentId':document['id'],'revision':document['revision']}}
        response=await client.post('/api/v1/query',json=query)
        assert response.status_code==200,response.text
        value=response.json();assert value['document']==document and value['context']['editable']==(document['kind'] in {'timeline','subtitle'})
        context={**query,'query':'node.editor_context','payload':{'nodeId':nid}}
        assert (await client.post('/api/v1/query',json=context)).json()['state']=='bound'
        invalid=deepcopy(query);invalid['payload']['force']=True
        assert (await client.post('/api/v1/query',json=invalid)).status_code==400
        invalid=deepcopy(query);invalid['payload']['nodeId']=str(uuid4())
        assert (await client.post('/api/v1/query',json=invalid)).status_code==404
        invalid=deepcopy(query);invalid['payload']['revision']+=1
        assert (await client.post('/api/v1/query',json=invalid)).status_code==409
        invalid=deepcopy(query);invalid['projectId']=project['id']
        assert (await client.post('/api/v1/query',json=invalid)).status_code==404
        assert runtime.projects.read(pid)==before
    run(environment,check)


@pytest.mark.parametrize('field',['nodeId','documentId','owner','project','contextRevision','contextKind'])
def test_cli_validates_editor_response_scope_and_version(environment,monkeypatch,field):
    runtime,_,_=environment;pid,_=seed_history(runtime)
    document=runtime.projects.read(pid)['editorDocuments'][0]
    query={'contractVersion':1,'projectId':pid,'query':'document.get',
           'payload':{'nodeId':document['ownerNodeId'],'documentId':document['id']}}
    value=runtime.queries.execute(query)
    if field=='nodeId':value['nodeId']=str(uuid4())
    elif field=='documentId':value['documentId']=str(uuid4())
    elif field=='owner':value['document']['ownerNodeId']=str(uuid4())
    elif field=='project':value['document']['projectId']=str(uuid4())
    elif field=='contextRevision':value['context']['revision']+=1
    else:value['context']['kind']='timeline' if document['kind']!='timeline' else 'subject'
    client=object.__new__(LocalClient);client.catalog=runtime.nodes.catalog
    monkeypatch.setattr(client,'_post',lambda *_:value)
    with pytest.raises(ContractError,match='QUERY_RESPONSE_MISMATCH'):client.query(query)
