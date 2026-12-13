"""Formal motion persistence, version baselines and shared-runtime regressions."""
from copy import deepcopy
from dataclasses import replace
import json
import shutil
from uuid import uuid4

import pytest
from opendirector_local.bootstrap import create_runtime
from opendirector_contracts import ContractError
from opendirector_contracts.catalog import data_directory
from opendirector_backend.kernel.commands import ReceiptUnknown
from opendirector_backend.modules.motion.program import FRAME, compile_bundle


def sample():
    return json.loads((data_directory('examples') / 'motion.example.json').read_text())['valid'][0]['value']


@pytest.fixture(params=['desktop', 'harmony'])
def runtime(request, tmp_path):
    if request.param == 'desktop':
        r = create_runtime()
    else:
        from opendirector_local.harmony_workbench import create_workbench_runtime
        from tests.fixtures.harmony.credentials import MemoryVault
        for name in ('files', 'cache', 'media/bin'):
            (tmp_path / name).mkdir(parents=True)
        for name in ('ffmpeg', 'ffprobe'):
            (tmp_path / 'media/bin' / name).symlink_to(shutil.which(name))
        r = create_workbench_runtime(tmp_path / 'files', tmp_path / 'cache',
                                    media_bundle=tmp_path / 'media', credential_vault=MemoryVault())
    yield r
    r.jobs.stop()
    r.archives.close()
    r.processes.shutdown()
    r.projects.close_all()


def submit(r, pid, command, payload, versions=()):
    return r.commands.submit({'contractVersion': 1, 'projectId': pid, 'operationId': str(uuid4()),
                              'command': command, 'payload': payload, 'expectedVersions': list(versions)})


def query(r, pid, key, **payload):
    return r.queries.execute({'contractVersion': 1, 'projectId': pid, 'query': key, 'payload': payload})


def new_node(r):
    pid = r.projects.create('动效')['id']
    receipt = submit(r, pid, 'node.create', {'kind': 'motion', 'position': {'x': 0, 'y': 0}})
    assert receipt['outcome'] == 'applied', receipt
    return pid, receipt['location']['nodeId']


def edit_request(r, pid, nid, operation):
    data = query(r, pid, 'motion.get', nodeId=nid, scope='working')
    node = query(r, pid, 'node.get', nodeId=nid)['node']
    return {'contractVersion': 1, 'projectId': pid, 'operationId': str(uuid4()), 'command': 'motion.edit',
            'expectedVersions': data['expectedVersions'], 'payload': {'nodeId': nid,
            'baseResultVersionId': data['resultVersionId'], 'baseSelectionRevision': node['selectionRevision'],
            'operation': operation}}


def working_edit(r, pid, nid, operation):
    out = r.commands.submit(edit_request(r, pid, nid, operation))
    assert out['outcome'] == 'applied', out
    return out


def edit(r, pid, nid, operation):
    """Fixture convenience: explicitly edit then publish a formal test sample."""
    out = working_edit(r, pid, nid, operation)
    return working_edit(r, pid, nid, {'key': 'publish'}) if operation['key'] != 'publish' else out


def test_motion_roundtrip_history_noop_replay_and_source_ancestry(runtime):
    r = runtime
    pid, nid = new_node(r)
    assert query(r, pid, 'motion.get', nodeId=nid)['bundle'] is None
    command = edit_request(r, pid, nid, {'key': 'save', 'bundle': sample()})
    first = r.commands.submit(command)
    assert first['outcome'] == 'applied', first
    assert r.commands.submit(command) == first
    first = working_edit(r, pid, nid, {'key': 'publish'})
    identity = first['location']['resultVersionId']
    before = r.projects.read(pid)
    noop = edit(r, pid, nid, {'key': 'save', 'bundle': sample()})
    assert noop['changes'] == [] and r.projects.read(pid) == before
    edit(r, pid, nid, {'key': 'move', 'layerId': 'card', 'start': 90 * FRAME})
    rows = query(r, pid, 'node.results', nodeId=nid)['results']
    assert len(rows) == 2 and rows[1]['sourceResultVersionId'] == identity
    assert query(r, pid, 'asset.list', kind='motion')['total'] == 2
    r.projects.close_all()
    assert query(r, pid, 'motion.get', nodeId=nid)['bundle']['scene']['layers'][0]['start'] == 90 * FRAME
    edit(r, pid, nid, {'key': 'undo'})
    assert query(r, pid, 'motion.get', nodeId=nid)['bundle'] == sample()
    edit(r, pid, nid, {'key': 'redo'})
    assert len(query(r, pid, 'node.results', nodeId=nid)['results']) == 4
    assert not query(r, pid, 'motion.plan', nodeId=nid)['canRender']


