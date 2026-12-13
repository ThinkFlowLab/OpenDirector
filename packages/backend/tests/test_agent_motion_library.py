"""Canvas, Agent and retained library inputs share the same public operations."""
import json

import pytest
from opendirector_contracts import ContractError
from .test_motion import runtime, new_node, edit, sample, working_edit
from .test_motion_library import query as listing, request, uid
from .test_agent_generation import agent, ok, invoke
from .test_agent_tools import pending, records
from opendirector_backend.modules.assistant.composer import resolve_parts, check_parts
from opendirector_backend.modules.assistant.recovery import Reconciler


def test_agent_library_read_add_and_readonly_contract(runtime):
    r=runtime;pid,_=new_node(r);h=agent(r,pid)
    before=r.projects.read(pid)
    items=ok(h,'motion_library_list',{})['data']['items'];assert len(items)==2
    args={k:items[0][k] for k in ('libraryId','version')}
    read=ok(h,'motion_library_get',args);assert read['basisRef'] and read['data']['source'] is None
    page=ok(h,'motion_library_get',{**args,'section':'source','limit':128})['data']['source']
    assert page['nextOffset']==128 and page['text']
    assert r.projects.read(pid)==before
    out=ok(h,'motion_library_add',{**args,'basisRef':read['basisRef']})
    assert out['location']['nodeId'] and out['basisRef']
    state=r.projects.read(pid);assert len(state['nodes'])==2 and not state['jobs'] and not state['references']
    assert r.motion_library.get(dict(contractVersion=1,**args))['bundle']==r.motion_library.motions.read(pid,state['resultVersions'][0])
    # Fixed source IDs must never be replaced by another library selection.
    wrong={**args,'libraryId':items[1]['libraryId'],'basisRef':read['basisRef']}
    assert invoke(h,'motion_library_add',wrong)['error']['code']=='AGENT_BASIS_INVALID'


def test_agent_library_save_conflicts_update_and_original_receipt_recovery(runtime,monkeypatch):
    r=runtime;pid,nid=new_node(r);edit(r,pid,nid,dict(key='save',bundle=sample()));h=agent(r,pid)
    basis=ok(h,'node_read',dict(nodeId=nid))['basisRef']
    saved=ok(h,'motion_library_save',dict(nodeId=nid,basisRef=basis,name='助手保存'))['data']['item']
    assert saved['source']=='user'
    conflict=invoke(h,'motion_library_save',dict(nodeId=nid,basisRef=basis,name='助手保存'))
    assert conflict['error']['code']=='MOTION_LIBRARY_NAME_CONFLICT'
    args={k:saved[k] for k in ('libraryId','version')};lib=ok(h,'motion_library_get',args)
    update=dict(nodeId=nid,basisRef=basis,name='助手保存',libraryId=saved['libraryId'],expectedVersion=1)
    assert invoke(h,'motion_library_save',update)['error']['code']=='AGENT_BASIS_INVALID'
    newer=ok(h,'motion_library_save',{**update,'libraryBasisRef':lib['basisRef']})['data']['item'];assert newer['version']==2
    read=ok(h,'motion_library_get',dict(libraryId=newer['libraryId'],version=2))
    original=r.motion_library.delete
    def lost(request):
        original(request)
        raise OSError('controlled lost receipt')
    monkeypatch.setattr(r.motion_library,'delete',lost)
    call=pending(h,'motion_library_delete',dict(libraryId=newer['libraryId'],version=2,basisRef=read['basisRef']))
    out=h['bridge'].execute(pid,h['run']['runId'],call['id']);assert out['status']=='unknown'
    h['s'].request_stop(pid,h['run']['runId'])
    with h['s'].store.transaction() as db:current=h['s'].store.run(db,pid,h['run']['runId'])
    h['s'].transition(pid,current['runId'],'interrupted',expected_revision=current['revision'],reason='controlled')
    Reconciler(h['s'],h['bridge']).reconcile(pid,current['runId'])
    result=records(h,'tool_call')[-1];assert result['status']=='succeeded'
    assert result['result']['data']['operationId']==out['operationId']
    assert r.motion_library.listing(listing(source='user'))['items']==[]
    assert len(r.projects.read(pid)['nodes'])==1 and len(r.projects.read(pid)['resultVersions'])==1
    with h['s'].store.transaction() as db:finished=h['s'].store.run(db,pid,h['run']['runId'])
    assert finished['status']=='stopped' and finished['completion']=='partial'


