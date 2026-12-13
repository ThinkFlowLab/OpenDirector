"""Real canvas/editor delivery UI over both hosts; Harmony uses the tested desktop frame port here."""
from time import monotonic,sleep
from pathlib import Path
from playwright.sync_api import expect
from .test_assistant_selection_preview import app,desktop_agent_web,harmony_agent_web
from .test_motion_editor import setup,open_editor,field,count
from .test_node_content import settle
from tests.support.motion_acceptance import query


def outputs(h,total):
    until=monotonic()+60
    while monotonic()<until:
        state=h['client'].snapshot(h['pid'])
        if len([j for j in state['jobs'] if j['kind']=='motion_render' and j['status']=='succeeded'])>=total:return state
        bad=[j for j in state['jobs'] if j['kind']=='motion_render' and j['status'] in {'failed','interrupted'}]
        assert not bad,bad
        h['page'].wait_for_timeout(100)
    raise AssertionError(state['jobs'])


def test_motion_three_output_actions_publish_once_and_keep_download_temporary(app,tmp_path):
    h=app;page=h['page'];pid=h['pid'];nid=setup(h)
    if 'runtime' in h:
        from opendirector_backend.infrastructure.motion_frames import DesktopMotionFrames
        from opendirector_backend.modules.motion.execution import MotionExecution
        r=h['runtime'];port=DesktopMotionFrames(r.assets);port.font=r.motion_frames.font
        port.configure(Path(__file__).resolve().parents[2]/'apps/web/dist')
        r.jobs.executors._profiles['local.motion']=MotionExecution(r.projects,r.assets,port,r.processes).profile()
    editor=open_editor(h,nid)
    # A pending actual inspector field is committed before output, then published once.
    editor.get_by_role('button',name='选择图层 卡片',exact=True).click()
    field(editor,'X（像素）',24)
    assert count(h,nid)==1
    button=editor.get_by_role('button',name='取帧',exact=True);expect(button).to_be_enabled(timeout=15000);button.click()
    dialog=page.get_by_role('dialog',name='动效取帧',exact=True)
    dialog.get_by_role('slider',name='取帧时间轴',exact=True).focus()
    dialog.get_by_role('slider',name='取帧时间轴',exact=True).press('Home')
    dialog.get_by_role('button',name='当前帧',exact=True).click()
    dialog.get_by_role('button',name='确定',exact=True).click();expect(dialog).to_have_count(0,timeout=20000)
    expect(editor).to_be_visible();editor.get_by_role('button',name='关闭动效编辑器',exact=True).click()
    state=outputs(h,1);assert len(state['nodes'])==2 and count(h,nid)==2
    image=next(n for n in state['nodes'] if n['kind']=='image');assert image['currentResultVersionId']
    # The canvas toolbar uses the same common output flow.
    card=page.get_by_test_id('canvas-node-'+nid);card.locator('.node-card-heading').click()
    toolbar=page.get_by_role('toolbar',name='节点工具栏',exact=True)
    export=toolbar.get_by_role('button',name='导出为视频节点',exact=True);expect(export).to_be_enabled(timeout=15000)
    export.evaluate('button=>{button.click();button.click()}')
    expect(page.get_by_role('dialog',name='导出动效视频',exact=True)).to_have_count(0)
    placeholder=page.locator('[data-node-kind="video"]');expect(placeholder).to_have_count(1,timeout=15000)
    dest=placeholder.get_attribute('data-node-id')
    expect(page.get_by_test_id('generation-activity-'+dest)).to_be_visible()
    expect(placeholder).to_have_attribute('data-generation-active','true')
    page.reload();settle(page)
    expect(page.get_by_test_id('canvas-node-'+dest)).to_be_visible()
    state=outputs(h,2);assert len(state['nodes'])==3 and count(h,nid)==2
    video=next(n for n in state['nodes'] if n['kind']=='video');assert video['id']==dest and video['currentResultVersionId']
    job=next(j for j in state['jobs'] if j.get('outputNodeId')==dest)
    fixed=next(s['configuration'] for s in state['inputSnapshots'] if s['id']==job['inputSnapshotId'])
    assert fixed['background']=='#000000' and (fixed['output']['width'],fixed['output']['height'])==(1280,720)
    # Opening task detail validates the source-to-output node association too.
    query(h['client'],pid,'job.get',jobId=job['id'])
    before=(len(state['assets']),len(state['resultVersions']),len(state['nodes']))
    card=page.get_by_test_id('canvas-node-'+nid);card.locator('.node-card-heading').click()
    download=page.get_by_role('toolbar',name='节点工具栏',exact=True).get_by_role('button',name='下载 MP4',exact=True)
    expect(download).to_be_enabled(timeout=15000)
    with page.expect_download(timeout=60000) as downloaded:
        download.click()
        expect(page.get_by_role('dialog',name='下载动效 MP4',exact=True)).to_have_count(0)
    artifact=downloaded.value;artifact.save_as(tmp_path/'motion.mp4');assert (tmp_path/'motion.mp4').stat().st_size>1000
    state=outputs(h,3)
    assert before==(len(state['assets']),len(state['resultVersions']),len(state['nodes'])) and count(h,nid)==2
    assert sum(bool(j.get('delivery',{}).get('file')) for j in state['jobs'])==1
    # Availability may disappear between showing the toolbar and admission. The
    # direct action uses the canvas notification, with no dialog or empty node.
    def unavailable(route):
        body=route.request.post_data_json
        if body.get('query')=='motion.plan' and body.get('payload',{}).get('delivery')=='video_node':
            response=route.fetch();value=response.json();value.update(canRender=False,reason='MOTION_RENDERER_UNAVAILABLE')
            route.fulfill(response=response,json=value)
        else:route.continue_()
    page.route('**/api/v1/query',unavailable)
    card.locator('.node-card-heading').click()
    export=page.get_by_role('toolbar',name='节点工具栏',exact=True).get_by_role('button',name='导出为视频节点',exact=True)
    expect(export).to_be_enabled(timeout=15000);export.click()
    expect(page.get_by_role('alert').filter(has_text='当前宿主取帧或编码执行器不可用')).to_be_visible()
    assert len(h['client'].snapshot(pid)['jobs'])==3
    assert not h['errors'],h['errors']


