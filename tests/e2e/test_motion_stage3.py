"""Four real preview entry points, existing history UI, and asset lifecycle on both hosts."""
import json

from playwright.sync_api import expect

from .test_assistant_selection_preview import app,desktop_agent_web,harmony_agent_web
from .test_node_content import settle,node
from .test_generation_panel import configuration
from tests.support.motion_acceptance import populate,command,version


def test_motion_four_previews_history_library_and_lifecycle(app,tmp_path):
    h=app;page=h['page'];client=h['client'];pid=h['pid']
    sample=populate(client,pid);page.reload();settle(page)
    page.get_by_role('combobox',name='当前缩放比例',exact=True).select_option('100')
    nid=sample['nodes']['landscape'];card=page.get_by_test_id('canvas-node-'+nid)
    preview=card.locator('.motion-preview');expect(preview.locator('img')).to_be_visible(timeout=20000)
    assert preview.locator('canvas').count()==0
    original=node(client,pid,nid)['currentResultVersionId'];config=configuration(client,pid,nid)['spec']
    preview.hover();expect(preview).to_have_attribute('data-motion-state','playing',timeout=15000)
    canvas=preview.get_by_label('动效画面',exact=True)
    page.wait_for_function('el=>Number(el.dataset.motionFrame)>3',arg=canvas.element_handle())
    preview.get_by_role('button',name='暂停',exact=True).click()
    expect(preview).to_have_attribute('data-motion-state','paused')
    progress=preview.get_by_role('slider',name='播放进度',exact=True)
    def seek(frame):
        progress.evaluate('''(el,value)=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,String(value));el.dispatchEvent(new Event('input',{bubbles:true}));}''',frame)
        expect(canvas).to_have_attribute('data-motion-frame',str(frame))
    seek(60);pixels=canvas.evaluate('el=>el.toDataURL()');seek(150);seek(60)
    assert canvas.evaluate('el=>el.toDataURL()')==pixels
    seek(238);preview.get_by_role('button',name='播放',exact=True).click()
    expect(preview).to_have_attribute('data-motion-state','poster')
    expect(preview.locator('canvas')).to_have_count(0)
    # Pointer leave restores the poster and frees the persistent drawing surface.
    page.mouse.move(40,70);expect(preview).to_have_attribute('data-motion-state','poster')
    expect(preview.locator('canvas')).to_have_count(0)

    preview.hover();expect(preview).to_have_attribute('data-motion-state','playing',timeout=15000)
    sound=page.get_by_test_id('canvas-node-'+sample['nodes']['audio']).locator('.preview-media')
    sound.hover();sound.get_by_role('button',name='播放',exact=True).click()
    expect(sound.locator('audio')).to_have_js_property('paused',False)
    expect(preview).to_have_attribute('data-motion-state','poster')
    preview.hover();expect(preview).to_have_attribute('data-motion-state','playing',timeout=15000)
    expect(sound.locator('audio')).to_have_js_property('paused',True)
    page.mouse.move(40,70)

    trigger=card.locator('.node-history-trigger')
    expect(trigger).to_have_text('3');assert card.locator('.motion-node-actions').evaluate('el=>getComputedStyle(el).right')=='8px'
    assert trigger.bounding_box()['x']<card.get_by_role('button',name='进入动效编辑器',exact=True).bounding_box()['x']
    trigger.click();history=page.get_by_role('dialog',name='节点历史版本',exact=True)
    expect(history.locator('.history-entry')).to_have_count(3)
    old=history.locator('[data-result-id="'+sample['versions']['landscape'][0]+'"]')
    old_preview=old.locator('.motion-preview');expect(old_preview.locator('img')).to_be_visible(timeout=15000)
    old_preview.hover();expect(old_preview).to_have_attribute('data-motion-state','playing',timeout=15000)
    assert page.locator('.motion-preview[data-motion-state="playing"]').count()==1
    assert node(client,pid,nid)['currentResultVersionId']==original
    old.get_by_role('button',name='查看版本 1 详情',exact=True).click()
    detail=history.locator('[data-result-detail]');expect(detail).to_contain_text('分镜图层')
    expect(detail.locator('.motion-preview img')).to_be_visible(timeout=15000)
    detail.get_by_role('button',name='‹ 返回版本列表',exact=True).click()
    old.locator('.history-info>strong').click();expect(old).to_have_attribute('data-current','true');settle(page)
    assert node(client,pid,nid)['currentResultVersionId']==sample['versions']['landscape'][0]
    assert configuration(client,pid,nid)['spec']==config
    history.get_by_role('button',name='关闭历史版本',exact=True).click()

    page.get_by_role('button',name='搜索',exact=True).click()
    search=page.get_by_role('dialog',name='搜索节点',exact=True)
    row=search.locator('[data-search-node="'+nid+'"]');row.hover()
    popup=page.locator('.node-search-preview .motion-preview')
    expect(popup).to_have_attribute('data-motion-state','playing',timeout=15000)
    bounds=page.locator('.node-search-preview').bounding_box()
    assert abs(bounds['width']/bounds['height']-16/9)<.02
    assert popup.get_attribute('data-motion-asset')!=sample['assets']['landscape'] # follows the adopted V1
    assert page.locator('.motion-preview[data-motion-state="playing"]').count()==1
    previous_canvas=popup.locator('canvas').element_handle()
    command(client,pid,'node.select_result',dict(nodeId=nid,resultVersionId=original),[version(node(client,pid,nid))])
    settle(page)
    expect(popup).to_have_attribute('data-motion-asset',sample['assets']['landscape'])
    expect(popup).to_have_attribute('data-motion-state','playing',timeout=15000)
    assert not previous_canvas.evaluate('el=>el.isConnected')
    assert page.locator('.motion-preview[data-motion-state="playing"]').count()==1
    page.keyboard.press('Escape');expect(page.locator('.node-search-preview')).to_have_count(0)

    page.get_by_role('button',name='素材库',exact=True).click()
    library=page.get_by_role('dialog',name='素材库',exact=True)
    library.get_by_role('button',name='浏览画布：'+client.snapshot(pid)['project']['name'],exact=True).click()
    library.get_by_role('button',name='动效',exact=True).click()
    expect(library.locator('[data-asset-id]')).to_have_count(7)
    orphan=library.locator('[data-asset-id="'+sample['assets']['orphan']+'"]')
    orphan.hover();orphan_preview=orphan.locator('.motion-preview')
    expect(orphan_preview).to_have_attribute('data-motion-state','playing',timeout=15000)
    orphan.locator('.library-selection').click()
    expect(library.get_by_role('button',name='下载',exact=True)).to_be_disabled()
    expect(library.get_by_role('button',name='添加',exact=True)).to_be_disabled()
    expect(library.get_by_role('button',name='定位',exact=True)).to_be_disabled()
    assert page.locator('.motion-preview[data-motion-state="playing"]').count()==1
    before=client.snapshot(pid)
    page.screenshot(path=str(tmp_path/'motion-library.png'))
    library.get_by_role('button',name='清空选择',exact=True).click()
    library.get_by_role('button',name='关闭素材库',exact=True).click()
    expect(page.locator('[data-preview-id^="library:"]')).to_have_count(0)
    assert client.snapshot(pid)==before

    broken=page.get_by_test_id('canvas-node-'+sample['nodes']['unavailable'])
    expect(broken.locator('.motion-preview-error')).to_contain_text('依赖素材已删除',timeout=15000)
    healthy=page.get_by_test_id('canvas-node-'+sample['nodes']['transparent']).locator('.motion-preview')
    healthy.hover();expect(healthy).to_have_attribute('data-motion-state','playing',timeout=15000)
    # The rendered pixels retain alpha; the checkerboard is only a preview background.
    alpha=healthy.locator('canvas').evaluate('el=>el.getContext("2d").getImageData(0,0,1,1).data[3]')
    assert alpha==0
    page.evaluate('''()=>{Object.defineProperty(document,'hidden',{configurable:true,value:true});document.dispatchEvent(new Event('visibilitychange'));}''')
    expect(page.locator('.motion-preview[data-motion-state="playing"]')).to_have_count(0)
    expect(page.locator('.motion-preview canvas')).to_have_count(0)
    page.evaluate('''()=>{Object.defineProperty(document,'hidden',{configurable:true,value:false});document.dispatchEvent(new Event('visibilitychange'));}''')
    page.mouse.move(40,70);settle(page)
    assert client.snapshot(pid)==before and h['requests']==[] and h['errors']==[]
    (tmp_path/'motion-stage3-report.json').write_text(json.dumps(sample,ensure_ascii=False,indent=2))
