"""Real UI, CLI and restart coverage for retained asset identities and deleted bytes."""
import re
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError, expect
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover, request_json

from .test_prompt_mentions import workbench, create
from .test_asset_browser import open_library, enter, library, row, choose, selected, png, upload, text_asset, project
from .test_node_content import command, node, version, settle
from .test_generation_panel import WEB_DIRECTORY, open_panel, save_outside, configuration
from .test_reference_content_handoff import cli


def preview(c, pid, ids):
    return c.query({'contractVersion':1,'projectId':pid,'query':'assets.delete_preview','payload':{'assetIds':ids}})['impact']


def delete(c, pid, ids):
    impact=preview(c,pid,ids)
    return command(c,pid,'assets.delete',{'assetIds':ids,'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])


def dialog(page):
    return page.get_by_role('dialog',name='删除素材',exact=True)


def confirm(page):
    with page.expect_response(lambda r:r.url.endswith('/api/v1/commands') and r.request.post_data_json.get('command')=='assets.delete') as response:
        dialog(page).get_by_role('button',name='确认删除',exact=True).click()
    return response.value.json()


def add(c,pid,aid,x):
    asset=next(a for a in c.snapshot(pid)['assets'] if a['id']==aid)
    out=command(c,pid,'nodes.add_assets',{'items':[{'asset':{'assetId':aid,'kind':asset['kind'],'fingerprint':asset['fingerprint']},'position':{'x':x,'y':150}}]})
    assert out['outcome']=='applied',out
    return out['location']['nodeId']


def test_shared_asset_location_deletion_and_retained_history(workbench,tmp_path):
    c,pid,page,errors=workbench
    source=create(c,pid,'image','原节点',100)
    aid=upload(c,pid,source,'image','历史图片.png',png(16,16))
    live=upload(c,pid,source,'image','当前图片.png',png(16,9))
    consumers=[add(c,pid,aid,x) for x in [-50000,50000]]
    settle(page);before=c.snapshot(pid);name=before['project']['name']
    open_library(page);enter(page,name);choose(page,aid)
    assert library(page).locator('.library-actions button').all_text_contents()==['删除','定位','下载','添加']
    expect(library(page).get_by_role('button',name='删除',exact=True)).to_have_class(re.compile('library-delete'))
    library(page).get_by_role('button',name='定位',exact=True).click()
    expect(library(page)).to_have_count(0)
    expect(page.locator('.react-flow__node.selected')).to_have_count(2)
    for nid in consumers:
        card=page.get_by_test_id('canvas-node-'+nid)
        expect(card).to_have_class(re.compile('is-selected'))
        box=card.bounding_box();assert box['x']>=0 and box['x']+box['width']<=1600
    expect(page.get_by_test_id('canvas-node-'+source)).not_to_have_class(re.compile('is-selected'))
    surface=page.get_by_test_id('workspace-canvas')
    viewport=surface.evaluate('el=>[el.dataset.viewportX,el.dataset.viewportY,el.dataset.viewportZoom]')
    assert float(viewport[2])<.1
    page.wait_for_function('pid=>fetch(`/api/v1/projects/${pid}/view`).then(r=>r.json()).then(value=>value.viewport?.zoom<.1)',arg=pid)
    page.reload();settle(page)
    assert surface.evaluate('el=>[el.dataset.viewportX,el.dataset.viewportY,el.dataset.viewportZoom]')==viewport
    open_library(page);enter(page,name);choose(page,aid)
    library(page).get_by_role('button',name='定位',exact=True).click()
    expect(library(page)).to_have_count(0)
    assert surface.evaluate('el=>[el.dataset.viewportX,el.dataset.viewportY,el.dataset.viewportZoom]')==viewport
    open_library(page);enter(page,name);choose(page,aid)
    library(page).get_by_role('button',name='删除',exact=True).click()
    expect(dialog(page).get_by_text('影响 2 个当前使用节点、3 个结果版本（含当前版本）。',exact=True)).to_be_visible()
    assert confirm(page)['outcome']=='applied'
    expect(dialog(page)).to_have_count(0);expect(row(page,aid)).to_have_count(0);selected(page,0)
    after=c.snapshot(pid)
    for key in ['assets','nodes','resultVersions','adoptionRecords']:
        assert after[key]==before[key]
    assert not (tmp_path/'projects'/pid/'assets'/aid).exists()
    assert (tmp_path/'projects'/pid/'assets'/live).exists()
    library(page).get_by_role('button',name='关闭素材库',exact=True).click()
    for nid in consumers:expect(page.get_by_test_id('canvas-node-'+nid).get_by_text('素材已删除',exact=True)).to_be_visible()
    page.get_by_role('combobox',name='当前缩放比例',exact=True).select_option('100')
    # Search location is independent from multi-consumer library location.
    page.get_by_role('button',name='搜索',exact=True).click()
    page.get_by_role('button',name='定位节点：原节点',exact=True).click()
    card=page.get_by_test_id('canvas-node-'+source)
    card.locator('.node-history-trigger').click()
    missing=page.locator('.history-entry').filter(has_text='素材已删除')
    expect(missing).to_have_count(1);expect(missing).to_have_attribute('aria-disabled','true')
    current=node(c,pid,source)['currentResultVersionId'];missing.click(force=True)
    assert node(c,pid,source)['currentResultVersionId']==current
    page.screenshot(path=str(tmp_path/'deleted-history.png'))
    page.reload();settle(page)
    # Reload restores the source-node viewport. Locate each distant consumer
    # before inspecting its preview; off-screen nodes are intentionally virtualized.
    for nid in consumers:
        page.get_by_role('button',name='搜索',exact=True).click()
        page.get_by_role('button',name='定位节点：'+node(c,pid,nid)['title'],exact=True).click()
        expect(page.get_by_test_id('canvas-node-'+nid).get_by_text('素材已删除',exact=True)).to_be_visible()
        page.keyboard.press('Escape')
    assert len(c.snapshot(pid)['assetDeletions'])==1 and errors==[]


def test_locked_preview_stale_batch_and_foreign_delete_do_not_switch_workspace(workbench,tmp_path):
    c,pid,page,errors=workbench
    foreign=project(c,'来源画布')
    first=text_asset(c,foreign,'正文甲','one');second=text_asset(c,foreign,'正文乙','two')
    consumer=next(n for n in c.snapshot(foreign)['nodes'] if n['title']=='正文甲')
    command(c,foreign,'node.set_lock',{'nodeId':consumer['id'],'locked':True},[version(consumer)])
    settle(page);open_library(page);enter(page,'来源画布')
    choose(page,first);choose(page,second)
    library(page).get_by_role('button',name='删除',exact=True).click()
    expect(dialog(page).get_by_role('button',name='确认删除',exact=True)).to_be_disabled()
    expect(dialog(page).locator('.asset-delete-reasons')).to_contain_text('锁定')
    command(c,foreign,'node.set_lock',{'nodeId':consumer['id'],'locked':False},[version(node(c,foreign,consumer['id']))])
    dialog(page).get_by_role('button',name='重新检查',exact=True).click()
    expect(dialog(page).get_by_role('button',name='确认删除',exact=True)).to_be_enabled()
    add(c,foreign,first,900)
    out=confirm(page);assert out['outcome']=='rejected' and out['error']['code']=='IMPACT_CHANGED'
    assert not c.snapshot(foreign)['assetDeletions']
    assert all((tmp_path/'projects'/foreign/'assets'/aid).exists() for aid in [first,second])
    dialog(page).get_by_role('button',name='重新检查',exact=True).click()
    expect(dialog(page).get_by_role('button',name='确认删除',exact=True)).to_be_enabled()
    assert confirm(page)['outcome']=='applied'
    expect(dialog(page)).to_have_count(0);selected(page,0)
    expect(library(page).locator('[data-asset-id]')).to_have_count(0)
    assert c.workspace()['projectId']==pid and len(c.snapshot(foreign)['assetDeletions'])==2
    assert errors==[]


def test_deleted_text_base_preserves_draft_until_explicit_new_version(workbench):
    c,pid,page,errors=workbench
    aid=text_asset(c,pid,'编辑正文','original')
    source=next(n for n in c.snapshot(pid)['nodes'] if n['title']=='编辑正文')['id']
    target=create(c,pid,'image','参考目标',800)
    settle(page)
    panel,editor=open_panel(page,target)
    panel.get_by_role('button',name='添加生成参考',exact=True).click()
    page.get_by_role('dialog',name='选择生成参考').get_by_role('option',name='编辑正文').click()
    save_outside(page)
    spec=configuration(c,pid,target)['spec'];refs=c.snapshot(pid)['references']
    card=page.get_by_test_id('canvas-node-'+source)
    card.locator('.node-content').dblclick(position={'x':25,'y':25})
    draft=card.get_by_role('textbox',name='正文编辑');expect(draft).to_have_value('original')
    draft.fill('unsaved draft')
    before=c.snapshot(pid)
    assert delete(c,pid,[aid])['outcome']=='applied'
    expect(card.get_by_role('button',name='保存为新版本',exact=True)).to_be_visible()
    expect(draft).to_have_value('unsaved draft')
    page.mouse.click(1500,850)
    expect(draft).to_have_value('unsaved draft')
    assert len(c.snapshot(pid)['assets'])==len(before['assets'])
    page.reload();settle(page)
    card=page.get_by_test_id('canvas-node-'+source)
    card.locator('.node-content').dblclick(position={'x':25,'y':25})
    expect(card.get_by_role('textbox',name='正文编辑')).to_have_value('unsaved draft')
    card.get_by_role('button',name='保存为新版本',exact=True).click()
    expect(card.get_by_role('textbox',name='正文编辑')).to_have_count(0)
    settle(page)
    assert len(c.snapshot(pid)['assets'])==len(before['assets'])+1
    assert c.snapshot(pid)['references']==refs and configuration(c,pid,target)['spec']==spec
    assert len(c.snapshot(pid)['assetDeletions'])==1 and errors==[]


def test_lost_delete_reply_cli_reconcile_and_restart_keep_original_receipt(workbench,tmp_path):
    c,pid,page,errors=workbench
    aid=text_asset(c,pid,'删除回执','body')
    settle(page);name=c.snapshot(pid)['project']['name']
    open_library(page);enter(page,name);choose(page,aid)
    library(page).get_by_role('button',name='删除',exact=True).click()
    expect(dialog(page).get_by_role('button',name='确认删除',exact=True)).to_be_enabled()
    captured=[]
    def lose(route):
        if route.request.post_data_json.get('command')!='assets.delete':route.continue_();return
        captured.append(route.request.post_data_json);response=route.fetch()
        assert response.json()['outcome']=='applied'
        try:route.abort('failed')
        except PlaywrightError as error:
            # The frontend's own timeout may already have cancelled delivery
            # while the committed Host response was being fetched.
            if 'already handled' not in str(error):raise
    page.route('**/api/v1/commands',lose)
    dialog(page).get_by_role('button',name='确认删除',exact=True).click()
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
    expect(dialog(page).get_by_text('删除结果待核对，请通过画布顶部提示核对原请求。',exact=True)).to_be_visible()
    expect(dialog(page).get_by_role('button',name='确认删除',exact=True)).to_be_disabled()
    assert len(captured)==1
    operation=captured[0]['operationId']
    assert cli('query','--file','-',payload={'contractVersion':1,'projectId':pid,'query':'assets.delete_preview','payload':{'assetIds':[aid]}})['impact']['items'][0]['deletion']
    receipt=cli('operation','get',operation,'--project',pid)['receipt'];assert receipt['outcome']=='applied'
    page.unroute('**/api/v1/commands',lose)
    host=HostControl();port=urlsplit(page.url).port;host.stop(timeout=20);host.start(port=port,web_directory=WEB_DIRECTORY,timeout=30)
    page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url'])
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
    expect(page.get_by_role('button',name='核对结果',exact=True)).to_be_visible()
    page.get_by_role('button',name='核对结果',exact=True).click()
    expect(page.get_by_role('button',name='核对结果',exact=True)).to_have_count(0)
    settle(page)
    c=LocalClient()
    assert cli('command','retry','--file','-',payload=captured[0])==receipt and len(c.snapshot(pid)['assetDeletions'])==1
    assert not (tmp_path/'projects'/pid/'assets'/aid).exists() and errors==[]


def test_reference_token_and_thumbnail_follow_deletion_without_removing_reference(workbench):
    c,pid,page,errors=workbench
    source=create(c,pid,'image','图片参考',100)
    aid=upload(c,pid,source,'image','reference.png',png(16,16))
    target=create(c,pid,'text','保留标签',800);settle(page)
    panel,editor=open_panel(page,target)
    panel.get_by_role('button',name='添加生成参考',exact=True).click()
    page.get_by_role('dialog',name='选择生成参考').get_by_role('option',name='图片参考').click()
    save_outside(page)
    spec=configuration(c,pid,target)['spec'];refs=c.snapshot(pid)['references']
    panel,editor=open_panel(page,target)
    expect(editor.locator('.prompt-reference img')).to_be_visible()
    assert delete(c,pid,[aid])['outcome']=='applied'
    chip=editor.locator('.prompt-reference')
    expect(chip).to_have_text('图片参考')
    expect(chip).to_have_attribute('title','图片参考 · 素材已删除')
    expect(chip.locator('img')).to_have_count(0)
    expect(panel.locator('.generation-reference-thumb')).to_have_count(1)
    assert c.snapshot(pid)['references']==refs and configuration(c,pid,target)['spec']==spec
    upload(c,pid,source,'image','new.png',png(9,16))
    expect(chip).to_have_attribute('title','图片参考')
    expect(chip.locator('img')).to_be_visible()
    assert c.snapshot(pid)['references']==refs and configuration(c,pid,target)['spec']==spec and errors==[]


def test_committed_deletion_exposes_cleanup_retry_until_cache_cleanup_succeeds(workbench,tmp_path):
    from .test_asset_addition import media_bytes
    c,pid,page,errors=workbench
    _,body=media_bytes(tmp_path)
    nid=create(c,pid,'audio','待清理音频',200)
    aid=upload(c,pid,nid,'audio','sound.wav',body);settle(page)
    expect(page.get_by_test_id('canvas-node-'+nid).get_by_role('img',name='音频波形')).to_be_visible()
    paths=list((tmp_path/'cache').rglob('*peak-v1-512.json'));assert len(paths)==1
    # Replace just this isolated disposable cache with an undeletable-as-file
    # directory. The SQL receipt and original file cleanup still commit.
    cache=paths[0];cache.unlink();cache.mkdir()
    open_library(page);enter(page,c.snapshot(pid)['project']['name']);choose(page,aid)
    library(page).get_by_role('button',name='删除',exact=True).click()
    assert confirm(page)['outcome']=='applied'
    expect(dialog(page)).to_have_count(0)
    retry=page.get_by_role('button',name='重试文件清理',exact=True)
    expect(retry).to_be_visible()
    assert preview(c,pid,[aid])['items'][0]['cleanupPending']
    assert not (tmp_path/'projects'/pid/'assets'/aid).exists()
    cache.rmdir()
    # The notification is intentionally behind the modal; close the library.
    library(page).get_by_role('button',name='关闭素材库',exact=True).click()
    retry.click();expect(retry).to_have_count(0)
    assert not preview(c,pid,[aid])['items'][0]['cleanupPending'] and errors==[]
