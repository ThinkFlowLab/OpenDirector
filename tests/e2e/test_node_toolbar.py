"""Single-node tools, formal downloads and real content flows with isolated providers."""
from io import BytesIO
import os
from pathlib import Path
import subprocess
import wave

from playwright.sync_api import expect,sync_playwright

from ..integration.test_task_closure import TaskHost,query,envelope,eventually
from ..integration.test_image_generation_transport import configure,target as image_target
from ..integration.test_text_generation_transport import submission
from .test_canvas_references import create
from .test_generation_panel import open_panel,configuration
from .test_node_content import command,node,opened,png,settle,upload,version,history_item
from .test_asset_deletion import delete


def toolbar(page,nid):
    card=page.get_by_test_id('canvas-node-'+nid)
    if page.locator('.react-flow__node.selected').count()>1:page.mouse.click(140,900)
    card.locator('.node-card-heading').click(position={'x':12,'y':10})
    tools=page.get_by_role('toolbar',name='节点工具栏',exact=True)
    expect(tools).to_have_count(1)
    expect(tools).to_have_attribute('data-toolbar-node',nid);expect(tools).to_be_visible()
    return tools


def imported(client,pid,kind,raw,name,x,y):
    nid=create(client,pid,kind,x,y);receipt=client.upload(pid,kind,BytesIO(raw))
    result=command(client,pid,'node.import_file',{'nodeId':nid,'importToken':receipt['importToken'],'name':name,
        'incomingPolicy':'reject','impactFingerprint':None},[version(node(client,pid,nid))])
    assert result['outcome']=='applied',result
    return nid


def download(page,tools,tmp_path,name):
    with page.expect_download() as event:tools.get_by_role('button',name='下载当前版本',exact=True).click()
    out=tmp_path/name;event.value.save_as(out)
    return out.read_bytes()


