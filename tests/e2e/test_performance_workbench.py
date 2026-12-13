"""Delay real receipts; inspect formal state through the CLI and reload the browser."""
from collections import Counter
import json
import subprocess
import sys
from io import BytesIO
import wave

from playwright.sync_api import expect,sync_playwright
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from .test_node_content import opened,settle,ROOT
from .test_canvas_references import create
from .test_node_search import node,command,version,upload
from .test_generation_panel import open_panel,panel


def drag(page,locator,dx,dy):
    box=locator.bounding_box();x,y=box['x']+90,box['y']+15
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+dx,y+dy,steps=8);page.mouse.up()


def test_delayed_layout_allows_continuous_same_and_other_node_drags_then_reload(tmp_path):
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    held=[]
    try:
        client=LocalClient();pid=client.enter_workspace()['workspace']['projectId']
        a=create(client,pid,'text',250,150);b=create(client,pid,'image',850,150)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                target=page.locator(f'.react-flow__node[data-id="{a}"]');other=page.locator(f'.react-flow__node[data-id="{b}"]')
                def hold(route):
                    if route.request.post_data_json.get('command')=='canvas.layout':held.append((route,route.fetch()))
                    else:route.continue_()
                page.route('**/api/v1/commands',hold)
                drag(page,target,60,20)
                for _ in range(100):
                    if held:break
                    page.wait_for_timeout(20)
                assert len(held)==1
                page.wait_for_timeout(1000)  # A full second with an accepted, outstanding receipt.
                expect(target).to_have_class(__import__('re').compile(r'\bdraggable\b'))
                before=target.bounding_box();drag(page,target,40,10);after=target.bounding_box()
                assert abs(after['x']-before['x']-40)<1 and abs(after['y']-before['y']-10)<1
                drag(page,other,35,15)
                # Receipt 1 must not pull the first node back or overwrite node 2.
                route,response=held.pop(0);route.fulfill(response=response);page.unroute('**/api/v1/commands',hold)
                settle(page)
                page.wait_for_function('()=>!Object.keys(localStorage).some(k=>k.startsWith("opendirector:layout:v1:"))')
                assert node(client,pid,a)['presentation']['x']==350
                assert node(client,pid,a)['presentation']['y']==180
                assert node(client,pid,b)['presentation']['x']==885
                assert node(client,pid,b)['presentation']['y']==165
                final=client.snapshot(pid);page.reload();settle(page)
                assert client.snapshot(pid)==final
                delta=subprocess.run([sys.executable,'-m','opendirector_cli','query','--file','-'],input=json.dumps({
                    'contractVersion':1,'projectId':pid,'query':'project.delta','payload':{'after':final['changeCursor']}}),
                    capture_output=True,text=True,timeout=30)
                assert delta.returncode==0,(delta.stdout,delta.stderr)
                assert json.loads(delta.stdout)['status']=='ok'
                box=page.locator(f'.react-flow__node[data-id="{a}"]').bounding_box()
                assert abs(box['x']-350)<1
                assert errors==[]
                page.screenshot(path=str(tmp_path/'continuous-layout.png'))
            finally:
                for route,response in held:
                    try:route.fulfill(response=response)
                    except Exception:pass
                browser.close()
    finally:host.stop(timeout=20)


def test_layout_does_not_invalidate_model_task_or_search_reads_and_esc_saves_prompt(tmp_path):
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        client=LocalClient();pid=client.enter_workspace()['workspace']['projectId'];nid=create(client,pid,'text',350,140)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);requests=Counter()
                def count(req):
                    if req.method=='POST' and req.url.endswith('/query'):requests[req.post_data_json['query']]+=1
                page.on('request',count)
                dialog,editor=open_panel(page,nid);editor.fill('性能优化保留提示词');editor.press('Escape');settle(page)
                assert client.query({'contractVersion':1,'projectId':pid,'query':'generation.get','payload':{'nodeId':nid}})['spec']['promptParts']==[{'type':'text','text':'性能优化保留提示词'}]
                page.get_by_role('button',name='任务',exact=True).click();expect(page.locator('#tasks-panel')).to_be_visible()
                expect(page.get_by_text('当前画布暂无任务',exact=True)).to_be_visible()
                initial=requests.copy();current=node(client,pid,nid)
                command(client,pid,'canvas.layout',{'nodes':[{'nodeId':nid,'x':390,'y':140}],'groups':[]},[version(current)])
                page.wait_for_timeout(500)
                assert requests['job.list']==initial['job.list'] and requests['generation.catalog']==initial['generation.catalog']
                page.get_by_role('button',name='搜索',exact=True).click();expect(page.locator('.search-result-info')).to_have_count(1)
                initial=requests.copy();current=node(client,pid,nid)
                command(client,pid,'canvas.layout',{'nodes':[{'nodeId':nid,'x':420,'y':140}],'groups':[]},[version(current)])
                page.wait_for_timeout(500);assert requests['node.search']==initial['node.search']
                command(client,pid,'node.rename',{'nodeId':nid,'title':'已更新'},[version(node(client,pid,nid))])
                expect(page.locator('.search-result-info strong')).to_have_text('已更新')
                assert requests['node.search']==initial['node.search']+1
                assert requests['project.snapshot']==0 and requests['project.delta']>0
                (tmp_path/'query-counts.json').write_text(json.dumps(requests,indent=2))
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_viewport_culling_preserves_playing_and_paused_media_sessions():
    body=BytesIO()
    with wave.open(body,'wb') as output:
        output.setparams((1,2,8000,0,'NONE','not compressed'));output.writeframes(b'\0\0'*(8000*15))
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        client=LocalClient();pid=client.enter_workspace()['workspace']['projectId'];nid=create(client,pid,'audio',350,150)
        upload(client,pid,nid,'audio','sample.wav',body.getvalue())
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);card=page.get_by_test_id('canvas-node-'+nid)
                card.hover();card.get_by_role('button',name='播放',exact=True).click()
                page.wait_for_function('()=>!document.querySelector("audio").paused')
                page.evaluate('window.savedPlayer=document.querySelector("audio")')
                page.get_by_role('button',name='平移工具',exact=True).click()
                # Leaving a media control pauses it under the existing hover policy.
                # Resume off-node to isolate culling from that separate policy.
                page.evaluate('savedPlayer.play()')
                page.mouse.move(1100,750);page.mouse.down();page.mouse.move(1550,750,steps=10);page.mouse.up()
                assert page.evaluate('savedPlayer.isConnected&&!savedPlayer.paused')
                page.evaluate('savedPlayer.pause();savedPlayer.currentTime=2')
                page.wait_for_function('savedPlayer.currentTime===2')
                page.mouse.move(1000,750);page.mouse.down();page.mouse.move(1550,750,steps=10);page.mouse.up()
                assert page.evaluate('savedPlayer.isConnected&&savedPlayer.paused&&savedPlayer.currentTime===2')
                page.get_by_role('button',name='适应视图',exact=True).click()
                assert card.locator('audio').evaluate('el=>el===savedPlayer&&el.currentTime===2')
            finally:browser.close()
    finally:host.stop(timeout=20)
