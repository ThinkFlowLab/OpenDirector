"""Harmony 3D uses real skill/context core and real SDK, scripted provider only."""
import asyncio
from copy import deepcopy
import json
from threading import Event
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from opendirector_contracts import ContractError
from opendirector_local.harmony import create_host_runtime
from opendirector_local.harmony_context import skill_fixture,OPTIONS,CONSTRAINT
from opendirector_local.host_transport import create_host_app
from opendirector_local.lifecycle import HostLifecycle
from packages.backend.tests.test_agent_loop import frames,call
from tests.integration.test_harmony_agent_3c import r,model,session,request,wait,script,PAGE,uid


def records(r,pid,rid,kind):
    with r.assistant.store.transaction() as db:return r.assistant._records(db,rid,kind)


def skill(r,*,required=None):
    fixture=skill_fixture()
    if required is None:
        return r.skills.action(dict(contractVersion=1,operationId=uid(),action='import',skillId=None,expectedVersion=None,
                        filename=fixture['filename'],contentBase64=fixture['contentBase64']))['skill']
    doc=dict(name='3D 权限样本',description='固定边界',instructions='按照样本规则执行',resources=[],requiredTools=required)
    return r.skills.action(dict(contractVersion=1,operationId=uid(),action='register',skillId=None,expectedVersion=None,document=doc))['skill']


def text_node(r,pid,text='原版雨夜剧本：只有小猫和孩子。'):
    out=r.commands.submit(dict(contractVersion=1,projectId=pid,operationId=uid(),command='node.create',expectedVersions=[],
        payload=dict(kind='text',position=dict(x=1,y=2),title='3D 正式参考')),origin='ui')
    nid=out['location']['nodeId'];save_node(r,pid,nid,text);return nid


def save_node(r,pid,nid,text):
    n=next(n for n in r.projects.read(pid)['nodes'] if n['id']==nid)
    return r.commands.submit(dict(contractVersion=1,projectId=pid,operationId=uid(),command='node.save_text',
        expectedVersions=[dict(objectType='node',id=nid,revision=n['revision'])],payload=dict(nodeId=nid,text=text,format='plain',
        baseResultVersionId=n['currentResultVersionId'],baseSelectionRevision=n['selectionRevision'],importToken=None)),origin='ui')


def test_shared_skills_zip_roundtrip_versions_and_cross_project_catalog(r):
    pid,s=session(r);other=r.projects.create('other')['id'];meta=skill(r)
    listing=r.skills.listing(dict(contractVersion=1,source='all',search='',after=None,limit=100))
    assert len(listing['items'])==1 and listing['items'][0]['source']=='user' and not r.skills.builtins
    exported=r.skills.export(dict(contractVersion=1,skillId=meta['skillId'],version=1))
    preview=r.skills.preview_import(dict(contractVersion=1,filename=exported['filename'],contentBase64=exported['contentBase64'],targetSkillId=None))
    assert preview['documentFingerprint']==meta['fingerprint'] and preview['match']==meta
    assert exported['filename']==meta['name']+'.zip' and r.agent_engine.thread is None
    assert r.skills.store.path.is_relative_to(r.paths.files) and r.skills.store.path.stat().st_mode&0o777==0o600
    assert len(r.agent_tools.registry.describe()['tools'])==14


def test_skill_and_text_reference_snapshots_freeze_and_do_not_activate_next_turn(r):
    model(r);pid,s=session(r);meta=skill(r);nid=text_node(r,pid);first=r.projects.read(pid)['nodes'][0]['currentResultVersionId']
    value=request(pid,s['sessionId'],'参考正式剧本，按规范写分镜。');value['input'].update(skill=dict(skillId=meta['skillId'],version=1),references=[dict(nodeId=nid,resultVersionId=None)])
    def respond(body,n):
        assert '3D-SHOT' in body['messages'][0]['content'] and '镜头编号' in body['messages'][0]['content']
        assert first in json.dumps(body,ensure_ascii=False)
        save_node(r,pid,nid,'后来修改的新正文。')
        return frames({'content':'按已固定的剧本和资源规范继续。'})
    calls=script(r,respond);out=r.text_agent.submit(value)['run'];out=wait(r,pid,out['runId']);assert out['status']=='succeeded',out
    evidence=records(r,pid,out['runId'],'skill_evidence')[0]
    assert evidence['snapshot']['skill']['version']==1 and evidence['snapshot']['document']['resources'][0]['path']=='templates/shot.md'
    basis=records(r,pid,out['runId'],'read_basis')[0]['snapshot'];assert basis['resultVersionId']==first
    r.skills.action(dict(contractVersion=1,action='delete',operationId=uid(),skillId=meta['skillId'],expectedVersion=1))
    assert r.text_agent.submit(value)['run']['runId']==out['runId'] and len(calls)==1
    following=script(r,lambda body,_:frames({'content':'不激活旧技能。'}))
    next_run=r.text_agent.submit(request(pid,s['sessionId'],'只继续讨论，不选择技能。',previous=out['runId']))['run'];assert wait(r,pid,next_run['runId'])['status']=='succeeded'
    assert '3D-SHOT' not in following[0][1]['messages'][0]['content']


