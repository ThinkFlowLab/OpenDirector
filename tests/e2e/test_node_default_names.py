from playwright.sync_api import expect

from .test_prompt_mentions import workbench,create
from .test_asset_browser import upload,png,open_library,enter,choose,library
from .test_node_content import command,node,version,settle
from .test_canvas_references import port
from .test_reference_content_handoff import cli,envelope


def response_for(key):
    return lambda response:response.url.endswith('/api/v1/commands') and response.request.post_data_json.get('command')==key


def test_ui_creation_connected_creation_and_library_share_server_names(workbench):
    c,pid,page,errors=workbench
    source=create(c,pid,'image','图片 3',100)
    original_name='9507b82c-原始文件.png'
    asset=upload(c,pid,source,'image',original_name,png(640,360))
    command(c,pid,'node.set_visibility',{'nodeId':source,'visible':False},[version(node(c,pid,source))])
    create(c,pid,'text','图片 7',150,600)
    settle(page)
    requests=[]
    page.on('request',lambda request:requests.append(request.post_data_json) if request.url.endswith('/api/v1/commands') else None)

    with page.expect_response(response_for('node.create')) as created:
        page.get_by_role('navigation',name='创作工具').get_by_role('button',name='图片',exact=True).click()
    first=created.value.json()['location']['nodeId']
    assert node(c,pid,first)['title']=='图片 8'
    expect(page.get_by_test_id('canvas-node-'+first).get_by_text('图片 8',exact=True)).to_be_visible()
    settle(page)
    page.get_by_test_id('canvas-node-'+first).hover()
    port(page,first,'out').click()
    with page.expect_response(response_for('node.create_connected')) as connected:
        page.get_by_role('menu',name='添加下游节点').get_by_role('menuitem',name='图片',exact=True).click()
    second=connected.value.json()['location']['nodeId']
    assert node(c,pid,second)['title']=='图片 9'
    settle(page)

    open_library(page);enter(page,c.snapshot(pid)['project']['name']);choose(page,asset)
    expect(library(page).get_by_role('button',name='选择素材：'+original_name,exact=True)).to_be_visible()
    with page.expect_response(response_for('nodes.add_assets')) as added:
        library(page).get_by_role('button',name='添加',exact=True).click()
    third=added.value.json()['location']['nodeId']
    expect(library(page)).to_have_count(0);settle(page)
    assert node(c,pid,third)['title']=='图片 10'
    expect(page.get_by_test_id('canvas-node-'+third).get_by_text('图片 10',exact=True)).to_be_visible()
    assert next(a for a in c.snapshot(pid)['assets'] if a['id']==asset)['name']==original_name
    assert node(c,pid,source)['title']=='图片 3' and not node(c,pid,source)['presentation']['visible']
    for request in requests:
        if request['command'] in {'node.create','node.create_connected'}:assert 'title' not in request['payload']
        if request['command']=='nodes.add_assets':assert all('title' not in item for item in request['payload']['items'])

    # Existing explicit names survive; a CLI caller can use the same default policy.
    command(c,pid,'node.rename',{'nodeId':first,'title':'我的封面'},[version(node(c,pid,first))])
    later=cli('command','submit','--file','-',payload=envelope(pid,'node.create',{'kind':'image','position':{'x':50,'y':50}}))
    assert node(c,pid,later['location']['nodeId'])['title']=='图片 11'
    assert node(c,pid,first)['title']=='我的封面'
    page.reload();settle(page)
    assert node(c,pid,third)['title']=='图片 10'
    assert errors==[]
