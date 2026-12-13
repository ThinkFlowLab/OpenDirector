from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from uuid import uuid4

import pytest

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import data_directory, loads
from opendirector_local.bootstrap import create_runtime


@pytest.fixture
def runtime():
    value = create_runtime()
    yield value
    value.projects.close_all()


def request(pid, name, payload, versions=()):
    return {'contractVersion': 1, 'projectId': pid, 'operationId': str(uuid4()), 'command': name,
            'payload': payload, 'expectedVersions': list(versions)}


def version(record, kind='node'):
    return {'objectType': kind, 'id': record['id'], 'revision': record['revision']}


def query(r, pid, name, payload):
    return r.queries.execute({'contractVersion': 1, 'projectId': pid, 'query': name, 'payload': payload})


def node(r, pid, identity):
    return next(n for n in r.projects.read(pid)['nodes'] if n['id'] == identity)


def create(r, pid, kind='text'):
    out = r.commands.submit(request(pid, 'node.create', {'kind': kind, 'title': kind, 'position': {'x': 0, 'y': 0}}))
    assert out['outcome'] == 'applied', out
    return node(r, pid, out['location']['nodeId'])


def context(r, pid, target, reference=None):
    state = r.projects.read(pid)
    target = next(n for n in state['nodes'] if n['id'] == target)
    spec = next((s for s in state['generationSpecs'] if s['id'] == target['binding'].get('generationSpecId')), None)
    versions = [version(target)] + ([version(spec, 'generation_spec')] if spec else [])
    refs = [a for a in state['references'] if spec and a['targetSpecId'] == spec['id']]
    versions += [version(a, 'reference') for a in refs if a['id'] == reference]
    return versions


def add_request(r, pid, source, target):
    return request(pid, 'reference.add', {'sourceNodeId': source, 'targetNodeId': target, 'role': 'reference'}, context(r, pid, target))


def add(r, pid, source, target):
    out = r.commands.submit(add_request(r, pid, source, target))
    assert out['outcome'] == 'applied', out
    return next(a for a in r.projects.read(pid)['references'] if a['id'] in {
        c['id'] for c in out['changes'] if c['objectType'] == 'reference' and c['action'] == 'created'})


def remove_ref(r, pid, ref):
    spec = next(s for s in r.projects.read(pid)['generationSpecs'] if s['id'] == ref['targetSpecId'])
    payload = {'referenceId': ref['id']}
    return request(pid, 'reference.remove', payload, context(r, pid, spec['ownerNodeId'], ref['id']))


def status(r, pid, reference):
    return query(r, pid, 'reference.status', {'referenceId': reference['id']})['items'][0]


def save_text(r, pid, nid, text):
    n = node(r, pid, nid)
    out = r.commands.submit(request(pid, 'node.save_text', {'nodeId': nid, 'text': text, 'format': 'plain',
        'baseResultVersionId': n['currentResultVersionId'], 'baseSelectionRevision': n['selectionRevision'],
        'importToken': None}, [version(n)]))
    assert out['outcome'] == 'applied', out
    return node(r, pid, nid)


def select(r, pid, nid, result):
    out = r.commands.submit(request(pid, 'node.select_result', {'nodeId': nid, 'resultVersionId': result},
                                    [version(node(r, pid, nid))]))
    assert out['outcome'] == 'applied', out.get('error')


