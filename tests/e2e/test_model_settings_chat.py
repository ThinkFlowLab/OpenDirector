"""Real Host/Chromium/CLI against a controlled local OpenAI-compatible service."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
from threading import Thread
import time
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from playwright.sync_api import expect,sync_playwright
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.launcher import LinuxHostLauncher
from opendirector_connection.discovery import discover,request_json
from .test_prompt_mentions import create
from .test_generation_panel import WEB_DIRECTORY,open_panel
from .test_node_content import settle,opened


@pytest.fixture
def provider():
    class Calls(list):fail_discovery=False
    calls=Calls()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def reply(self,status,value):
            data=json.dumps(value).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
        def do_GET(self):
            if self.headers.get('Authorization')!='Bearer browser-secret':return self.reply(401,{'error':'browser-secret'})
            if calls.fail_discovery:return self.reply(404,{'error':'no list'})
            self.reply(200,{'data':[{'id':'model-a','name':'模型 A'},{'id':'model-b','name':'模型 B'},{'id':'slow'}]})
        def do_POST(self):
            value=json.loads(self.rfile.read(int(self.headers['Content-Length'])));calls.append(value)
            if self.headers.get('Authorization')!='Bearer browser-secret':return self.reply(401,{'error':'browser-secret'})
            self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
            try:
                def frame(delta,reason=None):
                    self.wfile.write(('data: '+json.dumps({'choices':[{'index':0,'delta':delta,'finish_reason':reason}]},ensure_ascii=False)+'\n\n').encode());self.wfile.flush()
                frame({'reasoning_content':'已收到请求，思考内容单独处理。'})
                if value['model']=='slow':
                    for _ in range(60):frame({'content':'部分内容 '});time.sleep(.12)
                elif value['messages'][-1]['content']=='Reply with OK only.':frame({'content':'OK'})
                else:frame({'content':'已收到：'+value['messages'][-1]['content']})
                frame({},'stop');self.wfile.write(b'data: [DONE]\n\n');self.wfile.flush()
            except (BrokenPipeError,ConnectionResetError):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    yield f'http://127.0.0.1:{server.server_port}/v1',calls
    server.shutdown();server.server_close();thread.join(timeout=5)


@pytest.fixture
def workbench(provider):
    endpoint,_=provider
    class Launcher(LinuxHostLauncher):
        def spawn(self,arguments,directory):
            return super().spawn([sys.executable,'-m','tests.chat_host',endpoint,*arguments[3:]],directory)
    host=HostControl(launcher=Launcher());host.start(web_directory=WEB_DIRECTORY,timeout=30)
    try:
        client=LocalClient();pid=client.enter_workspace()['workspace']['projectId']
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                yield client,pid,page,errors
            finally:browser.close()
    finally:host.stop(timeout=20)


def models(page):return page.get_by_role('dialog',name='模型接入',exact=True)
def delete_confirmation(page):return page.get_by_role('alertdialog',name='删除模型配置',exact=True)
def settings(page):
    page.get_by_role('button',name='设置',exact=True).click()
    page.get_by_role('menuitem',name='模型设置',exact=True).click()
    expect(models(page)).to_be_visible();expect(models(page).get_by_role('button',name='添加服务',exact=True)).to_be_enabled()
    return models(page)


def expect_model_options(dialog,count):
    field=dialog.get_by_label('模型名称',exact=True);field.click()
    expect(dialog.get_by_role('listbox',name='模型候选列表',exact=True).get_by_role('option')).to_have_count(count)
    field.press('Escape')


def chat_settings(page):
    trigger=page.get_by_test_id('assistant-model-trigger');expect(trigger).to_be_enabled()
    has_menu=trigger.get_attribute('aria-haspopup')=='menu';trigger.click()
    if has_menu:page.get_by_role('menu',name='对话模型选择',exact=True).get_by_role('menuitem',name='模型设置',exact=True).click()
    expect(models(page)).to_be_visible()


def add(page,name,provider='deepseek',testing=False):
    dialog=models(page);dialog.get_by_role('button',name='添加服务',exact=True).click()
    expect(dialog.get_by_label('API Base URL',exact=True)).to_have_count(0)
    dialog.get_by_role('combobox',name='服务商',exact=True).click()
    dialog.get_by_role('option',name='MiniMax' if provider=='minimax' else 'DeepSeek',exact=True).click()
    expect(dialog.get_by_label('API Base URL',exact=True)).to_have_count(0)
    dialog.get_by_label('API Key',exact=True).fill('browser-secret')
    dialog.get_by_role('button',name='发现模型',exact=True).click()
    expect(page.locator('.notification-message').filter(has_text='已发现 3 个模型')).to_be_visible()
    expect_model_options(dialog,3)
    dialog.get_by_label('模型名称',exact=True).fill(name)
    if testing:
        dialog.get_by_role('button',name='测试连接',exact=True).click()
        expect(page.locator('.notification-message').filter(has_text='连接测试通过。').last).to_be_visible()
    dialog.get_by_role('button',name='保存',exact=True).click()
    card=dialog.locator('.model-card').filter(has=page.get_by_role('heading',name=f'{"MiniMax" if provider=="minimax" else "DeepSeek"} · {name}',exact=True))
    expect(card).to_be_visible();return card


def test_settings_shared_catalog_default_edit_unknown_delete_cli_and_reopen(workbench,provider):
    c,pid,page,errors=workbench;url,calls=provider;before=c.snapshot(pid)
    dialog=settings(page)
    expect(dialog.get_by_role('tab')).to_have_count(4)
    expect(dialog.get_by_role('tab',name='图片',exact=True)).to_be_enabled()
    dialog.get_by_role('button',name='添加服务',exact=True).click()
    selector=dialog.get_by_role('combobox',name='服务商',exact=True)
    selector.press('ArrowDown')
    for name in ['DeepSeek','MiniMax']:
        logo=dialog.get_by_role('option',name=name,exact=True).locator('img')
        expect(logo).to_have_js_property('complete',True)
        assert logo.evaluate('image=>image.naturalWidth>0')
    selector.press('End');selector.press('Enter')
    expect(dialog.get_by_label('API Base URL',exact=True)).to_have_count(0)
    selector.press('ArrowDown');selector.press('Escape')
    expect(dialog.get_by_role('listbox',name='服务商列表',exact=True)).to_have_count(0)
    expect(dialog.get_by_role('navigation',name='模型配置位置',exact=True)).to_be_visible()
    expect(selector).to_be_focused()
    selector.click();dialog.get_by_role('navigation',name='模型配置位置',exact=True).click()
    expect(dialog.get_by_role('listbox',name='服务商列表',exact=True)).to_have_count(0)
    selector.press('Home');selector.press('Enter')
    expect(dialog.get_by_label('API Base URL',exact=True)).to_have_count(0)
    dialog.get_by_role('button',name='返回模型列表',exact=True).click()
    first=add(page,'model-a',testing=True);expect(first.get_by_role('button',name='默认',exact=True)).to_be_disabled()
    second=add(page,'model-b','minimax');expect(second.get_by_role('button',name='设为默认',exact=True)).to_be_enabled()
    second.get_by_role('button',name='编辑',exact=True).click()
    expect(dialog.get_by_label('API Key',exact=True)).to_have_value('')
    expect(dialog.get_by_label('API Key',exact=True)).to_have_attribute('placeholder','已配置，留空保留原密钥')
    dialog.get_by_role('button',name='测试连接',exact=True).click();expect(page.locator('.notification-message').filter(has_text='连接测试通过。').last).to_be_visible()
    dialog.get_by_label('模型名称',exact=True).fill('model-b-renamed')
    dialog.get_by_role('button',name='取消',exact=True).click();expect(second).to_be_visible()
    # Catalog polling must not silently advance the baseline of an open form.
    second.get_by_role('button',name='编辑',exact=True).click()
    model_b=next(m for m in c.model_list()['models'] if m['modelName']=='model-b')
    c.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':c.model_list()['revision'],
        'config':{'kind':'text','id':model_b['id'],'providerId':'minimax','modelName':'model-b-external','keyAction':'keep'},'testToken':None})
    with page.expect_response(lambda response: response.url.endswith('/api/v1/models') and response.request.method=='GET'):
        pass
    dialog.get_by_role('button',name='保存',exact=True).click()
    expect(dialog.locator('.model-conflict')).to_contain_text('已变化')
    expect(dialog.get_by_label('模型名称',exact=True)).to_have_value('model-b')
    dialog.get_by_role('button',name='保留输入并更新基线',exact=True).click()
    dialog.get_by_role('button',name='保存',exact=True).click();expect(second).to_be_visible()
    # Lose a confirmed mutation's response; recover by its public operation identity.
    captured=[]
    def lose(route):
        if route.request.post_data_json.get('action')=='default':captured.append(route.request.post_data_json);route.fetch();route.abort('failed')
        else:route.continue_()
    page.route('**/api/v1/models/actions',lose);second.get_by_role('button',name='设为默认',exact=True).click()
    expect(dialog.get_by_role('button',name='核对操作',exact=True)).to_be_visible();page.unroute('**/api/v1/models/actions',lose)
    dialog.get_by_role('button',name='核对操作',exact=True).click();expect(second.get_by_role('button',name='默认',exact=True)).to_be_disabled()
    values=c.model_list();assert len(values['models'])==2 and 'browser-secret' not in json.dumps(values)
    receipt=c.model_action({'contractVersion':1,'action':'operation','operationId':captured[0]['operationId']})
    assert receipt['receipt']['catalog']['defaultModelIds']['text']==values['defaultModelIds']['text']
    result=subprocess.run([sys.executable,'-m','opendirector_cli','model','list'],capture_output=True,text=True,timeout=20)
    assert result.returncode==0 and json.loads(result.stdout)==values and not result.stderr
    screenshot=Path('/tmp/opendirector-m205-settings.png');page.screenshot(path=str(screenshot))
    dialog.get_by_role('button',name='关闭模型接入',exact=True).click()
    page.get_by_role('button',name='与 AI 对话',exact=True).click()
    expect(page.get_by_test_id('assistant-model-trigger')).to_have_attribute('data-model-id',values['defaultModelIds']['text'])
    page.get_by_role('textbox',name='创作想法',exact=True).fill('第一条消息');page.get_by_role('button',name='发送消息',exact=True).click()
    expect(page.get_by_label('助手回复',exact=True).locator('.chat-message-content:not(.chat-reasoning *)')).to_have_text('已收到：第一条消息')
    expect(page.get_by_role('button',name='发送消息',exact=True)).to_be_visible()
    page.get_by_role('textbox',name='创作想法',exact=True).fill('第二条消息');page.get_by_role('button',name='发送消息',exact=True).click()
    expect(page.get_by_label('助手回复',exact=True).last.locator('.chat-message-content:not(.chat-reasoning *)')).to_have_text('已收到：第二条消息')
    assert any(m.get('reasoning_content')=='已收到请求，思考内容单独处理。' for m in calls[-1]['messages'])
    explicit=page.get_by_test_id('assistant-model-trigger').get_attribute('data-model-id')
    # Default changes don't replace an explicit conversation model; deletion keeps messages.
    chat_settings(page);first.get_by_role('button',name='设为默认',exact=True).click()
    expect(first.get_by_role('button',name='默认',exact=True)).to_be_disabled()
    dialog.get_by_role('button',name='关闭模型接入',exact=True).click();expect(page.get_by_test_id('assistant-model-trigger')).to_have_attribute('data-model-id',explicit)
    page.reload();settle(page);expect(page.get_by_label('助手回复',exact=True)).to_have_count(2)
    chat_settings(page);second.get_by_role('button',name='删除',exact=True).click()
    expect(delete_confirmation(page)).to_be_visible()
    delete_confirmation(page).get_by_role('button',name='删除',exact=True).click();expect(second).to_have_count(0)
    dialog.get_by_role('button',name='关闭模型接入',exact=True).click()
    expect(page.get_by_test_id('assistant-model-trigger')).to_contain_text('重新选择模型')
    expect(page.get_by_role('button',name='发送消息',exact=True)).to_be_disabled()
    assert c.snapshot(pid)==before
    port=urlsplit(page.url).port;host=HostControl();host.stop(timeout=20);host.start(port=port,web_directory=WEB_DIRECTORY,timeout=30)
    page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url']);settle(page)
    expect(page.get_by_label('助手回复',exact=True)).to_have_count(2)
    assert len(LocalClient().model_list()['models'])==1 and errors==[]


def test_stop_manual_model_failed_discovery_and_no_node_generation(workbench,provider):
    c,pid,page,errors=workbench;url,calls=provider;dialog=settings(page)
    add(page,'slow')
    dialog.get_by_role('button',name='添加服务',exact=True).click()
    calls.fail_discovery=True
    dialog.get_by_label('API Key',exact=True).fill('browser-secret')
    dialog.get_by_role('button',name='发现模型',exact=True).click();expect(page.locator('.notification-message').filter(has_text='不存在')).to_be_visible();calls.fail_discovery=False
    dialog.get_by_label('模型名称',exact=True).fill('manual-alias');dialog.get_by_role('button',name='保存',exact=True).click()
    expect(dialog.locator('.model-card')).to_have_count(2);dialog.get_by_role('button',name='关闭模型接入',exact=True).click()
    page.get_by_role('button',name='与 AI 对话',exact=True).click();page.get_by_role('textbox',name='创作想法',exact=True).fill('stop this')
    page.get_by_role('button',name='发送消息',exact=True).click()
    expect(page.get_by_label('助手回复',exact=True).locator('.chat-message-content:not(.chat-reasoning *)')).to_contain_text('部分内容')
    expect(page.get_by_test_id('assistant-model-trigger')).to_be_enabled() # Changes apply only to the next Input; the active Run keeps its binding.
    page.get_by_role('button',name='停止执行',exact=True).click();expect(page.get_by_role('button',name='发送消息',exact=True)).to_be_visible()
    assert len(calls)==1
    page.reload();settle(page);expect(page.get_by_label('助手回复',exact=True).locator('.chat-message-content:not(.chat-reasoning *)').first).to_contain_text('已停止本次运行，已完成的操作和内容保留。')
    expect(page.locator('[data-run-status=stopped]')).to_have_count(1)
    page.get_by_role('button',name='关闭AI 助手',exact=True).click()
    nid=create(c,pid,'text','未配置有效生成内容',300);settle(page)
    generation,prompt=open_panel(page,nid);expect(prompt).to_have_text('');assert c.snapshot(pid)['jobs']==[]
    assert errors==[]


def test_actual_cli_configuration_chat_and_journal_separation(workbench,provider):
    c,pid,page,errors=workbench;url,calls=provider
    def cli(*args,value=None):
        result=subprocess.run([sys.executable,'-m','opendirector_cli',*args],input=json.dumps(value) if value else None,
                              capture_output=True,text=True,timeout=30)
        assert result.returncode==0,(result.stdout,result.stderr)
        assert not result.stderr and 'browser-secret' not in result.stdout
        return result.stdout
    request={'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':0,
        'config':{'kind':'text','id':None,'providerId':'deepseek','modelName':'model-a','keyAction':'replace','apiKey':'browser-secret'},'testToken':None}
    receipt=json.loads(cli('model','action','--file','-',value=request));model=receipt['catalog']['models'][0]
    assert json.loads(cli('model','action','--file','-',value=request))==receipt
    message={'contractVersion':1,'projectId':pid,'sessionId':None,'modelId':model['id'],'requestId':str(uuid4()),'text':'CLI 对话'}
    frames=[json.loads(line) for line in cli('chat','send','--file','-',value=message).splitlines()]
    assert frames[-1]['session']['state']=='completed' and frames[-1]['session']['messages'][-1]['content']=='已收到：CLI 对话'
    assert json.loads(cli('chat','state','--project',pid))['session']==frames[-1]['session']
    page.reload();settle(page)
    page.get_by_role('button',name='与 AI 对话',exact=True).click()
    expect(page.get_by_label('助手回复',exact=True)).to_have_count(0) # Legacy chat stays separate; no migration into Agent runs.
    # Configuration actions do not use the project command RequestJournal.
    from opendirector_cli.journal import RequestJournal
    assert request['operationId'] not in json.dumps(RequestJournal().listing())
    assert errors==[]


def test_model_feedback_uses_canvas_queue_above_dialog_and_polling_does_not_repeat(workbench,provider):
    c,pid,page,errors=workbench;url,calls=provider;dialog=settings(page)
    dialog.get_by_role('button',name='添加服务',exact=True).click()
    fields_before=dialog.locator('.model-fields').bounding_box()
    dialog.get_by_role('button',name='发现模型',exact=True).click()
    notice=page.locator('.canvas-notification').filter(has_text='请填写 API Key。')
    expect(notice).to_be_visible();expect(dialog.get_by_label('API Key',exact=True)).to_be_focused()
    assert dialog.locator('.model-fields').bounding_box()==fields_before
    assert notice.evaluate("element=>!element.closest('.workbench')&&!element.closest('[role=dialog]')")
    page.wait_for_function("() => [...document.querySelectorAll('.canvas-notification')].every(e=>e.getAnimations().every(a=>a.playState!=='running'))")
    assert notice.evaluate("element=>{const r=element.getBoundingClientRect();return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)?.closest('.canvas-notification')===element}")
    page.screenshot(path='/tmp/opendirector-model-notification-overlay.png')
    notice.get_by_role('button',name='关闭提示',exact=True).click();expect(notice).to_have_count(0)
    dialog.get_by_label('API Key',exact=True).fill('browser-secret')
    dialog.get_by_role('button',name='发现模型',exact=True).click()
    fetched=page.locator('.canvas-notification').filter(has_text='已发现 3 个模型')
    expect(fetched).to_be_visible();expect_model_options(dialog,3)
    assert dialog.locator('.model-fields').bounding_box()==fields_before
    expect(dialog.locator('.model-feedback')).to_have_count(0)
    expect(fetched).to_have_count(0,timeout=5000)
    dialog.get_by_label('模型名称',exact=True).fill('model-a');dialog.get_by_role('button',name='保存',exact=True).click()
    saved=page.locator('.canvas-notification').filter(has_text='模型配置已保存。');expect(saved).to_be_visible()
    dialog.locator('.model-card').get_by_role('button',name='编辑',exact=True).click()
    dialog.get_by_role('button',name='清除已保存密钥',exact=True).click()
    expect(dialog.locator('.model-key-clearing')).to_contain_text('保存后将清除')
    expect(saved).to_have_count(0,timeout=5000)
    expect(dialog.locator('.model-key-clearing')).to_be_visible()
    dialog.get_by_role('button',name='取消',exact=True).click()
    # A continuous background catalog failure emits only one transient notice.
    page.locator('.notification-close').evaluate_all('buttons=>buttons.forEach(button=>button.click())')
    expect(page.locator('.canvas-notification')).to_have_count(0)
    page.evaluate("""() => {window.modelNoticeIds=new Set();window.modelNoticeObserver=new MutationObserver(()=>{
      document.querySelectorAll('.notification-slot').forEach(e=>window.modelNoticeIds.add(e.dataset.notificationId));
    });window.modelNoticeObserver.observe(document.body,{childList:true,subtree:true})}""")
    def fail_catalog(route):route.abort('failed')
    def change_configuration():
        # Unchanged catalogs no longer poll; an actual external revision causes a read.
        values=c.model_list();model=values['models'][0]
        c.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':values['revision'],
            'config':{'kind':'text','id':model['id'],'providerId':model['providerId'],'modelName':model['modelName']+'-updated','keyAction':'keep'},'testToken':None})
    page.route('**/api/v1/models',fail_catalog)
    change_configuration()
    failed=page.locator('.canvas-notification.notification--error');expect(failed).to_be_visible(timeout=6000)
    failed.get_by_role('button',name='关闭提示',exact=True).click();expect(failed).to_have_count(0)
    page.wait_for_timeout(6500)
    assert page.evaluate('window.modelNoticeIds.size')==1
    page.unroute('**/api/v1/models',fail_catalog)
    with page.expect_response(lambda response:response.url.endswith('/api/v1/models') and response.status==200):pass
    page.wait_for_timeout(3500)  # Both the assistant and settings catalog readers recover.
    page.route('**/api/v1/models',fail_catalog);change_configuration();expect(failed).to_be_visible(timeout=6000)
    assert page.evaluate('window.modelNoticeIds.size')==2
    page.unroute('**/api/v1/models',fail_catalog);page.evaluate('window.modelNoticeObserver.disconnect()')
    assert not calls and errors==[]


def test_model_name_candidates_filter_select_real_id_and_keep_manual_input(workbench,provider):
    c,pid,page,errors=workbench;url,calls=provider;dialog=settings(page)
    dialog.get_by_role('button',name='添加服务',exact=True).click()
    field=dialog.get_by_role('combobox',name='模型名称',exact=True)
    expect(dialog.get_by_role('button',name='选择模型',exact=True)).to_be_disabled()
    dialog.get_by_label('API Key',exact=True).fill('browser-secret')
    dialog.get_by_role('button',name='发现模型',exact=True).click()
    expect(dialog.get_by_role('button',name='选择模型',exact=True)).to_be_enabled()
    field.click();candidates=dialog.get_by_role('listbox',name='模型候选列表',exact=True)
    expect(candidates.get_by_role('option')).to_have_count(3)
    expect(candidates.get_by_role('option',name='model-b',exact=True)).to_contain_text('模型 B')
    expect(dialog.locator('datalist')).to_have_count(0)
    page.screenshot(path='/tmp/opendirector-model-name-candidates.png')
    field.fill('模型 B');expect(candidates.get_by_role('option')).to_have_count(1)
    field.press('ArrowDown');field.press('Enter')
    expect(field).to_have_value('model-b');expect(candidates).to_have_count(0)
    assert c.model_list()['models']==[]  # Choosing a candidate must not submit the form.
    field.click();expect(candidates).to_be_visible();field.press('Escape');expect(candidates).to_have_count(0)
    expect(dialog.get_by_role('navigation',name='模型配置位置',exact=True)).to_be_visible()
    expect(field).to_be_focused()
    dialog.get_by_role('button',name='测试连接',exact=True).click()
    expect(page.locator('.notification-message').filter(has_text='连接测试通过。').last).to_be_visible()
    assert calls[-1]['model']=='model-b'
    page.set_viewport_size({'width':360,'height':420})
    field.click();field.press('ArrowDown');field.press('End')
    expect(candidates.get_by_role('option',name='slow',exact=True)).to_be_in_viewport()
    bounds=candidates.bounding_box();body=dialog.locator('.model-settings-content').bounding_box()
    assert bounds['y']>=body['y']-1 and bounds['y']+bounds['height']<=body['y']+body['height']+1
    expect(dialog.get_by_role('button',name='保存',exact=True)).to_be_in_viewport()
    page.screenshot(path='/tmp/opendirector-model-name-candidates-mobile.png')
    field.press('Enter');expect(field).to_have_value('slow')
    field.fill('manual-gateway-alias')
    expect(candidates.get_by_role('option')).to_have_count(0)
    expect(candidates.get_by_text('未找到匹配模型，可继续手动输入。',exact=True)).to_be_visible()
    field.press('Enter')
    expect(dialog.locator('.model-card').get_by_role('heading',name='DeepSeek · manual-gateway-alias',exact=True)).to_be_visible()
    assert c.model_list()['models'][0]['modelName']=='manual-gateway-alias' and len(calls)==1 and errors==[]


def test_compact_model_cards_keep_order_and_default_falls_back_on_web_and_cli_delete(workbench,provider):
    c,pid,page,errors=workbench;url,calls=provider;dialog=settings(page)
    first=add(page,'model-a',testing=True);second=add(page,'model-b','minimax')
    first_id=first.get_attribute('data-model-id');second_id=second.get_attribute('data-model-id')
    first=dialog.locator(f'[data-model-id="{first_id}"]');second=dialog.locator(f'[data-model-id="{second_id}"]')
    assert c.model_list()['models'][0]['verification']=='passed'
    for card in [first,second]:
        assert not any(text in card.inner_text() for text in ['密钥已配置','未配置密钥','已验证','未验证','验证失败'])
    expect(first.get_by_text('默认',exact=True)).to_have_count(1)
    width=second.get_by_role('button',name='设为默认',exact=True).bounding_box()['width']
    second.get_by_role('button',name='设为默认',exact=True).click()
    expect(second.get_by_role('button',name='默认',exact=True)).to_be_disabled()
    assert second.get_by_role('button',name='默认',exact=True).bounding_box()['width']==width
    first.get_by_role('button',name='编辑',exact=True).click()
    dialog.get_by_label('模型名称',exact=True).fill('model-a-edited');dialog.get_by_role('button',name='保存',exact=True).click()
    expect(first.get_by_role('heading',name='DeepSeek · model-a-edited',exact=True)).to_be_visible()
    assert dialog.locator('.model-card').evaluate_all('elements=>elements.map(e=>e.dataset.modelId)')==[first_id,second_id]
    page.screenshot(path='/tmp/opendirector-model-cards-compact.png')
    page.set_viewport_size({'width':360,'height':640})
    for card in [first,second]:
        for label in ['编辑','删除']:
            button=card.get_by_role('button',name=label,exact=True);expect(button).to_be_in_viewport()
            outer=card.bounding_box();bounds=button.bounding_box()
            assert bounds['x']>=outer['x'] and bounds['x']+bounds['width']<=outer['x']+outer['width']
    page.screenshot(path='/tmp/opendirector-model-cards-compact-mobile.png')
    page.set_viewport_size({'width':1440,'height':900})
    second.get_by_role('button',name='删除',exact=True).click()
    expect(delete_confirmation(page)).to_contain_text('删除后将默认使用 model-a-edited')
    delete_confirmation(page).get_by_role('button',name='取消',exact=True).click()
    assert c.model_list()['defaultModelIds']['text']==second_id
    second.get_by_role('button',name='删除',exact=True).click();delete_confirmation(page).get_by_role('button',name='删除',exact=True).click()
    expect(second).to_have_count(0);expect(first.get_by_role('button',name='默认',exact=True)).to_be_disabled()
    catalog=c.model_list();assert catalog['defaultModelIds']['text']==first_id
    result=subprocess.run([sys.executable,'-m','opendirector_cli','model','action','--file','-'],capture_output=True,text=True,timeout=20,
        input=json.dumps({'contractVersion':1,'action':'delete','id':first_id,'operationId':str(uuid4()),'expectedRevision':catalog['revision']}))
    assert result.returncode==0,(result.stdout,result.stderr)
    assert json.loads(result.stdout)['catalog']['defaultModelIds']['text'] is None
    expect(dialog.locator('.model-card')).to_have_count(0)
    assert errors==[]


def test_assistant_composer_toolbar_and_model_menu(workbench,provider):
    c,pid,page,errors=workbench;url,calls=provider
    page.get_by_role('button',name='与 AI 对话',exact=True).click()
    assistant=page.get_by_role('complementary',name='AI 助手',exact=True)
    toolbar=assistant.locator('.assistant-composer-toolbar');trigger=page.get_by_test_id('assistant-model-trigger')
    expect(trigger).to_have_text('模型设置');expect(trigger).to_be_enabled()
    expect(toolbar.get_by_role('button',name='上传文件',exact=True)).to_be_disabled()
    for label in ['引用画布节点','使用技能']:expect(toolbar.get_by_role('button',name=label,exact=True)).to_have_count(0)
    assert toolbar.evaluate('element=>[...element.querySelectorAll("button")].map(b=>b.getAttribute("aria-label"))')==['上传文件','模型设置','发送消息']
    page.screenshot(path='/tmp/opendirector-assistant-composer-empty.png')
    trigger.click();dialog=models(page);expect(dialog).to_be_visible()
    long_name='a-very-long-configured-chat-model-name-for-the-assistant-toolbar'
    first=add(page,long_name);second=add(page,'model-b','minimax')
    first_id=first.get_attribute('data-model-id');second_id=second.get_attribute('data-model-id')
    dialog.get_by_role('button',name='关闭模型接入',exact=True).click()
    expect(trigger).to_contain_text(long_name);expect(trigger).to_have_attribute('data-model-id',first_id)
    expect(toolbar.get_by_role('button',name='模型设置',exact=True)).to_have_count(0)
    trigger.click();menu=page.get_by_role('menu',name='对话模型选择',exact=True)
    items=menu.get_by_role('menuitemradio');expect(items).to_have_count(2)
    expect(menu.get_by_role('separator')).to_have_count(1);expect(menu.get_by_role('menuitem',name='模型设置',exact=True)).to_be_visible()
    items.nth(1).click();expect(trigger).to_have_attribute('data-model-id',second_id)
    assert c.model_list()['defaultModelIds']['text']==first_id
    trigger.press('ArrowDown');expect(items.nth(1)).to_be_focused()
    expect(items.nth(1)).to_have_attribute('aria-checked','true')
    bounds=menu.bounding_box();button=trigger.bounding_box()
    assert bounds['y']+bounds['height']<=button['y']-4 and bounds['x']>=0 and bounds['x']+bounds['width']<=1600
    assert menu.evaluate("element=>!element.closest('.assistant-panel')")
    page.screenshot(path='/tmp/opendirector-assistant-model-menu-desktop.png')
    page.keyboard.press('Home');expect(items.nth(0)).to_be_focused()
    page.keyboard.press('End');expect(menu.get_by_role('menuitem',name='模型设置',exact=True)).to_be_focused()
    page.keyboard.press('Escape');expect(menu).to_have_count(0);expect(assistant).to_be_visible();expect(trigger).to_be_focused()
    chat_settings(page);dialog.get_by_role('button',name='关闭模型接入',exact=True).click()
    expect(trigger).to_have_attribute('data-model-id',second_id)
    page.set_viewport_size({'width':360,'height':640})
    trigger.click();items.nth(0).click();expect(trigger).to_have_attribute('data-model-id',first_id)
    assert long_name in trigger.get_attribute('title')
    assert trigger.locator('span').evaluate('element=>element.scrollWidth>element.clientWidth')
    expect(toolbar.get_by_role('button',name='发送消息',exact=True)).to_be_in_viewport()
    page.screenshot(path='/tmp/opendirector-assistant-composer-mobile.png')
    trigger.click();bounds=menu.bounding_box();button=trigger.bounding_box()
    assert bounds['x']>=0 and bounds['x']+bounds['width']<=360 and bounds['y']>=0 and bounds['y']+bounds['height']<=button['y']-4
    page.screenshot(path='/tmp/opendirector-assistant-model-menu-mobile.png')
    page.keyboard.press('Escape');expect(menu).to_have_count(0)
    assert not calls and errors==[]


def test_model_delete_confirmation_stays_above_long_list_and_cleans_up(workbench):
    c,pid,page,errors=workbench
    for index in range(8):
        c.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':index,
            'config':{'kind':'text','id':None,'providerId':'deepseek','modelName':f'notice-model-{index}','keyAction':'clear'},'testToken':None})
    dialog=settings(page);content=dialog.locator('.model-settings-content');cards=dialog.locator('.model-card')
    expect(cards).to_have_count(8)
    dialog.get_by_role('button',name='添加服务',exact=True).click()
    for _ in range(3):dialog.get_by_role('button',name='发现模型',exact=True).click()
    dialog.get_by_role('button',name='返回模型列表',exact=True).click()
    first=cards.first;last=cards.last;trigger=last.get_by_role('button',name='删除',exact=True)
    content.evaluate('element=>element.scrollTop=element.scrollHeight')
    initial=content.evaluate('element=>({top:element.scrollTop,height:element.scrollHeight})')
    trigger.click();notice=delete_confirmation(page)
    expect(notice).to_be_visible();expect(notice.get_by_role('button',name='取消',exact=True)).to_be_focused()
    expect(page.locator('.notification-stack>.notification-slot').first.get_by_role('alertdialog',name='删除模型配置',exact=True)).to_be_visible()
    for name in ['取消','删除']:expect(notice.get_by_role('button',name=name,exact=True)).to_be_in_viewport()
    assert notice.evaluate("element=>!element.closest('[aria-modal=true]')")
    assert content.evaluate('element=>({top:element.scrollTop,height:element.scrollHeight})')==initial
    expect(dialog.locator('.model-delete-check')).to_have_count(0)
    # Wait without hover/focus: confirmation must not inherit the ordinary four-second lifetime.
    dialog.get_by_role('tab',name='对话与文本',exact=True).focus();page.wait_for_timeout(4500)
    expect(notice).to_be_visible()
    cancel=notice.get_by_role('button',name='取消',exact=True);cancel.focus()
    page.keyboard.press('Tab');expect(notice.get_by_role('button',name='删除',exact=True)).to_be_focused()
    page.keyboard.press('Shift+Tab');expect(cancel).to_be_focused()
    notice.get_by_role('button',name='关闭提示',exact=True).focus();page.keyboard.press('Tab')
    expect(dialog.get_by_role('button',name='关闭模型接入',exact=True)).to_be_focused()
    page.keyboard.press('Shift+Tab');expect(notice.get_by_role('button',name='关闭提示',exact=True)).to_be_focused()
    page.keyboard.press('Escape');expect(notice).to_have_count(0);expect(dialog).to_be_visible();expect(trigger).to_be_focused()
    trigger.click();expect(notice.get_by_role('button',name='取消',exact=True)).to_be_focused()
    for _ in range(22):page.keyboard.press('Shift+Tab')
    focused=page.locator(':focus');expect(focused).to_be_in_viewport()
    assert first.evaluate('element=>element.contains(document.activeElement)')
    page.keyboard.press('Escape');expect(notice).to_have_count(0)
    trigger.click();notice.get_by_role('button',name='关闭提示',exact=True).click()
    expect(notice).to_have_count(0);assert len(c.model_list()['models'])==8
    trigger.click();first.get_by_role('button',name='删除',exact=True).click()
    expect(notice).to_have_count(1);expect(notice).to_contain_text('删除 notice-model-0')
    expect(notice).to_contain_text('删除后将默认使用 notice-model-1')
    dialog.get_by_role('button',name='关闭模型接入',exact=True).click();expect(notice).to_have_count(0)
    dialog=settings(page);expect(notice).to_have_count(0)
    def check_confirmation_layout():
        layout=notice.evaluate('''element=>{
          const title=element.querySelector('.notification-heading').getBoundingClientRect(),message=element.querySelector('.notification-message'),body=message.getBoundingClientRect(),
            buttons=[...element.querySelectorAll('.notification-actions button')].map(button=>button.getBoundingClientRect());
          return {bodyBelowTitle:body.top>=title.bottom,buttonsBelowBody:buttons.every(button=>button.top>=body.bottom),
            sameRow:Math.abs(buttons[0].top-buttons[1].top)<1,cancelBeforeDelete:buttons[0].right<buttons[1].left,
            noOverflow:element.scrollWidth<=element.clientWidth,lines:message.textContent.split('\\n'),whiteSpace:getComputedStyle(message).whiteSpace};
        }''')
        assert all(layout[key] for key in ['bodyBelowTitle','buttonsBelowBody','sameRow','cancelBeforeDelete','noOverflow']),layout
        assert layout['lines'][1]=='相关选择将显示失效，历史内容保留。' and layout['whiteSpace']=='pre-line',layout
    for width,height in [(1600,1000),(360,640),(360,420)]:
        page.set_viewport_size({'width':width,'height':height})
        dialog.locator('.model-settings-content').evaluate('element=>element.scrollTop=element.scrollHeight')
        cards.last.get_by_role('button',name='删除',exact=True).click()
        for name in ['取消','删除']:expect(notice.get_by_role('button',name=name,exact=True)).to_be_in_viewport()
        page.wait_for_function("() => [...document.querySelectorAll('[role=alertdialog]')].every(e=>e.getAnimations().every(a=>a.playState!=='running'))")
        check_confirmation_layout()
        page.screenshot(path=f'/tmp/opendirector-model-delete-card-{width}-{height}.png')
        notice.get_by_role('button',name='取消',exact=True).click();expect(notice).to_have_count(0)
    catalog=c.model_list();last_model=catalog['models'][-1];long_name='长模型名称-'+('very-long-model-name-'*5)
    c.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':catalog['revision'],
        'config':{'kind':'text','id':last_model['id'],'providerId':last_model['providerId'],'modelName':long_name,'keyAction':'keep'},'testToken':None})
    expect(cards.last.get_by_role('heading',name='DeepSeek · '+long_name,exact=True)).to_be_visible(timeout=7000)
    page.set_viewport_size({'width':360,'height':640});cards.last.get_by_role('button',name='删除',exact=True).click()
    expect(notice.locator('.notification-heading')).to_have_text('删除 '+long_name+' 的模型配置？')
    for name in ['取消','删除']:expect(notice.get_by_role('button',name=name,exact=True)).to_be_in_viewport()
    page.wait_for_function("() => [...document.querySelectorAll('[role=alertdialog]')].every(e=>e.getAnimations().every(a=>a.playState!=='running'))")
    check_confirmation_layout()
    page.screenshot(path='/tmp/opendirector-model-delete-card-long-name.png')
    notice.get_by_role('button',name='取消',exact=True).click()
    assert errors==[]


def test_model_delete_notice_keeps_revision_and_blocks_duplicate_submission(workbench):
    c,pid,page,errors=workbench
    initial=c.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':0,
        'config':{'kind':'text','id':None,'providerId':'deepseek','modelName':'delete-target','keyAction':'clear'},'testToken':None})['catalog']
    mid=initial['defaultModelIds']['text'];dialog=settings(page);card=dialog.locator('.model-card');notice=delete_confirmation(page)
    card.get_by_role('button',name='删除',exact=True).click()
    c.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':initial['revision'],
        'config':{'kind':'text','id':mid,'providerId':'deepseek','modelName':'external-edit','keyAction':'keep'},'testToken':None})
    expect(card.get_by_role('heading',name='DeepSeek · external-edit',exact=True)).to_be_visible(timeout=7000)
    submissions=[]
    def capture(route):
        if route.request.post_data_json.get('action')=='delete':submissions.append(route.request.post_data_json)
        route.continue_()
    page.route('**/api/v1/models/actions',capture)
    notice.get_by_role('button',name='删除',exact=True).click()
    expect(dialog.locator('.model-conflict')).to_be_visible();expect(notice.get_by_role('button',name='删除',exact=True)).to_be_disabled()
    assert submissions[0]['expectedRevision']==initial['revision'] and len(c.model_list()['models'])==1
    dialog.get_by_role('button',name='保留输入并更新基线',exact=True).click()
    expect(notice.get_by_role('button',name='删除',exact=True)).to_be_enabled()
    # Two clicks in one event turn must still submit only one stable mutation.
    notice.get_by_role('button',name='删除',exact=True).evaluate('button=>{button.click();button.click()}')
    expect(dialog.locator('.model-card')).to_have_count(0)
    assert len(submissions)==2 and c.model_list()['defaultModelIds']['text'] is None
    expect(notice).to_have_count(0)
    # An externally removed target must not leave an actionable confirmation.
    catalog=c.model_list();added=c.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':catalog['revision'],
        'config':{'kind':'text','id':None,'providerId':'deepseek','modelName':'external-delete','keyAction':'clear'},'testToken':None})['catalog']
    expect(card).to_have_count(1,timeout=7000);card.get_by_role('button',name='删除',exact=True).click()
    c.model_action({'contractVersion':1,'action':'delete','operationId':str(uuid4()),'expectedRevision':added['revision'],'id':added['defaultModelIds']['text']})
    expect(notice).to_have_count(0,timeout=7000)
    # Closing a confirmation after losing a committed response must preserve operation recovery.
    catalog=c.model_list();c.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':catalog['revision'],
        'config':{'kind':'text','id':None,'providerId':'deepseek','modelName':'unknown-delete','keyAction':'clear'},'testToken':None})
    expect(card).to_have_count(1,timeout=7000);card.get_by_role('button',name='删除',exact=True).click()
    lost=[]
    def lose_delete(route):
        if route.request.post_data_json.get('action')=='delete':lost.append(route.request.post_data_json);route.fetch();route.abort('failed')
        else:route.continue_()
    page.route('**/api/v1/models/actions',lose_delete)
    notice.get_by_role('button',name='删除',exact=True).click()
    expect(dialog.get_by_role('button',name='核对操作',exact=True)).to_be_visible()
    expect(notice.get_by_role('button',name='删除',exact=True)).to_be_disabled()
    notice.get_by_role('button',name='取消',exact=True).click();expect(notice).to_have_count(0)
    page.unroute('**/api/v1/models/actions',lose_delete)
    dialog.get_by_role('button',name='核对操作',exact=True).click()
    expect(dialog.get_by_role('button',name='核对操作',exact=True)).to_have_count(0)
    expect(card).to_have_count(0);assert len(lost)==1 and c.model_list()['defaultModelIds']['text'] is None
    assert errors==[]
