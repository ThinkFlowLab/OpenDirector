"""Foreground-only editing, native-input replacement and measured close/save phases."""
import asyncio
from time import monotonic
from playwright.sync_api import sync_playwright,expect
from playwright.async_api import async_playwright,expect as aexpect
from ..integration.test_task_closure import TaskHost
from .test_node_content import opened,command,png
from .test_node_toolbar import imported
from .test_timeline_editor import edit,read
from .test_timeline_playback import opened as async_opened


def seed(c,pid):
    image=imported(c,pid,'image',png(320,180),'image.png',40,50)
    nid=command(c,pid,'timeline.create',{'position':{'x':600,'y':450}},[])['location']['nodeId']
    edit(c,pid,nid,{'key':'add','sourceNodeId':image});return nid


def test_idle_sources_preview_tools_and_close_have_prompt_feedback(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid=seed(c,pid);before=c.snapshot(pid)
        with sync_playwright() as pw:
            b=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(b);page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click();e=page.get_by_role('dialog',name='时间线编辑器')
                expect(e.locator('.timeline-edit-clip')).to_have_count(1);page.wait_for_timeout(600)
                expect(page.get_by_test_id('workspace-canvas')).to_have_attribute('data-motion-paused','true')
                for name in ['分割','向左裁剪','向右裁剪','分割','向左裁剪']:
                    began=monotonic();button=e.get_by_role('button',name=name,exact=True);button.locator('..').hover()
                    expect(page.get_by_role('tooltip').filter(has_text=name)).to_be_visible(timeout=500)
                    assert monotonic()-began<.5
                    assert button.get_attribute('title') is None
                e.get_by_role('button',name='图片',exact=True).click();expect(e.locator('.timeline-source-card')).to_have_count(1)
                e.get_by_role('slider',name='时间线播放进度').fill('35280000');expect(e.get_by_role('slider',name='时间线播放进度')).to_have_value('35280000')
                e.get_by_role('button',name='取消时间线静音',exact=True).click();expect(e.get_by_role('button',name='时间线静音',exact=True)).to_be_visible()
                for selector in ['.timeline-source-panel','.timeline-editor-preview','.timeline-edit-tools']:
                    box=e.locator(selector).bounding_box();page.mouse.move(box['x']+10,box['y']+10)
                e.get_by_role('button',name='关闭时间线编辑器').click();expect(e).to_have_count(0)
                page.wait_for_function('()=>performance.getEntriesByName("opendirector.timeline.close.next-frame").length>0')
                entries=page.evaluate('()=>performance.getEntriesByType("measure").filter(e=>e.name.startsWith("opendirector.timeline.")).map(e=>({name:e.name,duration:e.duration,detail:e.detail}))')
                frame=next(e for e in entries if e['name']=='opendirector.timeline.close.next-frame')
                assert frame['duration']<500 and frame['detail']=={'pending':False,'removed':True},entries
                for area in ['sources','preview','tools']:
                    assert any(e['name']=='opendirector.timeline.pointer.'+area and e['duration']<250 for e in entries),entries
            finally:b.close()
        assert c.snapshot(pid)==before
    finally:host.stop()


def test_close_waits_for_acknowledged_pending_edit_and_records_save_phase(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid=seed(c,pid);before=read(c,pid,nid)
        async def scenario():
            async with async_playwright() as pw:
                b=await pw.chromium.launch(channel='chromium',chromium_sandbox=True);release=asyncio.Event()
                try:
                    page=await async_opened(b);requested=asyncio.Event()
                    async def delayed(route):
                        if route.request.post_data_json.get('command')=='timeline.edit':requested.set();await release.wait()
                        await route.continue_()
                    await page.route('**/api/v1/commands',delayed)
                    await page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click();e=page.get_by_role('dialog',name='时间线编辑器')
                    edge=e.locator('.timeline-edit-clip [data-edge="right"]');await aexpect(edge).to_be_visible();box=await edge.bounding_box()
                    await page.mouse.move(box['x']+4,box['y']+20);await page.mouse.down();await page.mouse.move(box['x']+54,box['y']+20,steps=6);await page.mouse.up()
                    await asyncio.wait_for(requested.wait(),10);await e.get_by_role('button',name='关闭时间线编辑器').click()
                    await aexpect(e).to_have_attribute('aria-busy','true');await page.wait_for_timeout(250);await aexpect(e).to_be_visible()
                    release.set();await aexpect(e).to_have_count(0,timeout=15000)
                    await page.wait_for_function('()=>performance.getEntriesByName("opendirector.timeline.close.next-frame").length>0')
                    saved=await page.evaluate('()=>performance.getEntriesByName("opendirector.timeline.close.save-wait").at(-1).toJSON()')
                    assert saved['duration']>=250
                    detail=await page.evaluate('()=>performance.getEntriesByName("opendirector.timeline.close.next-frame").at(-1).detail')
                    assert detail=={'pending':True,'removed':True}
                finally:release.set();await b.close()
        asyncio.run(scenario());after=read(c,pid,nid)
        assert after['document']['revision']==before['document']['revision']+1
        assert after['document']['data']['visualTrack']['clips'][0]['durationFrames']==120
    finally:host.stop()
