from copy import deepcopy
from threading import Thread
from uuid import uuid4

import pytest

from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_DATA_HOME', str(tmp_path))
    runtime = create_runtime()
    yield runtime
    runtime.projects.close_all()


def create(runtime):
    command = {'contractVersion': 1, 'projectId': None, 'operationId': str(uuid4()),
               'command': 'project.create', 'expectedVersions': [], 'payload': {'name': '同步工程'}}
    return command, runtime.commands.submit(command)


def rename(runtime, identity, name=None):
    revision = runtime.projects.read(identity)['project']['revision']
    command = {'contractVersion': 1, 'projectId': identity, 'operationId': str(uuid4()),
               'command': 'project.rename', 'expectedVersions': [{'objectType': 'project', 'id': identity, 'revision': revision}],
               'payload': {'name': name or f'版本 {revision + 1}'}}
    return command, runtime.commands.submit(command)


def snapshot(runtime, identity):
    return runtime.queries.execute({'contractVersion': 1, 'projectId': identity, 'query': 'project.snapshot', 'payload': {}})['state']


def changes(runtime, identity, after, limit=128):
    return runtime.queries.execute({'contractVersion': 1, 'projectId': identity, 'query': 'project.changes',
                                    'payload': {'after': after, 'limit': limit}})


def test_read_queries_do_not_open_or_mutate_projects(runtime):
    _, created = create(runtime)
    identity = created['projectId']
    path = runtime.projects.store._database(identity)
    before = path.read_bytes()
    first = snapshot(runtime, identity)
    assert first['project']['id'] == identity and first['changeCursor'] == 1
    assert not runtime.projects.open_ids()
    assert changes(runtime, identity, 0)['changes'][0]['operationId'] == created['operationId']
    first['project']['name'] = '客户端缓存'
    assert snapshot(runtime, identity)['project']['name'] == '同步工程'
    assert path.read_bytes() == before and not runtime.projects.open_ids()


def test_snapshot_then_subscribe_includes_the_intervening_commit(runtime):
    _, created = create(runtime)
    identity = created['projectId']
    first = snapshot(runtime, identity)
    _, renamed = rename(runtime, identity)
    pending = changes(runtime, identity, first['changeCursor'])
    assert pending['status'] == 'ok' and pending['cursor'] == 2
    assert pending['changes'][0]['operationId'] == renamed['operationId']
    assert changes(runtime, identity, pending['cursor'])['changes'] == []


def test_batches_are_bounded_contiguous_and_no_change_has_no_notification(runtime):
    _, created = create(runtime)
    identity = created['projectId']
    for _ in range(5): rename(runtime, identity)
    after, seen = 0, []
    while after < 6:
        batch = changes(runtime, identity, after, 2)
        assert len(batch['changes']) <= 2 and batch['after'] == after and batch['headCursor'] == 6
        seen.extend(item['cursor'] for item in batch['changes'])
        after = batch['cursor']
    assert seen == list(range(1, 7))
    _, receipt = rename(runtime, identity, snapshot(runtime, identity)['project']['name'])
    assert receipt['changes'] == [] and changes(runtime, identity, 6)['changes'] == []
    _, receipt = rename(runtime, identity, '   ')
    assert receipt['outcome'] == 'rejected' and changes(runtime, identity, 6)['headCursor'] == 6


def test_notification_retention_preserves_receipts_and_survives_reopen(runtime):
    runtime.projects.store.change_retention = 2
    command, created = create(runtime)
    identity = created['projectId']
    for _ in range(4): rename(runtime, identity)
    runtime.projects.close_all()
    reset = changes(runtime, identity, 1)
    assert reset['status'] == 'resync_required' and reset['reason'] == 'history_truncated'
    assert reset['floorCursor'] == 3 and reset['headCursor'] == reset['cursor'] == 5
    assert reset['changes'] == []
    assert [c['cursor'] for c in changes(runtime, identity, 3)['changes']] == [4, 5]
    assert runtime.commands.submit(command) == created
    fresh = snapshot(runtime, identity)
    assert changes(runtime, identity, fresh['changeCursor'])['status'] == 'ok'


def test_future_cursor_and_internal_gap_require_a_new_snapshot(runtime):
    _, created = create(runtime)
    identity = created['projectId']
    rename(runtime, identity); rename(runtime, identity)
    assert changes(runtime, identity, 20)['reason'] == 'cursor_ahead'
    session = runtime.projects.open(identity)
    session.connection.execute('DELETE FROM change_sets WHERE cursor=2')
    assert changes(runtime, identity, 0)['reason'] == 'history_gap'
    assert changes(runtime, identity, 3)['changes'] == []


@pytest.mark.parametrize('payload', [
    {'after': -1, 'limit': 128}, {'after': True, 'limit': 128},
    {'after': 9007199254740992, 'limit': 128}, {'after': 0, 'limit': 257},
])
def test_invalid_cursors_are_rejected_before_access(runtime, payload):
    with pytest.raises(ContractError, match='SCHEMA_VALIDATION_FAILED|INVALID_JSON_NUMBER'):
        runtime.queries.execute({'contractVersion': 1, 'projectId': str(uuid4()), 'query': 'project.changes', 'payload': payload})
    assert not runtime.projects.open_ids()


def test_notification_pruning_is_in_the_same_transaction_as_the_command(runtime):
    runtime.projects.store.change_retention = 1
    _, created = create(runtime)
    identity = created['projectId']
    session = runtime.projects.open(identity)
    session.connection.execute("CREATE TEMP TRIGGER refuse_prune BEFORE DELETE ON change_sets BEGIN SELECT RAISE(ABORT,'prune fault'); END")
    with pytest.raises(ContractError, match='RECEIPT_UNKNOWN'):
        rename(runtime, identity)
    assert snapshot(runtime, identity)['changeCursor'] == 1
    assert [c['cursor'] for c in changes(runtime, identity, 0)['changes']] == [1]
    session.connection.execute('DROP TRIGGER refuse_prune')
    rename(runtime, identity)
    assert changes(runtime, identity, 0)['reason'] == 'history_truncated'


def test_read_snapshot_cursor_and_project_are_consistent_during_writes(runtime):
    _, created = create(runtime)
    identity = created['projectId']
    errors = []
    def writer():
        try:
            for _ in range(15): rename(runtime, identity)
        except BaseException as error: errors.append(error)
    thread = Thread(target=writer)
    thread.start()
    for _ in range(20):
        state = runtime.projects.store.inspect(identity)
        assert state['project']['revision'] == state['changeCursor']
    thread.join(timeout=10)
    assert not thread.is_alive() and not errors
    assert snapshot(runtime, identity)['changeCursor'] == 16


def test_query_routing_keeps_existing_operation_lookup_and_rejects_unavailable_queries(runtime):
    command, created = create(runtime)
    found = runtime.queries.execute({'contractVersion': 1, 'projectId': None, 'query': 'operation.get',
                                     'payload': {'operationId': command['operationId']}})
    assert found['receipt'] == created
    for query in [[], {'query': 'node.get'}, {'query': 'project.snapshot', 'projectId': created['projectId'], 'payload': {}}]:
        with pytest.raises(ContractError): runtime.queries.execute(deepcopy(query))
