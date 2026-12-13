"""Real canvas cards, atomic layout commands, external synchronization and durable reload."""
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect,sync_playwright

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover,request_json

ROOT=Path(__file__).resolve().parents[2]


def submit(client,project,name,payload,records=()):
    return client.submit({'contractVersion':1,'projectId':project,'operationId':str(uuid4()),'command':name,
        'expectedVersions':[{'objectType':kind,'id':r['id'],'revision':r['revision']} for kind,r in records],'payload':payload})


def settle(page):
    expect(page.locator('.project-sync-status')).to_have_text('已同步',timeout=15000)
    choice=page.get_by_role('region',name='选择创作起点',exact=True)
    if choice.count():choice.get_by_role('button',name='从画布开始').click()
    expect(page.get_by_role('navigation',name='创作工具').get_by_role('button',name='文本',exact=True)).to_be_enabled()


def context_action(page,target,name):
    # Exercise the context menu after leaving the separate generation editor.
    generation=page.get_by_role('dialog',name='节点生成配置',exact=True)
    if generation.count():
        page.keyboard.press('Escape');expect(generation).to_have_count(0)
    box=target.bounding_box()
    page.mouse.click(box['x']+min(70,box['width']/2),box['y']+min(20,box['height']/2),button='right')
    page.get_by_role('menu',name='节点操作菜单').get_by_role('menuitem',name=name,exact=True).click()


def snapshot(client,identity):
    return client.snapshot(identity)


