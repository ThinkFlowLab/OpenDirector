"""Public recovery of structural edits, retained media and concurrent dependencies."""
from copy import deepcopy
from io import BytesIO
from uuid import uuid4

import pytest

from opendirector_local.bootstrap import create_runtime
from opendirector_backend.infrastructure.project_store import SQLiteProjectTransaction
from opendirector_backend.kernel.commands import ReceiptUnknown
from opendirector_backend.modules.canvas.history import semantic
from .test_canvas_commands import create_project, create_node, request, version
from .test_canvas_history import get, history, recover, text
from .test_file_imports import stage, batch
from .test_node_content import png


@pytest.fixture
def runtime():
    r=create_runtime()
    yield r
    r.archives.close();r.processes.shutdown();r.projects.close_all()


def ok(receipt):
    assert receipt['outcome']=='applied',receipt
    return receipt


def edit(r,pid,nid,name,**values):
    return ok(r.commands.submit(request(pid,name,{'nodeId':nid,**values},[version(get(r,pid,nid))])))


def remove(r,pid,ids):
    impact=r.queries.execute({'contractVersion':1,'projectId':pid,'query':'nodes.delete_preview','payload':{'nodeIds':ids}})['impact']
    return request(pid,'nodes.delete',{'nodeIds':ids,'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])


def imported(r,pid,nid,body):
    upload=r.assets.upload(pid,'image',BytesIO(body))
    q=r.queries.execute({'contractVersion':1,'projectId':pid,'query':'node.import_file_preview',
        'payload':{'nodeId':nid,'importToken':upload['importToken'],'name':'image.png'}})
    return ok(r.commands.submit(request(pid,'node.import_file',{'nodeId':nid,'importToken':upload['importToken'],
        'name':'image.png','incomingPolicy':'reject','impactFingerprint':None},q['expectedVersions'])))


def logical(state):
    return {c:sorted((semantic(r) for r in state[c]),key=lambda r:r['id'])
        for c in ('nodes','groups','generationSpecs','references','editorDocuments')}


def test_complete_structural_chain_undo_reopen_redo_keeps_files_and_identities(runtime):
    r=runtime;pid=create_project(r);steps=[logical(r.projects.read(pid))]
    def record():steps.append(logical(r.projects.read(pid)))
    uploads=[('one.png',stage(r,pid,'one.png',png(40,20))),('two.txt',stage(r,pid,'two.txt',b'body'))]
    made=ok(r.commands.submit(batch(pid,uploads)))['location']['items'];record()
    image,body=[item['nodeId'] for item in made]
    group_command=request(pid,'group.create',{'title':'原分组','parentGroupId':None,'position':{'x':-20,'y':50},'nodeIds':[image,body]},
        [version(get(r,pid,i)) for i in [image,body]])
    ok(r.commands.submit(group_command));gid=r.projects.read(pid)['groups'][0]['id'];record()
    def group(name,**values):
        state=r.projects.read(pid);g=next(g for g in state['groups'] if g['id']==gid)
        versions=[version(g,'group')]
        if name=='group.delete':
            versions += [version(n) for n in state['nodes'] if n['presentation']['groupId']==gid]
            versions += [version(child,'group') for child in state['groups'] if child['parentGroupId']==gid]
        ok(r.commands.submit(request(pid,name,{'groupId':gid,**values},versions)));record()
    group('group.rename',title='新分组');group('group.move',x=100,y=-50)
    edit(r,pid,image,'node.set_group',groupId=None);record()
    g=r.projects.read(pid)['groups'][0]
    ok(r.commands.submit(request(pid,'node.set_group',{'nodeId':image,'groupId':gid},[version(get(r,pid,image)),version(g,'group')])));record()
    for name,values in [('node.set_visibility',{'visible':False}),('node.set_visibility',{'visible':True}),
                        ('node.set_lock',{'locked':True}),('node.move',{'x':333,'y':222}),('node.set_lock',{'locked':False})]:
        edit(r,pid,image,name,**values);record()
    edit(r,pid,body,'node.resize',width=420,height=260);record()
    imported(r,pid,image,png(20,40));record()
    group('group.delete')
    ok(r.commands.submit(remove(r,pid,[image,body])));record()
    published=r.projects.read(pid)
    immutable={c:deepcopy(published[c]) for c in ['assets','resultVersions','jobs']}
    files={a['id']:b''.join(r.assets.open_content(pid,a['id']).chunks()) for a in published['assets']}
    for checkpoint in reversed(steps[:-1]):
        ok(recover(r,pid)[0]);assert logical(r.projects.read(pid))==checkpoint
    assert not r.projects.read(pid)['nodes']
    r.projects.close(pid)
    for checkpoint in steps[1:]:
        ok(recover(r,pid,'redo')[0]);assert logical(r.projects.read(pid))==checkpoint
    now=r.projects.read(pid)
    assert all(now[c]==values for c,values in immutable.items())
    assert all(b''.join(r.assets.open_content(pid,aid).chunks())==body for aid,body in files.items())


def test_first_import_can_return_to_empty_without_losing_history_then_recreate(runtime):
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'image');original=n['presentation']
    imported(r,pid,n['id'],png(80,40));selected=get(r,pid,n['id'])['currentResultVersionId']
    ok(recover(r,pid)[0]);empty=get(r,pid,n['id'])
    assert empty['binding']['role']=='empty' and empty['currentResultVersionId'] is None
    assert empty['presentation']==original and len(r.projects.read(pid)['resultVersions'])==1
    r.projects.close(pid);ok(recover(r,pid)[0]);assert not r.projects.read(pid)['nodes']
    ok(recover(r,pid,'redo')[0]);ok(recover(r,pid,'redo')[0])
    restored=get(r,pid,n['id']);assert restored['currentResultVersionId']==selected
    assert restored['selectionRevision']>empty['selectionRevision'] and len(r.projects.read(pid)['assets'])==1


def test_delete_restores_references_prompt_tokens_and_downstream_configuration(runtime):
    r=runtime;pid=create_project(r);source,_,_=create_node(r,pid,'text');target,_,_=create_node(r,pid,'image')
    ok(text(r,pid,source['id'],'reference body'))
    ok(r.commands.submit(request(pid,'reference.add',{'sourceNodeId':source['id'],'targetNodeId':target['id'],'role':'reference'},[version(target)])))
    state=r.projects.read(pid);spec=state['generationSpecs'][0];ref=state['references'][0]
    ok(r.commands.submit(request(pid,'generation.save',{'nodeId':target['id'],'specId':spec['id'],
        'promptParts':[{'type':'text','text':'use '},{'type':'reference','referenceId':ref['id']}],
        'modelBinding':None,'parameterSchemaKey':None,'parameters':{}},[version(get(r,pid,target['id'])),version(spec,'generation_spec')])))
    before=r.projects.read(pid);command=remove(r,pid,[source['id']]);ok(r.commands.submit(command))
    assert not r.projects.read(pid)['references']
    for _ in range(2):
        ok(recover(r,pid)[0]);restored=r.projects.read(pid)
        assert logical(restored)==logical(before)
        assert restored['references'][0]['revision']>ref['revision']
        assert r.commands.submit(command)['outcome']=='applied'  # Original receipt cannot delete restored nodes.
        assert logical(r.projects.read(pid))==logical(before)
        ok(recover(r,pid,'redo')[0]);assert not r.projects.read(pid)['references']


def test_delete_timeline_and_source_recovery_preserves_fixed_clips_and_local_history(runtime):
    from .test_timeline_commands import make,get as timeline,edit as timeline_edit
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'text');ok(text(r,pid,n['id'],'subtitle'))
    tid=make(r,pid);ok(timeline_edit(r,pid,tid,{'key':'add','sourceNodeId':n['id']},[version(get(r,pid,n['id']))]))
    original=timeline(r,pid,tid)
    ok(r.commands.submit(remove(r,pid,[n['id']])))
    for _ in range(2):
        ok(recover(r,pid)[0]);assert timeline(r,pid,tid)['subtitle']['data']==original['subtitle']['data']
        ok(recover(r,pid,'redo')[0]);assert timeline(r,pid,tid)['subtitle']['data']==original['subtitle']['data']
    ok(recover(r,pid)[0]);ok(r.commands.submit(remove(r,pid,[tid])))
    assert not r.projects.read(pid)['editorDocuments']
    ok(recover(r,pid)[0]);restored=timeline(r,pid,tid)
    assert restored['document']['data']==original['document']['data']
    assert restored['subtitle']['data']==original['subtitle']['data']
    ok(timeline_edit(r,pid,tid,{'key':'undo'}));assert not timeline(r,pid,tid)['subtitle']['data']['cues']
    ok(timeline_edit(r,pid,tid,{'key':'redo'}));assert timeline(r,pid,tid)['subtitle']['data']==original['subtitle']['data']


