"""Task thumbnails follow their own formal outputs, with read-only hover previews."""
from io import BytesIO
from pathlib import Path
import subprocess
import wave

from playwright.sync_api import expect,sync_playwright
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from ..job_support import seed_tasks
from .test_node_content import opened
from .test_node_search import png,save,node,command,version
from .test_asset_deletion import delete
from ..integration.test_task_closure import task_host,seed,generation

WEB=Path(__file__).resolve().parents[2]/'apps/web/dist'


def row(panel,job_id):return panel.locator(f'[data-job-id="{job_id}"]')
def preview(page):return page.get_by_role('region',name='任务结果预览',exact=False)
def details(row):return row.locator('.task-row-info')


def test_task_text_preview_is_own_output_and_pending_deleted_content_stays_explicit(tmp_path):
    pid,rows=seed_tasks();host=HostControl()
    try:
        host.start(web_directory=WEB,timeout=30);client=LocalClient();client.enter_workspace(pid)
        completed=rows['已完成任务'];pending=rows['待处理任务一'];state=client.snapshot(pid)
        output=next(j for j in state['jobs'] if j['id']==completed['jobId'])['outputs'][0]['asset']['assetId']
        # Current node content differs from this task's result, including for a job without outputs.
        save(client,pid,completed['nodeId'],'另一个当前版本，不是任务结果')
        save(client,pid,pending['nodeId'],'任务未完成时节点已有的正文')
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                page.get_by_role('button',name='任务',exact=True).click();panel=page.locator('#tasks-panel')
                done=row(panel,completed['jobId']);waiting=row(panel,pending['jobId'])
                expect(done.locator('.task-thumbnail-text')).to_have_text('隔离执行器保存的真实正文。')
                expect(panel.locator('progress')).to_have_count(0)
                expect(waiting.locator('.task-thumbnail-text')).to_have_count(0)
                waiting.locator('.task-thumbnail-button').hover();expect(preview(page)).to_have_count(0)
                done.locator('.task-thumbnail-button').hover();expect(preview(page).get_by_label('正文预览')).to_have_text('隔离执行器保存的真实正文。')
                expect(panel.locator('.task-list')).to_be_visible();preview(page).hover();page.wait_for_timeout(350)
                expect(preview(page)).to_be_visible()
                assert preview(page).get_by_label('正文预览').evaluate('e=>getComputedStyle(e).cursor')=='default'
                page.keyboard.press('Escape');expect(preview(page)).to_have_count(0);expect(panel).to_be_visible()
                before=client.snapshot(pid)
                done.locator('.task-thumbnail-button').focus();done.locator('.task-thumbnail-button').press('Enter')
                expect(preview(page)).to_be_visible();expect(panel.locator('.task-list')).to_be_visible()
                assert client.snapshot(pid)==before
                page.keyboard.press('Escape');details(done).click()
                expect(panel.locator('.task-detail-title')).to_contain_text('已完成任务');expect(panel.locator('progress')).to_have_count(0)
                panel.get_by_role('button',name='‹ 返回任务列表',exact=True).click()
                delete(client,pid,[output])
                expect(done.locator('.task-thumbnail-notice')).to_have_text('素材已删除')
                done.locator('.task-thumbnail-button').hover();expect(preview(page)).to_have_count(0)
                expect(row(panel,rows['失败任务']['jobId']).locator('.task-row-error')).to_contain_text('隔离执行器失败')
                page.screenshot(path=str(tmp_path/'task-text-list.png'))
                assert errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_task_output_thumbnail_appears_on_completion_without_reopening(task_host):
    pid,_,(target,)=seed();client=task_host.start();client.enter_workspace(pid)
    accepted=client.submit(generation(client,pid,target));jid=accepted['jobIds'][0]
    task_host.entered(jid)
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
        try:
            page=opened(browser);page.get_by_role('button',name='任务',exact=True).click();panel=page.locator('#tasks-panel')
            running=row(panel,jid);expect(running.locator('.task-thumbnail-text')).to_have_count(0)
            expect(running.locator('.task-status')).to_have_text('进行中')
            task_host.release(jid)
            expect(running.locator('.task-status')).to_have_text('已完成')
            expect(running.locator('.task-thumbnail-text')).to_have_text('frozen:original|original reference')
            running.locator('.task-thumbnail-button').hover()
            expect(preview(page).get_by_label('正文预览')).to_have_text('frozen:original|original reference')
        finally:browser.close()


