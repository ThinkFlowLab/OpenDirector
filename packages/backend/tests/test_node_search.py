from uuid import uuid4
import pytest
from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime

@pytest.fixture
def runtime():
    r=create_runtime();yield r;r.processes.shutdown();r.projects.close_all()

def command(r,pid,key,payload,versions=()):
    return r.commands.submit({'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':key,'payload':payload,'expectedVersions':list(versions)})
def query(r,pid,**payload):return r.queries.execute({'contractVersion':1,'projectId':pid,'query':'node.search','payload':payload})
def node(r,pid,nid):return next(n for n in r.projects.read(pid)['nodes'] if n['id']==nid)
def version(n):return {'objectType':'node','id':n['id'],'revision':n['revision']}
def created(r,pid,title='Alpha',kind='text'):
    return command(r,pid,'node.create',{'kind':kind,'title':title,'position':{'x':0,'y':0}})['location']['nodeId']
def save(r,pid,nid,text):
    n=node(r,pid,nid);out=command(r,pid,'node.save_text',{'nodeId':nid,'text':text,'format':'plain',
        'baseResultVersionId':n['currentResultVersionId'],'baseSelectionRevision':n['selectionRevision'],'importToken':None},[version(n)])
    assert out['outcome']=='applied';return out['location']['resultVersionId']

def test_search_visible_nodes_counts_and_current_content_only_without_writes(runtime):
    r=runtime;pid=r.projects.create('search')['id'];nid=created(r,pid);image=created(r,pid,'Alpha Image','image');empty=created(r,pid,'Other','audio')
    first=save(r,pid,nid,'old');second=save(r,pid,nid,'current')
    before=r.projects.read(pid);out=query(r,pid,search=' ALPHA ',kind='text')
    assert out['total']==1 and out['counts']=={'text':1,'image':1}
    assert out['items'][0]['node']['currentResultVersionId']==second
    current=next(a for a in before['assets'] if a['id']==next(v for v in before['resultVersions'] if v['id']==second)['asset']['assetId'])
    assert out['items'][0]['asset']==current and len(out['items'])==1
    assert query(r,pid,search='old')['total']==0  # Not body or historic content search.
    assert query(r,pid,kind='image')['items'][0]['asset'] is None
    assert query(r,pid,kind='test.director')['total']==0  # Open extensible kind identifier, not a six-kind enum.
    assert r.projects.read(pid)==before
    n=node(r,pid,nid);command(r,pid,'node.select_result',{'nodeId':nid,'resultVersionId':first},[version(n)])
    assert query(r,pid,kind='text')['items'][0]['asset']['id']!=current['id']
    command(r,pid,'node.set_visibility',{'nodeId':image,'visible':False},[version(node(r,pid,image))])
    assert query(r,pid)['counts']=={'text':1,'audio':1}
    impact=r.queries.execute({'contractVersion':1,'projectId':pid,'query':'nodes.delete_preview','payload':{'nodeIds':[nid]}})['impact']
    command(r,pid,'nodes.delete',{'nodeIds':[nid],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])
    before=r.projects.read(pid);r.projects.close_all();out=query(r,pid)
    assert out['total']==1 and out['items'][0]['node']['id']==empty and r.projects.open_ids()==[] and r.projects.read(pid)==before


def test_search_pagination_is_stable_scoped_and_observation_checked(runtime):
    r=runtime;pid=r.projects.create('pages')['id'];ids={created(r,pid,f'Node {i}') for i in range(4)}
    first=query(r,pid,limit=1);seen={first['items'][0]['node']['id']};after=first['nextAfter']
    while after:
        out=query(r,pid,limit=1,after=after,changeCursor=first['changeCursor']);assert seen.isdisjoint(x['node']['id'] for x in out['items'])
        seen.update(x['node']['id'] for x in out['items']);after=out['nextAfter']
    assert seen==ids
    for payload in [{'after':first['nextAfter']},{'after':'bad','changeCursor':first['changeCursor']},
            {'after':first['nextAfter'],'changeCursor':first['changeCursor'],'search':'Node'},
            {'after':first['nextAfter'],'changeCursor':first['changeCursor'],'kind':'text'}]:
        with pytest.raises(ContractError,match='INVALID_ARGUMENT'):query(r,pid,**payload)
    nid=next(iter(ids));command(r,pid,'node.rename',{'nodeId':nid,'title':'Renamed'},[version(node(r,pid,nid))])
    with pytest.raises(ContractError,match='SNAPSHOT_CHANGED'):query(r,pid,after=first['nextAfter'],changeCursor=first['changeCursor'])
    for payload in [{'limit':201},{'search':'x'*201},{'kind':'Invalid Kind'},{'includeHidden':True}]:
        with pytest.raises(ContractError,match='SCHEMA_VALIDATION_FAILED'):query(r,pid,**payload)
    assert query(r,pid,search='renamed')['total']==1


def test_missing_file_does_not_hide_a_searchable_current_node(runtime):
    r=runtime;pid=r.projects.create('missing')['id'];nid=created(r,pid);save(r,pid,nid,'registered')
    before=r.projects.read(pid);asset=query(r,pid)['items'][0]['asset'];(r.projects.store.directory(pid)/asset['storageKey']).unlink()
    assert query(r,pid)['items'][0]['asset']==asset and r.projects.read(pid)==before
