"""Shared skill APIs/CLI use the real library, HTTP and subprocesses."""
import asyncio
import base64
from copy import deepcopy
import json
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from opendirector_contracts import ContractError
from opendirector_cli.client import LocalClient
from opendirector_local.bootstrap import create_runtime
from opendirector_local.transport import create_app
from .test_agent_recovery_transport import server,cli,close


def uid():return str(uuid4())
BODY='---\nname: 导入规范\ndescription: 固定字段\nauthor: CLI额外作者\ntags: [image, video]\n---\n每个镜头包含画面、动作和对白。\n'
def listing():return dict(contractVersion=1,search='',source='all',after=None,limit=20)
def upload():return dict(contractVersion=1,action='import',operationId=uid(),skillId=None,expectedVersion=None,
    filename='SKILL.md',contentBase64=base64.b64encode(BODY.encode()).decode())


def test_skill_http_authentication_strict_fields_csrf_and_no_project_mutations():
    r=create_runtime(generation_adapters=());app=create_app(r);pid=r.projects.create('技能共享范围')['id'];before=r.projects.read(pid)
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1') as c:
            assert (await c.post('/api/v1/skills/list',json=listing())).status_code==401
            c.headers['Authorization']='Bearer '+app.state.host.auth.token
            out=await c.post('/api/v1/skills/list',json=listing());assert out.json()['total']==0 and out.headers['cache-control']=='no-store'
            assert not r.skills.store.path.exists() and r.agent_engine.thread is None
            bad=await c.post('/api/v1/skills/action',json={**upload(),'apiKey':'never-echo-this'})
            assert bad.status_code==400 and 'never-echo-this' not in bad.text
            value=upload();saved=(await c.post('/api/v1/skills/action',json=value)).json()
            assert (await c.post('/api/v1/skills/action',json=value)).json()==saved
            wrong=deepcopy(value);wrong['filename']='changed.zip'
            assert (await c.post('/api/v1/skills/action',json=wrong)).status_code==409
            assert r.projects.read(pid)==before and r.agent_engine.thread is None
            code=app.state.host.auth.bootstrap()
            await c.post('/api/v1/session/exchange',json=dict(contractVersion=1,code=code),headers={'Origin':'http://127.0.0.1'})
            del c.headers['Authorization']
            assert (await c.post('/api/v1/skills/action',json=upload(),headers={'Origin':'http://127.0.0.1'})).status_code==403
    try:asyncio.run(check())
    finally:close(r)


def test_real_cli_import_update_copy_delete_and_shared_catalog_survive_restart(tmp_path):
    r=create_runtime(generation_adapters=());path=tmp_path/'SKILL.md';path.write_text(BODY)
    pids=[r.projects.create('技能共享 '+str(i))['id'] for i in range(2)];states=[r.projects.read(p) for p in pids]
    op=uid()
    try:
        with server(r):
            assert cli('skill','list')['total']==0
            preview=cli('skill','preview','--file',str(path));assert preview['match'] is None and not r.skills.store.path.exists()
            saved=cli('skill','import','--file',str(path),'--operation-id',op);sid=saved['skill']['skillId']
            assert cli('skill','import','--file',str(path),'--operation-id',op)==saved
            assert cli('skill','list','--source','builtin')['items']==[]
            assert cli('skill','list','--search','规范')['total']==1
            first=cli('skill','show',sid,'--version','1')
            assert first['document']['extraMetadata']==dict(author='CLI额外作者',tags=['image','video'])
            exported=cli('skill','download',sid,'--version','1','--output',str(tmp_path/'export.zip'));assert exported['filename']=='导入规范.zip' and (tmp_path/'export.zip').is_file()
            path.write_text(BODY+'\n新版增加镜头编号。')
            updated=cli('skill','import','--file',str(path),'--operation-id',uid(),'--skill',sid,'--expected-version','1')
            assert updated['skill']['version']==2 and cli('skill','show',sid,'--version','1')==first
            copied=cli('skill','copy',sid,'--operation-id',uid(),'--version','1','--name','规范副本')['skill']
            assert copied['skillId']!=sid and copied['name']=='规范副本'
            assert cli('skill','delete',sid,'--operation-id',uid(),'--expected-version','2')['skill']['skillId']==sid
            assert cli('skill','list')['total']==1
            assert [r.projects.read(p) for p in pids]==states
            # Host startup preloads the assistant; skill management accepts no run.
            for pid in pids:
                assert r.assistant.query(dict(contractVersion=1,projectId=pid,query='agent.run.list',payload=dict(sessionId=None,after=0,limit=20)))['items']==[]
    finally:close(r)
    new=create_runtime(generation_adapters=())
    try:
        assert new.skills.listing(listing())['items'][0]['skillId']==copied['skillId']
    finally:close(new)


def test_cli_preserves_management_identity_on_lost_response(monkeypatch):
    client=LocalClient('http://127.0.0.1:1',token='fake');request=upload()
    def lost(*a,**k):raise ContractError('LOCAL_HOST_UNAVAILABLE','lost')
    monkeypatch.setattr(client,'_post',lost)
    with pytest.raises(ContractError,match='SKILL_ACTION_UNKNOWN') as e:client.skill_request('action',request)
    assert request['operationId'] in e.value.message


def test_cli_rejects_wrong_skill_identity(monkeypatch):
    r=create_runtime(generation_adapters=())
    try:
        saved=r.skills.action(upload());sid=saved['skill']['skillId']
        value=r.skills.get(dict(contractVersion=1,skillId=sid,version=1));value['skill']['skillId']=uid()
        client=LocalClient('http://127.0.0.1:1',token='fake');monkeypatch.setattr(client,'_post',lambda *a,**k:value)
        with pytest.raises(ContractError,match='QUERY_RESPONSE_MISMATCH'):
            client.skill_request('get',dict(contractVersion=1,skillId=sid,version=1))
    finally:close(r)
