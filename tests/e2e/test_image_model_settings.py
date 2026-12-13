"""Image settings through Chromium, shared HTTP/CLI contracts and a local provider."""
from uuid import uuid4

from playwright.sync_api import expect
from .test_model_settings_chat import provider,workbench,settings,models,add,delete_confirmation,expect_model_options
from .test_node_content import settle


def card(dialog,name):return dialog.locator('.model-card').filter(has=dialog.page.get_by_role('heading',name='MiniMax · '+name,exact=True))


def add_image(page,name,*,discover=False):
    dialog=models(page);dialog.get_by_role('button',name='添加服务',exact=True).click()
    expect(dialog.get_by_role('navigation',name='模型配置位置')).to_contain_text('图片')
    expect(dialog.get_by_label('API Base URL',exact=True)).to_have_count(0)
    expect(dialog.get_by_role('button',name='测试连接',exact=True)).to_have_count(0)
    selector=dialog.get_by_role('combobox',name='服务商',exact=True);expect(selector).to_contain_text('MiniMax')
    selector.click();expect(dialog.get_by_role('option')).to_have_count(1)
    dialog.get_by_role('option',name='MiniMax',exact=True).click()
    if discover:
        dialog.get_by_role('button',name='发现模型',exact=True).click()
        expect(page.locator('.notification-message').filter(has_text='已发现 2 个模型').last).to_be_visible()
        expect(dialog.get_by_label('API Key',exact=True)).to_have_value('')
        expect_model_options(dialog,2)
        field=dialog.get_by_label('模型名称',exact=True);field.click()
        dialog.get_by_role('option',name=name,exact=True).click()
    else:dialog.get_by_label('模型名称',exact=True).fill(name)
    dialog.get_by_label('API Key',exact=True).fill('browser-secret')
    dialog.get_by_role('button',name='保存',exact=True).click()
    result=card(dialog,name);expect(result).to_be_visible();return result


def test_image_settings_discovery_defaults_edit_delete_and_text_menu_isolation(workbench,provider,tmp_path):
    client,pid,page,errors=workbench;_,calls=provider
    dialog=settings(page);text=add(page,'model-a')
    text_id=client.model_list()['defaultModelIds']['text']
    expect(dialog.get_by_role('tab',name='视频',exact=True)).to_be_enabled()
    expect(dialog.get_by_role('tab',name='音频',exact=True)).to_be_enabled()
    dialog.get_by_role('tab',name='图片',exact=True).click();expect(dialog.locator('.model-card')).to_have_count(0)
    first=add_image(page,'MiniMax-H3-Image',discover=True)
    expect(first.get_by_role('button',name='默认',exact=True)).to_be_disabled()
    first_id=client.model_list()['defaultModelIds']['image']
    second=add_image(page,'MiniMax-H3-Image-Highspeed')
    expect(second.get_by_role('button',name='设为默认',exact=True)).to_be_enabled()
    manual=add_image(page,'future-image-alias')
    assert client.model_list()['defaultModelIds']=={'text':text_id,'image':first_id,'video':None,'audio':None}
    manual.get_by_role('button',name='编辑',exact=True).click()
    expect(dialog.get_by_label('API Key',exact=True)).to_have_value('')
    dialog.get_by_label('模型名称',exact=True).fill('renamed-image')
    dialog.get_by_role('button',name='保存',exact=True).click();manual=card(dialog,'renamed-image');expect(manual).to_be_visible()
    second.get_by_role('button',name='设为默认',exact=True).click()
    expect(second.get_by_role('button',name='默认',exact=True)).to_be_disabled()
    page.screenshot(path=str(tmp_path/'image-model-settings.png'))
    dialog.get_by_role('tab',name='对话与文本',exact=True).click();expect(dialog.locator('.model-card')).to_have_count(1)
    expect(text.get_by_role('button',name='默认',exact=True)).to_be_disabled()
    dialog.get_by_role('button',name='关闭模型接入',exact=True).click()
    page.get_by_role('button',name='与 AI 对话',exact=True).click()
    trigger=page.get_by_test_id('assistant-model-trigger');expect(trigger).to_have_attribute('data-model-id',text_id)
    trigger.click();menu=page.get_by_role('menu',name='对话模型选择',exact=True)
    expect(menu.get_by_role('menuitemradio')).to_have_count(1)
    expect(menu).not_to_contain_text('MiniMax-H3-Image')
    menu.get_by_role('menuitem',name='模型设置',exact=True).click()
    dialog.get_by_role('tab',name='图片',exact=True).click()
    for name,count,default in [('MiniMax-H3-Image-Highspeed',2,first_id),('MiniMax-H3-Image',1,None),('renamed-image',0,None)]:
        item=card(dialog,name);item.get_by_role('button',name='删除',exact=True).click()
        notice=delete_confirmation(page);expect(notice).to_be_visible()
        expect(notice).not_to_contain_text('个会话')
        notice.get_by_role('button',name='删除',exact=True).click();expect(dialog.locator('.model-card')).to_have_count(count)
        if default:assert client.model_list()['defaultModelIds']['image']==default
        assert client.model_list()['defaultModelIds']['text']==text_id
    assert client.model_list()['defaultModelIds']['image'] is None and calls==[]
    page.reload();settle(page);dialog=settings(page)
    expect(dialog.locator('.model-card')).to_have_count(1)
    dialog.get_by_role('tab',name='图片',exact=True).click();expect(dialog.locator('.model-card')).to_have_count(0)
    assert errors==[]


def test_image_revision_conflict_and_unknown_receipt_preserve_category_defaults(workbench):
    client,pid,page,errors=workbench;dialog=settings(page)
    text=add(page,'model-a');text_id=client.model_list()['defaultModelIds']['text']
    dialog.get_by_role('tab',name='图片',exact=True).click()
    first=add_image(page,'MiniMax-H3-Image');second=add_image(page,'MiniMax-H3-Image-Highspeed')
    first_id=client.model_list()['defaultModelIds']['image']
    second.get_by_role('button',name='编辑',exact=True).click()
    client.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':client.model_list()['revision'],
        'config':{'kind':'text','id':text_id,'providerId':'deepseek','modelName':'text-external','keyAction':'keep'},'testToken':None})
    dialog.get_by_label('模型名称',exact=True).fill('edited-image')
    dialog.get_by_role('button',name='保存',exact=True).click()
    expect(dialog.locator('.model-conflict')).to_be_visible()
    expect(dialog.get_by_label('模型名称',exact=True)).to_have_value('edited-image')
    dialog.get_by_role('button',name='保留输入并更新基线',exact=True).click()
    dialog.get_by_role('button',name='保存',exact=True).click();second=card(dialog,'edited-image');expect(second).to_be_visible()
    lost=[]
    def lose(route):
        if route.request.post_data_json['action']=='default':lost.append(route.request.post_data_json);route.fetch();route.abort('failed')
        else:route.continue_()
    page.route('**/api/v1/models/actions',lose);second.get_by_role('button',name='设为默认',exact=True).click()
    expect(dialog.get_by_role('button',name='核对操作',exact=True)).to_be_visible()
    page.unroute('**/api/v1/models/actions',lose)
    dialog.get_by_role('button',name='核对操作',exact=True).click()
    expect(second.get_by_role('button',name='默认',exact=True)).to_be_disabled()
    value=client.model_list()
    assert value['defaultModelIds']['text']==text_id and value['defaultModelIds']['image']!=first_id
    receipt=client.model_action({'contractVersion':1,'action':'operation','operationId':lost[0]['operationId']})['receipt']
    assert receipt['catalog']==value and len(lost)==1 and errors==[]
