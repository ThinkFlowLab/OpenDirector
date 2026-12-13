from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from uuid import uuid4

import pytest

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import data_directory,loads
from opendirector_local.bootstrap import create_runtime


def request(project,command,payload,versions=()):
    return {'contractVersion':1,'projectId':project,'operationId':str(uuid4()),'command':command,
            'expectedVersions':list(versions),'payload':payload}


def version(record,kind='node'):
    return {'objectType':kind,'id':record['id'],'revision':record['revision']}


@pytest.fixture
def runtime():
    value=create_runtime()
    yield value
    value.projects.close_all()


def create_project(runtime):
    return runtime.commands.submit(request(None,'project.create',{'name':'节点测试'}))['projectId']


def create_node(runtime,identity,kind='image',origin='ui',position=None):
    command=request(identity,'node.create',{'kind':kind,'title':kind,'position':position or {'x':10,'y':20}})
    receipt=runtime.commands.submit(command,origin=origin)
    assert receipt['outcome']=='applied',receipt
    node=next(n for n in runtime.projects.read(identity)['nodes'] if n['id']==receipt['location']['nodeId'])
    return node,command,receipt


def query(runtime,identity,name,payload):
    return runtime.queries.execute({'contractVersion':1,'projectId':identity,'query':name,'payload':payload})


def seed_fixture(runtime):
    state=loads((data_directory('examples')/'complete-project.example.json').read_bytes())
    runtime.projects.store.create(state['project'])
    with runtime.projects.open(state['project']['id']).transaction() as tx:
        for definition in runtime.projects.store.registry.definitions():
            for record in state[definition['collection']]:tx.insert(definition['collection'],record)
    return state,state['project']['id']


@pytest.mark.parametrize('origin',['ui','agent','cli'])
def test_four_types_create_replay_query_and_reopen(runtime,origin):
    identity=create_project(runtime)
    for kind in ['text','image','video','audio']:
        node,command,receipt=create_node(runtime,identity,kind,origin)
        assert node['schemaVersion']==2 and node['binding']=={
            'role':'text' if kind=='text' else 'empty','generationSpecId':None}
        assert node['currentResultVersionId'] is None and node['selectionRevision']==node['runEpoch']==0
        assert runtime.commands.submit(command,origin='cli')==receipt
        assert query(runtime,identity,'node.get',{'nodeId':node['id']})['node']==node
        assert query(runtime,identity,'node.results',{'nodeId':node['id']})['results']==[]
    before=runtime.projects.read(identity)
    runtime.projects.close_all()
    assert runtime.projects.read(identity)==before and before['formatVersion']==2
    description=runtime.capabilities.describe()
    assert {n['definition']['kind'] for n in description['nodeTypes'] if n['availability']['available']}=={'text','image','video','audio','timeline','motion'}
    assert next(c for c in description['capabilities'] if c['key']=='generation.save')['availability']['available']


def test_locked_node_layout_nochange_and_revision_guards(runtime):
    identity=create_project(runtime);node,_,_=create_node(runtime,identity,'text')
    locked=runtime.commands.submit(request(identity,'node.set_lock',{'nodeId':node['id'],'locked':True},[version(node)]))
    assert locked['outcome']=='applied'
    node=query(runtime,identity,'node.get',{'nodeId':node['id']})['node']
    stale=runtime.commands.submit(request(identity,'node.move',{'nodeId':node['id'],'x':99,'y':88},[dict(version(node),revision=1)]))
    assert stale['error']['code']=='VERSION_CONFLICT'
    omitted=runtime.commands.submit(request(identity,'node.rename',{'nodeId':node['id'],'title':'缺少版本'}))
    assert omitted['error']['code']=='VERSION_REQUIRED'
    for name,fields in [('node.move',{'x':99,'y':88}),('node.rename',{'title':'新名称'}),
                        ('node.resize',{'width':400,'height':250}),('node.set_visibility',{'visible':False})]:
        result=runtime.commands.submit(request(identity,name,{'nodeId':node['id'],**fields},[version(node)]))
        assert result['outcome']=='applied'
        node=query(runtime,identity,'node.get',{'nodeId':node['id']})['node']
        nochange=runtime.commands.submit(request(identity,name,{'nodeId':node['id'],**fields},[version(node)]))
        assert nochange['changes']==[] and nochange['changeCursor']==result['changeCursor']
    assert node['locked'] and node['selectionRevision']==0
    preview=query(runtime,identity,'nodes.delete_preview',{'nodeIds':[node['id']]})['impact']
    assert not preview['canDelete']
    deleted=runtime.commands.submit(request(identity,'nodes.delete',{'nodeIds':[node['id']],
        'impactFingerprint':preview['impactFingerprint']},preview['expectedVersions']))
    assert deleted['error']['code']=='NODE_LOCKED'