def test_four_node_cards_create_layout_groups_delete_and_reload():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=browser.new_page(viewport={'width':1440,'height':1000});errors=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url']);settle(page)
                client=LocalClient();identity=client.workspace()['projectId']
                for i,(kind,title) in enumerate([('text','文本'),('image','图片'),('video','视频'),('audio','音频')]):
                    if i==0:page.get_by_role('navigation',name='创作工具').get_by_role('button',name=title,exact=True).click()
                    elif i==1:
                        page.mouse.dblclick(1100,730);page.get_by_role('menu',name='添加节点').get_by_role('menuitem',name=title,exact=True).click()
                    else:
                        page.mouse.click(380 if i==2 else 1100,350,button='right')
                        page.get_by_role('menu',name='添加节点').get_by_role('menuitem',name=title,exact=True).click()
                    expect(page.locator(f'[data-node-kind="{kind}"]')).to_have_count(1);settle(page)
                assert page.get_by_role('button',name='主体',exact=True).count()==0
                state=snapshot(client,identity);image=next(n for n in state['nodes'] if n['kind']=='image')
                card=page.get_by_test_id('canvas-node-'+image['id'])
                # Rename via title; a concurrent rename preserves the local draft until an explicit rebase.
                card.locator('.node-card-heading').dblclick()
                title_input=card.get_by_role('textbox',name='节点名称');title_input.fill('镜头参考')
                expect(page.get_by_role('dialog',name='重命名节点')).to_have_count(0)
                output=ROOT/'.local/m2-01';output.mkdir(parents=True,exist_ok=True)
                page.screenshot(path=str(output/'rename-node-inline.png'))
                title_input.press('Enter');expect(title_input).to_have_count(0);settle(page)
                expect(card.locator('.node-card-heading')).to_have_text('镜头参考')
                before=next(n for n in snapshot(client,identity)['nodes'] if n['id']==image['id'])
                box=card.bounding_box();page.mouse.move(box['x']+90,box['y']+22);page.mouse.down();page.mouse.move(box['x']+160,box['y']+67,steps=8);page.mouse.up();settle(page)
                after=next(n for n in snapshot(client,identity)['nodes'] if n['id']==image['id'])
                assert round(after['presentation']['x']-before['presentation']['x'])==70
                assert round(after['presentation']['y']-before['presentation']['y'])==45
                # Only text exposes resizers. Size changes save content-frame dimensions, excluding the external title.
                expect(card.locator('.react-flow__resize-control')).to_have_count(0)
                text=next(n for n in state['nodes'] if n['kind']=='text');text_card=page.get_by_test_id('canvas-node-'+text['id'])
                text_card.click()
                handle=page.locator(f'.react-flow__node[data-id="{text["id"]}"] .react-flow__resize-control.bottom.right.handle')
                expect(handle).to_be_visible();rect=handle.bounding_box();page.mouse.move(rect['x']+rect['width']/2,rect['y']+rect['height']/2)
                page.mouse.down();page.mouse.move(rect['x']+rect['width']/2+50,rect['y']+rect['height']/2+30,steps=6);page.mouse.up();settle(page)
                sized_text=next(n for n in snapshot(client,identity)['nodes'] if n['id']==text['id'])
                assert round(sized_text['presentation']['width'])==350 and round(sized_text['presentation']['height'])==330
                card.click();sized=next(n for n in snapshot(client,identity)['nodes'] if n['id']==image['id'])
                context_action(page,card,'锁定内容');settle(page)
                expect(card.locator('.node-lock')).to_be_visible()
                card.click(button='right');expect(page.get_by_role('menuitem',name='删除选中节点',exact=True)).to_be_disabled();page.keyboard.press('Escape')
                # Layout remains editable while content is locked.
                box=card.bounding_box();page.mouse.move(box['x']+90,box['y']+22);page.mouse.down();page.mouse.move(box['x']+100,box['y']+42,steps=5);page.mouse.up();settle(page)
                locked=next(n for n in snapshot(client,identity)['nodes'] if n['id']==image['id'])
                assert locked['locked'] and round(locked['presentation']['x']-sized['presentation']['x'])==10
                context_action(page,card,'解锁内容');settle(page)
                # Select two separated nodes and form a group without changing world coordinates.
                text=next(n for n in state['nodes'] if n['kind']=='text');text_card=page.get_by_test_id('canvas-node-'+text['id'])
                text_card.click();card.click(modifiers=['Shift'])
                expect(page.get_by_role('navigation',name='节点操作')).to_have_count(0)
                context_action(page,card,'将选中节点分组');settle(page)
                grouped=snapshot(client,identity);assert len(grouped['groups'])==1
                group=grouped['groups'][0];frame=page.get_by_test_id('canvas-group-'+group['id'])
                expect(frame).to_be_visible();header=frame.locator('.group-heading');box=header.bounding_box()
                page.mouse.move(box['x']+100,box['y']+20);page.mouse.down();page.mouse.move(box['x']+135,box['y']+45,steps=6);page.mouse.up();settle(page)
                moved=snapshot(client,identity)['groups'][0]
                assert round(moved['position']['x']-group['position']['x'])==35
                assert round(moved['position']['y']-group['position']['y'])==25
                context_action(page,header,'解散分组');settle(page)
                assert not snapshot(client,identity)['groups'] and len(snapshot(client,identity)['nodes'])==4
                # External CLI transport updates the same cards through SSE.
                record=next(n for n in snapshot(client,identity)['nodes'] if n['id']==text['id'])
                receipt=submit(client,identity,'node.rename',{'nodeId':record['id'],'title':'外部修改'},[('node',record)])
                assert receipt['outcome']=='applied'
                expect(text_card.locator('.node-card-heading')).to_have_text('外部修改')
                text_card.click();page.keyboard.press('Delete')
                expect(page.get_by_role('dialog',name='删除节点')).to_have_count(0)
                expect(page.locator('.notification-message').filter(has_text='已删除 1 个节点')).to_be_visible()
                page.screenshot(path=str(output/'delete-nodes-notification.png'));settle(page)
                expect(text_card).to_have_count(0);assert len(snapshot(client,identity)['nodes'])==3
                page.reload();settle(page);expect(page.locator('[data-node-id]')).to_have_count(3)
                output=ROOT/'.local/m2-01';output.mkdir(parents=True,exist_ok=True);page.screenshot(path=str(output/'node-cards.png'))
                assert errors==[]
            finally:
                output=ROOT/'.local/m2-01';output.mkdir(parents=True,exist_ok=True)
                page.screenshot(path=str(output/'debug-canvas.png'))
                browser.close()
    finally:host.stop(timeout=20)