@pytest.mark.parametrize('required,mode',[(['web_search'],'write'),(['text_save'],'read')])
def test_skill_never_expands_capabilities_or_authorization(r,required,mode):
    model(r);pid,s=session(r);meta=skill(r,required=required);value=request(pid,s['sessionId']);value['mode']=mode;value['input']['skill']=dict(skillId=meta['skillId'],version=1)
    calls=script(r,lambda *_:pytest.fail('unavailable skill must not call a model'))
    with pytest.raises(ContractError,match='SKILL_CAPABILITY_UNAVAILABLE'):r.text_agent.submit(value)
    assert not calls and r.text_agent.lookup(pid,value['input']['requestId'])['run'] is None


def test_media_missing_and_foreign_references_rejected_without_model_dispatch(r):
    model(r);pid,s=session(r);other=r.projects.create('other')['id'];foreign=text_node(r,other)
    image=r.commands.submit(dict(contractVersion=1,projectId=pid,operationId=uid(),command='node.create',expectedVersions=[],payload=dict(kind='image',position=dict(x=0,y=0))),origin='ui')['location']['nodeId']
    empty=r.commands.submit(dict(contractVersion=1,projectId=pid,operationId=uid(),command='node.create',expectedVersions=[],payload=dict(kind='text',position=dict(x=0,y=0))),origin='ui')['location']['nodeId']
    for nid in [foreign,image,empty,uid()]:
        value=request(pid,s['sessionId']);value['input']['references']=[dict(nodeId=nid,resultVersionId=None)]
        with pytest.raises(ContractError):r.text_agent.prepare(value)
    assert r.agent_engine.thread is None and not r.text_agent.inputs.path.exists()


def test_draft_keeps_skill_reference_tags_and_reopen_preserves_evidence(r):
    model(r);pid,s=session(r);meta=skill(r);nid=text_node(r,pid)
    parts=[dict(type='text',text='未发送的创作要求'),dict(type='reference',nodeId=nid,kind='text',label='正式参考'),dict(type='skill',skillId=meta['skillId'],version=1,label=meta['name'])]
    draft=dict(parts=parts,modelId=None,mode='write')
    saved=r.text_agent.draft(dict(contractVersion=1,projectId=pid,sessionId=s['sessionId'],expectedRevision=s['revision'],draft=draft))
    r.agent_engine.close();r.projects.close_all();new=create_host_runtime(r.paths.files,r.paths.cache,validation_faults=True)
    try:
        with new.assistant.store.transaction() as db:assert new.assistant.store.session(db,pid,s['sessionId'])['draft']==draft
        assert new.skills.get(dict(contractVersion=1,skillId=meta['skillId'],version=1))['skill']==meta
        assert new.agent_engine.thread is None
    finally:new.agent_engine.close();new.projects.close_all();new.processes.shutdown()


