"""Permanent cleanup only touches isolated, confirmed archive identities."""
from copy import deepcopy
from pathlib import Path
from threading import Event
from time import monotonic,sleep
from uuid import uuid4
import sqlite3

import pytest
from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime
from .test_project_recycle import command

@pytest.fixture
def runtime():
    r=create_runtime()
    yield r
    r.recycle.emptying.close();r.archives.close();r.processes.shutdown();r.projects.close_all()

def project(r,name='清理工程'):
    request=dict(contractVersion=1,projectId=None,operationId=str(uuid4()),command='project.create',expectedVersions=[],payload={'name':name})
    result=r.commands.submit(request);assert result['outcome']=='applied',result
    pid=result['projectId'];directory=r.projects.store.directory(pid)
    (directory/'assets').mkdir(exist_ok=True);(directory/'assets'/'original').write_bytes(b'owned file')
    return r.projects.read(pid)['project'],request

def trash(r,p):
    request=command('project.trash',p);result=r.commands.submit(request);assert result['outcome']=='applied',result
    return next(e for e in r.recycle.list()['items'] if e['project']['id']==p['id']),request

def empty_request(*entries):
    return dict(contractVersion=1,operationId=str(uuid4()),items=[dict(trashId=e['trashId'],projectId=e['project']['id'],revision=e['project']['revision']) for e in entries])

def done(r,request):
    deadline=monotonic()+12
    while monotonic()<deadline:
        value=r.recycle.emptying.get(request['operationId'])
        if value['status']!='running':return value
        sleep(.02)
    raise AssertionError(value)

def test_clear_fixed_batch_and_reject_old_create_restore_query_and_direct_reads(runtime):
    r=runtime;p,creation=project(r);entry,old=trash(r,p)
    restored=command('project.restore',entry['project'],{'trashId':entry['trashId']})
    assert r.commands.submit(restored)['outcome']=='applied'
    entry,_=trash(r,r.projects.read(p['id'])['project'])
    active,_=project(r,'保留工程');request=empty_request(entry)
    r.recycle.emptying.start(request);value=done(r,request)
    assert value['status']=='completed' and value['items'][0]['status']=='deleted'
    assert not r.recycle.ledger.archive_directory(entry['trashId']).exists()
    assert r.projects.read(active['id'])['project']==active
    for original in [creation,old,restored]:
        with pytest.raises(ContractError,match='PROJECT_PURGED'):r.commands.submit(original)
    with pytest.raises(ContractError,match='PROJECT_PURGED'):
        r.commands.operation(dict(contractVersion=1,projectId=None,query='operation.get',payload={'operationId':creation['operationId']}))
    with pytest.raises(ContractError,match='PROJECT_PURGED'):r.projects.store.operation(p['id'],creation['operationId'])
    assert r.recycle.emptying.start(request)==value
    changed=deepcopy(request);changed['items'][0]['revision']+=1
    with pytest.raises(ContractError,match='OPERATION_ID_REUSED'):r.recycle.emptying.start(changed)
    assert not r.recycle.ledger.entry(entry['trashId']) and not r.recycle.ledger.operation(p['id'],old['operationId'])

def test_restored_or_retrashed_target_is_skipped_without_deleting_new_archive(runtime):
    r=runtime;p,_=project(r);entry,_=trash(r,p);request=empty_request(entry)
    assert r.commands.submit(command('project.restore',entry['project'],{'trashId':entry['trashId']}))['outcome']=='applied'
    newer,_=trash(r,r.projects.read(p['id'])['project'])
    value=r.recycle.emptying.start(request)
    assert value['status']=='partial' and value['items'][0]['status']=='skipped'
    assert r.recycle.ledger.archive_directory(newer['trashId']).is_dir()
    assert r.recycle.emptying.retry({'contractVersion':1,'operationId':request['operationId']})==r.recycle.emptying.get(request['operationId'])

