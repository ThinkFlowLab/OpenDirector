"""Shared configuration, compiled drawing and backed-up stage-one upgrades."""
from copy import deepcopy
import json
import sqlite3

import pytest

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import data_directory
from opendirector_backend.infrastructure.project_store import encode
from opendirector_backend.modules.motion.program import compile_program, FRAME, SCHEMA
from .test_motion import runtime, new_node, query, edit, sample, submit
from .test_models import save, config


def bind(r, pid, nid, parameters=None):
    listing = query(r, pid, 'generation.catalog', nodeId=nid)
    item = listing['items'][0]; capability = item['capabilities'][0]
    base = query(r, pid, 'generation.get', nodeId=nid)
    values = {'nodeId': nid, 'specId': base['spec']['id'], 'promptParts': base['spec']['promptParts'],
              'modelBinding': {'modelConfigId': item['modelConfigId'], 'modelId': item['modelId'], 'capabilityKey': capability['key']},
              'parameterSchemaKey': capability['parameterSchemaKey'], 'parameters': parameters or capability['defaults']}
    return submit(r, pid, 'generation.save', values, base['expectedVersions'])


def test_motion_configuration_geometry_adoption_and_undo(runtime):
    r = runtime; save(r, config()); pid, nid = new_node(r)
    initial = query(r, pid, 'node.get', nodeId=nid)['node']['presentation']
    assert (initial['width'], initial['height']) == (512, 288)
    assert bind(r, pid, nid, {'ratio': '9:16', 'duration': 12})['outcome'] == 'applied'
    node = query(r, pid, 'node.get', nodeId=nid)['node']
    assert (node['presentation']['width'], node['presentation']['height']) == (288, 512)
    assert node['presentation']['initialSize'] == initial['initialSize']
    result = edit(r, pid, nid, {'key': 'save', 'bundle': sample()})
    assert bind(r, pid, nid, {'ratio': '1:1', 'duration': 8})['outcome'] == 'applied'
    node = query(r, pid, 'node.get', nodeId=nid)['node']
    assert (node['presentation']['width'], node['presentation']['height']) == (512, 288)
    edit(r, pid, nid, {'key': 'undo'})
    node = query(r, pid, 'node.get', nodeId=nid)['node']
    assert node['currentResultVersionId'] is None
    assert (node['presentation']['width'], node['presentation']['height']) == (384, 384)
    edit(r, pid, nid, {'key': 'redo'})
    assert query(r, pid, 'motion.get', nodeId=nid)['bundle'] == sample()
    assert not query(r, pid, 'creation.preflight', nodeId=nid)['executionAvailable']
    assert r.projects.read(pid)['jobs'] == []


def test_motion_parameters_and_compilation_are_checked_before_publication(runtime):
    r = runtime; save(r, config()); pid, nid = new_node(r)
    capability = query(r, pid, 'generation.catalog', nodeId=nid)['items'][0]['capabilities'][0]
    assert capability['defaults']['duration'] == 8
    assert capability['parameterSchema']['properties']['duration'] == {
        'type': 'integer', 'minimum': 5, 'maximum': 15, 'default': 8}
    for duration in (5, 15):
        assert bind(r, pid, nid, {'ratio': '16:9', 'duration': duration})['outcome'] == 'applied'
    for parameters in [{'ratio': '4:3', 'duration': 8}, {'ratio': '16:9', 'duration': 4},
                       {'ratio': '16:9', 'duration': 5.5}, {'ratio': '16:9', 'duration': 16}]:
        before = r.projects.read(pid)
        assert bind(r, pid, nid, parameters)['outcome'] == 'rejected'
        assert r.projects.read(pid) == before
    edit(r, pid, nid, {'key': 'save', 'bundle': sample()})
    before = r.projects.read(pid)
    out = query(r, pid, 'motion.get', nodeId=nid, includeProgram=True, includeBundle=False)
    assert out['bundle'] is None and out['program']['scene'] == sample()['scene']
    assert 'source' not in out['program'] and all(not t['available'] for t in out['tools'])
    r.nodes.catalog.validate(SCHEMA + 'CompiledProgram', out['program'])
    assert out['program'] == compile_program(sample())
    fixture = json.loads((data_directory('examples') / 'motion.example.json').read_text())
    assert out['program'] == next(v['value'] for v in fixture['valid'] if v['schema'] == 'CompiledProgram')
    assert r.projects.read(pid) == before
    candidate = sample(); candidate['source'] = 'export default function motion(api) { api.unknown(); }'
    with pytest.raises(ContractError): compile_program(candidate)


