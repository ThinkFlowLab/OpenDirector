"""Material library: cross-project browsing, selections, downloads and guarded location."""
from io import BytesIO
from pathlib import Path
import struct
import subprocess
from uuid import uuid4
import wave
from zipfile import ZipFile
import zlib

from playwright.sync_api import expect,sync_playwright
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover,request_json
from opendirector_local.bootstrap import create_runtime

ROOT=Path(__file__).resolve().parents[2]
def command(c,pid,key,payload,versions=()):return c.submit({'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':key,'payload':payload,'expectedVersions':list(versions)})
def version(n):return {'objectType':'node','id':n['id'],'revision':n['revision']}
def node(c,pid,nid):return next(n for n in c.snapshot(pid)['nodes'] if n['id']==nid)
def created(c,pid,kind,title):return command(c,pid,'node.create',{'kind':kind,'title':title,'position':{'x':400,'y':200}})['location']['nodeId']
def project(c,name):return command(c,None,'project.create',{'name':name})['projectId']
def png(w,h):
    def chunk(kind,data):
        value=kind+data;return struct.pack('!I',len(data))+value+struct.pack('!I',zlib.crc32(value))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!2I5B',w,h,8,2,0,0,0))+chunk(b'IDAT',zlib.compress((b'\0'+b'\x50\x90\x60'*w)*h))+chunk(b'IEND',b'')
def upload(c,pid,nid,kind,name,body):
    staged=c.upload(pid,kind,BytesIO(body));out=command(c,pid,'node.import_file',{'nodeId':nid,'name':name,'importToken':staged['importToken'],'incomingPolicy':'reject','impactFingerprint':None},[version(node(c,pid,nid))]);assert out['outcome']=='applied'
    return next(r['asset']['assetId'] for r in c.snapshot(pid)['resultVersions'] if r['id']==out['location']['resultVersionId'])
def text_asset(c,pid,title,body):
    nid=created(c,pid,'text',title);n=node(c,pid,nid)
    command(c,pid,'node.save_text',{'nodeId':nid,'text':body,'format':'plain','baseResultVersionId':None,'baseSelectionRevision':0,'importToken':None},[version(n)])
    return next(a['id'] for a in c.snapshot(pid)['assets'] if a['provenance']['originNode']['nodeId']==nid)
def opened(browser):
    page=browser.new_page(viewport={'width':1600,'height':1000});page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url']);expect(page.locator('.project-sync-status')).to_have_text('已同步')
    choice=page.get_by_role('region',name='选择创作起点',exact=True)
    if choice.count():choice.get_by_role('button',name='从画布开始').click()
    return page
def library(page):return page.get_by_role('dialog',name='素材库',exact=True)
def open_library(page):page.get_by_role('button',name='素材库',exact=True).click();expect(library(page)).to_be_visible()
def enter(page,name):library(page).get_by_role('button',name='浏览画布：'+name,exact=True).click();expect(library(page).locator('.library-content')).to_have_attribute('aria-busy','false')
def row(page,aid):return library(page).locator(f'[data-asset-id="{aid}"]')
def choose(page,aid):row(page,aid).get_by_role('button',name='选择素材：',exact=False).click()
def selected(page,n):expect(library(page).get_by_text(f'已选择 {n} 个素材',exact=True)).to_be_visible()


