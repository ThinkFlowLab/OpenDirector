"""The HTTP adapter uses public configuration contracts and the same replay ledger."""
import asyncio
from copy import deepcopy

import pytest

import httpx

from opendirector_local.bootstrap import create_runtime
from opendirector_local.transport import create_app
from opendirector_cli.client import LocalClient
from opendirector_contracts import ContractCatalog, ContractError
from opendirector_contracts.catalog import data_directory, loads
from .test_reference_transport import envelope


def test_http_configuration_query_save_replay_capabilities_and_business_errors():
    runtime = create_runtime()
    app = create_app(runtime)

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://127.0.0.1',
                                    headers={'Authorization': 'Bearer ' + app.state.host.auth.token}) as client:
            pid = runtime.projects.create('HTTP 生成配置')['id']

            async def command(value):
                response = await client.post('/api/v1/commands', json=value)
                assert response.status_code == 200, response.text
                return response.json()

            async def query(nid):
                response = await client.post('/api/v1/query', json={'contractVersion': 1, 'projectId': pid,
                    'query': 'generation.get', 'payload': {'nodeId': nid}})
                assert response.status_code == 200, response.text
                return response.json()

            created = await command(envelope(pid, 'node.create', {'kind': 'video', 'title': '配置目标', 'position': {'x': 0, 'y': 0}}))
            nid = created['location']['nodeId']
            before = runtime.projects.read(pid)
            config = await query(nid)
            assert config['spec'] is None and runtime.projects.read(pid) == before
            request = envelope(pid, 'generation.save', {'nodeId': nid, 'specId': None,
                'promptParts': [{'type': 'text', 'text': '公共 HTTP 提示词'}], 'modelBinding': None,
                'parameterSchemaKey': None, 'parameters': {}}, config['expectedVersions'])
            receipt = await command(request)
            assert receipt['outcome'] == 'applied'
            assert await command(request) == runtime.commands.submit(request, origin='agent') == receipt
            saved = await query(nid)
            assert saved['node']['binding']['role'] == 'empty'
            assert saved['spec']['promptParts'] == request['payload']['promptParts']
            state = runtime.projects.read(pid)
            assert state['assets'] == state['resultVersions'] == state['jobs'] == []
            changed = envelope(pid, 'generation.save', {**request['payload'], 'specId': saved['spec']['id'],
                'parameters': {'unvalidated': 1}}, saved['expectedVersions'])
            rejected = await command(changed)
            assert rejected['error']['code'] == 'PARAMETERS_WITHOUT_MODEL'
            assert runtime.projects.read(pid) == state
            caps = (await client.get('/api/v1/capabilities')).json()['capabilities']
            available = {c['key'] for c in caps if c['availability']['available']}
            assert {'generation.save', 'generation.get', 'creation.submit'} <= available
            changes = runtime.projects.changes(pid, after=created['changeCursor'])
            assert len(changes['changes']) == 1 and changes['changes'][0]['operationId'] == receipt['operationId']
    try:
        asyncio.run(check())
    finally:
        runtime.archives.close()
        runtime.processes.shutdown()
        runtime.projects.close_all()


@pytest.mark.parametrize('changed', [None, 'project', 'node', 'node_project', 'spec_owner', 'spec_identity',
                                    'reference_owner', 'version', 'duplicate_versions'])
def test_python_client_checks_configuration_response_identity(changed):
    state = loads((data_directory('examples') / 'complete-project.example.json').read_bytes())
    spec = state['generationSpecs'][0]
    node = next(n for n in state['nodes'] if n['id'] == spec['ownerNodeId'])
    pid, nid = node['projectId'], node['id']
    config = {'contractVersion': 1, 'projectId': pid, 'nodeId': nid, 'changeCursor': 1, 'node': node, 'spec': spec,
              'references': [r for r in state['references'] if r['targetSpecId'] == spec['id']],
              'expectedVersions': [{'objectType': 'node', 'id': nid, 'revision': node['revision']},
                                   {'objectType': 'generation_spec', 'id': spec['id'], 'revision': spec['revision']}],
              'operations': [], 'modelAvailability': {'available': False, 'reason': 'model_unavailable'}}
    other = '10000000-0000-4000-8000-000000000099'
    if changed == 'project': config['projectId'] = other
    elif changed == 'node': config['nodeId'] = other
    elif changed == 'node_project': config['node']['projectId'] = other
    elif changed == 'spec_owner': config['spec']['ownerNodeId'] = other
    elif changed == 'spec_identity': config['spec']['id'] = other
    elif changed == 'reference_owner': config['references'][0]['targetSpecId'] = other
    elif changed == 'version': config['expectedVersions'][0]['revision'] += 1
    elif changed == 'duplicate_versions': config['expectedVersions'].append(config['expectedVersions'][0])
    client = object.__new__(LocalClient)
    client.catalog = ContractCatalog.builtin()
    client._post = lambda *_: deepcopy(config)
    request = {'contractVersion': 1, 'projectId': pid, 'query': 'generation.get', 'payload': {'nodeId': nid}}
    if changed is None:
        assert client.query(request) == config
    else:
        with pytest.raises(ContractError, match='QUERY_RESPONSE_MISMATCH'):
            client.query(request)


@pytest.mark.parametrize('changed',[None,'project','node','duplicate','default','kind'])
def test_python_client_checks_generation_catalog_identity(changed):
    examples=loads((data_directory('examples')/'canvas.example.json').read_bytes())
    value=deepcopy(next(c['value'] for c in examples['valid'] if c['name']=='generation-catalog-metadata-without-executor'))
    request={'contractVersion':1,'projectId':value['projectId'],'query':'generation.catalog','payload':{'nodeId':value['nodeId']}}
    other='10000000-0000-4000-8000-000000000099'
    if changed=='project':value['projectId']=other
    if changed=='node':value['nodeId']=other
    if changed=='duplicate':value['items'].append(deepcopy(value['items'][0]))
    if changed=='default':value['defaultModelConfigId']=other
    if changed=='kind':value['items'][0]['capabilities'][0]['kind']='image'
    client=object.__new__(LocalClient);client.catalog=ContractCatalog.builtin();client._post=lambda *_:deepcopy(value)
    if changed is None:assert client.query(request)==value
    else:
        with pytest.raises(ContractError,match='QUERY_RESPONSE_MISMATCH'):client.query(request)
