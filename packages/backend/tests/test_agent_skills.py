"""Real ReAct uses the selected immutable skill, not a live library lookup."""
import asyncio
from copy import deepcopy
import importlib.util
from threading import Event

import httpx
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.assistant.runtime import AgentRuntime
from .test_agent_loop import h,uid,request,script,call,frames,wait,records

pytestmark=pytest.mark.skipif(importlib.util.find_spec('openjiuwen') is None,reason='requires pinned joint Agent environment')


def register(h,*,required=None,extra=None):
    document=dict(name='验收格式规范',description='仅隔离验收，不作为内置发布',instructions='每个镜头严格采用：画面、动作、对白。规则标识 OLD-SKILL。',
        resources=[dict(path='templates/shot.md',content='RESOURCE-OLD：画面｜动作｜对白')],requiredTools=required or [])
    if extra is not None:document['extraMetadata']=extra
    value=h['r'].skills.action(dict(contractVersion=1,operationId=uid(),action='register',skillId=None,expectedVersion=None,document=document))
    return value['skill'],document


def selected(h,meta,*,mode='write'):
    value=request(h,mode=mode);value['input']['skill']=dict(skillId=meta['skillId'],version=None);return value


def test_selected_skill_resources_and_version_survive_update_delete_and_replay(h):
    meta,document=register(h,extra={'author':'DISPLAY-ONLY-AUTHOR','allowed_tools':['video_generate'],'source':'builtin'});r=h['r'];value=selected(h,meta)
    def respond(body,n):
        assert 'OLD-SKILL' in body['messages'][0]['content'] and 'RESOURCE-OLD' in body['messages'][0]['content']
        assert 'NEW-SKILL' not in body['messages'][0]['content']
        assert 'DISPLAY-ONLY-AUTHOR' not in body['messages'][0]['content']
        if n==1:
            new=deepcopy(document);new['instructions']='NEW-SKILL';new['resources'][0]['content']='RESOURCE-NEW'
            new['extraMetadata']['author']='UPDATED-AUTHOR'
            r.skills.action(dict(contractVersion=1,operationId=uid(),action='register',skillId=meta['skillId'],expectedVersion=1,document=new))
            r.skills.action(dict(contractVersion=1,operationId=uid(),action='delete',skillId=meta['skillId'],expectedVersion=2))
            return call('node_create',dict(kind='text',title='规范分镜'))
        if n==2:
            import json
            out=json.loads(body['messages'][-1]['content'])
            return call('text_save',dict(nodeId=out['location']['nodeId'],basisRef=out['basisRef'],text='画面：窗边。动作：猫抬头。对白：下雨了。'))
        return frames({'content':'已按指定规范保存。'})
    seen=script(h,respond);run=r.agent_engine.submit(value)['run'];out=wait(h,run)
    assert out['status']=='succeeded',out
    assert len(r.projects.read(h['pid'])['assets'])==1
    evidence=records(h,run,'skill_evidence')[0]
    assert evidence['snapshot']['document']==document and evidence['input']['version']=='1'
    assert all(step['request']['skillEvidenceIds']==[evidence['id']] for step in records(h,run,'model_step'))
    assert r.agent_engine.submit(value)['run']==out and len(seen)==3
    bad=deepcopy(value);bad['input']['skill']['version']=1
    with pytest.raises(ContractError,match='AGENT_REQUEST_ID_REUSED'):r.agent_engine.submit(bad)


def test_next_input_does_not_automatically_inherit_skill(h):
    meta,_=register(h);value=selected(h,meta,mode='read')
    seen=script(h,lambda *_:frames({'content':'已按当前规范分析。'}))
    first=h['r'].agent_engine.submit(value)['run'];assert wait(h,first)['status']=='succeeded'
    other=request(h,'继续分析，不选择技能。','read');other['input']['previousRunId']=first['runId']
    second=h['r'].agent_engine.submit(other)['run'];assert wait(h,second)['status']=='succeeded'
    assert 'OLD-SKILL' not in seen[-1]['messages'][0]['content']
    assert not records(h,second,'skill_evidence')


def test_shared_skill_used_in_two_projects_without_cross_project_state(h):
    meta,_=register(h);seen=script(h,lambda *_:frames({'content':'完成分析。'}))
    one=selected(h,meta,mode='read');first=h['r'].agent_engine.submit(one)['run'];assert wait(h,first)['status']=='succeeded'
    pid=h['r'].projects.create('另一个工程')['id'];session=h['r'].assistant.create_session(pid)
    other=selected(h,meta,mode='read');other['input'].update(projectId=pid,sessionId=session['sessionId'])
    second=h['r'].agent_engine.submit(other)['run']
    other_h={**h,'pid':pid};assert wait(other_h,second)['status']=='succeeded'
    assert records(h,first,'skill_evidence')[0]['snapshot']==records(other_h,second,'skill_evidence')[0]['snapshot']
    assert records(h,first,'skill_evidence')[0]['id']!=records(other_h,second,'skill_evidence')[0]['id']
    assert not h['r'].projects.read(pid)['nodes'] and len(seen)==2


@pytest.mark.parametrize('problem',['missing','version','permission'])
def test_unavailable_skill_or_required_tool_rejected_before_run_acceptance(h,problem):
    meta,_=register(h,required=['text_save'] if problem=='permission' else [])
    value=selected(h,meta,mode='read' if problem=='permission' else 'write')
    if problem=='missing':value['input']['skill']['skillId']=uid()
    if problem=='version':value['input']['skill']['version']=999
    script(h,lambda *_:pytest.fail('invalid selection must never call model'))
    with pytest.raises(ContractError,match='SKILL_'):h['r'].agent_engine.submit(value)
    assert h['r'].assistant.query(dict(contractVersion=1,projectId=h['pid'],query='agent.run.list',payload=dict(sessionId=None,after=0,limit=20)))['items']==[]


def test_resume_loads_skill_snapshot_even_when_library_entry_was_deleted(h):
    meta,document=register(h,extra={'author':'RETAINED-EXTRA-AUTHOR'});r=h['r'];entered=Event()
    class Blocked(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
            entered.set();await asyncio.sleep(60)
    r.models.adapter.transport=httpx.MockTransport(lambda _:httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=Blocked()))
    run=r.agent_engine.submit(selected(h,meta,mode='read'))['run'];assert entered.wait(5)
    r.skills.action(dict(contractVersion=1,operationId=uid(),action='delete',skillId=meta['skillId'],expectedVersion=1))
    r.agent_engine.close()
    # No library passed to the new manager. Resume must use the durable evidence.
    manager=AgentRuntime(r.assistant,r.agent_tools,r.models)
    seen=script(h,lambda body,n:frames({'content':'恢复后保留原技能规范。'}))
    try:
        manager.resume(dict(contractVersion=1,projectId=h['pid'],runId=run['runId'],requestId=uid()))
        out=wait(h,run);assert out['status']=='succeeded',out
        assert 'OLD-SKILL' in seen[0]['messages'][0]['content'] and 'RESOURCE-OLD' in seen[0]['messages'][0]['content']
        assert records(h,run,'skill_evidence')[0]['snapshot']['document']==document
        assert 'RETAINED-EXTRA-AUTHOR' not in seen[0]['messages'][0]['content']
        assert out['usage']['modelRequests']==2
    finally:manager.close()
