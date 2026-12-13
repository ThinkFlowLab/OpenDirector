"""Eight real public tool bridges, controlled call batches, isolated projects."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from io import BytesIO
import json
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import pytest

from opendirector_contracts import ContractError
from opendirector_backend.modules.assistant.tool_bridge import ToolBridge
from opendirector_backend.modules.assistant.rules import DEFAULT_BUDGET
from opendirector_local.bootstrap import create_runtime


def uid():return str(uuid4())


@pytest.fixture
def h():
    r=create_runtime(generation_adapters=())
    pid=r.projects.create('M8-02 工具验收')['id'];s=r.assistant
    session=s.create_session(pid)
    try:yield dict(r=r,s=s,pid=pid,session=session,bridge=r.agent_tools)
    finally:r.jobs.stop();r.archives.close();r.processes.shutdown();r.projects.close_all()


def start(h, *, mode='write', tools=None, budget=None):
    binding=h['bridge'].registry.binding()
    run=h['s'].accept(dict(contractVersion=1,projectId=h['pid'],sessionId=h['session']['sessionId'],requestId=uid(),
        text='读取方向，创建分镜并保存正文。',references=[],previousRunId=None),
        model=dict(modelId=uid(),connectionId=uid(),modelRevision=1,providerId='deepseek',modelName='controlled'),
        tool_catalog=binding,authorization=dict(mode=mode,toolNames=binding['toolNames'] if tools is None else tools),budget=budget)
    run=h['s'].transition(h['pid'],run['runId'],'running',expected_revision=run['revision'])
    h['run']=run
    return run


def pending(h,name,args=None,*,raw=None,refs=None):
    run=h['run'];reg=h['bridge'].registry;s=h['s'];pid=h['pid']
    step=s.begin_model(pid,run['runId'],dict(contextEpoch=0,messages=[],basisRefs=[],skillEvidenceIds=[],toolCatalogVersion=reg.binding()['version']))
    call=dict(providerCallId='test-provider-id',name=name,arguments=raw if raw is not None else json.dumps(args,ensure_ascii=False),
        basisRefs=reg.basis_refs(args or {}) if refs is None else refs)
    return s.complete_model(pid,run['runId'],step['id'],response=dict(text='',reasoning='',providerFields={},usage={}),tools=[call])[0]


def invoke(h,name,args=None,**kwargs):
    c=pending(h,name,args or {},**kwargs)
    return h['bridge'].execute(h['pid'],h['run']['runId'],c['id'])


def records(h,kind):
    return h['s'].query(dict(contractVersion=1,projectId=h['pid'],query='agent.run.records',
        payload=dict(runId=h['run']['runId'],kind=kind,after=0,limit=100)))['items']


def command(h,name,payload,versions=()):
    return h['r'].commands.submit(dict(contractVersion=1,projectId=h['pid'],operationId=uid(),command=name,
        expectedVersions=list(versions),payload=payload),origin='ui')


def node(h,nid):return next(n for n in h['r'].projects.read(h['pid'])['nodes'] if n['id']==nid)
def version(n):return dict(objectType='node',id=n['id'],revision=n['revision'])


def create(h,title='分镜'):
    out=invoke(h,'node_create',dict(kind='text',title=title))
    assert out['status']=='succeeded',out
    assert out['basisRef'] is not None,out
    return out


def save(h,created,text):
    out=invoke(h,'text_save',dict(nodeId=created['location']['nodeId'],basisRef=created['basisRef'],text=text))
    assert out['status']=='succeeded',out
    return out


def test_all_eight_tools_share_real_content_history_and_public_receipts(h):
    start(h)
    made=create(h);first=save(h,made,'第一版分镜内容')
    nid=made['location']['nodeId'];old=first['location']['resultVersionId']
    read=invoke(h,'node_read',dict(nodeId=nid))
    assert read['status']=='succeeded',read
    assert read['data']['content']['text']=='第一版分镜内容'
    second=invoke(h,'text_save',dict(nodeId=nid,basisRef=read['basisRef'],text='第二版分镜内容'))
    assert second['status']=='succeeded',second
    before=h['r'].projects.read(h['pid'])
    found=invoke(h,'node_search',dict(search='分镜',kind='text'))
    assert found['data']['items'][0]['nodeId']==nid
    overview=invoke(h,'project_overview')
    assert overview['data']['counts']=={'text':1} and overview['data']['assetCount']==2
    history=invoke(h,'node_history',dict(mode='list',nodeId=nid))
    assert len(history['data']['items'])==2
    detail=invoke(h,'node_history',dict(mode='detail',nodeId=nid,resultVersionId=old))
    assert detail['data']['content']['text']=='第一版分镜内容'
    assets=invoke(h,'asset_search',dict(kind='text'))
    assert len(assets['data']['items'])==2
    asset=invoke(h,'asset_read',dict(assetId=assets['data']['items'][0]['assetId']))
    assert asset['data']['content']['text']=='第一版分镜内容' and asset['data']['usages']
    assert 'storageKey' not in json.dumps(asset) and 'apiKey' not in json.dumps(overview)
    assert h['r'].projects.read(h['pid'])==before
    links=records(h,'operation_link')
    assert len(links)==3 and all(l['status']=='settled' for l in links)
    for link in links:
        formal=h['r'].commands.operation(dict(contractVersion=1,projectId=h['pid'],query='operation.get',payload={'operationId':link['operationId']}))
        assert formal['receipt']==link['receipt']
    assert {c['intent']['name'] for c in records(h,'tool_call')}==set(h['bridge'].registry.binding()['toolNames'][:8])


def test_registry_is_self_contained_and_has_no_shell_or_cli_import(h):
    catalog=h['bridge'].registry.describe()
    assert len(catalog['tools'])==51
    assert sum(t['mode']=='read' for t in catalog['tools'])==26
    assert '$ref' not in json.dumps([t['inputSchema'] for t in catalog['tools']])
    assert all(t['inputSchema']['type']=='object' for t in catalog['tools'])
    assert all('position' not in t['inputSchema'].get('properties',{}) for t in catalog['tools'])
    assert not set(h['bridge'].registry.binding()['toolNames'])&{'node_move','canvas_layout','node_rename','history_select_action','execute_command'}


@pytest.mark.parametrize('name,args,raw',[
    ('node_move',{},None),('canvas_layout',{},None),('node_rename',{},None),('history_select_action',{},None),
    ('execute_command',{'command':'nodes.delete'},None),
    ('node_create',{'kind':'timeline'},None),
    ('node_create',{'kind':'text','x':5},None),
    ('node_create',{'kind':'text','position':{'x':0,'y':0}},None),
    ('node_create',{'kind':'text','projectId':'foreign'},None),
    ('node_create',{'kind':'text','operationId':uid()},None),
    ('node_create',None,'{"kind":"text","kind":"image"}'),
    ('node_create',None,'{"kind":"text"'),
    ('node_search',None,'{"limit":NaN}'),
    ('node_create',{'kind':'text','apiKey':'must-not-echo'},None),
])
def test_removed_tools_and_invalid_arguments_never_modify_project(h,name,args,raw):
    start(h);before=h['r'].projects.read(h['pid'])
    out=invoke(h,name,args,raw=raw)
    assert out['status']=='rejected',out
    assert 'must-not-echo' not in json.dumps(out)
    assert h['r'].projects.read(h['pid'])==before and records(h,'operation_link')==[]


@pytest.mark.parametrize('mode,tools',[('read',None),('write',['node_read'])])
def test_authorization_cannot_be_expanded_by_tool_or_skill(h,mode,tools):
    start(h,mode=mode,tools=tools)
    out=invoke(h,'node_create',dict(kind='text'))
    assert out['status']=='rejected' and out['error']['code']=='AGENT_TOOL_SCOPE'
    assert not h['r'].projects.read(h['pid'])['nodes']


def test_text_save_preserves_format_and_noop_has_no_history_or_assets(h):
    start(h);made=create(h)
    first=invoke(h,'text_save',dict(nodeId=made['location']['nodeId'],basisRef=made['basisRef'],text='# 正文',format='markdown'))
    before=h['r'].projects.read(h['pid'])
    again=invoke(h,'text_save',dict(nodeId=made['location']['nodeId'],basisRef=first['basisRef'],text='# 正文'))
    assert again['status']=='succeeded' and again['data']['noChange']
    assert h['r'].projects.read(h['pid'])==before
    assert invoke(h,'node_read',dict(nodeId=made['location']['nodeId']))['data']['content']['format']=='markdown'


def test_external_edit_conflicts_and_never_rebases_the_saved_intent(h):
    start(h);made=create(h);nid=made['location']['nodeId']
    assert command(h,'node.rename',dict(nodeId=nid,title='用户改名'),[version(node(h,nid))])['outcome']=='applied'
    before=h['r'].projects.read(h['pid'])
    out=invoke(h,'text_save',dict(nodeId=nid,basisRef=made['basisRef'],text='不得覆盖'))
    assert out['status']=='rejected' and out['error']['code']=='VERSION_CONFLICT',out
    assert h['r'].projects.read(h['pid'])['nodes']==before['nodes']
    assert not h['r'].projects.read(h['pid'])['assets']
    assert records(h,'operation_link')[-1]['envelope']['expectedVersions'][0]['revision']==1


def test_locked_text_is_rejected_by_public_rules(h):
    start(h);made=create(h);nid=made['location']['nodeId']
    command(h,'node.set_lock',dict(nodeId=nid,locked=True),[version(node(h,nid))])
    current=invoke(h,'node_read',dict(nodeId=nid))
    out=invoke(h,'text_save',dict(nodeId=nid,basisRef=current['basisRef'],text='不应保存'))
    assert out['status']=='rejected' and out['error']['code']=='NODE_LOCKED',out
    assert not h['r'].projects.read(h['pid'])['assets']


def test_historical_or_wrong_node_basis_cannot_authorize_overwrite(h):
    start(h);a=create(h,'甲');first=save(h,a,'正文');b=create(h,'乙')
    wrong=invoke(h,'text_save',dict(nodeId=b['location']['nodeId'],basisRef=a['basisRef'],text='错误'))
    assert wrong['status']=='failed' and wrong['error']['code']=='AGENT_BASIS_INVALID'
    hist=invoke(h,'node_history',dict(mode='detail',nodeId=a['location']['nodeId'],resultVersionId=first['location']['resultVersionId']))
    wrong=invoke(h,'text_save',dict(nodeId=a['location']['nodeId'],basisRef=hist['basisRef'],text='错误'))
    assert wrong['error']['code']=='AGENT_BASIS_INVALID'


def test_other_project_node_asset_and_run_basis_are_rejected(h):
    start(h);made=create(h);saved=save(h,made,'正文')
    other=h['r'].projects.create('其他工程')['id']
    copyh={**h,'pid':other,'session':h['s'].create_session(other)};start(copyh)
    nid=made['location']['nodeId'];aid=h['r'].projects.read(h['pid'])['assets'][0]['id']
    assert invoke(copyh,'node_read',dict(nodeId=nid))['status']=='failed'
    assert invoke(copyh,'asset_read',dict(assetId=aid))['status']=='failed'
    out=invoke(copyh,'text_save',dict(nodeId=nid,basisRef=saved['basisRef'],text='跨工程'))
    assert out['status']=='rejected' and out['error']['code']=='AGENT_RECORD_NOT_FOUND'
    assert not h['r'].projects.read(other)['nodes']


def test_host_places_new_nodes_and_does_not_move_existing_nodes(h):
    start(h);a=create(h,'一');first=node(h,a['location']['nodeId'])
    b=invoke(h,'node_create',dict(kind='text',title='二',anchor=dict(nodeId=first['id'],basisRef=a['basisRef'])))
    c=invoke(h,'node_create',dict(kind='text',title='三',anchor=dict(nodeId=first['id'],basisRef=a['basisRef'])))
    assert b['status']==c['status']=='succeeded'
    assert node(h,first['id'])==first
    positions=[node(h,o['location']['nodeId'])['presentation'] for o in [a,b,c]]
    for i,p in enumerate(positions):
        for q in positions[i+1:]:
            assert p['x']+p['width']<=q['x'] or q['x']+q['width']<=p['x'] or p['y']+p['height']<=q['y'] or q['y']+q['height']<=p['y']


def test_lost_write_response_is_unknown_and_never_recomputed_or_replayed(h,monkeypatch):
    start(h);actual=h['r'].commands.submit;seen=[]
    def lost(command,**kwargs):
        seen.append(deepcopy(command));actual(command,**kwargs);raise OSError('response lost')
    monkeypatch.setattr(h['r'].commands,'submit',lost)
    c=pending(h,'node_create',dict(kind='text'))
    out=h['bridge'].execute(h['pid'],h['run']['runId'],c['id'])
    assert out['status']=='unknown' and len(seen)==1
    assert len(h['r'].projects.read(h['pid'])['nodes'])==1
    assert records(h,'operation_link')[0]['envelope']==seen[0]
    assert records(h,'operation_link')[0]['status']=='unknown'
    fresh=ToolBridge(h['s'],h['r'].queries,h['r'].commands,h['r'].assets,h['r'].nodes)
    assert fresh.execute(h['pid'],h['run']['runId'],c['id'])==out and len(seen)==1
    # The unresolved call blocks subsequent dispatch; no second node is made.
    with pytest.raises(ContractError,match='AGENT_UNSETTLED_WORK'):pending(h,'node_create',dict(kind='text'))


def test_stop_before_dispatch_and_at_prepared_write_gate(h,monkeypatch):
    start(h);prepare=h['s'].prepare_operation
    def stop(*args,**kwargs):
        value=prepare(*args,**kwargs);h['s'].request_stop(h['pid'],h['run']['runId']);return value
    monkeypatch.setattr(h['s'],'prepare_operation',stop)
    out=invoke(h,'node_create',dict(kind='text'))
    assert out['status']=='not_executed' and not h['r'].projects.read(h['pid'])['nodes']
    assert records(h,'operation_link')[0]['status']=='prepared'


def test_stopping_during_committed_write_preserves_real_success(h,monkeypatch):
    start(h);submit=h['r'].commands.submit
    def stopping(*args,**kwargs):
        receipt=submit(*args,**kwargs);h['s'].request_stop(h['pid'],h['run']['runId']);return receipt
    monkeypatch.setattr(h['r'].commands,'submit',stopping)
    out=invoke(h,'node_create',dict(kind='text'))
    assert out['status']=='succeeded' and out['basisRef'] is None,out
    assert len(h['r'].projects.read(h['pid'])['nodes'])==1 and records(h,'operation_link')[0]['status']=='settled'


def test_same_call_concurrent_execution_submits_once_and_returns_cached_result(h,monkeypatch):
    start(h);submit=h['r'].commands.submit;entered=Event();release=Event();seen=[]
    def blocked(*args,**kwargs):
        seen.append(args[0]);entered.set();assert release.wait(5);return submit(*args,**kwargs)
    monkeypatch.setattr(h['r'].commands,'submit',blocked)
    c=pending(h,'node_create',dict(kind='text'));args=(h['pid'],h['run']['runId'],c['id'])
    with ThreadPoolExecutor(1) as pool:
        first=pool.submit(h['bridge'].execute,*args)
        try:
            assert entered.wait(5)
            with pytest.raises(ContractError,match='AGENT_CALL_IN_PROGRESS'):h['bridge'].execute(*args)
        finally:release.set()
        result=first.result(10)
    assert result['status']=='succeeded' and len(seen)==1
    assert h['bridge'].execute(*args)==result and len(seen)==1


def test_long_text_and_search_pages_are_complete_and_bounded(h):
    start(h,budget={**DEFAULT_BUDGET,'toolCalls':100})
    a=create(h);body=('引号"和换行\n🙂'*600)
    save(h,a,body);nid=a['location']['nodeId'];seen='';offset=0
    while True:
        out=invoke(h,'node_read',dict(nodeId=nid,offset=offset,limit=4096))
        assert out['status']=='succeeded',out
        assert len(json.dumps(out,ensure_ascii=False).encode())<=16384
        page=out['data']['content'];seen+=page['text']
        if page['nextOffset'] is None:break
        offset=page['nextOffset']
    assert seen==body
    for name in ['二','三']:create(h,name)
    found=[];args={'limit':1}
    while True:
        out=invoke(h,'node_search',args);assert out['status']=='succeeded',out
        found.extend(i['nodeId'] for i in out['data']['items'])
        if out['data']['nextCursor'] is None:break
        args={'limit':1,'cursor':out['data']['nextCursor']}
    assert len(found)==len(set(found))==3


def test_search_cursor_filter_and_external_change_are_not_silently_rebased(h):
    start(h);create(h,'甲');create(h,'乙')
    first=invoke(h,'node_search',dict(limit=1));cursor=first['data']['nextCursor']
    invalid=invoke(h,'node_search',dict(search='different',cursor=cursor))
    assert invalid['error']['code']=='AGENT_CURSOR_INVALID'
    create(h,'丙')
    stale=invoke(h,'node_search',dict(cursor=cursor))
    assert stale['error']['code']=='SNAPSHOT_CHANGED'


def test_selected_history_change_cannot_be_overwritten_with_old_basis(h):
    start(h);made=create(h);first=save(h,made,'旧版');second=save(h,first,'新版');nid=made['location']['nodeId']
    changed=command(h,'node.select_result',dict(nodeId=nid,resultVersionId=first['location']['resultVersionId']),[version(node(h,nid))])
    assert changed['outcome']=='applied'
    out=invoke(h,'text_save',dict(nodeId=nid,basisRef=second['basisRef'],text='过期意图'))
    assert out['error']['code']=='VERSION_CONFLICT'
    assert node(h,nid)['currentResultVersionId']==first['location']['resultVersionId']


def test_group_movement_invalidates_anchor_but_does_not_block_text_save(h):
    start(h);made=create(h);nid=made['location']['nodeId']
    grouped=command(h,'group.create',dict(title='分组',position=dict(x=400,y=200),parentGroupId=None,nodeIds=[nid]),[version(node(h,nid))])
    assert grouped['outcome']=='applied'
    read=invoke(h,'node_read',dict(nodeId=nid))
    g=h['r'].projects.read(h['pid'])['groups'][0]
    moved=command(h,'group.move',dict(groupId=g['id'],x=800,y=400),[dict(objectType='group',id=g['id'],revision=g['revision'])])
    assert moved['outcome']=='applied'
    out=invoke(h,'node_create',dict(kind='text',anchor=dict(nodeId=nid,basisRef=read['basisRef'])))
    assert out['status']=='rejected' and out['error']['code']=='VERSION_CONFLICT',out
    saved=invoke(h,'text_save',dict(nodeId=nid,basisRef=read['basisRef'],text='内容编辑不依赖分组位置'))
    assert saved['status']=='succeeded',saved


def test_stop_before_any_dispatch_creates_no_operation(h):
    start(h);c=pending(h,'node_create',dict(kind='text'))
    h['s'].request_stop(h['pid'],h['run']['runId'])
    out=h['bridge'].execute(h['pid'],h['run']['runId'],c['id'])
    assert out['status']=='not_executed' and records(h,'operation_link')==[]


def test_stop_between_validation_and_call_claim_is_recorded_without_execution(h,monkeypatch):
    start(h);dispatch=h['s'].dispatch_tool
    def stop(*args,**kwargs):
        h['s'].request_stop(h['pid'],h['run']['runId']);return dispatch(*args,**kwargs)
    monkeypatch.setattr(h['s'],'dispatch_tool',stop)
    result=invoke(h,'node_create',dict(kind='text'))
    assert result['status']=='not_executed' and records(h,'operation_link')==[]


def test_change_of_frozen_catalog_blocks_execution(h,monkeypatch):
    start(h);c=pending(h,'node_create',dict(kind='text'))
    monkeypatch.setitem(h['bridge'].registry._catalog,'version','sha256:'+'0'*64)
    out=h['bridge'].execute(h['pid'],h['run']['runId'],c['id'])
    assert out['status']=='rejected' and out['error']['code']=='AGENT_TOOL_CATALOG_CHANGED'
    assert not h['r'].projects.read(h['pid'])['nodes']


def test_small_result_budget_does_not_turn_committed_write_into_failure(h):
    start(h,budget={**DEFAULT_BUDGET,'toolResultBytes':1024})
    out=invoke(h,'node_create',dict(kind='text',title='长'*250))
    assert out['status']=='succeeded' and out['data'].get('detailRef'),out
    assert len(json.dumps(out,ensure_ascii=False).encode())<=1024
    assert node(h,out['location']['nodeId'])['title']=='长'*250
    assert records(h,'operation_link')[0]['receipt']['outcome']=='applied'


def test_small_budget_keeps_long_query_failure_recordable(h,monkeypatch):
    start(h,budget={**DEFAULT_BUDGET,'toolResultBytes':1024})
    def failed(*args,**kwargs):raise ContractError('TEST_LONG_ERROR','错误原因'*500)
    monkeypatch.setattr(h['r'].queries,'execute',failed)
    result=invoke(h,'project_overview')
    assert result['status']=='failed' and result['error']['code']=='TEST_LONG_ERROR'
    assert len(json.dumps(result,ensure_ascii=False).encode())<=1024
    assert records(h,'tool_call')[0]['result']==result


def test_post_commit_observation_failure_retains_formal_success(h,monkeypatch):
    start(h)
    def failed(*args,**kwargs):raise OSError('read failed after write')
    monkeypatch.setattr(h['bridge'].reads,'node_context',failed)
    out=invoke(h,'node_create',dict(kind='text'))
    assert out['status']=='succeeded' and out['basisRef'] is None
    assert len(h['r'].projects.read(h['pid'])['nodes'])==1


def test_missing_text_file_reports_failure_without_creating_a_version(h):
    start(h);made=create(h);save(h,made,'正文');state=h['r'].projects.read(h['pid'])
    (h['r'].assets.layout(h['pid'])['assets']/state['assets'][0]['id']).unlink()
    out=invoke(h,'node_read',dict(nodeId=made['location']['nodeId']))
    assert out['status']=='failed' and out['error']['code']=='ASSET_FILE_MISSING'
    assert h['r'].projects.read(h['pid'])==state


def test_image_metadata_can_be_read_without_claiming_visual_understanding(h):
    from .test_node_content import png
    start(h)
    receipt=command(h,'node.create',dict(kind='image',position=dict(x=10,y=10)))
    nid=receipt['location']['nodeId']
    upload=h['r'].assets.upload(h['pid'],'image',BytesIO(png(16,9)))
    preview=h['r'].queries.execute(dict(contractVersion=1,projectId=h['pid'],query='node.import_file_preview',payload=dict(nodeId=nid,importToken=upload['importToken'],name='image.png')))
    receipt=command(h,'node.import_file',dict(nodeId=nid,importToken=upload['importToken'],name='image.png',incomingPolicy='reject',impactFingerprint=None),preview['expectedVersions'])
    assert receipt['outcome']=='applied'
    before=h['r'].projects.read(h['pid'])
    out=invoke(h,'node_read',dict(nodeId=nid))
    assert out['status']=='succeeded' and out['data']['content'] is None,out
    assert out['data']['asset']['metadata']['width']==16
    asset=invoke(h,'asset_read',dict(assetId=before['assets'][0]['id']))
    assert asset['status']=='succeeded' and asset['data']['content'] is None
    assert h['r'].projects.read(h['pid'])==before


def test_project_asset_remains_readable_after_origin_node_deleted(h):
    start(h);made=create(h);save(h,made,'可复用素材');nid=made['location']['nodeId']
    state=h['r'].projects.read(h['pid']);aid=state['assets'][0]['id']
    preview=h['r'].queries.execute(dict(contractVersion=1,projectId=h['pid'],query='nodes.delete_preview',payload=dict(nodeIds=[nid])))['impact']
    removed=command(h,'nodes.delete',dict(nodeIds=[nid],impactFingerprint=preview['impactFingerprint']),preview['expectedVersions'])
    assert removed['outcome']=='applied'
    result=invoke(h,'asset_read',dict(assetId=aid))
    assert result['status']=='succeeded' and result['data']['content']['text']=='可复用素材',result
    assert result['data']['origin']['state']=='deleted'


def test_generated_history_preserves_frozen_model_parameters_and_references(h):
    from .test_references import seed_history
    pid,_=seed_history(h['r'])
    h.update(pid=pid,session=h['s'].create_session(pid));start(h)
    state=h['r'].projects.read(pid)
    result=next(r for r in state['resultVersions'] if r['kind']=='generated')
    snapshot=next(s for s in state['inputSnapshots'] if s['id']==result['inputSnapshotId'])
    out=invoke(h,'node_history',dict(mode='detail',nodeId=result['nodeId'],resultVersionId=result['id']))
    assert out['status']=='succeeded',out
    source=out['data']['source']
    assert source['modelName']==snapshot['configuration']['model']['modelId']
    assert source['parameters']==snapshot['configuration']['spec']['parameters']
    assert source['inputs'] and source['evidenceState']=='recorded'
    assert 'publicEndpoint' not in source and h['r'].projects.read(pid)==state


def test_corrupt_basis_fingerprint_cannot_authorize_write(h):
    start(h);made=create(h)
    # Test-only corruption, not an alternate product write path.
    with h['s'].store.transaction(write=True) as db:
        basis=h['s'].store.record(db,h['run']['runId'],made['basisRef'],'read_basis')
        basis['snapshot']['node']['title']='corrupted'
        db.execute('UPDATE records SET value=? WHERE id=?',(json.dumps(basis),basis['id']))
    out=invoke(h,'text_save',dict(nodeId=made['location']['nodeId'],basisRef=made['basisRef'],text='不应执行'))
    assert out['error']['code']=='AGENT_BASIS_INVALID'
    assert not h['r'].projects.read(h['pid'])['assets']


def test_text_read_verifies_the_actual_bytes_against_frozen_asset(h,monkeypatch):
    start(h);made=create(h);save(h,made,'原文');state=h['r'].projects.read(h['pid']);asset=state['assets'][0]
    content=SimpleNamespace(size=6,fingerprint=asset['fingerprint'],handle=BytesIO(b'changed'),close=lambda:None)
    monkeypatch.setattr(h['r'].assets,'open_content',lambda *args,**kwargs:content)
    out=invoke(h,'node_read',dict(nodeId=made['location']['nodeId']))
    assert out['error']['code']=='ASSET_FILE_CORRUPT'
    assert h['r'].projects.read(h['pid'])==state
