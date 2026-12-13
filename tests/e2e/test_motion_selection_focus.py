"""Selection positioning and editor-only focus over both shared host compositions."""
from copy import deepcopy
from io import BytesIO
from threading import Event
import json
import wave

from playwright.sync_api import expect

from .test_assistant_selection_preview import app, desktop_agent_web, harmony_agent_web
from .test_motion_editor import setup, open_editor, work, count
from .test_node_content import settle, png
from .test_node_toolbar import imported
from .test_timeline_editor import read, edit
from tests.support.motion_acceptance import command, save_motion, query, node, version
from packages.backend.tests.test_motion import sample
from tests.integration.test_task_closure import eventually
from .test_agent_web import sse

TICKS=35280000


def focus_scene():
    bundle=sample();bundle['scene'].update(width=320,height=180)
    red=bundle['scene']['layers'][0]
    red.update(id='red',label='被遮挡图层',parentId='group',start=3*TICKS,sourceIn=0,sourceOut=2*TICKS,sourceDuration=8*TICKS)
    group=deepcopy(red);group.update(id='group',label='带源裁剪编组',parentId=None,width=200,height=120,start=TICKS,sourceIn=2*TICKS,sourceOut=7*TICKS)
    group['pose']=dict(x=10,y=10,scale=1,rotation=0)
    cover=deepcopy(red);cover.update(id='cover',label='上层遮挡',parentId=None,start=0,sourceOut=8*TICKS)
    cover['pose']=dict(x=30,y=30,scale=1,rotation=0)
    bundle['scene']['layers']=[group,red,cover]
    bundle['source']='''export default function motion(api) {
      api.background("#000000"); api.rect("red",0,0,100,60,0,"#ff0000");
      api.rect("cover",0,0,100,60,0,"#0000ff");
      api.tween("group","opacity",0.5,0.5,0,240,"linear");
    }'''
    return bundle


def pixel(canvas):return canvas.evaluate("e=>Array.from(e.getContext('2d').getImageData(50,50,1,1).data)")


def test_layer_selection_seeks_effective_start_and_focus_does_not_change_playback_or_history(app):
    h=app;page=h['page'];nid=setup(h);bundle=focus_scene();save_motion(h['client'],h['pid'],nid,bundle)
    page.reload();settle(page);editor=open_editor(h,nid);canvas=editor.get_by_label('动效画面',exact=True)
    progress=editor.get_by_role('slider',name='动效播放进度',exact=True)
    expect(editor.get_by_role('button',name='播放动效',exact=True)).to_be_enabled(timeout=15000)
    versions=count(h,nid);before=work(h,nid)['working']
    name=editor.get_by_role('button',name='选择图层 被遮挡图层',exact=True)
    name.click();expect(progress).to_have_value('60');expect(canvas).to_have_attribute('data-motion-focus','red')
    eventually(lambda:pixel(canvas),lambda p:126<=p[0]<=129 and p[1]==0 and 126<=p[2]<=129)
    # The focused subtree still inherits the group's half opacity and translation.
    assert pixel(canvas)==[128,0,127,255]
    stage=editor.locator('.motion-editor-stage');box=stage.bounding_box()
    page.mouse.click(box['x']+box['width']*50/320,box['y']+box['height']*50/180)
    expect(name).to_have_attribute('aria-pressed','true');expect(progress).to_have_value('60')
    editor.get_by_role('button',name='播放动效',exact=True).click()
    expect(canvas).not_to_have_attribute('data-motion-focus','red')
    eventually(lambda:pixel(canvas),lambda p:p==[0,0,255,255])
    editor.get_by_role('button',name='暂停动效',exact=True).click();assert pixel(canvas)==[0,0,255,255]
    # Space/Enter select tracks, rather than triggering the editor playback shortcut.
    name.focus();name.press('Space');expect(progress).to_have_value('60');expect(canvas).to_have_attribute('data-motion-focus','red')
    editor.get_by_role('button',name='选择图层 带源裁剪编组',exact=True).click();expect(progress).to_have_value('30')
    progress.fill('90');eventually(lambda:pixel(canvas),lambda p:p==[128,0,127,255])
    editor.get_by_role('button',name='返回生成面板',exact=True).click();eventually(lambda:pixel(canvas),lambda p:p==[0,0,255,255])
    bar=editor.get_by_role('button',name='被遮挡图层 · 图层时间条',exact=True)
    bar.click(position=dict(x=20,y=20));expect(progress).to_have_value('60');expect(canvas).to_have_attribute('data-motion-focus','red')
    progress.fill('120');bar.focus();bar.press('Enter');expect(progress).to_have_value('60')
    assert work(h,nid)['bundle']==bundle and work(h,nid)['working']==before and count(h,nid)==versions
    editor.get_by_role('button',name='关闭动效编辑器',exact=True).click();expect(editor).to_have_count(0,timeout=15000)
    assert count(h,nid)==versions and not h['errors'],h['errors']


