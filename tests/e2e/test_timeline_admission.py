"""Definite admission rejection must not become an unsaved edit or block unrelated work."""
from playwright.sync_api import expect,sync_playwright
from ..integration.test_task_closure import TaskHost,eventually
from .test_node_content import opened,command,node,version
from .test_timeline_editor import read


def test_rejected_text_connections_and_editor_additions_allow_immediate_next_add(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId']
        def text(title,body,y):
            nid=command(c,pid,'node.create',dict(kind='text',title=title,position=dict(x=100,y=y)))['location']['nodeId']
            command(c,pid,'node.save_text',dict(nodeId=nid,text=body,format='plain',baseResultVersionId=None,baseSelectionRevision=0,importToken=None),[version(node(c,pid,nid))])
            return nid
        long=text('超限61字','测'*61,100);valid=text('合法短字幕','合法短字幕',420);multi=text('超出两行','一\n二\n三',740)
        nid=command(c,pid,'timeline.create',dict(position=dict(x=650,y=300)))['location']['nodeId']
        with sync_playwright() as p:
            b=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(b);page.get_by_role('button',name='适应视图',exact=True).click()
                errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                def timeline_response(r):return r.url.endswith('/api/v1/commands') and r.request.post_data_json.get('command')=='timeline.edit'
                def card(identity):return page.get_by_test_id('canvas-node-'+identity)
                card(nid).get_by_role('button',name='进入时间线编辑器',exact=True).click()
                empty=page.get_by_role('dialog',name='时间线编辑器')
                expect(empty.locator('.timeline-edit-track')).to_have_count(1)
                assert empty.locator('.timeline-track-panel').bounding_box()['height']==366
                page.set_viewport_size(dict(width=1100,height=600))
                assert empty.locator('.timeline-track-panel').bounding_box()['height']==270
                page.set_viewport_size(dict(width=1600,height=1000))
                empty.get_by_role('button',name='关闭时间线编辑器',exact=True).click()
                def connect(identity):
                    card(identity).hover();a=card(identity).locator('.node-port--out').bounding_box();z=card(nid).locator('.node-port--in').bounding_box()
                    page.mouse.move(a['x']+a['width']/2,a['y']+a['height']/2);page.mouse.down()
                    page.mouse.move(z['x']+z['width']/2,z['y']+z['height']/2,steps=12);page.mouse.up()
                for source,code in [(long,'SUBTITLE_TOO_LONG'),(multi,'SUBTITLE_LAYOUT_OVERFLOW')]:
                    with page.expect_response(timeline_response) as response:connect(source)
                    assert response.value.json()['error']['code']==code
                    expect(page.get_by_role('button',name='取消未发送操作',exact=True)).to_have_count(0)
                with page.expect_response(timeline_response) as response:connect(valid)
                assert response.value.json()['outcome']=='applied'
                eventually(lambda:read(c,pid,nid),lambda q:len(q['subtitle']['data']['cues'])==1)
                card(nid).get_by_role('button',name='进入时间线编辑器',exact=True).click()
                e=page.get_by_role('dialog',name='时间线编辑器');e.get_by_role('button',name='画布节点',exact=True).click()
                for label in ['超限61字','超出两行']:
                    with page.expect_response(timeline_response) as response:e.get_by_role('button',name='添加'+label+'到时间线',exact=True).click()
                    assert response.value.json()['outcome']=='rejected'
                    page.wait_for_function('()=>!document.querySelector(".timeline-source-card button:disabled")')
                    expect(e.get_by_role('button',name='重试保存',exact=True)).to_have_count(0)
                    expect(e.get_by_role('button',name='添加合法短字幕到时间线',exact=True)).to_be_enabled()
                e.get_by_role('button',name='添加合法短字幕到时间线',exact=True).click()
                expect(e.locator('.timeline-edit-clip')).to_have_count(2)
                e.get_by_role('button',name='关闭时间线编辑器',exact=True).click();expect(e).to_have_count(0)
                assert len(read(c,pid,nid)['subtitle']['data']['cues'])==2
                assert not page.get_by_role('button',name='取消未发送操作',exact=True).count()
                assert errors==[]
            finally:b.close()
    finally:host.stop()
