"""Delayed/uncertain HTTP against an isolated real Host, with actual browser gestures."""
import asyncio
from uuid import uuid4
import pytest

from playwright.async_api import async_playwright,expect
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover,request_json
from .test_node_content import ROOT


async def drag_empty(page,nid,side='out',release=True):
    """Exercise XYFlow's real drag-release branch, rather than clicking a port menu."""
    card=page.locator(f'[data-node-id="{nid}"]')
    await card.hover();port=card.locator(f'.node-port--{side}')
    await expect(port).to_have_attribute('aria-disabled','false')
    box=await port.bounding_box();x=box['x']+box['width']/2;y=box['y']+box['height']/2
    point=await page.evaluate('''({x,y,side})=>{
      for(const distance of [240,330,420])for(const dy of [0,190,-190,330,-330]){
        const p={x:x+(side==='out'?distance:-distance),y:y+dy};
        if(p.x<110||p.x>innerWidth-130||p.y<130||p.y>innerHeight-180)continue;
        if(document.elementFromPoint(p.x,p.y)?.classList.contains('react-flow__pane'))return p;
      }return null;
    }''',{'x':x,'y':y,'side':side})
    assert point,'no visible empty canvas drop target'
    await page.mouse.move(x,y);await page.mouse.down()
    await page.mouse.move(point['x'],point['y'],steps=12)
    preview=page.get_by_test_id('reference-connection-preview')
    await expect(preview).to_have_count(1)
    assert await preview.locator('.react-flow__connection-path').evaluate('el=>el.getTotalLength()')>20
    if release:
        await page.mouse.up()
        await expect(page.get_by_role('menu',name='添加下游节点' if side=='out' else '添加上游节点',exact=True)).to_be_visible()
    return point


def test_temporary_connected_chain_drag_and_late_selection(tmp_path):
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        client=LocalClient(timeout=30);pid=client.enter_workspace()['workspace']['projectId']
        bootstrap=request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url']
        async def exercise():
            async with async_playwright() as p:
                browser=await p.chromium.launch(channel='chromium',chromium_sandbox=True)
                try:
                    page=await browser.new_page(viewport={'width':2200,'height':1200});errors=[];requests=[]
                    page.on('pageerror',lambda e:errors.append(str(e)))
                    gate=asyncio.Event()
                    async def delay(route):
                        command=route.request.post_data_json;requests.append(command)
                        if command['command']=='node.create':await gate.wait()
                        await route.continue_()
                    await page.route('**/commands',delay)
                    await page.goto(bootstrap)
                    await expect(page.locator('.project-sync-status')).to_have_text('已同步')
                    choice=page.get_by_role('region',name='选择创作起点',exact=True)
                    if await choice.count():await choice.get_by_role('button',name='从画布开始').click()
                    await page.get_by_label('当前缩放比例',exact=True).select_option('50')
                    await page.locator('.creation-rail').get_by_role('button',name='文本',exact=True).click()
                    a=page.locator('[data-pending-creation]').last
                    await expect(a).to_be_visible();aid=await a.get_attribute('data-node-id')
                    assert len(client.snapshot(pid)['nodes'])==0
                    async def downstream(nid,kind):
                        await drag_empty(page,nid)
                        await page.get_by_role('menu',name='添加下游节点',exact=True).get_by_role('menuitem',name=kind,exact=True).click()
                        card=page.locator('[data-pending-creation]').last
                        return await card.get_attribute('data-node-id')
                    b=await downstream(aid,'图片');c=await downstream(b,'视频')
                    await expect(page.locator('[data-pending-creation]')).to_have_count(3)
                    await expect(page.locator('[data-reference-id]')).to_have_count(2)
                    assert len(requests)==1 and requests[0]['command']=='node.create'
                    records=await page.evaluate("()=>Object.entries(localStorage).filter(([k])=>k.startsWith('opendirector:canvas-intents:')).map(([,v])=>JSON.parse(v))")
                    assert len(records)==1
                    assert all(set(i['connection'])=={'anchorNodeId','direction'} for i in records[0]['items'] if i.get('connection'))
                    # Move a placeholder while its immutable original request is held.
                    box=await page.locator(f'[data-node-id="{aid}"] .node-card-heading').bounding_box()
                    await page.mouse.move(box['x']+55,box['y']+12);await page.mouse.down()
                    await page.mouse.move(box['x']+120,box['y']+57,steps=6);await page.mouse.up()
                    await page.locator('.react-flow__pane').click(position={'x':900,'y':900})
                    gate.set()
                    await expect(page.locator('[data-pending-creation]')).to_have_count(0,timeout=20000)
                    await expect(page.locator('.project-sync-status')).to_have_text('已同步',timeout=20000)
                    final=client.snapshot(pid)
                    assert len(final['nodes'])==3 and len(final['references'])==2
                    assert [r['command'] for r in requests].count('node.create')==1
                    assert [r['command'] for r in requests].count('node.create_connected')==2
                    actual_a=next(n for n in final['nodes'] if n['kind']=='text')
                    assert actual_a['presentation']['x']>requests[0]['payload']['position']['x']+100
                    assert not await page.locator('.creation-card.is-selected').count()
                    assert all(r['payload'].get('anchorNodeId') not in [aid,b,c] for r in requests)
                    assert errors==[]
                    await page.screenshot(path=str(tmp_path/'continuous-create-connect.png'))
                finally:gate.set();await browser.close()
        asyncio.run(exercise())
    finally:host.stop(timeout=30)


