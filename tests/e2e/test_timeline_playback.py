"""Real decoded frames, buffering and reusable split clips; fixtures never use user projects."""
import asyncio
import subprocess
import pytest
import wave
from io import BytesIO
from playwright.async_api import async_playwright,expect
from opendirector_connection.discovery import discover,request_json
from ..integration.test_task_closure import TaskHost
from .test_timeline_editor import edit,read
from .test_node_content import png,command
from .test_node_toolbar import imported
TICKS=35280000


def fixture(c,pid,tmp_path,distinct_image=False):
    movie=tmp_path/'source.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=teal:s=160x90:r=24:d=3',
        '-f','lavfi','-i','sine=frequency=440:duration=3','-c:v','libx264','-threads','1','-pix_fmt','yuv420p',
        '-c:a','aac','-movflags','+faststart',str(movie)],check=True,capture_output=True,timeout=20)
    image=imported(c,pid,'image',png(160,90),'image.png',30,50)
    video=imported(c,pid,'video',movie.read_bytes(),'source.mp4',250,50)
    nid=command(c,pid,'timeline.create',{'position':{'x':650,'y':450}},[])['location']['nodeId']
    edit(c,pid,nid,{'key':'add','sourceNodeId':image});clip=read(c,pid,nid)['document']['data']['visualTrack']['clips'][0]['id']
    edit(c,pid,nid,{'key':'duration','clipId':clip,'duration':TICKS//2})
    q=edit(c,pid,nid,{'key':'add','sourceNodeId':video});clip=q['document']['data']['visualTrack']['clips'][1]['id']
    edit(c,pid,nid,{'key':'trim','clipId':clip,'sourceIn':TICKS//2,'sourceOut':5*TICKS//2})
    edit(c,pid,nid,{'key':'split','clipId':clip,'position':3*TICKS//2})
    final_image=imported(c,pid,'image',png(320,180),'second.png',450,50) if distinct_image else image
    edit(c,pid,nid,{'key':'add','sourceNodeId':final_image})
    aid=read(c,pid,nid)['document']['data']['visualTrack']['clips'][1]['asset']['assetId']
    return nid,aid


async def opened(browser):
    page=await browser.new_page(viewport={'width':1600,'height':1000})
    await page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url'])
    await expect(page.locator('.project-sync-status')).to_have_text('已同步')
    choice=page.get_by_role('region',name='选择创作起点',exact=True)
    if await choice.count():await choice.get_by_role('button',name='从画布开始').click()
    return page


def test_slow_video_buffers_clock_decodes_both_split_clips_and_reuses_player(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid,aid=fixture(c,pid,tmp_path);before=c.snapshot(pid)
        async def scenario():
            async with async_playwright() as pw:
                b=await pw.chromium.launch(channel='chromium',chromium_sandbox=True)
                try:
                    page=await opened(b);release=asyncio.Event();requested=asyncio.Event();errors=[]
                    page.on('pageerror',lambda e:errors.append(str(e)))
                    async def delayed(route):
                        requested.set();await release.wait();await route.continue_()
                    await page.route(f'**/assets/{aid}/content*',delayed)
                    await page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click()
                    e=page.get_by_role('dialog',name='时间线编辑器');progress=e.get_by_role('slider',name='时间线播放进度')
                    await expect(e.get_by_role('button',name='播放时间线',exact=True)).to_be_enabled()
                    await asyncio.wait_for(requested.wait(),10)
                    await e.get_by_role('button',name='播放时间线',exact=True).click()
                    await page.wait_for_function('()=>document.querySelector(".timeline-player").dataset.buffering==="true"&&+document.querySelector("[aria-label=时间线播放进度]").value>=17640000')
                    held=int(await progress.input_value());await page.wait_for_timeout(700)
                    assert int(await progress.input_value())==held==TICKS//2
                    release.set()
                    await page.wait_for_function('()=>{const v=document.querySelector(".timeline-player video");return v&&v.readyState>=2&&!v.seeking&&+document.querySelector("[aria-label=时间线播放进度]").value>23000000}')
                    video=e.locator('video[data-asset-id="'+aid+'"]');await video.evaluate("v=>v.dataset.retained='same-player'")
                    pixels=await video.evaluate('''v=>{let c=document.createElement('canvas');c.width=c.height=1;let x=c.getContext('2d');x.drawImage(v,0,0,1,1);return [...x.getImageData(0,0,1,1).data]}''')
                    assert pixels[1]>50 and pixels[2]>50,pixels
                    await page.wait_for_function('()=>+document.querySelector("[aria-label=时间线播放进度]").value>60000000')
                    await expect(video).to_have_attribute('data-retained','same-player')
                    assert await video.evaluate('v=>v.getVideoPlaybackQuality().totalVideoFrames')>10
                    assert await video.evaluate('v=>v.currentTime')>1.5
                    await e.get_by_role('button',name='暂停时间线',exact=True).click()
                    await e.get_by_role('button',name='取消时间线静音',exact=True).click()
                    await progress.fill(str(TICKS));await page.wait_for_timeout(200)
                    await e.get_by_role('button',name='播放时间线',exact=True).click()
                    await page.wait_for_function('()=>[...document.querySelectorAll(".timeline-player video")].some(v=>!v.paused&&!v.muted&&v.currentTime>.5)')
                    await e.get_by_role('button',name='暂停时间线',exact=True).click()
                    # A latest seek wins, including backwards across the same source.
                    for tick in [2*TICKS,TICKS,2*TICKS,TICKS]:await progress.fill(str(tick))
                    await page.wait_for_function('()=>{let v=document.querySelector(".timeline-player video");return v&&!v.seeking&&Math.abs(v.currentTime-1)<.02}')
                    await e.get_by_role('button',name='关闭时间线编辑器').click();assert errors==[]
                finally:
                    if "release" in locals():release.set()
                    await b.close()
        asyncio.run(scenario());assert c.snapshot(pid)==before
    finally:host.stop()


@pytest.mark.parametrize('failure',['missing','timeout'])
def test_video_load_failure_stops_clock_and_notifies_instead_of_skipping_clip(tmp_path,failure):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid,aid=fixture(c,pid,tmp_path);before=c.snapshot(pid)
        async def scenario():
            async with async_playwright() as pw:
                b=await pw.chromium.launch(channel='chromium',chromium_sandbox=True)
                try:
                    page=await opened(b);release=asyncio.Event()
                    async def blocked(route):
                        await release.wait();await route.continue_()
                    if failure=='timeout':
                        await page.clock.install();await page.route(f'**/assets/{aid}/content*',blocked)
                    else:await page.route(f'**/assets/{aid}/content*',lambda route:route.fulfill(status=404,body='missing'))
                    await page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click()
                    e=page.get_by_role('dialog',name='时间线编辑器');await expect(e.get_by_role('button',name='播放时间线',exact=True)).to_be_enabled()
                    await e.get_by_role('button',name='播放时间线',exact=True).click()
                    if failure=='timeout':
                        await page.wait_for_function('()=>document.querySelector(".timeline-player").dataset.buffering==="true"&&+document.querySelector("[aria-label=时间线播放进度]").value>=17640000')
                        await page.clock.fast_forward(31000)
                    await expect(page.get_by_text('时间线预览失败：',exact=False)).to_be_visible()
                    await expect(e.locator('.timeline-buffering')).to_have_count(0)
                    await expect(e.get_by_role('button',name='播放时间线',exact=True)).to_be_visible()
                    tick=await e.get_by_role('slider',name='时间线播放进度').input_value();await page.wait_for_timeout(300)
                    assert await e.get_by_role('slider',name='时间线播放进度').input_value()==tick
                    await e.get_by_role('button',name='关闭时间线编辑器').click()
                finally:
                    if "release" in locals():release.set()
                    await b.close()
        asyncio.run(scenario());assert c.snapshot(pid)==before
    finally:host.stop()


def test_pending_save_keeps_gestures_and_read_only_controls_responsive(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];image=imported(c,pid,'image',png(160,90),'image.png',30,50)
        nid=command(c,pid,'timeline.create',{'position':{'x':650,'y':450}},[])['location']['nodeId'];edit(c,pid,nid,{'key':'add','sourceNodeId':image})
        before=read(c,pid,nid)
        async def scenario():
            async with async_playwright() as pw:
                b=await pw.chromium.launch(channel='chromium',chromium_sandbox=True)
                try:
                    page=await opened(b);release=asyncio.Event();requested=asyncio.Event();errors=[];calls=[]
                    page.on('pageerror',lambda e:errors.append(str(e)))
                    async def delayed(route):
                        payload=route.request.post_data_json
                        if payload.get('command')=='timeline.edit':
                            calls.append(payload);requested.set();await release.wait()
                        await route.continue_()
                    await page.route('**/api/v1/commands',delayed)
                    await page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click()
                    e=page.get_by_role('dialog',name='时间线编辑器');clip=e.locator('.timeline-edit-clip');await expect(clip).to_have_count(1)
                    async def extend():
                        box=await clip.locator('[data-edge="right"]').bounding_box()
                        await page.mouse.move(box['x']+4,box['y']+20);await page.mouse.down();await page.mouse.move(box['x']+54,box['y']+20,steps=8);await page.mouse.up()
                    await extend();await asyncio.wait_for(requested.wait(),10)
                    await expect(e.get_by_text('正在保存',exact=True)).to_be_visible()
                    await expect(clip).to_have_css('width','200px')
                    await extend();await expect(clip).to_have_css('width','250px')
                    assert len(calls)==1
                    await e.get_by_role('slider',name='时间线视图缩放').fill('100');await expect(clip).to_have_css('width','500px')
                    await e.get_by_role('slider',name='时间线播放进度').fill(str(2*TICKS));await expect(e.get_by_role('slider',name='时间线播放进度')).to_have_value(str(2*TICKS))
                    await e.get_by_role('button',name='播放时间线',exact=True).click()
                    await page.wait_for_function('()=>+document.querySelector("[aria-label=时间线播放进度]").value>72000000')
                    await e.get_by_role('button',name='暂停时间线',exact=True).click()
                    release.set();await expect(e.get_by_text('已保存',exact=True)).to_be_visible(timeout=15000)
                    assert len(calls)==2 and errors==[]
                    assert calls[0]['operationId']!=calls[1]['operationId']
                    await e.get_by_role('button',name='关闭时间线编辑器').click()
                finally:
                    if "release" in locals():release.set()
                    await b.close()
        asyncio.run(scenario());after=read(c,pid,nid)
        assert after['document']['revision']==before['document']['revision']+2
        assert after['document']['data']['visualTrack']['clips'][0]['durationFrames']==150
    finally:host.stop()


def test_video_source_end_holds_last_frame_without_restarting(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid,aid=fixture(c,pid,tmp_path)
        # Keep one full source so its native ended event occurs at the timeline boundary.
        q=read(c,pid,nid)
        for clip in list(q['document']['data']['visualTrack']['clips']):
            if clip['kind']=='image':edit(c,pid,nid,{'key':'remove','clipId':clip['id']})
        q=read(c,pid,nid);clips=q['document']['data']['visualTrack']['clips']
        edit(c,pid,nid,{'key':'remove','clipId':clips[1]['id']})
        edit(c,pid,nid,{'key':'trim','clipId':clips[0]['id'],'sourceIn':0,'sourceOut':3*TICKS})
        before=c.snapshot(pid)
        async def scenario():
            async with async_playwright() as pw:
                b=await pw.chromium.launch(channel='chromium',chromium_sandbox=True)
                try:
                    page=await opened(b)
                    await page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click()
                    e=page.get_by_role('dialog',name='时间线编辑器');video=e.locator('video')
                    await expect(video).to_have_count(1)
                    await video.evaluate('''v=>{window.sourceFrames=[];function frame(now,m){sourceFrames.push(m.mediaTime);if(v.isConnected)v.requestVideoFrameCallback(frame)}v.requestVideoFrameCallback(frame)}''')
                    await e.get_by_role('button',name='播放时间线',exact=True).click()
                    await expect(e.get_by_role('slider',name='时间线播放进度')).to_have_value(str(3*TICKS),timeout=15000)
                    await expect(e.get_by_role('button',name='播放时间线',exact=True)).to_be_visible()
                    frames=await page.evaluate('()=>sourceFrames')
                    assert len(frames)>30 and max(frames)>2.8,frames
                    assert all(b>=a-.2 for a,b in zip(frames,frames[1:])),frames
                    await e.get_by_role('button',name='关闭时间线编辑器').click()
                finally:await b.close()
        asyncio.run(scenario());assert c.snapshot(pid)==before
    finally:host.stop()


def test_prepared_images_videos_and_sound_switch_without_loading_flashes(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid,aid=fixture(c,pid,tmp_path,distinct_image=True)
        body=BytesIO()
        with wave.open(body,'wb') as out:out.setparams((1,2,16000,0,'NONE','not compressed'));out.writeframes(b'\0\0'*32000)
        audio=imported(c,pid,'audio',body.getvalue(),'sound.wav',900,50);edit(c,pid,nid,{'key':'add','sourceNodeId':audio})
        before=c.snapshot(pid)
        async def scenario():
            async with async_playwright() as pw:
                b=await pw.chromium.launch(channel='chromium',chromium_sandbox=True)
                try:
                    page=await opened(b)
                    await page.evaluate('''()=>{window.userPlaying=false;window.preparedSounds=[];document.addEventListener('play',e=>{if(e.target.tagName==='AUDIO'&&e.target.closest('.timeline-player')&&!userPlaying)preparedSounds.push({muted:e.target.muted})},true)}''')
                    await page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click()
                    e=page.get_by_role('dialog',name='时间线编辑器');player=e.get_by_test_id('timeline-player')
                    await expect(player).to_have_attribute('data-buffering','false')
                    await e.get_by_role('button',name='取消时间线静音',exact=True).click()
                    await page.wait_for_function('''()=>{const p=document.querySelector('.timeline-player');return p.querySelectorAll('img').length===2&&[...p.querySelectorAll('img')].every(i=>i.complete&&i.naturalWidth)&&[...p.querySelectorAll('video,audio')].every(v=>v.readyState>=3&&!v.seeking)&&Math.abs(p.querySelector('video').currentTime-.5)<.02}''')
                    await page.wait_for_timeout(100)
                    await expect(player).to_have_attribute('data-buffering','false')
                    await page.wait_for_function('()=>[...document.querySelectorAll(".timeline-player video,.timeline-player audio")].every(v=>v.paused&&v.readyState>=3&&!v.seeking)')
                    await player.evaluate('''p=>{window.switchBuffers=[];window.loadingFlashes=0;window.visibleFrames=[];const video=p.querySelector('video');function frame(now,m){if(video.style.visibility==='visible')visibleFrames.push({tick:+p.querySelector('[type=range]').value,source:m.mediaTime});if(video.isConnected)video.requestVideoFrameCallback(frame)}video.requestVideoFrameCallback(frame);new MutationObserver(l=>{if(p.querySelector('.timeline-buffering'))loadingFlashes++;for(const e of l)if(e.attributeName==='data-buffering')switchBuffers.push({at:performance.now(),value:p.dataset.buffering,tick:+p.querySelector('[type=range]').value,media:[...p.querySelectorAll('video,audio')].map(v=>({tag:v.tagName,time:v.currentTime,ready:v.readyState,seeking:v.seeking,paused:v.paused}))})}).observe(p,{attributes:true,childList:true,subtree:true})}''')
                    await page.evaluate('()=>userPlaying=true')
                    await e.get_by_role('button',name='播放时间线',exact=True).click()
                    await expect(e.get_by_role('slider',name='时间线播放进度')).to_have_value(str(11*TICKS//2),timeout=15000)
                    # Native A/V clocks may make a short initial correction; it must not flash loading or create a long hold.
                    events=await page.evaluate('()=>switchBuffers');holds=[]
                    for i,event in enumerate(events):
                        if event['value']=='true':
                            end=next((v for v in events[i+1:] if v['value']=='false'),None)
                            assert end is not None,events
                            holds.append(end['at']-event['at'])
                    assert max(holds,default=0)<100,events
                    assert await page.evaluate('()=>loadingFlashes')==0
                    frames=await page.evaluate('()=>visibleFrames')
                    assert all(sum(start<=f['tick']/TICKS<end for f in frames)>=12 for start,end in [(.5,1.5),(1.5,2.5)]),frames
                    assert await page.evaluate('()=>preparedSounds.length>0&&preparedSounds.every(v=>v.muted)')
                    await expect(e.locator('.timeline-buffering')).to_have_count(0)
                    assert await player.locator('img').count()<=2 and await player.locator('video').count()<=2
                    await e.get_by_role('button',name='关闭时间线编辑器').click()
                finally:await b.close()
        asyncio.run(scenario());assert c.snapshot(pid)==before
    finally:host.stop()