def test_accepted_agent_library_input_survives_delete_without_new_canvas_nodes(runtime):
    from .test_text_generation import configure
    from .test_motion_generation_inputs import enable_admission
    r=runtime;configure(r);enable_admission(r);pid,nid=new_node(r)
    item=r.motion_library._save(request(),sample(),{}, {})['item'];selection={k:item[k] for k in ('libraryId','version')}
    parts=[dict(type='text',text='参考这个动效'),dict(type='motion_library',**selection,label=item['name'])]
    resolved=resolve_parts(parts+parts[-1:]);assert resolved['motionLibraries']==[selection]
    malformed=dict(parts=parts,**resolve_parts(parts));malformed['motionLibraries']=[]
    with pytest.raises(ContractError,match='AGENT_INPUT_INVALID'):check_parts(malformed)
    h=dict(r=r,pid=pid,s=r.assistant,session=r.assistant.create_session(pid),bridge=r.agent_tools);binding=h['bridge'].registry.binding()
    accepted=dict(contractVersion=1,projectId=pid,sessionId=h['session']['sessionId'],requestId=uid(),parts=parts,
                  **resolve_parts(parts),previousRunId=None)
    h['run']=h['s'].accept(accepted,model=dict(modelId=uid(),connectionId=uid(),modelRevision=1,providerId='deepseek',modelName='controlled'),
        tool_catalog=binding,authorization=dict(mode='write',toolNames=binding['toolNames']),library_snapshots=[item])
    h['run']=h['s'].transition(pid,h['run']['runId'],'running',expected_revision=h['run']['revision'])
    r.motion_library.delete(dict(contractVersion=1,operationId=uid(),libraryId=item['libraryId'],expectedVersion=1))
    with pytest.raises(ContractError,match='MOTION_LIBRARY_NOT_FOUND'):r.motion_library.fixed(selection)
    read=ok(h,'motion_library_get',selection);assert read['data']['item']==item
    base=ok(h,'generation_get',dict(nodeId=nid))
    ok(h,'generation_save',dict(nodeId=nid,basisRef=base['basisRef'],promptParts=[dict(type='motion_library',**selection)],parameters=dict(ratio='16:9',duration=8,resolution='720p')))
    pre=ok(h,'creation_preflight',dict(nodeId=nid));assert pre['data']['executionAvailable']
    assert len(r.projects.read(pid)['nodes'])==1 and not r.projects.read(pid)['references']
    out=ok(h,'motion_library_add',{**selection,'basisRef':read['basisRef']});assert out['location']['nodeId']!=nid
    # Neither historical references nor a bare ID grant a fresh Run deleted-library access.
    with pytest.raises(ContractError,match='MOTION_LIBRARY_NOT_FOUND'):r.motion_library.fixed(selection)


def test_dirty_motion_cannot_silently_publish_during_agent_library_save(runtime):
    r=runtime;pid,nid=new_node(r);edit(r,pid,nid,dict(key='save',bundle=sample()));h=agent(r,pid)
    basis=ok(h,'node_read',dict(nodeId=nid))['basisRef']
    working_edit(r,pid,nid,dict(key='transform',layerId='card',pose=dict(x=20,y=0,scale=1,rotation=0)))
    out=invoke(h,'motion_library_save',dict(nodeId=nid,basisRef=basis,name='尚未发布'))
    assert out['error']['code']=='MOTION_DRAFT_PENDING'
    assert not r.motion_library.listing(listing(source='user'))['items']


def test_real_agent_loop_passes_frozen_library_to_generation_without_placeholder(runtime):
    import importlib.util
    if importlib.util.find_spec('openjiuwen') is None:pytest.skip('requires pinned Agent environment')
    from .test_text_generation import configure
    from .test_motion_generation_inputs import enable_admission
    from .test_agent_loop import script, call, frames, wait
    r=runtime;configure(r);enable_admission(r)
    pid=r.projects.create('动效库助手完整调用链')['id'];h=dict(r=r,pid=pid,session=r.assistant.create_session(pid))
    item=r.motion_library._save(request(),sample(),{}, {})['item'];selection={k:item[k] for k in ('libraryId','version')}
    target={}
    def respond(body,n):
        if n==1:
            assert item['libraryId'] in body['messages'][1]['content']
            r.motion_library.delete(dict(contractVersion=1,operationId=uid(),libraryId=item['libraryId'],expectedVersion=1))
            return call('motion_library_get',selection)
        result=json.loads(body['messages'][-1]['content']);assert result['status']=='succeeded',result
        if n==2:return call('node_create',dict(kind='motion',title='参考动效库创作'))
        if n==3:
            target['id']=result['location']['nodeId'];return call('generation_get',dict(nodeId=target['id']))
        if n==4:return call('generation_save',dict(nodeId=target['id'],basisRef=result['basisRef'],
            promptParts=[dict(type='text',text='改编为OpenDirector介绍'),dict(type='motion_library',**selection)],
            parameters=dict(ratio='16:9',duration=8,resolution='720p')))
        if n==5:return call('creation_preflight',dict(nodeId=target['id']))
        if n==6:return call('creation_submit',dict(nodeId=target['id'],basisRef=result['basisRef'],wait=False))
        assert result['data']['jobId'];return frames(dict(content='已提交动效生成任务。'))
    sent=script(h,respond)
    parts=[dict(type='text',text='参考这个动效库项创建动效，只提交任务。'),dict(type='motion_library',**selection,label=item['name'])]
    submit=dict(contractVersion=1,modelId=None,mode='write',input=dict(contractVersion=1,projectId=pid,
        sessionId=h['session']['sessionId'],requestId=uid(),parts=parts,**resolve_parts(parts),previousRunId=None))
    try:
        run=r.agent_engine.submit(submit)['run'];finished=wait(h,run,timeout=30)
        assert finished['status']=='succeeded',finished
        state=r.projects.read(pid);assert len(state['nodes'])==1 and len(state['jobs'])==1 and not state['references']
        trace=state['inputSnapshots'][0]['resolvedInputs'][0]['sourceTrace']
        assert trace['nodeId'] is None and trace['library']['libraryId']==item['libraryId']
        assert len(sent)==7
    finally:r.agent_engine.close()
