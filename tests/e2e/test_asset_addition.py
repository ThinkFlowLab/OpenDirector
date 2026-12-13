"""Fixed project assets become independent nodes through UI, CLI and durable receipts."""
from copy import deepcopy
from io import BytesIO
import re
import subprocess
from uuid import uuid4
from urllib.parse import urlsplit
import wave
import math

import pytest

from playwright.sync_api import expect
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover,request_json

from .test_prompt_mentions import workbench,create
from .test_asset_browser import open_library,enter,library,row,choose,selected,png,upload,text_asset
from .test_node_content import ROOT,command,node,version,settle
from .test_generation_panel import WEB_DIRECTORY
from .test_reference_content_handoff import cli


def is_add(response):
    return response.url.endswith('/api/v1/commands') and response.request.post_data_json.get('command')=='nodes.add_assets'


def media_bytes(tmp_path):
    path=tmp_path/'addition.mp4'
    result=subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=blue:s=64x48:r=25:d=0.5',
        '-c:v','libx264','-pix_fmt','yuv420p','-threads','1','-movflags','+faststart',str(path)],capture_output=True,timeout=30)
    assert result.returncode==0,result.stderr.decode()
    stream=BytesIO()
    with wave.open(stream,'wb') as handle:
        handle.setparams((1,2,8000,0,'NONE','not compressed'));handle.writeframes(b'\0\0'*4000)
    return path.read_bytes(),stream.getvalue()


def test_library_adds_fixed_history_and_mixed_media_with_layout_selection_and_independent_edit(workbench,tmp_path):
    c,pid,page,errors=workbench
    source=create(c,pid,'text','源正文',100)
    command(c,pid,'node.save_text',{'nodeId':source,'text':'历史正文','format':'plain','baseResultVersionId':None,'baseSelectionRevision':0,'importToken':None},[version(node(c,pid,source))])
    history=c.snapshot(pid)['assets'][0]['id']
    n=node(c,pid,source)
    command(c,pid,'node.save_text',{'nodeId':source,'text':'当前正文','format':'plain','baseResultVersionId':n['currentResultVersionId'],'baseSelectionRevision':n['selectionRevision'],'importToken':None},[version(n)])
    image=create(c,pid,'image','源图片',450)
    picture=upload(c,pid,image,'image','历史图片.png',png(16,9))
    upload(c,pid,image,'image','当前图片.png',png(9,16))
    video_bytes,audio_bytes=media_bytes(tmp_path)
    video=create(c,pid,'video','源视频',800);movie=upload(c,pid,video,'video','短视频.mp4',video_bytes)
    audio=create(c,pid,'audio','源音频',1150);sound=upload(c,pid,audio,'audio','短音频.wav',audio_bytes)
    command(c,pid,'node.set_lock',{'nodeId':source,'locked':True},[version(node(c,pid,source))])
    settle(page);before=c.snapshot(pid);name=before['project']['name']
    open_library(page);enter(page,name)
    for aid in [history,picture,movie,sound]:choose(page,aid)
    selected(page,4)
    expect(row(page,history).locator('.library-origin')).to_contain_text('源正文')
    add=library(page).get_by_role('button',name='添加',exact=True)
    expect(add).to_be_enabled()
    # Two immediate activations of the same DOM button must submit only one request.
    requests=[]
    page.on('request',lambda request:requests.append(request.post_data_json) if request.url.endswith('/api/v1/commands') and request.post_data_json.get('command')=='nodes.add_assets' else None)
    with page.expect_response(is_add) as response:
        add.evaluate('el=>{el.click();el.click()}')
    receipt=response.value.json();assert receipt['outcome']=='applied'
    expect(library(page)).to_have_count(0)
    ids=[item['nodeId'] for item in receipt['location']['items']]
    expect(page.locator('.react-flow__node.selected')).to_have_count(4)
    settle(page)
    assert len(requests)==1
    after=c.snapshot(pid)
    assert after['assets']==before['assets'] and all(node(c,pid,n['id'])==n for n in before['nodes'])
    assert [item['assetId'] for item in receipt['location']['items']]==[history,picture,movie,sound]
    assert [node(c,pid,nid)['title'] for nid in ids]==['文本 1','图片 1','视频 1','音频 1']
    assert all('title' not in item for item in requests[0]['payload']['items'])
    bounds=[]
    for identity in ids:
        card=page.get_by_test_id('canvas-node-'+identity);expect(card).to_be_visible()
        expect(card).to_have_class(re.compile('is-selected'))
        bounds.append(card.bounding_box())
        n=node(c,pid,identity)
        if n['kind'] in {'image','video'}:
            from opendirector_contracts.catalog import builtin_node_definitions
            scale=next(item['sizing']['displayScale'] for item in builtin_node_definitions() if item['kind']==n['kind'])
            selected_result=next(item for item in after['resultVersions'] if item['id']==n['currentResultVersionId'])
            metadata=next(item['metadata'] for item in after['assets'] if item['id']==selected_result['asset']['assetId'])
            assert n['presentation']['width']==metadata['width']*scale and n['presentation']['height']==metadata['height']*scale
        else:assert min(n['presentation']['width'],n['presentation']['height'])==300
    for index,a in enumerate(bounds):
        for b in bounds[index+1:]:
            assert a['x']+a['width']<=b['x']+1 or b['x']+b['width']<=a['x']+1 or a['y']+a['height']<=b['y']+1 or b['y']+b['height']<=a['y']+1
    output=ROOT/'.local/material-library';output.mkdir(parents=True,exist_ok=True)
    page.screenshot(path=str(output/'same-project-addition.png'))
    target=page.get_by_test_id('canvas-node-'+ids[0])
    target.locator('.node-content').dblclick(position={'x':25,'y':25})
    body=target.get_by_role('textbox',name='正文编辑');expect(body).to_have_value('历史正文');body.fill('新节点独立修改')
    with page.expect_response(lambda response:response.url.endswith('/api/v1/commands') and response.request.post_data_json.get('command')=='node.save_text'):
        page.mouse.click(1540,700)
    expect(body).to_have_count(0);settle(page)
    assert len(c.snapshot(pid)['assets'])==len(before['assets'])+1
    assert node(c,pid,source)==next(n for n in before['nodes'] if n['id']==source)
    # A later deliberate addition uses a new operation and still shares the fixed asset.
    open_library(page);enter(page,name);choose(page,picture)
    with page.expect_response(is_add) as repeated:library(page).get_by_role('button',name='添加',exact=True).click()
    again=repeated.value.json();assert again['operationId']!=receipt['operationId']
    expect(library(page)).to_have_count(0);expect(page.locator('.react-flow__node.selected')).to_have_count(1)
    assert len(c.snapshot(pid)['nodes'])==len(before['nodes'])+5
    assert node(c,pid,again['location']['nodeId'])['title']=='图片 2'
    page.reload();settle(page)
    expect(page.get_by_test_id('canvas-node-'+again['location']['nodeId'])).to_be_visible()
    assert errors==[]


