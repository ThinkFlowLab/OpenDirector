"""Real motion editor and draft/publication boundaries over both production hosts."""
from copy import deepcopy
from uuid import uuid4

from playwright.sync_api import expect
from .test_assistant_selection_preview import app, desktop_agent_web, harmony_agent_web
from .test_node_content import settle
from tests.support.motion_acceptance import command, query, node, save_motion
from packages.backend.tests.test_motion import sample


def work(h,nid):return query(h['client'],h['pid'],'motion.get',nodeId=nid,scope='working',includeProgram=True)
def count(h,nid):return len(query(h['client'],h['pid'],'node.results',nodeId=nid)['results'])
def open_editor(h,nid):
    card=h['page'].get_by_test_id('canvas-node-'+nid)
    card.get_by_role('button',name='进入动效编辑器',exact=True).click()
    editor=h['page'].get_by_role('dialog',name='动效编辑器',exact=True)
    expect(editor).to_be_visible();expect(editor.get_by_role('textbox',name='动效生成提示词',exact=True)).to_be_visible(timeout=15000)
    return editor

def setup(h,content=True):
    c,pid=h['client'],h['pid']
    nid=command(c,pid,'node.create',dict(kind='motion',title='编辑验收动效',position=dict(x=460,y=160)))['location']['nodeId']
    if content:save_motion(c,pid,nid,sample())
    h['page'].reload();settle(h['page'])
    h['page'].get_by_role('combobox',name='当前缩放比例',exact=True).select_option('100')
    return nid


def field(editor,label,value):
    input=editor.get_by_role('spinbutton',name=label,exact=True)
    expect(input).to_be_enabled();input.fill(str(value));input.press('Enter')
    expect(editor.get_by_role('status').filter(has_text='工作草稿已保存')).to_be_visible(timeout=15000)


