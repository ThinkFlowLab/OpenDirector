"""In-place title editing must preserve keyboard, concurrency and uncertain-operation behavior."""
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect,sync_playwright
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover,request_json

ROOT=Path(__file__).resolve().parents[2]


def settle(page):
    expect(page.locator('.project-sync-status')).to_have_text('已同步')
    choice=page.get_by_role('region',name='选择创作起点',exact=True)
    if choice.count():choice.get_by_role('button',name='从画布开始').click()


def command(client,project,name,payload,versions=()):
    return client.submit({'contractVersion':1,'projectId':project,'operationId':str(uuid4()),'command':name,
        'payload':payload,'expectedVersions':list(versions)})


def test_inline_title_commit_cancel_ime_blur_and_group():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=browser.new_page(viewport={'width':1440,'height':1000});errors=[];writes=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.on('request',lambda r:writes.append(r.post_data_json) if r.url.endswith('/commands') else None)
                page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url']);settle(page)
                page.get_by_role('navigation',name='创作工具').get_by_role('button',name='图片',exact=True).click();settle(page)
                client=LocalClient();identity=client.workspace()['projectId'];node=client.snapshot(identity)['nodes'][0]
                card=page.get_by_test_id('canvas-node-'+node['id']);heading=card.locator('.node-card-heading')
                heading.dblclick();field=card.get_by_role('textbox',name='节点名称')
                expect(field).to_be_focused()
                assert field.evaluate('(el)=>el.selectionStart===0&&el.selectionEnd===el.value.length')
                # Canvas selection and dragging are blocked during editing; the editor itself must remain pointer-interactive.
                field.click();expect(field).to_be_focused()
                expect(page.get_by_role('dialog')).to_have_count(0)
                bounds=field.bounding_box();frame=card.locator('.node-card-body').bounding_box()
                assert bounds['y']+bounds['height']<=frame['y']+1
                # Escape follows the existing commit-on-leave behavior.
                field.fill('Esc 确认名称');field.press('Escape');expect(field).to_have_count(0)
                assert client.snapshot(identity)['nodes'][0]['title']=='Esc 确认名称'
                expect(page.get_by_test_id('workspace-canvas')).to_be_focused()
                page.keyboard.press('F2');expect(field).to_be_focused();field.fill('输入法名称')
                field.dispatch_event('keydown',{'key':'Enter','code':'Enter','isComposing':True,'bubbles':True})
                expect(field).to_be_visible();assert len([w for w in writes if w['command']=='node.rename'])==1
                field.press('Enter');expect(field).to_have_count(0);settle(page)
                assert len([w for w in writes if w['command']=='node.rename'])==2
                heading.dblclick();field.fill('   ');field.press('Enter')
                expect(page.locator('.notification-message').filter(has_text='名称不能为空')).to_be_visible()
                expect(field).to_be_visible();assert len([w for w in writes if w['command']=='node.rename'])==2
                field.fill('点击外部保存');page.mouse.click(1100,800);expect(field).to_have_count(0);settle(page)
                assert len([w for w in writes if w['command']=='node.rename'])==3
                updated=client.snapshot(identity)['nodes'][0]
                assert updated['presentation']==node['presentation'] and updated['title']=='点击外部保存'
                card.click(button='right');page.get_by_role('menuitem',name='重命名',exact=True).click()
                expect(field).to_be_focused();field.press('Escape');expect(field).to_have_count(0)
                assert len([w for w in writes if w['command']=='node.rename'])==3
                group=command(client,identity,'group.create',{'title':'分组','parentGroupId':None,'position':{'x':150,'y':160}})
                assert group['outcome']=='applied'
                gid=next(c['id'] for c in group['changes'] if c['objectType']=='group')
                group_heading=page.get_by_test_id('canvas-group-'+gid).locator('.group-heading');group_heading.dblclick()
                group_input=page.get_by_role('textbox',name='分组名称');expect(group_input).to_be_focused()
                group_input.fill('镜头分组');group_input.press('Enter');expect(group_input).to_have_count(0);settle(page)
                expect(group_heading).to_have_text('镜头分组')
                page.reload();settle(page);expect(heading).to_have_text('点击外部保存');expect(group_heading).to_have_text('镜头分组')
                output=ROOT/'.local/inline-title';output.mkdir(parents=True,exist_ok=True)
                heading.dblclick();page.screenshot(path=str(output/'node-title.png'));field.press('Escape')
                assert errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)


def test_inline_title_unknown_receipt_and_external_deletion():
    host=HostControl();host.start(web_directory=ROOT/'apps/web/dist',timeout=30)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=browser.new_page(viewport={'width':1440,'height':1000});errors=[];submitted=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url']);settle(page)
                page.get_by_role('navigation',name='创作工具').get_by_role('button',name='文本',exact=True).click();settle(page)
                client=LocalClient();identity=client.workspace()['projectId'];node=client.snapshot(identity)['nodes'][0]
                card=page.get_by_test_id('canvas-node-'+node['id']);card.locator('.node-card-heading').dblclick()
                field=card.get_by_role('textbox',name='节点名称');field.fill('已提交名称')
                def lose(route):
                    submitted.append(route.request.post_data_json);route.fetch();route.abort('failed')
                page.route('**/api/v1/commands',lose);field.press('Enter')
                expect(page.locator('.project-sync-status')).to_have_text('结果待核对');expect(field).to_have_value('已提交名称')
                expect(field).to_have_attribute('readonly','');assert len(submitted)==1
                page.unroute('**/api/v1/commands',lose)
                page.get_by_role('button',name='核对结果',exact=True).click();settle(page);expect(field).to_have_count(0)
                assert len(submitted)==1 and client.snapshot(identity)['nodes'][0]['title']=='已提交名称'
                card.locator('.node-card-heading').dblclick();field.fill('节点删除时保留不了的输入')
                impact=client.query({'contractVersion':1,'projectId':identity,'query':'nodes.delete_preview','payload':{'nodeIds':[node['id']]}})['impact']
                assert command(client,identity,'nodes.delete',{'nodeIds':[node['id']],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])['outcome']=='applied'
                expect(card).to_have_count(0)
                create=page.get_by_role('navigation',name='创作工具').get_by_role('button',name='图片',exact=True)
                create.click();settle(page);expect(page.locator('[data-node-kind="image"]')).to_have_count(1)
                assert errors==[]
            finally:browser.close()
    finally:host.stop(timeout=20)
