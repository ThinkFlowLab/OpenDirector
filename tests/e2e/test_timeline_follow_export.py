"""Timeline viewport intent and actual browser downloads; isolated host, no paid models."""
import asyncio
import hashlib
from pathlib import Path
from playwright.async_api import async_playwright,expect
from ..integration.test_task_closure import TaskHost
from .test_node_content import command,png
from .test_node_toolbar import imported
from .test_timeline_editor import edit,read
from .test_timeline_playback import opened,TICKS


def setup(c,pid,seconds=40):
    image=imported(c,pid,'image',png(160,90),'source.png',40,300)
    nid=command(c,pid,'timeline.create',{'position':{'x':600,'y':450}},[])['location']['nodeId']
    value=edit(c,pid,nid,{'key':'add','sourceNodeId':image});clip=value['document']['data']['visualTrack']['clips'][0]['id']
    edit(c,pid,nid,{'key':'duration','clipId':clip,'duration':seconds*TICKS})
    return nid


async def editor(page,nid):
    await page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click()
    e=page.get_by_role('dialog',name='时间线编辑器');await expect(e).to_be_visible();return e


async def head_visible(page):
    await page.wait_for_function('''()=>{let s=document.querySelector('.timeline-track-scroll'),p=document.querySelector('.timeline-playhead');if(!s||!p)return false;let a=s.getBoundingClientRect(),b=p.getBoundingClientRect();return b.left>=a.left+180&&b.right<=a.right}''')


def test_playback_follows_manual_browsing_seek_resize_and_replay_without_writes(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid=setup(c,pid);before=c.snapshot(pid)
        async def scenario():
            async with async_playwright() as pw:
                b=await pw.chromium.launch(channel='chromium',chromium_sandbox=True)
                try:
                    page=await opened(b);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));e=await editor(page,nid)
                    zoom=e.get_by_role('slider',name='时间线视图缩放');seek=e.get_by_role('slider',name='时间线播放进度');scroll=e.locator('.timeline-track-scroll')
                    await zoom.fill('180');await seek.fill(str(5*TICKS));await e.get_by_role('button',name='播放时间线',exact=True).click()
                    await page.wait_for_function('()=>document.querySelector(".timeline-track-scroll").scrollLeft>100');await head_visible(page)
                    box=await scroll.bounding_box();await page.mouse.move(box['x']+box['width']/2,box['y']+30);await page.mouse.wheel(-3000,0)
                    await page.wait_for_timeout(400);assert await scroll.evaluate('e=>e.scrollLeft')<1
                    await page.wait_for_timeout(500);assert await scroll.evaluate('e=>e.scrollLeft')<1
                    await e.get_by_role('button',name='暂停时间线',exact=True).click();await e.get_by_role('button',name='播放时间线',exact=True).click();await head_visible(page)
                    await page.get_by_role('button',name='AI 助手',exact=True).click();await page.wait_for_timeout(350);await head_visible(page)
                    await zoom.fill('140');await head_visible(page)
                    await e.get_by_role('button',name='暂停时间线',exact=True).click();await seek.fill(str(30*TICKS));await head_visible(page)
                    await seek.fill('0');await page.wait_for_function('()=>document.querySelector(".timeline-track-scroll").scrollLeft===0')
                    await seek.fill(str(round(39.8*TICKS)));await e.get_by_role('button',name='播放时间线',exact=True).click();await expect(e.get_by_role('button',name='播放时间线',exact=True)).to_be_visible(timeout=5000);await head_visible(page)
                    await e.get_by_role('button',name='播放时间线',exact=True).click();await page.wait_for_function('()=>document.querySelector(".timeline-track-scroll").scrollLeft<1')
                    await e.get_by_role('button',name='暂停时间线',exact=True).click();await e.get_by_role('button',name='适配全部',exact=True).click();await e.get_by_role('button',name='播放时间线',exact=True).click();await page.wait_for_timeout(350);assert await scroll.evaluate('e=>e.scrollLeft')==0
                    await e.get_by_role('button',name='关闭时间线编辑器',exact=True).click();assert not errors
                finally:await b.close()
        asyncio.run(scenario());assert c.snapshot(pid)==before
    finally:host.stop()


