"""Cross-project additions use independent files and the shared durable operation."""
import re
from copy import deepcopy
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import expect
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover,request_json
from opendirector_contracts import ContractError

from .test_prompt_mentions import workbench,create
from .test_asset_browser import project,upload,text_asset,png,open_library,enter,library,row,choose,selected
from .test_asset_addition import is_add,media_bytes
from .test_node_content import ROOT,command,node,version,settle
from .test_generation_panel import WEB_DIRECTORY
from .test_reference_content_handoff import cli


def trash_when_idle(c,page,pid,revision):
    # Lifecycle deletion excludes in-flight preview reads. Retry only the explicit
    # busy response, keeping one operation identity; other errors must fail.
    operation_id=str(uuid4());deadline=monotonic()+10
    while True:
        try:return c.trash_project(pid,revision,operation_id=operation_id)
        except ContractError as error:
            if error.code!='PROJECT_BUSY' or monotonic()>=deadline:raise
            page.wait_for_timeout(100)


def test_foreign_mixed_history_addition_stays_independent_after_source_recycle(workbench,tmp_path):
    c,pid,page,errors=workbench;target_before=c.snapshot(pid)
    source=project(c,'跨工程素材来源')
    text=text_asset(c,source,'来源文本','历史内容')
    text_node=next(n for n in c.snapshot(source)['nodes'] if n['kind']=='text')
    command(c,source,'node.save_text',{'nodeId':text_node['id'],'text':'现在内容','format':'plain',
        'baseResultVersionId':text_node['currentResultVersionId'],'baseSelectionRevision':text_node['selectionRevision'],
        'importToken':None},[version(text_node)])
    image_node=create(c,source,'image','来源图片',400);image=upload(c,source,image_node,'image','原名.png',png(16,9))
    video_body,audio_body=media_bytes(tmp_path)
    video=upload(c,source,create(c,source,'video','来源视频',700),'video','原视频.mp4',video_body)
    audio=upload(c,source,create(c,source,'audio','来源音频',1000),'audio','原音频.wav',audio_body)
    command(c,source,'node.set_lock',{'nodeId':text_node['id'],'locked':True},[version(node(c,source,text_node['id']))])
    c._post(f'/api/v1/projects/{source}/close',{'contractVersion':1});before=c.snapshot(source)
    open_library(page);enter(page,'跨工程素材来源')
    for aid in [text,image,video,audio]:choose(page,aid)
    selected(page,4);expect(library(page).get_by_role('button',name='定位',exact=True)).to_be_disabled()
    with page.expect_response(is_add) as result:library(page).get_by_role('button',name='添加',exact=True).click()
    out=result.value.json();assert out['outcome']=='applied',out
    assert result.value.request.post_data_json['payload']['sourceProjectId']==source
    expect(library(page)).to_have_count(0);expect(page.locator('.react-flow__node.selected')).to_have_count(4)
    state=c.snapshot(pid);mappings=out['location']['items']
    assert len(state['assets'])==4 and len(state['nodes'])==len(target_before['nodes'])+4
    assert c.workspace()['projectId']==pid and c.snapshot(source)==before
    assert [node(c,pid,m['nodeId'])['title'] for m in mappings]==['文本 1','图片 1','视频 1','音频 1']
    for aid,m,body in zip([text,image,video,audio],mappings,[b'\xe5\x8e\x86\xe5\x8f\xb2\xe5\x86\x85\xe5\xae\xb9',png(16,9),video_body,audio_body]):
        asset=next(a for a in state['assets'] if a['id']==m['assetId'])
        assert m['sourceAssetId']==aid and m['sourceProjectId']==source and m['assetId']!=aid
        assert asset['provenance']['importSource']['assetId']==aid
        assert (tmp_path/'projects'/pid/'assets'/m['assetId']).read_bytes()==body
        card=page.get_by_test_id('canvas-node-'+m['nodeId']);expect(card).to_be_visible()
        current=node(c,pid,m['nodeId'])
        if current['kind'] in {'image','video'}:
            from opendirector_contracts.catalog import builtin_node_definitions
            scale=next(item['sizing']['displayScale'] for item in builtin_node_definitions() if item['kind']==current['kind'])
            assert current['presentation']['width']==asset['metadata']['width']*scale and current['presentation']['height']==asset['metadata']['height']*scale
        else:assert min(current['presentation'][key] for key in ['width','height'])==300
    # Editing or removing source files cannot affect target copies.
    (tmp_path/'projects'/source/'assets'/image).write_bytes(b'changed source')
    assert trash_when_idle(c,page,source,before['project']['revision'])['outcome']=='applied'
    assert cli('operation','get',out['operationId'],'--project',pid)['receipt']==out
    page.reload();settle(page)
    open_library(page);enter(page,target_before['project']['name'])
    picture=mappings[1]['assetId'];row(page,picture).hover()
    expect(row(page,picture).locator('img').first).to_be_visible();choose(page,picture)
    with page.expect_download() as download:library(page).get_by_role('button',name='下载',exact=True).click()
    assert download.value.suggested_filename=='原名.png' and download.value.path().read_bytes()==png(16,9)
    row(page,mappings[2]['assetId']).hover();expect(row(page,mappings[2]['assetId']).locator('.preview-media video')).to_be_visible()
    row(page,mappings[3]['assetId']).hover();expect(row(page,mappings[3]['assetId']).get_by_role('img',name='音频波形')).to_be_visible()
    output=ROOT/'.local/material-library';output.mkdir(parents=True,exist_ok=True)
    page.screenshot(path=str(output/'cross-project-addition.png'))
    library(page).get_by_role('button',name='关闭素材库',exact=True).click()
    target=node(c,pid,mappings[0]['nodeId'])
    assert command(c,pid,'node.save_text',{'nodeId':target['id'],'text':'独立修改','format':'plain',
        'baseResultVersionId':target['currentResultVersionId'],'baseSelectionRevision':target['selectionRevision'],
        'importToken':None},[version(target)])['outcome']=='applied'
    assert errors==[]


