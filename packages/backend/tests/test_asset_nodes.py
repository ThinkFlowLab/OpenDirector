from copy import deepcopy
from io import BytesIO
from uuid import uuid4

import pytest
from opendirector_contracts import ContractError
from opendirector_backend.kernel.commands import ReceiptUnknown
from opendirector_backend.infrastructure.project_store import SQLiteProjectTransaction
from opendirector_backend.modules.canvas.asset_nodes import AssetNodes
from opendirector_local.bootstrap import create_runtime
from .test_asset_publication import media
from .test_node_content import create,current,request,text_request,version


@pytest.fixture
def runtime():
    value=create_runtime()
    yield value
    value.processes.shutdown();value.projects.close_all()


def registered(r,pid,kind,body):
    _,node=create(r,kind,pid)
    staged=r.assets.upload(pid,kind,BytesIO(body))
    out=r.commands.submit(request(pid,'asset.register_file',{'nodeId':node['id'],'importToken':staged['importToken'],'name':kind},[version(node)]))
    assert out['outcome']=='applied',out
    asset=next(a for a in r.projects.read(pid)['assets'] if a['provenance']['originNode']['nodeId']==node['id'])
    return node,asset


def addition(pid,assets):
    return request(pid,'nodes.add_assets',{'items':[{'asset':{'assetId':a['id'],'kind':a['kind'],'fingerprint':a['fingerprint']},
        'title':a['name'],'position':{'x':index*500,'y':200}} for index,a in enumerate(assets)]})


@pytest.mark.parametrize('origin',['ui','cli','agent'])
def test_batch_preserves_assets_ownership_creates_independent_nodes_and_replays(runtime,media,origin):
    r=runtime;pid=r.projects.create('复用')['id']
    pairs=[registered(r,pid,kind,media[kind]) for kind in ['text','image','video','audio']]
    before=r.projects.read(pid);assets=[asset for _,asset in pairs]
    # Sources can be locked or hidden; reuse reads content and does not edit them.
    source=pairs[0][0]
    r.commands.submit(request(pid,'node.set_lock',{'nodeId':source['id'],'locked':True},[version(source)]))
    before=r.projects.read(pid);command=addition(pid,assets)
    out=r.commands.submit(command,origin=origin)
    assert out['outcome']=='applied',out
    assert len(out['location']['items'])==4 and out['changeCursor']==before['changeCursor']+1
    after=r.projects.read(pid)
    assert after['assets']==before['assets'] and after['generationSpecs']==before['generationSpecs']
    assert after['references']==before['references'] and after['editorDocuments']==before['editorDocuments']
    assert all(current(r,pid,n['id'])==n for n in before['nodes'])
    for item,asset in zip(out['location']['items'],assets):
        n=current(r,pid,item['nodeId']);result=next(v for v in after['resultVersions'] if v['id']==item['resultVersionId'])
        assert n['binding']=={'role':'text' if asset['kind']=='text' else 'material','generationSpecId':None}
        assert n['currentResultVersionId']==result['id'] and n['selectionRevision']==1 and not n['locked']
        assert result['kind']=='referenced' and result['asset']['assetId']==asset['id'] and result['sourceResultVersionId'] is None
        if asset['kind'] in {'image','video'}:
            assert n['presentation']['width']==pytest.approx(asset['metadata']['displaySize']['width']*.4)
            assert n['presentation']['height']==pytest.approx(asset['metadata']['displaySize']['height']*.4)
        else:assert n['presentation']['width']==n['presentation']['height']==300
        assert len([v for v in after['resultVersions'] if v['nodeId']==n['id']])==1
    assert r.commands.submit(command,origin=origin)==out and r.projects.read(pid)==after
    changed=deepcopy(command);changed['payload']['items'][0]['title']='changed'
    with pytest.raises(ContractError,match='OPERATION_ID_REUSED'):r.commands.submit(changed)
    repeated=deepcopy(command);repeated['operationId']=str(uuid4())
    assert r.commands.submit(repeated)['location']['items']!=out['location']['items']
    r.projects.close_all();assert len(r.projects.read(pid)['assets'])==4
    # Editing the new text produces its own asset, without rewriting the shared original.
    target=current(r,pid,out['location']['items'][0]['nodeId'])
    assert r.commands.submit(text_request(pid,target,'独立新正文'))['outcome']=='applied'
    original_ids={a['id'] for a in before['assets']}
    assert [a for a in r.projects.read(pid)['assets'] if a['id'] in original_ids]==before['assets']
    new=next(a for a in r.projects.read(pid)['assets'] if a['id'] not in {a['id'] for a in assets})
    assert new['provenance']['originNode']['nodeId']==target['id']


