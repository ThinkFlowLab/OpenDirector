"""Video configuration in the existing dialog; generation remains untouched until explicitly submitted."""
import json
import subprocess
import sys
from uuid import uuid4

from playwright.sync_api import expect
from .test_model_settings_chat import provider,workbench,settings,models,add,delete_confirmation,expect_model_options
from .test_image_model_settings import add_image,card
from .test_node_content import settle
from .test_canvas_references import create
from .test_generation_panel import open_panel


NAMES=('MiniMax-H3','MiniMax-H3-Highspeed','MiniMax-H3-Lite','MiniMax-H3-Max')


def cli(*args,value=None):
    result=subprocess.run([sys.executable,'-m','opendirector_cli',*args],
        input=json.dumps(value) if value else None,capture_output=True,text=True,timeout=30)
    assert result.returncode==0,(result.stdout,result.stderr)
    assert not result.stderr
    return json.loads(result.stdout)


def add_video(page,name,*,discover=False):
    dialog=models(page);dialog.get_by_role('button',name='添加服务',exact=True).click()
    expect(dialog.get_by_role('navigation',name='模型配置位置')).to_contain_text('视频')
    expect(dialog.get_by_label('API Base URL',exact=True)).to_have_count(0)
    expect(dialog.get_by_role('button',name='测试连接',exact=True)).to_have_count(0)
    selector=dialog.get_by_role('combobox',name='服务商',exact=True);selector.click()
    expect(dialog.get_by_role('option')).to_have_count(1)
    dialog.get_by_role('option',name='MiniMax',exact=True).click()
    if discover:
        dialog.get_by_role('button',name='发现模型',exact=True).click()
        expect(page.locator('.notification-message').filter(has_text='已发现 4 个模型').last).to_be_visible()
        expect(dialog.get_by_label('API Key',exact=True)).to_have_value('')
        expect_model_options(dialog,4)
        dialog.get_by_label('模型名称',exact=True).click()
        expect(dialog.get_by_role('option')).to_have_text(list(NAMES))
        dialog.get_by_role('option',name=name,exact=True).click()
    else:dialog.get_by_label('模型名称',exact=True).fill(name)
    dialog.get_by_label('API Key',exact=True).fill('browser-secret')
    dialog.get_by_role('button',name='保存',exact=True).click()
    result=card(dialog,name);expect(result).to_be_visible();expect(result).to_contain_text('https://api.minimax.cn/v2')
    return result


