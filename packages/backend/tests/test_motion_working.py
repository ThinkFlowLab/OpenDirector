"""Working edits, publication boundaries and recovery on the two real compositions."""
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

import pytest

from opendirector_backend.kernel.commands import ReceiptUnknown
from opendirector_backend.modules.motion.program import FRAME
from .test_motion import runtime, new_node, query, sample, edit_request, working_edit, edit, submit, image_bundle, delete_asset


def work(r, pid, nid):
    return query(r, pid, 'motion.get', nodeId=nid, scope='working', includeProgram=True)


def test_many_edits_one_publication_and_reopen(runtime):
    r = runtime; pid, nid = new_node(r)
    first = edit(r, pid, nid, {'key': 'save', 'bundle': sample()})['location']['resultVersionId']
    original = query(r, pid, 'motion.get', nodeId=nid)['bundle']
    for x in (150, 200, 250):
        pose = {**sample()['scene']['layers'][0]['pose'], 'x': x}
        working_edit(r, pid, nid, {'key': 'transform', 'layerId': 'card', 'pose': pose})
    assert len(r.projects.read(pid)['resultVersions']) == 1
    assert len(query(r, pid, 'asset.list', kind='motion')['items']) == 1
    assert query(r, pid, 'motion.get', nodeId=nid)['bundle'] == original
    assert work(r, pid, nid)['working']['dirty']
    r.projects.close_all()
    assert work(r, pid, nid)['bundle']['scene']['layers'][0]['pose']['x'] == 250
    working_edit(r, pid, nid, {'key': 'undo'})
    assert work(r, pid, nid)['bundle']['scene']['layers'][0]['pose']['x'] == 200
    working_edit(r, pid, nid, {'key': 'redo'})
    assert work(r, pid, nid)['bundle']['scene']['layers'][0]['pose']['x'] == 250
    command = edit_request(r, pid, nid, {'key': 'publish'})
    receipt = r.commands.submit(command)
    assert r.commands.submit(command) == receipt
    assert len(r.projects.read(pid)['resultVersions']) == 2
    assert not work(r, pid, nid)['working']['dirty']
    assert query(r, pid, 'motion.get', nodeId=nid, resultVersionId=first)['bundle'] == original
    before = r.projects.read(pid)
    assert working_edit(r, pid, nid, {'key': 'publish'})['changes'] == []
    assert r.projects.read(pid) == before
    working_edit(r, pid, nid, {'key': 'undo'})
    assert work(r, pid, nid)['bundle']['scene']['layers'][0]['pose']['x'] == 200
    assert work(r, pid, nid)['working']['dirty']


def test_undo_to_baseline_publishes_nothing_and_stale_writer_rejected(runtime):
    r = runtime; pid, nid = new_node(r)
    edit(r, pid, nid, {'key': 'save', 'bundle': sample()})
    stale = edit_request(r, pid, nid, {'key': 'move', 'layerId': 'card', 'start': 0})
    working_edit(r, pid, nid, {'key': 'move', 'layerId': 'card', 'start': 90 * FRAME})
    assert r.commands.submit(stale)['error']['code'] == 'VERSION_CONFLICT'
    working_edit(r, pid, nid, {'key': 'undo'})
    assert not work(r, pid, nid)['working']['dirty']
    assert working_edit(r, pid, nid, {'key': 'publish'})['changes'] == []
    assert len(r.projects.read(pid)['resultVersions']) == 1


