"""Original workbench scenarios over the actual Harmony production composition.

Only provider HTTP is controlled. No stage routes, sample data or product test
switches are installed. Original frontend, Agent SDK, tools, jobs and disk stores
execute normally; these Linux browser tests do not substitute for device use.
"""
from contextlib import contextmanager
import json
import os
import shutil
from pathlib import Path
from threading import Thread
import time
from uuid import uuid4

import httpx
import pytest
from playwright.sync_api import expect,sync_playwright
from opendirector_cli.client import LocalClient
from opendirector_connection.discovery import discovery_path,read_private_json
from opendirector_local.harmony_workbench import create_workbench_runtime,HarmonyHostPlatform
from opendirector_local.harmony_connection import project_link
from opendirector_local.host import run_host
from opendirector_local.transport import create_app
from tests.e2e.test_agent_web import sse
from tests.e2e.test_agent_stop_controls import (
 test_only_composer_stops_once_and_waits_for_real_result,
 test_other_session_returns_to_original_run_for_composer_stop,
 test_late_stop_receipt_cannot_regress_finished_run_or_target_new_run,
)
from tests.e2e.test_agent_web import (
 test_web_agent_creates_formal_result_and_fullscreen_readonly_preview,
 test_inline_reference_caret_enter_delete_and_saved_draft,
 test_fullscreen_skill_library_entry_and_focus_return,
 test_reference_picker_keyboard_categories_and_actual_image_payload,
 test_skill_library_upload_conflicts_readonly_download_and_draft_use,
 test_skill_picker_atomic_replacement_version_choice_and_run_evidence,
 test_empty_picker_enter_does_not_send_or_newline_and_deleted_skill_keeps_draft,
 test_inflight_submit_shows_sending_until_receipt_without_reconciliation_warning,
 test_sending_placeholder_covers_draft_save_and_preserves_newer_edits,
 test_sending_placeholder_is_scoped_to_original_session,
 test_host_prepares_assistant_before_first_send_without_submission_metrics,
 test_unavailable_assistant_keeps_draft_and_can_recheck_without_global_recovery,
 test_unaccepted_unknown_submit_survives_reload_and_rechecks_original_input,
 test_rejected_submit_keeps_draft_without_unknown_receipt_warning,
 test_unknown_acceptance_replays_exact_input_without_duplicate_creation,
 test_close_observes_without_cancelling_and_explicit_stop_is_formal,
 test_switching_sessions_keeps_separate_drafts_and_editor_undo,
 test_remote_draft_conflict_survives_refresh_and_requires_explicit_choice,
 test_accepted_input_and_result_preview_stay_fixed_after_newer_edits,
 test_builtin_readonly_download_use_and_reserved_name_upload,
)
ROOT=Path(__file__).resolve().parents[2]