def test_motion_generation_footer_layout_menus_and_receipt_recovery(app,tmp_path):
    from tests.integration.test_text_generation_transport import configure
    from tests.e2e.test_generation_panel import configuration,open_panel
    h=app;page=h['page'];model=configure(h['client'],name='deepseek-flash-with-a-long-model-name')
    nid=setup(h);editor=open_editor(h,nid);panel=editor.get_by_label('动效生成配置',exact=True)
    prompt=panel.get_by_role('textbox',name='动效生成提示词',exact=True)
    model_button=panel.get_by_role('button',name='动效生成模型',exact=True)
    # Settings remain reachable from the model menu, without a persistent extra row.
    expect(panel.get_by_role('button',name='模型设置',exact=True)).to_have_count(0)
    model_button.focus();model_button.press('Space');menu=panel.get_by_label('生成模型选择',exact=True)
    expect(editor.get_by_role('button',name='播放动效',exact=True)).to_be_visible()
    expect(menu.get_by_role('menuitem',name='模型设置',exact=True)).to_be_visible()
    menu.get_by_role('menuitemradio').filter(has_text=model['modelName']).click()
    expect(model_button).to_contain_text(model['modelName'])
    expect(menu).to_have_count(0)
    params=panel.get_by_role('button',name='动效参数',exact=True);params.click()
    choices=panel.get_by_label('动效参数选择',exact=True)
    choices.get_by_role('button',name='9:16',exact=True).click()
    duration=choices.get_by_role('group',name='时长（秒）',exact=True)
    expect(duration.get_by_role('button')).to_have_count(11)
    duration.get_by_role('button',name='12',exact=True).click()
    expect(params).to_contain_text('9:16 · 720p · 12 秒')
    duration.get_by_role('button',name='12',exact=True).press('Escape')
    expect(choices).to_have_count(0);expect(editor).to_be_visible();expect(params).to_be_focused()
    # Outside click dismisses the menu without modifying the prompt or closing the editor.
    # Menus sit above the two-row footer; click the uncovered input area.
    model_button.click();prompt.click(position=dict(x=8,y=8));expect(menu).to_have_count(0)
    prompt.fill('保留分层，加入中文标题')
    def layout():
        return panel.evaluate('''el=>{
          const footer=el.querySelector('.motion-generation-footer'),items=[...footer.children].map(e=>e.getBoundingClientRect());
          const p=el.querySelector('[role=textbox]'),box=el.getBoundingClientRect(),f=footer.getBoundingClientRect();
          return {centres:items.map(r=>r.y+r.height/2),inside:items.every(r=>r.x>=box.x-1&&r.right<=box.right+1),
            footerInside:f.bottom<=box.bottom+17,overflow:el.parentElement.scrollWidth>el.parentElement.clientWidth+1,
            border:getComputedStyle(p).borderTopWidth,divider:getComputedStyle(footer,'::before').height,
            promptHeight:p.getBoundingClientRect().height};
        }''')
    # Includes the narrow side area and the compressed editor beside the assistant.
    for width,height in [(2560,1440),(1440,1000),(900,650)]:
        page.set_viewport_size(dict(width=width,height=height));page.wait_for_timeout(150)
        result=layout()
        assert max(result['centres'])-min(result['centres'])<1,result
        assert result['inside'] and result['footerInside'] and not result['overflow'],result
        assert result['border']=='0px' and result['divider']=='1px' and result['promptHeight']>=40,result
    page.screenshot(path=str(tmp_path/'motion-generation-compact.png'))
    page.set_viewport_size(dict(width=1440,height=1000))
    # A lost save receipt still exposes the original recovery controls in the new layout.
    operations=[]
    def lose_receipt(route):
        body=route.request.post_data_json
        if body.get('command')=='generation.save':
            operations.append(body['operationId']);response=route.fetch();assert response.status==200
            route.fulfill(status=503,body='lost configuration receipt');return
        route.continue_()
    page.route('**/api/v1/commands',lose_receipt)
    editor.get_by_role('button',name='关闭动效编辑器',exact=True).click()
    expect(panel.get_by_role('button',name='核对原配置操作',exact=True)).to_be_visible(timeout=15000)
    expect(prompt).to_have_text('保留分层，加入中文标题')
    page.unroute('**/api/v1/commands',lose_receipt)
    panel.get_by_role('button',name='核对原配置操作',exact=True).click()
    expect(panel.get_by_role('status',name='生成配置保存状态',exact=True)).to_have_text('已保存',timeout=15000)
    expect(panel.get_by_label('生成配置恢复',exact=True)).to_have_count(0)
    assert len(operations)==1 and count(h,nid)==1
    page.get_by_role('button',name='AI 助手',exact=True).click()
    expect(page.get_by_role('complementary',name='AI 助手')).to_be_visible();page.wait_for_timeout(400)
    result=layout();assert result['inside'] and not result['overflow'],result
    assert max(result['centres'])-min(result['centres'])<1,result
    page.screenshot(path=str(tmp_path/'motion-generation-assistant.png'))
    editor.get_by_role('button',name='关闭动效编辑器',exact=True).click();expect(editor).to_have_count(0,timeout=15000)
    saved=configuration(h['client'],h['pid'],nid)['spec']
    assert saved['parameters']==dict(ratio='9:16',duration=12,resolution='720p',visualStyle='none')
    assert saved['modelBinding']['modelConfigId']==model['id']
    # The canvas presentation reads the very same saved generation configuration.
    canvas,_=open_panel(page,nid)
    expect(canvas.get_by_role('button',name='生成模型',exact=True)).to_contain_text(model['modelName'])
    expect(canvas.get_by_role('button',name='动效参数',exact=True)).to_contain_text('9:16 · 720p · 12 秒')
    assert count(h,nid)==1 and not h['errors'],h['errors']