def test_history_adoption_preserves_dirty_work_and_can_discard_explicitly(runtime):
    r = runtime; pid, nid = new_node(r)
    first = edit(r, pid, nid, {'key': 'save', 'bundle': sample()})['location']['resultVersionId']
    second = edit(r, pid, nid, {'key': 'move', 'layerId': 'card', 'start': 0})['location']['resultVersionId']
    working_edit(r, pid, nid, {'key': 'move', 'layerId': 'card', 'start': 90 * FRAME})
    n = query(r, pid, 'node.get', nodeId=nid)['node']
    payload = {'nodeId': nid, 'resultVersionId': first}
    out = submit(r, pid, 'node.select_result', payload, [{'objectType': 'node', 'id': nid, 'revision': n['revision']}])
    assert out['error']['code'] == 'MOTION_DRAFT_PENDING'
    assert work(r, pid, nid)['bundle']['scene']['layers'][0]['start'] == 90 * FRAME
    working_edit(r, pid, nid, {'key': 'discard'})
    out = submit(r, pid, 'node.select_result', payload, [{'objectType': 'node', 'id': nid, 'revision': n['revision']}])
    assert out['outcome'] == 'applied', out
    assert work(r, pid, nid)['bundle'] == sample()
    assert not work(r, pid, nid)['working']['dirty']


def test_unpublished_dependency_is_indexed_and_failure_keeps_draft(runtime):
    r = runtime; pid, nid = new_node(r)
    bundle, asset = image_bundle(r, pid)
    working_edit(r, pid, nid, {'key': 'save', 'bundle': bundle})
    assert any(v.get('collection') == 'editorDocuments' for v in query(r, pid, 'asset.usages', assetId=asset['id'])['items'])
    delete_asset(r, pid, asset['id'])
    before = work(r, pid, nid)
    assert before['bundle'] == bundle and before['program'] is None and before['diagnostic']['code'] == 'ASSET_DELETED'
    out = r.commands.submit(edit_request(r, pid, nid, {'key': 'publish'}))
    assert out['error']['code'] == 'ASSET_DELETED'
    assert work(r, pid, nid)['bundle'] == bundle
    assert not r.projects.read(pid)['resultVersions']


def test_working_revision_protects_generation_adoption_without_node_revision_churn(runtime):
    from opendirector_backend.modules.jobs.rules import adoption_reasons
    r = runtime; pid, nid = new_node(r)
    before = work(r, pid, nid); n = query(r, pid, 'node.get', nodeId=nid)['node']
    doc = next(v for v in before['expectedVersions'] if v['objectType'] == 'editor_document')
    snapshot = {'targetNode': {'nodeId': nid, 'kind': 'motion'}, 'inputFingerprint': 'fixed',
        'adoptionGuard': {'selectionRevision': n['selectionRevision'], 'runEpoch': n['runEpoch'], 'configurationVersions': [doc]}}
    working_edit(r, pid, nid, {'key': 'save', 'bundle': sample()})
    current = work(r, pid, nid)
    assert query(r, pid, 'node.get', nodeId=nid)['node']['revision'] == n['revision']
    assert 'CONFIGURATION_CHANGED' in adoption_reasons(snapshot, n,
        configuration_versions=[v for v in current['expectedVersions'] if v['objectType'] == 'editor_document'], input_fingerprint='fixed')


def test_publish_failure_replays_original_manifest_and_draft(runtime, monkeypatch):
    r = runtime; pid, nid = new_node(r)
    working_edit(r, pid, nid, {'key': 'save', 'bundle': sample()})
    command = edit_request(r, pid, nid, {'key': 'publish'})
    original = r.commands.definitions['motion.edit']
    def fail(*args): raise OSError('interrupted publication')
    monkeypatch.setitem(r.commands.definitions, 'motion.edit', replace(original, handler=fail))
    with pytest.raises(ReceiptUnknown): r.commands.submit(command)
    assert work(r, pid, nid)['working']['dirty']
    monkeypatch.setitem(r.commands.definitions, 'motion.edit', original)
    first = r.commands.submit(command)
    assert first['outcome'] == 'applied'
    assert r.commands.submit(command) == first
    assert len(r.projects.read(pid)['resultVersions']) == 1


