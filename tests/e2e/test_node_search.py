"""Real search queries, current-only thumbnails, hover playback and isolated project state."""
from .test_canvas_history import ready
from io import BytesIO
from pathlib import Path
import struct
import re
import subprocess
import wave
import zlib
from uuid import uuid4

from playwright.sync_api import expect,sync_playwright
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover,request_json
from opendirector_local.bootstrap import create_runtime

ROOT=Path(__file__).resolve().parents[2]
def command(c,pid,key,payload,versions=()):return c.submit({'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':key,'payload':payload,'expectedVersions':list(versions)})
def node(c,pid,nid):return next(n for n in c.snapshot(pid)['nodes'] if n['id']==nid)
def version(n):return {'objectType':'node','id':n['id'],'revision':n['revision']}
def create(c,pid,kind,title):return command(c,pid,'node.create',{'kind':kind,'title':title,'position':{'x':400,'y':200}})['location']['nodeId']
def save(c,pid,nid,text):
    n=node(c,pid,nid);return command(c,pid,'node.save_text',{'nodeId':nid,'text':text,'format':'plain','baseResultVersionId':n['currentResultVersionId'],'baseSelectionRevision':n['selectionRevision'],'importToken':None},[version(n)])
def upload(c,pid,nid,kind,name,body):
    staged=c.upload(pid,kind,BytesIO(body));out=command(c,pid,'node.import_file',{'nodeId':nid,'name':name,'importToken':staged['importToken'],'incomingPolicy':'reject','impactFingerprint':None},[version(node(c,pid,nid))]);assert out['outcome']=='applied';return out['location']['resultVersionId']
def png(w,h):
    def chunk(kind,data):
        value=kind+data;return struct.pack('!I',len(data))+value+struct.pack('!I',zlib.crc32(value))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!2I5B',w,h,8,2,0,0,0))+chunk(b'IDAT',zlib.compress((b'\0'+b'\x50\x90\x60'*w)*h))+chunk(b'IEND',b'')
def opened(browser):
    page=browser.new_page(viewport={'width':1600,'height':1000})
    page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url'])
    expect(page.locator('.project-sync-status')).to_have_text('已同步')
    choice=page.get_by_role('region',name='选择创作起点',exact=True)
    if choice.count():choice.get_by_role('button',name='从画布开始').click()
    return page
def panel(page):return page.get_by_role('dialog',name='搜索节点',exact=True)
def row(page,nid):return panel(page).locator(f'[data-search-node="{nid}"]')
def preview(page):return page.locator('.node-search-preview')
def preview_size(page,width,height):
    box=preview(page).bounding_box();assert abs(box['width']-width)<1 and abs(box['height']-height)<1,box
def search(page):page.get_by_role('button',name='搜索',exact=True).click();expect(panel(page).get_by_label('搜索节点',exact=True)).to_be_focused()


