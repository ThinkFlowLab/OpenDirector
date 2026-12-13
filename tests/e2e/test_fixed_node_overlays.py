"""Fixed node anchors, real canvas clipping and independently bounded temporary menus."""
from playwright.sync_api import expect,sync_playwright

from ..integration.test_task_closure import TaskHost
from .test_canvas_references import create
from .test_generation_panel import open_panel
from .test_node_content import opened
from .test_video_generation import configure


def pan(page,dx,dy,x=1350,y=700):
    page.mouse.move(x,y);page.mouse.down(button='middle')
    page.mouse.move(x+dx,y+dy,steps=12);page.mouse.up(button='middle')


def assert_anchored(card,tools,panel,scale=1):
    node,toolbar,generation=card.bounding_box(),tools.bounding_box(),panel.bounding_box()
    assert abs(toolbar['x']+toolbar['width']/2-node['x']-node['width']/2)<1
    assert abs(toolbar['y']+toolbar['height']-node['y']+8*scale)<1
    assert abs(toolbar['height']-38*scale)<1
    assert abs(generation['x']+generation['width']/2-node['x']-node['width']/2)<1
    assert abs(generation['y']-node['y']-node['height']-18*scale)<1
    assert abs(generation['width']-720*scale)<1 and abs(generation['height']-280*scale)<1
    assert tools.evaluate('(el)=>el.scrollWidth<=el.clientWidth+1&&el.scrollHeight<=el.clientHeight+1')


def test_fixed_overlays_clip_at_canvas_edges_without_saving_or_losing_the_draft(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.video_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId']
        nid=create(client,pid,'text',450,150)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];commands=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.on('request',lambda req:commands.append(req.post_data_json) if req.url.endswith('/api/v1/commands') else None)
                # Exercise a canvas with all four edges inside the browser window.
                canvas=page.get_by_test_id('workspace-canvas')
                canvas.evaluate('(el)=>el.style.inset="80px 80px 90px 60px"')
                card=page.get_by_test_id('canvas-node-'+nid)
                panel,prompt=open_panel(page,nid);tools=page.get_by_role('toolbar',name='节点工具栏')
                prompt.fill('移出视角后保留的提示词');before=client.snapshot(pid)
                assert_anchored(card,tools,panel)
                # Bottom and right edges clip the fixed-size panel, rather than moving it inward.
                pan(page,550,100,x=900,y=500);assert_anchored(card,tools,panel)
                box=panel.bounding_box();bounds=canvas.bounding_box()
                assert box['x']+box['width']>bounds['x']+bounds['width']
                assert box['y']+box['height']>bounds['y']+bounds['height']
                assert page.evaluate('''()=>![{x:1540,y:750},{x:1000,y:940}].some(p=>
                    document.elementFromPoint(p.x,p.y)?.closest('.generation-panel'))''')
                # Move across the left and top boundaries; toolbar height and node offsets stay fixed.
                pan(page,-1100,-230,x=1400,y=500);assert_anchored(card,tools,panel)
                partial=64-tools.bounding_box()['y']
                pan(page,0,partial);assert_anchored(card,tools,panel)
                box=panel.bounding_box();assert box['x']<bounds['x']
                assert tools.bounding_box()['y']<bounds['y']
                assert page.evaluate('''()=>![{x:30,y:500},{x:110,y:65}].some(p=>
                    document.elementFromPoint(p.x,p.y)?.closest('.generation-panel,.node-toolbar'))''')
                hit=tools.evaluate('''el=>{const r=el.getBoundingClientRect(),point=document.elementFromPoint(r.left+r.width/2,85);
                    return {top:r.top,bottom:r.bottom,x:r.left+r.width/2,inside:el.contains(point),hit:point?.outerHTML.slice(0,300),clip:getComputedStyle(el).clipPath}}''')
                assert hit['top']<80<hit['bottom'] and hit['inside'],hit
                pan(page,550,130-partial,x=700,y=800);assert_anchored(card,tools,panel)
                expect(prompt).to_have_text('移出视角后保留的提示词')
                # Canvas zoom scales both overlays without imposing a viewport-dependent size.
                zoom=page.get_by_role('combobox',name='当前缩放比例',exact=True)
                for value in ['50','200','400','100']:
                    zoom.select_option(value);expect(panel).to_have_attribute('data-canvas-zoom',str(int(value)/100).removesuffix('.0'))
                    assert_anchored(card,tools,panel,int(value)/100)
                assert client.snapshot(pid)==before and commands==[] and errors==[]
                page.screenshot(path=str(tmp_path/'fixed-node-overlays.png'))
            finally:browser.close()
    finally:host.stop()


