from copy import deepcopy
import json
import re
import subprocess
import sys
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import expect
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover,request_json
from .test_prompt_mentions import workbench
from .test_asset_addition import media_bytes
from .test_asset_browser import open_library,enter,library,row,choose,png
from .test_node_content import ROOT,node,settle
from .test_generation_panel import WEB_DIRECTORY
from .test_reference_content_handoff import cli


def is_import(response):
    return response.url.endswith('/api/v1/commands') and response.request.post_data_json.get('command')=='nodes.import_files'


def choose_files(page,files):
    page.get_by_label('批量导入素材',exact=True).set_input_files(files)


def file(name,body,mime='application/octet-stream'):
    return {'name':name,'mimeType':mime,'buffer':body}


def test_picker_mixed_files_create_owned_nodes_and_library_content(workbench,tmp_path):
    c,pid,page,errors=workbench;video,audio=media_bytes(tmp_path);before=c.snapshot(pid)
    files=[file('正文.txt','原始正文'.encode()),file('说明.MD',b'# Markdown\n'),file('original.png',png(16,9)),file('movie.mp4',video),file('sound.wav',audio)]
    with page.expect_file_chooser() as picker:page.get_by_role('button',name='导入素材',exact=True).click()
    assert picker.value.is_multiple()
    with page.expect_response(is_import) as result:picker.value.set_files(files)
    receipt=result.value.json();assert receipt['outcome']=='applied',receipt
    settle(page);expect(page.locator('.react-flow__node.selected')).to_have_count(5)
    request=result.value.request.post_data_json;assert all('title' not in item and 'filePath' not in item for item in request['payload']['items'])
    state=c.snapshot(pid);ids=[item['nodeId'] for item in receipt['location']['items']]
    assert len(state['assets'])==5 and len(state['nodes'])==len(before['nodes'])+5
    assert [node(c,pid,nid)['title'] for nid in ids]==['文本 1','文本 2','图片 1','视频 1','音频 1']
    assert all(r['kind']=='uploaded' for r in state['resultVersions'])
    boxes=[]
    for item,source in zip(receipt['location']['items'],files):
        asset=next(a for a in state['assets'] if a['id']==item['assetId'])
        assert asset['name']==source['name'] and asset['provenance']['originNode']['nodeId']==item['nodeId']
        assert (tmp_path/'projects'/pid/'assets'/asset['id']).read_bytes()==source['buffer']
        card=page.get_by_test_id('canvas-node-'+item['nodeId']);expect(card).to_be_visible();boxes.append(card.bounding_box())
    for index,a in enumerate(boxes):
        for b in boxes[index+1:]:assert a['x']+a['width']<=b['x']+1 or b['x']+b['width']<=a['x']+1 or a['y']+a['height']<=b['y']+1 or b['y']+b['height']<=a['y']+1
    md=next(a for a in state['assets'] if a['name']=='说明.MD');assert md['metadata']['format']=='markdown'
    assert state['references']==state['generationSpecs']==state['jobs']==[]
    output=ROOT/'.local/material-library';output.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(output/'batch-file-import.png'))
    page.reload();settle(page);open_library(page);enter(page,before['project']['name'])
    expect(library(page).locator('[data-asset-id]')).to_have_count(5)
    choose(page,md['id'])
    with page.expect_download() as download:library(page).get_by_role('button',name='下载',exact=True).click()
    assert download.value.suggested_filename=='说明.MD' and download.value.path().read_bytes()==b'# Markdown\n'
    row(page,receipt['location']['items'][3]['assetId']).hover()
    expect(row(page,receipt['location']['items'][3]['assetId']).locator('.preview-media video')).to_be_visible()
    page.wait_for_function('()=>{const video=document.querySelector(".material-library .preview-media video");return video&&video.videoWidth>0&&video.readyState>=2}')
    assert errors==[]


def test_unsupported_and_corrupt_batch_creates_nothing_and_cleans_staging(workbench,tmp_path):
    c,pid,page,errors=workbench;before=c.snapshot(pid);requests=[]
    page.on('request',lambda r:requests.append(r.url) if '/uploads?' in r.url or r.url.endswith('/api/v1/commands') else None)
    choose_files(page,[file('okay.txt',b'body'),file('unsupported.pdf',b'%PDF-1.4')])
    expect(page.locator('.notification-message').filter(has_text='unsupported.pdf')).to_be_visible()
    assert not requests and c.snapshot(pid)==before
    choose_files(page,[file('okay.txt',b'body'),file('broken.png',b'not an image')])
    expect(page.locator('.notification-message').filter(has_text='broken.png')).to_be_visible()
    settle(page);expect(page.get_by_role('button',name='导入素材',exact=True)).to_be_enabled()
    assert c.snapshot(pid)==before and not any(url.endswith('/api/v1/commands') for url in requests)
    assert not list((tmp_path/'projects'/pid/'staging'/'uploads').iterdir())
    with page.expect_response(is_import) as result:choose_files(page,[file('okay.txt',b'body'),file('fixed.png',png(12,12))])
    assert result.value.json()['outcome']=='applied';settle(page)
    assert sorted(n['title'] for n in c.snapshot(pid)['nodes'])==['图片 1','文本 1'] and errors==[]