def test_motion_capture_layout_playback_selection_limit_and_batch(app,tmp_path):
    h=app;page=h['page'];pid=h['pid'];nid=setup(h,content=False)
    from tests.support.motion_acceptance import save_motion,scene
    save_motion(h['client'],pid,nid,scene(transparent=True));page.reload();settle(page)
    if 'runtime' in h:
        from opendirector_backend.infrastructure.motion_frames import DesktopMotionFrames
        from opendirector_backend.modules.motion.execution import MotionExecution
        r=h['runtime'];port=DesktopMotionFrames(r.assets);port.font=r.motion_frames.font;port.configure(Path(__file__).resolve().parents[2]/'apps/web/dist')
        r.jobs.executors._profiles['local.motion']=MotionExecution(r.projects,r.assets,port,r.processes).profile()
    editor=open_editor(h,nid);take=editor.get_by_role('button',name='取帧',exact=True);expect(take).to_be_enabled(timeout=15000);take.click()
    dialog=page.get_by_role('dialog',name='动效取帧',exact=True);track=dialog.get_by_role('slider',name='取帧时间轴',exact=True)
    first=dialog.get_by_role('button',name='首帧',exact=True);last=dialog.get_by_role('button',name='尾帧',exact=True);current=dialog.get_by_role('button',name='当前帧',exact=True)
    confirm=dialog.get_by_role('button',name='确定',exact=True);expect(confirm).to_be_disabled();expect(first).to_be_enabled(timeout=15000)
    expect(dialog.get_by_role('button',name='720p',exact=True)).to_have_count(0)
    expect(dialog.locator('.media-time-filmstrip img')).to_have_count(12,timeout=15000)
    play=dialog.get_by_role('button',name='播放编辑预览',exact=True);play.click()
    page.wait_for_function('el=>Number(el.getAttribute("aria-valuenow"))>3',arg=track.element_handle())
    dialog.get_by_role('button',name='暂停编辑预览',exact=True).click();n=int(track.get_attribute('aria-valuenow'));page.wait_for_timeout(180);expect(track).to_have_attribute('aria-valuenow',str(n))
    first.click();last.click();current.click();first.click();current.click()
    entries=dialog.locator('.media-frame-entry');expect(entries).to_have_count(5)
    assert [e.get_attribute('data-frame') for e in entries.all()]==['0','239','239','0','0']
    expect(first).to_be_disabled();expect(last).to_be_disabled();expect(current).to_be_disabled()
    dialog.get_by_role('button',name='移除帧 3',exact=True).click();expect(entries).to_have_count(4);expect(current).to_be_enabled()
    track.focus();track.press('End');track.press('ArrowLeft');expect(track).to_have_attribute('aria-valuenow','238');current.click()
    assert [e.get_attribute('data-frame') for e in entries.all()]==['0','239','0','0','238']
    # Selected thumbnails sit directly after the clock and before the capture actions.
    bounds=dialog.locator('.media-time-clock').bounding_box();shots=dialog.locator('.media-frame-list').bounding_box();actions=dialog.locator('.media-frame-actions').bounding_box()
    assert shots['x']>=bounds['x']+bounds['width'] and shots['x']+shots['width']<=actions['x']+1
    assert abs(shots['y']+shots['height']/2-bounds['y']-bounds['height']/2)<3
    assert dialog.locator('.media-time-playhead').evaluate('e=>getComputedStyle(e).backgroundColor')=='rgb(69, 187, 239)'
    page.screenshot(path=str(tmp_path/'motion-batch-selection.png'))
    page.set_viewport_size(dict(width=620,height=800))
    for label in ('确定','移除帧 5'):
        button=dialog.get_by_role('button',name=label,exact=True)
        assert button.evaluate('e=>{const r=e.getBoundingClientRect(),top=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return e===top||e.contains(top)}')
    page.set_viewport_size(dict(width=1600,height=1000))
    before=h['client'].snapshot(pid);confirm.click();expect(dialog).to_have_count(0,timeout=20000)
    state=outputs(h,1);jobs=[j for j in state['jobs'] if j['kind']=='motion_render'];assert len(jobs)==1 and len(jobs[0]['outputs'])==5
    snapshot=next(s for s in state['inputSnapshots'] if s['id']==jobs[0]['inputSnapshotId'])
    assert snapshot['configuration']['output']['frames']==[0,239,0,0,238]
    assert len(state['nodes'])==len(before['nodes'])+5 and count(h,nid)==1
    for output in jobs[0]['outputs']:
        asset=next(a for a in state['assets'] if a['id']==output['asset']['assetId']);assert (asset['metadata']['width'],asset['metadata']['height'])==(1280,720)
    assert not h['errors'],h['errors']