def test_task_media_previews_playback_missing_files_and_responsive_placement(tmp_path):
    video=tmp_path/'sample.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=teal:s=32x24:r=25:d=10',
        '-c:v','libx264','-threads','1','-pix_fmt','yuv420p','-movflags','+faststart',str(video)],check=True,capture_output=True,timeout=30)
    body=BytesIO()
    with wave.open(body,'wb') as f:
        f.setparams((1,2,8000,0,'NONE','not compressed'));f.writeframes(b'\0\0'*(8000*10))
    pid,rows=seed_tasks({'image':png(180,120),'video':video.read_bytes(),'audio':body.getvalue()});host=HostControl()
    try:
        host.start(web_directory=WEB,timeout=30);client=LocalClient();client.enter_workspace(pid)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                page.get_by_role('button',name='任务',exact=True).click();panel=page.locator('#tasks-panel')
                expect(panel.locator('.task-row')).to_have_count(7)
                image=row(panel,rows['图片任务']['jobId']);v=row(panel,rows['视频任务']['jobId']);audio=row(panel,rows['音频任务']['jobId'])
                expect(image.locator('.task-thumbnail img')).to_be_visible()
                image.locator('.task-thumbnail-button').hover();expect(preview(page).locator('img')).to_be_visible()
                image_asset=next(j for j in client.snapshot(pid)['jobs'] if j['id']==rows['图片任务']['jobId'])['outputs'][0]['asset']['assetId']
                expect(preview(page).locator('img')).to_have_attribute('src',f'/api/v1/projects/{pid}/assets/{image_asset}/content')
                box=preview(page).bounding_box();assert box['x']+box['width']<panel.bounding_box()['x']
                page.screenshot(path=str(tmp_path/'task-image-preview.png'))
                v.locator('.task-thumbnail-button').hover();expect(preview(page).locator('video')).to_be_visible()
                page.wait_for_function('()=>{const v=document.querySelector(".task-preview video");return v&&!v.paused&&v.currentTime>0}')
                expect(v.locator('.task-thumbnail img')).to_have_attribute('src',__import__('re').compile(r'/thumbnail$'))
                assert v.locator('video').count()==0  # Still thumbnails never start a second player.
                preview(page).hover();preview(page).get_by_role('button',name='暂停',exact=True).click()
                expect(panel.locator('.task-list')).to_be_visible()
                preview(page).get_by_label('播放进度',exact=True).fill('2')
                assert preview(page).locator('video').evaluate('e=>e.paused')
                # Escape from media controls closes only the preview and restores its trigger.
                preview(page).get_by_role('button',name='播放',exact=True).focus();page.keyboard.press('Escape')
                expect(preview(page)).to_have_count(0);expect(panel).to_be_visible()
                expect(v.locator('.task-thumbnail-button')).to_be_focused()
                audio.locator('.task-thumbnail-button').hover();expect(preview(page).get_by_role('img',name='音频波形')).to_be_visible()
                preview(page).hover();preview(page).get_by_role('button',name='播放',exact=True).click()
                page.wait_for_function('()=>!document.querySelector(".task-preview audio").paused')
                details(audio).click();expect(preview(page)).to_have_count(0)
                expect(panel.locator('.task-detail-title')).to_contain_text('音频任务')
                panel.get_by_role('button',name='‹ 返回任务列表',exact=True).click()
                for width in [800,360]:
                    page.set_viewport_size({'width':width,'height':900})
                    image.locator('.task-thumbnail-button').hover();expect(preview(page).locator('img')).to_be_visible()
                    bounds=preview(page).bounding_box()
                    assert bounds['x']>=0 and bounds['y']>=0 and bounds['x']+bounds['width']<=width
                    assert bounds['y']+bounds['height']<=900
                    assert page.evaluate('document.documentElement.scrollWidth===innerWidth')
                    page.keyboard.press('Escape')
                # Renaming or deleting a node never changes its retained task output.
                n=node(client,pid,rows['图片任务']['nodeId'])
                command(client,pid,'node.rename',{'nodeId':n['id'],'title':'重命名图片'},[version(n)])
                expect(details(image)).to_contain_text('重命名图片')
                impact=client.query({'contractVersion':1,'projectId':pid,'query':'nodes.delete_preview',
                    'payload':{'nodeIds':[n['id']]}})['impact']
                command(client,pid,'nodes.delete',{'nodeIds':[n['id']],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])
                expect(details(image)).to_contain_text('图片任务')
                image.locator('.task-thumbnail-button').press('Enter');expect(preview(page).locator('img')).to_be_visible()
                page.keyboard.press('Escape')
                # Simulate file loss at the content boundary; do not substitute another result.
                page.route(f'**/assets/{image_asset}/content',lambda route:route.fulfill(status=404)
                    if route.request.method=='HEAD' else route.continue_())
                image.locator('.task-thumbnail-button').press('Enter')
                expect(preview(page)).to_contain_text('文件已缺失，暂时无法预览')
                assert errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)
