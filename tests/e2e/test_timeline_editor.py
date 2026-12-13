from playwright.sync_api import expect,sync_playwright
from ..integration.test_task_closure import TaskHost,eventually
from .test_node_content import opened,command,png
from .test_node_toolbar import imported

def read(c,pid,nid):return c.query({'contractVersion':1,'projectId':pid,'query':'timeline.get','payload':{'nodeId':nid}})
def edit(c,pid,nid,op):
    base=read(c,pid,nid);versions=base['expectedVersions']
    if op['key']=='add':
        n=next(n for n in c.snapshot(pid)['nodes'] if n['id']==op['sourceNodeId']);versions=[*versions,{'objectType':'node','id':n['id'],'revision':n['revision']}]
    result=command(c,pid,'timeline.edit',{'nodeId':nid,'operation':op},versions)
    assert result['outcome']=='applied',result
    return read(c,pid,nid)

def test_editor_layout_shared_playhead_selection_zoom_assistant_and_restore(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];image=imported(c,pid,'image',png(640,360),'source.png',80,350)
        made=command(c,pid,'timeline.create',{'position':{'x':600,'y':500}},[]);nid=made['location']['nodeId']
        edit(c,pid,nid,{'key':'add','sourceNodeId':image});edit(c,pid,nid,{'key':'add','sourceNodeId':image});edit(c,pid,nid,{'key':'track.add'})
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                transform=page.locator('.react-flow__viewport').get_attribute('style')
                page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click()
                e=page.get_by_role('dialog',name='时间线编辑器');expect(e).to_be_visible()
                canvas=page.get_by_test_id('workspace-canvas')
                expect(canvas).to_have_attribute('data-suspended','true');expect(canvas).to_have_attribute('data-motion-paused','true')
                assert canvas.evaluate('el=>el.inert&&getComputedStyle(el).visibility==="hidden"')
                page.wait_for_function('()=>document.getAnimations().filter(a=>a.effect?.target?.closest?.(".canvas-surface")).every(a=>a.playState!=="running")')
                page.wait_for_timeout(500)
                page.evaluate('()=>{window.idleFrames=0;window.savedRAF=window.requestAnimationFrame;window.requestAnimationFrame=f=>{idleFrames++;return savedRAF(f)}}')
                page.wait_for_timeout(400)
                assert page.evaluate('()=>idleFrames')<=3
                page.evaluate('()=>window.requestAnimationFrame=savedRAF')
                expect(e.locator('.timeline-edit-clip')).to_have_count(2)
                expect(e.get_by_role('button',name='已添加',exact=True)).to_have_attribute('aria-pressed','true')
                expect(e.locator('.timeline-source-card')).to_have_count(1)
                e.locator('.timeline-source-card').click();eventually(lambda:read(c,pid,nid),lambda q:len(q['document']['data']['visualTrack']['clips'])==3);expect(e.locator('.timeline-source-detail')).to_have_count(0)
                e.locator('.timeline-edit-clip').first.click();expect(e.locator('.timeline-edit-clip').first).to_have_attribute('aria-pressed','true')
                expect(e.get_by_role('button',name='返回素材区')).to_be_visible();e.get_by_role('button',name='返回素材区').click()
                expect(e.locator('.timeline-edit-clip').first).to_have_attribute('aria-pressed','true')
                before=read(c,pid,nid);e.get_by_role('slider',name='时间线视图缩放').fill('100')
                e.locator('.timeline-time-ruler').click(position={'x':200,'y':15})
                expect(e.get_by_role('slider',name='时间线播放进度')).to_have_value('70560000')
                assert read(c,pid,nid)==before
                old=e.bounding_box()['width'];page.get_by_role('button',name='AI 助手',exact=True).click()
                expect(page.locator('.assistant-panel.is-open')).to_be_visible()
                eventually(lambda:e.bounding_box()['width'],lambda w:w<old-300)
                assert e.bounding_box()['x']+e.bounding_box()['width']<=page.locator('.assistant-panel').bounding_box()['x']
                e.evaluate('(el)=>{el.tabIndex=-1;el.focus()}');page.keyboard.press('Escape');expect(e).to_have_count(0)
                expect(canvas).to_have_attribute('data-suspended','false');assert not canvas.evaluate('el=>el.inert')
                assert page.locator('.react-flow__viewport').get_attribute('style')==transform
                assert errors==[]
            finally:browser.close()
    finally:host.stop()


