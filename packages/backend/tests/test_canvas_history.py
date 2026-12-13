"""Ordered business recovery and gesture/request independence through public commands."""
from copy import deepcopy
from uuid import uuid4

import pytest
from opendirector_local.bootstrap import create_runtime
from opendirector_contracts import ContractError
from .test_canvas_commands import request, version, create_project, create_node

@pytest.fixture
def runtime():
    r=create_runtime();yield r;r.projects.close_all()

def history(r,pid,**p):
    return r.queries.execute({'contractVersion':1,'projectId':pid,'query':'history.list','payload':{'limit':50,**p}})

def recover(r,pid,key='undo'):
    h=history(r,pid);c=request(pid,'history.'+key,{'historyRevision':h['revision'],'actionId':h[key]['actionId']})
    return r.commands.submit(c),c

def get(r,pid,nid):return next(n for n in r.projects.read(pid)['nodes'] if n['id']==nid)

def text(r,pid,nid,value):
    n=get(r,pid,nid)
    return r.commands.submit(request(pid,'node.save_text',{'nodeId':nid,'text':value,'format':'plain','baseResultVersionId':n['currentResultVersionId'],'baseSelectionRevision':n['selectionRevision'],'importToken':None},[version(n)]))

def test_create_text_layout_order_replay_and_reopen(runtime):
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'text')
    assert history(r,pid)['undo']['summary']=='创建节点 · text'
    saved=text(r,pid,n['id'],'hello');assert saved['outcome']=='applied',saved
    first=get(r,pid,n['id'])['currentResultVersionId']
    n=get(r,pid,n['id']);r.commands.submit(request(pid,'node.move',{'nodeId':n['id'],'x':400,'y':100},[version(n)]),origin='cli')
    receipt,c=recover(r,pid);assert receipt['outcome']=='applied',receipt
    assert get(r,pid,n['id'])['presentation']['x']==10
    assert r.commands.submit(c)==receipt
    receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
    assert get(r,pid,n['id'])['currentResultVersionId'] is None
    assert len(r.projects.read(pid)['assets'])==1
    assert len(r.projects.read(pid)['resultVersions'])==1
    receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
    assert not r.projects.read(pid)['nodes']
    r.projects.close_all()
    receipt,_=recover(r,pid,'redo');assert receipt['outcome']=='applied',receipt
    assert get(r,pid,n['id'])['revision']>n['revision']
    receipt,_=recover(r,pid,'redo');assert receipt['outcome']=='applied',receipt
    assert get(r,pid,n['id'])['currentResultVersionId']==first
    assert len(r.projects.read(pid)['assets'])==1

def test_merged_gestures_keep_every_start_end_and_reject_forgery(runtime):
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'text');ids=[str(uuid4()),str(uuid4())]
    def gesture(identity,a,b):return {'id':identity,'nodes':[{'nodeId':n['id'],'before':{'x':a,'y':20},'after':{'x':b,'y':20}}],'groups':[]}
    c=request(pid,'canvas.layout',{'nodes':[{'nodeId':n['id'],'x':200,'y':20}],'groups':[], 'gestures':[gesture(ids[0],10,100),gesture(ids[1],100,200)]},[version(n)])
    receipt=r.commands.submit(c);assert receipt['outcome']=='applied',receipt
    assert history(r,pid)['undo']['actionId']==ids[1]
    for x in [100,10]:
        receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
        assert get(r,pid,n['id'])['presentation']['x']==x
    for x in [100,200]:
        receipt,_=recover(r,pid,'redo');assert receipt['outcome']=='applied',receipt
        assert get(r,pid,n['id'])['presentation']['x']==x
    bad=deepcopy(c);bad['operationId']=str(uuid4());bad['expectedVersions']=[version(get(r,pid,n['id']))]
    receipt=r.commands.submit(bad);assert receipt['outcome']=='rejected'
    assert get(r,pid,n['id'])['presentation']['x']==200
    duplicate=gesture(str(uuid4()),200,220)
    duplicate['nodes']+=gesture(str(uuid4()),220,240)['nodes']
    bad=request(pid,'canvas.layout',{'nodes':[{'nodeId':n['id'],'x':240,'y':20}],'groups':[],
        'gestures':[duplicate]},[version(get(r,pid,n['id']))])
    receipt=r.commands.submit(bad);assert receipt['error']['code']=='INVALID_ARGUMENT'
    assert get(r,pid,n['id'])['presentation']['x']==200