@pytest.mark.parametrize('provider',['deepseek','minimax'])
def test_real_sdk_compacts_marked_fixture_then_continues_with_same_artifact(r,provider):
    m=model(r,provider);pid,s=session(r)
    value=dict(contractVersion=1,projectId=pid,requestId=uid());profile=r.context_validation.create(value)
    assert r.context_validation.create(value)==profile
    sid=profile['sessionId'];nid=text_node(r,pid,CONSTRAINT);meta=skill(r)
    assert r.context_validation.options(dict(projectId=pid,sessionId=s['sessionId']))=={}
    def respond(body,n):
        if 'OPENDIRECTOR_CONTEXT_SUMMARY' in body['messages'][0]['content']:
            assert '不增加新角色' in json.dumps(body,ensure_ascii=False) and not body.get('tools')
            return frames({'content':CONSTRAINT+' 原正式参考节点 '+nid+'，下一步继续分镜。'})
        assert '不增加新角色' in body['messages'][0]['content']
        if '简要重复关键约束' in body['messages'][-1].get('content',''):
            assert '3D-SHOT' not in body['messages'][0]['content']
            return frames({'content':'后续轮次继续保留小猫和孩子，不继承旧技能。'})
        assert '3D-SHOT' in body['messages'][0]['content']
        if body['messages'][-1]['role']!='tool':return call('node_read',dict(nodeId=nid))
        result=json.loads(body['messages'][-1]['content'])
        if result['tool']=='node_read':return call('text_save',dict(nodeId=nid,basisRef=result['basisRef'],text='分镜：小猫与孩子，不增加新角色。3D-SHOT'))
        return frames({'content':'保持小猫与孩子，已修改原节点，保留原版本。'})
    calls=script(r,respond);req=request(pid,sid,'按固定技能继续分镜。',m['id'],profile['profile']['seededRuns'][-1]);req['input'].update(references=[dict(nodeId=nid,resultVersionId=None)],skill=dict(skillId=meta['skillId'],version=1))
    out=r.text_agent.submit(req)['run'];out=wait(r,pid,out['runId']);assert out['status']=='succeeded',out
    checkpoints=records(r,pid,out['runId'],'context_checkpoint');assert checkpoints
    steps=records(r,pid,out['runId'],'model_step');assert steps[0]['purpose']=='context_summary' and steps[-1]['purpose']=='execution'
    assert all(v['request']['contextBudget']['workingInputTokens']==32768 for v in steps)
    assert len(calls)==len(steps)==out['usage']['modelRequests']
    assert len(r.projects.read(pid)['nodes'])==1 and len(r.projects.read(pid)['resultVersions'])==2
    before=len(calls);follow=r.text_agent.submit(request(pid,sid,'简要重复关键约束，只回答。',m['id'],out['runId']))['run']
    assert wait(r,pid,follow['runId'])['status']=='succeeded'
    later=records(r,pid,follow['runId'],'model_step');assert all(v['purpose']=='execution' for v in later)
    assert len(calls)==before+1


def test_context_fixture_reopen_does_not_seed_again_or_change_normal_policy(r):
    pid,s=session(r);value=dict(contractVersion=1,projectId=pid,requestId=uid());profile=r.context_validation.create(value)
    r.agent_engine.close();r.projects.close_all();new=create_host_runtime(r.paths.files,r.paths.cache,validation_faults=True)
    try:
        assert new.context_validation.describe(pid,profile['sessionId'])==profile
        assert new.context_validation.create(value)==profile and new.agent_engine.thread is None
        assert new.context_validation.options(dict(projectId=pid,sessionId=s['sessionId']))=={}
        assert not new.projects.read(pid)['nodes']
        bad=dict(value,working_tokens=1)
        with pytest.raises(ContractError,match='INVALID_ARGUMENT'):new.context_validation.create(bad)
    finally:new.agent_engine.close();new.projects.close_all();new.processes.shutdown()


@pytest.mark.parametrize('failure',['tool','incomplete'])
def test_context_summary_failure_preserves_history_and_never_calls_tools(r,failure):
    model(r);pid,s=session(r);profile=r.context_validation.create(dict(contractVersion=1,projectId=pid,requestId=uid()))
    calls=script(r,lambda *_:call('node_create',dict(kind='text')) if failure=='tool' else httpx.Response(200,headers={'Content-Type':'text/event-stream'},content='data: {"choices":[{"delta":{"content":"半截摘要"}}]}\n\n'))
    out=r.text_agent.submit(request(pid,profile['sessionId']))['run'];out=wait(r,pid,out['runId'])
    assert out['status']=='failed' and len(calls)==1
    assert not records(r,pid,out['runId'],'context_checkpoint') and not records(r,pid,out['runId'],'tool_call')
    assert not r.projects.read(pid)['nodes']
    assert all(records(r,pid,rid,'model_step')[0]['response']['text'] for rid in profile['profile']['seededRuns'])


def test_http_skill_routes_auth_context_profile_and_unavailable_validation_root(r):
    host=HostLifecycle(r,url='http://127.0.0.1')
    with TestClient(create_host_app(r,PAGE,controller=host,restore=False),base_url='http://127.0.0.1',headers={'Authorization':'Bearer '+host.auth.token}) as client:
        pid,s=session(r)
        assert client.get('/api/v1/validation/skill-3d').status_code==200
        assert client.post('/api/v1/skills/list',json=dict(contractVersion=1,source='all',search='',after=None,limit=100)).json()['items']==[]
        profile=client.post('/api/v1/validation/context-3d',json=dict(contractVersion=1,projectId=pid,requestId=uid())).json()
        assert profile['profile']['contextOptions']==OPTIONS
        assert client.get('/api/v1/validation/context-3d',params={'projectId':pid,'sessionId':s['sessionId']}).json()['profile'] is None
        assert client.get('/project-check/creative-input.js').status_code==200
        assert client.post('/api/v1/skills/action',json={},headers={'Authorization':'Bearer wrong'}).status_code==401