@pytest.mark.parametrize('missing', [False, True])
@pytest.mark.parametrize('storage_version', [7, 8])
def test_v8_result_history_upgrade_retains_formal_identity_and_working_undo(runtime, missing, storage_version):
    import json
    import sqlite3
    from opendirector_backend.infrastructure.project_store import encode
    r = runtime; pid, nid = new_node(r)
    first = edit(r, pid, nid, {'key': 'save', 'bundle': sample()})['location']['resultVersionId']
    second = edit(r, pid, nid, {'key': 'move', 'layerId': 'card', 'start': 0})['location']['resultVersionId']
    before = r.projects.read(pid); doc = next(d for d in before['editorDocuments'] if d['ownerNodeId'] == nid)
    legacy = deepcopy(doc); legacy['data'] = {'undoStack': [None, first], 'redoStack': []}
    database = r.projects.store.directory(pid) / 'project.sqlite3'
    r.projects.close_all()
    with sqlite3.connect(database) as connection:
        connection.execute(f'PRAGMA user_version={storage_version}')
        if storage_version == 7:
            for original in before['nodes']:
                old = deepcopy(original); old['presentation'].update(old['presentation']['initialSize'])
                connection.execute('UPDATE records_nodes SET payload=? WHERE id=?', (encode(old), old['id']))
        connection.execute('UPDATE records_editorDocuments SET payload=? WHERE id=?', (encode(legacy), doc['id']))
        ids = [v['id'] for v in before['documentVersions'] if v['kind'] == 'motion']
        for identity in ids:
            connection.execute('DELETE FROM records_documentVersions WHERE id=?', (identity,))
            connection.execute('DELETE FROM record_identities WHERE id=?', (identity,))
        # Reconstruct the former stage-one journal shape too, including deleted-node recovery snapshots.
        for seq, raw in connection.execute('SELECT sequence,payload FROM canvas_action_history').fetchall():
            entry = json.loads(raw)
            for patch in entry['patches']:
                if patch['collection'] != 'editorDocuments': continue
                for side in ('before', 'after'):
                    if patch[side] and patch[side]['kind'] == 'motion':
                        patch[side]['data'] = {'undoStack': [], 'redoStack': []}
                for f in patch['fields']:
                    if f['path'] == ['data']:
                        f['before'] = f['after'] = {'undoStack': [], 'redoStack': []}
            connection.execute('UPDATE canvas_action_history SET payload=? WHERE sequence=?', (encode(entry), seq))
    if missing:
        result = next(r for r in before['resultVersions'] if r['id'] == second)
        (database.parent / ('assets/' + result['asset']['assetId'])).unlink()
    r.projects.open(pid)
    after = r.projects.read(pid)
    assert after['resultVersions'] == before['resultVersions'] and after['assets'] == before['assets']
    assert len(list(database.parent.glob(f'backup-v{storage_version}-*.sqlite3'))) == 1
    current = work(r, pid, nid)
    assert not current['working']['dirty'] and current['resultVersionId'] == second
    assert current['working']['undoCount'] == 2
    if missing:
        assert current['diagnostic'] and current['bundle'] is None
    working_edit(r, pid, nid, {'key': 'undo'})
    assert work(r, pid, nid)['bundle'] == sample()
    assert len(r.projects.read(pid)['resultVersions']) == 2


def test_interrupted_legacy_publication_keeps_original_intent_and_asset_identity(runtime):
    import json
    from opendirector_backend.kernel.commands import request_fingerprint
    r = runtime; pid, nid = new_node(r)
    working_edit(r, pid, nid, {'key': 'save', 'bundle': sample()})
    prepared = edit_request(r, pid, nid, {'key': 'publish'})
    r.commands.definitions['motion.edit'].prepare(prepared, request_fingerprint(prepared))
    path = r.assets.layout(pid)['publications'] / (prepared['operationId'] + '.json')
    manifest = json.loads(path.read_text())
    original = deepcopy(prepared); original['payload']['operation'] = {'key': 'save', 'bundle': sample()}
    manifest.update(request=original, requestFingerprint=request_fingerprint(original))
    path.unlink()
    r.assets.publish_plan(manifest)
    receipt = r.commands.submit(original)
    assert receipt['outcome'] == 'applied', receipt
    assert r.commands.submit(original) == receipt
    state = r.projects.read(pid)
    assert [a['id'] for a in state['assets']] == [manifest['asset']['id']]
    assert len(state['resultVersions']) == 1 and not path.exists()
    assert not work(r, pid, nid)['working']['dirty']