def test_timeline_clip_selection_seeks_all_kinds_and_drag_does_not_reseek(app):
    h=app;page=h['page'];c=h['client'];pid=h['pid'];page.set_viewport_size(dict(width=1600,height=1000))
    source=setup(h);image=imported(c,pid,'image',png(320,180),'image.png',50,100)
    raw=BytesIO()
    with wave.open(raw,'wb') as out:out.setnchannels(1);out.setsampwidth(2);out.setframerate(48000);out.writeframes(b'\0\0'*48000)
    audio=imported(c,pid,'audio',raw.getvalue(),'audio.wav',50,400)
    text=command(c,pid,'node.create',dict(kind='text',position=dict(x=50,y=700)))['location']['nodeId']
    command(c,pid,'node.save_text',dict(nodeId=text,text='定位字幕',format='plain',baseResultVersionId=None,baseSelectionRevision=0,importToken=None),[version(node(c,pid,text))])
    tid=command(c,pid,'timeline.create',dict(position=dict(x=600,y=450)))['location']['nodeId']
    for src in [image,image,source,audio,text]:edit(c,pid,tid,dict(key='add',sourceNodeId=src))
    data=read(c,pid,tid);doc=data['document']['data'];motion=doc['motionTrack']['clips'][0];sound=doc['audioTracks'][0]['clips'][0];cue=data['subtitle']['data']['cues'][0]
    edit(c,pid,tid,dict(key='move',clipId=motion['id'],start=TICKS));edit(c,pid,tid,dict(key='move',clipId=sound['id'],start=2*TICKS+735));edit(c,pid,tid,dict(key='move',clipId=cue['id'],start=4*TICKS))
    page.reload();settle(page);page.get_by_role('button',name='适应视图',exact=True).click()
    page.get_by_test_id('canvas-node-'+tid).get_by_role('button',name='进入时间线编辑器',exact=True).click();editor=page.get_by_role('dialog',name='时间线编辑器',exact=True)
    before=read(c,pid,tid);playhead=editor.locator('.timeline-playhead');progress=editor.get_by_role('slider',name='时间线播放进度',exact=True)
    for identity,start in [(doc['visualTrack']['clips'][1]['id'],3*TICKS),(motion['id'],TICKS),(sound['id'],2*TICKS+735),(cue['id'],4*TICKS)]:
        bar=editor.locator(f'[data-clip-id="{identity}"]');bar.click(position=dict(x=20,y=20))
        # The existing shared playhead displays frame boundaries, including audio sample starts.
        eventually(lambda:playhead.evaluate('e=>parseFloat(e.style.left)'),lambda x:abs(x-(180+round(start/(TICKS/30))/30*50))<.00001)
        bar.focus();bar.press('Enter');expect(bar).to_have_attribute('aria-pressed','true')
    assert read(c,pid,tid)['document']==before['document']
    bar=editor.locator(f'[data-clip-id="{motion["id"]}"]');bar.click(position=dict(x=20,y=20));progress.fill(str(5*TICKS))
    editor.get_by_role('button',name='自动吸附',exact=True).click()
    box=bar.bounding_box();x=box['x']+30;y=box['y']+20
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+50,y,steps=8)
    expect(progress).to_have_value(str(5*TICKS));assert read(c,pid,tid)['document']['revision']==before['document']['revision']
    page.mouse.up();eventually(lambda:read(c,pid,tid),lambda q:q['document']['data']['motionTrack']['clips'][0]['start']==2*TICKS)
    expect(progress).to_have_value(str(5*TICKS));assert not h['errors'],h['errors']


def test_motion_generation_shows_existing_sheen_and_retains_formal_preview(app):
    h=app;page=h['page'];c=h['client'];pid=h['pid'];release=Event();entered=Event()
    if 'runtime' in h:
        from packages.backend.tests.test_motion_stage4_frames import desktop
        h['runtime'].jobs.output_consumer.motion_generation.frames=desktop(h['runtime'])
    def respond(_):
        from tests.support.motion_samples import sample as generated_scene
        from packages.backend.tests.motion_author_fixtures import author
        entered.set();release.wait(30);return sse(json.dumps(author(generated_scene('brand')),ensure_ascii=False))
    h['state']['respond']=respond
    nid=setup(h);initial=node(c,pid,nid)['currentResultVersionId']
    from .test_generation_panel import open_panel
    panel,prompt=open_panel(page,nid);prompt.fill('保留现有分镜并生成下一版')
    try:
        panel.get_by_role('button',name='生成',exact=True).click()
        eventually(entered.is_set,bool)
        activity=page.get_by_test_id('generation-activity-'+nid);expect(activity).to_have_class('node-generation-overlay is-moving')
        expect(activity.locator('.node-generation-sheen')).to_have_css('animation-name','node-generation-sweep')
        assert node(c,pid,nid)['currentResultVersionId']==initial
        page.emulate_media(reduced_motion='reduce');expect(activity.locator('.node-generation-sheen')).to_have_css('animation-name','none')
        job=next(j for j in c.snapshot(pid)['jobs'] if j['targetNodeId']==nid and j['status']=='running')
        release.set();completed=eventually(lambda:query(c,pid,'job.get',jobId=job['id'])['task']['job'],lambda j:j['status'] in {'succeeded','failed','interrupted','cancelled'},timeout=60)
        assert completed['status']=='succeeded',completed['error']
        expect(activity).to_have_count(0);assert node(c,pid,nid)['currentResultVersionId']!=initial
        assert len(h['requests'])==1 and not h['errors'],h['errors']
    finally:release.set()