def seed_history(r, *, self_loop=False, missing_inputs=False):
    """Valid historical generation facts and verified bytes; no real model execution."""
    state = loads((data_directory('examples') / 'complete-project.example.json').read_bytes())
    if self_loop:
        target = next(n for n in state['nodes'] if n['kind'] == 'video')
        previous = min((v for v in state['resultVersions'] if v['nodeId'] == target['id']), key=lambda v: v['sequence'])
        current = next(v for v in state['resultVersions'] if v['id'] == target['currentResultVersionId'])
        state['references'][0]['sourceNodeId'] = target['id']
        snapshot = next(s for s in state['inputSnapshots'] if s['id'] == current['inputSnapshotId'])
        used = snapshot['resolvedInputs'][0]
        used['asset'] = deepcopy(previous['asset'])
        used['sourceTrace'].update(nodeId=target['id'], kind=target['kind'], title=target['title'],
                                   revision=target['revision'], resultVersionId=previous['id'])
    if missing_inputs:
        current = next(n for n in state['nodes'] if n['kind'] == 'video')['currentResultVersionId']
        result = next(v for v in state['resultVersions'] if v['id'] == current)
        next(s for s in state['inputSnapshots'] if s['id'] == result['inputSnapshotId'])['resolvedInputs'] = []
    assets = {a['id']: a for a in state['assets']}
    contents = {identity: ('fixture-content-' + identity).encode() for identity in assets}
    for identity, asset in assets.items():
        asset['fingerprint'] = 'sha256:' + sha256(contents[identity]).hexdigest()
        asset['metadata']['sizeBytes'] = len(contents[identity])

    def patch(value):
        if isinstance(value, dict):
            if 'assetId' in value:
                value['fingerprint'] = assets[value['assetId']]['fingerprint']
            if 'sourceTrace' in value and 'asset' in value:
                value['metadata'] = deepcopy(assets[value['asset']['assetId']]['metadata'])
            for child in value.values():
                patch(child)
        elif isinstance(value, list):
            for child in value:
                patch(child)
    patch(state)
    from opendirector_backend.modules.jobs.inputs import snapshot_fingerprint
    for snapshot in state['inputSnapshots']:
        snapshot['inputFingerprint']=snapshot_fingerprint(snapshot)
    from opendirector_backend.modules.projects.records import ProjectView
    state['nodes'] = [r.projects.store.registry.normalize_record('nodes', n, ProjectView(state)) for n in state['nodes']]
    r.projects.store.create(state['project'])
    pid = state['project']['id']
    with r.projects.open(pid).transaction() as tx:
        for definition in r.projects.store.registry.definitions():
            for record in state[definition['collection']]:
                tx.insert(definition['collection'], record)
    directory = r.projects.store.directory(pid) / 'assets'
    directory.mkdir(exist_ok=True)
    for identity, data in contents.items():
        (directory / identity).write_bytes(data)
    return pid, state


@pytest.mark.parametrize('origin', ['ui', 'cli', 'agent'])
@pytest.mark.parametrize('kind', ['text', 'video', 'audio'])
def test_blank_reference_creates_owned_config_replays_and_reopens(runtime, origin, kind):
    r = runtime
    pid = r.projects.create('参考')['id']
    source, target = create(r, pid, kind), create(r, pid, 'image')
    command = add_request(r, pid, source['id'], target['id'])
    out = r.commands.submit(command, origin=origin)
    assert out['outcome'] == 'applied' and len([c for c in out['changes'] if c['objectType']!='history_state']) == 3
    assert r.commands.submit(command, origin='cli') == out
    state = r.projects.read(pid)
    assert node(r, pid, source['id']) == source
    assert node(r, pid, target['id'])['binding']['role'] == 'empty'
    ref = state['references'][0]
    assert status(r, pid, ref)['state'] == 'unavailable'
    assert status(r, pid, ref)['reason'] == 'INPUT_NOT_READY'
    preflight = query(r, pid, 'creation.preflight', {'nodeId': target['id']})
    assert not preflight['inputsReady'] and not preflight['executionAvailable']
    assert r.projects.read(pid) == state
    r.projects.close_all()
    assert r.projects.read(pid) == state
    removed = r.commands.submit(remove_ref(r, pid, ref))
    assert removed['outcome'] == 'applied'
    assert r.commands.submit(command) == out
    assert r.projects.read(pid)['references'] == []


def test_matrix_candidates_both_directions_and_empty_sources(runtime):
    r = runtime
    pid = r.projects.create('矩阵')['id']
    nodes = {kind: create(r, pid, kind) for kind in ['text', 'image', 'video', 'audio']}
    for source_kind, source in nodes.items():
        for target_kind, target in nodes.items():
            before = r.projects.read(pid)
            right = query(r, pid, 'reference.candidates', {'anchorNodeId': source['id'], 'direction': 'downstream',
                'prospectiveKind': target_kind, 'candidateNodeIds': [target['id']]})
            left = query(r, pid, 'reference.candidates', {'anchorNodeId': target['id'], 'direction': 'upstream',
                'prospectiveKind': source_kind, 'candidateNodeIds': [source['id']]})
            for value in [right, left]:
                assert value['typeCandidates'][0]['allowed']
                assert value['nodeCandidates'][0]['allowed']
            assert r.projects.read(pid) == before
            out = r.commands.submit(add_request(r, pid, source['id'], target['id']))
            assert out['outcome'] == 'applied', out
    assert len(r.projects.read(pid)['references']) == 16
    saved = r.projects.read(pid)
    r.projects.close_all()
    assert r.projects.read(pid) == saved