def test_reload_reconciles_original_create_before_resuming_dependants(tmp_path):
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        client=LocalClient(timeout=30);pid=client.enter_workspace()['workspace']['projectId']
        bootstrap=request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url']
        async def exercise():
            async with async_playwright() as p:
                browser=await p.chromium.launch(channel='chromium',chromium_sandbox=True)
                try:
                    page=await browser.new_page(viewport={'width':1800,'height':1100});gate=asyncio.Event();commands=[];errors=[]
                    page.on('pageerror',lambda e:errors.append(str(e)))
                    async def unknown(route):
                        c=route.request.post_data_json;commands.append(c)
                        if c['command']=='node.create':
                            await gate.wait();await route.fetch();await route.abort('failed')
                        else:await route.continue_()
                    await page.route('**/commands',unknown);await page.goto(bootstrap)
                    await expect(page.locator('.project-sync-status')).to_have_text('已同步')
                    choice=page.get_by_role('region',name='选择创作起点',exact=True)
                    if await choice.count():await choice.get_by_role('button',name='从画布开始').click()
                    await page.get_by_label('当前缩放比例',exact=True).select_option('50')
                    await page.locator('.creation-rail').get_by_role('button',name='文本',exact=True).click()
                    aid=await page.locator('[data-pending-creation]').get_attribute('data-node-id')
                    await drag_empty(page,aid)
                    await page.get_by_role('menu',name='添加下游节点',exact=True).get_by_role('menuitem',name='图片',exact=True).click()
                    gate.set();await expect(page.get_by_role('button',name='核对结果',exact=True)).to_be_visible(timeout=10000)
                    await page.unroute('**/commands');await page.reload()
                    await expect(page.get_by_role('button',name='核对结果',exact=True)).to_be_visible()
                    assert len(client.snapshot(pid)['nodes'])==1
                    await page.get_by_role('button',name='核对结果',exact=True).click()
                    await expect(page.get_by_role('button',name='继续待保存操作',exact=True)).to_be_visible()
                    assert len(client.snapshot(pid)['nodes'])==1
                    await page.get_by_role('button',name='继续待保存操作',exact=True).click()
                    await expect(page.locator('[data-pending-creation]')).to_have_count(0,timeout=15000)
                    await expect(page.locator('.project-sync-status')).to_have_text('已同步',timeout=15000)
                    assert len(client.snapshot(pid)['nodes'])==2
                    assert len(commands)==1  # Before reload only the original create was sent.
                    assert errors==[]
                    await page.screenshot(path=str(tmp_path/'creation-recovery.png'))
                finally:gate.set();await browser.close()
        asyncio.run(exercise())
    finally:host.stop(timeout=30)


