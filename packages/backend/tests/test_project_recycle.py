from copy import deepcopy
from io import BytesIO
import json
import sqlite3
import subprocess
import sys
from uuid import uuid4

import pytest

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import data_directory, loads
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.kernel.commands import ReceiptUnknown


@pytest.fixture
def runtime():
    value=create_runtime()
    yield value
    value.projects.close_all()


def command(name, project, payload=None, operation_id=None):
    return {'contractVersion':1,'projectId':project['id'],'operationId':operation_id or str(uuid4()),
        'command':name,'expectedVersions':[{'objectType':'project','id':project['id'],'revision':project['revision']}],
        'payload':payload or {}}


def create(runtime):
    request={'contractVersion':1,'projectId':None,'operationId':str(uuid4()),'command':'project.create',
        'expectedVersions':[],'payload':{'name':'保留的画布'}}
    receipt=runtime.commands.submit(request)
    return request,receipt,runtime.projects.read(receipt['projectId'])['project']


def restore(runtime, entry=None):
    entry=entry or runtime.recycle.list()['items'][0]
    return command('project.restore',entry['project'],{'trashId':entry['trashId']})


def test_read_only_runtime_and_empty_recycle_listing_do_not_create_project_directories(runtime):
    root=runtime.projects.store.root
    assert not root.exists()
    assert runtime.recycle.list()=={'contractVersion':1,'items':[],'issues':[],'emptyBatches':[]}
    assert runtime.projects.list_projects()=={'projects':[],'issues':[]}
    assert not root.exists()


def test_trash_and_restore_preserve_files_identity_history_and_original_receipts(runtime):
    original,created,project=create(runtime)
    identity=project['id']
    directory=runtime.projects.store.directory(identity)
    files={'assets/own-content':b'original bytes','staging/uploads/upload.part':b'partial upload'}
    for relative,body in files.items():
        path=directory/relative;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(body)
    session=runtime.projects.open(identity)
    request=command('project.trash',project)
    receipt=runtime.commands.submit(request,origin='ui')
    assert receipt['outcome']=='applied' and receipt['changes']==[
        {'objectType':'project','id':identity,'revision':2,'action':'deleted'}]
    assert runtime.commands.submit(request,origin='agent')==receipt
    assert runtime.commands.submit(original)==created and not directory.exists()
    assert runtime.projects.list_projects()=={'projects':[],'issues':[]}
    with pytest.raises(ContractError,match='PROJECT_TRASHED'):runtime.projects.read(identity)
    with pytest.raises(ContractError,match='PROJECT_CLOSED'):session.snapshot()
    entry=runtime.recycle.list()['items'][0]
    archived=runtime.recycle.ledger.archive_directory(entry['trashId'])
    assert all((archived/key).read_bytes()==body for key,body in files.items())
    runtime.projects.close_all()
    restarted=create_runtime()
    try:
        assert restarted.commands.submit(request)==receipt
        assert restarted.commands.submit(original)==created and not directory.exists()
        restored_request=restore(restarted,entry)
        restored=restarted.commands.submit(restored_request,origin='cli')
        assert restored['outcome']=='applied' and restored['changeCursor']==3
        assert restarted.projects.read(identity)['project']['revision']==3
        assert all((directory/key).read_bytes()==body for key,body in files.items())
        assert restarted.recycle.list()['items']==[]
        assert restarted.commands.submit(restored_request)==restored
        # Replaying an old delete after restore cannot delete the restored canvas again.
        assert restarted.commands.submit(request)==receipt and directory.is_dir()
        assert restarted.commands.operation({'contractVersion':1,'projectId':identity,'query':'operation.get',
            'payload':{'operationId':request['operationId']}})['receipt']==receipt
    finally:restarted.projects.close_all()


def populate(runtime):
    state=loads((data_directory('examples')/'complete-project.example.json').read_bytes())
    runtime.projects.store.create(state['project'])
    with runtime.projects.open(state['project']['id']).transaction() as tx:
        for definition in runtime.projects.store.registry.definitions():
            for record in state[definition['collection']]:tx.insert(definition['collection'],record)
    return state


