from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Barrier, Event, Thread
from uuid import uuid4

import pytest

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import data_directory, loads
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.infrastructure.project_store import SQLiteProjectStore
from opendirector_backend.modules.projects.service import ProjectService
from opendirector_backend.modules.projects.commands import definitions
from opendirector_backend.kernel.commands import (CommandDispatcher, CommandDefinition, CommandResult,
    Rejection, ReceiptUnknown, COMMANDS, request_fingerprint)


def command(name, project_id, payload, versions=()):
    return {'contractVersion': 1, 'projectId': project_id, 'operationId': str(uuid4()), 'command': name,
            'expectedVersions': list(versions), 'payload': payload}


def rename(project_id, name='新名称', revision=1):
    return command('project.rename', project_id, {'name': name}, [
        {'objectType': 'project', 'id': project_id, 'revision': revision}])


@pytest.fixture
def harness(tmp_path):
    prototype = create_runtime().projects.store
    service = ProjectService(SQLiteProjectStore(tmp_path / 'projects', prototype.registry, prototype.files))
    dispatcher = CommandDispatcher(service, definitions())
    yield service, dispatcher
    service.close_all()


def create(dispatcher):
    request = command('project.create', None, {'name': '测试工程'})
    return request, dispatcher.submit(request)


def test_create_and_rename_replay_original_receipts_across_restart(harness):
    projects, dispatcher = harness
    request, created = create(dispatcher)
    identity = created['projectId']
    assert created['changeCursor'] == 1 and created['changes'][0]['action'] == 'created'
    edited = rename(identity)
    receipt = dispatcher.submit(edited, origin='ui')
    assert receipt['outcome'] == 'applied' and receipt['changeCursor'] == 2
    assert dispatcher.submit(edited, origin='cli') == receipt
    assert dispatcher.submit(request) == created  # Replay precedes the now-renamed project state.
    projects.close_all()
    restarted = CommandDispatcher(ProjectService(projects.store), definitions())
    assert restarted.submit(edited) == receipt
    assert restarted.operation({'contractVersion': 1, 'projectId': None, 'query': 'operation.get',
        'payload': {'operationId': request['operationId']}})['receipt'] == created
    assert len(projects.list_projects()['projects']) == 1
    session = projects.open(identity)
    assert [c['cursor'] for c in session.change_sets(0)] == [1, 2]
    assert session.operation(edited['operationId'])['origin'] == 'ui'
    assert restarted.operation({'contractVersion': 1, 'projectId': identity, 'query': 'operation.get',
        'payload': {'operationId': str(uuid4())}})['status'] == 'not_found'


@pytest.mark.parametrize('kind', ['create', 'rename'])
def test_operation_id_cannot_be_reused_for_changed_content(harness, kind):
    projects, dispatcher = harness
    request, created = create(dispatcher)
    if kind == 'rename': request = rename(created['projectId'])
    original = dispatcher.submit(request)
    modified = deepcopy(request)
    modified['payload']['name'] = '不同内容'
    with pytest.raises(ContractError, match='OPERATION_ID_REUSED'): dispatcher.submit(modified)
    assert dispatcher.submit(request) == original
    assert len(projects.list_projects()['projects']) == 1


def test_no_change_and_rejected_receipts_are_durable_without_cursor_growth(harness):
    projects, dispatcher = harness
    _, created = create(dispatcher)
    identity = created['projectId']
    no_change = rename(identity, '测试工程')
    receipt = dispatcher.submit(no_change)
    assert receipt['outcome'] == 'applied' and receipt['changes'] == [] and receipt['changeCursor'] == 1
    invalid = rename(identity, '   ')
    refused = dispatcher.submit(invalid)
    assert refused['outcome'] == 'rejected' and refused['error']['code'] == 'INVALID_PROJECT_NAME'
    assert refused['changes'] == [] and refused['changeCursor'] == 1
    dispatcher.submit(rename(identity))
    assert dispatcher.submit(no_change) == receipt
    assert dispatcher.submit(invalid) == refused
    session = projects.open(identity)
    assert len(session.change_sets(0)) == 2
    assert session.operation(invalid['operationId'])['receipt'] == refused