def test_locked_node_grouping_visibility_and_lock_undo_keep_execution_epoch(runtime):
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'text')
    edit(r,pid,n['id'],'node.set_lock',locked=True)
    g=ok(r.commands.submit(request(pid,'group.create',{'title':'locked member','parentGroupId':None,'nodeIds':[n['id']],
        'position':{'x':-20,'y':-30}},[version(get(r,pid,n['id']))])))
    epoch=get(r,pid,n['id'])['runEpoch']
    for direction in ['undo','redo','undo','undo','redo']:
        ok(recover(r,pid,direction)[0]);assert get(r,pid,n['id'])['runEpoch']==epoch
    assert get(r,pid,n['id'])['locked']
    edit(r,pid,n['id'],'node.set_visibility',visible=False)
    ok(recover(r,pid)[0]);assert get(r,pid,n['id'])['presentation']['visible']


def test_new_group_child_blocks_removal_without_discarding_external_members(runtime):
    r=runtime;pid=create_project(r)
    ok(r.commands.submit(request(pid,'group.create',{'title':'parent','parentGroupId':None,'nodeIds':[],'position':{'x':0,'y':0}})))
    parent=r.projects.read(pid)['groups'][0]
    with r.projects.open(pid).transaction() as tx:
        child={**parent,'id':str(uuid4()),'title':'external child','parentGroupId':parent['id']}
        tx.insert('groups',child)
    before=r.projects.read(pid)
    assert history(r,pid)['undo']['reason']
    receipt,_=recover(r,pid);assert receipt['error']['code']=='HISTORY_DEPENDENCY'
    assert r.projects.read(pid)==before


