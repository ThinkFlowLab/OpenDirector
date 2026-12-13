from copy import deepcopy
from io import BytesIO
import json
import subprocess
import sys
from uuid import uuid4

import pytest

from opendirector_contracts import ContractError
from opendirector_backend.kernel.commands import ReceiptUnknown
from opendirector_backend.infrastructure.project_store import SQLiteProjectTransaction
from opendirector_local.bootstrap import create_runtime
from .test_asset_publication import media,png
from .test_asset_nodes import registered,addition
from .test_node_content import create,current,request,text_request,version


@pytest.fixture
def runtime():
    r=create_runtime();yield r;r.processes.shutdown();r.projects.close_all()


def copied(r,kinds=('image','text'),bodies=None):
    source=r.projects.create('来源工程')['id'];target=r.projects.create('目标工程')['id']
    assets=[registered(r,source,kind,(bodies or {'image':png(),'text':b'original'})[kind])[1] for kind in kinds]
    command=addition(target,assets);command['payload']['sourceProjectId']=source
    for item in command['payload']['items']:item.pop('title')
    return source,target,assets,command


def trash(r,pid):
    project=r.projects.read(pid)['project']
    out=r.commands.submit(request(pid,'project.trash',{},[version(project,'project')]))
    assert out['outcome']=='applied',out
    return out


def manifest(r,pid,command):
    path=r.assets.layout(pid)['copies']/(command['operationId']+'.json')
    return path,json.loads(path.read_text())


def test_unknown_copy_files_are_reported_preserved_and_block_recycling(runtime):
    r=runtime;pid=r.projects.create('待检查复制')['id'];layout=r.assets.layout(pid)
    stray=layout['copies']/'interrupted.writing';stray.write_bytes(b'unowned')
    report=r.assets.recover(pid,r.commands,resume=True)
    assert any(item['code']=='UNTRACKED_COPY_FILE' for item in report['items'])
    assert stray.read_bytes()==b'unowned' and not r.recycle.check(pid)['allowed']


def test_version_rejection_cleans_published_owned_files_without_formal_changes(runtime):
    r=runtime;source,target,assets,command=copied(r)
    before=r.projects.read(target)
    command['expectedVersions']=[{'objectType':'project','id':target,'revision':999}]
    out=r.commands.submit(command)
    assert out['outcome']=='rejected' and out['error']['code']=='VERSION_CONFLICT'
    assert r.projects.read(target)==before and not list(r.assets.layout(target)['assets'].iterdir())
    assert not list(r.assets.layout(target)['copies'].glob('*.json'))
    assert r.recycle.check(target)['allowed'] and r.commands.submit(command)==out


def test_tampered_copy_manifest_is_reported_without_adopting_or_removing_files(runtime,monkeypatch):
    r=runtime;source,target,assets,command=copied(r)
    with monkeypatch.context() as patch:
        patch.setattr(r.assets.files,'publish',lambda *_:(_ for _ in ()).throw(OSError('stop publication')))
        with pytest.raises(ReceiptUnknown):r.commands.submit(command)
    path,plan=manifest(r,target,command)
    plan['entries'][0]['source']['fingerprint']='sha256:'+'0'*64
    path.write_text(json.dumps(plan));original=path.read_bytes()
    report=r.assets.recover(target,r.commands,resume=True)
    assert any(item['code']=='INVALID_PUBLICATION' for item in report['items'])
    assert path.read_bytes()==original and len(list(path.parent.glob('*.part')))==2
    assert r.projects.read(target)['assets']==r.projects.read(target)['nodes']==[]


@pytest.mark.parametrize('origin',['ui','cli','agent'])
def test_real_cross_project_batch_is_independent_owned_and_traced(runtime,media,origin):
    r=runtime;source,target,assets,command=copied(r,['text','image','video','audio'],media)
    before=r.projects.read(source);r.projects.close(source)
    out=r.commands.submit(command,origin=origin);assert out['outcome']=='applied',out
    assert source not in r.projects.open_ids() and r.projects.read(source)==before
    state=r.projects.read(target)
    assert len(state['nodes'])==len(state['assets'])==len(state['resultVersions'])==len(state['adoptionRecords'])==4
    assert state['generationSpecs']==state['references']==state['jobs']==state['inputSnapshots']==[]
    for original,item,label in zip(assets,out['location']['items'],['文本','图片','视频','音频']):
        node=current(r,target,item['nodeId']);asset=next(a for a in state['assets'] if a['id']==item['assetId'])
        assert node['title']==label+' 1' and node['binding']['role']==('text' if asset['kind']=='text' else 'material')
        assert item['sourceAssetId']==original['id'] and item['sourceProjectId']==source and item['assetId']!=original['id']
        provenance=asset['provenance'];trace=provenance['importSource']
        assert provenance['sourceKind']=='imported' and provenance['originNode']['nodeId']==node['id']
        assert provenance['sourceAssets']==[] and provenance['jobId'] is None and provenance['inputSnapshotId'] is None
        assert trace['projectId']==source and trace['projectName']=='来源工程' and trace['assetId']==original['id']
        assert trace['originNode']==original['provenance']['originNode'] and trace['fingerprint']==asset['fingerprint']==original['fingerprint']
        assert asset['name']==original['name'] and asset['metadata']==original['metadata']
        assert not (r.projects.store.directory(source)/'assets'/original['id']).samefile(r.projects.store.directory(target)/'assets'/asset['id'])
        assert b''.join(r.assets.open_content(target,asset['id']).chunks())==media[asset['kind']]
    assert not list(r.assets.layout(target)['copies'].glob('*.json'))
    saved=r.projects.read(target);assert r.commands.submit(command)==out and r.projects.read(target)==saved
    # Corruption of source bytes cannot propagate into the copied target file.
    (r.projects.store.directory(source)/'assets'/assets[0]['id']).write_bytes(b'changed')
    assert b''.join(r.assets.open_content(target,out['location']['items'][0]['assetId']).chunks())==media['text']
    trash(r,source);r.projects.close(target)
    assert r.projects.read(target)==saved and r.commands.submit(command)==out
    for asset in saved['assets']:assert b''.join(r.assets.open_content(target,asset['id']).chunks())==media[asset['kind']]
    target_node=current(r,target,out['location']['items'][0]['nodeId'])
    assert r.commands.submit(text_request(target,target_node,'independent edit'))['outcome']=='applied'