@pytest.mark.parametrize('failure', ['missing', 'stale', 'wrong_id'])
def test_expected_versions_are_required_and_return_conflict_details(harness, failure):
    projects, dispatcher = harness
    _, created = create(dispatcher)
    identity = created['projectId']
    request = rename(identity)
    if failure == 'missing': request['expectedVersions'] = []
    if failure == 'stale': request['expectedVersions'][0]['revision'] = 7
    if failure == 'wrong_id': request['expectedVersions'][0]['id'] = str(uuid4())
    receipt = dispatcher.submit(request)
    assert receipt['outcome'] == 'rejected'
    assert receipt['error']['code'] == ('VERSION_CONFLICT' if failure == 'stale' else 'VERSION_REQUIRED')
    assert receipt['error']['violations'][0]['objectId'] == identity
    if failure == 'stale': assert receipt['error']['violations'][0]['actualRevision'] == 1
    assert projects.read(identity)['project']['revision'] == 1
    assert dispatcher.submit(request) == receipt


def test_structural_invalidity_does_not_burn_operation_identity(harness):
    projects, dispatcher = harness
    _, created = create(dispatcher)
    request = rename(created['projectId'])
    invalid = deepcopy(request)
    invalid['expectedVersions'].append(dict(invalid['expectedVersions'][0], revision=2))
    with pytest.raises(ContractError, match='INVALID_ARGUMENT'): dispatcher.submit(invalid)
    assert projects.store.operation(created['projectId'], request['operationId']) is None
    invalid = dict(request, force=True)
    with pytest.raises(ContractError, match='SCHEMA_VALIDATION_FAILED'): dispatcher.submit(invalid)
    assert dispatcher.submit(request)['outcome'] == 'applied'


def test_request_jcs_normalizes_order_and_numbers_without_normalizing_text():
    request = rename(str(uuid4()))
    request['expectedVersions'].append({'objectType': 'node', 'id': str(uuid4()), 'revision': 4})
    reordered = dict(reversed(list(request.items())))
    reordered['expectedVersions'] = list(reversed(request['expectedVersions']))
    assert request_fingerprint(request) == request_fingerprint(reordered)
    numeric = deepcopy(request)
    numeric['payload'] = {'x': -0.0, 'y': 1.0, 'text': '😀'}
    other = deepcopy(numeric)
    other['payload'] = {'text': '😀', 'y': 1, 'x': 0}
    assert request_fingerprint(numeric) == request_fingerprint(other)
    other['payload']['text'] = 'e\u0301'
    numeric['payload']['text'] = 'é'
    assert request_fingerprint(numeric) != request_fingerprint(other)


@pytest.mark.parametrize('same_operation', [True, False])
def test_concurrent_entrances_replay_or_conflict_without_double_writes(harness, same_operation):
    projects, dispatcher = harness
    _, created = create(dispatcher)
    first = rename(created['projectId'])
    second = deepcopy(first) if same_operation else rename(created['projectId'], '另一个入口')
    other_dispatcher = CommandDispatcher(projects, definitions())
    barrier = Barrier(2)
    def submit(d, request, origin):
        barrier.wait(timeout=5)
        return d.submit(request, origin=origin)
    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(submit, dispatcher, first, 'ui')
        b = pool.submit(submit, other_dispatcher, second, 'agent')
        receipts = [a.result(timeout=15), b.result(timeout=15)]
    if same_operation: assert receipts[0] == receipts[1]
    else: assert sorted(r['outcome'] for r in receipts) == ['applied', 'rejected']
    assert projects.read(created['projectId'])['project']['revision'] == 2
    assert len(projects.open(created['projectId']).change_sets(0)) == 2


def test_simultaneous_create_retries_publish_one_project(harness):
    projects, dispatcher = harness
    request = command('project.create', None, {'name': '并发创建'})
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(dispatcher.submit, [request, deepcopy(request)]))
    assert results[0] == results[1]
    assert len(projects.list_projects()['projects']) == 1