def test_batch_undo_failure_rolls_back_and_original_request_can_be_retried(runtime,monkeypatch):
    r=runtime;pid=create_project(r)
    uploads=[('one.txt',stage(r,pid,'one.txt',b'one')),('two.txt',stage(r,pid,'two.txt',b'two'))]
    ok(r.commands.submit(batch(pid,uploads)));before=r.projects.read(pid);status=history(r,pid)
    command=request(pid,'history.undo',{'historyRevision':status['revision'],'actionId':status['undo']['actionId']})
    delete=SQLiteProjectTransaction.delete;calls=[]
    def fail(tx,collection,identity,revision):
        if collection=='nodes':
            calls.append(identity)
            if len(calls)==2:raise OSError('injected recovery failure')
        return delete(tx,collection,identity,revision)
    with monkeypatch.context() as patch:
        patch.setattr(SQLiteProjectTransaction,'delete',fail)
        with pytest.raises(ReceiptUnknown):r.commands.submit(command)
    assert r.projects.read(pid)==before
    result=ok(r.commands.submit(command));assert r.commands.submit(command)==result
    assert not r.projects.read(pid)['nodes'] and len(r.projects.read(pid)['assets'])==2


def test_old_barrier_is_not_reinterpreted_after_upgrade(runtime):
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'text')
    edit(r,pid,n['id'],'node.set_visibility',visible=False)
    with r.projects.open(pid).transaction() as tx:
        entry=tx.history_rows(limit=1)[0];entry['kind']='barrier';tx.replace_history(entry)
    assert not history(r,pid)['undo']['available']
    assert recover(r,pid)[0]['error']['code']=='HISTORY_BARRIER'