def test_registered_media_remains_readable_after_round_trip_and_old_node_versions_reject(runtime):
    _,_,project=create(runtime)
    sample=loads((data_directory('examples')/'complete-project.example.json').read_bytes())
    node=next(n for n in sample['nodes'] if n['kind']=='text')
    node.update(projectId=project['id'],binding={'role':'text','generationSpecId':None},currentResultVersionId=None)
    with runtime.projects.open(project['id']).transaction() as tx:tx.insert('nodes',node)
    upload=runtime.assets.upload(project['id'],'text',BytesIO('真实素材内容'.encode()))
    request={'contractVersion':1,'projectId':project['id'],'operationId':str(uuid4()),'command':'asset.register_file',
        'expectedVersions':[{'objectType':'node','id':node['id'],'revision':node['revision']}],
        'payload':{'nodeId':node['id'],'importToken':upload['importToken'],'name':'保留素材'}}
    registered=runtime.commands.submit(request);asset_id=registered['changes'][0]['id']
    runtime.commands.submit(command('project.trash',project))
    runtime.commands.submit(restore(runtime))
    assert b''.join(runtime.assets.open_content(project['id'],asset_id).chunks())=='真实素材内容'.encode()
    # Same successful identity still replays; a new write with the old node baseline is rejected.
    assert runtime.commands.submit(request)==registered
    request['operationId']=str(uuid4())
    assert runtime.commands.submit(request)['error']['code']=='VERSION_CONFLICT'


def test_restore_advances_all_mutable_versions_without_rewriting_content_or_ownership(runtime):
    state=populate(runtime);identity=state['project']['id']
    runtime.commands.submit(command('project.trash',state['project']))
    runtime.commands.submit(restore(runtime))
    after=runtime.projects.read(identity)
    for definition in runtime.projects.store.registry.definitions():
        before={r['id']:r for r in state[definition['collection']]}
        for record in after[definition['collection']]:
            old=deepcopy(before[record['id']])
            if definition['mutable']:old['revision']+=1
            assert record==old
    stale=runtime.commands.submit(command('project.rename',state['project'],{'name':'旧版本'}))
    assert stale['outcome']=='rejected' and stale['error']['code']=='VERSION_CONFLICT'


@pytest.mark.parametrize('status',['queued','running','interrupted'])
def test_unfinished_jobs_block_trash_and_preserve_everything(runtime,status):
    state=populate(runtime);identity=state['project']['id']
    from .job_fixtures import task_pair
    snapshot,value=task_pair(state,status)
    with runtime.projects.open(identity).transaction() as tx:
        tx.insert('inputSnapshots',snapshot);tx.insert('jobs',value)
    before=runtime.projects.read(identity)
    check=runtime.recycle.check(identity)
    assert not check['allowed'] and check['reasons'][0]['code']=='PROJECT_TASKS_ACTIVE'
    request=command('project.trash',before['project'])
    refused=runtime.commands.submit(request)
    assert refused['outcome']=='rejected' and refused['error']['code']=='PROJECT_TASKS_ACTIVE'
    assert runtime.projects.read(identity)==before and runtime.recycle.list()['items']==[]
    assert runtime.commands.submit(request)==refused


@pytest.mark.parametrize('pending',['publication','receipt','remote_submission','remote_cancel',
                                    'remote_submitting','remote_cancel_requested'])
def test_unreconciled_work_blocks_trash(runtime,pending):
    state=populate(runtime);identity=state['project']['id']
    if pending=='publication':
        path=runtime.projects.store.directory(identity)/'staging/publications/unknown.json'
        path.parent.mkdir(parents=True,exist_ok=True);path.write_text('{}')
    elif pending=='receipt':runtime.recycle.ledger.observe(identity,str(uuid4()),'sha256:'+'0'*64)
    elif pending=='remote_submitting':
        from .job_fixtures import task_pair
        snapshot,value=task_pair(state,'running')
        value.update(status='failed',finishedAt=value['updatedAt'],
                     error={'code':'CONNECTION_LOST','message':'outcome pending'},
                     submission={'state':'submitting','remoteTaskId':None})
        with runtime.projects.open(identity).transaction() as tx:
            tx.insert('inputSnapshots',snapshot);tx.insert('jobs',value)
    else:
        with runtime.projects.open(identity).transaction() as tx:
            value=tx.get('jobs',state['jobs'][0]['id']);before=value['revision'];value['revision']+=1
            if pending=='remote_submission':value['submission']['state']='unknown'
            elif pending=='remote_cancel_requested':value.update(remoteCancellation='requested',cancelRequested=True)
            else:value['remoteCancellation']='unknown'
            tx.update('jobs',value,before)
    assert not runtime.recycle.check(identity)['allowed']
    receipt=runtime.commands.submit(command('project.trash',state['project']))
    assert receipt['outcome']=='rejected' and runtime.projects.store.directory(identity).exists()