@pytest.mark.parametrize('failure', ['rejection', 'invalid_record', 'caught_mutation'])
def test_partial_handler_writes_are_rolled_back_before_recording_rejection(harness, failure):
    projects, dispatcher = harness
    _, created = create(dispatcher)
    identity = created['projectId']
    def fail(transaction, request):
        transaction.rename('不应保留的中间状态', 1)
        if failure == 'rejection': raise Rejection('INPUT_NOT_READY', 'injected refusal')
        try:
            transaction.rename('另一个名称', 500)
        except ContractError:
            if failure != 'caught_mutation': raise
        return CommandResult()
    custom = CommandDispatcher(projects, [CommandDefinition('project.rename', COMMANDS + 'ProjectRenameCommand', fail)])
    request = rename(identity)
    receipt = custom.submit(request)
    assert receipt['outcome'] == 'rejected' and receipt['changes'] == []
    assert projects.read(identity)['project']['name'] == '测试工程'
    assert projects.read(identity)['changeCursor'] == 1
    assert dispatcher.submit(request) == receipt


@pytest.mark.parametrize('target', ['operations', 'change_sets'])
def test_sql_failure_commits_neither_objects_nor_receipt_nor_notification(harness, target):
    projects, dispatcher = harness
    _, created = create(dispatcher)
    session = projects.open(created['projectId'])
    before = session.snapshot()
    session.connection.execute(f"CREATE TEMP TRIGGER inject_failure BEFORE INSERT ON {target} BEGIN SELECT RAISE(ABORT,'injected failure'); END")
    request = rename(created['projectId'])
    with pytest.raises(ReceiptUnknown): dispatcher.submit(request)
    assert session.snapshot() == before
    assert session.operation(request['operationId']) is None
    assert len(session.change_sets(0)) == 1
    session.connection.execute('DROP TRIGGER inject_failure')
    assert dispatcher.submit(request)['outcome'] == 'applied'


def test_short_queue_timeout_keeps_original_identity_available_for_retry(harness):
    projects, dispatcher = harness
    _, created = create(dispatcher)
    session = projects.open(created['projectId'])
    entered, release = Event(), Event()
    def hold():
        with session.transaction():
            entered.set()
            assert release.wait(5)
    worker = Thread(target=hold)
    worker.start()
    assert entered.wait(5)
    request = rename(created['projectId'])
    short_queue = CommandDispatcher(projects, definitions(), queue_timeout=0.02)
    try:
        with pytest.raises(ReceiptUnknown): short_queue.submit(request)
    finally:
        release.set()
        worker.join(timeout=5)
    assert session.operation(request['operationId']) is None
    assert dispatcher.submit(request)['outcome'] == 'applied'


@pytest.mark.parametrize('phase', ['before_ledger', 'after_ledger', 'before_commit', 'after_commit'])
def test_process_exit_at_submission_boundaries_is_resolved_by_original_operation(harness, phase):
    projects, dispatcher = harness
    _, created = create(dispatcher)
    identity = created['projectId']
    request = rename(identity)
    projects.close_all()
    code = '''
import json,os,sys
from pathlib import Path
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.infrastructure.project_store import SQLiteProjectStore
from opendirector_backend.modules.projects.service import ProjectService
from opendirector_backend.modules.projects.commands import definitions
from opendirector_backend.kernel.commands import CommandDispatcher
p=create_runtime().projects.store
s=ProjectService(SQLiteProjectStore(Path(sys.argv[1]),p.registry,p.files))
d=CommandDispatcher(s,definitions())
c=json.loads(sys.argv[2]); phase=sys.argv[3]
session=s.open(c['projectId'])
if phase=='after_ledger': session.connection.execute('PRAGMA cache_size=1')
def trace(sql):
    if phase=='before_commit' and sql=='COMMIT': os._exit(81)
    if phase=='before_ledger' and sql.startswith('INSERT INTO operations'): os._exit(82)
    if phase=='after_ledger' and sql.startswith('INSERT INTO change_sets'): os._exit(86)
session.connection.set_trace_callback(trace)
d.submit(c)
os._exit(83)
'''
    result = subprocess.run([sys.executable, '-c', code, str(projects.store.root), json.dumps(request), phase], capture_output=True, timeout=20)
    assert result.returncode == {'before_commit': 81, 'before_ledger': 82, 'after_ledger': 86, 'after_commit': 83}[phase], result.stderr
    try:
        record = projects.store.operation(identity, request['operationId'])
    except ContractError as error:
        assert phase == 'after_ledger' and error.code == 'STORAGE_UNAVAILABLE'
        record = None  # A hot journal is recovered by the writer when the original request is retried.
    assert (record is not None) == (phase == 'after_commit')
    receipt = dispatcher.submit(request)
    assert receipt['outcome'] == 'applied'
    assert projects.read(identity)['project']['revision'] == 2
    assert len(projects.open(identity).change_sets(0)) == 2