def test_four_kind_downloads_current_history_lock_dirty_text_missing_and_deleted(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId']
        movie=tmp_path/'clip.mp4'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=teal:s=32x24:r=1:d=1',
            '-c:v','libx264','-threads','1','-pix_fmt','yuv420p',str(movie)],check=True,capture_output=True,timeout=15)
        sound=BytesIO()
        with wave.open(sound,'wb') as out:
            out.setparams((1,2,16000,0,'NONE','not compressed'));out.writeframes(b'\0\0'*16000)
        bodies={'image':png(32,32),'video':movie.read_bytes(),'audio':sound.getvalue()}
        ids={kind:imported(client,pid,kind,raw,kind+('.png' if kind=='image' else '.mp4' if kind=='video' else '.wav'),
                          400 if kind!='video' else 1000,200 if kind!='audio' else 650) for kind,raw in bodies.items()}
        text=create(client,pid,'text',1000,650)
        assert command(client,pid,'node.save_text',{'nodeId':text,'text':'正式正文','format':'plain',
            'baseResultVersionId':None,'baseSelectionRevision':0,'importToken':None},[version(node(client,pid,text))])['outcome']=='applied'
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                expect(page.get_by_role('toolbar',name='节点工具栏')).to_have_count(0)
                for kind,nid in ids.items():
                    tools=toolbar(page,nid)
                    labels=tools.get_by_role('button').all_text_contents()
                    assert labels==({'image':['裁剪旋转翻转'],'video':['裁剪','取帧'],'audio':['裁剪']}[kind]+['替换','下载'])
                    expect(tools.get_by_role('separator')).to_have_count(1)
                    for button in tools.locator('.node-toolbar-editing button').all():expect(button).to_be_enabled()
                    before=client.snapshot(pid)
                    assert download(page,tools,tmp_path,kind+'-download')==bodies[kind]
                    assert client.snapshot(pid)==before
                # Replacement stays real, then history selection changes the downloaded file.
                tools=toolbar(page,ids['image']);card=page.get_by_test_id('canvas-node-'+ids['image'])
                replacement=png(48,24)
                upload(page,card,{'name':'replacement.png','mimeType':'image/png','buffer':replacement})
                expect(card.locator('.node-history-trigger')).to_have_text('2');settle(page)
                assert download(page,tools,tmp_path,'replacement-download')==replacement
                card.locator('.node-history-trigger').click();history_item(page,1).locator('.history-info').click();settle(page)
                expect(history_item(page,1)).to_have_attribute('data-current','true');page.keyboard.press('Escape')
                assert download(page,tools,tmp_path,'old-image-download')==bodies['image']
                current=node(client,pid,ids['image'])
                command(client,pid,'node.set_lock',{'nodeId':current['id'],'locked':True},[version(current)])
                expect(tools.get_by_role('button',name='替换素材')).to_be_disabled()
                expect(tools.get_by_role('button',name='下载当前版本')).to_be_enabled()
                assert download(page,tools,tmp_path,'locked-image-download')==bodies['image']
                # Download does not implicitly save or export the text editor's dirty body.
                tools=toolbar(page,text);tcard=page.get_by_test_id('canvas-node-'+text)
                expect(page.get_by_role('dialog',name='节点生成配置')).to_have_attribute('aria-busy','false')
                tcard.locator('.node-content').dblclick(position={'x':25,'y':25});editor=tcard.get_by_role('textbox',name='正文编辑')
                expect(editor).to_be_visible();editor.fill('未保存的正文')
                before=client.snapshot(pid)
                assert download(page,tools,tmp_path,'text-download').decode()=='正式正文'
                expect(editor).to_have_value('未保存的正文');assert client.snapshot(pid)==before
                editor.press('Escape');expect(editor).to_have_count(0);settle(page)
                # Deleted references retain a disabled action; missing bytes report through the canvas notice.
                tools=toolbar(page,ids['audio']);asset=next(a for a in client.snapshot(pid)['assets'] if a['kind']=='audio')
                path=Path(os.environ['OPENDIRECTOR_PROJECTS_DIR'])/pid/'assets'/asset['id'];raw=path.read_bytes();path.unlink()
                tools.get_by_role('button',name='下载当前版本').click()
                expect(page.locator('.notification-message').filter(has_text='原始文件已缺失')).to_be_visible()
                path.write_bytes(raw)
                assert delete(client,pid,[asset['id']])['outcome']=='applied'
                expect(tools.get_by_role('button',name='下载当前版本')).to_be_disabled()
                assert not client.snapshot(pid)['jobs'] and not (host.directory/'requests.jsonl').exists() and errors==[]
            finally:browser.close()
    finally:host.stop()