def test_versions_locks_duplicates_and_read_only_source(runtime):
    r = runtime
    pid = r.projects.create('并发')['id']
    source, target = create(r, pid), create(r, pid)
    r.commands.submit(request(pid, 'node.set_lock', {'nodeId': source['id'], 'locked': True}, [version(source)]))
    source = node(r, pid, source['id'])
    command = add_request(r, pid, source['id'], target['id'])
    missing = deepcopy(command)
    missing['operationId'] = str(uuid4())
    missing['expectedVersions'] = []
    assert r.commands.submit(missing)['error']['code'] == 'VERSION_REQUIRED'
    # No expected revision for the read-only source is needed.
    source_changed = request(pid, 'node.rename', {'nodeId': source['id'], 'title': '改名'}, [version(source)])
    assert r.commands.submit(source_changed)['outcome'] == 'applied'
    assert r.commands.submit(command)['outcome'] == 'applied'
    ref = r.projects.read(pid)['references'][0]
    duplicate = r.commands.submit(add_request(r, pid, source['id'], target['id']))
    assert duplicate['error']['code'] == 'REFERENCE_DUPLICATE'
    stale = add_request(r, pid, target['id'], target['id'])
    target = node(r, pid, target['id'])
    r.commands.submit(request(pid, 'node.set_lock', {'nodeId': target['id'], 'locked': True}, [version(target)]))
    assert r.commands.submit(stale)['error']['code'] == 'VERSION_CONFLICT'
    before = r.projects.read(pid)
    for cmd in [add_request(r, pid, target['id'], target['id']), remove_ref(r, pid, ref)]:
        assert r.commands.submit(cmd)['error']['code'] == 'NODE_LOCKED'
        assert r.projects.read(pid) == before
    candidates = query(r, pid, 'reference.candidates', {'anchorNodeId': target['id'], 'direction': 'upstream'})
    assert all(row['reason'] == 'NODE_LOCKED' for row in candidates['nodeCandidates'])
    capability = query(r, pid, 'node.capabilities', {'nodeId': target['id']})
    assert next(o for o in capability['operations'] if o['key'] == 'reference.add')['reason'] == 'node_locked'


@pytest.mark.parametrize('flag', [False, True])
def test_reference_enablement_is_not_a_public_write_or_stored_field(runtime, flag):
    r = runtime
    pid = r.projects.create('参考统一生效')['id']
    source, target = create(r, pid), create(r, pid)
    command = add_request(r, pid, source['id'], target['id'])
    before = r.projects.read(pid)
    command['payload']['enabled'] = flag
    with pytest.raises(ContractError, match='SCHEMA_VALIDATION_FAILED'):
        r.commands.submit(command)
    assert r.projects.read(pid) == before
    ref = add(r, pid, source['id'], target['id'])
    assert 'enabled' not in ref
    before = r.projects.read(pid)
    legacy = request(pid, 'reference.update', {'referenceId': ref['id'], 'role': 'reference', 'enabled': flag},
                     context(r, pid, target['id'], ref['id']))
    with pytest.raises(ContractError, match='SCHEMA_VALIDATION_FAILED'):
        r.commands.submit(legacy)
    assert 'reference.update' not in r.commands.available_commands()
    assert all(o['key'] != 'reference.update' for o in query(r, pid, 'node.capabilities', {'nodeId': target['id']})['operations'])
    assert r.projects.read(pid) == before
    invalid = {**ref, 'enabled': flag}
    with pytest.raises(ContractError, match='SCHEMA_VALIDATION_FAILED'):
        r.commands.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Reference', invalid)


