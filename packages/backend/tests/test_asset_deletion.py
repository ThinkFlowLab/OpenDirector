from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import subprocess
import sys
from uuid import uuid4

import pytest
from opendirector_contracts import ContractError
from opendirector_backend.kernel.commands import ReceiptUnknown
from opendirector_backend.infrastructure.project_store import SQLiteProjectTransaction
from opendirector_local.bootstrap import create_runtime
from .test_node_content import create,current,request,text_request,version
from .test_asset_nodes import addition,registered
from .test_asset_publication import png,wav
from .test_references import add,status,seed_history


@pytest.fixture
def runtime():
    r=create_runtime();yield r;r.archives.close();r.processes.shutdown();r.projects.close_all()


def query(r,pid,key,**payload):return r.queries.execute({'contractVersion':1,'projectId':pid,'query':key,'payload':payload})


def command(r,pid,ids,impact=None):
    impact=impact or query(r,pid,'assets.delete_preview',assetIds=ids)['impact']
    return request(pid,'assets.delete',{'assetIds':ids,'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])


def setup(r):
    pid,node=create(r);out=r.commands.submit(text_request(pid,node,'original'))
    asset=r.projects.read(pid)['assets'][0]
    return pid,current(r,pid,node['id']),asset


@pytest.mark.parametrize('origin',['ui','cli','agent'])
def test_delete_shared_content_preserves_nodes_history_assets_and_recovers(runtime,origin):
    r=runtime;pid,node,asset=setup(r)
    added=r.commands.submit(addition(pid,[asset]));assert added['outcome']=='applied'
    before=r.projects.read(pid);impact=query(r,pid,'assets.delete_preview',assetIds=[asset['id']])['impact']
    assert impact['allowed'] and impact['currentNodeCount']==impact['resultVersionCount']==2
    cmd=command(r,pid,[asset['id']],impact);out=r.commands.submit(cmd,origin=origin);assert out['outcome']=='applied',out
    after=r.projects.read(pid)
    for field in ['nodes','assets','resultVersions','adoptionRecords','references','generationSpecs']:assert after[field]==before[field]
    assert len(after['assetDeletions'])==1 and out['changes'][0]['objectType']=='asset_deletion'
    assert after['assetDeletions'][0]['assetId']==asset['id'] and after['assetDeletions'][0]['operationId']==cmd['operationId']
    assert not (r.projects.store.directory(pid)/'assets'/asset['id']).exists()
    with pytest.raises(ContractError,match='ASSET_DELETED'):r.assets.open_content(pid,asset['id'])
    assert query(r,pid,'asset.list')['total']==query(r,pid,'asset.summary')['total']==0
    assert query(r,pid,'asset.list',includeDeleted=True)['total']==1
    entry=query(r,pid,'asset.get',assetId=asset['id'])['entry'];assert entry['deletion'] and not entry['cleanupPending']
    assert query(r,pid,'asset.usages',assetId=asset['id'])['total']==4
    assert r.commands.submit(addition(pid,[asset]))['outcome']=='rejected'
    adopt=request(pid,'node.select_result',{'nodeId':node['id'],'resultVersionId':node['currentResultVersionId']},[version(node)])
    assert r.commands.submit(adopt)['error']['code']=='ASSET_DELETED'
    r.projects.close(pid);assert r.projects.read(pid)==after and r.commands.submit(cmd)==out
    assert not any(item['status']=='issue' for item in r.assets.recover(pid,r.commands,resume=True)['items'])


def test_references_remain_and_explicit_text_save_creates_fresh_asset(runtime):
    r=runtime;pid,node,asset=setup(r);_,target=create(r,'image',pid)
    ref=add(r,pid,node['id'],target['id']);before=r.projects.read(pid)
    impact=query(r,pid,'assets.delete_preview',assetIds=[asset['id']])['impact'];assert impact['dependencyCount']==1
    assert r.commands.submit(command(r,pid,[asset['id']],impact))['outcome']=='applied'
    assert r.projects.read(pid)['references']==before['references']
    assert status(r,pid,ref)['reason']=='REFERENCE_ASSET_DELETED'
    preflight=query(r,pid,'creation.preflight',nodeId=target['id']);assert not preflight['inputsReady']
    assert r.commands.submit(text_request(pid,current(r,pid,node['id']),'original'))['outcome']=='applied'
    after=r.projects.read(pid);assert len(after['assets'])==2
    fresh=current(r,pid,node['id']);assert fresh['currentResultVersionId']!=node['currentResultVersionId']
    assert status(r,pid,ref)['reason']=='NOT_USED'
    assert len(after['assetDeletions'])==1


def test_locked_current_nodes_block_but_historical_locks_do_not(runtime):
    r=runtime;pid,node,asset=setup(r)
    r.commands.submit(request(pid,'node.set_lock',{'nodeId':node['id'],'locked':True},[version(node)]))
    impact=query(r,pid,'assets.delete_preview',assetIds=[asset['id']])['impact'];assert not impact['allowed']
    out=r.commands.submit(command(r,pid,[asset['id']],impact));assert out['error']['code']=='ASSET_DELETE_BLOCKED'
    assert r.projects.read(pid)['assetDeletions']==[]
    node=current(r,pid,node['id']);r.commands.submit(request(pid,'node.set_lock',{'nodeId':node['id'],'locked':False},[version(node)]))
    r.commands.submit(text_request(pid,current(r,pid,node['id']),'new'))
    node=current(r,pid,node['id']);r.commands.submit(request(pid,'node.set_lock',{'nodeId':node['id'],'locked':True},[version(node)]))
    assert r.commands.submit(command(r,pid,[asset['id']]))['outcome']=='applied'


def test_read_leases_prevent_deletion_until_every_reader_closes(runtime):
    r=runtime;pid,node,asset=setup(r);first=r.assets.open_content(pid,asset['id']);second=r.assets.open_content(pid,asset['id'])
    try:
        impact=query(r,pid,'assets.delete_preview',assetIds=[asset['id']])['impact']
        assert not impact['allowed'] and impact['items'][0]['reasons'][0]['code']=='ASSET_READ_ACTIVE'
        first.close();first.close()
        assert not query(r,pid,'assets.delete_preview',assetIds=[asset['id']])['impact']['allowed']
    finally:second.close()
    assert r.commands.submit(command(r,pid,[asset['id']]))['outcome']=='applied'


def test_old_read_snapshot_cannot_acquire_a_lease_after_deletion_commit(runtime):
    r=runtime;pid,node,asset=setup(r);old=r.projects.read(pid)
    assert r.commands.submit(command(r,pid,[asset['id']]))['outcome']=='applied'
    with pytest.raises(ContractError,match='ASSET_DELETED'):
        r.assets.deletions.lease(pid,[asset['id']],old)


def test_text_no_change_cannot_report_success_if_base_is_deleted_before_commit(runtime,monkeypatch):
    from dataclasses import replace
    r=runtime;pid,node,asset=setup(r)
    definition=r.commands.definitions['node.save_text'];original=definition.prepare
    def interleave(cmd,digest):
        value=original(cmd,digest);assert value.get('noChange')
        assert r.commands.submit(command(r,pid,[asset['id']]))['outcome']=='applied'
        return value
    with monkeypatch.context() as patch:
        patch.setitem(r.commands.definitions,'node.save_text',replace(definition,prepare=interleave))
        out=r.commands.submit(text_request(pid,node,'original'))
    assert out['outcome']=='rejected' and out['error']['code']=='ASSET_DELETED'
    assert current(r,pid,node['id'])==node and len(r.projects.read(pid)['assets'])==1
    assert r.commands.submit(text_request(pid,node,'original'))['outcome']=='applied'
    assert len(r.projects.read(pid)['assets'])==2


def test_dependency_query_explains_snapshots_and_active_jobs_only_block_while_active(runtime):
    r=runtime;pid,_fixture=seed_history(r)
    state=r.projects.read(pid);aid=next(a['id'] for a in state['assets'] if a['id'] in {i['asset']['assetId'] for snap in state['inputSnapshots'] for i in snap['resolvedInputs']})
    uses=query(r,pid,'asset.usages',assetId=aid)
    assert uses['scope']=='project_dependencies' and any(item.get('collection')=='inputSnapshots' for item in uses['items'])
    assert query(r,pid,'assets.delete_preview',assetIds=[aid])['impact']['allowed']
    from .job_fixtures import task_pair
    snapshot,job=task_pair(state,'interrupted')
    with r.projects.open(pid).transaction() as tx:
        tx.insert('inputSnapshots',snapshot);tx.insert('jobs',job)
    impact=query(r,pid,'assets.delete_preview',assetIds=[aid])['impact']
    assert not impact['allowed'] and job['id'] in impact['items'][0]['activeJobIds']


@pytest.mark.parametrize('failure',['missing','corrupt'])
def test_missing_or_corrupt_content_can_be_explicitly_deleted(runtime,failure):
    r=runtime;pid,node,asset=setup(r);path=r.projects.store.directory(pid)/'assets'/asset['id']
    if failure=='missing':path.unlink()
    else:path.write_bytes(b'corrupted')
    assert r.commands.submit(command(r,pid,[asset['id']]))['outcome']=='applied'
    assert not path.exists() and len(r.projects.read(pid)['assetDeletions'])==1


def test_stale_preview_and_competing_deletes_never_remove_new_contents(runtime):
    r=runtime;pid,node,asset=setup(r);old=command(r,pid,[asset['id']])
    r.commands.submit(addition(pid,[asset]));out=r.commands.submit(old)
    assert out['outcome']=='rejected' and out['error']['code']=='IMPACT_CHANGED'
    fresh=command(r,pid,[asset['id']]);other=deepcopy(fresh);other['operationId']=str(uuid4())
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(r.commands.submit,[fresh,other]))
    assert sorted(v['outcome'] for v in results)==['applied','rejected']
    assert len(r.projects.read(pid)['assetDeletions'])==1
    assert all(r.commands.submit(cmd)==result for cmd,result in zip([fresh,other],results))


@pytest.mark.parametrize('phase',['database','cleanup'])
def test_failed_transaction_and_cleanup_resume_original_request(runtime,monkeypatch,phase):
    r=runtime;pid,node,asset=setup(r);_,picture=registered(r,pid,'image',png());ids=[asset['id'],picture['id']]
    before=r.projects.read(pid);cmd=command(r,pid,ids)
    with monkeypatch.context() as patch:
        if phase=='database':
            original=SQLiteProjectTransaction.insert;calls=[]
            def fail(tx,collection,value):
                if collection=='assetDeletions':
                    calls.append(value['id'])
                    if len(calls)==2:raise OSError('injected transaction failure')
                return original(tx,collection,value)
            patch.setattr(SQLiteProjectTransaction,'insert',fail)
            with pytest.raises(ReceiptUnknown):r.commands.submit(cmd)
            assert r.projects.read(pid)==before
            assert all((r.projects.store.directory(pid)/'assets'/aid).exists() for aid in ids)
        else:
            original=r.assets.files.remove
            def fail(path):
                if path.parent.name=='assets':raise OSError('injected unlink failure')
                return original(path)
            patch.setattr(r.assets.files,'remove',fail)
            assert r.commands.submit(cmd)['outcome']=='applied'
            assert query(r,pid,'asset.get',assetId=asset['id'])['entry']['cleanupPending']
            with pytest.raises(ContractError,match='ASSET_DELETED'):r.assets.open_content(pid,asset['id'])
    assert not r.recycle.check(pid)['allowed']
    changed=deepcopy(cmd);changed['payload']['assetIds']=ids[::-1]
    with pytest.raises(ContractError,match='OPERATION_ID_REUSED'):r.commands.submit(changed)
    report=r.assets.recover(pid,r.commands,resume=True)
    assert not any(item['status']=='issue' for item in report['items']),report
    out=r.commands.submit(cmd);assert out['outcome']=='applied' and len(r.projects.read(pid)['assetDeletions'])==2
    assert all(not (r.projects.store.directory(pid)/'assets'/aid).exists() for aid in ids) and r.recycle.check(pid)['allowed']


def test_waveform_and_prepared_zip_are_invalidated_but_distinct_assets_remain(runtime):
    r=runtime;pid=r.projects.create('缓存清理')['id'];_,sound=registered(r,pid,'audio',wav());_,picture=registered(r,pid,'image',png())
    r.waveforms.read(pid,sound['id']);assert list(r.waveforms.cache.glob('*.json'))
    prepared=r.archives.prepare(pid,{'contractVersion':1,'assetIds':[sound['id'],picture['id']]})
    assert r.commands.submit(command(r,pid,[sound['id']]))['outcome']=='applied'
    assert not list(r.waveforms.cache.glob('*.json'))
    with pytest.raises(ContractError,match='NOT_FOUND'):r.archives.open(pid,prepared['downloadToken'])
    with pytest.raises(ContractError,match='ASSET_DELETED'):r.waveforms.read(pid,sound['id'])
    assert b''.join(r.assets.open_content(pid,picture['id']).chunks())==png()


def test_active_zip_stream_reservation_blocks_until_closed(runtime):
    r=runtime;pid,node,asset=setup(r)
    prepared=r.archives.prepare(pid,{'contractVersion':1,'assetIds':[asset['id']]})
    stream=r.archives.open(pid,prepared['downloadToken'])
    try:
        impact=query(r,pid,'assets.delete_preview',assetIds=[asset['id']])['impact']
        assert not impact['allowed'] and any(reason['code']=='ASSET_READ_ACTIVE' for reason in impact['items'][0]['reasons'])
    finally:stream.close()
    stream.close()
    assert r.commands.submit(command(r,pid,[asset['id']]))['outcome']=='applied'


def test_completed_cross_project_copy_is_independent_and_cannot_copy_deleted_source(runtime):
    r=runtime;pid,node,asset=setup(r);target=r.projects.create('独立副本')['id']
    copy=addition(target,[asset]);copy['payload']['sourceProjectId']=pid
    out=r.commands.submit(copy);assert out['outcome']=='applied'
    copied=out['location']['items'][0]['assetId'];before=r.projects.read(target)
    assert r.commands.submit(command(r,pid,[asset['id']]))['outcome']=='applied'
    assert b''.join(r.assets.open_content(target,copied).chunks())==b'original'
    assert r.projects.read(target)==before
    copy['operationId']=str(uuid4());failed=r.commands.submit(copy)
    assert failed['outcome']=='rejected' and failed['error']['code']=='ASSET_BATCH_INVALID'
    assert failed['error']['violations'][0]['code']=='ASSET_DELETED'
    assert r.projects.read(target)==before


def test_old_collection_manifest_extends_on_first_deletion_without_rewriting_assets(runtime):
    from opendirector_backend.infrastructure.project_store import table
    r=runtime;pid,node,asset=setup(r);session=r.projects.open(pid)
    # A pre-extension v4 project has neither the collection nor its table.
    session.connection.execute(f'DROP TABLE {table("assetDeletions")}')
    session.connection.execute("DELETE FROM collection_manifest WHERE name='assetDeletions'")
    r.projects.close(pid)
    assert r.projects.read(pid)['assetDeletions']==[]
    assert r.commands.submit(command(r,pid,[asset['id']]))['outcome']=='applied'
    r.projects.close(pid)
    assert len(r.projects.read(pid)['assetDeletions'])==1 and r.projects.read(pid)['assets']==[asset]


def test_unknown_deletion_file_is_preserved_and_blocks_project_recycle(runtime):
    r=runtime;pid,node,asset=setup(r);path=r.assets.layout(pid)['deletions']/'interrupted.writing'
    path.write_bytes(b'unknown ownership')
    report=r.assets.recover(pid,r.commands,resume=True)
    assert any(item['code']=='UNTRACKED_DELETION_FILE' for item in report['items'])
    assert path.read_bytes()==b'unknown ownership' and not r.recycle.check(pid)['allowed']


@pytest.mark.parametrize('phase',['manifest','committed','first-file'])
def test_real_process_exit_resumes_deletion_without_dropping_history(runtime,phase):
    r=runtime;pid,node,asset=setup(r);_,picture=registered(r,pid,'image',png());cmd=command(r,pid,[asset['id'],picture['id']])
    before=r.projects.read(pid);r.projects.close_all()
    script=r'''
import json,os,sys
from opendirector_local.bootstrap import create_runtime
r=create_runtime();cmd=json.loads(sys.argv[1]);phase=sys.argv[2]
if phase=='manifest':
 original=r.assets.files.write_once
 def stop(path,data):
  original(path,data)
  if path.parent.name=='asset-deletions' and path.suffix=='.json':os._exit(81)
 r.assets.files.write_once=stop
elif phase=='committed':r.commands._after_commit=lambda *_:os._exit(81)
else:
 original=r.assets.files.remove
 def stop(path):
  original(path)
  if path.parent.name=='assets':os._exit(81)
 r.assets.files.remove=stop
r.commands.submit(cmd)
'''
    result=subprocess.run([sys.executable,'-c',script,json.dumps(cmd),phase],capture_output=True,timeout=30)
    assert result.returncode==81,(result.stdout,result.stderr)
    report=r.assets.recover(pid,r.commands,resume=True)
    assert not any(item['status']=='issue' for item in report['items']),report
    after=r.projects.read(pid);assert after['nodes']==before['nodes'] and after['resultVersions']==before['resultVersions']
    assert len(after['assetDeletions'])==2 and r.commands.submit(cmd)['outcome']=='applied'