def test_motion_trim_selection_and_stale_baselines(runtime):
    r = runtime
    pid, nid = new_node(r)
    first = edit(r, pid, nid, {'key': 'save', 'bundle': sample()})['location']['resultVersionId']
    stale = edit_request(r, pid, nid, {'key': 'move', 'layerId': 'card', 'start': 0})
    edit(r, pid, nid, {'key': 'trim', 'layerId': 'card', 'start': 90 * FRAME, 'sourceIn': 30 * FRAME, 'sourceOut': 120 * FRAME})
    layer = query(r, pid, 'motion.get', nodeId=nid)['bundle']['scene']['layers'][0]
    assert layer['start'] + layer['sourceOut'] - layer['sourceIn'] == 180 * FRAME
    assert r.commands.submit(stale)['outcome'] == 'rejected'
    node = query(r, pid, 'node.get', nodeId=nid)['node']
    result = submit(r, pid, 'node.select_result', {'nodeId': nid, 'resultVersionId': first},
                    [{'objectType': 'node', 'id': nid, 'revision': node['revision']}])
    assert result['outcome'] == 'applied', result
    assert r.commands.submit(edit_request(r, pid, nid, {'key': 'redo'}))['outcome'] == 'rejected'
    edit(r, pid, nid, {'key': 'move', 'layerId': 'card', 'start': 0})
    edit(r, pid, nid, {'key': 'undo'})
    assert query(r, pid, 'motion.get', nodeId=nid)['bundle'] == sample()


@pytest.mark.parametrize('change', ['source', 'layer', 'time', 'cycle', 'resource'])
def test_motion_invalid_package_never_publishes(runtime, change):
    r = runtime
    pid, nid = new_node(r)
    bundle = sample()
    if change == 'source':
        bundle['source'] = 'export default function motion(api) { fetch("secret"); }'
    elif change == 'layer':
        bundle['source'] = bundle['source'].replace('"card"', '"missing"')
    elif change == 'time':
        bundle['scene']['layers'][0]['sourceIn'] = 1
    elif change == 'cycle':
        bundle['scene']['layers'][0]['parentId'] = 'card'
    else:
        bundle['resources']['missing'] = {'assetId': str(uuid4()), 'kind': 'image', 'fingerprint': 'sha256:' + '0' * 64}
    before = r.projects.read(pid)
    receipt = r.commands.submit(edit_request(r, pid, nid, {'key': 'save', 'bundle': bundle}))
    assert receipt['outcome'] == 'rejected', receipt
    assert not r.projects.read(pid)['assets'] and r.projects.read(pid)['changeCursor'] == before['changeCursor']


def test_motion_first_save_undo_to_empty_and_retained_asset_after_delete(runtime):
    r = runtime
    pid, nid = new_node(r)
    edit(r, pid, nid, {'key': 'save', 'bundle': sample()})
    edit(r, pid, nid, {'key': 'undo'})
    assert query(r, pid, 'motion.get', nodeId=nid)['resultVersionId'] is None
    edit(r, pid, nid, {'key': 'redo'})
    impact = query(r, pid, 'nodes.delete_preview', nodeIds=[nid])['impact']
    result = submit(r, pid, 'nodes.delete', {'nodeIds': [nid], 'impactFingerprint': impact['impactFingerprint']}, impact['expectedVersions'])
    assert result['outcome'] == 'applied', result
    listing = query(r, pid, 'asset.list', kind='motion')
    assert listing['total'] == 2 and all(item['origin']['state'] == 'deleted' for item in listing['items'])


