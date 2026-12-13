"""Track identity survives compact numbering; only deletion-emptied tracks are removed."""
from io import BytesIO
import wave
from playwright.sync_api import sync_playwright,expect
from ..integration.test_task_closure import TaskHost,eventually
from .test_node_content import opened,command
from .test_node_toolbar import imported
from .test_timeline_editor import read,edit
from .test_canvas_references import path_point


def seed(c,pid):
    body=BytesIO()
    with wave.open(body,'wb') as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(16000);f.writeframes(b'\0\0'*32000)
    aid=imported(c,pid,'audio',body.getvalue(),'voice.wav',80,250)
    nid=command(c,pid,'timeline.create',{'position':{'x':650,'y':450}},[])['location']['nodeId']
    edit(c,pid,nid,{'key':'add','sourceNodeId':aid})
    for _ in range(2):edit(c,pid,nid,{'key':'track.add'})
    return nid,aid


def tracks(c,pid,nid):return read(c,pid,nid)['document']['data']['audioTracks']


def editor(page,nid):
    page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click()
    e=page.get_by_role('dialog',name='时间线编辑器');expect(e.get_by_role('button',name='关闭时间线编辑器')).to_be_visible();return e


def test_deleting_clip_projects_cleanup_before_ack_then_undo_renumbers_by_identity(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid,_=seed(c,pid);original=tracks(c,pid,nid);ids=[t['id'] for t in original]
        edit(c,pid,nid,{'key':'volume','trackId':ids[2],'volume':.6,'muted':True});before=read(c,pid,nid)
        with sync_playwright() as pw:
            b=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(b);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));e=editor(page,nid);rows=e.locator('.timeline-edit-track.is-audio');expect(rows).to_have_count(3)
                held=[]
                def delay(route):
                    body=route.request.post_data_json
                    if body.get('command')=='timeline.edit' and body['payload']['operation']['key']=='remove':held.append(route)
                    else:route.continue_()
                page.route('**/api/v1/commands',delay)
                rows.first.locator('.timeline-edit-clip').click();expect(e.get_by_role('button',name='返回素材区')).to_be_visible();e.get_by_role('button',name='删除',exact=True).click()
                expect(rows).to_have_count(2);expect(e.get_by_role('button',name='返回素材区')).to_have_count(0)
                assert read(c,pid,nid)['document']==before['document'];assert held
                assert rows.evaluate_all('els=>els.map(e=>e.dataset.trackId)')==ids[1:]
                expect(e.get_by_role('slider',name='音频2音量',exact=True)).to_have_value('0.6');expect(e.get_by_role('button',name='音频2静音',exact=True)).to_have_attribute('aria-pressed','true')
                held[0].abort('failed');page.unroute('**/api/v1/commands',delay)
                expect(e.get_by_role('button',name='重试保存')).to_be_visible(timeout=15000);expect(rows).to_have_count(2)
                assert read(c,pid,nid)['document']==before['document']
                e.get_by_role('button',name='重试保存').click()
                after=eventually(lambda:read(c,pid,nid),lambda q:len(q['document']['data']['audioTracks'])==2)
                assert after['document']['revision']==before['document']['revision']+1
                e.get_by_role('button',name='撤销',exact=True).click();eventually(lambda:tracks(c,pid,nid),lambda ts:len(ts)==3);expect(rows.first.locator('.timeline-edit-clip')).to_have_count(1)
                assert tracks(c,pid,nid)==before['document']['data']['audioTracks']
                e.get_by_role('button',name='重做',exact=True).click();eventually(lambda:tracks(c,pid,nid),lambda ts:len(ts)==2);expect(rows).to_have_count(2)
                e.get_by_role('button',name='添加音轨',exact=True).click();added=eventually(lambda:tracks(c,pid,nid),lambda ts:len(ts)==3);expect(rows).to_have_count(3)
                assert [t['name'] for t in added]==['音频1','音频2','音频3'];new_id=added[2]['id']
                expect(e.get_by_role('button',name='添加音轨',exact=True)).to_be_disabled()
                e.get_by_role('button',name='上移音频2',exact=True).click();eventually(lambda:tracks(c,pid,nid),lambda ts:ts[0]['id']==ids[2])
                expect(rows.first).to_have_attribute('data-track-id',ids[2]);expect(e.get_by_role('slider',name='音频1音量',exact=True)).to_have_value('0.6')
                e.get_by_role('button',name='删除音频2',exact=True).click();eventually(lambda:tracks(c,pid,nid),lambda ts:len(ts)==2)
                assert [t['id'] for t in tracks(c,pid,nid)]==[ids[2],new_id]
                expect(e.get_by_role('button',name='下移音频2',exact=True)).to_be_disabled()
                e.get_by_role('button',name='关闭时间线编辑器').click();expect(e).to_have_count(0)
                card=page.get_by_test_id('canvas-node-'+nid);overview=card.locator('.timeline-overview-row.is-audio');expect(overview).to_have_count(2)
                assert overview.evaluate_all('els=>els.map(e=>e.ariaLabel)')==['音频1','音频2']
                e=editor(page,nid);expect(e.locator('.timeline-edit-track.is-audio')).to_have_count(2);expect(e.get_by_role('slider',name='音频1音量',exact=True)).to_have_value('0.6');assert not errors,errors
            finally:b.close()
    finally:host.stop()


