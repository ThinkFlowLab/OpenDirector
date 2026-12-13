from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from uuid import uuid4

import pytest

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import data_directory, loads
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.infrastructure.files.projects import LinuxProjectFiles
from opendirector_backend.infrastructure.project_store import SQLiteProjectStore, Migration
from opendirector_backend.modules.projects.service import ProjectService


@pytest.fixture
def fixture_state():
    return loads((data_directory('examples') / 'complete-project.example.json').read_bytes())


@pytest.fixture
def store(tmp_path):
    return SQLiteProjectStore(tmp_path / 'projects', create_runtime().projects.store.registry, LinuxProjectFiles())


def populate(store, state):
    store.create(state['project'])
    session = store.open(state['project']['id'])
    with session.transaction() as tx:
        for definition in store.registry.definitions():
            for record in reversed(state[definition['collection']]):
                tx.insert(definition['collection'], record)
    return session


def normalized(state):
    return {key: sorted(value, key=lambda r: r['id']) if isinstance(value, list) else value for key, value in state.items()}


def test_project_lifecycle_and_reopen_in_a_fresh_process(store):
    service = ProjectService(store)
    assert not store.root.exists()
    assert service.list_projects() == {'projects': [], 'issues': []}
    project = service.create('测试工程')
    identity = project['id']
    assert service.read(identity)['project'] == project
    assert service.open(identity) is service.open(identity)
    renamed = service.rename(identity, '剪辑测试', 1)
    assert renamed['revision'] == 2 and renamed['name'] == '剪辑测试'
    assert service.rename(identity, '剪辑测试', 2) == renamed
    assert service.read(identity)['changeCursor'] == 1
    assert service.list_projects()['projects'] == [renamed]
    assert (store.root / identity).is_dir()
    assert not (store.root / '剪辑测试').exists()
    session = service.open(identity)
    service.close_all()
    with pytest.raises(ContractError, match='PROJECT_CLOSED'):
        session.snapshot()
    command = 'from pathlib import Path; from opendirector_backend.infrastructure.project_store import SQLiteProjectStore; from opendirector_backend.infrastructure.files.projects import LinuxProjectFiles; from opendirector_local.bootstrap import create_runtime; import sys,json; s=SQLiteProjectStore(Path(sys.argv[1]),create_runtime().projects.store.registry,LinuxProjectFiles()); print(json.dumps(s.inspect(sys.argv[2])))'
    result = subprocess.run([sys.executable, '-c', command, str(store.root), identity], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['project'] == renamed
    with pytest.raises(ContractError, match='REVISION_CONFLICT'):
        service.rename(identity, '过期修改', 1)
    with pytest.raises(ContractError):
        service.create('  ')
    with pytest.raises(ContractError):
        service.open('../outside')


def test_complete_project_round_trip_and_indexed_usages(store, fixture_state):
    session = populate(store, fixture_state)
    expected = deepcopy(fixture_state)
    expected['changeCursor'] = 1
    assert session.snapshot() == normalized(expected)
    source = expected['assets'][0]
    usages = session.usages('assets', source['id'])
    assert any(u['collection'] == 'resultVersions' and u['usage'] == 'history' for u in usages)
    assert any(u['collection'] == 'editorDocuments' and u['usage'] == 'current' for u in usages)
    session.close()
    assert store.inspect(expected['project']['id']) == normalized(expected)


def test_incremental_writes_do_not_replace_project_content(store, fixture_state):
    session = populate(store, fixture_state)
    statements = []
    session.connection.set_trace_callback(statements.append)
    node = deepcopy(fixture_state['nodes'][0])
    node['revision'] += 1
    node['presentation']['x'] += 20
    with session.transaction() as tx:
        tx.update('nodes', node, node['revision'] - 1)
    mutations = [s for s in statements if s.startswith(('INSERT', 'UPDATE', 'DELETE'))]
    assert sum(s.startswith('UPDATE "records_nodes"') for s in mutations) == 1
    assert not any('records_assets' in s or 'records_resultVersions' in s for s in mutations)
    assert session.snapshot()['project'] == fixture_state['project']
    assert session.snapshot()['changeCursor'] == 2
    statements.clear()
    with session.transaction():
        pass
    assert session.snapshot()['changeCursor'] == 2
    assert not any(s.startswith(('INSERT', 'UPDATE', 'DELETE')) for s in statements)
    session.close()


@pytest.mark.parametrize('failure', ['stale', 'immutable', 'counter', 'cross_project', 'dangling', 'asset_ref', 'caught'])
def test_atomic_rejection_preserves_entire_state(store, fixture_state, failure):
    session = populate(store, fixture_state)
    before = session.snapshot()
    node = deepcopy(fixture_state['nodes'][0])
    with pytest.raises(ContractError):
        with session.transaction() as tx:
            tx.rename('不能部分提交', 1)
            if failure == 'immutable':
                tx.delete('resultVersions', fixture_state['resultVersions'][0]['id'], 1)
            elif failure == 'caught':
                try:
                    tx.update('nodes', node, 0)
                except ContractError:
                    pass
            else:
                old = node['revision']
                node['revision'] += 1
                if failure == 'counter': node['selectionRevision'] -= 1
                if failure == 'cross_project': node['projectId'] = str(uuid4())
                if failure == 'dangling': node['currentResultVersionId'] = str(uuid4())
                if failure == 'asset_ref':
                    document = deepcopy(fixture_state['editorDocuments'][0])
                    document['revision'] += 1
                    document['data']['sources'][0]['fingerprint'] = 'sha256:' + '0' * 64
                    tx.update('editorDocuments', document, document['revision'] - 1)
                else:
                    tx.update('nodes', node, old - 1 if failure == 'stale' else old)
    assert session.snapshot() == before
    session.close()


def test_delete_node_retains_visible_to_repository_history_and_assets(store, fixture_state):
    session = populate(store, fixture_state)
    node = next(n for n in fixture_state['nodes'] if n['kind'] == 'image')
    with session.transaction() as tx:
        for reference in fixture_state['references']:
            if reference['sourceNodeId'] == node['id']:
                tx.delete('references', reference['id'], reference['revision'])
                spec = next(s for s in fixture_state['generationSpecs'] if s['id'] == reference['targetSpecId'])
                spec = deepcopy(spec)
                spec['revision'] += 1
                spec['promptParts'] = [p for p in spec['promptParts'] if p.get('referenceId') != reference['id']]
                tx.update('generationSpecs', spec, spec['revision'] - 1)
        for doc in fixture_state['editorDocuments']:
            if doc['ownerNodeId'] == node['id']:
                tx.delete('editorDocuments', doc['id'], doc['revision'])
        tx.delete('nodes', node['id'], node['revision'])
    after = session.snapshot()
    assert node['id'] not in {n['id'] for n in after['nodes']}
    for collection in ['assets', 'resultVersions', 'documentVersions', 'inputSnapshots', 'jobs']:
        assert after[collection] == normalized(fixture_state)[collection]
    assert session.usages('nodes', node['id'])
    with pytest.raises(ContractError, match='OBJECT_ID_ALREADY_USED'):
        with session.transaction() as tx:
            tx.insert('nodes', node)
    session.close()


def test_project_lock_nested_transactions_and_closed_handles(store, fixture_state):
    session = populate(store, fixture_state)
    with pytest.raises(ContractError, match='PROJECT_BUSY'):
        store.open(session.project_id)
    assert store.inspect(session.project_id) == session.snapshot()
    with session.transaction() as tx:
        with pytest.raises(ContractError, match='PROJECT_TRANSACTION_ACTIVE'):
            with session.transaction(): pass
        with pytest.raises(ContractError, match='PROJECT_TRANSACTION_ACTIVE'):
            session.close()
    with pytest.raises(ContractError, match='TRANSACTION_CLOSED'):
        tx.snapshot()
    session.close()
    store.open(session.project_id).close()


@pytest.mark.parametrize('unknown', ['database', 'object', 'collection', 'node'])
def test_unknown_formats_refused_without_rewrite(store, fixture_state, unknown):
    session = populate(store, fixture_state)
    session.close()
    path = store._database(fixture_state['project']['id'])
    with sqlite3.connect(path) as connection:
        if unknown == 'database': connection.execute('PRAGMA user_version=999')
        if unknown == 'object': connection.execute("UPDATE project_header SET payload=json_set(payload,'$.schemaVersion',999)")
        if unknown == 'collection': connection.execute("UPDATE collection_manifest SET definition=json_set(definition,'$.storageVersion',999) WHERE name='nodes'")
        if unknown == 'node': connection.execute("UPDATE records_nodes SET payload=json_set(payload,'$.kind','future.director') WHERE id=?", (fixture_state['nodes'][0]['id'],))
    original = path.read_bytes()
    with pytest.raises(ContractError): store.open(fixture_state['project']['id'])
    assert path.read_bytes() == original
    listing = store.list_projects()
    assert not listing['projects'] and len(listing['issues']) == 1
    assert path.read_bytes() == original


def test_corrupt_project_is_reported_without_hiding_good_projects(store):
    service = ProjectService(store)
    project = service.create('正常工程')
    bad = store.root / str(uuid4())
    bad.mkdir()
    (bad / 'project.sqlite3').write_bytes(b'broken sqlite')
    result = service.list_projects()
    assert result['projects'] == [project]
    assert result['issues'][0]['code'] == 'PROJECT_DATABASE_ERROR'
    with pytest.raises(ContractError, match='PROJECT_DATABASE_ERROR'):
        store.open(bad.name)
    assert (bad / 'project.sqlite3').read_bytes() == b'broken sqlite'


def test_failed_create_does_not_publish_partial_project(store, fixture_state, monkeypatch):
    def fail(_staging, _destination):
        raise OSError('injected publication failure')
    monkeypatch.setattr(store.files, 'publish', fail)
    with pytest.raises(OSError): store.create(fixture_state['project'])
    assert not store.directory(fixture_state['project']['id']).exists()
    assert not list(store.root.glob('.creating-*'))
    assert store.list_projects() == {'projects': [], 'issues': []}


def test_dangling_current_usage_blocks_asset_deletion(store, fixture_state):
    session = populate(store, fixture_state)
    before = session.snapshot()
    asset = fixture_state['assets'][0]
    with pytest.raises(ContractError, match='PROJECT_REFERENCE_MISSING'):
        with session.transaction() as tx:
            tx.delete('assets', asset['id'], asset['revision'])
    assert session.snapshot() == before
    session.close()


@pytest.mark.parametrize('failure', [None, 'raise', 'commit'])
def test_migration_backup_atomic_upgrade_or_rollback(store, fixture_state, failure):
    store = SQLiteProjectStore(store.root, store.registry, store.files, target_version=1)
    session = populate(store, fixture_state)
    before = session.snapshot()
    session.close()
    def upgrade(connection):
        connection.execute('CREATE INDEX test_revision_index ON records_nodes(revision)')
        if failure == 'raise':
            connection.execute("UPDATE project_header SET payload=json_set(payload,'$.name','bad')")
            raise RuntimeError('injected migration failure')
        if failure == 'commit': connection.execute('COMMIT')
    upgraded = SQLiteProjectStore(store.root, store.registry, store.files, target_version=2, migrations=[Migration(1, 2, upgrade)])
    if failure:
        with pytest.raises(ContractError, match='PROJECT_MIGRATION_FAILED'): upgraded.open(session.project_id)
        assert store.inspect(session.project_id) == before
        with sqlite3.connect(store._database(session.project_id)) as connection:
            assert connection.execute('PRAGMA user_version').fetchone()[0] == 1
            assert not connection.execute("SELECT name FROM sqlite_master WHERE name='test_revision_index'").fetchone()
    else:
        upgraded.open(session.project_id).close()
        assert upgraded.inspect(session.project_id) == before
        with pytest.raises(ContractError, match='UNSUPPORTED_STORAGE_VERSION'): store.open(session.project_id)
    backups = list(store.directory(session.project_id).glob('backup-v1-*.sqlite3'))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as connection:
        assert connection.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert connection.execute('PRAGMA user_version').fetchone()[0] == 1


def test_process_crash_before_commit_rolls_back_and_after_commit_survives(store, fixture_state):
    session = populate(store, fixture_state)
    before = session.snapshot()
    session.close()
    code = '''
import os,sys
from pathlib import Path
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.infrastructure.project_store import SQLiteProjectStore
from opendirector_backend.infrastructure.files.projects import LinuxProjectFiles
s=SQLiteProjectStore(Path(sys.argv[1]),create_runtime().projects.store.registry,LinuxProjectFiles()).open(sys.argv[2])
with s.transaction() as t:
    t.rename('崩溃边界测试',1)
    if sys.argv[3]=='before': os._exit(91)
os._exit(92)
'''
    for phase, expected_code in [('before', 91), ('after', 92)]:
        result = subprocess.run([sys.executable, '-c', code, str(store.root), session.project_id, phase], capture_output=True, timeout=20)
        assert result.returncode == expected_code, result.stderr
        reopened = store.open(session.project_id)
        value = reopened.snapshot()
        if phase == 'before': assert value == before
        else:
            assert value['project']['name'] == '崩溃边界测试'
            assert value['changeCursor'] == before['changeCursor'] + 1
        reopened.close()