def test_missing_file_after_selection_rejects_entire_batch_and_retained_source_can_be_added(workbench,tmp_path):
    c,pid,page,errors=workbench
    text=text_asset(c,pid,'文本','内容')
    source=create(c,pid,'image','保留图片',700);image=upload(c,pid,source,'image','保留.png',png(16,16))
    impact=c.query({'contractVersion':1,'projectId':pid,'query':'nodes.delete_preview','payload':{'nodeIds':[source]}})['impact']
    command(c,pid,'nodes.delete',{'nodeIds':[source],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])
    before=c.snapshot(pid);open_library(page);enter(page,before['project']['name'])
    choose(page,text);choose(page,image)
    add=library(page).get_by_role('button',name='添加',exact=True);expect(add).to_be_enabled()
    path=tmp_path/'projects'/pid/'assets'/image;original=path.read_bytes();path.unlink()
    with page.expect_response(is_add) as result:add.click()
    receipt=result.value.json()
    assert receipt['outcome']=='rejected' and receipt['error']['violations'][0]['path']=='/payload/items/1'
    selected(page,2);expect(library(page).get_by_role('alert')).to_contain_text('未创建节点')
    assert c.snapshot(pid)==before
    library(page).get_by_role('button',name='刷新素材',exact=True).click()
    expect(row(page,image).get_by_text('文件已缺失',exact=True)).to_be_visible();expect(add).to_be_disabled()
    path.write_bytes(original);library(page).get_by_role('button',name='刷新素材',exact=True).click();expect(add).to_be_enabled()
    with page.expect_response(is_add) as result:add.click()
    receipt=result.value.json();assert receipt['outcome']=='applied'
    expect(library(page)).to_have_count(0)
    assert len(c.snapshot(pid)['nodes'])==len(before['nodes'])+2
    assert not any(n['id']==source for n in c.snapshot(pid)['nodes'])
    assert c.snapshot(pid)['assets']==before['assets']
    assert errors==[]