def test_motion_editor_working_edits_history_and_close_publication(app,tmp_path):
    h=app;page=h['page'];nid=setup(h);editor=open_editor(h,nid)
    stage=editor.locator('.motion-editor-stage');expect(stage.locator('canvas')).to_have_attribute('data-motion-frame','0')
    label=sample()['scene']['layers'][0]['label']
    editor.get_by_role('button',name='选择图层 '+label,exact=True).click()
    expect(editor.get_by_label('图层属性',exact=True)).to_be_visible()
    field(editor,'X（像素）',210)
    assert count(h,nid)==1 and work(h,nid)['bundle']['scene']['layers'][0]['pose']['x']==210
    field(editor,'旋转（度）',30)
    field(editor,'出现时间（秒）',3)
    assert work(h,nid)['bundle']['scene']['layers'][0]['start']==3*35280000
    assert count(h,nid)==1
    editor.get_by_role('button',name='撤销动效编辑',exact=True).click()
    expect(editor.get_by_role('spinbutton',name='出现时间（秒）',exact=True)).to_have_value('2',timeout=15000)
    editor.get_by_role('button',name='重做动效编辑',exact=True).click()
    expect(editor.get_by_role('spinbutton',name='出现时间（秒）',exact=True)).to_have_value('3',timeout=15000)
    # Returning to generation keeps the layer selected and the prompt draft distinct.
    editor.get_by_role('button',name='返回生成面板',exact=True).click()
    expect(editor.get_by_role('button',name='选择图层 '+label,exact=True)).to_have_attribute('aria-pressed','true')
    prompt=editor.get_by_role('textbox',name='动效生成提示词',exact=True);prompt.fill('保留原动画，增加标题')
    editor.get_by_role('button',name='选择图层 '+label,exact=True).click()
    # Invalid numeric input blocks normal close and never becomes a formal result.
    duration=editor.get_by_role('spinbutton',name='源出点（秒）',exact=True);duration.fill('99');duration.press('Enter')
    expect(editor.get_by_role('alert').filter(has_text='时间须按帧对齐')).to_be_visible()
    editor.get_by_role('button',name='关闭动效编辑器',exact=True).click()
    expect(editor).to_be_visible();assert count(h,nid)==1
    duration.press('Escape');expect(duration).to_have_value('4')
    editor.get_by_role('button',name='关闭动效编辑器',exact=True).click()
    expect(editor).to_have_count(0,timeout=20000)
    assert count(h,nid)==2 and not work(h,nid)['working']['dirty']
    editor=open_editor(h,nid)
    editor.get_by_role('button',name='选择图层 '+label,exact=True).click()
    expect(editor.get_by_role('spinbutton',name='X（像素）',exact=True)).to_have_value('210')
    editor.get_by_role('button',name='返回生成面板',exact=True).click()
    expect(editor.get_by_role('textbox',name='动效生成提示词',exact=True)).to_have_text('保留原动画，增加标题')
    page.screenshot(path=str(tmp_path/'motion-editor.png'))
    editor.get_by_role('button',name='关闭动效编辑器',exact=True).click();expect(editor).to_have_count(0,timeout=15000)
    assert count(h,nid)==2 and not h['errors'],h['errors']
    card=page.get_by_test_id('canvas-node-'+nid)
    assert card.locator('.node-history-trigger:not(.motion-editor-trigger)').bounding_box()['x']<card.get_by_role('button',name='进入动效编辑器',exact=True).bounding_box()['x']