def test_order_barrier_branch_and_external_changes(runtime):
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'text')
    text(r,pid,n['id'],'a');h=history(r,pid)
    c=request(pid,'history.undo',{'historyRevision':h['revision'],'actionId':h['items'][-1]['id']})
    assert r.commands.submit(c)['error']['code']=='HISTORY_ORDER'
    receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
    n=get(r,pid,n['id']);r.commands.submit(request(pid,'node.rename',{'nodeId':n['id'],'title':'new'},[version(n)]),origin='agent')
    assert not history(r,pid)['redo']['available']
    n=get(r,pid,n['id']);r.commands.submit(request(pid,'node.set_lock',{'nodeId':n['id'],'locked':True},[version(n)]))
    assert history(r,pid)['undo']['available']
    receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
    from io import BytesIO
    upload=r.assets.upload(pid,'text',BytesIO(b'catalog file'))
    n=get(r,pid,n['id'])
    registered=r.commands.submit(request(pid,'asset.register_file',{'nodeId':n['id'],'importToken':upload['importToken'],'name':'catalog.txt'},[version(n)]))
    assert registered['outcome']=='applied',registered
    assert not history(r,pid)['undo']['available']
    receipt,_=recover(r,pid);assert receipt['error']['code']=='HISTORY_BARRIER'

def test_reference_undo_restores_removed_prompt_token(runtime):
    r=runtime;pid=create_project(r);a,_,_=create_node(r,pid,'text');b,_,_=create_node(r,pid,'image')
    from .test_canvas_commands import query
    spec=None
    c=request(pid,'reference.add',{'sourceNodeId':a['id'],'targetNodeId':b['id'],'role':'reference'},[version(b)])
    out=r.commands.submit(c);assert out['outcome']=='applied',out
    state=r.projects.read(pid);spec=state['generationSpecs'][0];ref=state['references'][0]
    payload={'nodeId':b['id'],'specId':spec['id'],'promptParts':[{'type':'reference','referenceId':ref['id']}], 'modelBinding':None,'parameterSchemaKey':None,'parameters':{}}
    out=r.commands.submit(request(pid,'generation.save',payload,[version(get(r,pid,b['id'])),version(spec,'generation_spec')]));assert out['outcome']=='applied',out
    spec=r.projects.read(pid)['generationSpecs'][0]
    out=r.commands.submit(request(pid,'reference.remove',{'referenceId':ref['id']},[version(get(r,pid,b['id'])),version(spec,'generation_spec'),version(ref,'reference')]))
    assert out['outcome']=='applied',out
    assert not r.projects.read(pid)['references']
    receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
    state=r.projects.read(pid);assert state['references'][0]['id']==ref['id'] and state['references'][0]['revision']>ref['revision']
    assert state['generationSpecs'][0]['promptParts']==payload['promptParts']

@pytest.mark.parametrize('direction',['upstream','downstream'])
def test_connected_creation_restores_node_spec_and_reference_atomically(runtime,direction):
    r=runtime;pid=create_project(r);anchor,_,_=create_node(r,pid,'image')
    out=r.commands.submit(request(pid,'node.create_connected',{'anchorNodeId':anchor['id'],'direction':direction,
        'kind':'text','position':{'x':400,'y':20}},[version(anchor)] if direction=='upstream' else []))
    assert out['outcome']=='applied',out
    saved=r.projects.read(pid);nid=out['location']['nodeId'];spec=saved['generationSpecs'][0];ref=saved['references'][0]
    receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
    state=r.projects.read(pid)
    assert [n['id'] for n in state['nodes']]==[anchor['id']]
    assert state['generationSpecs']==[] and state['references']==[]
    assert state['nodes'][0]['binding']==anchor['binding']
    receipt,_=recover(r,pid,'redo');assert receipt['outcome']=='applied',receipt
    state=r.projects.read(pid)
    assert get(r,pid,nid)['id']==nid
    assert state['generationSpecs'][0]['id']==spec['id'] and state['generationSpecs'][0]['revision']>spec['revision']
    assert state['references'][0]['id']==ref['id'] and state['references'][0]['revision']>ref['revision']

