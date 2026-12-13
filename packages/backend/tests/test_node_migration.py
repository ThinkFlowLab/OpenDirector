from copy import deepcopy
import json
import sqlite3
from uuid import uuid4

import pytest

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import data_directory,loads
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.infrastructure.project_store import SQLiteProjectStore,encode
from opendirector_backend.kernel.commands import request_fingerprint
from opendirector_backend.modules.projects.service import utc_now


def legacy_database(runtime,*,populate=True):
    state=loads((data_directory('examples')/'complete-project.example.json').read_bytes())
    store=SQLiteProjectStore(runtime.projects.store.root,runtime.projects.store.registry,runtime.projects.store.files,target_version=2)
    store.create(state['project']);identity=state['project']['id']
    if populate:
        session=store.open(identity)
        with session.transaction() as tx:
            for definition in store.registry.definitions():
                for record in state[definition['collection']]:tx.insert(definition['collection'],record)
        session.close()
    database=store._database(identity)
    with sqlite3.connect(database) as connection:
        for key,raw in connection.execute('SELECT id,payload FROM records_nodes').fetchall():
            node=loads(raw)
            node['presentation'].pop('initialSize',None)  # Not present in the actual v2 layout contract.
            if node['kind'] in {'text','image','video','audio'}:
                binding=node['binding'];node['schemaVersion']=1
                role=binding['role']
                if role=='text':role='generation' if binding['generationSpecId'] else 'material' if node['currentResultVersionId'] else 'empty'
                node['binding']={'role':role}
                if role=='generation':node['binding']['generationSpecId']=binding['generationSpecId']
            connection.execute('UPDATE records_nodes SET payload=? WHERE id=?',(encode(node),key))
        definition=loads(connection.execute("SELECT definition FROM collection_manifest WHERE name='nodes'").fetchone()[0])
        definition['storageVersion']=1
        definition['immutableFields']=['kind']
        connection.execute("UPDATE collection_manifest SET definition=? WHERE name='nodes'",(encode(definition),))
    return state,identity,database


@pytest.fixture
def runtime():
    runtime=create_runtime()
    yield runtime
    runtime.projects.close_all()


def test_legacy_listing_stays_readonly_and_open_migrates_with_backup(runtime):
    state,identity,database=legacy_database(runtime)
    original=database.read_bytes()
    assert runtime.projects.list_projects()['projects']==[state['project']]
    assert database.read_bytes()==original
    assert not list(database.parent.glob('backup-*.sqlite3'))
    with pytest.raises(ContractError,match='PROJECT_MIGRATION_REQUIRED'):runtime.projects.read(identity)
    session=runtime.projects.open(identity);upgraded=session.snapshot()
    assert upgraded['formatVersion']==2
    for node in upgraded['nodes']:
        old=next(n for n in state['nodes'] if n['id']==node['id'])
        assert node['revision']==old['revision'] and node['binding']==old['binding']
        assert node['presentation']['x']==old['presentation']['x'] and node['presentation']['y']==old['presentation']['y']
        if node['kind']=='text':assert node['presentation']['width']==old['presentation']['width']
        if node['kind'] in ['image','video','audio']:
            assert node['presentation']['width']==old['presentation']['width']
            assert node['presentation']['height']==old['presentation']['height']
    assert upgraded['changeCursor']==1
    for collection in ['assets','resultVersions','generationSpecs','references','inputSnapshots','jobs','documentVersions','adoptionRecords']:
        assert sorted(upgraded[collection],key=lambda r:r['id'])==sorted(state[collection],key=lambda r:r['id'])
    assert session.usages('assets',state['assets'][0]['id'])
    backups=list(database.parent.glob('backup-v2-*.sqlite3'))
    assert len(backups)==1
    with sqlite3.connect(database) as connection:assert connection.execute('PRAGMA user_version').fetchone()[0]==runtime.projects.store.target_version
    with sqlite3.connect(backups[0]) as connection:
        assert connection.execute('PRAGMA user_version').fetchone()[0]==2
        old=[loads(raw) for raw, in connection.execute('SELECT payload FROM records_nodes')]
        assert next(n for n in old if n['kind']=='text')['binding']['role']=='material'
    runtime.projects.close_all()
    assert runtime.projects.open(identity).snapshot()==upgraded
    assert len(list(database.parent.glob('backup-v2-*.sqlite3')))==1


