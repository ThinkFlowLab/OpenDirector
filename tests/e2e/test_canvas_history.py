"""Actual canvas actions, sequential recovery, and editing-focus boundaries."""
from playwright.sync_api import expect
from .test_prompt_mentions import workbench,create
from .test_result_details import save
from .test_node_content import settle as settle_page,node


def undo(page):return page.get_by_role('navigation',name='工程工具').get_by_role('button',name='撤销',exact=True)
def redo(page):return page.get_by_role('navigation',name='工程工具').get_by_role('button',name='重做',exact=True)
def ready(c,pid,page):
    settle_page(page)
    page.wait_for_function('(cursor)=>Number(document.querySelector(".canvas-surface").dataset.changeCursor)>=cursor',arg=c.snapshot(pid)['changeCursor'])

def test_canvas_history_text_recovery_reopen_without_history_panel(workbench):
    c,pid,page,errors=workbench;nid=create(c,pid,'text','历史验证',350,250)
    first=save(c,pid,nid,'第一版');second=save(c,pid,nid,'第二版');ready(c,pid,page)
    card=page.get_by_test_id('canvas-node-'+nid)
    expect(card.locator('.node-content')).to_contain_text('第二版');expect(undo(page)).to_be_enabled()
    undo(page).click();expect(card.locator('.node-content')).to_contain_text('第一版')
    expect(redo(page)).to_be_enabled();redo(page).click();expect(card.locator('.node-content')).to_contain_text('第二版')
    expect(page.get_by_role('button',name='操作历史',exact=True)).to_have_count(0)
    expect(page.locator('#history-panel')).to_have_count(0)
    assert len(c.snapshot(pid)['assets'])==2 and len(c.snapshot(pid)['resultVersions'])==2
    page.reload();ready(c,pid,page)
    expect(undo(page)).to_be_enabled();undo(page).click();expect(card.locator('.node-content')).to_contain_text('第一版')
    page.get_by_role('button',name='与 AI 对话',exact=True).click();text=page.get_by_role('textbox',name='创作想法')
    text.fill('保持局部撤销');before=c.snapshot(pid);text.press('Control+z')
    assert c.snapshot(pid)==before and errors==[]


def test_history_drag_request_keeps_later_gestures_and_cancels_unsent(workbench):
    c,pid,page,errors=workbench;nid=create(c,pid,'text','连续拖动',350,250);save(c,pid,nid,'拖动内容');ready(c,pid,page)
    card=page.get_by_test_id('canvas-node-'+nid);expect(undo(page)).to_be_enabled();held=[];sent=[]
    def delay(route):
        p=route.request.post_data_json
        if p['command']=='canvas.layout':
            sent.append(p)
            if len(sent)==1:held.append(route);return
        route.continue_()
    page.route('**/api/v1/commands',delay)
    def drag(dx):
        box=card.locator('.node-card-body').bounding_box();x=box['x']+70;y=box['y']+70
        page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+dx,y,steps=6);page.mouse.up()
    original=node(c,pid,nid)['presentation']['x'];drag(60)
    page.wait_for_function('()=>document.querySelector(".project-sync-status").textContent.includes("保存")')
    drag(60);drag(60)
    assert len(held)==1
    undo(page).click()
    box=card.locator('.node-card-body').bounding_box();assert abs(box['x']-(original+120))<2
    held[0].continue_()
    page.wait_for_function('()=>document.querySelector(".project-sync-status").textContent==="已同步"')
    expect(redo(page)).to_be_enabled()  # Completing older queued gestures is not a new edit branch.
    expect(undo(page)).to_be_enabled();undo(page).click()
    page.wait_for_function('(x)=>Math.abs(document.querySelector(".node-card-body").getBoundingClientRect().x-x)<2',arg=original+60)
    assert node(c,pid,nid)['presentation']['x']==original+60
    assert len(sent[1]['payload']['gestures'])==1 and errors==[]
    for x in [original+120,original+180]:
        expect(redo(page)).to_be_enabled();redo(page).click()
        page.wait_for_function('(x)=>Math.abs(document.querySelector(".node-card-body").getBoundingClientRect().x-x)<2',arg=x)
        expect(page.locator('.project-sync-status')).to_have_text('已同步')