def test_real_empty_drop_from_three_image_nodes_in_both_directions(tmp_path,monkeypatch):
    monkeypatch.setenv('OPENDIRECTOR_PROJECTS_DIR',str(tmp_path/'projects'))
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        client=LocalClient(timeout=30);pid=client.enter_workspace()['workspace']['projectId']
        ids=[]
        for index in range(3):
            receipt=client.submit({'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':'node.create','expectedVersions':[],
                'payload':{'kind':'image','title':f'图片 {index+2}','position':{'x':800,'y':200+index*430}}})
            assert receipt['outcome']=='applied';ids.append(receipt['location']['nodeId'])
        bootstrap=request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url']
        async def exercise():
            async with async_playwright() as p:
                browser=await p.chromium.launch(channel='chromium',chromium_sandbox=True)
                try:
                    page=await browser.new_page(viewport={'width':2400,'height':1650});errors=[];commands=[]
                    page.on('pageerror',lambda e:errors.append(str(e)))
                    page.on('request',lambda r:commands.append(r.post_data_json) if r.url.endswith('/api/v1/commands') else None)
                    await page.goto(bootstrap);await expect(page.locator('.project-sync-status')).to_have_text('已同步')
                    choice=page.get_by_role('region',name='选择创作起点',exact=True)
                    if await choice.count():await choice.get_by_role('button',name='从画布开始').click()
                    for nid in ids:
                        for side in ['out','in']:
                            count=len(client.snapshot(pid)['nodes'])
                            await drag_empty(page,nid,side)
                            menu=page.get_by_role('menu',name='添加下游节点' if side=='out' else '添加上游节点',exact=True)
                            async with page.expect_response(lambda r:r.url.endswith('/api/v1/commands') and r.request.post_data_json['command']=='node.create_connected'):
                                await menu.get_by_role('menuitem',name='图片',exact=True).click()
                            await expect(page.locator('[data-pending-creation]')).to_have_count(0)
                            await expect(page.locator('.project-sync-status')).to_have_text('已同步')
                            choice=page.get_by_role('region',name='选择创作起点',exact=True)
                            if await choice.count():await choice.get_by_role('button',name='从画布开始').click()
                            assert len(client.snapshot(pid)['nodes'])==count+1
                    creates=[c for c in commands if c['command']=='node.create_connected']
                    assert len(creates)==6 and len(client.snapshot(pid)['references'])==6
                    assert all(set(c['payload'])=={'kind','position','anchorNodeId','direction'} for c in creates)
                    await expect(page.locator('.notification--error,.notification--warning')).to_have_count(0)
                    assert errors==[]
                    await page.screenshot(path=str(tmp_path/'three-images-real-drag.png'))
                finally:await browser.close()
        asyncio.run(exercise())
    finally:host.stop(timeout=30)


@pytest.mark.parametrize('first_move',[False,True],ids=['late-drag-end','continuous-drag'])
def test_drag_ends_after_creation_and_prior_local_move_acknowledgements(tmp_path,monkeypatch,first_move):
    monkeypatch.setenv('OPENDIRECTOR_PROJECTS_DIR',str(tmp_path/'projects'))
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        client=LocalClient(timeout=30);pid=client.enter_workspace()['workspace']['projectId']
        bootstrap=request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url']
        async def exercise():
            async with async_playwright() as p:
                browser=await p.chromium.launch(channel='chromium',chromium_sandbox=True)
                gate=asyncio.Event()
                try:
                    page=await browser.new_page(viewport={'width':2000,'height':1300});commands=[];errors=[]
                    page.on('pageerror',lambda e:errors.append(str(e)))
                    async def held(route):
                        command=route.request.post_data_json;commands.append(command)
                        if command['command']=='node.create':await gate.wait()
                        await route.continue_()
                    await page.route('**/commands',held);await page.goto(bootstrap)
                    await expect(page.locator('.project-sync-status')).to_have_text('已同步')
                    choice=page.get_by_role('region',name='选择创作起点',exact=True)
                    if await choice.count():await choice.get_by_role('button',name='从画布开始').click()
                    await page.locator('.creation-rail').get_by_role('button',name='图片',exact=True).click()
                    card=page.locator('[data-pending-creation]');await expect(card).to_be_visible()
                    aid=await card.get_attribute('data-node-id');heading=card.locator('.node-card-heading')
                    total_x=total_y=0
                    if first_move:
                        box=await heading.bounding_box();await page.mouse.move(box['x']+60,box['y']+12);await page.mouse.down()
                        await page.mouse.move(box['x']+140,box['y']+57,steps=8);await page.mouse.up();total_x+=80;total_y+=45
                    box=await page.locator(f'[data-node-id="{aid}"] .node-card-heading').bounding_box()
                    await page.mouse.move(box['x']+60,box['y']+12);await page.mouse.down()
                    await page.mouse.move(box['x']+120,box['y']+52,steps=8);total_x+=60;total_y+=40
                    # The active second gesture may correctly keep the UI marked unsaved;
                    # wait for the first durable acknowledgement rather than that label.
                    command_key='canvas.layout' if first_move else 'node.create'
                    async with page.expect_response(lambda response:response.url.endswith('/api/v1/commands') and response.request.post_data_json.get('command')==command_key):
                        gate.set()
                    before=client.snapshot(pid);assert len(before['nodes'])==1
                    if first_move:
                        origin=next(c for c in commands if c['command']=='node.create')['payload']['position']
                        assert abs(before['nodes'][0]['presentation']['x']-origin['x']-80)<2
                    await page.mouse.up()
                    await expect(page.locator('[data-pending-creation]')).to_have_count(0)
                    await expect(page.locator('.project-sync-status')).to_have_text('已同步',timeout=15000)
                    node=client.snapshot(pid)['nodes'][0];origin=next(c for c in commands if c['command']=='node.create')['payload']['position']
                    assert abs(node['presentation']['x']-origin['x']-total_x)<2
                    assert abs(node['presentation']['y']-origin['y']-total_y)<2
                    assert len([c for c in commands if c['command']=='node.create'])==1
                    await expect(page.locator('.notification--warning,.notification--error')).to_have_count(0)
                    await page.reload();await expect(page.locator('.project-sync-status')).to_have_text('已同步')
                    choice=page.get_by_role('region',name='选择创作起点',exact=True)
                    if await choice.count():await choice.get_by_role('button',name='从画布开始').click()
                    assert client.snapshot(pid)['nodes'][0]['presentation']==node['presentation']
                    assert errors==[]
                    await page.screenshot(path=str(tmp_path/f'drag-{first_move}.png'))
                finally:gate.set();await browser.close()
        asyncio.run(exercise())
    finally:host.stop(timeout=30)