def test_unknown_add_receipt_retries_with_cli_and_survives_host_restart(workbench):
    c,pid,page,errors=workbench
    asset=text_asset(c,pid,'复用来源','固定内容');before=c.snapshot(pid)
    open_library(page);enter(page,before['project']['name']);choose(page,asset)
    originals=[]
    def lose(route):
        value=route.request.post_data_json
        if value['command']=='nodes.add_assets':originals.append(value);route.fetch();route.abort('failed')
        else:route.continue_()
    page.route('**/api/v1/commands',lose)
    library(page).get_by_role('button',name='添加',exact=True).click()
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
    expect(library(page).get_by_role('button',name='添加',exact=True)).to_be_disabled()
    page.unroute('**/api/v1/commands',lose)
    assert len(originals)==1;original=originals[0];saved=c.snapshot(pid)
    receipt=cli('operation','get',original['operationId'],'--project',pid)['receipt']
    assert cli('command','retry','--file','-',payload=original)==receipt
    assert c.snapshot(pid)==saved and len(saved['nodes'])==len(before['nodes'])+1
    # sessionStorage is scoped to the browser origin. Keep this origin across
    # restart when checking browser-local pending recovery; the receipt is durable.
    port=urlsplit(page.url).port
    host=HostControl();host.stop(timeout=20);host.start(port=port,web_directory=WEB_DIRECTORY,timeout=30)
    c=LocalClient();assert cli('command','retry','--file','-',payload=original)==receipt
    assert c.snapshot(pid)==saved
    page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url'])
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
    page.get_by_role('button',name='核对结果',exact=True).click()
    expect(page.locator('.project-sync-status')).to_have_text('已同步')
    expect(page.get_by_test_id('canvas-node-'+receipt['location']['nodeId'])).to_have_class(re.compile('is-selected'))
    assert c.snapshot(pid)==saved
    # A raw public CLI submit is also a new explicit addition, not only a replay helper.
    later=deepcopy(original);later['operationId']=str(uuid4())
    added=cli('command','submit','--file','-',payload=later)
    assert len(added['location']['items'])==1 and added['location']['nodeId']!=receipt['location']['nodeId']
    assert c.snapshot(pid)['assets']==before['assets']
    assert errors==[]


@pytest.mark.parametrize('action',['hidden','deleted'])
def test_late_recovered_receipt_respects_later_visibility_and_deletion(workbench,action):
    c,pid,page,errors=workbench
    asset=text_asset(c,pid,'来源','固定内容');before=c.snapshot(pid)
    surface=page.get_by_test_id('workspace-canvas')
    viewport=surface.evaluate('el=>[el.dataset.viewportX,el.dataset.viewportY,el.dataset.viewportZoom]')
    open_library(page);enter(page,before['project']['name']);choose(page,asset)
    originals=[]
    def lose(route):
        value=route.request.post_data_json
        if value['command']=='nodes.add_assets':originals.append(value);route.fetch();route.abort('failed')
        else:route.continue_()
    page.route('**/api/v1/commands',lose)
    library(page).get_by_role('button',name='添加',exact=True).click()
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
    page.unroute('**/api/v1/commands',lose)
    nid=next(n['id'] for n in c.snapshot(pid)['nodes'] if n['id'] not in {n['id'] for n in before['nodes']})
    if action=='hidden':
        command(c,pid,'node.set_visibility',{'nodeId':nid,'visible':False},[version(node(c,pid,nid))])
    else:
        impact=c.query({'contractVersion':1,'projectId':pid,'query':'nodes.delete_preview','payload':{'nodeIds':[nid]}})['impact']
        command(c,pid,'nodes.delete',{'nodeIds':[nid],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])
    saved=c.snapshot(pid)
    library(page).get_by_role('button',name='关闭素材库',exact=True).click()
    page.get_by_role('button',name='核对结果',exact=True).click()
    expect(page.locator('.project-sync-status')).to_have_text('已同步')
    page.evaluate('()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))')
    expect(page.get_by_test_id('canvas-node-'+nid)).to_have_count(0)
    after=surface.evaluate('el=>[el.dataset.viewportX,el.dataset.viewportY,el.dataset.viewportZoom]')
    assert all(math.isfinite(float(value)) for value in after) and after==viewport
    assert c.snapshot(pid)==saved
    if action=='hidden':
        command(c,pid,'node.set_visibility',{'nodeId':nid,'visible':True},[version(node(c,pid,nid))])
        card=page.get_by_test_id('canvas-node-'+nid);expect(card).to_be_visible()
        expect(card).not_to_have_class(re.compile('is-selected'))
    assert errors==[]