def test_deleted_or_missing_media_disables_restore_without_changing_history(runtime):
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'image');imported(r,pid,n['id'],png())
    ok(r.commands.submit(remove(r,pid,[n['id']])));before=r.projects.read(pid)
    asset=before['assets'][0];(r.projects.store.directory(pid)/'assets'/asset['id']).unlink()
    result,_=recover(r,pid);assert result['error']['code']=='ASSET_FILE_MISSING'
    assert r.projects.read(pid)==before


def test_library_copy_redo_reuses_owned_bytes_after_source_project_is_removed(runtime):
    r=runtime;source=create_project(r);n,_,_=create_node(r,source,'image');imported(r,source,n['id'],png())
    asset=r.projects.read(source)['assets'][0];pid=create_project(r)
    command=request(pid,'nodes.add_assets',{'sourceProjectId':source,'items':[{'asset':{k:asset[k] for k in ('kind','fingerprint')}|{'assetId':asset['id']},'position':{'x':0,'y':0}}]})
    receipt=ok(r.commands.submit(command));before=r.projects.read(pid);nid=receipt['location']['nodeId']
    content=before['assets'][0];ok(recover(r,pid)[0])
    (r.projects.store.directory(source)/'assets'/asset['id']).unlink()
    r.projects.close(pid);ok(recover(r,pid,'redo')[0])
    assert get(r,pid,nid)['currentResultVersionId']==before['nodes'][0]['currentResultVersionId']
    assert r.projects.read(pid)['assets']==before['assets']
    assert b''.join(r.assets.open_content(pid,content['id']).chunks())==png()


def test_undo_first_import_can_start_a_generation_branch_without_discarding_history(runtime):
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'image')
    imported(r,pid,n['id'],png());uploaded=get(r,pid,n['id'])['currentResultVersionId']
    ok(recover(r,pid)[0]);n=get(r,pid,n['id'])
    ok(r.commands.submit(request(pid,'generation.save',{'nodeId':n['id'],'specId':None,
        'promptParts':[{'type':'text','text':'a new creation branch'}],'modelBinding':None,
        'parameterSchemaKey':None,'parameters':{}},[version(n)])))
    state=r.projects.read(pid);assert state['nodes'][0]['binding']['generationSpecId'] is not None
    assert state['nodes'][0]['currentResultVersionId'] is None and state['resultVersions'][0]['id']==uploaded
    # Historical bytes remain available, but selecting an incompatible result
    # must still respect the active node mode.
    result=r.commands.submit(request(pid,'node.select_result',{'nodeId':n['id'],'resultVersionId':uploaded},[version(get(r,pid,n['id']))]))
    assert result['outcome']=='rejected' and result['error']['code']=='INVALID_ARGUMENT'
    assert get(r,pid,n['id'])['currentResultVersionId'] is None
    ok(recover(r,pid)[0]);assert get(r,pid,n['id'])['binding']['role']=='empty'
    ok(recover(r,pid,'redo')[0]);assert get(r,pid,n['id'])['binding']['generationSpecId'] is not None
    assert len(r.projects.read(pid)['assets'])==1 and not r.projects.read(pid)['jobs']


def test_presentation_undo_does_not_require_unmodified_selected_file(runtime):
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'image');imported(r,pid,n['id'],png())
    aid=r.projects.read(pid)['assets'][0]['id'];(r.projects.store.directory(pid)/'assets'/aid).unlink()
    edit(r,pid,n['id'],'node.set_lock',locked=True)
    ok(recover(r,pid)[0]);assert not get(r,pid,n['id'])['locked']
    edit(r,pid,n['id'],'node.move',x=100,y=200)
    ok(recover(r,pid)[0]);assert get(r,pid,n['id'])['presentation']['x']==n['presentation']['x']
    ok(recover(r,pid,'redo')[0]);assert get(r,pid,n['id'])['presentation']['x']==100