def test_conflicts_do_not_move_directories_or_shadow_original_receipts(runtime):
    original,created,project=create(runtime)
    reused=command('project.trash',project,operation_id=original['operationId'])
    with pytest.raises(ContractError,match='OPERATION_ID_REUSED'):runtime.commands.submit(reused)
    assert runtime.commands.submit(original)==created
    wrong=command('project.trash',dict(project,revision=500))
    refused=runtime.commands.submit(wrong)
    assert refused['error']['code']=='VERSION_CONFLICT'
    assert not runtime.recycle.is_trashed(project['id'])
    assert runtime.commands.submit(command('project.trash',project))['outcome']=='applied'
    entry=runtime.recycle.list()['items'][0]
    directory=runtime.projects.store.directory(project['id']);directory.mkdir()
    marker=directory/'keep';marker.write_bytes(b'no overwrite')
    rejected=runtime.commands.submit(restore(runtime,entry))
    assert rejected['error']['code']=='PROJECT_ALREADY_EXISTS' and marker.read_bytes()==b'no overwrite'
    marker.unlink();directory.rmdir()
    assert runtime.commands.submit(restore(runtime,entry))['outcome']=='applied'


@pytest.mark.parametrize('action',['project.trash','project.restore'])
@pytest.mark.parametrize('phase',['prepared','checkpoint','moved'])
def test_process_exit_at_move_boundaries_recovers_one_operation_and_stable_receipt(runtime,action,phase):
    _,_,project=create(runtime)
    if action=='project.restore':
        runtime.commands.submit(command('project.trash',project));request=restore(runtime)
    else:request=command(action,project)
    runtime.projects.close_all()
    code='''
import json,os,sys
from opendirector_local.bootstrap import create_runtime
r=create_runtime();request=json.loads(sys.argv[1]);phase=sys.argv[2]
save=r.recycle.ledger.save;move=r.recycle.ledger.move
def crash_save(record,entry=None):
    save(record,entry)
    if phase=='prepared' and record['stage']=='prepared':os._exit(81)
def crash_move(source,destination):
    if phase=='checkpoint':os._exit(82)
    move(source,destination)
    if phase=='moved':os._exit(83)
r.recycle.ledger.save=crash_save;r.recycle.ledger.move=crash_move
r.commands.submit(request)
'''
    result=subprocess.run([sys.executable,'-c',code,json.dumps(request),phase],capture_output=True,timeout=20)
    assert result.returncode=={'prepared':81,'checkpoint':82,'moved':83}[phase],result.stderr
    with pytest.raises(ReceiptUnknown):runtime.commands.operation({'contractVersion':1,'projectId':project['id'],
        'query':'operation.get','payload':{'operationId':request['operationId']}})
    runtime.recycle.recover()
    assert not runtime.recycle.recovery_issues
    final=runtime.commands.submit(request)
    assert final['outcome']=='applied' and runtime.commands.submit(request)==final
    assert final['changeCursor']==(2 if action=='project.trash' else 3)
    if action=='project.trash':assert len(runtime.recycle.list()['items'])==1
    else:assert runtime.projects.read(project['id'])['project']['revision']==3


def test_unknown_ledger_version_and_archive_symlinks_preserve_original_bytes(runtime,tmp_path):
    _,_,project=create(runtime)
    request=command('project.trash',project)
    runtime.commands.submit(request)
    entry=runtime.recycle.list()['items'][0]
    archived=runtime.recycle.ledger.archive_directory(entry['trashId'])
    outside=tmp_path/'outside';archived.rename(outside);archived.symlink_to(outside,target_is_directory=True)
    with pytest.raises(ContractError,match='INVALID_RECYCLE_PATH'):runtime.commands.submit(restore(runtime,entry))
    assert (outside/'project.sqlite3').exists() and archived.is_symlink()
    archived.unlink();outside.rename(archived)
    database=runtime.recycle.ledger.path
    with sqlite3.connect(database) as connection:connection.execute('PRAGMA user_version=999')
    before=database.read_bytes()
    with pytest.raises(ContractError,match='UNSUPPORTED_RECYCLE_FORMAT'):create_runtime()
    assert database.read_bytes()==before