def test_staging_locks_switching_and_duplicate_input_does_not_start_second_batch(workbench):
    c,pid,page,errors=workbench;held=[]
    page.route('**/uploads?kind=auto*',lambda route:held.append(route))
    selection=[file('body.txt',b'original')];choose_files(page,selection)
    expect(page.locator('.project-sync-status')).to_have_text('正在导入 0/1')
    expect(page.get_by_role('button',name='导入素材',exact=True)).to_be_disabled()
    expect(page.get_by_role('button',name='画布菜单',exact=True)).to_be_disabled()
    choose_files(page,[file('ignored.txt',b'ignored')]);assert len(held)==1 and c.snapshot(pid)['assets']==[]
    with page.expect_response(is_import) as result:held[0].continue_()
    page.unroute('**/uploads?kind=auto*')
    assert result.value.json()['outcome']=='applied';settle(page)
    assert len(c.snapshot(pid)['nodes'])==len(c.snapshot(pid)['assets'])==1
    assert c.snapshot(pid)['assets'][0]['name']=='body.txt' and errors==[]


def test_file_disappears_before_commit_rejects_whole_batch_and_original_receipt_is_stable(workbench,tmp_path):
    c,pid,page,errors=workbench;originals=[];before=c.snapshot(pid)
    def remove(route):
        command=route.request.post_data_json
        if command['command']=='nodes.import_files':
            originals.append(command)
            token=command['payload']['items'][1]['importToken']
            (tmp_path/'projects'/pid/'staging'/'uploads'/(token+'.part')).unlink()
        route.continue_()
    page.route('**/api/v1/commands',remove)
    with page.expect_response(is_import) as result:choose_files(page,[file('first.txt',b'one'),file('second.txt',b'two')])
    receipt=result.value.json();assert receipt['outcome']=='rejected' and receipt['error']['violations'][0]['path']=='/payload/items/1'
    expect(page.locator('.notification-message').filter(has_text='second.txt')).to_be_visible()
    expect(page.get_by_role('button',name='导入素材',exact=True)).to_be_enabled()
    assert c.snapshot(pid)==before and not list((tmp_path/'projects'/pid/'assets').iterdir())
    assert not list((tmp_path/'projects'/pid/'staging'/'uploads').iterdir())
    page.unroute('**/api/v1/commands',remove)
    result=subprocess.run([sys.executable,'-m','opendirector_cli','operation','get',originals[0]['operationId'],'--project',pid],capture_output=True,text=True,timeout=30)
    assert result.returncode==3 and result.stderr=='' and json.loads(result.stdout)['receipt']==receipt
    assert errors==[]


def test_lost_import_receipt_cli_auto_staging_and_restart_reconcile(workbench,tmp_path):
    c,pid,page,errors=workbench;originals=[];deletions=[]
    page.on('request',lambda r:deletions.append(r.url) if r.method=='DELETE' and '/uploads/' in r.url else None)
    def lose(route):
        command=route.request.post_data_json
        if command['command']=='nodes.import_files':originals.append(command);route.fetch();route.abort('failed')
        else:route.continue_()
    page.route('**/api/v1/commands',lose);choose_files(page,[file('original.txt',b'body'),file('picture.png',png(12,12))])
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
    expect(page.get_by_role('button',name='导入素材',exact=True)).to_be_disabled()
    page.unroute('**/api/v1/commands',lose);assert len(originals)==1 and not deletions
    original=originals[0];receipt=cli('operation','get',original['operationId'],'--project',pid)['receipt']
    assert cli('command','retry','--file','-',payload=original)==receipt
    source=tmp_path/'CLI.md';source.write_text('# CLI\n')
    upload=cli('upload','--project',pid,'--file',str(source))
    assert upload['kind']=='text' and upload['metadata']['format']=='markdown'
    another={'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':'nodes.import_files','expectedVersions':[],
        'payload':{'items':[{'name':'CLI.md','importToken':upload['importToken'],'position':{'x':100,'y':700}}]}}
    added=cli('command','submit','--file','-',payload=another);assert added['outcome']=='applied'
    assert node(c,pid,added['location']['nodeId'])['title']=='文本 2';saved=c.snapshot(pid)
    port=urlsplit(page.url).port;host=HostControl();host.stop(timeout=20);host.start(port=port,web_directory=WEB_DIRECTORY,timeout=30)
    c=LocalClient();assert cli('command','retry','--file','-',payload=original)==receipt and c.snapshot(pid)==saved
    page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url'])
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
    page.get_by_role('button',name='核对结果',exact=True).click();settle(page)
    expect(page.locator('.react-flow__node.selected')).to_have_count(2)
    assert len(c.snapshot(pid)['nodes'])==len(c.snapshot(pid)['assets'])==3 and c.snapshot(pid)==saved and errors==[]
