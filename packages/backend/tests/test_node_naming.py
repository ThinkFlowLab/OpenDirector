from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest

from opendirector_local.bootstrap import create_runtime
from .test_asset_nodes import registered,addition
from .test_asset_publication import png
from .test_node_content import create,current,request,version


@pytest.fixture
def runtime():
    r=create_runtime()
    yield r
    r.processes.shutdown();r.projects.close_all()


def created(r,pid,kind='image',title=None):
    payload={'kind':kind,'position':{'x':0,'y':0}}
    if title is not None:payload['title']=title
    command=request(pid,'node.create',payload);out=r.commands.submit(command)
    assert out['outcome']=='applied',out
    return current(r,pid,out['location']['nodeId']),command,out


def test_default_names_are_per_type_skip_existing_hidden_and_custom_collisions(runtime):
    r=runtime;pid=r.projects.create('统一命名')['id']
    one,_,_=created(r,pid)
    assert one['title']=='图片 1'
    three,_,_=created(r,pid,title='图片 3')
    r.commands.submit(request(pid,'node.set_visibility',{'nodeId':three['id'],'visible':False},[version(three)]))
    # A custom title can reserve the same label even on another kind of node.
    created(r,pid,'text','图片 5')
    created(r,pid,title='场景参考')
    six,_,_=created(r,pid);assert six['title']=='图片 6'
    for kind,label in [('text','文本'),('video','视频'),('audio','音频')]:
        n,_,_=created(r,pid,kind);assert n['title']==label+' 1'
    before=r.projects.read(pid)
    assert current(r,pid,one['id'])==next(n for n in before['nodes'] if n['id']==one['id'])
    assert current(r,pid,three['id'])['title']=='图片 3' and not current(r,pid,three['id'])['presentation']['visible']


def test_delete_and_rename_never_renumber_existing_nodes_or_require_a_counter(runtime):
    r=runtime;pid=r.projects.create('删除与改名')['id']
    first,_,_=created(r,pid);second,_,_=created(r,pid)
    r.commands.submit(request(pid,'node.rename',{'nodeId':first['id'],'title':'用户命名'},[version(first)]))
    third,_,_=created(r,pid);assert third['title']=='图片 3'
    impact=r.queries.execute({'contractVersion':1,'projectId':pid,'query':'nodes.delete_preview','payload':{'nodeIds':[second['id']]}})['impact']
    r.commands.submit(request(pid,'nodes.delete',{'nodeIds':[second['id']],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions']))
    fourth,_,_=created(r,pid);assert fourth['title']=='图片 4'
    assert current(r,pid,first['id'])['title']=='用户命名' and current(r,pid,third['id'])['title']=='图片 3'


def test_batch_defaults_share_the_allocator_and_pre_reserve_explicit_names(runtime):
    r=runtime;pid=r.projects.create('批量命名')['id']
    pairs=[registered(r,pid,'image',png()) for _ in range(3)]
    _,text=registered(r,pid,'text',b'text')
    originals=r.projects.read(pid);assets=[pairs[0][1],text,pairs[1][1],pairs[2][1]]
    command=addition(pid,assets)
    for item in command['payload']['items']:item.pop('title')
    command['payload']['items'][-1]['title']='图片 8'
    out=r.commands.submit(command);assert out['outcome']=='applied',out
    names=[current(r,pid,item['nodeId'])['title'] for item in out['location']['items']]
    assert names==['图片 9','文本 1','图片 10','图片 8']
    assert r.projects.read(pid)['assets']==originals['assets']
    assert all(current(r,pid,n['id'])==n for n in originals['nodes'])
    state=r.projects.read(pid)
    assert r.commands.submit(command)==out and r.projects.read(pid)==state
    subsequent,_,_=created(r,pid);assert subsequent['title']=='图片 11'


def test_normal_connected_and_asset_addition_allocate_unique_names_concurrently(runtime):
    r=runtime;pid,anchor=create(r,'text')
    _,asset=registered(r,pid,'image',png())
    commands=[request(pid,'node.create',{'kind':'image','position':{'x':10,'y':20}}),
        request(pid,'node.create_connected',{'kind':'image','position':{'x':40,'y':20},'anchorNodeId':anchor['id'],'direction':'downstream'}),
        addition(pid,[asset])]
    commands[2]['payload']['items'][0].pop('title')
    with ThreadPoolExecutor(max_workers=3) as pool:
        receipts=list(pool.map(lambda pair:r.commands.submit(pair[1],origin=pair[0]),zip(['ui','cli','agent'],commands)))
    assert all(out['outcome']=='applied' for out in receipts),receipts
    names=[current(r,pid,out['location']['nodeId'])['title'] for out in receipts]
    assert sorted(names)==['图片 1','图片 2','图片 3']
    before=r.projects.read(pid)
    for command,receipt in zip(commands,receipts):assert r.commands.submit(command)==receipt
    r.projects.close_all();assert r.projects.read(pid)==before


def test_failed_connected_creation_does_not_consume_a_name(runtime):
    r=runtime;pid,anchor=create(r,'timeline')
    before=r.projects.read(pid)
    out=r.commands.submit(request(pid,'node.create_connected',{'kind':'image','position':{'x':0,'y':0},'anchorNodeId':anchor['id'],'direction':'downstream'}))
    assert out['outcome']=='rejected' and r.projects.read(pid)==before
    first,_,_=created(r,pid);assert first['title']=='图片 1'


@pytest.mark.parametrize('kind',['ordinary','connected','asset'])
def test_explicit_custom_names_are_preserved_and_whitespace_is_rejected(runtime,kind):
    r=runtime;pid,anchor=create(r,'text')
    if kind=='asset':
        _,asset=registered(r,pid,'image',png());command=addition(pid,[asset]);payload=command['payload']['items'][0]
    else:
        key='node.create' if kind=='ordinary' else 'node.create_connected'
        payload={'kind':'image','position':{'x':0,'y':0}}
        if kind=='connected':payload.update(anchorNodeId=anchor['id'],direction='downstream')
        command=request(pid,key,payload)
    payload['title']='自定义参考图'
    out=r.commands.submit(command);assert out['outcome']=='applied'
    assert current(r,pid,out['location']['nodeId'])['title']=='自定义参考图'
    invalid=deepcopy(command);invalid['operationId']=request(pid,'node.create',{})['operationId']
    p=invalid['payload']['items'][0] if kind=='asset' else invalid['payload'];p['title']='  '
    before=r.projects.read(pid);rejected=r.commands.submit(invalid)
    assert rejected['outcome']=='rejected' and r.projects.read(pid)==before


def test_very_long_numeric_custom_names_do_not_break_default_allocation(runtime):
    r=runtime;pid=r.projects.create('长名称')['id']
    created(r,pid,title='图片 '+'9'*5000)
    n,command,out=created(r,pid)
    assert n['title']=='图片 1'+'0'*5000
    assert r.commands.submit(command)==out
