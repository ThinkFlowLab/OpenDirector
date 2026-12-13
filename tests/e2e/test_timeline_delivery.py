"""Separate timeline export/download, placeholder sweep and exactly-once explicit requests."""
from playwright.sync_api import expect,sync_playwright
from ..integration.test_task_closure import TaskHost,eventually
from .test_node_content import command,png,opened
from .test_node_toolbar import imported
from .test_timeline_editor import edit


def test_video_placeholder_sweep_and_download_have_separate_delivery(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.timeline_delivery_host')
    hold=host.directory/'hold-render';hold.touch()
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId']
        image=imported(c,pid,'image',png(320,180),'source.png',100,100)
        nid=command(c,pid,'timeline.create',dict(position=dict(x=600,y=300)))['location']['nodeId']
        edit(c,pid,nid,dict(key='add',sourceNodeId=image))
        with sync_playwright() as p:
            b=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(b);downloads=[];requests=[];errors=[]
                page.on('download',lambda d:downloads.append(d));page.on('pageerror',lambda e:errors.append(str(e)))
                def track(request):
                    if request.url.endswith('/api/v1/commands') and request.post_data_json.get('command')=='timeline.render':requests.append(request.post_data_json)
                page.on('request',track)
                def editor():
                    page.get_by_role('button',name='适应视图',exact=True).click()
                    page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click()
                    e=page.get_by_role('dialog',name='时间线编辑器');expect(e.get_by_role('button',name='导出视频',exact=True)).to_be_enabled();return e
                e=editor();e.get_by_role('button',name='导出视频',exact=True).evaluate('el=>{el.click();el.click()}')
                expect(e.get_by_role('button',name='下载',exact=True)).to_be_disabled()
                e.get_by_role('button',name='关闭时间线编辑器',exact=True).click()
                eventually(lambda:c.snapshot(pid),lambda s:len(s['jobs'])==1)
                target=c.snapshot(pid)['jobs'][0]['outputNodeId'];page.get_by_role('button',name='适应视图',exact=True).click()
                expect(page.get_by_test_id('generation-activity-'+target)).to_be_visible()
                expect(page.get_by_test_id('canvas-node-'+target)).to_have_attribute('data-generation-active','true')
                assert len(requests)==1 and requests[0]['payload']['delivery']=='video_node' and not downloads
                page.screenshot(path=str(tmp_path/'video-placeholder-sweep.png'))
                hold.unlink()
                expect(page.get_by_test_id('generation-activity-'+target)).to_have_count(0,timeout=30000)
                before=c.snapshot(pid);video=next(n for n in before['nodes'] if n['id']==target)
                assert video['currentResultVersionId'] and not downloads
                e=editor()
                with page.expect_download(timeout=30000) as downloaded:e.get_by_role('button',name='下载',exact=True).evaluate('el=>{el.click();el.click()}')
                path=tmp_path/'timeline-download.mp4';downloaded.value.save_as(path);assert path.stat().st_size>1000
                after=c.snapshot(pid)
                assert len(after['nodes'])==len(before['nodes']) and after['assets']==before['assets']
                assert after['resultVersions']==before['resultVersions'] and len(after['jobs'])==2
                assert len(requests)==2 and requests[1]['payload']['delivery']=='download' and len(downloads)==1
                download_job=next(j for j in after['jobs'] if j['operationId']==requests[1]['operationId'])
                assert not download_job['outputs'] and download_job['delivery']['file']
                page.screenshot(path=str(tmp_path/'timeline-output-actions.png'))
                assert errors==[]
            finally:b.close()
    finally:
        hold.unlink(missing_ok=True);host.stop()
