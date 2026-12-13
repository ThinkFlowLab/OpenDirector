"""Actual shared timeline UI and motion source contracts on both host compositions."""
from playwright.sync_api import expect
from .test_assistant_selection_preview import app, desktop_agent_web, harmony_agent_web
from .test_motion_editor import setup
from .test_node_content import settle
from .test_timeline_editor import read, edit
from tests.support.motion_acceptance import command
from tests.integration.test_task_closure import eventually


def prepare(h):
    source = setup(h)
    nid = command(h['client'], h['pid'], 'timeline.create', {'title': '动效时间线验收', 'position': {'x': 60, 'y': 470}})['location']['nodeId']
    edit(h['client'], h['pid'], nid, {'key': 'add', 'sourceNodeId': source})
    h['page'].reload(); settle(h['page'])
    return source, nid


def test_motion_track_inspector_gestures_capacity_and_fixed_source(app, tmp_path):
    h=app; page=h['page']; c=h['client']; pid=h['pid']; page.set_viewport_size({'width':1600,'height':1000})
    source,nid=prepare(h)
    overview=page.get_by_test_id('canvas-node-'+nid)
    expect(overview.get_by_label('动效轨',exact=True)).to_be_visible()
    overview.get_by_role('button',name='进入时间线编辑器',exact=True).click()
    editor=page.get_by_role('dialog',name='时间线编辑器',exact=True)
    lane=editor.locator('.timeline-edit-track.is-motion')
    expect(lane).to_have_count(1); expect(lane.locator('.timeline-track-name button')).to_have_count(0)
    clip=lane.locator('[data-clip-id]').first; clip.click()
    expect(editor.get_by_role('button',name='返回素材区',exact=True)).to_be_visible()
    expect(editor.get_by_label('片段预览',exact=True)).to_have_attribute('data-ready','true',timeout=15000)
    player=editor.get_by_test_id('timeline-player'); player.evaluate('el=>el.dataset.retained="same"')
    clock=editor.get_by_role('slider',name='时间线播放进度',exact=True)
    assert float(clock.input_value())==0
    x=editor.get_by_role('spinbutton',name='动效 X',exact=True); x.fill('42.5'); x.press('Tab')
    eventually(lambda:read(c,pid,nid),lambda q:q['document']['data']['motionTrack']['clips'][0]['transform']['x']==42.5)
    source_out=editor.get_by_role('spinbutton',name='动效源出点',exact=True);source_out.fill('9')
    editor.get_by_role('button',name='返回素材区',exact=True).click()
    expect(source_out).to_have_attribute('aria-invalid','true')
    source_out.fill('7'); source_out.press('Tab')
    eventually(lambda:read(c,pid,nid),lambda q:q['document']['data']['motionTrack']['clips'][0]['sourceOut']==7*35280000)
    editor.get_by_role('button',name='返回素材区',exact=True).click()
    expect(player).to_have_attribute('data-retained','same')
    editor.get_by_role('button',name='画布节点',exact=True).click();editor.get_by_role('button',name='动效',exact=True).click()
    expect(editor.locator(f'.timeline-source-card[data-source-id="{source}"]')).to_be_visible()
    panel=editor.get_by_label('时间线轨道编辑',exact=True);height=panel.bounding_box()['height']
    for count in range(1,4):
        editor.get_by_role('button',name='添加音轨',exact=True).click()
        eventually(lambda:read(c,pid,nid),lambda q:len(q['document']['data']['audioTracks'])==count)
    assert abs(panel.bounding_box()['height']-height)<1
    expect(editor.locator('.timeline-edit-track')).to_have_count(5)
    assert height==366
    # The left crop is a continuous source-in/start gesture, then one transaction.
    clip.click();before=read(c,pid,nid);box=clip.bounding_box()
    page.mouse.move(box['x']+3,box['y']+box['height']/2);page.mouse.down();page.mouse.move(box['x']+53,box['y']+box['height']/2,steps=8)
    assert read(c,pid,nid)['document']['revision']==before['document']['revision']
    assert clip.bounding_box()['x']>box['x']+20
    page.mouse.up()
    eventually(lambda:read(c,pid,nid),lambda q:q['document']['data']['motionTrack']['clips'][0]['start']==35280000)
    page.set_viewport_size({'width':1100,'height':520})
    scroll=editor.locator('.timeline-track-scroll');expect(scroll).to_be_visible()
    page.wait_for_function('el=>el.scrollHeight>el.clientHeight',arg=scroll.element_handle())
    ruler=editor.locator('.timeline-time-ruler');y=ruler.bounding_box()['y'];scroll.evaluate('el=>el.scrollTop=el.scrollHeight')
    assert abs(ruler.bounding_box()['y']-y)<2
    page.screenshot(path=str(tmp_path/'timeline-motion-small.png'))
    assert not h['errors'],h['errors']


def preview_scene():
    from packages.backend.tests.test_motion import sample
    bundle=sample();bundle['scene'].update(width=320,height=180)
    layer=bundle['scene']['layers'][0];layer.update(start=0,sourceIn=0,sourceOut=8*35280000,sourceDuration=8*35280000)
    layer['pose'].update(x=0,y=0)
    bundle['source']='export default function motion(api) { api.background("transparent"); api.rect("card",0,0,100,60,0,"#ff0000"); api.tween("card","offsetX",0,80,0,240,"linear"); api.tween("card","opacity",0.5,0.5,0,240,"linear"); }'
    return bundle