def test_same_revision_concurrent_changes_conflict_and_same_operation_replays(runtime):
    identity=create_project(runtime);node,_,_=create_node(runtime,identity)
    commands=[request(identity,'node.move',{'nodeId':node['id'],'x':x,'y':0},[version(node)]) for x in [11,22]]
    with ThreadPoolExecutor(2) as pool:receipts=list(pool.map(runtime.commands.submit,commands))
    assert sorted(r['outcome'] for r in receipts)==['applied','rejected']
    assert next(r for r in receipts if r['outcome']=='rejected')['error']['code']=='VERSION_CONFLICT'
    winner=commands[next(i for i,r in enumerate(receipts) if r['outcome']=='applied')]
    with ThreadPoolExecutor(2) as pool:replayed=list(pool.map(runtime.commands.submit,[winner,winner]))
    assert replayed[0]==replayed[1]


def test_groups_preserve_world_positions_and_do_not_delete_members(runtime):
    identity=create_project(runtime);node,_,_=create_node(runtime,identity,position={'x':100,'y':200})
    runtime.commands.submit(request(identity,'group.create',{'title':'组','position':{'x':30,'y':40},'parentGroupId':None}))
    group=runtime.projects.read(identity)['groups'][0]
    attached=runtime.commands.submit(request(identity,'node.set_group',{'nodeId':node['id'],'groupId':group['id']},
        [version(node),version(group,'group')]))
    assert attached['outcome']=='applied'
    node=query(runtime,identity,'node.get',{'nodeId':node['id']})['node']
    assert (node['presentation']['x'],node['presentation']['y'])==(70,160)
    runtime.commands.submit(request(identity,'group.move',{'groupId':group['id'],'x':50,'y':60},[version(group,'group')]))
    group=runtime.projects.read(identity)['groups'][0]
    assert query(runtime,identity,'node.get',{'nodeId':node['id']})['node']==node
    removed=runtime.commands.submit(request(identity,'group.delete',{'groupId':group['id']},[version(group,'group'),version(node)]))
    assert removed['outcome']=='applied'
    state=runtime.projects.read(identity)
    assert not state['groups'] and len(state['nodes'])==1
    assert state['nodes'][0]['presentation']['groupId'] is None
    assert (state['nodes'][0]['presentation']['x'],state['nodes'][0]['presentation']['y'])==(120,220)


def test_delete_source_cleans_current_references_and_retains_history(runtime):
    original,identity=seed_fixture(runtime)
    source=next(n for n in original['nodes'] if n['kind']=='image')
    target=next(n for n in original['nodes'] if n['kind']=='video')
    preview=query(runtime,identity,'nodes.delete_preview',{'nodeIds':[source['id']]})['impact']
    assert preview['canDelete'] and preview['retainedAssetIds'] and preview['updatedSpecIds']
    command=request(identity,'nodes.delete',{'nodeIds':[source['id']],'impactFingerprint':preview['impactFingerprint']},preview['expectedVersions'])
    receipt=runtime.commands.submit(command)
    assert receipt['outcome']=='applied',receipt
    state=runtime.projects.read(identity)
    assert source['id'] not in {n['id'] for n in state['nodes']} and not state['references']
    assert next(n for n in state['nodes'] if n['id']==target['id'])==target
    for collection in ['assets','resultVersions','inputSnapshots','jobs','adoptionRecords','documentVersions']:
        assert sorted(state[collection],key=lambda r:r['id'])==sorted(original[collection],key=lambda r:r['id'])
    assert runtime.commands.submit(command)==receipt
    runtime.projects.close_all()
    assert runtime.projects.read(identity)==state


def test_delete_configured_target_removes_owned_documents_but_never_history(runtime):
    original,identity=seed_fixture(runtime)
    targets=[n['id'] for n in original['nodes'] if n['kind'] in ['video','timeline']]
    preview=query(runtime,identity,'nodes.delete_preview',{'nodeIds':targets})['impact']
    receipt=runtime.commands.submit(request(identity,'nodes.delete',{'nodeIds':targets,
        'impactFingerprint':preview['impactFingerprint']},preview['expectedVersions']))
    assert receipt['outcome']=='applied',receipt
    state=runtime.projects.read(identity)
    assert all(s['ownerNodeId'] not in targets for s in state['generationSpecs'])
    assert all(d['ownerNodeId'] not in targets for d in state['editorDocuments'])
    assert len(state['resultVersions'])==len(original['resultVersions'])
    assert len(state['documentVersions'])==len(original['documentVersions'])


def test_delete_impact_changes_and_locked_downstream_reject_atomically(runtime):
    original,identity=seed_fixture(runtime)
    source=next(n for n in original['nodes'] if n['kind']=='image')
    target=next(n for n in original['nodes'] if n['kind']=='video')
    old=query(runtime,identity,'nodes.delete_preview',{'nodeIds':[source['id']]})['impact']
    runtime.commands.submit(request(identity,'node.set_lock',{'nodeId':target['id'],'locked':True},[version(target)]))
    before=runtime.projects.read(identity)
    stale=runtime.commands.submit(request(identity,'nodes.delete',{'nodeIds':[source['id']],
        'impactFingerprint':old['impactFingerprint']},old['expectedVersions']))
    assert stale['error']['code']=='IMPACT_CHANGED'
    preview=query(runtime,identity,'nodes.delete_preview',{'nodeIds':[source['id']]})['impact']
    assert preview['lockedNodeIds']==[target['id']]
    denied=runtime.commands.submit(request(identity,'nodes.delete',{'nodeIds':[source['id']],
        'impactFingerprint':preview['impactFingerprint']},preview['expectedVersions']))
    assert denied['error']['code']=='NODE_LOCKED' and runtime.projects.read(identity)==before


