"""Seven UI improvements exercised against real timeline commands and media playback."""
from playwright.sync_api import expect,sync_playwright
from ..integration.test_task_closure import TaskHost,eventually
from .test_node_content import opened,command,node,version,png
from .test_node_toolbar import imported
from .test_timeline_editor import read,edit
from .test_canvas_references import create

TICKS=35280000

def text_source(c,pid):
    nid=create(c,pid,'text',40,700)
    assert command(c,pid,'node.save_text',{'nodeId':nid,'text':'尾部字幕','format':'plain','baseResultVersionId':None,'baseSelectionRevision':0,'importToken':None},[version(node(c,pid,nid))])['outcome']=='applied'
    return nid


def test_all_tracks_expand_and_history_does_not_cover_keyboard_add(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId']
        image=imported(c,pid,'image',png(160,90),'source.png',40,350)
        text=text_source(c,pid)
        nid=command(c,pid,'timeline.create',{'position':{'x':500,'y':300}},[])['location']['nodeId']
        for sid in [image,text]:edit(c,pid,nid,{'key':'add','sourceNodeId':sid})
        for _ in range(2):edit(c,pid,nid,{'key':'track.add'})
        for _ in range(2):
            receipt=command(c,pid,'timeline.render',{'delivery':'video_node','nodeId':nid},read(c,pid,nid)['expectedVersions'])
            assert receipt['outcome']=='accepted',receipt
            eventually(lambda:c.snapshot(pid)['jobs'],lambda jobs:next(j for j in jobs if j['id']==receipt['jobIds'][0])['status']=='succeeded',timeout=40)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                card=page.get_by_test_id('canvas-node-'+nid);overview=card.get_by_test_id('timeline-overview')
                expect(overview.locator('.timeline-overview-row')).to_have_count(4)
                dimensions=overview.evaluate('''el=>{const rows=el.querySelector('.timeline-overview-rows');return {height:el.getBoundingClientRect().height,inner:el.clientHeight,scroll:el.scrollHeight,rowsInner:rows.clientHeight,rowsScroll:rows.scrollHeight,overflow:getComputedStyle(rows).overflowY,lastBottom:rows.lastElementChild.getBoundingClientRect().bottom,bottom:el.getBoundingClientRect().bottom}}''')
                assert dimensions['inner']==dimensions['scroll'] and dimensions['rowsInner']==dimensions['rowsScroll'],dimensions
                assert dimensions['overflow']=='visible' and dimensions['lastBottom']<dimensions['bottom']
                assert node(c,pid,nid)['presentation']['height']==246
                origin=card.locator('.node-card-body').bounding_box()
                edit(c,pid,nid,{'key':'track.add'});expect(overview.locator('.timeline-overview-row')).to_have_count(5)
                grown=card.locator('.node-card-body').bounding_box();port=card.locator('.node-port--in').bounding_box()
                assert abs(grown['y']-origin['y'])<1 and grown['height']>origin['height']
                assert abs(port['y']+port['height']/2-grown['y']-grown['height']/2)<1
                edit(c,pid,nid,{'key':'undo'});expect(overview.locator('.timeline-overview-row')).to_have_count(4)
                expect(overview.locator('header,.timeline-black-tail')).to_have_count(0)
                history=overview.locator('.timeline-overview-actions .node-history-trigger');expect(history).to_have_text('2');expect(card.locator('.node-card-heading .node-history-trigger')).to_have_count(0)
                plus=card.get_by_role('button',name='添加时间线节点',exact=True);a=plus.bounding_box();b=history.bounding_box();assert abs(a['y']-b['y'])<1 and abs(a['height']-b['height'])<1 and a['x']+a['width']<b['x'];assert a['width']>b['width']*4;assert b['y']+b['height']<overview.locator('.timeline-overview-ruler').bounding_box()['y']
                plus.click();picker=page.get_by_role('dialog',name='选择时间线素材');expect(picker).to_be_visible()
                expect(page.get_by_role('dialog',name='时间线编辑器')).to_have_count(0)
                for _ in range(4):page.keyboard.press('ArrowRight')
                expect(picker.get_by_role('button',name='文本',exact=True)).to_have_attribute('aria-pressed','true')
                expect(picker.get_by_role('option').first).to_be_enabled(timeout=15000);page.keyboard.press('Enter');expect(picker).to_have_count(0)
                eventually(lambda:read(c,pid,nid),lambda q:len(q['subtitle']['data']['cues'])==2)
                overview.locator('.timeline-overview-actions').dblclick(position={'x':a['width']+4,'y':a['height']/2});expect(page.get_by_role('dialog',name='时间线编辑器')).to_have_count(0)
                history.click();expect(page.get_by_role('dialog',name='节点历史版本')).to_be_visible();page.get_by_role('button',name='关闭历史版本').click()
                assert errors==[]
            finally:browser.close()
    finally:host.stop()


def test_scaled_overlay_keeps_player_position_plan_and_real_black_subtitle_tail(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];image=imported(c,pid,'image',png(160,90),'source.png',40,350)
        text=text_source(c,pid)
        nid=command(c,pid,'timeline.create',{'position':{'x':600,'y':650}},[])['location']['nodeId']
        edit(c,pid,nid,{'key':'add','sourceNodeId':image});q=edit(c,pid,nid,{'key':'add','sourceNodeId':text})
        edit(c,pid,nid,{'key':'subtitle.time','clipId':q['subtitle']['data']['cues'][0]['id'],'start':3*TICKS,'end':6*TICKS})
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];queries=[];page.on('pageerror',lambda e:errors.append(str(e)))
                page.on('request',lambda req:queries.append(req.post_data_json.get('query')) if req.url.endswith('/api/v1/query') and req.method=='POST' else None)
                page.get_by_role('combobox',name='当前缩放比例').select_option('100')
                card=page.get_by_test_id('canvas-node-'+nid);card.locator('.timeline-overview-ruler').click();preview=page.get_by_role('region',name='时间线 1 · 时间线预览');expect(preview.get_by_test_id('timeline-player')).to_be_visible(timeout=15000)
                preview.hover();pause=preview.get_by_role('button',name='暂停时间线');expect(pause).to_be_visible();pause.click()
                progress=preview.get_by_role('slider',name='时间线播放进度');progress.fill(str(5*TICKS))
                expect(preview.locator('.timeline-caption')).to_have_text('尾部字幕');expect(preview.locator('.timeline-screen>img,.timeline-screen>video')).to_have_count(0)
                assert preview.locator('.timeline-screen').evaluate("el=>getComputedStyle(el).backgroundColor")=='rgb(0, 0, 0)'
                expect(preview.locator('.playback-time')).to_have_text('0:05 / 0:06')
                player=preview.get_by_test_id('timeline-player');player.evaluate("el=>el.dataset.instanceToken='retained'")
                count=queries.count('timeline.plan');full=preview.bounding_box();before=read(c,pid,nid)
                preview.hover();page.get_by_role('combobox',name='当前缩放比例').select_option('50')
                expect(preview).to_have_attribute('data-canvas-zoom','0.5')
                half=preview.bounding_box();assert abs(full['width']-half['width']*2)<2,(full,half)
                expect(player).to_have_attribute('data-instance-token','retained');expect(progress).to_have_value(str(5*TICKS))
                assert queries.count('timeline.plan')==count and read(c,pid,nid)==before
                # Layout changes update actual preview bounds without touching playback or documents.
                page.get_by_role('button',name='与 AI 对话',exact=True).evaluate('el=>el.click()')
                expect(page.locator('.assistant-panel.is-open')).to_be_visible();page.wait_for_timeout(350)
                bounds=preview.bounding_box();assistant=page.locator('.assistant-panel').bounding_box()
                assert bounds['x']+bounds['width']<=assistant['x']-15
                expect(player).to_have_attribute('data-instance-token','retained');expect(progress).to_have_value(str(5*TICKS))
                assert queries.count('timeline.plan')==count
                page.get_by_role('button',name='关闭AI 助手',exact=True).evaluate('el=>el.click()');page.wait_for_timeout(350)
                half=preview.bounding_box()
                preview.hover();expect(preview.get_by_role('button',name='播放时间线',exact=True)).to_be_visible()
                bar=preview.locator('.playback-progress');assert abs(bar.bounding_box()['y']+bar.bounding_box()['height']-(half['y']+half['height']))<1
                assert progress.evaluate("el=>getComputedStyle(el).backgroundSize")=='100% 3px'
                expect(page.get_by_role('button',name='全屏预览时间线')).to_have_count(0)
                # Open the real editor and retain its separate control row and editable tracks.
                card.get_by_role('button',name='进入时间线编辑器',exact=True).click();editor=page.get_by_role('dialog',name='时间线编辑器');expect(editor).to_be_visible()
                expect(editor.locator('.timeline-player-controls')).to_be_visible();expect(editor.locator('.node-playback')).to_have_count(0)
                expect(editor.get_by_role('button',name='全屏预览时间线')).to_have_count(0)
                editor.get_by_role('slider',name='时间线播放进度').fill(str(5*TICKS));expect(editor.locator('.timeline-caption')).to_have_text('尾部字幕')
                assert page.evaluate('document.fullscreenElement===null') and errors==[]
                editor.get_by_role('button',name='关闭时间线编辑器').click();expect(editor).to_have_count(0)
            finally:browser.close()
    finally:host.stop()