def test_motion_alpha_sync_across_picture_cut_nonzero_source_and_gap(app,tmp_path):
    from io import BytesIO
    from PIL import Image
    from .test_node_toolbar import imported
    from tests.support.motion_acceptance import save_motion
    h=app;page=h['page'];c=h['client'];pid=h['pid'];page.set_viewport_size({'width':1600,'height':1000})
    source=setup(h,content=False);save_motion(c,pid,source,preview_scene())
    nid=command(c,pid,'timeline.create',{'position':{'x':60,'y':470}})['location']['nodeId']
    for color in ('#0000ff','#00ff00'):
        stream=BytesIO();Image.new('RGB',(320,180),color).save(stream,format='PNG')
        image=imported(c,pid,'image',stream.getvalue(),color[1:]+'.png',20,20)
        edit(c,pid,nid,{'key':'add','sourceNodeId':image})
    edit(c,pid,nid,{'key':'add','sourceNodeId':source})
    row=read(c,pid,nid)['document']['data']['motionTrack']['clips'][0]
    edit(c,pid,nid,{'key':'trim','clipId':row['id'],'sourceIn':2*35280000,'sourceOut':6*35280000,'start':35280000})
    edit(c,pid,nid,{'key':'transform','clipId':row['id'],'transform':{'x':16.5,'y':8.5,'scale':.5}})
    page.reload();settle(page);page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click()
    editor=page.get_by_role('dialog',name='时间线编辑器',exact=True);player=editor.get_by_test_id('timeline-player');screen=player.locator('.timeline-screen')
    slider=editor.get_by_role('slider',name='时间线播放进度',exact=True);overlay=player.locator('.timeline-motion-frame').first
    for second,frame in [(1,60),(3,120),(4,150)]:
        slider.fill(str(second*35280000));expect(overlay).to_have_attribute('data-motion-frame',str(frame),timeout=15000)
        assert overlay.evaluate('el=>getComputedStyle(el).visibility')=='visible'
        assert player.get_attribute('data-buffering')=='false'
        image=Image.open(BytesIO(screen.screenshot())).convert('RGB')
        x=round(60/320*image.width);y=round(20/180*image.height);r,g,b=image.getpixel((x,y))
        assert 115<=r<=140 and ((115<=b<=140 and g<10) if second<3 else (115<=g<=140 and b<10)),(second,(r,g,b))
    slider.fill(str(5*35280000))
    page.wait_for_function('el=>{const motion=el.querySelector(".timeline-motion-frame");return !motion||getComputedStyle(motion).visibility==="hidden"}',arg=player.element_handle())
    # Forward playback uses the same main clock; source time does not restart at a cut.
    slider.fill(str(35280000));editor.get_by_role('button',name='播放时间线',exact=True).click()
    page.wait_for_function('el=>Number(el.dataset.motionFrame)>60',arg=overlay.element_handle())
    editor.get_by_role('button',name='暂停时间线',exact=True).click();n=overlay.get_attribute('data-motion-frame');page.wait_for_timeout(150);expect(overlay).to_have_attribute('data-motion-frame',n)
    page.screenshot(path=str(tmp_path/'timeline-motion-alpha.png'));assert not h['errors'],h['errors']


def test_motion_empty_picker_and_timeline_download_creates_no_formal_result(app,tmp_path):
    from pathlib import Path
    h=app;page=h['page'];c=h['client'];pid=h['pid'];page.set_viewport_size({'width':1600,'height':1000})
    source,nid=prepare(h)
    row=read(c,pid,nid)['document']['data']['motionTrack']['clips'][0]
    edit(c,pid,nid,{'key':'remove','clipId':row['id']})
    page.reload();settle(page);card=page.get_by_test_id('canvas-node-'+nid)
    expect(card.get_by_label('动效轨',exact=True)).to_have_count(0)
    card.get_by_role('button',name='添加时间线节点',exact=True).click()
    picker=page.get_by_role('dialog',name='选择时间线素材',exact=True)
    picker.get_by_role('button',name='动效',exact=True).click()
    choice=picker.get_by_role('option').filter(has_text='编辑验收动效');expect(choice).to_be_enabled(timeout=15000);choice.click()
    expect(picker).to_have_count(0);expect(card.get_by_label('动效轨',exact=True)).to_be_visible()
    # Linux Harmony uses the actual browser frame adapter at the existing platform seam.
    if 'runtime' in h:
        from opendirector_backend.infrastructure.motion_frames import DesktopMotionFrames
        from opendirector_backend.modules.timeline.execution import TimelineExecution
        r=h['runtime'];port=DesktopMotionFrames(r.assets);port.font=r.motion_frames.font;port.configure(Path(__file__).resolve().parents[2]/'apps/web/dist')
        r.commands.definitions['timeline.render'].handler.__self__.motion_frames=port
        r.jobs.executors._profiles['local.timeline']=TimelineExecution(r.projects,r.assets,r.processes,r.video_frames,motion_frames=port).profile()
    before=c.snapshot(pid);card.get_by_role('button',name='进入时间线编辑器',exact=True).click()
    editor=page.get_by_role('dialog',name='时间线编辑器',exact=True)
    with page.expect_download(timeout=90000) as downloaded:
        editor.get_by_role('button',name='下载',exact=True).click()
    downloaded.value.save_as(tmp_path/'timeline-motion.mp4');assert (tmp_path/'timeline-motion.mp4').stat().st_size>1000
    state=c.snapshot(pid);jobs=[j for j in state['jobs'] if j['kind']=='timeline_render']
    assert len(jobs)==1 and jobs[0]['status']=='succeeded' and not jobs[0]['outputs'] and jobs[0]['delivery']['file']
    assert len(state['nodes'])==len(before['nodes']) and len(state['assets'])==len(before['assets'])
    assert not any(j['kind']=='motion_render' for j in state['jobs']) and not h['errors'],h['errors']
