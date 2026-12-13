"""Real content writes, in-node editing, hover playback/dragging and direct history adoption."""
from io import BytesIO
import math
from pathlib import Path
import struct
import subprocess
from uuid import uuid4
import wave
import zlib

from playwright.sync_api import expect,sync_playwright
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover,request_json

ROOT=Path(__file__).resolve().parents[2]

def png(w=16,h=9):
    def chunk(kind,data):
        value=kind+data;return struct.pack('!I',len(data))+value+struct.pack('!I',zlib.crc32(value))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!2I5B',w,h,8,2,0,0,0))+chunk(b'IDAT',zlib.compress((b'\0'+b'\x70\x50\xa0'*w)*h))+chunk(b'IEND',b'')

def settle(page):expect(page.locator('.project-sync-status')).to_have_text('已同步')
def command(client,pid,key,payload,versions=()):return client.submit({'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':key,'payload':payload,'expectedVersions':list(versions)})
def node(client,pid,identity):return next(n for n in client.snapshot(pid)['nodes'] if n['id']==identity)
def version(record):return {'objectType':'node','id':record['id'],'revision':record['revision']}
def opened(browser,*,choose_start=True):
    page=browser.new_page(viewport={'width':1600,'height':1000})
    page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url']);settle(page)
    if choose_start:
        choice=page.get_by_role('region',name='选择创作起点',exact=True)
        if choice.count():choice.get_by_role('button',name='从画布开始').click()
    return page
def create(page,client,pid,title,kind):
    previous={n['id'] for n in client.snapshot(pid)['nodes']}
    page.get_by_role('navigation',name='创作工具').get_by_role('button',name=title,exact=True).click();settle(page)
    record=next(n for n in client.snapshot(pid)['nodes'] if n['id'] not in previous and n['kind']==kind)
    return record,page.get_by_test_id('canvas-node-'+record['id'])
def upload(page,card,payload,text=False):
    toolbar=page.get_by_role('toolbar',name='节点工具栏',exact=True)
    nid=card.get_attribute('data-node-id')
    if not toolbar.count() or toolbar.get_attribute('data-toolbar-node')!=nid:
        card.locator('.node-card-heading').click(position={'x':10,'y':10})
    expect(toolbar).to_have_attribute('data-toolbar-node',nid)
    with page.expect_file_chooser() as chooser:toolbar.get_by_role('button',name='导入文本' if text else ('替换素材' if card.locator('.preview-media').count() else '上传素材'),exact=True).click()
    chooser.value.set_files(payload)
def history_item(page,sequence):return page.locator('.history-entry').filter(has=page.locator('.history-info strong').filter(has_text=f'版本 {sequence}'))