def test_reference_recreation_appends_without_invalidating_history_and_preserves_other_sequences(runtime):
    r = runtime
    pid, original = seed_history(r)
    ref = original['references'][0]
    target = next(n for n in original['nodes'] if n['kind'] == 'video')
    source = create(r, pid)
    added = add(r, pid, source['id'], target['id'])
    assert added['order'] == 1 and status(r, pid, ref)['state'] == 'matched'
    removal = remove_ref(r, pid, ref)
    removed = r.commands.submit(removal)
    assert {c['objectType'] for c in removed['changes']} == {'reference', 'generation_spec','history_state'}
    state = r.projects.read(pid)
    spec = state['generationSpecs'][0]
    assert spec['promptParts'] == [original['generationSpecs'][0]['promptParts'][0],{'type':'reference','referenceId':added['id']}]
    assert all(row['id'] != ref['id'] for row in state['references'])
    assert state['resultVersions'] == original['resultVersions'] and state['inputSnapshots'] == original['inputSnapshots']
    assert r.commands.submit(removal) == removed
    assert r.projects.read(pid) == state
    recreated = add(r, pid, ref['sourceNodeId'], target['id'])
    assert recreated['id'] != ref['id'] and recreated['order'] == 2
    rows = query(r, pid, 'reference.status', {'targetNodeId': target['id']})['items']
    assert [(row['reference']['id'], row['reference']['order']) for row in rows] == [(added['id'], 1), (recreated['id'], 2)]
    assert rows[1]['state'] == 'matched'
    assert rows[1]['currentInput']['order'] == 2 and rows[1]['usedInput']['order'] == 0
    assert rows[1]['currentInput']['asset'] == rows[1]['usedInput']['asset']
    versions = sorted((item for item in original['resultVersions'] if item['nodeId'] == ref['sourceNodeId']), key=lambda item:item['sequence'])
    select(r, pid, ref['sourceNodeId'], versions[0]['id'])
    assert status(r, pid, recreated)['state'] == 'stale'
    select(r, pid, ref['sourceNodeId'], versions[-1]['id'])
    assert status(r, pid, recreated)['state'] == 'matched'
    old_revision = r.projects.read(pid)['generationSpecs'][0]['revision']
    assert r.commands.submit(remove_ref(r, pid, added))['outcome'] == 'applied'
    assert r.projects.read(pid)['generationSpecs'][0]['revision'] == old_revision + 1
    assert r.projects.read(pid)['references'][0]['order'] == 2
    assert status(r, pid, recreated)['state'] == 'matched'


@pytest.mark.parametrize('value', [None, 0, 50])
def test_manual_reference_positions_and_reorder_commands_are_rejected(runtime, value):
    r = runtime
    pid = r.projects.create('自动添加顺序')['id']
    source, target = create(r, pid), create(r, pid)
    before = r.projects.read(pid)
    invalid = add_request(r, pid, source['id'], target['id'])
    invalid['payload']['order'] = value
    with pytest.raises(ContractError, match='SCHEMA_VALIDATION_FAILED'):
        r.commands.submit(invalid)
    assert r.projects.read(pid) == before
    reference = add(r, pid, source['id'], target['id'])
    before = r.projects.read(pid)
    invalid = request(pid, 'reference.reorder', {'targetNodeId':target['id'],'referenceIds':[reference['id']]},
                      context(r, pid, target['id']))
    with pytest.raises(ContractError, match='SCHEMA_VALIDATION_FAILED'):
        r.commands.submit(invalid)
    assert 'reference.reorder' not in r.commands.available_commands()
    assert all(item['key'] != 'reference.reorder' for item in query(r, pid, 'node.capabilities', {'nodeId':target['id']})['operations'])
    assert r.projects.read(pid) == before


def test_reference_queries_and_preflight_keep_accepted_addition_order(runtime):
    r = runtime
    pid = r.projects.create('添加序列')['id']
    sources = [create(r, pid) for _ in range(3)]
    target = create(r, pid)
    for index, source in enumerate(sources):
        save_text(r, pid, source['id'], f'正文 {index}')
    refs = [add(r, pid, source['id'], target['id']) for source in reversed(sources)]
    read = query(r, pid, 'generation.get', {'nodeId':target['id']})
    assert [(ref['id'],ref['order']) for ref in read['references']] == [(ref['id'],index) for index,ref in enumerate(refs)]
    preflight = query(r, pid, 'creation.preflight', {'nodeId':target['id']})
    assert preflight['inputsReady'] and [item['sourceNodeId'] for item in preflight['resolvedInputs']] == [source['id'] for source in reversed(sources)]
    assert r.commands.submit(remove_ref(r, pid, refs[1]))['outcome'] == 'applied'
    recreated = add(r, pid, refs[1]['sourceNodeId'], target['id'])
    read = query(r, pid, 'generation.get', {'nodeId':target['id']})
    assert [(ref['id'],ref['order']) for ref in read['references']] == [(refs[0]['id'],0),(refs[2]['id'],2),(recreated['id'],3)]


