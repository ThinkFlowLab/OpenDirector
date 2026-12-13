"""Bounded long-timeline view; setup writes fixtures, interaction stays read-only."""
from copy import deepcopy
from uuid import uuid4
from time import monotonic
from playwright.sync_api import expect,sync_playwright
from opendirector_local.bootstrap import create_runtime
from opendirector_cli.client import LocalClient
from .test_timeline_editor import read,edit
from .test_node_content import command,png,opened
from .test_node_toolbar import imported
from ..integration.test_task_closure import TaskHost


def test_long_timeline_zoom_seek_and_scroll_do_not_save_or_refetch_plan(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];image=imported(c,pid,'image',png(320,180),'source.png',80,350)
        nid=command(c,pid,'timeline.create',{'position':{'x':600,'y':500}},[])['location']['nodeId'];edit(c,pid,nid,{'key':'add','sourceNodeId':image})
        # Seed 250 independently identified formal clips without 250 serialized UI gestures.
        from opendirector_connection.control import HostControl
        HostControl().stop(timeout=20);host.process.wait(timeout=10)
        r=create_runtime()
        try:
            from opendirector_backend.modules.timeline.service import _version
            with r.projects.open(pid).transaction() as tx:
                doc=next(d for d in tx.snapshot()['editorDocuments'] if d['ownerNodeId']==nid and d['kind']=='timeline')
                data=deepcopy(doc['data']);source=data['visualTrack']['clips'][0]
                data['visualTrack']['clips']=[{**deepcopy(source),'id':str(uuid4())} for _ in range(250)]
                updated={**doc,'data':data,'revision':doc['revision']+1};tx.update('editorDocuments',updated,doc['revision']);_version(tx,updated,str(uuid4()))
        finally:r.archives.close();r.processes.shutdown();r.projects.close_all()
        c=host.start()
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));queries=[]
                page.on('request',lambda req:queries.append(req.post_data_json.get('query')) if req.url.endswith('/api/v1/query') and req.method=='POST' else None)
                began=monotonic();page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click();editor=page.get_by_role('dialog',name='时间线编辑器');expect(editor.locator('.timeline-edit-clip')).to_have_count(250,timeout=15000)
                assert monotonic()-began<15
                before=read(c,pid,nid);query_count=queries.count('timeline.plan')
                editor.get_by_role('slider',name='时间线视图缩放').fill('180');editor.get_by_role('slider',name='时间线播放进度').fill(str(700*35280000));editor.locator('.timeline-track-scroll').evaluate('(el)=>{el.scrollLeft=100000}')
                expect(editor.locator('.timeline-screen>img')).to_be_visible();editor.get_by_role('button',name='适配全部',exact=True).click();page.wait_for_timeout(100)
                geometry=editor.locator('.timeline-track-scroll').evaluate('el=>({client:el.clientWidth,scroll:el.scrollWidth,content:el.querySelector(".timeline-track-content").offsetWidth})')
                assert geometry['scroll']<=geometry['client']+2,geometry
                page.wait_for_timeout(100)
                assert read(c,pid,nid)==before and queries.count('timeline.plan')==query_count and errors==[]
            finally:browser.close()
    finally:host.stop()
