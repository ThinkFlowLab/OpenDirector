from copy import deepcopy
from math import isclose
import sqlite3
from uuid import uuid4

import pytest

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import data_directory,loads
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.modules.projects.records import ProjectView
from opendirector_backend.modules.projects.service import utc_now
from opendirector_backend.infrastructure.project_store import encode
from opendirector_backend.infrastructure.media_probe import display_aspect_ratio


@pytest.fixture
def runtime():
    value=create_runtime();yield value;value.projects.close_all()


def command(identity,name,payload,versions=()):
    return {'contractVersion':1,'projectId':identity,'operationId':str(uuid4()),'command':name,'expectedVersions':list(versions),'payload':payload}


def create(runtime,kind):
    project=runtime.projects.create('节点尺寸');identity=project['id']
    receipt=runtime.commands.submit(command(identity,'node.create',{'kind':kind,'title':kind,'position':{'x':50,'y':60}}))
    assert receipt['outcome']=='applied'
    node=runtime.projects.read(identity)['nodes'][0]
    return identity,node


def version(node):return {'objectType':'node','id':node['id'],'revision':node['revision']}


def fixture(runtime,normalize=True):
    state=loads((data_directory('examples')/'complete-project.example.json').read_bytes())
    if normalize:state['nodes']=[runtime.projects.store.registry.normalize_record('nodes',n,ProjectView(state)) for n in state['nodes']]
    runtime.projects.store.create(state['project'])
    with runtime.projects.open(state['project']['id']).transaction() as tx:
        for definition in runtime.projects.store.registry.definitions():
            for record in state[definition['collection']]:tx.insert(definition['collection'],record)
    return runtime.projects.read(state['project']['id'])


@pytest.mark.parametrize('kind',['text','image','video','audio'])
def test_initial_adapter_frame_and_registered_resize_capability(runtime,kind):
    identity,node=create(runtime,kind)
    initial=runtime.nodes.get(kind)['sizing']['initialSize']
    assert isclose(node['presentation']['width'],initial['width']) and isclose(node['presentation']['height'],initial['height'])
    assert node['presentation']['initialSize']==initial
    result=runtime.queries.execute({'contractVersion':1,'projectId':identity,'query':'node.capabilities','payload':{'nodeId':node['id']}})
    resize=next(o for o in result['operations'] if o['key']=='node.resize')
    assert resize['available']==(kind=='text')
    assert resize['reason']==(None if kind=='text' else 'size_policy')


@pytest.mark.parametrize('kind',['image','video','audio'])
@pytest.mark.parametrize('origin',['ui','agent','cli'])
def test_size_fields_cannot_bypass_policy_in_any_entry(runtime,kind,origin):
    identity,node=create(runtime,kind);before=runtime.projects.read(identity)
    for name,payload in [('node.resize',{'nodeId':node['id'],'width':450,'height':260}),
                         ('canvas.layout',{'nodes':[{'nodeId':node['id'],'x':900,'y':700,'width':450}],'groups':[]})]:
        receipt=runtime.commands.submit(command(identity,name,payload,[version(node)]),origin=origin)
        assert receipt['error']['code']=='NODE_SIZE_FIXED'
        assert runtime.projects.read(identity)==before
    moved=runtime.commands.submit(command(identity,'node.move',{'nodeId':node['id'],'x':90,'y':70},[version(node)]),origin=origin)
    assert moved['outcome']=='applied'


def test_initial_size_cannot_be_rewritten_and_text_minimum_is_enforced(runtime):
    identity,node=create(runtime,'text')
    bad=runtime.commands.submit(command(identity,'node.resize',{'nodeId':node['id'],'width':30,'height':20},[version(node)]))
    assert bad['error']['code']=='INVALID_ARGUMENT'
    changed=deepcopy(node);changed['revision']+=1;changed['presentation']['initialSize']={'width':512,'height':512}
    with pytest.raises(ContractError,match='IMMUTABLE_FIELD'):
        with runtime.projects.open(identity).transaction() as tx:tx.update('nodes',changed,node['revision'])
    assert runtime.projects.read(identity)['nodes'][0]==node


@pytest.mark.parametrize('ratio,expected',[(16/9,(640,360)),(9/16,(360,640)),(1,(360,360))])
def test_actual_size_uses_fixed_scale_independent_of_initial_edge(runtime,ratio,expected):
    state=fixture(runtime);node=next(n for n in state['nodes'] if n['kind']=='image')
    selected=next(r for r in state['resultVersions'] if r['id']==node['currentResultVersionId'])
    asset=next(a for a in state['assets'] if a['id']==selected['asset']['assetId'])
    from fractions import Fraction
    value=Fraction(ratio).limit_denominator(1000)
    asset['metadata'].update(width=1600,height=900,displayAspectRatio={'numerator':value.numerator,'denominator':value.denominator})
    normalized=runtime.projects.store.registry.normalize_record('nodes',node,ProjectView(state))
    assert isclose(normalized['presentation']['width'],expected[0]) and isclose(normalized['presentation']['height'],expected[1])
    node['presentation']['initialSize']={'width':420,'height':420}
    custom=runtime.projects.store.registry.normalize_record('nodes',node,ProjectView(state))
    assert custom['presentation']['width']==normalized['presentation']['width'] and custom['presentation']['height']==normalized['presentation']['height']