def test_canvas_source_deletion_cleans_all_newly_empty_tracks_and_keeps_manual_empty(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid,source=seed(c,pid);initial=tracks(c,pid,nid)
        edit(c,pid,nid,{'key':'add','sourceNodeId':source,'trackId':initial[1]['id']});before=c.snapshot(pid);original=tracks(c,pid,nid)
        with sync_playwright() as pw:
            b=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(b);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));card=page.get_by_test_id('canvas-node-'+nid);overview=card.locator('.timeline-overview-row.is-audio');expect(overview).to_have_count(3)
                height=card.locator('.timeline-node-overview').bounding_box()['height']
                edge=page.get_by_test_id(f'reference-edge-timeline:{nid}:{source}');expect(edge).to_be_visible()
                def remove():
                    point=path_point(edge.locator('.react-flow__edge-interaction'));page.mouse.click(*point,button='right');page.get_by_role('menu',name='参考操作菜单').get_by_role('menuitem',name='移除参考').click()
                remove();notice=page.get_by_role('alertdialog',name='移除时间线来源');expect(notice).to_be_visible();expect(notice).to_contain_text('2 个片段');notice.get_by_role('button',name='取消',exact=True).click()
                assert read(c,pid,nid)['document']['data']['audioTracks']==original
                remove();notice.get_by_role('button',name='确认',exact=True).click();eventually(lambda:tracks(c,pid,nid),lambda ts:len(ts)==1)
                expect(overview).to_have_count(1);expect(edge).to_have_count(0);expect(overview).to_have_attribute('aria-label','音频1')
                assert tracks(c,pid,nid)[0]['id']==original[2]['id'];assert card.locator('.timeline-node-overview').bounding_box()['height']<height
                state=c.snapshot(pid);assert state['assets']==before['assets'] and state['resultVersions']==before['resultVersions'];assert len(state['nodes'])==len(before['nodes'])
                e=editor(page,nid);expect(e.locator('.timeline-edit-track.is-audio')).to_have_count(1);e.get_by_role('button',name='撤销',exact=True).click();eventually(lambda:tracks(c,pid,nid),lambda ts:len(ts)==3);assert tracks(c,pid,nid)==original
                e.get_by_role('button',name='关闭时间线编辑器').click();expect(overview).to_have_count(3);expect(edge).to_be_visible()
                assert not errors,errors
            finally:b.close()
    finally:host.stop()