def test_empty_audio_only_and_subtitle_only_have_independent_add_area(tmp_path):
    from io import BytesIO
    import wave
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];text=text_source(c,pid)
        sound=BytesIO()
        with wave.open(sound,'wb') as w:w.setparams((1,2,48000,0,'NONE','not compressed'));w.writeframes(b'\0\0'*96000)
        audio=imported(c,pid,'audio',sound.getvalue(),'voice.wav',40,350)
        rows=[]
        for y,sid in [(200,None),(420,audio),(640,text)]:
            nid=command(c,pid,'timeline.create',{'position':{'x':500,'y':y}},[])['location']['nodeId']
            if sid:edit(c,pid,nid,{'key':'add','sourceNodeId':sid})
            rows.append(nid)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser)
                for i,nid in enumerate(rows):
                    card=page.get_by_test_id('canvas-node-'+nid);overview=card.get_by_test_id('timeline-overview')
                    expect(overview.locator('.timeline-overview-row.is-visual')).to_have_count(0)
                    expect(overview.locator('.timeline-overview-row')).to_have_count(0 if i==0 else 1)
                    assert node(c,pid,nid)['presentation']['height']==150
                    plus=card.get_by_role('button',name='添加时间线节点',exact=True);expect(plus).to_have_text('添加节点内容到时间线');expect(overview.locator('.timeline-add')).to_have_count(1);expect(overview.locator('.node-history-trigger')).to_have_count(0)
                    expect(overview.get_by_text('添加节点开始编排',exact=True)).to_have_count(0)
                    assert plus.bounding_box()['width']>overview.bounding_box()['width']*.9
                    ruler=overview.locator('.timeline-overview-ruler').bounding_box();rowsBox=overview.locator('.timeline-overview-rows').bounding_box();assert abs(ruler['width']-rowsBox['width'])<1
                    plus.click()
                    expect(page.get_by_role('dialog',name='选择时间线素材')).to_be_visible()
                    expect(page.get_by_role('dialog',name='时间线编辑器')).to_have_count(0)
                    page.keyboard.press('Escape');expect(page.get_by_role('dialog',name='选择时间线素材')).to_have_count(0)
            finally:browser.close()
    finally:host.stop()