def test_two_adds_same_spec_revision_conflict_and_replay(runtime):
    r = runtime
    pid = r.projects.create('竞争')['id']
    source, target, other = [create(r, pid) for _ in range(3)]
    add(r, pid, target['id'], target['id'])
    commands = [add_request(r, pid, n['id'], target['id']) for n in [source, other]]
    with ThreadPoolExecutor(2) as pool:
        receipts = list(pool.map(r.commands.submit, commands))
    assert sorted(out['outcome'] for out in receipts) == ['applied', 'rejected']
    assert next(out for out in receipts if out['outcome'] == 'rejected')['error']['code'] == 'VERSION_CONFLICT'
    for command, receipt in zip(commands, receipts):
        assert r.commands.submit(command) == receipt
    assert len(r.projects.read(pid)['references']) == 2
    loser = next(command for command,receipt in zip(commands,receipts) if receipt['outcome'] == 'rejected')
    retried = add(r, pid, loser['payload']['sourceNodeId'], target['id'])
    assert retried['order'] == 2


def test_connected_creation_both_directions_and_atomic_rejection(runtime):
    r = runtime
    pid = r.projects.create('关联创建')['id']
    anchor = create(r, pid, 'image')
    for direction in ['upstream', 'downstream']:
        command = request(pid, 'node.create_connected', {'anchorNodeId': anchor['id'], 'direction': direction,
            'kind': 'text', 'title': '关联文本', 'position': {'x': 99, 'y': 10}},
            context(r, pid, anchor['id']) if direction == 'upstream' else [])
        out = r.commands.submit(command)
        assert out['outcome'] == 'applied' and r.commands.submit(command) == out
        new_id = out['location']['nodeId']
        state = r.projects.read(pid)
        assert next(n for n in state['nodes'] if n['id'] == new_id)['revision'] == 1
        ref = next(a for a in state['references'] if a['id'] in {c['id'] for c in out['changes'] if c['action'] == 'created'})
        spec = next(s for s in state['generationSpecs'] if s['id'] == ref['targetSpecId'])
        assert (ref['sourceNodeId'], spec['ownerNodeId']) == ((new_id, anchor['id']) if direction == 'upstream' else (anchor['id'], new_id))
    connected = request(pid, 'node.create_connected', {'anchorNodeId': anchor['id'], 'direction': 'upstream',
        'kind': 'audio', 'title': '音频上游', 'position': {'x': 0, 'y': 0}}, context(r, pid, anchor['id']))
    out = r.commands.submit(connected)
    assert out['outcome'] == 'applied' and r.commands.submit(connected) == out
    before = r.projects.read(pid)
    assert len(before['nodes']) == 4 and len(before['references']) == 3
    foreign = r.projects.create('另一个工程')['id']
    foreign_node = create(r, foreign)
    denied = r.commands.submit(add_request(r, pid, foreign_node['id'], anchor['id']))
    assert denied['error']['code'] == 'NOT_FOUND' and r.projects.read(pid) == before


