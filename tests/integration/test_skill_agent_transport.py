"""Real CLI selects a registered skill and hands off the same formal result."""
import importlib.util
import json
from pathlib import Path
import time

import httpx
import pytest
from opendirector_local.bootstrap import create_runtime
from .test_agent_recovery_transport import server,cli,close,configure,uid


@pytest.mark.skipif(importlib.util.find_spec('openjiuwen') is None,reason='requires pinned joint Agent environment')
def test_real_cli_selects_skill_runs_tools_and_exposes_fixed_evidence(tmp_path):
    r=create_runtime(generation_adapters=());configure(r);pid=r.projects.create('技能 CLI 创作')['id']
    path=tmp_path/'SKILL.md';path.write_text('---\nname: 固定格式\ndescription: 仅验收\nrequired_tools: ["node_create", "text_save"]\n---\nCLI-SKILL：按画面、动作、对白输出。')
    seen=[]
    def handler(req):
        body=json.loads(req.content);seen.append(body)
        assert 'CLI-SKILL' in body['messages'][0]['content']
        if len(seen)==1:delta={'tool_calls':[dict(index=0,id='create',type='function',function=dict(name='node_create',arguments='{"kind":"text","title":"规范分镜"}'))]};reason='tool_calls'
        elif len(seen)==2:
            result=json.loads(body['messages'][-1]['content']);delta={'tool_calls':[dict(index=0,id='save',type='function',function=dict(
                name='text_save',arguments=json.dumps(dict(nodeId=result['location']['nodeId'],basisRef=result['basisRef'],text='画面：窗边。动作：猫抬头。对白：下雨了。'))))]};reason='tool_calls'
        else:delta={'content':'已保存规范分镜。'};reason='stop'
        return httpx.Response(200,headers={'Content-Type':'text/event-stream'},content='data: '+json.dumps({'choices':[{'delta':delta}]})+
            '\n\ndata: '+json.dumps({'choices':[{'delta':{},'finish_reason':reason}]})+'\n\ndata: [DONE]\n\n')
    r.models.adapter.transport=httpx.MockTransport(handler)
    try:
        with server(r):
            skill=cli('skill','import','--file',str(path),'--operation-id',uid())['skill']
            session=cli('agent','new','--project',pid)['session']
            value=dict(contractVersion=1,modelId=None,mode='write',input=dict(contractVersion=1,projectId=pid,
                sessionId=session['sessionId'],requestId=uid(),text='整理一段分镜并保存。',references=[],previousRunId=None))
            source=tmp_path/'agent.json';source.write_text(json.dumps(value))
            accepted=cli('agent','submit','--file',str(source),'--skill',skill['skillId'],'--skill-version','1')['run']
            end=time.monotonic()+15
            while time.monotonic()<end:
                run=cli('agent','run',accepted['runId'],'--project',pid)['run']
                if run['finishedAt']:break
                time.sleep(.02)
            assert run['status']=='succeeded',run
            evidence=cli('agent','records',run['runId'],'--project',pid,'--kind','skill_evidence')['items']
            assert evidence[0]['snapshot']['skill']==skill and evidence[0]['input']['skillId']==skill['skillId']
            assert len(r.projects.read(pid)['assets'])==len(r.projects.read(pid)['nodes'])==1
            assert cli('agent','submit','--file',str(source),'--skill',skill['skillId'],'--skill-version','1')['run']==run
            assert len(seen)==3 and r.chat.read(pid)['session'] is None
    finally:close(r)