def test_foreign_selection_failure_retains_batch_and_refresh_allows_new_attempt(workbench,tmp_path):
    c,pid,page,errors=workbench;source=project(c,'失败来源')
    first=text_asset(c,source,'第一项','one');second=text_asset(c,source,'第二项','two')
    before=c.snapshot(pid);source_before=c.snapshot(source)
    open_library(page);enter(page,'失败来源');choose(page,first);choose(page,second)
    add=library(page).get_by_role('button',name='添加',exact=True);expect(add).to_be_enabled()
    path=tmp_path/'projects'/source/'assets'/second;body=path.read_bytes();path.unlink()
    with page.expect_response(is_add) as result:add.click()
    rejected=result.value.json();assert rejected['outcome']=='rejected'
    assert rejected['error']['violations'][0]['path']=='/payload/items/1'
    selected(page,2);expect(library(page).get_by_role('alert')).to_contain_text('未创建节点')
    assert c.snapshot(pid)==before and c.snapshot(source)==source_before
    assert not list((tmp_path/'projects'/pid/'assets').iterdir())
    library(page).get_by_role('button',name='刷新素材',exact=True).click()
    expect(row(page,second).get_by_text('文件已缺失',exact=True)).to_be_visible();expect(add).to_be_disabled()
    path.write_bytes(body);library(page).get_by_role('button',name='刷新素材',exact=True).click();expect(add).to_be_enabled()
    with page.expect_response(is_add) as result:add.click()
    receipt=result.value.json();assert receipt['outcome']=='applied' and receipt['operationId']!=rejected['operationId']
    expect(library(page)).to_have_count(0);expect(page.locator('.react-flow__node.selected')).to_have_count(2)
    assert len(c.snapshot(pid)['assets'])==2 and c.snapshot(source)==source_before and errors==[]


def test_lost_foreign_add_response_reconciles_through_cli_and_host_restart(workbench):
    c,pid,page,errors=workbench;source=project(c,'恢复来源');aid=text_asset(c,source,'正文','copy me')
    open_library(page);enter(page,'恢复来源');choose(page,aid);originals=[]
    def lose(route):
        value=route.request.post_data_json
        if value['command']=='nodes.add_assets':originals.append(value);route.fetch();route.abort('failed')
        else:route.continue_()
    page.route('**/api/v1/commands',lose);library(page).get_by_role('button',name='添加',exact=True).click()
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
    expect(library(page).get_by_role('button',name='添加',exact=True)).to_be_disabled()
    page.unroute('**/api/v1/commands',lose)
    assert len(originals)==1;original=originals[0];saved=c.snapshot(pid)
    receipt=cli('operation','get',original['operationId'],'--project',pid)['receipt']
    assert cli('command','retry','--file','-',payload=original)==receipt
    another=deepcopy(original);another['operationId']=str(uuid4())
    added=cli('command','submit','--file','-',payload=another)
    assert added['outcome']=='applied' and added['location']['items'][0]['assetId']!=receipt['location']['items'][0]['assetId']
    assert node(c,pid,added['location']['nodeId'])['title']=='文本 2'
    saved=c.snapshot(pid)
    assert trash_when_idle(c,page,source,c.snapshot(source)['project']['revision'])['outcome']=='applied'
    port=urlsplit(page.url).port;host=HostControl();host.stop(timeout=20)
    host.start(port=port,web_directory=WEB_DIRECTORY,timeout=30);c=LocalClient()
    assert cli('command','retry','--file','-',payload=original)==receipt and c.snapshot(pid)==saved
    page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url'])
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
    page.get_by_role('button',name='核对结果',exact=True).click()
    expect(page.locator('.project-sync-status')).to_have_text('已同步')
    expect(page.get_by_test_id('canvas-node-'+receipt['location']['nodeId'])).to_have_class(re.compile('is-selected'))
    assert c.snapshot(pid)==saved and len(saved['nodes'])==len(saved['assets'])==2 and errors==[]