def test_editor_real_edits_gesture_once_undo_subtitle_and_failed_exit(tmp_path):
    from .test_canvas_references import create
    from .test_node_content import node,version
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];image=imported(c,pid,'image',png(640,360),'source.png',80,350)
        text=create(c,pid,'text',80,650)
        assert command(c,pid,'node.save_text',{'nodeId':text,'text':'原字幕','format':'plain','baseResultVersionId':None,'baseSelectionRevision':0,'importToken':None},[version(node(c,pid,text))])['outcome']=='applied'
        nid=command(c,pid,'timeline.create',{'position':{'x':600,'y':500}},[])['location']['nodeId']
        for source in [image,image,text]:edit(c,pid,nid,{'key':'add','sourceNodeId':source})
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click();e=page.get_by_role('dialog',name='时间线编辑器')
                expect(e.locator('.timeline-edit-clip')).to_have_count(3)
                first=read(c,pid,nid)['document']['data']['visualTrack']['clips'][0]['id'];clip=e.locator(f'[data-clip-id="{first}"]')
                clip.click();expect(e.get_by_role('button',name='分割',exact=True)).to_be_disabled()
                before=read(c,pid,nid);edge=clip.locator('[data-edge="right"]');box=edge.bounding_box();page.mouse.move(box['x']+4,box['y']+20);page.mouse.down();page.mouse.move(box['x']+54,box['y']+20,steps=8)
                assert read(c,pid,nid)['document']['revision']==before['document']['revision']
                page.mouse.up()
                q=eventually(lambda:read(c,pid,nid),lambda q:q['document']['revision']==before['document']['revision']+1)
                assert q['document']['data']['visualTrack']['clips'][0]['durationFrames']==120
                expect(e.get_by_role('button',name='撤销',exact=True)).to_be_enabled();e.get_by_role('button',name='撤销',exact=True).click()
                eventually(lambda:read(c,pid,nid),lambda q:q['document']['data']['visualTrack']['clips'][0]['durationFrames']==90)
                expect(e.get_by_role('button',name='重做',exact=True)).to_be_enabled();e.get_by_role('button',name='重做',exact=True).click()
                eventually(lambda:read(c,pid,nid),lambda q:q['document']['data']['visualTrack']['clips'][0]['durationFrames']==120)
                cue=read(c,pid,nid)['subtitle']['data']['cues'][0];e.locator(f'[data-clip-id="{cue["id"]}"]').dblclick()
                entry=e.get_by_role('textbox',name='字幕正文');expect(entry).to_be_focused();entry.fill('修改后的字幕');entry.press('Tab')
                eventually(lambda:read(c,pid,nid),lambda q:q['subtitle']['data']['cues'][0]['text']=='修改后的字幕')
                expect(e.get_by_role('button',name='添加音轨',exact=True)).to_be_enabled();e.get_by_role('button',name='添加音轨',exact=True).click()
                eventually(lambda:read(c,pid,nid),lambda q:len(q['document']['data']['audioTracks'])==1)
                # Transport loss retains the exact operation for idempotent retry and protects exit.
                def fail(route):route.abort('failed')
                page.route('**/api/v1/commands',fail)
                expect(e.get_by_role('button',name='添加音轨',exact=True)).to_be_enabled();e.get_by_role('button',name='添加音轨',exact=True).click()
                expect(e.get_by_role('button',name='重试保存')).to_be_visible(timeout=15000)
                e.get_by_role('button',name='关闭时间线编辑器').click()
                expect(page.get_by_role('alertdialog',name='时间线尚未保存')).to_be_visible();expect(e).to_be_visible()
                page.get_by_role('button',name='取消退出',exact=True).click();page.unroute('**/api/v1/commands',fail)
                e.get_by_role('button',name='重试保存').click()
                eventually(lambda:read(c,pid,nid),lambda q:len(q['document']['data']['audioTracks'])==2)
                e.get_by_role('button',name='关闭时间线编辑器').click();expect(e).to_have_count(0)
            finally:browser.close()
    finally:host.stop()