def test_search_current_content_counts_locate_keyboard_and_live_updates(tmp_path):
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                search(page);expect(panel(page).get_by_text('画布上还没有节点。')).to_be_visible();page.keyboard.press('Escape')
                c=LocalClient();pid=c.workspace()['projectId'];text=create(c,pid,'text','正文节点');save(c,pid,text,'历史正文');save(c,pid,text,'当前正式正文')
                image=create(c,pid,'image','当前图片');first=upload(c,pid,image,'image','old.png',png(16,9));upload(c,pid,image,'image','current.png',png(9,16))
                empty=create(c,pid,'audio','空白音频');hidden=create(c,pid,'text','隐藏正文');command(c,pid,'node.set_visibility',{'nodeId':hidden,'visible':False},[version(node(c,pid,hidden))])
                gone=create(c,pid,'text','已删除正文');save(c,pid,gone,'仍在素材中的正文');impact=c.query({'contractVersion':1,'projectId':pid,'query':'nodes.delete_preview','payload':{'nodeIds':[gone]}})['impact']
                command(c,pid,'nodes.delete',{'nodeIds':[gone],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])
                ready(c,pid,page)
                search(page);expect(panel(page).locator('[data-search-node]')).to_have_count(3)
                expect(panel(page).locator('.search-results')).to_have_attribute('aria-busy','false')
                expect(panel(page).get_by_role('button',name='全部 3',exact=True)).to_be_visible();expect(row(page,hidden)).to_have_count(0);expect(row(page,gone)).to_have_count(0)
                before=c.snapshot(pid);row(page,text).hover();expect(preview(page).get_by_label('正文预览')).to_have_text('当前正式正文')
                preview_size(page,240,240)
                row(page,empty).hover();expect(preview(page)).to_have_count(0)
                row(page,image).hover();expect(preview(page).locator('img')).to_be_visible()
                current=c.query({'contractVersion':1,'projectId':pid,'query':'node.search','payload':{'kind':'image'}})['items'][0]['asset']['id']
                expect(preview(page).locator('img')).to_have_attribute('src',f'/api/v1/projects/{pid}/assets/{current}/content')
                preview_size(page,240,240*16/9)
                assert preview(page).bounding_box()['x']+preview(page).bounding_box()['width']<panel(page).bounding_box()['x']
                # Pointer can enter the preview across the gap without its disappearance.
                preview(page).hover();page.wait_for_timeout(350);expect(preview(page)).to_be_visible()
                row(page,image).get_by_role('button').click();expect(panel(page)).to_be_visible();expect(preview(page)).to_have_count(0)
                card=page.get_by_test_id('canvas-node-'+image);expect(card).to_have_class(re.compile(r'\bis-selected\b'))
                box=card.bounding_box();assert box['x']+box['width']<panel(page).bounding_box()['x'];assert c.snapshot(pid)==before
                panel(page).get_by_role('button',name='图片 1',exact=True).click();expect(panel(page).locator('[data-search-node]')).to_have_count(1)
                expect(panel(page).get_by_role('button',name='全部 3',exact=True)).to_be_visible()
                command(c,pid,'node.select_result',{'nodeId':image,'resultVersionId':first},[version(node(c,pid,image))])
                first_asset=next(r['asset']['assetId'] for r in c.snapshot(pid)['resultVersions'] if r['id']==first)
                expect(row(page,image)).to_have_attribute('data-current-result',first);row(page,image).hover()
                expect(preview(page).locator('img')).to_have_attribute('src',f'/api/v1/projects/{pid}/assets/{first_asset}/content')
                preview_size(page,240*16/9,240)
                panel(page).get_by_role('button',name='全部 3',exact=True).click();inp=panel(page).get_by_label('搜索节点',exact=True);inp.fill('正文')
                expect(panel(page).locator('[data-search-node]')).to_have_count(1);inp.press('ArrowDown');expect(inp).to_have_attribute('aria-activedescendant','search-node-'+text)
                inp.press('Enter');expect(inp).to_be_focused();expect(page.get_by_test_id('canvas-node-'+text)).to_have_class(re.compile(r'\bis-selected\b'))
                inp.fill('当前图片');expect(row(page,image)).to_be_visible()
                command(c,pid,'node.rename',{'nodeId':image,'title':'改名图片'},[version(node(c,pid,image))]);expect(panel(page).get_by_text('没有匹配的节点。')).to_be_visible()
                inp.fill('');expect(row(page,image).get_by_text('改名图片',exact=True)).to_be_visible()
                output=ROOT/'.local/node-search';output.mkdir(parents=True,exist_ok=True);row(page,image).hover();expect(preview(page).locator('img')).to_be_visible();page.screenshot(path=str(output/'current-preview.png'))
                page.keyboard.press('Escape');expect(panel(page)).to_have_count(0);expect(page.get_by_role('button',name='搜索',exact=True)).to_be_focused()
                assert errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_search_video_audio_controls_single_playback_and_responsive_geometry(tmp_path):
    video=tmp_path/'sample.mp4';result=subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=teal:s=32x24:r=25:d=15','-c:v','libx264','-threads','1','-pix_fmt','yuv420p','-movflags','+faststart',str(video)],capture_output=True,timeout=30);assert result.returncode==0,result.stderr
    body=BytesIO()
    with wave.open(body,'wb') as f:f.setparams((1,2,8000,0,'NONE','not compressed'));f.writeframes(b'\0\0'*(8000*15))
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);c=LocalClient();pid=c.workspace()['projectId'];v=create(c,pid,'video','视频预览');upload(c,pid,v,'video','sample.mp4',video.read_bytes());a=create(c,pid,'audio','音频预览');upload(c,pid,a,'audio','sound.wav',body.getvalue())
                ready(c,pid,page)
                search(page);expect(panel(page).locator('[data-search-node]')).to_have_count(2)
                expect(panel(page).locator('.search-results')).to_have_attribute('aria-busy','false')
                row(page,v).hover();expect(preview(page).locator('video')).to_be_visible()
                preview_size(page,320,240)
                page.wait_for_function('()=>{const v=document.querySelector(".node-search-preview video");return v&&!v.paused&&v.currentTime>0}')
                assert preview(page).locator('video').evaluate('el=>el.muted')
                preview(page).hover();page.wait_for_timeout(350);expect(preview(page).get_by_role('button',name='暂停',exact=True)).to_be_visible()
                preview(page).get_by_role('button',name='暂停',exact=True).click();assert preview(page).locator('video').evaluate('el=>el.paused')
                preview(page).get_by_label('播放进度',exact=True).fill('5');preview(page).get_by_label('播放进度',exact=True).dispatch_event('change')
                assert abs(preview(page).locator('video').evaluate('el=>el.currentTime')-5)<.2
                preview(page).get_by_label('音量',exact=True).fill('0.4');preview(page).get_by_label('音量',exact=True).dispatch_event('change')
                assert abs(preview(page).locator('video').evaluate('el=>el.volume')-.4)<.01
                before=c.snapshot(pid);row(page,a).hover();expect(preview(page).get_by_role('img',name='音频波形')).to_be_visible();preview(page).hover()
                preview_size(page,240,240)
                # A native canvas player and search preview must share the same coordinator.
                canvas=page.get_by_test_id('canvas-node-'+a).locator('audio');canvas.evaluate('el=>el.play()')
                preview(page).get_by_role('button',name='播放',exact=True).click();page.wait_for_function('()=>!document.querySelector(".node-search-preview audio").paused')
                assert canvas.evaluate('el=>el.paused')
                page.keyboard.press('Escape');assert page.locator('.node-search-preview').count()==0 and canvas.evaluate('el=>el.paused');assert c.snapshot(pid)==before
                search(page);row(page,v).hover();expect(preview(page).locator('video')).to_be_visible();assert abs(preview(page).locator('video').evaluate('el=>el.volume')-.4)<.01
                page.set_viewport_size({'width':700,'height':650});expect(panel(page)).to_be_visible();row(page,a).hover();expect(preview(page).get_by_role('img',name='音频波形')).to_be_visible()
                for element in [panel(page),preview(page)]:
                    b=element.bounding_box();assert b['x']>=0 and b['y']>=0 and b['x']+b['width']<=700 and b['y']+b['height']<=650
                page.keyboard.press('Escape');page.get_by_role('button',name='与 AI 对话',exact=True).click();search(page);expect(panel(page)).to_be_visible();page.keyboard.press('Escape')
                expect(page.get_by_role('complementary',name='AI 助手',exact=True)).to_be_visible()
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_search_pagination_and_project_switch_discard_late_response():
    runtime=create_runtime();pid=runtime.projects.create('搜索分页')['id']
    for i in range(51):command(RuntimeClient(runtime),pid,'node.create',{'kind':'text','title':f'分页节点 {i}','position':{'x':i*10,'y':0}})
    runtime.processes.shutdown();runtime.projects.close_all()
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);search(page);items=panel(page).locator('[data-search-node]');expect(items).to_have_count(50)
                panel(page).get_by_role('button',name='加载更多',exact=True).click();expect(items).to_have_count(51)
                assert len(set(items.evaluate_all('els=>els.map(el=>el.dataset.searchNode)')))==51
                c=LocalClient();old=c.query({'contractVersion':1,'projectId':pid,'query':'node.search','payload':{}});held=[]
                def hold(route):
                    if route.request.post_data_json.get('query')=='node.search' and route.request.post_data_json.get('projectId')==pid:held.append(route)
                    else:route.continue_()
                page.route('**/api/v1/query',hold);panel(page).get_by_label('搜索节点',exact=True).fill('分页');page.wait_for_timeout(250);assert held
                page.get_by_role('button',name='画布菜单',exact=True).click();page.get_by_test_id('create-project').click();expect(page.locator('.project-sync-status')).to_have_text('已同步')
                assert c.workspace()['projectId']!=pid;search(page);expect(panel(page).get_by_text('画布上还没有节点。')).to_be_visible()
                for route in held:route.fulfill(json=old)
                expect(panel(page).locator('[data-search-node]')).to_have_count(0);expect(panel(page).get_by_label('搜索节点',exact=True)).to_have_value('')
            finally:browser.close()
    finally:host.stop(timeout=20)

class RuntimeClient:
    def __init__(self,r):self.r=r
    def submit(self,c):return self.r.commands.submit(c)