@contextmanager
def product_host(root,respond,*,builtins=None):
    files=root/'files';cache=root/'cache';files.mkdir(exist_ok=True);cache.mkdir(exist_ok=True)
    # The production target tools are ARM64/OHOS. Linux integration keeps the
    # same executable boundary with native host tools, as in the 5A/5B fixture.
    media=root/'media';(media/'bin').mkdir(parents=True,exist_ok=True);(media/'fonts').mkdir(exist_ok=True)
    for name in ['ffmpeg','ffprobe']:
        target=media/'bin'/name
        if not target.exists():target.symlink_to(shutil.which(name))
    font=media/'fonts/NotoSansCJKsc-Regular.otf'
    if not font.exists():font.symlink_to(ROOT/'apps/harmony/media/payload/fonts/NotoSansCJKsc-Regular.otf')
    def provider(req):
        assert req.url.host in {'api.deepseek.com','api.minimax.cn'},str(req.url)
        if req.method=='GET':
            return httpx.Response(200,json={'data':[{'id':'model-a','name':'模型 A'},{'id':'model-b','name':'模型 B'},{'id':'slow'}]})
        body=json.loads(req.content)
        value=respond(body)
        return value if isinstance(value,httpx.Response) else httpx.Response(200,headers={'Content-Type':'text/event-stream'},text=value)
    from tests.fixtures.harmony.credentials import FileVault
    r=create_workbench_runtime(files,cache,media_bundle=media,model_transport=httpx.MockTransport(provider),
                              credential_vault=FileVault(root/'isolated-test-vault.key'))
    if builtins:
        from opendirector_backend.modules.skills.service import SkillLibrary
        r.skills.library.builtins=SkillLibrary(r.skills.store,r.skills.catalog,builtins=builtins).builtins
    controllers=[];errors=[];ready=[]
    def serve():
        try:run_host(runtime=r,platform=HarmonyHostPlatform(),app_factory=create_app,web_directory=ROOT/'apps/web/dist',
                     on_state=lambda state:ready.append(state),on_controller=controllers.append,reuse_existing=False)
        except BaseException as error:errors.append(error)
    thread=Thread(target=serve,daemon=True);thread.start()
    try:
        deadline=time.monotonic()+40
        while not any(s['state']=='ready' for s in ready):
            assert not errors,errors
            assert time.monotonic()<deadline,ready
            time.sleep(.03)
        record=read_private_json(discovery_path(r.paths.application_paths()))
        yield r,LocalClient(record['url'],token=record['token']),project_link(files,cache)['url']
    finally:
        if controllers:controllers[0].request_stop()
        thread.join(25)
        assert not thread.is_alive() and not errors,errors

@pytest.fixture
def agent_web(request,tmp_path):
    requests=[]
    def respond(body):
        user=next((m['content'] for m in reversed(body['messages']) if m['role']=='user'),'')
        last=body['messages'][-1]
        if last['role']=='tool':
            out=json.loads(last['content'])
            if out['tool']=='node_create':return sse(tool='text_save',args=dict(nodeId=out['location']['nodeId'],basisRef=out['basisRef'],text='第一幕：清晨，小猫推开窗户。\n对白：今天开始新的冒险。'))
            return sse('已保存网页剧本。')
        if '剧本' in user:return sse(tool='node_create',args=dict(kind='text',title='网页剧本'))
        return sse('当前只提供节点信息；这是一段讨论，没有修改画布。')
    state={'respond':respond}
    def provider(body):requests.append(body);return state['respond'](body)
    with product_host(tmp_path,provider,builtins=getattr(request,'param',None)) as (r,c,link),sync_playwright() as pw:
        pid=c.enter_workspace()['workspace']['projectId']
        c.model_action(dict(contractVersion=1,action='save',operationId=str(uuid4()),expectedRevision=0,config=dict(kind='text',id=None,providerId='deepseek',modelName='controlled-web',keyAction='replace',apiKey='isolated-web-key'),testToken=None))
        browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox'])
        page=browser.new_page(viewport=dict(width=1440,height=1000));errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
        try:
            page.goto(link);expect(page.locator('.project-sync-status')).to_have_text('已同步',timeout=20000)
            choice=page.get_by_role('region',name='选择创作起点',exact=True)
            if choice.count():choice.get_by_role('button',name='从画布开始').click()
            yield dict(page=page,client=c,pid=pid,requests=requests,state=state,errors=errors,runtime=r,link=link)
        finally:browser.close()