@pytest.mark.parametrize('failure',['invalid_record','future_record','inconsistent_role','unknown_collection'])
def test_failed_migration_rolls_back_every_record_and_preserves_original(runtime,failure):
    _,identity,database=legacy_database(runtime)
    with sqlite3.connect(database) as connection:
        if failure=='unknown_collection':
            definition=loads(connection.execute("SELECT definition FROM collection_manifest WHERE name='nodes'").fetchone()[0])
            definition['storageVersion']=999
            connection.execute("UPDATE collection_manifest SET definition=? WHERE name='nodes'",(encode(definition),))
        else:
            nodes=[loads(raw) for raw, in connection.execute('SELECT payload FROM records_nodes')]
            target=next(n for n in nodes if n['kind']==('video' if failure=='inconsistent_role' else 'audio'))
            if failure=='invalid_record':target['presentation']['width']=-1
            elif failure=='future_record':target['schemaVersion']=999
            else:target['binding']={'role':'material'}
            connection.execute('UPDATE records_nodes SET payload=? WHERE id=?',(encode(target),target['id']))
    original=database.read_bytes()
    with pytest.raises(ContractError,match='PROJECT_MIGRATION_FAILED'):runtime.projects.open(identity)
    assert database.read_bytes()==original
    with sqlite3.connect(database) as connection:
        assert connection.execute('PRAGMA user_version').fetchone()[0]==2
        nodes=[loads(raw) for raw, in connection.execute('SELECT payload FROM records_nodes')]
        assert next(n for n in nodes if n['kind']=='image')['schemaVersion']==1
    assert len(list(database.parent.glob('backup-v2-*.sqlite3')))==1


def test_legacy_receipt_request_is_not_rewritten_and_replays_even_without_handler(runtime):
    state,identity,database=legacy_database(runtime)
    node=next(n for n in state['nodes'] if n['kind']=='text')
    request={'contractVersion':1,'projectId':identity,'operationId':str(uuid4()),'command':'node.save_text',
        'expectedVersions':[{'objectType':'node','id':node['id'],'revision':node['revision']}],
        'payload':{'nodeId':node['id'],'text':'旧格式原请求','baseResultVersionId':node['currentResultVersionId']}}
    receipt={'contractVersion':1,'projectId':identity,'operationId':request['operationId'],'command':request['command'],
        'outcome':'rejected','changeCursor':1,'changes':[],'jobIds':[],'location':None,
        'error':{'code':'INPUT_NOT_READY','message':'Historical rejection','violations':[],'recovery':'resolve_inputs'}}
    record={'schemaVersion':1,'requestFingerprint':request_fingerprint(request),'request':request,
            'receipt':receipt,'origin':'ui','committedAt':utc_now()}
    raw=encode(record)
    with sqlite3.connect(database) as connection:
        connection.execute('INSERT INTO operations VALUES(?,?,?)',(request['operationId'],record['requestFingerprint'],raw))
    runtime.projects.open(identity)
    assert runtime.commands.submit(request)==receipt
    queried=runtime.commands.operation({'contractVersion':1,'projectId':identity,'query':'operation.get',
        'payload':{'operationId':request['operationId']}})
    assert queried['receipt']==receipt
    with sqlite3.connect(database) as connection:
        assert connection.execute('SELECT payload FROM operations WHERE operation_id=?',(request['operationId'],)).fetchone()[0]==raw
    changed=deepcopy(request);changed['payload']['text']='不能复用旧身份'
    with pytest.raises(ContractError,match='OPERATION_ID_REUSED'):runtime.commands.submit(changed)


def test_migration_of_empty_legacy_project_does_not_create_nodes(runtime):
    _,identity,_=legacy_database(runtime,populate=False)
    assert runtime.projects.open(identity).snapshot()['nodes']==[]


def test_wrong_project_identity_is_rejected_before_any_migration(runtime):
    _,_,database=legacy_database(runtime)
    original=database.read_bytes()
    with pytest.raises(ContractError,match='PROJECT_ID_MISMATCH'):
        runtime.projects.store.open_directory(str(uuid4()),database.parent)
    assert database.read_bytes()==original
    assert not list(database.parent.glob('backup-v2-*.sqlite3'))