def test_configuration_creation_and_changes_restore_without_producing_results(runtime):
    from .test_generation_configuration import read,save_request
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'image')
    for prompt in ['first','second']:
        out=r.commands.submit(save_request(read(r,pid,n['id']),text=prompt));assert out['outcome']=='applied',out
    original=read(r,pid,n['id'])['spec']
    for prompt in ['first',None]:
        receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
        spec=read(r,pid,n['id'])['spec']
        assert (spec['promptParts'][0]['text'] if spec else None)==prompt
    for prompt in ['first','second']:
        receipt,_=recover(r,pid,'redo');assert receipt['outcome']=='applied',receipt
        config=read(r,pid,n['id']);assert config['spec']['promptParts'][0]['text']==prompt
        assert config['spec']['id']==original['id'] and config['spec']['revision']>original['revision']
    state=r.projects.read(pid);assert state['assets']==[] and state['resultVersions']==[] and state['jobs']==[]

def test_own_undo_revisions_do_not_block_the_next_and_external_fields_are_preserved(runtime):
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'text')
    moved=r.commands.submit(request(pid,'node.move',{'nodeId':n['id'],'x':400,'y':20},[version(n)]));assert moved['outcome']=='applied'
    # Simulates a background, unrelated field change without falsifying the public action order.
    with r.projects.open(pid).transaction() as tx:
        current=tx.get('nodes',n['id']);value=deepcopy(current);value.update(title='外部名称',revision=current['revision']+1);tx.update('nodes',value,current['revision'])
    receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
    assert get(r,pid,n['id'])['presentation']['x']==10 and get(r,pid,n['id'])['title']=='外部名称'
    # Undoing creation would erase the external name, so it is disabled/rejected.
    assert not history(r,pid)['undo']['available']
    receipt,_=recover(r,pid);assert receipt['error']['code']=='HISTORY_CONFLICT'

def test_no_change_does_not_clear_redo_and_failed_history_does_not_enter_action_stack(runtime):
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'text');text(r,pid,n['id'],'a')
    receipt,_=recover(r,pid);assert receipt['outcome']=='applied'
    old=history(r,pid);current=get(r,pid,n['id'])
    result=r.commands.submit(request(pid,'node.rename',{'nodeId':n['id'],'title':current['title']},[version(current)]))
    assert result['outcome']=='applied'
    now=history(r,pid);assert now['redo']==old['redo'] and now['revision']==old['revision']
    bad=request(pid,'node.move',{'nodeId':n['id'],'x':44,'y':44},[dict(version(current),revision=999)])
    r.commands.submit(bad)
    now=history(r,pid);assert now['items'][0]['outcome']=='rejected' and now['redo']==old['redo']
    receipt,_=recover(r,pid,'redo');assert receipt['outcome']=='applied',receipt

def test_net_zero_merged_motion_keeps_both_actions(runtime):
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'text')
    gestures=[{'id':str(uuid4()),'nodes':[{'nodeId':n['id'],'before':{'x':a,'y':20},'after':{'x':b,'y':20}}],'groups':[]} for a,b in [(10,100),(100,10)]]
    out=r.commands.submit(request(pid,'canvas.layout',{'nodes':[{'nodeId':n['id'],'x':10,'y':20}],'groups':[],'gestures':gestures},[version(n)]))
    assert out['outcome']=='applied',out
    assert len(history(r,pid)['items'])==3
    receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
    assert get(r,pid,n['id'])['presentation']['x']==100

