"""History inspection, frozen evidence and safe adoption through the actual workbench."""
from copy import deepcopy
from urllib.parse import urlsplit
from pathlib import Path
import runpy
import re

from playwright.sync_api import expect
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_connection.discovery import discover,request_json
from opendirector_local.bootstrap import create_runtime

from .test_prompt_mentions import workbench,create
from .test_node_content import command,node,version,settle,history_item,png
from .test_reference_content_handoff import cli
from .test_generation_panel import WEB_DIRECTORY
from .test_asset_browser import open_library,enter,choose,library


def save(c,pid,nid,text):
    n=node(c,pid,nid)
    out=command(c,pid,'node.save_text',{'nodeId':nid,'text':text,'format':'plain','baseResultVersionId':n['currentResultVersionId'],'baseSelectionRevision':n['selectionRevision'],'importToken':None},[version(n)])
    assert out['outcome']=='applied',out
    return out['location']['resultVersionId']


def history(page):return page.get_by_role('dialog',name='节点历史版本',exact=True)


def context_details(page,nid):
    card=page.get_by_test_id('canvas-node-'+nid)
    card.locator('.node-content').click(button='right',position={'x':25,'y':25})
    page.get_by_role('menuitem',name='查看版本详情',exact=True).click()
    expect(history(page).locator('.result-details h3').first).to_be_visible()
    return history(page)


def query(pid,nid,rid):
    return cli('query','--file','-',payload={'contractVersion':1,'projectId':pid,'query':'node.result_detail','payload':{'nodeId':nid,'resultVersionId':rid}})


def test_history_anchors_to_node_across_versions_entries_and_canvas_edges(workbench):
    c,pid,page,errors=workbench
    nid=create(c,pid,'text','位置一致',450,250);save(c,pid,nid,'第一版');settle(page)
    card=page.get_by_test_id('canvas-node-'+nid)
    def placed(identity,side='right'):
        page.wait_for_function('''({id,side})=>{
          const n=document.querySelector(`[data-node-id="${id}"] .node-card-body`).getBoundingClientRect();
          const p=document.querySelector('.node-history').getBoundingClientRect();
          const z=Number(document.querySelector('.node-history').dataset.canvasZoom);
          return Math.abs(p.top-n.top)<1&&Math.abs((side==='right'?p.left-n.right:n.left-p.right)-10*z)<1;
        }''',arg={'id':identity,'side':side})
        return history(page).bounding_box()
    first=None
    for count in [1,2]:
        if count==2:
            save(c,pid,nid,'第二版');expect(card.locator('.node-history-trigger')).to_have_count(1)
        before=c.snapshot(pid)
        for x in [25,270]:
            card.locator('.node-content').click(button='right',position={'x':x,'y':80})
            page.get_by_role('menuitem',name='查看版本详情',exact=True).click()
            expect(history(page).locator('.result-details h3').first).to_be_visible()
            box=placed(nid)
            if first is None:first=box
            assert abs(box['x']-first['x'])<1 and abs(box['y']-first['y'])<1
            page.keyboard.press('Escape');expect(history(page)).to_have_count(0)
        assert c.snapshot(pid)==before
    card.locator('.node-history-trigger').click();placed(nid)
    history(page).get_by_role('button',name='查看版本 1 详情',exact=True).click();placed(nid)
    page.keyboard.press('Escape')
    edge=create(c,pid,'text','靠右节点',1100,200);save(c,pid,edge,'靠右正文');settle(page)
    before=c.snapshot(pid);context_details(page,edge);placed(edge,'left')
    page.set_viewport_size({'width':640,'height':480})
    page.wait_for_function('''()=>{
      const p=document.querySelector('.node-history').getBoundingClientRect();
      return p.left>=15&&p.top>=15&&p.right<=innerWidth-15&&p.bottom<=innerHeight-15;
    }''')
    assert c.snapshot(pid)==before and errors==[]