def test_long_cleanup_does_not_block_other_projects_or_include_new_entries(runtime,monkeypatch):
    r=runtime;p,_=project(r);entry,_=trash(r,p);active,_=project(r,'正常工程')
    entered=Event();release=Event();remove=r.recycle.ledger.remove_archive
    def held(*args):entered.set();assert release.wait(12);return remove(*args)
    monkeypatch.setattr(r.recycle.ledger,'remove_archive',held)
    request=empty_request(entry);r.recycle.emptying.start(request);assert entered.wait(5)
    try:
        assert r.commands.submit(command('project.rename',active,{'name':'仍可编辑'}))['outcome']=='applied'
        with pytest.raises(ContractError,match='PROJECT_PURGING'):
            r.commands.submit(command('project.restore',entry['project'],{'trashId':entry['trashId']}))
        p2,_=project(r,'后来加入');newer,_=trash(r,p2)
    finally:release.set()
    assert done(r,request)['status']=='completed'
    assert r.recycle.ledger.archive_directory(newer['trashId']).is_dir()
    assert [i['trashId'] for i in r.recycle.list()['items']]==[newer['trashId']]

def test_partial_failure_is_resumable_and_never_restorable(runtime,monkeypatch):
    r=runtime;p,_=project(r);e,_=trash(r,p);request=empty_request(e);remove=r.recycle.ledger.remove_archive
    def fail(identity,signature,stop):
        (r.recycle.ledger.archive_directory(identity)/'assets'/'original').unlink()
        raise OSError('injected file failure')
    monkeypatch.setattr(r.recycle.ledger,'remove_archive',fail)
    r.recycle.emptying.start(request);value=done(r,request)
    assert value['status']=='partial' and value['items'][0]['status']=='failed'
    assert not r.recycle.list()['items']
    with pytest.raises(ContractError,match='PROJECT_PURGING'):r.commands.submit(command('project.restore',e['project'],{'trashId':e['trashId']}))
    monkeypatch.setattr(r.recycle.ledger,'remove_archive',remove)
    r.recycle.emptying.retry(dict(contractVersion=1,operationId=request['operationId']))
    assert done(r,request)['status']=='completed'

def test_restart_finishes_removal_after_directory_deleted_before_final_journal(runtime,monkeypatch):
    r=runtime;p,_=project(r);e,_=trash(r,p);request=empty_request(e)
    def fail(*args):raise OSError('injected journal failure after rmdir')
    monkeypatch.setattr(r.recycle.ledger,'finish_purge',fail)
    r.recycle.emptying.start(request)
    deadline=monotonic()+8
    while r.recycle.emptying._worker is not None and monotonic()<deadline:sleep(.02)
    r.recycle.emptying.close()
    assert not r.recycle.ledger.archive_directory(e['trashId']).exists()
    restarted=create_runtime()
    try:
        restarted.recycle.recover();assert done(restarted,request)['status']=='completed'
    finally:restarted.recycle.emptying.close();restarted.archives.close();restarted.processes.shutdown();restarted.projects.close_all()

def test_nested_link_and_replaced_archive_cannot_delete_external_files(runtime,tmp_path):
    r=runtime;p,_=project(r);e,_=trash(r,p);archive=r.recycle.ledger.archive_directory(e['trashId'])
    external=tmp_path/'external';external.mkdir();(external/'keep').write_bytes(b'untouched')
    (archive/'escape').symlink_to(external,target_is_directory=True)
    request=empty_request(e);r.recycle.emptying.start(request);value=done(r,request)
    assert value['items'][0]['error']['code']=='INVALID_RECYCLE_PATH'
    assert (external/'keep').read_bytes()==b'untouched' and (archive/'assets'/'original').is_file()
    (archive/'escape').unlink()
    moved=archive.with_name('original-archive');archive.rename(moved);archive.mkdir();(archive/'keep').write_bytes(b'replacement')
    r.recycle.emptying.retry(dict(contractVersion=1,operationId=request['operationId']))
    assert done(r,request)['items'][0]['error']['code']=='INVALID_RECYCLE_PATH'
    assert (archive/'keep').read_bytes()==b'replacement' and (moved/'assets'/'original').is_file()