def test_skill_attachment_export_is_authenticated_versioned_and_exact(agent_web):
    import base64
    import io
    import zipfile
    from tests.e2e.test_agent_web import import_skill
    h=agent_web;c=h['client'];skill=import_skill(h,'系统保存规范','保留第一版中文和 emoji 😀。')
    request=dict(contractVersion=1,skillId=skill['skillId'],version=1)
    value=c.skill_request('export',request)
    path=f"/api/v1/skills/{skill['skillId']}/versions/1/download"
    with httpx.Client(base_url=c.url,trust_env=False) as client:
        assert client.get(path).status_code==401
        headers={'Authorization':'Bearer '+c.token}
        response=client.get(path,headers=headers);assert response.status_code==200,response.text
        assert response.headers['content-type']=='application/zip'
        assert "filename*=UTF-8''" in response.headers['content-disposition']
        expected=base64.b64decode(value['contentBase64'])
        # ZIP timestamps may differ between exports; compare exact members.
        def members(data):
            with zipfile.ZipFile(io.BytesIO(data)) as archive:return {n:archive.read(n) for n in archive.namelist()}
        assert members(response.content)==members(expected)
        assert len(response.content)==int(response.headers['content-length'])
        head=client.head(path,headers=headers);assert head.status_code==200 and head.content==b''
        assert client.get(path.replace('/1/','/0/'),headers=headers).status_code==400
        assert client.get(path.replace('/1/','/99/'),headers=headers).status_code==404
        raw='---\nname: 系统保存规范\ndescription: 修改后版本\n---\n这是第二版。'
        c.skill_request('action',dict(contractVersion=1,action='import',operationId=str(uuid4()),skillId=skill['skillId'],expectedVersion=1,filename='v2.md',contentBase64=base64.b64encode(raw.encode()).decode()))
        assert members(client.get(path,headers=headers).content)==members(expected)
    assert h['requests']==[] and c.snapshot(h['pid'])['nodes']==[]


@pytest.mark.parametrize('provider,name',[('deepseek','deepseek-flash'),('minimax','MiniMax-M3.1-Flash')])
def test_formal_text_job_generation_panel_results_and_reload(agent_web,provider,name):
    from tests.integration.test_text_generation_transport import configure
    from tests.e2e.test_canvas_references import create
    from tests.e2e.test_generation_panel import open_panel
    from tests.e2e.test_node_content import settle
    h=agent_web;c=h['client'];pid=h['pid'];page=h['page'];model=configure(c,provider,name)
    h['state']['respond']=lambda body:sse('正式文本任务：保留雨夜、小猫和温暖的家。')
    nid=create(c,pid,'text',450,120);settle(page)
    panel,prompt=open_panel(page,nid)
    panel.get_by_role('button',name='生成模型',exact=True).click()
    page.get_by_label('生成模型选择').get_by_role('menuitemradio',name=name).click()
    prompt.fill('为雨夜小猫写一段正式正文。');panel.get_by_role('button',name='生成',exact=True).click()
    expect(page.get_by_test_id('canvas-node-'+nid).locator('.node-text')).to_contain_text('正式文本任务',timeout=25000)
    before=c.snapshot(pid);assert len(before['jobs'])==len(before['resultVersions'])==1
    job=before['jobs'][0];assert job['status']=='succeeded' and len(job['outputs'])==1
    page.keyboard.press('Escape');page.get_by_role('button',name='任务',exact=True).click()
    tasks=page.locator('#tasks-panel');tasks.locator('[data-job-id="'+job['id']+'"]').click()
    expect(tasks.locator('.task-status')).to_have_text('已完成')
    assert h['requests'][0]['model']==name and len(h['requests'])==1
    page.reload();settle(page);assert c.snapshot(pid)==before and len(h['requests'])==1
    assert not h['errors']