def test_replay_creation_after_deletion_does_not_resurrect(runtime):
    identity=create_project(runtime);node,command,created=create_node(runtime,identity)
    impact=query(runtime,identity,'nodes.delete_preview',{'nodeIds':[node['id']]})['impact']
    runtime.commands.submit(request(identity,'nodes.delete',{'nodeIds':[node['id']],
        'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions']))
    assert runtime.commands.submit(command)==created
    assert runtime.projects.read(identity)['nodes']==[]
    with pytest.raises(ContractError,match='NOT_FOUND'):query(runtime,identity,'node.get',{'nodeId':node['id']})


def test_unavailable_types_and_execution_remain_unavailable(runtime):
    identity=create_project(runtime)
    receipt=runtime.commands.submit(request(identity,'node.create',{'kind':'subject','title':'尚未开放','position':{'x':0,'y':0}}))
    assert receipt['error']['code']=='CAPABILITY_UNAVAILABLE'
    assert runtime.projects.read(identity)['nodes']==[]


def test_history_pages_detect_project_changes(runtime):
    state,identity=seed_fixture(runtime);node=next(n for n in state['nodes'] if n['kind']=='image')
    first=query(runtime,identity,'node.results',{'nodeId':node['id'],'limit':1})
    assert first['nextAfter']==1
    second=query(runtime,identity,'node.results',{'nodeId':node['id'],'after':first['nextAfter'],'changeCursor':first['changeCursor']})
    assert len(second['results'])==1 and second['nextAfter'] is None
    runtime.commands.submit(request(identity,'node.move',{'nodeId':node['id'],'x':2,'y':3},[version(node)]))
    with pytest.raises(ContractError,match='SNAPSHOT_CHANGED'):
        query(runtime,identity,'node.results',{'nodeId':node['id'],'after':1,'changeCursor':first['changeCursor']})


def test_atomic_layout_and_group_selection_preserve_positions(runtime):
    identity=create_project(runtime)
    a,_,_=create_node(runtime,identity,'text',position={'x':-100,'y':20})
    b,_,_=create_node(runtime,identity,'video',position={'x':220,'y':80})
    grouped=runtime.commands.submit(request(identity,'group.create',{'title':'选中分组','position':{'x':-124,'y':-36},
        'parentGroupId':None,'nodeIds':[a['id'],b['id']]},[version(a),version(b)]))
    assert grouped['outcome']=='applied',grouped
    state=runtime.projects.read(identity);group=state['groups'][0]
    a,b=[next(n for n in state['nodes'] if n['id']==old['id']) for old in [a,b]]
    assert a['presentation']['groupId']==group['id'] and a['presentation']['x']==24
    assert b['presentation']['x']+group['position']['x']==220
    locked=runtime.commands.submit(request(identity,'node.set_lock',{'nodeId':a['id'],'locked':True},[version(a)]))
    assert locked['outcome']=='applied'
    before=runtime.projects.read(identity)
    stale=request(identity,'canvas.layout',{'nodes':[{'nodeId':a['id'],'x':50,'y':60},
        {'nodeId':b['id'],'x':70,'y':80}],'groups':[]},[version(a),version(b)])
    assert runtime.commands.submit(stale)['error']['code']=='VERSION_CONFLICT'
    assert runtime.projects.read(identity)==before
    a=next(n for n in before['nodes'] if n['id']==a['id'])
    moved=request(identity,'canvas.layout',{'nodes':[{'nodeId':a['id'],'x':50,'y':60,'width':410,'height':260},
        {'nodeId':b['id'],'x':70,'y':80}],'groups':[{'groupId':group['id'],'x':-200,'y':100}]},
        [version(a),version(b),version(group,'group')])
    receipt=runtime.commands.submit(moved)
    assert receipt['outcome']=='applied' and len([c for c in receipt['changes'] if c['objectType']!='history_state'])==3
    assert runtime.commands.submit(moved)==receipt
    runtime.projects.close_all();after=runtime.projects.read(identity)
    assert next(n for n in after['nodes'] if n['id']==a['id'])['presentation']['width']==410
    duplicate={**moved,'operationId':str(uuid4()),'payload':{'nodes':[moved['payload']['nodes'][0]]*2,'groups':[]}}
    assert runtime.commands.submit(duplicate)['error']['code']=='INVALID_ARGUMENT'


def test_create_group_selection_conflict_does_not_leave_empty_group(runtime):
    identity=create_project(runtime);node,_,_=create_node(runtime,identity)
    command=request(identity,'group.create',{'title':'分组','position':{'x':0,'y':0},'parentGroupId':None,
        'nodeIds':[node['id']]},[dict(version(node),revision=2)])
    assert runtime.commands.submit(command)['error']['code']=='VERSION_CONFLICT'
    state=runtime.projects.read(identity)
    assert not state['groups'] and state['nodes']==[node]