def test_waiting_for_sent_undo_keeps_later_drag_visible(workbench):
    c,pid,page,errors=workbench;nid=create(c,pid,'text','等待期间继续拖动',350,250);save(c,pid,nid,'内容');ready(c,pid,page)
    card=page.get_by_test_id('canvas-node-'+nid);expect(undo(page)).to_be_enabled();held=[];sent=[]
    def delay(route):
        value=route.request.post_data_json;sent.append(value['command'])
        if value['command']=='canvas.layout' and not held:held.append(route);return
        route.continue_()
    page.route('**/api/v1/commands',delay)
    def drag(dx):
        box=card.locator('.node-card-body').bounding_box();page.mouse.move(box['x']+70,box['y']+70);page.mouse.down();page.mouse.move(box['x']+70+dx,box['y']+70,steps=5);page.mouse.up()
    drag(60);expect(page.locator('.project-sync-status')).to_have_text('正在保存')
    undo(page).click();expect(undo(page)).to_be_disabled();drag(60)
    assert abs(card.locator('.node-card-body').bounding_box()['x']-470)<2
    held[0].continue_()
    page.wait_for_function('()=>document.querySelector(".project-sync-status").textContent==="已同步"')
    page.wait_for_function('()=>Math.abs(document.querySelector(".node-card-body").getBoundingClientRect().x-470)<2')
    assert node(c,pid,nid)['presentation']['x']==470
    assert sent==['canvas.layout','history.undo','canvas.layout'] and errors==[]


def test_unknown_layout_is_reconciled_before_undo(workbench):
    c,pid,page,errors=workbench;nid=create(c,pid,'text','未知回执',350,250);save(c,pid,nid,'内容');ready(c,pid,page)
    card=page.get_by_test_id('canvas-node-'+nid);lost=[];sent=[]
    def lose(route):
        data=route.request.post_data_json;sent.append(data['command'])
        if data['command']=='canvas.layout' and not lost:
            lost.append(data);route.fetch();route.abort('failed');return
        route.continue_()
    page.route('**/api/v1/commands',lose)
    box=card.locator('.node-card-body').bounding_box();page.mouse.move(box['x']+70,box['y']+70);page.mouse.down();page.mouse.move(box['x']+130,box['y']+70,steps=5);page.mouse.up()
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对');expect(undo(page)).to_be_enabled();undo(page).click()
    page.wait_for_function('()=>document.querySelector(".project-sync-status").textContent==="已同步"')
    page.wait_for_function('()=>Math.abs(document.querySelector(".node-card-body").getBoundingClientRect().x-350)<2')
    assert node(c,pid,nid)['presentation']['x']==350
    assert sent==['canvas.layout','history.undo'] and errors==[]


def test_local_and_formal_redo_keep_the_original_order(workbench):
    c,pid,page,errors=workbench;nid=create(c,pid,'text','混合重做顺序',350,250);save(c,pid,nid,'内容');ready(c,pid,page)
    card=page.get_by_test_id('canvas-node-'+nid);expect(undo(page)).to_be_enabled();held=[];layouts=[]
    def delay(route):
        value=route.request.post_data_json
        if value['command']=='canvas.layout':
            layouts.append(value)
            if len(layouts)==1:held.append(route);return
        route.continue_()
    page.route('**/api/v1/commands',delay)
    def drag(dx):
        b=card.locator('.node-card-body').bounding_box();page.mouse.move(b['x']+70,b['y']+70);page.mouse.down();page.mouse.move(b['x']+70+dx,b['y']+70,steps=5);page.mouse.up()
    drag(60);expect(page.locator('.project-sync-status')).to_have_text('正在保存');drag(60);drag(60)
    undo(page).click();undo(page).click();held[0].continue_()
    # Focus/scroll-into-view must never shift the outer workbench independently
    # of the canvas viewport (overflow:hidden still permits native scrolling).
    assert page.locator('.workbench').evaluate('el=>{el.scrollLeft=426;return el.scrollLeft}')==0
    expect(redo(page)).to_be_enabled();undo(page).click()
    page.wait_for_function('()=>Math.abs(document.querySelector(".node-card-body").getBoundingClientRect().x-350)<2')
    for expected in [410,470,530]:
        expect(redo(page)).to_be_enabled();redo(page).click()
        page.wait_for_function('(x)=>Math.abs(document.querySelector(".node-card-body").getBoundingClientRect().x-x)<2',arg=expected)
        expect(page.locator('.project-sync-status')).to_have_text('已同步')
    assert node(c,pid,nid)['presentation']['x']==530 and errors==[]