def test_external_update_during_temporary_connection_shows_one_specific_recoverable_notice(tmp_path,monkeypatch):
    monkeypatch.setenv('OPENDIRECTOR_PROJECTS_DIR',str(tmp_path/'projects'))
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        client=LocalClient(timeout=30);pid=client.enter_workspace()['workspace']['projectId']
        bootstrap=request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url']
        async def exercise():
            async with async_playwright() as p:
                browser=await p.chromium.launch(channel='chromium',chromium_sandbox=True);gate=asyncio.Event()
                try:
                    page=await browser.new_page(viewport={'width':2200,'height':1300});commands=[];errors=[]
                    page.on('pageerror',lambda e:errors.append(str(e)))
                    async def held(route):
                        c=route.request.post_data_json;commands.append(c)
                        if c['command']=='node.create':await gate.wait()
                        await route.continue_()
                    await page.route('**/commands',held);await page.goto(bootstrap)
                    await expect(page.locator('.project-sync-status')).to_have_text('已同步')
                    choice=page.get_by_role('region',name='选择创作起点',exact=True)
                    if await choice.count():await choice.get_by_role('button',name='从画布开始').click()
                    await page.locator('.creation-rail').get_by_role('button',name='图片',exact=True).click()
                    await expect(page.locator('[data-pending-creation]')).to_be_visible()
                    aid=await page.locator('[data-pending-creation]').get_attribute('data-node-id')
                    await drag_empty(page,aid,'in',release=False)
                    gate.set();await expect(page.locator('.project-sync-status')).to_have_text('已同步',timeout=15000)
                    node=client.snapshot(pid)['nodes'][0]
                    receipt=client.submit({'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':'node.rename',
                        'expectedVersions':[{'objectType':'node','id':node['id'],'revision':node['revision']}],
                        'payload':{'nodeId':node['id'],'title':'外部保留名称'}})
                    assert receipt['outcome']=='applied'
                    await page.wait_for_function("cursor=>Number(document.querySelector('[data-testid=workspace-canvas]').dataset.changeCursor)>=cursor",arg=receipt['changeCursor'])
                    await page.mouse.up()
                    await page.get_by_role('menu',name='添加上游节点',exact=True).get_by_role('menuitem',name='图片',exact=True).click()
                    warning=page.locator('.notification--warning')
                    await expect(warning).to_have_count(1)
                    await expect(warning.locator('.notification-message')).to_contain_text('其他入口修改')
                    await expect(page.locator('.notification--error')).to_have_count(0)
                    text=await warning.locator('.notification-message').inner_text()
                    await warning.get_by_role('button',name='继续待保存操作',exact=True).click()
                    await expect(warning.locator('.notification-message')).to_have_text(text)
                    await page.reload()
                    await expect(page.locator('.notification--warning')).to_have_count(1)
                    await expect(page.locator('.notification--warning .notification-message')).to_have_text(text)
                    await expect(page.locator('.notification--error')).to_have_count(0)
                    await page.get_by_role('button',name='取消未发送操作',exact=True).click()
                    await expect(page.locator('.notification--warning,.notification--error')).to_have_count(0)
                    await expect(page.locator('[data-pending-creation]')).to_have_count(0)
                    await expect(page.locator('.project-sync-status')).to_have_text('已同步')
                    choice=page.get_by_role('region',name='选择创作起点',exact=True)
                    if await choice.count():await choice.get_by_role('button',name='从画布开始').click()
                    final=client.snapshot(pid);assert len(final['nodes'])==1 and final['nodes'][0]['title']=='外部保留名称' and final['references']==[]
                    assert len(commands)==1  # The stale connection never reached the public API.
                    assert errors==[]
                    await page.screenshot(path=str(tmp_path/'external-change-recovery.png'))
                finally:gate.set();await browser.close()
        asyncio.run(exercise())
    finally:host.stop(timeout=30)