def test_video_discovery_edit_defaults_delete_reopen_cli_and_category_isolation(workbench,provider,tmp_path):
    client,pid,page,errors=workbench;_,calls=provider
    dialog=settings(page);add(page,'model-a');text_id=client.model_list()['defaultModelIds']['text']
    dialog.get_by_role('tab',name='图片',exact=True).click();image=add_image(page,'MiniMax-H3-Image')
    image_id=client.model_list()['defaultModelIds']['image'];expect(image).to_contain_text('https://api.minimax.cn/v1')
    dialog.get_by_role('tab',name='视频',exact=True).click()
    expect(dialog.locator('.model-empty')).to_have_text('尚未配置视频模型。')
    expect(dialog.get_by_role('tab',name='音频',exact=True)).to_be_enabled()
    first=add_video(page,NAMES[0],discover=True);first_id=client.model_list()['defaultModelIds']['video']
    expect(first.get_by_role('button',name='默认',exact=True)).to_be_disabled()
    second=add_video(page,NAMES[3]);manual=add_video(page,'future-video-alias')
    assert client.model_list()['defaultModelIds']=={'text':text_id,'image':image_id,'video':first_id,'audio':None}
    manual.get_by_role('button',name='编辑',exact=True).click()
    expect(dialog.get_by_label('API Key',exact=True)).to_have_value('')
    expect(dialog.get_by_label('API Key',exact=True)).to_have_attribute('placeholder','已配置，留空保留原密钥')
    dialog.get_by_label('模型名称',exact=True).fill('renamed-video')
    dialog.get_by_role('button',name='保存',exact=True).click();expect(card(dialog,'renamed-video')).to_be_visible()
    second.get_by_role('button',name='设为默认',exact=True).click()
    expect(second.get_by_role('button',name='默认',exact=True)).to_be_disabled()
    selected=client.model_list();second_id=selected['defaultModelIds']['video']
    second.get_by_role('button',name='删除',exact=True).click()
    notice=delete_confirmation(page);expect(notice).not_to_contain_text('个会话');expect(notice).to_contain_text('删除后将默认使用 '+NAMES[0])
    notice.get_by_role('button',name='取消',exact=True).click();expect(notice).to_have_count(0)
    assert client.model_list()==selected
    page.screenshot(path=str(tmp_path/'video-model-settings.png'))
    assert cli('model','list')==selected and 'browser-secret' not in json.dumps(selected)
    discovered=cli('model','action','--file','-',value={'contractVersion':1,'action':'discover',
        'config':{'id':None,'kind':'video','providerId':'minimax','modelName':'','keyAction':'keep'}})
    assert discovered['source']=='builtin' and [m['id'] for m in discovered['models']]==list(NAMES)
    page.reload();settle(page);dialog=settings(page);dialog.get_by_role('tab',name='视频',exact=True).click()
    expect(dialog.locator('.model-card')).to_have_count(3)
    expect(card(dialog,NAMES[3]).get_by_role('button',name='默认',exact=True)).to_be_disabled()
    assert client.model_list()['defaultModelIds']['video']==second_id
    dialog.get_by_role('button',name='关闭模型接入',exact=True).click()
    page.get_by_role('button',name='与 AI 对话',exact=True).click()
    trigger=page.get_by_test_id('assistant-model-trigger');expect(trigger).to_have_attribute('data-model-id',text_id);trigger.click()
    menu=page.get_by_role('menu',name='对话模型选择',exact=True);expect(menu.get_by_role('menuitemradio')).to_have_count(1)
    expect(menu).not_to_contain_text('MiniMax-H3');page.keyboard.press('Escape')
    target=create(client,pid,'video',450,80);panel,_=open_panel(page,target)
    expect(panel.get_by_role('button',name='生成',exact=True)).to_be_enabled()
    expect(panel.get_by_role('button',name='视频参数',exact=True)).to_contain_text('768P · 5s')
    page.keyboard.press('Escape');dialog=settings(page);dialog.get_by_role('tab',name='视频',exact=True).click()
    for name,count,default in [(NAMES[3],2,first_id),(NAMES[0],1,None),('renamed-video',0,None)]:
        card(dialog,name).get_by_role('button',name='删除',exact=True).click()
        delete_confirmation(page).get_by_role('button',name='删除',exact=True).click()
        expect(dialog.locator('.model-card')).to_have_count(count)
        value=client.model_list()
        if default:assert value['defaultModelIds']['video']==default
        assert value['defaultModelIds']['text']==text_id and value['defaultModelIds']['image']==image_id
    value=client.model_list();assert value['defaultModelIds']['video'] is None and calls==[]
    assert not client.snapshot(pid)['jobs'] and not client.snapshot(pid)['inputSnapshots']
    page.reload();settle(page);dialog=settings(page);dialog.get_by_role('tab',name='视频',exact=True).click()
    expect(dialog.locator('.model-empty')).to_have_text('尚未配置视频模型。')
    assert errors==[]


def test_video_cli_conflict_and_unknown_delete_receipt_keep_original_operation(workbench):
    client,pid,page,errors=workbench;dialog=settings(page);dialog.get_by_role('tab',name='视频',exact=True).click()
    first=add_video(page,NAMES[0]);second=add_video(page,NAMES[3]);value=client.model_list()
    first_id=value['defaultModelIds']['video'];second_id=next(m['id'] for m in value['models'] if m['modelName']==NAMES[3])
    second.get_by_role('button',name='编辑',exact=True).click()
    cli('model','action','--file','-',value={'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':value['revision'],
        'config':{'id':second_id,'kind':'video','providerId':'minimax','modelName':'cli-video','keyAction':'keep'},'testToken':None})
    dialog.get_by_label('模型名称',exact=True).fill('edited-video');dialog.get_by_role('button',name='保存',exact=True).click()
    expect(dialog.locator('.model-conflict')).to_be_visible()
    expect(dialog.get_by_label('模型名称',exact=True)).to_have_value('edited-video')
    dialog.get_by_role('button',name='保留输入并更新基线',exact=True).click();dialog.get_by_role('button',name='保存',exact=True).click()
    second=card(dialog,'edited-video');expect(second).to_be_visible()
    second.get_by_role('button',name='设为默认',exact=True).click();expect(second.get_by_role('button',name='默认',exact=True)).to_be_disabled()
    lost=[]
    def lose(route):
        if route.request.post_data_json['action']=='delete':lost.append(route.request.post_data_json);route.fetch();route.abort('failed')
        else:route.continue_()
    page.route('**/api/v1/models/actions',lose);second.get_by_role('button',name='删除',exact=True).click()
    delete_confirmation(page).get_by_role('button',name='删除',exact=True).click()
    expect(dialog.get_by_role('button',name='核对操作',exact=True)).to_be_visible()
    page.unroute('**/api/v1/models/actions',lose);dialog.get_by_role('button',name='核对操作',exact=True).click()
    expect(dialog.locator('.model-card')).to_have_count(1);expect(first.get_by_role('button',name='默认',exact=True)).to_be_disabled()
    receipt=cli('model','action','--file','-',value={'contractVersion':1,'action':'operation','operationId':lost[0]['operationId']})['receipt']
    assert receipt['catalog']==client.model_list() and receipt['catalog']['defaultModelIds']['video']==first_id
    assert len(lost)==1 and errors==[]