def test_motion_editor_recovery_playback_gestures_and_assistant_layout(app,tmp_path):
    h=app;page=h['page'];nid=setup(h);editor=open_editor(h,nid)
    label=sample()['scene']['layers'][0]['label']
    slider=editor.get_by_role('slider',name='动效播放进度',exact=True)
    def seek(value):
        slider.evaluate('''(el,value)=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,String(value));el.dispatchEvent(new Event('input',{bubbles:true}));}''',value)
        expect(editor.locator('canvas')).to_have_attribute('data-motion-frame',str(value))
    playhead=editor.get_by_role('slider',name='动效播放头',exact=True)
    playhead.focus();playhead.press('ArrowRight');expect(editor.locator('canvas')).to_have_attribute('data-motion-frame','1')
    b=playhead.bounding_box();page.mouse.move(b['x']+b['width']/2,b['y']+5);page.mouse.down();page.mouse.move(b['x']+b['width']/2+70,b['y']+5,steps=4);page.mouse.up()
    expect(editor.locator('canvas')).to_have_attribute('data-motion-frame','31')
    assert not work(h,nid)['working']['dirty']
    seek(90)
    canvas=editor.locator('canvas');before=canvas.evaluate('e=>e.toDataURL()')
    seek(150);seek(90);assert before==canvas.evaluate('e=>e.toDataURL()')
    editor.get_by_role('button',name='选择图层 '+label,exact=True).click()
    stage=editor.locator('.motion-editor-stage');box=stage.bounding_box()
    polygon=editor.locator('.motion-selection-overlay polygon');expect(polygon).to_be_visible()
    b=polygon.bounding_box();x=b['x']+b['width']/2;y=b['y']+b['height']/2
    original=work(h,nid)['bundle']['scene']['layers'][0]['pose']
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+30,y+10,steps=5);page.mouse.up()
    expect(editor.get_by_role('status').filter(has_text='工作草稿已保存')).to_be_visible(timeout=15000)
    moved=work(h,nid)['bundle']['scene']['layers'][0]['pose'];assert moved['x']>original['x']
    assert count(h,nid)==1
    # A hard page reload restores working content without adding a formal result.
    page.reload();settle(page);editor=open_editor(h,nid)
    editor.get_by_role('button',name='选择图层 '+label,exact=True).click()
    expect(editor.get_by_role('spinbutton',name='X（像素）',exact=True)).to_have_value(str(moved['x']))
    assert count(h,nid)==1
    editor.focus();page.keyboard.press('Delete');assert node(h['client'],h['pid'],nid)['id']==nid
    # Natural completion resets the playhead, without changing the document.
    slider=editor.get_by_role('slider',name='动效播放进度',exact=True);seek(239)
    editor.get_by_role('button',name='播放动效',exact=True).click()
    expect(editor.locator('canvas')).to_have_attribute('data-motion-frame','0',timeout=15000)
    width=editor.bounding_box()['width']
    page.get_by_role('button',name='AI 助手',exact=True).click()
    assistant=page.get_by_role('complementary',name='AI 助手')
    expect(assistant).to_be_visible();expect(editor).to_be_visible();assert count(h,nid)==1
    page.wait_for_timeout(400);assert editor.bounding_box()['width']<width
    assistant.get_by_role('button',name='全屏展示 AI 助手',exact=True).click(timeout=5000)
    expect(editor).to_have_count(0,timeout=20000)
    assert count(h,nid)==2 and not work(h,nid)['working']['dirty']
    assert not h['errors'],h['errors']


def test_motion_editor_empty_locked_and_unavailable_dependencies(app):
    h=app;page=h['page'];nid=setup(h,False);editor=open_editor(h,nid)
    expect(editor.get_by_text('尚无正式分镜，可在左侧配置生成。',exact=True)).to_be_visible()
    expect(editor.get_by_role('button',name='导出视频',exact=True)).to_be_disabled()
    editor.get_by_role('button',name='关闭动效编辑器',exact=True).click();expect(editor).to_have_count(0)
    assert count(h,nid)==0
    save_motion(h['client'],h['pid'],nid,sample())
    n=node(h['client'],h['pid'],nid)
    command(h['client'],h['pid'],'node.set_lock',{'nodeId':nid,'locked':True},[dict(objectType='node',id=nid,revision=n['revision'])])
    settle(page);editor=open_editor(h,nid)
    editor.get_by_role('button',name='选择图层 '+sample()['scene']['layers'][0]['label'],exact=True).click()
    expect(editor.get_by_role('spinbutton',name='X（像素）',exact=True)).to_be_disabled()
    editor.get_by_role('button',name='关闭动效编辑器',exact=True).click();expect(editor).to_have_count(0)
    assert count(h,nid)==1 and not h['errors'],h['errors']