def test_text_creation_tools_reuse_production_bridge_and_conditionally_adopt(agent_web):
    from packages.backend.tests.test_agent_tools import start,invoke,records
    h=agent_web;r=h['runtime'];pid=h['pid'];calls=[]
    h['state']['respond']=lambda body:(calls.append(body) or sse('来自正式文本执行器的成果。'))
    t=dict(r=r,pid=pid,s=r.assistant,session=r.assistant.create_session(pid),bridge=r.agent_tools);start(t)
    def ok(name,args):
        value=invoke(t,name,args);assert value['status']=='succeeded',value;return value
    assert len(r.agent_tools.registry.binding()['toolNames'])>=22
    assert ok('generation_catalog',dict(kind='text'))['data']
    source=ok('node_create',dict(kind='text',title='原文本参考'))
    sid=source['location']['nodeId'];ok('text_save',dict(nodeId=sid,basisRef=source['basisRef'],text='雨夜和小猫，不改变主角。'))
    target=ok('node_create',dict(kind='text',title='正式任务目标'));nid=target['location']['nodeId']
    config=ok('generation_get',dict(nodeId=nid))
    ok('generation_save',dict(nodeId=nid,basisRef=config['basisRef'],promptParts=[dict(type='text',text='根据参考写正文')]))
    source=ok('node_read',dict(nodeId=sid));config=ok('generation_get',dict(nodeId=nid))
    ok('reference_add',dict(nodeId=nid,sourceNodeId=sid,basisRef=config['basisRef'],sourceBasisRef=source['basisRef']))
    config=ok('generation_get',dict(nodeId=nid));assert len(config['data']['references'])==1
    ok('reference_remove',dict(nodeId=nid,referenceId=config['data']['references'][0]['id'],basisRef=config['basisRef']))
    pre=ok('creation_preflight',dict(nodeId=nid));first=ok('creation_submit',dict(nodeId=nid,basisRef=pre['basisRef']))
    pre=ok('creation_preflight',dict(nodeId=nid));second=ok('creation_submit',dict(nodeId=nid,basisRef=pre['basisRef']))
    old=first['location']['resultVersionId'];assert old!=second['location']['resultVersionId']
    read=ok('node_read',dict(nodeId=nid));ok('node_select_result',dict(nodeId=nid,resultVersionId=old,basisRef=read['basisRef']))
    current=next(n for n in r.projects.read(pid)['nodes'] if n['id']==nid)
    assert current['currentResultVersionId']==old and len(calls)==2 and len(records(t,'job_link'))==2


def test_original_model_settings_discovery_test_defaults_and_delete(agent_web):
    from tests.e2e.test_model_settings_chat import settings,add,models,delete_confirmation
    h=agent_web;page=h['page'];c=h['client'];h['state']['respond']=lambda body:sse('OK')
    dialog=settings(page)
    first=add(page,'deepseek-flash',testing=True)
    second=add(page,'MiniMax-M3.1-Flash',provider='minimax',testing=True)
    assert len(c.model_list()['models'])==3
    second.get_by_role('button',name='设为默认',exact=True).click()
    expect(second).to_contain_text('默认')
    assert next(m for m in c.model_list()['models'] if m['id']==c.model_list()['defaultModelIds']['text'])['providerId']=='minimax'
    first.get_by_role('button',name='删除',exact=True).click()
    delete_confirmation(page).get_by_role('button',name='删除',exact=True).click()
    expect(first).to_have_count(0)
    dialog.get_by_role('button',name='关闭模型接入',exact=True).click();page.reload()
    assert len(c.model_list()['models'])==2 and not h['errors']


def test_stopping_assistant_wait_keeps_independent_text_job(agent_web):
    import asyncio
    from threading import Event
    from tests.e2e.test_agent_web import assistant
    from tests.integration.test_text_generation_transport import target
    from tests.integration.test_text_generation_transport import submission
    h=agent_web;c=h['client'];pid=h['pid'];page=h['page'];release=Event();memo={}
    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            while not release.is_set():await asyncio.sleep(.02)
            yield sse('独立任务完成，保留正式成果。').encode()
    def respond(body):
        if not body.get('tools'):return httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=Stream())
        if body['messages'][-1]['role']=='tool':return sse('读取等待结果完成。')
        return sse(tool='await_jobs',args=dict(jobIds=[memo['jid']]))
    h['state']['respond']=respond
    try:
        nid=target(c,pid,c.model_list()['models'][0],'等待的正式文本任务')
        receipt=c.submit(submission(c,pid,nid));memo['jid']=receipt['jobIds'][0]
        panel,editor=assistant(h);editor.fill('等待任务完成并告诉我结果。');panel.get_by_role('button',name='发送消息',exact=True).click()
        expect(panel.locator('[data-run-status="waiting_jobs"]')).to_have_count(1,timeout=25000)
        panel.get_by_role('button',name='停止执行',exact=True).click()
        expect(panel.locator('[data-run-status="stopped"]')).to_have_count(1,timeout=15000)
        assert not c.snapshot(pid)['jobs'][0]['cancelRequested']
        release.set()
        deadline=time.monotonic()+15
        while c.snapshot(pid)['jobs'][0]['status']!='succeeded':assert time.monotonic()<deadline;time.sleep(.05)
        assert len(h['requests'])==2 and len(c.snapshot(pid)['resultVersions'])==1 and not h['errors']
    finally:release.set()