def test_complete_text_inspection_library_download_zoom_and_direct_adoption(workbench,tmp_path):
    c,pid,page,errors=workbench;nid=create(c,pid,'text','历史正文',250)
    body='第一版正文\n'+'可复制且不触发采用\n'*8000+'超过缩略预览的尾部标记'
    first=save(c,pid,nid,body);second=save(c,pid,nid,'第二版正文');settle(page)
    before=c.snapshot(pid);card=page.get_by_test_id('canvas-node-'+nid)
    card.locator('.node-history-trigger').click()
    history(page).get_by_role('button',name='查看版本 1 详情',exact=True).click()
    expect(history(page).get_by_label('历史完整正文',exact=True)).to_contain_text('超过缩略预览的尾部标记')
    assert node(c,pid,nid)['currentResultVersionId']==second and c.snapshot(pid)==before
    expect(history(page).get_by_role('button',name=re.compile('复制正文|复制已显示正文|下载正文'))).to_have_count(0)
    page.context.grant_permissions(['clipboard-read','clipboard-write'])
    text=history(page).get_by_label('历史完整正文',exact=True)
    text.evaluate('el=>{el.focus();const range=document.createRange();range.selectNodeContents(el);const selection=window.getSelection();selection.removeAllRanges();selection.addRange(range)}')
    page.keyboard.press('Control+c')
    assert page.evaluate('()=>navigator.clipboard.readText()')==body
    asset=next(result['asset']['assetId'] for result in before['resultVersions'] if result['id']==first)
    open_library(page);enter(page,before['project']['name']);choose(page,asset)
    with page.expect_download() as download:library(page).get_by_role('button',name='下载',exact=True).click()
    assert download.value.path().read_bytes()==body.encode()
    library(page).get_by_role('button',name='关闭素材库',exact=True).click()
    card.locator('.node-history-trigger').click()
    history(page).get_by_role('button',name='查看版本 1 详情',exact=True).click()
    expect(history(page).get_by_label('历史完整正文',exact=True)).to_contain_text('超过缩略预览的尾部标记')
    zoom=page.get_by_role('combobox',name='当前缩放比例',exact=True);zoom.select_option('50')
    expect(history(page)).to_have_attribute('data-canvas-zoom','0.5')
    text=history(page).get_by_label('历史完整正文',exact=True)
    assert text.evaluate('el=>el.scrollHeight>el.clientHeight')
    text.hover();page.mouse.wheel(0,600)
    page.wait_for_function("()=>document.querySelector('.result-text pre').scrollTop>0")
    expect(page.get_by_test_id('workspace-canvas')).to_have_attribute('data-viewport-zoom','0.5')
    zoom.select_option('100')
    history(page).get_by_role('button',name='‹ 返回版本列表',exact=True).click()
    history_item(page,1).locator('.history-info strong').click()
    expect(history_item(page,1)).to_have_attribute('data-current','true')
    assert node(c,pid,nid)['currentResultVersionId']==first and len(c.snapshot(pid)['resultVersions'])==2
    detail=query(pid,nid,first);assert detail['isCurrent'] and not detail['isLatest']
    history(page).get_by_role('button',name='查看版本 1 详情',exact=True).click()
    expect(history(page).get_by_label('历史完整正文',exact=True)).to_contain_text('超过缩略预览的尾部标记')
    page.screenshot(path=str(tmp_path/'history-text-details.png'))
    page.reload();settle(page);context_details(page,nid)
    expect(history(page).get_by_label('历史完整正文',exact=True)).to_contain_text('超过缩略预览的尾部标记')
    assert errors==[]


