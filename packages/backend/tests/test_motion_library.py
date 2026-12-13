"""Real immutable catalog, independent binary ownership, atomic receipts and races."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from opendirector_contracts import ContractCatalog, ContractError
from opendirector_contracts.catalog import data_directory
from opendirector_backend.modules.motion_library.service import MotionLibrary, bytes_fingerprint
from opendirector_backend.modules.motion_library.storage import MotionLibraryStore


def uid(): return str(uuid4())
def query(**changes): return dict(dict(contractVersion=1,search='',source='all',after=None,limit=20),**changes)
def sample():
    import json
    return json.loads((data_directory('examples')/'motion.example.json').read_text())['valid'][0]['value']
def request(name='我的分镜',**changes):
    value=dict(contractVersion=1,operationId=uid(),projectId=uid(),nodeId=uid(),resultVersionId=uid(),selectionRevision=1,
               name=name,description='',libraryId=None,expectedVersion=None)
    value.update(changes);return value

def save(lib, req=None, bundle=None): return lib._save(req or request(),bundle or sample(),{}, {})
def get(lib,item):return lib.get(dict(contractVersion=1,libraryId=item['libraryId'],version=item['version']))


@pytest.fixture
def library(tmp_path):return MotionLibrary(MotionLibraryStore(tmp_path/'motions'/'library.sqlite3'),ContractCatalog.builtin())


def test_two_packaged_native_cards_do_not_create_user_storage(library):
    values=library.listing(query())['items']
    assert len(values)==2 and all(v['readOnly'] and v['source']=='builtin' for v in values)
    assert sorted(v['duration']/v['ticksPerSecond'] for v in values)==[5,5.2]
    for item in values:
        value=get(library,item)
        assert value['bundle']['scene']==value['program']['scene']
        assert not value['bundle']['resources']
    assert not library.store.path.exists()


def test_save_replay_reopen_updates_and_delete(library):
    req=request();first=save(library,req)['item']
    assert save(library,req)['item']==first
    other=MotionLibrary(MotionLibraryStore(library.store.path),library.catalog)
    assert get(other,first)['item']==first
    assert library.store.path.stat().st_mode&0o777==0o600
    changed=deepcopy(req);changed['description']='不同请求'
    with pytest.raises(ContractError,match='MOTION_LIBRARY_OPERATION_ID_REUSED'):save(library,changed)
    updated=request(libraryId=first['libraryId'],expectedVersion=1,description='第二版')
    second=save(library,updated)['item']
    assert second['version']==2 and get(library,first)['item']==first
    updated['operationId']=uid()
    with pytest.raises(ContractError,match='MOTION_LIBRARY_VERSION_CONFLICT'):save(library,updated)
    frozen=library.fixed(dict(libraryId=first['libraryId'],version=1))
    delete=dict(contractVersion=1,operationId=uid(),libraryId=first['libraryId'],expectedVersion=2)
    assert library.delete(delete)==library.delete(delete)
    assert save(library,req)['item']==first
    with pytest.raises(ContractError,match='MOTION_LIBRARY_NOT_FOUND'):get(library,first)
    assert frozen['bundle']==sample()
    with library.store.transaction() as db:
        assert db.execute('SELECT COUNT(*) FROM versions').fetchone()[0]==2


def test_names_readonly_and_explicit_update(library):
    builtin=library.listing(query())['items'][0]
    with pytest.raises(ContractError,match='MOTION_LIBRARY_BUILTIN_NAME_CONFLICT'):save(library,request(builtin['name']))
    with pytest.raises(ContractError,match='MOTION_LIBRARY_READ_ONLY'):
        library.delete(dict(contractVersion=1,operationId=uid(),libraryId=builtin['libraryId'],expectedVersion=1))
    first=save(library,request('Café'))['item']
    with pytest.raises(ContractError,match='MOTION_LIBRARY_NAME_CONFLICT'):save(library,request('  CAFE\u0301  '))
    with pytest.raises(ContractError,match='MOTION_LIBRARY_NAME_CHANGED'):
        save(library,request('新名称',libraryId=first['libraryId'],expectedVersion=1))
    assert save(library,request('新名称'))['item']['libraryId']!=first['libraryId']


def test_resources_owned_deduplicated_verified_and_transactional(library,tmp_path):
    from io import BytesIO
    from PIL import Image
    body=BytesIO();Image.new('RGB',(3,2),'red').save(body,format='PNG');raw=body.getvalue()
    aid=uid();ref=dict(assetId=aid,kind='image',fingerprint=bytes_fingerprint(raw))
    bundle=sample();bundle['resources']={'photo':ref}
    bundle['source']=bundle['source'].replace('api.rect("card",0,0,100,60,8,"#c7000b");',
                                             'api.image("card","photo",0,0,100,60);')
    metadata=dict(mimeType='image/png',sizeBytes=len(raw),width=3,height=2,displayAspectRatio=dict(numerator=3,denominator=2),displaySize=dict(width=3,height=2))
    resources={aid:dict(kind='image',fingerprint=ref['fingerprint'],metadata=metadata)}
    origin=tmp_path/'origin.png';origin.write_bytes(raw)
    first=library._save(request(),bundle,resources,{aid:origin.read_bytes()})['item'];origin.unlink()
    second=library._save(request('另一分镜'),bundle,resources,{aid:raw})['item']
    assert library.fixed(dict(libraryId=first['libraryId'],version=1))['blobs'][aid]==raw
    with library.store.transaction() as db:assert db.execute('SELECT COUNT(*) FROM blobs').fetchone()[0]==1
    with pytest.raises(ContractError,match='MOTION_LIBRARY_RESOURCE_MISMATCH'):
        library._save(request('损坏依赖'),bundle,resources,{aid:b'bad'})
    assert library.listing(query())['total']==4
    with library.store.transaction(write=True) as db:db.execute('UPDATE blobs SET content=?',(b'bad',))
    with pytest.raises(ContractError,match='MOTION_LIBRARY_CONTENT_CORRUPT'):get(library,second)


def test_concurrent_original_request_creates_one_version(library):
    gate=Barrier(2);req=request()
    def act(_):
        lib=MotionLibrary(MotionLibraryStore(library.store.path),library.catalog);gate.wait()
        return save(lib,req)
    with ThreadPoolExecutor(2) as pool:values=list(pool.map(act,range(2)))
    assert values[0]==values[1] and library.listing(query())['total']==3


def test_cursor_stale_and_unknown_fields_rejected(library):
    q=query();q['limit']=1;cursor=library.listing(q)['nextCursor'];save(library)
    q['after']=cursor
    with pytest.raises(ContractError,match='MOTION_LIBRARY_CURSOR_STALE'):library.listing(q)
    req=request();req['source']='builtin'
    with pytest.raises(ContractError,match='SCHEMA_VALIDATION_FAILED'):save(library,req)


from .test_motion import runtime, new_node, edit, query as project_query, working_edit, image_bundle


def test_both_hosts_save_current_formal_content_and_reject_dirty_or_stale(runtime):
    r=runtime;pid,nid=new_node(r);bundle,asset=image_bundle(r,pid)
    edit(r,pid,nid,dict(key='save',bundle=bundle))
    node=project_query(r,pid,'node.get',nodeId=nid)['node']
    req=request(projectId=pid,nodeId=nid,resultVersionId=node['currentResultVersionId'],selectionRevision=node['selectionRevision'])
    before=r.projects.read(pid)
    item=r.motion_library.save(req)['item']
    assert r.projects.read(pid)==before
    fixed=r.motion_library.fixed(dict(libraryId=item['libraryId'],version=1))
    assert fixed['bundle']==bundle and asset['id'] in fixed['blobs']
    working_edit(r,pid,nid,dict(key='move',layerId='card',start=30*1176000))
    assert r.motion_library.save(req)['item']==item  # Replay precedes current dirty state.
    req['operationId']=uid()
    with pytest.raises(ContractError,match='MOTION_DRAFT_PENDING'):r.motion_library.save(req)
    working_edit(r,pid,nid,dict(key='publish'))
    with pytest.raises(ContractError,match='VERSION_CONFLICT'):r.motion_library.save(req)


def add_request(pid,item):
    return dict(contractVersion=1,projectId=pid,operationId=uid(),command='motion.library_add',expectedVersions=[],
                payload=dict(libraryId=item['libraryId'],version=item['version'],position=dict(x=100,y=120)))


def test_both_hosts_instantiate_native_card_as_independent_clean_node(runtime):
    r=runtime;pid=r.projects.create('从库添加')['id'];item=r.motion_library.listing(query())['items'][0]
    req=add_request(pid,item);out=r.commands.submit(req)
    assert out['outcome']=='applied',out
    assert r.commands.submit(req)==out
    value=project_query(r,pid,'motion.get',nodeId=out['location']['nodeId'],scope='working')
    assert value['bundle']==r.motion_library.get(dict(contractVersion=1,libraryId=item['libraryId'],version=1))['bundle']
    assert not value['working']['dirty'] and value['working']['undoCount']==0
    state=r.projects.read(pid)
    assert len(state['nodes'])==1 and len(state['resultVersions'])==1 and state['jobs']==[] and state['references']==[]
    assert not list((r.projects.store.directory(pid)/'staging'/'motion-library').glob('*.json'))
    from .test_canvas_history import recover
    undone,_=recover(r,pid);assert undone['outcome']=='applied',undone
    assert not r.projects.read(pid)['nodes']
    redone,_=recover(r,pid,'redo');assert redone['outcome']=='applied',redone
    restored=project_query(r,pid,'motion.get',nodeId=out['location']['nodeId'],scope='working')
    assert restored['bundle']==value['bundle'] and not restored['working']['dirty']


def test_both_hosts_resource_remapping_survives_library_delete_and_source_loss(runtime):
    r=runtime;pid,nid=new_node(r);bundle,asset=image_bundle(r,pid);edit(r,pid,nid,dict(key='save',bundle=bundle))
    node=project_query(r,pid,'node.get',nodeId=nid)['node']
    req=request(projectId=pid,nodeId=nid,resultVersionId=node['currentResultVersionId'],selectionRevision=node['selectionRevision'])
    item=r.motion_library.save(req)['item'];target=r.projects.create('独立目标')['id'];add=add_request(target,item)
    receipt=r.commands.submit(add);assert receipt['outcome']=='applied',receipt
    target_id=receipt['location']['nodeId'];value=project_query(r,target,'motion.get',nodeId=target_id)['bundle']
    assert value['resources']['photo']['assetId']!=asset['id']
    assert value['resources']['photo']['fingerprint']==asset['fingerprint']
    r.motion_library.delete(dict(contractVersion=1,operationId=uid(),libraryId=item['libraryId'],expectedVersion=1))
    r.projects.close(pid)
    import shutil
    shutil.rmtree(r.projects.store.directory(pid))
    assert project_query(r,target,'motion.get',nodeId=target_id)['bundle']==value
    assert r.commands.submit(add)==receipt
    content=r.assets.open_content(target,value['resources']['photo']['assetId'])
    try:assert content.handle.read()
    finally:content.close()


def test_both_hosts_prepared_add_recovers_after_library_delete_without_duplication(runtime):
    from opendirector_backend.kernel.commands import request_fingerprint
    r=runtime;pid=r.projects.create('恢复添加')['id'];item=r.motion_library.listing(query())['items'][1];req=add_request(pid,item)
    definition=r.commands.definitions['motion.library_add'];plan=definition.prepare(req,request_fingerprint(req))
    assert not r.projects.read(pid)['nodes']
    reports=r.assets.recover(pid,r.commands,resume=False)['items']
    assert any(v['operationId']==req['operationId'] and v['status']=='pending' for v in reports)
    assert not any(v['code']=='UNREGISTERED_FILE' for v in reports)
    reports=r.assets.recover(pid,r.commands,resume=True)['items']
    assert any(v['operationId']==req['operationId'] and v['status']=='resumed' for v in reports)
    assert len(r.projects.read(pid)['nodes'])==1
    assert r.commands.submit(req)['location']['nodeId']==plan['nodeId']


def set_library_prompt(r,pid,nid,items):
    base=project_query(r,pid,'generation.get',nodeId=nid);spec=base['spec']
    return r.commands.submit(dict(contractVersion=1,projectId=pid,operationId=uid(),command='generation.save',expectedVersions=base['expectedVersions'],
        payload=dict(nodeId=nid,specId=spec['id'],promptParts=[dict(type='text',text='参考改编，内容介绍OpenDirector'),
            *[dict(type='motion_library',libraryId=item['libraryId'],version=item['version']) for item in items]],
            **{k:spec[k] for k in ['modelBinding','parameterSchemaKey','parameters']})))


def test_both_hosts_library_reference_is_structured_without_extra_nodes_and_keeps_target_parameters(runtime):
    from .test_motion_generation_inputs import enable_admission,admission,frozen,context
    from .test_text_generation import configure
    from .test_motion_stage2 import bind
    from opendirector_backend.modules.motion.authoring import messages
    r=runtime;configure(r);enable_admission(r);pid,nid=new_node(r);bind(r,pid,nid,dict(ratio='9:16',duration=8,resolution='720p'))
    items=r.motion_library.listing(query())['items']
    assert set_library_prompt(r,pid,nid,[*items,items[0]])['outcome']=='applied'
    state=r.projects.read(pid)
    assert len(state['nodes'])==1 and state['references']==[] and len(state['assets'])==2
    assert admission(r,pid,nid)['outcome']=='accepted'
    snapshot=frozen(r,pid);rows=snapshot['resolvedInputs']
    assert len(rows)==2 and all(row['sourceTrace']['nodeId'] is None and 'library' in row['sourceTrace'] for row in rows)
    assert snapshot['configuration']['motionGeneration']['output']['width']==720
    assert snapshot['configuration']['motionGeneration']['output']['duration']==8*35280000
    payload=messages(context(r,pid,snapshot))
    text=str(payload)
    assert all(item['name'] in text for item in items)
    assert 'motion.author.v1' in text


def test_both_hosts_library_dependency_is_owned_and_accepted_task_survives_catalog_delete(runtime):
    from .test_motion_generation_inputs import enable_admission,admission,frozen,context
    from .test_text_generation import configure
    from .test_motion_stage2 import bind
    from opendirector_backend.modules.motion.authoring import messages
    r=runtime;configure(r);enable_admission(r);source,nid=new_node(r);bundle,asset=image_bundle(r,source);edit(r,source,nid,dict(key='save',bundle=bundle))
    node=project_query(r,source,'node.get',nodeId=nid)['node']
    item=r.motion_library.save(request(projectId=source,nodeId=nid,resultVersionId=node['currentResultVersionId'],selectionRevision=node['selectionRevision']))['item']
    pid,target=new_node(r);bind(r,pid,target)
    assert set_library_prompt(r,pid,target,[item])['outcome']=='applied'
    assert len(r.projects.read(pid)['nodes'])==1
    assert admission(r,pid,target)['outcome']=='accepted'
    snapshot=frozen(r,pid)
    assert len(snapshot['resolvedInputs'])==2
    dependency=next(v for v in snapshot['resolvedInputs'] if v['role']=='motion.resource')
    assert dependency['asset']['assetId']!=asset['id'] and dependency['asset']['fingerprint']==asset['fingerprint']
    r.motion_library.delete(dict(contractVersion=1,operationId=uid(),libraryId=item['libraryId'],expectedVersion=1))
    payload=messages(context(r,pid,snapshot))
    assert '当前动效内容' in str(payload) and not any(b.get('type')=='image_url' for m in payload if isinstance(m['content'],list) for b in m['content'])
    with pytest.raises(ContractError,match='MOTION_LIBRARY_NOT_FOUND'):
        r.admissions.basis(r.projects.read(pid),dict(nodeId=target,specId=snapshot['configuration']['spec']['id'],source='generation'))


def test_both_hosts_completed_generation_adopts_and_records_deleted_library_reference(runtime):
    import json
    from .test_motion_generation_publication import prepare,start
    from .test_motion_stage4_outputs import wait
    from .test_models import sse
    from .motion_author_fixtures import author
    from tests.support.motion_samples import sample as artwork
    from .test_motion import query as project_query
    r=runtime;item=r.motion_library._save(request(),sample(),{}, {})['item'];calls=[]
    def respond(req):
        calls.append(json.loads(req.content))
        r.motion_library.delete(dict(contractVersion=1,operationId=uid(),libraryId=item['libraryId'],expectedVersion=1))
        return sse(json.dumps(author(artwork('brand'))))
    pid,nid,_,_=prepare(r,respond)
    assert set_library_prompt(r,pid,nid,[item])['outcome']=='applied'
    jid,_=start(r,pid,nid);job=wait(r,pid,jid,{'succeeded','failed','interrupted'})
    assert job['status']=='succeeded',(job,r.jobs.issues)
    state=r.projects.read(pid);node=next(n for n in state['nodes'] if n['id']==nid)
    assert len(calls)==1 and node['currentResultVersionId']==job['outputs'][0]['resultVersionId']
    detail=project_query(r,pid,'node.result_detail',nodeId=nid,resultVersionId=node['currentResultVersionId'])
    assert detail['evidenceState']=='recorded' and detail['comparison']['state']=='matched'
    source=detail['historicalInputs'][0]
    assert source['sourceNodeId'] is None and source['sourceNodeState']=='library'
    assert source['sourceLibrary']==dict(libraryId=item['libraryId'],version=1) and source['assetStatus']=='available'