def test_history_scales_and_tracks_canvas_without_changing_content():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                client=LocalClient();pid=client.workspace()['projectId'];record,card=create(page,client,pid,'文本','text')
                assert command(client,pid,'canvas.layout',{'nodes':[{'nodeId':record['id'],'x':300,'y':150}],'groups':[]},[version(record)])['outcome']=='applied'
                for index in range(1,9):
                    latest=node(client,pid,record['id'])
                    out=command(client,pid,'node.save_text',{'nodeId':record['id'],'text':f'版本 {index}\n'+'历史正文\n'*30,
                        'format':'plain','baseResultVersionId':latest['currentResultVersionId'],
                        'baseSelectionRevision':latest['selectionRevision'],'importToken':None},[version(latest)])
                    assert out['outcome']=='applied'
                expect(card.locator('.node-history-trigger')).to_have_text('8');settle(page)
                before=client.snapshot(pid);card.locator('.node-history-trigger').click()
                dialog=page.get_by_role('dialog',name='节点历史版本');expect(dialog).to_be_visible()
                zoom=page.get_by_role('combobox',name='当前缩放比例',exact=True)
                canvas=page.get_by_test_id('workspace-canvas')
                for percent in [50,100,200,100]:
                    zoom.select_option(str(percent));expect(dialog).to_have_attribute('data-canvas-zoom',str(percent/100).removesuffix('.0'))
                    box=dialog.bounding_box();node_box=card.locator('.node-card-body').bounding_box()
                    assert abs(box['width']-390*percent/100)<1
                    assert abs(box['width']/node_box['width']-1.3)<.02
                    if percent==200:
                        output=ROOT/'.local/node-content';output.mkdir(parents=True,exist_ok=True)
                        page.screenshot(path=str(output/'history-canvas-200.png'))
                page.get_by_role('button',name='放大',exact=True).click();expect(dialog).to_have_attribute('data-canvas-zoom','1.2')
                zoom.select_option('100');expect(dialog).to_have_attribute('data-canvas-zoom','1')
                card.get_by_label('正文预览').hover(position={'x':30,'y':30});page.mouse.wheel(0,-100)
                page.wait_for_function('()=>{const canvas=document.querySelector(".canvas-surface"),history=document.querySelector(".node-history");return Number(canvas.dataset.viewportZoom)>1&&Math.abs(Number(canvas.dataset.viewportZoom)-Number(history.dataset.canvasZoom))<.0001}')
                prior=dialog.bounding_box();page.mouse.move(1300,750);page.mouse.down(button='middle')
                page.mouse.move(1370,785,steps=8);page.mouse.up(button='middle');expect(dialog).to_be_visible()
                after=dialog.bounding_box();assert abs(after['x']-prior['x']-70)<2 and abs(after['y']-prior['y']-35)<2
                scrolling=dialog.locator('.history-list');prior_zoom=canvas.get_attribute('data-viewport-zoom')
                scrolling.hover();page.mouse.wheel(0,400)
                page.wait_for_function('()=>document.querySelector(".history-list").scrollTop>0')
                assert canvas.get_attribute('data-viewport-zoom')==prior_zoom
                assert client.snapshot(pid)==before
                scrolling.evaluate('el=>el.scrollTop=0');old=history_item(page,7);prior=dialog.bounding_box()
                old.locator('.history-info').click();expect(old).to_have_attribute('data-current','true');settle(page)
                after=dialog.bounding_box();assert abs(after['x']-prior['x'])<1 and abs(after['y']-prior['y'])<1
                assert len(client.snapshot(pid)['resultVersions'])==8
                page.set_viewport_size({'width':640,'height':480});zoom.select_option('200')
                expect(dialog).to_have_attribute('data-canvas-zoom','2')
                page.wait_for_function('()=>{const r=document.querySelector(".node-history").getBoundingClientRect();return r.left>=15&&r.top>=15&&r.right<=innerWidth-15&&r.bottom<=innerHeight-15}')
                dialog.get_by_role('button',name='关闭历史版本',exact=True).click();expect(dialog).to_have_count(0)
                page.set_viewport_size({'width':1600,'height':1000});zoom.select_option('100')
                card.locator('.node-history-trigger').click();expect(dialog).to_be_visible()
                page.get_by_role('button',name='平移工具',exact=True).click();expect(dialog).to_be_visible()
                page.mouse.click(1400,750,button='right');expect(dialog).to_have_count(0)
                assert errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_text_preview_drags_node_scrolls_and_double_click_edits_without_affecting_history():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                client=LocalClient();pid=client.workspace()['projectId'];record,card=create(page,client,pid,'文本','text')
                text='正文拖动验证 abcdefghijklmnopqrstuvwxyz\n'+'可滚动的正文内容\n'*80
                saved=command(client,pid,'node.save_text',{'nodeId':record['id'],'text':text,'format':'plain',
                    'baseResultVersionId':None,'baseSelectionRevision':0,'importToken':None},[version(record)])
                assert saved['outcome']=='applied'
                preview=card.get_by_label('正文预览');expect(preview).to_contain_text('正文拖动验证');settle(page)
                editor=card.get_by_role('textbox',name='正文编辑')
                page.mouse.click(1250,850);before=client.snapshot(pid)
                preview.click(position={'x':30,'y':22});expect(editor).to_have_count(0)
                assert card.evaluate('el=>el.classList.contains("is-selected")')
                assert client.snapshot(pid)==before and page.evaluate('getSelection().toString()')==''
                box=preview.bounding_box();page.mouse.move(box['x']+30,box['y']+22);page.mouse.down()
                page.mouse.move(box['x']+105,box['y']+62,steps=10);page.mouse.up();settle(page)
                moved=node(client,pid,record['id'])
                assert round(moved['presentation']['x']-record['presentation']['x'])==75
                assert round(moved['presentation']['y']-record['presentation']['y'])==40
                assert page.evaluate('getSelection().toString()')==''
                expect(editor).to_have_count(0);expect(page.get_by_role('menu',name='添加节点')).to_have_count(0)
                preview.click(position={'x':30,'y':22});expect(editor).to_have_count(0)
                canvas=page.get_by_test_id('workspace-canvas');zoom=canvas.get_attribute('data-viewport-zoom')
                preview.hover();page.mouse.wheel(0,480)
                page.wait_for_function('(zoom)=>document.querySelector(".canvas-surface").dataset.viewportZoom!==zoom',arg=zoom)
                assert preview.evaluate('el=>el.scrollTop')==0
                page.get_by_role('combobox',name='当前缩放比例',exact=True).select_option('100')
                preview.dblclick();expect(editor).to_be_focused();expect(editor).to_have_value(text)
                expect(page.get_by_role('menu',name='添加节点')).to_have_count(0)
                zoom=canvas.get_attribute('data-viewport-zoom');editor.hover();page.mouse.wheel(0,480)
                page.wait_for_function('()=>document.querySelector(".node-text-editor textarea").scrollTop>0')
                assert canvas.get_attribute('data-viewport-zoom')==zoom
                editor.press('Control+Home')
                box=editor.bounding_box();page.mouse.move(box['x']+20,box['y']+22);page.mouse.down()
                page.mouse.move(box['x']+155,box['y']+22,steps=8);page.mouse.up()
                assert editor.evaluate('el=>el.selectionEnd>el.selectionStart')
                assert node(client,pid,record['id'])==moved
                page.mouse.click(1250,850);expect(editor).to_have_count(0);settle(page)
                assert node(client,pid,record['id'])==moved and len(client.snapshot(pid)['resultVersions'])==1
                # Historical text remains selectable; selecting it does not adopt or move the canvas node.
                out=command(client,pid,'node.save_text',{'nodeId':record['id'],'text':'第二版本','format':'plain',
                    'baseResultVersionId':moved['currentResultVersionId'],'baseSelectionRevision':moved['selectionRevision'],
                    'importToken':None},[version(moved)])
                assert out['outcome']=='applied'
                expect(card.locator('.node-history-trigger')).to_have_text('2');card.locator('.node-history-trigger').click()
                old=history_item(page,1);historic=old.get_by_label('正文预览');expect(historic).to_contain_text('正文拖动验证')
                box=historic.bounding_box();page.mouse.move(box['x']+10,box['y']+12);page.mouse.down()
                page.mouse.move(box['x']+100,box['y']+12,steps=8);page.mouse.up()
                assert page.evaluate('getSelection().toString()')!=''
                assert node(client,pid,record['id'])['currentResultVersionId']==out['location']['resultVersionId']
                page.keyboard.press('Escape');page.reload();settle(page)
                assert node(client,pid,record['id'])['presentation']==moved['presentation']
                expect(card.get_by_label('正文预览')).to_have_text('第二版本')
                assert len(client.snapshot(pid)['resultVersions'])==2 and errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)