def test_new_cli_edit_clears_a_local_redo_branch(workbench):
    c,pid,page,errors=workbench;nid=create(c,pid,'text','外部修改清空重做',350,250);save(c,pid,nid,'内容');ready(c,pid,page)
    card=page.get_by_test_id('canvas-node-'+nid);expect(undo(page)).to_be_enabled();held=[]
    def delay(route):
        if route.request.post_data_json['command']=='canvas.layout' and not held:held.append(route);return
        route.continue_()
    page.route('**/api/v1/commands',delay)
    def drag(dx):
        b=card.locator('.node-card-body').bounding_box();page.mouse.move(b['x']+70,b['y']+70);page.mouse.down();page.mouse.move(b['x']+70+dx,b['y']+70,steps=5);page.mouse.up()
    drag(60);expect(page.locator('.project-sync-status')).to_have_text('正在保存');drag(60);undo(page).click();held[0].continue_()
    expect(redo(page)).to_be_enabled()
    from .test_node_content import command,version
    out=command(c,pid,'node.rename',{'nodeId':nid,'title':'CLI 后续修改'},[version(node(c,pid,nid))]);assert out['outcome']=='applied'
    expect(card.locator('.node-card-heading')).to_contain_text('CLI 后续修改');expect(redo(page)).to_be_disabled()
    page.reload();ready(c,pid,page);expect(redo(page)).to_be_disabled();assert errors==[]


def test_actual_cli_can_query_and_recover_the_same_history(workbench):
    c,pid,page,errors=workbench;nid=create(c,pid,'text','CLI 历史交接',350,250);save(c,pid,nid,'第一版');save(c,pid,nid,'第二版');ready(c,pid,page)
    from .test_reference_content_handoff import cli,envelope
    h=cli('query','--file','-',payload={'contractVersion':1,'projectId':pid,'query':'history.list','payload':{'limit':10}})
    status=cli('query','--file','-',payload={'contractVersion':1,'projectId':pid,'query':'history.status','payload':{}})
    assert status['undo']==h['undo'] and status['revision']==h['revision'] and 'items' not in status
    payload={'historyRevision':h['revision'],'actionId':h['undo']['actionId']}
    command=envelope(pid,'history.undo',payload)
    result=cli('command','submit','--file','-',payload=command)
    assert result['outcome']=='applied'
    assert cli('command','submit','--file','-',payload=command)==result
    updated=cli('query','--file','-',payload={'contractVersion':1,'projectId':pid,'query':'history.list','payload':{'limit':10}})
    assert updated['items'][0]['origin']=='cli'
    expect(page.get_by_test_id('canvas-node-'+nid).locator('.node-content')).to_contain_text('第一版')
    redone=cli('command','submit','--file','-',payload=envelope(pid,'history.redo',
        {'historyRevision':updated['revision'],'actionId':updated['redo']['actionId']}))
    assert redone['outcome']=='applied'
    expect(page.get_by_test_id('canvas-node-'+nid).locator('.node-content')).to_contain_text('第二版')
    assert len(c.snapshot(pid)['assets'])==2 and errors==[]