def test_history_fixed_after_rename_new_result_lock_and_source_delete(runtime):
    r=runtime;pid,n=create(r)
    first=r.commands.submit(text_request(pid,n,'old'))
    before=r.projects.read(pid);asset=before['assets'][0];command=addition(pid,[asset])
    n=current(r,pid,n['id']);r.commands.submit(text_request(pid,n,'new'))
    n=current(r,pid,n['id']);r.commands.submit(request(pid,'node.rename',{'nodeId':n['id'],'title':'new title'},[version(n)]))
    n=current(r,pid,n['id']);r.commands.submit(request(pid,'node.set_lock',{'nodeId':n['id'],'locked':True},[version(n)]))
    out=r.commands.submit(command);assert out['outcome']=='applied',out
    copied=next(v for v in r.projects.read(pid)['resultVersions'] if v['id']==out['location']['resultVersionId'])
    assert copied['sourceResultVersionId']==first['location']['resultVersionId']
    assert copied['asset']['assetId']==asset['id']
    n=current(r,pid,n['id']);r.commands.submit(request(pid,'node.set_lock',{'nodeId':n['id'],'locked':False},[version(n)]))
    impact=r.queries.execute({'contractVersion':1,'projectId':pid,'query':'nodes.delete_preview','payload':{'nodeIds':[n['id']]}})['impact']
    r.commands.submit(request(pid,'nodes.delete',{'nodeIds':[n['id']],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions']))
    command['operationId']=str(uuid4());out=r.commands.submit(command)
    assert out['outcome']=='applied'
    assert b''.join(r.assets.open_content(pid,asset['id']).chunks())==b'old'


@pytest.mark.parametrize('failure',['missing','corrupt','foreign','fingerprint','kind','duplicate','blank-title'])
def test_invalid_item_rejects_whole_batch_with_index_and_durable_receipt(runtime,media,failure):
    r=runtime;pid=r.projects.create('拒绝')['id']
    pairs=[registered(r,pid,'text',media['text']),registered(r,pid,'image',media['image'])]
    assets=[a for _,a in pairs];command=addition(pid,assets)
    if failure=='missing':(r.projects.store.directory(pid)/'assets'/assets[1]['id']).unlink()
    elif failure=='corrupt':(r.projects.store.directory(pid)/'assets'/assets[1]['id']).write_bytes(b'broken')
    elif failure=='foreign':
        other=r.projects.create('外部')['id'];_,asset=registered(r,other,'text',b'foreign')
        command['payload']['items'][1]['asset']={'assetId':asset['id'],'kind':asset['kind'],'fingerprint':asset['fingerprint']}
    elif failure=='fingerprint':command['payload']['items'][1]['asset']['fingerprint']='sha256:'+'0'*64
    elif failure=='kind':command['payload']['items'][1]['asset']['kind']='text'
    elif failure=='duplicate':command['payload']['items'][1]['asset']=deepcopy(command['payload']['items'][0]['asset'])
    else:command['payload']['items'][1]['title']='  '
    before=r.projects.read(pid);out=r.commands.submit(command)
    assert out['outcome']=='rejected' and out['error']['code']=='ASSET_BATCH_INVALID'
    assert out['changes']==[] and out['location'] is None and r.projects.read(pid)==before
    assert out['error']['violations'][0]['path']=='/payload/items/1'
    assert r.commands.submit(command)==out


def test_transaction_failure_rolls_back_all_items_and_original_retry_succeeds(runtime,media,monkeypatch):
    r=runtime;pid=r.projects.create('事务')['id']
    assets=[registered(r,pid,kind,media[kind])[1] for kind in ['text','image']]
    before=r.projects.read(pid);command=addition(pid,assets);insert=SQLiteProjectTransaction.insert;seen=[]
    def fail(tx,collection,value):
        if collection=='nodes':
            seen.append(value['id'])
            if len(seen)==2:raise OSError('injected write failure')
        return insert(tx,collection,value)
    with monkeypatch.context() as patch:
        patch.setattr(SQLiteProjectTransaction,'insert',fail)
        with pytest.raises(ReceiptUnknown):r.commands.submit(command)
    assert r.projects.read(pid)==before
    out=r.commands.submit(command);assert out['outcome']=='applied' and len(out['location']['items'])==2
    assert r.commands.submit(command)==out


def test_limits_and_capability_are_explicit(runtime,media):
    r=runtime;pid=r.projects.create('限制')['id'];asset=registered(r,pid,'text',media['text'])[1]
    command=addition(pid,[asset]);service=AssetNodes(r.projects,r.assets,r.nodes,max_bytes=1)
    with pytest.raises(ContractError,match='ASSET_BATCH_INVALID'):service.prepare(command,'unused')
    assert next(c for c in r.capabilities.describe()['capabilities'] if c['key']=='nodes.add_assets')['availability']['available']
    for items in [[],command['payload']['items']*201]:
        command['operationId']=str(uuid4());command['payload']['items']=items
        with pytest.raises(ContractError,match='SCHEMA_VALIDATION_FAILED'):r.commands.submit(command)


def test_registered_empty_text_is_available_content_not_a_missing_file(runtime):
    r=runtime;pid=r.projects.create('空文本')['id'];source,asset=registered(r,pid,'text',b'')
    out=r.commands.submit(addition(pid,[asset]));assert out['outcome']=='applied',out
    copied=current(r,pid,out['location']['nodeId'])
    assert copied['currentResultVersionId'] and copied['binding']['role']=='text'
    assert b''.join(r.assets.open_content(pid,asset['id']).chunks())==b''
    before=r.projects.read(pid)
    assert r.commands.submit(text_request(pid,copied,''))['changes']==[]
    assert r.projects.read(pid)==before