def test_export_download_survives_editor_close_history_anchor_and_old_version_download(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid=setup(c,pid,1)
        async def scenario():
            async with async_playwright() as pw:
                b=await pw.chromium.launch(channel='chromium',chromium_sandbox=True)
                try:
                    page=await opened(b);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));e=await editor(page,nid);requested=asyncio.Event();release=asyncio.Event()
                    async def held(route):
                        q=route.request.post_data_json
                        if q.get('query')=='job.get':
                            requested.set();await release.wait()
                        try:await route.continue_()
                        except Exception:pass
                    await page.route('**/api/v1/query',held)
                    async with page.expect_download(timeout=30000) as first:
                        await e.get_by_role('button',name='下载',exact=True).click();await expect(e.get_by_role('button',name='下载',exact=True)).to_be_disabled();await asyncio.wait_for(requested.wait(),15)
                        await e.get_by_role('button',name='关闭时间线编辑器',exact=True).click();release.set()
                    first=await first.value;first_bytes=Path(await first.path()).read_bytes();await page.unroute('**/api/v1/query',held)
                    e=await editor(page,nid)
                    await e.get_by_role('button',name='导出视频',exact=True).click()
                    await expect(e.get_by_role('button',name='导出历史',exact=True)).to_be_visible(timeout=30000)
                    await expect(e.get_by_role('button',name='导出视频',exact=True)).to_be_enabled(timeout=30000)
                    state=c.snapshot(pid);versions=sorted([v for v in state['resultVersions'] if v['nodeId']==nid],key=lambda v:v['sequence']);assert len(versions)==1
                    first_asset=next(a for a in state['assets'] if a['id']==versions[0]['asset']['assetId']);assert 'sha256:'+hashlib.sha256(first_bytes).hexdigest()==first_asset['fingerprint']
                    await page.get_by_role('button',name='AI 助手',exact=True).click();await e.get_by_role('button',name='导出历史',exact=True).click();h=page.get_by_role('dialog',name='节点历史版本');await expect(h).to_be_visible()
                    for size in [{'width':1600,'height':1000},{'width':1250,'height':850}]:
                        await page.set_viewport_size(size);await page.wait_for_timeout(350);a=await e.get_by_role('button',name='导出历史',exact=True).bounding_box();box=await h.bounding_box();surface=await e.bounding_box();assert abs(box['y']-a['y']-a['height']-8)<2;assert abs(box['x']+box['width']-a['x']-a['width'])<2;assert box['x']>=surface['x'] and box['x']+box['width']<=surface['x']+surface['width']
                    baseline=c.snapshot(pid)
                    async with page.expect_download(timeout=15000) as old:await h.get_by_role('button',name='下载版本 1',exact=True).click()
                    assert Path(await (await old.value).path()).read_bytes()==first_bytes
                    assert c.snapshot(pid)==baseline;assert not errors
                finally:await b.close()
        asyncio.run(scenario())
    finally:host.stop()


def test_refresh_pending_export_downloads_original_job_once(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid=setup(c,pid,1)
        async def scenario():
            async with async_playwright() as pw:
                b=await pw.chromium.launch(channel='chromium',chromium_sandbox=True)
                try:
                    page=await opened(b);e=await editor(page,nid);requested=asyncio.Event();release=asyncio.Event();downloads=[];page.on('download',lambda d:downloads.append(d))
                    async def held(route):
                        if route.request.post_data_json.get('query')=='job.get':requested.set();await release.wait()
                        try:await route.continue_()
                        except Exception:pass
                    await page.route('**/api/v1/query',held);await e.get_by_role('button',name='下载',exact=True).click();await asyncio.wait_for(requested.wait(),15)
                    await page.reload();await expect(page.locator('.project-sync-status')).to_have_text('已同步')
                    try:
                        async with page.expect_download(timeout=10000) as saved:release.set()
                    except Exception:
                        print('refresh diagnostics',await page.evaluate("()=>({storage:Object.fromEntries(Object.entries(sessionStorage).filter(([k])=>k.includes('export-downloads'))),notices:document.querySelector('.notification-stack')?.textContent})"))
                        await page.screenshot(path=str(tmp_path/'refresh-failure.png'))
                        raise
                    await (await saved.value).path();await page.wait_for_timeout(1300)
                    assert len(downloads)==1;state=c.snapshot(pid);assert len([j for j in state['jobs'] if j['kind']=='timeline_render'])==1
                    assert len([v for v in state['resultVersions'] if v['nodeId']==nid])==0
                    assert not state['jobs'][0]['outputs'] and state['jobs'][0]['delivery']['file']
                finally:await b.close()
        asyncio.run(scenario())
    finally:host.stop()