def test_motion_v7_upgrade_preserves_content_and_freezes_old_evidence(runtime):
    r = runtime; save(r, config()); pid, nid = new_node(r)
    assert bind(r, pid, nid)['outcome'] == 'applied'
    edit(r, pid, nid, {'key': 'save', 'bundle': sample()})
    # Add an empty node too: both current content and projected defaults need normalization.
    empty = submit(r, pid, 'node.create', {'kind': 'motion', 'position': {'x': 30, 'y': 40}})['location']['nodeId']
    before = r.projects.read(pid); database = r.projects.store.directory(pid) / 'project.sqlite3'
    r.projects.close_all()
    with sqlite3.connect(database) as connection:
        connection.execute('PRAGMA user_version=7')
        for original in before['nodes']:
            node = deepcopy(original); node['presentation'].update(width=409.6, height=230.4)
            connection.execute('UPDATE records_nodes SET payload=? WHERE id=?', (encode(node), node['id']))
        spec = deepcopy(next(s for s in before['generationSpecs'] if s['ownerNodeId'] == nid))
        spec.update(parameterSchemaKey=None, parameters={})
        connection.execute('UPDATE records_generationSpecs SET payload=? WHERE id=?', (encode(spec), spec['id']))
    after = r.projects.open(pid).snapshot()
    assert after['changeCursor'] == before['changeCursor']
    for name in ['assets', 'resultVersions', 'inputSnapshots', 'jobs', 'editorDocuments']:
        assert after[name] == before[name]
    assert next(n for n in after['nodes'] if n['id'] == empty)['presentation']['width'] == 512
    updated = next(s for s in after['generationSpecs'] if s['ownerNodeId'] == nid)
    assert updated['parameters'] == {'ratio': '16:9', 'duration': 8, 'resolution':'720p', 'visualStyle':'none'}
    assert updated['modelBinding'] == spec['modelBinding']
    backups = list(database.parent.glob('backup-v7-*.sqlite3')); assert len(backups) == 1
    with sqlite3.connect(backups[0]) as connection:
        assert connection.execute('PRAGMA user_version').fetchone()[0] == 7
        assert json.loads(connection.execute('SELECT payload FROM records_generationSpecs WHERE id=?', (spec['id'],)).fetchone()[0])['parameters'] == {}


def test_motion_v7_corrupt_geometry_rolls_back_without_hiding_the_error(runtime):
    r = runtime; pid, nid = new_node(r)
    before = r.projects.read(pid); database = r.projects.store.directory(pid) / 'project.sqlite3'
    broken = deepcopy(before['nodes'][0]); broken['presentation'].update(width=17, height=230.4)
    r.projects.close_all()
    with sqlite3.connect(database) as connection:
        connection.execute('PRAGMA user_version=7')
        connection.execute('UPDATE records_nodes SET payload=? WHERE id=?', (encode(broken), nid))
    with pytest.raises(ContractError, match='PROJECT_MIGRATION_FAILED') as failed:
        r.projects.open(pid)
    assert failed.value.__cause__.code == 'MOTION_LEGACY_SIZE'
    with sqlite3.connect(database) as connection:
        assert connection.execute('PRAGMA user_version').fetchone()[0] == 7
        assert json.loads(connection.execute('SELECT payload FROM records_nodes WHERE id=?', (nid,)).fetchone()[0]) == broken
    assert len(list(database.parent.glob('backup-v7-*.sqlite3'))) == 1