def test_motion_editor_group_transform_and_time_gestures(app):
    h=app;page=h['page'];nid=setup(h)
    bundle=sample();child=bundle['scene']['layers'][0]
    group=deepcopy(child);group.update(id='group',label='编组',parentId=None,start=0,sourceIn=0,sourceOut=8*35280000,sourceDuration=8*35280000)
    group['pose']=dict(x=200,y=100,scale=1.2,rotation=15)
    child['parentId']='group';bundle['scene']['layers'].insert(0,group)
    save_motion(h['client'],h['pid'],nid,bundle)
    page.reload();settle(page);editor=open_editor(h,nid);before_count=count(h,nid)
    label=child['label'];clip=editor.get_by_role('button',name=label+' · 图层时间条',exact=True)
    expect(editor.locator('[data-layer-id]')).to_have_count(2)
    editor.get_by_role('button',name='收起编组 编组',exact=True).click();expect(editor.locator('[data-layer-id]')).to_have_count(1)
    editor.get_by_role('button',name='展开编组 编组',exact=True).click();expect(editor.locator('[data-layer-id]')).to_have_count(2)
    def drag(target,dx,dy=0):
        b=target.bounding_box();x=b['x']+b['width']/2;y=b['y']+b['height']/2
        page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+dx,y+dy,steps=5);page.mouse.up()
        expect(editor.get_by_role('status').filter(has_text='工作草稿已保存')).to_be_visible(timeout=15000)
    drag(clip.locator('[data-edge=left]'),70)
    expect(editor.get_by_role('spinbutton',name='源入点（秒）',exact=True)).to_have_value('1')
    expect(editor.get_by_role('spinbutton',name='出现时间（秒）',exact=True)).to_have_value('3')
    drag(clip.locator('span'),70)
    expect(editor.get_by_role('spinbutton',name='出现时间（秒）',exact=True)).to_have_value('4')
    drag(clip.locator('[data-edge=right]'),-70)
    expect(editor.get_by_role('spinbutton',name='源出点（秒）',exact=True)).to_have_value('3')
    slider=editor.get_by_role('slider',name='动效播放进度',exact=True)
    slider.evaluate('''el=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,'150');el.dispatchEvent(new Event('input',{bubbles:true}));}''')
    expect(editor.locator('canvas')).to_have_attribute('data-motion-frame','150')
    drag(editor.locator('[data-transform=scale]').nth(2),15,10)
    current=work(h,nid)['bundle'];scaled=current['scene']['layers'][1]['pose']['scale'];assert scaled>1
    drag(editor.locator('[data-transform=rotate]'),15,8)
    current=work(h,nid)['bundle'];assert abs(current['scene']['layers'][1]['pose']['rotation'])>1
    assert current['source']==bundle['source']
    leaf_pose=deepcopy(current['scene']['layers'][1]['pose'])
    editor.get_by_role('button',name='选择图层 编组',exact=True).click();field(editor,'X（像素）',230)
    assert work(h,nid)['bundle']['scene']['layers'][1]['pose']==leaf_pose
    assert count(h,nid)==before_count
    editor.get_by_role('button',name='关闭动效编辑器',exact=True).click();expect(editor).to_have_count(0,timeout=15000)
    assert count(h,nid)==before_count+1 and not h['errors'],h['errors']


def test_motion_editor_unknown_receipt_reuses_original_operation(app):
    h=app;page=h['page'];nid=setup(h);editor=open_editor(h,nid)
    editor.get_by_role('button',name='选择图层 '+sample()['scene']['layers'][0]['label'],exact=True).click()
    operations=[];first=[True]
    def intercept(route):
        body=route.request.post_data_json
        if body.get('command')=='motion.edit' and body['payload']['operation']['key']=='transform':
            operations.append(body['operationId'])
            if first[0]:
                first[0]=False;response=route.fetch();assert response.status==200
                route.fulfill(status=503,body='lost receipt');return
        route.continue_()
    page.route('**/api/v1/commands',intercept)
    x=editor.get_by_role('spinbutton',name='X（像素）',exact=True);x.fill('222');x.press('Enter')
    expect(editor.get_by_role('button',name='核对原操作',exact=True)).to_be_visible(timeout=15000)
    assert count(h,nid)==1
    editor.get_by_role('button',name='核对原操作',exact=True).click()
    expect(editor.get_by_role('status').filter(has_text='工作草稿已保存')).to_be_visible(timeout=15000)
    assert len(operations)==1 and work(h,nid)['bundle']['scene']['layers'][0]['pose']['x']==222
    assert page.evaluate('key=>localStorage.getItem(key)',f'opendirector:motion-pending:{h["pid"]}:{nid}') is None
    page.unroute('**/api/v1/commands',intercept)
    editor.get_by_role('button',name='关闭动效编辑器',exact=True).click();expect(editor).to_have_count(0,timeout=15000)
    assert count(h,nid)==2 and not h['errors'],h['errors']