def test_selected_history_empty_text_deleted_origin_and_imported_source(runtime):
    r=runtime;source,n=create(r);target=r.projects.create('复用历史')['id']
    first=r.commands.submit(text_request(source,n,'old'));asset=r.projects.read(source)['assets'][0]
    r.commands.submit(text_request(source,current(r,source,n['id']),'new'))
    impact=r.queries.execute({'contractVersion':1,'projectId':source,'query':'nodes.delete_preview','payload':{'nodeIds':[n['id']]}})['impact']
    r.commands.submit(request(source,'nodes.delete',{'nodeIds':[n['id']],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions']))
    _,empty=registered(r,source,'text',b'')
    command=addition(target,[asset,empty]);command['payload']['sourceProjectId']=source
    out=r.commands.submit(command);assert out['outcome']=='applied',out
    for item,body in zip(out['location']['items'],[b'old',b'']):
        assert b''.join(r.assets.open_content(target,item['assetId']).chunks())==body
        result=next(v for v in r.projects.read(target)['resultVersions'] if v['id']==item['resultVersionId'])
        assert result['sourceResultVersionId'] is None
    third=r.projects.create('再次导入')['id'];already=r.projects.read(target)['assets']
    again=addition(third,already);again['payload']['sourceProjectId']=target
    next_receipt=r.commands.submit(again);assert next_receipt['outcome']=='applied'
    assert all(a['provenance']['importSource']['projectId']==target and a['provenance']['importSource']['sourceKind']=='imported' for a in r.projects.read(third)['assets'])


@pytest.mark.parametrize('failure',['missing','corrupt','wrong-fingerprint','wrong-source'])
def test_invalid_source_rejects_entire_batch_before_copying(runtime,failure):
    r=runtime;source,target,assets,command=copied(r)
    if failure=='missing':(r.projects.store.directory(source)/'assets'/assets[1]['id']).unlink()
    elif failure=='corrupt':(r.projects.store.directory(source)/'assets'/assets[1]['id']).write_bytes(b'bad')
    elif failure=='wrong-fingerprint':command['payload']['items'][1]['asset']['fingerprint']='sha256:'+'0'*64
    else:command['payload']['sourceProjectId']=r.projects.create('错误来源')['id']
    before=r.projects.read(target);out=r.commands.submit(command)
    assert out['outcome']=='rejected' and out['error']['code']=='ASSET_BATCH_INVALID' and out['changes']==[]
    assert r.projects.read(target)==before and not list(r.assets.layout(target)['copies'].glob('*.json'))
    assert not list(r.assets.layout(target)['assets'].iterdir())
    assert r.commands.submit(command)==out


@pytest.mark.parametrize('phase',['copy','publish','database'])
def test_interruption_keeps_stable_asset_ids_and_recovery_is_atomic(runtime,monkeypatch,phase):
    r=runtime;source,target,assets,command=copied(r)
    before=r.projects.read(target);calls=[]
    with monkeypatch.context() as patch:
        if phase=='copy':
            original=r.assets.files.create
            def fail(path):
                if path.suffix=='.part' and path.parent.name=='asset-copies':
                    calls.append(path)
                    if len(calls)==2:raise OSError('injected copy failure')
                return original(path)
            patch.setattr(r.assets.files,'create',fail)
        elif phase=='publish':
            original=r.assets.files.publish
            def fail(src,dst):
                calls.append(dst)
                if len(calls)==2:raise OSError('injected publish failure')
                return original(src,dst)
            patch.setattr(r.assets.files,'publish',fail)
        else:
            original=SQLiteProjectTransaction.insert
            def fail(tx,collection,value):
                if collection=='nodes':
                    calls.append(value['id'])
                    if len(calls)==2:raise OSError('injected database failure')
                return original(tx,collection,value)
            patch.setattr(SQLiteProjectTransaction,'insert',fail)
        with pytest.raises(ReceiptUnknown):r.commands.submit(command)
    assert r.projects.read(target)==before
    path,plan=manifest(r,target,command);ids=[e['targetAssetId'] for e in plan['entries']]
    assert not r.recycle.check(target)['allowed']
    changed=deepcopy(command);changed['payload']['items'][0]['title']='different'
    with pytest.raises(ContractError,match='OPERATION_ID_REUSED'):r.commands.submit(changed)
    assert json.loads(path.read_text())==plan
    if phase!='copy':trash(r,source)  # Once every file is staged, no source read is needed.
    r.projects.close(target)
    report=r.assets.recover(target,r.commands,resume=True)
    assert not any(item['status']=='issue' for item in report['items']),report
    out=r.commands.submit(command);assert out['outcome']=='applied',out
    assert [item['assetId'] for item in out['location']['items']]==ids
    assert not path.exists() and r.recycle.check(target)['allowed']
    saved=r.projects.read(target);assert r.commands.submit(command)==out and r.projects.read(target)==saved


def test_cleanup_failure_replays_committed_receipt_without_source(runtime,monkeypatch):
    r=runtime;source,target,assets,command=copied(r)
    original=r.assets.files.remove
    with monkeypatch.context() as patch:
        def fail(path):
            if path.parent.name=='asset-copies' and path.suffix=='.json':raise OSError('injected cleanup failure')
            return original(path)
        patch.setattr(r.assets.files,'remove',fail)
        out=r.commands.submit(command)
    assert out['outcome']=='applied';path,plan=manifest(r,target,command)
    trash(r,source);saved=r.projects.read(target)
    assert r.commands.submit(command)==out and not path.exists() and r.projects.read(target)==saved


def test_source_disappears_before_copy_complete_rejects_without_partial_nodes(runtime,monkeypatch):
    r=runtime;source,target,assets,command=copied(r)
    original=r.assets.files.create;calls=[]
    with monkeypatch.context() as patch:
        def fail(path):
            if path.suffix=='.part' and path.parent.name=='asset-copies':
                calls.append(path)
                if len(calls)==2:raise OSError('incomplete copy')
            return original(path)
        patch.setattr(r.assets.files,'create',fail)
        with pytest.raises(ReceiptUnknown):r.commands.submit(command)
    trash(r,source);out=r.commands.submit(command)
    assert out['outcome']=='rejected' and not r.projects.read(target)['nodes']
    assert not list(r.assets.layout(target)['copies'].glob('*.json'))
    assert not list(r.assets.layout(target)['assets'].iterdir())


def test_unknown_manifest_and_unmanaged_destination_are_never_overwritten(runtime,monkeypatch):
    r=runtime;source,target,assets,command=copied(r,('image',))
    original=r.assets.files.publish;collisions=[]
    with monkeypatch.context() as patch:
        def fail(src,dst):
            dst.write_bytes(b'unmanaged');collisions.append(dst);raise FileExistsError('collision')
        patch.setattr(r.assets.files,'publish',fail)
        with pytest.raises(ReceiptUnknown):r.commands.submit(command)
    out=r.commands.submit(command)
    assert out['outcome']=='rejected' and collisions[0].read_bytes()==b'unmanaged'
    assert not r.projects.read(target)['nodes'] and not r.projects.read(target)['assets']


@pytest.mark.parametrize('phase',['manifest','copied','published','committed'])
def test_real_process_exit_recovers_the_original_cross_project_operation(runtime,phase):
    r=runtime;source,target,assets,command=copied(r)
    r.projects.close_all()
    code='''
import json,os,sys
from opendirector_local.bootstrap import create_runtime
r=create_runtime();request=json.loads(sys.argv[1]);phase=sys.argv[2]
write=r.assets.files.write_once;publish=r.assets.files.publish;after=r.commands._after_commit
def mark(path,data):
    write(path,data)
    if path.parent.name=='asset-copies' and ((phase=='manifest' and path.suffix=='.json') or (phase=='copied' and path.suffix=='.ready')):os._exit(81)
def put(src,dst):
    publish(src,dst)
    if phase=='published':os._exit(81)
def done(definition,command,receipt):
    if phase=='committed' and command['command']=='nodes.add_assets' and receipt['outcome']=='applied':os._exit(81)
    after(definition,command,receipt)
r.assets.files.write_once=mark;r.assets.files.publish=put;r.commands._after_commit=done
r.commands.submit(request)
'''
    result=subprocess.run([sys.executable,'-c',code,json.dumps(command),phase],capture_output=True,timeout=30)
    assert result.returncode==81,result.stderr
    if phase!='manifest':trash(r,source)
    report=r.assets.recover(target,r.commands,resume=True)
    assert not any(item['status']=='issue' for item in report['items']),report
    out=r.commands.submit(command);assert out['outcome']=='applied' and len(out['location']['items'])==2
    assert r.commands.submit(command)==out and len(r.projects.read(target)['nodes'])==2