def test_nested_group_dissolve_recovery_keeps_world_positions_and_children(runtime):
    r=runtime;pid=create_project(r);n,_,_=create_node(r,pid,'text')
    edit(r,pid,n['id'],'node.move',x=25,y=35)
    ok(r.commands.submit(request(pid,'group.create',{'title':'parent','parentGroupId':None,
        'position':{'x':100,'y':200},'nodeIds':[]})))
    parent=r.projects.read(pid)['groups'][0]
    ok(r.commands.submit(request(pid,'group.create',{'title':'child','parentGroupId':parent['id'],
        'position':{'x':30,'y':40},'nodeIds':[n['id']]},[version(parent,'group'),version(get(r,pid,n['id']))])))
    state=r.projects.read(pid);child=next(g for g in state['groups'] if g['id']!=parent['id'])
    ok(r.commands.submit(request(pid,'node.set_group',{'nodeId':n['id'],'groupId':parent['id']},
        [version(get(r,pid,n['id'])),version(parent,'group')])))
    before=logical(r.projects.read(pid));n=get(r,pid,n['id'])
    ok(r.commands.submit(request(pid,'group.delete',{'groupId':parent['id']},
        [version(parent,'group'),version(child,'group'),version(n)])))
    after=logical(r.projects.read(pid))
    assert after['groups'][0]['parentGroupId'] is None
    assert after['groups'][0]['position']=={'x':130,'y':240}
    assert after['nodes'][0]['presentation']['groupId'] is None
    for _ in range(2):
        ok(recover(r,pid)[0]);assert logical(r.projects.read(pid))==before
        ok(recover(r,pid,'redo')[0]);assert logical(r.projects.read(pid))==after


def test_import_restores_incoming_reference_tokens_and_original_empty_binding(runtime):
    r=runtime;pid=create_project(r);source,_,_=create_node(r,pid,'text');target,_,_=create_node(r,pid,'image')
    ok(r.commands.submit(request(pid,'reference.add',{'sourceNodeId':source['id'],'targetNodeId':target['id'],
        'role':'reference'},[version(get(r,pid,target['id']))])))
    state=r.projects.read(pid);spec=state['generationSpecs'][0];ref=state['references'][0]
    ok(r.commands.submit(request(pid,'generation.save',{'nodeId':target['id'],'specId':spec['id'],
        'promptParts':[{'type':'text','text':'use '},{'type':'reference','referenceId':ref['id']}],
        'modelBinding':None,'parameterSchemaKey':None,'parameters':{}},
        [version(get(r,pid,target['id'])),version(spec,'generation_spec')])))
    before=logical(r.projects.read(pid));upload=r.assets.upload(pid,'image',BytesIO(png(20,40)))
    preview=r.queries.execute({'contractVersion':1,'projectId':pid,'query':'node.import_file_preview',
        'payload':{'nodeId':target['id'],'importToken':upload['importToken'],'name':'replacement.png'}})
    ok(r.commands.submit(request(pid,'node.import_file',{'nodeId':target['id'],'importToken':upload['importToken'],
        'name':'replacement.png','incomingPolicy':'remove_confirmed','impactFingerprint':preview['impactFingerprint']},
        preview['expectedVersions'])))
    after=logical(r.projects.read(pid));assert after['references']==[]
    for _ in range(2):
        ok(recover(r,pid)[0]);assert logical(r.projects.read(pid))==before
        ok(recover(r,pid,'redo')[0]);assert logical(r.projects.read(pid))==after
    assert len(r.projects.read(pid)['assets'])==1 and not r.projects.read(pid)['jobs']