def test_canvas_conflicts_uncertain_receipts_and_project_boundaries():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=browser.new_page(viewport={'width':1440,'height':1000});errors=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url']);settle(page)
                client=LocalClient();identity=client.workspace()['projectId']
                page.get_by_role('navigation',name='创作工具').get_by_role('button',name='文本',exact=True).click();settle(page)
                expect(page.locator('[data-node-id]')).to_have_count(1)
                record=snapshot(client,identity)['nodes'][0];card=page.get_by_test_id('canvas-node-'+record['id'])
                card.locator('.node-card-heading').dblclick()
                title_input=card.get_by_role('textbox',name='节点名称');title_input.fill('我的输入')
                assert submit(client,identity,'node.rename',{'nodeId':record['id'],'title':'来自 CLI'},[('node',record)])['outcome']=='applied'
                expect(page.locator('.notification-message').filter(has_text='名称已被其他入口修改')).to_be_visible()
                expect(title_input).to_have_value('我的输入');expect(title_input).to_have_attribute('aria-invalid','true')
                title_input.press('Enter');assert snapshot(client,identity)['nodes'][0]['title']=='来自 CLI'
                card.get_by_role('button',name='以最新状态继续编辑').click()
                title_input.press('Enter');expect(title_input).to_have_count(0);settle(page)
                expect(card.locator('.node-card-heading')).to_have_text('我的输入')
                # An external edit preserves our unsent intention until an explicit discard.
                box=card.bounding_box();page.mouse.move(box['x']+80,box['y']+22);page.mouse.down();page.mouse.move(box['x']+110,box['y']+42,steps=4)
                record=snapshot(client,identity)['nodes'][0]
                assert submit(client,identity,'node.move',{'nodeId':record['id'],'x':250,'y':200},[('node',record)])['outcome']=='applied'
                page.mouse.move(box['x']+150,box['y']+62,steps=4);page.mouse.up()
                expect(page.get_by_role('button',name='放弃未保存布局',exact=True)).to_be_visible()
                record=snapshot(client,identity)['nodes'][0];assert record['presentation']['x']==250 and record['presentation']['y']==200
                expect(card).to_have_css('width','300px')
                page.get_by_role('button',name='放弃未保存布局',exact=True).click();settle(page)
                page.reload();settle(page)
                # A lost post-commit response retains the exact creation request across reloads and reconciles once.
                commands=[]
                def lose_after_commit(route):
                    commands.append(route.request.post_data_json)
                    route.fetch();route.abort('failed')
                page.route('**/api/v1/commands',lose_after_commit)
                page.get_by_role('navigation',name='创作工具').get_by_role('button',name='图片',exact=True).click()
                expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
                page.unroute('**/api/v1/commands',lose_after_commit)
                assert len(snapshot(client,identity)['nodes'])==2 and len(commands)==1
                page.reload();expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
                page.get_by_role('button',name='核对结果',exact=True).click();settle(page)
                expect(page.locator('[data-node-id]')).to_have_count(2);assert len(snapshot(client,identity)['nodes'])==2
                # Both project selection and host restart restore authoritative nodes rather than an old canvas array.
                page.get_by_role('button',name='画布菜单').click();page.get_by_test_id('create-project').click()
                page.get_by_role('region',name='选择创作起点',exact=True).get_by_role('button',name='从画布开始').click();settle(page)
                expect(page.locator('[data-node-id]')).to_have_count(0)
                second=client.workspace()['projectId'];assert second!=identity
                page.get_by_role('button',name='画布菜单').click()
                original=next(n for n in client.workspace()['projects'] if n['id']==identity)
                page.get_by_role('menuitemradio',name=original['name'],exact=True).click();settle(page)
                expect(page.locator('[data-node-id]')).to_have_count(2)
                host.stop(timeout=20);host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
                page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url']);settle(page)
                expect(page.locator('[data-node-id]')).to_have_count(2)
                assert errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_zoomed_creation_box_selection_atomic_move_and_delete_recheck():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=browser.new_page(viewport={'width':1440,'height':1000});errors=[];commands=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.on('request',lambda r:commands.append(r.post_data_json) if r.url.endswith('/commands') else None)
                page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url']);settle(page)
                client=LocalClient();identity=client.workspace()['projectId']
                page.get_by_role('combobox',name='当前缩放比例').select_option('50')
                canvas=page.get_by_test_id('workspace-canvas')
                expect(canvas).to_have_attribute('data-viewport-zoom','0.5')
                placements={}
                for title,x in [('文本',550),('图片',1000)]:
                    placements[title]=canvas.evaluate('(el)=>({x:Number(el.dataset.viewportX),y:Number(el.dataset.viewportY),zoom:Number(el.dataset.viewportZoom)})')
                    page.mouse.click(x,450,button='right');page.get_by_role('menuitem',name=title,exact=True).click();settle(page)
                expect(page.locator('[data-node-id]')).to_have_count(2)
                state=snapshot(client,identity)
                for kind,x in [('text',550),('image',1000)]:
                    viewport=placements['文本' if kind=='text' else '图片']
                    node=next(n for n in state['nodes'] if n['kind']==kind)
                    assert abs(node['presentation']['x']-((x-viewport['x'])/.5-node['presentation']['width']/2))<.01
                    assert abs(node['presentation']['y']-((450-viewport['y'])/.5-node['presentation']['height']/2))<.01
                # Box selection does not change the viewport, and a multi-drag is one atomic command.
                page.mouse.move(420,360);page.mouse.down();page.mouse.move(1120,530,steps=12);page.mouse.up()
                expect(page.locator('.react-flow__node.selected')).to_have_count(2)
                box=page.locator('.react-flow__nodesselection-rect').bounding_box()
                page.mouse.move(box['x']+100,box['y']+30);page.mouse.down();page.mouse.move(box['x']+130,box['y']+50,steps=5);page.mouse.up();settle(page)
                after=snapshot(client,identity)
                for old in state['nodes']:
                    node=next(n for n in after['nodes'] if n['id']==old['id'])
                    assert round(node['presentation']['x']-old['presentation']['x'])==60
                    assert round(node['presentation']['y']-old['presentation']['y'])==40
                moves=[c for c in commands if c['command']=='canvas.layout'];assert len(moves)==1 and len(moves[0]['payload']['nodes'])==2
                # Freeze the preflight result, then change a dependency before submission.
                def change_after_preview(route):
                    if route.request.post_data_json.get('query')!='nodes.delete_preview':route.continue_();return
                    response=route.fetch()
                    node=after['nodes'][0]
                    assert submit(client,identity,'node.set_lock',{'nodeId':node['id'],'locked':True},[('node',node)])['outcome']=='applied'
                    route.fulfill(response=response)
                page.route('**/api/v1/query',change_after_preview)
                context_action(page,page.locator('[data-node-id]').first,'删除选中节点')
                expect(page.get_by_role('dialog',name='删除节点')).to_have_count(0)
                expect(page.locator('.notification-message').filter(has_text='节点已变化，本次未删除，请重试。')).to_be_visible()
                page.unroute('**/api/v1/query',change_after_preview);settle(page)
                page.get_by_test_id('workspace-canvas').focus();page.keyboard.press('Delete')
                expect(page.locator('.notification-message').filter(has_text='节点或关联节点已锁定，请先解锁。')).to_be_visible()
                assert len(snapshot(client,identity)['nodes'])==2 and errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)