def test_motion_publication_recovery_reuses_original_asset(runtime, monkeypatch):
    r = runtime
    pid, nid = new_node(r)
    working_edit(r, pid, nid, {'key': 'save', 'bundle': sample()})
    command = edit_request(r, pid, nid, {'key': 'publish'})
    definition = r.commands.definitions['motion.edit']
    def fail(*args):
        raise OSError('simulated database failure')
    monkeypatch.setitem(r.commands.definitions, 'motion.edit', replace(definition, handler=fail))
    with pytest.raises(ReceiptUnknown):
        r.commands.submit(command)
    paths = list((r.projects.store.directory(pid) / 'staging/publications').glob('*.json'))
    assert len(paths) == 1
    identity = json.loads(paths[0].read_text())['asset']['id']
    assert r.projects.read(pid)['assets'] == []
    monkeypatch.setitem(r.commands.definitions, 'motion.edit', definition)
    report = r.assets.recover(pid, r.commands, resume=True)
    assert any(item['status'] == 'resumed' for item in report['items']), report
    assert [a['id'] for a in r.projects.read(pid)['assets']] == [identity]
    assert r.commands.submit(command)['outcome'] == 'applied'


def image_bundle(r, pid):
    from .test_asset_nodes import registered
    from .test_asset_publication import png
    _, asset = registered(r, pid, 'image', png())
    bundle = sample()
    bundle['resources']['photo'] = {'assetId': asset['id'], 'kind': 'image', 'fingerprint': asset['fingerprint']}
    bundle['source'] = bundle['source'].replace('api.rect("card",0,0,100,60,8,"#c7000b");',
                                               'api.image("card","photo",0,0,100,60);')
    return bundle, asset


def delete_asset(r, pid, aid):
    impact = query(r, pid, 'assets.delete_preview', assetIds=[aid])['impact']
    receipt = submit(r, pid, 'assets.delete', {'assetIds': [aid],
                    'impactFingerprint': impact['impactFingerprint']}, impact['expectedVersions'])
    assert receipt['outcome'] == 'applied', receipt


def test_motion_fixed_dependencies_and_deleted_dependency_adoption(runtime):
    r = runtime
    pid, nid = new_node(r)
    bundle, asset = image_bundle(r, pid)
    first = edit(r, pid, nid, {'key': 'save', 'bundle': bundle})['location']['resultVersionId']
    uses = query(r, pid, 'asset.usages', assetId=asset['id'])['items']
    assert any(row.get('collection') == 'assets' for row in uses), uses
    edit(r, pid, nid, {'key': 'save', 'bundle': sample()})
    delete_asset(r, pid, asset['id'])
    node = query(r, pid, 'node.get', nodeId=nid)['node']
    result = submit(r, pid, 'node.select_result', {'nodeId': nid, 'resultVersionId': first},
                    [{'objectType': 'node', 'id': nid, 'revision': node['revision']}])
    assert result['error']['code'] == 'ASSET_DELETED'
    assert r.commands.submit(edit_request(r, pid, nid, {'key': 'undo'}))['error']['code'] == 'ASSET_DELETED'
    assert query(r, pid, 'motion.get', nodeId=nid)['bundle'] == sample()


@pytest.mark.parametrize('no_change', [False, True])
def test_motion_deleted_between_prepare_and_commit_is_rejected(runtime, monkeypatch, no_change):
    r = runtime
    pid, nid = new_node(r)
    bundle, asset = image_bundle(r, pid)
    if no_change:
        edit(r, pid, nid, {'key': 'save', 'bundle': bundle})
    command = edit_request(r, pid, nid, {'key': 'save', 'bundle': bundle})
    definition = r.commands.definitions['motion.edit']
    def prepare(cmd, digest):
        prepared = definition.prepare(cmd, digest)
        delete_asset(r, pid, asset['id'])
        return prepared
    monkeypatch.setitem(r.commands.definitions, 'motion.edit', replace(definition, prepare=prepare))
    receipt = r.commands.submit(command)
    assert receipt['outcome'] == 'rejected' and receipt['error']['code'] == 'ASSET_DELETED', receipt
    assert len(query(r, pid, 'node.results', nodeId=nid)['results']) == int(no_change)