def test_version_one_project_is_backed_up_and_upgraded_before_first_command(harness):
    projects, dispatcher = harness
    fixture = loads((data_directory('examples') / 'complete-project.example.json').read_bytes())
    legacy = SQLiteProjectStore(projects.store.root, projects.store.registry, projects.store.files, target_version=1)
    legacy.create(fixture['project'])
    receipt = dispatcher.submit(rename(fixture['project']['id']))
    assert receipt['outcome'] == 'applied'
    backups = list(legacy.directory(fixture['project']['id']).glob('backup-v1-*.sqlite3'))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as connection:
        assert connection.execute('PRAGMA user_version').fetchone()[0] == 1
    with pytest.raises(ContractError, match='UNSUPPORTED_STORAGE_VERSION'): legacy.inspect(fixture['project']['id'])


def load_fixture(projects):
    state = loads((data_directory('examples') / 'complete-project.example.json').read_bytes())
    projects.store.create(state['project'])
    with projects.open(state['project']['id']).transaction() as tx:
        for definition in projects.store.registry.definitions():
            for record in state[definition['collection']]: tx.insert(definition['collection'], record)
    return state


def test_replay_survives_entity_deletion_and_capability_becoming_unavailable(harness):
    projects, _ = harness
    state = load_fixture(projects)
    node = next(n for n in state['nodes'] if n['kind'] == 'text')
    def move(transaction, request):
        value = transaction.get('nodes', request['payload']['nodeId'])
        value['revision'] += 1
        value['presentation'].update(x=request['payload']['x'], y=request['payload']['y'])
        transaction.update('nodes', value, value['revision'] - 1)
        return CommandResult(location={'nodeId': value['id'], 'resultVersionId': None, 'jobId': None})
    dispatcher = CommandDispatcher(projects, [CommandDefinition('node.move', COMMANDS + 'Command', move,
        lambda c, _tx: {('node', c['payload']['nodeId'])})])
    request = command('node.move', state['project']['id'], {'nodeId': node['id'], 'x': 500, 'y': 600},
        [{'objectType': 'node', 'id': node['id'], 'revision': node['revision']}])
    receipt = dispatcher.submit(request)
    with projects.open(state['project']['id']).transaction() as tx:
        tx.delete('nodes', node['id'], node['revision'] + 1)
    assert dispatcher.submit(request) == receipt
    disabled = CommandDispatcher(projects, definitions())
    assert disabled.submit(request) == receipt