def test_single_selection_layout_zoom_group_drag_assistant_and_placeholder_safety(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId']
        # Media nodes now use intrinsic dimensions at 0.4 scale. Keep a 320px
        # header for this layout/drag scenario instead of a 12.8px thumbnail.
        image=imported(client,pid,'image',png(800,800),'image.png',650,500)
        other=create(client,pid,'video',1100,500)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                card=page.get_by_test_id('canvas-node-'+image);card.hover()
                expect(page.get_by_role('toolbar',name='节点工具栏')).to_have_count(0)
                tools=toolbar(page,image)
                assert card.locator('.node-upload-trigger').count()==0
                assert card.locator('.node-card-heading').bounding_box()['width']>290
                before=client.snapshot(pid)
                zoom=page.get_by_role('combobox',name='当前缩放比例',exact=True)
                for percentage in ['10','25','50','100','200','400','100']:
                    zoom.select_option(percentage);expect(tools).to_have_attribute('data-canvas-zoom',str(int(percentage)/100).removesuffix('.0'))
                    box=tools.bounding_box();heading=card.locator('.node-card-heading').bounding_box();body=card.locator('.node-card-body').bounding_box()
                    assert abs(box['x']+box['width']/2-body['x']-body['width']/2)<1
                    assert box['y']+box['height']<=heading['y']+.01
                assert client.snapshot(pid)==before
                # Multiple selection hides all tools; returning to one node restores the right set.
                page.get_by_test_id('canvas-node-'+other).locator('.node-card-heading').click(modifiers=['Shift'])
                expect(page.get_by_role('toolbar',name='节点工具栏')).to_have_count(0)
                tools=toolbar(page,other);assert tools.get_by_role('button').all_text_contents()==['上传']
                expect(page.get_by_role('dialog',name='节点生成配置')).to_be_visible()
                tools=toolbar(page,image);expect(page.get_by_role('dialog',name='节点生成配置')).to_have_count(0)
                # Group membership and dragging do not change centering or saved media.
                records=[node(client,pid,nid) for nid in [image,other]]
                grouped=command(client,pid,'group.create',{'title':'工具栏分组','parentGroupId':None,
                    'position':{'x':600,'y':410},'nodeIds':[image,other]},[version(n) for n in records])
                assert grouped['outcome']=='applied';settle(page)
                group_id=next(c['id'] for c in grouped['changes'] if c['objectType']=='group')
                group=page.get_by_test_id('canvas-group-'+group_id);group.locator('.group-heading').click()
                expect(page.get_by_role('toolbar',name='节点工具栏')).to_have_count(0)
                tools=toolbar(page,image);heading=card.locator('.node-card-heading');box=heading.bounding_box()
                page.mouse.move(box['x']+100,box['y']+10);page.mouse.down();page.mouse.move(box['x']+140,box['y']+30,steps=8);page.mouse.up();settle(page)
                body=card.locator('.node-card-body').bounding_box();box=tools.bounding_box()
                assert abs(box['x']+box['width']/2-body['x']-body['width']/2)<1
                assert abs(box['y']+box['height']-heading.bounding_box()['y']+8)<1
                page.get_by_role('button',name='与 AI 对话',exact=True).click()
                expect(tools).to_be_visible();assistant=page.locator('.assistant-panel.is-open')
                expect(assistant).to_be_visible()
                page.wait_for_function('()=>{const a=document.querySelector(".assistant-panel.is-open");return Math.abs(a.getBoundingClientRect().left-a.offsetLeft-a.offsetParent.getBoundingClientRect().left)<1&&Number(getComputedStyle(a).opacity)>.99}')
                assert tools.evaluate('(el)=>getComputedStyle(el).clipPath')!='none'
                page.screenshot(path=str(tmp_path/'node-toolbar-assistant.png'))
                page.mouse.click(140,900);expect(page.get_by_role('toolbar',name='节点工具栏')).to_have_count(0)
                assert errors==[]
            finally:browser.close()
    finally:host.stop()


def test_generated_image_download_keeps_generation_draft_and_has_no_replacement(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];model=configure(client)
        nid=image_target(client,pid,model)
        receipt=client.submit(submission(client,pid,nid));jid=receipt['jobIds'][0]
        eventually(lambda:query(client,pid,'job.get',jobId=jid),lambda d:d['task']['job']['status']=='succeeded')
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);tools=toolbar(page,nid)
                assert tools.get_by_role('button').all_text_contents()==['裁剪旋转翻转','下载']
                expect(tools.get_by_role('button',name='替换素材')).to_have_count(0)
                panel,prompt=open_panel(page,nid);prompt.fill('尚未保存的生成提示词')
                before=client.snapshot(pid)
                assert download(page,tools,tmp_path,'generated.png').startswith(b'\x89PNG')
                expect(panel).to_have_attribute('data-status','dirty');expect(prompt).to_have_text('尚未保存的生成提示词')
                assert client.snapshot(pid)==before and len((host.directory/'requests.jsonl').read_text().splitlines())==1
                prompt.press('Escape');expect(panel).to_have_count(0);settle(page)
                assert configuration(client,pid,nid)['spec']['promptParts']==[{'type':'text','text':'尚未保存的生成提示词'}]
                page.reload();settle(page);tools=toolbar(page,nid)
                assert tools.get_by_role('button').all_text_contents()==['裁剪旋转翻转','下载']
            finally:browser.close()
    finally:host.stop()