def test_motion_mapping_preserves_text_models_and_refuses_unavailable_renderer(runtime):
    from .test_models import save, config
    r = runtime
    model = save(r, config())['catalog']['models'][0]
    pid, nid = new_node(r)
    listing = query(r, pid, 'generation.catalog', nodeId=nid)
    assert listing['defaultModelConfigId'] == model['id']
    capability = listing['items'][0]['capabilities'][0]
    assert capability['execution'] == {'available': False, 'reason': 'MOTION_RENDERER_UNAVAILABLE'}
    base = query(r, pid, 'generation.get', nodeId=nid)
    result = submit(r, pid, 'generation.save', {'nodeId': nid, 'specId': base['spec']['id'],
                    'promptParts': [{'type': 'text', 'text': '一个卡片淡入'}],
                    'modelBinding': {'modelConfigId': model['id'], 'modelId': model['modelName'],
                                     'capabilityKey': capability['key']},
                    'parameterSchemaKey': capability['parameterSchemaKey'], 'parameters': capability['defaults']}, base['expectedVersions'])
    assert result['outcome'] == 'applied', result
    assert not query(r, pid, 'creation.preflight', nodeId=nid)['executionAvailable']
    config_now = query(r, pid, 'generation.get', nodeId=nid)
    out = submit(r, pid, 'creation.submit', {'nodeId': nid, 'source': 'generation',
                 'specId': config_now['spec']['id']}, config_now['expectedVersions'])
    assert out['outcome'] == 'rejected' and out['error']['code'] == 'MOTION_RENDERER_UNAVAILABLE', out
    assert r.projects.read(pid)['jobs'] == []
    text_catalog = query(r, pid, 'generation.catalog', kind='text')
    assert text_catalog['defaultModelConfigId'] == model['id']
    assert text_catalog['items'][0]['capabilities'][0]['execution']['available']


@pytest.mark.parametrize('bad_source', [
    'fetch("url");', 'api.rect("card",0,0,100,60,8,window.color);',
    'while(true){}', 'api.background("#000000"); api.unknown();',
    'api.background("#000000"); api.rect([1],0,0,100,60,8,"#000000");',
])
def test_motion_source_profile_rejects_executable_or_malformed_input(bad_source):
    bundle = sample()
    bundle['source'] = 'export default function motion(api) {' + bad_source + '}'
    with pytest.raises(ContractError):
        compile_bundle(bundle)


def test_motion_group_and_aliased_resource_identity():
    bundle = sample()
    bundle['source'] = bundle['source'].replace('api.background("#000000")', 'api.background("transparent")')
    group = deepcopy(bundle['scene']['layers'][0])
    group.update(id='group', parentId=None, start=0, sourceOut=240 * FRAME, sourceDuration=240 * FRAME)
    bundle['scene']['layers'][0]['parentId'] = 'group'
    bundle['scene']['layers'].insert(0, group)
    compile_bundle(bundle)
    aid = str(uuid4())
    bundle['resources'] = {name: {'assetId': aid, 'kind': 'image', 'fingerprint': 'sha256:' + char * 64}
                           for name, char in [('one', 'a'), ('two', 'b')]}
    with pytest.raises(ContractError, match='ASSET_REF_MISMATCH'):
        compile_bundle(bundle)