def test_registered_async_handler_accepts_one_job_and_receipt_remains_immutable(harness):
    projects, _ = harness
    state = load_fixture(projects)
    node = next(n for n in state['nodes'] if n['binding']['role'] == 'generation')
    request = command('creation.submit', state['project']['id'], {'nodeId': node['id'], 'source': 'generation',
        'specId': node['binding']['generationSpecId']})
    new_snapshot, new_job = deepcopy(state['inputSnapshots'][0]), deepcopy(state['jobs'][0])
    new_snapshot.update(id=str(uuid4()), operationId=request['operationId'])
    new_job.update(id=str(uuid4()), operationId=request['operationId'], inputSnapshotId=new_snapshot['id'], outputs=[],
        status='queued', phase='queued', progress=0, startedAt=None, finishedAt=None,
        submission={'state':'not_submitted','remoteTaskId':None})
    def accept(transaction, _request):
        transaction.insert('inputSnapshots', new_snapshot)
        transaction.insert('jobs', new_job)
        return CommandResult(outcome='accepted', job_ids=(new_job['id'],),
            location={'nodeId': node['id'], 'resultVersionId': None, 'jobId': new_job['id']})
    dispatcher = CommandDispatcher(projects, [CommandDefinition('creation.submit', COMMANDS + 'Command', accept)])
    receipt = dispatcher.submit(request)
    assert receipt['outcome'] == 'accepted' and receipt['jobIds'] == [new_job['id']]
    assert dispatcher.submit(request) == receipt
    session = projects.open(state['project']['id'])
    assert len(session.snapshot()['jobs']) == len(state['jobs']) + 1
    with session.transaction() as tx:
        job = tx.get('jobs', new_job['id'])
        job.update(status='running', phase='running', startedAt=job['acceptedAt'], revision=job['revision'] + 1)
        tx.update('jobs', job, job['revision'] - 1)
    assert dispatcher.submit(request) == receipt
    # This handler only exercises task-registration contracts; no model or executor is installed.


def test_change_set_uses_actual_delete_revision_after_multiple_mutations(harness):
    projects, _ = harness
    state = load_fixture(projects)
    node = next(n for n in state['nodes'] if n['kind'] == 'text')
    def update_then_delete(transaction, _command):
        value = transaction.get('nodes', node['id'])
        value['revision'] += 1
        transaction.update('nodes', value, node['revision'])
        transaction.delete('nodes', node['id'], value['revision'])
        return CommandResult()
    dispatcher = CommandDispatcher(projects, [CommandDefinition('node.move', COMMANDS + 'Command', update_then_delete)])
    request = command('node.move', state['project']['id'], {'nodeId': node['id'], 'x': 1, 'y': 2})
    receipt = dispatcher.submit(request)
    assert [c for c in receipt['changes'] if c['objectType']!='history_state'] == [{'objectType': 'node', 'id': node['id'], 'action': 'deleted', 'revision': node['revision'] + 2}]
    assert len([c for c in receipt['changes'] if c['objectType']=='history_state'])==1
    assert projects.open(state['project']['id']).change_sets(1)[0]['changes'] == receipt['changes']


@pytest.mark.parametrize('phase', ['before_publish', 'after_publish'])
def test_creation_exit_before_or_after_directory_publication_retries_one_identity(harness, phase):
    projects, dispatcher = harness
    request = command('project.create', None, {'name': '发布边界'})
    code = '''
import json,os,sys
from pathlib import Path
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.infrastructure.project_store import SQLiteProjectStore
from opendirector_backend.modules.projects.service import ProjectService
from opendirector_backend.modules.projects.commands import definitions
from opendirector_backend.kernel.commands import CommandDispatcher
p=create_runtime().projects.store
publish=p.files.publish
def crash(staging,destination):
    if sys.argv[3]=='before_publish': os._exit(84)
    publish(staging,destination)
    os._exit(85)
p.files.publish=crash
s=ProjectService(SQLiteProjectStore(Path(sys.argv[1]),p.registry,p.files))
CommandDispatcher(s,definitions()).submit(json.loads(sys.argv[2]))
'''
    result = subprocess.run([sys.executable, '-c', code, str(projects.store.root), json.dumps(request), phase], capture_output=True, timeout=20)
    assert result.returncode == (84 if phase == 'before_publish' else 85), result.stderr
    assert len(projects.list_projects()['projects']) == (0 if phase == 'before_publish' else 1)
    first = dispatcher.submit(request)
    assert dispatcher.submit(request) == first
    assert len(projects.list_projects()['projects']) == 1