def test_hundred_actions_and_paging_are_bounded_without_deleting_receipts(runtime):
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'text')
    gestures=[{'id':str(uuid4()),'nodes':[{'nodeId':n['id'],'before':{'x':a,'y':20},'after':{'x':a+1,'y':20}}],'groups':[]} for a in range(10,110)]
    c=request(pid,'canvas.layout',{'nodes':[{'nodeId':n['id'],'x':110,'y':20}],'groups':[],'gestures':gestures},[version(n)])
    result=r.commands.submit(c);assert result['outcome']=='applied',result
    assert len(r.projects.read(pid)['historyStates'][0]['undoIds'])==100
    page=history(r,pid,limit=40);assert len(page['items'])==40 and page['nextBefore'] is not None
    second=history(r,pid,limit=40,before=page['nextBefore']);assert not ({x['id'] for x in page['items']} & {x['id'] for x in second['items']})
    assert r.commands.submit(c)==result
    r.projects.close_all();assert history(r,pid)['undo']['actionId']==gestures[-1]['id']

def test_timeline_creation_redo_publishes_current_document_versions(runtime):
    r=runtime;pid=create_project(r)
    made=r.commands.submit(request(pid,'timeline.create',{'position':{'x':300,'y':200}}));assert made['outcome']=='applied'
    nid=made['location']['nodeId']
    receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
    assert not r.projects.read(pid)['nodes']
    receipt,_=recover(r,pid,'redo');assert receipt['outcome']=='applied',receipt
    query={'contractVersion':1,'projectId':pid,'query':'timeline.get','payload':{'nodeId':nid}}
    base=r.queries.execute(query)
    edited=r.commands.submit(request(pid,'timeline.edit',{'nodeId':nid,'operation':{'key':'track.add'}},base['expectedVersions']))
    assert edited['outcome']=='applied',edited
    base=r.queries.execute(query)
    result=r.commands.submit(request(pid,'timeline.edit',{'nodeId':nid,'operation':{'key':'undo'}},base['expectedVersions']))
    assert result['outcome']=='applied',result
    assert not r.queries.execute(query)['document']['data']['audioTracks']

@pytest.mark.parametrize('kind',['image','video','audio'])
def test_basic_media_node_identity_and_initial_geometry_survive_redo(runtime,kind):
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,kind)
    receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
    receipt,_=recover(r,pid,'redo');assert receipt['outcome']=='applied',receipt
    restored=get(r,pid,n['id']);assert restored['presentation']==n['presentation']
    assert restored['revision']>n['revision'] and restored['runEpoch']>=n['runEpoch']

def test_image_selection_restores_geometry_without_deleting_assets_and_rejects_missing_file(runtime):
    from io import BytesIO
    from .test_node_content import png
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'image')
    ids=[]
    for w,h in [(40,20),(20,40)]:
        upload=r.assets.upload(pid,'image',BytesIO(png(w,h)))
        check=r.queries.execute({'contractVersion':1,'projectId':pid,'query':'node.import_file_preview','payload':{'nodeId':n['id'],'importToken':upload['importToken'],'name':'image.png'}})
        out=r.commands.submit(request(pid,'node.import_file',{'nodeId':n['id'],'importToken':upload['importToken'],'name':'image.png','incomingPolicy':'reject','impactFingerprint':None},check['expectedVersions']))
        assert out['outcome']=='applied',out
        n=get(r,pid,n['id']);ids.append(n['currentResultVersionId'])
    out=r.commands.submit(request(pid,'node.select_result',{'nodeId':n['id'],'resultVersionId':ids[0]},[version(n)]));assert out['outcome']=='applied'
    receipt,_=recover(r,pid);assert receipt['outcome']=='applied',receipt
    assert get(r,pid,n['id'])['presentation']['height']==16
    receipt,_=recover(r,pid,'redo');assert receipt['outcome']=='applied',receipt
    assert get(r,pid,n['id'])['presentation']['width']==16
    state=r.projects.read(pid);assert len(state['assets'])==2 and len(state['resultVersions'])==2
    asset=next(v['asset']['assetId'] for v in state['resultVersions'] if v['id']==ids[1])
    (r.projects.store.directory(pid)/'assets'/asset).unlink()
    receipt,_=recover(r,pid);assert receipt['error']['code']=='ASSET_FILE_MISSING'
    assert get(r,pid,n['id'])['currentResultVersionId']==ids[0]
