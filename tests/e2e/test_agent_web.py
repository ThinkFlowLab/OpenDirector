"""Built web Agent, actual host/SDK/tools; only provider HTTP is controlled."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
import sys
from pathlib import Path
from threading import Thread
from time import monotonic
from uuid import uuid4
import pytest
from playwright.sync_api import sync_playwright,expect
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.launcher import LinuxHostLauncher
from .test_node_content import opened,command,settle

ROOT=Path(__file__).resolve().parents[2]

def uid():return str(uuid4())
def sse(text=None,tool=None,args=None):
    delta=dict(content=text) if text is not None else dict(tool_calls=[dict(index=0,id='controlled-call',type='function',function=dict(name=tool,arguments=json.dumps(args,ensure_ascii=False)))])
    return ''.join('data: '+json.dumps(v,ensure_ascii=False)+'\n\n' for v in [dict(choices=[dict(index=0,delta=delta)]),dict(choices=[dict(index=0,delta={},finish_reason='stop' if text is not None else 'tool_calls')],usage=dict(total_tokens=15))])+'data: [DONE]\n\n'

@pytest.fixture
def agent_web(request,monkeypatch,tmp_path):
    if getattr(request,'param',None):
        fixture=tmp_path/'builtins.json';fixture.write_text(json.dumps(request.param,ensure_ascii=False));monkeypatch.setenv('OPENDIRECTOR_TEST_BUILTINS',str(fixture))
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
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_POST(self):
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])));requests.append(body)
            data=state['respond'](body).encode();self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    class Launcher(LinuxHostLauncher):
        def spawn(self,arguments,directory):
            args=[sys.executable,str(ROOT/'tests/chat_host.py'),f'http://127.0.0.1:{server.server_port}',*arguments[3:]]
            return super().spawn(args,directory)
    host=HostControl(launcher=Launcher())
    try:
        host.start(web_directory=ROOT/'apps/web/dist',timeout=40)
        client=LocalClient();pid=client.enter_workspace()['workspace']['projectId']
        client.model_action(dict(contractVersion=1,action='save',operationId=uid(),expectedRevision=0,config=dict(kind='text',id=None,providerId='deepseek',modelName='controlled-web',keyAction='replace',apiKey='isolated-web-key'),testToken=None))
        with sync_playwright() as p:
            options={'executable_path':os.environ['CHROMIUM_PATH'],'chromium_sandbox':False} if os.environ.get('CHROMIUM_PATH') else {'channel':'chromium','chromium_sandbox':True}
            browser=p.chromium.launch(**options);page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            try:yield dict(page=page,client=client,pid=pid,requests=requests,state=state,errors=errors)
            finally:
                directory=ROOT/'.local/m8-06';directory.mkdir(parents=True,exist_ok=True)
                page.screenshot(path=str(directory/'last-browser.png'));browser.close()
    finally:host.stop(timeout=25);server.shutdown();server.server_close();thread.join(timeout=5)

def assistant(h):
    page=h['page'];page.get_by_role('button',name='与 AI 对话',exact=True).click()
    panel=page.get_by_role('complementary',name='AI 助手');editor=panel.get_by_role('textbox',name='创作想法')
    expect(editor).to_have_attribute('aria-readonly','false',timeout=20000);return panel,editor

def query(h,name,**payload):return h['client'].agent_query(dict(contractVersion=1,projectId=h['pid'],query=name,payload=payload))

def test_web_agent_creates_formal_result_and_fullscreen_readonly_preview(agent_web):
    h=agent_web;page=h['page'];panel,editor=assistant(h)
    expect(panel.get_by_role('button',name='上传文件',exact=True)).to_be_disabled()
    assert panel.get_by_role('button',name='引用画布节点',exact=True).count()==0
    assert panel.get_by_role('button',name='使用技能',exact=True).count()==0
    editor.fill('请写一个短剧本。');panel.get_by_role('button',name='发送消息',exact=True).click()
    result=panel.locator('[data-agent-result-node]');expect(result).to_have_count(1,timeout=25000)
    expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=25000)
    state=h['client'].snapshot(h['pid']);assert len(state['nodes'])==len(state['assets'])==len(state['resultVersions'])==1 and state['jobs']==[]
    nid=state['nodes'][0]['id'];expect(result).to_have_attribute('data-agent-result-node',nid)
    panel.get_by_role('button',name='全屏展示 AI 助手',exact=True).click();expect(panel).to_have_attribute('data-display-mode','fullscreen')
    expect(panel.locator('.agent-artifact-content')).to_be_visible();expect(panel.locator('.agent-artifact-content')).to_contain_text('小猫',timeout=10000)
    assert panel.locator('.node-history-trigger,.node-history,.node-port,.node-generation-overlay').count()==0
    page.reload();expect(page.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=15000)
    assert len(h['requests'])==3 and h['client'].snapshot(h['pid'])==state
    assert h['errors']==[]

def test_inline_reference_caret_enter_delete_and_saved_draft(agent_web):
    h=agent_web;source=command(h['client'],h['pid'],'node.create',dict(kind='image',title='参考图片',position=dict(x=200,y=100)))['location']['nodeId']
    settle(h['page']);panel,editor=assistant(h);editor.fill('前后');editor.press('Home');editor.press('ArrowRight');editor.press('@')
    picker=h['page'].get_by_role('dialog',name='引用画布节点');expect(picker).to_be_visible();editor.press('Escape');editor.press('ArrowLeft');expect(picker).to_have_count(0);editor.press('ArrowRight');expect(picker).to_be_visible()
    editor.press('Escape');expect(picker).to_have_count(0);editor.dispatch_event('pointerup');expect(picker).to_have_count(0)
    editor.press('ArrowLeft');editor.press('ArrowRight');expect(picker).to_be_visible();editor.press('Enter')
    expect(editor.locator('.prompt-reference')).to_have_count(1);expect(editor).to_have_text('前参考图片后');assert h['client'].snapshot(h['pid'])['references']==[]
    expect(panel.locator('.agent-input-scope')).to_be_visible();editor.press('Backspace');expect(editor.locator('.prompt-reference')).to_have_count(0)
    editor.press('Control+z');expect(editor.locator('.prompt-reference')).to_have_count(1)
    h['page'].wait_for_timeout(900);sid=query(h,'agent.session.list',after=0,limit=100)['items'][-1]['sessionId']
    draft=query(h,'agent.session.get',sessionId=sid)['session']['draft'];assert any(p.get('nodeId')==source for p in draft['parts'])
    h['page'].reload();expect(h['page'].get_by_role('textbox',name='创作想法')).to_have_text('前参考图片后',timeout=15000)
    assert h['requests']==[] and h['errors']==[]


def test_fullscreen_skill_library_entry_and_focus_return(agent_web):
    h=agent_web;page=h['page'];panel,editor=assistant(h)
    panel.get_by_role('button',name='全屏展示 AI 助手',exact=True).click()
    expect(panel).to_have_attribute('data-display-mode','fullscreen')
    header=page.get_by_role('navigation',name='工程工具')
    expect(header.get_by_role('button',name='素材库',exact=True)).to_be_visible()
    skills=header.get_by_role('button',name='技能库',exact=True);skills.click()
    library=page.get_by_role('dialog',name='技能库',exact=True);expect(library).to_be_visible()
    library.get_by_role('button',name='关闭技能库',exact=True).click();expect(skills).to_be_focused()
    expect(panel).to_have_attribute('data-display-mode','fullscreen')
    assert not h['errors']


def test_reference_picker_keyboard_categories_and_actual_image_payload(agent_web):
    import base64
    from .test_node_toolbar import imported
    from .test_node_content import png
    h=agent_web;client=h['client'];page=h['page'];raw=png(120,80)
    nid=imported(client,h['pid'],'image',raw,'reference.png',200,100)
    command(client,h['pid'],'node.create',dict(kind='text',title='纯文本参考',position=dict(x=700,y=200)))
    catalog=client.model_list();model=catalog['models'][0]
    client.model_action(dict(contractVersion=1,action='save',operationId=uid(),expectedRevision=catalog['revision'],config=dict(
        kind='text',id=model['id'],providerId='deepseek',modelName='deepseek-flash',keyAction='keep'),testToken=None))
    settle(page);panel,editor=assistant(h)
    h['state']['respond']=lambda body:sse('已经依据真实图片进行分析。')
    editor.fill('分析图片 @');picker=page.get_by_role('dialog',name='引用画布节点');expect(picker.get_by_role('option')).to_have_count(2)
    page.keyboard.press('ArrowRight');expect(editor).to_be_focused();expect(picker.get_by_role('button',name='图片',exact=True)).to_have_attribute('aria-pressed','true')
    expect(picker.get_by_role('option')).to_have_count(1);expect(picker.get_by_role('option').locator('small')).to_have_text('图片内容')
    page.keyboard.press('ArrowLeft');expect(picker.get_by_role('option')).to_have_count(2)
    page.keyboard.press('ArrowRight');page.keyboard.press('Enter')
    expect(editor.locator('.prompt-reference')).to_have_count(1);expect(editor).to_be_focused()
    expect(panel.locator('.agent-input-scope')).to_have_text('有内容的图片参考将提交真实图片。')
    panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=25000)
    blocks=h['requests'][0]['messages'][1]['content']
    assert base64.b64decode(next(b['image_url']['url'] for b in blocks if b['type']=='image_url').split(',',1)[1])==raw
    after=client.snapshot(h['pid']);assert any(n['id']==nid for n in after['nodes']) and len(after['nodes'])==2 and len(h['requests'])==1
    page.reload();expect(page.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=15000)
    assert len(h['requests'])==1 and not h['errors']


def test_skill_library_upload_conflicts_readonly_download_and_draft_use(agent_web,tmp_path):
    h=agent_web;page=h['page'];page.get_by_role('button',name='技能库',exact=True).click()
    library=page.get_by_role('dialog',name='技能库',exact=True)
    expect(library.get_by_role('button',name='全部',exact=True)).to_have_attribute('aria-pressed','true')
    raw='---\nname: 网页分镜规范\ndescription: 固定画面和对白\n---\n# 分镜规范\n\n**每段**包含画面和对白。'
    file=tmp_path/'任意名称.txt';file.write_text(raw)
    library.get_by_label('上传技能文件').set_input_files(file)
    expect(library.get_by_label('技能只读详情')).to_contain_text('每段',timeout=12000)
    expect(library.get_by_role('heading',name='分镜规范')).to_be_visible()
    assert library.locator('[contenteditable=true],textarea').count()==0
    assert library.locator('.skill-detail>small,.skill-management').count()==0
    for label in ['更新上传','删除技能','下载','用于对话']:expect(library.get_by_role('button',name=label,exact=True)).to_be_visible()
    with page.expect_download() as download:library.get_by_role('button',name='下载',exact=True).click()
    assert download.value.suggested_filename=='网页分镜规范.zip'
    library.get_by_role('button',name='用于对话',exact=True).click()
    panel=page.get_by_role('complementary',name='AI 助手');editor=panel.get_by_role('textbox',name='创作想法')
    expect(editor.locator('.prompt-reference')).to_have_count(1,timeout=15000)
    expect(editor).to_have_text('网页分镜规范');assert h['requests']==[] and h['client'].snapshot(h['pid'])['nodes']==[]
    page.get_by_role('button',name='技能库',exact=True).click();library.get_by_label('上传技能文件').set_input_files(file)
    confirm=page.get_by_role('alertdialog',name='更新同名技能');expect(confirm).to_be_visible()
    assert h['client'].skill_request('list',dict(contractVersion=1,search='',source='all',after=None,limit=20))['items'][0]['version']==1
    with page.expect_response(lambda response:response.url.endswith('/api/v1/skills/action')) as updated:
        confirm.get_by_role('button',name='确认更新').click()
    assert updated.value.json()['skill']['version']==2
    library.get_by_role('button',name='更新上传',exact=True).click()
    file.write_text(raw.replace('网页分镜规范','新名称规范'))
    library.get_by_label('上传技能文件').set_input_files(file)
    add=page.get_by_role('alertdialog',name='添加新技能');expect(add).to_be_visible();add.get_by_role('button',name='作为新技能添加').click()
    expect(library.locator('.skill-detail-heading')).to_contain_text('新名称规范',timeout=12000)
    assert h['client'].skill_request('list',dict(contractVersion=1,search='',source='all',after=None,limit=20))['total']==2
    library.get_by_role('button',name='返回技能库').click();library.get_by_role('textbox',name='搜索技能名称和描述').fill('网页')
    expect(library.locator('.skill-card')).to_have_count(1)
    library.locator('.skill-card').click();library.get_by_role('button',name='返回技能库').click();expect(library.get_by_role('textbox',name='搜索技能名称和描述')).to_have_value('网页')
    assert h['errors']==[]


def import_skill(h,name,body='按固定格式回答。',*,extra=None):
    import base64
    header=''.join(f'{key}: {json.dumps(value,ensure_ascii=False)}\n' for key,value in (extra or {}).items())
    return h['client'].skill_request('action',dict(contractVersion=1,action='import',operationId=uid(),skillId=None,expectedVersion=None,
        filename='any-name.md',contentBase64=base64.b64encode(f'---\nname: {name}\ndescription: 网页技能验收\n{header}---\n{body}'.encode()).decode()))['skill']


def test_skill_picker_atomic_replacement_version_choice_and_run_evidence(agent_web):
    h=agent_web;first=import_skill(h,'规范一');second=import_skill(h,'规范二',extra={'author':'FROZEN-SKILL-AUTHOR','allowed_tools':['text_save']})
    panel,editor=assistant(h);page=h['page'];editor.fill('前后');editor.press('Home');editor.press('ArrowRight');editor.press('$')
    picker=page.get_by_role('dialog',name='选择技能');expect(picker.get_by_role('option')).to_have_count(2)
    expect(picker.get_by_role('option').first.locator('small')).to_have_text('网页技能验收')
    editor.press('Enter')
    expect(editor).to_have_text('前规范一后');editor.press('$');expect(picker.get_by_role('option')).to_have_count(2);h['page'].keyboard.press('ArrowDown');h['page'].keyboard.press('Enter')
    expect(editor).to_have_text('前规范二后');expect(editor.locator('.prompt-reference')).to_have_count(1)
    editor.press('Control+z');expect(editor).to_have_text('前规范一$后');editor.press('Control+y');expect(editor).to_have_text('前规范二后')
    file='---\nname: 规范二\ndescription: 新版本\nauthor: UPDATED-SKILL-AUTHOR\n---\n新版。'
    import base64
    h['client'].skill_request('action',dict(contractVersion=1,action='import',operationId=uid(),skillId=second['skillId'],expectedVersion=1,
        filename='v2.txt',contentBase64=base64.b64encode(file.encode()).decode()))
    panel.get_by_role('button',name='发送消息',exact=True).click();expect(panel.get_by_role('button',name='使用已选版本发送')).to_be_visible();assert h['requests']==[]
    panel.get_by_role('button',name='使用已选版本发送').click();expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=25000)
    run=query(h,'agent.run.list',sessionId=None,after=0,limit=10)['items'][0]
    evidence=query(h,'agent.run.records',runId=run['runId'],kind='skill_evidence',after=0,limit=10)['items']
    assert evidence[0]['input']['version']=='1' and evidence[0]['snapshot']['document']['name']=='规范二'
    assert evidence[0]['snapshot']['document']['extraMetadata']=={'author':'FROZEN-SKILL-AUTHOR','allowed_tools':['text_save']}
    assert all('FROZEN-SKILL-AUTHOR' not in json.dumps(body,ensure_ascii=False) for body in h['requests'])
    expect(editor).to_have_text('');editor.fill('普通讨论');panel.get_by_role('button',name='发送消息',exact=True).click();expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(2,timeout=25000)
    run=query(h,'agent.run.list',sessionId=None,after=0,limit=10)['items'][-1]
    assert query(h,'agent.run.records',runId=run['runId'],kind='skill_evidence',after=0,limit=10)['items']==[]
    assert h['errors']==[]


def test_empty_picker_enter_does_not_send_or_newline_and_deleted_skill_keeps_draft(agent_web):
    h=agent_web;panel,editor=assistant(h);page=h['page'];editor.fill('$');picker=page.get_by_role('dialog',name='选择技能')
    expect(picker).to_contain_text('暂无符合条件的技能');editor.press('Enter');expect(editor).to_have_text('$');assert h['requests']==[]
    editor.press('Escape');editor.fill('第一行');editor.press('Shift+Enter');page.keyboard.insert_text('第');expect(editor).to_have_text('第一行\n第')
    meta=import_skill(h,'待删除技能');editor.fill('$');expect(picker.get_by_role('option')).to_have_count(1);editor.press('Enter')
    h['client'].skill_request('action',dict(contractVersion=1,action='delete',operationId=uid(),skillId=meta['skillId'],expectedVersion=1))
    panel.get_by_role('button',name='发送消息',exact=True).click();expect(panel.get_by_role('alert')).to_contain_text('技能不存在或已删除');expect(editor).to_have_text('待删除技能');assert h['requests']==[]
    assert h['errors']==[]



@pytest.mark.parametrize('delay',['before_acceptance','after_acceptance'])
def test_inflight_submit_shows_sending_until_receipt_without_reconciliation_warning(agent_web,delay):
    h=agent_web;page=h['page'];panel,editor=assistant(h);held=[]
    def hold(route):
        response=route.fetch() if delay=='after_acceptance' else None
        held.append((route,response))
    page.route('**/api/v1/agent/submit',hold,times=1)
    editor.fill('只讨论色调，不修改画布。');panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(panel.get_by_role('status').filter(has_text='正在发送…')).to_be_visible()
    pending=panel.locator('[data-agent-submission-state="sending"]')
    expect(pending.locator('.chat-message-label')).to_have_text('你')
    expect(pending.locator('.chat-message-content')).to_have_text('正在发送…')
    expect(panel.locator('.assistant-composer-area').get_by_text('正在发送…',exact=True)).to_have_count(0)
    expect(panel.locator('.assistant-welcome')).to_have_count(0)
    expect(panel.locator('[data-agent-run]')).to_have_count(0)
    expect(panel.get_by_text('原提交结果需核对，草稿保留。',exact=True)).to_have_count(0)
    expect(panel.get_by_role('button',name='核对原提交',exact=True)).to_have_count(0)
    expect(panel.get_by_role('button',name='发送消息',exact=True)).to_be_disabled()
    expect(editor).to_have_text('只讨论色调，不修改画布。')
    page.wait_for_timeout(600)
    deadline=monotonic()+30
    while not held and monotonic()<deadline:page.wait_for_timeout(50)
    assert len(held)==1
    evidence=ROOT/'.local/assistant-submit-display';evidence.mkdir(parents=True,exist_ok=True)
    page.screenshot(path=str(evidence/(('harmony' if 'runtime' in h else 'desktop')+'-'+delay+'.png')))
    expect(panel.get_by_text('原提交结果需核对，草稿保留。',exact=True)).to_have_count(0)
    assert len(query(h,'agent.run.list',sessionId=None,after=0,limit=10)['items'])==int(delay=='after_acceptance')
    route,response=held[0]
    if response is None:route.continue_()
    else:route.fulfill(response=response)
    expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=30000)
    expect(panel.get_by_text('正在发送…',exact=True)).to_have_count(0)
    expect(panel.locator('[data-agent-submission-state]')).to_have_count(0)
    expect(panel.locator('.chat-message--user')).to_have_count(1)
    expect(panel.locator('.chat-message--user .chat-message-content')).to_have_text('只讨论色调，不修改画布。')
    expect(panel.get_by_text('原提交结果需核对，草稿保留。',exact=True)).to_have_count(0)
    assert len(query(h,'agent.run.list',sessionId=None,after=0,limit=10)['items'])==1
    assert len(h['requests'])==1 and h['client'].snapshot(h['pid'])['nodes']==[] and h['errors']==[]


def test_unaccepted_unknown_submit_survives_reload_and_rechecks_original_input(agent_web):
    h=agent_web;page=h['page'];panel,editor=assistant(h);inputs=[]
    def lost(route):
        inputs.append(route.request.post_data_json);route.abort('connectionreset')
    page.route('**/api/v1/agent/submit',lost,times=1)
    editor.fill('讨论声音层次，不改画布。');panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(panel.get_by_role('button',name='核对原提交',exact=True)).to_be_enabled()
    expect(panel.get_by_text('原提交结果需核对，草稿保留。',exact=True)).to_be_visible()
    expect(panel.locator('[data-agent-submission-state="unknown"] .chat-message-content')).to_have_text('发送结果待确认')
    assert not query(h,'agent.run.list',sessionId=None,after=0,limit=10)['items']
    page.reload();expect(editor).to_have_text('讨论声音层次，不改画布。',timeout=15000)
    expect(panel.locator('[data-agent-submission-state="unknown"]')).to_have_count(1)
    expect(panel.get_by_role('button',name='核对原提交',exact=True)).to_be_enabled()
    held=[]
    def hold(route):inputs.append(route.request.post_data_json);held.append(route)
    page.route('**/api/v1/agent/submit',hold,times=1)
    panel.get_by_role('button',name='核对原提交',exact=True).click()
    expect(panel.get_by_text('正在发送…',exact=True)).to_be_visible()
    expect(panel.get_by_role('button',name='核对原提交',exact=True)).to_have_count(0)
    assert len(held)==1 and inputs[0]==inputs[1]
    held[0].continue_()
    expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=30000)
    expect(panel.get_by_text('原提交结果需核对，草稿保留。',exact=True)).to_have_count(0)
    assert len(query(h,'agent.run.list',sessionId=None,after=0,limit=10)['items'])==1
    assert len(h['requests'])==1 and h['errors']==[]


def test_rejected_submit_keeps_draft_without_unknown_receipt_warning(agent_web):
    h=agent_web;page=h['page'];panel,editor=assistant(h)
    page.route('**/api/v1/agent/submit',lambda route:route.fulfill(status=400,content_type='application/json',body=json.dumps(dict(contractVersion=1,code='INVALID_ARGUMENT',message='受控提交拒绝',path='/',capability=None))),times=1)
    editor.fill('拒绝后保留输入');panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(panel.locator('.chat-error')).to_have_text('受控提交拒绝')
    expect(editor).to_have_text('拒绝后保留输入')
    expect(panel.get_by_text('正在发送…',exact=True)).to_have_count(0)
    expect(panel.locator('[data-agent-submission-state]')).to_have_count(0)
    expect(panel.get_by_text('原提交结果需核对，草稿保留。',exact=True)).to_have_count(0)
    expect(panel.get_by_role('button',name='发送消息',exact=True)).to_be_enabled()
    assert h['requests']==[] and h['errors']==[]


def test_sending_placeholder_covers_draft_save_and_preserves_newer_edits(agent_web):
    h=agent_web;page=h['page'];panel,editor=assistant(h);held=[]
    page.route('**/api/v1/agent/draft',lambda route:held.append(route),times=1)
    editor.fill('保存阶段原输入');panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(panel.locator('[data-agent-submission-state="sending"]')).to_be_visible()
    deadline=monotonic()+10
    while not held and monotonic()<deadline:page.wait_for_timeout(30)
    assert len(held)==1 and h['requests']==[]
    editor.fill('发送期间的新草稿');held[0].continue_()
    expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=30000)
    expect(panel.locator('.chat-message--user .chat-message-content')).to_have_text('保存阶段原输入')
    expect(editor).to_have_text('发送期间的新草稿')
    expect(panel.locator('[data-agent-submission-state]')).to_have_count(0)
    assert len(h['requests'])==1 and h['errors']==[]


def test_sending_placeholder_is_scoped_to_original_session(agent_web):
    h=agent_web;page=h['page'];panel,editor=assistant(h)
    first=query(h,'agent.session.list',after=0,limit=100)['items'][0]['sessionId']
    panel.get_by_role('button',name='新建会话',exact=True).click();expect(editor).to_have_attribute('aria-readonly','false')
    sessions=query(h,'agent.session.list',after=0,limit=100)['items'];second=next(s['sessionId'] for s in sessions if s['sessionId']!=first)
    held=[];page.route('**/api/v1/agent/submit',lambda route:held.append(route),times=1)
    editor.fill('第二会话的提交');panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(panel.locator('[data-agent-submission-state="sending"]')).to_be_visible()
    deadline=monotonic()+10
    while not held and monotonic()<deadline:page.wait_for_timeout(30)
    assert len(held)==1
    panel.get_by_role('button',name='会话历史',exact=True).click();panel.locator('[data-agent-session="'+first+'"]').click()
    expect(panel.get_by_role('status').filter(has_text='正在读取会话…')).to_have_count(0)
    expect(panel.locator('[data-agent-submission-state]')).to_have_count(0)
    expect(editor).to_have_text('')
    held[0].continue_()
    expect(panel.get_by_role('button',name='核对原提交',exact=True)).to_be_visible(timeout=30000)
    panel.get_by_role('button',name='会话历史',exact=True).click();panel.locator('[data-agent-session="'+second+'"]').click()
    expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=30000)
    expect(panel.locator('.chat-message--user .chat-message-content')).to_have_text('第二会话的提交')
    expect(panel.locator('[data-agent-submission-state]')).to_have_count(0)
    assert len(h['requests'])==1 and h['errors']==[]


def test_host_prepares_assistant_before_first_send_without_submission_metrics(agent_web):
    h=agent_web;page=h['page'];panel,editor=assistant(h);headers=[]
    response=page.request.get(h['client'].url+'/api/v1/agent/readiness');assert response.status==204 and response.body()==b''
    if 'runtime' in h:
        engine=h['runtime'].agent_engine;assert engine.ready.is_set() and engine.loop.is_running()
    assert h['requests']==[] and not query(h,'agent.run.list',sessionId=None,after=0,limit=10)['items']
    page.on('response',lambda response:headers.append(response.headers.get('server-timing','')) if response.url.endswith('/api/v1/agent/submit') else None)
    for count in (1,2):
        editor.fill('讨论本次色调');panel.get_by_role('button',name='发送消息',exact=True).click()
        expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(count,timeout=30000)
    assert headers==['','']
    assert page.evaluate("performance.getEntriesByName('opendirector.agent.submit','measure').length")==0
    assert len(h['requests'])==2 and h['errors']==[]


def test_unavailable_assistant_keeps_draft_and_can_recheck_without_global_recovery(agent_web):
    h=agent_web;page=h['page']
    page.route('**/api/v1/agent/readiness',lambda route:route.fulfill(status=503,content_type='application/json',body=json.dumps(dict(contractVersion=1,code='AGENT_ENGINE_UNAVAILABLE',message='助手运行环境不可用，请修复后重新启动工作台。',path='/',capability=None))))
    panel,editor=assistant(h);expect(panel.get_by_text('助手运行环境不可用，请修复后重新启动工作台。',exact=True)).to_be_visible()
    editor.fill('助手不可用时保留的新草稿');expect(panel.get_by_role('button',name='发送消息',exact=True)).to_be_disabled()
    expect(page.locator('.project-sync-status')).to_have_text('已同步')
    if 'runtime' in h:assert page.evaluate("window.__opendirectorWorkbench.report.phase")== 'ready'
    assert h['requests']==[]
    page.unroute('**/api/v1/agent/readiness');panel.get_by_role('button',name='重新检查助手',exact=True).click()
    expect(panel.get_by_role('button',name='重新检查助手',exact=True)).to_have_count(0)
    expect(editor).to_have_text('助手不可用时保留的新草稿');expect(panel.get_by_role('button',name='发送消息',exact=True)).to_be_enabled()
    panel.get_by_role('button',name='发送消息',exact=True).click();expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=30000)
    assert len(h['requests'])==1 and h['errors']==[]


def test_unknown_acceptance_replays_exact_input_without_duplicate_creation(agent_web):
    h=agent_web;page=h['page'];panel,editor=assistant(h);lost=[]
    def once(route):
        if lost:route.continue_();return
        route.fetch();lost.append(True);route.abort('connectionreset')
    page.route('**/api/v1/agent/submit',once)
    editor.fill('请生成网页剧本。');panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(panel.get_by_role('button',name='核对原提交')).to_be_visible(timeout=15000);expect(editor).to_have_text('请生成网页剧本。')
    panel.get_by_role('button',name='核对原提交').click();expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=25000)
    assert len(h['client'].snapshot(h['pid'])['nodes'])==1 and len(h['requests'])==3
    assert h['errors']==[]


def test_close_observes_without_cancelling_and_explicit_stop_is_formal(agent_web):
    from time import sleep
    h=agent_web;page=h['page'];original=h['state']['respond']
    def slow(body):sleep(2);return original(body)
    h['state']['respond']=slow;panel,editor=assistant(h);editor.fill('只讨论氛围。');panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(panel.get_by_role('button',name='停止执行',exact=True)).to_be_visible(timeout=15000)
    panel.get_by_role('button',name='关闭AI 助手',exact=True).click();page.wait_for_timeout(2400)
    page.get_by_role('button',name='与 AI 对话',exact=True).click();expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=15000)
    assert len(h['requests'])==1
    editor.fill('再讨论一次。');panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(panel.get_by_role('button',name='停止执行',exact=True)).to_be_visible(timeout=15000);panel.get_by_role('button',name='停止执行',exact=True).click()
    expect(panel.locator('[data-run-status="stopped"]')).to_have_count(1,timeout=25000)
    assert h['client'].snapshot(h['pid'])['nodes']==[] and h['errors']==[]


def test_remote_draft_conflict_survives_refresh_and_requires_explicit_choice(agent_web):
    h=agent_web;page=h['page'];panel,editor=assistant(h);editor.fill('本页草稿');page.wait_for_timeout(900)
    session=query(h,'agent.session.list',after=0,limit=10)['items'][0]
    remote=dict(parts=[dict(type='text',text='外部修改')],modelId=None,mode='write')
    h['client'].agent_action('draft',dict(contractVersion=1,projectId=h['pid'],sessionId=session['sessionId'],expectedRevision=session['revision'],draft=remote))
    editor.fill('本页继续输入');expect(panel.get_by_role('button',name='使用已保存草稿')).to_be_visible(timeout=10000)
    page.reload();expect(editor).to_have_text('本页继续输入',timeout=15000);expect(panel.get_by_role('button',name='使用已保存草稿')).to_be_visible()
    panel.get_by_role('button',name='使用已保存草稿').click();expect(editor).to_have_text('外部修改');assert h['requests']==[] and h['errors']==[]


def test_accepted_input_and_result_preview_stay_fixed_after_newer_edits(agent_web):
    h=agent_web;page=h['page'];panel,editor=assistant(h);captured=[]
    def delayed(route):
        response=route.fetch();captured.append(True);editor.focus();page.keyboard.insert_text('后续草稿');route.fulfill(response=response)
    page.route('**/api/v1/agent/submit',delayed,times=1)
    editor.fill('生成短剧本。');panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=25000)
    expect(editor).to_contain_text('后续草稿');run=query(h,'agent.run.list',sessionId=None,after=0,limit=10)['items'][0];assert run['input']['text']=='生成短剧本。'
    state=h['client'].snapshot(h['pid']);node=state['nodes'][0]
    command(h['client'],h['pid'],'node.save_text',dict(nodeId=node['id'],text='人工后续修改',format='plain',baseResultVersionId=node['currentResultVersionId'],baseSelectionRevision=node['selectionRevision'],importToken=None),[dict(objectType='node',id=node['id'],revision=node['revision'])])
    panel.get_by_role('button',name='全屏展示 AI 助手',exact=True).click();expect(panel.locator('.agent-artifact-content')).to_contain_text('小猫',timeout=15000)
    assert '人工后续修改' not in panel.locator('.agent-artifact-content').inner_text();assert h['errors']==[]


@pytest.mark.parametrize('agent_web',[[dict(skillId='e0c58119-e674-4f8c-b297-c88068058b10',version=1,updatedAt='2026-11-22T00:00:00Z',document=dict(name='内置验收规范',description='只在隔离测试注册',instructions='# 只读内置技能\n仅在对话分析，不改画布。',resources=[],requiredTools=[]))]],indirect=True)
def test_builtin_readonly_download_use_and_reserved_name_upload(agent_web,tmp_path):
    h=agent_web;page=h['page'];page.get_by_role('button',name='技能库',exact=True).click();library=page.get_by_role('dialog',name='技能库',exact=True)
    library.get_by_role('button',name='内置技能',exact=True).click();expect(library.locator('.skill-card')).to_have_count(1);library.locator('.skill-card').click()
    expect(library.get_by_label('技能只读详情')).to_contain_text('只读内置技能');assert library.get_by_text('管理技能',exact=True).count()==0
    assert library.get_by_role('button',name='更新上传',exact=True).count()==library.get_by_role('button',name='删除技能',exact=True).count()==0
    with page.expect_download() as download:library.get_by_role('button',name='下载',exact=True).click()
    assert download.value.suggested_filename=='内置验收规范.zip'
    library.get_by_role('button',name='返回技能库').click();file=tmp_path/'duplicate.any';file.write_text('---\nname: 内置验收规范\ndescription: 重名\n---\n正文。')
    library.get_by_label('上传技能文件').set_input_files(file);expect(page.locator('.notification-message').filter(has_text='与内置技能重名')).to_be_visible()
    assert h['client'].skill_request('list',dict(contractVersion=1,search='',source='all',after=None,limit=20))['total']==1
    library.locator('.skill-card').click();library.get_by_role('button',name='用于对话').click();panel=page.get_by_role('complementary',name='AI 助手');expect(panel.get_by_role('textbox',name='创作想法')).to_have_text('内置验收规范',timeout=15000)
    assert h['requests']==[] and h['errors']==[]


def test_controlled_media_result_projection_is_readonly_lazy_and_stops_on_hide(agent_web,tmp_path):
    """Presentation-only fixture over actual assets; does not claim Agent media tools."""
    from io import BytesIO
    import subprocess,wave
    from .test_node_toolbar import imported
    from .test_node_content import png
    h=agent_web;page=h['page'];movie=tmp_path/'clip.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=teal:s=32x24:r=2:d=8','-c:v','libx264','-threads','1','-pix_fmt','yuv420p',str(movie)],check=True,capture_output=True,timeout=20)
    buf=BytesIO()
    with wave.open(buf,'wb') as sound:sound.setparams((1,2,16000,0,'NONE','not compressed'));sound.writeframes(b'\0\0'*16000*8)
    ids=[imported(h['client'],h['pid'],kind,raw,name,200+i*400,200) for i,(kind,raw,name) in enumerate([('image',png(32,24),'still.png'),('video',movie.read_bytes(),'clip.mp4'),('audio',buf.getvalue(),'sound.wav')])]
    snapshot=h['client'].snapshot(h['pid']);calls=[]
    for nid in ids:
        node=next(n for n in snapshot['nodes'] if n['id']==nid);result=next(r for r in snapshot['resultVersions'] if r['id']==node['currentResultVersionId'])
        calls.append(dict(status='succeeded',intent=dict(name='node_create'),result=dict(status='succeeded',data=dict(node=dict(id=nid,title=node['title'])),location=dict(nodeId=nid,resultVersionId=result['id'],assetId=result['asset']['assetId']))))
    subprocess.run(['node','--input-type=module','-e',"import {build} from 'vite';import react from '@vitejs/plugin-react';await build({configFile:false,plugins:[react()],define:{'process.env.NODE_ENV':'\"production\"'},logLevel:'silent',build:{outDir:'.local/m8-06/presentation',emptyOutDir:true,lib:{entry:'apps/web/tests/fixtures/agent-results.tsx',formats:['iife'],name:'AgentFixture',fileName:()=> 'fixture.js'}}});"],cwd=ROOT,check=True,capture_output=True,timeout=30)
    for css in (ROOT/'.local/m8-06/presentation').glob('*.css'):page.add_style_tag(path=str(css))
    page.add_script_tag(path=str(ROOT/'.local/m8-06/presentation/fixture.js'))
    page.evaluate('v=>{window.mediaFixture=AgentFixture.mount({snapshot:v.snapshot},v.calls)}',dict(snapshot=snapshot,calls=calls))
    fixture=page.locator('#agent-result-fixture');expect(fixture.locator('video')).to_have_count(1);expect(fixture.locator('audio')).to_have_count(1)
    assert fixture.locator('.node-history-trigger,.node-port,.node-toolbar').count()==0
    assert fixture.locator('video').evaluate('el=>el.paused')
    video=fixture.locator('[data-agent-result-node]').nth(1);video.locator('.preview-media').hover();page.wait_for_function('()=>!document.querySelector("#agent-result-fixture video").paused')
    audio=fixture.locator('[data-agent-result-node]').nth(2);audio.locator('.preview-media').hover();audio.get_by_role('button',name='播放',exact=True).click()
    page.wait_for_function('()=>!document.querySelector("#agent-result-fixture audio").paused');assert fixture.locator('video').evaluate('el=>el.paused')
    page.evaluate('()=>{window.heldAudio=document.querySelector("#agent-result-fixture audio");window.mediaFixture.render(false)}')
    expect(fixture.locator('audio,video')).to_have_count(0);page.wait_for_function('()=>window.heldAudio.paused')
    assert h['client'].snapshot(h['pid'])==snapshot and h['requests']==[] and h['errors']==[]


def test_switching_sessions_keeps_separate_drafts_and_editor_undo(agent_web):
    h=agent_web;page=h['page'];panel,editor=assistant(h);editor.fill('第一会话');editor.press('End');page.keyboard.insert_text('新增');page.wait_for_timeout(900)
    panel.get_by_role('button',name='新建会话',exact=True).click();expect(editor).to_have_attribute('aria-readonly','false');expect(editor).to_have_text('')
    editor.press('Control+z');expect(editor).to_have_text('');editor.fill('第二会话');page.wait_for_timeout(900)
    panel.get_by_role('button',name='会话历史',exact=True).click();panel.locator('.assistant-sessions>button[aria-current=false]').first.click()
    expect(editor).to_have_text('第一会话新增');assert h['requests']==[] and h['errors']==[]