def video_with_audio(path):
    # Natural-pixel sizing keeps tiny source videos tiny; use a visible fixture
    # so pointer coordinates exercise controls inside the actual content frame.
    result=subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=teal:s=640x480:r=25:d=30',
        '-f','lavfi','-i','sine=frequency=440:sample_rate=8000:duration=30','-c:v','libx264','-threads','1',
        '-pix_fmt','yuv420p','-c:a','aac','-shortest','-movflags','+faststart',str(path)],capture_output=True,timeout=30)
    assert result.returncode==0,result.stderr


def test_video_preview_sound_survives_hover_versions_history_and_resets_on_reload(tmp_path):
    path=tmp_path/'sound.mp4';video_with_audio(path)
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                client=LocalClient();pid=client.workspace()['projectId'];record,card=create(page,client,pid,'视频','video')
                upload(page,card,str(path));expect(card.locator('video')).to_have_count(1);settle(page)
                body=card.locator('.node-card-body');video=card.locator('video');body.hover(position={'x':80,'y':70})
                page.wait_for_function('(id)=>!document.querySelector(`[data-node-id="${id}"] video`).paused',arg=record['id'])
                assert video.evaluate('el=>el.muted&&el.volume===1')
                before=client.snapshot(pid)
                volume=card.get_by_role('slider',name='音量');volume.focus();volume.press('Home');volume.press('ArrowRight')
                assert video.evaluate('el=>!el.muted&&el.volume>0&&el.volume<1')
                chosen=video.evaluate('el=>el.volume')
                page.mouse.move(1550,900);assert video.evaluate('el=>el.paused')
                body.hover(position={'x':80,'y':70})
                page.wait_for_function('(id)=>!document.querySelector(`[data-node-id="${id}"] video`).paused',arg=record['id'])
                assert video.evaluate('(el,chosen)=>!el.muted&&el.volume===chosen',chosen)
                card.get_by_role('button',name='静音',exact=True).click();page.mouse.move(1550,900);body.hover(position={'x':80,'y':70})
                assert video.evaluate('(el,chosen)=>el.muted&&el.volume===chosen',chosen)
                card.get_by_role('button',name='取消静音',exact=True).click()
                assert video.evaluate('(el,chosen)=>!el.muted&&el.volume===chosen',chosen)
                assert client.snapshot(pid)==before
                upload(page,card,str(path));expect(card.locator('.node-history-trigger')).to_have_text('2');settle(page)
                assert video.evaluate('(el,chosen)=>!el.muted&&el.volume===chosen',chosen)
                card.locator('.node-history-trigger').click();old=history_item(page,1)
                expect(old.locator('video')).to_have_count(1);old.locator('.history-thumbnail').hover()
                assert old.locator('video').evaluate('(el,chosen)=>!el.muted&&el.volume===chosen',chosen)
                old.get_by_role('button',name='静音',exact=True).click();old.locator('.history-info').click()
                expect(old).to_have_attribute('data-current','true');settle(page);page.keyboard.press('Escape')
                body.hover(position={'x':80,'y':70});assert video.evaluate('(el,chosen)=>el.muted&&el.volume===chosen',chosen)
                card.get_by_role('button',name='取消静音',exact=True).click()
                other,other_card=create(page,client,pid,'视频','video');upload(page,other_card,str(path))
                expect(other_card.locator('video')).to_have_count(1);settle(page)
                other_card.locator('.node-card-body').hover(position={'x':70,'y':60})
                assert other_card.locator('video').evaluate('el=>el.muted&&el.volume===1')
                page.reload();settle(page);expect(video).to_have_count(1)
                assert video.evaluate('el=>el.muted&&el.volume===1')
                assert len([r for r in client.snapshot(pid)['resultVersions'] if r['nodeId']==record['id']])==2 and errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_audible_autoplay_warning_is_specific_deduplicated_and_cleared_after_manual_play(tmp_path):
    path=tmp_path/'sound.mp4';video_with_audio(path)
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                page.evaluate('''()=>{
                  const original=HTMLMediaElement.prototype.play;
                  window.previewRejections=0;window.previewError=null;
                  HTMLMediaElement.prototype.play=function(){
                    if(this.tagName==='VIDEO'&&!this.muted&&window.previewError){
                      window.previewRejections++;return Promise.reject(new DOMException('test policy',window.previewError));
                    }
                    return original.call(this);
                  };
                }''')
                client=LocalClient();pid=client.workspace()['projectId'];record,card=create(page,client,pid,'视频','video')
                upload(page,card,str(path));expect(card.locator('video')).to_have_count(1);settle(page)
                body=card.locator('.node-card-body');video=card.locator('video');body.hover(position={'x':80,'y':70})
                card.get_by_role('button',name='取消静音',exact=True).click();page.mouse.move(1550,900)
                before=client.snapshot(pid);page.evaluate('window.previewError="NotAllowedError"');body.hover(position={'x':80,'y':70})
                message='浏览器阻止了有声预览，请点击节点内的播放按钮继续。'
                notice=page.get_by_role('alert').filter(has_text=message);expect(notice).to_be_visible()
                expect(card.get_by_role('button',name='播放',exact=True)).to_be_visible()
                assert video.evaluate('el=>el.paused&&!el.muted&&el.volume===1')
                notice_id=notice.locator('xpath=ancestor::div[contains(@class,"notification-slot")]').get_attribute('data-notification-id')
                for _ in range(2):page.mouse.move(1550,900);body.hover(position={'x':80,'y':70})
                expect(notice).to_have_count(1)
                assert notice.locator('xpath=ancestor::div[contains(@class,"notification-slot")]').get_attribute('data-notification-id')==notice_id
                expect(notice).to_have_count(0,timeout=6000)
                rejected=page.evaluate('window.previewRejections');page.mouse.move(1550,900);body.hover(position={'x':80,'y':70})
                page.wait_for_function('(count)=>window.previewRejections>count',arg=rejected)
                expect(notice).to_have_count(0)
                page.evaluate('window.previewError=null');card.get_by_role('button',name='播放',exact=True).click()
                page.wait_for_function('(id)=>!document.querySelector(`[data-node-id="${id}"] video`).paused',arg=record['id'])
                page.mouse.move(1550,900);page.evaluate('window.previewError="NotAllowedError"');body.hover(position={'x':80,'y':70})
                expect(notice).to_be_visible()
                page.evaluate('window.previewError=null');card.get_by_role('button',name='播放',exact=True).click()
                expect(notice).to_have_count(0)
                for name in ['AbortError','NotSupportedError']:
                    page.mouse.move(1550,900);page.evaluate('(name)=>window.previewError=name',name);rejected=page.evaluate('window.previewRejections')
                    body.hover(position={'x':80,'y':70});page.wait_for_function('(count)=>window.previewRejections>count',arg=rejected)
                    expect(notice).to_have_count(0)
                assert client.snapshot(pid)==before and errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_text_draft_import_outside_save_and_direct_history():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                client=LocalClient();pid=client.workspace()['projectId'];record,card=create(page,client,pid,'文本','text')
                expect(card.locator('.node-history-trigger')).to_have_count(0)
                card.locator('.node-card-body').dblclick();editor=card.get_by_role('textbox',name='正文编辑')
                expect(editor).to_be_focused();editor.fill('第一版\n正文')
                assert client.snapshot(pid)['resultVersions']==[]
                editor.press('Escape');expect(editor).to_have_count(0)
                assert len(client.snapshot(pid)['resultVersions'])==1
                card.locator('.node-card-body').dblclick();expect(editor).to_have_value('第一版\n正文')
                editor.dispatch_event('keydown',{'key':'Enter','isComposing':True,'bubbles':True})
                assert len(client.snapshot(pid)['resultVersions'])==1
                page.mouse.click(1250,820);expect(editor).to_have_count(0);settle(page)
                expect(card.get_by_label('正文预览')).to_contain_text('第一版')
                state=client.snapshot(pid);assert len(state['resultVersions'])==1
                card.locator('.node-card-body').dblclick();editor.press('Control+Enter');expect(editor).to_have_count(0)
                assert len(client.snapshot(pid)['resultVersions'])==1
                upload(page,card,{'name':'正文.md','mimeType':'text/plain','buffer':b'\xef\xbb\xbf# imported\r\n'},text=True)
                expect(editor).to_have_value('# imported\n');assert len(client.snapshot(pid)['resultVersions'])==1
                editor.press('Control+Enter');expect(editor).to_have_count(0);settle(page)
                expect(card.get_by_role('button',name='历史版本，共 2 个')).to_be_visible()
                state=client.snapshot(pid);selected=node(client,pid,record['id'])['currentResultVersionId']
                asset_id=next(r['asset']['assetId'] for r in state['resultVersions'] if r['id']==selected)
                assert next(a for a in state['assets'] if a['id']==asset_id)['metadata']['format']=='markdown'
                card.get_by_role('button',name='历史版本，共 2 个').click()
                dialog=page.get_by_role('dialog',name='节点历史版本');expect(dialog).to_be_visible()
                expect(dialog.get_by_role('button',name='使用此版本')).to_have_count(0)
                old=history_item(page,1);expect(old).to_have_attribute('aria-disabled','false')
                old.locator('.history-info').click();expect(old).to_have_attribute('data-current','true');settle(page)
                expect(dialog).to_be_visible();expect(card.get_by_label('正文预览')).to_contain_text('第一版')
                assert len(client.snapshot(pid)['resultVersions'])==2
                page.keyboard.press('Escape');expect(dialog).to_have_count(0)
                page.reload();settle(page);expect(card.get_by_label('正文预览')).to_contain_text('第一版')
                # A click on project UI saves the draft and leaves the menu usable.
                card.locator('.node-card-body').dblclick();editor.fill('切换前保存')
                page.get_by_role('button',name='画布菜单',exact=True).click()
                expect(page.get_by_role('menu',name='画布操作')).to_be_visible();expect(editor).to_have_count(0);settle(page)
                page.get_by_test_id('create-project').click();settle(page)
                assert client.workspace()['projectId']!=pid and len(client.snapshot(pid)['resultVersions'])==3
                assert errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_empty_text_save_preview_history_and_missing_file(tmp_path):
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                client=LocalClient();pid=client.workspace()['projectId'];record,card=create(page,client,pid,'文本','text')
                editor=card.get_by_role('textbox',name='正文编辑')
                card.locator('.node-card-body').dblclick();expect(editor).to_have_value('')
                page.mouse.click(1250,820);expect(editor).to_have_count(0);settle(page)
                state=client.snapshot(pid)
                assert state['assets']==state['resultVersions']==state['adoptionRecords']==[]
                assert node(client,pid,record['id'])==record
                card.locator('.node-card-body').dblclick();editor.fill('清空前的正文');editor.press('Control+Enter')
                expect(editor).to_have_count(0);settle(page)
                card.locator('.node-card-body').dblclick();editor.fill('');editor.press('Control+Enter')
                expect(editor).to_have_count(0);settle(page)
                expect(card.get_by_label('正文预览')).to_have_text('空文本')
                state=client.snapshot(pid);assert len(state['resultVersions'])==2
                empty=next(r for r in state['resultVersions'] if r['sequence']==2)
                card.locator('.node-card-body').dblclick();expect(editor).to_have_value('');editor.press('Control+Enter')
                expect(editor).to_have_count(0);settle(page)
                assert len(client.snapshot(pid)['resultVersions'])==2
                card.locator('.node-history-trigger').click()
                old,cleared=history_item(page,1),history_item(page,2)
                expect(cleared.get_by_label('正文预览')).to_have_text('空文本')
                expect(cleared).to_have_attribute('aria-disabled','false')
                old.locator('.history-info').click();expect(old).to_have_attribute('data-current','true');settle(page)
                expect(card.get_by_label('正文预览')).to_have_text('清空前的正文')
                cleared.locator('.history-info').click();expect(cleared).to_have_attribute('data-current','true');settle(page)
                expect(card.get_by_label('正文预览')).to_have_text('空文本')
                assert len(client.snapshot(pid)['resultVersions'])==2
                page.reload();settle(page);expect(card.get_by_label('正文预览')).to_have_text('空文本')
                # A real missing zero-byte file must still fail verification, despite its metadata.
                physical=tmp_path/'projects'/pid/'assets'/empty['asset']['assetId']
                assert physical.stat().st_size==0;physical.unlink()
                page.reload();settle(page);expect(card.get_by_text('素材暂时无法预览')).to_be_visible()
                card.locator('.node-history-trigger').click();expect(cleared).to_have_attribute('aria-disabled','true')
                expect(cleared.get_by_text('文件不可用')).to_be_visible()
                expect(old).to_have_attribute('aria-disabled','false')
                assert errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_media_upload_versions_hover_playback_and_drag(tmp_path):
    video=tmp_path/'movie.mp4'
    result=subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=teal:s=640x480:r=25:d=12','-c:v','libx264','-threads','1','-pix_fmt','yuv420p','-movflags','+faststart',str(video)],capture_output=True,timeout=30)
    assert result.returncode==0,result.stderr
    audio=tmp_path/'sound.wav'
    with wave.open(str(audio),'wb') as f:f.setparams((1,2,48000,0,'NONE','not compressed'));f.writeframes(b'\0\0'*(48000*12))
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                client=LocalClient();pid=client.workspace()['projectId']
                image,icard=create(page,client,pid,'图片','image')
                upload(page,icard,{'name':'横屏.png','mimeType':'image/png','buffer':png(1600,900)})
                expect(icard.locator('img')).to_be_visible();settle(page)
                assert node(client,pid,image['id'])['binding']['role']=='material'
                assert node(client,pid,image['id'])['presentation']['width']>500
                upload(page,icard,{'name':'竖屏.png','mimeType':'image/png','buffer':png(900,1600)})
                expect(icard.locator('.node-history-trigger')).to_have_text('2');settle(page)
                assert node(client,pid,image['id'])['presentation']['height']>500
                v,vcard=create(page,client,pid,'视频','video');upload(page,vcard,str(video));expect(vcard.locator('video')).to_have_count(1);settle(page)
                a,acard=create(page,client,pid,'音频','audio');upload(page,acard,str(audio));expect(acard.locator('audio')).to_have_count(1);settle(page)
                v2,vcard2=create(page,client,pid,'视频','video');upload(page,vcard2,str(video));expect(vcard2.locator('video')).to_have_count(1);settle(page)
                state=client.snapshot(pid)
                points={image['id']:(-800,200),v['id']:(180,220),a['id']:(650,220),v2['id']:(1070,220)}
                assert command(client,pid,'canvas.layout',{'nodes':[{'nodeId':n['id'],'x':points[n['id']][0],'y':points[n['id']][1]} for n in state['nodes']],'groups':[]},[version(n) for n in state['nodes']])['outcome']=='applied'
                page.wait_for_function('(id)=>Math.abs(document.querySelector(`[data-node-id="${id}"]`).getBoundingClientRect().x-180)<1',arg=v['id'])
                body=vcard.locator('.node-card-body');body.hover(position={'x':100,'y':80})
                page.wait_for_function('(id)=>!document.querySelector(`[data-node-id="${id}"] video`).paused',arg=v['id'])
                vcard.locator('video').evaluate('(el)=>el.dataset.playerIdentity="same"')
                box=body.bounding_box();page.mouse.move(box['x']+100,box['y']+80);page.mouse.down();page.mouse.move(box['x']+180,box['y']+110,steps=10);page.mouse.up();settle(page)
                assert round(node(client,pid,v['id'])['presentation']['x'])==260
                assert vcard.locator('video').evaluate('el=>el.dataset.playerIdentity==="same"&&!el.paused')
                saved=node(client,pid,v['id']);seek=vcard.get_by_role('slider',name='播放进度')
                seek.focus();seek.press('Home');seek.press('ArrowRight')
                seek.hover();rect=seek.bounding_box();page.mouse.move(rect['x']+30,rect['y']+rect['height']/2);page.mouse.down()
                page.mouse.move(rect['x']+70,rect['y']+rect['height']/2,steps=5);page.mouse.up()
                vol=vcard.get_by_role('slider',name='音量');vol.focus();vol.press('Home');vol.press('ArrowRight')
                assert node(client,pid,v['id'])==saved
                vcard.get_by_role('button',name='暂停',exact=True).click();assert vcard.locator('video').evaluate('el=>el.paused')
                acard.locator('.node-card-body').hover(position={'x':100,'y':80});acard.get_by_role('button',name='播放',exact=True).click()
                page.wait_for_function('(id)=>!document.querySelector(`[data-node-id="${id}"] audio`).paused',arg=a['id'])
                box=acard.locator('.node-card-body').bounding_box();page.mouse.move(box['x']+100,box['y']+80);page.mouse.down();page.mouse.move(box['x']+125,box['y']+100,steps=5);page.mouse.up();settle(page)
                assert round(node(client,pid,a['id'])['presentation']['x'])==675
                assert acard.locator('audio').evaluate('el=>!el.paused')
                vcard2.locator('.node-card-body').hover(position={'x':80,'y':70})
                page.wait_for_function('(id)=>!document.querySelector(`[data-node-id="${id}"] video`).paused',arg=v2['id'])
                assert acard.locator('audio').evaluate('el=>el.paused')
                page.mouse.move(1550,850);assert vcard2.locator('video').evaluate('el=>el.paused')
                # A historical video uses the same controls; previewing does not adopt it.
                upload(page,vcard,str(video));expect(vcard.locator('.node-history-trigger')).to_have_text('2');settle(page)
                original=node(client,pid,v['id'])['currentResultVersionId'];vcard.locator('.node-history-trigger').click()
                old=history_item(page,1);expect(old).to_have_attribute('aria-disabled','false');old.locator('.history-thumbnail').hover()
                page.wait_for_function('()=>[...document.querySelectorAll(".history-entry video")].some(el=>!el.paused)')
                old.get_by_role('button',name='暂停',exact=True).click()
                assert node(client,pid,v['id'])['currentResultVersionId']==original
                old.locator('.history-info').click();expect(old).to_have_attribute('data-current','true');settle(page)
                assert len([r for r in client.snapshot(pid)['resultVersions'] if r['nodeId']==v['id']])==2
                output=ROOT/'.local/node-content';output.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(output/'media-history.png'))
                assert errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_text_conflict_and_unknown_save_survive_reload():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                client=LocalClient();pid=client.workspace()['projectId'];record,card=create(page,client,pid,'文本','text')
                card.locator('.node-card-body').dblclick();editor=card.get_by_role('textbox',name='正文编辑');editor.fill('本机草稿')
                out=command(client,pid,'node.save_text',{'nodeId':record['id'],'text':'来自 CLI','format':'plain','baseResultVersionId':None,'baseSelectionRevision':0,'importToken':None},[version(record)])
                assert out['outcome']=='applied'
                expect(card.get_by_role('button',name='以当前版本继续编辑')).to_be_visible();editor.press('Escape');expect(editor).to_be_visible()
                assert len(client.snapshot(pid)['resultVersions'])==1
                card.get_by_role('button',name='以当前版本继续编辑').click();editor.press('Escape');expect(editor).to_have_count(0);settle(page)
                card.locator('.node-card-body').dblclick();editor.fill('响应丢失正文');sent=[]
                def lose(route):sent.append(route.request.post_data_json);route.fetch();route.abort('failed')
                page.route('**/api/v1/commands',lose);editor.press('Escape')
                expect(page.locator('.project-sync-status')).to_have_text('结果待核对');assert len(sent)==1
                page.unroute('**/api/v1/commands',lose);page.reload()
                editor=card.get_by_role('textbox',name='正文编辑');expect(editor).to_have_value('响应丢失正文')
                page.get_by_role('button',name='核对结果',exact=True).click();expect(editor).to_have_count(0);settle(page)
                assert len(client.snapshot(pid)['resultVersions'])==3
                expect(card.get_by_label('正文预览')).to_contain_text('响应丢失正文');assert errors==[]
                card.locator('.node-history-trigger').click();old=history_item(page,1)
                expect(old).to_have_attribute('aria-disabled','false');current=history_item(page,3)
                expect(current).to_have_attribute('data-current','true')
                page.route('**/api/v1/commands',lose);old.locator('.history-info').click()
                expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
                expect(current).to_have_attribute('data-current','true');expect(old).to_have_attribute('data-current','false')
                page.unroute('**/api/v1/commands',lose);page.get_by_role('button',name='核对结果',exact=True).click()
                settle(page);expect(page.get_by_role('dialog',name='节点历史版本')).to_have_count(0)
                card.locator('.node-history-trigger').click()
                expect(old).to_have_attribute('data-current','true');settle(page)
                assert len(client.snapshot(pid)['resultVersions'])==3 and len(sent)==2
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_audio_waveform_real_preview_seek_drag_history_and_failure(tmp_path):
    def audio(path,reverse=False):
        with wave.open(str(path),'wb') as output:
            output.setparams((1,2,8000,0,'NONE','not compressed'))
            output.writeframes(b''.join(struct.pack('<h',int(32767*(.7 if (i<32000 if reverse else i>=32000) else .12)*
                math.sin(math.tau*440*i/8000))) for i in range(64000)))
    first,second=tmp_path/'first.wav',tmp_path/'second.wav';audio(first);audio(second,True)
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                client=LocalClient();pid=client.workspace()['projectId'];record,card=create(page,client,pid,'音频','audio')
                upload(page,card,str(first));settle(page)
                waveform=card.get_by_role('img',name='音频波形');expect(waveform).to_be_visible()
                assert card.locator('audio').evaluate('el=>el.paused')
                assert waveform.locator('canvas').evaluate('el=>[...el.getContext("2d").getImageData(0,0,el.width,el.height).data].some(v=>v>0)')
                card.locator('.node-card-body').hover()
                seek=card.get_by_role('slider',name='播放进度');seek.hover();box=seek.bounding_box()
                seek.click(position={'x':box['width']*.65,'y':box['height']-2})
                page.wait_for_function('(id)=>{const n=document.querySelector(`[data-node-id="${id}"]`),a=n.querySelector("audio");return a.currentTime>4&&Math.abs(Number(n.querySelector(".audio-waveform").dataset.progress)-a.currentTime/a.duration)<.01}',arg=record['id'])
                cursor=waveform.locator('.waveform-cursor').bounding_box();area=waveform.bounding_box()
                progress=float(waveform.get_attribute('data-progress'))
                assert abs(cursor['x']+cursor['width']/2-area['x']-area['width']*progress)<2
                before=node(client,pid,record['id']);position=card.locator('audio').evaluate('el=>el.currentTime')
                card.get_by_role('button',name='播放',exact=True).click()
                page.wait_for_function('({id,time})=>document.querySelector(`[data-node-id="${id}"] audio`).currentTime>time+.1',arg={'id':record['id'],'time':position})
                card.locator('audio').evaluate('el=>el.dataset.playerIdentity="same"')
                box=waveform.bounding_box();page.mouse.move(box['x']+80,box['y']+box['height']/2);page.mouse.down()
                page.mouse.move(box['x']+100,box['y']+box['height']/2+15,steps=6);page.mouse.up();settle(page)
                after=node(client,pid,record['id']);assert round(after['presentation']['x']-before['presentation']['x'])==20
                assert card.locator('audio').evaluate('el=>el.dataset.playerIdentity==="same"&&!el.paused')
                card.get_by_role('button',name='暂停',exact=True).click()
                output=ROOT/'.local/node-content';output.mkdir(parents=True,exist_ok=True);card.screenshot(path=str(output/'audio-waveform.png'))
                upload(page,card,str(second));expect(card.locator('.node-history-trigger')).to_have_text('2');settle(page)
                expect(card.get_by_role('img',name='音频波形')).to_be_visible()
                assert float(card.locator('.audio-waveform').get_attribute('data-progress'))==0
                card.locator('.node-history-trigger').click();old=history_item(page,1)
                expect(old.get_by_role('img',name='音频波形')).to_be_visible();expect(old).to_have_attribute('aria-disabled','false')
                old.locator('.history-info').click();expect(old).to_have_attribute('data-current','true');settle(page)
                assert len(client.snapshot(pid)['resultVersions'])==2
                page.keyboard.press('Escape')
                # Only the derived preview fails; real audio and history adoption remain available.
                page.route('**/assets/*/waveform',lambda route:route.fulfill(status=503,body='{}',content_type='application/json'))
                page.reload();settle(page);expect(card.get_by_role('img',name='波形暂不可用')).to_be_visible()
                card.locator('.node-card-body').hover();card.get_by_role('button',name='播放',exact=True).click()
                page.wait_for_function('(id)=>!document.querySelector(`[data-node-id="${id}"] audio`).paused',arg=record['id'])
                card.locator('.node-history-trigger').click();other=history_item(page,2)
                expect(other.get_by_role('img',name='波形暂不可用')).to_be_visible();expect(other).to_have_attribute('aria-disabled','false')
                other.locator('.history-info').click();expect(other).to_have_attribute('data-current','true');settle(page)
                expect(page.get_by_text('文件不可用',exact=True)).to_have_count(0)
                assert len(client.snapshot(pid)['resultVersions'])==2 and errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_text_editor_reads_full_body_beyond_readonly_preview_limit():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);client=LocalClient();pid=client.workspace()['projectId']
                record,card=create(page,client,pid,'文本','text');body='前文\n'*20000+'完整正文结尾'
                saved=command(client,pid,'node.save_text',{'nodeId':record['id'],'text':body,'format':'plain','baseResultVersionId':None,
                    'baseSelectionRevision':0,'importToken':None},[version(record)]);assert saved['outcome']=='applied'
                expect(card.get_by_label('正文预览')).not_to_contain_text('完整正文结尾')
                card.locator('.node-card-body').dblclick();editor=card.get_by_role('textbox',name='正文编辑')
                expect(editor).to_have_value(body);editor.press('Control+Enter');expect(editor).to_have_count(0);settle(page)
                assert len(client.snapshot(pid)['resultVersions'])==1
                card.locator('.node-card-body').dblclick();expect(editor).to_be_editable()
                editor.press('Control+End');page.keyboard.insert_text('重新连接前保存')
                assert editor.input_value().endswith('重新连接前保存')
                page.get_by_role('button',name='设置',exact=True).click()
                page.get_by_role('menuitem',name='重新连接',exact=True).click()
                expect(editor).to_have_count(0);expect(card.get_by_label('正文预览')).to_be_visible();settle(page)
                assert len(client.snapshot(pid)['resultVersions'])==2
            finally:browser.close()
    finally:host.stop(timeout=20)
