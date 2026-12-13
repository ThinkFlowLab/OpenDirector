"""Public configuration intent, references, strict baselines, and opaque legacy models."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from uuid import uuid4

import pytest

from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime
from .test_references import request, version, create, query, add, node, save_text, seed_history, remove_ref


@pytest.fixture
def runtime():
    value = create_runtime()
    yield value
    value.archives.close()
    value.processes.shutdown()
    value.projects.close_all()


def read(r, pid, nid):
    return query(r, pid, 'generation.get', {'nodeId': nid})


def save_request(config, text='提示词', **overrides):
    payload = {'nodeId': config['nodeId'], 'specId': config['spec']['id'] if config['spec'] else None,
               'promptParts': [{'type': 'text', 'text': text}], 'modelBinding': None,
               'parameterSchemaKey': None, 'parameters': {}, **overrides}
    return request(config['projectId'], 'generation.save', payload, config['expectedVersions'])


@pytest.mark.parametrize('kind,origin', [('text', 'ui'), ('image', 'agent'), ('video', 'cli'), ('audio', 'system')])
def test_save_query_nochange_replay_and_reopen_without_results(runtime, kind, origin):
    r = runtime
    pid = r.projects.create('配置')['id']
    n = create(r, pid, kind)
    before = r.projects.read(pid)
    config = read(r, pid, n['id'])
    assert config['node'] == n and config['spec'] is None and config['references'] == []
    assert config['expectedVersions'] == [version(n)]
    assert not config['modelAvailability']['available']
    assert next(o for o in config['operations'] if o['key'] == 'generation.save')['available']
    assert not next(o for o in config['operations'] if o['key'] == 'creation.submit')['available']
    assert r.projects.read(pid) == before
    command = save_request(config, text='  原样保留\n提示词  ')
    receipt = r.commands.submit(command, origin=origin)
    assert receipt['outcome'] == 'applied'
    assert {c['objectType'] for c in receipt['changes']} == {'node', 'generation_spec','history_state'}
    current = read(r, pid, n['id'])
    assert current['spec']['promptParts'] == command['payload']['promptParts']
    assert current['node']['binding']['role'] == n['binding']['role']
    assert current['node']['currentResultVersionId'] is None
    state = r.projects.read(pid)
    for collection in ['assets', 'resultVersions', 'inputSnapshots', 'jobs', 'adoptionRecords']:
        assert state[collection] == []
    assert r.commands.submit(command, origin='cli') == receipt
    nochange = r.commands.submit(save_request(current, promptParts=command['payload']['promptParts']))
    assert nochange['changes'] == [] and r.projects.read(pid) == state
    r.projects.close_all()
    assert read(r, pid, n['id']) == current
    assert r.projects.read(pid) == state


@pytest.mark.parametrize('parts', [[], [{'type': 'text', 'text': ''}]])
def test_empty_first_save_is_readonly_but_whitespace_is_explicit(runtime, parts):
    r = runtime
    pid = r.projects.create('空配置')['id']
    n = create(r, pid)
    config = read(r, pid, n['id'])
    before = r.projects.read(pid)
    out = r.commands.submit(save_request(config, promptParts=parts))
    assert out['changes'] == [] and r.projects.read(pid) == before
    out = r.commands.submit(save_request(config, text=' '))
    assert out['outcome'] == 'applied' and read(r, pid, n['id'])['spec']['promptParts'][0]['text'] == ' '


def test_reference_tokens_share_identity_allow_blank_and_cleanup_atomically(runtime):
    r = runtime
    pid = r.projects.create('引用配置')['id']
    a, b, target = [create(r, pid) for _ in range(3)]
    one, two = add(r, pid, a['id'], target['id']), add(r, pid, b['id'], target['id'])
    config = read(r, pid, target['id'])
    assert [row['id'] for row in config['references']] == [one['id'], two['id']]
    parts = [{'type': 'text', 'text': '参考 '}, {'type': 'reference', 'referenceId': one['id']},
             {'type': 'text', 'text': ' 和 '}, {'type': 'reference', 'referenceId': one['id']}]
    original = save_request(config, promptParts=parts)
    assert r.commands.submit(original)['outcome'] == 'applied'
    state = r.projects.read(pid)
    assert {r['id']: r for r in state['references']} == {r['id']: r for r in [one, two]}
    # Source content changes are read-only inputs, not stale target/config versions.
    next_save = save_request(read(r, pid, target['id']), promptParts=parts+[{'type': 'text', 'text': '。'}])
    save_text(r, pid, a['id'], '来源后来保存')
    assert r.commands.submit(next_save)['outcome'] == 'applied'
    current = read(r, pid, target['id'])
    assert r.commands.submit(remove_ref(r, pid, one))['outcome'] == 'applied'
    assert all(p['type'] == 'text' for p in read(r, pid, target['id'])['spec']['promptParts'])
    assert r.commands.submit(save_request(current, promptParts=parts))['error']['code'] == 'VERSION_CONFLICT'
    before = r.projects.read(pid)
    rejected = r.commands.submit(save_request(read(r, pid, target['id']), promptParts=parts))
    assert rejected['error']['code'] == 'PROMPT_REFERENCE_INVALID' and r.projects.read(pid) == before
    replacement = add(r, pid, a['id'], target['id'])
    assert replacement['id'] != one['id']
    cleared = read(r, pid, target['id'])
    assert r.commands.submit(save_request(cleared, promptParts=[]))['outcome'] == 'applied'
    assert len(r.projects.read(pid)['references']) == 2
    assert read(r, pid, target['id'])['spec']['id'] == config['spec']['id']


@pytest.mark.parametrize('case', ['missing', 'foreign'])
def test_tokens_cannot_target_missing_or_other_nodes_reference(runtime, case):
    r = runtime
    pid = r.projects.create('引用归属')['id']
    source, target, other = [create(r, pid) for _ in range(3)]
    foreign = add(r, pid, source['id'], other['id'])
    config = read(r, pid, target['id'])
    before = r.projects.read(pid)
    identity = foreign['id'] if case == 'foreign' else str(uuid4())
    out = r.commands.submit(save_request(config, promptParts=[{'type': 'reference', 'referenceId': identity}]))
    assert out['error']['code'] == 'PROMPT_REFERENCE_INVALID'
    assert r.projects.read(pid) == before


def test_stale_creation_binding_and_missing_versions_do_not_overwrite(runtime):
    r = runtime
    pid = r.projects.create('配置版本')['id']
    n, source = create(r, pid), create(r, pid)
    empty = read(r, pid, n['id'])
    add(r, pid, source['id'], n['id'])
    before = r.projects.read(pid)
    assert r.commands.submit(save_request(empty))['error']['code'] == 'GENERATION_SPEC_CHANGED'
    current = read(r, pid, n['id'])
    missing = save_request(current)
    missing['expectedVersions'] = [version(current['node'])]
    assert r.commands.submit(missing)['error']['code'] == 'VERSION_REQUIRED'
    wrong = save_request(current, specId=str(uuid4()))
    assert r.commands.submit(wrong)['error']['code'] == 'GENERATION_SPEC_CHANGED'
    assert r.projects.read(pid) == before


@pytest.mark.parametrize('existing', [False, True])
def test_two_writers_use_one_spec_and_rejected_requests_replay(runtime, existing):
    r = runtime
    pid = r.projects.create('并发配置')['id']
    n = create(r, pid)
    if existing:
        r.commands.submit(save_request(read(r, pid, n['id'])))
    config = read(r, pid, n['id'])
    commands = [save_request(config, text=text) for text in ['甲', '乙']]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(r.commands.submit, commands))
    assert sorted(out['outcome'] for out in results) == ['applied', 'rejected']
    assert len(r.projects.read(pid)['generationSpecs']) == 1
    for cmd, result in zip(commands, results):
        assert r.commands.submit(cmd) == result
    assert next(out for out in results if out['outcome'] == 'rejected')['error']['code'] == (
        'VERSION_CONFLICT' if existing else 'GENERATION_SPEC_CHANGED')


@pytest.mark.parametrize('values,code', [({'parameters': {'duration': 3}}, 'PARAMETERS_WITHOUT_MODEL'),
    ({'parameterSchemaKey': 'future:v1'}, 'PARAMETERS_WITHOUT_MODEL'),
    ({'modelBinding': {'modelConfigId': str(uuid4()), 'modelId': 'unavailable', 'capabilityKey': 'image.generate'}}, 'MODEL_UNAVAILABLE')])
def test_new_unvalidated_model_parameters_are_rejected(runtime, values, code):
    r = runtime
    pid = r.projects.create('参数边界')['id']
    n = create(r, pid, 'image')
    before = r.projects.read(pid)
    out = r.commands.submit(save_request(read(r, pid, n['id']), **values))
    assert out['error']['code'] == code and r.projects.read(pid) == before


def test_opaque_model_roundtrip_prompt_edit_and_clear_preserve_history(runtime):
    r = runtime
    pid, state = seed_history(r)
    spec = state['generationSpecs'][0]
    with r.projects.open(pid).transaction() as tx:
        changed = {**deepcopy(spec), 'revision': spec['revision']+1}
        changed['parameters']['opaqueFlag'] = 1
        tx.update('generationSpecs', changed, spec['revision'])
    config = read(r, pid, spec['ownerNodeId'])
    assert config['modelAvailability'] == {'available': False, 'reason': 'model_unavailable'}
    before = r.projects.read(pid)
    model = {key: config['spec'][key] for key in ['modelBinding', 'parameterSchemaKey', 'parameters']}
    assert r.commands.submit(save_request(config, text='修改普通提示词', **model))['outcome'] == 'applied'
    current = read(r, pid, spec['ownerNodeId'])
    altered = {**deepcopy(model), 'parameters': {**model['parameters'], 'opaqueFlag': True}}
    assert r.commands.submit(save_request(current, **altered))['error']['code'] == 'MODEL_UNAVAILABLE'
    after = r.projects.read(pid)
    for collection in ['assets', 'resultVersions', 'inputSnapshots', 'jobs', 'adoptionRecords', 'references']:
        assert after[collection] == before[collection]
    assert current['node'] == config['node']
    assert r.commands.submit(save_request(current, text='移除模型选择'))['outcome'] == 'applied'
    assert read(r, pid, spec['ownerNodeId'])['modelAvailability']['reason'] == 'not_configured'
    r.projects.close_all()
    assert read(r, pid, spec['ownerNodeId'])['spec']['parameters'] == {}


def test_locked_material_and_missing_targets_are_readonly(runtime):
    r = runtime
    pid, state = seed_history(r)
    material = next(n for n in state['nodes'] if n['binding']['role'] == 'material')
    config = read(r, pid, material['id'])
    assert next(o for o in config['operations'] if o['key'] == 'generation.save')['reason'] == 'creation_mode'
    assert r.commands.submit(save_request(config))['error']['code'] == 'CREATION_MODE_CONFLICT'
    target = create(r, pid)
    r.commands.submit(request(pid, 'node.set_lock', {'nodeId': target['id'], 'locked': True}, [version(target)]))
    locked = read(r, pid, target['id'])
    before = r.projects.read(pid)
    assert next(o for o in locked['operations'] if o['key'] == 'generation.save')['reason'] == 'node_locked'
    assert r.commands.submit(save_request(locked))['error']['code'] == 'NODE_LOCKED'
    assert r.projects.read(pid) == before
    with pytest.raises(ContractError, match='NOT_FOUND'):
        read(r, pid, str(uuid4()))
