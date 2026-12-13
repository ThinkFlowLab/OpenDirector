from copy import deepcopy
from uuid import uuid4

import pytest
from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime


@pytest.fixture
def runtime():
    r=create_runtime();yield r;r.processes.shutdown();r.projects.close_all()


def command(r,pid,key,payload,versions=()):
    return r.commands.submit({'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':key,'payload':payload,'expectedVersions':list(versions)})
def query(r,pid,key='asset.list',**payload):
    return r.queries.execute({'contractVersion':1,'projectId':pid,'query':key,'payload':payload})
def node(r,pid,nid):return next(n for n in r.projects.read(pid)['nodes'] if n['id']==nid)
def version(n):return {'objectType':'node','id':n['id'],'revision':n['revision']}
def created(r,pid,title='alpha'):
    out=command(r,pid,'node.create',{'kind':'text','title':title,'position':{'x':0,'y':0}});return out['location']['nodeId']
def saved(r,pid,nid,text):
    n=node(r,pid,nid)
    out=command(r,pid,'node.save_text',{'nodeId':nid,'text':text,'format':'plain','baseResultVersionId':n['currentResultVersionId'],
        'baseSelectionRevision':n['selectionRevision'],'importToken':None},[version(n)])
    assert out['outcome']=='applied',out
    result=next(x for x in r.projects.read(pid)['resultVersions'] if x['id']==out['location']['resultVersionId'])
    return result['asset']['assetId']


def test_asset_discovery_origin_history_hidden_deleted_missing_and_closed_project(runtime):
    r=runtime;pid=r.projects.create('assets')['id'];nid=created(r,pid)
    a1=saved(r,pid,nid,'first');a2=saved(r,pid,nid,'second');before=r.projects.read(pid)
    listing=query(r,pid);assert listing['total']==2
    first=query(r,pid,'asset.get',assetId=a1)['entry'];second=query(r,pid,'asset.get',assetId=a2)['entry']
    assert (first['currentUseCount'],first['resultVersionCount'])==(0,1)
    assert (second['currentUseCount'],second['resultVersionCount'])==(1,1)
    assert query(r,pid,'asset.usages',assetId=a2)['total']==2
    assert r.projects.read(pid)==before
    command(r,pid,'node.rename',{'nodeId':nid,'title':'renamed'},[version(node(r,pid,nid))])
    assert query(r,pid,search='RENAMED')['total']==2 and query(r,pid,kind='image')['total']==0
    command(r,pid,'node.set_visibility',{'nodeId':nid,'visible':False},[version(node(r,pid,nid))])
    origin=query(r,pid,'asset.get',assetId=a1)['entry']['origin']
    assert origin=={'nodeId':nid,'titleAtCreation':'alpha','currentTitle':'renamed','state':'hidden'}
    impact=r.queries.execute({'contractVersion':1,'projectId':pid,'query':'nodes.delete_preview','payload':{'nodeIds':[nid]}})['impact']
    assert command(r,pid,'nodes.delete',{'nodeIds':[nid],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])['outcome']=='applied'
    before=r.projects.read(pid);r.projects.close_all()
    (r.projects.store.directory(pid)/'assets'/a1).unlink()
    assert query(r,pid)['total']==2 and r.projects.open_ids()==[]
    entry=query(r,pid,'asset.get',assetId=a1)['entry']
    assert entry['origin']['state']=='deleted' and entry['origin']['currentTitle'] is None
    uses=query(r,pid,'asset.usages',assetId=a1)
    assert uses['total']==1 and uses['items'][0]['nodeState']=='deleted'
    assert uses['items'][0]['type']=='result_version' and 'canDelete' not in uses
    assert r.projects.read(pid)==before and entry['asset']==first['asset']


def test_asset_pages_are_stable_scoped_and_reject_changed_snapshots(runtime):
    r=runtime;pid=r.projects.create('pages')['id'];nid=created(r,pid)
    ids={saved(r,pid,nid,f'version {i}') for i in range(3)}
    first=query(r,pid,limit=1);seen={first['items'][0]['asset']['id']}
    after=first['nextAfter']
    while after:
        result=query(r,pid,limit=1,after=after,changeCursor=first['changeCursor'])
        seen.update(row['asset']['id'] for row in result['items']);after=result['nextAfter']
    assert seen==ids
    with pytest.raises(ContractError,match='INVALID_ARGUMENT'):query(r,pid,after=first['nextAfter'])
    with pytest.raises(ContractError,match='INVALID_ARGUMENT'):query(r,pid,kind='text',after=first['nextAfter'],changeCursor=first['changeCursor'])
    with pytest.raises(ContractError,match='INVALID_ARGUMENT'):query(r,pid,after='not a cursor',changeCursor=first['changeCursor'])
    saved(r,pid,nid,'new')
    with pytest.raises(ContractError,match='SNAPSHOT_CHANGED'):query(r,pid,after=first['nextAfter'],changeCursor=first['changeCursor'])


def test_shared_asset_reports_each_use_without_transferring_origin(runtime):
    r=runtime;pid=r.projects.create('shared')['id'];origin=created(r,pid);aid=saved(r,pid,origin,'shared')
    other=created(r,pid,'other');state=r.projects.read(pid);result=deepcopy(state['resultVersions'][0]);original=result['id']
    result.update(id=str(uuid4()),nodeId=other,kind='referenced',sourceResultVersionId=original,operationId=str(uuid4()))
    n=node(r,pid,other);changed=deepcopy(n);changed.update(revision=n['revision']+1,currentResultVersionId=result['id'],selectionRevision=1)
    with r.projects.open(pid).transaction() as tx:tx.insert('resultVersions',result);tx.update('nodes',changed,n['revision'])
    entry=query(r,pid,'asset.get',assetId=aid)['entry']
    assert entry['currentUseCount']==entry['resultVersionCount']==2 and entry['origin']['nodeId']==origin
    uses=query(r,pid,'asset.usages',assetId=aid,limit=1);assert uses['total']==4
    rows=list(uses['items']);after=uses['nextAfter']
    while after:
        value=query(r,pid,'asset.usages',assetId=aid,limit=1,after=after,changeCursor=uses['changeCursor'])
        rows+=value['items'];after=value['nextAfter']
    assert len(rows)==4 and {u['nodeId'] for u in rows}=={origin,other}
    assert query(r,pid)['total']==1


def test_asset_queries_reject_foreign_identity_and_unknown_filters(runtime):
    r=runtime;pid=r.projects.create('one')['id'];nid=created(r,pid);aid=saved(r,pid,nid,'a')
    other=r.projects.create('two')['id']
    for key in ['asset.get','asset.usages']:
        with pytest.raises(ContractError,match='ASSET_NOT_FOUND'):query(r,other,key,assetId=aid)
    for payload in [{'limit':201},{'kind':'future'},{'search':'x'*201},{'canDelete':True}]:
        with pytest.raises(ContractError,match='SCHEMA_VALIDATION_FAILED'):query(r,pid,**payload)