def test_motion_competing_writers_publish_only_one_result(runtime):
    from concurrent.futures import ThreadPoolExecutor
    r = runtime
    pid, nid = new_node(r)
    first = sample()
    second = deepcopy(first)
    second['scene']['layers'][0]['pose']['x'] += 10
    commands = [edit_request(r, pid, nid, {'key': 'save', 'bundle': bundle}) for bundle in (first, second)]
    def attempt(command):
        try:
            return r.commands.submit(command)
        except ReceiptUnknown:
            # The shared publication lock can require receipt reconciliation.
            # Retry the exact operation after both writers have left prepare.
            return None
    with ThreadPoolExecutor(2) as pool:
        pending = list(pool.map(attempt, commands))
    receipts = [receipt or r.commands.submit(command) for command, receipt in zip(commands, pending)]
    assert sorted(receipt['outcome'] for receipt in receipts) == ['applied', 'rejected']
    state = r.projects.read(pid)
    assert state['assets'] == state['resultVersions'] == []
    assert query(r, pid, 'motion.get', nodeId=nid, scope='working')['bundle'] in (first, second)
    working_edit(r, pid, nid, {'key': 'publish'})
    assert len(r.projects.read(pid)['resultVersions']) == 1
    for command, receipt in zip(commands, receipts):
        assert r.commands.submit(command) == receipt


def test_motion_canvas_history_and_edit_history_remain_coherent(runtime):
    from .test_canvas_history import recover
    r = runtime
    pid, nid = new_node(r)
    first = edit(r, pid, nid, {'key': 'save', 'bundle': sample()})['location']['resultVersionId']
    second = edit(r, pid, nid, {'key': 'move', 'layerId': 'card', 'start': 0})['location']['resultVersionId']
    node = query(r, pid, 'node.get', nodeId=nid)['node']
    selected = submit(r, pid, 'node.select_result', {'nodeId': nid, 'resultVersionId': first},
                      [{'objectType': 'node', 'id': nid, 'revision': node['revision']}])
    assert selected['outcome'] == 'applied'
    assert recover(r, pid)[0]['outcome'] == 'applied'
    assert query(r, pid, 'motion.get', nodeId=nid)['resultVersionId'] == second
    edit(r, pid, nid, {'key': 'undo'})
    assert query(r, pid, 'motion.get', nodeId=nid)['bundle'] == sample()


def test_motion_foreign_dependency_missing_versions_and_locked_edit(runtime):
    r = runtime
    other = r.projects.create('foreign')['id']
    bundle, _asset = image_bundle(r, other)
    pid, nid = new_node(r)
    command = edit_request(r, pid, nid, {'key': 'save', 'bundle': bundle})
    assert r.commands.submit(command)['error']['code'] == 'ASSET_REF_MISMATCH'
    command = edit_request(r, pid, nid, {'key': 'save', 'bundle': sample()})
    command['expectedVersions'] = command['expectedVersions'][:1]
    assert r.commands.submit(command)['error']['code'] == 'VERSION_REQUIRED'
    node = query(r, pid, 'node.get', nodeId=nid)['node']
    assert submit(r, pid, 'node.set_lock', {'nodeId': nid, 'locked': True},
                  [{'objectType': 'node', 'id': nid, 'revision': node['revision']}])['outcome'] == 'applied'
    command = edit_request(r, pid, nid, {'key': 'save', 'bundle': sample()})
    assert r.commands.submit(command)['error']['code'] == 'NODE_LOCKED'
    assert not query(r, pid, 'motion.get', nodeId=nid)['operations'][0]['available']
    assert r.projects.read(pid)['assets'] == []


def test_motion_public_http_uses_the_same_contract_and_result(runtime):
    import asyncio
    import httpx
    from opendirector_local.transport import create_app
    r = runtime
    pid, nid = new_node(r)
    app = create_app(r)
    command = edit_request(r, pid, nid, {'key': 'save', 'bundle': sample()})
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://127.0.0.1',
                                    headers={'Authorization': 'Bearer ' + app.state.host.auth.token}) as client:
            response = await client.post('/api/v1/commands', json=command)
            assert response.status_code == 200, response.text
            assert response.json()['outcome'] == 'applied', response.text
            assert response.json() == r.commands.submit(command)
            response = await client.post('/api/v1/query', json={'contractVersion': 1, 'projectId': pid,
                                        'query': 'motion.get', 'payload': {'nodeId': nid}})
            assert response.status_code == 200, response.text
            assert response.json() == query(r, pid, 'motion.get', nodeId=nid)
    async def bounded():
        await asyncio.wait_for(scenario(), timeout=15)
    asyncio.run(bounded())