def test_resolution_formal_only_whitespace_drafts_and_readonly(runtime):
    r = runtime
    pid = r.projects.create('内容解析')['id']
    source, target = create(r, pid), create(r, pid)
    ref = add(r, pid, source['id'], target['id'])
    assert status(r, pid, ref)['reason'] == 'INPUT_NOT_READY'
    save_text(r, pid, source['id'], '有效正文')
    assert status(r, pid, ref)['reason'] == 'NOT_USED'
    save_text(r, pid, target['id'], '手动结果')
    assert status(r, pid, ref)['reason'] == 'NO_GENERATION_EVIDENCE'
    state = r.projects.read(pid)
    preflight = query(r, pid, 'creation.preflight', {'nodeId': target['id']})
    assert preflight['inputsReady'] and not preflight['executionAvailable']
    assert len(preflight['resolvedInputs']) == 1
    assert r.projects.read(pid) == state
    save_text(r, pid, source['id'], ' \n\t')
    assert status(r, pid, ref)['reason'] == 'INPUT_NOT_READY'
    assert not query(r, pid, 'creation.preflight', {'nodeId': target['id']})['inputsReady']
    assert r.commands.submit(remove_ref(r, pid, ref))['outcome'] == 'applied'
    preflight = query(r, pid, 'creation.preflight', {'nodeId': target['id']})
    assert preflight['inputsReady'] and preflight['resolvedInputs'] == []


def test_history_switching_semantics_movement_and_reference_recreation(runtime):
    r = runtime
    pid, original = seed_history(r)
    ref = original['references'][0]
    a = next(n for n in original['nodes'] if n['kind'] == 'image')
    b = next(n for n in original['nodes'] if n['kind'] == 'video')
    ar = sorted((v for v in original['resultVersions'] if v['nodeId'] == a['id']), key=lambda v: v['sequence'])
    br = sorted((v for v in original['resultVersions'] if v['nodeId'] == b['id']), key=lambda v: v['sequence'])
    # A2/B2, A1/B2, A2/B2, A1/B1, A2/B1, A2/B2.
    for av, bv, expected in [(1, 1, 'matched'), (0, 1, 'stale'), (1, 1, 'matched'),
                             (0, 0, 'matched'), (1, 0, 'stale'), (1, 1, 'matched')]:
        select(r, pid, a['id'], ar[av]['id'])
        select(r, pid, b['id'], br[bv]['id'])
        assert status(r, pid, ref)['state'] == expected
        assert r.projects.read(pid)['generationSpecs'] == original['generationSpecs']
    a = node(r, pid, a['id'])
    r.commands.submit(request(pid, 'node.move', {'nodeId': a['id'], 'x': -50, 'y': 88}, [version(a)]))
    a = node(r, pid, a['id'])
    r.commands.submit(request(pid, 'node.rename', {'nodeId': a['id'], 'title': '新名称'}, [version(a)]))
    assert status(r, pid, ref)['state'] == 'matched'
    assert r.commands.submit(remove_ref(r, pid, ref))['outcome'] == 'applied'
    recreated = add(r, pid, a['id'], b['id'])
    assert recreated['id'] != ref['id'] and status(r, pid, recreated)['state'] == 'matched'
    directory = r.projects.store.directory(pid) / 'assets'
    current = status(r, pid, recreated)['currentInput']['asset']['assetId']
    data = (directory / current).read_bytes()
    (directory / current).write_bytes(b'corrupt')
    unavailable = status(r, pid, recreated)
    assert unavailable['reason'] == 'REFERENCE_UNAVAILABLE' and unavailable['usedInput'] is not None
    (directory / current).unlink()
    assert status(r, pid, recreated)['reason'] == 'REFERENCE_UNAVAILABLE'
    (directory / current).write_bytes(data)
    assert status(r, pid, recreated)['state'] == 'matched'


def test_self_loop_uses_adopted_current_result_without_recursive_execution(runtime):
    r = runtime
    pid = r.projects.create('自环')['id']
    n = create(r, pid)
    ref = add(r, pid, n['id'], n['id'])
    assert status(r, pid, ref)['reason'] == 'INPUT_NOT_READY'
    save_text(r, pid, n['id'], 'G1')
    previous = query(r, pid, 'creation.preflight', {'nodeId': n['id']})['resolvedInputs'][0]
    save_text(r, pid, n['id'], 'G2')
    current = query(r, pid, 'creation.preflight', {'nodeId': n['id']})['resolvedInputs'][0]
    assert previous['asset'] != current['asset']
    assert r.projects.read(pid)['jobs'] == []
    # A stored G2 using G1 is stale after adoption because its next input is G2.
    history_pid, history = seed_history(r, self_loop=True)
    value = status(r, history_pid, history['references'][0])
    assert value['state'] == 'stale'
    assert value['usedInput']['sourceNodeId'] == value['currentInput']['sourceNodeId']
    assert value['usedInput']['asset'] != value['currentInput']['asset']
    assert len(r.projects.read(history_pid)['jobs']) == len(history['jobs'])