def test_actual_host_restart_preserves_draft_and_resumes_same_run(tmp_path):
    import asyncio
    from tests.e2e.test_agent_web import assistant,query
    from tests.integration.test_text_generation_transport import configure
    wire=[];slow=[True]
    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            while slow[0]:
                yield ('data: '+json.dumps({'choices':[{'delta':{'content':'正在讨论。'}}]})+'\n\n').encode()
                await asyncio.sleep(.15)
            yield b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
    def respond(body):
        wire.append(body)
        return httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=Stream()) if slow[0] else sse('原运行恢复完成，未创建新会话或节点。')
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox'])
        try:
            with product_host(tmp_path,respond) as (r,c,link):
                pid=c.enter_workspace()['workspace']['projectId'];configure(c)
                context=browser.new_context();page=context.new_page();page.goto(link)
                expect(page.locator('.project-sync-status')).to_have_text('已同步',timeout=20000)
                choice=page.get_by_role('region',name='选择创作起点',exact=True)
                if choice.count():choice.get_by_role('button',name='从画布开始').click()
                h=dict(page=page,client=c,pid=pid);panel,editor=assistant(h)
                editor.fill('只讨论，关闭后保持原运行身份。');panel.get_by_role('button',name='发送消息',exact=True).click()
                expect(panel.locator('[data-run-status="running"]')).to_have_count(1,timeout=25000)
                run=query(h,'agent.run.list',sessionId=None,after=0,limit=10)['items'][0]
                editor.fill('关闭后保留的未发送草稿 😀')
                deadline=time.monotonic()+5
                while query(h,'agent.session.get',sessionId=run['sessionId'])['session']['draft']['parts']!=[dict(type='text',text='关闭后保留的未发送草稿 😀')]:
                    assert time.monotonic()<deadline;page.wait_for_timeout(50)
                context.close()
            before=len(wire);slow[0]=False
            with product_host(tmp_path,respond) as (r,c,link):
                assert len(wire)==before
                context=browser.new_context();page=context.new_page();page.goto(link)
                expect(page.locator('.project-sync-status')).to_have_text('已同步',timeout=20000)
                choice=page.get_by_role('region',name='选择创作起点',exact=True)
                if choice.count():choice.get_by_role('button',name='从画布开始').click()
                h=dict(page=page,client=c,pid=pid);panel,editor=assistant(h)
                expect(editor).to_have_text('关闭后保留的未发送草稿 😀')
                current=panel.locator('[data-agent-run="'+run['runId']+'"]');expect(current).to_have_attribute('data-run-status','interrupted',timeout=15000)
                expect(current.get_by_role('button',name='停止此运行',exact=True)).to_be_visible()
                expect(panel.locator('.assistant-composer-toolbar').get_by_role('button',name='停止执行',exact=True)).to_have_count(0)
                assert len(wire)==before
                current.get_by_role('button',name='核对结果',exact=True).click()
                current.get_by_role('button',name='继续执行',exact=True).click()
                expect(current).to_have_attribute('data-run-status','succeeded',timeout=25000)
                assert len(wire)==before+1
                items=query(h,'agent.run.list',sessionId=None,after=0,limit=10)['items'];assert len(items)==1 and items[0]['runId']==run['runId']
                assert c.snapshot(pid)['nodes']==[];context.close()
        finally:slow[0]=False;browser.close()
