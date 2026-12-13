import asyncio
from threading import Event, Thread
from uuid import uuid4

import httpx
import pytest

from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime
from opendirector_local.transport import create_app


def test_http_deletion_requires_receipt_reconciliation_and_uses_shared_commands():
    runtime=create_runtime();app=create_app(runtime)
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1',
            headers={'Authorization':'Bearer '+app.state.host.auth.token}) as client:
            initial=(await client.post('/api/v1/workspace/enter',json={'contractVersion':1,'projectId':None})).json()
            project=initial['state']['project'];identity=project['id']
            rename={'contractVersion':1,'projectId':identity,'operationId':str(uuid4()),'command':'project.rename',
                'expectedVersions':[{'objectType':'project','id':identity,'revision':1}],'payload':{'name':'待核对画布'}}
            receipt=(await client.post('/api/v1/commands',json=rename)).json()
            assert receipt['outcome']=='applied'
            preflight=(await client.get(f'/api/v1/projects/{identity}/delete-check')).json()
            assert preflight['pendingOperationIds']==[rename['operationId']] and not preflight['allowed']
            trash={'contractVersion':1,'projectId':identity,'operationId':str(uuid4()),'command':'project.trash',
                'expectedVersions':[{'objectType':'project','id':identity,'revision':2}],'payload':{}}
            rejected=(await client.post('/api/v1/commands',json=trash)).json()
            assert rejected['error']['code']=='PROJECT_RECEIPT_PENDING'
            for request in [rename,trash]:
                result=await client.post('/api/v1/operations/acknowledge',json={'contractVersion':1,'projectId':identity,
                    'operationId':request['operationId']})
                assert result.json()['acknowledged']
            assert (await client.get(f'/api/v1/projects/{identity}/delete-check')).json()['allowed']
            trash['operationId']=str(uuid4())
            applied=(await client.post('/api/v1/commands',json=trash)).json()
            assert applied['outcome']=='applied' and runtime.commands.submit(trash)==applied
            workspace=(await client.get('/api/v1/workspace')).json()
            replacement=workspace['projects'][0]
            assert replacement['id']!=identity and replacement['name']=='未命名画布'
            assert workspace['projectId']==replacement['id']
            entry=(await client.get('/api/v1/projects/trash')).json()['items'][0]
            restore={'contractVersion':1,'projectId':identity,'operationId':str(uuid4()),'command':'project.restore',
                'expectedVersions':[{'objectType':'project','id':identity,'revision':entry['project']['revision']}],
                'payload':{'trashId':entry['trashId']}}
            assert (await client.post('/api/v1/commands',json=restore)).json()['outcome']=='applied'
            workspace=(await client.get('/api/v1/workspace')).json()
            assert workspace['projectId']==replacement['id'] and len(workspace['projects'])==2
            queried=(await client.post('/api/v1/query',json={'contractVersion':1,'projectId':identity,
                'query':'operation.get','payload':{'operationId':trash['operationId']}})).json()
            assert queried['receipt']==applied
    try:asyncio.run(check())
    finally:runtime.projects.close_all()


def test_host_exclusive_lifecycle_blocks_active_workers_requests_and_new_admission():
    runtime=create_runtime();app=create_app(runtime);host=app.state.host
    try:
        with host._condition:host._requests=2
        with pytest.raises(ContractError,match='PROJECT_BUSY'):host.exclusive_work(lambda:None)
        with host._condition:host._requests=0
        entered,release=Event(),Event()
        def operation():entered.set();assert release.wait(5)
        worker=Thread(target=host.work,args=(operation,));worker.start();assert entered.wait(5)
        try:
            with pytest.raises(ContractError,match='PROJECT_BUSY'):host.exclusive_work(lambda:None)
        finally:release.set();worker.join(timeout=5)
        def exclusive():
            with pytest.raises(ContractError,match='PROJECT_BUSY'):host.admit_request()
            with pytest.raises(ContractError,match='PROJECT_BUSY'):host.work(lambda:None)
        host.exclusive_work(exclusive)
        assert host.status()['activeWork']==0 and not host._exclusive
    finally:runtime.projects.close_all()