@pytest.mark.parametrize('missing', ['outputs', 'inputs'])
def test_unknown_evidence_never_claims_matched(runtime, missing):
    r = runtime
    pid, original = seed_history(r, missing_inputs=missing == 'inputs')
    # Defend the projection against incomplete evidence without rewriting the
    # append-only output facts of a persisted successful task.
    b = next(n for n in original['nodes'] if n['kind'] == 'video')
    result = next(v for v in original['resultVersions'] if v['id'] == b['currentResultVersionId'])
    if missing == 'outputs':
        from opendirector_backend.modules.canvas.reference_queries import Resolver
        incomplete=deepcopy(original)
        next(j for j in incomplete['jobs'] if j['id']==result['jobId'])['outputs']=[]
        value=Resolver(incomplete,r.assets).status(original['references'][0],b)
        assert r.projects.read(pid)['jobs']==original['jobs']
    else:
        value = status(r, pid, original['references'][0])
    assert value['state'] == 'unknown' and value['reason'] == 'GENERATION_EVIDENCE_UNAVAILABLE'


def test_upload_conversion_cleans_edges_increments_spec_and_preserves_outgoing(runtime):
    from .test_node_content import png
    r = runtime
    pid = r.projects.create('上传转换')['id']
    source, target, downstream = create(r, pid), create(r, pid, 'image'), create(r, pid)
    incoming_ref = add(r, pid, source['id'], target['id'])
    outgoing_ref = add(r, pid, target['id'], downstream['id'])
    upload = r.assets.upload(pid, 'image', BytesIO(png()))
    preview = query(r, pid, 'node.import_file_preview', {'nodeId': target['id'], 'importToken': upload['importToken'], 'name': 'image.png'})
    payload = {'nodeId': target['id'], 'importToken': upload['importToken'], 'name': 'image.png',
               'incomingPolicy': 'reject', 'impactFingerprint': None}
    before = r.projects.read(pid)
    denied = r.commands.submit(request(pid, 'node.import_file', payload, preview['expectedVersions']))
    assert denied['error']['code'] == 'REFERENCE_IMPACT_REQUIRED' and r.projects.read(pid) == before
    old_spec = next(s for s in before['generationSpecs'] if s['id'] == incoming_ref['targetSpecId'])
    payload.update(incomingPolicy='remove_confirmed', impactFingerprint=preview['impactFingerprint'])
    out = r.commands.submit(request(pid, 'node.import_file', payload, preview['expectedVersions']))
    assert out['outcome'] == 'applied', out
    state = r.projects.read(pid)
    assert {a['id'] for a in state['references']} == {outgoing_ref['id']}
    assert next(s for s in state['generationSpecs'] if s['id'] == old_spec['id'])['revision'] == old_spec['revision'] + 1
    assert node(r, pid, target['id'])['binding']['role'] == 'material'
    assert r.commands.submit(add_request(r, pid, source['id'], target['id']))['error']['code'] == 'CREATION_MODE_CONFLICT'
    assert status(r, pid, outgoing_ref)['state'] == 'pending'


def test_reference_queries_reject_ambiguous_scope_and_unknown_fields(runtime):
    r = runtime
    pid = r.projects.create('契约')['id']
    n = create(r, pid)
    for payload in [{}, {'targetNodeId': n['id'], 'referenceId': str(uuid4())}, {'targetNodeId': n['id'], 'unknown': 1}]:
        with pytest.raises(ContractError, match='SCHEMA_VALIDATION_FAILED'):
            query(r, pid, 'reference.status', payload)
    with pytest.raises(ContractError, match='NOT_FOUND'):
        query(r, pid, 'reference.status', {'referenceId': str(uuid4())})
    assert query(r, pid, 'reference.status', {'targetNodeId': n['id']})['items'] == []
    before = r.projects.read(pid)
    r.projects.close_all()
    query(r, pid, 'reference.candidates', {'anchorNodeId': n['id'], 'direction': 'downstream'})
    query(r, pid, 'creation.preflight', {'nodeId': n['id']})
    assert r.projects.read(pid) == before
    assert r.projects.open_ids() == []