def test_skill_response_loss_reconciles_readonly_after_host_restart(r,monkeypatch):
    original=r.skills.library.action
    req=dict(contractVersion=1,operationId=uid(),action='register',skillId=None,expectedVersion=None,
        document=dict(name='3D 丢失回执验收',description='测试数据',instructions='固定格式',resources=[],requiredTools=[]))
    def loss(value):original(value);raise OSError('controlled response loss after commit')
    monkeypatch.setattr(r.skills.library,'action',loss)
    with pytest.raises(OSError):r.skills.action(req)
    assert r.skills.requests()['items']==[]  # readonly original receipt lookup
    r.agent_engine.close();r.projects.close_all();new=create_host_runtime(r.paths.files,r.paths.cache,validation_faults=True)
    try:
        assert new.skills.requests()['items']==[] and new.agent_engine.thread is None
        meta=new.skills.action(req)['skill'];assert meta['version']==1
        assert len(new.skills.listing(dict(contractVersion=1,source='all',search='',after=None,limit=100))['items'])==1
    finally:new.agent_engine.close();new.projects.close_all();new.processes.shutdown()


def test_uncommitted_skill_request_is_retained_and_only_explicit_retry_writes(r,monkeypatch):
    req=dict(contractVersion=1,operationId=uid(),action='register',skillId=None,expectedVersion=None,
        document=dict(name='3D 未提交验收',description='测试数据',instructions='固定格式',resources=[],requiredTools=[]))
    original=r.skills.library.action;monkeypatch.setattr(r.skills.library,'action',lambda _:(_ for _ in ()).throw(OSError('before write')))
    with pytest.raises(OSError):r.skills.action(req)
    assert r.skills.requests()['items'][0]['request']==req
    assert not r.skills.listing(dict(contractVersion=1,source='all',search='',after=None,limit=100))['items']
    monkeypatch.setattr(r.skills.library,'action',original)
    assert r.skills.action(req)['skill']['version']==1 and not r.skills.requests()['items']


def test_large_valid_zip_original_request_survives_while_discovery_limit_stays_small(r):
    import base64
    from io import BytesIO
    import zipfile
    from opendirector_connection.discovery import read_private_json
    raw=BytesIO()
    with zipfile.ZipFile(raw,'w') as archive:
        files=[('SKILL.md','---\nname: 3D大包回执验收\ndescription: 有界原请求验证\n---\n按规范执行。')]+[(f'notes/{i}.txt','文本资源') for i in range(12)]
        for name,content in files:
            info=zipfile.ZipInfo(name);info.extra=b'\xca\xfe'+(59996).to_bytes(2,'little')+b'x'*59996
            archive.writestr(info,content.encode())
    assert 1024*1024<len(raw.getvalue())<2*1024*1024
    req=dict(contractVersion=1,operationId=uid(),action='import',skillId=None,expectedVersion=None,
             filename='用户格式.zip',contentBase64=base64.b64encode(raw.getvalue()).decode())
    first=r.skills.action(req);assert r.skills.action(req)==first and r.skills.request(req['operationId'])['record']['state']=='confirmed'
    with pytest.raises(ContractError,match='INVALID_DISCOVERY'):read_private_json(r.skills.path(req['operationId']))


def test_missing_context_profile_never_silently_switches_budget_or_calls_model(r):
    model(r);pid,s=session(r);profile=r.context_validation.create(dict(contractVersion=1,projectId=pid,requestId=uid()));sid=profile['sessionId']
    r.context_validation.path(pid,sid).unlink()
    with pytest.raises(ContractError,match='AGENT_CONTEXT_PROFILE_MISSING'):r.context_validation.describe(pid,sid)
    with pytest.raises(ContractError,match='AGENT_CONTEXT_PROFILE_MISSING'):r.text_agent.prepare(request(pid,sid))
    assert r.agent_engine.thread is None and not r.text_agent.inputs.path.exists()


def test_cached_skill_success_requires_the_original_formal_receipt(r):
    req=dict(contractVersion=1,operationId=uid(),action='register',skillId=None,expectedVersion=None,
        document=dict(name='3D 回执依据',description='固定测试',instructions='规范',resources=[],requiredTools=[]))
    r.skills.action(req)
    with r.skills.store.transaction(write=True) as db:db.execute('DELETE FROM operations WHERE id=?',(req['operationId'],))
    with pytest.raises(ContractError,match='SKILL_RECORD_MISMATCH'):r.skills.action(req)
    assert r.skills.requests()['issues']