def test_assistant_clips_fixed_panels_but_expanded_and_temporary_menus_still_fit(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.video_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];configure(client,'MiniMax-H3')
        nid=create(client,pid,'video',750,100)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(browser);errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                page.get_by_role('button',name='与 AI 对话',exact=True).click()
                assistant=page.locator('.assistant-panel.is-open');expect(assistant).to_be_visible()
                page.wait_for_function('()=>Number(getComputedStyle(document.querySelector(".assistant-panel.is-open")).opacity)>.99')
                card=page.get_by_test_id('canvas-node-'+nid);panel,prompt=open_panel(page,nid)
                tools=page.get_by_role('toolbar',name='节点工具栏');assert_anchored(card,tools,panel)
                before=client.snapshot(pid)
                assert panel.bounding_box()['x']+panel.bounding_box()['width']>assistant.bounding_box()['x']
                assert panel.evaluate('''el=>{const a=document.querySelector('.assistant-panel').getBoundingClientRect(),r=el.getBoundingClientRect();
                    return !document.elementFromPoint(a.left+10,r.top+40)?.closest('.generation-panel')}''')
                # Parameter and model popovers can escape their parent panel but fit the usable canvas.
                for button,label in [('视频参数','视频参数选择'),('生成模型','生成模型选择')]:
                    panel.get_by_role('button',name=button,exact=True).click();menu=panel.get_by_label(label,exact=True)
                    expect(menu).to_be_visible()
                    box=menu.bounding_box();assert box['x']>=15 and box['x']+box['width']<=assistant.bounding_box()['x']-15
                    assert box['y']>=15 and box['y']+box['height']<=985
                    assert menu.evaluate('''el=>{const r=el.getBoundingClientRect();return el.contains(document.elementFromPoint(r.left+20,r.top+20))}''')
                    prompt.press('Escape')
                panel.get_by_role('button',name='添加生成参考',exact=True).click()
                picker=page.get_by_role('dialog',name='选择生成参考',exact=True);expect(picker).to_be_visible()
                assert picker.bounding_box()['x']+picker.bounding_box()['width']<=assistant.bounding_box()['x']-15
                picker.press('Escape')
                # Resizing the assistant changes the clip boundary, not the normal panel's anchor.
                handle=page.locator('.assistant-resize-handle');box=handle.bounding_box()
                page.mouse.move(box['x']+3,box['y']+100);page.mouse.down();page.mouse.move(box['x']-120,box['y']+100,steps=10);page.mouse.up()
                assert_anchored(card,tools,panel)
                # Pan back into view to reach the fixed right-hand expand control.
                expand=panel.get_by_role('button',name='放大生成面板').bounding_box()
                boundary=assistant.bounding_box()['x']
                pan(page,min(-300,boundary-30-expand['x']-expand['width']),0,x=boundary/2,y=850);assert_anchored(card,tools,panel)
                panel.get_by_role('button',name='放大生成面板').click();expect(panel).to_have_class('generation-panel is-expanded')
                box=panel.bounding_box();canvas=page.get_by_test_id('workspace-canvas').bounding_box()
                assert abs(box['x']+box['width']/2-(canvas['x']+assistant.bounding_box()['x'])/2)<1
                assert abs(box['y']+box['height']/2-canvas['y']-canvas['height']/2)<1
                assert box['x']+box['width']<=assistant.bounding_box()['x']-15
                page.keyboard.press('Escape');assert_anchored(card,tools,panel)
                assert client.snapshot(pid)==before and errors==[] and not (host.directory/'requests.jsonl').exists()
                page.screenshot(path=str(tmp_path/'fixed-overlays-assistant.png'))
            finally:browser.close()
    finally:host.stop()
