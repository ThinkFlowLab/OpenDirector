"""Cached media with delayed startup and a hundred real source cuts, without user project writes."""
import asyncio
from copy import deepcopy
from uuid import uuid4
from playwright.async_api import async_playwright,expect
from ..integration.test_task_closure import TaskHost
from .test_timeline_playback import fixture,opened,TICKS
from .test_timeline_editor import read,edit
from .test_node_toolbar import imported
from .test_node_content import png


def test_cached_video_slow_start_does_not_trigger_seek_cascade_and_pause_cancels_start(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid,_=fixture(c,pid,tmp_path,distinct_image=True);before=c.snapshot(pid)
        async def scenario():
            async with async_playwright() as pw:
                b=await pw.chromium.launch(channel='chromium',chromium_sandbox=True)
                try:
                    page=await opened(b);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                    await page.evaluate('''()=>{window.userPlaying=false;window.seeks=[];window.delayedStarts=0;const play=HTMLMediaElement.prototype.play;HTMLMediaElement.prototype.play=function(){if(userPlaying&&this.tagName==='VIDEO'&&this.closest('.timeline-player')&&!this.dataset.startDelayed){this.dataset.startDelayed='yes';delayedStarts++;return new Promise((resolve,reject)=>setTimeout(()=>play.call(this).then(resolve,reject),240))}return play.call(this)};const time=Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype,'currentTime');Object.defineProperty(HTMLMediaElement.prototype,'currentTime',{...time,set:function(value){if(userPlaying&&this.tagName==='VIDEO'&&this.style.visibility==='visible')seeks.push({time:value,tick:+document.querySelector('[aria-label=时间线播放进度]').value});time.set.call(this,value)}})}''')
                    await page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click();e=page.get_by_role('dialog',name='时间线编辑器');player=e.get_by_test_id('timeline-player')
                    await expect(e.get_by_role('button',name='播放时间线',exact=True)).to_be_enabled();await e.get_by_role('button',name='取消时间线静音',exact=True).click()
                    await page.wait_for_function('()=>[...document.querySelectorAll(".timeline-player video,.timeline-player audio")].every(v=>v.readyState>=3&&!v.seeking&&v.paused)')
                    await page.wait_for_timeout(150)
                    await player.evaluate('''p=>{window.flashes=0;new MutationObserver(()=>{if(p.querySelector('.timeline-buffering'))flashes++}).observe(p.querySelector('.timeline-screen'),{childList:true})}''')
                    await page.evaluate('()=>userPlaying=true');await e.get_by_role('button',name='播放时间线',exact=True).click()
                    await page.wait_for_function('()=>delayedStarts===1');await page.wait_for_timeout(100)
                    assert await player.locator('audio').evaluate_all('els=>els.every(v=>v.paused||v.muted)')
                    await expect(e.get_by_role('slider',name='时间线播放进度')).to_have_value(str(11*TICKS//2),timeout=15000)
                    assert await page.evaluate('()=>delayedStarts')==1
                    assert await page.evaluate('()=>flashes')==0
                    assert await page.evaluate('()=>seeks.filter(s=>s.tick>=17640000&&s.tick<35280000).length')==0,await page.evaluate('()=>seeks')
                    video=player.locator('video');await e.get_by_role('slider',name='时间线播放进度').fill(str(TICKS));await page.wait_for_function('()=>{const v=document.querySelector(".timeline-player video");return v&&!v.seeking&&Math.abs(v.currentTime-1)<.02}')
                    await video.evaluate('v=>delete v.dataset.startDelayed');await e.get_by_role('button',name='播放时间线',exact=True).click();await e.get_by_role('button',name='暂停时间线',exact=True).click();await page.wait_for_timeout(400)
                    assert await player.locator('video,audio').evaluate_all('els=>els.every(v=>v.paused)')
                    await e.get_by_role('button',name='关闭时间线编辑器').click();assert not errors,errors
                finally:await b.close()
        asyncio.run(scenario());assert c.snapshot(pid)==before
    finally:host.stop()


def test_hundred_image_video_cuts_keep_bounded_players_and_play_without_loading_flashes(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid,_=fixture(c,pid,tmp_path,distinct_image=True)
        third=imported(c,pid,'image',png(200,300),'third.png',800,50);edit(c,pid,nid,{'key':'add','sourceNodeId':third})
        # Use the same validated batch fixture approach as test_timeline_scale; this tests playback, not 240 serial history writes.
        from opendirector_connection.control import HostControl
        from opendirector_local.bootstrap import create_runtime
        from opendirector_backend.modules.timeline.service import _version
        HostControl().stop(timeout=20);host.process.wait(timeout=10);r=create_runtime()
        try:
            with r.projects.open(pid).transaction() as tx:
                doc=next(d for d in tx.snapshot()['editorDocuments'] if d['ownerNodeId']==nid and d['kind']=='timeline');data=deepcopy(doc['data'])
                images=[clip for clip in data['visualTrack']['clips'] if clip['kind']=='image'];video=next(clip for clip in data['visualTrack']['clips'] if clip['kind']=='video')
                clips=[]
                for i in range(120):
                    clip=deepcopy(video if i%3==1 else images[(i//3)%len(images)]);clip['id']=str(uuid4())
                    if clip['kind']=='video':clip.update(sourceIn=TICKS//2,sourceOut=4*TICKS//5)
                    else:clip['durationFrames']=3
                    clips.append(clip)
                data['visualTrack']['clips']=clips;updated={**doc,'data':data,'revision':doc['revision']+1};tx.update('editorDocuments',updated,doc['revision']);_version(tx,updated,str(uuid4()))
        finally:r.archives.close();r.processes.shutdown();r.projects.close_all()
        c=host.start()
        before=c.snapshot(pid);duration=read(c,pid,nid)['duration']
        async def scenario():
            async with async_playwright() as pw:
                b=await pw.chromium.launch(channel='chromium',chromium_sandbox=True)
                try:
                    page=await opened(b);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                    await page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click();e=page.get_by_role('dialog',name='时间线编辑器');player=e.get_by_test_id('timeline-player')
                    await expect(e.locator('.timeline-edit-clip')).to_have_count(120);await expect(player).to_have_attribute('data-buffering','false')
                    await page.wait_for_function('()=>[...document.querySelectorAll(".timeline-player video,.timeline-player audio")].every(v=>v.readyState>=3&&!v.seeking&&v.paused)')
                    await player.evaluate('''p=>{window.flashes=0;window.pools=[];const sample=()=>{pools.push({images:p.querySelectorAll('img').length,videos:p.querySelectorAll('video').length,audio:p.querySelectorAll('audio').length});if(p.querySelector('.timeline-buffering'))flashes++};new MutationObserver(sample).observe(p,{childList:true,subtree:true});sample()}''')
                    await e.get_by_role('button',name='播放时间线',exact=True).click();await expect(e.get_by_role('slider',name='时间线播放进度')).to_have_value(str(duration),timeout=45000)
                    assert await page.evaluate('()=>flashes')==0
                    assert await page.evaluate('()=>pools.every(p=>p.images<=2&&p.videos<=2&&p.audio<=8)'),await page.evaluate('()=>pools')
                    await e.get_by_role('button',name='关闭时间线编辑器').click();assert not errors,errors
                finally:await b.close()
        asyncio.run(scenario());assert c.snapshot(pid)==before
    finally:host.stop()


def test_startup_progress_past_a_one_frame_final_cut_finishes_without_restarting(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid,_=fixture(c,pid,tmp_path)
        clips=read(c,pid,nid)['document']['data']['visualTrack']['clips'];keep=next(clip for clip in clips if clip['kind']=='video')
        for clip in clips:
            if clip['id']!=keep['id']:edit(c,pid,nid,{'key':'remove','clipId':clip['id']})
        edit(c,pid,nid,{'key':'trim','clipId':keep['id'],'sourceIn':TICKS//2,'sourceOut':TICKS//2+TICKS//30});before=c.snapshot(pid)
        async def scenario():
            async with async_playwright() as pw:
                b=await pw.chromium.launch(channel='chromium',chromium_sandbox=True)
                try:
                    page=await opened(b);await page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click();e=page.get_by_role('dialog',name='时间线编辑器')
                    await expect(e.get_by_role('button',name='播放时间线',exact=True)).to_be_enabled();await e.get_by_role('button',name='播放时间线',exact=True).click()
                    progress=e.get_by_role('slider',name='时间线播放进度');await expect(progress).to_have_value(str(TICKS//30));await expect(e.get_by_role('button',name='播放时间线',exact=True)).to_be_visible()
                    await page.wait_for_timeout(250);await expect(progress).to_have_value(str(TICKS//30));await page.wait_for_function('()=>{const v=document.querySelector(".timeline-player video");return v&&v.paused&&!v.seeking&&Math.abs(v.currentTime-.5)<.02}');await e.get_by_role('button',name='关闭时间线编辑器').click()
                finally:await b.close()
        asyncio.run(scenario());assert c.snapshot(pid)==before
    finally:host.stop()