def test_cli_conflict_during_gesture_retains_local_change_without_overwrite(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];image=imported(c,pid,'image',png(640,360),'source.png',80,350)
        nid=command(c,pid,'timeline.create',{'position':{'x':600,'y':500}},[])['location']['nodeId'];edit(c,pid,nid,{'key':'add','sourceNodeId':image})
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click();e=page.get_by_role('dialog',name='时间线编辑器');expect(e.locator('.timeline-edit-clip')).to_have_count(1)
                clip=e.locator('.timeline-edit-clip');edge=clip.locator('[data-edge="right"]');box=edge.bounding_box();page.mouse.move(box['x']+4,box['y']+20);page.mouse.down();page.mouse.move(box['x']+54,box['y']+20,steps=5)
                q=edit(c,pid,nid,{'key':'track.add'});page.mouse.up()
                expect(e.get_by_role('button',name='重试保存')).to_be_visible(timeout=15000)
                assert read(c,pid,nid)['document']['revision']==q['document']['revision']
                assert read(c,pid,nid)['document']['data']['visualTrack']['clips'][0]['durationFrames']==90
                e.get_by_role('button',name='重试保存').click();page.wait_for_timeout(150)
                assert read(c,pid,nid)['document']['revision']==q['document']['revision']
                e.get_by_role('button',name='重新读取',exact=True).click();page.get_by_role('alertdialog',name='重新读取时间线').get_by_role('button',name='确认',exact=True).click()
                expect(e.get_by_role('button',name='重试保存')).to_have_count(0)
                expect(e.locator('.timeline-edit-track.is-audio')).to_have_count(1)
            finally:browser.close()
    finally:host.stop()


def test_browser_export_history_details_and_saved_reopen(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];image=imported(c,pid,'image',png(320,180),'source.png',80,350)
        nid=command(c,pid,'timeline.create',{'position':{'x':600,'y':500}},[])['location']['nodeId'];edit(c,pid,nid,{'key':'add','sourceNodeId':image})
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click();e=page.get_by_role('dialog',name='时间线编辑器')
                expect(e.get_by_role('button',name='导出视频',exact=True)).to_be_enabled();e.get_by_role('button',name='导出视频',exact=True).click()
                eventually(lambda:c.snapshot(pid),lambda s:any(j['kind']=='timeline_render' and j['status']=='succeeded' for j in s['jobs']))
                expect(e.get_by_role('button',name='导出历史',exact=True)).to_be_visible(timeout=15000)
                expect(e.locator('.timeline-editor-preview')).to_have_attribute('data-output-status','成片与当前编排一致')
                e.get_by_role('button',name='导出历史',exact=True).click();h=page.get_by_role('dialog',name='节点历史版本');expect(h).to_be_visible()
                h.get_by_role('button',name='查看版本 1 详情').click();expect(h.get_by_text('冻结编排',exact=True)).to_be_visible()
                h.get_by_role('button',name='关闭历史版本').click();expect(h).to_have_count(0)
                assert errors==[]
                e.get_by_role('button',name='关闭时间线编辑器').click();expect(e).to_have_count(0)
            finally:browser.close()
        state=c.snapshot(pid)
        from opendirector_connection.control import HostControl
        HostControl().stop(timeout=20);host.process.wait(timeout=10);c=host.start();assert c.snapshot(pid)==state
    finally:host.stop()