def test_unconfirmed_archive_and_changed_project_header_are_not_purged(runtime):
    r=runtime;p,_=project(r);e,request=trash(r,p)
    r.recycle.ledger.observe(p['id'],request['operationId'],'sha256:'+'0'*64)
    batch=empty_request(e);value=r.recycle.emptying.start(batch)
    assert value['items'][0]['error']['code']=='PROJECT_RECEIPT_PENDING'
    r.recycle.ledger.acknowledge(p['id'],request['operationId'])
    wrong=deepcopy(e);wrong['project']['revision']+=1
    value=r.recycle.emptying.start(empty_request(wrong))
    assert value['items'][0]['error']['code']=='TRASH_ENTRY_UNAVAILABLE'
    assert r.recycle.ledger.archive_directory(e['trashId']).is_dir()

def test_v1_lifecycle_database_upgrades_without_reinterpreting_old_entries(runtime):
    r=runtime;p,_=project(r);e,_=trash(r,p)
    with sqlite3.connect(r.recycle.ledger.path) as c:
        c.execute('DROP TABLE empty_batches');c.execute('DROP TABLE purged_projects');c.execute('PRAGMA user_version=1')
    assert r.recycle.list()['items']==[e] and r.recycle.list()['emptyBatches']==[]
    request=empty_request(e);r.recycle.emptying.start(request);assert done(r,request)['status']=='completed'
    with sqlite3.connect(r.recycle.ledger.path) as c:assert c.execute('PRAGMA user_version').fetchone()[0]==2

def test_failed_batch_registration_cannot_remove_any_file(runtime,monkeypatch):
    r=runtime;p,_=project(r);e,_=trash(r,p)
    def fail(*args,**kwargs):raise OSError('injected journal failure')
    monkeypatch.setattr(r.recycle.ledger,'save_empty',fail)
    with pytest.raises(OSError):r.recycle.emptying.start(empty_request(e))
    assert r.recycle.ledger.archive_directory(e['trashId']).is_dir()
    assert r.recycle.ledger.purge_claim(p['id']) is None
    assert r.recycle.list()['items']==[e]


def test_cross_project_owned_copy_survives_permanent_source_removal(runtime):
    from .test_canvas_commands import request,create_node
    from .test_canvas_history_closure import imported
    from .test_node_content import png
    r=runtime;p,_=project(r);node,_,_=create_node(r,p['id'],'image');imported(r,p['id'],node['id'],png())
    asset=r.projects.read(p['id'])['assets'][0];target,_=project(r,'独立副本')
    result=r.commands.submit(request(target['id'],'nodes.add_assets',{'sourceProjectId':p['id'],'items':[
        {'asset':{'assetId':asset['id'],'fingerprint':asset['fingerprint'],'kind':asset['kind']},'position':{'x':0,'y':0}}]}))
    assert result['outcome']=='applied',result
    copy=r.projects.read(target['id'])['assets'][0]
    entry,_=trash(r,r.projects.read(p['id'])['project']);cleanup=empty_request(entry)
    r.recycle.emptying.start(cleanup);assert done(r,cleanup)['status']=='completed'
    assert b''.join(r.assets.open_content(target['id'],copy['id']).chunks())==png()


@pytest.mark.parametrize('phase',['during-files','after-directory'])
def test_real_process_exit_resumes_only_original_confirmed_scope(runtime,tmp_path,phase):
    import json,subprocess,sys
    r=runtime;p,_=project(r);entry,_=trash(r,p);request=empty_request(entry);r.projects.close_all()
    source=tmp_path/'request.json';source.write_text(json.dumps(request))
    script="""
import json,os,sys,time
from pathlib import Path
from opendirector_local.bootstrap import create_runtime
r=create_runtime();request=json.loads(Path(sys.argv[1]).read_text());remove=r.recycle.ledger.remove_archive
phase=sys.argv[2]
def crash(identity,signature,stop):
 if phase=='after-directory':remove(identity,signature,stop)
 else:(r.recycle.ledger.archive_directory(identity)/'assets'/'original').unlink()
 os._exit(93)
r.recycle.ledger.remove_archive=crash
r.recycle.emptying.start(request)
time.sleep(20)
"""
    result=subprocess.run([sys.executable,'-c',script,str(source),phase],capture_output=True,timeout=35)
    assert result.returncode==93,(result.stdout,result.stderr)
    later,_=project(r,'新工程');late_entry,_=trash(r,later)
    r.recycle.recover();value=done(r,request)
    assert value['status']=='completed' and len(value['items'])==1
    assert r.recycle.ledger.archive_directory(late_entry['trashId']).is_dir()