def test_single_version_locked_details_missing_and_deleted_files(workbench,tmp_path):
    c,pid,page,errors=workbench;nid=create(c,pid,'text','单版本详情',250);rid=save(c,pid,nid,'保留正文');settle(page)
    card=page.get_by_test_id('canvas-node-'+nid);expect(card.locator('.node-history-trigger')).to_have_count(0)
    command(c,pid,'node.set_lock',{'nodeId':nid,'locked':True},[version(node(c,pid,nid))]);settle(page)
    context_details(page,nid)
    expect(history(page).get_by_label('历史完整正文',exact=True)).to_have_text('保留正文')
    assert query(pid,nid,rid)['adoptionReason']=='NODE_LOCKED'
    asset=query(pid,nid,rid)['asset']['id'];path=tmp_path/'projects'/pid/'assets'/asset;path.unlink()
    history(page).get_by_role('button',name='刷新版本详情',exact=True).click()
    expect(history(page).get_by_text('文件已缺失',exact=True)).to_be_visible()
    expect(history(page).get_by_role('button',name='下载正文',exact=True)).to_have_count(0)
    command(c,pid,'node.set_lock',{'nodeId':nid,'locked':False},[version(node(c,pid,nid))])
    impact=c.query({'contractVersion':1,'projectId':pid,'query':'assets.delete_preview','payload':{'assetIds':[asset]}})['impact']
    out=command(c,pid,'assets.delete',{'assetIds':[asset],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions']);assert out['outcome']=='applied'
    expect(history(page).get_by_text('素材已删除',exact=True)).to_be_visible()
    assert query(pid,nid,rid)['assetStatus']=='deleted' and errors==[]


def test_historical_panel_keeps_frozen_inputs_without_current_comparison_for_all_node_types(workbench,tmp_path):
    c,_,page,errors=workbench
    runtime=create_runtime()
    try:pid,_=runpy.run_path(str(Path(__file__).resolve().parents[2]/'packages/backend/tests/test_references.py'))['seed_history'](runtime)
    finally:runtime.archives.close();runtime.processes.shutdown();runtime.projects.close_all()
    c.enter_workspace(pid);page.reload();settle(page)
    state=c.snapshot(pid);target=next(n for n in state['nodes'] if n['kind']=='video');rid=target['currentResultVersionId']
    # Fit the fixture's node into the available canvas before opening its menu.
    page.get_by_role('button',name='搜索',exact=True).click()
    page.get_by_role('button',name='定位节点：'+target['title'],exact=True).click()
    value=query(pid,target['id'],rid);frozen=deepcopy(value['snapshot']);old=value['historicalInputs'][0]
    page.route('**/assets/'+old['asset']['id']+'/content',lambda route:route.fulfill(status=200,content_type='image/png',body=png()))
    page.route('**/assets/'+old['asset']['id']+'/thumbnail',lambda route:route.fulfill(status=200,content_type='image/png',body=png()))
    context_details(page,target['id'])
    expect(history(page).get_by_role('region',name='历史输入与参考')).to_be_visible()
    expect(history(page).get_by_text('当前已保存配置',exact=False)).to_have_count(0)
    thumbnails=history(page).locator('.historical-references')
    expect(thumbnails.get_by_role('button')).to_have_count(len(value['historicalInputs']))
    old_thumb=thumbnails.get_by_role('button',name='查看历史参考：'+old['sourceTitle'],exact=True)
    expect(old_thumb.locator('img')).to_have_attribute('src',re.compile('/assets/'+old['asset']['id']+'/thumbnail$'))
    names={item['referenceId']:item['sourceTitle'] for item in value['historicalInputs']}
    expected=''.join(part['text'] if part['type']=='text' else names[part['referenceId']] for part in frozen['configuration']['spec']['promptParts'])
    expect(history(page).get_by_label('历史提示词',exact=True)).to_have_text(expected)
    expect(history(page).locator('.historical-model')).to_have_text(frozen['configuration']['model']['modelId'])
    expect(history(page).get_by_text('无已保存参数',exact=True)).to_have_count(0)
    source=node(c,pid,old['sourceNodeId']);other=next(v for v in state['resultVersions'] if v['nodeId']==source['id'] and v['id']!=old['resultVersionId'])
    out=command(c,pid,'node.select_result',{'nodeId':source['id'],'resultVersionId':other['id']},[version(source)]);assert out['outcome']=='applied'
    command(c,pid,'node.rename',{'nodeId':source['id'],'title':'当前来源的新名字'},[version(node(c,pid,source['id']))])
    fresh=next(n for n in state['nodes'] if n['kind']=='text')
    base=c.query({'contractVersion':1,'projectId':pid,'query':'generation.get','payload':{'nodeId':target['id']}})
    command(c,pid,'reference.add',{'sourceNodeId':fresh['id'],'targetNodeId':target['id'],'role':'reference'},base['expectedVersions'])
    expect(old_thumb).to_be_visible()
    expect(thumbnails.get_by_role('button')).to_have_count(len(value['historicalInputs']))
    expect(old_thumb.locator('img')).to_have_attribute('src',re.compile('/assets/'+old['asset']['id']+'/thumbnail$'))
    expect(history(page).get_by_text('当前来源的新名字',exact=True)).to_have_count(0)
    old_thumb.click()
    expect(history(page).get_by_role('region',name='历史参考内容')).to_be_visible()
    expect(history(page).get_by_role('region',name='历史参考内容').locator('img')).to_have_attribute('src',re.compile('/assets/'+old['asset']['id']+'/content$'))
    expect(history(page).get_by_role('region',name='当前参考内容')).to_have_count(0)
    expect(history(page).get_by_label('历史提示词',exact=True)).to_have_text(expected)
    assert query(pid,target['id'],rid)['snapshot']==frozen
    assert query(pid,target['id'],rid)['historicalInputs'][0]['asset']['id']==old['asset']['id']
    page.screenshot(path=str(tmp_path/'history-frozen-inputs.png'))
    impact=c.query({'contractVersion':1,'projectId':pid,'query':'assets.delete_preview','payload':{'assetIds':[old['asset']['id']]}})['impact']
    command(c,pid,'assets.delete',{'assetIds':[old['asset']['id']],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])
    expect(old_thumb.get_by_text('已删除',exact=True)).to_be_visible()
    expect(old_thumb.locator('img')).to_have_count(0)
    # The same history details component handles every basic node type.
    for kind in ['image','text','audio']:
        history(page).get_by_role('button',name='关闭历史版本',exact=True).click()
        item=next(n for n in state['nodes'] if n['kind']==kind)
        page.get_by_role('button',name='搜索',exact=True).click()
        page.get_by_role('button',name='定位节点：'+node(c,pid,item['id'])['title'],exact=True).click()
        context_details(page,item['id'])
        expect(history(page).get_by_role('region',name='历史输入与参考')).to_be_visible()
        expect(history(page).get_by_text('无生成输入记录。',exact=False)).to_be_visible()
        expect(history(page).locator('.historical-generation')).to_have_count(0)
        expect(history(page).get_by_text('当前已保存配置',exact=False)).to_have_count(0)
    assert node(c,pid,target['id'])['currentResultVersionId']==rid and errors==[]


def test_text_draft_conflict_unknown_adoption_cli_and_host_restart(workbench):
    c,pid,page,errors=workbench;nid=create(c,pid,'text','草稿与历史',300)
    first=save(c,pid,nid,'first');save(c,pid,nid,'second');settle(page)
    card=page.get_by_test_id('canvas-node-'+nid)
    expect(card.locator('.node-history-trigger')).to_have_text('2')
    card.locator('.node-content').dblclick(position={'x':25,'y':25})
    expect(card.get_by_role('textbox',name='正文编辑')).to_have_value('second')
    card.get_by_role('textbox',name='正文编辑').fill('离开保存的草稿')
    card.locator('.node-history-trigger').click()
    expect(history(page)).to_be_visible();expect(card.get_by_role('textbox',name='正文编辑')).to_have_count(0)
    assert len(c.snapshot(pid)['resultVersions'])==3
    saved=node(c,pid,nid)['currentResultVersionId']
    command(c,pid,'node.rename',{'nodeId':nid,'title':'外部重命名'},[version(node(c,pid,nid))])
    expect(history(page).get_by_text('节点已变化，请重新读取。',exact=False)).to_be_visible()
    expect(history_item(page,1)).to_have_attribute('aria-disabled','true')
    history(page).get_by_role('button',name='查看版本 1 详情',exact=True).click()
    expect(history(page).get_by_label('历史完整正文',exact=True)).to_have_text('first')
    assert node(c,pid,nid)['currentResultVersionId']==saved
    history(page).get_by_role('button',name='‹ 返回版本列表',exact=True).click()
    history(page).get_by_role('button',name='重新读取',exact=True).click()
    captured=[]
    def lose(route):
        if route.request.post_data_json.get('command')=='node.select_result':
            captured.append(route.request.post_data_json);route.fetch();route.abort('failed')
        else:route.continue_()
    page.route('**/api/v1/commands',lose)
    history_item(page,1).locator('.history-info strong').click()
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
    assert len(captured)==1
    original=captured[0];page.unroute('**/api/v1/commands',lose)
    receipt=cli('operation','get',original['operationId'],'--project',pid)['receipt']
    assert cli('command','retry','--file','-',payload=original)==receipt
    port=urlsplit(page.url).port;host=HostControl();host.stop(timeout=20);host.start(port=port,web_directory=WEB_DIRECTORY,timeout=30)
    page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url'])
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
    page.get_by_role('button',name='核对结果',exact=True).click();settle(page)
    c=LocalClient();assert node(c,pid,nid)['currentResultVersionId']==first
    assert len(c.snapshot(pid)['resultVersions'])==3
    context_details(page,nid)
    expect(history(page).get_by_label('历史完整正文',exact=True)).to_have_text('first')
    assert query(pid,nid,first)['isCurrent'] and errors==[]
