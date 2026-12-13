"""Isolated real browser forecasts, official saved geometry and reload."""
from uuid import uuid4

from playwright.sync_api import sync_playwright,expect
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from .test_node_content import ROOT,opened,settle
from .test_canvas_references import create
from .test_generation_panel import open_panel,panel


def test_blank_adapter_geometry_projects_live_then_saves_and_reopens(tmp_path):
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        client=LocalClient(timeout=30);pid=client.enter_workspace()['workspace']['projectId']
        client.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),
            'expectedRevision':client.model_list()['revision'],'config':{'id':None,'kind':'image','providerId':'minimax',
            'modelName':'MiniMax-H3-Image','keyAction':'replace','apiKey':'isolated-size-test-key'},'testToken':None})
        image=create(client,pid,'image',350,120);video=create(client,pid,'video',1700,120)
        initial=client.snapshot(pid);blank=next(n for n in initial['nodes'] if n['id']==image)
        assert abs(blank['presentation']['width']-409.6)<1e-6
        v=next(n for n in initial['nodes'] if n['id']==video)
        assert abs(v['presentation']['width']/v['presentation']['height']-16/9)<1e-9
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                dialog,_=open_panel(page,image)
                expect(dialog.get_by_role('button',name='图片参数',exact=True)).to_be_visible()
                dialog.get_by_role('button',name='图片参数',exact=True).click()
                page.get_by_role('group',name='画面比例',exact=True).get_by_role('button',name='16:9',exact=True).click()
                page.get_by_role('group',name='分辨率',exact=True).get_by_role('button',name='2K',exact=True).click()
                page.wait_for_function('id=>Math.abs(document.querySelector(`[data-node-id="${id}"] .node-card-body`).getBoundingClientRect().width-1088)<1',arg=image)
                # The local projection is not a formal save.
                assert next(n for n in client.snapshot(pid)['nodes'] if n['id']==image)['presentation']==blank['presentation']
                page.keyboard.press('Escape');page.keyboard.press('Escape')
                expect(panel(page)).to_have_count(0);settle(page)
                final=next(n for n in client.snapshot(pid)['nodes'] if n['id']==image)
                assert abs(final['presentation']['width']-1088)<1e-6
                assert abs(final['presentation']['height']-614.4)<1e-6
                assert final['presentation']['x']==blank['presentation']['x'] and final['currentResultVersionId'] is None
                page.reload();settle(page)
                page.wait_for_function('id=>Math.abs(document.querySelector(`[data-node-id="${id}"] .node-card-body`).getBoundingClientRect().width-1088)<1',arg=image)
                assert errors==[]
                page.screenshot(path=str(tmp_path/'blank-size-live-and-saved.png'))
            finally:browser.close()
    finally:host.stop(timeout=30)
