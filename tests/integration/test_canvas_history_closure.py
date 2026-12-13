"""The same recovery scenarios on desktop and the production Harmony composition."""
from io import BytesIO

import pytest
from playwright.sync_api import expect

from tests.e2e.test_agent_web import agent_web as desktop_agent_web
from tests.integration.test_harmony_agent_5c import agent_web
from tests.e2e.test_canvas_history import undo,redo
from tests.e2e import test_canvas_history as original_history
from tests.e2e.test_file_imports import choose_files,file,is_import
from tests.e2e.test_asset_browser import open_library,enter,choose,library
from tests.e2e.test_asset_addition import is_add
from tests.e2e.test_node_content import command,node,settle,version,png


@pytest.fixture(params=['desktop','harmony'])
def platform_workbench(request):
    return request.param,request.getfixturevalue('desktop_agent_web' if request.param=='desktop' else 'agent_web')


def recover(page,which='undo'):
    button=undo(page) if which=='undo' else redo(page)
    # External API edits may arrive before the debounced history projection.
    # Refresh through the existing focus behavior, then wait for its displayed action.
    with page.expect_response(lambda r:r.url.endswith('/api/v1/query') and r.request.post_data_json.get('query')=='history.status') as status:
        page.evaluate('window.dispatchEvent(new Event("focus"))')
    control=status.value.json()[which]
    expect(button).to_be_enabled(timeout=15000)
    label=button.get_attribute('aria-describedby')
    expect(page.locator('[id="'+label+'"] small')).to_have_text(('撤销' if which=='undo' else '重做')+'：'+control['summary'])
    with page.expect_response(lambda r:r.url.endswith('/api/v1/commands') and r.request.post_data_json.get('command')=='history.'+which) as response:
        button.click()
    assert response.value.json()['outcome']=='applied',response.value.json()
    settle(page)


def test_import_group_lock_hide_delete_and_reload_use_one_shared_history(platform_workbench):
    platform,h=platform_workbench;c,pid,page=h['client'],h['pid'],h['page']
    with page.expect_response(is_import) as response:
        choose_files(page,[file('picture.png',png(80,45),'image/png'),file('body.txt','保留的原正文'.encode(),'text/plain')])
    result=response.value.json();assert result['outcome']=='applied',result
    ids=[i['nodeId'] for i in result['location']['items']];image,text=ids
    cards=[page.get_by_test_id('canvas-node-'+i) for i in ids]
    for card in cards:expect(card).to_be_visible()
    settle(page)
    cards[0].locator('.node-card-heading').click(button='right')
    page.get_by_role('menuitem',name='将选中节点分组',exact=True).click()
    expect(page.locator('.canvas-group')).to_have_count(1)
    recover(page);expect(page.locator('.canvas-group')).to_have_count(0)
    recover(page,'redo');expect(page.locator('.canvas-group')).to_have_count(1)
    gid=c.snapshot(pid)['groups'][0]['id']
    group=page.get_by_test_id('canvas-group-'+gid)
    group.locator('header').dblclick()
    title=group.get_by_role('textbox',name='分组名称',exact=True);title.fill('恢复后的分组');title.press('Enter');settle(page)
    expect(group.locator('header')).to_contain_text('恢复后的分组')
    recover(page);expect(group.locator('header')).not_to_contain_text('恢复后的分组')
    recover(page,'redo');expect(group.locator('header')).to_contain_text('恢复后的分组')
    command(c,pid,'node.set_lock',{'nodeId':image,'locked':True},[version(node(c,pid,image))]);settle(page)
    expect(cards[0].locator('.node-lock')).to_be_visible()
    recover(page);expect(cards[0].locator('.node-lock')).to_have_count(0)
    recover(page,'redo');expect(cards[0].locator('.node-lock')).to_be_visible()
    recover(page)
    command(c,pid,'node.set_visibility',{'nodeId':image,'visible':False},[version(node(c,pid,image))]);settle(page)
    expect(cards[0]).to_have_count(0)
    recover(page);expect(cards[0]).to_be_visible()
    page.mouse.click(1350,850)
    cards[0].locator('.node-card-heading').click()
    cards[1].locator('.node-card-heading').click(modifiers=['Control'])
    expect(page.locator('.react-flow__node.selected')).to_have_count(2)
    page.keyboard.press('Delete');settle(page)
    for card in cards:expect(card).to_have_count(0)
    assert len(c.snapshot(pid)['assets'])==2
    recover(page)
    for card in cards:expect(card).to_be_visible()
    expect(cards[1].locator('.node-content')).to_contain_text('保留的原正文')
    page.reload();settle(page);recover(page,'redo')
    for card in cards:expect(card).to_have_count(0)
    recover(page)
    assert set(n['id'] for n in c.snapshot(pid)['nodes'])==set(ids)
    assert h['errors']==[] and h['requests']==[]


def test_library_addition_and_first_replacement_redo_do_not_duplicate_assets(platform_workbench):
    platform,h=platform_workbench;c,pid,page=h['client'],h['pid'],h['page']
    with page.expect_response(is_import) as response:choose_files(page,[file('source.png',png(80,45),'image/png')])
    result=response.value.json();assert result['outcome']=='applied',result
    original=result['location']['nodeId'];asset=result['location']['items'][0]['assetId'];settle(page)
    open_library(page);enter(page,c.snapshot(pid)['project']['name']);choose(page,asset)
    with page.expect_response(is_add) as response:library(page).get_by_role('button',name='添加',exact=True).click()
    added=response.value.json();assert added['outcome']=='applied',added
    copied=added['location']['nodeId'];card=page.get_by_test_id('canvas-node-'+copied);expect(card).to_be_visible()
    recover(page);expect(card).to_have_count(0);assert len(c.snapshot(pid)['assets'])==1
    page.reload();settle(page);recover(page,'redo');expect(card).to_be_visible()
    assert len(c.snapshot(pid)['assets'])==1
    nid=command(c,pid,'node.create',{'kind':'image','position':{'x':250,'y':300}})['location']['nodeId']
    staged=c.upload(pid,'image',BytesIO(png(45,80)))
    command(c,pid,'node.import_file',{'nodeId':nid,'importToken':staged['importToken'],'name':'replace.png','incomingPolicy':'reject','impactFingerprint':None},[version(node(c,pid,nid))]);settle(page)
    selected=node(c,pid,nid)['currentResultVersionId']
    original_history.ready(c,pid,page)
    recover(page);assert node(c,pid,nid)['binding']['role']=='empty' and node(c,pid,nid)['currentResultVersionId'] is None
    recover(page);expect(page.get_by_test_id('canvas-node-'+nid)).to_have_count(0)
    recover(page,'redo');recover(page,'redo')
    assert node(c,pid,nid)['currentResultVersionId']==selected and len(c.snapshot(pid)['assets'])==2
    assert h['errors']==[] and h['requests']==[]


@pytest.mark.parametrize('scenario',[
    original_history.test_unknown_layout_is_reconciled_before_undo,
    original_history.test_local_and_formal_redo_keep_the_original_order,
],ids=['unknown-layout','pending-and-formal-redo'])
def test_existing_layout_recovery_on_both_compositions(platform_workbench,scenario):
    _platform,h=platform_workbench
    scenario((h['client'],h['pid'],h['page'],h['errors']))
    assert h['requests']==[]