def test_motion_gesture_conflict_retains_intent_through_rebase_receipt_loss(app):
    h=app;page=h['page'];nid=setup(h);editor=open_editor(h,nid)
    label=sample()['scene']['layers'][0]['label']
    slider=editor.get_by_role('slider',name='动效播放进度',exact=True)
    slider.evaluate('''el=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,'90');el.dispatchEvent(new Event('input',{bubbles:true}));}''')
    editor.get_by_role('button',name='选择图层 '+label,exact=True).click()
    polygon=editor.locator('.motion-selection-overlay polygon');expect(polygon).to_be_visible();b=polygon.bounding_box()
    x=b['x']+b['width']/2;y=b['y']+b['height']/2
    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+25,y+5,steps=4)
    # Another public writer changes the work document while this gesture still owns its old CAS.
    base=work(h,nid);n=node(h['client'],h['pid'],nid);pose={**base['bundle']['scene']['layers'][0]['pose'],'x':999}
    command(h['client'],h['pid'],'motion.edit',dict(nodeId=nid,baseResultVersionId=base['resultVersionId'],baseSelectionRevision=n['selectionRevision'],operation=dict(key='transform',layerId='card',pose=pose)),base['expectedVersions'])
    page.mouse.up()
    expect(editor.get_by_role('button',name='保留调整并更新基线',exact=True)).to_be_visible(timeout=15000)
    assert work(h,nid)['bundle']['scene']['layers'][0]['pose']['x']==999
    drop=[True]
    def intercept(route):
        body=route.request.post_data_json
        if body.get('command')=='motion.edit' and body['payload']['operation']['key']=='rebase' and drop[0]:
            drop[0]=False;response=route.fetch();assert response.status==200;route.fulfill(status=503,body='lost rebase receipt');return
        route.continue_()
    page.route('**/api/v1/commands',intercept)
    with page.expect_response(lambda response: response.url.endswith('/api/v1/commands') and response.request.post_data_json.get('command')=='motion.edit' and response.request.post_data_json['payload']['operation']['key']=='rebase' and response.status==503):
        editor.get_by_role('button',name='保留调整并更新基线',exact=True).click()
    expect(editor.get_by_role('button',name='核对原操作',exact=True)).to_be_visible()
    assert page.evaluate('key=>!!localStorage.getItem(key)',f'opendirector:motion-pending:{h["pid"]}:{nid}:retained')
    page.reload();settle(page);editor=open_editor(h,nid)
    editor.get_by_role('button',name='核对原操作',exact=True).click()
    expect(editor.get_by_role('alert').filter(has_text='编辑依据已更新')).to_be_visible(timeout=15000)
    editor.get_by_role('button',name='保留调整并更新基线',exact=True).click()
    expect(editor.get_by_role('status').filter(has_text='工作草稿已保存')).to_be_visible(timeout=15000)
    assert work(h,nid)['bundle']['scene']['layers'][0]['pose']['x']!=999
    assert page.evaluate('key=>localStorage.getItem(key)',f'opendirector:motion-pending:{h["pid"]}:{nid}:retained') is None
    assert count(h,nid)==1
    page.unroute('**/api/v1/commands',intercept)
    editor.get_by_role('button',name='关闭动效编辑器',exact=True).click();expect(editor).to_have_count(0,timeout=15000)
    assert count(h,nid)==2 and not h['errors'],h['errors']


def test_motion_editor_missing_dependency_preserves_layer_information(app):
    from tests.support.motion_acceptance import populate
    h=app;page=h['page'];manifest=populate(h['client'],h['pid']);nid=manifest['nodes']['unavailable']
    page.reload();settle(page)
    page.get_by_role('combobox',name='当前缩放比例',exact=True).select_option('100')
    editor=open_editor(h,nid);before=count(h,nid)
    expect(editor.locator('.motion-editor-empty')).to_contain_text('动效依赖素材已删除。')
    bundle=work(h,nid)['bundle'];label=bundle['scene']['layers'][0]['label']
    editor.get_by_role('button',name='选择图层 '+label,exact=True).click()
    expect(editor.get_by_role('spinbutton',name='X（像素）',exact=True)).to_be_disabled()
    expect(editor.get_by_role('button',name='重试预览',exact=True)).to_be_visible()
    editor.get_by_role('button',name='关闭动效编辑器',exact=True).click();expect(editor).to_have_count(0,timeout=15000)
    assert count(h,nid)==before and not h['errors'],h['errors']