def test_motion_render_snapshot_and_distinct_video_result_contract(runtime):
    from opendirector_backend.modules.jobs.inputs import snapshot_fingerprint
    from opendirector_backend.modules.assets.storage import validate_result
    from opendirector_backend.modules.motion.results import video_node_id
    from opendirector_backend.modules.projects.records import ProjectView
    from .job_fixtures import task_pair
    r = runtime
    pid, nid = new_node(r)
    out = edit(r, pid, nid, {'key': 'save', 'bundle': sample()})
    state = r.projects.read(pid)
    result = state['resultVersions'][0]
    node = state['nodes'][0]
    fixture = json.loads((data_directory('examples') / 'complete-project.example.json').read_text())
    snapshot, job = task_pair(fixture)
    snapshot.update(projectId=pid, jobKind='motion_render',
                    targetNode={'nodeId': nid, 'kind': 'motion', 'title': node['title']},
                    configuration={'type': 'motion_render', 'sourceResultVersionId': result['id'],
                                   'rendererVersion': 'motion-2d-v1', 'background': '#000000',
                                   'output': {'delivery': 'video_node', 'width': 1280, 'height': 720,
                                              'frameRate': 30, 'frame': None}},
                    resolvedInputs=[{'referenceId': None, 'role': 'motion.source', 'order': 0,
                                     'subjectSlot': None, 'asset': result['asset'], 'metadata': state['assets'][0]['metadata'],
                                     'sourceTrace': {'nodeId': nid, 'kind': 'motion', 'title': node['title'],
                                                     'revision': node['revision'], 'resultVersionId': result['id']}}])
    snapshot['inputFingerprint'] = snapshot_fingerprint(snapshot)
    job.update(projectId=pid, targetNodeId=nid, kind='motion_render', executorKey='local.motion.render')
    with r.projects.open(pid).transaction() as tx:
        tx.insert('inputSnapshots', snapshot)
        tx.insert('jobs', job)
    assert r.jobs.executors.resolve(job, snapshot) is None
    changed = deepcopy(snapshot)
    changed['configuration']['background'] = '#ffffff'
    assert snapshot_fingerprint(changed) != snapshot['inputFingerprint']
    asset = deepcopy(next(a for a in fixture['assets'] if a['kind'] == 'video'))
    asset['id'] = str(uuid4())
    asset['provenance']['originNode']['nodeId'] = nid
    video = {**result, 'id': str(uuid4()), 'nodeId': video_node_id(job['id']), 'kind': 'rendered',
             'asset': {'assetId': asset['id'], 'kind': 'video', 'fingerprint': asset['fingerprint']},
             'sourceResultVersionId': out['location']['resultVersionId'], 'jobId': job['id'],
             'inputSnapshotId': snapshot['id'], 'outputIndex': 0}
    view = ProjectView({**r.projects.read(pid), 'assets': [*state['assets'], asset],
                        'resultVersions': [result, video]})
    validate_result(video, view)
    wrong = {**video, 'nodeId': nid}
    with pytest.raises(ContractError, match='MOTION_RENDER_OUTPUT_MISMATCH'):
        validate_result(wrong, view)


def test_motion_generic_cli_query_validates_shared_payload_and_response(runtime, monkeypatch):
    from opendirector_cli.client import LocalClient
    r = runtime
    pid, nid = new_node(r)
    out = edit(r, pid, nid, {'key': 'save', 'bundle': sample()})
    client = LocalClient('http://127.0.0.1:8765', token='isolated-test-token')
    monkeypatch.setattr(client, '_post', lambda path, request: r.queries.execute(request))
    for key in ('motion.get', 'motion.plan'):
        request = {'contractVersion': 1, 'projectId': pid, 'query': key,
                   'payload': {'nodeId': nid, 'resultVersionId': out['location']['resultVersionId']}}
        assert client.query(request) == r.queries.execute(request)
        response = deepcopy(r.queries.execute(request))
        response['nodeId'] = str(uuid4())
        with monkeypatch.context() as patch:
            patch.setattr(client, '_post', lambda path, request: response)
            with pytest.raises(ContractError, match='QUERY_RESPONSE_MISMATCH'):
                client.query(request)