def test_library_cross_project_multiselect_downloads_and_current_location(tmp_path):
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));c=LocalClient();pid=c.workspace()['projectId'];name=c.snapshot(pid)['project']['name']
                nid=created(c,pid,'image','本地图片');a1=upload(c,pid,nid,'image','第一张.png',png(16,9));a2=upload(c,pid,nid,'image','第二张.png',png(9,16))
                foreign=project(c,'来源画布');f1=text_asset(c,foreign,'same','first');f2=text_asset(c,foreign,'same','second')
                trashed=project(c,'回收画布');assert c.trash_project(trashed,1)['outcome']=='applied'
                c._post(f'/api/v1/projects/{foreign}/close',{'contractVersion':1})
                before=c.snapshot(pid);source_before=c.snapshot(foreign);assert c.workspace()['projectId']==pid
                open_library(page);expect(page.get_by_role('complementary',name='工程素材')).to_have_count(0)
                assert library(page).bounding_box()['width']==960
                expect(library(page).get_by_role('button',name='浏览画布：回收画布',exact=True)).to_have_count(0)
                expect(library(page).get_by_role('button',name='浏览画布：'+name,exact=True).get_by_text('共 2 个素材 · 当前画布')).to_be_visible()
                output=ROOT/'.local/material-library';output.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(output/'projects.png'))
                enter(page,'来源画布');expect(library(page).locator('[data-asset-id]')).to_have_count(2);assert c.workspace()['projectId']==pid
                choose(page,f1);selected(page,1);expect(library(page).get_by_role('button',name='定位',exact=True)).to_be_disabled()
                choose(page,f2);selected(page,2);expect(library(page).get_by_role('button',name='下载',exact=True)).to_be_enabled()
                expect(library(page).get_by_role('button',name='添加',exact=True)).to_be_enabled();expect(library(page).get_by_text('素材详情',exact=True)).to_have_count(0)
                library(page).get_by_role('group',name='素材类型').get_by_role('button',name='图片',exact=True).click();expect(library(page).get_by_text('没有符合条件的素材。')).to_be_visible();selected(page,2)
                library(page).get_by_role('group',name='素材类型').get_by_role('button',name='全部',exact=True).click();expect(row(page,f1)).to_be_visible()
                with page.expect_download() as result:library(page).get_by_role('button',name='下载',exact=True).click()
                with ZipFile(result.value.path()) as archive:assert archive.namelist()==['same.txt','same (2).txt'] and [archive.read(n) for n in archive.namelist()]==[b'first',b'second']
                assert c.snapshot(pid)==before and c.snapshot(foreign)==source_before and c.workspace()['projectId']==pid
                library(page).get_by_role('button',name='返回画布列表',exact=True).click();selected(page,0);enter(page,name)
                choose(page,a1);expect(library(page).get_by_role('button',name='定位',exact=True)).to_be_disabled()
                with page.expect_download() as result:library(page).get_by_role('button',name='下载',exact=True).click()
                assert result.value.suggested_filename=='第一张.png' and Path(result.value.path()).read_bytes()==png(16,9)
                choose(page,a2);selected(page,2);expect(library(page).get_by_role('button',name='定位',exact=True)).to_be_disabled()
                choose(page,a1);library(page).get_by_role('button',name='定位',exact=True).click();expect(library(page)).to_have_count(0)
                card=page.get_by_test_id('canvas-node-'+nid);expect(card).to_have_class(__import__('re').compile('is-selected'));assert node(c,pid,nid)['currentResultVersionId']==before['nodes'][0]['currentResultVersionId'] and c.snapshot(pid)==before
                command(c,pid,'node.set_visibility',{'nodeId':nid,'visible':False},[version(node(c,pid,nid))])
                open_library(page);enter(page,name);choose(page,a1);expect(library(page).get_by_role('button',name='定位',exact=True)).to_be_disabled()
                impact=c.query({'contractVersion':1,'projectId':pid,'query':'nodes.delete_preview','payload':{'nodeIds':[nid]}})['impact'];command(c,pid,'nodes.delete',{'nodeIds':[nid],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])
                expect(row(page,a1)).to_be_visible();expect(row(page,a2)).to_be_visible();expect(library(page).get_by_role('button',name='下载',exact=True)).to_be_enabled()
                (tmp_path/'projects'/pid/'assets'/a1).unlink();library(page).get_by_role('button',name='刷新素材',exact=True).click()
                expect(library(page).get_by_role('button',name='下载',exact=True)).to_be_disabled();expect(row(page,a1).get_by_text('文件已缺失',exact=True)).to_be_visible()
                page.screenshot(path=str(output/'retained-missing.png'));page.keyboard.press('Escape');expect(page.get_by_role('button',name='素材库',exact=True)).to_be_focused()
                page.reload();expect(page.locator('.project-sync-status')).to_have_text('已同步');expect(library(page)).to_have_count(0);assert errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_library_pagination_selection_and_late_source_responses():
    r=create_runtime();pid=r.projects.create('分页画布')['id']
    class C:
        def submit(self,c):return r.commands.submit(c)
        def snapshot(self,p):return r.projects.read(p)
    c=C();nid=created(c,pid,'text','分页来源')
    for i in range(51):
        staged=r.assets.upload(pid,'text',BytesIO(f'body {i}'.encode()));command(c,pid,'asset.register_file',{'nodeId':nid,'name':f'分页素材 {i}.txt','importToken':staged['importToken']},[version(node(c,pid,nid))])
    other=r.projects.create('另一个画布')['id'];r.archives.close();r.processes.shutdown();r.projects.close_all()
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);c=LocalClient();open_library(page);enter(page,'分页画布');items=library(page).locator('[data-asset-id]');expect(items).to_have_count(50)
                first=items.first.get_attribute('data-asset-id');choose(page,first);library(page).get_by_role('button',name='加载更多素材',exact=True).click();expect(items).to_have_count(51);selected(page,1)
                assert len(set(items.evaluate_all('els=>els.map(el=>el.dataset.assetId)')))==51
                original=c.query({'contractVersion':1,'projectId':pid,'query':'asset.list','payload':{}});held=[]
                def hold(route):
                    if route.request.post_data_json.get('query')=='asset.list' and route.request.post_data_json.get('projectId')==pid:held.append(route)
                    else:route.continue_()
                page.route('**/api/v1/query',hold);library(page).get_by_label('搜索素材',exact=True).fill('分页');page.wait_for_timeout(250);assert held
                library(page).get_by_role('button',name='返回画布列表',exact=True).click();enter(page,'另一个画布');selected(page,0)
                expect(library(page).get_by_text('尚无正式素材，上传或保存正文后会显示在这里。')).to_be_visible()
                for route in held:route.fulfill(json=original)
                expect(library(page).locator('[data-asset-id]')).to_have_count(0)
                for width,height in [(900,650),(390,640)]:
                    page.set_viewport_size({'width':width,'height':height});b=library(page).bounding_box();assert b['x']>=0 and b['y']>=0 and b['x']+b['width']<=width and b['y']+b['height']<=height
                page.keyboard.press('Escape');page.get_by_role('button',name='画布菜单',exact=True).click();page.get_by_test_id('create-project').click();expect(page.locator('.project-sync-status')).to_have_text('已同步')
                page.get_by_role('region',name='选择创作起点',exact=True).get_by_role('button',name='从画布开始').click()
                open_library(page);selected(page,0);expect(library(page).get_by_label('搜索画布',exact=True)).to_have_value('')
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_library_audio_video_preview_controls_and_single_playback(tmp_path):
    body=BytesIO()
    with wave.open(body,'wb') as f:f.setparams((1,2,8000,0,'NONE','not compressed'));f.writeframes(b'\0\0'*(8000*20))
    video=tmp_path/'sample.mp4';result=subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=teal:s=32x24:r=25:d=15','-c:v','libx264','-threads','1','-pix_fmt','yuv420p','-movflags','+faststart',str(video)],capture_output=True,timeout=30);assert result.returncode==0,result.stderr
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);c=LocalClient();pid=c.workspace()['projectId'];name=c.snapshot(pid)['project']['name'];nid=created(c,pid,'audio','试听');aid=upload(c,pid,nid,'audio','sound.wav',body.getvalue());v=created(c,pid,'video','预览');vid=upload(c,pid,v,'video','sample.mp4',video.read_bytes())
                canvas=page.get_by_test_id('canvas-node-'+nid).locator('audio');expect(canvas).to_have_count(1);canvas.evaluate('el=>el.play()')
                open_library(page);assert canvas.evaluate('el=>el.paused');enter(page,name);row(page,aid).hover();expect(row(page,aid).get_by_role('img',name='音频波形')).to_be_visible()
                before=c.snapshot(pid);row(page,aid).get_by_role('button',name='播放',exact=True).click();page.wait_for_function('()=>!document.querySelector(".material-library audio").paused')
                selected(page,0);row(page,aid).get_by_label('音量',exact=True).fill('0.4');row(page,aid).get_by_label('播放进度',exact=True).fill('5');selected(page,0)
                assert abs(row(page,aid).locator('audio').evaluate('el=>el.currentTime')-5)<.5
                row(page,vid).hover();expect(row(page,vid).locator('.preview-media video')).to_be_visible();page.wait_for_function('()=>{const v=document.querySelector(".material-library .preview-media video");return v&&!v.paused}')
                row(page,vid).get_by_role('button',name='暂停',exact=True).click();selected(page,0);choose(page,vid);selected(page,1)
                output=ROOT/'.local/material-library';page.screenshot(path=str(output/'media.png'))
                library(page).get_by_role('button',name='关闭素材库',exact=True).click();expect(library(page)).to_have_count(0);assert canvas.evaluate('el=>el.paused') and c.snapshot(pid)==before
            finally:browser.close()
    finally:host.stop(timeout=20)