def test_selecting_content_must_normalize_in_the_same_transaction_and_keeps_current_config(runtime):
    state=loads((data_directory('examples')/'complete-project.example.json').read_bytes())
    image=next(n for n in state['nodes'] if n['kind']=='image')
    previous=next(r for r in state['resultVersions'] if r['nodeId']==image['id'] and r['id']!=image['currentResultVersionId'])
    asset=next(a for a in state['assets'] if a['id']==previous['asset']['assetId'])
    asset['metadata'].update(width=720,height=1280)
    for snapshot in state['inputSnapshots']:
        for resolved in snapshot['resolvedInputs']:
            if resolved['asset']['assetId']==asset['id']:resolved['metadata']=deepcopy(asset['metadata'])
    state['nodes']=[runtime.projects.store.registry.normalize_record('nodes',n,ProjectView(state)) for n in state['nodes']]
    runtime.projects.store.create(state['project'])
    with runtime.projects.open(state['project']['id']).transaction() as tx:
        for definition in runtime.projects.store.registry.definitions():
            for record in state[definition['collection']]:tx.insert(definition['collection'],record)
    identity=state['project']['id'];before=runtime.projects.read(identity);node=next(n for n in before['nodes'] if n['id']==image['id'])
    assert node['presentation']['width']==512 and node['presentation']['height']==288
    changed=deepcopy(node);changed.update(currentResultVersionId=previous['id'],revision=node['revision']+1,
        selectionRevision=node['selectionRevision']+1,updatedAt=utc_now())
    with pytest.raises(ContractError,match='NODE_SIZE_POLICY'):
        with runtime.projects.open(identity).transaction() as tx:tx.update('nodes',changed,node['revision'])
    assert runtime.projects.read(identity)==before
    view=ProjectView(before)
    normalized=runtime.projects.store.registry.normalize_record('nodes',changed,view)
    with runtime.projects.open(identity).transaction() as tx:tx.update('nodes',normalized,node['revision'])
    result=runtime.projects.read(identity);saved=next(n for n in result['nodes'] if n['id']==node['id'])
    assert saved['presentation']['width']==288 and saved['presentation']['height']==512
    assert (saved['presentation']['x'],saved['presentation']['y'])==(node['presentation']['x'],node['presentation']['y'])
    for key in ['generationSpecs','editorDocuments','assets','resultVersions','inputSnapshots']:
        assert result[key]==before[key]
    runtime.projects.close_all();assert runtime.projects.read(identity)==result


def legacy_v3(runtime):
    state=fixture(runtime,False);identity=state['project']['id'];runtime.projects.close_all()
    database=runtime.projects.store._database(identity)
    with sqlite3.connect(database) as connection:
        connection.execute('PRAGMA user_version=3')
        definition=runtime.projects.store.registry.definition('nodes');definition.update(storageVersion=2,immutableFields=['kind'])
        connection.execute("UPDATE collection_manifest SET definition=? WHERE name='nodes'",(encode(definition),))
    return state,identity,database


def test_layout_upgrade_is_backed_up_preserves_text_and_reopens_consistently(runtime):
    state,identity,database=legacy_v3(runtime);original=database.read_bytes()
    assert runtime.projects.list_projects()['projects']==[state['project']]
    assert database.read_bytes()==original
    upgraded=runtime.projects.open(identity).snapshot()
    for node in upgraded['nodes']:
        old=next(n for n in state['nodes'] if n['id']==node['id'])
        assert node['revision']==old['revision'] and node['presentation']['x']==old['presentation']['x'] and node['presentation']['y']==old['presentation']['y']
        if node['kind']=='text':assert node['presentation']['height']==old['presentation']['height']
        if node['kind']=='audio':assert node['presentation']['width']==node['presentation']['height']==300
        if node['kind'] in ['image','video']:assert (node['presentation']['width'],node['presentation']['height'])==(512,288)
    backup=list(database.parent.glob('backup-v3-*.sqlite3'));assert len(backup)==1
    with sqlite3.connect(backup[0]) as connection:assert connection.execute('PRAGMA user_version').fetchone()[0]==3
    with sqlite3.connect(database) as connection:assert connection.execute('PRAGMA user_version').fetchone()[0]==runtime.projects.store.target_version
    runtime.projects.close_all();assert runtime.projects.open(identity).snapshot()==upgraded


@pytest.mark.parametrize('failure',['invalid_size','future_manifest'])
def test_failed_layout_upgrade_preserves_original_database(runtime,failure):
    _,identity,database=legacy_v3(runtime)
    with sqlite3.connect(database) as connection:
        if failure=='invalid_size':
            row=connection.execute('SELECT id,payload FROM records_nodes LIMIT 1').fetchone();node=loads(row[1]);node['presentation']['width']=-1
            connection.execute('UPDATE records_nodes SET payload=? WHERE id=?',(encode(node),row[0]))
        else:
            definition=runtime.projects.store.registry.definition('nodes');definition['storageVersion']=999
            connection.execute("UPDATE collection_manifest SET definition=? WHERE name='nodes'",(encode(definition),))
    original=database.read_bytes()
    with pytest.raises(ContractError,match='PROJECT_MIGRATION_FAILED'):runtime.projects.open(identity)
    assert database.read_bytes()==original


@pytest.mark.parametrize('rotation,sar,expected',[(0,'1:1',(16,9)),(90,'1:1',(9,16)),(-90,'1:1',(9,16)),(180,'1:1',(16,9)),(0,'3:2',(8,3))])
def test_display_ratio_respects_rotation_and_pixel_shape(rotation,sar,expected):
    assert display_aspect_ratio({'width':1920,'height':1080,'sample_aspect_ratio':sar,'side_data_list':[{'rotation':rotation}]})=={'numerator':expected[0],'denominator':expected[1]}
